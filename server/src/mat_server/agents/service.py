"""Server-side 4-Agent orchestration & guardrails: Tier 5 Healing, AI_ASSERT, L2 Confirm/Popup, Diagnostician & Coord Verify (F10 / F11)."""

from __future__ import annotations

import base64
from pathlib import Path
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from mat_server.agents.gateway import LLMGateway, extract_json_object, invoke_agent_json
from mat_server.agents.schemas import (
    AIAssertOutput,
    CaseDiagnoseOutput,
    CoordVerifyOutput,
    DraftGenOutput,
    ExplorerPlanOutput,
    HealAgentOutput,
    L2ConfirmOutput,
    L2PopupOutput,
    TaskDiagnoseOutput,
)
from mat_server.core.config import get_settings
from mat_server.core.security import decrypt_secret
from mat_server.models.orm import ModelProvider, Project
from mat_shared.rules.defaults import default_project_settings
from mat_shared.ui.som import (
    check_page_hint_mismatch,
    convert_bbox_to_orig,
    format_controls_table,
    matches_high_risk_word,
    resize_for_vlm,
)

_PROMPTS_DIR = Path(__file__).resolve().parent / "prompts"


def load_prompt_template(filename: str) -> str:
    p = _PROMPTS_DIR / filename
    return p.read_text(encoding="utf-8") if p.is_file() else ""


