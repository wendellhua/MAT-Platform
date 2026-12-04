"""Full M2 Server integration tests covering F10 (Model Failover, Coord Calibration, Cost Stats) & F11 (Tier 5 Gates, AI_ASSERT, Heal Review->Zero-LLM Replay, Diagnostician Clustering)."""

from __future__ import annotations

import base64
import io
from pathlib import Path
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from PIL import Image

from mat_server.agents.gateway import FakeLLM, LLMCallResult, set_global_fake_llm
from mat_server.core.config import get_settings
from mat_server.db.bootstrap import bootstrap_database
from mat_server.db.session import dispose_engine, get_session_factory, init_engine
from mat_server.main import create_app
from mat_server.models.orm import Device, Worker
from mat_server.services.task_orchestrator import handle_run_status, handle_step_result
from mat_shared.dsl.models import MobileDSLCase
from mat_shared.dsl.vars import VariableContext
from mat_shared.ids import new_id, utc_now
from mat_worker.drivers.fake import FakeDriver
from mat_worker.executor.engine import CaseExecutor
from mat_worker.vision.executor import VisionExecutor


def _tiny_jpeg_b64() -> str:
    img = Image.new("RGB", (360, 640), (240, 240, 240))
    buf = io.BytesIO()
    img.save(buf, format="JPEG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


@pytest.fixture
async def m2_ctx(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "test_m2.db"
    monkeypatch.setenv("AA_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("AA_DB_URL", f"sqlite+aiosqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("AA_SECRET_KEY", "m2-integration-secret-key-32-bytes")
    monkeypatch.setenv("AA_ADMIN_USERNAME", "admin")
    monkeypatch.setenv("AA_ADMIN_PASSWORD", "demo123")
    monkeypatch.setenv("AA_WORKER_TOKEN", "m2-worker-token")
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
                name="win-m2",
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
                serial="dev-m2-01",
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
        login = await ac.post(
            "/api/v1/auth/login", json={"username": "admin", "password": "demo123"}
        )
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
        proj_id = (await ac.get("/api/v1/projects", headers=headers)).json()["items"][0]["id"]
        yield {
            "client": ac,
            "headers": headers,
            "worker_headers": {"X-Worker-Token": "m2-worker-token"},
            "project_id": proj_id,
            "device_id": did,
            "tmp_path": tmp_path,
        }

    set_global_fake_llm(None)
    await dispose_engine()
    get_settings.cache_clear()


async def test_f10_model_coord_calibration_failover_and_cost_stats(m2_ctx: dict[str, Any]) -> None:
    """AC-F10-01 & AC-F10-02: Model CRUD, coord verify->unlock, primary unreachable -> backup failover & cost stats."""
    ac: AsyncClient = m2_ctx["client"]
    h = m2_ctx["headers"]
    wh = m2_ctx["worker_headers"]
    pid = m2_ctx["project_id"]

    # Create unreachable primary model & healthy backup model
    m_primary = (
        await ac.post(
            "/api/v1/models",
            headers=h,
            json={
                "name": "Primary Broken",
                "base_url": "https://primary.unreachable.test/v1",
                "api_key": "sk-p",
                "model_name": "m-primary",
                "coord_mode": "normalized_1000",
                "input_price_per_1k": 0.002,
                "output_price_per_1k": 0.006,
            },
        )
    ).json()
    m_backup = (
        await ac.post(
            "/api/v1/models",
            headers=h,
            json={
                "name": "Backup Healthy",
                "base_url": "https://backup.ok.test/v1",
                "api_key": "sk-b",
                "model_name": "m-backup",
                "coord_mode": "normalized_1000",
                "input_price_per_1k": 0.001,
                "output_price_per_1k": 0.003,
            },
        )
    ).json()

    # AC-F10-01: Visual coord calibration converts normalized_1000 -> original 360x640 pixels & confirm_verified=True
    fake = FakeLLM()
    fake.enqueue({"found": True, "bbox": [100, 200, 500, 400], "reason": "命中顶部搜索框"})
    set_global_fake_llm(fake)

    vc = await ac.post(
        f"/api/v1/models/{m_backup['id']}/verify-coord",
        headers=h,
        json={"screenshot_b64": _tiny_jpeg_b64(), "prompt": "搜索框", "confirm_verified": False},
    )
    assert vc.status_code == 200 and vc.json()["ok"] is True
    assert vc.json()["orig_bbox"] == [36, 128, 180, 256]

    vc_ok = await ac.post(
        f"/api/v1/models/{m_backup['id']}/verify-coord",
        headers=h,
        json={"confirm_verified": True, "prompt": "搜索框"},
    )
    assert vc_ok.status_code == 200 and vc_ok.json()["is_coord_verified"] is True

    # Configure SMART_VERIFIER with primary + backup
    r_cfg = await ac.put(
        "/api/v1/agents/SMART_VERIFIER",
        headers=h,
        json={
            "primary_model_id": m_primary["id"],
            "backup_model_id": m_backup["id"],
            "temperature": 0.0,
            "max_tokens": 512,
        },
    )
    assert r_cfg.status_code == 200

    # AC-F10-02: Primary fails (503) -> automatically fails over to backup & logs is_failover=True!
    def _failover_handler(base_url: str, model: str, _msgs: list[dict[str, Any]]) -> LLMCallResult:
        if "unreachable" in base_url:
            return LLMCallResult(
                ok=False,
                content="",
                model=model,
                input_tokens=0,
                output_tokens=0,
                latency_ms=20,
                error="HTTP 503",
            )
        return LLMCallResult(
            ok=True,
            content='{"passed": true, "confidence": 0.93, "reason": "备用模型确认通过"}',
            model=model,
            input_tokens=500,
            output_tokens=100,
            latency_ms=45,
        )

    set_global_fake_llm(FakeLLM(handler=_failover_handler))

    a_res = await ac.post(
        "/internal/agent/assert",
        headers=wh,
        json={
            "project_id": pid,
            "step_id": "s_assert",
            "prompt": "页面显示登录成功",
            "clean_image_b64": _tiny_jpeg_b64(),
            "visible_texts": ["登录成功"],
        },
    )
    assert a_res.status_code == 200 and a_res.json()["passed"] is True

    calls = (await ac.get("/api/v1/model-calls", headers=h, params={"project_id": pid})).json()[
        "items"
    ]
    assert len(calls) == 2
    assert any(c["status"] == "FAILED" and c["is_failover"] is False for c in calls)
    assert any(
        c["status"] == "SUCCESS" and c["is_failover"] is True and c["cost_amount"] > 0
        for c in calls
    )

    stats = (
        await ac.get(
            "/api/v1/model-calls/stats", headers=h, params={"project_id": pid, "group_by": "agent"}
        )
    ).json()
    assert stats["total_calls"] == 2 and stats["total_failovers"] == 1 and stats["total_cost"] > 0


async def test_f11_tier5_gates_confidence_highrisk_page_mismatch_ai_assert_review_and_clustering(
    m2_ctx: dict[str, Any],
) -> None:
    """AC-F11-01..06: confidence 0.79 vs 0.80, high-risk block, PAGE_MISMATCH 0 LLM, AI_ASSERT, Heal ACCEPT -> v2 -> 0 LLM replay, Diagnostician cluster."""
    ac: AsyncClient = m2_ctx["client"]
    h = m2_ctx["headers"]
    wh = m2_ctx["worker_headers"]
    pid = m2_ctx["project_id"]
    did = m2_ctx["device_id"]
    tmp_path: Path = m2_ctx["tmp_path"]

    # Register & coordinate-verify a model and route all 4 agents to it
    m = (
        await ac.post(
            "/api/v1/models",
            headers=h,
            json={
                "name": "M2 Vision",
                "base_url": "https://vision.test/v1",
                "api_key": "sk-v",
                "model_name": "hy4-flash",
                "coord_mode": "normalized_1000",
                "input_price_per_1k": 0.001,
                "output_price_per_1k": 0.002,
            },
        )
    ).json()
    await ac.patch(f"/api/v1/models/{m['id']}", headers=h, json={"is_coord_verified": True})
    for ag in ("CODE_HEALING", "SMART_VERIFIER", "DIAGNOSTICIAN"):
        await ac.put(f"/api/v1/agents/{ag}", headers=h, json={"primary_model_id": m["id"]})

    shot_b64 = _tiny_jpeg_b64()
    controls = [
        {
            "mark_id": 1,
            "cls": "Button",
            "text": "搜索商品",
            "desc": "",
            "id": "com.demo.shop:id/btn_search_new",
            "id_tail": "btn_search_new",
            "bounds": [40, 120, 320, 180],
            "center": [180, 150],
            "source": "native",
            "clickable": True,
        },
        {
            "mark_id": 2,
            "cls": "Button",
            "text": "确认支付",
            "desc": "",
            "id": "com.demo.shop:id/btn_pay",
            "id_tail": "btn_pay",
            "bounds": [40, 500, 320, 560],
            "center": [180, 530],
            "source": "native",
            "clickable": True,
        },
    ]

    # AC-F11-05 (a): page_hint.activity mismatch -> rejected WITHOUT any LLM call!
    fake = FakeLLM()
    set_global_fake_llm(fake)
    r_mm = await ac.post(
        "/internal/agent/heal",
        headers=wh,
        json={
            "project_id": pid,
            "step_id": "s1",
            "desc": "点击搜索",
            "page_hint": {"activity": ".WrongActivity"},
            "current_activity": ".HomeActivity",
            "current_simhash": "0000000000000000",
            "clean_image_b64": shot_b64,
            "som_image_b64": shot_b64,
            "controls_list": controls,
        },
    )
    assert r_mm.status_code == 200 and r_mm.json()["allowed"] is False
    assert "PAGE_MISMATCH" in r_mm.json()["reject_reason"]
    assert len(fake.calls) == 0  # Strictly 0 LLM calls!

    # AC-F11-05 (b): Candidate control text = "确认支付" -> HIGH_RISK_BLOCKED!
    fake.enqueue({"found": True, "mark_id": 2, "confidence": 0.95, "reason": "命中支付"})
    r_hr = await ac.post(
        "/internal/agent/heal",
        headers=wh,
        json={
            "project_id": pid,
            "step_id": "s1",
            "desc": "点击底部按钮",
            "current_activity": ".HomeActivity",
            "current_simhash": "0000000000000000",
            "clean_image_b64": shot_b64,
            "som_image_b64": shot_b64,
            "controls_list": controls,
        },
    )
    assert r_hr.json()["allowed"] is False and "HIGH_RISK_BLOCKED" in r_hr.json()["reject_reason"]

    # AC-F11-06: confidence 0.79 rejected, 0.80 allowed with native suggested_locators!
    fake.enqueue({"found": True, "mark_id": 1, "confidence": 0.79, "reason": "略不确定"})
    r_low = await ac.post(
        "/internal/agent/heal",
        headers=wh,
        json={
            "project_id": pid,
            "step_id": "s1",
            "desc": "点击搜索",
            "current_activity": ".HomeActivity",
            "current_simhash": "1234567890abcdef",
            "clean_image_b64": shot_b64,
            "som_image_b64": shot_b64,
            "controls_list": controls,
        },
    )
    assert r_low.json()["allowed"] is False

    fake.enqueue({"found": True, "mark_id": 1, "confidence": 0.80, "reason": "按钮改版"})
    r_ok = await ac.post(
        "/internal/agent/heal",
        headers=wh,
        json={
            "project_id": pid,
            "step_id": "s1",
            "desc": "点击搜索",
            "current_activity": ".HomeActivity",
            "current_simhash": "1234567890abcdef",
            "clean_image_b64": shot_b64,
            "som_image_b64": shot_b64,
            "controls_list": controls,
        },
    )
    heal_data = r_ok.json()
    assert heal_data["allowed"] is True and heal_data["click_point"] == [180, 150]
    assert heal_data["suggested_locators"][0] == {
        "by": "id",
        "value": "com.demo.shop:id/btn_search_new",
    }

    # AC-F11-02: AI_ASSERT low confidence (0.65 < 0.70) => FAILED, high confidence => PASSED, NEVER cached!
    fake.enqueue({"passed": True, "confidence": 0.65, "reason": "模糊"})
    fake.enqueue({"passed": True, "confidence": 0.90, "reason": "清晰可见"})
    a1 = (
        await ac.post(
            "/internal/agent/assert",
            headers=wh,
            json={
                "project_id": pid,
                "step_id": "a1",
                "prompt": "显示搜索框",
                "clean_image_b64": shot_b64,
                "visible_texts": ["搜索"],
            },
        )
    ).json()
    a2 = (
        await ac.post(
            "/internal/agent/assert",
            headers=wh,
            json={
                "project_id": pid,
                "step_id": "a1",
                "prompt": "显示搜索框",
                "clean_image_b64": shot_b64,
                "visible_texts": ["搜索"],
            },
        )
    ).json()
    assert a1["passed"] is False and a2["passed"] is True  # Not cached!

    # AC-F11-01: HEALED_PASS human review ACCEPT -> creates CaseVersion v2 with new id & page_hint -> replay PASSED with 0 LLM!
    c_obj = (
        await ac.post(
            "/api/v1/cases",
            headers=h,
            json={
                "project_id": pid,
                "case_key": "alt_id_search",
                "title": "搜索改版自愈用例",
                "yaml_text": (
                    "dsl_version: '1.0'\ncase_id: alt_id_search\ntitle: 搜索改版自愈用例\n"
                    "app_id: com.demo.shop\nsteps:\n  - id: s1\n    action: TAP\n"
                    "    desc: 点击搜索\n    locators:\n      - by: id\n        value: com.demo.shop:id/btn_search_old\n"
                ),
            },
        )
    ).json()
    t_obj = (
        await ac.post(
            "/api/v1/tasks",
            headers=h,
            json={
                "project_id": pid,
                "name": "自愈回归",
                "source_type": "INSTALLED",
                "installed_app_id": "com.demo.shop",
                "install_strategy": "LAUNCH_ONLY",
                "case_ids_json": [c_obj["id"]],
                "device_ids": [did],
            },
        )
    ).json()
    cr = (await ac.get(f"/api/v1/tasks/{t_obj['id']}/case-runs", headers=h)).json()["items"][0]

    await handle_step_result(
        {
            "task_id": t_obj["id"],
            "task_run_id": cr["task_run_id"],
            "case_run_id": cr["id"],
            "step_order": 1,
            "step_id": "s1",
            "action": "TAP",
            "desc_text": "点击搜索",
            "status": "HEALED",
            "locator_tier": "TIER5",
            "heal_suggestion": heal_data,
        }
    )
    await handle_run_status(
        {"task_run_id": cr["task_run_id"], "case_run_id": cr["id"], "status": "HEALED_PASS"}
    )

    rev = await ac.post(
        f"/api/v1/case-runs/{cr['id']}/review",
        headers=h,
        json={"decision": "ACCEPT", "note": "确认改版回写"},
    )
    assert rev.status_code == 200
    assert rev.json()["status"] == "PASSED" and rev.json()["new_case_version"] == 2

    # Replay v2 DSL on FakeDriver with DisabledHealer -> PASSED with 0 LLM calls!
    c_v2 = (await ac.get(f"/api/v1/cases/{c_obj['id']}", headers=h)).json()
    assert c_v2["current_version"] == 2
    s1_v2 = c_v2["dsl_json"]["steps"][0]
    assert s1_v2["locators"][0]["value"] == "com.demo.shop:id/btn_search_new"
    assert s1_v2["page_hint"]["activity"] == ".HomeActivity"

    fix_file = tmp_path / "replay_v2.json"
    fix_file.write_text(
        __import__("json").dumps(
            {
                "device_info": {
                    "serial": "f",
                    "model": "F",
                    "screen_width": 360,
                    "screen_height": 640,
                },
                "initial_state": "home",
                "installed_apps": ["com.demo.shop"],
                "states": {
                    "home": {
                        "package": "com.demo.shop",
                        "activity": ".HomeActivity",
                        "screenshot_b64": shot_b64,
                        "hierarchy": {
                            "class_name": "FrameLayout",
                            "bounds": {"x1": 0, "y1": 0, "x2": 360, "y2": 640},
                            "children": [
                                {
                                    "id": "com.demo.shop:id/btn_search_new",
                                    "text": "搜索商品",
                                    "clickable": True,
                                    "bounds": {"x1": 40, "y1": 120, "x2": 320, "y2": 180},
                                }
                            ],
                        },
                    }
                },
                "transitions": [],
            }
        ),
        encoding="utf-8",
    )
    replay_res = CaseExecutor(
        FakeDriver(fix_file),
        VisionExecutor(max_concurrency=2),
        after_action_wait_s=0.0,
        poll_interval_s=0.02,
    ).execute_case(MobileDSLCase.model_validate(c_v2["dsl_json"]), VariableContext())
    assert replay_res.status == "PASSED" and replay_res.steps[0].locator_tier == "TIER1"

    # AC-F11-04: Task-level Diagnostician clusters 2 cases hitting same crash into 1 cluster!
    c2 = (
        await ac.post(
            "/api/v1/cases",
            headers=h,
            json={
                "project_id": pid,
                "case_key": "pay_crash_02",
                "title": "支付崩溃用例2",
                "yaml_text": "dsl_version: '1.0'\ncase_id: pay_crash_02\ntitle: 支付崩溃用例2\napp_id: com.demo.shop\nsteps:\n  - id: s1\n    action: WAIT\n    desc: 支付\n    duration_ms: 50\n",
            },
        )
    ).json()
    t_crash = (
        await ac.post(
            "/api/v1/tasks",
            headers=h,
            json={
                "project_id": pid,
                "name": "崩溃聚类回归",
                "source_type": "INSTALLED",
                "installed_app_id": "com.demo.shop",
                "install_strategy": "LAUNCH_ONLY",
                "case_ids_json": [c_obj["id"], c2["id"]],
                "device_ids": [did],
            },
        )
    ).json()
    crs = (await ac.get(f"/api/v1/tasks/{t_crash['id']}/case-runs", headers=h)).json()["items"]
    for cr_i in crs:
        await handle_step_result(
            {
                "task_id": t_crash["id"],
                "task_run_id": cr_i["task_run_id"],
                "case_run_id": cr_i["id"],
                "step_order": 1,
                "step_id": "s1",
                "action": "TAP",
                "desc_text": "提交支付",
                "status": "FAILED",
                "page_fingerprint": ".PayActivity|same",
                "l1_signals": [
                    {"signal": "CRASH", "detail": "at com.demo.shop.Pay.submit(Pay.java:88)"}
                ],
            }
        )
        await handle_run_status(
            {
                "task_run_id": cr_i["task_run_id"],
                "case_run_id": cr_i["id"],
                "status": "FAILED",
                "category": "PRODUCT_BUG",
            }
        )

    fake.enqueue(
        {
            "clusters": [
                {
                    "category": "PRODUCT_BUG",
                    "title": "Pay.submit 空指针崩溃导致 2 条用例失败",
                    "case_ids": [c_obj["id"], c2["id"]],
                    "conclusion": "两条用例命中同一 P0 崩溃指纹",
                }
            ],
            "summary": "存在阻断性 P0 支付崩溃，禁止发版",
        }
    )
    await handle_run_status({"task_run_id": crs[0]["task_run_id"], "status": "FINISHED"})
    t_final = (await ac.get(f"/api/v1/tasks/{t_crash['id']}", headers=h)).json()
    assert len(t_final["summary_json"]["clusters"]) == 1
    assert len(t_final["summary_json"]["clusters"][0]["case_ids"]) == 2
