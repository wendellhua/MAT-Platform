"""Full M3 Server integration tests covering F12 (Exploration, Takeover, Graph Merge/Split Alias) & F13 (Draft Generation, Merge, 422 DRAFT_NO_ASSERT, Adopt & Zero-LLM Replay)."""

from __future__ import annotations

import base64
import io
import json
from pathlib import Path
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from PIL import Image, ImageDraw

from mat_server.agents.gateway import FakeLLM, set_global_fake_llm
from mat_server.core.config import get_settings
from mat_server.db.bootstrap import bootstrap_database
from mat_server.db.session import dispose_engine, get_session_factory, init_engine
from mat_server.main import create_app
from mat_server.models.orm import Device, Worker
from mat_shared.dsl.models import MobileDSLCase
from mat_shared.dsl.vars import VariableContext
from mat_shared.ids import new_id, utc_now
from mat_worker.drivers.fake import FakeDriver
from mat_worker.executor.engine import CaseExecutor
from mat_worker.vision.executor import VisionExecutor


def _sample_shot_b64() -> str:
    img = Image.new("RGB", (360, 640), (245, 245, 245))
    d = ImageDraw.Draw(img)
    for y in range(80, 560, 60):
        d.rectangle([20, y, 340, y + 32], fill=(30, 120, 180), outline=(0, 0, 0))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


