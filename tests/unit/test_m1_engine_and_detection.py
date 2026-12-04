"""Offline unit tests for M1 DSL validation, CaseExecutor, PhasedLocator, VisionExecutor, and L1 Detection (F05/F06/F07)."""

from __future__ import annotations

import base64
import io
import json
import threading
import time
from pathlib import Path
from typing import Any

import yaml
from PIL import Image, ImageDraw

from mat_shared.detection.l1 import (
    analyze_blank_screen,
    compute_bug_fingerprint,
    default_bug_severity,
    detect_error_texts,
    parse_logcat_events,
)
from mat_shared.dsl.models import MobileDSLCase, export_dsl_schema
from mat_shared.dsl.validator import validate_dsl
from mat_shared.dsl.vars import VariableContext, mask_sensitive, render_text
from mat_shared.rules.install_errors import map_install_error
from mat_shared.rules.scoring import compute_quality_metrics
from mat_shared.ui.models import Bounds, UINode
from mat_worker.drivers.fake import FakeDriver
from mat_worker.executor.engine import CaseExecutor
from mat_worker.vision.executor import OCRBox, VisionExecutor


def _make_png_b64(
    width: int = 360, height: int = 640, *, rich: bool = True, chrome_only: bool = False
) -> str:
    img = Image.new("RGB", (width, height), (255, 255, 255))
    draw = ImageDraw.Draw(img)
    if chrome_only:
        draw.rectangle([0, 0, width, int(height * 0.10)], fill=(20, 40, 80))
        draw.rectangle([0, int(height * 0.90), width, height], fill=(30, 30, 30))
    elif rich:
        for y in range(60, height - 60, 40):
            draw.rectangle(
                [20, y, width - 20, y + 24], fill=(40, (y * 3) % 255, 160), outline=(0, 0, 0)
            )
            draw.line([20, y, width - 20, y + 24], fill=(220, 40, 40), width=2)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


def _write_fixture(
    tmp_path: Path, states: dict[str, Any], transitions: list[dict[str, Any]], initial: str
) -> Path:
    fp = tmp_path / "fixture.json"
    fp.write_text(
        json.dumps(
            {
                "device_info": {
                    "serial": "fake-01",
                    "model": "FakePhone",
                    "os_version": "13",
                    "screen_width": 360,
                    "screen_height": 640,
                },
                "initial_state": initial,
                "installed_apps": ["com.demo.app"],
                "states": states,
                "transitions": transitions,
            }
        ),
        encoding="utf-8",
    )
    return fp


# ---- F05: DSL Validator & Variables ----


def test_dsl_validator_line_errors_and_schema() -> None:
    schema = export_dsl_schema()
    assert "properties" in schema and "steps" in schema["properties"]

    # 1. Invalid YAML syntax reports exact line
    r_bad = validate_dsl(
        yaml_text="dsl_version: '1.0'\ncase_id: c1\ntitle: bad\nsteps: [unclosed\n"
    )
    assert (
        not r_bad.valid
        and r_bad.errors[0].code == "YAML_SYNTAX_ERROR"
        and (r_bad.errors[0].line or 0) >= 1
    )

    # 2. Duplicate step IDs + undefined variable + WAIT warning + cyclic CALL_CASE + missing image asset
    yml = """
dsl_version: "1.0"
case_id: case_a
title: 校验用例
app_id: com.demo.app
steps:
  - id: s1
    action: INPUT_TEXT
    desc: 输入未定义变量
    locators: [{by: id, value: et_user}]
    text: "{{missing_var}}"
  - id: s1
    action: WAIT
    desc: 固定等待
    duration_ms: 1000
  - id: s3
    action: CALL_CASE
    desc: 循环引用
    case_ref: case_b
  - id: s4
    action: TAP
    desc: 缺失切片
    locators: [{by: image, value: "missing_crop.webp"}]
"""
    res = validate_dsl(
        yaml_text=yml,
        known_case_refs={"case_a": ["case_b"], "case_b": ["case_a"]},
        available_assets={"other.webp"},
    )
    assert not res.valid
    codes = {e.code for e in res.errors}
    assert "DUPLICATE_STEP_ID" in codes
    assert "UNDEFINED_VARIABLE" in codes
    assert "CALL_CASE_CYCLE" in codes
    assert "MISSING_ASSET" in codes
    assert any(w.code == "WAIT_WARNING" for w in res.warnings)


