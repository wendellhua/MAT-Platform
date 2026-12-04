"""MobileDSL v1 Pydantic models and JSON Schema export (PRD 6.1)."""

from __future__ import annotations

from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator


class LocatorBy(StrEnum):
    ID = "id"
    TEXT = "text"
    TEXT_CONTAINS = "text_contains"
    DESC = "desc"
    XPATH = "xpath"
    OCR_TEXT = "ocr_text"
    IMAGE = "image"
    POINT = "point"


class ActionType(StrEnum):
    LAUNCH_APP = "LAUNCH_APP"
    STOP_APP = "STOP_APP"
    RESTART_APP = "RESTART_APP"
    TAP = "TAP"
    DOUBLE_TAP = "DOUBLE_TAP"
    LONG_PRESS = "LONG_PRESS"
    INPUT_TEXT = "INPUT_TEXT"
    CLEAR_TEXT = "CLEAR_TEXT"
    SWIPE = "SWIPE"
    PRESS_KEY = "PRESS_KEY"
    SCROLL_TO_FIND = "SCROLL_TO_FIND"
    WAIT = "WAIT"
    WAIT_FOR = "WAIT_FOR"
    WAIT_GONE = "WAIT_GONE"
    TAP_IF_EXISTS = "TAP_IF_EXISTS"
    OPEN_DEEPLINK = "OPEN_DEEPLINK"
    EXTRACT_TEXT = "EXTRACT_TEXT"
    HTTP_HOOK = "HTTP_HOOK"
    CALL_CASE = "CALL_CASE"
    ASSERT_EXISTS = "ASSERT_EXISTS"
    ASSERT_NOT_EXISTS = "ASSERT_NOT_EXISTS"
    ASSERT_TEXT = "ASSERT_TEXT"
    ASSERT_PAGE = "ASSERT_PAGE"
    AI_ASSERT = "AI_ASSERT"


INTERACTIVE_ACTIONS = {
    ActionType.TAP,
    ActionType.DOUBLE_TAP,
    ActionType.LONG_PRESS,
    ActionType.SCROLL_TO_FIND,
    ActionType.TAP_IF_EXISTS,
}

ASSERT_ACTIONS = {
    ActionType.ASSERT_EXISTS,
    ActionType.ASSERT_NOT_EXISTS,
    ActionType.ASSERT_TEXT,
    ActionType.ASSERT_PAGE,
    ActionType.AI_ASSERT,
}


class Locator(BaseModel):
    by: LocatorBy
    value: str | list[float]
    index: int | None = Field(default=None, ge=0)


class PageHint(BaseModel):
    activity: str = ""
    structure_simhash: str = ""


class TextExpect(BaseModel):
    mode: Literal["equals", "contains", "regex"] = "contains"
    value: str


class HttpHookRequest(BaseModel):
    method: Literal["GET", "POST", "PUT", "PATCH", "DELETE"] = "POST"
    url: str
    headers: dict[str, str] = Field(default_factory=dict)
    json_body: dict[str, Any] | None = Field(default=None, alias="json")

    model_config = {"populate_by_name": True}


