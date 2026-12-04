"""Universal OEM & App Security Keyboard detection and kernel-level ASCII injection helpers.

Solves real-device Android password input failures where OEM security keyboards
(e.g. vivo `com.vivo.secime.service`, OPPO `coloros.secime`, MIUI/Huawei `secime`)
hijack `inputType=textPassword` fields, block FastInputIME broadcasts, and set `FLAG_SECURE`.
"""

from __future__ import annotations

import shlex
from typing import Any

from mat_shared.detection.l1 import collect_visible_nodes

_SECURE_IME_PKG_HINTS = (
    "secime",
    "securekeyboard",
    "safeinput",
    "safekeyboard",
    "securitykeyboard",
    "softkeyboard.safe",
)

_HIDE_KEY_HINTS = (
    "输入法键盘的退出",
    "收起键盘",
    "隐藏键盘",
    "关闭键盘",
    "hide_btn",
)


def is_printable_ascii(text: str) -> bool:
    return bool(text) and all(32 <= ord(ch) <= 126 for ch in text)


def is_secure_keyboard_visible(tree: Any) -> bool:
    """Return True if an OEM or app custom security keyboard is currently visible on screen."""
    if tree is None:
        return False
    visible = collect_visible_nodes(tree)
    if not visible:
        return False
    sec_pkg_nodes = 0
    labeled_key_nodes = 0
    for n in visible:
        pkg_low = (n.package or "").lower()
        if any(hint in pkg_low for hint in _SECURE_IME_PKG_HINTS):
            sec_pkg_nodes += 1
            if sec_pkg_nodes >= 4:
                return True
        txt = (n.text or "").strip()
        if txt.startswith("输入法键盘的"):
            labeled_key_nodes += 1
            if labeled_key_nodes >= 8:
                return True
    return False


def find_secure_keyboard_hide_point(tree: Any) -> tuple[int, int] | None:
    """Locate the dismiss/exit button on an OEM security keyboard to clear FLAG_SECURE cleanly."""
    if tree is None:
        return None
    for n in collect_visible_nodes(tree):
        if not n.clickable:
            continue
        combined = f"{n.id} {n.text} {n.desc}".lower()
        if any(h in combined for h in _HIDE_KEY_HINTS):
            return n.bounds.center
    return None


def build_adb_input_text_commands(text: str) -> list[str]:
    """Convert printable ASCII text into shell-safe `input text` / `input keyevent` commands.

    Spaces are emitted via KEYCODE_SPACE (62); non-space chunks use POSIX `shlex.quote`
    so symbols like `@`, `!`, `#`, `$`, `_`, `-`, `.`, `*` are preserved verbatim on Android.
    """
    if not text:
        return []
    cmds: list[str] = []
    segments = text.split(" ")
    for idx, seg in enumerate(segments):
        if seg:
            cmds.append(f"input text {shlex.quote(seg)}")
        if idx < len(segments) - 1:
            cmds.append("input keyevent 62")
    return cmds
