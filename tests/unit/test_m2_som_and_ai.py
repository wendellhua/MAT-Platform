"""Offline unit tests for M2 SoM annotation, hybrid blind-zone补盲, coord conversion, RemoteHealer & AI_ASSERT."""

from __future__ import annotations

import base64
import io
import json
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw

from mat_shared.dsl.models import MobileDSLCase
from mat_shared.dsl.vars import VariableContext
from mat_shared.ui.models import Bounds, UINode
from mat_shared.ui.som import (
    build_som_annotation,
    check_page_hint_mismatch,
    convert_bbox_to_orig,
    format_controls_table,
    matches_high_risk_word,
    resize_for_vlm,
)
from mat_worker.drivers.fake import FakeDriver
from mat_worker.executor.engine import CaseExecutor
from mat_worker.executor.healer import RemoteHealer
from mat_worker.vision.executor import VisionExecutor


def _sample_img(w: int = 1080, h: int = 2400) -> bytes:
    img = Image.new("RGB", (w, h), (245, 248, 250))
    d = ImageDraw.Draw(img)
    for y in range(100, h - 100, 120):
        d.rectangle([40, y, w - 40, y + 70], fill=(30, 120, 180), outline=(0, 0, 0), width=2)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_resize_and_all_coord_modes() -> None:
    raw = _sample_img(1080, 2400)
    rz = resize_for_vlm(raw)
    assert min(rz.resized_w, rz.resized_h) <= 720
    assert max(rz.resized_w, rz.resized_h) <= 1600

    b1, c1 = convert_bbox_to_orig(
        [100, 200, 500, 600], "normalized_1000", 1080, 2400, rz.resized_w, rz.resized_h
    )
    assert b1 == [108, 480, 540, 1440] and c1 == (324, 960)

    b2, c2 = convert_bbox_to_orig(
        [0.1, 0.2, 0.5, 0.6], "normalized_1", 1080, 2400, rz.resized_w, rz.resized_h
    )
    assert b2 == [108, 480, 540, 1440] and c2 == (324, 960)

    b3, _ = convert_bbox_to_orig(
        [0, 0, rz.resized_w, rz.resized_h], "pixel_resized", 1080, 2400, rz.resized_w, rz.resized_h
    )
    assert b3 == [0, 0, 1080, 2400]


