"""Safe variable renderer (NO Jinja2) and sensitive value masking (PRD 6.1.3)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

_VAR_PATTERN = re.compile(r"\{\{\s*([A-Za-z0-9_.-]+)\s*\}\}")


@dataclass
class VariableContext:
    """Variable lookup in strict PRD 6.1.3 priority order:
    runtime > env_credential > dataset_row > case_vars > suite_vars.
    """

    suite_vars: dict[str, Any] = field(default_factory=dict)
    case_vars: dict[str, Any] = field(default_factory=dict)
    dataset_row: dict[str, Any] = field(default_factory=dict)
    env_credential: dict[str, Any] = field(default_factory=dict)
    runtime_vars: dict[str, Any] = field(default_factory=dict)
    accounts: dict[str, dict[str, Any]] = field(default_factory=dict)
    account_pools: dict[str, dict[str, Any]] = field(default_factory=dict)
    secrets_to_mask: list[str] = field(default_factory=list)

    def resolve_expr(self, expr: str) -> tuple[bool, str, bool]:
        """Return (found, value, is_secret)."""
        if expr.startswith("account."):
            return self._resolve_account(self.accounts, expr[len("account.") :])
        if expr.startswith("account_pool."):
            return self._resolve_account(self.account_pools, expr[len("account_pool.") :])
        if expr.startswith("env."):
            key = expr[len("env.") :]
            if key in self.env_credential and self.env_credential[key] is not None:
                is_sec = key in ("password", "captcha", "fixed_captcha")
                return True, str(self.env_credential[key]), is_sec
            return False, "", False

        for mapping in (
            self.runtime_vars,
            self.env_credential,
            self.dataset_row,
            self.case_vars,
            self.suite_vars,
        ):
            if expr in mapping and mapping[expr] is not None:
                is_sec = expr in ("password", "captcha", "fixed_captcha")
                return True, str(mapping[expr]), is_sec
        return False, "", False

    def _resolve_account(
        self, source: dict[str, dict[str, Any]], rest: str
    ) -> tuple[bool, str, bool]:
        parts = rest.split(".")
        if len(parts) < 2:
            return False, "", False
        key, field_name = parts[0], parts[1]
        acct = source.get(key)
        if not acct:
            return False, "", False
        if field_name == "extra" and len(parts) >= 3:
            extra = acct.get("extra") or {}
            sub = parts[2]
            if sub in extra:
                return True, str(extra[sub]), True
            return False, "", False
        if field_name in acct and acct[field_name] is not None:
            is_sec = field_name in ("password", "captcha", "secret")
            return True, str(acct[field_name]), is_sec
        return False, "", False


def extract_referenced_vars(obj: Any) -> list[str]:
    found: list[str] = []
    if isinstance(obj, str):
        found.extend(_VAR_PATTERN.findall(obj))
    elif isinstance(obj, list):
        for item in obj:
            found.extend(extract_referenced_vars(item))
    elif isinstance(obj, dict):
        for v in obj.values():
            found.extend(extract_referenced_vars(v))
    return found


def render_text(template: str, ctx: VariableContext) -> tuple[str, list[str]]:
    """Render {{var}} tokens. Returns (rendered_text, missing_vars)."""
    missing: list[str] = []

    def _repl(match: re.Match[str]) -> str:
        expr = match.group(1)
        ok, val, is_sec = ctx.resolve_expr(expr)
        if not ok:
            missing.append(expr)
            return match.group(0)
        if is_sec and val and val not in ctx.secrets_to_mask:
            ctx.secrets_to_mask.append(val)
        return val

    return _VAR_PATTERN.sub(_repl, template), missing


def mask_sensitive(text: str, secrets: list[str]) -> str:
    masked = text
    for sec in secrets:
        if sec and len(sec) >= 2:
            masked = masked.replace(sec, "******")
    return masked