def test_variable_priority_and_secret_masking() -> None:
    ctx = VariableContext(
        suite_vars={"kw": "suite_v", "only_suite": "s"},
        case_vars={"kw": "case_v"},
        dataset_row={"kw": "row_v"},
        env_credential={"whitelist_account": "13900001111", "fixed_captcha": "998877"},
        runtime_vars={"kw": "runtime_v"},
        accounts={
            "vip": {
                "username": "u_vip",
                "password": "SuperSecretPassword!",
                "extra": {"pin": "4321"},
            }
        },
        account_pools={"buyer": {"username": "pool_u", "password": "PoolSecret!"}},
    )
    rendered, missing = render_text(
        "k={{kw}} s={{only_suite}} u={{account.vip.username}} p={{account.vip.password}} "
        "c={{env.fixed_captcha}} pool={{account_pool.buyer.username}} pin={{account.vip.extra.pin}}",
        ctx,
    )
    assert not missing
    assert (
        rendered == "k=runtime_v s=s u=u_vip p=SuperSecretPassword! c=998877 pool=pool_u pin=4321"
    )
    masked = mask_sensitive("failed with SuperSecretPassword! and 998877", ctx.secrets_to_mask)
    assert "SuperSecretPassword!" not in masked and "998877" not in masked and "******" in masked


# ---- F06: Execution Engine, PhasedLocator & VisionExecutor ----


