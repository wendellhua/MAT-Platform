"""Regression tests locking in all P0-1~P0-4, P1-1~P1-2, and P2-1 QA expert upgrades."""

from __future__ import annotations

import base64
import io
import json
from pathlib import Path
from types import SimpleNamespace

from PIL import Image

from mat_server.services.path_coverage import (
    build_deterministic_draft_dsl,
    extract_full_coverage_paths,
)
from mat_server.services.report_service import render_markdown
from mat_shared.detection.l1 import detect_error_texts
from mat_shared.dsl.models import MobileDSLCase
from mat_shared.dsl.vars import VariableContext
from mat_shared.ui.fingerprint import compute_page_fingerprint, is_same_page
from mat_shared.ui.models import Bounds, UINode
from mat_worker.drivers.fake import FakeDriver
from mat_worker.executor.engine import CaseExecutor
from mat_worker.executor.locator import PhasedLocator
from mat_worker.explorer.engine import _build_native_step_from_control
from mat_worker.vision.executor import VisionExecutor


def _make_fake_driver(tmp_path: Path) -> FakeDriver:
    img = Image.new("RGB", (360, 640), (240, 245, 250))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    fp = tmp_path / "dropdown_fixture.json"
    fp.write_text(
        json.dumps(
            {
                "device_info": {
                    "serial": "fake-01",
                    "model": "FakePhone",
                    "brand": "Fake",
                    "os_version": "Android 14",
                    "sdk_int": 34,
                    "screen_width": 1080,
                    "screen_height": 1920,
                    "abi": "arm64-v8a",
                },
                "initial_state": "dlg",
                "states": {
                    "dlg": {
                        "activity": "com.wdio.MainActivity",
                        "package": "com.wdio",
                        "hierarchy": _dropdown_tree().model_dump(),
                        "screenshot_b64": b64,
                    }
                },
                "transitions": [],
            }
        ),
        encoding="utf-8",
    )
    return FakeDriver(fp)


def _dropdown_tree() -> UINode:
    return UINode(
        cls="android.widget.FrameLayout",
        bounds=Bounds(x1=0, y1=0, x2=1080, y2=1920),
        children=[
            UINode(
                cls="android.widget.CheckedTextView",
                id="android:id/text1",
                text="Select an item...",
                clickable=True,
                bounds=Bounds(x1=60, y1=600, x2=1020, y2=720),
            ),
            UINode(
                cls="android.widget.CheckedTextView",
                id="android:id/text1",
                text="webdriver.io is awesome",
                clickable=True,
                bounds=Bounds(x1=60, y1=720, x2=1020, y2=840),
            ),
            UINode(
                cls="android.widget.CheckedTextView",
                id="android:id/text1",
                text="Appium is awesome",
                clickable=True,
                bounds=Bounds(x1=60, y1=840, x2=1020, y2=960),
            ),
        ],
    )


def test_p0_1_launch_app_forces_cold_start_and_no_spurious_no_change(tmp_path: Path):
    driver = _make_fake_driver(tmp_path)
    dsl = MobileDSLCase.model_validate(
        {
            "case_id": "cold_start_01",
            "title": "冷启动隔离验证",
            "app_id": "com.wdio",
            "steps": [{"id": "s1", "action": "LAUNCH_APP", "desc": "冷启动"}],
        }
    )
    executor = CaseExecutor(
        driver,
        VisionExecutor(max_concurrency=1),
        after_action_wait_s=0.0,
        blank_confirm_delay_s=0.0,
    )
    res = executor.execute_case(dsl, VariableContext())
    assert res.status == "PASSED"
    actions = [a["action"] for a in driver.action_log]
    assert actions.index("stop") < actions.index("launch")
    assert all(sig.get("signal") != "NO_CHANGE" for sig in res.steps[0].l1_signals)


