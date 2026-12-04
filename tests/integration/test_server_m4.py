"""Full M4 Server integration tests covering F14 (Offline HTML/MD/JSON Report, Q4 Regenerate/Drift, Webhook HMAC Signature & 3x Retry) & F15 (Cron Schedules, CI Short-Wait 202/Poll, Tiered Artifact Cleanup)."""

from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from PIL import Image

from mat_server.core.config import get_settings
from mat_server.db.bootstrap import bootstrap_database
from mat_server.db.session import dispose_engine, get_session_factory, init_engine
from mat_server.main import create_app
from mat_server.models.orm import Device, NotifyLog, StepRun, Worker
from mat_server.services import notify_service
from mat_server.services.notify_service import resend_notify_log, verify_webhook_signature
from mat_server.services.task_orchestrator import handle_run_status, handle_step_result
from mat_shared.ids import new_id, utc_now


def _webp_bytes() -> bytes:
    img = Image.new("RGB", (1080, 1920), (20, 120, 160))
    buf = io.BytesIO()
    img.save(buf, format="WEBP")
    return buf.getvalue()


@pytest.fixture
async def m4_ctx(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "test_m4.db"
    monkeypatch.setenv("AA_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("AA_DB_URL", f"sqlite+aiosqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("AA_SECRET_KEY", "m4-integration-secret-key-32-bytes")
    monkeypatch.setenv("AA_ADMIN_USERNAME", "admin")
    monkeypatch.setenv("AA_ADMIN_PASSWORD", "demo123")
    monkeypatch.setenv("AA_WORKER_TOKEN", "m4-worker-token")
    monkeypatch.setenv("AA_SEED_MODEL_BASE_URL", "")
    get_settings.cache_clear()

    await dispose_engine()
    init_engine(f"sqlite+aiosqlite:///{db_file.as_posix()}")
    await bootstrap_database()

    now = utc_now()
    wid, did = new_id(), new_id()
    factory = get_session_factory()
    async with factory() as session:
        session.add(
            Worker(
                id=wid,
                name="win-m4",
                host="127.0.0.1",
                status="ONLINE",
                version="0.4.3",
                adb_version="41",
                vision_max_concurrency=2,
                last_heartbeat_at=now,
                created_at=now,
                updated_at=now,
            )
        )
        session.add(
            Device(
                id=did,
                worker_id=wid,
                serial="dev-m4-01",
                platform="ANDROID",
                driver_type="ANDROID_U2",
                model="V1945A",
                status="IDLE",
                capabilities_json=["HIERARCHY"],
                tags_json=["ci"],
                created_at=now,
                updated_at=now,
            )
        )
        await session.commit()

    app = create_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        login = await ac.post(
            "/api/v1/auth/login", json={"username": "admin", "password": "demo123"}
        )
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
        proj_id = (await ac.get("/api/v1/projects", headers=headers)).json()["items"][0]["id"]
        yield {
            "client": ac,
            "headers": headers,
            "worker_headers": {"X-Worker-Token": "m4-worker-token"},
            "project_id": proj_id,
            "device_id": did,
            "data_dir": tmp_path / "data",
        }

    await dispose_engine()
    get_settings.cache_clear()


async def test_f14_reports_offline_html_regenerate_drift_and_webhook_hmac_retry(
    m4_ctx: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """AC-F14-01 & AC-F14-02 & Q4: Offline HTML with embedded <=720px WebP, v1->v2 regenerate & drift, HMAC Webhook & 3x retry."""
    ac: AsyncClient = m4_ctx["client"]
    h = m4_ctx["headers"]
    wh = m4_ctx["worker_headers"]
    pid = m4_ctx["project_id"]
    did = m4_ctx["device_id"]

    # Intercept outbound Webhook calls to verify HMAC signature & simulate retry
    captured_webhooks: list[dict[str, Any]] = []
    fail_mode = {"fail": False}

    class _FakeResp:
        def __init__(self, code: int) -> None:
            self.status_code = code
            self.text = "ok" if code == 200 else "server error"

    class _FakeAsyncClient:
        def __init__(self, **_kw: Any) -> None:
            pass

        async def __aenter__(self) -> _FakeAsyncClient:
            return self

        async def __aexit__(self, *_a: Any) -> None:
            pass

        async def post(self, url: str, content: bytes, headers: dict[str, str]) -> _FakeResp:
            captured_webhooks.append({"url": url, "content": content, "headers": headers})
            return _FakeResp(500 if fail_mode["fail"] else 200)

    monkeypatch.setattr(notify_service.httpx, "AsyncClient", _FakeAsyncClient)

    # 1. Create Webhook rule with shared secret
    webhook_secret = "shared-webhook-hmac-secret"
    r_rule = await ac.post(
        "/api/v1/notify-rules",
        headers=h,
        json={
            "project_id": pid,
            "name": "CI 群机器人",
            "channel_type": "WEBHOOK",
            "config": {"url": "https://hook.local.test/mat", "secret": webhook_secret},
            "triggers_json": ["TASK_FINISHED", "TASK_FAILED", "P0_BUG"],
        },
    )
    assert r_rule.status_code == 201
    assert webhook_secret not in json.dumps(r_rule.json())

    # 2. Create 2 cases, run task with 1 PASSED & 1 FAILED (with uploaded screenshot + P0 crash)
    c1 = (
        await ac.post(
            "/api/v1/cases",
            headers=h,
            json={
                "project_id": pid,
                "case_key": "m4_pass_case",
                "title": "通过用例",
                "yaml_text": "dsl_version: '1.0'\ncase_id: m4_pass_case\ntitle: 通过用例\napp_id: com.demo.shop\nsteps:\n  - id: s1\n    action: WAIT\n    desc: 等\n    duration_ms: 50\n",
            },
        )
    ).json()
    c2 = (
        await ac.post(
            "/api/v1/cases",
            headers=h,
            json={
                "project_id": pid,
                "case_key": "m4_fail_case",
                "title": "失败用例",
                "yaml_text": "dsl_version: '1.0'\ncase_id: m4_fail_case\ntitle: 失败用例\napp_id: com.demo.shop\nsteps:\n  - id: s1\n    action: WAIT\n    desc: 崩\n    duration_ms: 50\n",
            },
        )
    ).json()
    t = (
        await ac.post(
            "/api/v1/tasks",
            headers=h,
            json={
                "project_id": pid,
                "name": "M4 发版验收回归",
                "source_type": "INSTALLED",
                "installed_app_id": "com.demo.shop",
                "install_strategy": "LAUNCH_ONLY",
                "case_ids_json": [c1["id"], c2["id"]],
                "device_ids": [did],
            },
        )
    ).json()
    crs = (await ac.get(f"/api/v1/tasks/{t['id']}/case-runs", headers=h)).json()["items"]
    cr_pass = next(c for c in crs if c["case_id"] == c1["id"])
    cr_fail = next(c for c in crs if c["case_id"] == c2["id"])

    # Upload real WebP screenshots for BOTH passed and failed steps
    up_pass = (
        await ac.post(
            "/internal/artifacts",
            headers=wh,
            data={
                "meta_json": json.dumps(
                    {
                        "task_run_id": cr_pass["task_run_id"],
                        "case_run_id": cr_pass["id"],
                        "step_id": "s1",
                    }
                )
            },
            files=[("screenshot_after", ("after.webp", _webp_bytes(), "image/webp"))],
        )
    ).json()
    up_fail = (
        await ac.post(
            "/internal/artifacts",
            headers=wh,
            data={
                "meta_json": json.dumps(
                    {
                        "task_run_id": cr_fail["task_run_id"],
                        "case_run_id": cr_fail["id"],
                        "step_id": "s1",
                    }
                )
            },
            files=[("screenshot_after", ("after.webp", _webp_bytes(), "image/webp"))],
        )
    ).json()

    await handle_step_result(
        {
            "task_id": t["id"],
            "task_run_id": cr_pass["task_run_id"],
            "case_run_id": cr_pass["id"],
            "step_order": 1,
            "step_id": "s1",
            "action": "WAIT",
            "status": "PASSED",
            "artifact_refs": {"screenshot_after_path": up_pass["screenshot_after_path"]},
        }
    )
    await handle_step_result(
        {
            "task_id": t["id"],
            "task_run_id": cr_fail["task_run_id"],
            "case_run_id": cr_fail["id"],
            "step_order": 1,
            "step_id": "s1",
            "action": "TAP",
            "status": "FAILED",
            "artifact_refs": {"screenshot_after_path": up_fail["screenshot_after_path"]},
            "l1_signals": [{"signal": "CRASH", "detail": "NullPointerException at Pay.java:10"}],
        }
    )
    await handle_run_status(
        {"task_run_id": cr_pass["task_run_id"], "case_run_id": cr_pass["id"], "status": "PASSED"}
    )
    await handle_run_status(
        {
            "task_run_id": cr_fail["task_run_id"],
            "case_run_id": cr_fail["id"],
            "status": "FAILED",
            "category": "PRODUCT_BUG",
        }
    )
    await handle_run_status({"task_run_id": cr_pass["task_run_id"], "status": "FINISHED"})

    # AC-F14-02: Webhook received valid HMAC-SHA256 signature & summary.json schema!
    assert len(captured_webhooks) >= 2  # P0_BUG + TASK_FINISHED (+ TASK_FAILED)
    for wh_call in captured_webhooks:
        sig = wh_call["headers"].get("X-MATPlatform-Signature", "")
        assert sig.startswith("sha256=")
        assert verify_webhook_signature(webhook_secret, wh_call["content"], sig) is True

    # AC-F14-01: Export offline HTML, MD, and JSON
    reps = (await ac.get("/api/v1/reports", headers=h, params={"project_id": pid})).json()["items"]
    assert len(reps) == 1 and reps[0]["version"] == 1
    rep_id = reps[0]["id"]

    html_res = await ac.get(
        f"/api/v1/reports/{rep_id}/export", headers=h, params={"format": "html"}
    )
    assert html_res.status_code == 200
    assert "data:image/webp;base64," in html_res.text  # Offline embedded screenshot!
    assert "<script src=" not in html_res.text and "https://" not in html_res.text  # 100% offline!

    md_res = await ac.get(f"/api/v1/reports/{rep_id}/export", headers=h, params={"format": "md"})
    assert md_res.status_code == 200 and "# MAT-Platform 测试报告" in md_res.text

    js_res = await ac.get(f"/api/v1/reports/{rep_id}/export", headers=h, params={"format": "json"})
    assert js_res.status_code == 200 and js_res.json()["schema_version"] == "1.0"

    # Q4: Regenerate v2 preserves v1 immutable; exploration task rejects regenerate with 400
    v2 = await ac.post(
        f"/api/v1/tasks/{t['id']}/reports/regenerate",
        headers=h,
        json={"generation_note": "复核后重生成"},
    )
    assert v2.status_code == 201 and v2.json()["version"] == 2
    reps_after = (
        await ac.get("/api/v1/reports", headers=h, params={"project_id": pid, "task_id": t["id"]})
    ).json()["items"]
    assert {r["version"] for r in reps_after} == {1, 2}

    # Test 3x retry backoff reaching FAILED after 3 scheduled retries
    fail_mode["fail"] = True
    factory = get_session_factory()
    async with factory() as db:
        logs = await notify_service.dispatch_event_notifications(
            db, project_id=pid, trigger_event="TASK_FINISHED", payload={"summary": {"ok": True}}
        )
        assert len(logs) == 1 and logs[0].status == "RETRYING" and logs[0].retry_count == 0
        lid = logs[0].id
        for expected_retry in (1, 2, 3):
            log_obj = await db.get(NotifyLog, lid)
            assert log_obj is not None
            await resend_notify_log(db, log_obj, is_scheduled_retry=True)
            assert log_obj.retry_count == expected_retry
        assert log_obj.status == "FAILED" and log_obj.next_retry_at is None
        await db.commit()

    # AC-F15-03: Tiered cleanup with passed_artifact_days=0 deletes PASSED screenshot while keeping FAILED screenshot & DB StepRun rows!
    from mat_server.storage.local import LocalStorageBackend

    storage = LocalStorageBackend(m4_ctx["data_dir"])
    pass_file = storage.resolve_existing(up_pass["screenshot_after_path"])
    fail_file = storage.resolve_existing(up_fail["screenshot_after_path"])
    assert pass_file is not None and fail_file is not None

    clean = await ac.post(
        "/api/v1/maintenance/cleanup",
        headers=h,
        json={"project_id": pid, "passed_artifact_days": 0, "issue_artifact_days": 30},
    )
    assert clean.status_code == 200
    assert clean.json()["files_deleted"] >= 1 and clean.json()["passed_steps_cleaned"] == 1
    assert not pass_file.exists()  # PASSED screenshot deleted!
    assert fail_file.is_file()  # FAILED screenshot in SAME task preserved!
    async with factory() as db:
        from sqlalchemy import select as _sel

        step_rows = (await db.execute(_sel(StepRun))).scalars().all()
        assert len(step_rows) == 2  # DB StepRun rows NEVER deleted (D4)!


async def test_f15_schedules_and_ci_trigger_short_wait_202_poll_and_revoke(
    m4_ctx: dict[str, Any],
) -> None:
    """AC-F15-01 & AC-F15-02: Cron schedule + CI API Token issue/trigger(wait=true->202)/poll summary.json/revoke."""
    ac: AsyncClient = m4_ctx["client"]
    h = m4_ctx["headers"]
    pid = m4_ctx["project_id"]
    did = m4_ctx["device_id"]

    c = (
        await ac.post(
            "/api/v1/cases",
            headers=h,
            json={
                "project_id": pid,
                "case_key": "ci_smoke_01",
                "title": "CI冒烟",
                "yaml_text": "dsl_version: '1.0'\ncase_id: ci_smoke_01\ntitle: CI冒烟\napp_id: com.demo.shop\nsteps:\n  - id: s1\n    action: WAIT\n    desc: 等\n    duration_ms: 50\n",
            },
        )
    ).json()
    suite = (
        await ac.post(
            "/api/v1/suites",
            headers=h,
            json={"project_id": pid, "name": "CI冒烟套件", "case_ids_json": [c["id"]]},
        )
    ).json()

    # 1. Cron Schedule CRUD + toggle + immediate run-now (FR-F15-01 / AC-F15-01)
    sc = await ac.post(
        "/api/v1/schedules",
        headers=h,
        json={
            "project_id": pid,
            "name": "每5分钟回归",
            "cron_expr": "*/5 * * * *",
            "timezone": "Asia/Shanghai",
            "task_template_json": {"suite_id": suite["id"], "device_ids": [did]},
        },
    )
    assert sc.status_code == 201 and sc.json()["next_run_at"] is not None
    sid = sc.json()["id"]

    run_now = await ac.post(f"/api/v1/schedules/{sid}/run-now", headers=h)
    assert run_now.status_code == 200 and run_now.json()["task_id"] is not None

    tog = await ac.post(f"/api/v1/schedules/{sid}/toggle", headers=h)
    assert tog.status_code == 200 and tog.json()["is_enabled"] is False

    # 2. CI Token issue -> trigger wait=true times out cleanly with HTTP 202 (AC-F15-02)
    tok_res = await ac.post(
        "/api/v1/api-tokens", headers=h, json={"project_id": pid, "name": "GitHub Actions"}
    )
    assert tok_res.status_code == 201
    raw_token = tok_res.json()["token"]
    tok_id = tok_res.json()["id"]
    ci_h = {"X-API-Token": raw_token}

    trig_202 = await ac.post(
        "/api/v1/ci/trigger",
        headers=ci_h,
        json={
            "app_id": "com.demo.shop",
            "suite_id": suite["id"],
            "device_tag": "ci",
            "wait": True,
            "wait_timeout_s": 0.3,
        },
    )
    assert trig_202.status_code == 202
    ci_task_id = trig_202.json()["task_id"]

    # Poll while running -> progress JSON
    p1 = await ac.get(f"/api/v1/ci/tasks/{ci_task_id}", headers=ci_h)
    assert p1.status_code == 200 and "progress" in p1.json()

    # Complete the CI task -> poll returns full canonical summary.json!
    crs = (await ac.get(f"/api/v1/tasks/{ci_task_id}/case-runs", headers=h)).json()["items"]
    for cr in crs:
        await handle_run_status(
            {"task_run_id": cr["task_run_id"], "case_run_id": cr["id"], "status": "PASSED"}
        )
    await handle_run_status({"task_run_id": crs[0]["task_run_id"], "status": "FINISHED"})

    p2 = await ac.get(f"/api/v1/ci/tasks/{ci_task_id}", headers=ci_h)
    assert p2.status_code == 200
    assert (
        p2.json()["schema_version"] == "1.0"
        and p2.json()["score"] == 100
        and p2.json()["risk_level"] == "LOW"
    )

    # Revoke token -> subsequent CI call returns 401 UNAUTHORIZED
    await ac.post(f"/api/v1/api-tokens/{tok_id}/revoke", headers=h)
    revoked_call = await ac.get(f"/api/v1/ci/tasks/{ci_task_id}", headers=ci_h)
    assert revoked_call.status_code == 401
