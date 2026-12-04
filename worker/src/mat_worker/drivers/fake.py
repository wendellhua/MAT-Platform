"""Offline FakeDriver loading recorded fixture snapshots & state transitions (P7 / AC-F02-03)."""

from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Any

from mat_shared.ui.models import Capability, DeviceInfo, PageInfo, UINode
from mat_worker.drivers.base import MobileDeviceDriver, SelfCheckResult


class FakeDriver(MobileDeviceDriver):
    """Deterministic offline driver powered by tests/fixtures JSON snapshots."""

    def __init__(self, fixture_path: str | Path) -> None:
        self.fixture_path = Path(fixture_path)
        data = json.loads(self.fixture_path.read_text(encoding="utf-8"))
        self._info = DeviceInfo(**data["device_info"])
        self._states: dict[str, dict[str, Any]] = data["states"]
        self._transitions: list[dict[str, Any]] = data.get("transitions", [])
        self._current_state: str = data["initial_state"]
        self._installed: set[str] = set(data.get("installed_apps", []))
        self._toast: str | None = None
        self._ime: str = "com.fake/.DefaultIME"
        self._original_ime: str = self._ime
        self.action_log: list[dict[str, Any]] = []

    @property
    def current_state_name(self) -> str:
        return self._current_state

    def capabilities(self) -> set[Capability]:
        return {
            Capability.HIERARCHY,
            Capability.CLEAR_DATA,
            Capability.GRANT_PERMISSION,
            Capability.ACTIVITY_NAME,
            Capability.TOAST,
            Capability.LOGCAT,
            Capability.REMOTE_CONTROL,
            Capability.IME_RESTORE,
        }

    def device_info(self) -> DeviceInfo:
        return self._info

    def install(self, apk_path: str, options: dict[str, Any] | None = None) -> None:
        self.action_log.append({"action": "install", "apk_path": apk_path, "options": options})

    def uninstall(self, app_id: str) -> None:
        self._installed.discard(app_id)
        self.action_log.append({"action": "uninstall", "app_id": app_id})

    def is_installed(self, app_id: str) -> bool:
        return app_id in self._installed

    def launch(self, app_id: str, activity: str | None = None) -> None:
        self._installed.add(app_id)
        self.action_log.append({"action": "launch", "app_id": app_id, "activity": activity})

    def stop(self, app_id: str) -> None:
        self.action_log.append({"action": "stop", "app_id": app_id})

    def clear_data(self, app_id: str) -> None:
        self.action_log.append({"action": "clear_data", "app_id": app_id})

    def grant_permissions(self, app_id: str, perms: list[str]) -> None:
        self.action_log.append({"action": "grant_permissions", "app_id": app_id, "perms": perms})

    def app_pid(self, app_id: str) -> int | None:
        st = self._states[self._current_state]
        return st.get("pid", 1001)

    def current_page(self) -> PageInfo:
        st = self._states[self._current_state]
        return PageInfo(package=st.get("package", ""), activity=st.get("activity", ""))

    def screenshot(self, quality: int = 80) -> bytes:
        st = self._states[self._current_state]
        b64 = st.get("screenshot_b64", "")
        return base64.b64decode(b64) if b64 else b"\xff\xd8\xff\xd9"

    def hierarchy(self) -> UINode:
        st = self._states[self._current_state]
        return UINode(**st["hierarchy"])

    def _apply_transition(
        self, action: str, x: int | None = None, y: int | None = None, **kw: Any
    ) -> None:
        for tr in self._transitions:
            if tr["from"] != self._current_state or tr["action"] != action:
                continue
            rect = tr.get("rect")
            if rect and x is not None and y is not None:
                if not (rect[0] <= x <= rect[2] and rect[1] <= y <= rect[3]):
                    continue
            if "key" in tr and tr["key"] != kw.get("key"):
                continue
            self._current_state = tr["to"]
            if "toast" in tr:
                self._toast = tr["toast"]
            return

    def tap(self, x: int, y: int) -> None:
        self.action_log.append({"action": "tap", "x": x, "y": y})
        self._apply_transition("tap", x=x, y=y)

    def double_tap(self, x: int, y: int) -> None:
        self.action_log.append({"action": "double_tap", "x": x, "y": y})
        self._apply_transition("double_tap", x=x, y=y)

    def long_press(self, x: int, y: int, ms: int = 800) -> None:
        self.action_log.append({"action": "long_press", "x": x, "y": y, "ms": ms})
        self._apply_transition("long_press", x=x, y=y)

    def swipe(self, x1: int, y1: int, x2: int, y2: int, ms: int = 300) -> None:
        self.action_log.append({"action": "swipe", "x1": x1, "y1": y1, "x2": x2, "y2": y2})
        self._apply_transition("swipe")

    def input_text(self, text: str, clear: bool = True) -> None:
        self.action_log.append({"action": "input_text", "text": text, "clear": clear})
        self._apply_transition("input_text")

    def submit_ime_action(self) -> None:
        self.action_log.append({"action": "submit_ime_action"})
        self._apply_transition("submit_ime_action")

    def press_key(self, key: str) -> None:
        self.action_log.append({"action": "press_key", "key": key})
        self._apply_transition("press_key", key=key)

    def get_toast(self, wait_s: float = 0.5) -> str | None:
        return self._toast

    def reset_toast(self) -> None:
        self._toast = None

    def wake(self) -> None:
        self.action_log.append({"action": "wake"})

    def unlock_swipe(self) -> None:
        self.action_log.append({"action": "unlock_swipe"})

    def current_ime(self) -> str:
        return self._ime

    def set_fast_ime(self) -> None:
        self._ime = "com.github.uiautomator/.FastInputIME"

    def restore_ime(self) -> None:
        self._ime = self._original_ime

    def self_check(self) -> SelfCheckResult:
        return SelfCheckResult(True, "IDLE", "", self._info)
