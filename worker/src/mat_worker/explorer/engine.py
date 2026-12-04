"""Bounded Autonomous Explorer (DroidBot dfs_greedy + AppAgent outcome classification + networkx shortest-path backtrack, F12)."""

from __future__ import annotations

import base64
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import networkx as nx

from mat_shared.detection.l1 import (
    analyze_blank_screen,
    collect_visible_nodes,
    compute_dhash_64,
    detect_error_texts,
    hash_hamming_64,
    match_popup_button,
    parse_logcat_events,
)
from mat_shared.ids import new_id
from mat_shared.rules.defaults import DEFAULT_HIGH_RISK_WORDS
from mat_shared.ui.fingerprint import PageFingerprint, compute_page_fingerprint, is_same_page
from mat_shared.ui.som import build_som_annotation, matches_high_risk_word
from mat_worker.drivers.base import MobileDeviceDriver


@dataclass
class ExploredNode:
    id: str
    fp: PageFingerprint
    page_name: str
    page_summary: str
    controls_by_mark: dict[int, dict[str, Any]]
    plan: list[dict[str, Any]]
    tried_marks: set[int] = field(default_factory=set)
    ineffective_marks: set[int] = field(default_factory=set)
    guard_skipped: list[str] = field(default_factory=list)
    is_unreachable: bool = False
    has_swiped: bool = False
    clean_jpeg: bytes = b""
    som_jpeg: bytes = b""

    def next_untried_item(self) -> dict[str, Any] | None:
        # Opt 4: Cap clicks per single page node (prevents spending 15 steps in 65-item galleries)
        max_taps = 5 if len(self.controls_by_mark) >= 25 else 8
        if len(self.tried_marks) >= max_taps:
            return None
        # Bug #1 fix: Cap total synthetic grid taps per node to at most 2 (prevents long grid loops)
        tried_grid = sum(
            1
            for m in (self.tried_marks | self.ineffective_marks)
            if self.controls_by_mark.get(m, {}).get("source") == "grid"
        )
        for item in self.plan:
            mid = int(item["mark_id"])
            if item.get("skip"):
                continue
            if mid in self.tried_marks or mid in self.ineffective_marks:
                continue
            ctrl = self.controls_by_mark.get(mid)
            if ctrl is None:
                continue
            if ctrl.get("source") == "grid" and tried_grid >= 2:
                continue
            return item
        return None


@dataclass
class ExplorationSummary:
    status: str  # FINISHED | STOPPED | FAILED
    pages_covered: int = 0
    steps_executed: int = 0
    llm_plan_calls: int = 0
    bugs_found: int = 0
    guard_blocks: int = 0
    nodes: dict[str, ExploredNode] = field(default_factory=dict)
    edges: list[dict[str, Any]] = field(default_factory=list)


_TAKEOVER_KEYWORDS = (
    "图形验证码",
    "滑动验证",
    "拖动下方滑块",
    "拼图验证",
    "人脸识别",
    "安全验证",
    "设备锁",
    "新设备登录验证",
    "登录保护",
    "短信验证码",
)
_LEGAL_LINK_SKIP_KEYWORDS = (
    "服务协议",
    "隐私保护指引",
    "隐私政策",
    "用户协议",
    "软件许可",
    "法律声明",
    "儿童隐私",
)
_REGISTRATION_PAGE_HINTS = (
    "注册qq",
    "注册账号",
    "绑定手机号",
    "新用户注册",
    "找回密码",
    "忘记密码",
    "重置密码",
    "create account",
    "sign up",
    "register",
)
_GENERIC_ANDROID_IDS = {
    "android:id/text1",
    "android:id/text2",
    "android:id/title",
    "android:id/summary",
    "android:id/content",
}

_LOGIN_PAGE_HINTS = (
    "登录",
    "登陆",
    "手机号登录",
    "qq号登录",
    "账号登录",
    "密码登录",
    "输入手机号码",
    "输入账号",
    "输入密码",
    "sign in",
    "log in",
    "login",
)
_LOGIN_SUBMIT_EXACT = {
    "登录",
    "立即登录",
    "一键登录",
    "同意并继续",
    "同意并登录",
    "确认登录",
    "下一步",
    "login",
    "log in",
    "sign in",
}
_LOGIN_SWITCH_TO_PWD_HINTS = (
    "qq号登录",
    "账号密码登录",
    "密码登录",
    "账密登录",
    "账号登录",
    "邮箱登录",
    "username login",
    "password login",
)
_PHONE_RE = re.compile(r"^1[3-9]\d{9}$")


def _node_hint(node: Any) -> str:
    return " ".join(str(getattr(node, k, "") or "") for k in ("text", "desc", "id")).lower()


def _looks_like_phone_input(node: Any) -> bool:
    h = _node_hint(node)
    return any(k in h for k in ("手机", "phone", "mobile", "tel", "+86"))