def test_p0_2_unique_locator_beats_duplicate_generic_id(tmp_path: Path):
    # 1. Explorer step builder deprioritizes generic/duplicate android:id/text1
    fp = compute_page_fingerprint(_dropdown_tree(), "com.wdio.MainActivity", 1080, 1920)
    ctrl = {
        "source": "native",
        "id": "android:id/text1",
        "text": "webdriver.io is awesome",
        "desc": "",
        "center": [540, 780],
    }
    step_dict = _build_native_step_from_control(
        ctrl, fp, id_counts={"android:id/text1": 3}, target_assert_text="webdriver.io is awesome"
    )
    assert step_dict["locators"][0] == {"by": "text", "value": "webdriver.io is awesome"}
    assert step_dict["target_assert_text"] == "webdriver.io is awesome"

    # 2. Even on legacy cases where duplicate id appears FIRST, PhasedLocator picks unique text match!
    driver = _make_fake_driver(tmp_path)
    loc_engine = PhasedLocator(driver, VisionExecutor(max_concurrency=1), poll_interval_s=0.01)
    dsl = MobileDSLCase.model_validate(
        {
            "case_id": "dropdown_01",
            "title": "下拉精确命中",
            "app_id": "com.wdio",
            "steps": [
                {
                    "id": "s1",
                    "action": "TAP",
                    "desc": "点击第二项",
                    "locators": [
                        {"by": "id", "value": "android:id/text1"},
                        {"by": "text", "value": "webdriver.io is awesome"},
                    ],
                }
            ],
        }
    )
    out = loc_engine.locate(dsl.steps[0], timeout_ms=200)
    assert out.found is True
    assert out.locator_used == "text:webdriver.io is awesome"
    assert out.point == (540, 780)  # Exact 2nd item center, NOT 1st item (540, 660)!
    assert out.warnings == []


def test_p0_4_shared_l2_popup_cache_stops_redundant_vlm_calls(tmp_path: Path):
    driver = _make_fake_driver(tmp_path)
    popup_calls = 0

    def _fake_l2_popup(_shot, _tree, _step_id):
        nonlocal popup_calls
        popup_calls += 1
        return {"is_popup": False}

    shared_cache: set[str] = set()
    dsl = MobileDSLCase.model_validate(
        {
            "case_id": "missing_btn",
            "title": "缺失控件",
            "app_id": "com.wdio",
            "steps": [
                {
                    "id": "s1",
                    "action": "TAP",
                    "desc": "点不存在按钮",
                    "locators": [{"by": "desc", "value": "NonExistentMenu"}],
                }
            ],
        }
    )
    for _ in range(5):
        loc = PhasedLocator(
            driver,
            VisionExecutor(max_concurrency=1),
            poll_interval_s=0.01,
            l2_popup_fn=_fake_l2_popup,
            l2_popup_checked=shared_cache,
        )
        out = loc.locate(dsl.steps[0], timeout_ms=30)
        assert out.found is False

    # Called ONLY ONCE across 5 cases hitting the exact same non-popup screen!
    assert popup_calls == 1


