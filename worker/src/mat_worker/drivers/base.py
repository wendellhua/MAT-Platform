"""Unified MobileDeviceDriver abstract interface (PRD 5.3)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any

from mat_shared.ui.models import Capability, DeviceInfo, PageInfo, UINode


@dataclass
class SelfCheckResult:
    ok: bool
    status: str  # IDLE | ERROR
    reason: str = ""
    device_info: DeviceInfo | None = None


class MobileDeviceDriver(ABC):
    @abstractmethod
    def capabilities(self) -> set[Capability]: ...

    @abstractmethod
    def device_info(self) -> DeviceInfo: ...

    @abstractmethod
    def install(self, apk_path: str, options: dict[str, Any] | None = None) -> None: ...

    @abstractmethod
    def uninstall(self, app_id: str) -> None: ...

    @abstractmethod
    def is_installed(self, app_id: str) -> bool: ...

    @abstractmethod
    def launch(self, app_id: str, activity: str | None = None) -> None: ...

    @abstractmethod
    def stop(self, app_id: str) -> None: ...

    @abstractmethod
    def clear_data(self, app_id: str) -> None: ...

    @abstractmethod
    def grant_permissions(self, app_id: str, perms: list[str]) -> None: ...

    @abstractmethod
    def app_pid(self, app_id: str) -> int | None: ...

    @abstractmethod
    def current_page(self) -> PageInfo: ...

    @abstractmethod
    def screenshot(self, quality: int = 80) -> bytes: ...

    @abstractmethod
    def hierarchy(self) -> UINode: ...

    @abstractmethod
    def tap(self, x: int, y: int) -> None: ...

    @abstractmethod
    def double_tap(self, x: int, y: int) -> None: ...

    @abstractmethod
    def long_press(self, x: int, y: int, ms: int = 800) -> None: ...

    @abstractmethod
    def swipe(self, x1: int, y1: int, x2: int, y2: int, ms: int = 300) -> None: ...

    @abstractmethod
    def input_text(self, text: str, clear: bool = True) -> None: ...

    @abstractmethod
    def submit_ime_action(self) -> None: ...

    @abstractmethod
    def press_key(self, key: str) -> None: ...

    @abstractmethod
    def get_toast(self, wait_s: float = 0.5) -> str | None: ...

    @abstractmethod
    def reset_toast(self) -> None: ...

    @abstractmethod
    def wake(self) -> None: ...

    @abstractmethod
    def unlock_swipe(self) -> None: ...

    @abstractmethod
    def current_ime(self) -> str: ...

    @abstractmethod
    def set_fast_ime(self) -> None: ...

    @abstractmethod
    def restore_ime(self) -> None: ...

    @abstractmethod
    def self_check(self) -> SelfCheckResult: ...