def test_engine_all_core_actions_teardown_and_zero_llm(tmp_path: Path) -> None:
    rich_b64 = _make_png_b64(rich=True)
    home_tree = {
        "class_name": "FrameLayout",
        "bounds": {"x1": 0, "y1": 0, "x2": 360, "y2": 640},
        "children": [
            {
                "id": "com.demo.app:id/btn_login",
                "text": "立即登录",
                "class_name": "Button",
                "clickable": True,
                "bounds": {"x1": 40, "y1": 200, "x2": 320, "y2": 260},
            },
            {
                "id": "com.demo.app:id/et_search",
                "text": "",
                "class_name": "EditText",
                "bounds": {"x1": 40, "y1": 100, "x2": 320, "y2": 150},
            },
            {
                "id": "com.demo.app:id/tv_order",
                "text": "订单号: ORD-2026001",
                "class_name": "TextView",
                "bounds": {"x1": 40, "y1": 300, "x2": 320, "y2": 340},
            },
        ],
    }
    detail_tree = {
        "class_name": "FrameLayout",
        "bounds": {"x1": 0, "y1": 0, "x2": 360, "y2": 640},
        "children": [
            {
                "id": "com.demo.app:id/tv_welcome",
                "text": "欢迎回来 ORD-2026001",
                "class_name": "TextView",
                "bounds": {"x1": 40, "y1": 160, "x2": 320, "y2": 210},
            }
        ],
    }
    fp = _write_fixture(
        tmp_path,
        states={
            "home": {
                "package": "com.demo.app",
                "activity": ".HomeActivity",
                "screenshot_b64": rich_b64,
                "hierarchy": home_tree,
            },
            "detail": {
                "package": "com.demo.app",
                "activity": ".DetailActivity",
                "screenshot_b64": rich_b64,
                "hierarchy": detail_tree,
            },
        },
        transitions=[
            {"from": "home", "action": "tap", "rect": [40, 200, 320, 260], "to": "detail"}
        ],
        initial="home",
    )
    driver = FakeDriver(fp)
    driver.set_fast_ime()

    sub_case = MobileDSLCase.model_validate(
        {
            "case_id": "sub_swipe",
            "title": "子流程滑动",
            "app_id": "com.demo.app",
            "steps": [{"id": "sub1", "action": "SWIPE", "desc": "上滑", "direction": "UP"}],
        }
    )

    dsl = MobileDSLCase.model_validate(
        yaml.safe_load(
            """
dsl_version: "1.0"
case_id: full_regression_01
title: 完整确定性回归
app_id: com.demo.app
setup:
  - id: pre1
    action: LAUNCH_APP
    desc: 启动应用
    clear_data: true
steps:
  - id: s1
    action: INPUT_TEXT
    desc: 输入关键词
    locators: [{by: id, value: "com.demo.app:id/et_search"}]
    text: "手机"
    submit: true
  - id: s1b
    action: CLEAR_TEXT
    desc: 清空输入框
    locators: [{by: id, value: "com.demo.app:id/et_search"}]
  - id: s2
    action: EXTRACT_TEXT
    desc: 提取订单号
    locators: [{by: id, value: "com.demo.app:id/tv_order"}]
    pattern: "ORD-\\\\d+"
    save_as: order_no
  - id: s2b
    action: DOUBLE_TAP
    desc: 双击文本
    locators: [{by: id, value: "com.demo.app:id/tv_order"}]
  - id: s2c
    action: LONG_PRESS
    desc: 长按文本
    locators: [{by: id, value: "com.demo.app:id/tv_order"}]
    duration_ms: 500
  - id: s3
    action: TAP_IF_EXISTS
    desc: 可选横幅不存在不报错
    locators: [{by: text, value: "不存在横幅"}]
    timeout_ms: 200
  - id: s3b
    action: WAIT_FOR
    desc: 等待登录按钮出现
    locators: [{by: text, value: "立即登录"}]
    timeout_ms: 1000
  - id: s3c
    action: ASSERT_EXISTS
    desc: 断言登录按钮存在
    locators: [{by: text_contains, value: "登录"}]
  - id: s3d
    action: ASSERT_NOT_EXISTS
    desc: 断言错误按钮不存在
    locators: [{by: text, value: "不存在元素"}]
    timeout_ms: 150
  - id: s4
    action: TAP
    desc: 点击登录
    locators: [{by: id, value: "com.demo.app:id/btn_login"}]
  - id: s4b
    action: WAIT_GONE
    desc: 等待旧按钮消失
    locators: [{by: id, value: "com.demo.app:id/btn_login"}]
    timeout_ms: 1000
  - id: s5
    action: ASSERT_PAGE
    desc: 校验进入详情页
    activity: ".DetailActivity"
  - id: s6
    action: ASSERT_TEXT
    desc: 校验提取变量回显
    locators: [{by: id, value: "com.demo.app:id/tv_welcome"}]
    expect: {mode: contains, value: "{{order_no}}"}
  - id: s7
    action: CALL_CASE
    desc: 调用子用例
    case_ref: sub_swipe
  - id: s8
    action: SCROLL_TO_FIND
    desc: 滚动查找欢迎文本
    locators: [{by: id, value: "com.demo.app:id/tv_welcome"}]
    max_swipes: 2
  - id: s9
    action: PRESS_KEY
    desc: 按返回键
    key: BACK
  - id: s10
    action: OPEN_DEEPLINK
    desc: 打开合法 HTTPS DeepLink
    uri: "https://demo.example.com/order/1"
teardown:
  - id: td1
    action: STOP_APP
    desc: 停止应用
"""
        )
    )
    executor = CaseExecutor(
        driver,
        VisionExecutor(max_concurrency=2),
        subcase_resolver=lambda ref: sub_case if ref == "sub_swipe" else None,
        after_action_wait_s=0.0,
        blank_confirm_delay_s=0.0,
        poll_interval_s=0.05,
    )
    ctx = VariableContext()
    res = executor.execute_case(dsl, ctx)

    assert res.status == "PASSED"
    assert ctx.runtime_vars["order_no"] == "ORD-2026001"
    assert driver.current_ime() == "com.fake/.DefaultIME"  # FR-F06-08 restore_ime verified
    assert res.hierarchy_archive_zip is not None  # FR-F06-03 single zip per case_run
    assert any(a["action"] == "stop" for a in driver.action_log)  # teardown executed

    # Undeclared custom scheme in OPEN_DEEPLINK must be rejected (FR-F06-08)
    bad_dl = MobileDSLCase.model_validate(
        {
            "case_id": "bad_deeplink",
            "title": "非法scheme",
            "app_id": "com.demo.app",
            "steps": [
                {"id": "dl1", "action": "OPEN_DEEPLINK", "desc": "非法", "uri": "evilscheme://hack"}
            ],
        }
    )
    bad_res = executor.execute_case(bad_dl, VariableContext())
    assert bad_res.status == "FAILED" and "scheme" in bad_res.conclusion


