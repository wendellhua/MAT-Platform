"""Deterministic MobileDSL v1 execution engine & L1 step detector (M06 / M07 / F06 / F07)."""

from __future__ import annotations

import gzip
import io
import json
import re
import threading
import time
import zipfile
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import httpx

from mat_shared.detection.l1 import (
    analyze_blank_screen,
    compute_dhash_64,
    detect_error_texts,
    has_loading_indicator,
    hash_hamming_64,
    parse_logcat_events,
)
from mat_shared.dsl.models import ActionType, DSLStep, MobileDSLCase
from mat_shared.dsl.vars import VariableContext, mask_sensitive, render_text
from mat_shared.ids import utc_now_iso
from mat_shared.rules.scoring import attribute_failure_by_rule
from mat_shared.ui.fingerprint import compute_page_fingerprint
from mat_worker.drivers.base import MobileDeviceDriver
from mat_worker.executor.locator import DisabledHealer, HealerProtocol, PhasedLocator
from mat_worker.vision.executor import VisionExecutor, image_bytes_to_webp


@dataclass
class StepExecutionRecord:
    step_order: int
    step_id: str
    action: str
    desc_text: str
    status: str  # PASSED | HEALED | FAILED | SKIPPED
    locator_tier: str = ""
    locator_used: str = ""
    locator_attempts: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    l1_signals: list[dict[str, Any]] = field(default_factory=list)
    tap_point: dict[str, Any] | None = None
    vision_queue_ms: int = 0
    duration_ms: int = 0
    started_at: str = ""
    ended_at: str = ""
    page_fingerprint: str = ""
    screenshot_before_webp: bytes | None = None
    reuse_before_ref: str = ""
    screenshot_after_webp: bytes | None = None
    som_image_webp: bytes | None = None
    hierarchy_gz: bytes | None = None
    heal_suggestion: dict[str, Any] | None = None
    ai_assert_result: dict[str, Any] | None = None
    ai_call_ids: list[str] = field(default_factory=list)
    error_code: str = ""
    error_message: str = ""


@dataclass
class CaseExecutionResult:
    status: str  # PASSED | HEALED_PASS | FAILED | BLOCKED | SKIPPED
    category: str = ""
    conclusion: str = ""
    cancelled_at_step_id: str | None = None
    duration_ms: int = 0
    steps: list[StepExecutionRecord] = field(default_factory=list)
    hierarchy_archive_zip: bytes | None = None


def _extract_dot_path(data: Any, path: str) -> Any:
    cur = data
    for seg in path.split("."):
        if isinstance(cur, dict) and seg in cur:
            cur = cur[seg]
        elif isinstance(cur, list) and seg.isdigit() and int(seg) < len(cur):
            cur = cur[int(seg)]
        else:
            return None
    return cur


