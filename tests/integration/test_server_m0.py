"""Integration tests for M0 Server APIs, auth 401, project CRUD, worker & remote lock conflict."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from mat_server.core.config import get_settings
from mat_server.db.bootstrap import bootstrap_database
from mat_server.db.session import dispose_engine, get_session_factory, init_engine
from mat_server.main import create_app
from mat_server.models.orm import Device, Worker
from mat_server.services.hub import hub
from mat_shared.ids import new_id, utc_now


@pytest.fixture
async def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "test_m0.db"
    monkeypatch.setenv("AA_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("AA_DB_URL", f"sqlite+aiosqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("AA_SECRET_KEY", "unit-test-secret-key-32-bytes-long")
    monkeypatch.setenv("AA_ADMIN_USERNAME", "admin")
    monkeypatch.setenv("AA_ADMIN_PASSWORD", "demo123")
    monkeypatch.setenv("AA_WORKER_TOKEN", "test-worker-token")
    monkeypatch.setenv("AA_SEED_MODEL_BASE_URL", "")
    get_settings.cache_clear()

    await dispose_engine()
    init_engine(f"sqlite+aiosqlite:///{db_file.as_posix()}")
    await bootstrap_database()

    app = create_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac

    await dispose_engine()
    get_settings.cache_clear()


async def _auth_headers(client: AsyncClient) -> dict[str, str]:
    resp = await client.post(
        "/api/v1/auth/login", json={"username": "admin", "password": "demo123"}
    )
    assert resp.status_code == 200
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


async def test_health_and_unauth_401_format(client: AsyncClient) -> None:
    h = await client.get("/api/v1/health")
    assert h.status_code == 200
    assert h.json()["status"] == "ok"

    # AC-F01-03: unauthenticated business request returns 401 with PRD 10.1 error body
    unauth = await client.get("/api/v1/projects")
    assert unauth.status_code == 401
    body = unauth.json()
    assert body["code"] == "UNAUTHORIZED"
    assert "message" in body and "detail" in body


async def test_project_crud_and_overview(client: AsyncClient) -> None:
    headers = await _auth_headers(client)

    list_res = await client.get("/api/v1/projects", headers=headers)
    assert list_res.status_code == 200
    assert list_res.json()["total"] >= 1
    default_id = list_res.json()["items"][0]["id"]

    created = await client.post(
        "/api/v1/projects",
        headers=headers,
        json={"name": "测试项目二", "description": "独立项目"},
    )
    assert created.status_code == 201
    pid = created.json()["id"]

    patched = await client.patch(
        f"/api/v1/projects/{pid}",
        headers=headers,
        json={"settings_json": {"local_model_only": True}},
    )
    assert patched.status_code == 200
    assert patched.json()["settings_json"]["local_model_only"] is True

    ov = await client.get("/api/v1/overview", headers=headers, params={"project_id": default_id})
    assert ov.status_code == 200
    assert "device_summary" in ov.json()

    deleted = await client.delete(f"/api/v1/projects/{pid}", headers=headers)
    assert deleted.status_code == 204


async def test_remote_lock_conflict_and_worker_timeout_expiry(client: AsyncClient) -> None:
    headers = await _auth_headers(client)

    # Seed an online worker & idle device directly into DB
    now = utc_now()
    wid = new_id()
    did = new_id()
    factory = get_session_factory()
    async with factory() as session:
        session.add(
            Worker(
                id=wid,
                name="win-test-01",
                host="localhost",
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
                serial="emulator-5554",
                platform="ANDROID",
                driver_type="ANDROID_U2",
                model="Pixel 6",
                status="IDLE",
                capabilities_json=["HIERARCHY"],
                tags_json=["冒烟"],
                created_at=now,
                updated_at=now,
            )
        )
        await session.commit()

    # AC-F03-01: first remote succeeds, second browser receives 409 DEVICE_LOCKED
    r1 = await client.post(f"/api/v1/devices/{did}/remote", headers=headers)
    assert r1.status_code == 200
    assert r1.json()["mode"] == "CONTROL"

    r2 = await client.post(f"/api/v1/devices/{did}/remote", headers=headers)
    assert r2.status_code == 409
    assert r2.json()["code"] == "DEVICE_LOCKED"

    # AC-F03-03 / AC-F01-02: simulate worker heartbeat stale >30s -> sweeper marks OFFLINE & frees lock
    async with factory() as session:
        w = await session.get(Worker, wid)
        assert w is not None
        w.last_heartbeat_at = now - timedelta(seconds=45)
        await session.commit()

    await hub.sweep_expired_leases()

    async with factory() as session:
        w_after = await session.get(Worker, wid)
        d_after = await session.get(Device, did)
        assert w_after is not None and w_after.status == "OFFLINE"
        assert d_after is not None and d_after.status == "OFFLINE" and d_after.locked_by is None


async def test_local_model_only_policy_blocks_cloud_model(client: AsyncClient) -> None:
    headers = await _auth_headers(client)
    proj_id = (await client.get("/api/v1/projects", headers=headers)).json()["items"][0]["id"]
    await client.patch(
        f"/api/v1/projects/{proj_id}",
        headers=headers,
        json={"settings_json": {"local_model_only": True}},
    )
    m = await client.post(
        "/api/v1/models",
        headers=headers,
        json={
            "name": "Cloud HY4",
            "base_url": "https://tokenlink.woa.com/openapi/v1",
            "api_key": "sk-dummy",
            "model_name": "hy4-flash",
        },
    )
    assert m.status_code == 201
    mid = m.json()["id"]
    # Secrets must never be echoed back
    assert m.json()["api_key_masked"] == "******"

    test_res = await client.post(
        f"/api/v1/models/{mid}/test",
        headers=headers,
        params={"project_id": proj_id},
    )
    assert test_res.status_code == 403
    assert test_res.json()["code"] == "AI_LOCAL_ONLY"


def test_ws_ui_and_worker_remote_frame_end_to_end(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Regression test: /ws/ui connects cleanly (UIConnection hashable) and receives remote.frame from /ws/worker."""
    from starlette.testclient import TestClient

    db_file = tmp_path / "test_ws_remote.db"
    monkeypatch.setenv("AA_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("AA_DB_URL", f"sqlite+aiosqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("AA_SECRET_KEY", "ws-test-secret-key-32-bytes-long")
    monkeypatch.setenv("AA_ADMIN_USERNAME", "admin")
    monkeypatch.setenv("AA_ADMIN_PASSWORD", "demo123")
    monkeypatch.setenv("AA_WORKER_TOKEN", "ws-worker-token")
    monkeypatch.setenv("AA_SEED_MODEL_BASE_URL", "")
    get_settings.cache_clear()

    app = create_app()
    with TestClient(app) as tc:
        tok = tc.post(
            "/api/v1/auth/login", json={"username": "admin", "password": "demo123"}
        ).json()["access_token"]
        h = {"Authorization": f"Bearer {tok}"}
        ticket = tc.post("/api/v1/auth/ws-ticket", headers=h).json()["ticket"]

        with (
            tc.websocket_connect(f"/ws/ui?ticket={ticket}") as ui_ws,
            tc.websocket_connect("/ws/worker?token=ws-worker-token") as wk_ws,
        ):
            # 1. Verify /ws/ui ping -> pong
            ui_ws.send_json({"type": "ping"})
            assert ui_ws.receive_json()["type"] == "pong"

            # 2. Worker registers & reports an IDLE device
            wk_ws.send_json(
                {"msg_id": "m1", "type": "register", "payload": {"worker_name": "wk-remote"}}
            )
            assert wk_ws.receive_json()["type"] == "ack"
            wk_ws.send_json(
                {
                    "msg_id": "m2",
                    "type": "heartbeat",
                    "payload": {
                        "devices": [
                            {
                                "serial": "phone-01",
                                "model": "V1945A",
                                "status": "IDLE",
                                "os_version": "Android 9",
                                "resolution": "1080x2340",
                            }
                        ]
                    },
                }
            )
            devs = tc.get("/api/v1/devices", headers=h).json()["items"]
            assert len(devs) == 1
            did = devs[0]["id"]

            # 3. Start remote control -> Worker receives remote_start -> pushes remote_frame -> UI receives it!
            rem = tc.post(f"/api/v1/devices/{did}/remote", headers=h)
            assert rem.status_code == 200
            sid = rem.json()["session_id"]

            srv_cmd = wk_ws.receive_json()
            assert srv_cmd["type"] == "remote_start" and srv_cmd["payload"]["session_id"] == sid

            wk_ws.send_json(
                {
                    "msg_id": "f1",
                    "type": "remote_frame",
                    "payload": {
                        "session_id": sid,
                        "serial": "phone-01",
                        "width": 1080,
                        "height": 2340,
                        "jpeg_base64": "/9j/fakeframe",
                    },
                }
            )

            # Drain any device.updated notifications until remote.frame arrives
            got_frame = None
            for _ in range(5):
                ev = ui_ws.receive_json()
                if ev.get("type") == "remote.frame":
                    got_frame = ev
                    break
            assert got_frame is not None
            assert got_frame["data"]["session_id"] == sid
            assert got_frame["data"]["jpeg_base64"] == "/9j/fakeframe"

    get_settings.cache_clear()
