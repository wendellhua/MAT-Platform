"""Unified full-lifecycle structured execution log service (EXPLORE / TASK / CASE_EXEC / DEBUG / AGENT / BUG)."""

from __future__ import annotations

import logging
import re
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from mat_server.db.session import get_session_factory
from mat_server.models.orm import ExecutionLog
from mat_server.services.hub import hub
from mat_shared.ids import new_id, utc_now

logger = logging.getLogger(__name__)

_SECRET_PATTERNS = (
    re.compile(r"sk-[A-Za-z0-9_-]{8,}"),
    re.compile(r"mat_ci_[A-Za-z0-9_-]{8,}"),
    re.compile(r"Bearer\s+[A-Za-z0-9._-]{12,}", re.IGNORECASE),
)
_SENSITIVE_KEYS = (
    "password",
    "secret",
    "api_key",
    "access_token",
    "worker_token",
    "api_token",
    "captcha",
    "authorization",
)
_SAFE_METRIC_KEYS = {
    "input_tokens",
    "output_tokens",
    "token_used",
    "token_total",
    "max_tokens",
    "token_budget",
}


def _mask_text(text: str) -> str:
    out = text
    for rx in _SECRET_PATTERNS:
        out = rx.sub("******", out)
    return out[:2000]


def _sanitize_detail(obj: Any) -> Any:
    if isinstance(obj, dict):
        cleaned: dict[str, Any] = {}
        for k, v in obj.items():
            kl = str(k).lower()
            if kl not in _SAFE_METRIC_KEYS and (
                kl == "token" or any(sk in kl for sk in _SENSITIVE_KEYS)
            ):
                cleaned[k] = "******"
            else:
                cleaned[k] = _sanitize_detail(v)
        return cleaned
    if isinstance(obj, list):
        return [_sanitize_detail(x) for x in obj[:50]]
    if isinstance(obj, str):
        return _mask_text(obj)
    return obj


def serialize_exec_log(row: ExecutionLog) -> dict[str, Any]:
    return {
        "id": row.id,
        "project_id": row.project_id,
        "module": row.module,
        "level": row.level,
        "source": row.source,
        "event_code": row.event_code,
        "message": row.message,
        "detail_json": row.detail_json,
        "task_id": row.task_id,
        "task_run_id": row.task_run_id,
        "case_run_id": row.case_run_id,
        "step_run_id": row.step_run_id,
        "exploration_id": row.exploration_id,
        "bug_id": row.bug_id,
        "device_id": row.device_id,
        "created_at": row.created_at.isoformat(),
    }


def add_exec_log(
    db: AsyncSession,
    *,
    module: str,
    event_code: str,
    message: str,
    level: str = "INFO",
    source: str = "SERVER",
    detail: dict[str, Any] | None = None,
    project_id: str | None = None,
    task_id: str | None = None,
    task_run_id: str | None = None,
    case_run_id: str | None = None,
    step_run_id: str | None = None,
    exploration_id: str | None = None,
    bug_id: str | None = None,
    device_id: str | None = None,
) -> ExecutionLog:
    """Stage a sanitized ExecutionLog row inside the caller's active SQLAlchemy session."""
    row = ExecutionLog(
        id=new_id(),
        project_id=project_id,
        module=module.upper()[:32],
        level=level.upper()[:16],
        source=source.upper()[:16],
        event_code=event_code.upper()[:64],
        message=_mask_text(message),
        detail_json=_sanitize_detail(detail or {}),
        task_id=task_id,
        task_run_id=task_run_id,
        case_run_id=case_run_id,
        step_run_id=step_run_id,
        exploration_id=exploration_id,
        bug_id=bug_id,
        device_id=device_id,
        created_at=utc_now(),
    )
    db.add(row)
    return row


