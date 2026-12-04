"""Platformization endpoints: Cron Schedules, CI API Tokens, CI Trigger/Poll & Maintenance Cleanup (F15)."""

from __future__ import annotations

import asyncio
import hashlib
import secrets
from typing import Any

from fastapi import APIRouter, Depends, Header, Query, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mat_server.api.deps import get_current_user
from mat_server.core.errors import AppError
from mat_server.db.session import get_db, get_session_factory
from mat_server.models.orm import (
    ApiToken,
    CaseRun,
    Dataset,
    Device,
    Schedule,
    Suite,
    Task,
    TaskRun,
    TestCase,
    User,
)
from mat_server.services.report_service import build_summary_json
from mat_server.services.scheduler_service import (
    parse_cron_next_run,
    run_tiered_artifact_cleanup,
    scheduler_manager,
    trigger_schedule_execution,
)
from mat_server.services.task_orchestrator import dispatch_pending_for_device
from mat_shared.ids import new_id, utc_now

router = APIRouter(prefix="/api/v1", tags=["platform"])


# -------------------- Cron Schedules (FR-F15-01) --------------------


class ScheduleCreateBody(BaseModel):
    project_id: str
    name: str = Field(min_length=1, max_length=128)
    cron_expr: str = Field(min_length=5, max_length=64)
    timezone: str = "Asia/Shanghai"
    task_template_json: dict[str, Any] = Field(default_factory=dict)
    is_enabled: bool = True


class SchedulePatchBody(BaseModel):
    name: str | None = None
    cron_expr: str | None = None
    timezone: str | None = None
    task_template_json: dict[str, Any] | None = None
    is_enabled: bool | None = None


def _serialize_schedule(s: Schedule) -> dict[str, Any]:
    return {
        "id": s.id,
        "project_id": s.project_id,
        "name": s.name,
        "cron_expr": s.cron_expr,
        "timezone": s.timezone,
        "task_template_json": s.task_template_json,
        "is_enabled": s.is_enabled,
        "next_run_at": s.next_run_at.isoformat() if s.next_run_at else None,
        "last_run_at": s.last_run_at.isoformat() if s.last_run_at else None,
        "last_task_id": s.last_task_id,
        "created_at": s.created_at.isoformat(),
    }


