"""Strict Pydantic v2 schemas for all 4 AI Agents & coordinate calibration (PRD 6.6.2 / 6.6.3)."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class HealAgentOutput(BaseModel):
    found: bool
    mark_id: int | None = None
    bbox: list[float] | None = None
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    reason: str = ""


class AIAssertOutput(BaseModel):
    passed: bool
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    reason: str = ""
    evidence_bbox: list[float] | None = None


class L2ConfirmOutput(BaseModel):
    is_issue: bool
    issue_type: str | None = None
    severity: str | None = None
    reason: str = ""
    bbox: list[float] | None = None


class L2PopupOutput(BaseModel):
    is_popup: bool
    close_mark_id: int | None = None
    reason: str = ""


class CaseDiagnoseOutput(BaseModel):
    category: str = Field(
        default="UNKNOWN",
        pattern=r"^(PRODUCT_BUG|ENV_ISSUE|SCRIPT_OUTDATED|DATA_ISSUE|UNKNOWN)$",
    )
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)
    conclusion: str = ""
    suggestion: str = ""


class TaskClusterItem(BaseModel):
    category: str
    title: str
    case_ids: list[str] = Field(default_factory=list)
    conclusion: str = ""


class TaskDiagnoseOutput(BaseModel):
    clusters: list[TaskClusterItem] = Field(default_factory=list)
    summary: str = ""


class CoordVerifyOutput(BaseModel):
    found: bool
    bbox: list[float] | None = None
    reason: str = ""


class ControlPlanItem(BaseModel):
    mark_id: int
    priority: int = 5
    skip: bool = False
    reason: str = ""


class ExplorerPlanOutput(BaseModel):
    page_name: str = "未命名页面"
    page_summary: str = ""
    subgoal_status: list[dict[str, Any]] | None = None
    control_plan: list[ControlPlanItem] = Field(default_factory=list)


class DraftGenOutput(BaseModel):
    title: str = "自动生成用例"
    step_descs: list[str] = Field(default_factory=list)
    assert_suggestions: list[dict[str, Any]] = Field(default_factory=list)
