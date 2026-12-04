"""SoM annotation, hybrid container blind-zone补盲, VLM image resizing, coord conversion, page_hint & high-risk guardrails (PRD 6.4.1 / 6.5 / 6.6.1 / 6.8)."""

from __future__ import annotations

import io
import math
from dataclasses import dataclass, field
from typing import Any

from PIL import Image, ImageDraw

from mat_shared.rules.defaults import DEFAULT_HIGH_RISK_WORDS
from mat_shared.ui.fingerprint import hamming_distance as simhash_distance
from mat_shared.ui.models import UINode

_HYBRID_CLASSES = ("WebView", "FlutterView", "SurfaceView")


@dataclass
class ResizedImage:
    jpeg_bytes: bytes
    orig_w: int
    orig_h: int
    resized_w: int
    resized_h: int
    scale_x: float
    scale_y: float


@dataclass
class SoMControl:
    mark_id: int
    cls: str
    text: str
    desc: str
    resource_id: str
    id_tail: str
    bounds: list[int]  # [x1, y1, x2, y2] in original screen pixels
    center: list[int]  # [cx, cy] in original screen pixels
    source: str  # native | ocr | grid
    clickable: bool = False
    editable: bool = False
    depth: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "mark_id": self.mark_id,
            "cls": self.cls,
            "text": self.text,
            "desc": self.desc,
            "id": self.resource_id,
            "id_tail": self.id_tail,
            "bounds": self.bounds,
            "center": self.center,
            "source": self.source,
            "clickable": self.clickable,
            "editable": self.editable,
        }


@dataclass
class SoMResult:
    clean_jpeg: bytes
    som_jpeg: bytes
    controls: list[dict[str, Any]] = field(default_factory=list)
    orig_w: int = 0
    orig_h: int = 0
    resized_w: int = 0
    resized_h: int = 0


