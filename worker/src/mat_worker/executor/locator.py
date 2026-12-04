"""Phased 5-Tier Locator implementing PRD 6.2 (Tier 1 poll -> stable UI -> VisionExecutor Tier 2/3 -> Tier 4 -> Tier 5)."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Protocol

from mat_shared.detection.l1 import (
    collect_visible_nodes,
    compute_dhash_64,
    has_loading_indicator,
    hash_hamming_64,
    match_popup_button,
)
from mat_shared.dsl.models import ActionType, DSLStep, Locator, LocatorBy
from mat_shared.ui.models import UINode
from mat_worker.drivers.base import MobileDeviceDriver
from mat_worker.vision.executor import VisionExecutor


class HealerProtocol(Protocol):
    def heal(
        self,
        *,
        step: DSLStep,
        screenshot: bytes,
        hierarchy: UINode,
        activity: str,
    ) -> tuple[bool, tuple[int, int] | None, dict[str, Any]]: ...


class DisabledHealer:
    """M1 default healer (FR-F06-02): Tier 5 not enabled yet."""

    def heal(
        self,
        *,
        step: DSLStep,
        screenshot: bytes,
        hierarchy: UINode,
        activity: str,
    ) -> tuple[bool, tuple[int, int] | None, dict[str, Any]]:
        return False, None, {"reason": "Tier 5 自愈未启用"}


@dataclass
class LocateOutcome:
    found: bool
    tier: str = ""
    locator_used: str = ""
    point: tuple[int, int] | None = None
    node: UINode | None = None
    hierarchy: UINode | None = None
    attempts: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    popup_handled_count: int = 0
    used_l2_popup: bool = False
    page_mismatch: bool = False
    vision_queue_ms: int = 0
    heal_suggestion: dict[str, Any] | None = None
    som_image_webp: bytes | None = None
    ai_call_ids: list[str] = field(default_factory=list)
    loading_observed_s: float = 0.0


def match_tier1_locator(root: UINode, loc: Locator) -> tuple[UINode | None, int]:
    """Match visible nodes for Tier 1 locators (id/text/text_contains/desc). Returns (node, total_matches)."""
    visible = collect_visible_nodes(root)
    val = str(loc.value)
    matches: list[UINode] = []

    if loc.by == LocatorBy.ID:
        matches = [n for n in visible if n.id == val]
    elif loc.by == LocatorBy.TEXT:
        target = val.strip()
        matches = [n for n in visible if n.text.strip() == target]
    elif loc.by == LocatorBy.TEXT_CONTAINS:
        matches = [n for n in visible if val in n.text]
    elif loc.by == LocatorBy.DESC:
        matches = [n for n in visible if n.desc == val]
    elif loc.by == LocatorBy.XPATH:
        # Simplified attribute predicate match for offline/FakeDriver compatibility
        if "@text=" in val:
            txt = val.split("@text=", 1)[1].strip(" '[]\"")
            matches = [n for n in visible if n.text.strip() == txt]
        elif "@resource-id=" in val:
            rid = val.split("@resource-id=", 1)[1].strip(" '[]\"")
            matches = [n for n in visible if n.id == rid]

    if not matches:
        return None, 0
    idx = loc.index if loc.index is not None else 0
    if idx >= len(matches):
        return None, len(matches)
    return matches[idx], len(matches)


class PhasedLocator:
    def __init__(
        self,
        driver: MobileDeviceDriver,
        vision: VisionExecutor,
        healer: HealerProtocol | None = None,
        *,
        popup_rules: list[str] | None = None,
        poll_interval_s: float = 0.6,
        template_loader: Any = None,
        l2_popup_fn: Any = None,
        l2_popup_checked: set[str] | None = None,
    ) -> None:
        self.driver = driver
        self.vision = vision
        self.healer = healer or DisabledHealer()
        self.popup_rules = popup_rules
        self.poll_interval_s = poll_interval_s
        self.template_loader = template_loader
        self.l2_popup_fn = l2_popup_fn
        self.l2_popup_checked: set[str] = (
            l2_popup_checked if l2_popup_checked is not None else set()
        )

    def locate(self, step: DSLStep, *, timeout_ms: int | None = None) -> LocateOutcome:
        outcome = LocateOutcome(found=False)
        t_ms = (
            timeout_ms
            if timeout_ms is not None
            else (
                step.timeout_ms
                if step.timeout_ms is not None
                else (1500 if step.action == ActionType.TAP_IF_EXISTS else 8000)
            )
        )
        tier1_locs = [
            loc
            for loc in step.locators
            if loc.by
            in (
                LocatorBy.ID,
                LocatorBy.TEXT,
                LocatorBy.TEXT_CONTAINS,
                LocatorBy.DESC,
                LocatorBy.XPATH,
            )
        ]
        visual_locs = [
            loc for loc in step.locators if loc.by in (LocatorBy.OCR_TEXT, LocatorBy.IMAGE)
        ]
        point_locs = [loc for loc in step.locators if loc.by == LocatorBy.POINT]

        deadline = time.monotonic() + (t_ms / 1000.0)
        loading_start: float | None = None
        last_tree: UINode | None = None

        # Phase 1: Popup rules (max 2) + Tier 1 high-frequency polling (600ms), NEVER running OCR here!
        while True:
            round_start = time.monotonic()
            tree = self.driver.hierarchy()
            last_tree = tree
            outcome.hierarchy = tree

            if has_loading_indicator(tree):
                if loading_start is None:
                    loading_start = round_start
                outcome.loading_observed_s = round_start - loading_start
            else:
                loading_start = None

            # P0-2: Try Tier 1 locators — strongly prefer UNIQUE match (total_m == 1 or explicit index)
            # over ambiguous multi-matches (e.g. generic android:id/text1 matching 4 dropdown items).
            ambiguous_fallback: tuple[Locator, UINode, int] | None = None
            for loc in tier1_locs:
                node, total_m = match_tier1_locator(tree, loc)
                if node is None:
                    continue
                if total_m == 1 or loc.index is not None:
                    outcome.found = True
                    outcome.tier = "TIER1"
                    outcome.locator_used = f"{loc.by.value}:{loc.value}"
                    outcome.point = node.bounds.center
                    outcome.node = node
                    return outcome
                if ambiguous_fallback is None:
                    ambiguous_fallback = (loc, node, total_m)

            if ambiguous_fallback is not None:
                loc, node, total_m = ambiguous_fallback
                outcome.warnings.append(
                    f"定位器 {loc.by.value}={loc.value} 匹配 {total_m} 个控件，默认取第 0 个"
                )
                outcome.found = True
                outcome.tier = "TIER1"
                outcome.locator_used = f"{loc.by.value}:{loc.value}"
                outcome.point = node.bounds.center
                outcome.node = node
                return outcome

            # Before retrying or failing, dismiss popup up to 2 times (PRD 6.7 / AC-F06-03)
            if outcome.popup_handled_count < 2:
                popup_btn = match_popup_button(tree, self.popup_rules)
                if popup_btn is not None:
                    cx, cy = popup_btn.bounds.center
                    self.driver.tap(cx, cy)
                    outcome.popup_handled_count += 1
                    outcome.warnings.append(f"规则库处理弹窗：点击「{popup_btn.text.strip()}」")
                    time.sleep(0.25)
                    continue

            now = time.monotonic()
            if now >= deadline:
                break
            sleep_for = min(self.poll_interval_s - (now - round_start), deadline - now)
            if sleep_for > 0:
                time.sleep(sleep_for)

        if tier1_locs:
            outcome.attempts.append({"tier": "TIER1", "ok": False, "count": len(tier1_locs)})

        # Gap 4 (PRD 6.6.4 #1 & 6.7): L2 unknown popup dismissal before Tier 2-5 when rule library couldn't clear it
        # P0-4: Skip redundant L2 popup VLM calls on screens already verified non-popup in this TaskRun
        if self.l2_popup_fn is not None and tier1_locs and step.action != ActionType.TAP_IF_EXISTS:
            try:
                tree_p = last_tree or self.driver.hierarchy()
                screen_sig = "|".join(
                    f"{n.id}:{n.text[:24]}:{n.desc[:24]}"
                    for n in collect_visible_nodes(tree_p)[:40]
                    if n.id or n.text or n.desc
                )
                if not screen_sig or screen_sig not in self.l2_popup_checked:
                    shot_p = self.driver.screenshot(quality=75)
                    pop_res = self.l2_popup_fn(shot_p, tree_p, step.id)
                    if pop_res and pop_res.get("ai_call_id"):
                        outcome.ai_call_ids.append(str(pop_res["ai_call_id"]))
                    if pop_res and pop_res.get("is_popup") and pop_res.get("click_point"):
                        px, py = int(pop_res["click_point"][0]), int(pop_res["click_point"][1])
                        self.driver.tap(px, py)
                        outcome.used_l2_popup = True
                        outcome.warnings.append(f"L2 视觉关闭未知弹窗：{pop_res.get('reason', '')}")
                        time.sleep(0.3)
                        tree_retry = self.driver.hierarchy()
                        last_tree = tree_retry
                        outcome.hierarchy = tree_retry
                        for loc in tier1_locs:
                            node, _ = match_tier1_locator(tree_retry, loc)
                            if node is not None:
                                outcome.found = True
                                outcome.tier = "TIER1"
                                outcome.locator_used = f"{loc.by.value}:{loc.value}"
                                outcome.point = node.bounds.center
                                outcome.node = node
                                return outcome
                    elif screen_sig:
                        self.l2_popup_checked.add(screen_sig)
            except Exception:
                pass

        # Phase 2: Tier 2 (OCR) & Tier 3 (Template) — max 2 attempts, extra wall clock <= 8s (PRD 6.2 #3)
        if visual_locs:
            stable_img = self._wait_ui_stable(outcome)
            vision_deadline = time.monotonic() + 8.0
            hint_pt = self._hint_point_from_step(point_locs)

            for attempt_idx in range(2):
                if time.monotonic() >= vision_deadline:
                    break
                img_bytes = stable_img if attempt_idx == 0 else self.driver.screenshot(quality=75)
                need_second = False
                for loc in visual_locs:
                    if loc.by == LocatorBy.OCR_TEXT:
                        res = self.vision.find_ocr_text(
                            img_bytes, str(loc.value), hint_point=hint_pt
                        )
                        outcome.vision_queue_ms += res.queue_ms
                        outcome.attempts.append(
                            {
                                "tier": "TIER2",
                                "locator": str(loc.value),
                                "ok": res.found,
                                "detail": res.detail,
                            }
                        )
                        if res.found and res.point is not None:
                            outcome.found = True
                            outcome.tier = "TIER2"
                            outcome.locator_used = f"ocr_text:{loc.value}"
                            outcome.point = res.point
                            return outcome
                        if res.ambiguous:
                            need_second = True
                    elif loc.by == LocatorBy.IMAGE and self.template_loader is not None:
                        tpl_bytes = self.template_loader(str(loc.value))
                        if tpl_bytes:
                            res = self.vision.match_template(
                                img_bytes, tpl_bytes, hint_point=hint_pt
                            )
                            outcome.vision_queue_ms += res.queue_ms
                            outcome.attempts.append(
                                {
                                    "tier": "TIER3",
                                    "locator": str(loc.value),
                                    "ok": res.found,
                                    "detail": res.detail,
                                }
                            )
                            if res.found and res.point is not None:
                                outcome.found = True
                                outcome.tier = "TIER3"
                                outcome.locator_used = f"image:{loc.value}"
                                outcome.point = res.point
                                return outcome
                if not (need_second or (last_tree and has_loading_indicator(last_tree))):
                    break
                time.sleep(0.3)

        # Phase 3: Tier 4 coordinate fallback (forbidden for TAP_IF_EXISTS)
        if (
            step.allow_coordinate_fallback
            and step.action != ActionType.TAP_IF_EXISTS
            and point_locs
        ):
            pt = self._hint_point_from_step(point_locs)
            if pt is not None:
                outcome.found = True
                outcome.tier = "TIER4"
                outcome.locator_used = f"point:{point_locs[0].value}"
                outcome.point = pt
                outcome.warnings.append("低置信定位：使用了归一化坐标回退")
                return outcome

        # Phase 4: Tier 5 AI Healer (forbidden for TAP_IF_EXISTS)
        if step.action != ActionType.TAP_IF_EXISTS:
            shot = self.driver.screenshot(quality=75)
            tree = last_tree or self.driver.hierarchy()
            page = self.driver.current_page()
            ok, pt, info = self.healer.heal(
                step=step, screenshot=shot, hierarchy=tree, activity=page.activity
            )
            if info.get("som_image_webp"):
                outcome.som_image_webp = info.pop("som_image_webp")
            if info.get("ai_call_id"):
                outcome.ai_call_ids.append(str(info["ai_call_id"]))
            if info.get("error_code") == "PAGE_MISMATCH":
                outcome.page_mismatch = True
            outcome.attempts.append({"tier": "TIER5", "ok": ok, "detail": info.get("reason", "")})
            if ok and pt is not None:
                outcome.found = True
                outcome.tier = "TIER5"
                sugg_locs = info.get("suggested_locators") or []
                first_loc = (
                    f"{sugg_locs[0]['by']}:{sugg_locs[0]['value']}"
                    if sugg_locs
                    else f"mark:{info.get('mark_id')}"
                )
                outcome.locator_used = f"heal:{first_loc}"
                outcome.point = pt
                outcome.heal_suggestion = info
                if info.get("page_hint_warning"):
                    outcome.warnings.append(str(info["page_hint_warning"]))
                return outcome

        return outcome

    def _wait_ui_stable(self, outcome: LocateOutcome) -> bytes:
        """Wait up to 1500ms for two consecutive screenshots 300ms apart with pHash <= 2."""
        deadline = time.monotonic() + 1.5
        prev = self.driver.screenshot(quality=65)
        prev_h = compute_dhash_64(prev)
        while time.monotonic() < deadline:
            time.sleep(min(0.3, max(0.0, deadline - time.monotonic())))
            cur = self.driver.screenshot(quality=65)
            cur_h = compute_dhash_64(cur)
            if hash_hamming_64(prev_h, cur_h) <= 2:
                return cur
            prev, prev_h = cur, cur_h
        outcome.warnings.append("UNSTABLE_UI")
        return prev

    def _hint_point_from_step(self, point_locs: list[Locator]) -> tuple[int, int] | None:
        if not point_locs:
            return None
        val = point_locs[0].value
        if isinstance(val, list) and len(val) == 2:
            info = self.driver.device_info()
            w = max(1, info.screen_width or 1080)
            h = max(1, info.screen_height or 2400)
            x = int(val[0] * w) if val[0] <= 1.0 else int(val[0])
            y = int(val[1] * h) if val[1] <= 1.0 else int(val[1])
            return (x, y)
        return None
