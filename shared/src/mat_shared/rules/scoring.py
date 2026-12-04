"""Deterministic status, attribution, quality score, and release risk rules (PRD 7.1–7.4)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass
class QualityMetrics:
    total: int
    passed: int
    healed_pass: int
    failed: int
    blocked: int
    skipped: int
    running: int
    p0_bugs: int
    p1_bugs: int
    p2_bugs: int
    pass_rate: float | None
    score: int | None
    risk_level: str  # HIGH | MEDIUM | LOW
    risk_reasons: list[str]


def compute_quality_metrics(
    case_runs: list[dict[str, Any]],
    active_bugs: list[dict[str, Any]],
    *,
    p0_penalty: int = 15,
    p1_penalty: int = 5,
) -> QualityMetrics:
    """PRD 7.4 deterministic quality score & release risk formula."""
    counts = {
        "PASSED": 0,
        "HEALED_PASS": 0,
        "FAILED": 0,
        "BLOCKED": 0,
        "SKIPPED": 0,
        "RUNNING": 0,
        "QUEUED": 0,
    }
    has_flaky = False
    has_p0_case_fail = False
    confirmed_healed = 0

    for cr in case_runs:
        st = str(cr.get("status") or "QUEUED")
        counts[st] = counts.get(st, 0) + 1
        if cr.get("is_flaky"):
            has_flaky = True
        if st == "FAILED" and cr.get("priority") == "P0":
            has_p0_case_fail = True
        if st == "HEALED_PASS" and cr.get("review_status") == "ACCEPTED":
            confirmed_healed += 1

    total = len(case_runs)
    denom = total - counts["SKIPPED"] - counts["BLOCKED"]
    pass_rate = (counts["PASSED"] + confirmed_healed) / denom if denom > 0 else None

    p0 = sum(1 for b in active_bugs if b.get("severity") == "P0")
    p1 = sum(1 for b in active_bugs if b.get("severity") == "P1")
    p2 = sum(1 for b in active_bugs if b.get("severity") == "P2")

    score: int | None = None
    if pass_rate is not None:
        score = max(0, round(100.0 * pass_rate - p0_penalty * p0 - p1_penalty * p1))

    reasons: list[str] = []
    if p0 > 0:
        reasons.append(f"存在 {p0} 个未关闭 P0 缺陷")
    if has_p0_case_fail:
        reasons.append("存在 P0 用例失败")
    if pass_rate is not None and pass_rate < 0.90:
        reasons.append(f"通过率 {round(pass_rate * 100, 1)}% < 90%")

    if reasons:
        risk = "HIGH"
    else:
        unreviewed_healed = counts["HEALED_PASS"] - confirmed_healed
        if pass_rate is not None and pass_rate < 0.98:
            reasons.append(f"通过率 {round(pass_rate * 100, 1)}% 处于 90%–98%")
        if unreviewed_healed > 0:
            reasons.append(f"存在 {unreviewed_healed} 条未复核的 HEALED_PASS")
        if has_flaky:
            reasons.append("存在重跑通过的 flaky 用例")
        if total > 0 and counts["BLOCKED"] / total > 0.10:
            reasons.append("BLOCKED 占比超过 10%")
        risk = "MEDIUM" if reasons else "LOW"
        if not reasons:
            reasons.append("全部质量门槛达标" if pass_rate is not None else "无有效执行结果")

    return QualityMetrics(
        total=total,
        passed=counts["PASSED"],
        healed_pass=counts["HEALED_PASS"],
        failed=counts["FAILED"],
        blocked=counts["BLOCKED"],
        skipped=counts["SKIPPED"],
        running=counts["RUNNING"] + counts["QUEUED"],
        p0_bugs=p0,
        p1_bugs=p1,
        p2_bugs=p2,
        pass_rate=pass_rate,
        score=score,
        risk_level=risk,
        risk_reasons=reasons,
    )


def attribute_failure_by_rule(
    signals: list[str],
    error_code: str = "",
    same_page_as_prev: bool = False,
) -> tuple[str, str]:
    """PRD 7.2 rule-first failure attribution. Returns (category, reason)."""
    sig_set = set(signals)
    if sig_set & {"CRASH", "NATIVE_CRASH", "ANR", "PROCESS_DIED"}:
        return "PRODUCT_BUG", "规则归因：检测到应用崩溃 / ANR / 进程意外退出"
    if error_code in ("DEVICE_OFFLINE", "ADB_DISCONNECT", "U2_ERROR", "INSTALL_FAILED"):
        return "ENV_ISSUE", f"规则归因：设备或安装环境异常（{error_code}）"
    if error_code in ("UNDEFINED_VARIABLE", "DSL_INVALID"):
        return "SCRIPT_OUTDATED", f"规则归因：脚本静态或变量错误（{error_code}）"
    if error_code == "HTTP_HOOK_FAILED":
        return "DATA_ISSUE", "规则归因：HTTP_HOOK 造数/清理接口返回非预期状态"
    if error_code == "PAGE_MISMATCH":
        if same_page_as_prev:
            return "UNKNOWN", "页面未离开上一界面（PAGE_MISMATCH），交诊断分析"
        return "SCRIPT_OUTDATED", "当前页面偏离预期 page_hint"
    return "UNKNOWN", ""