def test_popup_dismissed_by_rules_still_passes_and_locator_failure_records_attempts(
    tmp_path: Path,
) -> None:
    """AC-F06-03 & AC-F06-02: popup handled via rule library -> PASSED; missing element -> FAILED with attempts."""
    rich_b64 = _make_png_b64(rich=True)
    popup_tree = {
        "class_name": "FrameLayout",
        "bounds": {"x1": 0, "y1": 0, "x2": 360, "y2": 640},
        "children": [
            {
                "id": "com.demo.app:id/btn_agree",
                "text": "同意并继续",
                "class_name": "Button",
                "clickable": True,
                "bounds": {"x1": 80, "y1": 400, "x2": 280, "y2": 450},
            }
        ],
    }
    main_tree = {
        "class_name": "FrameLayout",
        "bounds": {"x1": 0, "y1": 0, "x2": 360, "y2": 640},
        "children": [
            {
                "id": "com.demo.app:id/btn_buy",
                "text": "立即购买",
                "class_name": "Button",
                "clickable": True,
                "bounds": {"x1": 80, "y1": 500, "x2": 280, "y2": 560},
            }
        ],
    }
    fp = _write_fixture(
        tmp_path,
        states={
            "popup": {
                "package": "com.demo.app",
                "activity": ".Main",
                "screenshot_b64": rich_b64,
                "hierarchy": popup_tree,
            },
            "main": {
                "package": "com.demo.app",
                "activity": ".Main",
                "screenshot_b64": rich_b64,
                "hierarchy": main_tree,
            },
        },
        transitions=[{"from": "popup", "action": "tap", "rect": [80, 400, 280, 450], "to": "main"}],
        initial="popup",
    )
    driver = FakeDriver(fp)
    dsl_ok = MobileDSLCase.model_validate(
        {
            "case_id": "popup_case",
            "title": "弹窗自动消解",
            "app_id": "com.demo.app",
            "steps": [
                {
                    "id": "s1",
                    "action": "TAP",
                    "desc": "点击购买",
                    "locators": [{"by": "id", "value": "com.demo.app:id/btn_buy"}],
                    "timeout_ms": 2000,
                }
            ],
        }
    )
    executor = CaseExecutor(
        driver, VisionExecutor(max_concurrency=2), after_action_wait_s=0.0, poll_interval_s=0.05
    )
    res_ok = executor.execute_case(dsl_ok, VariableContext())
    assert res_ok.status == "PASSED"
    assert any("规则库处理弹窗" in w for w in res_ok.steps[0].warnings)

    # Tier 2 OCR fallback & Tier 4 coordinate fallback
    ocr_vision = VisionExecutor(
        max_concurrency=2,
        ocr_backend=lambda _b: [OCRBox(text="立即购买", center=(180, 530), confidence=0.95)],
    )
    exec_ocr = CaseExecutor(driver, ocr_vision, after_action_wait_s=0.0, poll_interval_s=0.05)
    dsl_ocr = MobileDSLCase.model_validate(
        {
            "case_id": "ocr_case",
            "title": "OCR 兜底定位",
            "app_id": "com.demo.app",
            "steps": [
                {
                    "id": "s_ocr",
                    "action": "TAP",
                    "desc": "通过OCR点击",
                    "locators": [
                        {"by": "id", "value": "com.demo.app:id/old_id"},
                        {"by": "ocr_text", "value": "立即购买"},
                    ],
                    "timeout_ms": 150,
                }
            ],
        }
    )
    res_ocr = exec_ocr.execute_case(dsl_ocr, VariableContext())
    assert res_ocr.status == "PASSED" and res_ocr.steps[0].locator_tier == "TIER2"

    # AC-F06-02: Failed alt_ids records full locator attempts
    dsl_fail = MobileDSLCase.model_validate(
        {
            "case_id": "drift_case",
            "title": "定位漂移",
            "app_id": "com.demo.app",
            "steps": [
                {
                    "id": "s_miss",
                    "action": "TAP",
                    "desc": "找不存在按钮",
                    "locators": [{"by": "id", "value": "com.demo.app:id/missing_btn"}],
                    "timeout_ms": 150,
                }
            ],
        }
    )
    res_fail = executor.execute_case(dsl_fail, VariableContext())
    assert res_fail.status == "FAILED"
    assert len(res_fail.steps[0].locator_attempts) >= 2


