"""Integration tests for full-lifecycle structured execution logs & Task/CaseRun/Bug/Exploration correlation."""

from __future__ import annotations

import base64
import io
from pathlib import Path
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from PIL import Image

from mat_server.agents.gateway import FakeLLM, set_global_fake_llm
from mat_server.core.config import get_settings
from mat_server.db.bootstrap import bootstrap_database
from mat_server.db.session import dispose_engine, get_session_factory, init_engine
from mat_server.main import create_app
from mat_server.models.orm import Device, Worker
from mat_server.services.task_orchestrator import handle_run_status, handle_step_result
from mat_shared.ids import new_id, utc_now


def _tiny_b64() -> str:
    img = Image.new("RGB", (360, 640), (240, 240, 240))
    buf = io.BytesIO()
    img.save(buf, format="JPEG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


@pytest.fixture
async def log_ctx(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "test_logs.db"
    monkeypatch.setenv("AA_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("AA_DB_URL", f"sqlite+aiosqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("AA_SECRET_KEY", "logs-integration-secret-key-32-b")
    monkeypatch.setenv("AA_ADMIN_USERNAME", "admin")
    monkeypatch.setenv("AA_ADMIN_PASSWORD", "demo123")
    monkeypatch.setenv("AA_WORKER_TOKEN", "logs-worker-token")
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
                name="win-logs",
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
                serial="dev-log-01",
                platform="ANDROID",
                driver_type="ANDROID_U2",
                model="V1945A",
                status="IDLE",
                capabilities_json=["HIERARCHY"],
                created_at=now,
                updated_at=now,
            )
        )
        await session.commit()

    app = create_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        tok = (
            await ac.post("/api/v1/auth/login", json={"username": "admin", "password": "demo123"})
        ).json()["access_token"]
        headers = {"Authorization": f"Bearer {tok}"}
        pid = (await ac.get("/api/v1/projects", headers=headers)).json()["items"][0]["id"]
        yield {
            "client": ac,
            "headers": headers,
            "worker_headers": {"X-Worker-Token": "logs-worker-token"},
            "project_id": pid,
            "device_id": did,
        }

    set_global_fake_llm(None)
    await dispose_engine()
    get_settings.cache_clear()


async def test_full_lifecycle_logs_correlation_and_masking(log_ctx: dict[str, Any]) -> None:
    ac: AsyncClient = log_ctx["client"]
    h = log_ctx["headers"]
    wh = log_ctx["worker_headers"]
    pid = log_ctx["project_id"]
    did = log_ctx["device_id"]

    # 1. Create case & task -> TASK_CREATED logged
    c = (
        await ac.post(
            "/api/v1/cases",
            headers=h,
            json={
                "project_id": pid,
                "case_key": "log_case_01",
                "title": "日志追踪用例",
                "yaml_text": "dsl_version: '1.0'\ncase_id: log_case_01\ntitle: 日志追踪用例\napp_id: com.demo.shop\nsteps:\n  - id: s1\n    action: TAP\n    desc: 点击提交\n    locators: [{by: id, value: btn_submit}]\n",
            },
        )
    ).json()
    t = (
        await ac.post(
            "/api/v1/tasks",
            headers=h,
            json={
                "project_id": pid,
                "name": "日志追踪任务",
                "source_type": "INSTALLED",
                "installed_app_id": "com.demo.shop",
                "install_strategy": "LAUNCH_ONLY",
                "case_ids_json": [c["id"]],
                "device_ids": [did],
            },
        )
    ).json()
    cr = (await ac.get(f"/api/v1/tasks/{t['id']}/case-runs", headers=h)).json()["items"][0]

    # 2. Worker batch logs with secret masking verification (sk-xxx & password field)
    wl = await ac.post(
        "/internal/logs",
        headers=wh,
        json={
            "items": [
                {
                    "module": "CASE_EXEC",
                    "event_code": "CASE_START",
                    "message": "开始执行用例，忽略密钥 sk-secret123456789",
                    "detail": {"password": "plain_password_123", "step_count": 1},
                    "project_id": pid,
                    "task_id": t["id"],
                    "task_run_id": cr["task_run_id"],
                    "case_run_id": cr["id"],
                    "device_serial": "dev-log-01",
                }
            ]
        },
    )
    assert wl.status_code == 200 and wl.json()["ingested"] == 1

    # 3. Trigger Agent gate reject (PAGE_MISMATCH) + step failure with P0 Crash -> Bug created
    set_global_fake_llm(FakeLLM())
    await ac.post(
        "/internal/agent/heal",
        headers=wh,
        json={
            "project_id": pid,
            "task_id": t["id"],
            "case_run_id": cr["id"],
            "step_id": "s1",
            "desc": "点击提交",
            "page_hint": {"activity": ".ExpectedActivity"},
            "current_activity": ".WrongActivity",
            "current_simhash": "0000",
            "clean_image_b64": _tiny_b64(),
            "som_image_b64": _tiny_b64(),
            "controls_list": [],
        },
    )
    await handle_step_result(
        {
            "task_id": t["id"],
            "task_run_id": cr["task_run_id"],
            "case_run_id": cr["id"],
            "step_order": 1,
            "step_id": "s1",
            "action": "TAP",
            "desc_text": "点击提交",
            "status": "FAILED",
            "l1_signals": [{"signal": "CRASH", "detail": "IllegalStateException at Submit.kt:20"}],
        }
    )
    await handle_run_status(
        {
            "task_run_id": cr["task_run_id"],
            "case_run_id": cr["id"],
            "status": "FAILED",
            "category": "PRODUCT_BUG",
            "conclusion": "点击提交触发崩溃",
        }
    )

    # 4. Assert Task detail carries correlated logs + secret masked
    t_detail = (await ac.get(f"/api/v1/tasks/{t['id']}", headers=h)).json()
    task_codes = {item["event_code"] for item in t_detail["logs"]}
    assert {
        "TASK_CREATED",
        "CASE_START",
        "HEAL_GATE_REJECT",
        "STEP_FAILED",
        "BUG_RECORDED",
        "CASE_FAILED",
    }.issubset(task_codes)
    assert t_detail["error_log_count"] >= 3
    case_start_log = next(i for i in t_detail["logs"] if i["event_code"] == "CASE_START")
    assert "sk-secret123456789" not in case_start_log["message"]
    assert case_start_log["detail_json"]["password"] == "******"

    # 5. Assert CaseRun detail carries correlated CASE_EXEC + AGENT + BUG logs
    cr_detail = (await ac.get(f"/api/v1/case-runs/{cr['id']}", headers=h)).json()
    cr_codes = {item["event_code"] for item in cr_detail["logs"]}
    assert {
        "CASE_START",
        "HEAL_GATE_REJECT",
        "STEP_FAILED",
        "BUG_RECORDED",
        "CASE_FAILED",
    }.issubset(cr_codes)

    # 6. Assert Bug detail carries BOTH BUG_RECORDED and contextual STEP_FAILED / HEAL_GATE_REJECT logs!
    bugs = (await ac.get("/api/v1/bugs", headers=h, params={"project_id": pid})).json()["items"]
    assert len(bugs) == 1
    b_detail = (await ac.get(f"/api/v1/bugs/{bugs[0]['id']}", headers=h)).json()
    bug_codes = {item["event_code"] for item in b_detail["logs"]}
    assert {"BUG_RECORDED", "STEP_FAILED", "HEAL_GATE_REJECT"}.issubset(bug_codes)

    # 7. Assert Exploration & Debug logs
    exp = (
        await ac.post(
            "/api/v1/explorations",
            headers=h,
            json={
                "project_id": pid,
                "device_id": did,
                "name": "日志探索",
                "app_id_str": "com.demo.shop",
            },
        )
    ).json()
    await ac.post(
        "/internal/explore/report",
        headers=wh,
        json={
            "exploration_id": exp["id"],
            "event": "TAKEOVER",
            "payload": {"reason": "需要验证码"},
        },
    )
    exp_detail = (await ac.get(f"/api/v1/explorations/{exp['id']}", headers=h)).json()
    assert {"EXPLORE_CREATED", "EXPLORE_TAKEOVER"}.issubset(
        {i["event_code"] for i in exp_detail["logs"]}
    )

    # Generic /api/v1/logs filtering
    agent_logs = (
        await ac.get("/api/v1/logs", headers=h, params={"project_id": pid, "module": "AGENT"})
    ).json()["items"]
    assert any(i["event_code"] == "HEAL_GATE_REJECT" for i in agent_logs)
