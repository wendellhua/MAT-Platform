"""Tasks, TaskRuns, CaseRuns, Matrix (Q7 folded), StepRuns, Logcat Window & Attribution endpoints (M05 / M10 / F08 / F09)."""

from __future__ import annotations

import gzip
import re
import zipfile
from datetime import datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from mat_server.api.deps import get_current_user
from mat_server.core.config import get_settings
from mat_server.core.errors import AppError
from mat_server.db.session import get_db
from mat_server.models.orm import (
    CaseRun,
    Dataset,
    Device,
    StepRun,
    Suite,
    Task,
    TaskRun,
    TestCase,
    User,
)
from mat_server.services.hub import hub
from mat_server.services.task_orchestrator import (
    _recompute_task_summary,
    dispatch_pending_for_device,
    release_task_run_resources,
)
from mat_server.storage.local import LocalStorageBackend
from mat_shared.ids import new_id, utc_now

router = APIRouter(prefix="/api/v1", tags=["tasks"])
_LOGCAT_TS_RE = re.compile(r"^(\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2}\.\d{3})")


class TaskCreateBody(BaseModel):
    project_id: str
    name: str = Field(min_length=1, max_length=191)
    type: str = Field(default="REGRESSION", pattern=r"^(REGRESSION|EXPLORE)$")
    source_type: str = Field(default="REPO", pattern=r"^(REPO|URL|INSTALLED)$")
    package_id: str | None = None
    package_url: str | None = None
    installed_app_id: str = ""
    installed_activity: str = ""
    install_strategy: str = Field(
        default="CLEAN_INSTALL", pattern=r"^(CLEAN_INSTALL|UPGRADE_INSTALL|LAUNCH_ONLY)$"
    )
    grant_permissions: bool = True
    suite_id: str | None = None
    case_ids_json: list[str] = Field(default_factory=list)
    env_credential_id: str | None = None
    explore_config_json: dict[str, Any] | None = None
    device_ids: list[str] = Field(min_length=1)
    options_json: dict[str, Any] = Field(default_factory=dict)


class CategoryUpdateBody(BaseModel):
    category: str = Field(pattern=r"^(PRODUCT_BUG|ENV_ISSUE|SCRIPT_OUTDATED|DATA_ISSUE|UNKNOWN)$")
    note: str = ""


def _serialize_task(t: Task) -> dict[str, Any]:
    return {
        "id": t.id,
        "project_id": t.project_id,
        "name": t.name,
        "type": t.type,
        "source_type": t.source_type,
        "package_id": t.package_id,
        "installed_app_id": t.installed_app_id,
        "installed_activity": t.installed_activity,
        "install_strategy": t.install_strategy,
        "grant_permissions": t.grant_permissions,
        "suite_id": t.suite_id,
        "case_ids_json": t.case_ids_json,
        "env_credential_id": t.env_credential_id,
        "explore_config_json": t.explore_config_json,
        "options_json": t.options_json,
        "status": t.status,
        "stats_json": t.stats_json,
        "summary_json": t.summary_json,
        "ai_calls": t.ai_calls,
        "token_total": t.token_total,
        "cost_total": t.cost_total,
        "trigger_type": t.trigger_type,
        "started_at": t.started_at.isoformat() if t.started_at else None,
        "finished_at": t.finished_at.isoformat() if t.finished_at else None,
        "created_at": t.created_at.isoformat(),
    }


def _format_device_display(d: Device | None) -> str:
    if d is None:
        return ""
    hw = d.hardware_json or {}
    title = str(hw.get("market_name") or d.model or d.serial)
    parts: list[str] = []
    if hw.get("soc_name"):
        parts.append(str(hw["soc_name"]))
    if hw.get("ram_gb"):
        parts.append(f"{hw['ram_gb']}GB")
    if d.os_version:
        parts.append(d.os_version)
    return f"{title} · {' · '.join(parts)}" if parts else title


