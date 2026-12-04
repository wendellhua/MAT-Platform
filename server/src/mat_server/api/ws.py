"""WebSocket endpoints: /ws/ui and /ws/worker (PRD 10.2 & 10.3)."""

from __future__ import annotations

import hmac
import logging
import time
from datetime import timedelta
from typing import Any

from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect
from sqlalchemy import select

from mat_server.core.config import get_settings
from mat_server.core.security import ws_tickets
from mat_server.db.session import get_session_factory
from mat_server.models.orm import Device, Worker
from mat_server.services.hub import UIConnection, hub
from mat_server.services.task_orchestrator import (
    dispatch_pending_for_device,
    handle_run_status,
    handle_step_result,
    record_bug_if_not_ignored,
)
from mat_shared.ids import new_id, utc_now

logger = logging.getLogger(__name__)
router = APIRouter(tags=["websocket"])


@router.websocket("/ws/ui")
async def ws_ui(
    ws: WebSocket,
    ticket: str = Query(default=""),
    project_id: str | None = Query(default=None),
) -> None:
    user_id = ws_tickets.consume(ticket)
    if not user_id:
        await ws.close(code=4401, reason="Invalid or expired ws ticket")
        return

    await ws.accept()
    conn = UIConnection(ws=ws, project_id=project_id)
    hub.add_ui(conn)
    try:
        while True:
            msg = await ws.receive_json()
            mtype = str(msg.get("type") or "")
            if mtype == "ping":
                await ws.send_json({"type": "pong"})
            elif mtype == "subscribe":
                conn.project_id = msg.get("project_id")
            elif mtype == "remote.input":
                data = msg.get("data") or msg
                sid = str(data.get("session_id") or "")
                sess = hub.get_remote_session(sid)
                if sess and sess.mode == "CONTROL":
                    sess.last_activity_ts = time.time()
                    # Refresh device lease on active interaction
                    factory = get_session_factory()
                    async with factory() as session:
                        dev = await session.get(Device, sess.device_id)
                        if dev and dev.locked_by == f"remote:{sid}":
                            dev.lease_expires_at = utc_now() + timedelta(minutes=5)
                            await session.commit()
                    await hub.send_to_worker(
                        sess.worker_id,
                        "remote_input",
                        {"session_id": sid, "device_serial": sess.serial, **data},
                    )
    except WebSocketDisconnect:
        pass
    finally:
        hub.remove_ui(conn)


async def _upsert_worker_devices(worker_id: str, devices_payload: list[dict[str, Any]]) -> None:
    now = utc_now()
    factory = get_session_factory()
    seen_serials: set[str] = set()
    updates: list[dict[str, Any]] = []

    async with factory() as session:
        existing_rows = (
            (await session.execute(select(Device).where(Device.worker_id == worker_id)))
            .scalars()
            .all()
        )
        by_serial = {d.serial: d for d in existing_rows}

        for item in devices_payload:
            serial = str(item.get("serial") or "").strip()
            if not serial:
                continue
            seen_serials.add(serial)
            dev = by_serial.get(serial)
            reported_status = str(item.get("status") or "IDLE")
            changed = False
            if dev is None:
                changed = True
                dev = Device(
                    id=new_id(),
                    worker_id=worker_id,
                    serial=serial,
                    platform=str(item.get("platform") or "ANDROID"),
                    driver_type=str(item.get("driver_type") or "ANDROID_U2"),
                    connection_type=str(item.get("connection_type") or "USB"),
                    model=str(item.get("model") or serial),
                    os_version=str(item.get("os_version") or ""),
                    api_level=item.get("api_level"),
                    resolution=str(item.get("resolution") or ""),
                    abi=str(item.get("abi") or ""),
                    battery=item.get("battery"),
                    status=reported_status,
                    status_reason=str(item.get("status_reason") or ""),
                    capabilities_json=list(item.get("capabilities") or []),
                    hardware_json=dict(item.get("hardware") or {}),
                    tags_json=[],
                    current_ime=str(item.get("current_ime") or ""),
                    original_ime=str(item.get("current_ime") or ""),
                    last_seen_at=now,
                    created_at=now,
                    updated_at=now,
                )
                session.add(dev)
            else:
                prev_sig = (
                    dev.status,
                    dev.status_reason,
                    dev.battery,
                    dev.model,
                    dev.hardware_json,
                )
                dev.model = str(item.get("model") or dev.model)
                dev.os_version = str(item.get("os_version") or dev.os_version)
                if item.get("api_level") is not None:
                    dev.api_level = item.get("api_level")
                dev.resolution = str(item.get("resolution") or dev.resolution)
                dev.abi = str(item.get("abi") or dev.abi)
                if item.get("battery") is not None:
                    dev.battery = item.get("battery")
                dev.current_ime = str(item.get("current_ime") or dev.current_ime)
                dev.capabilities_json = list(item.get("capabilities") or dev.capabilities_json)
                if item.get("hardware"):
                    dev.hardware_json = dict(item.get("hardware") or {})
                # Preserve server-managed DEBUGGING / BUSY lock state unless device errored
                if dev.status not in ("DEBUGGING", "BUSY") or reported_status == "ERROR":
                    dev.status = reported_status
                    dev.status_reason = str(item.get("status_reason") or "")
                # Fix #2: Renew task_run lease on every 10s heartbeat while Worker reports BUSY (FR-F03-03)
                if (
                    dev.status == "BUSY"
                    and reported_status == "BUSY"
                    and dev.locked_by
                    and dev.locked_by.startswith("task_run:")
                ):
                    dev.lease_expires_at = now + timedelta(seconds=60)
                dev.last_seen_at = now
                dev.updated_at = now
                new_sig = (
                    dev.status,
                    dev.status_reason,
                    dev.battery,
                    dev.model,
                    dev.hardware_json,
                )
                changed = new_sig != prev_sig
            if changed:
                updates.append(
                    {
                        "device_id": dev.id,
                        "serial": dev.serial,
                        "status": dev.status,
                        "status_reason": dev.status_reason,
                        "battery": dev.battery,
                        "worker_id": worker_id,
                    }
                )

        # Mark detached devices OFFLINE and release locks
        for serial, dev in by_serial.items():
            if serial not in seen_serials and dev.status != "OFFLINE":
                dev.status = "OFFLINE"
                dev.status_reason = "adb 设备已断开"
                dev.locked_by = None
                dev.lease_expires_at = None
                dev.updated_at = now
                updates.append(
                    {
                        "device_id": dev.id,
                        "serial": dev.serial,
                        "status": "OFFLINE",
                        "status_reason": dev.status_reason,
                        "worker_id": worker_id,
                    }
                )

        await session.commit()

    for u in updates:
        await hub.broadcast_ui("device.updated", u)
        if u.get("status") == "IDLE":
            await dispatch_pending_for_device(str(u["device_id"]))