def resize_for_vlm(image_bytes: bytes, quality: int = 80) -> ResizedImage:
    """PRD 6.6.1: Resize image so short edge <= 720 and long edge <= 1600, keeping aspect ratio, JPEG quality 80."""
    with Image.open(io.BytesIO(image_bytes)) as img:
        rgb = img.convert("RGB")
        ow, oh = rgb.size
        short_e, long_e = min(ow, oh), max(ow, oh)
        ratio = 1.0
        if short_e > 720:
            ratio = min(ratio, 720.0 / short_e)
        if long_e * ratio > 1600:
            ratio = min(ratio, 1600.0 / long_e)
        rw = max(1, int(round(ow * ratio)))
        rh = max(1, int(round(oh * ratio)))
        resized = rgb if (rw == ow and rh == oh) else rgb.resize((rw, rh), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        resized.save(buf, format="JPEG", quality=quality)
        return ResizedImage(
            jpeg_bytes=buf.getvalue(),
            orig_w=ow,
            orig_h=oh,
            resized_w=rw,
            resized_h=rh,
            scale_x=rw / max(1, ow),
            scale_y=rh / max(1, oh),
        )


def convert_bbox_to_orig(
    bbox: list[float] | tuple[float, ...],
    coord_mode: str,
    orig_w: int,
    orig_h: int,
    resized_w: int,
    resized_h: int,
) -> tuple[list[int], tuple[int, int]]:
    """PRD 6.6.1: Convert model bbox [x1, y1, x2, y2] back to original device screen pixel coordinates."""
    if len(bbox) != 4:
        raise ValueError("bbox 必须包含 4 个数值 [x1, y1, x2, y2]")
    x1, y1, x2, y2 = [float(v) for v in bbox]
    if coord_mode == "normalized_1000":
        ox1 = int(round(x1 / 1000.0 * orig_w))
        oy1 = int(round(y1 / 1000.0 * orig_h))
        ox2 = int(round(x2 / 1000.0 * orig_w))
        oy2 = int(round(y2 / 1000.0 * orig_h))
    elif coord_mode == "normalized_1":
        ox1 = int(round(x1 * orig_w))
        oy1 = int(round(y1 * orig_h))
        ox2 = int(round(x2 * orig_w))
        oy2 = int(round(y2 * orig_h))
    else:  # pixel_resized or default pixel
        sx = orig_w / max(1, resized_w)
        sy = orig_h / max(1, resized_h)
        ox1 = int(round(x1 * sx))
        oy1 = int(round(y1 * sy))
        ox2 = int(round(x2 * sx))
        oy2 = int(round(y2 * sy))

    ox1 = max(0, min(orig_w, ox1))
    oy1 = max(0, min(orig_h, oy1))
    ox2 = max(0, min(orig_w, ox2))
    oy2 = max(0, min(orig_h, oy2))
    if ox2 < ox1:
        ox1, ox2 = ox2, ox1
    if oy2 < oy1:
        oy1, oy2 = oy2, oy1
    cx = (ox1 + ox2) // 2
    cy = (oy1 + oy2) // 2
    return [ox1, oy1, ox2, oy2], (cx, cy)


def _is_interactive(node: UINode) -> bool:
    if not node.visible:
        return False
    b = node.bounds
    if b.width < 24 or b.height < 24:
        return False
    return bool(
        node.clickable or node.long_clickable or node.checkable or node.editable or node.scrollable
    )


def _dist(p1: list[int], p2: list[int]) -> float:
    return math.hypot(p1[0] - p2[0], p1[1] - p2[1])


def _id_tail(res_id: str) -> str:
    return res_id.split("/")[-1] if "/" in res_id else res_id


def build_som_annotation(
    image_bytes: bytes,
    root: UINode | None,
    *,
    ocr_boxes: list[dict[str, Any]] | None = None,
    max_marks: int = 80,
) -> SoMResult:
    """PRD 6.5: Build dual VLM images (clean + SoM) and compact controls_list with hybrid blind-zone补盲."""
    rz = resize_for_vlm(image_bytes, quality=80)
    ow, oh = rz.orig_w, rz.orig_h
    screen_area = max(1, ow * oh)

    raw_native: list[SoMControl] = []
    blind_zones: list[list[int]] = []

    def _walk(node: UINode, depth: int) -> int:
        child_interactive = 0
        for ch in node.children:
            child_interactive += _walk(ch, depth + 1)

        is_inter = _is_interactive(node)
        if is_inter:
            b = node.bounds
            cx, cy = b.center
            raw_native.append(
                SoMControl(
                    mark_id=0,
                    cls=node.cls.rsplit(".", 1)[-1] if node.cls else "View",
                    text=node.text.strip(),
                    desc=node.desc.strip(),
                    resource_id=node.id,
                    id_tail=_id_tail(node.id),
                    bounds=[b.x1, b.y1, b.x2, b.y2],
                    center=[cx, cy],
                    source="native",
                    clickable=node.clickable,
                    editable=node.editable,
                    depth=depth,
                )
            )
            child_interactive += 1

        # Hybrid container blind-zone detection (PRD 6.5)
        b = node.bounds
        area = max(0, b.width) * max(0, b.height)
        is_hybrid_cls = any(k in (node.cls or "") for k in _HYBRID_CLASSES)
        is_empty_large_view = (node.cls or "").endswith("View") and child_interactive == 0
        if (
            node.visible
            and area >= 0.30 * screen_area
            and (is_hybrid_cls or is_empty_large_view)
            and child_interactive < 3
        ):
            blind_zones.append([max(0, b.x1), max(0, b.y1), min(ow, b.x2), min(oh, b.y2)])

        return child_interactive

    if root is not None:
        _walk(root, 0)

    # Deduplicate native nodes within 30px (prefer clickable=True, then deeper node)
    native_dedup: list[SoMControl] = []
    for cand in raw_native:
        merged = False
        for i, prev in enumerate(native_dedup):
            if _dist(cand.center, prev.center) < 30.0:
                better_cand = (cand.clickable, cand.depth) > (prev.clickable, prev.depth)
                if better_cand:
                    native_dedup[i] = cand
                merged = True
                break
        if not merged:
            native_dedup.append(cand)

    # Opt 4: Cap repetitive anonymous/gallery tiles (e.g. 60 identical photo thumbnails in WinkHomeActivity)
    # to at most 3 representative items so SoM & VLM prompts stay compact and don't burn token budget.
    tile_group_counts: dict[tuple[str, str, int, int], int] = {}
    native_sampled: list[SoMControl] = []
    for c in native_dedup:
        bw = c.bounds[2] - c.bounds[0]
        bh = c.bounds[3] - c.bounds[1]
        is_gallery_tile = (not c.text) and (
            not c.desc
            or c.desc.startswith("照片")
            or c.desc.startswith("图片")
            or "拍摄时间" in c.desc
        )
        if is_gallery_tile:
            gkey = (c.cls, c.resource_id, bw // 24, bh // 24)
            cnt = tile_group_counts.get(gkey, 0)
            if cnt >= 3:
                continue
            tile_group_counts[gkey] = cnt + 1
        native_sampled.append(c)
    native_dedup = native_sampled

    # Empty hierarchy -> full-screen blind zone
    if not native_dedup and not blind_zones:
        blind_zones.append([0, 0, ow, oh])

    extra_ocr: list[SoMControl] = []
    extra_grid: list[SoMControl] = []
    existing_centers = [c.center for c in native_dedup]

    for bz in blind_zones:
        bx1, by1, bx2, by2 = bz
        # 1) Place OCR text blocks inside blind zone if >=30px from existing marks
        for ob in ocr_boxes or []:
            cx, cy = int(ob["center"][0]), int(ob["center"][1])
            if not (bx1 <= cx <= bx2 and by1 <= cy <= by2):
                continue
            if any(_dist([cx, cy], ec) < 30.0 for ec in existing_centers):
                continue
            ob_bounds = ob.get("bounds") or [
                max(0, cx - 30),
                max(0, cy - 15),
                min(ow, cx + 30),
                min(oh, cy + 15),
            ]
            extra_ocr.append(
                SoMControl(
                    mark_id=0,
                    cls="OCRText",
                    text=str(ob.get("text") or "").strip(),
                    desc="",
                    resource_id="",
                    id_tail="",
                    bounds=[int(v) for v in ob_bounds],
                    center=[cx, cy],
                    source="ocr",
                    clickable=True,
                )
            )
            existing_centers.append([cx, cy])

        # 2) Place sparse grid points (capped at 9 per blind zone) to avoid spamming 50+ blind clicks (Bug #1 fix)
        bw = max(1, bx2 - bx1)
        bh = max(1, by2 - by1)
        step_x = max(80, bw // 3)
        step_y = max(80, bh // 3)
        zone_grid_added = 0
        y = by1 + step_y // 2
        while y < by2 - 20 and zone_grid_added < 9:
            x = bx1 + step_x // 2
            while x < bx2 - 20 and zone_grid_added < 9:
                if not any(_dist([x, y], ec) < 75.0 for ec in existing_centers):
                    extra_grid.append(
                        SoMControl(
                            mark_id=0,
                            cls="GridPoint",
                            text="",
                            desc="",
                            resource_id="",
                            id_tail="",
                            bounds=[
                                max(0, x - 20),
                                max(0, y - 20),
                                min(ow, x + 20),
                                min(oh, y + 20),
                            ],
                            center=[x, y],
                            source="grid",
                            clickable=True,
                        )
                    )
                    existing_centers.append([x, y])
                    zone_grid_added += 1
                x += step_x
            y += step_y

    all_controls = native_dedup + extra_ocr + extra_grid

    # Enforce 80-mark cap: drop grid -> lower blind-zone OCR -> middle list items -> keep top nav & bottom tab
    if len(all_controls) > max_marks:

        def _keep_priority(c: SoMControl) -> tuple[int, int]:
            cy_ratio = c.center[1] / max(1, oh)
            if c.source == "native" and (cy_ratio <= 0.14 or cy_ratio >= 0.86):
                return (4, 0)  # top nav / bottom tab kept last
            if c.source == "native":
                return (3, -c.center[1])
            if c.source == "ocr":
                return (2, -c.center[1])  # upper OCR kept before lower OCR
            return (1, 0)  # grid dropped first

        all_controls.sort(key=_keep_priority, reverse=True)
        all_controls = all_controls[:max_marks]
        all_controls.sort(key=lambda c: (c.center[1], c.center[0]))

    for idx, c in enumerate(all_controls, start=1):
        c.mark_id = idx

    # Render SoM annotated JPEG on resized copy
    with Image.open(io.BytesIO(rz.jpeg_bytes)) as img:
        som_img = img.convert("RGB")
        draw = ImageDraw.Draw(som_img)
        for c in all_controls:
            rx1 = int(round(c.bounds[0] * rz.scale_x))
            ry1 = int(round(c.bounds[1] * rz.scale_y))
            rx2 = int(round(c.bounds[2] * rz.scale_x))
            ry2 = int(round(c.bounds[3] * rz.scale_y))
            if c.source in ("ocr", "grid"):
                color = (234, 88, 12)  # orange blind-zone
            elif c.editable:
                color = (37, 99, 235)  # blue editable
            else:
                color = (22, 163, 74)  # green clickable
            draw.rectangle([rx1, ry1, rx2, ry2], outline=color, width=2)
            tag = str(c.mark_id)
            tw = 8 + 7 * len(tag)
            th = 16
            draw.rectangle([rx1, max(0, ry1 - th), rx1 + tw, max(th, ry1)], fill=color)
            draw.text((rx1 + 3, max(1, ry1 - th + 2)), tag, fill=(255, 255, 255))
        buf = io.BytesIO()
        som_img.save(buf, format="JPEG", quality=80)
        som_jpeg = buf.getvalue()

    return SoMResult(
        clean_jpeg=rz.jpeg_bytes,
        som_jpeg=som_jpeg,
        controls=[c.to_dict() for c in all_controls],
        orig_w=ow,
        orig_h=oh,
        resized_w=rz.resized_w,
        resized_h=rz.resized_h,
    )


def format_controls_table(controls: list[dict[str, Any]]) -> str:
    lines = ["编号 | 类型 | 文本 | desc | id末段 | 中心坐标 | 来源"]
    for c in controls:
        lines.append(
            f"{c.get('mark_id')} | {c.get('cls', '')} | {c.get('text', '')[:30]} | "
            f"{c.get('desc', '')[:24]} | {c.get('id_tail', '')[:28]} | "
            f"{c.get('center', [])} | {c.get('source', 'native')}"
        )
    return "\n".join(lines)


def matches_high_risk_word(
    control: dict[str, Any],
    high_risk_words: list[str] | None = None,
) -> str | None:
    """PRD 6.8: Case-insensitive substring check across text, desc, and resource-id tail."""
    words = high_risk_words if high_risk_words is not None else DEFAULT_HIGH_RISK_WORDS
    haystack = " ".join(
        [
            str(control.get("text") or ""),
            str(control.get("desc") or ""),
            str(control.get("id_tail") or _id_tail(str(control.get("id") or ""))),
        ]
    ).lower()
    for w in words:
        w_clean = w.strip().lower()
        if w_clean and w_clean in haystack:
            return w.strip()
    return None


def check_page_hint_mismatch(
    page_hint: dict[str, Any] | None,
    current_activity: str,
    current_simhash: str,
) -> tuple[str, int, str]:
    """PRD 6.4.1: Check activity & structure_simhash distance.

    Returns (verdict: 'OK' | 'WARN' | 'MISMATCH', hamming_distance, reason).
    """
    if not page_hint:
        return "OK", 0, ""

    hint_act = str(page_hint.get("activity") or "").strip()
    if hint_act and current_activity:
        if hint_act != current_activity and not current_activity.endswith(hint_act):
            return "MISMATCH", 64, f"当前页面 Activity({current_activity}) 与预期({hint_act})不符"

    hint_hash = str(page_hint.get("structure_simhash") or "").strip()
    if hint_hash and current_simhash:
        dist = simhash_distance(hint_hash, current_simhash)
        if dist > 10:
            return "MISMATCH", dist, f"页面结构 SimHash 汉明距离 {dist} > 10，疑似偏离目标页面"
        if dist >= 7:
            return "WARN", dist, f"页面结构 SimHash 汉明距离 {dist}（7–10），允许尝试定位并告警"
        return "OK", dist, ""

    return "OK", 0, ""
