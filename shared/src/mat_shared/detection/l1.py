"""Pure L1 local detection algorithms (PRD 6.3, 6.7, 7.3) with zero device/LLM IO."""

from __future__ import annotations

import hashlib
import io
import re
from dataclasses import dataclass, field
from typing import Any

from mat_shared.rules.defaults import DEFAULT_ERROR_TEXT_RULES, DEFAULT_POPUP_RULES
from mat_shared.ui.models import UINode

_STANDALONE_ERR_RE = re.compile(
    r"(?:^|[\s,.;:!?()\[\]{}，。；：！？（）])(null|undefined|NaN)(?:$|[\s,.;:!?()\[\]{}，。；：！？（）])"
)
_CONTEXT_CODE_RES = [
    re.compile(r"错误码[:：]?\s*\d+"),
    re.compile(r"\bcode[:：]\s*\d{3,}", re.IGNORECASE),
    re.compile(r"\bHTTP\s*[45]\d\d\b", re.IGNORECASE),
    re.compile(r"[（(](?:40[0-9]|41[0-4]|42[0-9]|451|50[0-9]|51[01])[)）](?!\s*\d{3}[-\s]?\d{4})"),
]
_LOADING_TEXT_RE = re.compile(r"加载中|正在加载|Loading", re.IGNORECASE)
_SYS_PERM_PACKAGES = {
    "com.android.permissioncontroller",
    "com.google.android.permissioncontroller",
    "com.android.packageinstaller",
    "com.google.android.packageinstaller",
    "com.vivo.permissionmanager",
    "com.bbk.account",
    "com.iqoo.secure",
    "com.coloros.safecenter",
    "com.oplus.safecenter",
    "com.lbe.security.miui",
    "com.miui.securitycenter",
    "com.huawei.systemmanager",
}
_SYS_PERM_ALLOW_TEXTS = {
    "允许",
    "始终允许",
    "仅在使用中允许",
    "使用时允许",
    "仅在使用期间允许",
    "本次允许",
    "继续安装",
    "允许安装",
    "仍然安装",
}


def collect_visible_nodes(root: UINode) -> list[UINode]:
    out: list[UINode] = []

    def _walk(node: UINode) -> None:
        if not node.visible:
            return
        out.append(node)
        for ch in node.children:
            _walk(ch)

    _walk(root)
    return out


def detect_error_texts(
    root: UINode,
    custom_phrases: list[str] | None = None,
    extra_texts: list[str] | None = None,
) -> list[dict[str, str]]:
    """PRD 6.3.2: Detect error phrases, standalone null/undefined/NaN, and contextual HTTP/error codes.
    Never matches standalone 3-digit numbers like '¥500' (AC-F07-02).
    """
    phrases = custom_phrases if custom_phrases is not None else DEFAULT_ERROR_TEXT_RULES
    texts: list[str] = [n.text.strip() for n in collect_visible_nodes(root) if n.text.strip()]
    if extra_texts:
        texts.extend(t.strip() for t in extra_texts if t and t.strip())

    hits: list[dict[str, str]] = []
    seen: set[str] = set()
    for txt in texts:
        is_long_prose = len(txt) > 120
        matched_rule = ""
        for p in phrases:
            if p and p in txt and not is_long_prose:
                matched_rule = p
                break
        if not matched_rule and not is_long_prose and _STANDALONE_ERR_RE.search(txt):
            matched_rule = "standalone_null_nan"
        if not matched_rule:
            for rx in _CONTEXT_CODE_RES:
                # For long help/demo paragraphs (>120 chars), only match explicit HTTP 4xx/5xx or 错误码
                if is_long_prose and "HTTP" not in rx.pattern and "错误码" not in rx.pattern:
                    continue
                if rx.search(txt):
                    matched_rule = rx.pattern
                    break
        if matched_rule and txt not in seen:
            seen.add(txt)
            hits.append({"signal": "ERROR_TEXT", "text": txt, "rule": matched_rule})
    return hits


def has_loading_indicator(root: UINode) -> bool:
    for node in collect_visible_nodes(root):
        if "ProgressBar" in node.cls:
            return True
        if node.text and _LOADING_TEXT_RE.search(node.text):
            return True
    return False