async def emit_exec_log(
    *,
    module: str,
    event_code: str,
    message: str,
    level: str = "INFO",
    source: str = "SERVER",
    detail: dict[str, Any] | None = None,
    project_id: str | None = None,
    task_id: str | None = None,
    task_run_id: str | None = None,
    case_run_id: str | None = None,
    step_run_id: str | None = None,
    exploration_id: str | None = None,
    bug_id: str | None = None,
    device_id: str | None = None,
    broadcast: bool = True,
) -> dict[str, Any] | None:
    """Persist an ExecutionLog in its own short transaction & broadcast to /ws/ui."""
    try:
        factory = get_session_factory()
        async with factory() as db:
            row = add_exec_log(
                db,
                module=module,
                event_code=event_code,
                message=message,
                level=level,
                source=source,
                detail=detail,
                project_id=project_id,
                task_id=task_id,
                task_run_id=task_run_id,
                case_run_id=case_run_id,
                step_run_id=step_run_id,
                exploration_id=exploration_id,
                bug_id=bug_id,
                device_id=device_id,
            )
            await db.commit()
            serialized = serialize_exec_log(row)
        if broadcast:
            await hub.broadcast_ui("execution.log", serialized, project_id=project_id)
        return serialized
    except Exception as exc:
        logger.debug("emit_exec_log skipped (%s): %s", event_code, exc)
        return None


async def fetch_correlated_logs(
    db: AsyncSession,
    *,
    project_id: str | None = None,
    module: str | None = None,
    level: str | None = None,
    task_id: str | None = None,
    case_run_id: str | None = None,
    exploration_id: str | None = None,
    bug_id: str | None = None,
    device_id: str | None = None,
    q: str | None = None,
    page: int = 1,
    size: int = 100,
    newest_first: bool = True,
) -> tuple[list[dict[str, Any]], int]:
    stmt = select(ExecutionLog)
    if project_id:
        stmt = stmt.where(ExecutionLog.project_id == project_id)
    if module:
        stmt = stmt.where(ExecutionLog.module == module.upper())
    if level:
        stmt = stmt.where(ExecutionLog.level == level.upper())
    if task_id:
        stmt = stmt.where(ExecutionLog.task_id == task_id)
    if case_run_id:
        stmt = stmt.where(ExecutionLog.case_run_id == case_run_id)
    if exploration_id:
        stmt = stmt.where(ExecutionLog.exploration_id == exploration_id)
    if bug_id:
        stmt = stmt.where(ExecutionLog.bug_id == bug_id)
    if device_id:
        stmt = stmt.where(ExecutionLog.device_id == device_id)
    if q:
        pat = f"%{q.strip()}%"
        stmt = stmt.where(or_(ExecutionLog.message.ilike(pat), ExecutionLog.event_code.ilike(pat)))

    total = int((await db.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one())
    order_col = ExecutionLog.created_at.desc() if newest_first else ExecutionLog.created_at.asc()
    rows = (
        (
            await db.execute(
                stmt.order_by(order_col, ExecutionLog.id.desc())
                .offset((page - 1) * size)
                .limit(size)
            )
        )
        .scalars()
        .all()
    )
    return [serialize_exec_log(r) for r in rows], total


async def fetch_bug_context_logs(
    db: AsyncSession,
    *,
    bug_id: str,
    case_run_ids: list[str],
    task_ids: list[str],
    limit: int = 60,
) -> list[dict[str, Any]]:
    """Fetch logs directly tied to bug_id PLUS contextual case_run/step/agent logs around its occurrences."""
    conds = [ExecutionLog.bug_id == bug_id]
    if case_run_ids:
        conds.append(ExecutionLog.case_run_id.in_(case_run_ids[:5]))
    elif task_ids:
        conds.append(ExecutionLog.task_id.in_(task_ids[:3]))
    rows = (
        (
            await db.execute(
                select(ExecutionLog)
                .where(or_(*conds))
                .order_by(ExecutionLog.created_at.desc(), ExecutionLog.id.desc())
                .limit(limit)
            )
        )
        .scalars()
        .all()
    )
    return [serialize_exec_log(r) for r in reversed(rows)]