class DSLStep(BaseModel):
    id: str = Field(pattern=r"^[a-z0-9_]{1,32}$")
    action: ActionType
    desc: str = ""
    locators: list[Locator] = Field(default_factory=list)
    allow_coordinate_fallback: bool = False
    page_hint: PageHint | None = None
    on_fail: Literal["stop", "continue"] = "stop"
    timeout_ms: int | None = Field(default=None, ge=100, le=120000)

    # Action-specific optional fields
    clear_data: bool = False
    duration_ms: int | None = Field(default=None, ge=50, le=60000)
    text: str | None = None
    clear: bool = True
    submit: bool = False
    secure: bool = False
    direction: Literal["UP", "DOWN", "LEFT", "RIGHT"] | None = None
    from_point: list[float] | None = Field(default=None, alias="from")
    to_point: list[float] | None = Field(default=None, alias="to")
    key: Literal["BACK", "HOME", "ENTER", "RECENT"] | None = None
    max_swipes: int = Field(default=5, ge=1, le=30)
    uri: str | None = None
    save_as: str | None = None
    pattern: str | None = None
    request: HttpHookRequest | None = None
    expect_status: int | None = None
    extract: str | None = None
    case_ref: str | None = None
    expect: TextExpect | None = None
    activity: str | None = None
    title: str | None = None
    prompt: str | None = None

    model_config = {"populate_by_name": True}

    @model_validator(mode="after")
    def _validate_action_requirements(self) -> DSLStep:
        act = self.action
        if act in INTERACTIVE_ACTIONS:
            if not self.locators:
                raise ValueError(f"{act.value} 必须提供至少一个定位器")
            if not self.desc.strip():
                raise ValueError(f"{act.value} 必须填写 desc 用于语义说明与自愈")
        if act == ActionType.INPUT_TEXT and self.text is None:
            raise ValueError("INPUT_TEXT 必须填写 text")
        if act == ActionType.PRESS_KEY and not self.key:
            raise ValueError("PRESS_KEY 必须指定 key")
        if act == ActionType.WAIT and not self.duration_ms:
            raise ValueError("WAIT 必须指定 duration_ms")
        if act == ActionType.OPEN_DEEPLINK and not self.uri:
            raise ValueError("OPEN_DEEPLINK 必须指定 uri")
        if act == ActionType.EXTRACT_TEXT and (not self.locators or not self.save_as):
            raise ValueError("EXTRACT_TEXT 必须指定 locators 与 save_as")
        if act == ActionType.CALL_CASE and not self.case_ref:
            raise ValueError("CALL_CASE 必须指定 case_ref")
        if act == ActionType.HTTP_HOOK:
            if not self.request:
                raise ValueError("HTTP_HOOK 必须指定 request")
            if not (
                self.request.url.startswith("http://") or self.request.url.startswith("https://")
            ):
                raise ValueError("HTTP_HOOK 仅允许 http/https URL")
        if act in (
            ActionType.WAIT_FOR,
            ActionType.WAIT_GONE,
            ActionType.ASSERT_EXISTS,
            ActionType.ASSERT_NOT_EXISTS,
        ):
            if not self.locators:
                raise ValueError(f"{act.value} 必须提供 locators")
        if act == ActionType.ASSERT_TEXT and (not self.locators or not self.expect):
            raise ValueError("ASSERT_TEXT 必须提供 locators 与 expect")
        if act == ActionType.ASSERT_PAGE and not self.activity:
            raise ValueError("ASSERT_PAGE 必须指定 activity")
        if act == ActionType.AI_ASSERT and (not self.prompt or not self.desc.strip()):
            raise ValueError("AI_ASSERT 必须指定 prompt 与 desc")
        return self


class MobileDSLCase(BaseModel):
    schema_version: Literal[1] = 1
    case_id: str = Field(pattern=r"^[A-Za-z0-9_]{3,64}$")
    title: str = Field(min_length=1, max_length=255)
    platform: Literal["ANDROID"] = "ANDROID"
    app_id: str = ""
    priority: Literal["P0", "P1", "P2", "P3"] = "P1"
    tags: list[str] = Field(default_factory=list)
    variables: dict[str, Any] = Field(default_factory=dict)
    dataset_ref: str | None = None
    setup: list[DSLStep] = Field(default_factory=list)
    steps: list[DSLStep] = Field(min_length=1)
    teardown: list[DSLStep] = Field(default_factory=list)

    def all_steps(self) -> list[DSLStep]:
        return [*self.setup, *self.steps, *self.teardown]

    def count_assertions(self) -> int:
        return sum(1 for s in self.all_steps() if s.action in ASSERT_ACTIONS)


def export_dsl_schema() -> dict[str, Any]:
    """Export JSON Schema for frontend Monaco-YAML validation (PRD 6.1.2)."""
    return MobileDSLCase.model_json_schema()
