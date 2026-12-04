"""Reports snapshot, regeneration, offline export & Notification Rules/Logs endpoints (M10 / F14)."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends, Query, Response
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from mat_server.api.deps import get_current_user
from mat_server.core.config import get_settings
from mat_server.core.errors import AppError
from mat_server.core.security import encrypt_secret
from mat_server.db.session import get_db
from mat_server.models.orm import NotifyLog, NotifyRule, Report, Task, User
from mat_server.services.notify_service import resend_notify_log
from mat_server.services.report_service import (
    build_summary_json,
    generate_and_store_report,
    render_markdown,
    report_has_drift,
)
from mat_server.storage.local import LocalStorageBackend
from mat_shared.ids import new_id, utc_now

router = APIRouter(prefix="/api/v1", tags=["reports"])


def _serialize_report(r: Report, task: Task | None) -> dict[str, Any]:
    return {
        "id": r.id,
        "project_id": r.project_id,
        "task_id": r.task_id,
        "task_name": task.name if task else r.task_id,
        "version": r.version,
        "generation_note": r.generation_note,
        "pass_rate": r.pass_rate,
        "score": r.score,
        "risk_level": r.risk_level,
        "stats_snapshot_json": r.stats_snapshot_json,
        "is_retain_forever": r.is_retain_forever,
        "has_drift": report_has_drift(r, task),
        "created_at": r.created_at.isoformat(),
    }


@router.get("/reports")
async def list_reports(
    project_id: str = Query(...),
    task_id: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=100),
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(Report).where(Report.project_id == project_id)
    if task_id:
        stmt = stmt.where(Report.task_id == task_id)
    total = int((await db.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one())
    rows = (
        (
            await db.execute(
                stmt.order_by(Report.created_at.desc(), Report.version.desc())
                .offset((page - 1) * size)
                .limit(size)
            )
        )
        .scalars()
        .all()
    )
    tids = {r.task_id for r in rows}
    tasks = (
        {t.id: t for t in (await db.execute(select(Task).where(Task.id.in_(tids)))).scalars().all()}
        if tids
        else {}
    )
    return {
        "items": [_serialize_report(r, tasks.get(r.task_id)) for r in rows],
        "total": total,
        "page": page,
        "size": size,
    }


@router.get("/reports/{report_id}")
async def get_report_detail(
    report_id: str,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    r = await db.get(Report, report_id)
    if r is None:
        raise AppError("NOT_FOUND", "报告快照不存在", status_code=404)
    task = await db.get(Task, r.task_id)
    out = _serialize_report(r, task)

    storage = LocalStorageBackend(get_settings().data_dir_resolved)
    summary_data = None
    if r.summary_json_path:
        p = storage.resolve_existing(r.summary_json_path)
        if p is not None:
            summary_data = json.loads(p.read_text(encoding="utf-8"))
    if summary_data is None and task is not None:
        summary_data = await build_summary_json(
            db, task, report_version=r.version, generation_note=r.generation_note
        )
    out["summary"] = summary_data
    return out


class RegenerateReportBody(BaseModel):
    generation_note: str = "人工复核后重新生成快照"


@router.post("/tasks/{task_id}/reports/regenerate", status_code=201)
async def regenerate_task_report(
    task_id: str,
    body: RegenerateReportBody,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Q4: Manually freeze a new version snapshot (v+1) for a REGRESSION task while keeping old snapshots immutable."""
    task = await db.get(Task, task_id)
    if task is None:
        raise AppError("NOT_FOUND", "任务不存在", status_code=404)
    if task.type != "REGRESSION":
        raise AppError("BAD_REQUEST", "探索任务不支持生成或重生成回归测试报告", status_code=400)

    max_ver = int(
        (
            await db.execute(
                select(func.coalesce(func.max(Report.version), 0)).where(Report.task_id == task_id)
            )
        ).scalar_one()
    )
    rep = await generate_and_store_report(
        db,
        task,
        version=max_ver + 1,
        generation_note=body.generation_note.strip() or f"手动重生成 v{max_ver + 1}",
    )
    await db.commit()
    return _serialize_report(rep, task)


