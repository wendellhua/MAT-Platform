"""Task orchestrator: global device FIFO dispatch, dynamic account pool locking, step upsert, bug dedup, and v1 report snapshot."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mat_server.core.config import get_settings
from mat_server.core.security import decrypt_secret
from mat_server.db.session import get_session_factory
from mat_server.models.orm import (
    Account,
    AppPackage,
    Bug,
    BugOccurrence,
    CaseDraft,
    CaseRun,
    CaseVersion,
    Device,
    EnvCredential,
    IgnoreRule,
    Project,
    StepRun,
    Suite,
    Task,
    TaskRun,
    TestCase,
)
from mat_server.services.hub import hub
from mat_shared.detection.l1 import compute_bug_fingerprint, default_bug_severity
from mat_shared.dsl.vars import extract_referenced_vars
from mat_shared.ids import new_id, utc_now
from mat_shared.rules.defaults import default_project_settings
from mat_shared.rules.scoring import compute_quality_metrics

logger = logging.getLogger(__name__)


def _parse_dt(val: str | None) -> datetime:
    if not val:
        return utc_now()
    try:
        return datetime.fromisoformat(val.replace("Z", "+00:00"))
    except ValueError:
        return utc_now()


async def record_bug_if_not_ignored(
    db: AsyncSession,
    *,
    project_id: str,
    app_id_str: str,
    bug_type: str,
    page_fp: str,
    detail_text: str,
    title: str,
    task_id: str,
    task_run_id: str,
    case_run_id: str | None = None,
    step_run_id: str | None = None,
    device_snapshot: dict[str, Any] | None = None,
    package_snapshot: dict[str, Any] | None = None,
    evidence: dict[str, Any] | None = None,
) -> Bug | None:
    """PRD 7.3 & AC-F07-03/04: Deduplicate by (project_id, fingerprint), respect ignore_rules, push P0 alert."""
    fp = compute_bug_fingerprint(bug_type, page_fp, detail_text)

    # Check project ignore rules (AC-F07-04)
    rules = (
        (
            await db.execute(
                select(IgnoreRule).where(
                    IgnoreRule.project_id == project_id,
                    IgnoreRule.is_enabled.is_(True),
                )
            )
        )
        .scalars()
        .all()
    )
    for r in rules:
        if r.pattern == fp or (r.rule_type == bug_type and r.pattern in detail_text):
            if not r.page_fingerprint or r.page_fingerprint == page_fp:
                return None

    now = utc_now()
    severity = default_bug_severity(bug_type)
    bug = (
        await db.execute(select(Bug).where(Bug.project_id == project_id, Bug.fingerprint == fp))
    ).scalar_one_or_none()
    if bug is None:
        bug = Bug(
            id=new_id(),
            project_id=project_id,
            app_id_str=app_id_str,
            type=bug_type,
            severity=severity,
            fingerprint=fp,
            title=title[:255],
            status="PENDING",
            occurrence_count=1,
            is_retain_forever=False,
            first_seen_at=now,
            last_seen_at=now,
            created_at=now,
            updated_at=now,
        )
        db.add(bug)
    else:
        bug.occurrence_count += 1
        bug.last_seen_at = now
        bug.updated_at = now

    occ = BugOccurrence(
        id=new_id(),
        bug_id=bug.id,
        task_id=task_id,
        task_run_id=task_run_id,
        case_run_id=case_run_id,
        step_run_id=step_run_id,
        device_snapshot_json=device_snapshot or {},
        package_snapshot_json=package_snapshot or {},
        evidence_json=evidence or {},
        occurred_at=now,
    )
    db.add(occ)
    await db.flush()

    from mat_server.services.log_service import add_exec_log

    add_exec_log(
        db,
        module="BUG",
        event_code="BUG_RECORDED" if bug.occurrence_count == 1 else "BUG_DEDUPED",
        message=f"[{severity} {bug_type}] {title[:120]}（累计复现 {bug.occurrence_count} 次）",
        level="ERROR" if severity in ("P0", "P1") else "WARN",
        detail={
            "bug_id": bug.id,
            "severity": severity,
            "type": bug_type,
            "fingerprint": fp,
            "occurrence_count": bug.occurrence_count,
            "page_fp": page_fp,
        },
        project_id=project_id,
        task_id=task_id,
        task_run_id=task_run_id,
        case_run_id=case_run_id,
        step_run_id=step_run_id,
        bug_id=bug.id,
    )

    if severity == "P0":
        from mat_server.services.notify_service import dispatch_event_notifications

        await hub.broadcast_ui(
            "bug.found",
            {
                "bug_id": bug.id,
                "severity": bug.severity,
                "type": bug.type,
                "title": bug.title,
                "occurrence_count": bug.occurrence_count,
                "task_id": task_id,
                "case_run_id": case_run_id,
            },
            project_id=project_id,
        )
        await dispatch_event_notifications(
            db,
            project_id=project_id,
            trigger_event="P0_BUG",
            task_id=task_id,
            bug_id=bug.id,
            payload={
                "subject": f"[P0 严重缺陷] {bug.title}",
                "bug_id": bug.id,
                "severity": bug.severity,
                "type": bug.type,
                "title": bug.title,
                "task_id": task_id,
            },
        )
    return bug


async def _acquire_accounts_for_run(
    db: AsyncSession,
    project_id: str,
    task_run_id: str,
    dsl_list: list[dict[str, Any]],
) -> tuple[bool, dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    """Q2 & R2: Lock fixed alias accounts and dynamically allocate idle accounts from tag pools."""
    secret_key = get_settings().aa_secret_key
    refs = extract_referenced_vars(dsl_list)
    aliases = sorted(
        {r.split(".")[1] for r in refs if r.startswith("account.") and len(r.split(".")) >= 2}
    )
    pool_tags = sorted(
        {r.split(".")[1] for r in refs if r.startswith("account_pool.") and len(r.split(".")) >= 2}
    )

    if not aliases and not pool_tags:
        return True, {}, {}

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
    now = utc_now()
    locked_rows: list[Account] = []
    alias_map: dict[str, dict[str, Any]] = {}
    pool_map: dict[str, dict[str, Any]] = {}

    def _decrypt_acct(a: Account) -> dict[str, Any]:
        extra_raw = decrypt_secret(a.extra_encrypted, secret_key) if a.extra_encrypted else ""
        extra = json.loads(extra_raw) if extra_raw else {}
        return {
            "username": a.username,
            "password": decrypt_secret(a.secret_encrypted, secret_key),
            "extra": extra,
        }

    for alias in aliases:
        cand = next((a for a in accts if a.alias == alias), None)
        if cand is None or (
            cand.occupied_by_task_run_id and cand.occupied_by_task_run_id != task_run_id
        ):
            return False, {}, {}
        locked_rows.append(cand)
        alias_map[alias] = _decrypt_acct(cand)

    used_ids = {a.id for a in locked_rows}
    for tag in pool_tags:
        cand = next(
            (
                a
                for a in accts
                if tag in (a.tags_json or [])
                and a.id not in used_ids
                and (not a.occupied_by_task_run_id or a.occupied_by_task_run_id == task_run_id)
            ),
            None,
        )
        if cand is None:
            return False, {}, {}
        locked_rows.append(cand)
        used_ids.add(cand.id)
        pool_map[tag] = _decrypt_acct(cand)

    for a in locked_rows:
        a.occupied_by_task_run_id = task_run_id
        a.occupied_at = now
        a.updated_at = now
    await db.flush()
    return True, alias_map, pool_map


async def release_task_run_resources(db: AsyncSession, task_run: TaskRun) -> None:
    now = utc_now()
    dev = await db.get(Device, task_run.device_id)
    if dev and dev.locked_by == f"task_run:{task_run.id}":
        dev.locked_by = None
        dev.lease_expires_at = None
        if dev.status == "BUSY":
            dev.status = "IDLE"
        dev.updated_at = now

    locked_accts = (
        (await db.execute(select(Account).where(Account.occupied_by_task_run_id == task_run.id)))
        .scalars()
        .all()
    )
    for a in locked_accts:
        a.occupied_by_task_run_id = None
        a.occupied_at = None
        a.updated_at = now


async def dispatch_pending_for_device(device_id: str) -> None:
    """Try to dispatch the oldest PENDING task_run queued on this global shared device (FIFO)."""
    factory = get_session_factory()
    job_to_send: tuple[str, dict[str, Any]] | None = None

    async with factory() as db:
        dev = await db.get(Device, device_id)
        if dev is None or dev.status != "IDLE" or dev.locked_by is not None:
            return

        pending_runs = (
            (
                await db.execute(
                    select(TaskRun)
                    .where(TaskRun.device_id == device_id, TaskRun.status == "PENDING")
                    .order_by(TaskRun.enqueued_at.asc())
                )
            )
            .scalars()
            .all()
        )
        if not pending_runs:
            return

        now = utc_now()
        for tr in pending_runs:
            task = await db.get(Task, tr.task_id)
            if task is None or task.status == "CANCELLED":
                tr.status = "CANCELLED"
                tr.finished_at = now
                continue

            # FR-F08-02 & R2: 10-minute queue timeout -> BLOCKED
            enq = tr.enqueued_at
            if enq.tzinfo is None:
                enq = enq.replace(tzinfo=now.tzinfo)
            if now - enq > timedelta(minutes=10):
                tr.status = "BLOCKED"
                tr.status_reason = "排队超过 10 分钟设备或账号仍不可用"
                tr.finished_at = now
                crs = (
                    (await db.execute(select(CaseRun).where(CaseRun.task_run_id == tr.id)))
                    .scalars()
                    .all()
                )
                for cr in crs:
                    cr.status = "BLOCKED"
                    cr.category = "ENV_ISSUE"
                    cr.ai_conclusion = tr.status_reason
                await _recompute_task_summary(db, task)
                continue

            # Build case DSL bundle
            crs = (
                (
                    await db.execute(
                        select(CaseRun)
                        .where(CaseRun.task_run_id == tr.id)
                        .order_by(CaseRun.is_suite_setup.desc(), CaseRun.created_at.asc())
                    )
                )
                .scalars()
                .all()
            )
            dsl_bundle: list[dict[str, Any]] = []
            case_payloads: list[dict[str, Any]] = []
            for cr in crs:
                cv = (
                    await db.execute(
                        select(CaseVersion).where(
                            CaseVersion.case_id == cr.case_id,
                            CaseVersion.version == cr.case_version,
                        )
                    )
                ).scalar_one_or_none()
                dsl = cv.dsl_json if cv else {}
                dsl_bundle.append(dsl)
                case_payloads.append(
                    {
                        "case_run_id": cr.id,
                        "case_id": cr.case_id,
                        "case_version": cr.case_version,
                        "is_suite_setup": cr.is_suite_setup,
                        "data_row_index": cr.data_row_index,
                        "data_row": cr.data_row_json or {},
                        "dsl": dsl,
                    }
                )

            ok_acct, alias_accts, pool_accts = await _acquire_accounts_for_run(
                db, task.project_id, tr.id, dsl_bundle
            )
            if not ok_acct:
                # R2: wait in queue until another device frees an account
                continue

            # Lock device lease
            dev.status = "BUSY"
            dev.locked_by = f"task_run:{tr.id}"
            dev.lease_expires_at = now + timedelta(seconds=60)
            dev.updated_at = now
            tr.status = "RUNNING"
            tr.started_at = now
            if task.status == "PENDING":
                task.status = "RUNNING"
                task.started_at = now
                task.updated_at = now

            proj = await db.get(Project, task.project_id)
            proj_rules = (proj.settings_json if proj else None) or default_project_settings()
            suite_vars: dict[str, Any] = {}
            fail_strategy = "CONTINUE"
            if task.suite_id:
                su = await db.get(Suite, task.suite_id)
                if su:
                    suite_vars = su.variables_json or {}
                    fail_strategy = su.fail_strategy

            env_cred_payload: dict[str, Any] = {}
            if task.env_credential_id:
                ec = await db.get(EnvCredential, task.env_credential_id)
                if ec:
                    env_cred_payload = {
                        "whitelist_account": ec.whitelist_account,
                        "fixed_captcha": decrypt_secret(
                            ec.fixed_captcha_encrypted, get_settings().aa_secret_key
                        )
                        if ec.fixed_captcha_encrypted
                        else "",
                    }

            pkg_payload: dict[str, Any] = {
                "source_type": task.source_type,
                "install_strategy": task.install_strategy,
                "grant_permissions": task.grant_permissions,
                "installed_app_id": task.installed_app_id,
                "installed_activity": task.installed_activity,
            }
            if task.package_id:
                pkg = await db.get(AppPackage, task.package_id)
                if pkg:
                    pkg_payload.update(
                        {
                            "id": pkg.id,
                            "sha256": pkg.sha256,
                            "download_url": f"/internal/packages/{pkg.id}/download",
                            "app_id": (pkg.meta_json or {}).get("package_name")
                            or task.installed_app_id,
                            "version_code": pkg.version_code,
                            "version_name": pkg.version_name,
                            "abis": (pkg.meta_json or {}).get("abis", []),
                        }
                    )

            # Gap 1: Recursively collect referenced CALL_CASE subcases (<=3 depth) for Worker runtime
            subcases_map: dict[str, dict[str, Any]] = {}
            pending_refs: list[str] = []

            def _scan_call_refs(
                dsl_obj: dict[str, Any],
                known: dict[str, dict[str, Any]],
                queue_refs: list[str],
            ) -> None:
                for sec in ("setup", "steps", "teardown"):
                    for st in dsl_obj.get(sec) or []:
                        if st.get("action") == "CALL_CASE" and st.get("case_ref"):
                            ref = str(st["case_ref"])
                            if ref not in known and ref not in queue_refs:
                                queue_refs.append(ref)

            for d_obj in dsl_bundle:
                _scan_call_refs(d_obj, subcases_map, pending_refs)

            depth_guard = 0
            while pending_refs and depth_guard < 3:
                depth_guard += 1
                batch = list(pending_refs)
                pending_refs.clear()
                sub_cases = (
                    (
                        await db.execute(
                            select(TestCase).where(
                                TestCase.project_id == task.project_id,
                                TestCase.deleted_at.is_(None),
                                (TestCase.case_key.in_(batch)) | (TestCase.id.in_(batch)),
                            )
                        )
                    )
                    .scalars()
                    .all()
                )
                for sc in sub_cases:
                    sc_ver = (
                        await db.execute(
                            select(CaseVersion).where(
                                CaseVersion.case_id == sc.id,
                                CaseVersion.version == sc.current_version,
                            )
                        )
                    ).scalar_one_or_none()
                    if sc_ver and isinstance(sc_ver.dsl_json, dict):
                        subcases_map[sc.case_key] = sc_ver.dsl_json
                        subcases_map[sc.id] = sc_ver.dsl_json
                        dsl_bundle.append(sc_ver.dsl_json)
                        _scan_call_refs(sc_ver.dsl_json, subcases_map, pending_refs)

            job_to_send = (
                dev.worker_id,
                {
                    "task_id": task.id,
                    "task_run_id": tr.id,
                    "project_id": task.project_id,
                    "device_id": dev.id,
                    "device_serial": dev.serial,
                    "package": pkg_payload,
                    "suite_vars": suite_vars,
                    "fail_strategy": fail_strategy,
                    "accounts": alias_accts,
                    "account_pools": pool_accts,
                    "env_credential": env_cred_payload,
                    "case_runs": case_payloads,
                    "subcases": subcases_map,
                    "options": task.options_json or {},
                    "project_rules": proj_rules,
                },
            )
            break

        await db.commit()

    if job_to_send is not None:
        from mat_server.services.log_service import emit_exec_log

        worker_id, payload = job_to_send
        await hub.send_to_worker(worker_id, "run_job", payload)
        await emit_exec_log(
            module="TASK",
            event_code="TASK_DISPATCHED",
            message=f"任务已下发至设备 {payload['device_serial']}（共 {len(payload.get('case_runs') or [])} 条用例运行）",
            detail={
                "worker_id": worker_id,
                "device_serial": payload["device_serial"],
                "case_run_count": len(payload.get("case_runs") or []),
                "fail_strategy": payload.get("fail_strategy"),
            },
            project_id=payload.get("project_id"),
            task_id=payload.get("task_id"),
            task_run_id=payload.get("task_run_id"),
            device_id=device_id,
        )
        await hub.broadcast_ui(
            "device.updated",
            {
                "device_id": device_id,
                "status": "BUSY",
                "locked_by": f"task_run:{payload['task_run_id']}",
            },
        )


async def handle_step_result(payload: dict[str, Any]) -> None:
    """R3 locked: Single-step short-tx idempotent upsert on (case_run_id, step_order) + L1 Bug ingestion."""
    case_run_id = str(payload.get("case_run_id") or "")
    step_order = int(payload.get("step_order") or 0)
    if not case_run_id:
        return

    factory = get_session_factory()
    async with factory() as db:
        cr = await db.get(CaseRun, case_run_id)
        if cr is None:
            return
        task = await db.get(Task, cr.task_id)
        if task is None:
            return

        # Idempotent upsert via uk_step_runs_caserun_order (F-01)
        existing = (
            await db.execute(
                select(StepRun).where(
                    StepRun.case_run_id == case_run_id, StepRun.step_order == step_order
                )
            )
        ).scalar_one_or_none()
        if existing is not None:
            # Idempotent duplicate delivery (R3/F-01): skip re-inserting step & bug occurrence
            return
        art = payload.get("artifact_refs") or {}
        sr = StepRun(
            id=new_id(),
            case_run_id=case_run_id,
            step_order=step_order,
            step_id=str(payload.get("step_id") or f"s{step_order}"),
            action=str(payload.get("action") or ""),
            desc_text=str(payload.get("desc_text") or ""),
            locator_tier=str(payload.get("locator_tier") or ""),
            locator_used=str(payload.get("locator_used") or ""),
            locator_attempts_json=list(payload.get("locator_attempts") or []),
            status=str(payload.get("status") or "PASSED"),
            warnings_json=list(payload.get("warnings") or []),
            screenshot_before_path=str(art.get("screenshot_before_path") or ""),
            screenshot_after_path=str(art.get("screenshot_after_path") or ""),
            som_image_path=str(art.get("som_image_path") or ""),
            hierarchy_path=str(art.get("hierarchy_path") or ""),
            tap_point_json=payload.get("tap_point"),
            vision_queue_ms=int(payload.get("vision_queue_ms") or 0),
            l1_signals_json=list(payload.get("l1_signals") or []),
            heal_suggestion_json=payload.get("heal_suggestion"),
            ai_assert_result_json=payload.get("ai_assert_result"),
            ai_call_ids_json=list(payload.get("ai_call_ids") or []),
            duration_ms=int(payload.get("duration_ms") or 0),
            started_at=_parse_dt(payload.get("started_at")),
            ended_at=_parse_dt(payload.get("ended_at")),
        )
        db.add(sr)
        await db.flush()

        from mat_server.services.log_service import add_exec_log

        step_lvl = (
            "ERROR"
            if sr.status == "FAILED"
            else (
                "WARN"
                if (sr.status == "HEALED" or sr.warnings_json or sr.l1_signals_json)
                else "INFO"
            )
        )
        add_exec_log(
            db,
            module="CASE_EXEC",
            event_code="STEP_FAILED" if sr.status == "FAILED" else "STEP_COMPLETED",
            message=f"步骤 #{sr.step_order} [{sr.action}] {sr.desc_text or sr.step_id} -> {sr.status}"
            + (f" ({sr.locator_tier})" if sr.locator_tier else "")
            + (f" · {sr.duration_ms}ms" if sr.duration_ms else ""),
            level=step_lvl,
            source="WORKER",
            detail={
                "step_id": sr.step_id,
                "action": sr.action,
                "status": sr.status,
                "locator_tier": sr.locator_tier,
                "locator_used": sr.locator_used,
                "warnings": sr.warnings_json,
                "l1_signals": sr.l1_signals_json,
                "duration_ms": sr.duration_ms,
            },
            project_id=task.project_id,
            task_id=task.id,
            task_run_id=cr.task_run_id,
            case_run_id=cr.id,
            step_run_id=sr.id,
            device_id=cr.device_id,
        )

        # Convert L1 signals into deduplicated Bugs (F07)
        page_fp = str(payload.get("page_fingerprint") or "unknown")
        dev = await db.get(Device, cr.device_id)
        dev_snap = (
            {"model": dev.model, "serial": dev.serial, "os_version": dev.os_version} if dev else {}
        )
        for sig in sr.l1_signals_json:
            sig_type = str(sig.get("signal") or "") if isinstance(sig, dict) else str(sig)
            if sig_type in (
                "CRASH",
                "NATIVE_CRASH",
                "ANR",
                "PROCESS_DIED",
                "BLANK_SCREEN",
                "ERROR_TEXT",
                "LONG_LOADING",
            ):
                detail = (
                    str(sig.get("detail") or sig.get("text") or sig_type)
                    if isinstance(sig, dict)
                    else sig_type
                )
                await record_bug_if_not_ignored(
                    db,
                    project_id=task.project_id,
                    app_id_str=task.installed_app_id,
                    bug_type=sig_type,
                    page_fp=page_fp,
                    detail_text=detail,
                    title=f"[{sig_type}] {sr.desc_text or sr.step_id}: {detail[:80]}",
                    task_id=task.id,
                    task_run_id=cr.task_run_id,
                    case_run_id=cr.id,
                    step_run_id=sr.id,
                    device_snapshot=dev_snap,
                    evidence={
                        "screenshot_paths": [
                            p for p in [sr.screenshot_before_path, sr.screenshot_after_path] if p
                        ],
                        "detail": detail,
                        "step_id": sr.step_id,
                    },
                )

        await db.commit()
        dev_id_bcast = cr.device_id
        settings_bcast = get_settings()
        from mat_server.storage.local import LocalStorageBackend as _LSB

        shot_after_url = (
            _LSB(settings_bcast.data_dir_resolved).url(
                sr.screenshot_after_path, settings_bcast.aa_secret_key
            )
            if sr.screenshot_after_path
            else ""
        )

    await hub.broadcast_ui(
        "step.completed",
        {
            "task_id": task.id,
            "device_id": dev_id_bcast,
            "case_run_id": case_run_id,
            "step_run": {
                "id": sr.id,
                "step_order": sr.step_order,
                "step_id": sr.step_id,
                "action": sr.action,
                "desc_text": sr.desc_text,
                "status": sr.status,
                "locator_tier": sr.locator_tier,
                "duration_ms": sr.duration_ms,
                "screenshot_after_url": shot_after_url,
                "tap_point": sr.tap_point_json,
                "l1_signals": sr.l1_signals_json,
            },
        },
        project_id=task.project_id,
    )


async def _recompute_task_summary(db: AsyncSession, task: Task) -> None:
    runs = (await db.execute(select(TaskRun).where(TaskRun.task_id == task.id))).scalars().all()
    crs = (await db.execute(select(CaseRun).where(CaseRun.task_id == task.id))).scalars().all()
    case_priorities = (
        {
            c.id: c.priority
            for c in (
                await db.execute(select(TestCase).where(TestCase.id.in_({r.case_id for r in crs})))
            )
            .scalars()
            .all()
        }
        if crs
        else {}
    )

    occ_bug_ids = {
        o.bug_id
        for o in (await db.execute(select(BugOccurrence).where(BugOccurrence.task_id == task.id)))
        .scalars()
        .all()
    }
    active_bugs = (
        (
            await db.execute(
                select(Bug).where(Bug.id.in_(occ_bug_ids), Bug.status.in_(["PENDING", "CONFIRMED"]))
            )
        )
        .scalars()
        .all()
        if occ_bug_ids
        else []
    )
    metrics = compute_quality_metrics(
        [
            {
                "status": cr.status,
                "is_flaky": cr.is_flaky,
                "priority": case_priorities.get(cr.case_id, "P1"),
                "review_status": cr.review_status,
            }
            for cr in crs
            if not cr.is_suite_setup
        ],
        [{"severity": b.severity} for b in active_bugs],
    )
    task.stats_json = {
        "total": metrics.total,
        "passed": metrics.passed,
        "healed_pass": metrics.healed_pass,
        "failed": metrics.failed,
        "blocked": metrics.blocked,
        "skipped": metrics.skipped,
        "running": metrics.running,
        "bugs": len(active_bugs),
        "p0_bugs": metrics.p0_bugs,
        "p1_bugs": metrics.p1_bugs,
        "pass_rate": metrics.pass_rate,
        "score": metrics.score,
        "risk_level": metrics.risk_level,
        "risk_reasons": metrics.risk_reasons,
    }

    # Rule-based task-level attribution clusters: group cases sharing the same Bug fingerprint first (AC-F11-04)
    bug_by_id = {b.id: b for b in active_bugs}
    occs_all = (
        (await db.execute(select(BugOccurrence).where(BugOccurrence.task_id == task.id)))
        .scalars()
        .all()
    )
    bug_cases: dict[str, set[str]] = {}
    bug_titles_by_cr: dict[str, list[str]] = {}
    cr_by_id = {cr.id: cr for cr in crs}
    for o in occs_all:
        if o.case_run_id and o.case_run_id in cr_by_id and o.bug_id in bug_by_id:
            bug_cases.setdefault(o.bug_id, set()).add(cr_by_id[o.case_run_id].case_id)
            bug_titles_by_cr.setdefault(o.case_run_id, []).append(bug_by_id[o.bug_id].title)

    rule_clusters: list[dict[str, Any]] = []
    clustered_cases: set[str] = set()
    for bid, cids in bug_cases.items():
        b = bug_by_id[bid]
        rule_clusters.append(
            {
                "category": "PRODUCT_BUG",
                "title": f"[{b.severity} {b.type}] {b.title}（波及 {len(cids)} 条用例）",
                "case_ids": sorted(cids),
                "conclusion": f"同一缺陷指纹触发，累计复现 {b.occurrence_count} 次",
                "bug_id": b.id,
            }
        )
        clustered_cases.update(cids)

    by_cat: dict[str, set[str]] = {}
    for cr in crs:
        if cr.status in ("FAILED", "BLOCKED", "HEALED_PASS") and cr.case_id not in clustered_cases:
            cat = cr.category or "UNKNOWN"
            by_cat.setdefault(cat, set()).add(cr.case_id)
    for cat, cids in by_cat.items():
        rule_clusters.append(
            {
                "category": cat,
                "title": f"{cat} 类问题（涉及 {len(cids)} 条用例）",
                "case_ids": sorted(cids),
                "conclusion": f"按规则汇总归类为 {cat}",
            }
        )
    task.summary_json = {"clusters": rule_clusters, "summary": ""}

    all_done = all(tr.status in ("FINISHED", "BLOCKED", "CANCELLED", "ERROR") for tr in runs)
    if all_done and task.status not in ("FINISHED", "CANCELLED"):
        now = utc_now()
        task.status = "FINISHED"
        task.finished_at = now

        # FR-F11-05: Invoke task-level Diagnostician ONLY if there are abnormal runs (P1: 0 LLM when all PASSED!)
        failure_items = [
            {
                "case_id": cr.case_id,
                "status": cr.status,
                "category": cr.category or "UNKNOWN",
                "conclusion": cr.ai_conclusion or "",
                "bug_titles": bug_titles_by_cr.get(cr.id, []),
            }
            for cr in crs
            if cr.status in ("FAILED", "BLOCKED", "HEALED_PASS")
        ]
        if failure_items:
            from mat_server.agents.service import run_task_diagnosis

            ai_diag = await run_task_diagnosis(
                db,
                project_id=task.project_id,
                task_id=task.id,
                failure_items=failure_items,
            )
            if ai_diag is not None:
                task.summary_json = {
                    "clusters": ai_diag["clusters"] or rule_clusters,
                    "summary": ai_diag["summary"],
                    "source": "AI",
                    "ai_call_id": ai_diag["ai_call_id"],
                }

        # Freeze v1 report snapshot with offline HTML/MD/JSON exports for regression tasks (Q4 / F14)
        if task.type == "REGRESSION":
            from mat_server.services.notify_service import dispatch_event_notifications
            from mat_server.services.report_service import (
                build_summary_json,
                generate_and_store_report,
            )

            await generate_and_store_report(
                db, task, version=1, generation_note="任务结束自动冻结快照"
            )
            summary_payload = await build_summary_json(db, task, report_version=1)
            await dispatch_event_notifications(
                db,
                project_id=task.project_id,
                trigger_event="TASK_FINISHED",
                task_id=task.id,
                pass_rate=metrics.pass_rate,
                task_status=task.status,
                payload={"subject": f"[回归完成] {task.name}", "summary": summary_payload},
            )
            if metrics.failed > 0 or (metrics.pass_rate is not None and metrics.pass_rate < 1.0):
                await dispatch_event_notifications(
                    db,
                    project_id=task.project_id,
                    trigger_event="TASK_FAILED",
                    task_id=task.id,
                    pass_rate=metrics.pass_rate,
                    task_status=task.status,
                    payload={"subject": f"[回归告警] {task.name}", "summary": summary_payload},
                )
            cb_url = (
                task.callback_url or (task.options_json or {}).get("callback_url") or ""
            ).strip()
            if cb_url.startswith(("http://", "https://")):
                try:
                    import httpx as _httpx

                    async with _httpx.AsyncClient(timeout=15.0) as _cli:
                        await _cli.post(cb_url, json=summary_payload)
                except Exception as cb_exc:
                    logger.warning("CI callback_url %s failed: %s", cb_url, cb_exc)
    task.updated_at = utc_now()


async def handle_run_status(payload: dict[str, Any]) -> None:
    task_run_id = str(payload.get("task_run_id") or "")
    case_run_id = payload.get("case_run_id")
    status = str(payload.get("status") or "")
    if not task_run_id:
        return

    freed_device_id: str | None = None
    factory = get_session_factory()
    async with factory() as db:
        tr = await db.get(TaskRun, task_run_id)
        if tr is None:
            return
        task = await db.get(Task, tr.task_id)
        if task is None:
            return

        now = utc_now()
        if case_run_id:
            cr = await db.get(CaseRun, str(case_run_id))
            if cr is not None:
                cr.status = status
                if status == "HEALED_PASS" and cr.review_status == "NONE":
                    cr.review_status = "PENDING"
                if payload.get("category"):
                    cr.category = str(payload["category"])
                    cr.category_source = "RULE"
                if payload.get("conclusion"):
                    cr.ai_conclusion = str(payload["conclusion"])
                if payload.get("is_flaky") is not None:
                    cr.is_flaky = bool(payload["is_flaky"])
                if payload.get("cancelled_at_step_id"):
                    cr.cancelled_at_step_id = str(payload["cancelled_at_step_id"])
                if payload.get("hierarchy_archive_path"):
                    cr.hierarchy_archive_path = str(payload["hierarchy_archive_path"])
                if payload.get("duration_ms") is not None:
                    cr.duration_ms = int(payload["duration_ms"])
                if status == "RUNNING":
                    cr.started_at = cr.started_at or now
                elif status in ("PASSED", "HEALED_PASS", "FAILED", "BLOCKED", "SKIPPED"):
                    from mat_server.services.log_service import add_exec_log

                    cr.finished_at = now
                    cr_lvl = (
                        "ERROR"
                        if status in ("FAILED", "BLOCKED")
                        else ("WARN" if status in ("HEALED_PASS", "SKIPPED") else "INFO")
                    )
                    add_exec_log(
                        db,
                        module="CASE_EXEC",
                        event_code=f"CASE_{status}",
                        message=f"用例执行结束：{status}"
                        + (f" [{cr.category}]" if cr.category else "")
                        + (f" · {cr.ai_conclusion}" if cr.ai_conclusion else ""),
                        level=cr_lvl,
                        source="WORKER",
                        detail={
                            "status": status,
                            "category": cr.category,
                            "is_flaky": cr.is_flaky,
                            "duration_ms": cr.duration_ms,
                            "cancelled_at_step_id": cr.cancelled_at_step_id,
                        },
                        project_id=task.project_id,
                        task_id=task.id,
                        task_run_id=cr.task_run_id,
                        case_run_id=cr.id,
                        device_id=cr.device_id,
                    )
                    # Gap 7: Write back trial execution status to CaseDraft when task is a draft trial
                    if task.trigger_type == "TRIAL":
                        draft_row = await db.get(CaseDraft, cr.case_id)
                        if draft_row is not None:
                            draft_row.last_trial_status = status
                            draft_row.last_trial_result_json = {
                                "task_id": task.id,
                                "case_run_id": cr.id,
                                "status": status,
                                "conclusion": cr.ai_conclusion,
                                "duration_ms": cr.duration_ms,
                            }
                            draft_row.updated_at = now
                    # Gap 6 + P0-4: Case-level Diagnostician for FAILED / HEALED_PASS with same-task dedup
                    if status in ("FAILED", "HEALED_PASS") and task.trigger_type != "TRIAL":
                        from mat_server.agents.service import run_case_diagnosis

                        # P0-4: Reuse an existing diagnosis from the SAME task if category & failure conclusion match
                        reuse_diag = None
                        if cr.ai_conclusion:
                            reuse_diag = (
                                await db.execute(
                                    select(CaseRun)
                                    .where(
                                        CaseRun.task_id == task.id,
                                        CaseRun.id != cr.id,
                                        CaseRun.status == status,
                                        CaseRun.category == (cr.category or ""),
                                        CaseRun.ai_conclusion == cr.ai_conclusion,
                                        CaseRun.ai_suggestion != "",
                                    )
                                    .limit(1)
                                )
                            ).scalar_one_or_none()
                        if reuse_diag is not None:
                            cr.ai_suggestion = reuse_diag.ai_suggestion
                        else:
                            steps_q = (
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
                            sigs = [sig for s in steps_q for sig in (s.l1_signals_json or [])]
                            step_sum = "; ".join(
                                f"#{s.step_order} {s.action}({s.status})" for s in steps_q[-8:]
                            )
                            diag = await run_case_diagnosis(
                                db,
                                project_id=task.project_id,
                                task_id=task.id,
                                case_run_id=cr.id,
                                rule_category=cr.category or "UNKNOWN",
                                signals=sigs,
                                conclusion=cr.ai_conclusion or "",
                                step_summary=step_sum,
                            )
                            if diag is not None:
                                if not cr.category or cr.category == "UNKNOWN":
                                    cr.category = diag.get("category") or "UNKNOWN"
                                    cr.category_source = "AI"
                                if diag.get("conclusion") and not cr.ai_conclusion:
                                    cr.ai_conclusion = str(diag["conclusion"])
                                if diag.get("suggestion"):
                                    cr.ai_suggestion = str(diag["suggestion"])
        else:
            tr.status = status
            if payload.get("reason"):
                tr.status_reason = str(payload["reason"])
            if payload.get("log_file_path"):
                tr.log_file_path = str(payload["log_file_path"])
            if payload.get("time_offset_ms") is not None:
                tr.time_offset_ms = int(payload["time_offset_ms"])
            if status in ("FINISHED", "BLOCKED", "CANCELLED", "ERROR"):
                tr.finished_at = now
                freed_device_id = tr.device_id
                await release_task_run_resources(db, tr)

        await _recompute_task_summary(db, task)
        await db.commit()
        proj_id = task.project_id
        task_id = task.id
        task_status = task.status
        stats_json = task.stats_json

    await hub.broadcast_ui(
        "task.progress",
        {
            "task_id": task_id,
            "task_run_id": task_run_id,
            "status": task_status,
            "stats_json": stats_json,
        },
        project_id=proj_id,
    )
    if freed_device_id:
        await dispatch_pending_for_device(freed_device_id)