def test_cancel_event_marks_skipped_and_runs_teardown(tmp_path: Path) -> None:
    """Q3: Cancel mid-run returns SKIPPED (never FAILED) and still executes teardown."""
    rich_b64 = _make_png_b64(rich=True)
    fp = _write_fixture(
        tmp_path,
        states={
            "home": {
                "package": "com.demo.app",
                "activity": ".Main",
                "screenshot_b64": rich_b64,
                "hierarchy": {
                    "class_name": "FrameLayout",
                    "bounds": {"x1": 0, "y1": 0, "x2": 360, "y2": 640},
                },
            }
        },
        transitions=[],
        initial="home",
    )
    driver = FakeDriver(fp)
    cancel_ev = threading.Event()
    dsl = MobileDSLCase.model_validate(
        {
            "case_id": "cancel_case",
            "title": "中途取消",
            "app_id": "com.demo.app",
            "steps": [
                {"id": "s1", "action": "WAIT", "desc": "步骤1", "duration_ms": 50},
                {"id": "s2", "action": "WAIT", "desc": "步骤2", "duration_ms": 50},
            ],
            "teardown": [{"id": "td", "action": "STOP_APP", "desc": "清理"}],
        }
    )

    def _cancel_after_s1(_rec: Any) -> str:
        cancel_ev.set()
        return ""

    executor = CaseExecutor(
        driver,
        VisionExecutor(max_concurrency=2),
        on_step_done=_cancel_after_s1,
        after_action_wait_s=0.0,
    )
    res = executor.execute_case(dsl, VariableContext(), cancel_event=cancel_ev)
    assert res.status == "SKIPPED"
    assert res.cancelled_at_step_id == "s1"
    assert any(a["action"] == "stop" for a in driver.action_log)