@pytest.fixture
async def m3_ctx(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "test_m3.db"
    monkeypatch.setenv("AA_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("AA_DB_URL", f"sqlite+aiosqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("AA_SECRET_KEY", "m3-integration-secret-key-32-bytes")
    monkeypatch.setenv("AA_ADMIN_USERNAME", "admin")
    monkeypatch.setenv("AA_ADMIN_PASSWORD", "demo123")
    monkeypatch.setenv("AA_WORKER_TOKEN", "m3-worker-token")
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
                name="win-m3",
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
                serial="dev-m3-01",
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
            "worker_headers": {"X-Worker-Token": "m3-worker-token"},
            "project_id": proj_id,
            "device_id": did,
            "tmp_path": tmp_path,
        }

    set_global_fake_llm(None)
    await dispose_engine()
    get_settings.cache_clear()


async def test_f12_f13_exploration_graph_merge_split_takeover_drafts_and_zero_llm_replay(
    m3_ctx: dict[str, Any],
) -> None:
    """Covers F12 create/explore-step/takeover/overview/merge/split & F13 draft gen/merge/422 DRAFT_NO_ASSERT/adopt/0-LLM replay."""
    ac: AsyncClient = m3_ctx["client"]
    h = m3_ctx["headers"]
    wh = m3_ctx["worker_headers"]
    pid = m3_ctx["project_id"]
    did = m3_ctx["device_id"]
    tmp_path: Path = m3_ctx["tmp_path"]

    # Register model & route EXPLORER / CODE_HEALING
    m = (
        await ac.post(
            "/api/v1/models",
            headers=h,
            json={
                "name": "M3 Explorer Model",
                "base_url": "https://exp.test/v1",
                "api_key": "sk-m3",
                "model_name": "hy4-flash",
            },
        )
    ).json()
    for ag in ("EXPLORER", "CODE_HEALING"):
        await ac.put(f"/api/v1/agents/{ag}", headers=h, json={"primary_model_id": m["id"]})

    # 1. Create Exploration
    exp_res = await ac.post(
        "/api/v1/explorations",
        headers=h,
        json={
            "project_id": pid,
            "device_id": did,
            "name": "商城首页探索",
            "app_id_str": "com.demo.shop",
            "test_intent": "探索商品搜索与详情流",
            "max_steps": 40,
        },
    )
    assert exp_res.status_code == 201
    exp_id = exp_res.json()["id"]

    # 2. Test /internal/agent/explore-step high-risk override (AC-F12-02)
    fake = FakeLLM()
    fake.enqueue(
        {
            "page_name": "商城首页",
            "page_summary": "包含搜索入口与高危按钮",
            "control_plan": [
                {"mark_id": 1, "priority": 1, "skip": False, "reason": "搜索入口"},
                {"mark_id": 2, "priority": 2, "skip": False, "reason": "尝试点注销"},
            ],
        }
    )
    set_global_fake_llm(fake)
    plan_res = await ac.post(
        "/internal/agent/explore-step",
        headers=wh,
        json={
            "project_id": pid,
            "exploration_id": exp_id,
            "activity": ".HomeActivity",
            "clean_image_b64": _sample_shot_b64(),
            "som_image_b64": _sample_shot_b64(),
            "controls_list": [
                {
                    "mark_id": 1,
                    "cls": "Button",
                    "text": "搜索商品",
                    "desc": "",
                    "id": "com.demo.shop:id/btn_search",
                    "id_tail": "btn_search",
                    "center": [180, 150],
                    "source": "native",
                },
                {
                    "mark_id": 2,
                    "cls": "Button",
                    "text": "注销账号",
                    "desc": "",
                    "id": "com.demo.shop:id/btn_del",
                    "id_tail": "btn_del",
                    "center": [180, 500],
                    "source": "native",
                },
            ],
        },
    )
    assert plan_res.status_code == 200
    plan_items = {it["mark_id"]: it for it in plan_res.json()["control_plan"]}
    assert plan_items[1]["skip"] is False
    assert plan_items[2]["skip"] is True and "高危词拦截" in plan_items[2]["reason"]

    # 3. Worker reports 3 page nodes (Home, Detail, Detail-Dup) & 1 edge + TAKEOVER -> verify Overview inbox!
    n1 = (
        await ac.post(
            "/internal/explore/report",
            headers=wh,
            json={
                "exploration_id": exp_id,
                "event": "NODE",
                "payload": {
                    "activity": ".HomeActivity",
                    "structure_simhash": "0000111122223333",
                    "page_name": "商城首页",
                    "controls_total": 3,
                    "controls_tried": 1,
                },
            },
        )
    ).json()["node_id"]
    n2 = (
        await ac.post(
            "/internal/explore/report",
            headers=wh,
            json={
                "exploration_id": exp_id,
                "event": "NODE",
                "payload": {
                    "activity": ".DetailActivity",
                    "structure_simhash": "aaaa111122223333",
                    "page_name": "商品详情",
                    "controls_total": 2,
                    "controls_tried": 1,
                },
            },
        )
    ).json()["node_id"]
    n3 = (
        await ac.post(
            "/internal/explore/report",
            headers=wh,
            json={
                "exploration_id": exp_id,
                "event": "NODE",
                "payload": {
                    "activity": ".DetailActivity",
                    "structure_simhash": "aaaa111122229999",
                    "page_name": "商品详情(重复)",
                    "controls_total": 2,
                },
            },
        )
    ).json()["node_id"]
    await ac.post(
        "/internal/explore/report",
        headers=wh,
        json={
            "exploration_id": exp_id,
            "event": "EDGE",
            "payload": {
                "from_node_id": n1,
                "to_node_id": n2,
                "action_label": "点击 搜索商品",
                "dsl_step_json": {
                    "action": "TAP",
                    "desc": "点击「搜索商品」",
                    "locators": [{"by": "id", "value": "com.demo.shop:id/btn_search"}],
                    "page_hint": {
                        "activity": ".HomeActivity",
                        "structure_simhash": "0000111122223333",
                    },
                },
            },
        },
    )

    # Takeover banner surfaces in /api/v1/overview inbox!
    await ac.post(
        "/internal/explore/report",
        headers=wh,
        json={
            "exploration_id": exp_id,
            "event": "TAKEOVER",
            "payload": {"reason": "检测到滑动验证码"},
        },
    )
    ov = (await ac.get("/api/v1/overview", headers=h, params={"project_id": pid})).json()
    assert ov["inbox"]["takeover_explorations"] == 1
    assert any(it["kind"] == "TAKEOVER" for it in ov["inbox"]["items"])

    # Resume exploration
    ctrl_res = await ac.post(
        f"/api/v1/explorations/{exp_id}/control", headers=h, json={"command": "RESUME"}
    )
    assert ctrl_res.status_code == 200 and ctrl_res.json()["status"] == "RUNNING"

    # 4. Graph Merge & Split (FR-F12-08)
    mg = await ac.post(
        f"/api/v1/explorations/{exp_id}/graph/merge",
        headers=h,
        json={"target_node_id": n2, "source_node_id": n3},
    )
    assert mg.status_code == 200 and mg.json()["merged"] is True
    g_merged = (await ac.get(f"/api/v1/explorations/{exp_id}/graph", headers=h)).json()
    assert len(g_merged["nodes"]) == 2 and len(g_merged["merged_nodes"]) == 1

    sp = await ac.post(
        f"/api/v1/explorations/{exp_id}/graph/split", headers=h, json={"node_id": n3}
    )
    assert sp.status_code == 200 and sp.json()["split"] is True
    g_split = (await ac.get(f"/api/v1/explorations/{exp_id}/graph", headers=h)).json()
    assert len(g_split["nodes"]) == 3

    # 5. F13: Generate Draft from state graph node_ids [n1, n2]
    fake.enqueue(
        {"title": "首页跳转商品详情", "step_descs": ["点击首页搜索入口"], "assert_suggestions": []}
    )
    d_res = await ac.post(
        f"/api/v1/explorations/{exp_id}/drafts",
        headers=h,
        json={"node_ids": [n1, n2]},
    )
    assert d_res.status_code == 201
    draft = d_res.json()
    assert draft["assert_count"] == 1
    # AC-F13-02: Interactive step has real native locator & platform page_hint
    tap_step = next(s for s in draft["dsl_json"]["steps"] if s["action"] == "TAP")
    assert tap_step["locators"][0] == {"by": "id", "value": "com.demo.shop:id/btn_search"}
    assert tap_step["page_hint"]["activity"] == ".HomeActivity"

    # FR-F13-02: Strip assertions -> adopt MUST reject with 422 DRAFT_NO_ASSERT!
    no_assert_dsl = {
        **draft["dsl_json"],
        "steps": [s for s in draft["dsl_json"]["steps"] if not s["action"].startswith("ASSERT")],
    }
    await ac.patch(f"/api/v1/drafts/{draft['id']}", headers=h, json={"dsl_json": no_assert_dsl})
    bad_adopt = await ac.post(
        f"/api/v1/drafts/{draft['id']}/adopt",
        headers=h,
        json={"case_key": "should_fail_01"},
    )
    assert bad_adopt.status_code == 422 and bad_adopt.json()["code"] == "DRAFT_NO_ASSERT"

    # Restore original DSL (with ASSERT_PAGE) -> adopt succeeds!
    await ac.patch(f"/api/v1/drafts/{draft['id']}", headers=h, json={"dsl_json": draft["dsl_json"]})
    adopted = await ac.post(
        f"/api/v1/drafts/{draft['id']}/adopt",
        headers=h,
        json={"case_key": "adopted_shop_flow_01", "priority": "P0"},
    )
    assert adopted.status_code == 201
    adopted_case = adopted.json()["case"]
    assert adopted_case["status"] == "ACTIVE"

    # AC-F13-01: Replay adopted case deterministically on FakeDriver -> PASSED with 0 LLM calls!
    shot = _sample_shot_b64()
    fix_file = tmp_path / "adopt_replay.json"
    fix_file.write_text(
        json.dumps(
            {
                "device_info": {
                    "serial": "f3",
                    "model": "F3",
                    "screen_width": 360,
                    "screen_height": 640,
                },
                "initial_state": "home",
                "installed_apps": ["com.demo.shop"],
                "states": {
                    "home": {
                        "package": "com.demo.shop",
                        "activity": ".HomeActivity",
                        "screenshot_b64": shot,
                        "hierarchy": {
                            "class_name": "FrameLayout",
                            "bounds": {"x1": 0, "y1": 0, "x2": 360, "y2": 640},
                            "children": [
                                {
                                    "id": "com.demo.shop:id/btn_search",
                                    "text": "搜索商品",
                                    "clickable": True,
                                    "bounds": {"x1": 40, "y1": 120, "x2": 320, "y2": 180},
                                }
                            ],
                        },
                    },
                    "detail": {
                        "package": "com.demo.shop",
                        "activity": ".DetailActivity",
                        "screenshot_b64": shot,
                        "hierarchy": {
                            "class_name": "FrameLayout",
                            "bounds": {"x1": 0, "y1": 0, "x2": 360, "y2": 640},
                        },
                    },
                },
                "transitions": [
                    {"from": "home", "action": "tap", "rect": [40, 120, 320, 180], "to": "detail"}
                ],
            }
        ),
        encoding="utf-8",
    )
    replay = CaseExecutor(
        FakeDriver(fix_file),
        VisionExecutor(max_concurrency=2),
        after_action_wait_s=0.0,
        poll_interval_s=0.02,
    ).execute_case(MobileDSLCase.model_validate(adopted_case["dsl_json"]), VariableContext())
    assert replay.status == "PASSED"

    # Gap 7 & Gap 9 verification: Draft trial run writeback + GET /api/v1/case-runs/{id}
    from mat_server.services.task_orchestrator import handle_run_status

    trial_draft = (
        await ac.post(
            f"/api/v1/explorations/{exp_id}/drafts",
            headers=h,
            json={"node_ids": [n1, n2], "title": "试跑验证草稿"},
        )
    ).json()
    tr_res = await ac.post(
        f"/api/v1/drafts/{trial_draft['id']}/trial",
        headers=h,
        json={"device_id": did},
    )
    assert tr_res.status_code == 200 and tr_res.json()["last_trial_status"] == "RUNNING"
    trial_cr_id = tr_res.json()["last_trial_result_json"]["case_run_id"]
    trial_task_id = tr_res.json()["last_trial_result_json"]["task_id"]

    cr_detail = await ac.get(f"/api/v1/case-runs/{trial_cr_id}", headers=h)
    assert cr_detail.status_code == 200 and cr_detail.json()["id"] == trial_cr_id
    tr_id = cr_detail.json()["task_run_id"]
    assert cr_detail.json()["task_id"] == trial_task_id

    await handle_run_status(
        {"task_run_id": tr_id, "case_run_id": trial_cr_id, "status": "PASSED", "duration_ms": 120}
    )
    draft_after = (await ac.get(f"/api/v1/drafts/{trial_draft['id']}", headers=h)).json()
    assert draft_after["last_trial_status"] == "PASSED"


async def test_exploration_retry_clones_finished_run_and_rejects_busy_device(
    m3_ctx: dict[str, Any],
) -> None:
    """Historical explorations can be restarted with the same config; in-progress or busy devices are rejected."""
    ac: AsyncClient = m3_ctx["client"]
    h = m3_ctx["headers"]
    wh = m3_ctx["worker_headers"]
    pid = m3_ctx["project_id"]
    did = m3_ctx["device_id"]

    created = await ac.post(
        "/api/v1/explorations",
        headers=h,
        json={
            "project_id": pid,
            "device_id": did,
            "name": "登录流探索",
            "app_id_str": "com.tencent.mobileqq",
            "test_intent": "完成 QQ 号登录",
            "max_steps": 36,
            "max_duration_min": 15,
        },
    )
    assert created.status_code == 201
    exp_id = created.json()["id"]

    running = await ac.post(f"/api/v1/explorations/{exp_id}/retry", headers=h, json={})
    assert running.status_code == 409
    assert running.json()["code"] == "CONFLICT"

    missing = await ac.post("/api/v1/explorations/missing-exp/retry", headers=h, json={})
    assert missing.status_code == 404

    finished = await ac.post(
        "/internal/explore/report",
        headers=wh,
        json={
            "exploration_id": exp_id,
            "event": "FINISH",
            "payload": {"status": "FAILED", "reason": "卡在登录页"},
        },
    )
    assert finished.status_code == 200

    retried = await ac.post(f"/api/v1/explorations/{exp_id}/retry", headers=h, json={})
    assert retried.status_code == 201
    body = retried.json()
    assert body["id"] != exp_id
    assert body["status"] == "RUNNING"
    assert body["name"] == "登录流探索 · 重试"
    assert body["device_id"] == did
    assert body["app_id_str"] == "com.tencent.mobileqq"
    assert body["test_intent"] == "完成 QQ 号登录"
    assert body["config_json"]["max_steps"] == 36
    assert body["config_json"]["max_duration_min"] == 15
    assert body["config_json"]["source_type"] == "INSTALLED"

    busy = await ac.post(f"/api/v1/explorations/{exp_id}/retry", headers=h, json={})
    assert busy.status_code == 409
    assert busy.json()["code"] == "DEVICE_BUSY"

    await ac.post(
        "/internal/explore/report",
        headers=wh,
        json={"exploration_id": body["id"], "event": "FINISH", "payload": {"status": "STOPPED"}},
    )
    stacked = await ac.post(f"/api/v1/explorations/{body['id']}/retry", headers=h, json={})
    assert stacked.status_code == 201
    assert stacked.json()["name"] == "登录流探索 · 重试"
