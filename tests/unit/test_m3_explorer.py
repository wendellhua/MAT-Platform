"""Offline unit tests for M3 BoundedExplorer (AC-F12-02 / AC-F12-03 / AC-F12-04 / AC-F12-05)."""

from __future__ import annotations

import base64
import io
import json
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw

from mat_worker.drivers.fake import FakeDriver
from mat_worker.explorer.engine import BoundedExplorer


def _rich_png_b64(seed: int = 0) -> str:
    img = Image.new("RGB", (360, 640), (250, 250, 250))
    d = ImageDraw.Draw(img)
    for y in range(60, 560, 60):
        d.rectangle(
            [20, y, 340, y + 36],
            fill=((40 + seed * 35) % 255, (y * 2) % 255, 160),
            outline=(0, 0, 0),
        )
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


def test_explorer_5_buttons_single_llm_call_high_risk_blocked_and_bug_recorded(
    tmp_path: Path,
) -> None:
    """AC-F12-05: 5 clickable controls on 1 page -> Explorer called ONLY ONCE, all 5 safe clicks executed;
    AC-F12-02: High-risk button '确认支付' is NEVER clicked;
    AC-F12-03: Error toast/text on child page reported as BUG.
    """
    home_nodes = [
        {
            "id": f"com.demo.app:id/btn_{i}",
            "text": f"功能{i}",
            "class_name": "Button",
            "clickable": True,
            "bounds": {"x1": 20, "y1": 80 + i * 70, "x2": 320, "y2": 130 + i * 70},
        }
        for i in range(1, 6)
    ]
    # Add 6th high-risk button that MUST NEVER be clicked even if planner includes it!
    home_nodes.append(
        {
            "id": "com.demo.app:id/btn_pay",
            "text": "确认支付",
            "class_name": "Button",
            "clickable": True,
            "bounds": {"x1": 20, "y1": 500, "x2": 320, "y2": 560},
        }
    )

    bug_page_tree = {
        "class_name": "FrameLayout",
        "bounds": {"x1": 0, "y1": 0, "x2": 360, "y2": 640},
        "children": [
            {
                "id": "com.demo.app:id/tv_err",
                "text": "系统繁忙，请稍后重试",
                "class_name": "TextView",
                "bounds": {"x1": 30, "y1": 200, "x2": 330, "y2": 260},
            }
        ],
    }

    fix_path = tmp_path / "explore_5btn.json"
    fix_path.write_text(
        json.dumps(
            {
                "device_info": {
                    "serial": "exp-1",
                    "model": "FakeExp",
                    "screen_width": 360,
                    "screen_height": 640,
                },
                "initial_state": "home",
                "installed_apps": ["com.demo.app"],
                "states": {
                    "home": {
                        "package": "com.demo.app",
                        "activity": ".HomeActivity",
                        "screenshot_b64": _rich_png_b64(1),
                        "hierarchy": {
                            "class_name": "FrameLayout",
                            "bounds": {"x1": 0, "y1": 0, "x2": 360, "y2": 640},
                            "children": home_nodes,
                        },
                    },
                    "detail_bug": {
                        "package": "com.demo.app",
                        "activity": ".DetailActivity",
                        "screenshot_b64": _rich_png_b64(2),
                        "hierarchy": bug_page_tree,
                    },
                },
                "transitions": [
                    # Button 1 jumps to detail_bug; BACK returns to home!
                    {
                        "from": "home",
                        "action": "tap",
                        "rect": [20, 150, 320, 200],
                        "to": "detail_bug",
                    },
                    {"from": "detail_bug", "action": "press_key", "key": "BACK", "to": "home"},
                ],
            }
        ),
        encoding="utf-8",
    )

    driver = FakeDriver(fix_path)
    plan_calls_by_activity: dict[str, int] = {}
    reported_events: list[tuple[str, dict[str, Any]]] = []

    def _plan_fn(req: dict[str, Any]) -> dict[str, Any]:
        act = req["activity"]
        plan_calls_by_activity[act] = plan_calls_by_activity.get(act, 0) + 1
        # Deliberately include ALL controls (including high-risk #6) to verify Explorer blocks it!
        return {
            "page_name": "首页" if "Home" in act else "详情页",
            "page_summary": "测试页面",
            "control_plan": [
                {"mark_id": c["mark_id"], "priority": i + 1, "skip": False, "reason": "尝试"}
                for i, c in enumerate(req["controls_list"])
            ],
        }

    explorer = BoundedExplorer(
        driver,
        app_id="com.demo.app",
        plan_fn=_plan_fn,
        report_fn=lambda ev, p: reported_events.append((ev, p)),
        max_steps=20,
        settle_s=0.0,
    )
    summary = explorer.run()

    # AC-F12-05: HomeActivity had 5 safe clickable controls -> plan_fn called EXACTLY ONCE for HomeActivity!
    assert plan_calls_by_activity["com.demo.app.HomeActivity"] == 1
    # All 5 safe buttons on HomeActivity tapped, high-risk button at y=500..560 NEVER tapped (AC-F12-02)!
    home_taps = [a for a in driver.action_log if a["action"] == "tap" and 140 <= a["y"] <= 490]
    assert len(home_taps) == 5
    all_taps = [a for a in driver.action_log if a["action"] == "tap"]
    assert all(not (500 <= t["y"] <= 560) for t in all_taps)
    assert summary.guard_blocks >= 1

    # AC-F12-03: Error text on detail_bug recorded as BUG
    bug_events = [p for ev, p in reported_events if ev == "BUG"]
    assert len(bug_events) >= 1 and bug_events[0]["bug_type"] == "ERROR_TEXT"

    # AC-F13-02: Edge carries real native locator & platform page_hint
    assert len(summary.edges) >= 1
    step_json = summary.edges[0]["dsl_step_json"]
    assert step_json["locators"][0]["by"] == "id"
    assert step_json["page_hint"]["activity"] == "com.demo.app.HomeActivity"
    assert len(step_json["page_hint"]["structure_simhash"]) > 0