def _serialize_case_run(
    cr: CaseRun, case_key: str = "", case_title: str = "", dev_model: str = ""
) -> dict[str, Any]:
    return {
        "id": cr.id,
        "task_id": cr.task_id,
        "task_run_id": cr.task_run_id,
        "device_id": cr.device_id,
        "device_model": dev_model,
        "case_id": cr.case_id,
        "case_key": case_key,
        "case_title": case_title,
        "case_version": cr.case_version,
        "is_suite_setup": cr.is_suite_setup,
        "data_row_index": cr.data_row_index,
        "data_row_json": cr.data_row_json,
        "status": cr.status,
        "is_flaky": cr.is_flaky,
        "category": cr.category,
        "category_source": cr.category_source,
        "category_history_json": cr.category_history_json,
        "ai_conclusion": cr.ai_conclusion,
        "ai_suggestion": cr.ai_suggestion,
        "review_status": cr.review_status,
        "cancelled_at_step_id": cr.cancelled_at_step_id,
        "duration_ms": cr.duration_ms,
        "started_at": cr.started_at.isoformat() if cr.started_at else None,
        "finished_at": cr.finished_at.isoformat() if cr.finished_at else None,
    }


@router.get("/tasks")
async def list_tasks(
    project_id: str = Query(...),
    type: str = Query(default=""),
    status: str = Query(default=""),
    q: str = Query(default=""),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=100),
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(Task).where(Task.project_id == project_id)
    if type:
        stmt = stmt.where(Task.type == type)
    if status:
        stmt = stmt.where(Task.status == status)
    rows = (await db.execute(stmt.order_by(Task.created_at.desc()))).scalars().all()
    if q.strip():
        ql = q.strip().lower()
        rows = [t for t in rows if ql in t.name.lower()]
    total = len(rows)
    sliced = rows[(page - 1) * size : page * size]
    return {
        "items": [_serialize_task(t) for t in sliced],
        "total": total,
        "page": page,
        "size": size,
    }


