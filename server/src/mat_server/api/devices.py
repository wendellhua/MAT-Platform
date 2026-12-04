"""Global shared Workers, Device Pool, Maintenance Toolbox & Remote Control endpoints (M02 / F02 / F03)."""

from __future__ import annotations

import base64
import time
from datetime import timedelta
from typing import Any

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mat_server.api.deps import get_current_user
from mat_server.core.config import get_settings
from mat_server.core.errors import AppError
from mat_server.db.session import get_db
from mat_server.models.orm import Device, User, Worker
from mat_server.services.hub import RemoteSession, hub
from mat_server.storage.local import LocalStorageBackend
from mat_shared.ids import new_id, utc_now

router = APIRouter(prefix="/api/v1", tags=["devices"])

ALLOWED_ACTIONS = {
    "reconnect",
    "wake_unlock",
    "stop_app",
    "clear_data",
    "grant_permissions",
    "self_check",
    "restore_ime",
    "logcat",
    "list_packages",
}


class DeviceTagsUpdate(BaseModel):
    tags_json: list[str] = Field(default_factory=list)


class WirelessConnectRequest(BaseModel):
    worker_id: str | None = None
    address: str = Field(min_length=3, max_length=128)
    tags_json: list[str] = Field(default_factory=list)


class DeviceActionBody(BaseModel):
    app_id: str | None = None
    lines: int = Field(default=200, ge=10, le=1000)


def _serialize_worker(w: Worker, dev_count: int) -> dict[str, Any]:
    return {
        "id": w.id,
        "name": w.name,
        "host": w.host,
        "status": w.status,
        "version": w.version,
        "adb_version": w.adb_version,
        "vision_max_concurrency": w.vision_max_concurrency,
        "device_count": dev_count,
        "last_heartbeat_at": w.last_heartbeat_at.isoformat() if w.last_heartbeat_at else None,
    }


def _serialize_device(d: Device, worker_name: str = "") -> dict[str, Any]:
    hw = d.hardware_json or {}
    return {
        "id": d.id,
        "worker_id": d.worker_id,
        "worker_name": worker_name,
        "serial": d.serial,
        "platform": d.platform,
        "driver_type": d.driver_type,
        "connection_type": d.connection_type,
        "model": d.model,
        "brand": hw.get("brand", ""),
        "market_name": hw.get("market_name", ""),
        "soc_name": hw.get("soc_name", ""),
        "ram_gb": hw.get("ram_gb"),
        "hardware_json": hw,
        "os_version": d.os_version,
        "api_level": d.api_level,
        "resolution": d.resolution,
        "abi": d.abi,
        "battery": d.battery,
        "status": d.status,
        "status_reason": d.status_reason,
        "capabilities_json": d.capabilities_json,
        "tags_json": d.tags_json,
        "current_ime": d.current_ime,
        "locked_by": d.locked_by,
        "lease_expires_at": d.lease_expires_at.isoformat() if d.lease_expires_at else None,
        "last_seen_at": d.last_seen_at.isoformat() if d.last_seen_at else None,
    }