def match_popup_button(
    root: UINode,
    popup_texts: list[str] | None = None,
) -> UINode | None:
    """PRD 6.7: Find first clickable popup dismissal button matching project rules or system permission '允许'."""
    rules = popup_texts if popup_texts is not None else DEFAULT_POPUP_RULES
    nodes = [n for n in collect_visible_nodes(root) if n.clickable and n.enabled and n.text.strip()]

    # System/OEM permission & install dialog allow buttons
    for node in nodes:
        if node.text.strip() in _SYS_PERM_ALLOW_TEXTS and node.package in _SYS_PERM_PACKAGES:
            return node

    for phrase in rules:
        for node in nodes:
            if node.text.strip() == phrase:
                return node
    return None


@dataclass
class LogcatCrashEvent:
    event_type: str  # CRASH | NATIVE_CRASH | ANR
    package: str
    pid: int | None = None
    summary: str = ""
    stack_lines: list[str] = field(default_factory=list)
    first_app_frame: str = ""


def parse_logcat_events(lines: list[str], package_name: str) -> list[LogcatCrashEvent]:
    """PRD 6.3.1: Detect Java CRASH, ANR, and Native crash/tombstone for target package."""
    events: list[LogcatCrashEvent] = []
    n = len(lines)
    i = 0
    while i < n:
        line = lines[i]

        # 1. Java FATAL EXCEPTION
        if "AndroidRuntime" in line and "FATAL EXCEPTION" in line:
            stack: list[str] = [line]
            pid: int | None = None
            matched_pkg = False
            first_frame = ""
            j = i + 1
            while j < n and len(stack) < 200:
                nxt = lines[j]
                if "AndroidRuntime" not in nxt:
                    break
                stack.append(nxt)
                if f"Process: {package_name}" in nxt:
                    matched_pkg = True
                    m_pid = re.search(r"PID:\s*(\d+)", nxt)
                    if m_pid:
                        pid = int(m_pid.group(1))
                if not first_frame and package_name in nxt and "at " in nxt:
                    first_frame = nxt.split("at ", 1)[-1].strip()
                j += 1
            if matched_pkg:
                summary = (
                    stack[2].split("AndroidRuntime:", 1)[-1].strip() if len(stack) > 2 else line
                )
                events.append(
                    LogcatCrashEvent(
                        event_type="CRASH",
                        package=package_name,
                        pid=pid,
                        summary=summary[:200],
                        stack_lines=stack,
                        first_app_frame=first_frame,
                    )
                )
            i = j
            continue

        # 2. ANR
        if "ActivityManager" in line and f"ANR in {package_name}" in line:
            events.append(
                LogcatCrashEvent(
                    event_type="ANR",
                    package=package_name,
                    summary=line.split("ActivityManager:", 1)[-1].strip()[:200],
                    stack_lines=lines[i : min(n, i + 15)],
                )
            )
            i += 1
            continue

        # 3. Native crash / tombstone (DEBUG, libc, or crash buffer)
        if "*** *** ***" in line:
            block = lines[i : min(n, i + 80)]
            block_txt = "\n".join(block)
            if f">>> {package_name} <<<" in block_txt:
                events.append(
                    LogcatCrashEvent(
                        event_type="NATIVE_CRASH",
                        package=package_name,
                        summary=f"Native crash tombstone in {package_name}",
                        stack_lines=block,
                    )
                )
            i += len(block)
            continue

        i += 1
    return events


def default_bug_severity(bug_type: str) -> str:
    if bug_type in ("CRASH", "NATIVE_CRASH", "ANR"):
        return "P0"
    if bug_type in ("PROCESS_DIED", "BLANK_SCREEN", "ERROR_TEXT", "ASSERT_BUG"):
        return "P1"
    return "P2"


def compute_bug_fingerprint(bug_type: str, page_fp: str, normalized_detail: str) -> str:
    clean = re.sub(r"\d+", "#", normalized_detail.strip())[:120]
    raw = f"{bug_type}|{page_fp}|{clean}"
    if len(raw) <= 240:
        return raw
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]
    return f"{bug_type}|{page_fp[:80]}|{digest}"


