"""Structured execution logs query endpoints (EXPLORE / TASK / CASE_EXEC / DEBUG / AGENT / BUG)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from mat_server.api.deps import get_current_user
from mat_server.db.session import get_db
from mat_server.models.orm import User
from mat_server.services.log_service import fetch_correlated_logs

router = APIRouter(prefix="/api/v1", tags=["logs"])


@router.get("/logs")
async def list_execution_logs(
    project_id: str | None = Query(default=None),
    module: str | None = Query(default=None),
    level: str | None = Query(default=None),
    task_id: str | None = Query(default=None),
    case_run_id: str | None = Query(default=None),
    exploration_id: str | None = Query(default=None),
    bug_id: str | None = Query(default=None),
    device_id: str | None = Query(default=None),
    q: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=100, ge=1, le=500),
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    items, total = await fetch_correlated_logs(
        db,
        project_id=project_id,
        module=module,
        level=level,
        task_id=task_id,
        case_run_id=case_run_id,
        exploration_id=exploration_id,
        bug_id=bug_id,
        device_id=device_id,
        q=q,
        page=page,
        size=size,
        newest_first=True,
    )
    return {"items": items, "total": total, "page": page, "size": size}