def _img_part(jpeg_b64: str) -> dict[str, Any]:
    return {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{jpeg_b64}"}}


def _build_native_locators_from_control(ctrl: dict[str, Any]) -> list[dict[str, Any]]: #从控件构建原生定位器
    """PRD 6.6.5 & P4: Build suggested Tier-1 locators strictly from REAL native node attributes (never LLM text)."""
    if ctrl.get("source") != "native":
        return []
    locs: list[dict[str, Any]] = []
    if ctrl.get("id"):
        locs.append({"by": "id", "value": str(ctrl["id"])})
    if ctrl.get("text"):
        locs.append({"by": "text", "value": str(ctrl["text"])})
    if ctrl.get("desc"):
        locs.append({"by": "desc", "value": str(ctrl["desc"])})
    return locs


async def _get_project_rules(db: AsyncSession, project_id: str) -> dict[str, Any]:
    proj = await db.get(Project, project_id)
    merged = default_project_settings()
    if proj and isinstance(proj.settings_json, dict):
        merged.update(proj.settings_json)
    return merged


async def run_tier5_heal(
    db: AsyncSession,
    *,
    project_id: str,
    task_id: str | None,
    case_run_id: str | None,
    step_id: str,
    action: str,
    desc: str,
    page_hint: dict[str, Any] | None,
    current_activity: str,
    current_simhash: str,
    clean_image_b64: str,
    som_image_b64: str,
    controls_list: list[dict[str, Any]],
    orig_w: int,
    orig_h: int,
    resized_w: int,
    resized_h: int,
    baseline_crop_b64: str | None = None,
) -> dict[str, Any]:
    """PRD 6.6.5: Enforce ALL Tier 5 gates in Server before AND after CODE_HEALING LLM call."""
    rules = await _get_project_rules(db, project_id)
    if not rules.get("heal_enabled", True):
        return {"allowed": False, "reject_reason": "项目已关闭 Tier 5 AI 自愈", "confidence": 0.0}

    # Gate 1: TAP_IF_EXISTS forbidden
    if action == "TAP_IF_EXISTS":
        return {
            "allowed": False,
            "reject_reason": "TAP_IF_EXISTS 不允许触发 Tier 5 自愈",
            "confidence": 0.0,
        }

    # Gate 2: page_hint PAGE_MISMATCH blocks BEFORE calling LLM (AC-F11-05)
    verdict, dist, mismatch_reason = check_page_hint_mismatch(
        page_hint, current_activity, current_simhash
    )
    if verdict == "MISMATCH":
        from mat_server.services.log_service import add_exec_log

        add_exec_log(
            db,
            module="AGENT",
            event_code="HEAL_GATE_REJECT",
            message=f"[CODE_HEALING] 步骤 {step_id} 触发 PAGE_MISMATCH 前置拦截（0 LLM）：{mismatch_reason}",
            level="WARN",
            detail={"step_id": step_id, "error_code": "PAGE_MISMATCH", "distance": dist},
            project_id=project_id,
            task_id=task_id,
            case_run_id=case_run_id,
        )
        await db.commit()
        return {
            "allowed": False,
            "reject_reason": f"PAGE_MISMATCH: {mismatch_reason}",
            "error_code": "PAGE_MISMATCH",
            "confidence": 0.0,
        }

    # Build dual-image prompt (clean + SoM + optional baseline crop)
    system_prompt = load_prompt_template("code_healing.md")
    user_parts: list[dict[str, Any]] = [
        {
            "type": "text",
            "text": (
                f"步骤描述：{desc}\n"
                f"当前页面 Activity：{current_activity}\n"
                f"控件列表：\n{format_controls_table(controls_list)}\n"
                "图1为未标注原图，图2为 SoM 编号标注图。请返回严格 JSON。"
            ),
        },
        _img_part(clean_image_b64),
        _img_part(som_image_b64),
    ]
    img_cnt = 2
    if baseline_crop_b64:
        user_parts.append(_img_part(baseline_crop_b64))
        img_cnt = 3

    parsed, call_id, provider, err = await invoke_agent_json(
        db,
        project_id=project_id,
        agent_name="CODE_HEALING",
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_parts},
        ],
        schema_cls=HealAgentOutput,
        image_count=img_cnt,
        task_id=task_id,
        case_run_id=case_run_id,
        force_temperature=0.0,
        require_coord_verified=True,
    )
    if parsed is None:
        return {
            "allowed": False,
            "reject_reason": err or "AI 自愈判定失败",
            "confidence": 0.0,
            "ai_call_id": call_id,
        }

    # Gate 3: found & confidence >= heal_min_confidence (0.80 per AC-F11-06)
    min_conf = float(rules.get("heal_min_confidence", 0.80))
    if not parsed.found or parsed.confidence < min_conf:
        return {
            "allowed": False,
            "reject_reason": (
                f"自愈置信度 {parsed.confidence:.2f} 低于阈值 {min_conf:.2f}"
                if parsed.found
                else (parsed.reason or "模型未找到匹配目标")
            ),
            "confidence": parsed.confidence,
            "reason": parsed.reason,
            "ai_call_id": call_id,
        }

    # Gate 4 & 5: resolve mark_id or convertible bbox & check high-risk words (AC-F11-05)
    ctrl_by_id = {int(c["mark_id"]): c for c in controls_list if "mark_id" in c}
    selected_ctrl = ctrl_by_id.get(parsed.mark_id) if parsed.mark_id is not None else None
    high_risk_words = rules.get("high_risk_words")

    click_point: list[int] | None = None
    orig_bbox: list[int] | None = None
    suggested_locators: list[dict[str, Any]] = []

    if selected_ctrl is not None:
        hit_word = matches_high_risk_word(selected_ctrl, high_risk_words)
        if hit_word:
            from mat_server.services.log_service import add_exec_log

            add_exec_log(
                db,
                module="AGENT",
                event_code="HEAL_HIGH_RISK_BLOCKED",
                message=f"[CODE_HEALING] 步骤 {step_id} 命中高危词「{hit_word}」，拒绝自愈点击",
                level="WARN",
                detail={"step_id": step_id, "mark_id": parsed.mark_id, "hit_word": hit_word},
                project_id=project_id,
                task_id=task_id,
                case_run_id=case_run_id,
            )
            await db.commit()
            return {
                "allowed": False,
                "reject_reason": f"HIGH_RISK_BLOCKED: 选中控件命中高危操作词「{hit_word}」，禁止自愈点击",
                "confidence": parsed.confidence,
                "mark_id": parsed.mark_id,
                "reason": parsed.reason,
                "ai_call_id": call_id,
            }
        if selected_ctrl.get("source") == "native":
            click_point = list(selected_ctrl["center"])
            orig_bbox = list(selected_ctrl["bounds"])
            suggested_locators = _build_native_locators_from_control(selected_ctrl)
        elif parsed.bbox and provider is not None:
            orig_bbox, pt = convert_bbox_to_orig(
                parsed.bbox, provider.coord_mode, orig_w, orig_h, resized_w, resized_h
            )
            click_point = [pt[0], pt[1]]
        else:
            click_point = list(selected_ctrl["center"])
            orig_bbox = list(selected_ctrl["bounds"])
    elif parsed.bbox and provider is not None and provider.coord_mode != "mark_id_only":
        orig_bbox, pt = convert_bbox_to_orig(
            parsed.bbox, provider.coord_mode, orig_w, orig_h, resized_w, resized_h
        )
        click_point = [pt[0], pt[1]]
    else:
        return {
            "allowed": False,
            "reject_reason": f"模型返回的 mark_id({parsed.mark_id}) 在控件列表中不存在且无可换算坐标框",
            "confidence": parsed.confidence,
            "reason": parsed.reason,
            "ai_call_id": call_id,
        }

    return {
        "allowed": True,
        "mark_id": parsed.mark_id,
        "bbox": orig_bbox,
        "click_point": click_point,
        "confidence": parsed.confidence,
        "reason": parsed.reason,
        "source": selected_ctrl.get("source") if selected_ctrl else "bbox",
        "matched_control": selected_ctrl,
        "suggested_locators": suggested_locators,
        "suggested_page_hint": {
            "activity": current_activity,
            "structure_simhash": current_simhash,
        },
        "page_hint_warning": mismatch_reason if verdict == "WARN" else "",
        "ai_call_id": call_id,
    }


