"""Full M1 Server integration tests covering F04, F05, F07, F08, F09 & Q1-Q9."""

from __future__ import annotations

import asyncio
import gzip
import io
import json
import zipfile
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from mat_server.core.config import get_settings
from mat_server.db.bootstrap import bootstrap_database
from mat_server.db.session import dispose_engine, get_session_factory, init_engine
from mat_server.main import create_app
from mat_server.models.orm import Device, Worker
from mat_server.services.task_orchestrator import handle_run_status, handle_step_result
from mat_shared.ids import new_id, utc_now


def _build_synthetic_apk(version_name: str = "2.4.0", pad_mb: int = 3) -> bytes:
    """Build a valid ZIP APK with plaintext XML manifest, arm64 ABI & multi-DEX payload (never loaded!)."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_STORED) as zf:
        zf.writestr(
            "AndroidManifest.xml",
            f'<?xml version="1.0" encoding="utf-8"?>'
            f'<manifest package="com.demo.shop" versionName="{version_name}" versionCode="20400">'
            f'<uses-sdk minSdkVersion="24" targetSdkVersion="34" />'
            f'<uses-permission name="android.permission.INTERNET" />'
            f"</manifest>",
        )
        zf.writestr("lib/arm64-v8a/libshop.so", b"\x7fELF" + b"\x00" * 64)
        zf.writestr("classes.dex", b"dex\n035\x00" + b"\x00" * (pad_mb * 1024 * 1024))
        zf.writestr("classes2.dex", b"dex\n035\x00" + b"\x00" * (1024 * 512))
    return buf.getvalue()


@pytest.fixture
async def m1_ctx(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "test_m1.db"
    monkeypatch.setenv("AA_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("AA_DB_URL", f"sqlite+aiosqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("AA_SECRET_KEY", "m1-integration-secret-key-32-bytes")
    monkeypatch.setenv("AA_ADMIN_USERNAME", "admin")
    monkeypatch.setenv("AA_ADMIN_PASSWORD", "demo123")
    monkeypatch.setenv("AA_WORKER_TOKEN", "m1-worker-token")
    monkeypatch.setenv("AA_SEED_MODEL_BASE_URL", "")
    get_settings.cache_clear()

    await dispose_engine()
    init_engine(f"sqlite+aiosqlite:///{db_file.as_posix()}")
    await bootstrap_database()

    now = utc_now()
    wid, d1, d2 = new_id(), new_id(), new_id()
    factory = get_session_factory()
    async with factory() as session:
        session.add(
            Worker(
                id=wid,
                name="win-m1",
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
        for did, serial, model in [(d1, "dev-01", "V1945A"), (d2, "dev-02", "Pixel 7")]:
            session.add(
                Device(
                    id=did,
                    worker_id=wid,
                    serial=serial,
                    platform="ANDROID",
                    driver_type="ANDROID_U2",
                    model=model,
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
        yield {"client": ac, "headers": headers, "project_id": proj_id, "devices": [d1, d2]}

    await dispose_engine()
    get_settings.cache_clear()


async def test_f04_apk_upload_dedup_nonblocking_and_ref_guard(m1_ctx: dict) -> None:
    """AC-F04-01 / AC-F04-03 / AC-F04-04: subprocess APK parse, dedup, non-blocking health, 409 on referenced delete."""
    ac: AsyncClient = m1_ctx["client"]
    h = m1_ctx["headers"]
    pid = m1_ctx["project_id"]
    d1 = m1_ctx["devices"][0]

    apk_bytes = _build_synthetic_apk("2.4.0", pad_mb=3)

    # Fire upload and concurrent /health to confirm subprocess parser does not block event loop
    up_coro = ac.post(
        "/api/v1/packages/upload",
        headers=h,
        data={"project_id": pid},
        files={"file": ("shop-2.4.0.apk", apk_bytes, "application/vnd.android.package-archive")},
    )
    health_coro = ac.get("/api/v1/health")
    up_res, health_res = await asyncio.gather(up_coro, health_coro)
    assert health_res.status_code == 200
    assert up_res.status_code == 201
    body = up_res.json()
    assert body["deduplicated"] is False
    assert body["app"]["app_id"] == "com.demo.shop"
    pkg = body["package"]
    assert pkg["version_name"] == "2.4.0"
    assert "arm64-v8a" in pkg["meta_json"]["abis"]
    assert "INTERNET" in pkg["meta_json"]["permissions"]

    # Re-upload identical APK -> SHA256 dedup
    up2 = await ac.post(
        "/api/v1/packages/upload",
        headers=h,
        data={"project_id": pid},
        files={"file": ("shop-2.4.0.apk", apk_bytes, "application/vnd.android.package-archive")},
    )
    assert up2.status_code == 201 and up2.json()["deduplicated"] is True

    # AC-F04-03: Reference package in a task -> DELETE returns 409 PACKAGE_REFERENCED
    c = (
        await ac.post(
            "/api/v1/cases",
            headers=h,
            json={
                "project_id": pid,
                "case_key": "smoke_ref_01",
                "title": "冒烟引用",
                "yaml_text": "dsl_version: '1.0'\ncase_id: smoke_ref_01\ntitle: 冒烟引用\napp_id: com.demo.shop\nsteps:\n  - id: s1\n    action: LAUNCH_APP\n    desc: 启动\n",
            },
        )
    ).json()
    t = await ac.post(
        "/api/v1/tasks",
        headers=h,
        json={
            "project_id": pid,
            "name": "引用该包的任务",
            "package_id": pkg["id"],
            "install_strategy": "CLEAN_INSTALL",
            "case_ids_json": [c["id"]],
            "device_ids": [d1],
        },
    )
    assert t.status_code == 201
    del_pkg = await ac.delete(f"/api/v1/packages/{pkg['id']}", headers=h)
    assert del_pkg.status_code == 409 and del_pkg.json()["code"] == "PACKAGE_REFERENCED"


async def test_f05_assets_versions_r1_ref_guard_and_encrypted_creds(m1_ctx: dict) -> None:
    """AC-F05-01..05, R1 409 CASE_REFERENCED, Q9 env_credentials mask."""
    ac: AsyncClient = m1_ctx["client"]
    h = m1_ctx["headers"]
    pid = m1_ctx["project_id"]

    c_res = await ac.post(
        "/api/v1/cases",
        headers=h,
        json={
            "project_id": pid,
            "case_key": "login_main_01",
            "title": "登录主流程",
            "app_id_str": "com.demo.shop",
            "yaml_text": "dsl_version: '1.0'\ncase_id: login_main_01\ntitle: 登录主流程\napp_id: com.demo.shop\nsteps:\n  - id: s1\n    action: LAUNCH_APP\n    desc: 启动\n",
        },
    )
    assert c_res.status_code == 201
    cid = c_res.json()["id"]
    assert c_res.json()["current_version"] == 1

    # Status change does NOT increment version
    st_res = await ac.patch(f"/api/v1/cases/{cid}/status", headers=h, json={"status": "ACTIVE"})
    assert st_res.status_code == 200 and st_res.json()["current_version"] == 1

    # Update YAML -> v2, diff v1 vs v2, rollback -> v3
    u_res = await ac.put(
        f"/api/v1/cases/{cid}",
        headers=h,
        json={
            "title": "登录主流程",
            "app_id_str": "com.demo.shop",
            "yaml_text": "dsl_version: '1.0'\ncase_id: login_main_01\ntitle: 登录主流程\napp_id: com.demo.shop\nsteps:\n  - id: s1\n    action: LAUNCH_APP\n    desc: 冷启动\n",
            "change_note": "修改描述",
        },
    )
    assert u_res.status_code == 200 and u_res.json()["current_version"] == 2

    diff_res = await ac.get(
        f"/api/v1/cases/{cid}/versions/diff",
        headers=h,
        params={"from_version": 1, "to_version": 2},
    )
    assert diff_res.status_code == 200 and "冷启动" in diff_res.json()["unified_diff"]

    rb_res = await ac.post(f"/api/v1/cases/{cid}/rollback", headers=h, json={"target_version": 1})
    assert rb_res.status_code == 200 and rb_res.json()["current_version"] == 3

    # R1: Suite referencing this case blocks deletion with 409 CASE_REFERENCED
    s_res = await ac.post(
        "/api/v1/suites",
        headers=h,
        json={"project_id": pid, "name": "冒烟套件", "case_ids_json": [cid]},
    )
    assert s_res.status_code == 201
    del_res = await ac.delete(f"/api/v1/cases/{cid}", headers=h)
    assert del_res.status_code == 409 and del_res.json()["code"] == "CASE_REFERENCED"

    # Encrypted accounts + pool stats
    acc = await ac.post(
        "/api/v1/accounts",
        headers=h,
        json={
            "project_id": pid,
            "alias": "buyer1",
            "username": "13800001111",
            "secret": "PlainPassword!",
            "tags_json": ["buyer"],
        },
    )
    assert acc.status_code == 201
    assert "PlainPassword!" not in json.dumps(acc.json())
    acc_list = await ac.get("/api/v1/accounts", headers=h, params={"project_id": pid})
    assert acc_list.json()["pool_stats"]["buyer"]["idle"] == 1

    # Q9: env_credentials mask
    ec = await ac.post(
        "/api/v1/env-credentials",
        headers=h,
        json={
            "project_id": pid,
            "name": "预发白名单",
            "whitelist_account": "13900008888",
            "fixed_captcha": "654321",
            "note": "预发专用",
        },
    )
    assert ec.status_code == 201
    assert ec.json()["fixed_captcha_masked"] == "******"
    assert "654321" not in json.dumps(ec.json())


async def test_f07_f08_f09_full_task_lifecycle_matrix_bugs_logcat_cancel_and_overview(
    m1_ctx: dict,
) -> None:
    """Covers F07 Bug dedup & ignore rules, F08 Task/Dataset/Setup/Cancel-SKIPPED, F09 Matrix/Logcat ±1s/Rerun, Q4/Q7/Q8."""
    ac: AsyncClient = m1_ctx["client"]
    h = m1_ctx["headers"]
    pid = m1_ctx["project_id"]
    d1, d2 = m1_ctx["devices"]

    # 1. Create dataset (2 rows), setup case, parameterized business case, suite
    ds_res = await ac.post(
        "/api/v1/datasets/import",
        headers=h,
        json={
            "project_id": pid,
            "name": "搜索词",
            "format": "json",
            "content": json.dumps([{"kw": "手机"}, {"kw": "耳机"}]),
        },
    )
    assert ds_res.status_code == 201
    ds = ds_res.json()

    c_setup = (
        await ac.post(
            "/api/v1/cases",
            headers=h,
            json={
                "project_id": pid,
                "case_key": "setup_login_01",
                "title": "全局登录前置",
                "yaml_text": "dsl_version: '1.0'\ncase_id: setup_login_01\ntitle: 全局登录前置\napp_id: com.demo.shop\nsteps:\n  - id: s0\n    action: LAUNCH_APP\n    desc: 登录\n",
            },
        )
    ).json()
    c_biz = (
        await ac.post(
            "/api/v1/cases",
            headers=h,
            json={
                "project_id": pid,
                "case_key": "search_goods_01",
                "title": "搜索商品",
                "dataset_id": ds["id"],
                "yaml_text": "dsl_version: '1.0'\ncase_id: search_goods_01\ntitle: 搜索商品\napp_id: com.demo.shop\nsteps:\n  - id: s1\n    action: WAIT\n    desc: 搜索 {{kw}}\n    duration_ms: 50\n",
            },
        )
    ).json()
    suite = (
        await ac.post(
            "/api/v1/suites",
            headers=h,
            json={
                "project_id": pid,
                "name": "核心回归套件",
                "setup_case_id": c_setup["id"],
                "case_ids_json": [c_biz["id"]],
            },
        )
    ).json()

    # 2. Create Task across 2 devices -> each device has 1 setup + 2 dataset rows = 3 case_runs (6 total)
    t_res = await ac.post(
        "/api/v1/tasks",
        headers=h,
        json={
            "project_id": pid,
            "name": "发版回归 #1",
            "source_type": "INSTALLED",
            "installed_app_id": "com.demo.shop",
            "install_strategy": "LAUNCH_ONLY",
            "suite_id": suite["id"],
            "device_ids": [d1, d2],
        },
    )
    assert t_res.status_code == 201
    task_id = t_res.json()["id"]

    cr_list = (await ac.get(f"/api/v1/tasks/{task_id}/case-runs", headers=h)).json()["items"]
    assert len(cr_list) == 6
    assert sum(1 for c in cr_list if c["is_suite_setup"]) == 2  # Q5: once per device!

    # Q7: Matrix collapses dataset rows by default into 1 row with folded=True and 2 runs per device
    mat = (await ac.get(f"/api/v1/tasks/{task_id}/matrix", headers=h)).json()
    biz_row = next(r for r in mat["rows"] if r["case_id"] == c_biz["id"])
    assert biz_row["cells"][d1]["folded"] is True
    assert biz_row["cells"][d1]["row_count"] == 2

    # 3. Upload step artifacts & logcat via /internal/artifacts, then simulate step_result
    target_cr = next(c for c in cr_list if c["case_id"] == c_biz["id"] and c["device_id"] == d1)
    logcat_content = (
        b"12-01 14:00:00.100 I/Demo(1): before window\n"
        b"12-01 14:00:05.200 I/Demo(1): inside step window\n"
        b"12-01 14:00:15.900 I/Demo(1): after window\n"
    )
    hier_gz = gzip.compress(json.dumps({"class_name": "Root", "text": "OK"}).encode("utf-8"))

    up = await ac.post(
        "/internal/artifacts",
        headers={"X-Worker-Token": "m1-worker-token"},
        data={
            "meta_json": json.dumps(
                {
                    "task_run_id": target_cr["task_run_id"],
                    "case_run_id": target_cr["id"],
                    "step_id": "s1",
                }
            )
        },
        files=[
            ("log_file", ("logcat.log", logcat_content, "text/plain")),
            ("hierarchy_gz", ("h.json.gz", hier_gz, "application/gzip")),
        ],
    )
    assert up.status_code == 200
    refs = up.json()

    step_payload = {
        "task_id": task_id,
        "task_run_id": target_cr["task_run_id"],
        "case_run_id": target_cr["id"],
        "step_order": 1,
        "step_id": "s1",
        "action": "TAP",
        "desc_text": "点击支付",
        "status": "FAILED",
        "artifact_refs": {"hierarchy_path": refs["hierarchy_path"]},
        "page_fingerprint": ".PayActivity|deadbeef",
        "l1_signals": [{"signal": "CRASH", "detail": "at com.demo.shop.Pay.run(Pay.java:99)"}],
        "started_at": "2026-12-01T14:00:05.000+00:00",
        "ended_at": "2026-12-01T14:00:05.800+00:00",
        "duration_ms": 800,
    }
    # Duplicate delivery of same step_order (R3/F-01 idempotency check)
    await handle_step_result(step_payload)
    await handle_step_result(step_payload)
    steps = (await ac.get(f"/api/v1/case-runs/{target_cr['id']}/step-runs", headers=h)).json()[
        "items"
    ]
    assert len(steps) == 1

    # Trigger 2 more occurrences of same crash on other case_runs -> AC-F07-03 dedup count == 3
    other_crs = [c for c in cr_list if c["id"] != target_cr["id"]][:2]
    for idx, ocr in enumerate(other_crs, start=1):
        await handle_step_result(
            {
                **step_payload,
                "task_run_id": ocr["task_run_id"],
                "case_run_id": ocr["id"],
                "step_order": idx,
            }
        )

    bugs = (await ac.get("/api/v1/bugs", headers=h, params={"project_id": pid})).json()["items"]
    assert len(bugs) == 1
    assert bugs[0]["severity"] == "P0" and bugs[0]["occurrence_count"] == 3

    # AC-F07-04: Mark false positive with ADD_IGNORE_RULE -> 4th crash is suppressed!
    fp_res = await ac.post(
        f"/api/v1/bugs/{bugs[0]['id']}/false-positive",
        headers=h,
        json={"mode": "ADD_IGNORE_RULE"},
    )
    assert fp_res.status_code == 200 and fp_res.json()["ignore_rule_id"]
    third_cr = [
        c
        for c in cr_list
        if c["id"] not in {target_cr["id"], other_crs[0]["id"], other_crs[1]["id"]}
    ][0]
    await handle_step_result(
        {
            **step_payload,
            "task_run_id": third_cr["task_run_id"],
            "case_run_id": third_cr["id"],
            "step_order": 1,
        }
    )
    bugs_after = (await ac.get("/api/v1/bugs", headers=h, params={"project_id": pid})).json()[
        "items"
    ]
    assert bugs_after[0]["occurrence_count"] == 3  # suppressed!

    # Complete all case runs & task runs to freeze Report snapshot (Q4) and test logcat ±1s (AC-F09-02)
    await handle_run_status(
        {
            "task_run_id": target_cr["task_run_id"],
            "case_run_id": target_cr["id"],
            "status": "FAILED",
            "category": "PRODUCT_BUG",
            "conclusion": "崩溃",
            "duration_ms": 900,
        }
    )
    for cr in cr_list:
        if cr["id"] != target_cr["id"]:
            await handle_run_status(
                {
                    "task_run_id": cr["task_run_id"],
                    "case_run_id": cr["id"],
                    "status": "PASSED",
                    "duration_ms": 200,
                }
            )
    for tr_id in {cr["task_run_id"] for cr in cr_list}:
        await handle_run_status(
            {
                "task_run_id": tr_id,
                "status": "FINISHED",
                "log_file_path": refs["log_file_path"] if tr_id == target_cr["task_run_id"] else "",
            }
        )

    # AC-F09-02: ±1s logcat window returns ONLY the middle line!
    log_slice = (await ac.get(f"/api/v1/step-runs/{steps[0]['id']}/logcat", headers=h)).json()
    assert len(log_slice["lines"]) == 1 and "inside step window" in log_slice["lines"][0]

    # Hierarchy decompression works
    hier_res = (await ac.get(f"/api/v1/step-runs/{steps[0]['id']}/hierarchy", headers=h)).json()
    assert "Root" in str(hier_res)

    # AC-F09-03: Only FAILED case_run can be single-rerun; PASSED rejects with 422 CASE_NOT_FAILED
    passed_cr = next(c for c in cr_list if c["id"] != target_cr["id"])
    r_bad = await ac.post(f"/api/v1/case-runs/{passed_cr['id']}/rerun", headers=h)
    assert r_bad.status_code == 422 and r_bad.json()["code"] == "CASE_NOT_FAILED"
    r_ok = await ac.post(f"/api/v1/case-runs/{target_cr['id']}/rerun", headers=h)
    assert r_ok.status_code == 200 and r_ok.json()["status"] == "QUEUED"

    # Q3 / AC-F08-02: Task-level rerun + cancel -> marks remaining case_runs SKIPPED (never FAILED)
    rerun_task = await ac.post(f"/api/v1/tasks/{task_id}/rerun", headers=h)
    assert rerun_task.status_code == 201
    rerun_tid = rerun_task.json()["id"]
    c_task = await ac.post(f"/api/v1/tasks/{rerun_tid}/cancel", headers=h)
    assert c_task.status_code == 200 and c_task.json()["status"] == "CANCELLED"
    rerun_crs = (await ac.get(f"/api/v1/tasks/{rerun_tid}/case-runs", headers=h)).json()["items"]
    assert all(c["status"] == "SKIPPED" for c in rerun_crs)

    # Q8: M1 Overview returns quality_trend with finished regression task (excludes cancelled rerun!)
    ov = (await ac.get("/api/v1/overview", headers=h, params={"project_id": pid})).json()
    assert len(ov["quality_trend"]) == 1
    assert ov["quality_trend"][0]["task_id"] == task_id
