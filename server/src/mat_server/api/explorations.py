"""Bounded Autonomous Exploration, State Graph Merge/Split & Case Draft Pool endpoints (M09 / F12 & F13)."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import networkx as nx
from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from mat_server.agents.service import run_draft_generation
from mat_server.api.deps import get_current_user
from mat_server.core.config import get_settings
from mat_server.core.errors import AppError
from mat_server.core.security import decrypt_secret
from mat_server.db.session import get_db
from mat_server.models.orm import (
    Account,
    AppPackage,
    CaseDraft,
    CaseRun,
    CaseVersion,
    Device,
    EnvCredential,
    Exploration,
    PageEdge,
    PageFingerprintAlias,
    PageNode,
    Project,
    Task,
    TaskRun,
    TestCase,
    User,
)
from mat_server.services.hub import hub
from mat_server.services.task_orchestrator import release_task_run_resources
from mat_server.storage.local import LocalStorageBackend
from mat_shared.dsl.models import ActionType
from mat_shared.ids import new_id, utc_now
from mat_shared.rules.defaults import default_project_settings

router = APIRouter(prefix="/api/v1", tags=["explorations"])

_ASSERT_ACTIONS = {
    ActionType.ASSERT_EXISTS.value,
    ActionType.ASSERT_NOT_EXISTS.value,
    ActionType.ASSERT_TEXT.value,
    ActionType.ASSERT_PAGE.value,
    ActionType.AI_ASSERT.value,
}


def _count_asserts(dsl_json: dict[str, Any]) -> int:
    cnt = 0
    for st in dsl_json.get("steps") or []:
        if str(st.get("action") or "") in _ASSERT_ACTIONS:
            cnt += 1
    return cnt


def _fp_key(node: PageNode) -> str:
    return f"{node.activity}|{node.structure_simhash}|{node.bottom_tab}"


def _serialize_exploration(e: Exploration) -> dict[str, Any]:
    return {
        "id": e.id,
        "project_id": e.project_id,
        "task_id": e.task_id,
        "task_run_id": e.task_run_id,
        "device_id": e.device_id,
        "app_id_str": e.app_id_str,
        "name": e.name,
        "test_intent": e.test_intent,
        "config_json": e.config_json,
        "status": e.status,
        "takeover_reason": e.takeover_reason,
        "pages_covered": e.pages_covered,
        "steps_executed": e.steps_executed,
        "llm_calls": e.llm_calls,
        "token_used": e.token_used,
        "bugs_found": e.bugs_found,
        "started_at": e.started_at.isoformat() if e.started_at else None,
        "finished_at": e.finished_at.isoformat() if e.finished_at else None,
        "created_at": e.created_at.isoformat(),
    }


def _serialize_draft(d: CaseDraft) -> dict[str, Any]:
    return {
        "id": d.id,
        "project_id": d.project_id,
        "exploration_id": d.exploration_id,
        "title": d.title,
        "source_path_json": d.source_path_json,
        "dsl_json": d.dsl_json,
        "step_count": len((d.dsl_json or {}).get("steps") or []),
        "assert_count": d.assert_count,
        "status": d.status,
        "adopted_case_id": d.adopted_case_id,
        "last_trial_status": d.last_trial_status,
        "last_trial_result_json": d.last_trial_result_json,
        "created_at": d.created_at.isoformat(),
        "updated_at": d.updated_at.isoformat(),
    }


# -------------------- F12 Explorations --------------------


class ExplorationCreateBody(BaseModel):
    project_id: str
    device_id: str
    name: str = Field(min_length=1, max_length=191)
    source_type: str = Field(default="INSTALLED", pattern=r"^(REPO|URL|INSTALLED)$")
    app_id_str: str = ""
    package_id: str | None = None
    package_url: str | None = None
    install_strategy: str = Field(
        default="LAUNCH_ONLY", pattern=r"^(CLEAN_INSTALL|UPGRADE_INSTALL|LAUNCH_ONLY)$"
    )
    test_intent: str = ""
    max_steps: int = Field(default=80, ge=5, le=300)
    max_duration_min: int = Field(default=20, ge=1, le=120)
    token_budget: int = Field(default=200000, ge=1000, le=2000000)
    login_case_id: str | None = None
    env_credential_id: str | None = None
    account_id: str | None = None
    account_tag: str | None = None
    activity_blacklist: list[str] = Field(default_factory=list)


class ExplorationControlBody(BaseModel):
    command: str = Field(pattern=r"^(PAUSE|RESUME|STOP)$")


class ExplorationRetryBody(BaseModel):
    device_id: str | None = None


_RETRYABLE_EXPLORATION_STATUSES = frozenset({"FINISHED", "FAILED", "STOPPED", "CANCELLED"})
_RETRY_NAME_SUFFIX = " · 重试"


class GraphMergeBody(BaseModel):
    target_node_id: str
    source_node_id: str


class GraphSplitBody(BaseModel):
    node_id: str


class DraftFromGraphBody(BaseModel):
    node_ids: list[str] = Field(default_factory=list)
    edge_ids: list[str] = Field(default_factory=list)
    title: str = ""


@router.get("/explorations")
async def list_explorations(
    project_id: str = Query(...),
    status: str = Query(default=""),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=100),
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(Exploration).where(Exploration.project_id == project_id)
    if status:
        stmt = stmt.where(Exploration.status == status)
    total = int((await db.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one())
    rows = (
        (
            await db.execute(
                stmt.order_by(Exploration.created_at.desc()).offset((page - 1) * size).limit(size)
            )
        )
        .scalars()
        .all()
    )
    return {
        "items": [_serialize_exploration(r) for r in rows],
        "total": total,
        "page": page,
        "size": size,
    }


@router.post("/explorations", status_code=201)
async def create_exploration(
    body: ExplorationCreateBody,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    dev = await db.get(Device, body.device_id)
    if dev is None:
        raise AppError("NOT_FOUND", "目标设备不存在", status_code=404)

    app_id = body.app_id_str.strip()
    resolved_package_id = body.package_id
    install_strategy = body.install_strategy
    if body.source_type == "URL" and body.package_url:
        import hashlib as _hashlib

        import httpx as _httpx

        from mat_server.api.apps import MAX_APK_BYTES, _ingest_apk_file

        url = body.package_url.strip()
        if not url.startswith(("http://", "https://")):
            raise AppError("BAD_REQUEST", "远程包地址仅支持 http/https", status_code=400)
        tmp_dir = get_settings().data_dir_resolved / "tmp"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        tmp_path = tmp_dir / f"exp_{new_id()}.apk"
        hasher = _hashlib.sha256()
        total_bytes = 0
        try:
            async with _httpx.AsyncClient(timeout=120.0, follow_redirects=True) as client:
                async with client.stream("GET", url) as resp:
                    if resp.status_code >= 400:
                        raise AppError(
                            "BAD_REQUEST",
                            f"拉取远程 APK 失败：HTTP {resp.status_code}",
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
                project_id=body.project_id,
                temp_path=tmp_path,
                sha256_hex=hasher.hexdigest(),
                file_size=total_bytes,
                source="URL",
                source_url=url,
            )
            resolved_package_id = pkg_row.id
            app_id = app_id or app_row.app_id
            if install_strategy == "LAUNCH_ONLY":
                install_strategy = "UPGRADE_INSTALL"
        except AppError:
            tmp_path.unlink(missing_ok=True)
            raise
        except Exception as exc:
            tmp_path.unlink(missing_ok=True)
            raise AppError("BAD_REQUEST", f"拉取远程 APK 失败：{exc}", status_code=400) from exc

    pkg_payload: dict[str, Any] = {
        "install_strategy": install_strategy,
        "installed_app_id": app_id,
    }
    if resolved_package_id:
        pkg = await db.get(AppPackage, resolved_package_id)
        if pkg is None:
            raise AppError("NOT_FOUND", "指定安装包不存在", status_code=404)
        app_id = app_id or str((pkg.meta_json or {}).get("package_name") or "")
        pkg_payload.update(
            {
                "id": pkg.id,
                "sha256": pkg.sha256,
                "app_id": app_id,
                "version_code": pkg.version_code,
                "version_name": pkg.version_name,
            }
        )
    if not app_id:
        raise AppError(
            "BAD_REQUEST",
            "请选择应用中心安装包、填写远程 APK URL 或指定设备已装应用包名",
            status_code=400,
        )

    now = utc_now()
    cfg = {
        "source_type": body.source_type,
        "package_id": resolved_package_id,
        "install_strategy": install_strategy,
        "max_steps": body.max_steps,
        "max_duration_min": body.max_duration_min,
        "token_budget": body.token_budget,
        "login_case_id": body.login_case_id,
        "env_credential_id": body.env_credential_id,
        "account_id": body.account_id,
        "account_tag": body.account_tag,
        "activity_blacklist": body.activity_blacklist,
    }

    task = Task(
        id=new_id(),
        project_id=body.project_id,
        name=body.name.strip(),
        type="EXPLORE",
        source_type="REPO" if resolved_package_id else "INSTALLED",
        package_id=resolved_package_id,
        installed_app_id=app_id,
        install_strategy=install_strategy,
        env_credential_id=body.env_credential_id,
        explore_config_json=cfg,
        status="RUNNING",
        stats_json={},
        trigger_type="MANUAL",
        created_by=user.id,
        started_at=now,
        created_at=now,
        updated_at=now,
    )
    db.add(task)
    tr = TaskRun(
        id=new_id(),
        task_id=task.id,
        device_id=dev.id,
        status="RUNNING",
        enqueued_at=now,
        started_at=now,
        created_at=now,
    )
    db.add(tr)
    exp = Exploration(
        id=new_id(),
        project_id=body.project_id,
        task_id=task.id,
        task_run_id=tr.id,
        device_id=dev.id,
        app_id_str=app_id,
        name=body.name.strip(),
        test_intent=body.test_intent.strip(),
        config_json=cfg,
        status="RUNNING",
        started_at=now,
        created_at=now,
        updated_at=now,
    )
    db.add(exp)

    # Load known fingerprint aliases for this app so exploration reuses prior merges
    aliases = (
        (
            await db.execute(
                select(PageFingerprintAlias).where(
                    PageFingerprintAlias.project_id == body.project_id,
                    PageFingerprintAlias.app_id_str == app_id,
                )
            )
        )
        .scalars()
        .all()
    )
    alias_map = {a.alias_key: a.canonical_key for a in aliases}

    proj = await db.get(Project, body.project_id)
    proj_rules = (proj.settings_json if proj else None) or default_project_settings()

    env_cred_payload: dict[str, Any] = {}
    if body.env_credential_id:
        ec = await db.get(EnvCredential, body.env_credential_id)
        if ec:
            env_cred_payload = {
                "whitelist_account": ec.whitelist_account,
                "fixed_captcha": decrypt_secret(
                    ec.fixed_captcha_encrypted, get_settings().aa_secret_key
                )
                if ec.fixed_captcha_encrypted
                else "",
            }

    login_case_dsl: dict[str, Any] | None = None
    if body.login_case_id:
        lc = await db.get(TestCase, body.login_case_id)
        if lc and lc.deleted_at is None:
            lver = (
                await db.execute(
                    select(CaseVersion).where(
                        CaseVersion.case_id == lc.id, CaseVersion.version == lc.current_version
                    )
                )
            ).scalar_one_or_none()
            if lver and isinstance(lver.dsl_json, dict):
                login_case_dsl = lver.dsl_json

    # Auto-acquire an idle test account from the project's Dynamic Account Pool (用例中心-动态账号池)
    # Lock to task_run_id so concurrent explorations/regressions never conflict; released automatically on FINISH/STOP.
    explore_account_payload: dict[str, Any] | None = None
    acct_rows = (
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
    picked_acct: Account | None = None
    if body.account_id:
        cand = next((a for a in acct_rows if a.id == body.account_id), None)
        if cand is not None and (
            not cand.occupied_by_task_run_id or cand.occupied_by_task_run_id == tr.id
        ):
            picked_acct = cand
    elif body.account_tag:
        picked_acct = next(
            (
                a
                for a in acct_rows
                if body.account_tag in (a.tags_json or []) and not a.occupied_by_task_run_id
            ),
            None,
        )
    else:
        picked_acct = next((a for a in acct_rows if not a.occupied_by_task_run_id), None)

    if picked_acct is not None:
        picked_acct.occupied_by_task_run_id = tr.id
        picked_acct.occupied_at = now
        picked_acct.updated_at = now
        secret_plain = (
            decrypt_secret(picked_acct.secret_encrypted, get_settings().aa_secret_key)
            if picked_acct.secret_encrypted
            else ""
        )
        explore_account_payload = {
            "id": picked_acct.id,
            "alias": picked_acct.alias,
            "username": picked_acct.username,
            "password": secret_plain,
            "tags": list(picked_acct.tags_json or []),
        }

    if dev.status == "IDLE" and dev.locked_by is None:
        dev.status = "BUSY"
        dev.locked_by = f"task_run:{tr.id}"
        dev.lease_expires_at = now + timedelta(seconds=60)
        dev.updated_at = now

    await db.commit()
    from mat_server.services.log_service import emit_exec_log

    await emit_exec_log(
        module="EXPLORE",
        event_code="EXPLORE_CREATED",
        message=(
            f"发起智能建模「{exp.name}」（应用={app_id}，来源={body.source_type}，最大 {body.max_steps} 步"
            + (f"，已从动态账号池领取账号 {picked_acct.alias}" if picked_acct is not None else "")
            + "）"
        ),
        detail={
            "app_id": app_id,
            "source_type": body.source_type,
            "install_strategy": install_strategy,
            "test_intent": exp.test_intent,
            "max_steps": body.max_steps,
            "account_alias": picked_acct.alias if picked_acct is not None else "",
        },
        project_id=body.project_id,
        task_id=task.id,
        exploration_id=exp.id,
        device_id=dev.id,
    )

    # Dispatch explore_job to Worker if online
    await hub.send_to_worker(
        dev.worker_id,
        "explore_job",
        {
            "exploration_id": exp.id,
            "task_id": task.id,
            "task_run_id": tr.id,
            "project_id": body.project_id,
            "device_id": dev.id,
            "device_serial": dev.serial,
            "app_id": app_id,
            "test_intent": exp.test_intent,
            "config": cfg,
            "package": pkg_payload,
            "login_case_dsl": login_case_dsl,
            "env_credential": env_cred_payload,
            "explore_account": explore_account_payload,
            "fingerprint_aliases": alias_map,
            "project_rules": proj_rules,
        },
    )
    return _serialize_exploration(exp)


@router.get("/explorations/{exp_id}")
async def get_exploration(
    exp_id: str,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    from mat_server.services.log_service import fetch_correlated_logs

    exp = await db.get(Exploration, exp_id)
    if exp is None:
        raise AppError("NOT_FOUND", "探索记录不存在", status_code=404)
    out = _serialize_exploration(exp)
    logs, _ = await fetch_correlated_logs(db, exploration_id=exp.id, size=120, newest_first=True)
    out["logs"] = logs
    return out


@router.post("/explorations/{exp_id}/control")
async def control_exploration(
    exp_id: str,
    body: ExplorationControlBody,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    exp = await db.get(Exploration, exp_id)
    if exp is None:
        raise AppError("NOT_FOUND", "探索记录不存在", status_code=404)
    dev = await db.get(Device, exp.device_id)
    now = utc_now()

    if body.command == "PAUSE":
        exp.status = "PAUSED"
    elif body.command == "RESUME":
        exp.status = "RUNNING"
        exp.takeover_reason = ""
    elif body.command == "STOP":
        exp.status = "STOPPED"
        exp.finished_at = now
        if exp.task_run_id:
            tr_row = await db.get(TaskRun, exp.task_run_id)
            if tr_row is not None:
                tr_row.status = "CANCELLED"
                tr_row.finished_at = now
                await release_task_run_resources(db, tr_row)
    exp.updated_at = now
    await db.commit()
    from mat_server.services.log_service import emit_exec_log

    await emit_exec_log(
        module="EXPLORE",
        event_code=f"EXPLORE_CONTROL_{body.command}",
        message=f"人工控制智能建模「{exp.name}」：{body.command}（状态={exp.status}）",
        detail={"command": body.command, "status": exp.status},
        project_id=exp.project_id,
        task_id=exp.task_id,
        exploration_id=exp.id,
        device_id=exp.device_id,
    )

    if dev is not None:
        await hub.send_to_worker(
            dev.worker_id,
            "explore_control",
            {
                "exploration_id": exp.id,
                "device_serial": dev.serial,
                "command": body.command,
            },
        )
    return _serialize_exploration(exp)


def _cfg_int(cfg: dict[str, Any], key: str, default: int, low: int, high: int) -> int:
    raw = cfg.get(key, default)
    try:
        value = int(raw)
    except (TypeError, ValueError):
        value = default
    return max(low, min(high, value))


def _retry_exploration_name(original_name: str) -> str:
    base_name = original_name.strip()
    while base_name.endswith(_RETRY_NAME_SUFFIX):
        base_name = base_name[: -len(_RETRY_NAME_SUFFIX)].strip()
    base_name = base_name or "智能建模"
    room = 191 - len(_RETRY_NAME_SUFFIX)
    return f"{base_name[:room]}{_RETRY_NAME_SUFFIX}"


def _optional_cfg_str(cfg: dict[str, Any], key: str) -> str | None:
    raw = cfg.get(key)
    if raw is None:
        return None
    text = str(raw).strip()
    return text or None


@router.post("/explorations/{exp_id}/retry", status_code=201)
async def retry_exploration(
    exp_id: str,
    body: ExplorationRetryBody | None = None,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Clone a finished exploration and start a new run with the same app, intent and limits."""
    orig = await db.get(Exploration, exp_id)
    if orig is None:
        raise AppError("NOT_FOUND", "探索记录不存在", status_code=404)
    if orig.status not in _RETRYABLE_EXPLORATION_STATUSES:
        raise AppError("CONFLICT", "探索仍在进行中，请先停止后再重试", status_code=409)

    cfg = orig.config_json if isinstance(orig.config_json, dict) else {}
    requested_device_id = (
        body.device_id.strip() if body and body.device_id else ""
    ) or orig.device_id
    dev = await db.get(Device, requested_device_id)
    if dev is None:
        raise AppError("NOT_FOUND", "目标设备不存在", status_code=404)
    if dev.status != "IDLE" or dev.locked_by is not None:
        raise AppError(
            "DEVICE_BUSY",
            "目标设备当前不可用，请选择一台空闲设备后重试",
            status_code=409,
            detail={"device_id": dev.id, "device_status": dev.status},
        )

    source_type = str(cfg.get("source_type") or "INSTALLED")
    if source_type not in {"REPO", "URL", "INSTALLED"}:
        source_type = "INSTALLED"
    package_id = _optional_cfg_str(cfg, "package_id")
    # Remote APK is ingested into the package repo on the first run; replay that package.
    if source_type == "URL" and package_id:
        source_type = "REPO"

    install_strategy = str(cfg.get("install_strategy") or "LAUNCH_ONLY")
    if install_strategy not in {"CLEAN_INSTALL", "UPGRADE_INSTALL", "LAUNCH_ONLY"}:
        install_strategy = "LAUNCH_ONLY"

    blacklist_raw = cfg.get("activity_blacklist") or []
    activity_blacklist = (
        [str(item) for item in blacklist_raw if str(item).strip()]
        if isinstance(blacklist_raw, list)
        else []
    )
    create_body = ExplorationCreateBody(
        project_id=orig.project_id,
        device_id=dev.id,
        name=_retry_exploration_name(orig.name),
        source_type=source_type,
        app_id_str=orig.app_id_str,
        package_id=package_id,
        install_strategy=install_strategy,
        test_intent=orig.test_intent or "",
        max_steps=_cfg_int(cfg, "max_steps", 80, 5, 300),
        max_duration_min=_cfg_int(cfg, "max_duration_min", 20, 1, 120),
        token_budget=_cfg_int(cfg, "token_budget", 200000, 1000, 2000000),
        login_case_id=_optional_cfg_str(cfg, "login_case_id"),
        env_credential_id=_optional_cfg_str(cfg, "env_credential_id"),
        account_id=_optional_cfg_str(cfg, "account_id"),
        account_tag=_optional_cfg_str(cfg, "account_tag"),
        activity_blacklist=activity_blacklist,
    )
    return await create_exploration(create_body, user=user, db=db)


