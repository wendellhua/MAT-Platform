"""Unified OpenAI-compatible LLMGateway with FakeLLM, primary->backup failover, schema validation & cost logging (F10 / F11)."""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import httpx
from pydantic import BaseModel, ValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from mat_server.core.config import get_settings
from mat_server.core.errors import AppError
from mat_server.core.security import decrypt_secret
from mat_server.models.orm import AgentConfig, ModelCallLog, ModelProvider, Project, Task
from mat_shared.ids import new_id, utc_now

_JSON_FENCE_RE = re.compile(r"```(?:json)?\s*(\{[\s\S]*?\})\s*```", re.IGNORECASE)


@dataclass
class LLMCallResult: #模型调用结果
    ok: bool
    content: str
    model: str
    input_tokens: int
    output_tokens: int
    latency_ms: int
    error: str = ""


class FakeLLM: #假模型，用于单元测试
    """Deterministic scripted LLM responder for offline unit/integration tests (FR-F10-06)."""

    def __init__(
        self,
        handler: Callable[[str, str, list[dict[str, Any]]], LLMCallResult] | None = None,
    ) -> None:
        self._handler = handler
        self._queue: list[LLMCallResult] = []
        self.calls: list[dict[str, Any]] = []

    def enqueue(
        self,
        content: str | dict[str, Any],
        *,
        ok: bool = True,
        error: str = "",
        input_tokens: int = 120,
        output_tokens: int = 45,
        latency_ms: int = 15,
    ) -> FakeLLM:
        txt = json.dumps(content, ensure_ascii=False) if isinstance(content, dict) else content
        self._queue.append(
            LLMCallResult(
                ok=ok,
                content=txt,
                model="fake-llm",
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                latency_ms=latency_ms,
                error=error,
            )
        )
        return self

    async def chat(
        self,
        *,
        base_url: str,
        api_key: str,
        model: str,
        messages: list[dict[str, Any]],
        temperature: float = 0.0,
        max_tokens: int = 512,
    ) -> LLMCallResult:
        self.calls.append(
            {
                "base_url": base_url,
                "model": model,
                "messages": messages,
                "temperature": temperature,
                "max_tokens": max_tokens,
            }
        )
        if self._handler is not None:
            return self._handler(base_url, model, messages)
        if self._queue:
            res = self._queue.pop(0)
            return LLMCallResult(
                ok=res.ok,
                content=res.content,
                model=model or res.model,
                input_tokens=res.input_tokens,
                output_tokens=res.output_tokens,
                latency_ms=res.latency_ms,
                error=res.error,
            )
        return LLMCallResult(
            ok=False,
            content="",
            model=model,
            input_tokens=0,
            output_tokens=0,
            latency_ms=1,
            error="FakeLLM queue exhausted",
        )


_global_fake_llm: FakeLLM | None = None


def set_global_fake_llm(fake: FakeLLM | None) -> None:
    global _global_fake_llm
    _global_fake_llm = fake


def get_global_fake_llm() -> FakeLLM | None:
    return _global_fake_llm


def extract_json_object(text: str) -> dict[str, Any]:
    """Parse strict JSON object from model reply, stripping markdown fences or reasoning prefix."""
    cleaned = re.sub(r"<think>[\s\S]*?</think>", "", text, flags=re.IGNORECASE).strip()
    m = _JSON_FENCE_RE.search(cleaned)
    if m:
        cleaned = m.group(1).strip()
    else:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start != -1 and end != -1 and end > start:
            cleaned = cleaned[start : end + 1]
    parsed = json.loads(cleaned)
    if not isinstance(parsed, dict):
        raise ValueError("模型输出根节点必须为 JSON 对象")
    return parsed