@router.get("/reports/{report_id}/export")
async def export_report_file(
    report_id: str,
    format: str = Query(default="html", pattern=r"^(html|md|json)$"),
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """FR-F14-02 / AC-F14-01: Export self-contained offline HTML, Markdown, or fixed-schema summary.json."""
    r = await db.get(Report, report_id)
    if r is None:
        raise AppError("NOT_FOUND", "报告快照不存在", status_code=404)
    task = await db.get(Task, r.task_id)

    # Ensure export files exist (handles reports frozen before export files were written)
    if (
        (format == "html" and not r.html_path)
        or (format == "md" and not r.md_path)
        or (format == "json" and not r.summary_json_path)
    ) and task is not None:
        r = await generate_and_store_report(
            db, task, version=r.version, generation_note=r.generation_note
        )
        await db.commit()

    storage = LocalStorageBackend(get_settings().data_dir_resolved)
    if format == "html":
        p = storage.resolve_existing(r.html_path) if r.html_path else None
        if p is not None:
            return FileResponse(
                p,
                media_type="text/html; charset=utf-8",
                filename=f"report_{r.task_id[:8]}_v{r.version}.html",
            )
        return HTMLResponse("<html><body>Report unavailable</body></html>")

    if format == "md":
        p = storage.resolve_existing(r.md_path) if r.md_path else None
        if p is not None:
            return PlainTextResponse(
                p.read_text(encoding="utf-8"),
                media_type="text/markdown; charset=utf-8",
                headers={
                    "Content-Disposition": f'attachment; filename="report_{r.task_id[:8]}_v{r.version}.md"'
                },
            )
        assert task is not None
        return PlainTextResponse(
            render_markdown(await build_summary_json(db, task, report_version=r.version))
        )

    p = storage.resolve_existing(r.summary_json_path) if r.summary_json_path else None
    if p is not None:
        return JSONResponse(content=json.loads(p.read_text(encoding="utf-8")))
    assert task is not None
    return JSONResponse(content=await build_summary_json(db, task, report_version=r.version))


# -------------------- Notification Rules & Logs --------------------


class NotifyRuleCreateBody(BaseModel):
    project_id: str
    name: str = Field(min_length=1, max_length=128)
    channel_type: str = Field(pattern=r"^(WEBHOOK|EMAIL)$")
    config: dict[str, Any] = Field(default_factory=dict)
    triggers_json: list[str] = Field(default_factory=lambda: ["TASK_FINISHED", "P0_BUG"])
    threshold_pass_rate: float | None = Field(default=0.90, ge=0.0, le=1.0)
    is_enabled: bool = True


class NotifyRulePatchBody(BaseModel):
    name: str | None = None
    config: dict[str, Any] | None = None
    triggers_json: list[str] | None = None
    threshold_pass_rate: float | None = None
    is_enabled: bool | None = None


def _summarize_target(channel_type: str, cfg: dict[str, Any]) -> str:
    if channel_type == "WEBHOOK":
        url = str(cfg.get("url") or "")
        return url[:120] if url else "Webhook"
    to_val = cfg.get("to") or []
    return ", ".join(to_val) if isinstance(to_val, list) else str(to_val)


def _serialize_notify_rule(r: NotifyRule) -> dict[str, Any]:
    return {
        "id": r.id,
        "project_id": r.project_id,
        "name": r.name,
        "channel_type": r.channel_type,
        "target_summary": r.target_summary,
        "triggers_json": r.triggers_json,
        "threshold_pass_rate": r.threshold_pass_rate,
        "is_enabled": r.is_enabled,
        "created_at": r.created_at.isoformat(),
    }


@router.get("/notify-rules")
async def list_notify_rules(
    project_id: str = Query(...),
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    rows = (
        (
            await db.execute(
                select(NotifyRule)
                .where(NotifyRule.project_id == project_id)
                .order_by(NotifyRule.created_at.desc())
            )
        )
        .scalars()
        .all()
    )
    return {"items": [_serialize_notify_rule(r) for r in rows], "total": len(rows)}


@router.post("/notify-rules", status_code=201)
async def create_notify_rule(
    body: NotifyRuleCreateBody,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    now = utc_now()
    enc = encrypt_secret(json.dumps(body.config, ensure_ascii=False), get_settings().aa_secret_key)
    rule = NotifyRule(
        id=new_id(),
        project_id=body.project_id,
        name=body.name.strip(),
        channel_type=body.channel_type,
        target_summary=_summarize_target(body.channel_type, body.config),
        config_encrypted=enc,
        triggers_json=body.triggers_json,
        threshold_pass_rate=body.threshold_pass_rate,
        is_enabled=body.is_enabled,
        created_at=now,
        updated_at=now,
    )
    db.add(rule)
    await db.commit()
    return _serialize_notify_rule(rule)


@router.patch("/notify-rules/{rule_id}")
async def patch_notify_rule(
    rule_id: str,
    body: NotifyRulePatchBody,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    rule = await db.get(NotifyRule, rule_id)
    if rule is None:
        raise AppError("NOT_FOUND", "推送规则不存在", status_code=404)
    if body.name is not None:
        rule.name = body.name.strip()
    if body.config is not None:
        rule.config_encrypted = encrypt_secret(
            json.dumps(body.config, ensure_ascii=False), get_settings().aa_secret_key
        )
        rule.target_summary = _summarize_target(rule.channel_type, body.config)
    if body.triggers_json is not None:
        rule.triggers_json = body.triggers_json
    if body.threshold_pass_rate is not None:
        rule.threshold_pass_rate = body.threshold_pass_rate
    if body.is_enabled is not None:
        rule.is_enabled = body.is_enabled
    rule.updated_at = utc_now()
    await db.commit()
    return _serialize_notify_rule(rule)


@router.delete("/notify-rules/{rule_id}", status_code=204)
async def delete_notify_rule(
    rule_id: str,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Response:
    rule = await db.get(NotifyRule, rule_id)
    if rule is None:
        raise AppError("NOT_FOUND", "推送规则不存在", status_code=404)
    await db.delete(rule)
    await db.commit()
    return Response(status_code=204)


@router.get("/notify-logs")
async def list_notify_logs(
    project_id: str = Query(...),
    task_id: str | None = Query(default=None),
    status: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=100),
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(NotifyLog).where(NotifyLog.project_id == project_id)
    if task_id:
        stmt = stmt.where(NotifyLog.task_id == task_id)
    if status:
        stmt = stmt.where(NotifyLog.status == status)
    total = int((await db.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one())
    rows = (
        (
            await db.execute(
                stmt.order_by(NotifyLog.created_at.desc()).offset((page - 1) * size).limit(size)
            )
        )
        .scalars()
        .all()
    )
    return {
        "items": [
            {
                "id": r.id,
                "notify_rule_id": r.notify_rule_id,
                "task_id": r.task_id,
                "bug_id": r.bug_id,
                "trigger_event": r.trigger_event,
                "status": r.status,
                "retry_count": r.retry_count,
                "next_retry_at": r.next_retry_at.isoformat() if r.next_retry_at else None,
                "response_detail": r.response_detail,
                "sent_at": r.sent_at.isoformat() if r.sent_at else None,
                "created_at": r.created_at.isoformat(),
            }
            for r in rows
        ],
        "total": total,
        "page": page,
        "size": size,
    }


@router.post("/notify-logs/{log_id}/resend")
async def manual_resend_notify(
    log_id: str,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    log = await db.get(NotifyLog, log_id)
    if log is None:
        raise AppError("NOT_FOUND", "推送日志不存在", status_code=404)
    await resend_notify_log(db, log, is_scheduled_retry=False)
    await db.commit()
    return {
        "id": log.id,
        "status": log.status,
        "retry_count": log.retry_count,
        "response_detail": log.response_detail,
        "sent_at": log.sent_at.isoformat() if log.sent_at else None,
    }
