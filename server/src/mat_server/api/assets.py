"""Test Assets endpoints: DSL, Cases/Versions/Diff/Assets, Suites, Datasets, Accounts Pool, Env Credentials (M04 / F05)."""

from __future__ import annotations

import csv
import hashlib
import io
import json
from pathlib import Path
from typing import Any

import yaml
from fastapi import APIRouter, Depends, File, Form, Query, Response, UploadFile
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mat_server.api.deps import get_current_user
from mat_server.core.config import get_settings
from mat_server.core.errors import AppError
from mat_server.core.security import encrypt_secret
from mat_server.db.session import get_db
from mat_server.models.orm import (
    Account,
    CaseAsset,
    CaseRun,
    CaseVersion,
    Dataset,
    Device,
    EnvCredential,
    StepRun,
    Suite,
    Task,
    TaskRun,
    TestCase,
    User,
)
from mat_server.storage.local import LocalStorageBackend
from mat_shared.dsl.models import export_dsl_schema
from mat_shared.dsl.validator import validate_dsl
from mat_shared.ids import new_id, utc_now

router = APIRouter(prefix="/api/v1", tags=["assets"])


# -------------------- DSL Schema & Validation --------------------


class DSLValidateBody(BaseModel):
    project_id: str
    yaml_text: str | None = None
    dsl_json: dict[str, Any] | None = None
    case_id: str | None = None
    dataset_id: str | None = None


async def _load_validation_context(
    db: AsyncSession,
    project_id: str,
    dataset_id: str | None,
    case_id: str | None,
) -> dict[str, Any]:
    ds_cols: list[str] = []
    if dataset_id:
        ds = await db.get(Dataset, dataset_id)
        if ds and ds.deleted_at is None:
            ds_cols = list(ds.columns_json or [])

    # Build CALL_CASE reference graph for project
    cases = (
        (
            await db.execute(
                select(TestCase).where(
                    TestCase.project_id == project_id, TestCase.deleted_at.is_(None)
                )
            )
        )
        .scalars()
        .all()
    )
    known_refs: dict[str, list[str]] = {}
    for c in cases:
        ver = (
            await db.execute(
                select(CaseVersion).where(
                    CaseVersion.case_id == c.id, CaseVersion.version == c.current_version
                )
            )
        ).scalar_one_or_none()
        if ver and isinstance(ver.dsl_json, dict):
            refs: list[str] = []
            for sec in ("setup", "steps", "teardown"):
                for st in ver.dsl_json.get(sec) or []:
                    if st.get("action") == "CALL_CASE" and st.get("case_ref"):
                        refs.append(str(st["case_ref"]))
            known_refs[c.case_key] = refs

    assets: set[str] | None = None
    if case_id:
        rows = (
            (await db.execute(select(CaseAsset).where(CaseAsset.case_id == case_id)))
            .scalars()
            .all()
        )
        assets = {a.asset_name for a in rows}

    accts = (
        (
            await db.execute(
                select(Account).where(
                    Account.project_id == project_id, Account.deleted_at.is_(None)
                )
            )
        )
        .scalars()
        .all()
    )
    acct_aliases = {a.alias for a in accts}
    acct_tags = {t for a in accts for t in (a.tags_json or [])}
    return {
        "dataset_columns": ds_cols,
        "known_case_refs": known_refs,
        "available_assets": assets,
        "available_accounts": acct_aliases if accts else None,
        "available_account_tags": acct_tags if acct_tags else None,
    }


@router.get("/dsl/schema")
async def get_dsl_schema() -> dict[str, Any]:
    return export_dsl_schema()


