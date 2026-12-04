"""Worker -> Server internal HTTP endpoints: artifacts, APK download & 4-Agent AI endpoints (X-Worker-Token, ADR-02)."""

from __future__ import annotations

import hmac
import json
from typing import Any

from fastapi import APIRouter, Depends, File, Form, Header, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from mat_server.agents.service import (
    run_ai_assert,
    run_explorer_plan,
    run_l2_confirm,
    run_l2_popup,
    run_tier5_heal,
)
from mat_server.core.config import get_settings
from mat_server.core.errors import AppError
from mat_server.db.session import get_db
from mat_server.models.orm import AppPackage
from mat_server.storage.local import LocalStorageBackend

router = APIRouter(prefix="/internal", tags=["internal"])


def require_worker_token(x_worker_token: str | None = Header(default=None)) -> None:
    expected = get_settings().aa_worker_token
    if not x_worker_token or not hmac.compare_digest(x_worker_token, expected):
        raise AppError("UNAUTHORIZED", "无效的 Worker Token", status_code=401)


@router.post("/artifacts")
async def upload_step_artifacts(
    meta_json: str = Form(...),
    screenshot_before: UploadFile | None = File(default=None),
    screenshot_after: UploadFile | None = File(default=None),
    som_image: UploadFile | None = File(default=None),
    hierarchy_gz: UploadFile | None = File(default=None),
    hierarchy_zip: UploadFile | None = File(default=None),
    log_file: UploadFile | None = File(default=None),
    _: None = Depends(require_worker_token),
) -> dict[str, Any]:
    meta = json.loads(meta_json)
    task_run_id = str(meta.get("task_run_id") or "misc")
    case_run_id = str(meta.get("case_run_id") or "run")
    step_id = str(meta.get("step_id") or "step")
    prefix = f"runs/{task_run_id}/{case_run_id}"
    storage = LocalStorageBackend(get_settings().data_dir_resolved)

    out: dict[str, str] = {
        "screenshot_before_path": str(meta.get("reuse_before_ref") or ""),
        "screenshot_after_path": "",
        "som_image_path": "",
        "hierarchy_path": "",
        "hierarchy_archive_path": "",
        "log_file_path": "",
    }
    if screenshot_before is not None:
        out["screenshot_before_path"] = storage.put(
            f"{prefix}/{step_id}_before.webp", await screenshot_before.read()
        )
    if screenshot_after is not None:
        out["screenshot_after_path"] = storage.put(
            f"{prefix}/{step_id}_after.webp", await screenshot_after.read()
        )
    if som_image is not None:
        out["som_image_path"] = storage.put(f"{prefix}/{step_id}_som.webp", await som_image.read())
    if hierarchy_gz is not None:
        out["hierarchy_path"] = storage.put(
            f"{prefix}/{step_id}_hierarchy.xml.gz", await hierarchy_gz.read()
        )
    if hierarchy_zip is not None:
        out["hierarchy_archive_path"] = storage.put(
            f"{prefix}/hierarchies.zip", await hierarchy_zip.read()
        )
    if log_file is not None:
        out["log_file_path"] = storage.put(f"runs/{task_run_id}/logcat.log", await log_file.read())
    return out


@router.get("/packages/{package_id}/download")
async def download_package_for_worker(
    package_id: str,
    _: None = Depends(require_worker_token),
    db: AsyncSession = Depends(get_db),
) -> FileResponse:
    pkg = await db.get(AppPackage, package_id)
    if pkg is None:
        raise AppError("NOT_FOUND", "安装包不存在", status_code=404)
    storage = LocalStorageBackend(get_settings().data_dir_resolved)
    resolved = storage.resolve_existing(pkg.file_path)
    if resolved is None:
        raise AppError("NOT_FOUND", "安装包文件已丢失", status_code=404)
    return FileResponse(
        resolved,
        media_type="application/vnd.android.package-archive",
        headers={"X-File-SHA256": pkg.sha256},
    )


