"""Global shared AI Model Providers, 4-Agent Routing, Coord Calibration & Cost Observability endpoints (M08 / F10 · Q1 & D3)."""

from __future__ import annotations

import base64
from datetime import timedelta
from typing import Any

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from mat_server.agents.gateway import LLMGateway
from mat_server.agents.service import load_prompt_template, run_coord_verification
from mat_server.api.deps import get_current_user
from mat_server.core.config import get_settings
from mat_server.core.errors import AppError
from mat_server.core.security import decrypt_secret, encrypt_secret
from mat_server.db.session import get_db
from mat_server.models.orm import (
    AgentConfig,
    Device,
    ModelCallLog,
    ModelProvider,
    Project,
    PromptVersion,
    User,
)
from mat_server.services.hub import hub
from mat_shared.ids import new_id, utc_now

router = APIRouter(prefix="/api/v1", tags=["models"])
_gateway = LLMGateway()

_VALID_AGENTS = ("EXPLORER", "CODE_HEALING", "SMART_VERIFIER", "DIAGNOSTICIAN")
_VALID_COORD_MODES = ("pixel_resized", "normalized_1000", "normalized_1", "mark_id_only")


class ModelProviderCreate(BaseModel):
    project_id: str | None = None
    name: str = Field(min_length=1, max_length=128)
    base_url: str = Field(min_length=1, max_length=512)
    api_key: str = ""
    model_name: str = Field(min_length=1, max_length=128)
    supports_vision: bool = True
    coord_mode: str = "normalized_1000"
    input_price_per_1k: float = 0.0
    output_price_per_1k: float = 0.0
    auto_bind_agents: bool = False


class ModelProviderPatch(BaseModel):
    name: str | None = None
    base_url: str | None = None
    api_key: str | None = None
    model_name: str | None = None
    supports_vision: bool | None = None
    coord_mode: str | None = None
    input_price_per_1k: float | None = None
    output_price_per_1k: float | None = None
    is_coord_verified: bool | None = None
    is_enabled: bool | None = None
    last_check_ok: bool | None = None
    last_latency_ms: int | None = None


class ModelConfigTestRequest(BaseModel):
    base_url: str = Field(min_length=1, max_length=512)
    model_name: str = Field(min_length=1, max_length=128)
    api_key: str = ""
    model_id: str | None = None
    project_id: str | None = None


class VerifyCoordRequest(BaseModel):
    device_id: str | None = None
    screenshot_b64: str | None = None
    prompt: str = Field(default="页面顶部按钮", min_length=1, max_length=256)
    confirm_verified: bool = False


class AgentConfigUpdate(BaseModel):
    project_id: str | None = None
    primary_model_id: str = Field(min_length=1)
    backup_model_id: str | None = None
    temperature: float = Field(default=0.0, ge=0.0, le=2.0)
    max_tokens: int = Field(default=4096, ge=64, le=16384)


def _is_local_url(url: str) -> bool:
    low = url.lower()
    return any(h in low for h in ("127.0.0.1", "localhost", "10.", "192.168."))


def _serialize_model(m: ModelProvider) -> dict[str, Any]:
    return {
        "id": m.id,
        "project_id": m.project_id,
        "name": m.name,
        "provider_type": m.provider_type,
        "base_url": m.base_url,
        "has_api_key": bool(m.api_key_encrypted),
        "api_key_masked": "******" if m.api_key_encrypted else "",
        "model_name": m.model_name,
        "supports_vision": m.supports_vision,
        "is_local": m.is_local,
        "coord_mode": m.coord_mode,
        "input_price_per_1k": m.input_price_per_1k,
        "output_price_per_1k": m.output_price_per_1k,
        "is_coord_verified": m.is_coord_verified,
        "is_enabled": m.is_enabled,
        "last_check_ok": m.last_check_ok,
        "last_latency_ms": m.last_latency_ms,
    }