def test_p0_3_and_p1_1_strong_assertions_prefix_pruning_and_hub_return_denoising():
    def _n(nid, name, nav=""):
        return SimpleNamespace(
            id=nid,
            activity="com.wdio.MainActivity",
            nav_title=nav,
            structure_simhash=f"00000000000000{nid}",
            page_name=name,
            merged_into_node_id=None,
        )

    def _e(eid, u, v, lbl, action="TAP", text=None, target_assert=""):
        st = {"action": action, "locators": [{"by": "desc", "value": lbl}]}
        if text is not None:
            st["text"] = text
        if target_assert:
            st["target_assert_text"] = target_assert
        return SimpleNamespace(
            id=eid,
            from_node_id=u,
            to_node_id=v,
            action_label=lbl,
            dsl_step_json=st,
            is_effective=True,
            is_reliable=True,
        )

    nodes = [
        _n("01", "首页", "WEBDRIVER"),
        _n("02", "侧边菜单", "Menu"),
        _n("03", "登录页", "Login"),
        _n("04", "表单页", "Form components"),
        _n("05", "下拉弹窗", ""),
        _n("06", "滑动页", "Swipe horizontal"),
    ]
    edges = [
        _e("e1", "01", "02", "点击 Menu", target_assert="Menu"),
        _e("e2", "02", "03", "点击 Login", target_assert="Login"),
        _e("e3", "02", "04", "点击 Forms", target_assert="Form components"),
        _e("e4", "02", "06", "点击 Swipe", target_assert="Swipe horizontal"),
        # Interactive dropdown open -> select (open should be pruned as strict prefix!)
        _e("e5", "04", "05", "点击 Select", target_assert="webdriver.io is awesome"),
        _e(
            "e6",
            "05",
            "04",
            "点击 webdriver.io is awesome",
            target_assert="webdriver.io is awesome",
        ),
        # Interactive INPUT_TEXT self-edge on Forms page
        _e(
            "e7",
            "04",
            "04",
            "输入 text-input=MAT_QA_TEST",
            action="INPUT_TEXT",
            text="MAT_QA_TEST",
            target_assert="MAT_QA_TEST",
        ),
        # 3 noisy hub-return edges back to Menu drawer (should be filtered out!)
        _e("e8", "03", "02", "点击 Menu", target_assert="Menu"),
        _e("e9", "04", "02", "点击 Menu", target_assert="Menu"),
        _e("e10", "06", "02", "点击 Menu", target_assert="Menu"),
    ]

    paths, cov = extract_full_coverage_paths(nodes, edges)
    assert cov["nodes_covered"] == 6
    edge_id_sets = [tuple(e.id for e in p) for p in paths]
    # Strict prefix (e1, e3, e5) MUST be pruned because (e1, e3, e5, e6) covers it completely!
    assert ("e1", "e3", "e5") not in edge_id_sets
    assert ("e1", "e3", "e5", "e6") in edge_id_sets
    # Noisy Menu hub-return edges must NOT generate 3 repetitive return cases
    assert not any(eid in ("e8", "e9", "e10") for p in edge_id_sets for eid in p)
    # In-page INPUT_TEXT self-edge IS included
    assert ("e1", "e3", "e7") in edge_id_sets

    # Verify strong ASSERT_EXISTS on single-Activity dropdown path (NOT weak ASSERT_PAGE alone)
    node_map = {n.id: n for n in nodes}
    dropdown_path = next(p for p in paths if tuple(e.id for e in p) == ("e1", "e3", "e5", "e6"))
    title, dsl, assert_cnt, _ = build_deterministic_draft_dsl(
        app_id="com.wdio",
        edge_path=dropdown_path,
        node_map=node_map,
        merge_map={},
        sig="abc123456789",
    )
    assert assert_cnt == 1
    assert dsl["steps"][-1]["action"] == "ASSERT_EXISTS"
    assert dsl["steps"][-1]["locators"][0]["value"] == "webdriver.io is awesome"
    assert "表单页" in title and "下拉弹窗" in title


