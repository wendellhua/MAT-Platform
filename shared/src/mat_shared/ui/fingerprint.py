"""Multiset Token-SimHash page fingerprint algorithm (PRD 6.4)."""

from __future__ import annotations

import hashlib
from collections import defaultdict

from pydantic import BaseModel

from mat_shared.ui.models import UINode

_FNV_OFFSET_64 = 14695981039346656037
_FNV_PRIME_64 = 1099511628211
_MASK_64 = (1 << 64) - 1


def fnv1a_64(text: str) -> int:
    h = _FNV_OFFSET_64
    for b in text.encode("utf-8"):
        h ^= b
        h = (h * _FNV_PRIME_64) & _MASK_64
    return h


def _short_cls(cls_name: str) -> str:
    return cls_name.rsplit(".", 1)[-1] if cls_name else "Node"


def _local_id(res_id: str) -> str:
    if not res_id:
        return "-"
    return res_id.rsplit(":", 1)[-1].rsplit("/", 1)[-1] or "-"


def _flags(node: UINode) -> str:
    bits = []
    if node.clickable:
        bits.append("C")
    if node.long_clickable:
        bits.append("L")
    if node.checkable:
        bits.append("K")
    if node.editable:
        bits.append("E")
    if node.scrollable:
        bits.append("S")
    return "".join(bits) or "-"


class PageFingerprint(BaseModel):
    activity: str
    structure_simhash: str
    exact_hash: str
    nav_title: str = ""
    bottom_tab: str = ""
    menu_labels: list[str] = []
    key_texts: list[str] = []


def normalize_activity(activity: str, package: str = "") -> str:
    act = (activity or "").strip()
    pkg = (package or "").strip()
    if act.startswith(".") and pkg:
        return f"{pkg}{act}"
    return act


def compute_page_fingerprint(
    root: UINode,
    activity: str,
    screen_w: int = 1080,
    screen_h: int = 2400,
    package: str = "",
) -> PageFingerprint:
    """Compute PRD 6.4 multiset Token-SimHash + nav title + bottom tab + menu/content signature."""
    inferred_pkg = package or root.package
    norm_act = normalize_activity(activity, inferred_pkg)

    weighted_tokens: list[tuple[str, int]] = []
    exact_tokens: list[str] = []
    title_by_id: str = ""
    geom_title_candidates: list[tuple[int, str]] = []
    bottom_tab_selected: str = ""
    bottom_tab_fallback: str = ""
    menu_labels: list[str] = []
    seen_menu: set[str] = set()
    key_texts: list[str] = []
    seen_key_texts: set[str] = set()

    def visit(node: UINode, parent_cls: str, sib_counts: dict[str, int], in_list: bool) -> None:
        nonlocal title_by_id, bottom_tab_selected, bottom_tab_fallback
        if not node.visible:
            return

        cls_s = _short_cls(node.cls)
        lid = _local_id(node.id)
        flg = _flags(node)
        sib_key = f"{cls_s}|{lid}|{flg}"
        sib_idx = sib_counts[sib_key]
        sib_counts[sib_key] += 1

        cy = (node.bounds.y1 + node.bounds.y2) / 2.0 if screen_h > 0 else 0.0
        cx = (node.bounds.x1 + node.bounds.x2) / 2.0 if screen_w > 0 else 0.0
        is_bottom_chrome = screen_h > 0 and cy >= screen_h * 0.88

        if sib_idx < 3:
            token = f"d{node.depth // 2}|{parent_cls}|{cls_s}|{lid}|{flg}#{sib_idx}"
            weight = 2 if flg != "-" else 1
            # P1-2: Exclude global bottom navigation bar from structural SimHash to stop React Native / SPA tab collisions
            if not is_bottom_chrome:
                weighted_tokens.append((token, weight))
            exact_tokens.append(token)
            txt = node.text.strip()
            if txt and len(txt) <= 50:
                exact_tokens.append(f"t:{token}={txt}")

        now_in_list = in_list or cls_s in ("ListView", "RecyclerView", "ExpandableListView")

        # Navigation title & distinctive page key_texts extraction (PRD 6.4 step 5 + P0-3/P1-2)
        txt = node.text.strip()
        if txt and screen_h > 0 and screen_w > 0:
            if (
                not now_in_list
                and not title_by_id
                and cy <= screen_h * 0.22
                and "title" in node.id.lower()
            ):
                title_by_id = txt
            if (
                not now_in_list
                and not node.clickable
                and screen_h * 0.04 <= cy <= screen_h * 0.22
                and screen_w * 0.10 <= cx <= screen_w * 0.90
                and 2 <= len(txt) <= 28
            ):
                geom_title_candidates.append((node.bounds.height, txt))

            # Collect distinctive static content-area texts (non-bottom-tab, non-numeric) for SPA separation & assertions
            if (
                not is_bottom_chrome
                and not node.editable
                and screen_h * 0.04 <= cy <= screen_h * 0.85
                and len(key_texts) < 6
                and 2 <= len(txt) <= 36
                and not txt.replace(".", "")
                .replace(",", "")
                .replace("¥", "")
                .replace("$", "")
                .replace("-", "")
                .isdigit()
            ):
                low_t = txt.lower()
                if low_t not in seen_key_texts:
                    seen_key_texts.add(low_t)
                    key_texts.append(txt)

            # Collect top distinct static menu labels inside ListView/RecyclerView to distinguish same-Activity submenus
            if (
                now_in_list
                and len(menu_labels) < 5
                and 1 <= len(txt) <= 32
                and not txt.replace(".", "").replace("¥", "").replace("$", "").isdigit()
            ):
                norm_lbl = txt.lower()
                if norm_lbl not in seen_menu:
                    seen_menu.add(norm_lbl)
                    menu_labels.append(norm_lbl)

            # Bottom Tab extraction (PRD 6.4 step 6)
            if is_bottom_chrome:
                if (node.selected or node.checked) and not bottom_tab_selected:
                    bottom_tab_selected = txt
                elif node.clickable and not bottom_tab_fallback and node.selected:
                    bottom_tab_fallback = txt

        child_counts: dict[str, int] = defaultdict(int)
        for ch in node.children:
            visit(ch, cls_s, child_counts, now_in_list)

    visit(root, "ROOT", defaultdict(int), False)

    # 64-bit weighted SimHash
    acc = [0] * 64
    for tok, w in weighted_tokens:
        hv = fnv1a_64(tok)
        for bit in range(64):
            if (hv >> bit) & 1:
                acc[bit] += w
            else:
                acc[bit] -= w
    simhash_int = 0
    for bit in range(64):
        if acc[bit] > 0:
            simhash_int |= 1 << bit

    exact_tokens.sort()
    exact_md5 = hashlib.md5("\n".join(exact_tokens).encode("utf-8")).hexdigest()

    nav_title = title_by_id
    if not nav_title and geom_title_candidates:
        geom_title_candidates.sort(key=lambda item: item[0], reverse=True)
        nav_title = geom_title_candidates[0][1]

    return PageFingerprint(
        activity=norm_act,
        structure_simhash=f"{simhash_int:016x}",
        exact_hash=exact_md5,
        nav_title=nav_title,
        bottom_tab=bottom_tab_selected or bottom_tab_fallback,
        menu_labels=menu_labels,
        key_texts=key_texts,
    )