@router.get("/models")
async def list_models(
    project_id: str | None = Query(default=None),
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(ModelProvider).where(ModelProvider.deleted_at.is_(None))
    if project_id:
        stmt = stmt.where(ModelProvider.project_id == project_id)
    rows = (await db.execute(stmt.order_by(ModelProvider.created_at.asc()))).scalars().all()
    return {"items": [_serialize_model(m) for m in rows], "total": len(rows)}


@router.post("/models", status_code=201)
async def create_model(
    body: ModelProviderCreate,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    if body.coord_mode not in _VALID_COORD_MODES:
        raise AppError("BAD_REQUEST", f"不支持的 coord_mode: {body.coord_mode}", status_code=400)
    settings = get_settings()
    base = body.base_url.strip()
    now = utc_now()
    m = ModelProvider(
        id=new_id(),
        project_id=body.project_id,
        name=body.name.strip(),
        provider_type="OPENAI_COMPAT",
        base_url=base,
        api_key_encrypted=encrypt_secret(body.api_key, settings.aa_secret_key),
        model_name=body.model_name.strip(),
        supports_vision=body.supports_vision,
        is_local=_is_local_url(base),
        coord_mode=body.coord_mode,
        input_price_per_1k=body.input_price_per_1k,
        output_price_per_1k=body.output_price_per_1k,
        is_coord_verified=False,
        is_enabled=True,
        created_at=now,
        updated_at=now,
    )
    db.add(m)
    if body.auto_bind_agents and body.project_id:
        for ag_name, temp in (
            ("EXPLORER", 0.2),
            ("CODE_HEALING", 0.0),
            ("SMART_VERIFIER", 0.0),
            ("DIAGNOSTICIAN", 0.0),
        ):
            existing_ag = (
                await db.execute(
                    select(AgentConfig).where(
                        AgentConfig.project_id == body.project_id,
                        AgentConfig.agent_name == ag_name,
                    )
                )
            ).scalar_one_or_none()
            if existing_ag is None:
                db.add(
                    AgentConfig(
                        id=new_id(),
                        project_id=body.project_id,
                        agent_name=ag_name,
                        primary_model_id=m.id,
                        backup_model_id=None,
                        temperature=temp,
                        max_tokens=4096,
                        updated_at=now,
                    )
                )
    await db.commit()
    return _serialize_model(m)


@router.post("/models/test-config")
async def test_unsaved_model_config(
    body: ModelConfigTestRequest,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Pre-save connectivity test for new project/model forms and edit-model form."""
    base_url = body.base_url.strip()
    model_name = body.model_name.strip()
    is_local = _is_local_url(base_url)

    if body.project_id:
        proj = await db.get(Project, body.project_id)
        if proj and (proj.settings_json or {}).get("local_model_only") and not is_local:
            raise AppError("AI_LOCAL_ONLY", "当前项目已开启「只允许使用本地模型」", status_code=403)

    api_key = body.api_key
    if not api_key and body.model_id:
        existing = await db.get(ModelProvider, body.model_id)
        if existing is not None and existing.deleted_at is None and existing.api_key_encrypted:
            api_key = decrypt_secret(existing.api_key_encrypted, get_settings().aa_secret_key)

    res = await _gateway.ping(base_url=base_url, api_key=api_key, model=model_name)
    return {
        "ok": res.ok,
        "model": res.model,
        "latency_ms": res.latency_ms,
        "reply_preview": res.content[:120],
        "input_tokens": res.input_tokens,
        "output_tokens": res.output_tokens,
        "error": res.error,
    }


@router.patch("/models/{model_id}")
async def patch_model(
    model_id: str,
    body: ModelProviderPatch,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    m = await db.get(ModelProvider, model_id)
    if m is None or m.deleted_at is not None:
        raise AppError("NOT_FOUND", "模型供应商不存在", status_code=404)
    conn_changed = False
    if body.name is not None:
        m.name = body.name.strip()
    if body.base_url is not None:
        new_url = body.base_url.strip()
        if new_url != m.base_url:
            conn_changed = True
        m.base_url = new_url
        m.is_local = _is_local_url(m.base_url)
    if body.api_key is not None and body.api_key != "":
        m.api_key_encrypted = encrypt_secret(body.api_key, get_settings().aa_secret_key)
        conn_changed = True
    if body.model_name is not None:
        new_mn = body.model_name.strip()
        if new_mn != m.model_name:
            conn_changed = True
        m.model_name = new_mn
    if body.supports_vision is not None:
        m.supports_vision = body.supports_vision
    if body.coord_mode is not None:
        if body.coord_mode not in _VALID_COORD_MODES:
            raise AppError(
                "BAD_REQUEST", f"不支持的 coord_mode: {body.coord_mode}", status_code=400
            )
        if body.coord_mode != m.coord_mode:
            m.is_coord_verified = False
        m.coord_mode = body.coord_mode
    if body.input_price_per_1k is not None:
        m.input_price_per_1k = body.input_price_per_1k
    if body.output_price_per_1k is not None:
        m.output_price_per_1k = body.output_price_per_1k
    if body.is_coord_verified is not None:
        m.is_coord_verified = body.is_coord_verified
    if body.is_enabled is not None:
        m.is_enabled = body.is_enabled
    if body.last_check_ok is not None:
        m.last_check_ok = body.last_check_ok
        m.last_latency_ms = body.last_latency_ms
    elif conn_changed:
        m.last_check_ok = None
        m.last_latency_ms = None
    m.updated_at = utc_now()
    await db.commit()
    return _serialize_model(m)


@router.delete("/models/{model_id}", status_code=204)
async def delete_model(
    model_id: str,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Response:
    m = await db.get(ModelProvider, model_id)
    if m is None or m.deleted_at is not None:
        raise AppError("NOT_FOUND", "模型供应商不存在", status_code=404)
    m.deleted_at = utc_now()
    m.updated_at = utc_now()
    await db.commit()
    return Response(status_code=204)


@router.post("/models/{model_id}/test")
async def test_model_connectivity(
    model_id: str,
    project_id: str | None = None,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    m = await db.get(ModelProvider, model_id)
    if m is None or m.deleted_at is not None:
        raise AppError("NOT_FOUND", "模型供应商不存在", status_code=404)

    if project_id:
        proj = await db.get(Project, project_id)
        if proj and (proj.settings_json or {}).get("local_model_only") and not m.is_local:
            raise AppError("AI_LOCAL_ONLY", "当前项目已开启「只允许使用本地模型」", status_code=403)

    api_key = decrypt_secret(m.api_key_encrypted, get_settings().aa_secret_key)
    res = await _gateway.ping(base_url=m.base_url, api_key=api_key, model=m.model_name)
    m.last_check_ok = res.ok
    m.last_latency_ms = res.latency_ms
    m.updated_at = utc_now()
    await db.commit()
    return {
        "ok": res.ok,
        "model": res.model,
        "latency_ms": res.latency_ms,
        "reply_preview": res.content[:120],
        "input_tokens": res.input_tokens,
        "output_tokens": res.output_tokens,
        "error": res.error,
    }


@router.post("/models/{model_id}/verify-coord")
async def verify_model_coordinates(
    model_id: str,
    body: VerifyCoordRequest,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """FR-F10-04 / AC-F10-01: Visual coordinate calibration on live device snapshot or supplied screenshot."""
    m = await db.get(ModelProvider, model_id)
    if m is None or m.deleted_at is not None:
        raise AppError("NOT_FOUND", "模型供应商不存在", status_code=404)

    if body.confirm_verified:
        m.is_coord_verified = True
        m.updated_at = utc_now()
        await db.commit()
        return {"ok": True, "is_coord_verified": True, "model": _serialize_model(m)}

    img_bytes: bytes | None = None
    if body.screenshot_b64:
        img_bytes = base64.b64decode(body.screenshot_b64)
    elif body.device_id:
        dev = await db.get(Device, body.device_id)
        if dev is None or dev.status == "OFFLINE":
            raise AppError("DEVICE_OFFLINE", "指定设备不存在或已离线", status_code=409)
        snap = await hub.call_device_action(
            dev.worker_id, dev.serial, "snapshot", {}, timeout_s=20.0
        )
        b64 = snap.get("screenshot_b64") or ""
        if not b64:
            raise AppError("BAD_REQUEST", "抓取设备截图失败", status_code=500)
        img_bytes = base64.b64decode(b64)
    else:
        raise AppError("BAD_REQUEST", "请指定在线设备 device_id 或上传测试截图", status_code=400)

    out = await run_coord_verification(m, img_bytes, body.prompt)
    out["is_coord_verified"] = m.is_coord_verified
    return out


@router.get("/agents")
async def list_agents(
    project_id: str | None = Query(default=None),
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(AgentConfig)
    if project_id:
        stmt = stmt.where(AgentConfig.project_id == project_id)
    rows = (await db.execute(stmt.order_by(AgentConfig.agent_name.asc()))).scalars().all()
    by_name = {r.agent_name: r for r in rows}
    items = []
    for name in _VALID_AGENTS:
        r = by_name.get(name)
        items.append(
            {
                "id": r.id if r else "",
                "project_id": r.project_id if r else project_id,
                "agent_name": name,
                "primary_model_id": r.primary_model_id if r else "",
                "backup_model_id": r.backup_model_id if r else None,
                "temperature": r.temperature if r else 0.0,
                "max_tokens": r.max_tokens if r else 4096,
            }
        )
    return {"items": items, "total": len(items)}


@router.put("/agents/{agent_name}")
async def upsert_agent_route(
    agent_name: str,
    body: AgentConfigUpdate,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    if agent_name not in _VALID_AGENTS:
        raise AppError("BAD_REQUEST", f"无效的 Agent 名称：{agent_name}", status_code=400)
    pm = await db.get(ModelProvider, body.primary_model_id)
    if pm is None or pm.deleted_at is not None:
        raise AppError("NOT_FOUND", "主模型供应商不存在", status_code=404)
    if body.backup_model_id:
        bm = await db.get(ModelProvider, body.backup_model_id)
        if bm is None or bm.deleted_at is not None:
            raise AppError("NOT_FOUND", "备用模型供应商不存在", status_code=404)

    resolved_pid = body.project_id or pm.project_id
    now = utc_now()
    q_stmt = select(AgentConfig).where(AgentConfig.agent_name == agent_name)
    if resolved_pid:
        q_stmt = q_stmt.where(AgentConfig.project_id == resolved_pid)
    else:
        q_stmt = q_stmt.where(AgentConfig.project_id.is_(None))
    cfg = (await db.execute(q_stmt)).scalar_one_or_none()
    if cfg is None:
        cfg = AgentConfig(
            id=new_id(),
            project_id=resolved_pid,
            agent_name=agent_name,
            primary_model_id=body.primary_model_id,
            backup_model_id=body.backup_model_id or None,
            temperature=body.temperature,
            max_tokens=body.max_tokens,
            updated_at=now,
        )
        db.add(cfg)
    else:
        cfg.primary_model_id = body.primary_model_id
        cfg.backup_model_id = body.backup_model_id or None
        cfg.temperature = body.temperature
        cfg.max_tokens = body.max_tokens
        cfg.updated_at = now
    await db.commit()
    return {
        "id": cfg.id,
        "project_id": cfg.project_id,
        "agent_name": cfg.agent_name,
        "primary_model_id": cfg.primary_model_id,
        "backup_model_id": cfg.backup_model_id,
        "temperature": cfg.temperature,
        "max_tokens": cfg.max_tokens,
    }


@router.get("/model-calls")
async def list_model_calls(
    project_id: str | None = Query(default=None),
    task_id: str | None = Query(default=None),
    agent_name: str | None = Query(default=None),
    model_provider_id: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=100),
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(ModelCallLog)
    if project_id:
        stmt = stmt.where(ModelCallLog.project_id == project_id)
    if task_id:
        stmt = stmt.where(ModelCallLog.task_id == task_id)
    if agent_name:
        stmt = stmt.where(ModelCallLog.agent_name == agent_name)
    if model_provider_id:
        stmt = stmt.where(ModelCallLog.model_provider_id == model_provider_id)

    total = int((await db.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one())
    rows = (
        (
            await db.execute(
                stmt.order_by(ModelCallLog.created_at.desc()).offset((page - 1) * size).limit(size)
            )
        )
        .scalars()
        .all()
    )
    return {
        "items": [
            {
                "id": r.id,
                "project_id": r.project_id,
                "task_id": r.task_id,
                "case_run_id": r.case_run_id,
                "agent_name": r.agent_name,
                "model_provider_id": r.model_provider_id,
                "model_name": r.model_name,
                "is_failover": r.is_failover,
                "image_count": r.image_count,
                "input_tokens": r.input_tokens,
                "output_tokens": r.output_tokens,
                "latency_ms": r.latency_ms,
                "cost_amount": r.cost_amount,
                "status": r.status,
                "error_message": r.error_message,
                "created_at": r.created_at.isoformat(),
            }
            for r in rows
        ],
        "total": total,
        "page": page,
        "size": size,
    }


@router.get("/model-calls/stats")
async def get_model_call_stats(
    project_id: str | None = Query(default=None),
    group_by: str = Query(default="agent", pattern=r"^(agent|model|date|task)$"),
    days: int = Query(default=30, ge=1, le=365),
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    cutoff = utc_now() - timedelta(days=days)
    stmt = select(ModelCallLog).where(ModelCallLog.created_at >= cutoff)
    if project_id:
        stmt = stmt.where(ModelCallLog.project_id == project_id)
    rows = (await db.execute(stmt)).scalars().all()

    buckets: dict[str, dict[str, Any]] = {}
    for r in rows:
        if group_by == "agent":
            key = r.agent_name
        elif group_by == "model":
            key = r.model_name
        elif group_by == "date":
            key = r.created_at.strftime("%Y-%m-%d")
        else:
            key = r.task_id or "(无关联任务)"
        b = buckets.setdefault(
            key,
            {
                "key": key,
                "calls": 0,
                "failovers": 0,
                "input_tokens": 0,
                "output_tokens": 0,
                "cost": 0.0,
            },
        )
        b["calls"] += 1
        if r.is_failover:
            b["failovers"] += 1
        b["input_tokens"] += r.input_tokens
        b["output_tokens"] += r.output_tokens
        b["cost"] = round(b["cost"] + r.cost_amount, 6)

    breakdown = sorted(buckets.values(), key=lambda x: x["calls"], reverse=True)
    return {
        "days": days,
        "group_by": group_by,
        "total_calls": len(rows),
        "total_failovers": sum(1 for r in rows if r.is_failover),
        "total_tokens": sum(r.input_tokens + r.output_tokens for r in rows),
        "total_cost": round(sum(r.cost_amount for r in rows), 6),
        "breakdown": breakdown,
    }


@router.get("/prompts")
async def list_prompts(
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    db_rows = (await db.execute(select(PromptVersion))).scalars().all()
    if db_rows:
        return {
            "items": [
                {
                    "id": p.id,
                    "agent_name": p.agent_name,
                    "version": p.version,
                    "template_path": p.template_path,
                    "golden_pass_rate": p.golden_pass_rate,
                    "is_active": p.is_active,
                    "notes": p.notes,
                }
                for p in db_rows
            ]
        }
    builtins = [
        ("CODE_HEALING", "v1", "code_healing.md"),
        ("SMART_VERIFIER", "v1", "smart_verifier.md"),
        ("DIAGNOSTICIAN", "v1", "diagnostician.md"),
        ("EXPLORER", "v1", "explorer.md"),
    ]
    return {
        "items": [
            {
                "id": f"builtin-{a.lower()}-{v}",
                "agent_name": a,
                "version": v,
                "template_path": f"server/agents/prompts/{fname}",
                "preview": load_prompt_template(fname)[:180],
                "is_active": True,
            }
            for a, v, fname in builtins
        ]
    }