def test_p1_2_single_activity_fingerprint_separates_rn_tabs_ignoring_bottom_bar():
    def _rn_screen(heading: str, body1: str, body2: str) -> UINode:
        return UINode(
            cls="android.widget.FrameLayout",
            bounds=Bounds(x1=0, y1=0, x2=1080, y2=1920),
            children=[
                # Identical React Native ViewGroup structure + different content text
                UINode(
                    cls="android.widget.TextView",
                    text=heading,
                    bounds=Bounds(x1=200, y1=260, x2=880, y2=340),
                ),
                UINode(
                    cls="android.widget.TextView",
                    text=body1,
                    bounds=Bounds(x1=100, y1=500, x2=900, y2=580),
                ),
                UINode(
                    cls="android.widget.TextView",
                    text=body2,
                    bounds=Bounds(x1=100, y1=700, x2=900, y2=780),
                ),
                # Identical global bottom tab bar (y >= 88%)
                UINode(
                    cls="android.view.ViewGroup",
                    clickable=True,
                    text="Home",
                    bounds=Bounds(x1=0, y1=1740, x2=270, y2=1920),
                ),
                UINode(
                    cls="android.view.ViewGroup",
                    clickable=True,
                    text="Login",
                    bounds=Bounds(x1=270, y1=1740, x2=540, y2=1920),
                ),
                UINode(
                    cls="android.view.ViewGroup",
                    clickable=True,
                    text="Forms",
                    bounds=Bounds(x1=540, y1=1740, x2=810, y2=1920),
                ),
                UINode(
                    cls="android.view.ViewGroup",
                    clickable=True,
                    text="Menu",
                    bounds=Bounds(x1=810, y1=1740, x2=1080, y2=1920),
                ),
            ],
        )

    fp_login = compute_page_fingerprint(
        _rn_screen("Login / Sign up Form", "Email", "Password"), "com.wdio.MainActivity", 1080, 1920
    )
    fp_forms = compute_page_fingerprint(
        _rn_screen("Form components", "Input field", "Switch"), "com.wdio.MainActivity", 1080, 1920
    )
    assert fp_login.nav_title == "Login / Sign up Form"
    assert fp_forms.nav_title == "Form components"
    assert is_same_page(fp_login, fp_forms) is False


def test_p2_1_error_text_ignores_long_demo_prose_and_markdown_renders_clusters():
    prose_tree = UINode(
        cls="android.widget.FrameLayout",
        bounds=Bounds(x1=0, y1=0, x2=1080, y2=1920),
        children=[
            UINode(
                cls="android.widget.TextView",
                text=(
                    "Various kinds of data that will be auto-linked in this Android demo page. "
                    "For example phone numbers like (415) 555-1212, web links, and sample code: 12345 documentation text."
                ),
                bounds=Bounds(x1=40, y1=200, x2=1040, y2=500),
            )
        ],
    )
    assert detect_error_texts(prose_tree) == []

    md = render_markdown(
        {
            "task_name": "回归任务",
            "report_version": 1,
            "score": 0,
            "pass_rate": 0.0,
            "risk_level": "HIGH",
            "stats": {"passed": 0, "healed_pass": 0, "failed": 14, "blocked": 0, "skipped": 0},
            "ai_calls": 2,
            "token_total": 3000,
            "cost_total": 0.005,
            "clusters": [
                {
                    "category": "SCRIPT_OUTDATED",
                    "title": "定位失败：点击「Menu」（共影响 14 条用例）",
                    "case_ids": ["c1", "c2"],
                    "conclusion": "定位失败：点击「Menu」",
                }
            ],
            "bugs": [],
            "case_results": [],
        }
    )
    assert "## 失败根因聚类" in md
    assert "共影响 14 条用例" in md


