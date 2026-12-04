"""Core UI hierarchy and device capability models (PRD 5.3)."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, Field


class Capability(StrEnum):
    HIERARCHY = "HIERARCHY"
    CLEAR_DATA = "CLEAR_DATA"
    GRANT_PERMISSION = "GRANT_PERMISSION"
    ACTIVITY_NAME = "ACTIVITY_NAME"
    TOAST = "TOAST"
    LOGCAT = "LOGCAT"
    REMOTE_CONTROL = "REMOTE_CONTROL"
    IME_RESTORE = "IME_RESTORE"


class Bounds(BaseModel):
    x1: int
    y1: int
    x2: int
    y2: int

    @property
    def width(self) -> int:
        return max(0, self.x2 - self.x1)

    @property
    def height(self) -> int:
        return max(0, self.y2 - self.y1)

    @property
    def center(self) -> tuple[int, int]:
        return ((self.x1 + self.x2) // 2, (self.y1 + self.y2) // 2)

    def intersects_screen(self, screen_w: int, screen_h: int) -> bool:
        if self.width <= 0 or self.height <= 0:
            return False
        return self.x2 > 0 and self.y2 > 0 and self.x1 < screen_w and self.y1 < screen_h


class UINode(BaseModel):
    id: str = ""
    text: str = ""
    desc: str = ""
    cls: str = ""
    package: str = ""
    bounds: Bounds = Field(default_factory=lambda: Bounds(x1=0, y1=0, x2=0, y2=0))
    clickable: bool = False
    long_clickable: bool = False
    checkable: bool = False
    checked: bool = False
    selected: bool = False
    focusable: bool = False
    editable: bool = False
    scrollable: bool = False
    enabled: bool = True
    visible: bool = True
    depth: int = 0
    index_path: str = "0"
    children: list[UINode] = Field(default_factory=list)


class PageInfo(BaseModel):
    package: str = ""
    activity: str = ""


class DeviceInfo(BaseModel):
    serial: str
    platform: str = "ANDROID"
    driver_type: str = "ANDROID_U2"
    connection_type: str = "USB"
    model: str = ""
    brand: str = ""
    manufacturer: str = ""
    market_name: str = ""
    device_code: str = ""
    soc_name: str = ""
    soc_code: str = ""
    board_platform: str = ""
    cpu_cores: int | None = None
    gpu: str = ""
    ram_gb: int | None = None
    os_version: str = ""
    api_level: int | None = None
    resolution: str = ""
    screen_width: int = 0
    screen_height: int = 0
    abi: str = ""
    battery: int | None = None
    current_ime: str = ""
    capabilities: list[str] = Field(default_factory=list)