def test_som_hybrid_webview_blindzone_dedup_and_80_cap() -> None:
    """PRD 6.5: Native dedup <30px, WebView >=30% area OCR+grid补盲, and max 80 marks cap."""
    raw = _sample_img(360, 640)
    root = UINode(
        cls="FrameLayout",
        bounds=Bounds(x1=0, y1=0, x2=360, y2=640),
        children=[
            # Two overlapping nodes within <30px -> keep clickable deeper one
            UINode(
                id="com.app:id/nav_box",
                cls="LinearLayout",
                bounds=Bounds(x1=10, y1=10, x2=110, y2=60),
                clickable=False,
                scrollable=True,
                children=[
                    UINode(
                        id="com.app:id/nav_back",
                        cls="ImageButton",
                        text="返回",
                        bounds=Bounds(x1=15, y1=12, x2=105, y2=58),
                        clickable=True,
                    )
                ],
            ),
            # Large WebView occupying >60% of screen with 0 native children -> blind zone!
            UINode(
                id="com.app:id/web",
                cls="android.webkit.WebView",
                bounds=Bounds(x1=0, y1=80, x2=360, y2=580),
            ),
        ],
    )
    som = build_som_annotation(
        raw,
        root,
        ocr_boxes=[{"text": "立即抢购", "center": [180, 300], "bounds": [120, 280, 240, 320]}],
    )
    sources = {c["source"] for c in som.controls}
    assert {"native", "ocr", "grid"}.issubset(sources)
    assert any(c["text"] == "返回" and c["source"] == "native" for c in som.controls)
    assert any(c["text"] == "立即抢购" and c["source"] == "ocr" for c in som.controls)
    assert "编号 | 类型" in format_controls_table(som.controls)

    # Test 80-mark cap with 120 synthetic nodes
    many_nodes = UINode(
        cls="FrameLayout",
        bounds=Bounds(x1=0, y1=0, x2=1080, y2=2400),
        children=[
            UINode(
                id=f"com.app:id/item_{i}",
                text=f"项{i}",
                clickable=True,
                bounds=Bounds(
                    x1=(i % 5) * 200 + 10,
                    y1=(i // 5) * 90 + 10,
                    x2=(i % 5) * 200 + 180,
                    y2=(i // 5) * 90 + 70,
                ),
            )
            for i in range(120)
        ],
    )
    som_capped = build_som_annotation(_sample_img(1080, 2400), many_nodes, max_marks=80)
    assert len(som_capped.controls) == 80


def test_high_risk_guardrail_and_page_hint_mismatch() -> None:
    assert (
        matches_high_risk_word({"text": "确认支付 ¥99", "desc": "", "id_tail": "btn_ok"})
        == "确认支付"
    )
    assert matches_high_risk_word({"text": "加入购物车", "desc": "", "id_tail": "btn_cart"}) is None

    v_act, _, _ = check_page_hint_mismatch({"activity": ".PayActivity"}, ".HomeActivity", "0000")
    assert v_act == "MISMATCH"
    v_hash, dist, _ = check_page_hint_mismatch(
        {"activity": ".HomeActivity", "structure_simhash": "0000000000000000"},
        ".HomeActivity",
        "000000000000ffff",  # 16 bits different > 10
    )
    assert v_hash == "MISMATCH" and dist == 16


def test_worker_remote_healer_ai_assert_and_page_mismatch_zero_ai(tmp_path: Path) -> None:
    """Verify Worker-side Tier 5 RemoteHealer -> HEALED_PASS, AI_ASSERT pass/fail, and PAGE_MISMATCH skips LLM."""
    raw_b64 = base64.b64encode(_sample_img(360, 640)).decode("ascii")
    fixture_path = tmp_path / "m2_fix.json"
    fixture_path.write_text(
        json.dumps(
            {
                "device_info": {
                    "serial": "f2",
                    "model": "Fake2",
                    "screen_width": 360,
                    "screen_height": 640,
                },
                "initial_state": "s_alt",
                "installed_apps": ["com.demo.app"],
                "states": {
                    "s_alt": {
                        "package": "com.demo.app",
                        "activity": ".SearchActivity",
                        "screenshot_b64": raw_b64,
                        "hierarchy": {
                            "class_name": "FrameLayout",
                            "bounds": {"x1": 0, "y1": 0, "x2": 360, "y2": 640},
                            "children": [
                                {
                                    "id": "com.demo.app:id/btn_search_v2",
                                    "text": "搜一下",
                                    "class_name": "Button",
                                    "clickable": True,
                                    "bounds": {"x1": 40, "y1": 120, "x2": 320, "y2": 180},
                                }
                            ],
                        },
                    },
                    "s_result": {
                        "package": "com.demo.app",
                        "activity": ".ResultActivity",
                        "screenshot_b64": raw_b64,
                        "hierarchy": {
                            "class_name": "FrameLayout",
                            "bounds": {"x1": 0, "y1": 0, "x2": 360, "y2": 640},
                            "children": [
                                {
                                    "id": "com.demo.app:id/tv_res",
                                    "text": "搜索结果：找到 12 件商品",
                                    "class_name": "TextView",
                                    "bounds": {"x1": 40, "y1": 120, "x2": 320, "y2": 180},
                                }
                            ],
                        },
                    },
                },
                "transitions": [
                    {
                        "from": "s_alt",
                        "action": "tap",
                        "rect": [40, 120, 320, 180],
                        "to": "s_result",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    class _StubAIClient:
        def __init__(self) -> None:
            self.heal_calls = 0
            self.assert_calls = 0

        def heal(self, payload: dict[str, Any]) -> dict[str, Any]:
            self.heal_calls += 1
            ctrl = payload["controls_list"][0]
            return {
                "allowed": True,
                "mark_id": ctrl["mark_id"],
                "click_point": ctrl["center"],
                "confidence": 0.91,
                "suggested_locators": [{"by": "id", "value": ctrl["id"]}],
                "suggested_page_hint": {
                    "activity": ".SearchActivity",
                    "structure_simhash": payload["current_simhash"],
                },
                "ai_call_id": "call-heal-1",
            }

        def ai_assert(self, payload: dict[str, Any]) -> dict[str, Any]:
            self.assert_calls += 1
            ok = (
                "12 件商品" in " ".join(payload["visible_texts"])
                and "不存在" not in payload["prompt"]
            )
            return {
                "passed": ok,
                "confidence": 0.92 if ok else 0.3,
                "reason": "校验完成",
                "ai_call_id": f"call-a-{self.assert_calls}",
            }

        def l2_confirm(self, _p: dict[str, Any]) -> dict[str, Any]:
            return {"is_issue": False}

        def l2_popup(self, _p: dict[str, Any]) -> dict[str, Any]:
            return {"is_popup": False}

    ai_stub = _StubAIClient()
    driver = FakeDriver(fixture_path)
    ex = CaseExecutor(
        driver,
        VisionExecutor(max_concurrency=2),
        healer=RemoteHealer(ai_stub),
        ai_client=ai_stub,
        after_action_wait_s=0.0,
        poll_interval_s=0.02,
    )

    # 1. alt_ids heals -> HEALED_PASS + AI_ASSERT passes
    dsl_heal = MobileDSLCase.model_validate(
        {
            "case_id": "heal_demo",
            "title": "自愈与AI断言",
            "app_id": "com.demo.app",
            "steps": [
                {
                    "id": "s1",
                    "action": "TAP",
                    "desc": "点击搜索按钮",
                    "locators": [{"by": "id", "value": "com.demo.app:id/btn_search_old"}],
                    "timeout_ms": 100,
                },
                {
                    "id": "s2",
                    "action": "AI_ASSERT",
                    "desc": "语义断言搜索结果",
                    "prompt": "页面展示 12 件商品",
                },
            ],
        }
    )
    res = ex.execute_case(dsl_heal, VariableContext())
    assert res.status == "HEALED_PASS"
    assert res.steps[0].locator_tier == "TIER5" and res.steps[0].som_image_webp is not None
    assert (
        res.steps[1].ai_assert_result is not None
        and res.steps[1].ai_assert_result["passed"] is True
    )
    assert ai_stub.heal_calls == 1 and ai_stub.assert_calls == 1

    # 2. PAGE_MISMATCH must NOT call ai_stub.heal (AC-F11-05)
    calls_before = ai_stub.heal_calls
    dsl_mismatch = MobileDSLCase.model_validate(
        {
            "case_id": "mismatch_demo",
            "title": "页面偏离拦截自愈",
            "app_id": "com.demo.app",
            "steps": [
                {
                    "id": "s1",
                    "action": "TAP",
                    "desc": "点击不存在页面的按钮",
                    "locators": [{"by": "id", "value": "com.demo.app:id/missing"}],
                    "page_hint": {"activity": ".NonExistentActivity"},
                    "timeout_ms": 100,
                }
            ],
        }
    )
    res_mm = ex.execute_case(dsl_mismatch, VariableContext())
    assert res_mm.status == "FAILED"
    assert ai_stub.heal_calls == calls_before  # 0 heal LLM calls!


def test_l2_unknown_popup_marks_healed_pass_and_first_visit_visual_patrol(tmp_path: Path) -> None:
    """Verify PRD 6.6.4 #1 (L2 unknown popup -> HEALED_PASS) & #4 (first-visit visual patrol once per page)."""
    raw_b64 = base64.b64encode(_sample_img(360, 640)).decode("ascii")
    fix = tmp_path / "l2_popup_patrol.json"
    fix.write_text(
        json.dumps(
            {
                "device_info": {
                    "serial": "f_l2",
                    "model": "FakeL2",
                    "screen_width": 360,
                    "screen_height": 640,
                },
                "initial_state": "popup_unknown",
                "installed_apps": ["com.demo.app"],
                "states": {
                    "popup_unknown": {
                        "package": "com.demo.app",
                        "activity": ".PromoActivity",
                        "screenshot_b64": raw_b64,
                        "hierarchy": {
                            "class_name": "FrameLayout",
                            "bounds": {"x1": 0, "y1": 0, "x2": 360, "y2": 640},
                            "children": [
                                {
                                    "id": "com.demo.app:id/iv_x",
                                    "text": "✕",
                                    "clickable": True,
                                    "bounds": {"x1": 290, "y1": 80, "x2": 340, "y2": 130},
                                }
                            ],
                        },
                    },
                    "clean_home": {
                        "package": "com.demo.app",
                        "activity": ".HomeActivity",
                        "screenshot_b64": raw_b64,
                        "hierarchy": {
                            "class_name": "FrameLayout",
                            "bounds": {"x1": 0, "y1": 0, "x2": 360, "y2": 640},
                            "children": [
                                {
                                    "id": "com.demo.app:id/btn_go",
                                    "text": "去下单",
                                    "clickable": True,
                                    "bounds": {"x1": 40, "y1": 200, "x2": 320, "y2": 260},
                                }
                            ],
                        },
                    },
                },
                "transitions": [
                    {
                        "from": "popup_unknown",
                        "action": "tap",
                        "rect": [290, 80, 340, 130],
                        "to": "clean_home",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    class _L2Stub:
        def __init__(self) -> None:
            self.popup_calls = 0
            self.patrol_calls = 0

        def heal(self, _p: dict[str, Any]) -> dict[str, Any]:
            return {"allowed": False}

        def ai_assert(self, _p: dict[str, Any]) -> dict[str, Any]:
            return {"passed": True, "confidence": 0.9}

        def l2_popup(self, _p: dict[str, Any]) -> dict[str, Any]:
            self.popup_calls += 1
            return {
                "is_popup": True,
                "close_mark_id": 1,
                "click_point": [315, 105],
                "reason": "关闭无文案图标弹窗",
                "ai_call_id": "call-pop-1",
            }

        def l2_confirm(self, p: dict[str, Any]) -> dict[str, Any]:
            if p.get("signal_type") == "VISUAL_PATROL":
                self.patrol_calls += 1
            return {"is_issue": False, "ai_call_id": f"call-vp-{self.patrol_calls}"}

    stub = _L2Stub()
    ex = CaseExecutor(
        FakeDriver(fix),
        VisionExecutor(max_concurrency=2),
        ai_client=stub,
        project_rules={"l2_enabled": True, "visual_patrol_enabled": True},
        after_action_wait_s=0.0,
        poll_interval_s=0.02,
    )
    dsl = MobileDSLCase.model_validate(
        {
            "case_id": "l2_pop_patrol",
            "title": "L2未知弹窗与首次视觉巡检",
            "app_id": "com.demo.app",
            "steps": [
                {
                    "id": "s1",
                    "action": "TAP",
                    "desc": "点击去下单",
                    "locators": [{"by": "id", "value": "com.demo.app:id/btn_go"}],
                    "timeout_ms": 100,
                },
                {"id": "s2", "action": "WAIT", "desc": "停留在同一页", "duration_ms": 50},
            ],
        }
    )
    res = ex.execute_case(dsl, VariableContext())
    assert res.status == "HEALED_PASS"  # PRD 7.1: L2 popup caps status at HEALED_PASS!
    assert stub.popup_calls == 1
    assert stub.patrol_calls == 1  # Same page fingerprint patrolled ONLY ONCE!