async def run_ai_assert(
    db: AsyncSession,
    *,
    project_id: str,
    task_id: str | None,
    case_run_id: str | None,
    step_id: str,
    prompt: str,
    clean_image_b64: str,
    visible_texts: list[str],
    orig_w: int = 1080,
    orig_h: int = 2400,
    resized_w: int = 720,
    resized_h: int = 1600,
) -> dict[str, Any]:
    """FR-F11-01 & P4: Execute AI_ASSERT via SMART_VERIFIER (temperature=0, NEVER cached, low confidence => FAILED)."""
    rules = await _get_project_rules(db, project_id)
    min_conf = float(rules.get("assert_min_confidence", 0.70))
    system_prompt = load_prompt_template("smart_verifier.md")
    text_block = (
        f"任务类型：AI_ASSERT（语义断言）\n"
        f"断言要求：{prompt}\n"
        f"页面可见文本：{', '.join(visible_texts[:80])}\n"
        "请基于截图和可见文本严格判断是否满足断言，仅返回 JSON。"
    )
    parsed, call_id, provider, err = await invoke_agent_json(
        db,
        project_id=project_id,
        agent_name="SMART_VERIFIER",
        messages=[
            {"role": "system", "content": system_prompt},
            {
                "role": "user",
                "content": [{"type": "text", "text": text_block}, _img_part(clean_image_b64)],
            },
        ],
        schema_cls=AIAssertOutput,
        image_count=1,
        task_id=task_id,
        case_run_id=case_run_id,
        force_temperature=0.0,
        require_coord_verified=False,
    )
    if parsed is None:
        return {
            "passed": False,
            "confidence": 0.0,
            "reason": err or "AI_ASSERT 判定调用失败",
            "ai_call_id": call_id,
        }

    effective_pass = bool(parsed.passed and parsed.confidence >= min_conf)
    reason = parsed.reason
    if parsed.passed and parsed.confidence < min_conf:
        reason = f"置信度 {parsed.confidence:.2f} 低于门槛 {min_conf:.2f}，按不通过处理（{parsed.reason}）"

    ev_bbox = None
    if parsed.evidence_bbox and provider is not None:
        try:
            ev_bbox, _ = convert_bbox_to_orig(
                parsed.evidence_bbox, provider.coord_mode, orig_w, orig_h, resized_w, resized_h
            )
        except Exception:
            ev_bbox = None

    return {
        "passed": effective_pass,
        "confidence": parsed.confidence,
        "reason": reason,
        "evidence_bbox": ev_bbox,
        "ai_call_id": call_id,
    }