class CaseExecutor:
    """Executes a single MobileDSLCase deterministically on any MobileDeviceDriver (Android or Fake)."""

    def __init__(
        self,
        driver: MobileDeviceDriver,
        vision: VisionExecutor,
        *,
        healer: HealerProtocol | None = None,
        ai_client: Any = None,
        project_rules: dict[str, Any] | None = None,
        subcase_resolver: Callable[[str], MobileDSLCase | None] | None = None,
        logcat_tail_fn: Callable[[int], list[str]] | None = None,
        on_step_done: Callable[[StepExecutionRecord], str] | None = None,
        allowed_deeplink_schemes: set[str] | None = None,
        blank_confirm_delay_s: float = 1.5,
        long_loading_threshold_s: float = 15.0,
        poll_interval_s: float = 0.6,
        after_action_wait_s: float = 0.3,
        shared_patrolled_pages: set[str] | None = None,
        shared_l2_popup_checked: set[str] | None = None,
    ) -> None:
        self.driver = driver
        self.vision = vision
        self.healer = healer or DisabledHealer()
        self.ai_client = ai_client
        self.rules = project_rules or {}
        self.subcase_resolver = subcase_resolver
        self.logcat_tail_fn = logcat_tail_fn
        self.on_step_done = on_step_done
        self.allowed_schemes = {"http", "https"} | (allowed_deeplink_schemes or set())
        self.blank_confirm_delay_s = blank_confirm_delay_s
        self.long_loading_threshold_s = long_loading_threshold_s
        self.after_action_wait_s = after_action_wait_s
        self._shared_patrolled_pages = shared_patrolled_pages
        self._shared_l2_popup_checked = shared_l2_popup_checked

        l2_popup_cb = None
        if self.ai_client is not None and self.rules.get("l2_enabled", False):
            import base64 as _b64

            from mat_shared.ui.som import build_som_annotation

            def _l2_popup_cb(shot_bytes: bytes, tree_obj: Any, step_id: str) -> dict[str, Any]:
                som = build_som_annotation(shot_bytes, tree_obj)
                return self.ai_client.l2_popup(
                    {
                        "step_id": step_id,
                        "clean_image_b64": _b64.b64encode(som.clean_jpeg).decode("ascii"),
                        "som_image_b64": _b64.b64encode(som.som_jpeg).decode("ascii"),
                        "controls_list": som.controls,
                    }
                )

            l2_popup_cb = _l2_popup_cb

        self.locator = PhasedLocator(
            driver,
            vision,
            healer=self.healer,
            popup_rules=self.rules.get("popup_rules"),
            poll_interval_s=poll_interval_s,
            l2_popup_fn=l2_popup_cb,
            l2_popup_checked=self._shared_l2_popup_checked,
        )

    def execute_case(
        self,
        dsl_case: MobileDSLCase,
        ctx: VariableContext,
        *,
        cancel_event: threading.Event | None = None,
    ) -> CaseExecutionResult:
        t0 = time.perf_counter()
        result = CaseExecutionResult(status="PASSED")
        step_counter = [0]
        state: dict[str, Any] = {
            "prev_after_hash": None,
            "prev_after_ref": "",
            "used_tier5": False,
            "has_p0_bug": False,
            "failed_error_code": "",
            "failed_reason": "",
            "failed_signals": [],
            "launch_ts": 0.0,
            "loading_page_fp": "",
            "loading_since": None,
            "patrolled_pages": (
                self._shared_patrolled_pages if self._shared_patrolled_pages is not None else set()
            ),
            "hierarchy_entries": {},
        }

        def _run_step_list(steps: list[DSLStep], phase: str, depth: int = 0) -> bool:
            """Return True if all steps succeeded (or continued), False if aborted."""
            for step in steps:
                if cancel_event is not None and cancel_event.is_set() and phase != "teardown":
                    result.status = "SKIPPED"
                    result.cancelled_at_step_id = step.id
                    result.conclusion = f"任务在步骤 {step.id} 前被取消，记为 SKIPPED"
                    return False

                if step.action == ActionType.CALL_CASE:
                    if depth >= 3:
                        state["failed_error_code"] = "DSL_INVALID"
                        state["failed_reason"] = "CALL_CASE 嵌套超过 3 层"
                        return False
                    sub = (
                        self.subcase_resolver(step.case_ref or "")
                        if self.subcase_resolver
                        else None
                    )
                    if sub is None:
                        state["failed_error_code"] = "DSL_INVALID"
                        state["failed_reason"] = f"未找到引用子用例 {step.case_ref}"
                        return False
                    ok_sub = _run_step_list(sub.steps, phase, depth + 1)
                    if not ok_sub and step.on_fail == "stop":
                        return False
                    continue

                step_counter[0] += 1
                rec = self._execute_single_step(step, step_counter[0], dsl_case.app_id, ctx, state)
                result.steps.append(rec)

                # Callback uploads artifacts and returns saved screenshot_after_path ref
                after_ref = ""
                if self.on_step_done is not None:
                    after_ref = self.on_step_done(rec) or ""
                if after_ref:
                    state["prev_after_ref"] = after_ref

                if cancel_event is not None and cancel_event.is_set() and phase != "teardown":
                    result.status = "SKIPPED"
                    result.cancelled_at_step_id = step.id
                    result.conclusion = (
                        f"任务在执行完步骤 {step.id} 后被取消，记为 SKIPPED（不算失败）"
                    )
                    return False

                if rec.status == "HEALED":
                    state["used_tier5"] = True
                if any(s.get("signal") in ("CRASH", "NATIVE_CRASH", "ANR") for s in rec.l1_signals):
                    state["has_p0_bug"] = True
                    state["failed_signals"].extend(s.get("signal", "") for s in rec.l1_signals)
                    state["failed_reason"] = f"步骤 {step.id} 触发 P0 严重缺陷"
                    return False

                if rec.status == "FAILED" and step.on_fail == "stop":
                    state["failed_error_code"] = rec.error_code
                    state["failed_reason"] = rec.error_message
                    state["failed_signals"].extend(s.get("signal", "") for s in rec.l1_signals)
                    return False
            return True

        setup_ok = True
        steps_ok = True
        try:
            if dsl_case.setup:
                setup_ok = _run_step_list(dsl_case.setup, "setup")
            if setup_ok and result.status != "SKIPPED":
                steps_ok = _run_step_list(dsl_case.steps, "steps")
        finally:
            # PRD FR-F06-01 & FR-F06-08: teardown ALWAYS executes and IME ALWAYS restores
            if dsl_case.teardown:
                _run_step_list(dsl_case.teardown, "teardown")
            try:
                self.driver.restore_ime()
            except Exception:
                pass

        # Pack case_run XMLs into single .zip archive (PRD 4.4 #11 / FR-F06-03)
        if state["hierarchy_entries"]:
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                for fname, payload_bytes in state["hierarchy_entries"].items():
                    zf.writestr(fname, payload_bytes)
            result.hierarchy_archive_zip = buf.getvalue()

        result.duration_ms = int((time.perf_counter() - t0) * 1000)

        if result.status == "SKIPPED":
            return result
        if not setup_ok:
            result.status = "BLOCKED"
            cat, reason = attribute_failure_by_rule(
                state["failed_signals"], state["failed_error_code"]
            )
            result.category = cat
            result.conclusion = state["failed_reason"] or reason or "前置 setup 失败"
        elif not steps_ok or state["has_p0_bug"]:
            result.status = "FAILED"
            cat, reason = attribute_failure_by_rule(
                state["failed_signals"], state["failed_error_code"]
            )
            result.category = cat
            result.conclusion = state["failed_reason"] or reason or "步骤执行失败"
        elif state["used_tier5"]:
            result.status = "HEALED_PASS"
            result.conclusion = "全部步骤通过，但使用了 Tier 5 自愈，需人工复核"
        else:
            result.status = "PASSED"
            result.conclusion = "全部步骤与断言确定性通过（LLM 调用 0 次）"

        return result

    def _execute_single_step(
        self,
        step: DSLStep,
        step_order: int,
        app_id: str,
        ctx: VariableContext,
        state: dict[str, Any],
    ) -> StepExecutionRecord:
        t_step = time.perf_counter()
        started_iso = utc_now_iso()
        rec = StepExecutionRecord(
            step_order=step_order,
            step_id=step.id,
            action=step.action.value,
            desc_text=step.desc,
            status="PASSED",
            started_at=started_iso,
        )

        pid_before = self.driver.app_pid(app_id) if app_id else None
        before_raw: bytes | None = None
        before_hash: int | None = None
        before_fp_exact: str = ""

        def _capture_before() -> None:
            nonlocal before_raw, before_hash, before_fp_exact
            before_raw = self.driver.screenshot(quality=75)
            before_hash = compute_dhash_64(before_raw)
            if (
                state["prev_after_hash"] is not None
                and hash_hamming_64(before_hash, state["prev_after_hash"]) <= 2
            ):
                rec.reuse_before_ref = state["prev_after_ref"]
            else:
                rec.screenshot_before_webp = image_bytes_to_webp(before_raw)
            try:
                bt = self.driver.hierarchy()
                bp = self.driver.current_page()
                before_fp_exact = compute_page_fingerprint(bt, bp.activity).exact_hash
            except Exception:
                pass
            self.driver.reset_toast()

        try:
            act = step.action
            if act == ActionType.LAUNCH_APP:
                if step.clear_data and app_id:
                    self.driver.clear_data(app_id)
                _capture_before()
                # P0-1: Always cold-start via stop() before launch() to isolate each case from prior dirty state
                if app_id:
                    try:
                        self.driver.stop(app_id)
                        if self.after_action_wait_s > 0:
                            time.sleep(0.25)
                    except Exception:
                        pass
                self.driver.launch(app_id)
                state["launch_ts"] = time.monotonic()

            elif act == ActionType.STOP_APP:
                _capture_before()
                if app_id:
                    self.driver.stop(app_id)

            elif act == ActionType.RESTART_APP:
                _capture_before()
                if app_id:
                    self.driver.stop(app_id)
                    self.driver.launch(app_id)
                    state["launch_ts"] = time.monotonic()

            elif act == ActionType.WAIT:
                _capture_before()
                time.sleep((step.duration_ms or 500) / 1000.0)

            elif act == ActionType.PRESS_KEY:
                _capture_before()
                self.driver.press_key(step.key or "BACK")

            elif act == ActionType.OPEN_DEEPLINK:
                uri, missing = render_text(step.uri or "", ctx)
                if missing:
                    raise _StepFailure("UNDEFINED_VARIABLE", f"未定义变量：{missing}")
                scheme = uri.split(":", 1)[0].lower() if ":" in uri else ""
                if scheme not in self.allowed_schemes:
                    raise _StepFailure("DSL_INVALID", f"拒绝未声明的 DeepLink scheme：{scheme}")
                _capture_before()
                # AndroidDriver exposes _shell; FakeDriver records launch
                if hasattr(self.driver, "_shell"):
                    self.driver._shell(f'am start -a android.intent.action.VIEW -d "{uri}"')
                else:
                    self.driver.launch(app_id or uri)

            elif act == ActionType.HTTP_HOOK:
                assert step.request is not None
                url, missing = render_text(step.request.url, ctx)
                if missing:
                    raise _StepFailure("UNDEFINED_VARIABLE", f"未定义变量：{missing}")
                headers = {k: render_text(v, ctx)[0] for k, v in step.request.headers.items()}
                body_json = step.request.json_body
                if body_json is not None:
                    rendered_str, m2 = render_text(json.dumps(body_json, ensure_ascii=False), ctx)
                    if m2:
                        raise _StepFailure("UNDEFINED_VARIABLE", f"未定义变量：{m2}")
                    body_json = json.loads(rendered_str)
                with httpx.Client(timeout=15.0) as client:
                    resp = client.request(step.request.method, url, headers=headers, json=body_json)
                expected = step.expect_status
                ok_code = (
                    (resp.status_code == expected) if expected else (200 <= resp.status_code < 300)
                )
                if not ok_code:
                    raise _StepFailure(
                        "HTTP_HOOK_FAILED", f"HTTP_HOOK 返回状态码 {resp.status_code}"
                    )
                if step.save_as and step.extract:
                    val = _extract_dot_path(resp.json(), step.extract)
                    ctx.runtime_vars[step.save_as] = val

            elif act in (ActionType.TAP, ActionType.DOUBLE_TAP, ActionType.LONG_PRESS):
                loc_res = self.locator.locate(step)
                self._copy_locate_meta(rec, loc_res)
                if not loc_res.found or loc_res.point is None:
                    err_code = "PAGE_MISMATCH" if loc_res.page_mismatch else "LOCATE_FAILED"
                    raise _StepFailure(err_code, f"定位失败：{step.desc}")
                _capture_before()
                x, y = loc_res.point
                rec.tap_point = {"x": x, "y": y}
                if act == ActionType.TAP:
                    self.driver.tap(x, y)
                elif act == ActionType.DOUBLE_TAP:
                    self.driver.double_tap(x, y)
                else:
                    self.driver.long_press(x, y, step.duration_ms or 800)

            elif act == ActionType.TAP_IF_EXISTS:
                loc_res = self.locator.locate(step, timeout_ms=step.timeout_ms or 1500)
                self._copy_locate_meta(rec, loc_res)
                if loc_res.found and loc_res.point is not None:
                    _capture_before()
                    x, y = loc_res.point
                    rec.tap_point = {"x": x, "y": y}
                    self.driver.tap(x, y)
                else:
                    rec.warnings.append("目标未出现，已跳过")

            elif act == ActionType.INPUT_TEXT:
                rendered, missing = render_text(step.text or "", ctx)
                if missing:
                    raise _StepFailure("UNDEFINED_VARIABLE", f"未定义变量：{missing}")
                if step.locators:
                    loc_res = self.locator.locate(step)
                    self._copy_locate_meta(rec, loc_res)
                    if not loc_res.found or loc_res.point is None:
                        raise _StepFailure("LOCATE_FAILED", f"输入框定位失败：{step.desc}")
                    _capture_before()
                    self.driver.tap(*loc_res.point)
                else:
                    _capture_before()
                self.driver.input_text(rendered, clear=step.clear)
                if step.submit:
                    self.driver.submit_ime_action()

            elif act == ActionType.CLEAR_TEXT:
                if step.locators:
                    loc_res = self.locator.locate(step)
                    self._copy_locate_meta(rec, loc_res)
                    if not loc_res.found or loc_res.point is None:
                        raise _StepFailure("LOCATE_FAILED", "CLEAR_TEXT 定位失败")
                    _capture_before()
                    self.driver.tap(*loc_res.point)
                self.driver.input_text("", clear=True)

            elif act == ActionType.SWIPE:
                _capture_before()
                info = self.driver.device_info()
                w, h = max(1, info.screen_width or 1080), max(1, info.screen_height or 2400)
                if step.from_point and step.to_point:
                    x1, y1 = int(step.from_point[0] * w), int(step.from_point[1] * h)
                    x2, y2 = int(step.to_point[0] * w), int(step.to_point[1] * h)
                else:
                    d = step.direction or "UP"
                    coords = {
                        "UP": (w // 2, int(h * 0.75), w // 2, int(h * 0.25)),
                        "DOWN": (w // 2, int(h * 0.25), w // 2, int(h * 0.75)),
                        "LEFT": (int(w * 0.8), h // 2, int(w * 0.2), h // 2),
                        "RIGHT": (int(w * 0.2), h // 2, int(w * 0.8), h // 2),
                    }
                    x1, y1, x2, y2 = coords[d]
                self.driver.swipe(x1, y1, x2, y2, step.duration_ms or 300)

            elif act == ActionType.SCROLL_TO_FIND:
                _capture_before()
                info = self.driver.device_info()
                w, h = max(1, info.screen_width or 1080), max(1, info.screen_height or 2400)
                found_loc = None
                for _ in range(step.max_swipes + 1):
                    loc_res = self.locator.locate(step, timeout_ms=800)
                    if loc_res.found:
                        found_loc = loc_res
                        break
                    self.driver.swipe(w // 2, int(h * 0.75), w // 2, int(h * 0.25), 300)
                if found_loc is None:
                    raise _StepFailure(
                        "LOCATE_FAILED", f"滚动 {step.max_swipes} 次仍未找到：{step.desc}"
                    )
                self._copy_locate_meta(rec, found_loc)

            elif act == ActionType.WAIT_FOR:
                loc_res = self.locator.locate(step, timeout_ms=step.timeout_ms or 10000)
                self._copy_locate_meta(rec, loc_res)
                if not loc_res.found:
                    raise _StepFailure("ASSERT_FAILED", f"WAIT_FOR 超时未出现：{step.desc}")

            elif act == ActionType.WAIT_GONE:
                deadline = time.monotonic() + (step.timeout_ms or 10000) / 1000.0
                while time.monotonic() < deadline:
                    loc_res = self.locator.locate(step, timeout_ms=300)
                    if not loc_res.found:
                        break
                    time.sleep(0.4)
                else:
                    raise _StepFailure("ASSERT_FAILED", f"WAIT_GONE 超时目标仍存在：{step.desc}")

            elif act == ActionType.EXTRACT_TEXT:
                loc_res = self.locator.locate(step)
                self._copy_locate_meta(rec, loc_res)
                if not loc_res.found or loc_res.node is None:
                    raise _StepFailure("LOCATE_FAILED", f"EXTRACT_TEXT 定位失败：{step.desc}")
                raw_txt = loc_res.node.text
                if step.pattern:
                    m = re.search(step.pattern, raw_txt)
                    if not m:
                        raise _StepFailure(
                            "EXTRACT_FAILED", f"正则 {step.pattern} 未匹配文本「{raw_txt}」"
                        )
                    extracted = m.group(1) if m.lastindex else m.group(0)
                else:
                    extracted = raw_txt
                assert step.save_as
                ctx.runtime_vars[step.save_as] = extracted

            elif act == ActionType.ASSERT_EXISTS:
                loc_res = self.locator.locate(step, timeout_ms=step.timeout_ms or 5000)
                self._copy_locate_meta(rec, loc_res)
                if not loc_res.found:
                    raise _StepFailure("ASSERT_FAILED", f"ASSERT_EXISTS 失败：{step.desc}")

            elif act == ActionType.ASSERT_NOT_EXISTS:
                loc_res = self.locator.locate(step, timeout_ms=step.timeout_ms or 1000)
                self._copy_locate_meta(rec, loc_res)
                if loc_res.found:
                    raise _StepFailure(
                        "ASSERT_FAILED", f"ASSERT_NOT_EXISTS 失败，元素仍存在：{step.desc}"
                    )

            elif act == ActionType.ASSERT_TEXT:
                assert step.expect is not None
                loc_res = self.locator.locate(step, timeout_ms=step.timeout_ms or 5000)
                self._copy_locate_meta(rec, loc_res)
                if not loc_res.found or loc_res.node is None:
                    raise _StepFailure("ASSERT_FAILED", f"ASSERT_TEXT 未找到目标元素：{step.desc}")
                expected_val, missing = render_text(step.expect.value, ctx)
                if missing:
                    raise _StepFailure("UNDEFINED_VARIABLE", f"未定义变量：{missing}")
                actual = loc_res.node.text
                mode = step.expect.mode
                ok = (
                    actual == expected_val
                    if mode == "equals"
                    else (
                        expected_val in actual
                        if mode == "contains"
                        else bool(re.search(expected_val, actual))
                    )
                )
                if not ok:
                    raise _StepFailure(
                        "ASSERT_FAILED",
                        f"ASSERT_TEXT 失败：期望 {mode}「{expected_val}」，实际「{actual}」",
                    )

            elif act == ActionType.ASSERT_PAGE:
                page = self.driver.current_page()
                if step.activity and step.activity not in page.activity:
                    raise _StepFailure(
                        "ASSERT_FAILED",
                        f"ASSERT_PAGE 失败：期望 {step.activity}，实际 {page.activity}",
                    )

            elif act == ActionType.AI_ASSERT:
                if self.ai_client is None:
                    raise _StepFailure("AI_DISABLED", "当前任务未配置 AI_ASSERT 服务")
                import base64 as _b64

                from mat_shared.detection.l1 import collect_visible_nodes
                from mat_shared.ui.som import resize_for_vlm

                rendered_prompt, missing = render_text(step.prompt or step.desc, ctx)
                if missing:
                    raise _StepFailure("UNDEFINED_VARIABLE", f"未定义变量：{missing}")
                _capture_before()
                shot_raw = before_raw or self.driver.screenshot(quality=75)
                rz = resize_for_vlm(shot_raw, quality=80)
                vis_texts = [
                    n.text.strip()
                    for n in collect_visible_nodes(self.driver.hierarchy())
                    if n.text and n.text.strip()
                ]
                ai_res = self.ai_client.ai_assert(
                    {
                        "step_id": step.id,
                        "prompt": rendered_prompt,
                        "clean_image_b64": _b64.b64encode(rz.jpeg_bytes).decode("ascii"),
                        "visible_texts": vis_texts[:80],
                        "orig_w": rz.orig_w,
                        "orig_h": rz.orig_h,
                        "resized_w": rz.resized_w,
                        "resized_h": rz.resized_h,
                    }
                )
                rec.ai_assert_result = ai_res
                if ai_res.get("ai_call_id"):
                    rec.ai_call_ids.append(str(ai_res["ai_call_id"]))
                if not ai_res.get("passed"):
                    raise _StepFailure(
                        "AI_ASSERT_FAILED",
                        f"AI_ASSERT 未通过（置信度 {ai_res.get('confidence', 0):.2f}）：{ai_res.get('reason', '')}",
                    )

        except _StepFailure as exc:
            rec.status = "FAILED"
            rec.error_code = exc.code
            rec.error_message = mask_sensitive(exc.message, ctx.secrets_to_mask)
        except Exception as exc:
            rec.status = "FAILED"
            rec.error_code = "U2_ERROR"
            rec.error_message = mask_sensitive(str(exc), ctx.secrets_to_mask)

        # Post-step UI settle & L1 local detection (PRD 6.3)
        if self.after_action_wait_s > 0:
            time.sleep(self.after_action_wait_s)
        self._run_post_step_l1(rec, app_id, pid_before, before_hash, before_fp_exact, state)

        rec.ended_at = utc_now_iso()
        rec.duration_ms = int((time.perf_counter() - t_step) * 1000)
        return rec

    def _copy_locate_meta(self, rec: StepExecutionRecord, loc_res: Any) -> None:
        rec.locator_tier = loc_res.tier
        rec.locator_used = loc_res.locator_used
        rec.locator_attempts.extend(loc_res.attempts)
        rec.warnings.extend(loc_res.warnings)
        rec.vision_queue_ms += loc_res.vision_queue_ms
        if getattr(loc_res, "som_image_webp", None):
            rec.som_image_webp = loc_res.som_image_webp
        if getattr(loc_res, "ai_call_ids", None):
            rec.ai_call_ids.extend(loc_res.ai_call_ids)
        if loc_res.tier == "TIER5" or getattr(loc_res, "used_l2_popup", False):
            rec.status = "HEALED"
            rec.heal_suggestion = loc_res.heal_suggestion

    def _run_post_step_l1(
        self,
        rec: StepExecutionRecord,
        app_id: str,
        pid_before: int | None,
        before_hash: int | None,
        before_fp_exact: str,
        state: dict[str, Any],
    ) -> None:
        try:
            after_raw = self.driver.screenshot(quality=75)
            after_hash = compute_dhash_64(after_raw)
            state["prev_after_hash"] = after_hash
            rec.screenshot_after_webp = image_bytes_to_webp(after_raw)
        except Exception:
            after_raw = None
            after_hash = None

        tree = None
        page_activity = ""
        try:
            tree = self.driver.hierarchy()
            page_activity = self.driver.current_page().activity
            tree_bytes = json.dumps(tree.model_dump(), ensure_ascii=False).encode("utf-8")
            rec.hierarchy_gz = gzip.compress(tree_bytes)
            state["hierarchy_entries"][f"{rec.step_order:03d}_{rec.step_id}.json"] = tree_bytes
        except Exception:
            pass

        info = self.driver.device_info()
        fp = (
            compute_page_fingerprint(
                tree, page_activity, info.screen_width or 1080, info.screen_height or 2400
            )
            if tree is not None
            else None
        )
        page_fp_str = f"{fp.activity}|{fp.structure_simhash}" if fp else page_activity
        rec.page_fingerprint = page_fp_str

        # 1. Toast + Error text (PRD 6.3.2)
        toast_msg = self.driver.get_toast(wait_s=0.3)
        extra_texts: list[str] = []
        if toast_msg:
            self.driver.reset_toast()
            rec.l1_signals.append({"signal": "TOAST", "text": toast_msg})
            extra_texts.append(toast_msg)
        if tree is not None:
            err_hits = detect_error_texts(
                tree,
                custom_phrases=self.rules.get("error_text_rules"),
                extra_texts=extra_texts,
            )
            rec.l1_signals.extend(err_hits)

        # 2. NO_CHANGE detection (only meaningful for interactive UI actions, not LAUNCH_APP/WAIT/ASSERT_*)
        if (
            rec.action not in ("LAUNCH_APP", "STOP_APP", "RESTART_APP", "WAIT")
            and not rec.action.startswith("ASSERT_")
            and rec.action != "AI_ASSERT"
            and before_hash is not None
            and after_hash is not None
            and fp is not None
            and before_fp_exact
            and hash_hamming_64(before_hash, after_hash) <= 2
            and fp.exact_hash == before_fp_exact
        ):
            rec.l1_signals.append({"signal": "NO_CHANGE", "detail": "动作前后画面与控件树无变化"})

        # 3. Content-ROI Blank Screen (skip within 3s of app launch; confirm 2x separated by 1.5s)
        if after_raw is not None and (time.monotonic() - state["launch_ts"]) >= 3.0:
            b1 = analyze_blank_screen(after_raw, tree)
            if b1["signal"] == "BLANK_SCREEN":
                if self.blank_confirm_delay_s > 0:
                    time.sleep(self.blank_confirm_delay_s)
                second_raw = self.driver.screenshot(quality=75)
                b2 = analyze_blank_screen(second_raw, tree)
                if b2["signal"] == "BLANK_SCREEN":
                    rec.l1_signals.append(
                        {
                            "signal": "BLANK_SCREEN",
                            "detail": f"主色占比 {b2['dominant_ratio']}，边缘密度 {b2['edge_density']}",
                        }
                    )
            elif b1["signal"] == "BLANK_SUSPECT":
                rec.l1_signals.append(
                    {"signal": "BLANK_SUSPECT", "detail": f"主色占比 {b1['dominant_ratio']}"}
                )
                if self.ai_client is not None and self.rules.get("l2_enabled", False):
                    import base64 as _b64

                    from mat_shared.detection.l1 import collect_visible_nodes
                    from mat_shared.ui.som import resize_for_vlm

                    rz_l2 = resize_for_vlm(after_raw, quality=80)
                    vis_l2 = (
                        [n.text.strip() for n in collect_visible_nodes(tree) if n.text.strip()]
                        if tree
                        else []
                    )
                    try:
                        c_res = self.ai_client.l2_confirm(
                            {
                                "step_id": rec.step_id,
                                "signal_type": "BLANK_SUSPECT",
                                "clean_image_b64": _b64.b64encode(rz_l2.jpeg_bytes).decode("ascii"),
                                "visible_texts": vis_l2[:80],
                            }
                        )
                        if c_res.get("ai_call_id"):
                            rec.ai_call_ids.append(str(c_res["ai_call_id"]))
                        if c_res.get("is_issue"):
                            rec.l1_signals.append(
                                {
                                    "signal": c_res.get("issue_type") or "BLANK_SCREEN",
                                    "detail": f"L2 复核确认：{c_res.get('reason', '')}",
                                }
                            )
                    except Exception:
                        pass

        # 4. LONG_LOADING >= 15s on same page fingerprint
        if tree is not None and has_loading_indicator(tree):
            now_m = time.monotonic()
            if state["loading_page_fp"] != page_fp_str or state["loading_since"] is None:
                state["loading_page_fp"] = page_fp_str
                state["loading_since"] = now_m
            elif now_m - state["loading_since"] >= self.long_loading_threshold_s:
                rec.l1_signals.append(
                    {
                        "signal": "LONG_LOADING",
                        "detail": f"同页持续加载 {round(now_m - state['loading_since'], 1)} 秒",
                    }
                )
        else:
            state["loading_page_fp"] = ""
            state["loading_since"] = None

        # 4b. Gap 5 (PRD 6.6.4 #4): First-visit visual patrol once per page fingerprint when visual_patrol_enabled
        if (
            self.ai_client is not None
            and self.rules.get("visual_patrol_enabled", False)
            and after_raw is not None
            and page_fp_str
            and page_fp_str not in state["patrolled_pages"]
        ):
            state["patrolled_pages"].add(page_fp_str)
            try:
                import base64 as _b64

                from mat_shared.detection.l1 import collect_visible_nodes
                from mat_shared.ui.som import resize_for_vlm

                rz_vp = resize_for_vlm(after_raw, quality=80)
                vis_vp = (
                    [n.text.strip() for n in collect_visible_nodes(tree) if n.text.strip()]
                    if tree
                    else []
                )
                vp_res = self.ai_client.l2_confirm(
                    {
                        "step_id": rec.step_id,
                        "signal_type": "VISUAL_PATROL",
                        "clean_image_b64": _b64.b64encode(rz_vp.jpeg_bytes).decode("ascii"),
                        "visible_texts": vis_vp[:80],
                    }
                )
                if vp_res.get("ai_call_id"):
                    rec.ai_call_ids.append(str(vp_res["ai_call_id"]))
                if vp_res.get("is_issue"):
                    rec.l1_signals.append(
                        {
                            "signal": vp_res.get("issue_type") or "ERROR_TEXT",
                            "detail": f"关键页首次视觉巡检异常：{vp_res.get('reason', '')}",
                        }
                    )
            except Exception:
                pass

        # 5. Process alive + logcat crash/ANR/native crash
        log_events = []
        if app_id and self.logcat_tail_fn is not None:
            log_events = parse_logcat_events(self.logcat_tail_fn(300), app_id)
            for ev in log_events:
                rec.l1_signals.append(
                    {
                        "signal": ev.event_type,
                        "detail": ev.first_app_frame or ev.summary,
                        "summary": ev.summary,
                    }
                )
        if app_id and pid_before is not None:
            pid_after = self.driver.app_pid(app_id)
            if pid_after is None and not any(
                e.event_type in ("CRASH", "NATIVE_CRASH") for e in log_events
            ):
                rec.l1_signals.append(
                    {
                        "signal": "PROCESS_DIED",
                        "detail": f"进程 {app_id} (PID {pid_before}) 意外退出",
                    }
                )


class _StepFailure(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