@router.post("/tasks", status_code=201)
async def create_task(
    body: TaskCreateBody,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    # Verify devices exist in global pool
    devices = (
        (await db.execute(select(Device).where(Device.id.in_(body.device_ids)))).scalars().all()
    )
    if len(devices) != len(set(body.device_ids)):
        raise AppError("BAD_REQUEST", "包含不存在的设备 ID", status_code=400)

    target_case_ids: list[str] = list(body.case_ids_json)
    suite_setup_case_id: str | None = None
    if body.type == "REGRESSION":
        if body.suite_id:
            su = await db.get(Suite, body.suite_id)
            if su is None or su.deleted_at is not None:
                raise AppError("NOT_FOUND", "指定测试套件不存在", status_code=404)
            suite_setup_case_id = su.setup_case_id
            if not target_case_ids:
                target_case_ids = list(su.case_ids_json or [])
        if not target_case_ids:
            raise AppError("BAD_REQUEST", "回归任务必须至少选择 1 条用例或套件", status_code=400)

    now = utc_now()
    task = Task(
        id=new_id(),
        project_id=body.project_id,
        name=body.name.strip(),
        type=body.type,
        source_type=body.source_type,
        package_id=body.package_id,
        installed_app_id=body.installed_app_id.strip(),
        installed_activity=body.installed_activity.strip(),
        install_strategy=body.install_strategy,
        grant_permissions=body.grant_permissions,
        suite_id=body.suite_id,
        case_ids_json=target_case_ids,
        env_credential_id=body.env_credential_id,
        explore_config_json=body.explore_config_json,
        options_json=body.options_json,
        status="PENDING",
        stats_json={},
        trigger_type="MANUAL",
        created_by=user.id,
        created_at=now,
        updated_at=now,
    )
    db.add(task)

    # Expand CaseRuns per device (single suite_setup per device + dataset row expansion)
    for dev_id in body.device_ids:
        tr = TaskRun(
            id=new_id(),
            task_id=task.id,
            device_id=dev_id,
            status="PENDING",
            enqueued_at=now,
            created_at=now,
        )
        db.add(tr)

        if body.type == "REGRESSION":
            if suite_setup_case_id:
                sc = await db.get(TestCase, suite_setup_case_id)
                if sc and sc.deleted_at is None:
                    db.add(
                        CaseRun(
                            id=new_id(),
                            task_id=task.id,
                            task_run_id=tr.id,
                            device_id=dev_id,
                            case_id=sc.id,
                            case_version=sc.current_version,
                            is_suite_setup=True,
                            status="QUEUED",
                            created_at=now,
                        )
                    )
            for cid in target_case_ids:
                c = await db.get(TestCase, cid)
                if c is None or c.deleted_at is not None:
                    continue
                rows_to_run: list[tuple[int | None, dict[str, Any] | None]] = [(None, None)]
                if c.dataset_id:
                    ds = await db.get(Dataset, c.dataset_id)
                    if ds and ds.deleted_at is None and ds.rows_json:
                        rows_to_run = [(idx, r) for idx, r in enumerate(ds.rows_json)]
                for r_idx, r_data in rows_to_run:
                    db.add(
                        CaseRun(
                            id=new_id(),
                            task_id=task.id,
                            task_run_id=tr.id,
                            device_id=dev_id,
                            case_id=c.id,
                            case_version=c.current_version,
                            is_suite_setup=False,
                            data_row_index=r_idx,
                            data_row_json=r_data,
                            status="QUEUED",
                            created_at=now,
                        )
                    )

    await db.flush()
    await _recompute_task_summary(db, task)
    from mat_server.services.log_service import add_exec_log

    add_exec_log(
        db,
        module="TASK",
        event_code="TASK_CREATED",
        message=f"创建任务「{task.name}」（类型={task.type}，设备={len(body.device_ids)} 台，来源={task.source_type}）",
        detail={
            "type": task.type,
            "source_type": task.source_type,
            "install_strategy": task.install_strategy,
            "device_ids": body.device_ids,
            "suite_id": task.suite_id,
            "case_count": len(target_case_ids),
        },
        project_id=task.project_id,
        task_id=task.id,
    )
    await db.commit()

    # Attempt immediate dispatch on idle devices
    for dev_id in body.device_ids:
        await dispatch_pending_for_device(dev_id)

    refreshed = await db.get(Task, task.id)
    assert refreshed is not None
    return _serialize_task(refreshed)


@router.get("/tasks/{task_id}")
async def get_task(
    task_id: str,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    from mat_server.services.log_service import fetch_correlated_logs

    task = await db.get(Task, task_id)
    if task is None:
        raise AppError("NOT_FOUND", "任务不存在", status_code=404)
    out = _serialize_task(task)
    logs, total_logs = await fetch_correlated_logs(db, task_id=task.id, size=100, newest_first=True)
    out["logs"] = logs
    out["log_total"] = total_logs
    out["error_log_count"] = sum(1 for item in logs if item["level"] in ("ERROR", "WARN"))
    return out


@router.post("/tasks/{task_id}/cancel")
async def cancel_task(
    task_id: str,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Q3 locked: Interrupt running case and mark BOTH current running & remaining queued cases SKIPPED."""
    task = await db.get(Task, task_id)
    if task is None:
        raise AppError("NOT_FOUND", "任务不存在", status_code=404)
    now = utc_now()
    task.status = "CANCELLED"
    task.finished_at = now
    task.updated_at = now

    runs = (await db.execute(select(TaskRun).where(TaskRun.task_id == task_id))).scalars().all()
    freed_devices: list[str] = []
    for tr in runs:
        if tr.status in ("PENDING", "RUNNING"):
            dev = await db.get(Device, tr.device_id)
            if dev and tr.status == "RUNNING":
                await hub.send_to_worker(dev.worker_id, "cancel_job", {"task_run_id": tr.id})
            tr.status = "CANCELLED"
            tr.status_reason = "任务已人工取消"
            tr.finished_at = now
            await release_task_run_resources(db, tr)
            freed_devices.append(tr.device_id)

    crs = (await db.execute(select(CaseRun).where(CaseRun.task_id == task_id))).scalars().all()
    for cr in crs:
        if cr.status in ("QUEUED", "RUNNING"):
            was_running = cr.status == "RUNNING"
            cr.status = "SKIPPED"
            cr.ai_conclusion = (
                "任务取消时中止当前步骤，记为 SKIPPED（不算失败）"
                if was_running
                else "任务取消，该用例未执行"
            )
            cr.finished_at = now

    await _recompute_task_summary(db, task)
    await db.commit()
    for did in freed_devices:
        await dispatch_pending_for_device(did)
    return _serialize_task(task)


@router.post("/tasks/{task_id}/rerun", status_code=201)
async def rerun_task(
    task_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    orig = await db.get(Task, task_id)
    if orig is None:
        raise AppError("NOT_FOUND", "原任务不存在", status_code=404)
    orig_runs = (
        (await db.execute(select(TaskRun).where(TaskRun.task_id == task_id))).scalars().all()
    )
    dev_ids = [tr.device_id for tr in orig_runs]
    body = TaskCreateBody(
        project_id=orig.project_id,
        name=f"{orig.name} · 重跑",
        type=orig.type,
        source_type=orig.source_type,
        package_id=orig.package_id,
        installed_app_id=orig.installed_app_id,
        installed_activity=orig.installed_activity,
        install_strategy=orig.install_strategy,
        grant_permissions=orig.grant_permissions,
        suite_id=orig.suite_id,
        case_ids_json=orig.case_ids_json or [],
        env_credential_id=orig.env_credential_id,
        explore_config_json=orig.explore_config_json,
        device_ids=dev_ids,
        options_json=orig.options_json or {},
    )
    return await create_task(body, user=user, db=db)


@router.get("/tasks/{task_id}/runs")
async def list_task_runs(
    task_id: str,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    runs = (await db.execute(select(TaskRun).where(TaskRun.task_id == task_id))).scalars().all()
    dev_map = (
        {
            d.id: d
            for d in (
                await db.execute(select(Device).where(Device.id.in_([r.device_id for r in runs])))
            )
            .scalars()
            .all()
        }
        if runs
        else {}
    )
    items = []
    for r in runs:
        d = dev_map.get(r.device_id)
        items.append(
            {
                "id": r.id,
                "task_id": r.task_id,
                "device_id": r.device_id,
                "device_model": d.model if d else r.device_id,
                "device_abi": d.abi if d else "",
                "status": r.status,
                "status_reason": r.status_reason,
                "suite_setup_status": r.suite_setup_status,
                "started_at": r.started_at.isoformat() if r.started_at else None,
                "finished_at": r.finished_at.isoformat() if r.finished_at else None,
            }
        )
    return {"items": items, "total": len(items)}


@router.get("/tasks/{task_id}/case-runs")
async def list_task_case_runs(
    task_id: str,
    device_id: str = Query(default=""),
    status: str = Query(default=""),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=50, ge=1, le=200),
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(CaseRun).where(CaseRun.task_id == task_id)
    if device_id:
        stmt = stmt.where(CaseRun.device_id == device_id)
    if status == "RUNNING":
        stmt = stmt.where(CaseRun.status.in_(["RUNNING", "QUEUED"]))
    elif status:
        stmt = stmt.where(CaseRun.status == status)
    total = int((await db.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one())
    rows = (
        (
            await db.execute(
                stmt.order_by(CaseRun.created_at.asc()).offset((page - 1) * size).limit(size)
            )
        )
        .scalars()
        .all()
    )
    cases = (
        {
            c.id: c
            for c in (
                await db.execute(select(TestCase).where(TestCase.id.in_({r.case_id for r in rows})))
            )
            .scalars()
            .all()
        }
        if rows
        else {}
    )
    devs = (
        {
            d.id: _format_device_display(d)
            for d in (
                await db.execute(select(Device).where(Device.id.in_({r.device_id for r in rows})))
            )
            .scalars()
            .all()
        }
        if rows
        else {}
    )
    items = [
        _serialize_case_run(
            r,
            cases[r.case_id].case_key if r.case_id in cases else r.case_id,
            cases[r.case_id].title if r.case_id in cases else "",
            devs.get(r.device_id, r.device_id),
        )
        for r in rows
    ]
    return {"items": items, "total": total, "page": page, "size": size}


@router.get("/tasks/{task_id}/matrix")
async def get_task_matrix(
    task_id: str,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Q7 locked: Case x Device matrix folding multi-row datasets into expandable aggregate cells."""
    runs = (await db.execute(select(TaskRun).where(TaskRun.task_id == task_id))).scalars().all()
    crs = (
        (
            await db.execute(
                select(CaseRun)
                .where(CaseRun.task_id == task_id, CaseRun.is_suite_setup.is_(False))
                .order_by(CaseRun.created_at.asc())
            )
        )
        .scalars()
        .all()
    )
    dev_ids = [r.device_id for r in runs]
    devs = (
        {
            d.id: d
            for d in (await db.execute(select(Device).where(Device.id.in_(dev_ids))))
            .scalars()
            .all()
        }
        if dev_ids
        else {}
    )
    case_ids = list(dict.fromkeys(cr.case_id for cr in crs))
    cases = (
        {
            c.id: c
            for c in (await db.execute(select(TestCase).where(TestCase.id.in_(case_ids))))
            .scalars()
            .all()
        }
        if case_ids
        else {}
    )

    matrix_rows: list[dict[str, Any]] = []
    for cid in case_ids:
        cells: dict[str, Any] = {}
        for did in dev_ids:
            cell_runs = [cr for cr in crs if cr.case_id == cid and cr.device_id == did]
            summary: dict[str, int] = {}
            for cr in cell_runs:
                summary[cr.status] = summary.get(cr.status, 0) + 1
            cells[did] = {
                "row_count": len(cell_runs),
                "folded": len(cell_runs) > 1,
                "summary_counts": summary,
                "runs": [
                    {
                        "case_run_id": cr.id,
                        "data_row_index": cr.data_row_index,
                        "data_row_json": cr.data_row_json,
                        "status": cr.status,
                        "is_flaky": cr.is_flaky,
                    }
                    for cr in cell_runs
                ],
            }
        matrix_rows.append(
            {
                "case_id": cid,
                "case_key": cases[cid].case_key if cid in cases else cid,
                "case_title": cases[cid].title if cid in cases else "",
                "cells": cells,
            }
        )
    return {
        "devices": [
            {
                "id": did,
                "model": _format_device_display(devs.get(did)) if did in devs else did,
                "market_name": (devs[did].hardware_json or {}).get("market_name", "")
                if did in devs
                else "",
                "soc_name": (devs[did].hardware_json or {}).get("soc_name", "")
                if did in devs
                else "",
                "os_version": devs[did].os_version if did in devs else "",
                "serial": devs[did].serial if did in devs else "",
            }
            for did in dev_ids
        ],
        "rows": matrix_rows,
    }


@router.get("/case-runs/{case_run_id}")
async def get_case_run_detail(
    case_run_id: str,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """04.API接口设计 2.6: Full case_run detail including version drift, category audit history & linked bugs."""
    from mat_server.models.orm import Bug, BugOccurrence

    cr = await db.get(CaseRun, case_run_id)
    if cr is None:
        raise AppError("NOT_FOUND", "用例运行记录不存在", status_code=404)
    tc = await db.get(TestCase, cr.case_id)
    dev = await db.get(Device, cr.device_id)
    occs = (
        (await db.execute(select(BugOccurrence).where(BugOccurrence.case_run_id == cr.id)))
        .scalars()
        .all()
    )
    bug_ids = {o.bug_id for o in occs}
    bugs = (
        (await db.execute(select(Bug).where(Bug.id.in_(bug_ids)))).scalars().all()
        if bug_ids
        else []
    )
    out = _serialize_case_run(
        cr,
        case_key=tc.case_key if tc else cr.case_id,
        case_title=tc.title if tc else "",
        dev_model=_format_device_display(dev),
    )
    out["latest_case_version"] = tc.current_version if tc else cr.case_version
    out["bugs"] = [
        {"id": b.id, "severity": b.severity, "type": b.type, "title": b.title, "status": b.status}
        for b in bugs
    ]
    from mat_server.services.log_service import fetch_correlated_logs

    cr_logs, _ = await fetch_correlated_logs(db, case_run_id=cr.id, size=200, newest_first=False)
    out["logs"] = cr_logs
    return out


@router.get("/case-runs/{case_run_id}/step-runs")
async def list_step_runs(
    case_run_id: str,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    settings = get_settings()
    storage = LocalStorageBackend(settings.data_dir_resolved)
    steps = (
        (
            await db.execute(
                select(StepRun)
                .where(StepRun.case_run_id == case_run_id)
                .order_by(StepRun.step_order.asc())
            )
        )
        .scalars()
        .all()
    )
    items = [
        {
            "id": s.id,
            "case_run_id": s.case_run_id,
            "step_order": s.step_order,
            "step_id": s.step_id,
            "action": s.action,
            "desc_text": s.desc_text,
            "locator_tier": s.locator_tier,
            "locator_used": s.locator_used,
            "locator_attempts_json": s.locator_attempts_json,
            "status": s.status,
            "warnings_json": s.warnings_json,
            "screenshot_before_url": storage.url(s.screenshot_before_path, settings.aa_secret_key)
            if s.screenshot_before_path
            else "",
            "screenshot_after_url": storage.url(s.screenshot_after_path, settings.aa_secret_key)
            if s.screenshot_after_path
            else "",
            "som_image_url": storage.url(s.som_image_path, settings.aa_secret_key)
            if s.som_image_path
            else "",
            "tap_point_json": s.tap_point_json,
            "vision_queue_ms": s.vision_queue_ms,
            "l1_signals_json": s.l1_signals_json,
            "heal_suggestion_json": s.heal_suggestion_json,
            "ai_assert_result_json": s.ai_assert_result_json,
            "duration_ms": s.duration_ms,
            "started_at": s.started_at.isoformat(),
            "ended_at": s.ended_at.isoformat(),
        }
        for s in steps
    ]
    return {"items": items, "total": len(items)}


@router.get("/step-runs/{step_run_id}/logcat")
async def get_step_logcat_window(
    step_run_id: str,
    expand_sec: float = Query(default=1.0, ge=0.0, le=30.0),
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """AC-F09-01: Filter logcat strictly within [started_at - 1s, ended_at + 1s]."""
    sr = await db.get(StepRun, step_run_id)
    if sr is None:
        raise AppError("NOT_FOUND", "步骤记录不存在", status_code=404)
    cr = await db.get(CaseRun, sr.case_run_id)
    tr = await db.get(TaskRun, cr.task_run_id) if cr else None
    if tr is None or not tr.log_file_path:
        return {
            "step_run_id": step_run_id,
            "lines": [],
            "window_start": sr.started_at.isoformat(),
            "window_end": sr.ended_at.isoformat(),
        }

    storage = LocalStorageBackend(get_settings().data_dir_resolved)
    log_path = storage.resolve_existing(tr.log_file_path)
    if log_path is None:
        return {
            "step_run_id": step_run_id,
            "lines": [],
            "window_start": sr.started_at.isoformat(),
            "window_end": sr.ended_at.isoformat(),
        }

    # Convert step UTC start/end into device local clock using time_offset_ms
    offset = timedelta(milliseconds=tr.time_offset_ms)
    win_start = (sr.started_at - offset - timedelta(seconds=expand_sec)).replace(tzinfo=None)
    win_end = (sr.ended_at - offset + timedelta(seconds=expand_sec)).replace(tzinfo=None)
    year = win_start.year

    matched: list[str] = []
    for raw_line in log_path.read_text(encoding="utf-8", errors="replace").splitlines():
        m = _LOGCAT_TS_RE.match(raw_line)
        if not m:
            continue
        try:
            line_dt = datetime.strptime(f"{year}-{m.group(1)}", "%Y-%m-%d %H:%M:%S.%f")
        except ValueError:
            continue
        if win_start <= line_dt <= win_end:
            matched.append(raw_line)

    return {
        "step_run_id": step_run_id,
        "window_start": win_start.isoformat(),
        "window_end": win_end.isoformat(),
        "lines": matched,
    }


@router.get("/step-runs/{step_run_id}/hierarchy")
async def get_step_hierarchy(
    step_run_id: str,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    sr = await db.get(StepRun, step_run_id)
    if sr is None:
        raise AppError("NOT_FOUND", "步骤记录不存在", status_code=404)
    storage = LocalStorageBackend(get_settings().data_dir_resolved)
    xml_text = ""
    if sr.hierarchy_path:
        p = storage.resolve_existing(sr.hierarchy_path)
        if p is not None:
            raw = p.read_bytes()
            xml_text = (
                gzip.decompress(raw).decode("utf-8", errors="replace")
                if p.suffix == ".gz"
                else raw.decode("utf-8", errors="replace")
            )
    if not xml_text:
        cr = await db.get(CaseRun, sr.case_run_id)
        if cr and cr.hierarchy_archive_path:
            zp = storage.resolve_existing(cr.hierarchy_archive_path)
            if zp is not None and zipfile.is_zipfile(zp):
                with zipfile.ZipFile(zp, "r") as zf:
                    entry = next((n for n in zf.namelist() if sr.step_id in n), None)
                    if entry:
                        xml_text = zf.read(entry).decode("utf-8", errors="replace")
    return {"step_run_id": step_run_id, "xml": xml_text}


@router.patch("/case-runs/{case_run_id}/category")
async def patch_case_run_category(
    case_run_id: str,
    body: CategoryUpdateBody,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    cr = await db.get(CaseRun, case_run_id)
    if cr is None:
        raise AppError("NOT_FOUND", "用例运行记录不存在", status_code=404)
    hist = list(cr.category_history_json or [])
    hist.append(
        {
            "source": "MANUAL",
            "value": body.category,
            "note": body.note,
            "at": utc_now().isoformat(),
        }
    )
    cr.category = body.category
    cr.category_source = "MANUAL"
    cr.category_history_json = hist
    await db.commit()
    return _serialize_case_run(cr)


@router.post("/case-runs/{case_run_id}/rerun")
async def rerun_single_failed_case(
    case_run_id: str,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    cr = await db.get(CaseRun, case_run_id)
    if cr is None:
        raise AppError("NOT_FOUND", "用例运行记录不存在", status_code=404)
    if cr.status != "FAILED":
        raise AppError("CASE_NOT_FAILED", "仅允许对 FAILED 状态的用例发起重跑", status_code=422)
    cr.status = "QUEUED"
    cr.ai_conclusion = "已重新入队等待单条重跑"
    await db.commit()
    return _serialize_case_run(cr)


class HealReviewBody(BaseModel):
    decision: str = Field(pattern=r"^(ACCEPT|REJECT)$")
    note: str = ""


@router.post("/case-runs/{case_run_id}/review")
async def review_healed_case_run(
    case_run_id: str,
    body: HealReviewBody,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """FR-F11-04 & PRD 7.1: Human review of HEALED_PASS -> ACCEPT writes new CaseVersion; REJECT creates Bug."""
    import copy

    from mat_server.models.orm import CaseVersion
    from mat_server.services.task_orchestrator import record_bug_if_not_ignored

    cr = await db.get(CaseRun, case_run_id)
    if cr is None:
        raise AppError("NOT_FOUND", "用例运行记录不存在", status_code=404)
    if cr.status != "HEALED_PASS" and cr.review_status != "PENDING":
        raise AppError("BAD_REQUEST", "仅允许复核 HEALED_PASS 状态的用例", status_code=400)

    task = await db.get(Task, cr.task_id)
    if task is None:
        raise AppError("NOT_FOUND", "关联任务不存在", status_code=404)

    now = utc_now()
    new_case_version: int | None = None
    created_bug_id: str | None = None

    if body.decision == "ACCEPT":
        cr.status = "PASSED"
        cr.review_status = "ACCEPTED"
        cr.reviewed_at = now

        # Extract platform-generated native locators & page_hint from healed step_runs -> new CaseVersion (AC-F11-01)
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
        healed_by_step_id = {
            s.step_id: s.heal_suggestion_json
            for s in steps
            if s.heal_suggestion_json and isinstance(s.heal_suggestion_json, dict)
        }
        tc = await db.get(TestCase, cr.case_id)
        if tc is not None and healed_by_step_id:
            cur_ver = (
                await db.execute(
                    select(CaseVersion).where(
                        CaseVersion.case_id == tc.id, CaseVersion.version == tc.current_version
                    )
                )
            ).scalar_one_or_none()
            if cur_ver is not None and isinstance(cur_ver.dsl_json, dict):
                updated_dsl = copy.deepcopy(cur_ver.dsl_json)
                changed = False
                for sec in ("setup", "steps", "teardown"):
                    for st in updated_dsl.get(sec) or []:
                        hs = healed_by_step_id.get(st.get("id"))
                        if not hs:
                            continue
                        sugg_locs = hs.get("suggested_locators") or []
                        if sugg_locs:
                            # Prepend verified native locators ahead of old locators so next replay hits Tier 1!
                            old_locs = list(st.get("locators") or [])
                            seen_pairs = {
                                (loc.get("by"), str(loc.get("value"))) for loc in sugg_locs
                            }
                            merged = list(sugg_locs) + [
                                ol
                                for ol in old_locs
                                if (ol.get("by"), str(ol.get("value"))) not in seen_pairs
                            ]
                            st["locators"] = merged
                            changed = True
                        sugg_hint = hs.get("suggested_page_hint")
                        if sugg_hint and isinstance(sugg_hint, dict):
                            st["page_hint"] = sugg_hint
                            changed = True
                if changed:
                    next_v = tc.current_version + 1
                    db.add(
                        CaseVersion(
                            id=new_id(),
                            case_id=tc.id,
                            version=next_v,
                            dsl_json=updated_dsl,
                            change_note=body.note or f"人工确认自愈回写（来自任务 {task.name}）",
                            source_type="HEAL_CONFIRM",
                            created_at=now,
                        )
                    )
                    tc.current_version = next_v
                    tc.updated_at = now
                    new_case_version = next_v
    else:
        cr.status = "FAILED"
        cr.review_status = "REJECTED"
        cr.reviewed_at = now
        cr.category = "PRODUCT_BUG"
        cr.category_source = "MANUAL"
        cr.ai_conclusion = body.note or "人工复核自愈结果判定为产品缺陷"
        dev = await db.get(Device, cr.device_id)
        bug = await record_bug_if_not_ignored(
            db,
            project_id=task.project_id,
            app_id_str=task.installed_app_id,
            bug_type="HEAL_REJECTED_BUG",
            page_fp=f"case:{cr.case_id}",
            detail_text=cr.ai_conclusion,
            title=f"[自愈复核缺陷] {cr.ai_conclusion[:80]}",
            task_id=task.id,
            task_run_id=cr.task_run_id,
            case_run_id=cr.id,
            device_snapshot={"model": dev.model, "serial": dev.serial} if dev else {},
            evidence={"note": body.note, "case_run_id": cr.id},
        )
        if bug is not None:
            created_bug_id = bug.id

    await _recompute_task_summary(db, task)
    await db.commit()
    out = _serialize_case_run(cr)
    out["new_case_version"] = new_case_version
    out["created_bug_id"] = created_bug_id
    return out