async def run_l2_confirm(
    db: AsyncSession,
    *,
    project_id: str,
    task_id: str | None,
    case_run_id: str | None,
    signal_type: str,
    clean_image_b64: str,
    visible_texts: list[str],
) -> dict[str, Any]:
    """FR-F11-03: L2 secondary confirmation for BLANK_SUSPECT / ERROR_TEXT_SUSPECT / visual patrol."""
    rules = await _get_project_rules(db, project_id)
    if not rules.get("l2_enabled", True):
        return {"is_issue": False, "reason": "项目已关闭 L2 复核", "ai_call_id": ""}

    system_prompt = load_prompt_template("smart_verifier.md")
    text_block = (
        f"任务类型：L2_CONFIRM（异常二次确认）\n"
        f"L1 疑似信号：{signal_type}\n"
        f"页面可见文本：{', '.join(visible_texts[:80])}\n"
        "请判断截图是否存在真实的界面异常/白屏/错乱/错误提示，仅返回 JSON。"
    )
    parsed, call_id, _prov, err = await invoke_agent_json(
        db,
        project_id=project_id,
        agent_name="SMART_VERIFIER",
        messages=[
            {"role": "system", "content": system_prompt},
            {
                "role": "user",
                "content": [{"type": "text", "text": text_block}, _img_part(clean_image_b64)],
            },
        ],
        schema_cls=L2ConfirmOutput,
        image_count=1,
        task_id=task_id,
        case_run_id=case_run_id,
        force_temperature=0.0,
    )
    if parsed is None:
        return {"is_issue": False, "reason": err, "ai_call_id": call_id}
    return {
        "is_issue": parsed.is_issue,
        "issue_type": parsed.issue_type,
        "severity": parsed.severity or "P2",
        "reason": parsed.reason,
        "bbox": parsed.bbox,
        "ai_call_id": call_id,
    }


async def run_l2_popup(
    db: AsyncSession,
    *,
    project_id: str,
    task_id: str | None,
    case_run_id: str | None,
    clean_image_b64: str,
    som_image_b64: str,
    controls_list: list[dict[str, Any]],
) -> dict[str, Any]:
    """FR-F11-03 & 6.7: Identify unknown popup and safe close mark_id when rule library cannot dismiss."""
    rules = await _get_project_rules(db, project_id)
    if not rules.get("l2_enabled", True):
        return {"is_popup": False, "reason": "项目已关闭 L2 弹窗处理", "ai_call_id": ""}

    system_prompt = load_prompt_template("smart_verifier.md")
    user_parts = [
        {
            "type": "text",
            "text": (
                f"任务类型：L2_POPUP（未知弹窗关闭识别）\n"
                f"控件列表：\n{format_controls_table(controls_list)}\n"
                "若存在遮挡主流程的弹窗，请返回安全关闭按钮的 close_mark_id，仅返回 JSON。"
            ),
        },
        _img_part(clean_image_b64),
        _img_part(som_image_b64),
    ]
    parsed, call_id, _prov, err = await invoke_agent_json(
        db,
        project_id=project_id,
        agent_name="SMART_VERIFIER",
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_parts},
        ],
        schema_cls=L2PopupOutput,
        image_count=2,
        task_id=task_id,
        case_run_id=case_run_id,
        force_temperature=0.0,
    )
    if parsed is None or not parsed.is_popup or parsed.close_mark_id is None:
        return {
            "is_popup": False,
            "reason": err or (parsed.reason if parsed else ""),
            "ai_call_id": call_id,
        }

    ctrl_map = {int(c["mark_id"]): c for c in controls_list if "mark_id" in c}
    target = ctrl_map.get(parsed.close_mark_id)
    if target is None:
        return {"is_popup": False, "reason": "返回的关闭按钮编号无效", "ai_call_id": call_id}
    hit = matches_high_risk_word(target, rules.get("high_risk_words"))
    if hit:
        return {
            "is_popup": False,
            "reason": f"弹窗关闭目标命中高危词「{hit}」，拒绝点击",
            "ai_call_id": call_id,
        }
    return {
        "is_popup": True,
        "close_mark_id": parsed.close_mark_id,
        "click_point": list(target["center"]),
        "reason": parsed.reason,
        "ai_call_id": call_id,
    }