@router.get("/explorations/{exp_id}/graph")
async def get_exploration_graph(
    exp_id: str,
    include_merged: bool = Query(default=False),
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    exp = await db.get(Exploration, exp_id)
    if exp is None:
        raise AppError("NOT_FOUND", "探索记录不存在", status_code=404)

    settings = get_settings()
    storage = LocalStorageBackend(settings.data_dir_resolved)

    nodes = (
        (
            await db.execute(
                select(PageNode)
                .where(PageNode.exploration_id == exp_id)
                .order_by(PageNode.created_at.asc())
            )
        )
        .scalars()
        .all()
    )
    edges = (
        (
            await db.execute(
                select(PageEdge)
                .where(PageEdge.exploration_id == exp_id)
                .order_by(PageEdge.created_at.asc())
            )
        )
        .scalars()
        .all()
    )

    merge_map = {n.id: n.merged_into_node_id for n in nodes if n.merged_into_node_id}
    visible_nodes = [n for n in nodes if include_merged or n.merged_into_node_id is None]

    def _resolve_node(nid: str) -> str:
        cur = nid
        seen: set[str] = set()
        while cur in merge_map and cur not in seen:
            seen.add(cur)
            cur = merge_map[cur]
        return cur

    from mat_server.services.path_coverage import compute_graph_diagnostics

    diagnostics = compute_graph_diagnostics(nodes, edges)

    return {
        "exploration_id": exp_id,
        "diagnostics": diagnostics,
        "nodes": [
            {
                "id": n.id,
                "activity": n.activity,
                "structure_simhash": n.structure_simhash,
                "nav_title": n.nav_title,
                "bottom_tab": n.bottom_tab,
                "page_name": n.page_name or n.nav_title or n.activity,
                "page_summary": n.page_summary,
                "thumbnail_url": storage.url(n.thumbnail_path, settings.aa_secret_key)
                if n.thumbnail_path
                else "",
                "controls_total": n.controls_total,
                "controls_tried": n.controls_tried,
                "is_guard_skipped": n.is_guard_skipped,
                "skip_reason": n.skip_reason,
                "is_unreachable": n.is_unreachable,
                "merged_into_node_id": n.merged_into_node_id,
                "pos_x": n.pos_x,
                "pos_y": n.pos_y,
            }
            for n in visible_nodes
        ],
        "merged_nodes": [
            {"id": n.id, "page_name": n.page_name, "merged_into_node_id": n.merged_into_node_id}
            for n in nodes
            if n.merged_into_node_id is not None
        ],
        "edges": [
            {
                "id": e.id,
                "from_node_id": _resolve_node(e.from_node_id),
                "to_node_id": _resolve_node(e.to_node_id),
                "action_label": e.action_label,
                "dsl_step_json": e.dsl_step_json,
                "is_effective": e.is_effective,
                "is_reliable": e.is_reliable,
                "hit_count": e.hit_count,
            }
            for e in edges
        ],
    }


class GraphAddEdgeBody(BaseModel):
    from_node_id: str
    to_node_id: str
    action_label: str = Field(default="手动补边跳转", min_length=1, max_length=128)
    action: str = Field(default="WAIT", pattern=r"^(WAIT|TAP|PRESS_KEY)$")
    duration_ms: int = Field(default=1500, ge=200, le=15000)


@router.post("/explorations/{exp_id}/graph/auto-merge-duplicates")
async def auto_merge_duplicate_graph_nodes(
    exp_id: str,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Opt 5: One-click merge duplicate active nodes sharing the same (activity, page_name)."""
    exp = await db.get(Exploration, exp_id)
    if exp is None:
        raise AppError("NOT_FOUND", "探索记录不存在", status_code=404)

    nodes = (
        (
            await db.execute(
                select(PageNode)
                .where(PageNode.exploration_id == exp_id, PageNode.merged_into_node_id.is_(None))
                .order_by(PageNode.created_at.asc())
            )
        )
        .scalars()
        .all()
    )
    groups: dict[tuple[str, str], list[PageNode]] = {}
    for n in nodes:
        pname = (n.page_name or "").strip()
        if pname:
            groups.setdefault((n.activity or "", pname), []).append(n)

    merged_count = 0
    groups_merged = 0
    now = utc_now()
    for (_act, _pname), group in groups.items():
        if len(group) < 2:
            continue
        groups_merged += 1
        canonical = group[0]
        canonical_key = f"{canonical.activity}|{canonical.structure_simhash}"
        for dup in group[1:]:
            dup.merged_into_node_id = canonical.id
            merged_count += 1
            alias_key = f"{dup.activity}|{dup.structure_simhash}"
            if alias_key != canonical_key:
                existing_alias = (
                    await db.execute(
                        select(PageFingerprintAlias).where(
                            PageFingerprintAlias.project_id == exp.project_id,
                            PageFingerprintAlias.app_id_str == exp.app_id_str,
                            PageFingerprintAlias.alias_key == alias_key,
                        )
                    )
                ).scalar_one_or_none()
                if existing_alias is None:
                    db.add(
                        PageFingerprintAlias(
                            id=new_id(),
                            project_id=exp.project_id,
                            app_id_str=exp.app_id_str,
                            alias_key=alias_key,
                            canonical_key=canonical_key,
                            created_at=now,
                        )
                    )
    await db.commit()
    return {
        "merged_count": merged_count,
        "groups_merged": groups_merged,
        "remaining_nodes": len(nodes) - merged_count,
    }


@router.post("/explorations/{exp_id}/graph/add-edge", status_code=201)
async def add_manual_graph_edge(
    exp_id: str,
    body: GraphAddEdgeBody,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Opt 5: Manually stitch a transition edge between two disconnected nodes on the state graph."""
    exp = await db.get(Exploration, exp_id)
    if exp is None:
        raise AppError("NOT_FOUND", "探索记录不存在", status_code=404)
    src = await db.get(PageNode, body.from_node_id)
    dst = await db.get(PageNode, body.to_node_id)
    if (
        src is None
        or dst is None
        or src.exploration_id != exp_id
        or dst.exploration_id != exp_id
        or src.id == dst.id
    ):
        raise AppError(
            "BAD_REQUEST", "源节点与目标节点必须是本探索中的两个不同节点", status_code=400
        )

    dsl_step: dict[str, Any] = {
        "action": body.action,
        "desc": body.action_label,
        "page_hint": {"activity": src.activity, "structure_simhash": src.structure_simhash},
    }
    if body.action == "WAIT":
        dsl_step["duration_ms"] = body.duration_ms
    elif body.action == "PRESS_KEY":
        dsl_step["key"] = "BACK"

    now = utc_now()
    edge = PageEdge(
        id=new_id(),
        exploration_id=exp_id,
        from_node_id=src.id,
        to_node_id=dst.id,
        action_label=body.action_label,
        dsl_step_json=dsl_step,
        is_effective=True,
        is_reliable=True,
        hit_count=1,
        created_at=now,
    )
    db.add(edge)
    await db.commit()
    return {
        "id": edge.id,
        "from_node_id": edge.from_node_id,
        "to_node_id": edge.to_node_id,
        "action_label": edge.action_label,
    }


@router.post("/explorations/{exp_id}/graph/merge")
async def merge_graph_nodes(
    exp_id: str,
    body: GraphMergeBody,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """FR-F12-08: Merge source_node into target_node & persist PageFingerprintAlias."""
    exp = await db.get(Exploration, exp_id)
    if exp is None:
        raise AppError("NOT_FOUND", "探索记录不存在", status_code=404)
    if body.target_node_id == body.source_node_id:
        raise AppError("BAD_REQUEST", "目标节点与源节点不能相同", status_code=400)
    tgt = await db.get(PageNode, body.target_node_id)
    src = await db.get(PageNode, body.source_node_id)
    if tgt is None or src is None or tgt.exploration_id != exp_id or src.exploration_id != exp_id:
        raise AppError("NOT_FOUND", "页面节点不存在", status_code=404)

    src.merged_into_node_id = tgt.id
    alias_key = _fp_key(src)
    canonical_key = _fp_key(tgt)

    existing_alias = (
        await db.execute(
            select(PageFingerprintAlias).where(
                PageFingerprintAlias.project_id == exp.project_id,
                PageFingerprintAlias.app_id_str == exp.app_id_str,
                PageFingerprintAlias.alias_key == alias_key,
            )
        )
    ).scalar_one_or_none()
    if existing_alias is None:
        db.add(
            PageFingerprintAlias(
                id=new_id(),
                project_id=exp.project_id,
                app_id_str=exp.app_id_str,
                canonical_key=canonical_key,
                alias_key=alias_key,
                created_at=utc_now(),
            )
        )
    else:
        existing_alias.canonical_key = canonical_key
    await db.commit()
    return {
        "merged": True,
        "target_node_id": tgt.id,
        "source_node_id": src.id,
        "alias_key": alias_key,
    }


@router.post("/explorations/{exp_id}/graph/split")
async def split_graph_node(
    exp_id: str,
    body: GraphSplitBody,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """FR-F12-08: Unmerge previously merged node & remove its PageFingerprintAlias."""
    exp = await db.get(Exploration, exp_id)
    if exp is None:
        raise AppError("NOT_FOUND", "探索记录不存在", status_code=404)
    node = await db.get(PageNode, body.node_id)
    if node is None or node.exploration_id != exp_id:
        raise AppError("NOT_FOUND", "页面节点不存在", status_code=404)
    node.merged_into_node_id = None

    alias_key = _fp_key(node)
    existing = (
        await db.execute(
            select(PageFingerprintAlias).where(
                PageFingerprintAlias.project_id == exp.project_id,
                PageFingerprintAlias.app_id_str == exp.app_id_str,
                PageFingerprintAlias.alias_key == alias_key,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        await db.delete(existing)
    await db.commit()
    return {"split": True, "node_id": node.id}


# -------------------- F13 Case Drafts --------------------


@router.post("/explorations/{exp_id}/drafts", status_code=201)
async def create_draft_from_exploration_path(
    exp_id: str,
    body: DraftFromGraphBody,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """FR-F13-01: Generate a MobileDSL CaseDraft from selected graph node_ids or edge_ids."""
    exp = await db.get(Exploration, exp_id)
    if exp is None:
        raise AppError("NOT_FOUND", "探索记录不存在", status_code=404)

    nodes = (
        (await db.execute(select(PageNode).where(PageNode.exploration_id == exp_id)))
        .scalars()
        .all()
    )
    edges = (
        (await db.execute(select(PageEdge).where(PageEdge.exploration_id == exp_id)))
        .scalars()
        .all()
    )
    node_map = {n.id: n for n in nodes}
    edge_map = {e.id: e for e in edges}

    selected_edges: list[PageEdge] = []
    if body.edge_ids:
        for eid in body.edge_ids:
            if eid in edge_map:
                selected_edges.append(edge_map[eid])
    elif len(body.node_ids) >= 2:
        g = nx.DiGraph()
        for e in edges:
            g.add_edge(e.from_node_id, e.to_node_id, edge_obj=e)
        for u, v in zip(body.node_ids[:-1], body.node_ids[1:], strict=False):
            if g.has_edge(u, v):
                selected_edges.append(g[u][v]["edge_obj"])
            else:
                try:
                    sp = nx.shortest_path(g, u, v)
                    for a, b in zip(sp[:-1], sp[1:], strict=False):
                        selected_edges.append(g[a][b]["edge_obj"])
                except (nx.NetworkXNoPath, nx.NodeNotFound) as exc:
                    raise AppError(
                        "BAD_REQUEST", f"状态图中节点 {u} 到 {v} 之间无连通路径", status_code=400
                    ) from exc
    else:
        raise AppError("BAD_REQUEST", "请至少选择 2 个连通节点或 1 条状态图边", status_code=400)

    if not selected_edges:
        raise AppError("BAD_REQUEST", "未找到有效的探索路径边", status_code=400)

    edges_data = [
        {
            "id": e.id,
            "action_label": e.action_label,
            "dsl_step_json": e.dsl_step_json,
            "to_page_name": node_map[e.to_node_id].page_name if e.to_node_id in node_map else "",
            "to_activity": node_map[e.to_node_id].activity if e.to_node_id in node_map else "",
        }
        for e in selected_edges
    ]
    last_node = node_map.get(selected_edges[-1].to_node_id)
    target_info = (
        {
            "page_name": last_node.page_name,
            "activity": last_node.activity,
            "nav_title": last_node.nav_title,
        }
        if last_node
        else None
    )

    gen = await run_draft_generation(
        db,
        project_id=exp.project_id,
        app_id=exp.app_id_str,
        exploration_id=exp.id,
        edges_data=edges_data,
        target_page_info=target_info,
        custom_title=body.title,
    )
    from mat_server.services.path_coverage import compute_path_signature

    sig = compute_path_signature(exp.app_id_str, selected_edges, node_map)
    existing_drafts = (
        (await db.execute(select(CaseDraft).where(CaseDraft.project_id == exp.project_id)))
        .scalars()
        .all()
    )
    for ed in existing_drafts:
        sp = ed.source_path_json
        ed_sig = (
            sp.get("path_signature")
            if isinstance(sp, dict)
            else (
                sp[0].get("path_signature")
                if isinstance(sp, list) and sp and isinstance(sp[0], dict)
                else None
            )
        )
        if ed_sig and str(ed_sig) == sig:
            out = _serialize_draft(ed)
            out["deduplicated"] = True
            return out

    now = utc_now()
    draft = CaseDraft(
        id=new_id(),
        project_id=exp.project_id,
        exploration_id=exp.id,
        title=gen["title"],
        source_path_json=[{"path_signature": sig, "edge_ids": [e.id for e in selected_edges]}],
        dsl_json=gen["dsl_json"],
        assert_count=gen["assert_count"],
        status="DRAFT",
        created_at=now,
        updated_at=now,
    )
    db.add(draft)
    await db.commit()
    from mat_server.services.log_service import emit_exec_log

    await emit_exec_log(
        module="EXPLORE",
        event_code="DRAFT_GENERATED",
        message=f"从状态图路径生成用例草稿「{draft.title}」（步骤 {len(gen['dsl_json'].get('steps', []))}，断言 {draft.assert_count}）",
        detail={
            "draft_id": draft.id,
            "assert_count": draft.assert_count,
            "edge_count": len(selected_edges),
        },
        project_id=exp.project_id,
        task_id=exp.task_id,
        exploration_id=exp.id,
    )
    return _serialize_draft(draft)


@router.post("/explorations/{exp_id}/drafts/auto-generate", status_code=201)
async def auto_generate_full_coverage_drafts(
    exp_id: str,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Req 1 & 2: One-click full-branch coverage draft generation with incremental path deduplication."""
    from mat_server.services.log_service import emit_exec_log
    from mat_server.services.path_coverage import (
        build_deterministic_draft_dsl,
        compute_dsl_signature,
        compute_path_signature,
        extract_full_coverage_paths,
    )

    exp = await db.get(Exploration, exp_id)
    if exp is None:
        raise AppError("NOT_FOUND", "探索记录不存在", status_code=404)

    nodes = (
        (
            await db.execute(
                select(PageNode)
                .where(PageNode.exploration_id == exp_id)
                .order_by(PageNode.created_at.asc())
            )
        )
        .scalars()
        .all()
    )
    edges = (
        (
            await db.execute(
                select(PageEdge)
                .where(PageEdge.exploration_id == exp_id)
                .order_by(PageEdge.created_at.asc())
            )
        )
        .scalars()
        .all()
    )

    paths, coverage = extract_full_coverage_paths(nodes, edges)
    if not paths:
        return {
            "created": [],
            "created_count": 0,
            "skipped_count": 0,
            "total_paths": 0,
            "coverage": coverage,
        }

    # Collect existing path signatures across this project's drafts for strict incremental deduplication
    existing_drafts = (
        (await db.execute(select(CaseDraft).where(CaseDraft.project_id == exp.project_id)))
        .scalars()
        .all()
    )
    existing_sigs: set[str] = set()
    for ed in existing_drafts:
        sp = ed.source_path_json
        if isinstance(sp, dict) and sp.get("path_signature"):
            existing_sigs.add(str(sp["path_signature"]))
        elif (
            isinstance(sp, list) and sp and isinstance(sp[0], dict) and sp[0].get("path_signature")
        ):
            existing_sigs.add(str(sp[0]["path_signature"]))
        if isinstance(ed.dsl_json, dict):
            existing_sigs.add(compute_dsl_signature(ed.dsl_json))

    merge_map = {n.id: n.merged_into_node_id for n in nodes if n.merged_into_node_id}
    node_map = {n.id: n for n in nodes if not n.merged_into_node_id}

    now = utc_now()
    created_rows: list[CaseDraft] = []
    skipped_count = 0

    for edge_path in paths:
        sig = compute_path_signature(exp.app_id_str, edge_path, node_map)
        title, dsl_json, assert_cnt, page_names = build_deterministic_draft_dsl(
            app_id=exp.app_id_str,
            edge_path=edge_path,
            node_map=node_map,
            merge_map=merge_map,
            sig=sig,
        )
        dsl_sig = compute_dsl_signature(dsl_json)
        if sig in existing_sigs or dsl_sig in existing_sigs:
            skipped_count += 1
            continue

        existing_sigs.add(sig)
        existing_sigs.add(dsl_sig)
        draft = CaseDraft(
            id=new_id(),
            project_id=exp.project_id,
            exploration_id=exp.id,
            title=title,
            source_path_json=[
                {
                    "path_signature": sig,
                    "edge_ids": [e.id for e in edge_path],
                    "page_names": page_names,
                }
            ],
            dsl_json=dsl_json,
            assert_count=assert_cnt,
            status="DRAFT",
            created_at=now,
            updated_at=now,
        )
        db.add(draft)
        created_rows.append(draft)

    await db.commit()
    await emit_exec_log(
        module="EXPLORE",
        event_code="DRAFTS_AUTO_GENERATED",
        message=(
            f"一键全分支覆盖生成用例：新增 {len(created_rows)} 条，去重跳过 {skipped_count} 条"
            f"（覆盖节点 {coverage['nodes_covered']}/{coverage['nodes_total']}，分支 {coverage['edges_covered']}/{coverage['edges_total']}）"
        ),
        detail={
            "created_count": len(created_rows),
            "skipped_count": skipped_count,
            "total_paths": len(paths),
            "coverage": coverage,
        },
        project_id=exp.project_id,
        task_id=exp.task_id,
        exploration_id=exp.id,
    )
    return {
        "created": [_serialize_draft(d) for d in created_rows],
        "created_count": len(created_rows),
        "skipped_count": skipped_count,
        "total_paths": len(paths),
        "coverage": coverage,
    }


@router.get("/drafts/{draft_id}/latest-run")
async def get_draft_latest_run(
    draft_id: str,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Req 3: Return latest trial CaseRun + step screenshots + correlated execution logs for a draft."""
    from mat_server.models.orm import StepRun
    from mat_server.services.log_service import fetch_correlated_logs

    d = await db.get(CaseDraft, draft_id)
    if d is None:
        raise AppError("NOT_FOUND", "用例草稿不存在", status_code=404)

    cr: CaseRun | None = None
    trial_cr_id = (d.last_trial_result_json or {}).get("case_run_id")
    if trial_cr_id:
        cr = await db.get(CaseRun, str(trial_cr_id))
    if cr is None:
        cr = (
            await db.execute(
                select(CaseRun)
                .where(CaseRun.case_id == d.id)
                .order_by(CaseRun.created_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
    if cr is None:
        return {"has_run": False, "draft_id": d.id, "case_run": None, "steps": [], "logs": []}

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
    return {
        "has_run": True,
        "draft_id": d.id,
        "case_run": {
            "id": cr.id,
            "task_id": cr.task_id,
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


class DraftPatchBody(BaseModel):
    title: str | None = None
    dsl_json: dict[str, Any] | None = None


class DraftMergeBody(BaseModel):
    draft_ids: list[str] = Field(min_length=2)
    title: str = Field(min_length=1, max_length=255)


class DraftTrialBody(BaseModel):
    device_id: str
    package_id: str | None = None


class DraftAdoptBody(BaseModel):
    case_key: str = Field(pattern=r"^[A-Za-z0-9_]{3,64}$")
    priority: str = Field(default="P1", pattern=r"^(P0|P1|P2)$")
    tags_json: list[str] = Field(default_factory=list)


class DraftBatchAdoptBody(BaseModel):
    draft_ids: list[str] = Field(min_length=1)
    key_prefix: str = Field(default="exp_case", pattern=r"^[A-Za-z0-9_]{2,32}$")
    priority: str = Field(default="P1", pattern=r"^(P0|P1|P2)$")
    tags_json: list[str] = Field(default_factory=list)


@router.get("/drafts")
async def list_drafts(
    project_id: str = Query(...),
    status: str = Query(default=""),
    exploration_id: str = Query(default=""),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=100),
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(CaseDraft).where(CaseDraft.project_id == project_id)
    if status:
        stmt = stmt.where(CaseDraft.status == status)
    if exploration_id:
        stmt = stmt.where(CaseDraft.exploration_id == exploration_id)
    total = int((await db.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one())
    rows = (
        (
            await db.execute(
                stmt.order_by(CaseDraft.updated_at.desc()).offset((page - 1) * size).limit(size)
            )
        )
        .scalars()
        .all()
    )
    return {
        "items": [_serialize_draft(d) for d in rows],
        "total": total,
        "page": page,
        "size": size,
    }


@router.post("/drafts/merge", status_code=201)
async def merge_drafts(
    body: DraftMergeBody,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    rows = (
        (await db.execute(select(CaseDraft).where(CaseDraft.id.in_(body.draft_ids))))
        .scalars()
        .all()
    )
    by_id = {r.id: r for r in rows}
    ordered = [by_id[did] for did in body.draft_ids if did in by_id]
    if len(ordered) < 2:
        raise AppError("BAD_REQUEST", "至少需要 2 条有效草稿进行合并", status_code=400)

    merged_steps: list[dict[str, Any]] = []
    idx = 0
    for d in ordered:
        for st in (d.dsl_json or {}).get("steps") or []:
            if idx > 0 and st.get("action") == "LAUNCH_APP":
                continue
            idx += 1
            cp = dict(st)
            cp["id"] = f"m{idx}"
            merged_steps.append(cp)

    base_dsl = dict(ordered[0].dsl_json or {})
    base_dsl["title"] = body.title.strip()
    base_dsl["steps"] = merged_steps

    now = utc_now()
    merged = CaseDraft(
        id=new_id(),
        project_id=ordered[0].project_id,
        exploration_id=ordered[0].exploration_id,
        title=body.title.strip(),
        source_path_json=body.draft_ids,
        dsl_json=base_dsl,
        assert_count=_count_asserts(base_dsl),
        status="DRAFT",
        created_at=now,
        updated_at=now,
    )
    db.add(merged)
    await db.commit()
    return _serialize_draft(merged)


@router.post("/drafts/batch-adopt", status_code=201)
async def batch_adopt_drafts(
    body: DraftBatchAdoptBody,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Batch-promote selected CaseDrafts to ACTIVE TestCases with unique case_keys & assert check."""
    from mat_server.services.log_service import emit_exec_log

    rows = (
        (await db.execute(select(CaseDraft).where(CaseDraft.id.in_(body.draft_ids))))
        .scalars()
        .all()
    )
    by_id = {r.id: r for r in rows}
    ordered = [by_id[did] for did in body.draft_ids if did in by_id]
    if not ordered:
        raise AppError("NOT_FOUND", "未找到有效的用例草稿", status_code=404)

    project_ids = {d.project_id for d in ordered}
    existing_keys = set(
        (
            await db.execute(
                select(TestCase.case_key).where(
                    TestCase.project_id.in_(project_ids),
                    TestCase.deleted_at.is_(None),
                )
            )
        )
        .scalars()
        .all()
    )

    # Batch-fetch any linked trial CaseRuns so promoted TestCases inherit trial history without N+1
    trial_cr_ids = [
        str((d.last_trial_result_json or {}).get("case_run_id"))
        for d in ordered
        if (d.last_trial_result_json or {}).get("case_run_id")
    ]
    trial_cr_map: dict[str, CaseRun] = {}
    if trial_cr_ids:
        trial_crs = (
            (await db.execute(select(CaseRun).where(CaseRun.id.in_(trial_cr_ids)))).scalars().all()
        )
        trial_cr_map = {cr.id: cr for cr in trial_crs}

    now = utc_now()
    prefix = body.key_prefix.strip("_") or "exp_case"
    seq = 1
    adopted: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []

    for d in ordered:
        if d.status == "ADOPTED":
            skipped.append({"draft_id": d.id, "title": d.title, "reason": "已采纳，跳过"})
            continue

        assert_cnt = _count_asserts(d.dsl_json or {})
        if assert_cnt < 1:
            skipped.append(
                {
                    "draft_id": d.id,
                    "title": d.title,
                    "reason": "缺少断言步骤（至少需包含 1 条断言）",
                }
            )
            continue

        while f"{prefix}_{seq:03d}" in existing_keys:
            seq += 1
        case_key = f"{prefix}_{seq:03d}"
        seq += 1
        existing_keys.add(case_key)

        dsl_clean = dict(d.dsl_json or {})
        dsl_clean["case_id"] = case_key
        dsl_clean["title"] = d.title

        tc = TestCase(
            id=new_id(),
            project_id=d.project_id,
            case_key=case_key,
            platform="ANDROID",
            app_id_str=str(dsl_clean.get("app_id") or ""),
            title=d.title,
            priority=body.priority,
            tags_json=list(body.tags_json),
            status="ACTIVE",
            current_version=1,
            created_at=now,
            updated_at=now,
        )
        ver = CaseVersion(
            id=new_id(),
            case_id=tc.id,
            version=1,
            dsl_json=dsl_clean,
            change_note=f"批量采纳探索草稿「{d.title}」",
            source_type="ADOPT_DRAFT",
            created_at=now,
        )
        db.add_all([tc, ver])
        d.status = "ADOPTED"
        d.adopted_case_id = tc.id
        d.assert_count = assert_cnt
        d.updated_at = now

        trial_cr_id = (d.last_trial_result_json or {}).get("case_run_id")
        if trial_cr_id and str(trial_cr_id) in trial_cr_map:
            trial_cr_map[str(trial_cr_id)].case_id = tc.id

        adopted.append(
            {
                "draft_id": d.id,
                "case_id": tc.id,
                "case_key": tc.case_key,
                "title": tc.title,
                "priority": tc.priority,
            }
        )

    await db.commit()
    if adopted:
        await emit_exec_log(
            module="EXPLORE",
            event_code="DRAFTS_BATCH_ADOPTED",
            message=f"批量采纳草稿启用为正式用例：成功 {len(adopted)} 条，跳过 {len(skipped)} 条",
            detail={
                "adopted_count": len(adopted),
                "skipped_count": len(skipped),
                "key_prefix": prefix,
                "priority": body.priority,
            },
            project_id=ordered[0].project_id,
            exploration_id=ordered[0].exploration_id,
        )
    return {
        "adopted_count": len(adopted),
        "skipped_count": len(skipped),
        "adopted": adopted,
        "skipped": skipped,
    }


@router.get("/drafts/{draft_id}")
async def get_draft(
    draft_id: str,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    d = await db.get(CaseDraft, draft_id)
    if d is None:
        raise AppError("NOT_FOUND", "用例草稿不存在", status_code=404)
    return _serialize_draft(d)


@router.patch("/drafts/{draft_id}")
async def patch_draft(
    draft_id: str,
    body: DraftPatchBody,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    d = await db.get(CaseDraft, draft_id)
    if d is None:
        raise AppError("NOT_FOUND", "用例草稿不存在", status_code=404)
    if body.title is not None:
        d.title = body.title.strip()
    if body.dsl_json is not None:
        d.dsl_json = body.dsl_json
        d.assert_count = _count_asserts(body.dsl_json)
    d.updated_at = utc_now()
    await db.commit()
    return _serialize_draft(d)


@router.delete("/drafts/{draft_id}", status_code=204)
async def delete_draft(
    draft_id: str,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Response:
    d = await db.get(CaseDraft, draft_id)
    if d is None:
        raise AppError("NOT_FOUND", "用例草稿不存在", status_code=404)
    if d.status == "ADOPTED":
        raise AppError("BAD_REQUEST", "已采纳的草稿不可删除", status_code=400)
    await db.delete(d)
    await db.commit()
    return Response(status_code=204)


@router.post("/drafts/{draft_id}/trial")
async def trial_run_draft(
    draft_id: str,
    body: DraftTrialBody,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """FR-F13-03: Dispatch single-device trial run for a draft before adoption."""
    d = await db.get(CaseDraft, draft_id)
    if d is None:
        raise AppError("NOT_FOUND", "用例草稿不存在", status_code=404)
    dev = await db.get(Device, body.device_id)
    if dev is None:
        raise AppError("NOT_FOUND", "目标设备不存在", status_code=404)

    now = utc_now()
    app_id = str((d.dsl_json or {}).get("app_id") or "")
    task = Task(
        id=new_id(),
        project_id=d.project_id,
        name=f"[草稿试跑] {d.title}",
        type="REGRESSION",
        source_type="REPO" if body.package_id else "INSTALLED",
        package_id=body.package_id,
        installed_app_id=app_id,
        install_strategy="LAUNCH_ONLY",
        status="RUNNING",
        stats_json={},
        trigger_type="TRIAL",
        created_by=user.id,
        started_at=now,
        created_at=now,
        updated_at=now,
    )
    tr = TaskRun(
        id=new_id(),
        task_id=task.id,
        device_id=dev.id,
        status="RUNNING",
        enqueued_at=now,
        started_at=now,
        created_at=now,
    )
    cr = CaseRun(
        id=new_id(),
        task_id=task.id,
        task_run_id=tr.id,
        device_id=dev.id,
        case_id=d.id,
        case_version=1,
        is_suite_setup=False,
        status="QUEUED",
        created_at=now,
    )
    db.add_all([task, tr, cr])
    d.last_trial_status = "RUNNING"
    d.last_trial_result_json = {"task_id": task.id, "case_run_id": cr.id, "device_id": dev.id}
    d.updated_at = now
    await db.commit()

    await hub.send_to_worker(
        dev.worker_id,
        "run_job",
        {
            "task_id": task.id,
            "task_run_id": tr.id,
            "project_id": d.project_id,
            "device_id": dev.id,
            "device_serial": dev.serial,
            "package": {"install_strategy": "LAUNCH_ONLY", "installed_app_id": app_id},
            "case_runs": [
                {"case_run_id": cr.id, "case_id": d.id, "case_version": 1, "dsl": d.dsl_json}
            ],
            "project_rules": default_project_settings(),
        },
    )
    return _serialize_draft(d)


@router.post("/drafts/{draft_id}/adopt", status_code=201)
async def adopt_draft_to_active_case(
    draft_id: str,
    body: DraftAdoptBody,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """FR-F13-02: Enforce assert_count >= 1 (else 422 DRAFT_NO_ASSERT), create ACTIVE TestCase + v1 ADOPT_DRAFT."""
    d = await db.get(CaseDraft, draft_id)
    if d is None:
        raise AppError("NOT_FOUND", "用例草稿不存在", status_code=404)

    assert_cnt = _count_asserts(d.dsl_json or {})
    if assert_cnt < 1:
        raise AppError(
            "DRAFT_NO_ASSERT",
            "草稿至少包含 1 个断言步骤才能采纳为正式启用用例（ACTIVE）",
            status_code=422,
        )

    dup = (
        await db.execute(
            select(TestCase).where(
                TestCase.project_id == d.project_id,
                TestCase.case_key == body.case_key,
                TestCase.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if dup is not None:
        raise AppError("CONFLICT", f"用例标识 {body.case_key} 已存在", status_code=409)

    now = utc_now()
    dsl_clean = dict(d.dsl_json or {})
    dsl_clean["case_id"] = body.case_key
    dsl_clean["title"] = d.title

    tc = TestCase(
        id=new_id(),
        project_id=d.project_id,
        case_key=body.case_key,
        platform="ANDROID",
        app_id_str=str(dsl_clean.get("app_id") or ""),
        title=d.title,
        priority=body.priority,
        tags_json=body.tags_json,
        status="ACTIVE",
        current_version=1,
        created_at=now,
        updated_at=now,
    )
    ver = CaseVersion(
        id=new_id(),
        case_id=tc.id,
        version=1,
        dsl_json=dsl_clean,
        change_note=f"采纳探索草稿「{d.title}」",
        source_type="ADOPT_DRAFT",
        created_at=now,
    )
    db.add_all([tc, ver])
    d.status = "ADOPTED"
    d.adopted_case_id = tc.id
    d.assert_count = assert_cnt
    d.updated_at = now
    # Preserve latest trial CaseRun visibility on the newly promoted TestCase as well
    trial_cr_id = (d.last_trial_result_json or {}).get("case_run_id")
    if trial_cr_id:
        trial_cr = await db.get(CaseRun, str(trial_cr_id))
        if trial_cr is not None:
            trial_cr.case_id = tc.id
    await db.commit()
    return {
        "draft": _serialize_draft(d),
        "case": {
            "id": tc.id,
            "case_key": tc.case_key,
            "title": tc.title,
            "status": tc.status,
            "current_version": tc.current_version,
            "dsl_json": dsl_clean,
        },
    }