def test_vision_executor_concurrency_limit_and_template_match() -> None:
    """AC-F06-05: 4 concurrent OCR threads must never exceed max_concurrency=2."""

    def _slow_ocr(_img: bytes) -> list[OCRBox]:
        time.sleep(0.08)
        return [OCRBox(text="提交订单", center=(180, 320), confidence=0.96)]

    vision = VisionExecutor(max_concurrency=2, ocr_backend=_slow_ocr)
    results: list[Any] = []

    def _worker() -> None:
        results.append(vision.find_ocr_text(b"fake", "提交订单"))

    threads = [threading.Thread(target=_worker) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert len(results) == 4 and all(r.found for r in results)
    assert vision.max_observed_concurrency <= 2
    assert any(r.queue_ms >= 50 for r in results)

    # Multi-scale OpenCV template match
    screen = Image.new("RGB", (300, 400), (240, 240, 240))
    d = ImageDraw.Draw(screen)
    d.rectangle([100, 150, 160, 210], fill=(20, 120, 200), outline=(0, 0, 0), width=3)
    d.line([100, 150, 160, 210], fill=(255, 255, 0), width=4)
    scr_buf = io.BytesIO()
    screen.save(scr_buf, format="PNG")
    tpl_buf = io.BytesIO()
    screen.crop((100, 150, 160, 210)).save(tpl_buf, format="PNG")

    m = vision.match_template(scr_buf.getvalue(), tpl_buf.getvalue(), hint_point=(130, 180))
    assert m.found and m.point is not None and abs(m.point[0] - 130) <= 5


# ---- F07: L1 Local Detection & Scoring ----


def test_l1_detection_all_signals_and_no_false_positive_on_price() -> None:
    """AC-F07-01 & AC-F07-02: Crash, ANR, Native Crash, Content-ROI Blank Screen, Error Text without ¥500 false positive."""
    chrome_blank_png = base64.b64decode(_make_png_b64(rich=False, chrome_only=True))
    res_blank = analyze_blank_screen(chrome_blank_png)
    assert res_blank["signal"] == "BLANK_SCREEN"

    rich_png = base64.b64decode(_make_png_b64(rich=True))
    assert analyze_blank_screen(rich_png)["signal"] is None

    price_tree = UINode(
        class_name="FrameLayout",
        bounds=Bounds(x1=0, y1=0, x2=360, y2=640),
        children=[
            UINode(text="¥500", bounds=Bounds(x1=10, y1=100, x2=100, y2=130)),
            UINode(text="共有 500 件商品", bounds=Bounds(x1=10, y1=140, x2=200, y2=170)),
        ],
    )
    assert detect_error_texts(price_tree) == []

    err_tree = UINode(
        class_name="FrameLayout",
        bounds=Bounds(x1=0, y1=0, x2=360, y2=640),
        children=[
            UINode(text="服务异常，请稍后重试", bounds=Bounds(x1=10, y1=100, x2=240, y2=130)),
            UINode(text="HTTP 502 错误", bounds=Bounds(x1=10, y1=140, x2=200, y2=170)),
            UINode(text="null", bounds=Bounds(x1=10, y1=180, x2=80, y2=210)),
        ],
    )
    hits = detect_error_texts(err_tree)
    assert len(hits) == 3

    log_lines = [
        "12-01 10:00:01.100 E/AndroidRuntime(1234): FATAL EXCEPTION: main",
        "12-01 10:00:01.101 E/AndroidRuntime(1234): Process: com.demo.app, PID: 1234",
        "12-01 10:00:01.102 E/AndroidRuntime(1234): java.lang.NullPointerException: boom",
        "12-01 10:00:01.103 E/AndroidRuntime(1234):     at com.demo.app.PayActivity.pay(PayActivity.java:42)",
        "12-01 10:00:05.000 E/ActivityManager(500): ANR in com.demo.app (com.demo.app/.HomeActivity)",
        "12-01 10:00:09.000 F/DEBUG(999): *** *** *** *** *** *** *** *** *** *** *** *** *** *** *** ***",
        "12-01 10:00:09.001 F/DEBUG(999): pid: 2222, tid: 2222 >>> com.demo.app <<<",
        "12-01 10:00:09.002 F/DEBUG(999): signal 11 (SIGSEGV), code 1 (SEGV_MAPERR)",
    ]
    evs = parse_logcat_events(log_lines, "com.demo.app")
    ev_types = {e.event_type for e in evs}
    assert {"CRASH", "ANR", "NATIVE_CRASH"}.issubset(ev_types)
    assert default_bug_severity("NATIVE_CRASH") == "P0"
    assert compute_bug_fingerprint(
        "CRASH", ".PayActivity|abc", "at com.demo.app.PayActivity.pay"
    ).startswith("CRASH|.PayActivity|abc|")


def test_scoring_and_install_error_mapping() -> None:
    case_runs = (
        [{"status": "PASSED", "priority": "P1"} for _ in range(9)]
        + [{"status": "FAILED", "priority": "P1"}]
        + [{"status": "SKIPPED", "priority": "P1"} for _ in range(2)]
    )
    m_high = compute_quality_metrics(case_runs, [{"severity": "P0"}])
    assert m_high.risk_level == "HIGH"
    assert m_high.pass_rate == 0.9  # SKIPPED excluded from effective denominator!
    assert m_high.score == 75  # 90 - 15
    code, zh = map_install_error("Failure [INSTALL_FAILED_NO_MATCHING_ABIS]")
    assert code == "INSTALL_FAILED_NO_MATCHING_ABIS" and "CPU 架构不匹配" in zh

    # MEDIUM and LOW risk levels + attribution rules
    from mat_shared.rules.scoring import attribute_failure_by_rule

    m_med = compute_quality_metrics(
        [{"status": "PASSED", "priority": "P1"} for _ in range(9)]
        + [{"status": "HEALED_PASS", "priority": "P1", "review_status": "PENDING"}],
        [],
    )
    assert m_med.risk_level == "MEDIUM"

    m_low = compute_quality_metrics(
        [{"status": "PASSED", "priority": "P1"} for _ in range(10)],
        [],
    )
    assert m_low.risk_level == "LOW" and m_low.score == 100

    assert attribute_failure_by_rule(["CRASH"])[0] == "PRODUCT_BUG"
    assert attribute_failure_by_rule([], "UNDEFINED_VARIABLE")[0] == "SCRIPT_OUTDATED"
    assert attribute_failure_by_rule([], "HTTP_HOOK_FAILED")[0] == "DATA_ISSUE"
    assert attribute_failure_by_rule([], "INSTALL_FAILED")[0] == "ENV_ISSUE"
    assert (
        attribute_failure_by_rule([], "PAGE_MISMATCH", same_page_as_prev=False)[0]
        == "SCRIPT_OUTDATED"
    )
    assert attribute_failure_by_rule([], "PAGE_MISMATCH", same_page_as_prev=True)[0] == "UNKNOWN"


def test_engine_extended_branches_tier3_tier4_httphook_l1_and_setup_block(
    tmp_path: Path, monkeypatch: Any
) -> None:
    """Covers RESTART_APP, HTTP_HOOK, Tier 3 template + Tier 4 point fallback, desc/xpath, LONG_LOADING, BLANK_SCREEN, CRASH, setup BLOCKED."""
    rich_b64 = _make_png_b64(rich=True)
    blank_b64 = _make_png_b64(rich=False, chrome_only=True)

    # Create a small template matching part of rich image
    rich_img = Image.open(io.BytesIO(base64.b64decode(rich_b64)))
    tpl_buf = io.BytesIO()
    rich_img.crop((20, 60, 120, 120)).save(tpl_buf, format="PNG")
    tpl_bytes = tpl_buf.getvalue()

    tree_multi = {
        "class_name": "FrameLayout",
        "bounds": {"x1": 0, "y1": 0, "x2": 360, "y2": 640},
        "children": [
            {
                "id": "com.demo.app:id/dup",
                "text": "相同项",
                "desc": "item_desc",
                "class_name": "TextView",
                "bounds": {"x1": 10, "y1": 100, "x2": 150, "y2": 140},
            },
            {
                "id": "com.demo.app:id/dup",
                "text": "相同项",
                "class_name": "TextView",
                "bounds": {"x1": 10, "y1": 160, "x2": 150, "y2": 200},
            },
            {
                "id": "com.demo.app:id/pb",
                "text": "加载中...",
                "class_name": "android.widget.ProgressBar",
                "bounds": {"x1": 160, "y1": 300, "x2": 200, "y2": 340},
            },
        ],
    }
    fp = _write_fixture(
        tmp_path,
        states={
            "multi": {
                "package": "com.demo.app",
                "activity": ".MultiActivity",
                "screenshot_b64": rich_b64,
                "hierarchy": tree_multi,
            },
            "blank": {
                "package": "com.demo.app",
                "activity": ".BlankActivity",
                "screenshot_b64": blank_b64,
                "hierarchy": {
                    "class_name": "FrameLayout",
                    "bounds": {"x1": 0, "y1": 0, "x2": 360, "y2": 640},
                },
                "pid": None,
            },
        },
        transitions=[],
        initial="multi",
    )
    driver = FakeDriver(fp)

    # Mock httpx.Client for HTTP_HOOK
    class _FakeResp:
        status_code = 200

        def json(self) -> dict[str, Any]:
            return {"data": {"token": "tok_999"}}

    class _FakeClient:
        def __init__(self, **_kw: Any) -> None:
            pass

        def __enter__(self) -> _FakeClient:
            return self

        def __exit__(self, *_a: Any) -> None:
            pass

        def request(self, *_a: Any, **_kw: Any) -> _FakeResp:
            return _FakeResp()

    import mat_worker.executor.engine as eng_mod

    monkeypatch.setattr(eng_mod.httpx, "Client", _FakeClient)

    vision = VisionExecutor(max_concurrency=2)
    executor = CaseExecutor(
        driver,
        vision,
        after_action_wait_s=0.0,
        blank_confirm_delay_s=0.0,
        long_loading_threshold_s=0.01,
        poll_interval_s=0.02,
    )
    executor.locator.template_loader = lambda name: tpl_bytes if name == "card.png" else None

    dsl = MobileDSLCase.model_validate(
        {
            "case_id": "ext_branches",
            "title": "扩展分支覆盖",
            "app_id": "com.demo.app",
            "steps": [
                {"id": "r1", "action": "RESTART_APP", "desc": "重启"},
                {
                    "id": "h1",
                    "action": "HTTP_HOOK",
                    "desc": "拉取Token",
                    "request": {
                        "method": "POST",
                        "url": "https://api.example.com/tok",
                        "json": {"env": "test"},
                    },
                    "expect_status": 200,
                    "extract": "data.token",
                    "save_as": "api_tok",
                },
                {
                    "id": "m1",
                    "action": "TAP",
                    "desc": "多匹配默认取第0个",
                    "locators": [{"by": "id", "value": "com.demo.app:id/dup"}],
                },
                {
                    "id": "m2",
                    "action": "TAP",
                    "desc": "按desc定位",
                    "locators": [{"by": "desc", "value": "item_desc"}],
                },
                {
                    "id": "m3",
                    "action": "TAP",
                    "desc": "按xpath定位",
                    "locators": [{"by": "xpath", "value": "//*[@text='相同项']"}],
                },
                {
                    "id": "t3",
                    "action": "TAP",
                    "desc": "Tier 3 模板匹配",
                    "locators": [
                        {"by": "image", "value": "card.png"},
                        {"by": "point", "value": [0.2, 0.14]},
                    ],
                    "timeout_ms": 100,
                },
                {
                    "id": "t4",
                    "action": "TAP",
                    "desc": "Tier 4 坐标回退",
                    "locators": [
                        {"by": "id", "value": "missing"},
                        {"by": "point", "value": [0.5, 0.5]},
                    ],
                    "allow_coordinate_fallback": True,
                    "timeout_ms": 100,
                },
                {"id": "w_load", "action": "WAIT", "desc": "触发持续加载检测", "duration_ms": 50},
            ],
        }
    )
    ctx = VariableContext()
    res = executor.execute_case(dsl, ctx)
    assert res.status == "PASSED"
    assert ctx.runtime_vars["api_tok"] == "tok_999"
    assert res.steps[5].locator_tier == "TIER3"
    assert res.steps[6].locator_tier == "TIER4"
    assert any(s.get("signal") == "LONG_LOADING" for st in res.steps for s in st.l1_signals)

    # Blank screen + Crash signal stops execution & triggers P0 failure
    driver._current_state = "blank"
    exec_crash = CaseExecutor(
        driver,
        vision,
        logcat_tail_fn=lambda _n: [
            "12-01 10:00:01.000 E/AndroidRuntime(1): FATAL EXCEPTION: main",
            "12-01 10:00:01.001 E/AndroidRuntime(1): Process: com.demo.app, PID: 1",
            "12-01 10:00:01.002 E/AndroidRuntime(1):     at com.demo.app.A.b(A.java:1)",
        ],
        after_action_wait_s=0.0,
        blank_confirm_delay_s=0.0,
    )
    res_crash = exec_crash.execute_case(
        MobileDSLCase.model_validate(
            {
                "case_id": "crash_blank",
                "title": "白屏与崩溃",
                "app_id": "com.demo.app",
                "steps": [{"id": "w1", "action": "WAIT", "desc": "等待", "duration_ms": 50}],
            }
        ),
        VariableContext(),
    )
    assert res_crash.status == "FAILED"
    sigs = {s.get("signal") for s in res_crash.steps[0].l1_signals}
    assert "CRASH" in sigs and "BLANK_SCREEN" in sigs

    # Setup failure -> BLOCKED
    res_blk = executor.execute_case(
        MobileDSLCase.model_validate(
            {
                "case_id": "setup_fail",
                "title": "前置阻断",
                "app_id": "com.demo.app",
                "setup": [
                    {
                        "id": "pre_fail",
                        "action": "TAP",
                        "desc": "前置不存在按钮",
                        "locators": [{"by": "id", "value": "no_such"}],
                        "timeout_ms": 100,
                    }
                ],
                "steps": [{"id": "s1", "action": "WAIT", "desc": "不应执行", "duration_ms": 50}],
            }
        ),
        VariableContext(),
    )
    assert res_blk.status == "BLOCKED"
