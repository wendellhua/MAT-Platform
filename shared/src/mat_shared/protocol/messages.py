"""Unified WebSocket protocol envelopes for /ws/worker and /ws/ui."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from mat_shared.ids import new_id, utc_now_iso


class WorkerEnvelope(BaseModel):
    msg_id: str = Field(default_factory=new_id)
    type: str
    ts: str = Field(default_factory=utc_now_iso)
    job_id: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)


class UIEnvelope(BaseModel):
    type: str
    ts: str = Field(default_factory=utc_now_iso)
    project_id: str | None = None
    data: dict[str, Any] = Field(default_factory=dict)
