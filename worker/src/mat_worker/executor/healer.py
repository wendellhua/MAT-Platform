"""Worker -> Server AI Proxy and Tier 5 RemoteHealer (ADR-02: Worker never holds model API keys)."""

from __future__ import annotations

import base64
from typing import Any, Protocol

import httpx

from mat_shared.dsl.models import DSLStep
from mat_shared.ui.fingerprint import compute_page_fingerprint
from mat_shared.ui.models import UINode
from mat_shared.ui.som import (
    build_som_annotation,
    check_page_hint_mismatch,
    resize_for_vlm,
)
from mat_worker.vision.executor import image_bytes_to_webp


class AIClientProtocol(Protocol):
    def heal(self, payload: dict[str, Any]) -> dict[str, Any]: ...
    def ai_assert(self, payload: dict[str, Any]) -> dict[str, Any]: ...
    def l2_confirm(self, payload: dict[str, Any]) -> dict[str, Any]: ...
    def l2_popup(self, payload: dict[str, Any]) -> dict[str, Any]: ...


class ServerAIProxy:
    """Synchronous HTTP client invoking Server /internal/agent/* endpoints with X-Worker-Token."""

    def __init__(
        self,
        *,
        server_url: str,
        worker_token: str,
        project_id: str,
        task_id: str | None = None,
        case_run_id: str | None = None,
        timeout_s: float = 70.0,
    ) -> None:
        self.base_url = server_url.rstrip("/")
        self.headers = {"X-Worker-Token": worker_token}
        self.project_id = project_id
        self.task_id = task_id
        self.case_run_id = case_run_id
        self.timeout_s = timeout_s

    def _post(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        body = {
            "project_id": self.project_id,
            "task_id": self.task_id,
            "case_run_id": self.case_run_id,
            **payload,
        }
        with httpx.Client(timeout=self.timeout_s) as client:
            resp = client.post(f"{self.base_url}{path}", headers=self.headers, json=body)
            resp.raise_for_status()
            return resp.json()

    def heal(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._post("/internal/agent/heal", payload)

    def ai_assert(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._post("/internal/agent/assert", payload)

    def l2_confirm(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._post("/internal/agent/confirm", payload)

    def l2_popup(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._post("/internal/agent/popup", payload)


class RemoteHealer:
    """Tier 5 HealerProtocol implementation calling Server /internal/agent/heal with dual clean+SoM images."""

    def __init__(self, ai_client: AIClientProtocol) -> None:
        self.ai_client = ai_client

    def heal(
        self,
        *,
        step: DSLStep,
        screenshot: bytes,
        hierarchy: UINode,
        activity: str,
    ) -> tuple[bool, tuple[int, int] | None, dict[str, Any]]:
        rz_probe = resize_for_vlm(screenshot, quality=80)
        fp = compute_page_fingerprint(hierarchy, activity, rz_probe.orig_w, rz_probe.orig_h)

        # Pre-check page_hint mismatch locally before spending bandwidth or LLM calls (AC-F11-05)
        hint_dict = step.page_hint.model_dump() if step.page_hint is not None else None
        verdict, _dist, mismatch_reason = check_page_hint_mismatch(
            hint_dict, activity, fp.structure_simhash
        )
        if verdict == "MISMATCH":
            return False, None, {"error_code": "PAGE_MISMATCH", "reason": mismatch_reason}

        som = build_som_annotation(screenshot, hierarchy)
        som_webp = image_bytes_to_webp(som.som_jpeg)
        resp = self.ai_client.heal(
            {
                "step_id": step.id,
                "action": step.action.value,
                "desc": step.desc,
                "page_hint": hint_dict,
                "current_activity": activity,
                "current_simhash": fp.structure_simhash,
                "clean_image_b64": base64.b64encode(som.clean_jpeg).decode("ascii"),
                "som_image_b64": base64.b64encode(som.som_jpeg).decode("ascii"),
                "controls_list": som.controls,
                "orig_w": som.orig_w,
                "orig_h": som.orig_h,
                "resized_w": som.resized_w,
                "resized_h": som.resized_h,
            }
        )
        resp["som_image_webp"] = som_webp
        if resp.get("allowed") and resp.get("click_point"):
            pt = resp["click_point"]
            return True, (int(pt[0]), int(pt[1])), resp
        return (
            False,
            None,
            {
                "reason": resp.get("reject_reason") or resp.get("reason") or "自愈门禁拒绝",
                "error_code": resp.get("error_code", ""),
                "ai_call_id": resp.get("ai_call_id", ""),
                "som_image_webp": som_webp,
            },
        )