class LLMGateway:
    """Unified async gateway supporting cloud (deepseek4.1flash/hy4-flash), local OpenAI APIs, and FakeLLM."""

    def __init__(self, timeout_s: float = 60.0) -> None:
        self.timeout_s = timeout_s

    async def chat(
        self,
        *,
        base_url: str,
        api_key: str,
        model: str,
        messages: list[dict[str, Any]],
        temperature: float = 0.0,
        max_tokens: int = 512,
    ) -> LLMCallResult:
        if _global_fake_llm is not None:
            return await _global_fake_llm.chat(
                base_url=base_url,
                api_key=api_key,
                model=model,
                messages=messages,
                temperature=temperature,
                max_tokens=max_tokens,
            )

        url = base_url.rstrip("/")
        if not url.endswith("/chat/completions"):
            url = f"{url}/chat/completions"

        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"

        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "stream": False,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }

        t0 = time.perf_counter()
        try:
            async with httpx.AsyncClient(timeout=self.timeout_s) as client:
                resp = await client.post(url, headers=headers, json=payload)
            latency_ms = int((time.perf_counter() - t0) * 1000)
            if resp.status_code >= 400:
                return LLMCallResult(
                    ok=False,
                    content="",
                    model=model,
                    input_tokens=0,
                    output_tokens=0,
                    latency_ms=latency_ms,
                    error=f"HTTP {resp.status_code}: {resp.text[:300]}",
                )
            data = resp.json()
            choice = (data.get("choices") or [{}])[0]
            message = choice.get("message") or {}
            content = message.get("content") or message.get("reasoning_content") or ""
            usage = data.get("usage") or {}
            return LLMCallResult(
                ok=True,
                content=str(content),
                model=str(data.get("model") or model),
                input_tokens=int(usage.get("prompt_tokens") or 0),
                output_tokens=int(usage.get("completion_tokens") or 0),
                latency_ms=latency_ms,
            )
        except Exception as exc:
            latency_ms = int((time.perf_counter() - t0) * 1000)
            return LLMCallResult(
                ok=False,
                content="",
                model=model,
                input_tokens=0,
                output_tokens=0,
                latency_ms=latency_ms,
                error=str(exc),
            )

    async def ping(self, *, base_url: str, api_key: str, model: str) -> LLMCallResult:
        return await self.chat(
            base_url=base_url,
            api_key=api_key,
            model=model,
            messages=[{"role": "user", "content": "请直接回复OK"}],
            temperature=0.0,
            max_tokens=256,
        )


def _compute_cost(provider: ModelProvider, in_tok: int, out_tok: int) -> float:
    return round(
        (in_tok / 1000.0) * (provider.input_price_per_1k or 0.0)
        + (out_tok / 1000.0) * (provider.output_price_per_1k or 0.0),
        6,
    )


async def resolve_agent_models(
    db: AsyncSession,
    agent_name: str,
    *,
    project_id: str | None = None,
    local_only: bool = False,
) -> tuple[ModelProvider | None, ModelProvider | None, float, int]:
    """Resolve (primary_model, backup_model, temperature, max_tokens) strictly scoped to project_id."""
    cfg_stmt = select(AgentConfig).where(AgentConfig.agent_name == agent_name)
    if project_id:
        cfg_stmt = cfg_stmt.where(AgentConfig.project_id == project_id)
    cfg = (await db.execute(cfg_stmt.limit(1))).scalar_one_or_none()
    if cfg is None and project_id:
        # Backwards-compat fallback ONLY for legacy project_id=None rows (never another project!)
        cfg = (
            await db.execute(
                select(AgentConfig).where(
                    AgentConfig.agent_name == agent_name, AgentConfig.project_id.is_(None)
                )
            )
        ).scalar_one_or_none()

    primary: ModelProvider | None = None
    backup: ModelProvider | None = None
    temp = 0.0
    max_tok = 4096

    if cfg is not None:
        temp = cfg.temperature
        max_tok = cfg.max_tokens
        if cfg.primary_model_id:
            p = await db.get(ModelProvider, cfg.primary_model_id)
            if (
                p
                and p.deleted_at is None
                and p.is_enabled
                and (not project_id or p.project_id in (project_id, None))
            ):
                primary = p
        if cfg.backup_model_id:
            b = await db.get(ModelProvider, cfg.backup_model_id)
            if (
                b
                and b.deleted_at is None
                and b.is_enabled
                and (not project_id or b.project_id in (project_id, None))
            ):
                backup = b

    if primary is None:
        mp_stmt = select(ModelProvider).where(
            ModelProvider.deleted_at.is_(None), ModelProvider.is_enabled.is_(True)
        )
        if project_id:
            mp_stmt = mp_stmt.where(ModelProvider.project_id == project_id)
        primary = (
            await db.execute(mp_stmt.order_by(ModelProvider.created_at.asc()).limit(1))
        ).scalar_one_or_none()

    if local_only:
        if primary and not primary.is_local:
            if backup and backup.is_local:
                primary, backup = backup, None
            else:
                raise AppError(
                    "AI_LOCAL_ONLY", "当前项目已开启「只允许使用本地模型」", status_code=403
                )
        if backup and not backup.is_local:
            backup = None

    return primary, backup, temp, max_tok