@router.get("/case-assets/{case_id}/{asset_name}")
async def download_case_asset_for_worker(
    case_id: str,
    asset_name: str,
    _: None = Depends(require_worker_token),
    db: AsyncSession = Depends(get_db),
) -> FileResponse:
    """Gap 3: Serve uploaded CaseAsset template slice to Worker for Tier 3 OpenCV template matching."""
    from sqlalchemy import select as _select

    from mat_server.models.orm import CaseAsset

    asset = (
        await db.execute(
            _select(CaseAsset)
            .where(CaseAsset.case_id == case_id, CaseAsset.asset_name == asset_name)
            .order_by(CaseAsset.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if asset is None:
        raise AppError("NOT_FOUND", "用例图像切片不存在", status_code=404)
    storage = LocalStorageBackend(get_settings().data_dir_resolved)
    resolved = storage.resolve_existing(asset.file_path)
    if resolved is None:
        raise AppError("NOT_FOUND", "切片文件已丢失", status_code=404)
    return FileResponse(resolved)


# -------------------- Worker -> Server AI Agent Endpoints (M08 / F11) --------------------


class AgentHealBody(BaseModel):
    project_id: str
    task_id: str | None = None
    case_run_id: str | None = None
    step_id: str
    action: str = "TAP"
    desc: str
    page_hint: dict[str, Any] | None = None
    current_activity: str = ""
    current_simhash: str = ""
    clean_image_b64: str
    som_image_b64: str
    controls_list: list[dict[str, Any]] = Field(default_factory=list)
    orig_w: int = 1080
    orig_h: int = 2400
    resized_w: int = 720
    resized_h: int = 1600
    baseline_crop_b64: str | None = None


class AgentAssertBody(BaseModel):
    project_id: str
    task_id: str | None = None
    case_run_id: str | None = None
    step_id: str
    prompt: str
    clean_image_b64: str
    visible_texts: list[str] = Field(default_factory=list)
    orig_w: int = 1080
    orig_h: int = 2400
    resized_w: int = 720
    resized_h: int = 1600


class AgentConfirmBody(BaseModel):
    project_id: str
    task_id: str | None = None
    case_run_id: str | None = None
    step_id: str = ""
    signal_type: str
    clean_image_b64: str
    visible_texts: list[str] = Field(default_factory=list)


class AgentPopupBody(BaseModel):
    project_id: str
    task_id: str | None = None
    case_run_id: str | None = None
    step_id: str = ""
    clean_image_b64: str
    som_image_b64: str
    controls_list: list[dict[str, Any]] = Field(default_factory=list)


@router.post("/agent/heal")
async def internal_agent_heal(
    body: AgentHealBody,
    _: None = Depends(require_worker_token),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    return await run_tier5_heal(db, **body.model_dump())


@router.post("/agent/assert")
async def internal_agent_assert(
    body: AgentAssertBody,
    _: None = Depends(require_worker_token),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    return await run_ai_assert(db, **body.model_dump())


@router.post("/agent/confirm")
async def internal_agent_confirm(
    body: AgentConfirmBody,
    _: None = Depends(require_worker_token),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    return await run_l2_confirm(
        db,
        project_id=body.project_id,
        task_id=body.task_id,
        case_run_id=body.case_run_id,
        signal_type=body.signal_type,
        clean_image_b64=body.clean_image_b64,
        visible_texts=body.visible_texts,
    )


@router.post("/agent/popup")
async def internal_agent_popup(
    body: AgentPopupBody,
    _: None = Depends(require_worker_token),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    return await run_l2_popup(
        db,
        project_id=body.project_id,
        task_id=body.task_id,
        case_run_id=body.case_run_id,
        clean_image_b64=body.clean_image_b64,
        som_image_b64=body.som_image_b64,
        controls_list=body.controls_list,
    )


class AgentExploreStepBody(BaseModel):
    project_id: str
    exploration_id: str | None = None
    task_id: str | None = None
    activity: str = ""
    nav_title: str = ""
    bottom_tab: str = ""
    test_intent: str = ""
    visited_summaries: list[str] = Field(default_factory=list)
    ineffective_marks: list[int] = Field(default_factory=list)
    clean_image_b64: str
    som_image_b64: str
    controls_list: list[dict[str, Any]] = Field(default_factory=list)
    orig_h: int = 2400


@router.post("/agent/explore-step")
async def internal_agent_explore_step(
    body: AgentExploreStepBody,
    _: None = Depends(require_worker_token),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """PRD 10.3: Called ONCE when Worker enters a newly discovered page fingerprint."""
    res = await run_explorer_plan(db, **body.model_dump())
    if body.exploration_id and res.get("ai_call_id"):
        from mat_server.models.orm import Exploration, ModelCallLog

        exp = await db.get(Exploration, body.exploration_id)
        log = await db.get(ModelCallLog, res["ai_call_id"])
        if exp is not None:
            exp.llm_calls = (exp.llm_calls or 0) + 1
            if log is not None:
                exp.token_used = (exp.token_used or 0) + log.input_tokens + log.output_tokens
            await db.commit()
    return res


class ExploreReportBody(BaseModel):
    exploration_id: str
    event: str = Field(pattern=r"^(NODE|EDGE|STEP|TAKEOVER|BUG|FINISH)$")
    payload: dict[str, Any] = Field(default_factory=dict)


class ExploreAcquireAccountBody(BaseModel):
    project_id: str
    task_run_id: str
    exploration_id: str | None = None
    account_tag: str | None = None


@router.post("/explore/acquire-account")
async def acquire_account_for_explore(
    body: ExploreAcquireAccountBody,
    _: None = Depends(require_worker_token),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """On-demand dynamic account pool acquisition during exploration when a login screen is reached."""
    from sqlalchemy import select

    from mat_server.core.security import decrypt_secret
    from mat_server.models.orm import Account
    from mat_server.services.log_service import add_exec_log

    rows = (
        (
            await db.execute(
                select(Account)
                .where(Account.project_id == body.project_id, Account.deleted_at.is_(None))
                .order_by(Account.created_at.asc())
            )
        )
        .scalars()
        .all()
    )
    # Reuse account already locked to this task_run, or lock first idle matching account
    acct = next((a for a in rows if a.occupied_by_task_run_id == body.task_run_id), None)
    if acct is None:
        if body.account_tag:
            acct = next(
                (
                    a
                    for a in rows
                    if body.account_tag in (a.tags_json or []) and not a.occupied_by_task_run_id
                ),
                None,
            )
        if acct is None:
            acct = next((a for a in rows if not a.occupied_by_task_run_id), None)
        if acct is None:
            return {"acquired": False, "account": None}
        now = utc_now()
        acct.occupied_by_task_run_id = body.task_run_id
        acct.occupied_at = now
        acct.updated_at = now
        add_exec_log(
            db,
            module="EXPLORE",
            event_code="EXPLORE_ACCOUNT_ACQUIRED",
            message=f"探索过程遇到登录页，已动态从账号池领取账号「{acct.alias}」({acct.username})",
            level="INFO",
            source="SERVER",
            detail={"account_id": acct.id, "alias": acct.alias, "username": acct.username},
            project_id=body.project_id,
            task_run_id=body.task_run_id,
            exploration_id=body.exploration_id,
        )
        await db.commit()

    secret_plain = (
        decrypt_secret(acct.secret_encrypted, get_settings().aa_secret_key)
        if acct.secret_encrypted
        else ""
    )
    return {
        "acquired": True,
        "account": {
            "id": acct.id,
            "alias": acct.alias,
            "username": acct.username,
            "password": secret_plain,
            "tags": list(acct.tags_json or []),
        },
    }


@router.post("/explore/report")
async def internal_explore_report(
    body: ExploreReportBody,
    _: None = Depends(require_worker_token),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Receive Worker exploration state-graph updates, L1 bugs, takeover alerts & completion."""
    from mat_server.models.orm import Device, Exploration, PageEdge, PageNode, Task, TaskRun
    from mat_server.services.hub import hub
    from mat_server.services.task_orchestrator import (
        record_bug_if_not_ignored,
        release_task_run_resources,
    )
    from mat_shared.ids import new_id, utc_now

    exp = await db.get(Exploration, body.exploration_id)
    if exp is None:
        raise AppError("NOT_FOUND", "探索会话不存在", status_code=404)

    now = utc_now()
    p = body.payload

    if body.event == "NODE":
        from mat_server.services.log_service import add_exec_log

        node_id = str(p.get("id") or new_id())
        existing = await db.get(PageNode, node_id)
        if existing is None:
            db.add(
                PageNode(
                    id=node_id,
                    exploration_id=exp.id,
                    activity=str(p.get("activity") or ""),
                    structure_simhash=str(p.get("structure_simhash") or ""),
                    exact_hash=str(p.get("exact_hash") or ""),
                    nav_title=str(p.get("nav_title") or ""),
                    bottom_tab=str(p.get("bottom_tab") or ""),
                    page_name=str(p.get("page_name") or ""),
                    page_summary=str(p.get("page_summary") or ""),
                    thumbnail_path=str(p.get("thumbnail_path") or ""),
                    control_plan_json=list(p.get("control_plan") or []),
                    controls_total=int(p.get("controls_total") or 0),
                    controls_tried=int(p.get("controls_tried") or 0),
                    is_guard_skipped=bool(p.get("is_guard_skipped", False)),
                    skip_reason=str(p.get("skip_reason") or ""),
                    pos_x=float(p.get("pos_x") or 0.0),
                    pos_y=float(p.get("pos_y") or 0.0),
                    created_at=now,
                )
            )
            exp.pages_covered = (exp.pages_covered or 0) + 1
            add_exec_log(
                db,
                module="EXPLORE",
                event_code="EXPLORE_PAGE_NEW",
                message=f"发现新页面「{p.get('page_name') or p.get('activity') or '未命名'}」（可点击 {p.get('controls_total', 0)} 个）",
                level="WARN" if p.get("is_guard_skipped") else "INFO",
                source="WORKER",
                detail={
                    "node_id": node_id,
                    "activity": p.get("activity", ""),
                    "simhash": p.get("structure_simhash", ""),
                    "guard_skipped": p.get("skip_reason", ""),
                },
                project_id=exp.project_id,
                task_id=exp.task_id,
                exploration_id=exp.id,
                device_id=exp.device_id,
            )
        else:
            existing.controls_tried = int(p.get("controls_tried", existing.controls_tried))
            existing.is_guard_skipped = bool(p.get("is_guard_skipped", existing.is_guard_skipped))
            if p.get("is_unreachable") is not None:
                existing.is_unreachable = bool(p["is_unreachable"])
            if p.get("skip_reason"):
                existing.skip_reason = str(p["skip_reason"])
        exp.updated_at = now
        await db.commit()
        return {"node_id": node_id}

    if body.event == "EDGE":
        from sqlalchemy import select as _select

        from_nid = str(p["from_node_id"])
        to_nid = str(p["to_node_id"])
        label = str(p.get("action_label") or "点击")
        # Bug #9 fix: Deduplicate identical (from_node, to_node, action_label) edges by incrementing hit_count
        existing_edge = (
            await db.execute(
                _select(PageEdge).where(
                    PageEdge.exploration_id == exp.id,
                    PageEdge.from_node_id == from_nid,
                    PageEdge.to_node_id == to_nid,
                    PageEdge.action_label == label,
                )
            )
        ).scalar_one_or_none()
        if existing_edge is not None:
            existing_edge.hit_count = (existing_edge.hit_count or 1) + 1
            exp.updated_at = now
            await db.commit()
            return {"edge_id": existing_edge.id}

        edge_id = str(p.get("id") or new_id())
        db.add(
            PageEdge(
                id=edge_id,
                exploration_id=exp.id,
                from_node_id=from_nid,
                to_node_id=to_nid,
                action_label=label,
                dsl_step_json=dict(p.get("dsl_step_json") or {}),
                is_effective=bool(p.get("is_effective", True)),
                is_reliable=bool(p.get("is_reliable", True)),
                hit_count=1,
                created_at=now,
            )
        )
        exp.updated_at = now
        await db.commit()
        return {"edge_id": edge_id}

    if body.event == "STEP":
        from mat_server.services.log_service import add_exec_log

        exp.steps_executed = int(p.get("steps_executed", (exp.steps_executed or 0) + 1))
        if exp.status == "PENDING":
            exp.status = "RUNNING"
            exp.started_at = exp.started_at or now
        exp.updated_at = now
        outcome = str(p.get("outcome") or "CONTINUE")
        act_txt = str(p.get("action") or "")
        from_pg = str(p.get("from_page") or "")
        to_pg = str(p.get("to_page") or "")
        if act_txt:
            msg = (
                f"步骤 #{exp.steps_executed}：{from_pg} → {act_txt}"
                + (f" → 进入「{to_pg}」" if to_pg and outcome != "INEFFECTIVE" else "")
                + ("（无变化/跳过）" if outcome == "INEFFECTIVE" else "")
            )
            add_exec_log(
                db,
                module="EXPLORE",
                event_code="EXPLORE_STEP",
                message=msg,
                level="INFO",
                source="WORKER",
                detail={
                    "step": exp.steps_executed,
                    "outcome": outcome,
                    "from_page": from_pg,
                    "to_page": to_pg,
                },
                project_id=exp.project_id,
                task_id=exp.task_id,
                exploration_id=exp.id,
                device_id=exp.device_id,
            )
        await db.commit()
        await hub.broadcast_ui(
            "explore.step",
            {"exploration_id": exp.id, "steps_executed": exp.steps_executed, **p},
            project_id=exp.project_id,
        )
        return {"ok": True}

    if body.event == "BUG":
        dev = await db.get(Device, exp.device_id)
        bug = await record_bug_if_not_ignored(
            db,
            project_id=exp.project_id,
            app_id_str=exp.app_id_str,
            bug_type=str(p.get("bug_type") or "CRASH"),
            page_fp=str(p.get("page_fp") or ""),
            detail_text=str(p.get("detail") or ""),
            title=str(p.get("title") or "[探索发现缺陷]"),
            task_id=exp.task_id,
            task_run_id=exp.task_run_id or exp.task_id,
            device_snapshot={"model": dev.model, "serial": dev.serial} if dev else {},
            evidence=dict(p.get("evidence") or {}),
        )
        if bug is not None:
            exp.bugs_found = (exp.bugs_found or 0) + 1
            exp.updated_at = now
        await db.commit()
        return {"bug_id": bug.id if bug else None}

    if body.event == "TAKEOVER":
        from mat_server.services.log_service import add_exec_log
        from mat_server.services.notify_service import dispatch_event_notifications

        exp.status = "WAITING_TAKEOVER"
        exp.takeover_reason = str(p.get("reason") or "遇到验证码、登录或阻塞页面，需人工接管")
        exp.updated_at = now
        add_exec_log(
            db,
            module="EXPLORE",
            event_code="EXPLORE_TAKEOVER",
            message=f"探索暂停请求人工接管：{exp.takeover_reason}",
            level="WARN",
            source="WORKER",
            detail={"reason": exp.takeover_reason},
            project_id=exp.project_id,
            task_id=exp.task_id,
            exploration_id=exp.id,
            device_id=exp.device_id,
        )
        await dispatch_event_notifications(
            db,
            project_id=exp.project_id,
            trigger_event="TAKEOVER",
            task_id=exp.task_id,
            payload={
                "subject": f"[需人工接管] 探索 {exp.name}",
                "exploration_id": exp.id,
                "reason": exp.takeover_reason,
            },
        )
        await db.commit()
        await hub.broadcast_ui(
            "takeover.requested",
            {
                "exploration_id": exp.id,
                "name": exp.name,
                "device_id": exp.device_id,
                "reason": exp.takeover_reason,
            },
            project_id=exp.project_id,
        )
        return {"ok": True}

    if body.event == "FINISH":
        from mat_server.services.log_service import add_exec_log

        exp.status = str(p.get("status") or "FINISHED")
        fail_reason = str(p.get("reason") or "").strip()
        if exp.status == "FAILED" and fail_reason:
            exp.takeover_reason = fail_reason
        exp.finished_at = now
        exp.updated_at = now
        add_exec_log(
            db,
            module="EXPLORE",
            event_code="EXPLORE_FINISH",
            message=f"探索结束（状态={exp.status}，覆盖 {exp.pages_covered} 页，执行 {exp.steps_executed} 步，发现 {exp.bugs_found} 缺陷）"
            + (f" · 原因：{fail_reason}" if fail_reason else ""),
            level="ERROR" if exp.status == "FAILED" else "INFO",
            source="WORKER",
            detail={
                "status": exp.status,
                "pages_covered": exp.pages_covered,
                "steps_executed": exp.steps_executed,
                "bugs_found": exp.bugs_found,
                "token_used": exp.token_used,
            },
            project_id=exp.project_id,
            task_id=exp.task_id,
            exploration_id=exp.id,
            device_id=exp.device_id,
        )
        task = await db.get(Task, exp.task_id)
        if task is not None:
            task.status = "FINISHED" if exp.status != "CANCELLED" else "CANCELLED"
            task.finished_at = now
            task.updated_at = now
        if exp.task_run_id:
            tr = await db.get(TaskRun, exp.task_run_id)
            if tr is not None:
                tr.status = "FINISHED"
                tr.finished_at = now
                await release_task_run_resources(db, tr)
        await db.commit()
        await hub.broadcast_ui(
            "explore.step",
            {"exploration_id": exp.id, "status": exp.status, "finished": True},
            project_id=exp.project_id,
        )
        return {"ok": True}

    return {"ok": True}


class WorkerLogItem(BaseModel):
    module: str
    event_code: str
    message: str
    level: str = "INFO"
    detail: dict[str, Any] = Field(default_factory=dict)
    project_id: str | None = None
    task_id: str | None = None
    task_run_id: str | None = None
    case_run_id: str | None = None
    step_run_id: str | None = None
    exploration_id: str | None = None
    bug_id: str | None = None
    device_id: str | None = None
    device_serial: str | None = None


class WorkerLogBatchBody(BaseModel):
    items: list[WorkerLogItem] = Field(min_length=1, max_length=200)


@router.post("/logs")
async def ingest_worker_logs(
    body: WorkerLogBatchBody,
    _: None = Depends(require_worker_token),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Receive structured full-lifecycle execution logs from Worker nodes & broadcast to /ws/ui."""
    from sqlalchemy import select as _select

    from mat_server.models.orm import Device
    from mat_server.services.hub import hub
    from mat_server.services.log_service import add_exec_log, serialize_exec_log

    serials = {it.device_serial for it in body.items if it.device_serial and not it.device_id}
    dev_by_serial: dict[str, str] = {}
    if serials:
        devs = (await db.execute(_select(Device).where(Device.serial.in_(serials)))).scalars().all()
        dev_by_serial = {d.serial: d.id for d in devs}

    rows = []
    for it in body.items:
        resolved_dev_id = it.device_id or (
            dev_by_serial.get(it.device_serial) if it.device_serial else None
        )
        rows.append(
            add_exec_log(
                db,
                module=it.module,
                event_code=it.event_code,
                message=it.message,
                level=it.level,
                source="WORKER",
                detail=it.detail,
                project_id=it.project_id,
                task_id=it.task_id,
                task_run_id=it.task_run_id,
                case_run_id=it.case_run_id,
                step_run_id=it.step_run_id,
                exploration_id=it.exploration_id,
                bug_id=it.bug_id,
                device_id=resolved_dev_id,
            )
        )
    await db.commit()
    for row in rows:
        await hub.broadcast_ui("execution.log", serialize_exec_log(row), project_id=row.project_id)
    return {"ingested": len(rows)}