def _analyze_login_screen(tree: Any) -> dict[str, Any] | None:
    """Detect real account/phone/password/captcha login screens & locate key widgets."""
    if tree is None:
        return None
    visible = collect_visible_nodes(tree)
    if not visible:
        return None

    all_text_low = " ".join(f"{n.text} {n.desc}" for n in visible if (n.text or n.desc)).lower()
    has_login_context = any(kw in all_text_low for kw in _LOGIN_PAGE_HINTS)

    # Fix #2: Exclude registration / bind-phone / password-recovery screens (e.g. "注册QQ并绑定手机号")
    top_headers_low = " ".join(
        (n.text or "").strip().lower()
        for n in visible
        if n.text and n.bounds.y1 < 600 and not n.editable
    )
    is_registration_screen = any(rk in top_headers_low for rk in _REGISTRATION_PAGE_HINTS)

    editables = [
        n for n in visible if (n.editable or "edittext" in (n.cls or "").lower()) and n.enabled
    ]
    if not editables:
        return None

    account_input = None
    password_input = None
    captcha_input = None
    fallback_inputs: list[Any] = []

    for ed in editables:
        h = _node_hint(ed)
        if any(k in h for k in ("验证码", "captcha", "verify", "otp", "sms")):
            if captcha_input is None:
                captcha_input = ed
        elif any(k in h for k in ("密码", "password", "pwd", "pass")):
            if password_input is None:
                password_input = ed
        elif any(
            k in h
            for k in (
                "手机",
                "phone",
                "mobile",
                "qq",
                "qid",
                "账号",
                "帐号",
                "用户名",
                "username",
                "email",
                "邮箱",
                "account",
                "user",
            )
        ):
            if account_input is None:
                account_input = ed
        else:
            fallback_inputs.append(ed)

    if (
        account_input is None
        and fallback_inputs
        and (password_input is not None or has_login_context)
    ):
        account_input = fallback_inputs[0]
        if password_input is None and len(fallback_inputs) >= 2 and has_login_context:
            password_input = fallback_inputs[1]

    # Find login submit button, password-mode switch button, and unchecked privacy checkbox
    submit_btn = None
    mode_switch_btn = None
    agreement_cb = None

    for n in visible:
        if not n.enabled:
            continue
        lbl = (n.text or "").strip()
        desc = (n.desc or "").strip()
        lbl_low = lbl.lower()
        desc_low = desc.lower()
        combined_low = f"{lbl_low} {desc_low}".strip()

        # Unchecked privacy / terms agreement checkbox
        if agreement_cb is None and not n.checked:
            if n.checkable and any(
                k in combined_low for k in ("同意", "协议", "隐私", "条款", "agree", "privacy")
            ):
                agreement_cb = n
            elif (
                n.clickable
                and n.bounds.width <= 140
                and n.bounds.height <= 140
                and any(k in combined_low for k in ("同意", "协议", "隐私", "checkbox"))
            ):
                agreement_cb = n

        # Fix #1: Match password/QQ login mode switcher EVEN when TextView itself is clickable=False
        # (e.g. QQ bottom bar LinearLayout[C=1] -> TextView[C=0, text='QQ号登录']!)
        if (
            mode_switch_btn is None
            and combined_low
            and any(kw in combined_low for kw in _LOGIN_SWITCH_TO_PWD_HINTS)
        ):
            mode_switch_btn = n
            continue

        if not n.clickable:
            continue

        if submit_btn is None and (
            lbl_low in _LOGIN_SUBMIT_EXACT
            or desc_low in _LOGIN_SUBMIT_EXACT
            or any(k in desc_low for k in ("button-login", "login-button", "btn_login"))
        ):
            submit_btn = n

    # Fallback: locate small unchecked checkbox visually to the left of "已阅读并同意..." text
    if agreement_cb is None:
        agree_label = next(
            (
                n
                for n in visible
                if n.text and any(k in n.text for k in ("已阅读并同意", "阅读并同意", "隐私保护"))
            ),
            None,
        )
        if agree_label is not None:
            ay1, ay2 = agree_label.bounds.y1 - 40, agree_label.bounds.y2 + 40
            agreement_cb = next(
                (
                    n
                    for n in visible
                    if n is not agree_label
                    and (n.checkable or n.clickable)
                    and not n.checked
                    and n.bounds.width <= 140
                    and n.bounds.height <= 140
                    and n.bounds.x2 <= agree_label.bounds.x1 + 40
                    and ay1 <= n.bounds.center[1] <= ay2
                ),
                None,
            )

    # Fix #2: Never treat registration / bind-phone screen as login when no password input exists
    if is_registration_screen and password_input is None:
        return None

    # Require strong login evidence (never falsely match generic non-login form pages!)
    is_login = (account_input is not None and password_input is not None) or (
        has_login_context
        and (account_input is not None or captcha_input is not None)
        and submit_btn is not None
    )
    if not is_login:
        return None

    return {
        "account_input": account_input,
        "password_input": password_input,
        "captcha_input": captcha_input,
        "agreement_cb": agreement_cb,
        "submit_btn": submit_btn,
        "mode_switch_btn": mode_switch_btn,
    }


def _node_to_dsl_locators(node: Any) -> list[dict[str, Any]]:
    locs: list[dict[str, Any]] = []
    cid = str(getattr(node, "id", "") or "")
    ctext = str(getattr(node, "text", "") or "").strip()
    cdesc = str(getattr(node, "desc", "") or "").strip()
    if cid and cid not in _GENERIC_ANDROID_IDS:
        locs.append({"by": "id", "value": cid})
    if ctext:
        locs.append({"by": "text", "value": ctext})
    if cdesc:
        locs.append({"by": "desc", "value": cdesc})
    if not locs and getattr(node, "bounds", None):
        cx, cy = node.bounds.center
        locs.append({"by": "point", "value": [cx, cy]})
    return locs


def _sample_input_for_control(ctrl: dict[str, Any]) -> str:
    """Opt 3 / P1-2: Pick safe semantic input text using ONLY text/desc/id_tail (NEVER full package name!)."""
    id_tail = str(ctrl.get("id_tail") or "")
    if not id_tail and ctrl.get("id"):
        id_tail = str(ctrl["id"]).rsplit("/", 1)[-1]
    hint = " ".join(str(ctrl.get(k) or "") for k in ("text", "desc") if ctrl.get(k))
    hint = f"{hint} {id_tail}".lower()
    if "email" in hint or "邮箱" in hint:
        return "qa_test@example.com"
    if "pass" in hint or "pwd" in hint or "密码" in hint or "repeat" in hint:
        return "QaTest123!"
    if "phone" in hint or "mobile" in hint or "手机" in hint:
        return "13800138000"
    if "search" in hint or "搜索" in hint or "查找" in hint:
        return "测试"
    if any(k in hint for k in ("chat", "msg", "message", "comment", "发送", "聊", "input")):
        return "MAT测试消息"
    return "MAT_QA_TEST"


def _is_dark_transition_frame(shot: bytes) -> bool:
    """Opt 1: Detect pure-black transition / FLAG_SECURE frames so explorer waits for real UI."""
    if not shot:
        return False
    try:
        import io as _io

        from PIL import Image, ImageStat

        with Image.open(_io.BytesIO(shot)) as img:
            gray = img.convert("L").resize((64, 64))
            mean_lum = float(ImageStat.Stat(gray).mean[0])
            return mean_lum < 12.0
    except Exception:
        return False


def _build_native_step_from_control(
    ctrl: dict[str, Any],
    fp: PageFingerprint,
    *,
    id_counts: dict[str, int] | None = None,
    action: str = "TAP",
    input_text: str = "",
    target_assert_text: str = "",
) -> dict[str, Any]:
    """FR-F13-01 / AC-F13-02 / P0-2: Build deterministic MobileDSL step strictly from REAL captured control attributes.

    When resource-id is non-unique on screen or a generic Android list ID (e.g. android:id/text1),
    prioritize unique text/desc BEFORE id so replay never clicks the wrong list item.
    """
    locs: list[dict[str, Any]] = []
    if ctrl.get("source") == "native":
        cid = str(ctrl.get("id") or "")
        ctext = str(ctrl.get("text") or "")
        cdesc = str(ctrl.get("desc") or "")
        is_generic_or_dup_id = bool(cid) and (
            cid in _GENERIC_ANDROID_IDS or (id_counts is not None and id_counts.get(cid, 0) > 1)
        )
        if is_generic_or_dup_id:
            if ctext:
                locs.append({"by": "text", "value": ctext})
            if cdesc:
                locs.append({"by": "desc", "value": cdesc})
            if not locs and cid:
                locs.append({"by": "id", "value": cid})
        else:
            if cid:
                locs.append({"by": "id", "value": cid})
            if ctext:
                locs.append({"by": "text", "value": ctext})
            if cdesc:
                locs.append({"by": "desc", "value": cdesc})
    elif ctrl.get("source") == "ocr" and ctrl.get("text"):
        locs.append({"by": "ocr_text", "value": str(ctrl["text"])})
    if not locs and ctrl.get("center"):
        locs.append({"by": "point", "value": ctrl["center"]})

    label = (
        ctrl.get("text") or ctrl.get("desc") or ctrl.get("id_tail") or f"控件#{ctrl.get('mark_id')}"
    )
    step: dict[str, Any] = {
        "action": action,
        "desc": (
            f"在「{label}」输入 {input_text}" if action == "INPUT_TEXT" else f"点击「{label}」"
        ),
        "locators": locs,
        "page_hint": {
            "activity": fp.activity,
            "structure_simhash": fp.structure_simhash,
        },
    }
    if action == "INPUT_TEXT":
        step["text"] = input_text
    if target_assert_text:
        step["target_assert_text"] = target_assert_text
    return step


