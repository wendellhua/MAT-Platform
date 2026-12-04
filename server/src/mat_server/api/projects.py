"""Projects CRUD and M1 Overview workbench aggregation (M01 / F01)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from mat_server.api.deps import get_current_user
from mat_server.core.config import get_settings
from mat_server.core.errors import AppError
from mat_server.core.security import encrypt_secret
from mat_server.db.session import get_db
from mat_server.models.orm import (
    AgentConfig,
    Bug,
    CaseDraft,
    CaseRun,
    Device,
    Exploration,
    ModelCallLog,
    ModelProvider,
    Project,
    Task,
    User,
    Worker,
)
from mat_shared.ids import new_id, utc_now
from mat_shared.rules.defaults import default_project_settings

router = APIRouter(prefix="/api/v1", tags=["projects"])


class InitialModelConfig(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    base_url: str = Field(min_length=1, max_length=512)
    model_name: str = Field(min_length=1, max_length=128)
    api_key: str = ""
    coord_mode: str = "normalized_1000"
    input_price_per_1k: float = 0.001
    output_price_per_1k: float = 0.002
    input_price_per_1k: float = 0.0
    output_price_per_1k: float = 0.0


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    description: str = ""
    settings_json: dict[str, Any] | None = None
    initial_model: InitialModelConfig | None = None


class ProjectUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    description: str | None = None
    settings_json: dict[str, Any] | None = None


def _serialize_project(p: Project) -> dict[str, Any]:
    return {
        "id": p.id,
        "name": p.name,
        "description": p.description,
        "settings_json": p.settings_json,
        "created_at": p.created_at.isoformat(),
        "updated_at": p.updated_at.isoformat(),
    }


@router.get("/projects")
async def list_projects(
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=100),
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    base = select(Project).where(Project.deleted_at.is_(None))
    total = int((await db.execute(select(func.count()).select_from(base.subquery()))).scalar_one())
    rows = (
        (
            await db.execute(
                base.order_by(Project.created_at.asc()).offset((page - 1) * size).limit(size)
            )
        )
        .scalars()
        .all()
    )
    return {
        "items": [_serialize_project(p) for p in rows],
        "total": total,
        "page": page,
        "size": size,
    }


@router.post("/projects", status_code=201)
async def create_project(
    body: ProjectCreate,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    clean_name = body.name.strip()
    if not clean_name:
        raise AppError("VALIDATION_ERROR", "项目名称为必填项，不能为空", status_code=422)
    dup = (
        await db.execute(
            select(Project).where(Project.name == clean_name, Project.deleted_at.is_(None))
        )
    ).scalar_one_or_none()
    if dup is not None:
        raise AppError("CONFLICT", f"项目名称「{body.name}」已存在", status_code=409)

    now = utc_now()
    merged = default_project_settings()
    if body.settings_json:
        merged.update(body.settings_json)
    proj = Project(
        id=new_id(),
        name=body.name.strip(),
        description=body.description.strip(),
        settings_json=merged,
        created_at=now,
        updated_at=now,
    )
    db.add(proj)

    # Optional: configure project-scoped LLM provider & bind all 4 Agent routes at creation time
    created_model_id: str | None = None
    if body.initial_model is not None:
        mc = body.initial_model
        base = mc.base_url.strip()
        is_local = any(h in base.lower() for h in ("127.0.0.1", "localhost", "10.", "192.168."))
        mp = ModelProvider(
            id=new_id(),
            project_id=proj.id,
            name=mc.name.strip(),
            provider_type="OPENAI_COMPAT",
            base_url=base,
            api_key_encrypted=encrypt_secret(mc.api_key, get_settings().aa_secret_key),
            model_name=mc.model_name.strip(),
            supports_vision=True,
            is_local=is_local,
            coord_mode=mc.coord_mode,
            input_price_per_1k=mc.input_price_per_1k,
            output_price_per_1k=mc.output_price_per_1k,
            is_coord_verified=False,
            is_enabled=True,
            created_at=now,
            updated_at=now,
        )
        db.add(mp)
        created_model_id = mp.id
        for ag_name, temp in (
            ("EXPLORER", 0.2),
            ("CODE_HEALING", 0.0),
            ("SMART_VERIFIER", 0.0),
            ("DIAGNOSTICIAN", 0.0),
        ):
            db.add(
                AgentConfig(
                    id=new_id(),
                    project_id=proj.id,
                    agent_name=ag_name,
                    primary_model_id=mp.id,
                    backup_model_id=None,
                    temperature=temp,
                    max_tokens=4096,
                    updated_at=now,
                )
            )

    await db.commit()
    out = _serialize_project(proj)
    out["initial_model_id"] = created_model_id
    return out


@router.get("/projects/{project_id}")
async def get_project(
    project_id: str,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    proj = (
        await db.execute(
            select(Project).where(Project.id == project_id, Project.deleted_at.is_(None))
        )
    ).scalar_one_or_none()
    if proj is None:
        raise AppError("NOT_FOUND", "项目不存在", status_code=404)
    return _serialize_project(proj)


@router.patch("/projects/{project_id}")
async def update_project(
    project_id: str,
    body: ProjectUpdate,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    proj = (
        await db.execute(
            select(Project).where(Project.id == project_id, Project.deleted_at.is_(None))
        )
    ).scalar_one_or_none()
    if proj is None:
        raise AppError("NOT_FOUND", "项目不存在", status_code=404)

    if body.name is not None:
        dup = (
            await db.execute(
                select(Project).where(
                    Project.name == body.name.strip(),
                    Project.id != project_id,
                    Project.deleted_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if dup is not None:
            raise AppError("CONFLICT", f"项目名称「{body.name}」已存在", status_code=409)
        proj.name = body.name.strip()
    if body.description is not None:
        proj.description = body.description.strip()
    if body.settings_json is not None:
        merged = dict(proj.settings_json or default_project_settings())
        merged.update(body.settings_json)
        proj.settings_json = merged
    proj.updated_at = utc_now()
    await db.commit()
    return _serialize_project(proj)


@router.delete("/projects/{project_id}", status_code=204)
async def delete_project(
    project_id: str,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Response:
    proj = (
        await db.execute(
            select(Project).where(Project.id == project_id, Project.deleted_at.is_(None))
        )
    ).scalar_one_or_none()
    if proj is None:
        raise AppError("NOT_FOUND", "项目不存在", status_code=404)

    total_active = int(
        (
            await db.execute(
                select(func.count()).select_from(Project).where(Project.deleted_at.is_(None))
            )
        ).scalar_one()
    )
    if total_active <= 1:
        raise AppError("CONFLICT", "平台至少保留 1 个有效项目", status_code=409)

    running = (
        await db.execute(
            select(Task).where(Task.project_id == project_id, Task.status == "RUNNING").limit(1)
        )
    ).scalar_one_or_none()
    if running is not None:
        raise AppError("PROJECT_HAS_RUNNING_TASK", "项目存在运行中任务，无法删除", status_code=409)

    now = utc_now()
    proj.deleted_at = now
    proj.updated_at = now
    await db.commit()
    return Response(status_code=204)


@router.get("/overview")
async def get_overview(
    project_id: str = Query(...),
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    devices = (await db.execute(select(Device).order_by(Device.updated_at.desc()))).scalars().all()
    workers = (await db.execute(select(Worker))).scalars().all()
    tasks = (
        (
            await db.execute(
                select(Task)
                .where(Task.project_id == project_id)
                .order_by(Task.created_at.desc())
                .limit(20)
            )
        )
        .scalars()
        .all()
    )
    pending_p0_bugs = (
        (
            await db.execute(
                select(Bug)
                .where(
                    Bug.project_id == project_id,
                    Bug.severity == "P0",
                    Bug.status == "PENDING",
                )
                .order_by(Bug.last_seen_at.desc())
                .limit(10)
            )
        )
        .scalars()
        .all()
    )
    proj_task_ids = [t.id for t in tasks]
    pending_healed = (
        (
            await db.execute(
                select(CaseRun)
                .where(
                    CaseRun.task_id.in_(proj_task_ids),
                    CaseRun.status == "HEALED_PASS",
                    CaseRun.review_status.in_(["NONE", "PENDING"]),
                )
                .limit(10)
            )
        )
        .scalars()
        .all()
        if proj_task_ids
        else []
    )

    # Last 7 finished regression tasks (Q8: excludes EXPLORE and CANCELLED)
    finished_regs = [t for t in tasks if t.type == "REGRESSION" and t.status == "FINISHED"][:7]
    trend = [
        {
            "task_id": t.id,
            "label": t.name[:16],
            "score": (t.stats_json or {}).get("score"),
            "pass_rate": (t.stats_json or {}).get("pass_rate"),
            "risk_level": (t.stats_json or {}).get("risk_level", "LOW"),
        }
        for t in reversed(finished_regs)
        if (t.stats_json or {}).get("score") is not None
    ]

    call_logs = (
        (await db.execute(select(ModelCallLog).where(ModelCallLog.project_id == project_id)))
        .scalars()
        .all()
    )
    takeover_exps = (
        (
            await db.execute(
                select(Exploration).where(
                    Exploration.project_id == project_id,
                    Exploration.status == "WAITING_TAKEOVER",
                )
            )
        )
        .scalars()
        .all()
    )
    pending_drafts = (
        (
            await db.execute(
                select(CaseDraft).where(
                    CaseDraft.project_id == project_id,
                    CaseDraft.status == "DRAFT",
                )
            )
        )
        .scalars()
        .all()
    )

    inbox_items: list[dict[str, Any]] = []
    for te in takeover_exps:
        inbox_items.append(
            {
                "kind": "TAKEOVER",
                "id": te.id,
                "title": f"探索需人工接管：{te.name}",
                "subtitle": te.takeover_reason or "遇到登录/验证码等阻塞，请前往远控处理",
            }
        )
    for b in pending_p0_bugs:
        inbox_items.append(
            {
                "kind": "P0_BUG",
                "id": b.id,
                "title": b.title,
                "subtitle": f"复现 {b.occurrence_count} 次 · {b.type}",
            }
        )
    for cr in pending_healed:
        inbox_items.append(
            {
                "kind": "HEALED_PASS",
                "id": cr.id,
                "task_id": cr.task_id,
                "title": f"用例待复核自愈 ({cr.case_id[:8]})",
                "subtitle": cr.ai_conclusion or "使用了 Tier 5 自愈定位",
            }
        )

    return {
        "project_id": project_id,
        "inbox": {
            "pending_healed": len(pending_healed),
            "pending_p0_bugs": len(pending_p0_bugs),
            "takeover_explorations": len(takeover_exps),
            "pending_drafts": len(pending_drafts),
            "items": inbox_items,
        },
        "device_summary": {
            "total": len(devices),
            "online": sum(1 for d in devices if d.status != "OFFLINE"),
            "idle": sum(1 for d in devices if d.status == "IDLE"),
            "busy": sum(1 for d in devices if d.status == "BUSY"),
            "debugging": sum(1 for d in devices if d.status == "DEBUGGING"),
            "error": sum(1 for d in devices if d.status == "ERROR"),
            "workers_online": sum(1 for w in workers if w.status == "ONLINE"),
            "workers_total": len(workers),
            "devices": [
                {
                    "id": d.id,
                    "model": (d.hardware_json or {}).get("market_name") or d.model or d.serial,
                    "model_code": d.model,
                    "soc_name": (d.hardware_json or {}).get("soc_name") or d.abi,
                    "serial": d.serial,
                    "os_version": d.os_version,
                    "abi": d.abi,
                    "status": d.status,
                    "battery": d.battery,
                }
                for d in devices
            ],
        },
        "recent_tasks": [
            {
                "id": t.id,
                "name": t.name,
                "type": t.type,
                "status": t.status,
                "stats_json": t.stats_json,
                "ai_calls": t.ai_calls,
                "trigger_type": t.trigger_type,
                "created_at": t.created_at.isoformat(),
            }
            for t in tasks[:8]
        ],
        "quality_trend": trend,
        "ai_cost_7d": {
            "calls": len(call_logs),
            "cost": round(sum(c.cost_amount for c in call_logs), 4),
        },
    }