def test_real_device_apk_install_resilience_retry_popup_and_fallback(tmp_path: Path):
    from mat_shared.rules.install_errors import map_install_error
    from mat_worker.pool.installer import _find_install_confirm_button, install_apk_with_resilience

    # 1. OEM Failure [-200] maps to clear Chinese diagnostic
    code, msg = map_install_error("Failure [-200]")
    assert code == "Failure [-200]" and "vivo/OPPO" in msg

    # 2. OEM USB-install security popup auto-detection finds confirm button safely
    vivo_popup = UINode(
        cls="android.widget.FrameLayout",
        package="com.vivo.permissionmanager",
        bounds=Bounds(x1=0, y1=0, x2=1080, y2=1920),
        children=[
            UINode(
                cls="android.widget.TextView",
                package="com.vivo.permissionmanager",
                text="是否允许通过 USB 安装此应用？",
                bounds=Bounds(x1=100, y1=700, x2=980, y2=800),
            ),
            UINode(
                cls="android.widget.Button",
                package="com.vivo.permissionmanager",
                text="取消",
                clickable=True,
                bounds=Bounds(x1=120, y1=900, x2=480, y2=1020),
            ),
            UINode(
                cls="android.widget.Button",
                package="com.vivo.permissionmanager",
                text="继续安装",
                clickable=True,
                bounds=Bounds(x1=600, y1=900, x2=960, y2=1020),
            ),
        ],
    )
    btn = _find_install_confirm_button(vivo_popup)
    assert btn is not None and btn.text == "继续安装"

    # 3. Retry succeeds on attempt #2 (e.g. after Failure [-200] & INSTALL_FAILED_TEST_ONLY)
    class _FlakyInstallDriver:
        def __init__(self, fail_times: int, installed: bool, err: str = "Failure [-200]"):
            self.fail_times = fail_times
            self.installed = installed
            self.err = err
            self.install_calls: list[dict] = []
            self.uninstalled = False
            self.woke = False

        def wake(self):
            self.woke = True

        def unlock_swipe(self):
            pass

        def installed_version_code(self, app_id: str):
            return 10 if self.installed else None

        def is_installed(self, app_id: str) -> bool:
            return self.installed

        def uninstall(self, app_id: str):
            self.uninstalled = True

        def install(self, apk_path: str, options=None):
            self.install_calls.append(dict(options or {}))
            if len(self.install_calls) <= self.fail_times:
                raise RuntimeError(self.err)
            self.installed = True

    drv_retry = _FlakyInstallDriver(
        fail_times=1, installed=False, err="Failure [INSTALL_FAILED_TEST_ONLY]"
    )
    out_retry = install_apk_with_resilience(
        drv_retry,  # type: ignore[arg-type]
        apk_path="demo.apk",
        app_id="com.swaglabsmobileapp",
        install_strategy="UPGRADE_INSTALL",
        target_version_code=99,
        max_attempts=3,
        retry_delay_s=0.0,
        enable_popup_watcher=False,
    )
    assert out_retry.ok is True
    assert out_retry.attempts == 2
    assert drv_retry.woke is True
    assert drv_retry.install_calls[1]["test_only"] is True

    # 4. All 3 attempts hit Failure [-200], but app IS already installed -> fallback launch (does NOT fail task!)
    drv_fb = _FlakyInstallDriver(fail_times=5, installed=True, err="Failure [-200]")
    events: list[str] = []
    out_fb = install_apk_with_resilience(
        drv_fb,  # type: ignore[arg-type]
        apk_path="demo.apk",
        app_id="com.swaglabsmobileapp",
        install_strategy="UPGRADE_INSTALL",
        target_version_code=99,
        max_attempts=3,
        retry_delay_s=0.0,
        enable_popup_watcher=False,
        on_log=lambda _l, code, _m, _d: events.append(code),
    )
    assert out_fb.ok is True
    assert out_fb.fallback_launched is True
    assert out_fb.attempts == 3
    assert drv_fb.install_calls[-1]["grant_permissions"] is False  # final retry dropped -g
    assert "APK_INSTALL_FALLBACK_LAUNCH" in events

    # 5. All 3 attempts fail AND app is NOT installed -> clean Chinese error
    drv_fail = _FlakyInstallDriver(fail_times=5, installed=False, err="Failure [-200]")
    out_fail = install_apk_with_resilience(
        drv_fail,  # type: ignore[arg-type]
        apk_path="demo.apk",
        app_id="com.swaglabsmobileapp",
        install_strategy="UPGRADE_INSTALL",
        target_version_code=99,
        max_attempts=3,
        retry_delay_s=0.0,
        enable_popup_watcher=False,
    )
    assert out_fail.ok is False
    assert "vivo/OPPO" in out_fail.message


