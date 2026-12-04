"""Fault-tolerant real-device APK installation pipeline:
1. Wake/unlock phone + background OEM security/USB-install popup auto-confirmer thread
2. Up to 3 adaptive retries (auto -t for TEST_ONLY, auto uninstall on signature/downgrade, retry without -g on OEM block)
3. Post-error async-install verification
4. Graceful fallback to directly launching already-installed app when all install retries fail
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from mat_shared.detection.l1 import collect_visible_nodes
from mat_shared.rules.install_errors import map_install_error
from mat_worker.drivers.base import MobileDeviceDriver

logger = logging.getLogger(__name__)

_OEM_INSTALLER_PKG_HINTS = (
    "packageinstaller",
    "permissioncontroller",
    "vivo",
    "bbk",
    "iqoo",
    "coloros",
    "oplus",
    "miui",
    "securitycenter",
    "safecenter",
    "huawei",
    "honor",
    "android",
)

_INSTALL_DIALOG_CONTEXT_KEYWORDS = (
    "安装",
    "USB",
    "usb",
    "风险",
    "安全",
    "权限",
    "来源",
    "应用",
    "Install",
    "Allow",
)

_INSTALL_CONFIRM_BUTTONS = (
    "继续安装",
    "允许安装",
    "仍然安装",
    "安装",
    "本次允许",
    "始终允许",
    "仅在使用中允许",
    "使用时允许",
    "允许",
    "继续",
    "确定",
    "好的",
    "Allow",
    "Install",
)


@dataclass
class InstallOutcome:
    ok: bool
    skipped: bool = False
    fallback_launched: bool = False
    attempts: int = 0
    error_code: str = ""
    message: str = ""
    warnings: list[str] = field(default_factory=list)


def _find_install_confirm_button(tree: Any) -> Any | None:
    """Locate a safe OEM security/USB-install confirmation button on screen."""
    nodes = collect_visible_nodes(tree)
    if not nodes:
        return None

    # Confirm screen is an OEM installer/security dialog (never randomly tap user app buttons!)
    has_sys_pkg = any(
        any(hint in (n.package or "").lower() for hint in _OEM_INSTALLER_PKG_HINTS) for n in nodes
    )
    all_text = " ".join(n.text.strip() for n in nodes if n.text and n.text.strip())
    has_ctx_kw = any(kw in all_text for kw in _INSTALL_DIALOG_CONTEXT_KEYWORDS)
    if not (has_sys_pkg and has_ctx_kw):
        return None

    clickable = [n for n in nodes if n.clickable and n.enabled and n.text.strip()]
    for btn_text in _INSTALL_CONFIRM_BUTTONS:
        for n in clickable:
            if n.text.strip() == btn_text:
                return n
    return None


def _start_popup_watcher(
    driver: MobileDeviceDriver,
    stop_ev: threading.Event,
    on_log: Callable[[str, str, str, dict[str, Any]], None],
    *,
    poll_s: float = 1.0,
) -> threading.Thread:
    """Background watcher polling for OEM USB-install / security popups during blocking adb install."""

    def _watch() -> None:
        tapped_count = 0
        while not stop_ev.is_set() and tapped_count < 6:
            try:
                tree = driver.hierarchy()
                btn = _find_install_confirm_button(tree)
                if btn is not None:
                    cx, cy = btn.bounds.center
                    driver.tap(cx, cy)
                    tapped_count += 1
                    on_log(
                        "INFO",
                        "APK_INSTALL_POPUP_AUTO_CLICK",
                        f"安装期间检测到真机安全/授权弹窗，已自动点击「{btn.text.strip()}」",
                        {
                            "button_text": btn.text.strip(),
                            "package": btn.package,
                            "point": [cx, cy],
                        },
                    )
            except Exception:
                pass
            stop_ev.wait(poll_s)

    th = threading.Thread(target=_watch, name="apk-install-popup-watcher", daemon=True)
    th.start()
    return th


def install_apk_with_resilience(
    driver: MobileDeviceDriver,
    *,
    apk_path: str,
    app_id: str,
    install_strategy: str,
    target_version_code: int | None = None,
    grant_permissions: bool = True,
    max_attempts: int = 3,
    retry_delay_s: float = 3.0,
    enable_popup_watcher: bool = True,
    on_log: Callable[[str, str, str, dict[str, Any]], None] | None = None,
) -> InstallOutcome:
    """Install APK with OEM popup handling, adaptive retry, and fallback-to-installed tolerance."""
    log_fn = on_log or (lambda _lvl, _code, _msg, _detail: None)

    # 1. Skip redundant UPGRADE_INSTALL if exact same versionCode is already installed
    if install_strategy == "UPGRADE_INSTALL" and target_version_code and app_id:
        try:
            installed_vc = driver.installed_version_code(app_id)
        except Exception:
            installed_vc = None
        if installed_vc is not None and int(installed_vc) == int(target_version_code):
            log_fn(
                "INFO",
                "APK_INSTALL_SKIPPED",
                f"设备已安装同版本 {app_id} (versionCode={installed_vc})，跳过重复覆盖安装",
                {"app_id": app_id, "version_code": installed_vc},
            )
            return InstallOutcome(ok=True, skipped=True, attempts=0)

    # 2. Wake & unlock device so OEM security confirmation dialogs are visible and clickable
    try:
        driver.wake()
        driver.unlock_swipe()
    except Exception:
        pass

    opts: dict[str, Any] = {
        "replace": True,
        "grant_permissions": grant_permissions,
        "test_only": False,
    }
    need_uninstall = install_strategy == "CLEAN_INSTALL" and bool(app_id)
    last_code = "INSTALL_FAILED"
    last_zh = "安装失败"
    warnings: list[str] = []

    log_fn(
        "INFO",
        "APK_INSTALL_START",
        f"开始安装被测 APK（策略={install_strategy}，最多重试 {max_attempts} 次；如真机弹出 USB 安全/授权弹窗将尝试自动确认）",
        {"app_id": app_id, "strategy": install_strategy, "max_attempts": max_attempts},
    )

    for attempt in range(1, max_attempts + 1):
        if need_uninstall and app_id:
            try:
                driver.uninstall(app_id)
            except Exception:
                pass
            need_uninstall = False

        stop_watcher = threading.Event()
        watcher_th: threading.Thread | None = None
        if enable_popup_watcher:
            watcher_th = _start_popup_watcher(driver, stop_watcher, log_fn, poll_s=1.0)

        try:
            driver.install(apk_path, options=dict(opts))
            stop_watcher.set()
            if watcher_th is not None:
                watcher_th.join(timeout=1.5)
            log_fn(
                "INFO",
                "APK_INSTALL_OK",
                f"被测 APK 安装成功（{app_id}，第 {attempt}/{max_attempts} 次）",
                {"app_id": app_id, "attempt": attempt, "options": opts},
            )
            return InstallOutcome(ok=True, attempts=attempt, warnings=warnings)
        except Exception as exc:
            stop_watcher.set()
            if watcher_th is not None:
                watcher_th.join(timeout=1.5)

            raw_err = str(exc)
            last_code, last_zh = map_install_error(raw_err)
            warnings.append(f"第 {attempt} 次安装失败：{last_zh}")
            logger.warning("APK install attempt %d/%d failed: %s", attempt, max_attempts, last_zh)

            # Check if OEM installer actually completed asynchronously right after timeout/rejection
            if retry_delay_s > 0:
                time.sleep(min(1.0, retry_delay_s))
            if app_id and target_version_code:
                try:
                    vc_now = driver.installed_version_code(app_id)
                    if vc_now is not None and int(vc_now) == int(target_version_code):
                        log_fn(
                            "WARN",
                            "APK_INSTALL_ASYNC_OK",
                            f"安装命令虽返回异常（{last_code}），但检测到设备已成功安装目标版本 {app_id} (versionCode={vc_now})，继续执行",
                            {"app_id": app_id, "version_code": vc_now, "raw_error": raw_err[:240]},
                        )
                        return InstallOutcome(ok=True, attempts=attempt, warnings=warnings)
                except Exception:
                    pass

            if attempt < max_attempts:
                # Adaptive strategy adjustments before next retry
                if "INSTALL_FAILED_TEST_ONLY" in raw_err:
                    opts["test_only"] = True
                if (
                    "INSTALL_FAILED_UPDATE_INCOMPATIBLE" in raw_err
                    or "INSTALL_FAILED_VERSION_DOWNGRADE" in raw_err
                ) and app_id:
                    need_uninstall = True
                if attempt == max_attempts - 1 and opts.get("grant_permissions"):
                    # Some vivo/MIUI ROMs reject -g during USB install; retry final attempt without -g
                    opts["grant_permissions"] = False

                log_fn(
                    "WARN",
                    "APK_INSTALL_RETRY",
                    f"第 {attempt}/{max_attempts} 次安装失败（{last_zh}），{retry_delay_s:.0f} 秒后自动重试（已启用弹窗自动确认）",
                    {"attempt": attempt, "next_options": opts, "raw_error": raw_err[:240]},
                )
                if retry_delay_s > 0:
                    time.sleep(retry_delay_s)

    # 3. Graceful Fallback: If all retries failed, check whether app_id is ALREADY installed on the device!
    if app_id:
        try:
            already_installed = driver.is_installed(app_id)
        except Exception:
            already_installed = False
        if already_installed:
            vc_existing = None
            try:
                vc_existing = driver.installed_version_code(app_id)
            except Exception:
                pass
            log_fn(
                "WARN",
                "APK_INSTALL_FALLBACK_LAUNCH",
                (
                    f"APK 重试 {max_attempts} 次安装均未成功（{last_zh}），但检测到设备已存在被测应用 "
                    f"{app_id}"
                    + (f" (versionCode={vc_existing})" if vc_existing is not None else "")
                    + "，已自动降级为直接拉起已装应用继续执行，避免任务整体中断"
                ),
                {
                    "app_id": app_id,
                    "existing_version_code": vc_existing,
                    "last_error_code": last_code,
                    "last_error": last_zh,
                },
            )
            return InstallOutcome(
                ok=True,
                fallback_launched=True,
                attempts=max_attempts,
                error_code=last_code,
                message=last_zh,
                warnings=warnings,
            )

    # 4. Truly unrecoverable: all retries failed AND target app is not installed on device at all
    final_msg = f"重试 {max_attempts} 次安装均失败且设备未安装该应用：{last_zh}"
    log_fn(
        "ERROR",
        "APK_INSTALL_FAIL",
        final_msg,
        {"app_id": app_id, "attempts": max_attempts, "error_code": last_code},
    )
    return InstallOutcome(
        ok=False,
        attempts=max_attempts,
        error_code=last_code,
        message=final_msg,
        warnings=warnings,
    )
