"""Integration tests for Req 1-4:
1. Full-branch coverage one-click test case generation on cyclic/diamond state graphs
2. Path-signature incremental deduplication (repeat clicks skip duplicates; new branch adds only new case)
3. Case & Draft latest execution result API (step screenshots + correlated execution logs + debug-run)
4. Project management (required name + optional initial_model) & full multi-project isolation with shared Device Center
"""

from __future__ import annotations

import base64
import io
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from PIL import Image

from mat_server.core.config import get_settings
from mat_server.db.bootstrap import bootstrap_database
from mat_server.db.session import dispose_engine, get_session_factory, init_engine
from mat_server.main import create_app
from mat_server.models.orm import Device, Exploration, PageEdge, PageNode, Worker
from mat_server.services.task_orchestrator import handle_run_status, handle_step_result
from mat_shared.ids import new_id, utc_now


def _tiny_jpeg_b64() -> str:
    img = Image.new("RGB", (360, 640), (220, 235, 250))
    buf = io.BytesIO()
    img.save(buf, format="JPEG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


@pytest.fixture
async def ctx(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "test_smart_gen.db"
    monkeypatch.setenv("AA_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("AA_DB_URL", f"sqlite+aiosqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("AA_SECRET_KEY", "smart-gen-integration-secret-32b")
    monkeypatch.setenv("AA_ADMIN_USERNAME", "admin")
    monkeypatch.setenv("AA_ADMIN_PASSWORD", "demo123")
    monkeypatch.setenv("AA_WORKER_TOKEN", "smart-gen-worker-tok")
    monkeypatch.setenv("AA_SEED_MODEL_BASE_URL", "")
    get_settings.cache_clear()

    await dispose_engine()
    init_engine(f"sqlite+aiosqlite:///{db_file.as_posix()}")
    await bootstrap_database()

    now = utc_now()
    wid, did = new_id(), new_id()
    async with get_session_factory()() as db:
        db.add(
            Worker(
                id=wid,
                name="win-test-worker",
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
        db.add(
            Device(
                id=did,
                worker_id=wid,
                serial="shared-dev-01",
                platform="ANDROID",
                driver_type="ANDROID_U2",
                model="V1945A",
                status="IDLE",
                capabilities_json=["HIERARCHY"],
                created_at=now,
                updated_at=now,
            )
        )
        await db.commit()

    app = create_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        tok = (
            await ac.post("/api/v1/auth/login", json={"username": "admin", "password": "demo123"})
        ).json()["access_token"]
        headers = {"Authorization": f"Bearer {tok}"}
        pid_a = (await ac.get("/api/v1/projects", headers=headers)).json()["items"][0]["id"]
        yield {
            "client": ac,
            "headers": headers,
            "project_a": pid_a,
            "device_id": did,
            "worker_id": wid,
        }

    await dispose_engine()


@pytest.mark.asyncio
async def test_auto_generate_full_branch_coverage_and_incremental_dedup(ctx):
    ac: AsyncClient = ctx["client"]
    headers = ctx["headers"]
    pid = ctx["project_a"]
    did = ctx["device_id"]

    # Seed a diamond + cyclic + multi-branch + merged-alias exploration graph directly
    now = utc_now()
    exp_id = new_id()
    n_home, n_app, n_views, n_anim, n_dialog, n_leaf, n_alias = [new_id() for _ in range(7)]

    async with get_session_factory()() as db:
        db.add(
            Exploration(
                id=exp_id,
                project_id=pid,
                task_id=new_id(),
                device_id=did,
                name="ApiDemos 复杂状态图",
                app_id_str="io.appium.android.apis",
                status="FINISHED",
                config_json={"max_steps": 80},
                created_at=now,
                updated_at=now,
            )
        )
        nodes = [
            PageNode(
                id=n_home,
                exploration_id=exp_id,
                activity=".ApiDemos",
                nav_title="API Demos",
                structure_simhash="1001",
                page_name="首页列表",
                created_at=now,
            ),
            PageNode(
                id=n_app,
                exploration_id=exp_id,
                activity=".app.AppMenu",
                nav_title="App",
                structure_simhash="1002",
                page_name="App 菜单",
                created_at=now,
            ),
            PageNode(
                id=n_views,
                exploration_id=exp_id,
                activity=".view.ViewsMenu",
                nav_title="Views",
                structure_simhash="1003",
                page_name="Views 菜单",
                created_at=now,
            ),
            PageNode(
                id=n_anim,
                exploration_id=exp_id,
                activity=".anim.AnimMenu",
                nav_title="Animation",
                structure_simhash="1004",
                page_name="动画演示",
                created_at=now,
            ),
            PageNode(
                id=n_dialog,
                exploration_id=exp_id,
                activity=".app.DialogDemo",
                nav_title="Dialog",
                structure_simhash="1005",
                page_name="弹窗页",
                created_at=now,
            ),
            PageNode(
                id=n_leaf,
                exploration_id=exp_id,
                activity=".view.ListLeaf",
                nav_title="Leaf",
                structure_simhash="1006",
                page_name="终态详情页",
                created_at=now,
            ),
            PageNode(
                id=n_alias,
                exploration_id=exp_id,
                activity=".app.AppMenu",
                nav_title="App",
                structure_simhash="1002b",
                page_name="App 别名",
                merged_into_node_id=n_app,
                created_at=now,
            ),
        ]
        db.add_all(nodes)
        edges = [
            # Main diamond & branches: home -> app -> dialog -> leaf; home -> views -> leaf; app -> anim (cycle back to home)
            PageEdge(
                id=new_id(),
                exploration_id=exp_id,
                from_node_id=n_home,
                to_node_id=n_app,
                action_label="点击 App",
                dsl_step_json={"action": "TAP", "locators": [{"by": "text", "value": "App"}]},
                is_effective=True,
                is_reliable=True,
                created_at=now,
            ),
            PageEdge(
                id=new_id(),
                exploration_id=exp_id,
                from_node_id=n_home,
                to_node_id=n_views,
                action_label="点击 Views",
                dsl_step_json={"action": "TAP", "locators": [{"by": "text", "value": "Views"}]},
                is_effective=True,
                is_reliable=True,
                created_at=now,
            ),
            PageEdge(
                id=new_id(),
                exploration_id=exp_id,
                from_node_id=n_alias,
                to_node_id=n_dialog,
                action_label="点击 Dialog",
                dsl_step_json={"action": "TAP", "locators": [{"by": "text", "value": "Dialog"}]},
                is_effective=True,
                is_reliable=True,
                created_at=now,
            ),
            PageEdge(
                id=new_id(),
                exploration_id=exp_id,
                from_node_id=n_dialog,
                to_node_id=n_leaf,
                action_label="点击进入详情",
                dsl_step_json={"action": "TAP", "locators": [{"by": "text", "value": "Detail"}]},
                is_effective=True,
                is_reliable=True,
                created_at=now,
            ),
            PageEdge(
                id=new_id(),
                exploration_id=exp_id,
                from_node_id=n_views,
                to_node_id=n_leaf,
                action_label="点击视图列表",
                dsl_step_json={"action": "TAP", "locators": [{"by": "text", "value": "Lists"}]},
                is_effective=True,
                is_reliable=True,
                created_at=now,
            ),
            PageEdge(
                id=new_id(),
                exploration_id=exp_id,
                from_node_id=n_app,
                to_node_id=n_anim,
                action_label="点击 Animation",
                dsl_step_json={"action": "TAP", "locators": [{"by": "text", "value": "Animation"}]},
                is_effective=True,
                is_reliable=True,
                created_at=now,
            ),
            # Back-edge cycle (anim -> home) + self-loop (views -> views) + unreliable edge (ignored)
            PageEdge(
                id=new_id(),
                exploration_id=exp_id,
                from_node_id=n_anim,
                to_node_id=n_home,
                action_label="返回首页",
                dsl_step_json={"action": "PRESS_KEY", "key": "BACK"},
                is_effective=True,
                is_reliable=True,
                created_at=now,
            ),
            PageEdge(
                id=new_id(),
                exploration_id=exp_id,
                from_node_id=n_views,
                to_node_id=n_views,
                action_label="滚动自环",
                dsl_step_json={"action": "SWIPE"},
                is_effective=True,
                is_reliable=True,
                created_at=now,
            ),
            PageEdge(
                id=new_id(),
                exploration_id=exp_id,
                from_node_id=n_home,
                to_node_id=n_leaf,
                action_label="不可靠边",
                dsl_step_json={"action": "TAP"},
                is_effective=True,
                is_reliable=False,
                created_at=now,
            ),
        ]
        db.add_all(edges)
        await db.commit()

    # 1. First one-click generation: must achieve 100% node & branch coverage
    r1 = await ac.post(f"/api/v1/explorations/{exp_id}/drafts/auto-generate", headers=headers)
    assert r1.status_code == 201, r1.text
    d1 = r1.json()
    assert d1["coverage"]["nodes_covered"] == 6  # all 6 non-merged nodes covered
    assert d1["coverage"]["nodes_total"] == 6
    assert (
        d1["coverage"]["edges_covered"] == d1["coverage"]["edges_total"]
    )  # 100% reachable valid edges
    assert d1["created_count"] == d1["total_paths"]
    assert d1["skipped_count"] == 0
    assert 3 <= d1["created_count"] <= 6  # compact O(|E|) count, no explosion
    for draft in d1["created"]:
        assert draft["assert_count"] >= 1
        steps = draft["dsl_json"]["steps"]
        assert steps[0]["action"] == "LAUNCH_APP"
        assert steps[-1]["action"] == "ASSERT_PAGE"

    # 2. Second click on same graph: 100% deduplicated, 0 new drafts created!
    r2 = await ac.post(f"/api/v1/explorations/{exp_id}/drafts/auto-generate", headers=headers)
    assert r2.status_code == 201
    d2 = r2.json()
    assert d2["created_count"] == 0
    assert d2["skipped_count"] == d1["total_paths"]

    # 3. Add 1 new branch (views -> new_page) and click again: ONLY 1 incremental draft generated!
    n_new = new_id()
    async with get_session_factory()() as db:
        db.add(
            PageNode(
                id=n_new,
                exploration_id=exp_id,
                activity=".view.NewFeature",
                nav_title="NewFeature",
                structure_simhash="2099",
                page_name="新增功能页",
                created_at=utc_now(),
            )
        )
        db.add(
            PageEdge(
                id=new_id(),
                exploration_id=exp_id,
                from_node_id=n_views,
                to_node_id=n_new,
                action_label="点击新增功能",
                dsl_step_json={
                    "action": "TAP",
                    "locators": [{"by": "text", "value": "NewFeature"}],
                },
                is_effective=True,
                is_reliable=True,
                created_at=utc_now(),
            )
        )
        await db.commit()

    r3 = await ac.post(f"/api/v1/explorations/{exp_id}/drafts/auto-generate", headers=headers)
    assert r3.status_code == 201
    d3 = r3.json()
    assert d3["created_count"] == 1
    assert d3["skipped_count"] == d1["total_paths"]
    assert "新增功能页" in d3["created"][0]["title"]

    # 4. Batch-adopt all generated drafts to ACTIVE TestCases, and re-running skips already adopted
    all_draft_ids = [d["id"] for d in d1["created"]] + [d["id"] for d in d3["created"]]
    ba1 = await ac.post(
        "/api/v1/drafts/batch-adopt",
        headers=headers,
        json={
            "draft_ids": all_draft_ids,
            "key_prefix": "auto_batch",
            "priority": "P1",
            "tags_json": ["智能建模"],
        },
    )
    assert ba1.status_code == 201, ba1.text
    b1 = ba1.json()
    assert b1["adopted_count"] == len(all_draft_ids)
    assert b1["skipped_count"] == 0
    assert len({c["case_key"] for c in b1["adopted"]}) == len(all_draft_ids)

    ba2 = await ac.post(
        "/api/v1/drafts/batch-adopt",
        headers=headers,
        json={"draft_ids": all_draft_ids, "key_prefix": "auto_batch", "priority": "P1"},
    )
    assert ba2.status_code == 201
    assert ba2.json()["adopted_count"] == 0
    assert ba2.json()["skipped_count"] == len(all_draft_ids)


@pytest.mark.asyncio
async def test_case_debug_run_and_latest_result_with_screenshots_and_logs(ctx):
    ac: AsyncClient = ctx["client"]
    headers = ctx["headers"]
    pid = ctx["project_a"]
    did = ctx["device_id"]

    # Create a formal TestCase
    c_res = await ac.post(
        "/api/v1/cases",
        headers=headers,
        json={
            "project_id": pid,
            "case_key": "debug_case_01",
            "title": "调试结果更新验证用例",
            "app_id_str": "io.appium.android.apis",
            "priority": "P0",
            "status": "ACTIVE",
            "dsl_json": {
                "dsl_version": "1.0",
                "case_id": "debug_case_01",
                "title": "调试结果更新验证用例",
                "app_id": "io.appium.android.apis",
                "steps": [
                    {"id": "s1", "action": "LAUNCH_APP", "desc": "启动应用"},
                    {
                        "id": "s2",
                        "action": "TAP",
                        "desc": "点击 App",
                        "locators": [{"by": "text", "value": "App"}],
                    },
                ],
            },
        },
    )
    assert c_res.status_code == 201, c_res.text
    case_id = c_res.json()["id"]

    # Trigger single-case DEBUG run
    dbg = await ac.post(
        f"/api/v1/cases/{case_id}/debug-run",
        headers=headers,
        json={"device_id": did},
    )
    assert dbg.status_code == 201, dbg.text
    task_id = dbg.json()["task_id"]
    task_run_id = dbg.json()["task_run_id"]
    case_run_id = dbg.json()["case_run_id"]

    # Simulate Worker uploading before/after screenshots & reporting step + case completion
    import json as _json

    img_bytes = base64.b64decode(_tiny_jpeg_b64())
    up = await ac.post(
        "/internal/artifacts",
        headers={"X-Worker-Token": "smart-gen-worker-tok"},
        data={
            "meta_json": _json.dumps(
                {"task_run_id": task_run_id, "case_run_id": case_run_id, "step_id": "s1"}
            )
        },
        files={
            "screenshot_before": ("before.jpg", img_bytes, "image/jpeg"),
            "screenshot_after": ("after.jpg", img_bytes, "image/jpeg"),
        },
    )
    assert up.status_code == 200, up.text
    art_refs = up.json()

    await handle_step_result(
        {
            "task_id": task_id,
            "case_run_id": case_run_id,
            "step_order": 1,
            "step_id": "s1",
            "action": "LAUNCH_APP",
            "desc_text": "启动应用",
            "status": "PASSED",
            "locator_tier": "T1",
            "locator_used": "package:io.appium.android.apis",
            "duration_ms": 420,
            "artifact_refs": art_refs,
        }
    )
    await handle_run_status(
        {
            "task_run_id": task_run_id,
            "case_run_id": case_run_id,
            "status": "PASSED",
            "duration_ms": 1250,
            "conclusion": "全部步骤执行成功",
        }
    )

    # Verify list_cases immediately shows updated last_run_status
    list_res = await ac.get("/api/v1/cases", headers=headers, params={"project_id": pid})
    assert list_res.status_code == 200
    found = next(item for item in list_res.json()["items"] if item["id"] == case_id)
    assert found["last_run_status"] == "PASSED"
    assert found["last_case_run_id"] == case_run_id

    # Verify GET /cases/{id}/latest-run returns screenshots & correlated logs
    latest = await ac.get(f"/api/v1/cases/{case_id}/latest-run", headers=headers)
    assert latest.status_code == 200, latest.text
    body = latest.json()
    assert body["has_run"] is True
    assert body["case_run"]["status"] == "PASSED"
    assert body["case_run"]["trigger_type"] == "DEBUG"
    assert len(body["steps"]) == 1
    assert body["steps"][0]["screenshot_before_url"].startswith("/api/v1/artifacts/")
    assert body["steps"][0]["screenshot_after_url"].startswith("/api/v1/artifacts/")
    assert len(body["logs"]) >= 2  # CASE_DEBUG_RUN_CREATED + CASE_FINISHED

    # Signed screenshot URL serves real image bytes
    img_resp = await ac.get(body["steps"][0]["screenshot_after_url"])
    assert img_resp.status_code == 200
    assert img_resp.headers["content-type"].startswith("image/")


@pytest.mark.asyncio
async def test_multi_project_isolation_and_shared_device_center(ctx):
    ac: AsyncClient = ctx["client"]
    headers = ctx["headers"]
    pid_a = ctx["project_a"]
    did = ctx["device_id"]

    # 1. Required project name validation
    bad = await ac.post("/api/v1/projects", headers=headers, json={"name": "   "})
    assert bad.status_code == 422

    # 2. Add a model to Project A
    ma = await ac.post(
        "/api/v1/models",
        headers=headers,
        json={
            "project_id": pid_a,
            "name": "ProjectA-Model",
            "base_url": "https://a.example.com/v1",
            "model_name": "model-a",
            "api_key": "sk-proj-a",
            "auto_bind_agents": True,
        },
    )
    assert ma.status_code == 201, ma.text
    model_a_id = ma.json()["id"]

    # 3. Create Project B with optional initial_model (one-step setup!)
    pb = await ac.post(
        "/api/v1/projects",
        headers=headers,
        json={
            "name": "项目B-独立空间",
            "description": "完全隔离验证项目",
            "initial_model": {
                "name": "ProjectB-Model",
                "base_url": "https://b.example.com/v1",
                "model_name": "model-b",
                "api_key": "sk-proj-b",
                "coord_mode": "normalized_1000",
            },
        },
    )
    assert pb.status_code == 201, pb.text
    pid_b = pb.json()["id"]
    model_b_id = pb.json()["initial_model_id"]
    assert model_b_id

    # 4. Create a TestCase in Project A only
    ca = await ac.post(
        "/api/v1/cases",
        headers=headers,
        json={
            "project_id": pid_a,
            "case_key": "proj_a_only_01",
            "title": "项目A专属用例",
            "app_id_str": "com.proj.a",
            "dsl_json": {
                "dsl_version": "1.0",
                "case_id": "proj_a_only_01",
                "title": "项目A专属用例",
                "app_id": "com.proj.a",
                "steps": [{"id": "s1", "action": "LAUNCH_APP"}],
            },
        },
    )
    assert ca.status_code == 201

    # 5. Assert strict isolation across models, agents, cases, tasks, bugs
    models_a = (
        await ac.get("/api/v1/models", headers=headers, params={"project_id": pid_a})
    ).json()["items"]
    models_b = (
        await ac.get("/api/v1/models", headers=headers, params={"project_id": pid_b})
    ).json()["items"]
    assert [m["id"] for m in models_a] == [model_a_id]
    assert [m["id"] for m in models_b] == [model_b_id]

    agents_a = (
        await ac.get("/api/v1/agents", headers=headers, params={"project_id": pid_a})
    ).json()["items"]
    agents_b = (
        await ac.get("/api/v1/agents", headers=headers, params={"project_id": pid_b})
    ).json()["items"]
    assert all(a["primary_model_id"] == model_a_id for a in agents_a)
    assert all(a["primary_model_id"] == model_b_id for a in agents_b)

    cases_a = (await ac.get("/api/v1/cases", headers=headers, params={"project_id": pid_a})).json()[
        "items"
    ]
    cases_b = (await ac.get("/api/v1/cases", headers=headers, params={"project_id": pid_b})).json()[
        "items"
    ]
    assert len(cases_a) == 1
    assert len(cases_b) == 0

    # 6. Assert Device Center is GLOBALLY SHARED across all projects!
    devs = (await ac.get("/api/v1/devices", headers=headers)).json()["items"]
    assert any(d["id"] == did for d in devs)

    # 7. Pre-save connectivity test (/models/test-config) + post-submit edit (/models/{id} PATCH)
    from mat_server.agents.gateway import FakeLLM, set_global_fake_llm

    fake = FakeLLM().enqueue("OK").enqueue("OK_EDITED")
    set_global_fake_llm(fake)
    try:
        tc_new = await ac.post(
            "/api/v1/models/test-config",
            headers=headers,
            json={
                "base_url": "https://b.example.com/v1",
                "model_name": "model-b-v2",
                "api_key": "sk-new-key",
                "project_id": pid_b,
            },
        )
        assert tc_new.status_code == 200 and tc_new.json()["ok"] is True

        # Edit existing model B (base_url + model_name) and re-test reusing stored key
        patched = await ac.patch(
            f"/api/v1/models/{model_b_id}",
            headers=headers,
            json={
                "name": "ProjectB-Model-Fixed",
                "base_url": "https://b-fixed.example.com/v1",
                "model_name": "model-b-v2",
            },
        )
        assert patched.status_code == 200
        assert patched.json()["name"] == "ProjectB-Model-Fixed"
        assert patched.json()["base_url"] == "https://b-fixed.example.com/v1"
        assert patched.json()["last_check_ok"] is None

        tc_edit = await ac.post(
            "/api/v1/models/test-config",
            headers=headers,
            json={
                "base_url": "https://b-fixed.example.com/v1",
                "model_name": "model-b-v2",
                "api_key": "",
                "model_id": model_b_id,
                "project_id": pid_b,
            },
        )
        assert tc_edit.status_code == 200 and tc_edit.json()["ok"] is True
    finally:
        set_global_fake_llm(None)

    # 8. Dynamic Account Pool auto-lock on exploration start, on-demand acquire, and auto-release on STOP
    acc_res = await ac.post(
        "/api/v1/accounts",
        headers=headers,
        json={
            "project_id": pid_b,
            "alias": "qq_pool_01",
            "username": "10086001",
            "secret": "PoolPass123!",
            "tags_json": ["qq", "login"],
        },
    )
    assert acc_res.status_code == 201, acc_res.text
    acc_id = acc_res.json()["id"]

    exp_res = await ac.post(
        "/api/v1/explorations",
        headers=headers,
        json={
            "project_id": pid_b,
            "device_id": did,
            "name": "账号池自动取号验证",
            "source_type": "INSTALLED",
            "app_id_str": "com.tencent.mobileqq",
            "max_steps": 10,
        },
    )
    assert exp_res.status_code == 201, exp_res.text
    exp_b_id = exp_res.json()["id"]
    tr_b_id = exp_res.json()["task_run_id"]

    # Account must be locked to this exploration's task_run_id
    accts_locked = (
        await ac.get("/api/v1/accounts", headers=headers, params={"project_id": pid_b})
    ).json()["items"]
    locked_row = next(a for a in accts_locked if a["id"] == acc_id)
    assert locked_row["occupied_by_task_run_id"] == tr_b_id

    # On-demand acquire endpoint returns the locked account with decrypted password
    acq = await ac.post(
        "/internal/explore/acquire-account",
        headers={"X-Worker-Token": "smart-gen-worker-tok"},
        json={"project_id": pid_b, "task_run_id": tr_b_id, "exploration_id": exp_b_id},
    )
    assert acq.status_code == 200
    assert acq.json()["acquired"] is True
    assert acq.json()["account"]["alias"] == "qq_pool_01"
    assert acq.json()["account"]["password"] == "PoolPass123!"

    # Stopping exploration automatically releases account back to idle
    stp = await ac.post(
        f"/api/v1/explorations/{exp_b_id}/control",
        headers=headers,
        json={"command": "STOP"},
    )
    assert stp.status_code == 200
    accts_free = (
        await ac.get("/api/v1/accounts", headers=headers, params={"project_id": pid_b})
    ).json()["items"]
    free_row = next(a for a in accts_free if a["id"] == acc_id)
    assert free_row["occupied_by_task_run_id"] is None