async def run_task_diagnosis(
    db: AsyncSession,
    *,
    project_id: str,
    task_id: str,
    failure_items: list[dict[str, Any]],
) -> dict[str, Any] | None:
    """FR-F11-05 & AC-F11-04: Cluster task failures via DIAGNOSTICIAN (falls back to rule summary if unavailable)."""
    if not failure_items:
        return None
    system_prompt = load_prompt_template("diagnostician.md")
    lines = [
        f"- case_id={it['case_id']} status={it['status']} rule_category={it.get('category', 'UNKNOWN')} "
        f"conclusion={it.get('conclusion', '')} bugs={it.get('bug_titles', [])}"
        for it in failure_items[:40]
    ]
    parsed, call_id, _prov, _err = await invoke_agent_json(
        db,
        project_id=project_id,
        agent_name="DIAGNOSTICIAN",
        messages=[
            {"role": "system", "content": system_prompt},
            {
                "role": "user",
                "content": "请对以下回归失败用例按同一根因进行聚类汇总（相同崩溃必须归为一类）：\n"
                + "\n".join(lines),
            },
        ],
        schema_cls=TaskDiagnoseOutput,
        image_count=0,
        task_id=task_id,
        force_temperature=0.0,
    )
    if parsed is None:
        return None
    return {
        "clusters": [c.model_dump() for c in parsed.clusters],
        "summary": parsed.summary,
        "ai_call_id": call_id,
    }


async def run_case_diagnosis(
    db: AsyncSession,
    *,
    project_id: str,
    task_id: str,
    case_run_id: str,
    rule_category: str,
    signals: list[Any],
    conclusion: str,
    step_summary: str,
) -> dict[str, Any] | None:
    """FR-F11-05: Case-level failure/healed diagnosis."""
    system_prompt = load_prompt_template("diagnostician.md")
    parsed, call_id, _prov, _err = await invoke_agent_json(
        db,
        project_id=project_id,
        agent_name="DIAGNOSTICIAN",
        messages=[
            {"role": "system", "content": system_prompt},
            {
                "role": "user",
                "content": (
                    f"规则初步归因：{rule_category}\n"
                    f"L1 信号：{signals}\n"
                    f"步骤摘要：{step_summary}\n"
                    f"已有结论：{conclusion}\n"
                    "请输出用例级诊断 JSON。"
                ),
            },
        ],
        schema_cls=CaseDiagnoseOutput,
        image_count=0,
        task_id=task_id,
        case_run_id=case_run_id,
        force_temperature=0.0,
    )
    if parsed is None:
        return None
    out = parsed.model_dump()
    out["ai_call_id"] = call_id
    return out