@router.get("/schedules")
async def list_schedules(
    project_id: str = Query(...),
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    rows = (
        (
            await db.execute(
                select(Schedule)
                .where(Schedule.project_id == project_id)
                .order_by(Schedule.created_at.desc())
            )
        )
        .scalars()
        .all()
    )
    return {"items": [_serialize_schedule(s) for s in rows], "total": len(rows)}


@router.post("/schedules", status_code=201)
async def create_schedule(
    body: ScheduleCreateBody,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    try:
        _, next_fire = parse_cron_next_run(body.cron_expr, body.timezone)
    except Exception as exc:
        raise AppError("BAD_REQUEST", f"非法 Cron 表达式或时区：{exc}", status_code=400) from exc

    now = utc_now()
    sched = Schedule(
        id=new_id(),
        project_id=body.project_id,
        name=body.name.strip(),
        cron_expr=body.cron_expr.strip(),
        timezone=body.timezone,
        task_template_json=body.task_template_json,
        is_enabled=body.is_enabled,
        next_run_at=next_fire if body.is_enabled else None,
        created_at=now,
        updated_at=now,
    )
    db.add(sched)
    await db.commit()
    scheduler_manager.register_schedule(sched)
    return _serialize_schedule(sched)


@router.patch("/schedules/{schedule_id}")
async def patch_schedule(
    schedule_id: str,
    body: SchedulePatchBody,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    sched = await db.get(Schedule, schedule_id)
    if sched is None:
        raise AppError("NOT_FOUND", "定时计划不存在", status_code=404)
    if body.name is not None:
        sched.name = body.name.strip()
    if body.cron_expr is not None:
        sched.cron_expr = body.cron_expr.strip()
    if body.timezone is not None:
        sched.timezone = body.timezone
    if body.task_template_json is not None:
        sched.task_template_json = body.task_template_json
    if body.is_enabled is not None:
        sched.is_enabled = body.is_enabled

    try:
        _, next_fire = parse_cron_next_run(sched.cron_expr, sched.timezone)
    except Exception as exc:
        raise AppError("BAD_REQUEST", f"非法 Cron 表达式：{exc}", status_code=400) from exc
    sched.next_run_at = next_fire if sched.is_enabled else None
    sched.updated_at = utc_now()
    await db.commit()
    scheduler_manager.register_schedule(sched)
    return _serialize_schedule(sched)


@router.post("/schedules/{schedule_id}/toggle")
async def toggle_schedule(
    schedule_id: str,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    sched = await db.get(Schedule, schedule_id)
    if sched is None:
        raise AppError("NOT_FOUND", "定时计划不存在", status_code=404)
    sched.is_enabled = not sched.is_enabled
    _, next_fire = parse_cron_next_run(sched.cron_expr, sched.timezone)
    sched.next_run_at = next_fire if sched.is_enabled else None
    sched.updated_at = utc_now()
    await db.commit()
    scheduler_manager.register_schedule(sched)
    return _serialize_schedule(sched)


@router.post("/schedules/{schedule_id}/run-now")
async def run_schedule_now(
    schedule_id: str,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    sched = await db.get(Schedule, schedule_id)
    if sched is None:
        raise AppError("NOT_FOUND", "定时计划不存在", status_code=404)
    tid = await trigger_schedule_execution(schedule_id)
    return {"schedule_id": schedule_id, "task_id": tid}


@router.delete("/schedules/{schedule_id}", status_code=204)
async def delete_schedule(
    schedule_id: str,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Response:
    sched = await db.get(Schedule, schedule_id)
    if sched is None:
        raise AppError("NOT_FOUND", "定时计划不存在", status_code=404)
    scheduler_manager.remove_schedule(schedule_id)
    await db.delete(sched)
    await db.commit()
    return Response(status_code=204)


# -------------------- Project CI API Tokens (FR-F15-02) --------------------


class ApiTokenCreateBody(BaseModel):
    project_id: str
    name: str = Field(min_length=1, max_length=128)


def _hash_api_token(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


@router.get("/api-tokens")
async def list_api_tokens(
    project_id: str = Query(...),
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    rows = (
        (
            await db.execute(
                select(ApiToken)
                .where(ApiToken.project_id == project_id)
                .order_by(ApiToken.created_at.desc())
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
                "name": r.name,
                "token_prefix": r.token_prefix,
                "is_revoked": r.is_revoked,
                "revoked_at": r.revoked_at.isoformat() if r.revoked_at else None,
                "last_used_at": r.last_used_at.isoformat() if r.last_used_at else None,
                "created_at": r.created_at.isoformat(),
            }
            for r in rows
        ],
        "total": len(rows),
    }


@router.post("/api-tokens", status_code=201)
async def create_api_token(
    body: ApiTokenCreateBody,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    raw_token = f"mat_ci_{secrets.token_urlsafe(28)}"
    now = utc_now()
    tok = ApiToken(
        id=new_id(),
        project_id=body.project_id,
        name=body.name.strip(),
        token_prefix=raw_token[:14] + "...",
        token_hash=_hash_api_token(raw_token),
        is_revoked=False,
        created_by=user.id,
        created_at=now,
    )
    db.add(tok)
    await db.commit()
    return {
        "id": tok.id,
        "project_id": tok.project_id,
        "name": tok.name,
        "token_prefix": tok.token_prefix,
        "token": raw_token,  # Shown ONCE at creation!
        "created_at": tok.created_at.isoformat(),
    }


@router.post("/api-tokens/{token_id}/revoke")
async def revoke_api_token(
    token_id: str,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    tok = await db.get(ApiToken, token_id)
    if tok is None:
        raise AppError("NOT_FOUND", "API Token 不存在", status_code=404)
    now = utc_now()
    tok.is_revoked = True
    tok.revoked_at = now
    await db.commit()
    return {"id": tok.id, "is_revoked": True, "revoked_at": now.isoformat()}


# -------------------- CI Trigger & Short-Wait / Poll Endpoints (FR-F15-02 / AC-F15-02) --------------------


async def _require_ci_token(
    x_api_token: str | None = Header(default=None),
    db: AsyncSession = Depends(get_db),
) -> ApiToken:
    if not x_api_token:
        raise AppError("UNAUTHORIZED", "缺少 X-API-Token 请求头", status_code=401)
    h = _hash_api_token(x_api_token.strip())
    tok = (await db.execute(select(ApiToken).where(ApiToken.token_hash == h))).scalar_one_or_none()
    if tok is None or tok.is_revoked:
        raise AppError("UNAUTHORIZED", "CI API Token 无效或已被吊销", status_code=401)
    tok.last_used_at = utc_now()
    await db.commit()
    return tok


class CITriggerBody(BaseModel):
    app_id: str = ""
    package_id: str | None = None
    package_url: str | None = None
    suite_id: str
    device_tag: str | None = None
    device_ids: list[str] = Field(default_factory=list)
    env_credential_id: str | None = None
    install_strategy: str = Field(
        default="LAUNCH_ONLY", pattern=r"^(CLEAN_INSTALL|UPGRADE_INSTALL|LAUNCH_ONLY)$"
    )
    wait: bool = False
    wait_timeout_s: float = Field(default=55.0, ge=0.1, le=55.0)
    callback_url: str | None = None


@router.post("/ci/trigger")
async def ci_trigger_regression(
    body: CITriggerBody,
    tok: ApiToken = Depends(_require_ci_token),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """FR-F15-02 / AC-F15-02: Trigger regression via X-API-Token.
    wait=false -> immediate 200 {task_id, status};
    wait=true -> blocks up to 55s (returns 200 summary.json if finished, else 202 {task_id, status: RUNNING}).
    """
    su = await db.get(Suite, body.suite_id)
    if su is None or su.deleted_at is not None or su.project_id != tok.project_id:
        raise AppError("NOT_FOUND", "指定测试套件不存在或不属于当前项目", status_code=404)

    dev_ids = list(body.device_ids)
    if not dev_ids:
        all_devs = (
            (await db.execute(select(Device).where(Device.status != "OFFLINE"))).scalars().all()
        )
        if body.device_tag:
            dev_ids = [d.id for d in all_devs if body.device_tag in (d.tags_json or [])]
        else:
            dev_ids = [d.id for d in all_devs[:1]]
    if not dev_ids:
        raise AppError("BAD_REQUEST", "没有匹配条件的在线设备", status_code=400)

    case_ids = list(su.case_ids_json or [])
    if not case_ids:
        raise AppError("BAD_REQUEST", "测试套件下没有用例", status_code=400)

    resolved_package_id = body.package_id
    resolved_app_id = body.app_id
    if not resolved_package_id and body.package_url:
        import httpx as _httpx

        from mat_server.api.apps import MAX_APK_BYTES, _ingest_apk_file
        from mat_server.core.config import get_settings as _get_settings

        url = body.package_url.strip()
        if not url.startswith(("http://", "https://")):
            raise AppError("BAD_REQUEST", "package_url 仅支持 http/https", status_code=400)
        tmp_dir = _get_settings().data_dir_resolved / "tmp"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        tmp_path = tmp_dir / f"ci_{new_id()}.apk"
        hasher = hashlib.sha256()
        total_bytes = 0
        try:
            async with _httpx.AsyncClient(timeout=120.0, follow_redirects=True) as client:
                async with client.stream("GET", url) as resp:
                    if resp.status_code >= 400:
                        raise AppError(
                            "BAD_REQUEST",
                            f"拉取 CI 安装包失败：HTTP {resp.status_code}",
                            status_code=400,
                        )
                    with tmp_path.open("wb") as fp:
                        async for chunk in resp.aiter_bytes(1024 * 1024):
                            total_bytes += len(chunk)
                            if total_bytes > MAX_APK_BYTES:
                                raise AppError(
                                    "BAD_REQUEST", "远程 APK 超过 1GB 限制", status_code=400
                                )
                            hasher.update(chunk)
                            fp.write(chunk)
            app_row, pkg_row, _ = await _ingest_apk_file(
                db=db,
                project_id=tok.project_id,
                temp_path=tmp_path,
                sha256_hex=hasher.hexdigest(),
                file_size=total_bytes,
                source="URL",
                source_url=url,
            )
            resolved_package_id = pkg_row.id
            resolved_app_id = resolved_app_id or app_row.app_id
        except AppError:
            tmp_path.unlink(missing_ok=True)
            raise
        except Exception as exc:
            tmp_path.unlink(missing_ok=True)
            raise AppError("BAD_REQUEST", f"拉取 CI 安装包失败：{exc}", status_code=400) from exc

    now = utc_now()
    task = Task(
        id=new_id(),
        project_id=tok.project_id,
        name=f"[CI] {su.name} ({now.strftime('%m-%d %H:%M')})",
        type="REGRESSION",
        source_type="REPO" if resolved_package_id else "INSTALLED",
        package_id=resolved_package_id,
        installed_app_id=resolved_app_id,
        install_strategy=body.install_strategy,
        suite_id=su.id,
        case_ids_json=case_ids,
        env_credential_id=body.env_credential_id,
        callback_url=(body.callback_url or "").strip(),
        options_json={"callback_url": body.callback_url} if body.callback_url else {},
        status="PENDING",
        stats_json={},
        trigger_type="CI",
        created_at=now,
        updated_at=now,
    )
    db.add(task)

    for did in dev_ids:
        tr = TaskRun(
            id=new_id(),
            task_id=task.id,
            device_id=did,
            status="PENDING",
            enqueued_at=now,
            created_at=now,
        )
        db.add(tr)
        if su.setup_case_id:
            sc = await db.get(TestCase, su.setup_case_id)
            if sc and sc.deleted_at is None:
                db.add(
                    CaseRun(
                        id=new_id(),
                        task_id=task.id,
                        task_run_id=tr.id,
                        device_id=did,
                        case_id=sc.id,
                        case_version=sc.current_version,
                        is_suite_setup=True,
                        status="QUEUED",
                        created_at=now,
                    )
                )
        for cid in case_ids:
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
                        device_id=did,
                        case_id=c.id,
                        case_version=c.current_version,
                        is_suite_setup=False,
                        data_row_index=r_idx,
                        data_row_json=r_data,
                        status="QUEUED",
                        created_at=now,
                    )
                )

    task_id = task.id
    await db.commit()

    for did in dev_ids:
        await dispatch_pending_for_device(did)

    if not body.wait:
        return JSONResponse(status_code=200, content={"task_id": task_id, "status": "PENDING"})

    # Short-wait loop capped at <= 55 seconds (FR-F15-02 / AC-F15-02)
    deadline = asyncio.get_running_loop().time() + min(55.0, body.wait_timeout_s)
    factory = get_session_factory()
    while asyncio.get_running_loop().time() < deadline:
        async with factory() as poll_db:
            cur = await poll_db.get(Task, task_id)
            if cur is not None and cur.status in ("FINISHED", "CANCELLED"):
                summary = await build_summary_json(poll_db, cur, report_version=1)
                return JSONResponse(status_code=200, content=summary)
        await asyncio.sleep(0.25)

    return JSONResponse(status_code=202, content={"task_id": task_id, "status": "RUNNING"})


@router.get("/ci/tasks/{task_id}")
async def ci_poll_task(
    task_id: str,
    tok: ApiToken = Depends(_require_ci_token),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    task = await db.get(Task, task_id)
    if task is None or task.project_id != tok.project_id:
        raise AppError("NOT_FOUND", "任务不存在或无权访问", status_code=404)
    if task.status in ("FINISHED", "CANCELLED"):
        return await build_summary_json(db, task, report_version=1)
    crs = (await db.execute(select(CaseRun).where(CaseRun.task_id == task_id))).scalars().all()
    done = sum(
        1 for c in crs if c.status in ("PASSED", "HEALED_PASS", "FAILED", "BLOCKED", "SKIPPED")
    )
    return {
        "task_id": task.id,
        "status": task.status,
        "progress": {"done": done, "total": len(crs)},
    }


# -------------------- Maintenance Tiered Cleanup (FR-F15-04 / AC-F15-03) --------------------


class CleanupBody(BaseModel):
    project_id: str | None = None
    passed_artifact_days: int | None = Field(default=None, ge=0, le=365)
    issue_artifact_days: int | None = Field(default=None, ge=0, le=365)


@router.post("/maintenance/cleanup")
async def manual_artifact_cleanup(
    body: CleanupBody,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    return await run_tiered_artifact_cleanup(
        db,
        project_id=body.project_id,
        passed_days_override=body.passed_artifact_days,
        issue_days_override=body.issue_artifact_days,
    )