@router.websocket("/ws/worker")
async def ws_worker(ws: WebSocket, token: str = Query(default="")) -> None:
    expected = get_settings().aa_worker_token
    if not token or not hmac.compare_digest(token, expected):
        await ws.close(code=4401, reason="Invalid worker token")
        return

    await ws.accept()
    worker_id: str | None = None
    try:
        while True:
            msg = await ws.receive_json()
            mtype = str(msg.get("type") or "")
            msg_id = str(msg.get("msg_id") or "")
            payload = msg.get("payload") or {}

            if mtype == "register":
                w_name = str(payload.get("worker_name") or "worker-default")
                now = utc_now()
                factory = get_session_factory()
                async with factory() as session:
                    w = (
                        await session.execute(select(Worker).where(Worker.name == w_name))
                    ).scalar_one_or_none()
                    if w is None:
                        w = Worker(
                            id=new_id(),
                            name=w_name,
                            host=str(payload.get("host") or ""),
                            status="ONLINE",
                            version=str(payload.get("version") or "0.4.3"),
                            adb_version=str(payload.get("adb_version") or ""),
                            vision_max_concurrency=int(payload.get("vision_max_concurrency") or 2),
                            last_heartbeat_at=now,
                            created_at=now,
                            updated_at=now,
                        )
                        session.add(w)
                    else:
                        w.host = str(payload.get("host") or w.host)
                        w.status = "ONLINE"
                        w.version = str(payload.get("version") or w.version)
                        w.adb_version = str(payload.get("adb_version") or w.adb_version)
                        w.last_heartbeat_at = now
                        w.updated_at = now
                    await session.commit()
                    worker_id = w.id
                hub.register_worker_ws(worker_id, ws)
                await ws.send_json({"type": "ack", "ack_msg_id": msg_id, "worker_id": worker_id})
                logger.info("Worker registered: %s (%s)", w_name, worker_id)

            elif mtype == "heartbeat" and worker_id:
                now = utc_now()
                factory = get_session_factory()
                async with factory() as session:
                    w = await session.get(Worker, worker_id)
                    if w:
                        w.status = "ONLINE"
                        w.last_heartbeat_at = now
                        w.updated_at = now
                    await session.commit()
                await _upsert_worker_devices(worker_id, list(payload.get("devices") or []))

            elif mtype == "device_action_result":
                hub.resolve_device_action(payload)

            elif mtype == "step_result":
                await handle_step_result(payload)
                if msg_id:
                    await ws.send_json({"type": "ack", "ack_msg_id": msg_id})

            elif mtype == "run_status":
                await handle_run_status(payload)
                if msg_id:
                    await ws.send_json({"type": "ack", "ack_msg_id": msg_id})

            elif mtype == "log_event":
                # Real-time crash / ANR event from LogcatCollector
                tr_id = str(payload.get("task_run_id") or "")
                if tr_id:
                    factory = get_session_factory()
                    async with factory() as session:
                        from mat_server.models.orm import Task, TaskRun

                        tr = await session.get(TaskRun, tr_id)
                        task = await session.get(Task, tr.task_id) if tr else None
                        if tr and task:
                            await record_bug_if_not_ignored(
                                session,
                                project_id=task.project_id,
                                app_id_str=task.installed_app_id,
                                bug_type=str(payload.get("event_type") or "CRASH"),
                                page_fp=str(payload.get("page_fingerprint") or "logcat"),
                                detail_text=str(payload.get("summary") or "CRASH"),
                                title=str(payload.get("summary") or "实时日志捕获崩溃"),
                                task_id=task.id,
                                task_run_id=tr.id,
                                evidence={"stack_lines": list(payload.get("stack_lines") or [])},
                            )
                            await session.commit()

            elif mtype == "remote_frame":
                await hub.broadcast_ui("remote.frame", payload)

            elif mtype == "device_event":
                await hub.broadcast_ui("device.updated", payload)

    except WebSocketDisconnect:
        pass
    finally:
        if worker_id:
            was_active = hub.unregister_worker_ws(worker_id, ws)
            if was_active:
                await hub.close_worker_disconnect(worker_id)
            logger.info("Worker disconnected: %s (was_active=%s)", worker_id, was_active)
