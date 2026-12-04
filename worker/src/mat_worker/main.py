"""Worker main asyncio loop: WS connection, ACK retry queue, 10s heartbeat, exponential backoff reconnect."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

import websockets

from mat_shared.protocol.messages import WorkerEnvelope
from mat_worker.config import get_worker_settings
from mat_worker.pool.manager import DevicePoolManager

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("mat_worker")


class WorkerClient:
    def __init__(self) -> None:
        self.settings = get_worker_settings()
        self._ws: Any = None
        self._send_lock = asyncio.Lock()
        self._pool: DevicePoolManager | None = None
        # Reliable messages awaiting server ACK (PRD 5.4 / R3)
        self._unacked: dict[str, dict[str, Any]] = {}

    async def send(self, msg_type: str, payload: dict[str, Any], reliable: bool = False) -> None:
        env = WorkerEnvelope(type=msg_type, payload=payload).model_dump()
        if reliable:
            self._unacked[env["msg_id"]] = env
        if self._ws is None:
            return
        async with self._send_lock:
            try:
                await self._ws.send(json.dumps(env, ensure_ascii=False))
            except Exception as exc:
                logger.debug("WS send failed (%s): %s", msg_type, exc)

    async def _flush_unacked(self) -> None:
        if self._ws is None or not self._unacked:
            return
        async with self._send_lock:
            for env in list(self._unacked.values()):
                try:
                    await self._ws.send(json.dumps(env, ensure_ascii=False))
                except Exception:
                    break

    async def _poll_devices_loop(self) -> None:
        assert self._pool is not None
        while True:
            await asyncio.to_thread(self._pool.poll_once)
            await asyncio.sleep(3.0)

    async def _heartbeat_loop(self) -> None:
        assert self._pool is not None
        while True:
            await self.send("heartbeat", {"devices": self._pool.list_device_snapshots()})
            await asyncio.sleep(10.0)

    async def _handle_server_message(self, raw: str) -> None:
        assert self._pool is not None
        msg = json.loads(raw)
        mtype = str(msg.get("type") or "")
        payload = msg.get("payload") or {}

        if mtype == "ack":
            ack_id = str(payload.get("ack_msg_id") or "")
            self._unacked.pop(ack_id, None)
            return

        if mtype == "device_action":
            action = str(payload.get("action") or "")
            serial = str(payload.get("device_serial") or "")
            req_id = str(payload.get("request_id") or "")
            if action == "wireless_connect":
                addr = str((payload.get("params") or {}).get("address") or serial)
                res = await asyncio.to_thread(self._pool.connect_wireless, addr)
                await self.send(
                    "device_action_result",
                    {
                        "request_id": req_id,
                        "device_serial": addr,
                        "action": action,
                        "ok": res["ok"],
                        "data": res,
                        "error": "" if res["ok"] else res["output"],
                    },
                )
                return
            runner = self._pool.get_runner(serial)
            if runner is None:
                await self.send(
                    "device_action_result",
                    {
                        "request_id": req_id,
                        "device_serial": serial,
                        "action": action,
                        "ok": False,
                        "error": f"设备 {serial} 不在线",
                    },
                )
            else:
                runner.enqueue("device_action", payload)

        elif mtype == "run_job":
            serial = str(payload.get("device_serial") or "")
            runner = self._pool.get_runner(serial)
            if runner:
                runner.enqueue("run_job", payload)
            else:
                await self.send(
                    "run_status",
                    {
                        "task_run_id": payload.get("task_run_id"),
                        "status": "FAILED",
                        "conclusion": f"目标设备 {serial} 已离线",
                    },
                    reliable=True,
                )

        elif mtype == "cancel_job":
            serial = str(payload.get("device_serial") or "")
            tr_id = str(payload.get("task_run_id") or "")
            runner = self._pool.get_runner(serial)
            if runner and tr_id:
                runner.request_cancel(tr_id)

        elif mtype == "explore_job":
            serial = str(payload.get("device_serial") or "")
            runner = self._pool.get_runner(serial)
            if runner:
                runner.enqueue("explore_job", payload)

        elif mtype == "explore_control":
            serial = str(payload.get("device_serial") or "")
            exp_id = str(payload.get("exploration_id") or "")
            cmd = str(payload.get("command") or "")
            runner = self._pool.get_runner(serial)
            if runner and exp_id:
                runner.control_exploration(exp_id, cmd)

        elif mtype in ("remote_start", "remote_input", "remote_stop"):
            serial = str(payload.get("device_serial") or "")
            runner = self._pool.get_runner(serial)
            if runner:
                runner.enqueue(mtype, payload)

    async def run_forever(self) -> None:
        loop = asyncio.get_running_loop()
        self._pool = DevicePoolManager(loop=loop, emit_coro=self.send, settings=self.settings)
        poll_task = asyncio.create_task(self._poll_devices_loop())

        backoff = 1.0
        try:
            while True:
                try:
                    logger.info("Connecting to Server: %s", self.settings.aa_server_url)
                    async with websockets.connect(
                        self.settings.ws_url,
                        max_size=16 * 1024 * 1024,
                        ping_interval=20,
                        ping_timeout=20,
                    ) as ws:
                        self._ws = ws
                        backoff = 1.0
                        await self.send(
                            "register",
                            {
                                "worker_name": self.settings.resolved_worker_name,
                                "host": self.settings.host_label,
                                "version": "0.4.3",
                                "adb_version": self._pool.adb_server_version(),
                                "vision_max_concurrency": self.settings.aa_vision_max_concurrency,
                            },
                        )
                        await self._flush_unacked()
                        hb_task = asyncio.create_task(self._heartbeat_loop())
                        try:
                            async for raw in ws:
                                await self._handle_server_message(str(raw))
                        finally:
                            hb_task.cancel()
                            self._ws = None
                except Exception as exc:
                    logger.warning("Worker connection lost (%s), retrying in %.1fs", exc, backoff)
                    await asyncio.sleep(backoff)
                    backoff = min(30.0, backoff * 2.0)
        finally:
            poll_task.cancel()
            self._pool.stop_all()


def main() -> None:
    asyncio.run(WorkerClient().run_forever())


if __name__ == "__main__":
    main()
