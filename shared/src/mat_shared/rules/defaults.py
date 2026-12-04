"""Default project guardrails, popup rules, error texts, and thresholds."""

from __future__ import annotations

from typing import Any

DEFAULT_HIGH_RISK_WORDS: list[str] = [
    "注销",
    "删除账号",
    "确认支付",
    "立即支付",
    "免密支付",
    "退出登录",
    "清空",
    "恢复出厂",
]

DEFAULT_POPUP_RULES: list[str] = [
    "同意并继续",
    "同意",
    "以后再说",
    "暂不更新",
    "跳过",
    "我知道了",
    "知道了",
    "关闭",
    "取消",
    "不再提示",
]

DEFAULT_ERROR_TEXT_RULES: list[str] = [
    "系统繁忙",
    "网络异常",
    "网络错误",
    "服务器错误",
    "服务异常",
    "请稍后重试",
    "加载失败",
    "出错了",
    "Something went wrong",
]


def default_project_settings() -> dict[str, Any]:
    return {
        "heal_enabled": True,
        "l2_enabled": True,
        "visual_patrol_enabled": False,
        "local_model_only": False,
        "ai_call_cap": 200,
        "heal_min_confidence": 0.80,
        "assert_min_confidence": 0.70,
        "fingerprint_max_distance": 6,
        "passed_artifact_days": 7,
        "issue_artifact_days": 30,
        "score_p0_penalty": 15,
        "score_p1_penalty": 5,
        "high_risk_words": list(DEFAULT_HIGH_RISK_WORDS),
        "popup_rules": list(DEFAULT_POPUP_RULES),
        "error_text_rules": list(DEFAULT_ERROR_TEXT_RULES),
    }
