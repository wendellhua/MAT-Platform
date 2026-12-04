"""Static line-level MobileDSL v1 validator (FR-F05-01 / AC-F05-01 / AC-F05-02)."""

from __future__ import annotations

import re
from typing import Any

import yaml
from pydantic import BaseModel, Field, ValidationError

from mat_shared.dsl.models import ActionType, LocatorBy, MobileDSLCase
from mat_shared.dsl.vars import extract_referenced_vars


class ValidationIssue(BaseModel):
    line: int | None = None
    field: str = ""
    code: str
    message: str


class DSLValidationResult(BaseModel):
    valid: bool
    dsl: dict[str, Any] | None = None
    errors: list[ValidationIssue] = Field(default_factory=list)
    warnings: list[ValidationIssue] = Field(default_factory=list)


def _find_line(yaml_text: str | None, needle: str) -> int | None:
    if not yaml_text or not needle:
        return None
    for idx, line in enumerate(yaml_text.splitlines(), start=1):
        if needle in line:
            return idx
    return None


def validate_dsl(
    *,
    yaml_text: str | None = None,
    dsl_json: dict[str, Any] | None = None,
    dataset_columns: list[str] | None = None,
    suite_var_names: list[str] | None = None,
    available_assets: set[str] | None = None,
    known_case_refs: dict[str, list[str]] | None = None,
    available_accounts: set[str] | None = None,
    available_account_tags: set[str] | None = None,
) -> DSLValidationResult:
    """Validate MobileDSL syntax, schema, step IDs, variables, CALL_CASE cycles, and assets."""
    errors: list[ValidationIssue] = []
    warnings: list[ValidationIssue] = []

    raw_dict = dsl_json
    if yaml_text is not None:
        try:
            loaded = yaml.safe_load(yaml_text)
        except yaml.YAMLError as exc:
            line = None
            mark = getattr(exc, "problem_mark", None)
            if mark is not None:
                line = int(mark.line) + 1
            errors.append(
                ValidationIssue(
                    line=line,
                    code="YAML_SYNTAX_ERROR",
                    message=f"YAML 语法错误：{getattr(exc, 'problem', str(exc))}",
                )
            )
            return DSLValidationResult(valid=False, errors=errors, warnings=warnings)
        if not isinstance(loaded, dict):
            errors.append(
                ValidationIssue(
                    line=1, code="SCHEMA_ERROR", message="DSL 根节点必须是 YAML 映射对象"
                )
            )
            return DSLValidationResult(valid=False, errors=errors, warnings=warnings)
        raw_dict = loaded

    if raw_dict is None:
        errors.append(ValidationIssue(code="EMPTY_DSL", message="缺少 yaml_text 或 dsl_json"))
        return DSLValidationResult(valid=False, errors=errors)

    try:
        case_model = MobileDSLCase.model_validate(raw_dict)
    except ValidationError as exc:
        for err in exc.errors():
            loc = ".".join(str(x) for x in err.get("loc", []))
            line = _find_line(yaml_text, str(err.get("input", ""))[:32])
            errors.append(
                ValidationIssue(
                    line=line,
                    field=loc,
                    code="SCHEMA_VALIDATION_ERROR",
                    message=f"{loc}: {err.get('msg')}",
                )
            )
        return DSLValidationResult(valid=False, errors=errors, warnings=warnings)

    all_steps = case_model.all_steps()

    # 1. Duplicate step IDs
    seen_ids: set[str] = set()
    for step in all_steps:
        if step.id in seen_ids:
            line = _find_line(yaml_text, f"id: {step.id}")
            errors.append(
                ValidationIssue(
                    line=line,
                    field=f"steps.{step.id}",
                    code="DUPLICATE_STEP_ID",
                    message=f"步骤 ID「{step.id}」重复",
                )
            )
        seen_ids.add(step.id)

        if step.action == ActionType.WAIT:
            warnings.append(
                ValidationIssue(
                    line=_find_line(yaml_text, f"id: {step.id}"),
                    field=f"steps.{step.id}",
                    code="WAIT_WARNING",
                    message=f"步骤 {step.id} 使用硬等待 WAIT，建议优先使用 WAIT_FOR",
                )
            )

    # 2. Variable resolution check
    known_vars: set[str] = set(case_model.variables.keys())
    known_vars.update(dataset_columns or [])
    known_vars.update(suite_var_names or [])
    known_vars.update({"whitelist_account", "fixed_captcha"})
    for step in all_steps:
        if step.save_as:
            known_vars.add(step.save_as)

    for step in all_steps:
        refs = extract_referenced_vars(step.model_dump(by_alias=True))
        for expr in refs:
            if expr.startswith("account."):
                alias = expr.split(".")[1] if len(expr.split(".")) >= 2 else ""
                if available_accounts is not None and alias not in available_accounts:
                    errors.append(
                        ValidationIssue(
                            line=_find_line(yaml_text, f"{{{{{expr}}}}}"),
                            field=f"steps.{step.id}",
                            code="UNDEFINED_ACCOUNT",
                            message=f"未找到账号别名「{alias}」",
                        )
                    )
            elif expr.startswith("account_pool."):
                tag = expr.split(".")[1] if len(expr.split(".")) >= 2 else ""
                if available_account_tags is not None and tag not in available_account_tags:
                    errors.append(
                        ValidationIssue(
                            line=_find_line(yaml_text, f"{{{{{expr}}}}}"),
                            field=f"steps.{step.id}",
                            code="UNDEFINED_ACCOUNT_POOL",
                            message=f"未找到账号标签池「{tag}」",
                        )
                    )
            elif expr not in known_vars:
                errors.append(
                    ValidationIssue(
                        line=_find_line(yaml_text, f"{{{{{expr}}}}}"),
                        field=f"steps.{step.id}",
                        code="UNDEFINED_VARIABLE",
                        message=f"未定义变量 {{{{{expr}}}}}",
                    )
                )

    # 3. CALL_CASE cycle & max depth <= 3 check
    direct_refs = [s.case_ref for s in all_steps if s.action == ActionType.CALL_CASE and s.case_ref]
    ref_graph: dict[str, list[str]] = dict(known_case_refs or {})
    ref_graph[case_model.case_id] = direct_refs

    def _check_dfs(node: str, stack: list[str]) -> None:
        if len(stack) > 4:  # root + 3 nested levels = 4 nodes max
            errors.append(
                ValidationIssue(
                    line=_find_line(yaml_text, stack[-1]),
                    field="call_case",
                    code="CALL_CASE_MAX_DEPTH",
                    message=f"CALL_CASE 嵌套超过 3 层：{' -> '.join(stack)}",
                )
            )
            return
        for nxt in ref_graph.get(node, []):
            if nxt in stack:
                errors.append(
                    ValidationIssue(
                        line=_find_line(yaml_text, f"case_ref: {nxt}"),
                        field="call_case",
                        code="CALL_CASE_CYCLE",
                        message=f"检测到循环 CALL_CASE 引用：{' -> '.join(stack + [nxt])}",
                    )
                )
                return
            _check_dfs(nxt, stack + [nxt])

    _check_dfs(case_model.case_id, [case_model.case_id])

    # 4. Image asset existence check
    if available_assets is not None:
        for step in all_steps:
            for loc in step.locators:
                if loc.by == LocatorBy.IMAGE and isinstance(loc.value, str):
                    if loc.value not in available_assets:
                        errors.append(
                            ValidationIssue(
                                line=_find_line(yaml_text, loc.value),
                                field=f"steps.{step.id}.locators",
                                code="MISSING_ASSET",
                                message=f"图像切片资源不存在：{loc.value}",
                            )
                        )

    # 5. Regex validity on EXTRACT_TEXT / ASSERT_TEXT
    for step in all_steps:
        if step.pattern:
            try:
                re.compile(step.pattern)
            except re.error as exc:
                errors.append(
                    ValidationIssue(
                        line=_find_line(yaml_text, step.pattern),
                        field=f"steps.{step.id}.pattern",
                        code="INVALID_REGEX",
                        message=f"非法正则表达式：{exc}",
                    )
                )

    return DSLValidationResult(
        valid=len(errors) == 0,
        dsl=case_model.model_dump(mode="json", by_alias=True, exclude_none=True),
        errors=errors,
        warnings=warnings,
    )