async def run_coord_verification(
    model: ModelProvider,
    image_bytes: bytes,
    prompt: str,
) -> dict[str, Any]:
    """FR-F10-04 / AC-F10-01: Call vision model to locate target on image and convert coordinates back to orig pixels."""
    rz = resize_for_vlm(image_bytes, quality=80)
    b64 = base64.b64encode(rz.jpeg_bytes).decode("ascii")
    api_key = decrypt_secret(model.api_key_encrypted, get_settings().aa_secret_key)

    coord_hint = {
        "normalized_1000": "坐标范围 0-1000（[x1, y1, x2, y2]）",
        "normalized_1": "归一化小数坐标 0.0-1.0（[x1, y1, x2, y2]）",
        "pixel_resized": f"基于当前图像像素宽 {rz.resized_w} 高 {rz.resized_h}（[x1, y1, x2, y2]）",
        "mark_id_only": "返回归一化 0-1000 坐标框（[x1, y1, x2, y2]）",
    }.get(model.coord_mode, "坐标范围 0-1000")

    gateway = LLMGateway(timeout_s=60.0)
    res = await gateway.chat(
        base_url=model.base_url,
        api_key=api_key,
        model=model.model_name,
        messages=[
            {
                "role": "user",
                "content": [
                    {
                        "type": "text",
                        "text": (
                            f"请在图中定位「{prompt}」，按 {coord_hint} 返回严格 JSON："
                            '{"found": true, "bbox": [x1, y1, x2, y2], "reason": "..."}'
                        ),
                    },
                    _img_part(b64),
                ],
            }
        ],
        temperature=0.0,
        max_tokens=2048,
    )
    if not res.ok:
        return {
            "ok": False,
            "error": res.error,
            "latency_ms": res.latency_ms,
            "orig_width": rz.orig_w,
            "orig_height": rz.orig_h,
        }
    try:
        parsed = CoordVerifyOutput.model_validate(extract_json_object(res.content))
    except Exception as exc:
        return {
            "ok": False,
            "error": f"坐标 JSON 解析失败：{exc}",
            "raw_reply": res.content[:300],
            "latency_ms": res.latency_ms,
            "orig_width": rz.orig_w,
            "orig_height": rz.orig_h,
        }

    orig_bbox = None
    center = None
    if parsed.found and parsed.bbox and len(parsed.bbox) == 4:
        mode = "normalized_1000" if model.coord_mode == "mark_id_only" else model.coord_mode
        orig_bbox, pt = convert_bbox_to_orig(
            parsed.bbox, mode, rz.orig_w, rz.orig_h, rz.resized_w, rz.resized_h
        )
        center = [pt[0], pt[1]]

    return {
        "ok": True,
        "found": parsed.found,
        "raw_bbox": parsed.bbox,
        "orig_bbox": orig_bbox,
        "center": center,
        "coord_mode": model.coord_mode,
        "orig_width": rz.orig_w,
        "orig_height": rz.orig_h,
        "resized_width": rz.resized_w,
        "resized_height": rz.resized_h,
        "reason": parsed.reason,
        "latency_ms": res.latency_ms,
        "screenshot_b64": b64,
    }


def _heuristic_control_plan(
    controls_list: list[dict[str, Any]],
    high_risk_words: list[str] | None,
    orig_h: int = 2400,
) -> list[dict[str, Any]]:
    """PRD FR-F12-02 fallback order: Top nav -> Bottom tab -> First list items -> Buttons; high-risk ALWAYS skipped."""
    plan: list[dict[str, Any]] = []
    for ctrl in controls_list:
        mid = int(ctrl.get("mark_id") or 0)
        hit = matches_high_risk_word(ctrl, high_risk_words)
        if hit:
            plan.append(
                {
                    "mark_id": mid,
                    "priority": 99,
                    "skip": True,
                    "reason": f"高危词拦截：{hit}",
                }
            )
            continue
        cy_ratio = (ctrl.get("center") or [0, 0])[1] / max(1, orig_h)
        cls_name = str(ctrl.get("cls") or "")
        if cy_ratio <= 0.14:
            prio = 1  # Top nav
        elif cy_ratio >= 0.86:
            prio = 2  # Bottom tab
        elif "Button" in cls_name:
            prio = 4
        else:
            prio = 3  # List item / card
        plan.append({"mark_id": mid, "priority": prio, "skip": False, "reason": "启发式排序"})
    plan.sort(key=lambda x: (x["skip"], x["priority"], x["mark_id"]))
    return plan