def test_explorer_auto_login_from_dynamic_account_pool_qq_mode_switch_and_masking(tmp_path: Path):
    from mat_worker.explorer.engine import BoundedExplorer, _analyze_login_screen

    # 1. QQ phone-login screen (matching user's screenshot!)
    qq_phone_tree = UINode(
        cls="android.widget.FrameLayout",
        bounds=Bounds(x1=0, y1=0, x2=1080, y2=2400),
        children=[
            UINode(
                cls="android.widget.EditText",
                text="输入手机号码",
                editable=True,
                clickable=True,
                bounds=Bounds(x1=220, y1=800, x2=920, y2=920),
            ),
            UINode(
                cls="android.widget.CheckBox",
                text="",
                checkable=True,
                checked=False,
                clickable=True,
                bounds=Bounds(x1=120, y1=980, x2=190, y2=1050),
            ),
            UINode(
                cls="android.widget.TextView",
                text="已阅读并同意服务协议和QQ隐私保护指引",
                bounds=Bounds(x1=200, y1=985, x2=920, y2=1045),
            ),
            UINode(
                cls="android.widget.Button",
                text="同意并继续",
                clickable=True,
                bounds=Bounds(x1=140, y1=1140, x2=940, y2=1260),
            ),
            UINode(
                cls="android.widget.TextView",
                text="QQ号登录",
                clickable=True,
                bounds=Bounds(x1=80, y1=2100, x2=280, y2=2280),
            ),
        ],
    )
    info = _analyze_login_screen(qq_phone_tree)
    assert info is not None
    assert info["account_input"].text == "输入手机号码"
    assert info["agreement_cb"] is not None
    assert info["submit_btn"].text == "同意并继续"
    assert info["mode_switch_btn"].text == "QQ号登录"

    # 2. Non-login form page must NOT falsely trigger auto-login
    non_login_form = UINode(
        cls="android.widget.FrameLayout",
        bounds=Bounds(x1=0, y1=0, x2=1080, y2=1920),
        children=[
            UINode(
                cls="android.widget.TextView",
                text="Form components",
                bounds=Bounds(x1=200, y1=200, x2=880, y2=280),
            ),
            UINode(
                cls="android.widget.EditText",
                text="Type something",
                editable=True,
                clickable=True,
                bounds=Bounds(x1=120, y1=450, x2=960, y2=560),
            ),
            UINode(
                cls="android.widget.Button",
                text="Active",
                clickable=True,
                bounds=Bounds(x1=220, y1=1300, x2=520, y2=1420),
            ),
        ],
    )
    assert _analyze_login_screen(non_login_form) is None

    # 3. Full auto-login flow with QQ account -> switches to QQ号登录 -> fills username+password -> logs in -> ZERO plaintext password in DSL!
    qq_pwd_tree = UINode(
        cls="android.widget.FrameLayout",
        bounds=Bounds(x1=0, y1=0, x2=1080, y2=2400),
        children=[
            UINode(
                cls="android.widget.EditText",
                id="et_qq",
                text="输入QQ号",
                editable=True,
                clickable=True,
                bounds=Bounds(x1=140, y1=700, x2=940, y2=820),
            ),
            UINode(
                cls="android.widget.EditText",
                id="et_pwd",
                text="输入密码",
                editable=True,
                clickable=True,
                bounds=Bounds(x1=140, y1=860, x2=940, y2=980),
            ),
            UINode(
                cls="android.widget.CheckBox",
                id="cb_agree",
                text="已阅读并同意协议",
                checkable=True,
                checked=False,
                clickable=True,
                bounds=Bounds(x1=140, y1=1020, x2=540, y2=1080),
            ),
            UINode(
                cls="android.widget.Button",
                id="btn_login",
                text="登录",
                clickable=True,
                bounds=Bounds(x1=140, y1=1160, x2=940, y2=1280),
            ),
        ],
    )
    home_tree = UINode(
        cls="android.widget.FrameLayout",
        bounds=Bounds(x1=0, y1=0, x2=1080, y2=2400),
        children=[
            UINode(
                cls="android.widget.TextView",
                text="消息",
                bounds=Bounds(x1=420, y1=120, x2=660, y2=200),
            ),
            UINode(
                cls="android.widget.TextView",
                text="联系人",
                clickable=True,
                bounds=Bounds(x1=360, y1=2200, x2=720, y2=2350),
            ),
        ],
    )

    img = Image.new("RGB", (360, 640), (245, 248, 255))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    fp = tmp_path / "qq_login_fixture.json"
    fp.write_text(
        json.dumps(
            {
                "device_info": {
                    "serial": "fake-qq",
                    "model": "V1945A",
                    "brand": "vivo",
                    "os_version": "Android 9",
                    "sdk_int": 28,
                    "screen_width": 1080,
                    "screen_height": 2400,
                    "abi": "arm64-v8a",
                },
                "initial_state": "phone_login",
                "states": {
                    "phone_login": {
                        "activity": "com.tencent.mobileqq.PhoneLogin",
                        "package": "com.tencent.mobileqq",
                        "hierarchy": qq_phone_tree.model_dump(),
                        "screenshot_b64": b64,
                    },
                    "pwd_login": {
                        "activity": "com.tencent.mobileqq.PwdLogin",
                        "package": "com.tencent.mobileqq",
                        "hierarchy": qq_pwd_tree.model_dump(),
                        "screenshot_b64": b64,
                    },
                    "home": {
                        "activity": "com.tencent.mobileqq.SplashActivity",
                        "package": "com.tencent.mobileqq",
                        "hierarchy": home_tree.model_dump(),
                        "screenshot_b64": b64,
                    },
                },
                "transitions": [
                    {
                        "from": "phone_login",
                        "action": "tap",
                        "rect": [80, 2100, 280, 2280],
                        "to": "pwd_login",
                    },
                    {
                        "from": "pwd_login",
                        "action": "tap",
                        "rect": [140, 1160, 940, 1280],
                        "to": "home",
                    },
                ],
            }
        ),
        encoding="utf-8",
    )
    drv = FakeDriver(fp)
    exp = BoundedExplorer(
        drv,
        app_id="com.tencent.mobileqq",
        plan_fn=lambda req: {"page_name": req.get("activity", "页面"), "control_plan": []},
        explore_account={"alias": "qq_test_1", "username": "10086123", "password": "SuperSecret99"},
        max_steps=8,
        settle_s=0.0,
        blank_confirm_delay_s=0.0,
    )
    summary = exp.run()
    assert summary.pages_covered >= 3  # phone_login -> pwd_login -> home!
    typed_texts = [a["text"] for a in drv.action_log if a["action"] == "input_text"]
    assert "10086123" in typed_texts
    assert "SuperSecret99" in typed_texts
    # Security guarantee: recorded DSL edges use {{account.qq_test_1.*}} placeholders, NEVER plaintext password!
    edges_json = json.dumps(summary.edges, ensure_ascii=False)
    assert "{{account.qq_test_1.username}}" in edges_json
    assert "{{account.qq_test_1.password}}" in edges_json
    assert "SuperSecret99" not in edges_json

    # 4. Empty account pool triggers TAKEOVER pause immediately instead of burning steps
    drv2 = FakeDriver(fp)
    takeover_reasons: list[str] = []
    exp2 = BoundedExplorer(
        drv2,
        app_id="com.tencent.mobileqq",
        plan_fn=lambda req: {"page_name": "登录页", "control_plan": []},
        report_fn=lambda ev, p: (
            (takeover_reasons.append(str(p.get("reason", ""))), exp2.stop())
            if ev == "TAKEOVER"
            else None
        ),
        explore_account=None,
        acquire_account_fn=lambda: None,
        max_steps=5,
        settle_s=0.0,
        blank_confirm_delay_s=0.0,
    )
    exp2.run()
    assert takeover_reasons and "动态账号池" in takeover_reasons[0]