def compute_dhash_64(image_bytes: bytes) -> int:
    """Fast 64-bit perceptual difference hash using pure Pillow (no external heavy dep needed)."""
    from PIL import Image

    with Image.open(io.BytesIO(image_bytes)) as img:
        gray = img.convert("L").resize((9, 8), Image.Resampling.BILINEAR)
        pixels = list(gray.getdata())
    bits = 0
    idx = 0
    for row in range(8):
        row_start = row * 9
        for col in range(8):
            if pixels[row_start + col] > pixels[row_start + col + 1]:
                bits |= 1 << idx
            idx += 1
    return bits


def hash_hamming_64(a: int, b: int) -> int:
    return (a ^ b).bit_count()


def analyze_blank_screen(
    image_bytes: bytes,
    root: UINode | None = None,
) -> dict[str, Any]:
    """PRD 6.3 Content-ROI blank screen detection (handles blank_content_keep_chrome!).
    Excludes top 12% status/title chrome and bottom 12% nav/gesture bar (or detected chrome bounds),
    resizes to width 270px, checks 16-level dominant color ratio and gradient edge density.
    """
    from PIL import Image

    with Image.open(io.BytesIO(image_bytes)) as img:
        rgb = img.convert("RGB")
        w, h = rgb.size
        top_cut = int(h * 0.12)
        bot_cut = int(h * 0.88)

        # Refine content ROI using hierarchy chrome bars when available
        if root is not None:
            for node in collect_visible_nodes(root):
                bh = node.bounds.height
                bw = node.bounds.width
                if bw < w * 0.7 or bh <= 0:
                    continue
                if node.bounds.y1 <= int(h * 0.06) and node.bounds.y2 <= int(h * 0.18):
                    top_cut = max(top_cut, node.bounds.y2)
                if node.bounds.y2 >= int(h * 0.94) and node.bounds.y1 >= int(h * 0.82):
                    bot_cut = min(bot_cut, node.bounds.y1)

        if bot_cut - top_cut < max(20, int(h * 0.2)):
            top_cut, bot_cut = int(h * 0.12), int(h * 0.88)

        roi = rgb.crop((0, top_cut, w, bot_cut))
        new_w = 270
        new_h = max(1, int(roi.height * (new_w / max(1, roi.width))))
        small = roi.resize((new_w, new_h), Image.Resampling.BILINEAR)
        pixels = list(small.getdata())
        total = len(pixels)
        if total == 0:
            return {"signal": None, "dominant_ratio": 0.0, "edge_density": 1.0}

        # 16-level quantization per RGB channel
        buckets: dict[tuple[int, int, int], int] = {}
        for r, g, b in pixels:
            key = (r >> 4, g >> 4, b >> 4)
            buckets[key] = buckets.get(key, 0) + 1
        dominant_ratio = max(buckets.values()) / total

        # Fast grayscale gradient edge density (equivalent threshold to Canny < 0.002)
        gray = list(small.convert("L").getdata())
        edge_pixels = 0
        for y in range(new_h - 1):
            row_off = y * new_w
            nxt_off = (y + 1) * new_w
            for x in range(new_w - 1):
                gx = abs(gray[row_off + x + 1] - gray[row_off + x])
                gy = abs(gray[nxt_off + x] - gray[row_off + x])
                if gx + gy > 45:
                    edge_pixels += 1
        edge_density = edge_pixels / max(1, (new_w - 1) * (new_h - 1))

    signal: str | None = None
    if dominant_ratio >= 0.97 and edge_density < 0.002:
        signal = "BLANK_SCREEN"
    elif 0.92 <= dominant_ratio < 0.97 and edge_density < 0.005:
        signal = "BLANK_SUSPECT"

    return {
        "signal": signal,
        "dominant_ratio": round(dominant_ratio, 4),
        "edge_density": round(edge_density, 5),
        "roi": {"top": top_cut, "bottom": bot_cut, "height": bot_cut - top_cut},
    }