async def run_explorer_plan(
    db: AsyncSession,
    *,
    project_id: str,
    exploration_id: str | None,
    task_id: str | None,
    activity: str,
    nav_title: str,
    bottom_tab: str,
    test_intent: str,
    visited_summaries: list[str],
    ineffective_marks: list[int],
    clean_image_b64: str,
    som_image_b64: str,
    controls_list: list[dict[str, Any]],
    orig_h: int = 2400,
) -> dict[str, Any]:
    """FR-F12-02/05/06: Plan control clicks ONCE per newly discovered page fingerprint with strict high-risk filtering."""
    rules = await _get_project_rules(db, project_id)
    high_risk_words = rules.get("high_risk_words")
    system_prompt = load_prompt_template("explorer.md")

    user_text = (
        f"当前 Activity：{activity} | 标题：{nav_title} | 底部Tab：{bottom_tab}\n"
        f"测试意图：{test_intent or '自由探索产品主要功能页面'}\n"
        f"已访问页面摘要：{visited_summaries[-12:]}\n"
        f"已标记无效编号：{ineffective_marks}\n"
        f"高危禁点词：{high_risk_words}\n"
        f"控件列表：\n{format_controls_table(controls_list)}\n"
        "请针对该新页面一次性输出 control_plan（严格 JSON）。"
    )

    parsed, call_id, _prov, err = await invoke_agent_json(
        db,
        project_id=project_id,
        agent_name="EXPLORER",
        messages=[
            {"role": "system", "content": system_prompt},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": user_text},
                    _img_part(clean_image_b64),
                    _img_part(som_image_b64),
                ],
            },
        ],
        schema_cls=ExplorerPlanOutput,
        image_count=2,
        task_id=task_id,
        exploration_id=exploration_id,
        force_temperature=0.0,
    )

    ctrl_by_id = {int(c["mark_id"]): c for c in controls_list if "mark_id" in c}
    if parsed is None:
        return {
            "page_name": nav_title or activity.rsplit(".", 1)[-1] or "未命名页面",
            "page_summary": err or "启发式兜底规划",
            "subgoal_status": None,
            "control_plan": _heuristic_control_plan(controls_list, high_risk_words, orig_h),
            "ai_call_id": call_id,
            "fallback": True,
        }

    def _is_placeholder(txt: str) -> bool:
        t = (txt or "").strip()
        return (not t) or t in ("...", "…", "未命名", "未命名页面")

    # Server-enforced high-risk filter OVERRIDES any LLM plan item & filters placeholder responses (Bug #4 fix)
    sanitized: list[dict[str, Any]] = []
    seen_mids: set[int] = set()
    for item in parsed.control_plan:
        if item.mark_id not in ctrl_by_id or item.mark_id in seen_mids:
            continue
        seen_mids.add(item.mark_id)
        ctrl = ctrl_by_id[item.mark_id]
        hit = matches_high_risk_word(ctrl, high_risk_words)
        if hit:
            sanitized.append(
                {
                    "mark_id": item.mark_id,
                    "priority": 99,
                    "skip": True,
                    "reason": f"高危词拦截：{hit}",
                }
            )
        else:
            dumped = item.model_dump()
            if _is_placeholder(dumped.get("reason", "")):
                dumped["reason"] = (
                    f"探索控件 {ctrl.get('text') or ctrl.get('id_tail') or item.mark_id}"
                )
            sanitized.append(dumped)

    # Append any remaining controls not mentioned by LLM (skip synthetic grid points if native controls exist!)
    has_native_ctrls = any(c.get("source") == "native" for c in ctrl_by_id.values())
    for mid, ctrl in ctrl_by_id.items():
        if mid not in seen_mids:
            hit = matches_high_risk_word(ctrl, high_risk_words)
            is_grid_skip = has_native_ctrls and ctrl.get("source") == "grid"
            sanitized.append(
                {
                    "mark_id": mid,
                    "priority": 99 if (hit or is_grid_skip) else 50,
                    "skip": bool(hit or is_grid_skip),
                    "reason": (
                        f"高危词拦截：{hit}"
                        if hit
                        else ("已有原生控件，跳过网格点" if is_grid_skip else "补充候选控件")
                    ),
                }
            )

    sanitized.sort(key=lambda x: (x["skip"], x["priority"], x["mark_id"]))
    clean_name = (
        parsed.page_name.strip()
        if not _is_placeholder(parsed.page_name)
        else (nav_title or activity.rsplit(".", 1)[-1] or "未命名页面")
    )
    clean_summary = "" if _is_placeholder(parsed.page_summary) else parsed.page_summary.strip()
    return {
        "page_name": clean_name,
        "page_summary": clean_summary,
        "subgoal_status": parsed.subgoal_status,
        "control_plan": sanitized,
        "ai_call_id": call_id,
        "fallback": False,
    }