async def invoke_agent_json[TModel: BaseModel](
    db: AsyncSession,
    *,
    project_id: str,
    agent_name: str,
    messages: list[dict[str, Any]],
    schema_cls: type[TModel],
    image_count: int = 0,
    task_id: str | None = None,
    case_run_id: str | None = None,
    step_run_id: str | None = None,
    exploration_id: str | None = None,
    force_temperature: float | None = 0.0,
    require_coord_verified: bool = False,
) -> tuple[TModel | None, str, ModelProvider | None, str]:
    """Invoke routed agent with primary->backup failover, JSON schema validation (1 retry), and cost logging.

    Returns (parsed_model_or_None, ai_call_id, used_provider, error_reason).
    """
    proj = await db.get(Project, project_id)
    proj_settings = (proj.settings_json if proj else None) or {}
    local_only = bool(proj_settings.get("local_model_only", False))
    ai_cap = int(proj_settings.get("ai_call_cap", 200))

    # Enforce per-task AI call budget cap (FR-F11-06)
    if task_id:
        existing_calls = int(
            (
                await db.execute(
                    select(func.count(ModelCallLog.id)).where(ModelCallLog.task_id == task_id)
                )
            ).scalar_one()
        )
        if existing_calls >= ai_cap:
            from mat_server.services.log_service import add_exec_log

            add_exec_log(
                db,
                module="AGENT",
                event_code="AGENT_CAP_REACHED",
                message=f"[{agent_name}] 已达单任务 AI 调用上限（{ai_cap} 次），熔断拦截",
                level="WARN",
                detail={"agent": agent_name, "ai_cap": ai_cap, "existing_calls": existing_calls},
                project_id=project_id,
                task_id=task_id,
                case_run_id=case_run_id,
                step_run_id=step_run_id,
                exploration_id=exploration_id,
            )
            await db.commit()
            return None, "", None, f"已达到单任务 AI 调用上限（{ai_cap} 次），不再发起模型调用"

    primary, backup, cfg_temp, max_tok = await resolve_agent_models(
        db, agent_name, project_id=project_id, local_only=local_only
    )
    if primary is None:
        return None, "", None, "未配置可用模型供应商"

    if require_coord_verified and not primary.is_coord_verified:
        if backup and backup.is_coord_verified:
            primary, backup = backup, None
        else:
            return None, "", primary, "MODEL_COORD_UNVERIFIED: 主模型尚未通过坐标可视化校准"

    temperature = cfg_temp if force_temperature is None else force_temperature
    secret_key = get_settings().aa_secret_key
    gateway = LLMGateway(timeout_s=60.0)

    candidates: list[tuple[ModelProvider, bool]] = [(primary, False)]
    if backup is not None and backup.id != primary.id:
        if not require_coord_verified or backup.is_coord_verified:
            candidates.append((backup, True))

    last_call_id = ""
    last_err = ""
    used_provider: ModelProvider | None = None

    for provider, is_failover in candidates:
        api_key = decrypt_secret(provider.api_key_encrypted, secret_key)
        used_provider = provider
        cur_messages = list(messages)

        # Up to 2 attempts per provider ONLY for JSON schema repair retry (PRD 6.6.2)
        for attempt in range(2):
            res = await gateway.chat(
                base_url=provider.base_url,
                api_key=api_key,
                model=provider.model_name,
                messages=cur_messages,
                temperature=temperature,
                max_tokens=max_tok,
            )
            cost = _compute_cost(provider, res.input_tokens, res.output_tokens)
            call_id = new_id()
            last_call_id = call_id
            now = utc_now()

            if not res.ok:
                db.add(
                    ModelCallLog(
                        id=call_id,
                        project_id=project_id,
                        task_id=task_id,
                        case_run_id=case_run_id,
                        step_run_id=step_run_id,
                        exploration_id=exploration_id,
                        agent_name=agent_name,
                        model_provider_id=provider.id,
                        model_name=provider.model_name,
                        is_failover=is_failover,
                        image_count=image_count,
                        input_tokens=res.input_tokens,
                        output_tokens=res.output_tokens,
                        latency_ms=res.latency_ms,
                        cost_amount=cost,
                        status="FAILED",
                        error_message=res.error[:500],
                        created_at=now,
                    )
                )
                from mat_server.services.log_service import add_exec_log

                add_exec_log(
                    db,
                    module="AGENT",
                    event_code="AGENT_FAILOVER"
                    if (not is_failover and backup is not None)
                    else "AGENT_CALL_FAIL",
                    message=f"[{agent_name}] 模型 {provider.model_name} 调用失败（{res.error[:120]}）"
                    + ("，自动切换备用模型" if (not is_failover and backup is not None) else ""),
                    level="WARN" if (not is_failover and backup is not None) else "ERROR",
                    detail={
                        "agent": agent_name,
                        "model": provider.model_name,
                        "is_failover": is_failover,
                        "latency_ms": res.latency_ms,
                        "error": res.error[:300],
                    },
                    project_id=project_id,
                    task_id=task_id,
                    case_run_id=case_run_id,
                    step_run_id=step_run_id,
                    exploration_id=exploration_id,
                )
                await _bump_task_ai_cost(db, task_id, res.input_tokens + res.output_tokens, cost)
                await db.commit()
                last_err = res.error
                # Network/HTTP/timeout error -> break inner retry loop and failover to backup!
                break

            try:
                parsed_dict = extract_json_object(res.content)
                validated = schema_cls.model_validate(parsed_dict)
                from mat_server.services.log_service import add_exec_log

                db.add(
                    ModelCallLog(
                        id=call_id,
                        project_id=project_id,
                        task_id=task_id,
                        case_run_id=case_run_id,
                        step_run_id=step_run_id,
                        exploration_id=exploration_id,
                        agent_name=agent_name,
                        model_provider_id=provider.id,
                        model_name=provider.model_name,
                        is_failover=is_failover,
                        image_count=image_count,
                        input_tokens=res.input_tokens,
                        output_tokens=res.output_tokens,
                        latency_ms=res.latency_ms,
                        cost_amount=cost,
                        status="SUCCESS",
                        error_message="",
                        created_at=now,
                    )
                )
                add_exec_log(
                    db,
                    module="AGENT",
                    event_code="AGENT_CALL_OK",
                    message=f"[{agent_name}] 模型 {provider.model_name} 推理完成（{res.latency_ms}ms，Token {res.input_tokens}+{res.output_tokens}）"
                    + (" [主备切换]" if is_failover else ""),
                    level="INFO",
                    detail={
                        "agent": agent_name,
                        "model": provider.model_name,
                        "is_failover": is_failover,
                        "image_count": image_count,
                        "input_tokens": res.input_tokens,
                        "output_tokens": res.output_tokens,
                        "latency_ms": res.latency_ms,
                        "cost": cost,
                        "ai_call_id": call_id,
                    },
                    project_id=project_id,
                    task_id=task_id,
                    case_run_id=case_run_id,
                    step_run_id=step_run_id,
                    exploration_id=exploration_id,
                )
                await _bump_task_ai_cost(db, task_id, res.input_tokens + res.output_tokens, cost)
                await db.commit()
                return validated, call_id, provider, ""
            except (json.JSONDecodeError, ValueError, ValidationError) as parse_exc:
                db.add(
                    ModelCallLog(
                        id=call_id,
                        project_id=project_id,
                        task_id=task_id,
                        case_run_id=case_run_id,
                        step_run_id=step_run_id,
                        exploration_id=exploration_id,
                        agent_name=agent_name,
                        model_provider_id=provider.id,
                        model_name=provider.model_name,
                        is_failover=is_failover,
                        image_count=image_count,
                        input_tokens=res.input_tokens,
                        output_tokens=res.output_tokens,
                        latency_ms=res.latency_ms,
                        cost_amount=cost,
                        status="SCHEMA_ERROR",
                        error_message=str(parse_exc)[:500],
                        created_at=now,
                    )
                )
                await _bump_task_ai_cost(db, task_id, res.input_tokens + res.output_tokens, cost)
                await db.commit()
                last_err = f"AI 输出 Schema 校验失败：{parse_exc}"
                if attempt == 0:
                    cur_messages = cur_messages + [
                        {"role": "assistant", "content": res.content[:400]},
                        {
                            "role": "user",
                            "content": "上次回复不是合法 JSON，请严格只输出符合 Schema 的单个 JSON 对象。",
                        },
                    ]
                else:
                    return None, call_id, provider, last_err

    return None, last_call_id, used_provider, last_err or "所有模型均调用失败"


async def _bump_task_ai_cost(
    db: AsyncSession,
    task_id: str | None,
    tokens: int,
    cost: float,
) -> None:
    if not task_id:
        return
    t = await db.get(Task, task_id)
    if t is not None:
        t.ai_calls = (t.ai_calls or 0) + 1
        t.token_total = (t.token_total or 0) + tokens
        t.cost_total = round((t.cost_total or 0.0) + cost, 6)
