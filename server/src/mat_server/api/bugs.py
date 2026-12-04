"""Bug Pool & Ignore Rules endpoints (M07 / F07)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from mat_server.api.deps import get_current_user
from mat_server.core.config import get_settings
from mat_server.core.errors import AppError
from mat_server.db.session import get_db
from mat_server.models.orm import Bug, BugOccurrence, IgnoreRule, User
from mat_server.storage.local import LocalStorageBackend
from mat_shared.ids import new_id, utc_now

router = APIRouter(prefix="/api/v1", tags=["bugs"])


class BugPatchBody(BaseModel):
    status: str | None = Field(default=None, pattern=r"^(PENDING|CONFIRMED|FALSE_POSITIVE|CLOSED)$")
    severity: str | None = Field(default=None, pattern=r"^(P0|P1|P2)$")
    is_retain_forever: bool | None = None


class FalsePositiveBody(BaseModel):
    mode: str = Field(default="ONCE", pattern=r"^(ONCE|ADD_IGNORE_RULE)$")
    page_fingerprint: str = ""


class IgnoreRuleCreateBody(BaseModel):
    project_id: str
    rule_type: str
    pattern: str = Field(min_length=1, max_length=255)
    page_fingerprint: str = ""


def _serialize_bug(b: Bug) -> dict[str, Any]:
    return {
        "id": b.id,
        "project_id": b.project_id,
        "app_id_str": b.app_id_str,
        "type": b.type,
        "severity": b.severity,
        "fingerprint": b.fingerprint,
        "title": b.title,
        "status": b.status,
        "occurrence_count": b.occurrence_count,
        "is_retain_forever": b.is_retain_forever,
        "first_seen_at": b.first_seen_at.isoformat(),
        "last_seen_at": b.last_seen_at.isoformat(),
    }


@router.get("/bugs")
async def list_bugs(
    project_id: str = Query(...),
    severity: str = Query(default=""),
    type: str = Query(default=""),
    status: str = Query(default=""),
    q: str = Query(default=""),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=100),
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(Bug).where(Bug.project_id == project_id)
    if severity:
        stmt = stmt.where(Bug.severity == severity)
    if type:
        stmt = stmt.where(Bug.type == type)
    if status:
        stmt = stmt.where(Bug.status == status)
    rows = (await db.execute(stmt.order_by(Bug.last_seen_at.desc()))).scalars().all()
    if q.strip():
        ql = q.strip().lower()
        rows = [b for b in rows if ql in b.title.lower() or ql in b.fingerprint.lower()]
    total = len(rows)
    sliced = rows[(page - 1) * size : page * size]
    return {
        "items": [_serialize_bug(b) for b in sliced],
        "total": total,
        "page": page,
        "size": size,
    }


@router.get("/bugs/{bug_id}")
async def get_bug_detail(
    bug_id: str,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    b = await db.get(Bug, bug_id)
    if b is None:
        raise AppError("NOT_FOUND", "缺陷不存在", status_code=404)

    settings = get_settings()
    storage = LocalStorageBackend(settings.data_dir_resolved)
    occs = (
        (
            await db.execute(
                select(BugOccurrence)
                .where(BugOccurrence.bug_id == bug_id)
                .order_by(BugOccurrence.occurred_at.desc())
            )
        )
        .scalars()
        .all()
    )
    occ_items: list[dict[str, Any]] = []
    for o in occs:
        ev = dict(o.evidence_json or {})
        shots = [
            storage.url(p, settings.aa_secret_key) for p in (ev.get("screenshot_paths") or []) if p
        ]
        ev["screenshot_urls"] = shots
        occ_items.append(
            {
                "id": o.id,
                "task_id": o.task_id,
                "task_run_id": o.task_run_id,
                "case_run_id": o.case_run_id,
                "step_run_id": o.step_run_id,
                "device_snapshot_json": o.device_snapshot_json,
                "package_snapshot_json": o.package_snapshot_json,
                "evidence_json": ev,
                "occurred_at": o.occurred_at.isoformat(),
            }
        )
    out = _serialize_bug(b)
    out["occurrences"] = occ_items
    from mat_server.services.log_service import fetch_bug_context_logs

    out["logs"] = await fetch_bug_context_logs(
        db,
        bug_id=b.id,
        case_run_ids=[o.case_run_id for o in occs if o.case_run_id],
        task_ids=[o.task_id for o in occs if o.task_id],
        limit=80,
    )
    return out


@router.patch("/bugs/{bug_id}")
async def patch_bug(
    bug_id: str,
    body: BugPatchBody,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    b = await db.get(Bug, bug_id)
    if b is None:
        raise AppError("NOT_FOUND", "缺陷不存在", status_code=404)
    if body.status is not None:
        b.status = body.status
    if body.severity is not None:
        b.severity = body.severity
    if body.is_retain_forever is not None:
        b.is_retain_forever = body.is_retain_forever
    b.updated_at = utc_now()
    await db.commit()
    return _serialize_bug(b)


@router.post("/bugs/{bug_id}/false-positive")
async def mark_bug_false_positive(
    bug_id: str,
    body: FalsePositiveBody,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    b = await db.get(Bug, bug_id)
    if b is None:
        raise AppError("NOT_FOUND", "缺陷不存在", status_code=404)
    now = utc_now()
    b.status = "FALSE_POSITIVE"
    b.updated_at = now
    rule_id: str | None = None
    if body.mode == "ADD_IGNORE_RULE":
        existing = (
            await db.execute(
                select(IgnoreRule).where(
                    IgnoreRule.project_id == b.project_id,
                    IgnoreRule.pattern == b.fingerprint,
                    IgnoreRule.is_enabled.is_(True),
                )
            )
        ).scalar_one_or_none()
        if existing is None:
            rule = IgnoreRule(
                id=new_id(),
                project_id=b.project_id,
                rule_type=b.type,
                pattern=b.fingerprint,
                page_fingerprint=body.page_fingerprint,
                source_bug_id=b.id,
                is_enabled=True,
                created_at=now,
            )
            db.add(rule)
            rule_id = rule.id
        else:
            rule_id = existing.id
    await db.commit()
    out = _serialize_bug(b)
    out["ignore_rule_id"] = rule_id
    return out


@router.get("/ignore-rules")
async def list_ignore_rules(
    project_id: str = Query(...),
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(IgnoreRule).where(IgnoreRule.project_id == project_id)
    total = int((await db.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one())
    rows = (await db.execute(stmt.order_by(IgnoreRule.created_at.desc()))).scalars().all()
    items = [
        {
            "id": r.id,
            "project_id": r.project_id,
            "rule_type": r.rule_type,
            "pattern": r.pattern,
            "page_fingerprint": r.page_fingerprint,
            "source_bug_id": r.source_bug_id,
            "is_enabled": r.is_enabled,
            "created_at": r.created_at.isoformat(),
        }
        for r in rows
    ]
    return {"items": items, "total": total}


@router.post("/ignore-rules", status_code=201)
async def create_ignore_rule(
    body: IgnoreRuleCreateBody,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    rule = IgnoreRule(
        id=new_id(),
        project_id=body.project_id,
        rule_type=body.rule_type,
        pattern=body.pattern.strip(),
        page_fingerprint=body.page_fingerprint.strip(),
        is_enabled=True,
        created_at=utc_now(),
    )
    db.add(rule)
    await db.commit()
    return {
        "id": rule.id,
        "project_id": rule.project_id,
        "rule_type": rule.rule_type,
        "pattern": rule.pattern,
        "page_fingerprint": rule.page_fingerprint,
        "is_enabled": rule.is_enabled,
        "created_at": rule.created_at.isoformat(),
    }


@router.delete("/ignore-rules/{rule_id}", status_code=204)
async def delete_ignore_rule(
    rule_id: str,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Response:
    r = await db.get(IgnoreRule, rule_id)
    if r is None:
        raise AppError("NOT_FOUND", "忽略规则不存在", status_code=404)
    await db.delete(r)
    await db.commit()
    return Response(status_code=204)
