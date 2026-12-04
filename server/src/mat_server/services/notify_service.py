"""Multi-channel notification delivery (Webhook HMAC-SHA256 & SMTP Email) with 3x retry backoff 10s/30s/90s (F14)."""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
from datetime import timedelta
from email.message import EmailMessage
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mat_server.core.config import get_settings
from mat_server.core.security import decrypt_secret
from mat_server.models.orm import NotifyLog, NotifyRule, Report
from mat_server.storage.local import LocalStorageBackend
from mat_shared.ids import new_id, utc_now

logger = logging.getLogger(__name__)

# FR-F14-05: 3 retries with 10s / 30s / 90s intervals
RETRY_BACKOFF_SECONDS = (10, 30, 90)


def compute_webhook_signature(secret: str, body_bytes: bytes) -> str:
    """FR-F14-03 / AC-F14-02: Compute `sha256=<HMAC_HEX>` header value for X-MATPlatform-Signature."""
    digest = hmac.new(secret.encode("utf-8"), body_bytes, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def verify_webhook_signature(secret: str, body_bytes: bytes, signature_header: str) -> bool:
    expected = compute_webhook_signature(secret, body_bytes)
    return hmac.compare_digest(expected, signature_header)


async def _send_channel_once(
    rule: NotifyRule,
    payload: dict[str, Any],
    *,
    html_attachment_bytes: bytes | None = None,
) -> tuple[bool, str]:
    cfg_raw = decrypt_secret(rule.config_encrypted, get_settings().aa_secret_key)
    cfg = json.loads(cfg_raw) if cfg_raw else {}

    if rule.channel_type == "WEBHOOK":
        url = str(cfg.get("url") or "").strip()
        if not url:
            return False, "Webhook URL 为空"
        body_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers = {"Content-Type": "application/json; charset=utf-8"}
        for hk, hv in (cfg.get("headers") or {}).items():
            headers[str(hk)] = str(hv)
        secret = str(cfg.get("secret") or "")
        if secret:
            headers["X-MATPlatform-Signature"] = compute_webhook_signature(secret, body_bytes)
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.post(url, content=body_bytes, headers=headers)
            if 200 <= resp.status_code < 300:
                return True, f"HTTP {resp.status_code}"
            return False, f"HTTP {resp.status_code}: {resp.text[:240]}"
        except Exception as exc:
            return False, str(exc)[:300]

    if rule.channel_type == "EMAIL":
        try:
            import aiosmtplib

            msg = EmailMessage()
            msg["Subject"] = str(payload.get("subject") or f"[MAT-Platform] {payload.get('event')}")
            msg["From"] = str(cfg.get("from_addr") or cfg.get("username") or "mat@localhost")
            to_list = cfg.get("to") or []
            msg["To"] = ", ".join(to_list) if isinstance(to_list, list) else str(to_list)
            msg.set_content(json.dumps(payload, ensure_ascii=False, indent=2))
            if html_attachment_bytes:
                msg.add_attachment(
                    html_attachment_bytes,
                    maintype="text",
                    subtype="html",
                    filename="report.html",
                )
            await aiosmtplib.send(
                msg,
                hostname=str(cfg.get("host") or "127.0.0.1"),
                port=int(cfg.get("port") or 587),
                username=cfg.get("username") or None,
                password=cfg.get("password") or None,
                start_tls=bool(cfg.get("use_tls", True)),
                timeout=15.0,
            )
            return True, "SMTP OK"
        except Exception as exc:
            return False, f"SMTP 失败：{exc}"[:300]

    return False, f"不支持的推送通道类型：{rule.channel_type}"


async def dispatch_event_notifications(
    db: AsyncSession,
    *,
    project_id: str,
    trigger_event: str,
    payload: dict[str, Any],
    task_id: str | None = None,
    bug_id: str | None = None,
    pass_rate: float | None = None,
    task_status: str | None = None,
) -> list[NotifyLog]:
    """Trigger matching project notify_rules respecting Q3 (cancelled no fail alert) and P0 dedup."""
    # Q3: Cancelled tasks NEVER trigger failure notifications
    if task_status == "CANCELLED" and trigger_event == "TASK_FAILED":
        return []

    rules = (
        (
            await db.execute(
                select(NotifyRule).where(
                    NotifyRule.project_id == project_id, NotifyRule.is_enabled.is_(True)
                )
            )
        )
        .scalars()
        .all()
    )
    if not rules:
        return []

    # Load report HTML attachment if task_id provided
    html_bytes: bytes | None = None
    if task_id:
        rep = (
            await db.execute(
                select(Report)
                .where(Report.task_id == task_id)
                .order_by(Report.version.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if rep and rep.html_path:
            p = LocalStorageBackend(get_settings().data_dir_resolved).resolve_existing(
                rep.html_path
            )
            if p is not None:
                html_bytes = p.read_bytes()

    created_logs: list[NotifyLog] = []
    now = utc_now()
    for rule in rules:
        triggers = set(rule.triggers_json or [])
        if trigger_event not in triggers:
            continue
        if (
            trigger_event == "TASK_FAILED"
            and rule.threshold_pass_rate is not None
            and pass_rate is not None
            and pass_rate >= rule.threshold_pass_rate
        ):
            continue

        # FR-F14-04: P0 Bug alert sent at most once per (task_id, bug_id, rule)
        if trigger_event == "P0_BUG" and task_id and bug_id:
            dup = (
                await db.execute(
                    select(NotifyLog).where(
                        NotifyLog.notify_rule_id == rule.id,
                        NotifyLog.task_id == task_id,
                        NotifyLog.bug_id == bug_id,
                        NotifyLog.trigger_event == "P0_BUG",
                    )
                )
            ).scalar_one_or_none()
            if dup is not None:
                continue

        envelope = {"event": trigger_event, "project_id": project_id, **payload}
        ok, detail = await _send_channel_once(rule, envelope, html_attachment_bytes=html_bytes)
        log = NotifyLog(
            id=new_id(),
            project_id=project_id,
            notify_rule_id=rule.id,
            task_id=task_id,
            bug_id=bug_id,
            trigger_event=trigger_event,
            status="SENT" if ok else "RETRYING",
            retry_count=0,
            next_retry_at=None if ok else (now + timedelta(seconds=RETRY_BACKOFF_SECONDS[0])),
            response_detail=detail,
            sent_at=now if ok else None,
            created_at=now,
        )
        db.add(log)
        created_logs.append(log)

    await db.flush()
    return created_logs


async def resend_notify_log(
    db: AsyncSession, log: NotifyLog, *, is_scheduled_retry: bool = False
) -> NotifyLog:
    rule = await db.get(NotifyRule, log.notify_rule_id)
    now = utc_now()
    if rule is None:
        log.status = "FAILED"
        log.next_retry_at = None
        log.response_detail = "关联推送规则已被删除"
        await db.flush()
        return log

    payload: dict[str, Any] = {
        "event": log.trigger_event,
        "project_id": log.project_id,
        "task_id": log.task_id,
        "bug_id": log.bug_id,
        "retry": log.retry_count + (1 if is_scheduled_retry else 0),
    }
    ok, detail = await _send_channel_once(rule, payload)
    if is_scheduled_retry:
        log.retry_count += 1
    log.response_detail = detail
    if ok:
        log.status = "SENT"
        log.sent_at = now
        log.next_retry_at = None
    elif log.retry_count >= len(RETRY_BACKOFF_SECONDS):
        log.status = "FAILED"
        log.next_retry_at = None
    else:
        delay = RETRY_BACKOFF_SECONDS[min(log.retry_count, len(RETRY_BACKOFF_SECONDS) - 1)]
        log.status = "RETRYING"
        log.next_retry_at = now + timedelta(seconds=delay)
    await db.flush()
    return log


async def process_due_notify_retries(db: AsyncSession) -> int:
    now = utc_now()
    due = (
        (
            await db.execute(
                select(NotifyLog).where(
                    NotifyLog.status == "RETRYING",
                    NotifyLog.next_retry_at.is_not(None),
                    NotifyLog.next_retry_at <= now,
                )
            )
        )
        .scalars()
        .all()
    )
    for log in due:
        await resend_notify_log(db, log, is_scheduled_retry=True)
    if due:
        await db.commit()
    return len(due)