def hamming_distance(hex_a: str, hex_b: str) -> int:
    return (int(hex_a, 16) ^ int(hex_b, 16)).bit_count()


_DYNAMIC_CHAT_OR_GALLERY_HINTS = (
    "chatactivity",
    "scaleaioactivity",
    "conversation",
    "winkhomeactivity",
    "albumactivity",
    "galleryactivity",
    "photopicker",
)


def is_same_page(a: PageFingerprint, b: PageFingerprint, max_distance: int = 6) -> bool:
    act_a = a.activity.rsplit(".", 1)[-1] if a.activity.startswith(".") else a.activity
    act_b = b.activity.rsplit(".", 1)[-1] if b.activity.startswith(".") else b.activity
    if a.activity != b.activity:
        # Allow short ".ApiDemos" vs "io.appium.android.apis.ApiDemos" suffix match
        if not (a.activity.endswith(f".{act_b}") or b.activity.endswith(f".{act_a}")):
            return False
    act_low = (a.activity or "").lower()
    is_dynamic_stream_page = any(h in act_low for h in _DYNAMIC_CHAT_OR_GALLERY_HINTS)
    eff_max_dist = max(max_distance, 14) if is_dynamic_stream_page else max_distance
    if hamming_distance(a.structure_simhash, b.structure_simhash) > eff_max_dist:
        return False
    if a.nav_title and b.nav_title and a.nav_title != b.nav_title:
        return False
    if a.bottom_tab and b.bottom_tab and a.bottom_tab != b.bottom_tab:
        return False
    # Bug #3 fix: Distinguish same-Activity ListView submenus (e.g. ApiDemos Home vs Views vs Views/Animation)
    if len(a.menu_labels) >= 2 and len(b.menu_labels) >= 2:
        set_a, set_b = set(a.menu_labels), set(b.menu_labels)
        union_n = len(set_a | set_b)
        if union_n > 0 and (len(set_a & set_b) / union_n) < 0.25:
            return False
    # P1-2: Distinguish React Native / Flutter single-Activity tabs/pages by content-area key texts
    # (Skip on dynamic chat/gallery streams whose message bubbles/photos mutate every step!)
    if not is_dynamic_stream_page and len(a.key_texts) >= 2 and len(b.key_texts) >= 2:
        ka = {t.lower() for t in a.key_texts}
        kb = {t.lower() for t in b.key_texts}
        ku = len(ka | kb)
        if ku > 0 and (len(ka & kb) / ku) < 0.20:
            return False
    return True
