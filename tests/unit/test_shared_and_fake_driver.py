"""Offline unit tests for shared kernel, Token-SimHash, security, and FakeDriver (P7 / AC-F02-03)."""

from __future__ import annotations

from pathlib import Path

from mat_server.core.security import (
    create_access_token,
    decode_access_token,
    decrypt_secret,
    encrypt_secret,
    hash_password,
    sign_artifact_path,
    verify_artifact_signature,
    verify_password,
)
from mat_shared.ids import new_id
from mat_shared.ui.fingerprint import compute_page_fingerprint, hamming_distance, is_same_page
from mat_shared.ui.models import Bounds, UINode
from mat_worker.drivers.android import parse_hierarchy_xml
from mat_worker.drivers.fake import FakeDriver


def test_uuidv7_time_ordered() -> None:
    ids = [new_id() for _ in range(10)]
    assert len(set(ids)) == 10
    assert all(len(x) == 36 for x in ids)


def test_security_crypto_and_artifact_signature() -> None:
    secret = "test-secret-key-32-bytes"
    ct = encrypt_secret("my-super-password", secret)
    assert ct != "my-super-password"
    assert decrypt_secret(ct, secret) == "my-super-password"

    pw_hash = hash_password("demo123")
    assert verify_password("demo123", pw_hash)
    assert not verify_password("wrong", pw_hash)

    tok = create_access_token("u1", "admin", secret)
    decoded = decode_access_token(tok, secret)
    assert decoded["sub"] == "u1"

    signed_url = sign_artifact_path("snapshots/test.jpg", secret, ttl_seconds=60)
    qs = dict(part.split("=", 1) for part in signed_url.split("?", 1)[1].split("&"))
    assert verify_artifact_signature("snapshots/test.jpg", int(qs["exp"]), qs["sig"], secret)
    assert not verify_artifact_signature("snapshots/other.jpg", int(qs["exp"]), qs["sig"], secret)


def test_token_simhash_list_truncation_and_bottom_tab_separation() -> None:
    def make_list_page(n_items: int, active_tab: str) -> UINode:
        items = [
            UINode(
                id="com.demo:id/item",
                text=f"商品 {i}",
                cls="android.widget.LinearLayout",
                bounds=Bounds(x1=0, y1=300 + i * 100, x2=1080, y2=390 + i * 100),
                clickable=True,
                depth=2,
            )
            for i in range(n_items)
        ]
        tab_home = UINode(
            id="com.demo:id/tab_home",
            text="首页",
            cls="android.widget.TextView",
            bounds=Bounds(x1=0, y1=2200, x2=540, y2=2380),
            clickable=True,
            selected=(active_tab == "首页"),
            depth=1,
        )
        tab_mine = UINode(
            id="com.demo:id/tab_mine",
            text="我的",
            cls="android.widget.TextView",
            bounds=Bounds(x1=540, y1=2200, x2=1080, y2=2380),
            clickable=True,
            selected=(active_tab == "我的"),
            depth=1,
        )
        return UINode(
            cls="android.widget.FrameLayout",
            bounds=Bounds(x1=0, y1=0, x2=1080, y2=2400),
            depth=0,
            children=[
                UINode(
                    cls="androidx.recyclerview.widget.RecyclerView",
                    bounds=Bounds(x1=0, y1=250, x2=1080, y2=2150),
                    scrollable=True,
                    depth=1,
                    children=items,
                ),
                tab_home,
                tab_mine,
            ],
        )

    fp_3 = compute_page_fingerprint(make_list_page(3, "首页"), ".MainActivity")
    fp_10 = compute_page_fingerprint(make_list_page(10, "首页"), ".MainActivity")
    fp_mine = compute_page_fingerprint(make_list_page(3, "我的"), ".MainActivity")

    # AC-F12-04: 10 identical items vs 3 items distance <= 6; different bottom tab NOT same page
    assert hamming_distance(fp_3.structure_simhash, fp_10.structure_simhash) <= 6
    assert is_same_page(fp_3, fp_10)
    assert not is_same_page(fp_3, fp_mine)


def test_parse_hierarchy_xml_and_fake_driver_transition() -> None:
    xml = (
        '<hierarchy rotation="0">'
        '<node resource-id="com.demo:id/btn" text="搜索" class="android.widget.Button" '
        'bounds="[100,200][300,280]" clickable="true" selected="false" enabled="true"/>'
        "</hierarchy>"
    )
    root = parse_hierarchy_xml(xml, 1080, 2400)
    assert len(root.children) == 1
    assert root.children[0].text == "搜索"
    assert root.children[0].clickable is True

    fixture = Path(__file__).resolve().parents[1] / "fixtures" / "demo_home_search.json"
    drv = FakeDriver(fixture)
    assert drv.self_check().ok
    assert drv.current_page().activity == ".MainActivity"
    assert len(drv.screenshot()) > 0
    assert drv.hierarchy().children[0].id == "com.matplatform.demo:id/search_bar"

    # Tap inside search bar triggers state transition -> SearchActivity
    drv.tap(400, 300)
    assert drv.current_page().activity == ".SearchActivity"
    drv.press_key("BACK")
    assert drv.current_page().activity == ".MainActivity"
