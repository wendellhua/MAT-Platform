"""ConnectionHub: manages /ws/worker, /ws/ui, device RPCs, remote sessions, and lease sweeper."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from fastapi import WebSocket
from sqlalchemy import select

from mat_server.db.session import get_session_factory
from mat_server.models.orm import Device, Worker
from mat_shared.ids import new_id, utc_now
from mat_shared.protocol.messages import UIEnvelope, WorkerEnvelope

logger = logging.getLogger(__name__)


@dataclass
class RemoteSession:
    session_id: str
    device_id: str
    worker_id: str
    serial: str
    mode: str  # CONTROL | READONLY
    last_activity_ts: float


@dataclass(eq=False)
class UIConnection:
    ws: WebSocket
    project_id: str | None = None
    remote_session_id: str | None = None


class ConnectionHub:
    def __init__(self) -> None:
        self._workers: dict[str, WebSocket] = {}  # worker_id -> ws
        self._ui: set[UIConnection] = set()
        self._pending_rpc: dict[str, asyncio.Future[dict[str, Any]]] = {}
        self._remote_sessions: dict[str, RemoteSession] = {}  # session_id -> session
        self._lock = asyncio.Lock()
        self._sweeper_task: asyncio.Task[None] | None = None

    def start_sweeper(self) -> None:
        if self._sweeper_task is None or self._sweeper_task.done():
            self._sweeper_task = asyncio.create_task(self._lease_sweeper_loop())

    async def stop_sweeper(self) -> None:
        if self._sweeper_task and not self._sweeper_task.done():
            self._sweeper_task.cancel()
            try:
                await self._sweeper_task
            except asyncio.CancelledError:
                pass
        self._sweeper_task = None

    def register_worker_ws(self, worker_id: str, ws: WebSocket) -> None:
        self._workers[worker_id] = ws

    def unregister_worker_ws(self, worker_id: str, ws: WebSocket) -> bool:
        if self._workers.get(worker_id) is ws:
            self._workers.pop(worker_id, None)
            return True
        return False

    def online_worker_count(self) -> int:
        return len(self._workers)

    def add_ui(self, conn: UIConnection) -> None:
        self._ui.add(conn)

    def remove_ui(self, conn: UIConnection) -> None:
        self._ui.discard(conn)

    async def broadcast_ui(
        self,
        event_type: str,
        data: dict[str, Any],
        project_id: str | None = None,
    ) -> None:
        envelope = UIEnvelope(type=event_type, project_id=project_id, data=data).model_dump()
        dead: list[UIConnection] = []
        for conn in list(self._ui):
            if project_id and conn.project_id and conn.project_id != project_id:
                continue
            try:
                await conn.ws.send_json(envelope)
            except Exception:
                dead.append(conn)
        for conn in dead:
            self._ui.discard(conn)

    async def send_to_worker(self, worker_id: str, msg_type: str, payload: dict[str, Any]) -> bool:
        ws = self._workers.get(worker_id)
        if ws is None:
            return False
        env = WorkerEnvelope(type=msg_type, payload=payload).model_dump()
        try:
            await ws.send_json(env)
            return True
        except Exception:
            logger.warning("Failed sending %s to worker %s", msg_type, worker_id)
            return False

    async def call_device_action(
        self,
        worker_id: str,
        serial: str,
        action: str,
        params: dict[str, Any] | None = None,
        timeout_s: float = 20.0,
    ) -> dict[str, Any]:
        request_id = new_id()
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[dict[str, Any]] = loop.create_future()
        self._pending_rpc[request_id] = fut
        ok = await self.send_to_worker(
            worker_id,
            "device_action",
            {
                "request_id": request_id,
                "device_serial": serial,
                "action": action,
                "params": params or {},
            },
        )
        if not ok:
            self._pending_rpc.pop(request_id, None)
            raise RuntimeError("Worker 不在线，无法下发设备指令")
        try:
            return await asyncio.wait_for(fut, timeout=timeout_s)
        finally:
            self._pending_rpc.pop(request_id, None)

    def resolve_device_action(self, payload: dict[str, Any]) -> None:
        req_id = str(payload.get("request_id") or "")
        fut = self._pending_rpc.get(req_id)
        if fut and not fut.done():
            fut.set_result(payload)

    def register_remote_session(self, session: RemoteSession) -> None:
        self._remote_sessions[session.session_id] = session

    def get_remote_session(self, session_id: str) -> RemoteSession | None:
        return self._remote_sessions.get(session_id)

    def find_remote_session_by_device(self, device_id: str) -> RemoteSession | None:
        for s in self._remote_sessions.values():
            if s.device_id == device_id:
                return s
        return None

    def pop_remote_session(self, session_id: str) -> RemoteSession | None:
        return self._remote_sessions.pop(session_id, None)

    async def _lease_sweeper_loop(self) -> None:
        """Expire dead workers (>30s no heartbeat) & stale device leases (FR-F01-02/AC-F03-03)."""
        while True:
            await asyncio.sleep(5)
            try:
                await self.sweep_expired_leases()
            except Exception:
                logger.exception("Lease sweeper error")

    async def sweep_expired_leases(self) -> None:
        now = utc_now()
        worker_cutoff = now - timedelta(seconds=30)
        factory = get_session_factory()
        changed_devices: list[dict[str, Any]] = []

        async with factory() as session:
            # 1. Mark stale ONLINE workers OFFLINE & release their devices
            workers = (
                (await session.execute(select(Worker).where(Worker.status == "ONLINE")))
                .scalars()
                .all()
            )
            dead_worker_ids: set[str] = set()
            for w in workers:
                hb = w.last_heartbeat_at
                if hb is not None and hb.tzinfo is None:
                    hb = hb.replace(tzinfo=now.tzinfo)
                if hb is None or hb < worker_cutoff:
                    w.status = "OFFLINE"
                    w.updated_at = now
                    dead_worker_ids.add(w.id)
                    self._workers.pop(w.id, None)

            if dead_worker_ids:
                devs = (
                    (
                        await session.execute(
                            select(Device).where(Device.worker_id.in_(dead_worker_ids))
                        )
                    )
                    .scalars()
                    .all()
                )
                for d in devs:
                    d.status = "OFFLINE"
                    d.status_reason = "Worker 心跳超时，设备锁已自动释放"
                    d.locked_by = None
                    d.lease_expires_at = None
                    d.updated_at = now
                    changed_devices.append(
                        {
                            "device_id": d.id,
                            "status": d.status,
                            "status_reason": d.status_reason,
                            "locked_by": None,
                        }
                    )

            # 2. Release expired device leases (30s no renewal or 5min remote idle)
            locked_devs = (
                (await session.execute(select(Device).where(Device.locked_by.is_not(None))))
                .scalars()
                .all()
            )
            for d in locked_devs:
                exp = d.lease_expires_at
                if exp is not None and exp.tzinfo is None:
                    exp = exp.replace(tzinfo=now.tzinfo)
                if exp is not None and exp < now:
                    old_lock = d.locked_by or ""
                    d.locked_by = None
                    d.lease_expires_at = None
                    if d.status == "DEBUGGING":
                        d.status = "IDLE"
                    d.updated_at = now
                    if old_lock.startswith("remote:"):
                        sid = old_lock.split(":", 1)[1]
                        self.pop_remote_session(sid)
                        await self.send_to_worker(
                            d.worker_id,
                            "remote_stop",
                            {"session_id": sid, "device_serial": d.serial},
                        )
                    changed_devices.append(
                        {
                            "device_id": d.id,
                            "status": d.status,
                            "status_reason": d.status_reason,
                            "locked_by": None,
                        }
                    )

            await session.commit()

        for payload in changed_devices:
            await self.broadcast_ui("device.updated", payload)

    async def close_worker_disconnect(self, worker_id: str) -> None:
        now = utc_now()
        factory = get_session_factory()
        changed: list[dict[str, Any]] = []
        async with factory() as session:
            w = await session.get(Worker, worker_id)
            if w:
                w.status = "OFFLINE"
                w.updated_at = now
            devs = (
                (await session.execute(select(Device).where(Device.worker_id == worker_id)))
                .scalars()
                .all()
            )
            for d in devs:
                d.status = "OFFLINE"
                d.status_reason = "Worker 断开连接，设备锁已释放"
                d.locked_by = None
                d.lease_expires_at = None
                d.updated_at = now
                changed.append(
                    {
                        "device_id": d.id,
                        "status": d.status,
                        "status_reason": d.status_reason,
                        "locked_by": None,
                    }
                )
            await session.commit()
        for item in changed:
            await self.broadcast_ui("device.updated", item)


hub = ConnectionHub()