@router.post("/dsl/validate")
async def post_dsl_validate(
    body: DSLValidateBody,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    ctx = await _load_validation_context(db, body.project_id, body.dataset_id, body.case_id)
    res = validate_dsl(yaml_text=body.yaml_text, dsl_json=body.dsl_json, **ctx)
    return res.model_dump()


# -------------------- Test Cases & Versions --------------------


class CaseCreateBody(BaseModel):
    project_id: str
    case_key: str = Field(pattern=r"^[A-Za-z0-9_]{3,64}$")
    title: str = Field(min_length=1, max_length=255)
    app_id_str: str = ""
    priority: str = "P1"
    status: str = "DRAFT"
    tags_json: list[str] = Field(default_factory=list)
    dataset_id: str | None = None
    dsl_json: dict[str, Any] | None = None
    yaml_text: str | None = None
    change_note: str = "初始版本"


class CaseUpdateBody(BaseModel):
    title: str = Field(min_length=1, max_length=255)
    app_id_str: str = ""
    priority: str = "P1"
    status: str = "ACTIVE"
    tags_json: list[str] = Field(default_factory=list)
    dataset_id: str | None = None
    dsl_json: dict[str, Any] | None = None
    yaml_text: str | None = None
    change_note: str = "编辑更新"


class CaseStatusBody(BaseModel):
    status: str = Field(pattern=r"^(DRAFT|ACTIVE|ARCHIVED)$")


class CaseRollbackBody(BaseModel):
    target_version: int = Field(ge=1)
    change_note: str = ""


def _dsl_to_yaml(dsl: dict[str, Any]) -> str:
    return yaml.safe_dump(dsl, allow_unicode=True, sort_keys=False)


def _serialize_case(
    c: TestCase,
    ver: CaseVersion | None = None,
    ds_name: str = "",
    latest_run: CaseRun | None = None,
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": c.id,
        "project_id": c.project_id,
        "case_key": c.case_key,
        "platform": c.platform,
        "app_id_str": c.app_id_str,
        "title": c.title,
        "priority": c.priority,
        "tags_json": c.tags_json,
        "status": c.status,
        "dataset_id": c.dataset_id,
        "dataset_name": ds_name,
        "current_version": c.current_version,
        "last_run_status": latest_run.status if latest_run else None,
        "last_case_run_id": latest_run.id if latest_run else None,
        "last_task_id": latest_run.task_id if latest_run else None,
        "last_run_duration_ms": latest_run.duration_ms if latest_run else None,
        "last_run_at": (
            (latest_run.finished_at or latest_run.started_at or latest_run.created_at).isoformat()
            if latest_run
            else None
        ),
        "created_at": c.created_at.isoformat(),
        "updated_at": c.updated_at.isoformat(),
    }
    if ver is not None:
        out["dsl_json"] = ver.dsl_json
        out["yaml_text"] = _dsl_to_yaml(ver.dsl_json)
        out["step_count"] = len(ver.dsl_json.get("steps") or [])
    return out


# Static routes /cases/import and /cases/export registered BEFORE /cases/{case_id} (F-09)
@router.post("/cases/import", status_code=201)
async def import_case_yaml(
    project_id: str = Form(...),
    file: UploadFile = File(...),
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    raw = (await file.read()).decode("utf-8", errors="replace")
    ctx = await _load_validation_context(db, project_id, None, None)
    val = validate_dsl(yaml_text=raw, **ctx)
    if not val.valid or not val.dsl:
        raise AppError(
            "DSL_INVALID",
            "导入的 YAML 校验失败",
            status_code=422,
            detail={"errors": [e.model_dump() for e in val.errors]},
        )
    dsl = val.dsl
    body = CaseCreateBody(
        project_id=project_id,
        case_key=str(dsl["case_id"]),
        title=str(dsl["title"]),
        app_id_str=str(dsl.get("app_id") or ""),
        priority=str(dsl.get("priority") or "P1"),
        status="DRAFT",
        tags_json=list(dsl.get("tags") or []),
        dsl_json=dsl,
        change_note="YAML 导入",
    )
    return await create_case(body, _user=_user, db=db)


@router.get("/cases/export")
async def export_cases_yaml(
    project_id: str = Query(...),
    case_ids: str = Query(default=""),
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> PlainTextResponse:
    stmt = select(TestCase).where(TestCase.project_id == project_id, TestCase.deleted_at.is_(None))
    if case_ids.strip():
        ids = [x.strip() for x in case_ids.split(",") if x.strip()]
        stmt = stmt.where(TestCase.id.in_(ids))
    cases = (await db.execute(stmt.order_by(TestCase.case_key.asc()))).scalars().all()
    docs: list[str] = []
    for c in cases:
        ver = (
            await db.execute(
                select(CaseVersion).where(
                    CaseVersion.case_id == c.id, CaseVersion.version == c.current_version
                )
            )
        ).scalar_one_or_none()
        if ver:
            docs.append(_dsl_to_yaml(ver.dsl_json).strip())
    return PlainTextResponse("\n---\n".join(docs), media_type="text/yaml")


@router.get("/cases")
async def list_cases(
    project_id: str = Query(...),
    status: str = Query(default=""),
    priority: str = Query(default=""),
    q: str = Query(default=""),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=100),
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(TestCase).where(TestCase.project_id == project_id, TestCase.deleted_at.is_(None))
    if status:
        stmt = stmt.where(TestCase.status == status)
    if priority:
        stmt = stmt.where(TestCase.priority == priority)
    rows = (await db.execute(stmt.order_by(TestCase.updated_at.desc()))).scalars().all()
    if q.strip():
        ql = q.strip().lower()
        rows = [
            c
            for c in rows
            if ql in c.case_key.lower()
            or ql in c.title.lower()
            or any(ql in t.lower() for t in (c.tags_json or []))
        ]
    total = len(rows)
    sliced = rows[(page - 1) * size : page * size]

    ds_map = {
        d.id: d.name
        for d in (await db.execute(select(Dataset).where(Dataset.project_id == project_id)))
        .scalars()
        .all()
    }
    # Batch fetch latest CaseRun per case_id in 1 single query (no N+1)
    sliced_ids = [c.id for c in sliced]
    latest_run_map: dict[str, CaseRun] = {}
    if sliced_ids:
        recent_runs = (
            (
                await db.execute(
                    select(CaseRun)
                    .where(CaseRun.case_id.in_(sliced_ids))
                    .order_by(CaseRun.created_at.desc())
                )
            )
            .scalars()
            .all()
        )
        for cr in recent_runs:
            if cr.case_id not in latest_run_map:
                latest_run_map[cr.case_id] = cr

    items = []
    for c in sliced:
        ver = (
            await db.execute(
                select(CaseVersion).where(
                    CaseVersion.case_id == c.id, CaseVersion.version == c.current_version
                )
            )
        ).scalar_one_or_none()
        items.append(
            _serialize_case(c, ver, ds_map.get(c.dataset_id or "", ""), latest_run_map.get(c.id))
        )
    return {"items": items, "total": total, "page": page, "size": size}


@router.post("/cases", status_code=201)
async def create_case(
    body: CaseCreateBody,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    dup = (
        await db.execute(
            select(TestCase).where(
                TestCase.project_id == body.project_id,
                TestCase.case_key == body.case_key,
                TestCase.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if dup is not None:
        raise AppError("CONFLICT", f"用例编号「{body.case_key}」已存在", status_code=409)

    ctx = await _load_validation_context(db, body.project_id, body.dataset_id, None)
    val = validate_dsl(yaml_text=body.yaml_text, dsl_json=body.dsl_json, **ctx)
    if not val.valid or not val.dsl:
        raise AppError(
            "DSL_INVALID",
            "用例 DSL 校验失败",
            status_code=422,
            detail={"errors": [e.model_dump() for e in val.errors]},
        )

    now = utc_now()
    case_id = new_id()
    c = TestCase(
        id=case_id,
        project_id=body.project_id,
        case_key=body.case_key,
        platform="ANDROID",
        app_id_str=body.app_id_str or str(val.dsl.get("app_id") or ""),
        title=body.title,
        priority=body.priority,
        tags_json=body.tags_json,
        status=body.status,
        dataset_id=body.dataset_id,
        current_version=1,
        created_at=now,
        updated_at=now,
    )
    ver = CaseVersion(
        id=new_id(),
        case_id=case_id,
        version=1,
        dsl_json=val.dsl,
        change_note=body.change_note,
        source_type="MANUAL",
        created_at=now,
    )
    db.add(c)
    db.add(ver)
    await db.commit()
    return _serialize_case(c, ver)


@router.get("/cases/{case_id}")
async def get_case(
    case_id: str,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    c = await db.get(TestCase, case_id)
    if c is None or c.deleted_at is not None:
        raise AppError("NOT_FOUND", "用例不存在", status_code=404)
    ver = (
        await db.execute(
            select(CaseVersion).where(
                CaseVersion.case_id == c.id, CaseVersion.version == c.current_version
            )
        )
    ).scalar_one_or_none()
    latest_run = (
        await db.execute(
            select(CaseRun)
            .where(CaseRun.case_id == c.id)
            .order_by(CaseRun.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    return _serialize_case(c, ver, latest_run=latest_run)


class CaseDebugRunBody(BaseModel):
    device_id: str
    package_id: str | None = None
    install_strategy: str = Field(
        default="LAUNCH_ONLY",
        pattern=r"^(CLEAN_INSTALL|UPGRADE_INSTALL|LAUNCH_ONLY)$",
    )


@router.get("/cases/{case_id}/latest-run")
async def get_case_latest_run(
    case_id: str,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Req 3: Return latest CaseRun + step screenshots + correlated execution logs for a TestCase."""
    from mat_server.services.log_service import fetch_correlated_logs

    c = await db.get(TestCase, case_id)
    if c is None or c.deleted_at is not None:
        raise AppError("NOT_FOUND", "用例不存在", status_code=404)

    cr = (
        await db.execute(
            select(CaseRun)
            .where(CaseRun.case_id == c.id)
            .order_by(CaseRun.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if cr is None:
        return {"has_run": False, "case_id": c.id, "case_run": None, "steps": [], "logs": []}

    settings = get_settings()
    storage = LocalStorageBackend(settings.data_dir_resolved)
    steps = (
        (
            await db.execute(
                select(StepRun)
                .where(StepRun.case_run_id == cr.id)
                .order_by(StepRun.step_order.asc())
            )
        )
        .scalars()
        .all()
    )
    logs, _ = await fetch_correlated_logs(db, case_run_id=cr.id, size=200, newest_first=False)
    dev = await db.get(Device, cr.device_id)
    task = await db.get(Task, cr.task_id)
    return {
        "has_run": True,
        "case_id": c.id,
        "case_run": {
            "id": cr.id,
            "task_id": cr.task_id,
            "task_name": task.name if task else "",
            "trigger_type": task.trigger_type if task else "MANUAL",
            "device_id": cr.device_id,
            "device_model": (dev.hardware_json or {}).get("market_name")
            or (dev.model if dev else ""),
            "status": cr.status,
            "category": cr.category,
            "ai_conclusion": cr.ai_conclusion,
            "duration_ms": cr.duration_ms,
            "started_at": cr.started_at.isoformat() if cr.started_at else None,
            "finished_at": cr.finished_at.isoformat() if cr.finished_at else None,
        },
        "steps": [
            {
                "id": s.id,
                "step_order": s.step_order,
                "step_id": s.step_id,
                "action": s.action,
                "desc_text": s.desc_text,
                "status": s.status,
                "locator_tier": s.locator_tier,
                "locator_used": s.locator_used,
                "warnings_json": s.warnings_json,
                "l1_signals_json": s.l1_signals_json,
                "duration_ms": s.duration_ms,
                "screenshot_before_url": storage.url(
                    s.screenshot_before_path, settings.aa_secret_key
                )
                if s.screenshot_before_path
                else "",
                "screenshot_after_url": storage.url(s.screenshot_after_path, settings.aa_secret_key)
                if s.screenshot_after_path
                else "",
                "som_image_url": storage.url(s.som_image_path, settings.aa_secret_key)
                if s.som_image_path
                else "",
            }
            for s in steps
        ],
        "logs": logs,
    }


@router.post("/cases/{case_id}/debug-run", status_code=201)
async def debug_run_case(
    case_id: str,
    body: CaseDebugRunBody,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Req 3: Dispatch single-case DEBUG run so latest execution result, screenshots & logs update automatically."""
    from mat_server.services.log_service import emit_exec_log
    from mat_server.services.task_orchestrator import dispatch_pending_for_device

    c = await db.get(TestCase, case_id)
    if c is None or c.deleted_at is not None:
        raise AppError("NOT_FOUND", "用例不存在", status_code=404)
    dev = await db.get(Device, body.device_id)
    if dev is None:
        raise AppError("NOT_FOUND", "目标设备不存在", status_code=404)

    now = utc_now()
    source_type = "REPO" if body.package_id else "INSTALLED"
    task = Task(
        id=new_id(),
        project_id=c.project_id,
        name=f"[调试] {c.case_key} {c.title}"[:120],
        type="REGRESSION",
        source_type=source_type,
        package_id=body.package_id,
        installed_app_id=c.app_id_str if not body.package_id else "",
        install_strategy=body.install_strategy,
        grant_permissions=True,
        case_ids_json=[c.id],
        status="PENDING",
        stats_json={},
        trigger_type="DEBUG",
        created_by=user.id,
        created_at=now,
        updated_at=now,
    )
    db.add(task)
    tr = TaskRun(
        id=new_id(),
        task_id=task.id,
        device_id=dev.id,
        status="PENDING",
        enqueued_at=now,
        created_at=now,
    )
    db.add(tr)
    cr = CaseRun(
        id=new_id(),
        task_id=task.id,
        task_run_id=tr.id,
        device_id=dev.id,
        case_id=c.id,
        case_version=c.current_version,
        status="QUEUED",
        created_at=now,
    )
    db.add(cr)
    await db.commit()
    await emit_exec_log(
        module="CASE",
        event_code="CASE_DEBUG_RUN_CREATED",
        message=f"发起用例单条调试：{c.case_key}（设备 {dev.model}）",
        detail={"case_id": c.id, "case_key": c.case_key, "device_id": dev.id, "task_id": task.id},
        project_id=c.project_id,
        task_id=task.id,
        task_run_id=tr.id,
        case_run_id=cr.id,
        device_id=dev.id,
    )
    await dispatch_pending_for_device(dev.id)
    return {"task_id": task.id, "task_run_id": tr.id, "case_run_id": cr.id, "status": "DISPATCHED"}


@router.put("/cases/{case_id}")
async def update_case(
    case_id: str,
    body: CaseUpdateBody,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    c = await db.get(TestCase, case_id)
    if c is None or c.deleted_at is not None:
        raise AppError("NOT_FOUND", "用例不存在", status_code=404)

    ctx = await _load_validation_context(db, c.project_id, body.dataset_id, c.id)
    val = validate_dsl(yaml_text=body.yaml_text, dsl_json=body.dsl_json, **ctx)
    if not val.valid or not val.dsl:
        raise AppError(
            "DSL_INVALID",
            "用例 DSL 校验失败，未覆盖原版本",
            status_code=422,
            detail={"errors": [e.model_dump() for e in val.errors]},
        )

    now = utc_now()
    next_ver_num = c.current_version + 1
    c.title = body.title
    c.app_id_str = body.app_id_str or str(val.dsl.get("app_id") or c.app_id_str)
    c.priority = body.priority
    c.status = body.status
    c.tags_json = body.tags_json
    c.dataset_id = body.dataset_id
    c.current_version = next_ver_num
    c.updated_at = now

    ver = CaseVersion(
        id=new_id(),
        case_id=c.id,
        version=next_ver_num,
        dsl_json=val.dsl,
        change_note=body.change_note,
        source_type="MANUAL",
        created_at=now,
    )
    db.add(ver)

    # Bind any staged case_assets (case_version_id IS NULL) to this new version (F-04)
    staged = (
        (
            await db.execute(
                select(CaseAsset).where(
                    CaseAsset.case_id == c.id, CaseAsset.case_version_id.is_(None)
                )
            )
        )
        .scalars()
        .all()
    )
    for asset in staged:
        asset.case_version_id = ver.id

    await db.commit()
    return _serialize_case(c, ver)


@router.patch("/cases/{case_id}/status")
async def patch_case_status(
    case_id: str,
    body: CaseStatusBody,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """F-05: Lightweight status transition without bumping version."""
    c = await db.get(TestCase, case_id)
    if c is None or c.deleted_at is not None:
        raise AppError("NOT_FOUND", "用例不存在", status_code=404)
    c.status = body.status
    c.updated_at = utc_now()
    await db.commit()
    return _serialize_case(c)


@router.delete("/cases/{case_id}", status_code=204)
async def delete_case(
    case_id: str,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """R1 locked: Reject deletion with 409 CASE_REFERENCED if referenced by active Suite or CALL_CASE."""
    c = await db.get(TestCase, case_id)
    if c is None or c.deleted_at is not None:
        raise AppError("NOT_FOUND", "用例不存在", status_code=404)

    suites = (
        (
            await db.execute(
                select(Suite).where(Suite.project_id == c.project_id, Suite.deleted_at.is_(None))
            )
        )
        .scalars()
        .all()
    )
    ref_suites = [
        {"id": s.id, "name": s.name}
        for s in suites
        if c.id in (s.case_ids_json or []) or s.setup_case_id == c.id
    ]

    other_cases = (
        (
            await db.execute(
                select(TestCase).where(
                    TestCase.project_id == c.project_id,
                    TestCase.id != c.id,
                    TestCase.deleted_at.is_(None),
                )
            )
        )
        .scalars()
        .all()
    )
    ref_cases: list[dict[str, str]] = []
    for oc in other_cases:
        ov = (
            await db.execute(
                select(CaseVersion).where(
                    CaseVersion.case_id == oc.id, CaseVersion.version == oc.current_version
                )
            )
        ).scalar_one_or_none()
        if ov and isinstance(ov.dsl_json, dict):
            all_st = [
                *(ov.dsl_json.get("setup") or []),
                *(ov.dsl_json.get("steps") or []),
                *(ov.dsl_json.get("teardown") or []),
            ]
            if any(
                s.get("action") == "CALL_CASE" and s.get("case_ref") == c.case_key for s in all_st
            ):
                ref_cases.append({"id": oc.id, "case_key": oc.case_key, "title": oc.title})

    if ref_suites or ref_cases:
        raise AppError(
            "CASE_REFERENCED",
            "该用例仍被有效套件或其他用例 CALL_CASE 引用，禁止删除（请先移出或改用归档）",
            status_code=409,
            detail={"suites": ref_suites, "cases": ref_cases},
        )

    now = utc_now()
    c.deleted_at = now
    c.updated_at = now
    await db.commit()
    return Response(status_code=204)


@router.get("/cases/{case_id}/versions")
async def list_case_versions(
    case_id: str,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    rows = (
        (
            await db.execute(
                select(CaseVersion)
                .where(CaseVersion.case_id == case_id)
                .order_by(CaseVersion.version.desc())
            )
        )
        .scalars()
        .all()
    )
    items = [
        {
            "id": v.id,
            "version": v.version,
            "change_note": v.change_note,
            "source_type": v.source_type,
            "created_at": v.created_at.isoformat(),
        }
        for v in rows
    ]
    return {"items": items, "total": len(items)}


@router.get("/cases/{case_id}/versions/diff")
async def diff_case_versions(
    case_id: str,
    from_version: int = Query(..., ge=1),
    to_version: int = Query(..., ge=1),
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    v_from = (
        await db.execute(
            select(CaseVersion).where(
                CaseVersion.case_id == case_id, CaseVersion.version == from_version
            )
        )
    ).scalar_one_or_none()
    v_to = (
        await db.execute(
            select(CaseVersion).where(
                CaseVersion.case_id == case_id, CaseVersion.version == to_version
            )
        )
    ).scalar_one_or_none()
    if not v_from or not v_to:
        raise AppError("NOT_FOUND", "指定对比的版本不存在", status_code=404)
    import difflib

    from_yaml = _dsl_to_yaml(v_from.dsl_json)
    to_yaml = _dsl_to_yaml(v_to.dsl_json)
    unified = "".join(
        difflib.unified_diff(
            from_yaml.splitlines(keepends=True),
            to_yaml.splitlines(keepends=True),
            fromfile=f"v{from_version}",
            tofile=f"v{to_version}",
        )
    )
    return {
        "from_version": from_version,
        "to_version": to_version,
        "from_yaml": from_yaml,
        "to_yaml": to_yaml,
        "unified_diff": unified,
        "from_dsl": v_from.dsl_json,
        "to_dsl": v_to.dsl_json,
    }


@router.post("/cases/{case_id}/rollback")
async def rollback_case_version(
    case_id: str,
    body: CaseRollbackBody,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    c = await db.get(TestCase, case_id)
    if c is None or c.deleted_at is not None:
        raise AppError("NOT_FOUND", "用例不存在", status_code=404)
    target = (
        await db.execute(
            select(CaseVersion).where(
                CaseVersion.case_id == case_id, CaseVersion.version == body.target_version
            )
        )
    ).scalar_one_or_none()
    if target is None:
        raise AppError("NOT_FOUND", "目标历史版本不存在", status_code=404)

    now = utc_now()
    next_ver = c.current_version + 1
    c.current_version = next_ver
    c.updated_at = now
    new_ver = CaseVersion(
        id=new_id(),
        case_id=c.id,
        version=next_ver,
        dsl_json=target.dsl_json,
        change_note=body.change_note or f"回滚自 v{target.version}",
        source_type="ROLLBACK",
        created_at=now,
    )
    db.add(new_ver)
    await db.commit()
    return _serialize_case(c, new_ver)


@router.post("/cases/{case_id}/assets", status_code=201)
async def upload_case_asset(
    case_id: str,
    asset_name: str = Form(...),
    recorded_bounds_json: str = Form(default="{}"),
    file: UploadFile = File(...),
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    c = await db.get(TestCase, case_id)
    if c is None or c.deleted_at is not None:
        raise AppError("NOT_FOUND", "用例不存在", status_code=404)

    raw = await file.read()
    sha = hashlib.sha256(raw).hexdigest()
    settings = get_settings()
    storage = LocalStorageBackend(settings.data_dir_resolved)
    ext = Path(file.filename or "crop.webp").suffix or ".webp"
    rel = storage.put(f"case_assets/{c.id}/{sha[:16]}{ext}", raw)
    bounds = json.loads(recorded_bounds_json) if recorded_bounds_json else None

    asset = CaseAsset(
        id=new_id(),
        case_id=c.id,
        case_version_id=None,
        asset_name=asset_name,
        file_path=rel,
        sha256=sha,
        recorded_bounds_json=bounds,
        created_at=utc_now(),
    )
    db.add(asset)
    await db.commit()
    return {
        "id": asset.id,
        "asset_name": asset.asset_name,
        "file_path": asset.file_path,
        "preview_url": storage.url(rel, settings.aa_secret_key),
    }


# -------------------- Suites (Q5 single setup_case_id) --------------------


class SuiteBody(BaseModel):
    project_id: str
    name: str = Field(min_length=1, max_length=128)
    description: str = ""
    case_ids_json: list[str] = Field(default_factory=list)
    variables_json: dict[str, Any] = Field(default_factory=dict)
    setup_case_id: str | None = None
    fail_strategy: str = Field(default="CONTINUE", pattern=r"^(CONTINUE|STOP)$")


def _serialize_suite(s: Suite) -> dict[str, Any]:
    return {
        "id": s.id,
        "project_id": s.project_id,
        "name": s.name,
        "description": s.description,
        "case_ids_json": s.case_ids_json,
        "variables_json": s.variables_json,
        "setup_case_id": s.setup_case_id,
        "fail_strategy": s.fail_strategy,
        "created_at": s.created_at.isoformat(),
        "updated_at": s.updated_at.isoformat(),
    }


@router.get("/suites")
async def list_suites(
    project_id: str = Query(...),
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    rows = (
        (
            await db.execute(
                select(Suite)
                .where(Suite.project_id == project_id, Suite.deleted_at.is_(None))
                .order_by(Suite.updated_at.desc())
            )
        )
        .scalars()
        .all()
    )
    return {"items": [_serialize_suite(s) for s in rows], "total": len(rows)}


@router.post("/suites", status_code=201)
async def create_suite(
    body: SuiteBody,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    now = utc_now()
    s = Suite(
        id=new_id(),
        project_id=body.project_id,
        name=body.name.strip(),
        description=body.description.strip(),
        case_ids_json=body.case_ids_json,
        variables_json=body.variables_json,
        setup_case_id=body.setup_case_id or None,
        fail_strategy=body.fail_strategy,
        created_at=now,
        updated_at=now,
    )
    db.add(s)
    await db.commit()
    return _serialize_suite(s)


@router.put("/suites/{suite_id}")
async def update_suite(
    suite_id: str,
    body: SuiteBody,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    s = await db.get(Suite, suite_id)
    if s is None or s.deleted_at is not None:
        raise AppError("NOT_FOUND", "测试套件不存在", status_code=404)
    s.name = body.name.strip()
    s.description = body.description.strip()
    s.case_ids_json = body.case_ids_json
    s.variables_json = body.variables_json
    s.setup_case_id = body.setup_case_id or None
    s.fail_strategy = body.fail_strategy
    s.updated_at = utc_now()
    await db.commit()
    return _serialize_suite(s)


@router.delete("/suites/{suite_id}", status_code=204)
async def delete_suite(
    suite_id: str,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Response:
    s = await db.get(Suite, suite_id)
    if s is None or s.deleted_at is not None:
        raise AppError("NOT_FOUND", "测试套件不存在", status_code=404)
    now = utc_now()
    s.deleted_at = now
    s.updated_at = now
    await db.commit()
    return Response(status_code=204)


# -------------------- Datasets --------------------


class DatasetImportBody(BaseModel):
    project_id: str
    name: str = Field(min_length=1, max_length=128)
    format: str = Field(default="csv", pattern=r"^(csv|json)$")
    content: str


def _serialize_dataset(d: Dataset) -> dict[str, Any]:
    return {
        "id": d.id,
        "project_id": d.project_id,
        "name": d.name,
        "columns_json": d.columns_json,
        "rows_json": d.rows_json,
        "row_count": d.row_count,
        "created_at": d.created_at.isoformat(),
        "updated_at": d.updated_at.isoformat(),
    }


@router.get("/datasets")
async def list_datasets(
    project_id: str = Query(...),
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    rows = (
        (
            await db.execute(
                select(Dataset)
                .where(Dataset.project_id == project_id, Dataset.deleted_at.is_(None))
                .order_by(Dataset.updated_at.desc())
            )
        )
        .scalars()
        .all()
    )
    return {"items": [_serialize_dataset(d) for d in rows], "total": len(rows)}


@router.post("/datasets/import", status_code=201)
async def import_dataset(
    body: DatasetImportBody,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    cols: list[str] = []
    rows: list[dict[str, Any]] = []
    if body.format == "json":
        parsed = json.loads(body.content)
        if not isinstance(parsed, list) or not parsed or not isinstance(parsed[0], dict):
            raise AppError("BAD_REQUEST", "JSON 数据集必须是非空对象数组", status_code=400)
        cols = list(parsed[0].keys())
        rows = parsed
    else:
        reader = csv.DictReader(io.StringIO(body.content.strip()))
        cols = [c.strip() for c in (reader.fieldnames or []) if c and c.strip()]
        if not cols:
            raise AppError("BAD_REQUEST", "CSV 缺少表头列名", status_code=400)
        rows = [{k.strip(): (v or "").strip() for k, v in r.items() if k} for r in reader]

    now = utc_now()
    ds = Dataset(
        id=new_id(),
        project_id=body.project_id,
        name=body.name.strip(),
        columns_json=cols,
        rows_json=rows,
        row_count=len(rows),
        created_at=now,
        updated_at=now,
    )
    db.add(ds)
    await db.commit()
    return _serialize_dataset(ds)


@router.delete("/datasets/{dataset_id}", status_code=204)
async def delete_dataset(
    dataset_id: str,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Response:
    ds = await db.get(Dataset, dataset_id)
    if ds is None or ds.deleted_at is not None:
        raise AppError("NOT_FOUND", "数据集不存在", status_code=404)
    now = utc_now()
    ds.deleted_at = now
    ds.updated_at = now
    await db.commit()
    return Response(status_code=204)


# -------------------- Accounts Vault & Dynamic Pool (Q2) --------------------


class AccountCreateBody(BaseModel):
    project_id: str
    alias: str = Field(pattern=r"^[A-Za-z0-9_]{2,64}$")
    username: str = Field(min_length=1, max_length=128)
    secret: str = Field(min_length=1)
    extra_json: dict[str, Any] = Field(default_factory=dict)
    tags_json: list[str] = Field(default_factory=list)


class AccountPatchBody(BaseModel):
    username: str | None = None
    secret: str | None = None
    extra_json: dict[str, Any] | None = None
    tags_json: list[str] | None = None


def _serialize_account(a: Account) -> dict[str, Any]:
    return {
        "id": a.id,
        "project_id": a.project_id,
        "alias": a.alias,
        "username": a.username,
        "password_masked": "******",
        "has_secret": bool(a.secret_encrypted),
        "has_extra": bool(a.extra_encrypted),
        "tags_json": a.tags_json,
        "occupied_by_task_run_id": a.occupied_by_task_run_id,
        "occupied_at": a.occupied_at.isoformat() if a.occupied_at else None,
        "created_at": a.created_at.isoformat(),
    }


@router.get("/accounts")
async def list_accounts(
    project_id: str = Query(...),
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    rows = (
        (
            await db.execute(
                select(Account)
                .where(Account.project_id == project_id, Account.deleted_at.is_(None))
                .order_by(Account.alias.asc())
            )
        )
        .scalars()
        .all()
    )
    pool_stats: dict[str, dict[str, int]] = {}
    for a in rows:
        for tg in a.tags_json or []:
            st = pool_stats.setdefault(tg, {"total": 0, "idle": 0})
            st["total"] += 1
            if not a.occupied_by_task_run_id:
                st["idle"] += 1
    return {
        "items": [_serialize_account(a) for a in rows],
        "total": len(rows),
        "pool_stats": pool_stats,
    }


@router.post("/accounts", status_code=201)
async def create_account(
    body: AccountCreateBody,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    dup = (
        await db.execute(
            select(Account).where(
                Account.project_id == body.project_id,
                Account.alias == body.alias,
                Account.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if dup is not None:
        raise AppError("CONFLICT", f"账号别名「{body.alias}」已存在", status_code=409)

    secret_key = get_settings().aa_secret_key
    now = utc_now()
    acct = Account(
        id=new_id(),
        project_id=body.project_id,
        alias=body.alias,
        username=body.username.strip(),
        secret_encrypted=encrypt_secret(body.secret, secret_key),
        extra_encrypted=(
            encrypt_secret(json.dumps(body.extra_json, ensure_ascii=False), secret_key)
            if body.extra_json
            else ""
        ),
        tags_json=body.tags_json,
        created_at=now,
        updated_at=now,
    )
    db.add(acct)
    await db.commit()
    return _serialize_account(acct)


@router.patch("/accounts/{account_id}")
async def patch_account(
    account_id: str,
    body: AccountPatchBody,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    acct = await db.get(Account, account_id)
    if acct is None or acct.deleted_at is not None:
        raise AppError("NOT_FOUND", "账号不存在", status_code=404)
    secret_key = get_settings().aa_secret_key
    if body.username is not None:
        acct.username = body.username.strip()
    if body.secret:
        acct.secret_encrypted = encrypt_secret(body.secret, secret_key)
    if body.extra_json is not None:
        acct.extra_encrypted = (
            encrypt_secret(json.dumps(body.extra_json, ensure_ascii=False), secret_key)
            if body.extra_json
            else ""
        )
    if body.tags_json is not None:
        acct.tags_json = body.tags_json
    acct.updated_at = utc_now()
    await db.commit()
    return _serialize_account(acct)


@router.post("/accounts/{account_id}/release")
async def release_account_lock(
    account_id: str,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    acct = await db.get(Account, account_id)
    if acct is None or acct.deleted_at is not None:
        raise AppError("NOT_FOUND", "账号不存在", status_code=404)
    acct.occupied_by_task_run_id = None
    acct.occupied_at = None
    acct.updated_at = utc_now()
    await db.commit()
    return _serialize_account(acct)


@router.delete("/accounts/{account_id}", status_code=204)
async def delete_account(
    account_id: str,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Response:
    acct = await db.get(Account, account_id)
    if acct is None or acct.deleted_at is not None:
        raise AppError("NOT_FOUND", "账号不存在", status_code=404)
    if acct.occupied_by_task_run_id:
        raise AppError("ACCOUNT_OCCUPIED", "账号正被执行中任务占用，禁止删除", status_code=409)
    now = utc_now()
    acct.deleted_at = now
    acct.updated_at = now
    await db.commit()
    return Response(status_code=204)


# -------------------- Env Credentials: Whitelist & Fixed Captcha (Q9 / D4 / A4) --------------------


class EnvCredCreateBody(BaseModel):
    project_id: str
    name: str = Field(min_length=1, max_length=128)
    whitelist_account: str = Field(min_length=1, max_length=128)
    fixed_captcha: str = ""
    note: str = ""


class EnvCredPatchBody(BaseModel):
    name: str | None = None
    whitelist_account: str | None = None
    fixed_captcha: str | None = None
    note: str | None = None


def _serialize_env_cred(ec: EnvCredential) -> dict[str, Any]:
    return {
        "id": ec.id,
        "project_id": ec.project_id,
        "name": ec.name,
        "whitelist_account": ec.whitelist_account,
        "fixed_captcha_masked": "******" if ec.fixed_captcha_encrypted else "",
        "has_captcha": bool(ec.fixed_captcha_encrypted),
        "note": ec.note,
        "created_at": ec.created_at.isoformat(),
    }


@router.get("/env-credentials")
async def list_env_credentials(
    project_id: str = Query(...),
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    rows = (
        (
            await db.execute(
                select(EnvCredential)
                .where(EnvCredential.project_id == project_id, EnvCredential.deleted_at.is_(None))
                .order_by(EnvCredential.created_at.desc())
            )
        )
        .scalars()
        .all()
    )
    return {"items": [_serialize_env_cred(r) for r in rows], "total": len(rows)}


@router.post("/env-credentials", status_code=201)
async def create_env_credential(
    body: EnvCredCreateBody,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    now = utc_now()
    ec = EnvCredential(
        id=new_id(),
        project_id=body.project_id,
        name=body.name.strip(),
        whitelist_account=body.whitelist_account.strip(),
        fixed_captcha_encrypted=(
            encrypt_secret(body.fixed_captcha.strip(), get_settings().aa_secret_key)
            if body.fixed_captcha.strip()
            else ""
        ),
        note=body.note.strip(),
        created_at=now,
        updated_at=now,
    )
    db.add(ec)
    await db.commit()
    return _serialize_env_cred(ec)


@router.patch("/env-credentials/{cred_id}")
async def patch_env_credential(
    cred_id: str,
    body: EnvCredPatchBody,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    ec = await db.get(EnvCredential, cred_id)
    if ec is None or ec.deleted_at is not None:
        raise AppError("NOT_FOUND", "环境凭证不存在", status_code=404)
    if body.name is not None:
        ec.name = body.name.strip()
    if body.whitelist_account is not None:
        ec.whitelist_account = body.whitelist_account.strip()
    if body.fixed_captcha:
        ec.fixed_captcha_encrypted = encrypt_secret(
            body.fixed_captcha.strip(), get_settings().aa_secret_key
        )
    if body.note is not None:
        ec.note = body.note.strip()
    ec.updated_at = utc_now()
    await db.commit()
    return _serialize_env_cred(ec)


@router.delete("/env-credentials/{cred_id}", status_code=204)
async def delete_env_credential(
    cred_id: str,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Response:
    ec = await db.get(EnvCredential, cred_id)
    if ec is None or ec.deleted_at is not None:
        raise AppError("NOT_FOUND", "环境凭证不存在", status_code=404)
    now = utc_now()
    ec.deleted_at = now
    ec.updated_at = now
    await db.commit()
    return Response(status_code=204)
