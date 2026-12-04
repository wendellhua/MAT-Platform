"""Android adb install error code to Chinese diagnostic mapping (FR-F04-06)."""

from __future__ import annotations

INSTALL_ERROR_MAP: dict[str, str] = {
    "INSTALL_FAILED_UPDATE_INCOMPATIBLE": "签名不一致，需先卸载旧包或改用「卸载后安装」策略",
    "INSTALL_FAILED_VERSION_DOWNGRADE": "版本降级：安装包版本低于设备当前已装版本",
    "INSTALL_FAILED_INSUFFICIENT_STORAGE": "设备存储空间不足，请清理后重试",
    "INSTALL_FAILED_USER_RESTRICTED": "手机拒绝 USB 安装，请检查开发者选项「USB 安装」开关",
    "INSTALL_FAILED_NO_MATCHING_ABIS": "CPU 架构不匹配，常见于 x86 模拟器安装仅含 arm64 的包",
    "INSTALL_FAILED_TEST_ONLY": "测试包（testOnly）需允许 test-only 安装",
    "INSTALL_PARSE_FAILED_NO_CERTIFICATES": "APK 未签名或签名损坏",
    "INSTALL_FAILED_VERIFICATION_FAILURE": "系统安全校验未通过或用户取消安装",
    "INSTALL_CANCELED_BY_USER": "用户或系统安全弹窗取消了本次安装",
    "Failure [-200]": "真机安全/USB 安装授权弹窗未通过或被 OEM 系统拦截（常见于 vivo/OPPO，请在手机确认弹窗点击允许/继续安装，或开启开发者选项 USB 安装）",
    "[-200]": "真机安全/USB 安装授权弹窗未通过或被 OEM 系统拦截（常见于 vivo/OPPO）",
    "Failure [-124]": "系统安全校验拒绝或安装确认超时（常见于国产 OEM 机型）",
}


def map_install_error(raw_error: str) -> tuple[str, str]:
    """Return (error_code, chinese_message) for adb install failures."""
    for code, cn in INSTALL_ERROR_MAP.items():
        if code in raw_error:
            return code, f"{code}：{cn}"
    return "INSTALL_FAILED", raw_error.strip() or "安装失败"