async def run_draft_generation(
    db: AsyncSession,
    *,
    project_id: str,
    app_id: str,
    exploration_id: str | None,
    edges_data: list[dict[str, Any]],
    target_page_info: dict[str, Any] | None,
    custom_title: str = "",
) -> dict[str, Any]:
    """FR-F13-01 & AC-F13-02: Generate MobileDSL draft. Locators & page_hint come STRICTLY from real captured controls."""
    # 1. Ask CODE_HEALING only for human-readable title, step descriptions & assertion suggestions (optional)
    step_summaries = [
        f"{idx + 1}. {e.get('action_label', '')} -> 目标页 {e.get('to_page_name', '')} ({e.get('to_activity', '')})"
        for idx, e in enumerate(edges_data)
    ]
    parsed, call_id, _prov, _err = await invoke_agent_json(
        db,
        project_id=project_id,
        agent_name="CODE_HEALING",
        messages=[
            {
                "role": "system",
                "content": (
                    "你是移动端自动化用例草稿生成器。仅根据操作路径输出用例标题、每步中文描述与断言建议，"
                    "不要生成任何定位器或 structure_simhash。严格输出 JSON："
                    '{"title":"...","step_descs":["..."],"assert_suggestions":[{"action":"ASSERT_PAGE","activity":"...","desc":"..."}]}'
                ),
            },
            {
                "role": "user",
                "content": f"应用：{app_id}\n探索路径：\n" + "\n".join(step_summaries),
            },
        ],
        schema_cls=DraftGenOutput,
        image_count=0,
        exploration_id=exploration_id,
        force_temperature=0.0,
    )

    title = custom_title.strip() or (
        parsed.title if parsed and parsed.title else f"探索路径用例 ({len(edges_data)} 步)"
    )
    llm_descs = parsed.step_descs if parsed else []

    # 2. Construct deterministic DSL steps strictly from real captured edge dsl_step_json (AC-F13-02)
    dsl_steps: list[dict[str, Any]] = [
        {"id": "s_launch", "action": "LAUNCH_APP", "desc": f"启动被测应用 {app_id}"}
    ]
    for idx, edge in enumerate(edges_data, start=1):
        base_step = dict(edge.get("dsl_step_json") or {})
        step_desc = (
            llm_descs[idx - 1]
            if idx - 1 < len(llm_descs) and llm_descs[idx - 1].strip()
            else base_step.get("desc") or edge.get("action_label") or f"执行步骤 {idx}"
        )
        clean_step: dict[str, Any] = {
            "id": f"s{idx}",
            "action": base_step.get("action") or "TAP",
            "desc": step_desc,
        }
        if base_step.get("locators"):
            clean_step["locators"] = base_step["locators"]
        if base_step.get("page_hint"):
            clean_step["page_hint"] = base_step["page_hint"]
        if base_step.get("text") is not None:
            clean_step["text"] = base_step["text"]
        if base_step.get("key") is not None:
            clean_step["key"] = base_step["key"]
        dsl_steps.append(clean_step)

    # 3. Append deterministic platform assertion for final page (zero LLM on replay per AC-F13-01!)
    assert_count = 0
    if target_page_info:
        tgt_act = str(target_page_info.get("activity") or "").strip()
        tgt_title = str(target_page_info.get("nav_title") or "").strip()
        if tgt_act:
            dsl_steps.append(
                {
                    "id": f"a{len(dsl_steps)}",
                    "action": "ASSERT_PAGE",
                    "desc": f"验证进入页面 {target_page_info.get('page_name') or tgt_act}",
                    "activity": tgt_act,
                }
            )
            assert_count += 1
        elif tgt_title:
            dsl_steps.append(
                {
                    "id": f"a{len(dsl_steps)}",
                    "action": "ASSERT_EXISTS",
                    "desc": f"验证页面标题「{tgt_title}」存在",
                    "locators": [{"by": "text", "value": tgt_title}],
                }
            )
            assert_count += 1

    dsl_json = {
        "dsl_version": "1.0",
        "case_id": f"draft_{exploration_id[:8] if exploration_id else 'path'}",
        "title": title,
        "app_id": app_id,
        "steps": dsl_steps,
    }
    return {
        "title": title,
        "dsl_json": dsl_json,
        "assert_count": assert_count,
        "ai_call_id": call_id,
    }