def test_smart_login_v2_nonclickable_switch_registration_exclusion_and_secime():
    from mat_worker.drivers.secure_keyboard import (
        build_adb_input_text_commands,
        find_secure_keyboard_hide_point,
        is_secure_keyboard_visible,
    )
    from mat_worker.explorer.engine import _analyze_login_screen

    # 1. QQ bottom switch TextView has clickable=False (parent LinearLayout is clickable=True)
    qq_real_phone_tree = UINode(
        cls="android.widget.FrameLayout",
        bounds=Bounds(x1=0, y1=0, x2=1080, y2=2340),
        children=[
            UINode(
                cls="android.widget.EditText",
                text="输入手机号码",
                editable=True,
                clickable=True,
                bounds=Bounds(x1=220, y1=800, x2=920, y2=920),
            ),
            UINode(
                cls="android.widget.Button",
                text="同意并继续",
                clickable=True,
                bounds=Bounds(x1=140, y1=1140, x2=940, y2=1260),
            ),
            UINode(
                cls="android.widget.LinearLayout",
                id="com.tencent.mobileqq:id/vaw",
                clickable=True,
                bounds=Bounds(x1=81, y1=1980, x2=284, y2=2179),
                children=[
                    UINode(
                        cls="android.widget.TextView",
                        text="QQ号登录",
                        clickable=False,
                        bounds=Bounds(x1=102, y1=2137, x2=262, y2=2179),
                    ),
                ],
            ),
        ],
    )
    info = _analyze_login_screen(qq_real_phone_tree)
    assert info is not None
    assert info["mode_switch_btn"] is not None
    assert info["mode_switch_btn"].text == "QQ号登录"

    # 2. Registration page ("注册QQ并绑定手机号") must NOT be misclassified as login
    reg_tree = UINode(
        cls="android.widget.FrameLayout",
        bounds=Bounds(x1=0, y1=0, x2=1080, y2=2340),
        children=[
            UINode(
                cls="android.widget.TextView",
                text="注册QQ并绑定手机号",
                bounds=Bounds(x1=120, y1=260, x2=900, y2=360),
            ),
            UINode(
                cls="android.widget.EditText",
                text="输入手机号码",
                editable=True,
                clickable=True,
                bounds=Bounds(x1=220, y1=800, x2=920, y2=920),
            ),
            UINode(
                cls="android.widget.Button",
                text="同意并继续",
                clickable=True,
                bounds=Bounds(x1=140, y1=1140, x2=940, y2=1260),
            ),
        ],
    )
    assert _analyze_login_screen(reg_tree) is None

    # 3. Vivo OEM secime detection + hide key + safe shell command escaping
    secime_tree = UINode(
        cls="android.widget.FrameLayout",
        package="com.vivo.secime.service",
        bounds=Bounds(x1=0, y1=1500, x2=1080, y2=2340),
        children=[
            UINode(
                cls="android.widget.ImageButton",
                package="com.vivo.secime.service",
                id="hide_btn",
                desc="输入法键盘的退出",
                clickable=True,
                bounds=Bounds(x1=865, y1=1500, x2=1080, y2=1611),
            ),
            UINode(
                cls="android.view.View",
                package="com.vivo.secime.service",
                text="输入法键盘的数字1",
                clickable=True,
                bounds=Bounds(x1=14, y1=1624, x2=119, y2=1759),
            ),
            UINode(
                cls="android.view.View",
                package="com.vivo.secime.service",
                text="输入法键盘的小写字母a",
                clickable=True,
                bounds=Bounds(x1=67, y1=1904, x2=172, y2=2049),
            ),
            UINode(
                cls="android.view.View",
                package="com.vivo.secime.service",
                text="输入法键盘的小写字母b",
                clickable=True,
                bounds=Bounds(x1=592, y1=2049, x2=697, y2=2194),
            ),
        ],
    )
    assert is_secure_keyboard_visible(secime_tree) is True
    assert find_secure_keyboard_hide_point(secime_tree) == (972, 1555)
    cmds = build_adb_input_text_commands("Qa@123! _-")
    assert cmds == ["input text 'Qa@123!'", "input keyevent 62", "input text _-"]