@router.get("/workers")
async def list_workers(
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    workers = (await db.execute(select(Worker).order_by(Worker.name.asc()))).scalars().all()
    devices = (await db.execute(select(Device))).scalars().all()
    counts: dict[str, int] = {}
    for d in devices:
        counts[d.worker_id] = counts.get(d.worker_id, 0) + 1
    items = [_serialize_worker(w, counts.get(w.id, 0)) for w in workers]
    return {"items": items, "total": len(items)}


@router.get("/devices")
async def list_devices(
    platform: str = Query(default="ANDROID"),
    status: str = Query(default=""),
    tag: str = Query(default=""),
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    workers = {w.id: w.name for w in (await db.execute(select(Worker))).scalars().all()}
    stmt = select(Device)
    if platform and platform != "ALL":
        stmt = stmt.where(Device.platform == platform)
    if status and status != "ALL":
        stmt = stmt.where(Device.status == status)
    devs = (
        (await db.execute(stmt.order_by(Device.created_at.asc(), Device.serial.asc())))
        .scalars()
        .all()
    )
    if tag and tag != "ALL":
        devs = [d for d in devs if tag in (d.tags_json or [])]
    items = [_serialize_device(d, workers.get(d.worker_id, "")) for d in devs]
    return {"items": items, "total": len(items)}


@router.get("/devices/{device_id}")
async def get_device(
    device_id: str,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    dev = await db.get(Device, device_id)
    if dev is None:
        raise AppError("NOT_FOUND", "设备不存在", status_code=404)
    w = await db.get(Worker, dev.worker_id)
    return _serialize_device(dev, w.name if w else "")


@router.patch("/devices/{device_id}")
async def update_device_tags(
    device_id: str,
    body: DeviceTagsUpdate,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    dev = await db.get(Device, device_id)
    if dev is None:
        raise AppError("NOT_FOUND", "设备不存在", status_code=404)
    dev.tags_json = body.tags_json
    dev.updated_at = utc_now()
    await db.commit()
    w = await db.get(Worker, dev.worker_id)
    return _serialize_device(dev, w.name if w else "")


@router.post("/devices/wireless/connect")
async def connect_wireless(
    body: WirelessConnectRequest,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    worker: Worker | None = None
    if body.worker_id:
        worker = await db.get(Worker, body.worker_id)
    else:
        worker = (
            await db.execute(select(Worker).where(Worker.status == "ONLINE").limit(1))
        ).scalar_one_or_none()
    if worker is None or worker.status != "ONLINE":
        raise AppError(
            "DEVICE_UNAVAILABLE", "没有在线的 Worker 节点可执行无线连接", status_code=409
        )

    try:
        result = await hub.call_device_action(
            worker.id,
            body.address.strip(),
            "wireless_connect",
            {"address": body.address.strip()},
            timeout_s=25.0,
        )
    except Exception as exc:
        raise AppError("DEVICE_UNAVAILABLE", f"无线连接失败：{exc}", status_code=500) from exc

    if not result.get("ok"):
        raise AppError(
            "DEVICE_UNAVAILABLE",
            str(result.get("error") or "adb connect 失败，请确认已完成 adb pair"),
            status_code=400,
        )
    return {"ok": True, "address": body.address.strip(), "detail": result.get("data") or {}}


@router.post("/devices/{device_id}/actions/{action}")
async def run_device_action(
    device_id: str,
    action: str,
    body: DeviceActionBody | None = None,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    if action not in ALLOWED_ACTIONS:
        raise AppError("BAD_REQUEST", f"不支持的维护操作：{action}", status_code=400)
    dev = await db.get(Device, device_id)
    if dev is None:
        raise AppError("NOT_FOUND", "设备不存在", status_code=404)
    if dev.status == "BUSY" and action not in ("logcat", "list_packages"):
        raise AppError("DEVICE_LOCKED", "设备正在执行任务，禁止破坏性维护操作", status_code=409)

    params = body.model_dump() if body else {}
    try:
        res = await hub.call_device_action(
            dev.worker_id, dev.serial, action, params, timeout_s=25.0
        )
    except Exception as exc:
        raise AppError("DEVICE_UNAVAILABLE", f"下发设备指令失败：{exc}", status_code=409) from exc

    if action in ("self_check", "reconnect") and res.get("data"):
        info = res["data"]
        dev.status = str(info.get("status") or ("IDLE" if res.get("ok") else "ERROR"))
        dev.status_reason = str(info.get("reason") or "")
        dev.updated_at = utc_now()
        await db.commit()
        await hub.broadcast_ui(
            "device.updated",
            {"device_id": dev.id, "status": dev.status, "status_reason": dev.status_reason},
        )
    from mat_server.services.log_service import emit_exec_log

    await emit_exec_log(
        module="DEBUG",
        event_code=f"DEBUG_ACTION_{action.upper()}",
        message=f"设备维护操作 {action}（{dev.model} / {dev.serial}）-> {'成功' if res.get('ok', True) else '失败'}",
        level="INFO" if res.get("ok", True) else "ERROR",
        detail={"action": action, "ok": res.get("ok", True), "error": res.get("error", "")},
        device_id=dev.id,
    )
    return res


@router.get("/devices/{device_id}/snapshot")
async def get_device_snapshot(
    device_id: str,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    dev = await db.get(Device, device_id)
    if dev is None:
        raise AppError("NOT_FOUND", "设备不存在", status_code=404)
    if dev.status == "OFFLINE":
        raise AppError("DEVICE_UNAVAILABLE", "设备离线", status_code=409)

    try:
        res = await hub.call_device_action(
            dev.worker_id, dev.serial, "snapshot", {}, timeout_s=25.0
        )
    except Exception as exc:
        raise AppError("DEVICE_UNAVAILABLE", f"采集设备快照失败：{exc}", status_code=409) from exc
    if not res.get("ok"):
        raise AppError("DEVICE_UNAVAILABLE", str(res.get("error") or "采集失败"), status_code=500)

    data = res.get("data") or {}
    b64_img = str(data.get("screenshot_b64") or "")
    screenshot_url = ""
    if b64_img:
        settings = get_settings()
        storage = LocalStorageBackend(settings.data_dir_resolved)
        rel = f"snapshots/{dev.id}_{new_id()}.jpg"
        storage.put(rel, base64.b64decode(b64_img))
        screenshot_url = storage.url(rel, settings.aa_secret_key)

    return {
        "device_id": dev.id,
        "width": data.get("width", 0),
        "height": data.get("height", 0),
        "page": data.get("page") or {},
        "screenshot_url": screenshot_url,
        "hierarchy": data.get("hierarchy"),
    }


@router.post("/devices/{device_id}/remote")
async def start_remote_session(
    device_id: str,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    dev = await db.get(Device, device_id)
    if dev is None:
        raise AppError("NOT_FOUND", "设备不存在", status_code=404)
    if dev.status in ("OFFLINE", "ERROR"):
        raise AppError(
            "DEVICE_UNAVAILABLE",
            dev.status_reason or "设备当前不可用",
            status_code=409,
        )

    now = utc_now()
    if dev.status == "BUSY":
        session_id = new_id()
        hub.register_remote_session(
            RemoteSession(
                session_id=session_id,
                device_id=dev.id,
                worker_id=dev.worker_id,
                serial=dev.serial,
                mode="READONLY",
                last_activity_ts=time.time(),
            )
        )
        return {
            "session_id": session_id,
            "device_id": dev.id,
            "mode": "READONLY",
            "locked_by": dev.locked_by,
        }

    # Check lock conflict (AC-F03-01)
    if dev.status == "DEBUGGING" or (
        dev.locked_by and dev.lease_expires_at and dev.lease_expires_at > now
    ):
        raise AppError(
            "DEVICE_LOCKED",
            "设备被占用：已有远控会话正在控制该设备",
            status_code=409,
            detail={
                "device_id": dev.id,
                "locked_by": dev.locked_by,
                "lease_expires_at": dev.lease_expires_at.isoformat()
                if dev.lease_expires_at
                else None,
            },
        )

    session_id = new_id()
    lease_exp = now + timedelta(minutes=5)
    dev.status = "DEBUGGING"
    dev.locked_by = f"remote:{session_id}"
    dev.lease_expires_at = lease_exp
    dev.updated_at = now
    await db.commit()
    from mat_server.services.log_service import emit_exec_log

    await emit_exec_log(
        module="DEBUG",
        event_code="DEBUG_REMOTE_START",
        message=f"开启设备远控会话（{dev.model} / {dev.serial}）",
        detail={"session_id": session_id, "serial": dev.serial, "mode": "CONTROL"},
        device_id=dev.id,
    )

    hub.register_remote_session(
        RemoteSession(
            session_id=session_id,
            device_id=dev.id,
            worker_id=dev.worker_id,
            serial=dev.serial,
            mode="CONTROL",
            last_activity_ts=time.time(),
        )
    )
    await hub.send_to_worker(
        dev.worker_id,
        "remote_start",
        {"session_id": session_id, "device_serial": dev.serial},
    )
    await hub.broadcast_ui(
        "device.updated",
        {
            "device_id": dev.id,
            "status": dev.status,
            "locked_by": dev.locked_by,
            "lease_expires_at": lease_exp.isoformat(),
        },
    )
    return {
        "session_id": session_id,
        "device_id": dev.id,
        "mode": "CONTROL",
        "lease_expires_at": lease_exp.isoformat(),
    }


@router.delete("/devices/{device_id}/remote", status_code=204)
async def stop_remote_session(
    device_id: str,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Response:
    dev = await db.get(Device, device_id)
    if dev is None:
        raise AppError("NOT_FOUND", "设备不存在", status_code=404)

    sess = hub.find_remote_session_by_device(dev.id)
    sid = (
        sess.session_id
        if sess
        else (
            dev.locked_by.split(":", 1)[1]
            if dev.locked_by and dev.locked_by.startswith("remote:")
            else ""
        )
    )
    if sess:
        hub.pop_remote_session(sess.session_id)

    if sid:
        await hub.send_to_worker(
            dev.worker_id,
            "remote_stop",
            {"session_id": sid, "device_serial": dev.serial},
        )
    if dev.status == "DEBUGGING" or (dev.locked_by and dev.locked_by.startswith("remote:")):
        dev.status = "IDLE"
        dev.locked_by = None
        dev.lease_expires_at = None
        dev.updated_at = utc_now()
    await db.commit()
    from mat_server.services.log_service import emit_exec_log

    await emit_exec_log(
        module="DEBUG",
        event_code="DEBUG_REMOTE_STOP",
        message=f"释放设备远控会话（{dev.model} / {dev.serial}）",
        detail={"session_id": sid, "serial": dev.serial},
        device_id=dev.id,
    )
    await hub.broadcast_ui(
        "device.updated",
        {"device_id": dev.id, "status": dev.status, "locked_by": None},
    )
    return Response(status_code=204)