class BoundedExplorer:
    """Bounded autonomous Android explorer executing on any MobileDeviceDriver (FakeDriver or AndroidDriver)."""

    def __init__(
        self,
        driver: MobileDeviceDriver,
        *,
        app_id: str,
        plan_fn: Callable[[dict[str, Any]], dict[str, Any]],
        report_fn: Callable[[str, dict[str, Any]], None] | None = None,
        upload_image_fn: Callable[[str, bytes], str] | None = None,
        logcat_tail_fn: Callable[[int], list[str]] | None = None,
        test_intent: str = "",
        max_steps: int = 80,
        max_duration_s: float = 1200.0,
        token_budget: int = 200000,
        high_risk_words: list[str] | None = None,
        popup_rules: list[str] | None = None,
        activity_blacklist: list[str] | None = None,
        fingerprint_aliases: dict[str, str] | None = None,
        explore_account: dict[str, Any] | None = None,
        acquire_account_fn: Callable[[], dict[str, Any] | None] | None = None,
        env_credential: dict[str, Any] | None = None,
        log_fn: Callable[[str, str, str, dict[str, Any]], None] | None = None,
        settle_s: float = 0.5,
        blank_confirm_delay_s: float = 1.2,
    ) -> None:
        self.driver = driver
        self.app_id = app_id
        self.plan_fn = plan_fn
        self.report_fn = report_fn or (lambda _ev, _p: None)
        self.upload_image_fn = upload_image_fn
        self.logcat_tail_fn = logcat_tail_fn
        self.test_intent = test_intent
        self.max_steps = max_steps
        self.max_duration_s = max_duration_s
        self.token_budget = max(1000, token_budget)
        self._tokens_used = 0
        self.high_risk_words = (
            high_risk_words if high_risk_words is not None else list(DEFAULT_HIGH_RISK_WORDS)
        )
        self.popup_rules = popup_rules
        self.activity_blacklist = set(activity_blacklist or [])
        self.fingerprint_aliases = dict(fingerprint_aliases or {})
        self.explore_account = dict(explore_account) if explore_account else None
        self.acquire_account_fn = acquire_account_fn
        self.env_credential = dict(env_credential) if env_credential else {}
        self.log_fn = log_fn or (lambda _lvl, _code, _msg, _detail: None)
        self.settle_s = settle_s
        self.blank_confirm_delay_s = blank_confirm_delay_s
        self._login_attempts_by_fp: dict[str, int] = {}
        self._last_node_id: str | None = None

        self.graph: nx.DiGraph = nx.DiGraph()
        self.nodes: dict[str, ExploredNode] = {}
        self.edges: list[dict[str, Any]] = []
        self._stop_ev = threading.Event()
        self._pause_ev = threading.Event()

    def pause(self) -> None:
        self._pause_ev.set()

    def resume(self) -> None:
        self._pause_ev.clear()

    def stop(self) -> None:
        self._stop_ev.set()
        self._pause_ev.clear()

    def _fp_key(self, fp: PageFingerprint) -> str:
        menu_sig = ",".join(fp.menu_labels[:4])
        raw = f"{fp.activity}|{fp.structure_simhash}|{fp.bottom_tab}|{menu_sig}"
        alias_raw = f"{fp.activity}|{fp.structure_simhash}|{fp.bottom_tab}"
        return self.fingerprint_aliases.get(alias_raw, self.fingerprint_aliases.get(raw, raw))

    def _find_matching_node(self, fp: PageFingerprint) -> ExploredNode | None:
        key = self._fp_key(fp)
        for node in self.nodes.values():
            if self._fp_key(node.fp) == key:
                return node
            if is_same_page(node.fp, fp, max_distance=6):
                return node
        return None

    def _capture_state(self) -> tuple[bytes, Any, PageFingerprint]:
        shot = self.driver.screenshot(quality=75)
        tree = self.driver.hierarchy()
        # Bug #1 fix: If hierarchy is transiently empty during launch/transition, wait once and re-dump
        if not tree.children and self.settle_s > 0:
            time.sleep(max(0.5, self.settle_s))
            shot = self.driver.screenshot(quality=75)
            tree = self.driver.hierarchy()
        page = self.driver.current_page()
        info = self.driver.device_info()
        fp = compute_page_fingerprint(
            tree,
            page.activity,
            info.screen_width or 1080,
            info.screen_height or 2400,
            package=page.package or self.app_id,
        )
        return shot, tree, fp

    def _dismiss_popups_if_any(self, tree: Any) -> bool:
        dismissed = False
        for _ in range(2):
            btn = match_popup_button(tree, self.popup_rules)
            if btn is None:
                break
            cx, cy = btn.bounds.center
            self.driver.tap(cx, cy)
            dismissed = True
            if self.settle_s > 0:
                time.sleep(self.settle_s)
            tree = self.driver.hierarchy()
        return dismissed

    def _ensure_node_planned(
        self,
        shot: bytes,
        tree: Any,
        fp: PageFingerprint,
        summary: ExplorationSummary,
    ) -> tuple[ExploredNode, bytes, bytes]:
        existing = self._find_matching_node(fp)
        if existing is not None:
            return existing, existing.clean_jpeg or shot, existing.som_jpeg

        # Brand new page fingerprint -> build SoM and call Explorer LLM ONCE (AC-F12-05!)
        som = build_som_annotation(shot, tree)
        summary.llm_plan_calls += 1
        plan_resp = self.plan_fn(
            {
                "activity": fp.activity,
                "nav_title": fp.nav_title,
                "bottom_tab": fp.bottom_tab,
                "test_intent": self.test_intent,
                "visited_summaries": [
                    f"{n.page_name}: {n.page_summary}" for n in self.nodes.values()
                ],
                "ineffective_marks": [],
                "clean_image_b64": base64.b64encode(som.clean_jpeg).decode("ascii"),
                "som_image_b64": base64.b64encode(som.som_jpeg).decode("ascii"),
                "controls_list": som.controls,
                "orig_h": som.orig_h,
            }
        )
        if plan_resp.get("tokens_used"):
            self._tokens_used += int(plan_resp["tokens_used"])
        elif not plan_resp.get("fallback"):
            self._tokens_used += 1500

        controls_by_mark = {int(c["mark_id"]): c for c in som.controls}
        raw_plan = list(plan_resp.get("control_plan") or [])

        # Double defense-in-depth high-risk filtering on Worker side too (AC-F12-02!)
        guard_skipped: list[str] = []
        sanitized_plan: list[dict[str, Any]] = []
        seen_mids: set[int] = set()
        for item in raw_plan:
            mid = int(item.get("mark_id") or 0)
            if mid not in controls_by_mark or mid in seen_mids:
                continue
            seen_mids.add(mid)
            ctrl_item = controls_by_mark[mid]
            hit = matches_high_risk_word(ctrl_item, self.high_risk_words)
            legal_txt = f"{ctrl_item.get('text', '')} {ctrl_item.get('desc', '')}"
            if hit:
                guard_skipped.append(f"#{mid}({hit})")
                summary.guard_blocks += 1
                sanitized_plan.append(
                    {"mark_id": mid, "priority": 99, "skip": True, "reason": f"高危词拦截:{hit}"}
                )
            elif (
                not ctrl_item.get("checkable")
                and any(lk in legal_txt for lk in _LEGAL_LINK_SKIP_KEYWORDS)
                and "同意并" not in legal_txt
            ):
                sanitized_plan.append(
                    {
                        "mark_id": mid,
                        "priority": 99,
                        "skip": True,
                        "reason": "跳过法务/隐私协议外链",
                    }
                )
            else:
                sanitized_plan.append(dict(item))
        for mid, ctrl in controls_by_mark.items():
            if mid not in seen_mids:
                hit = matches_high_risk_word(ctrl, self.high_risk_words)
                if hit:
                    guard_skipped.append(f"#{mid}({hit})")
                    summary.guard_blocks += 1
                    sanitized_plan.append(
                        {
                            "mark_id": mid,
                            "priority": 99,
                            "skip": True,
                            "reason": f"高危词拦截:{hit}",
                        }
                    )

        idx = len(self.nodes)
        node_id = new_id()
        thumb_path = ""
        if self.upload_image_fn is not None and som.clean_jpeg:
            try:
                # Fix #1: Use full UUIDv7 node_id so thumbnails NEVER overwrite each other
                thumb_path = self.upload_image_fn(f"node_{node_id}", som.clean_jpeg)
            except Exception:
                thumb_path = ""

        node = ExploredNode(
            id=node_id,
            fp=fp,
            page_name=str(
                plan_resp.get("page_name") or fp.nav_title or fp.activity or f"页面{idx + 1}"
            ),
            page_summary=str(plan_resp.get("page_summary") or ""),
            controls_by_mark=controls_by_mark,
            plan=sanitized_plan,
            guard_skipped=guard_skipped,
            clean_jpeg=som.clean_jpeg,
            som_jpeg=som.som_jpeg,
        )
        self.nodes[node.id] = node
        self.graph.add_node(node.id)
        summary.pages_covered = len(self.nodes)

        self.report_fn(
            "NODE",
            {
                "id": node.id,
                "activity": fp.activity,
                "structure_simhash": fp.structure_simhash,
                "exact_hash": fp.exact_hash,
                "nav_title": fp.nav_title,
                "bottom_tab": fp.bottom_tab,
                "page_name": node.page_name,
                "page_summary": node.page_summary,
                "thumbnail_path": thumb_path,
                "control_plan": sanitized_plan,
                "controls_total": sum(1 for it in sanitized_plan if not it.get("skip")),
                "controls_tried": 0,
                "is_guard_skipped": bool(guard_skipped),
                "skip_reason": "；".join(guard_skipped),
                "pos_x": float((idx % 4) * 260),
                "pos_y": float((idx // 4) * 180),
            },
        )
        return node, som.clean_jpeg, som.som_jpeg

    def _has_hardware_surface_or_controls(self, tree: Any, activity: str = "") -> tuple[bool, int]:
        has_surface = False
        interactive = 0
        act_low = (activity or "").lower()
        if any(
            k in act_low
            for k in (
                "camera",
                "video",
                "mediaplayer",
                "bouncingballs",
                "animation",
                "opengl",
                "surface",
                "canvas",
                "search",
                "history",
            )
        ):
            has_surface = True

        def _walk(n: Any) -> None:
            nonlocal has_surface, interactive
            cls_s = str(getattr(n, "cls", "") or "")
            if any(
                k in cls_s
                for k in (
                    "SurfaceView",
                    "TextureView",
                    "GLSurfaceView",
                    "VideoView",
                    "WebView",
                )
            ):
                has_surface = True
            # Opt 3: Exempt empty search pages (top EditText containing 搜索/Search/查找) from BLANK_SCREEN false positives
            if getattr(n, "visible", True) and (
                getattr(n, "editable", False) or "EditText" in cls_s
            ):
                hint_s = f"{getattr(n, 'text', '')} {getattr(n, 'desc', '')}".lower()
                if any(kw in hint_s for kw in ("搜索", "search", "查找", "关键词")):
                    has_surface = True
            if getattr(n, "visible", True) and (
                getattr(n, "clickable", False)
                or getattr(n, "editable", False)
                or "SeekBar" in cls_s
                or "Button" in cls_s
            ):
                interactive += 1
            for ch in getattr(n, "children", None) or []:
                _walk(ch)

        if tree is not None:
            _walk(tree)
        return has_surface, interactive

    def _upload_bug_shot(self, tag: str, raw_shot: bytes) -> dict[str, Any]:
        if self.upload_image_fn is None or not raw_shot:
            return {}
        try:
            ref = self.upload_image_fn(f"{tag}_{new_id()}", raw_shot)
            return {"screenshot_paths": [ref]} if ref else {}
        except Exception:
            return {}

    def _check_l1_bugs(
        self, shot: bytes, tree: Any, fp: PageFingerprint, summary: ExplorationSummary
    ) -> None:
        page_fp_str = f"{fp.activity}|{fp.structure_simhash}"
        if self.logcat_tail_fn is not None:
            for ev in parse_logcat_events(self.logcat_tail_fn(200), self.app_id):
                summary.bugs_found += 1
                self.report_fn(
                    "BUG",
                    {
                        "bug_type": ev.event_type,
                        "page_fp": page_fp_str,
                        "detail": ev.first_app_frame or ev.summary,
                        "title": f"[{ev.event_type}] 探索发现异常：{ev.summary[:60]}",
                        "evidence": self._upload_bug_shot(f"bug_{ev.event_type.lower()}", shot),
                    },
                )
        toast = self.driver.get_toast(wait_s=0.1)
        extras = [toast] if toast else []
        if toast:
            self.driver.reset_toast()
        for hit in detect_error_texts(tree, extra_texts=extras):
            summary.bugs_found += 1
            self.report_fn(
                "BUG",
                {
                    "bug_type": "ERROR_TEXT",
                    "page_fp": page_fp_str,
                    "detail": hit["text"],
                    "title": f"[ERROR_TEXT] 探索发现错误提示：{hit['text'][:60]}",
                    "evidence": self._upload_bug_shot("bug_error_text", shot),
                },
            )
        # Bug #7 + P2-1 fix: Exclude hardware SurfaceView/camera/animation/WebView & rendered controls + 2x confirmation
        has_surface, inter_cnt = self._has_hardware_surface_or_controls(tree, fp.activity)
        if not has_surface and inter_cnt < 2:
            blank1 = analyze_blank_screen(shot, tree)
            if blank1["signal"] == "BLANK_SCREEN":
                if self.blank_confirm_delay_s > 0:
                    time.sleep(self.blank_confirm_delay_s)
                second_shot = self.driver.screenshot(quality=75)
                blank2 = analyze_blank_screen(second_shot, tree)
                if blank2["signal"] == "BLANK_SCREEN":
                    summary.bugs_found += 1
                    self.report_fn(
                        "BUG",
                        {
                            "bug_type": "BLANK_SCREEN",
                            "page_fp": page_fp_str,
                            "detail": f"内容区白屏（二次确认主色占比 {blank2['dominant_ratio']}）",
                            "title": f"[BLANK_SCREEN] 页面「{fp.activity}」内容区白屏",
                            "evidence": self._upload_bug_shot("bug_blank", second_shot),
                        },
                    )

    def _navigate_to_node(self, cur_node: ExploredNode, target_node: ExploredNode) -> bool:
        """FR-F12-04: Try PRESS_KEY BACK first; otherwise restart app and replay shortest path checking fingerprint."""
        self.driver.press_key("BACK")
        if self.settle_s > 0:
            time.sleep(self.settle_s)
        _, _, fp_after = self._capture_state()
        if self._find_matching_node(fp_after) is target_node:
            return True

        root_id = next(iter(self.nodes.keys()))
        try:
            path_ids = nx.shortest_path(self.graph, root_id, target_node.id)
        except (nx.NetworkXNoPath, nx.NodeNotFound):
            target_node.is_unreachable = True
            return False

        self.driver.stop(self.app_id)
        self.driver.launch(self.app_id)
        if self.settle_s > 0:
            time.sleep(max(1.0, self.settle_s * 2))

        for u, v in zip(path_ids[:-1], path_ids[1:], strict=False):
            edge_data = self.graph[u][v]
            _, tree, fp_now = self._capture_state()
            self._dismiss_popups_if_any(tree)
            if self._find_matching_node(fp_now) is not self.nodes[u]:
                edge_data["is_reliable"] = False
                target_node.is_unreachable = True
                return False
            pt = edge_data.get("click_point")
            if pt:
                self.driver.tap(int(pt[0]), int(pt[1]))
            if self.settle_s > 0:
                time.sleep(self.settle_s)
            _, _, fp_hop = self._capture_state()
            if self._find_matching_node(fp_hop) is not self.nodes[v]:
                edge_data["is_reliable"] = False
                target_node.is_unreachable = True
                return False
        return True

    def _find_scrollable_direction(self, tree: Any) -> str | None:
        from mat_shared.detection.l1 import collect_visible_nodes

        if tree is None:
            return None
        for n in collect_visible_nodes(tree):
            if not getattr(n, "scrollable", False):
                continue
            cls_low = str(getattr(n, "cls", "") or "").lower()
            if "horizontal" in cls_low or "viewpager" in cls_low:
                return "LEFT"
            return "UP"
        return None

    def _pick_target_assert_text(
        self,
        after_fp: PageFingerprint,
        after_tree: Any,
        *,
        expected_echo: str = "",
    ) -> str:
        """P0-3: Extract real visible content text on destination screen for strong business assertions."""
        from mat_shared.detection.l1 import collect_visible_nodes

        if expected_echo and after_tree is not None:
            echo_clean = expected_echo.strip()
            if len(echo_clean) >= 2:
                for n in collect_visible_nodes(after_tree):
                    if n.text and echo_clean in n.text:
                        return echo_clean
        if after_fp.nav_title and len(after_fp.nav_title.strip()) >= 2:
            return after_fp.nav_title.strip()
        if after_fp.key_texts:
            return after_fp.key_texts[0].strip()
        return ""

    def _try_auto_login(
        self,
        shot: bytes,
        tree: Any,
        fp: PageFingerprint,
        summary: ExplorationSummary,
    ) -> bool:
        """Detect login screens and automatically log in using the project's Dynamic Account Pool."""
        login_info = _analyze_login_screen(tree)
        if login_info is None:
            return False

        # Fix #3: Use stable (activity, has_password_input) key so typing/checkbox changes never reset attempt count!
        login_stage_key = f"{fp.activity}|pwd={int(login_info['password_input'] is not None)}"
        prev_attempts = self._login_attempts_by_fp.get(login_stage_key, 0)
        if prev_attempts >= 2:
            if prev_attempts == 2:
                self._login_attempts_by_fp[login_stage_key] = 3
                stuck_msg = (
                    f"自动登录尝试 2 次后仍停留在登录界面（{fp.activity}），"
                    "可能触发滑块/风控校验、密码错误或安全限制，请远控完成登录后点击「我已处理，继续探索」"
                )
                self.log_fn(
                    "WARN",
                    "EXPLORE_AUTO_LOGIN_STUCK",
                    stuck_msg,
                    {"activity": fp.activity, "stage": login_stage_key},
                )
                self.driver.restore_ime()
                self._pause_ev.set()
                self.report_fn("TAKEOVER", {"reason": stuck_msg})
                return True
            return False

        # Resolve credentials: pre-acquired account -> on-demand pool acquisition -> env whitelist fallback
        acct = self.explore_account
        if acct is None and self.acquire_account_fn is not None:
            try:
                acct = self.acquire_account_fn()
                if acct:
                    self.explore_account = dict(acct)
            except Exception:
                acct = None

        username = str((acct or {}).get("username") or "").strip()
        password = str((acct or {}).get("password") or "")
        alias = str((acct or {}).get("alias") or "").strip()
        fixed_captcha = str(self.env_credential.get("fixed_captcha") or "").strip()
        if not username and self.env_credential.get("whitelist_account"):
            username = str(self.env_credential["whitelist_account"]).strip()

        if not username:
            self._login_attempts_by_fp[login_stage_key] = 3
            msg = "检测到账号登录界面，但项目「用例中心 → 动态账号池」暂无可用空闲测试账号，请先添加测试账号或远控人工登录后继续"
            self.log_fn(
                "WARN",
                "EXPLORE_ACCOUNT_POOL_EMPTY",
                msg,
                {"activity": fp.activity},
            )
            self.driver.restore_ime()
            self._pause_ev.set()
            self.report_fn("TAKEOVER", {"reason": msg})
            return True

        self._login_attempts_by_fp[login_stage_key] = prev_attempts + 1
        cur_node, clean_jpg, som_jpg = self._ensure_node_planned(shot, tree, fp, summary)

        account_input = login_info["account_input"]
        password_input = login_info["password_input"]
        captcha_input = login_info["captcha_input"]
        agreement_cb = login_info["agreement_cb"]
        submit_btn = login_info["submit_btn"]
        mode_switch_btn = login_info["mode_switch_btn"]

        # If phone-only login page (e.g. QQ手机号登录页) but pool account is non-phone with password,
        # switch to password/account login mode first (e.g. QQ号登录 / 密码登录)!
        if (
            account_input is not None
            and password_input is None
            and _looks_like_phone_input(account_input)
            and not _PHONE_RE.match(username)
            and mode_switch_btn is not None
        ):
            sx, sy = mode_switch_btn.bounds.center
            sw_label = (mode_switch_btn.text or mode_switch_btn.desc or "账号密码登录").strip()
            self.log_fn(
                "INFO",
                "EXPLORE_LOGIN_SWITCH_MODE",
                f"动态账号池账号「{alias or username}」非手机号格式，自动切换至「{sw_label}」登录模式",
                {"alias": alias, "switch_button": sw_label},
            )
            self.driver.tap(sx, sy)
            summary.steps_executed += 1
            if self.settle_s > 0:
                time.sleep(max(0.8, self.settle_s))
            after_shot, after_tree, after_fp = self._capture_state()
            to_node, next_clean, next_som = self._ensure_node_planned(
                after_shot, after_tree, after_fp, summary
            )
            edge_rec = {
                "id": new_id(),
                "from_node_id": cur_node.id,
                "to_node_id": to_node.id,
                "action_label": f"点击 {sw_label}",
                "dsl_step_json": {
                    "action": "TAP",
                    "desc": f"切换登录方式「{sw_label}」",
                    "locators": _node_to_dsl_locators(mode_switch_btn),
                    "page_hint": {
                        "activity": fp.activity,
                        "structure_simhash": fp.structure_simhash,
                    },
                    "target_assert_text": self._pick_target_assert_text(after_fp, after_tree),
                },
                "is_effective": True,
                "is_reliable": True,
                "click_point": [sx, sy],
            }
            self.edges.append(edge_rec)
            if not self.graph.has_edge(cur_node.id, to_node.id):
                self.graph.add_edge(cur_node.id, to_node.id, **edge_rec)
            self.report_fn("EDGE", edge_rec)
            self.report_fn(
                "STEP",
                {
                    "steps_executed": summary.steps_executed,
                    "outcome": "CONTINUE",
                    "from_page": cur_node.page_name,
                    "to_page": to_node.page_name,
                    "action": f"切换登录模式：{sw_label}",
                    "pages_covered": len(self.nodes),
                    "bugs_found": summary.bugs_found,
                    "clean_b64": base64.b64encode(next_clean or clean_jpg).decode("ascii")
                    if (next_clean or clean_jpg)
                    else "",
                    "som_b64": base64.b64encode(next_som or som_jpg).decode("ascii")
                    if (next_som or som_jpg)
                    else "",
                },
            )
            return True

        self.log_fn(
            "INFO",
            "EXPLORE_AUTO_LOGIN_START",
            f"检测到登录界面，开始使用动态账号池账号「{alias or 'whitelist'}」({username}) 自动完成登录",
            {"alias": alias, "username": username, "activity": fp.activity},
        )

        # Opt 2: Collect all atomic login sub-steps into a single composite_steps list attached to the
        # outgoing submit transition edge (never fractures login into 3 unusable detached drafts!).
        composite_login_steps: list[dict[str, Any]] = []

        # 1. Input username / phone / email (skip re-typing if already filled with exact username!)
        user_var = f"{{{{account.{alias}.username}}}}" if alias else username
        if (
            account_input is not None
            and username
            and (account_input.text or "").strip() != username
        ):
            ux, uy = account_input.bounds.center
            self.driver.tap(ux, uy)
            if self.settle_s > 0:
                time.sleep(min(0.4, self.settle_s))
            self.driver.input_text(username, clear=True)
            summary.steps_executed += 1
            composite_login_steps.append(
                {
                    "action": "INPUT_TEXT",
                    "desc": f"从动态账号池输入账号「{alias or username}」",
                    "text": user_var,
                    "locators": _node_to_dsl_locators(account_input),
                    "page_hint": {
                        "activity": fp.activity,
                        "structure_simhash": fp.structure_simhash,
                    },
                }
            )

        # 2. Input password (wait for OEM secure keyboard before AndroidDriver.input_text bypasses it!)
        if password_input is not None and password:
            px, py = password_input.bounds.center
            self.driver.tap(px, py)
            if self.settle_s > 0:
                time.sleep(max(0.6, self.settle_s))
            self.driver.input_text(password, clear=True)
            if self.settle_s > 0:
                time.sleep(0.4)
            summary.steps_executed += 1
            pwd_var = f"{{{{account.{alias}.password}}}}" if alias else "******"
            composite_login_steps.append(
                {
                    "action": "INPUT_TEXT",
                    "desc": f"从动态账号池输入密码「{alias or '测试账号'}」",
                    "text": pwd_var,
                    "secure": True,
                    "locators": _node_to_dsl_locators(password_input),
                    "page_hint": {
                        "activity": fp.activity,
                        "structure_simhash": fp.structure_simhash,
                    },
                }
            )

        # 3. Input fixed captcha if visible & configured
        if captcha_input is not None and fixed_captcha:
            cx_c, cy_c = captcha_input.bounds.center
            self.driver.tap(cx_c, cy_c)
            if self.settle_s > 0:
                time.sleep(min(0.3, self.settle_s))
            self.driver.input_text(fixed_captcha, clear=True)
            summary.steps_executed += 1
            composite_login_steps.append(
                {
                    "action": "INPUT_TEXT",
                    "desc": "输入固定验证码",
                    "text": "{{env.fixed_captcha}}",
                    "secure": True,
                    "locators": _node_to_dsl_locators(captcha_input),
                    "page_hint": {
                        "activity": fp.activity,
                        "structure_simhash": fp.structure_simhash,
                    },
                }
            )

        # 4. Check privacy/service agreement checkbox if unchecked
        if agreement_cb is not None and not agreement_cb.checked:
            ax, ay = agreement_cb.bounds.center
            self.driver.tap(ax, ay)
            summary.steps_executed += 1
            if self.settle_s > 0:
                time.sleep(min(0.3, self.settle_s))
            composite_login_steps.append(
                {
                    "action": "TAP",
                    "desc": "勾选用户协议与隐私政策",
                    "locators": _node_to_dsl_locators(agreement_cb),
                    "page_hint": {
                        "activity": fp.activity,
                        "structure_simhash": fp.structure_simhash,
                    },
                }
            )

        # 5. Tap primary login/submit button + wait for UI stabilization (no black transition frames!)
        if submit_btn is not None:
            bx, by = submit_btn.bounds.center
            btn_lbl = (submit_btn.text or submit_btn.desc or "登录").strip()
            self.driver.tap(bx, by)
            summary.steps_executed += 1
            if self.settle_s > 0:
                time.sleep(max(2.0, self.settle_s * 3))
            after_shot, after_tree, after_fp = self._capture_stable_state(max_wait_s=5.0)
            self._check_l1_bugs(after_shot, after_tree, after_fp, summary)
            after_flat = " ".join(
                n.text for n in collect_visible_nodes(after_tree) if getattr(n, "text", "")
            )
            if any(kw in after_flat for kw in _TAKEOVER_KEYWORDS):
                msg_v = f"已提交账号「{alias or username}」登录，触发安全/滑块/短信校验（{after_fp.activity}），请远控通过校验后点击「我已处理，继续探索」"
                self.log_fn(
                    "WARN",
                    "EXPLORE_LOGIN_NEED_VERIFY",
                    msg_v,
                    {"activity": after_fp.activity},
                )
                self.driver.restore_ime()
                self._pause_ev.set()
                self.report_fn("TAKEOVER", {"reason": msg_v})
                return True

            to_node, next_clean, next_som = self._ensure_node_planned(
                after_shot, after_tree, after_fp, summary
            )
            left_login = _analyze_login_screen(after_tree) is None
            submit_step = {
                "action": "TAP",
                "desc": f"提交登录「{btn_lbl}」",
                "locators": _node_to_dsl_locators(submit_btn),
                "page_hint": {
                    "activity": fp.activity,
                    "structure_simhash": fp.structure_simhash,
                },
            }
            composite_login_steps.append(submit_step)
            edge_sub = {
                "id": new_id(),
                "from_node_id": cur_node.id,
                "to_node_id": to_node.id,
                "action_label": f"账号登录({alias or username})→{btn_lbl}",
                "dsl_step_json": {
                    **submit_step,
                    "composite_steps": composite_login_steps,
                    "target_assert_text": self._pick_target_assert_text(after_fp, after_tree),
                },
                "is_effective": True,
                "is_reliable": True,
                "click_point": [bx, by],
            }
            self.edges.append(edge_sub)
            if not self.graph.has_edge(cur_node.id, to_node.id):
                self.graph.add_edge(cur_node.id, to_node.id, **edge_sub)
            self.report_fn("EDGE", edge_sub)
            self._last_node_id = to_node.id
            self.report_fn(
                "STEP",
                {
                    "steps_executed": summary.steps_executed,
                    "outcome": "CONTINUE",
                    "from_page": cur_node.page_name,
                    "to_page": to_node.page_name,
                    "action": f"自动登录({alias or username}) → {btn_lbl}",
                    "pages_covered": len(self.nodes),
                    "bugs_found": summary.bugs_found,
                    "clean_b64": base64.b64encode(next_clean or clean_jpg).decode("ascii")
                    if (next_clean or clean_jpg)
                    else "",
                    "som_b64": base64.b64encode(next_som or som_jpg).decode("ascii")
                    if (next_som or som_jpg)
                    else "",
                },
            )
            self.log_fn(
                "INFO",
                "EXPLORE_AUTO_LOGIN_SUCCESS" if left_login else "EXPLORE_AUTO_LOGIN_DONE",
                (
                    f"已使用动态账号池账号「{alias or 'whitelist'}」({username}) 成功离开登录页，进入：{to_node.page_name}"
                    if left_login
                    else f"已使用动态账号池账号「{alias or 'whitelist'}」({username}) 提交登录，当前页面：{to_node.page_name}"
                ),
                {
                    "alias": alias,
                    "username": username,
                    "to_page": to_node.page_name,
                    "left_login": left_login,
                },
            )
        return True

    def _capture_stable_state(
        self, max_wait_s: float = 3.0
    ) -> tuple[bytes, Any, PageFingerprint]:
        """Opt 1: Wait until UI finishes animating and is not a black transition frame before capturing."""
        shot, tree, fp = self._capture_state()
        if self.settle_s <= 0:
            return shot, tree, fp
        deadline = time.monotonic() + max_wait_s
        prev_hash = compute_dhash_64(shot)
        prev_act = fp.activity
        while time.monotonic() < deadline:
            time.sleep(0.5)
            shot2, tree2, fp2 = self._capture_state()
            h2 = compute_dhash_64(shot2)
            stable = (
                fp2.activity == prev_act
                and hash_hamming_64(prev_hash, h2) <= 3
                and not _is_dark_transition_frame(shot2)
            )
            shot, tree, fp = shot2, tree2, fp2
            if stable:
                break
            prev_hash = h2
            prev_act = fp2.activity
        return shot, tree, fp

    def _wait_for_app_ready(self, max_wait_s: float = 6.0) -> None:
        """Opt 1: Wait until target app package enters foreground & leaves black splash/launcher."""
        if self.settle_s <= 0:
            return
        deadline = time.monotonic() + max_wait_s
        while time.monotonic() < deadline:
            try:
                pg = self.driver.current_page()
                if pg.package == self.app_id:
                    shot = self.driver.screenshot(quality=50)
                    if not _is_dark_transition_frame(shot):
                        return
            except Exception:
                pass
            time.sleep(0.5)

    def _stitch_async_transition_if_needed(self, cur_node: ExploredNode, fp: PageFingerprint) -> None:
        """Opt 1: If delayed async jump moved us from _last_node_id to a new node, auto-stitch a WAIT edge."""
        prev_id = self._last_node_id
        if (
            prev_id
            and prev_id in self.nodes
            and prev_id != cur_node.id
            and not self.graph.has_edge(prev_id, cur_node.id)
        ):
            wait_edge = {
                "id": new_id(),
                "from_node_id": prev_id,
                "to_node_id": cur_node.id,
                "action_label": "等待页面异步跳转",
                "dsl_step_json": {
                    "action": "WAIT",
                    "desc": f"等待异步进入「{cur_node.page_name}」",
                    "duration_ms": 1500,
                    "page_hint": {
                        "activity": fp.activity,
                        "structure_simhash": fp.structure_simhash,
                    },
                },
                "is_effective": True,
                "is_reliable": True,
                "click_point": None,
            }
            self.edges.append(wait_edge)
            self.graph.add_edge(prev_id, cur_node.id, **wait_edge)
            self.report_fn("EDGE", wait_edge)

    def run(self) -> ExplorationSummary:
        t0 = time.monotonic()
        summary = ExplorationSummary(status="FINISHED")
        consecutive_escapes = 0

        # P0-1 + Opt 1: Cold-start via stop() before launch() and wait until target package is foreground & rendered
        try:
            self.driver.stop(self.app_id)
            if self.settle_s > 0:
                time.sleep(0.3)
        except Exception:
            pass
        self.driver.launch(self.app_id)
        self._wait_for_app_ready(max_wait_s=6.0)

        try:
            while (
                not self._stop_ev.is_set()
                and summary.steps_executed < self.max_steps
                and (time.monotonic() - t0) < self.max_duration_s
                and self._tokens_used < self.token_budget
            ):
                if self._pause_ev.is_set():
                    self.driver.restore_ime()
                    while self._pause_ev.is_set() and not self._stop_ev.is_set():
                        time.sleep(0.15)
                    if self._stop_ev.is_set():
                        break

                shot, tree, fp = self._capture_state()
                if self._dismiss_popups_if_any(tree):
                    shot, tree, fp = self._capture_stable_state(max_wait_s=2.0)

                cur_page = self.driver.current_page()
                if cur_page.package and cur_page.package != self.app_id:
                    consecutive_escapes += 1
                    if consecutive_escapes >= 3:
                        summary.status = "STOPPED"
                        break
                    self.driver.launch(self.app_id)
                    self._wait_for_app_ready(max_wait_s=4.0)
                    continue
                consecutive_escapes = 0

                if fp.activity in self.activity_blacklist:
                    self.driver.press_key("BACK")
                    if self.settle_s > 0:
                        time.sleep(self.settle_s)
                    continue

                flat_txt = " ".join(
                    n.text for n in [tree, *(tree.children or [])] if getattr(n, "text", "")
                )
                if any(kw in flat_txt for kw in _TAKEOVER_KEYWORDS):
                    self.driver.restore_ime()
                    self._pause_ev.set()
                    self.report_fn(
                        "TAKEOVER",
                        {"reason": f"检测到人工校验页面（{fp.activity}），请远控处理后继续"},
                    )
                    continue

                # Auto-login from project Dynamic Account Pool when an account login screen is reached
                if self._try_auto_login(shot, tree, fp, summary):
                    continue

                cur_node, clean_jpg, som_jpg = self._ensure_node_planned(shot, tree, fp, summary)
                self._stitch_async_transition_if_needed(cur_node, fp)
                self._last_node_id = cur_node.id
                next_item = cur_node.next_untried_item()

                if next_item is None and not cur_node.has_swiped:
                    swipe_dir = self._find_scrollable_direction(tree)
                    if swipe_dir is not None:
                        cur_node.has_swiped = True
                        before_sw = compute_dhash_64(shot)
                        info_sw = self.driver.device_info()
                        sw_w, sw_h = info_sw.screen_width, info_sw.screen_height
                        if swipe_dir == "LEFT":
                            self.driver.swipe(
                                int(sw_w * 0.82),
                                int(sw_h * 0.5),
                                int(sw_w * 0.18),
                                int(sw_h * 0.5),
                                320,
                            )
                        else:
                            self.driver.swipe(
                                int(sw_w * 0.5),
                                int(sw_h * 0.72),
                                int(sw_w * 0.5),
                                int(sw_h * 0.28),
                                320,
                            )
                        summary.steps_executed += 1
                        if self.settle_s > 0:
                            time.sleep(self.settle_s)
                        after_shot, after_tree, after_fp = self._capture_state()
                        after_sw = compute_dhash_64(after_shot)
                        if not (
                            hash_hamming_64(before_sw, after_sw) <= 2
                            and after_fp.exact_hash == fp.exact_hash
                        ):
                            to_node, _, _ = self._ensure_node_planned(
                                after_shot, after_tree, after_fp, summary
                            )
                            t_assert = self._pick_target_assert_text(after_fp, after_tree)
                            sw_step: dict[str, Any] = {
                                "action": "SWIPE",
                                "desc": f"页面滑动（{swipe_dir}）",
                                "direction": swipe_dir,
                                "page_hint": {
                                    "activity": fp.activity,
                                    "structure_simhash": fp.structure_simhash,
                                },
                            }
                            if t_assert:
                                sw_step["target_assert_text"] = t_assert
                            edge_rec = {
                                "id": new_id(),
                                "from_node_id": cur_node.id,
                                "to_node_id": to_node.id,
                                "action_label": f"滑动 {swipe_dir}",
                                "dsl_step_json": sw_step,
                                "is_effective": True,
                                "is_reliable": True,
                                "click_point": [sw_w // 2, sw_h // 2],
                            }
                            self.edges.append(edge_rec)
                            if not self.graph.has_edge(cur_node.id, to_node.id):
                                self.graph.add_edge(cur_node.id, to_node.id, **edge_rec)
                            self.report_fn("EDGE", edge_rec)
                        continue

                if next_item is None:
                    target = next(
                        (
                            n
                            for n in self.nodes.values()
                            if n.id != cur_node.id
                            and not n.is_unreachable
                            and n.next_untried_item() is not None
                        ),
                        None,
                    )
                    if target is None:
                        break
                    if not self._navigate_to_node(cur_node, target):
                        self._last_node_id = None
                        continue
                    self._last_node_id = target.id
                    continue

                mid = int(next_item["mark_id"])
                ctrl = cur_node.controls_by_mark[mid]
                if matches_high_risk_word(ctrl, self.high_risk_words):
                    cur_node.tried_marks.add(mid)
                    summary.guard_blocks += 1
                    continue

                before_hash = compute_dhash_64(shot)
                cx, cy = int(ctrl["center"][0]), int(ctrl["center"][1])
                cur_node.tried_marks.add(mid)
                is_editable = bool(ctrl.get("editable"))
                step_action = "INPUT_TEXT" if is_editable else "TAP"
                sample_text = _sample_input_for_control(ctrl) if is_editable else ""
                if is_editable:
                    self.driver.tap(cx, cy)
                    if self.settle_s > 0:
                        time.sleep(min(0.4, self.settle_s))
                    # Read-only Picker/Dropdown EditText (e.g. "Select an item...") opens a modal dialog on tap!
                    # Detect page change after tap BEFORE typing so picker triggers record as TAP, not INPUT_TEXT.
                    mid_shot, mid_tree, mid_fp = self._capture_state()
                    if not is_same_page(fp, mid_fp, max_distance=6):
                        is_editable = False
                        step_action = "TAP"
                        sample_text = ""
                    else:
                        self.driver.input_text(sample_text, clear=True)
                else:
                    self.driver.tap(cx, cy)
                summary.steps_executed += 1
                if self.settle_s > 0:
                    time.sleep(self.settle_s)

                after_shot, after_tree, after_fp = self._capture_stable_state(max_wait_s=2.5)
                self._check_l1_bugs(after_shot, after_tree, after_fp, summary)
                after_hash = compute_dhash_64(after_shot)

                to_page_name = cur_node.page_name
                display_clean = clean_jpg
                display_som = som_jpg
                no_change = (
                    hash_hamming_64(before_hash, after_hash) <= 2
                    and after_fp.exact_hash == fp.exact_hash
                )
                if no_change:
                    outcome = "INEFFECTIVE"
                    cur_node.ineffective_marks.add(mid)
                else:
                    outcome = "CONTINUE"
                    to_node, next_clean, next_som = self._ensure_node_planned(
                        after_shot, after_tree, after_fp, summary
                    )
                    self._last_node_id = to_node.id
                    to_page_name = to_node.page_name
                    if next_clean:
                        display_clean = next_clean
                    if next_som:
                        display_som = next_som
                    # Count duplicate resource-ids on current page so generic/list IDs yield to unique text/desc (P0-2)
                    id_counts: dict[str, int] = {}
                    for c_item in cur_node.controls_by_mark.values():
                        cid_v = str(c_item.get("id") or "")
                        if cid_v:
                            id_counts[cid_v] = id_counts.get(cid_v, 0) + 1

                    # Record executable TAP or INPUT_TEXT edge (P1-2: keep meaningful INPUT_TEXT steps!)
                    echo_hint = sample_text if is_editable else str(ctrl.get("text") or "")
                    target_assert = self._pick_target_assert_text(
                        after_fp, after_tree, expected_echo=echo_hint
                    )
                    dsl_step = _build_native_step_from_control(
                        ctrl,
                        fp,
                        id_counts=id_counts,
                        action=step_action,
                        input_text=sample_text,
                        target_assert_text=target_assert,
                    )
                    label = ctrl.get("text") or ctrl.get("desc") or ctrl.get("id_tail") or f"#{mid}"
                    action_lbl = f"输入 {label}={sample_text}" if is_editable else f"点击 {label}"
                    edge_rec = {
                        "id": new_id(),
                        "from_node_id": cur_node.id,
                        "to_node_id": to_node.id,
                        "action_label": action_lbl,
                        "dsl_step_json": dsl_step,
                        "is_effective": True,
                        "is_reliable": True,
                        "click_point": [cx, cy],
                    }
                    self.edges.append(edge_rec)
                    if not self.graph.has_edge(cur_node.id, to_node.id):
                        self.graph.add_edge(cur_node.id, to_node.id, **edge_rec)
                    self.report_fn("EDGE", edge_rec)

                self.report_fn(
                    "NODE",
                    {"id": cur_node.id, "controls_tried": len(cur_node.tried_marks)},
                )
                self.report_fn(
                    "STEP",
                    {
                        "steps_executed": summary.steps_executed,
                        "outcome": outcome,
                        "from_page": cur_node.page_name,
                        "to_page": to_page_name,
                        "action": f"点击 {ctrl.get('text') or ctrl.get('id_tail') or mid}",
                        "pages_covered": len(self.nodes),
                        "bugs_found": summary.bugs_found,
                        "clean_b64": base64.b64encode(display_clean).decode("ascii")
                        if display_clean
                        else "",
                        "som_b64": base64.b64encode(display_som).decode("ascii")
                        if display_som
                        else "",
                    },
                )
        finally:
            try:
                self.driver.restore_ime()
            except Exception:
                pass
            if self._stop_ev.is_set():
                summary.status = "STOPPED"
            summary.nodes = self.nodes
            summary.edges = self.edges
            self.report_fn("FINISH", {"status": summary.status})

        return summary
