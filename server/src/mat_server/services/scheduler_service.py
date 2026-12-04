"""APScheduler Cron scheduler & Tiered Artifact Cleanup service (F15)."""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any
from zoneinfo import ZoneInfo

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mat_server.core.config import get_settings
from mat_server.db.session import get_session_factory
from mat_server.models.orm import (
    Bug,
    BugOccurrence,
    CaseRun,
    Dataset,
    Device,
    Project,
    Schedule,
    StepRun,
    Suite,
    Task,
    TaskRun,
    TestCase,
)
from mat_server.services.notify_service import process_due_notify_retries
from mat_server.services.task_orchestrator import dispatch_pending_for_device
from mat_server.storage.local import LocalStorageBackend
from mat_shared.ids import new_id, utc_now

logger = logging.getLogger(__name__)


def parse_cron_next_run(cron_expr: str, timezone_str: str = "Asia/Shanghai"):
    tz = ZoneInfo(timezone_str)
    trigger = CronTrigger.from_crontab(cron_expr.strip(), timezone=tz)
    return trigger, trigger.get_next_fire_time(None, utc_now().astimezone(tz))


async def trigger_schedule_execution(schedule_id: str) -> str | None:
    """Instantiate & dispatch a Task from a Schedule's task_template_json (FR-F15-01 / AC-F15-01)."""
    factory = get_session_factory()
    dispatched_devices: list[str] = []
    created_task_id: str | None = None

    async with factory() as db:
        sched = await db.get(Schedule, schedule_id)
        if sched is None or not sched.is_enabled:
            return None
        tpl = dict(sched.task_template_json or {})
        dev_ids: list[str] = list(tpl.get("device_ids") or [])
        if not dev_ids:
            idle_devs = (
                (await db.execute(select(Device).where(Device.status != "OFFLINE").limit(2)))
                .scalars()
                .all()
            )
            dev_ids = [d.id for d in idle_devs]
        if not dev_ids:
            logger.warning("Schedule %s skipped: no target devices", sched.name)
            return None

        suite_id = tpl.get("suite_id")
        case_ids: list[str] = list(tpl.get("case_ids_json") or [])
        setup_case_id: str | None = None
        if suite_id:
            su = await db.get(Suite, suite_id)
            if su and su.deleted_at is None:
                setup_case_id = su.setup_case_id
                if not case_ids:
                    case_ids = list(su.case_ids_json or [])

        now = utc_now()
        task = Task(
            id=new_id(),
            project_id=sched.project_id,
            name=f"[定时] {sched.name} ({now.strftime('%m-%d %H:%M')})",
            type="REGRESSION",
            source_type=str(
                tpl.get("source_type") or ("REPO" if tpl.get("package_id") else "INSTALLED")
            ),
            package_id=tpl.get("package_id"),
            installed_app_id=str(tpl.get("installed_app_id") or ""),
            install_strategy=str(tpl.get("install_strategy") or "LAUNCH_ONLY"),
            suite_id=suite_id,
            case_ids_json=case_ids,
            env_credential_id=tpl.get("env_credential_id"),
            options_json=tpl.get("options_json") or {},
            status="PENDING",
            stats_json={},
            trigger_type="SCHEDULED",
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
            if setup_case_id:
                sc = await db.get(TestCase, setup_case_id)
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

        _, next_fire = parse_cron_next_run(sched.cron_expr, sched.timezone)
        sched.last_run_at = now
        sched.last_task_id = task.id
        sched.next_run_at = next_fire
        sched.updated_at = now
        created_task_id = task.id
        dispatched_devices = list(dev_ids)
        await db.commit()

    for did in dispatched_devices:
        await dispatch_pending_for_device(did)
    return created_task_id


async def run_tiered_artifact_cleanup(
    db: AsyncSession,
    *,
    project_id: str | None = None,
    passed_days_override: int | None = None,
    issue_days_override: int | None = None,
) -> dict[str, int]:
    """FR-F15-04 / AC-F15-03 / D4: Clean PASSED vs ISSUE step artifacts while preserving DB rows & retained Bugs."""
    settings = get_settings()
    storage = LocalStorageBackend(settings.data_dir_resolved)
    now = utc_now()

    # Collect case_run_ids tied to retain_forever bugs (never delete their artifacts!)
    retained_bug_ids = {
        b.id
        for b in (await db.execute(select(Bug).where(Bug.is_retain_forever.is_(True))))
        .scalars()
        .all()
    }
    retained_cr_ids: set[str] = set()
    if retained_bug_ids:
        retained_cr_ids = {
            o.case_run_id
            for o in (
                await db.execute(
                    select(BugOccurrence).where(BugOccurrence.bug_id.in_(retained_bug_ids))
                )
            )
            .scalars()
            .all()
            if o.case_run_id
        }

    proj_stmt = select(Project).where(Project.deleted_at.is_(None))
    if project_id:
        proj_stmt = proj_stmt.where(Project.id == project_id)
    projects = (await db.execute(proj_stmt)).scalars().all()

    files_deleted = 0
    bytes_freed = 0
    passed_steps_cleaned = 0
    issue_steps_cleaned = 0

    def _unlink_rel(rel: str) -> bool:
        nonlocal files_deleted, bytes_freed
        if not rel:
            return False
        p = storage.resolve_existing(rel)
        if p is not None and p.is_file():
            sz = p.stat().st_size
            p.unlink(missing_ok=True)
            files_deleted += 1
            bytes_freed += sz
            return True
        return False

    for proj in projects:
        ps = proj.settings_json or {}
        passed_days = (
            passed_days_override
            if passed_days_override is not None
            else int(ps.get("passed_artifact_days", settings.aa_passed_artifact_days))
        )
        issue_days = (
            issue_days_override
            if issue_days_override is not None
            else int(ps.get("issue_artifact_days", settings.aa_issue_artifact_days))
        )
        passed_cutoff = now - timedelta(days=passed_days)
        issue_cutoff = now - timedelta(days=issue_days)

        task_ids = [
            t.id
            for t in (await db.execute(select(Task).where(Task.project_id == proj.id)))
            .scalars()
            .all()
        ]
        if not task_ids:
            continue

        crs = (
            (await db.execute(select(CaseRun).where(CaseRun.task_id.in_(task_ids)))).scalars().all()
        )
        for cr in crs:
            if cr.id in retained_cr_ids:
                continue
            ref_dt = cr.finished_at or cr.created_at
            if ref_dt.tzinfo is None:
                ref_dt = ref_dt.replace(tzinfo=now.tzinfo)

            is_passed = cr.status == "PASSED"
            expired = (ref_dt <= passed_cutoff) if is_passed else (ref_dt <= issue_cutoff)
            if not expired:
                continue

            if cr.hierarchy_archive_path:
                _unlink_rel(cr.hierarchy_archive_path)
                cr.hierarchy_archive_path = ""

            steps = (
                (await db.execute(select(StepRun).where(StepRun.case_run_id == cr.id)))
                .scalars()
                .all()
            )
            for st in steps:
                touched = False
                for attr in (
                    "screenshot_before_path",
                    "screenshot_after_path",
                    "som_image_path",
                    "hierarchy_path",
                ):
                    val = getattr(st, attr)
                    if val:
                        _unlink_rel(val)
                        setattr(st, attr, "")
                        touched = True
                if touched:
                    if is_passed:
                        passed_steps_cleaned += 1
                    else:
                        issue_steps_cleaned += 1

    await db.commit()
    return {
        "files_deleted": files_deleted,
        "bytes_freed": bytes_freed,
        "passed_steps_cleaned": passed_steps_cleaned,
        "issue_steps_cleaned": issue_steps_cleaned,
    }


class SchedulerManager:
    """Manages APScheduler jobs for Cron schedules, notify retries, and daily cleanup."""

    def __init__(self) -> None:
        self.scheduler = AsyncIOScheduler()
        self._started = False

    def start(self) -> None:
        if self._started:
            return
        self.scheduler.add_job(
            self._notify_retry_job,
            "interval",
            seconds=15,
            id="sys_notify_retry",
            replace_existing=True,
        )
        self.scheduler.add_job(
            self._daily_cleanup_job,
            "cron",
            hour=3,
            minute=0,
            id="sys_daily_cleanup",
            replace_existing=True,
        )
        self.scheduler.start()
        self._started = True

    def shutdown(self) -> None:
        if self._started:
            self.scheduler.shutdown(wait=False)
            self._started = False

    async def sync_schedules_from_db(self) -> None:
        factory = get_session_factory()
        async with factory() as db:
            rows = (
                (await db.execute(select(Schedule).where(Schedule.is_enabled.is_(True))))
                .scalars()
                .all()
            )
        for s in rows:
            self.register_schedule(s)

    def register_schedule(self, sched: Schedule) -> None:
        job_id = f"sched_{sched.id}"
        if not sched.is_enabled:
            self.remove_schedule(sched.id)
            return
        try:
            trigger, _ = parse_cron_next_run(sched.cron_expr, sched.timezone)
            self.scheduler.add_job(
                trigger_schedule_execution,
                trigger,
                args=[sched.id],
                id=job_id,
                replace_existing=True,
            )
        except Exception as exc:
            logger.warning("Failed to register schedule %s: %s", sched.id, exc)

    def remove_schedule(self, schedule_id: str) -> None:
        job_id = f"sched_{schedule_id}"
        if self.scheduler.get_job(job_id) is not None:
            self.scheduler.remove_job(job_id)

    async def _notify_retry_job(self) -> None:
        try:
            factory = get_session_factory()
            async with factory() as db:
                await process_due_notify_retries(db)
        except Exception as exc:
            logger.debug("notify retry tick skipped: %s", exc)

    async def _daily_cleanup_job(self) -> None:
        try:
            factory = get_session_factory()
            async with factory() as db:
                res = await run_tiered_artifact_cleanup(db)
                logger.info("Daily artifact cleanup complete: %s", res)
        except Exception as exc:
            logger.warning("Daily cleanup failed: %s", exc)


scheduler_manager = SchedulerManager()