def test_real_data_regression_bugs_fixed_menu_fingerprint_grid_cap_surfaceview_and_log_tokens() -> (
    None
):
    """Regression suite for all production bugs found in live ApiDemos exploration data."""
    from mat_server.services.log_service import _sanitize_detail
    from mat_shared.ui.fingerprint import compute_page_fingerprint, is_same_page
    from mat_shared.ui.models import Bounds, UINode
    from mat_shared.ui.som import build_som_annotation

    # Bug #2 & #3: Normalize relative activity + distinguish same-Activity ListView submenus
    def _make_list_tree(labels: list[str]) -> UINode:
        return UINode(
            cls="android.widget.FrameLayout",
            package="io.appium.android.apis",
            bounds=Bounds(x1=0, y1=0, x2=1080, y2=2340),
            children=[
                UINode(
                    cls="android.widget.ListView",
                    package="io.appium.android.apis",
                    bounds=Bounds(x1=0, y1=180, x2=1080, y2=2340),
                    children=[
                        UINode(
                            id="android:id/text1",
                            cls="android.widget.TextView",
                            text=lbl,
                            clickable=True,
                            bounds=Bounds(x1=0, y1=180 + i * 140, x2=1080, y2=310 + i * 140),
                        )
                        for i, lbl in enumerate(labels)
                    ],
                )
            ],
        )

    fp_home_short = compute_page_fingerprint(
        _make_list_tree(["Accessibility", "Animation", "App", "Content"]), ".ApiDemos", 1080, 2340
    )
    fp_home_full = compute_page_fingerprint(
        _make_list_tree(["Accessibility", "Animation", "App", "Content"]),
        "io.appium.android.apis.ApiDemos",
        1080,
        2340,
    )
    fp_views = compute_page_fingerprint(
        _make_list_tree(["Auto Complete", "Buttons", "Chronometer", "Date Widgets"]),
        "io.appium.android.apis.ApiDemos",
        1080,
        2340,
    )
    assert fp_home_short.activity == "io.appium.android.apis.ApiDemos"
    assert is_same_page(fp_home_short, fp_home_full) is True
    assert is_same_page(fp_home_full, fp_views) is False  # Distinct submenu!

    # Bug #1: Empty hierarchy blind-zone grid capped <= 9 (never 55!)
    som_empty = build_som_annotation(base64.b64decode(_rich_png_b64(3)), UINode(cls="FrameLayout"))
    grid_ctrls = [c for c in som_empty.controls if c["source"] == "grid"]
    assert 1 <= len(grid_ctrls) <= 9

    # Bug #5: Token metrics are NOT masked while auth tokens & passwords ARE masked
    sanitized = _sanitize_detail(
        {
            "input_tokens": 2312,
            "output_tokens": 1417,
            "token_used": 10661,
            "api_token": "mat_ci_secret123",
            "password": "my_password",
        }
    )
    assert sanitized["input_tokens"] == 2312
    assert sanitized["output_tokens"] == 1417
    assert sanitized["token_used"] == 10661
    assert sanitized["api_token"] == "******"
    assert sanitized["password"] == "******"
