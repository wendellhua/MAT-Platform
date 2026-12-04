"""AndroidDriver implemented with uiautomator2 3.x + adbutils (PRD 5.3 / F02)."""

from __future__ import annotations

import io
import logging
import re
import time
import xml.etree.ElementTree as ET
from typing import Any

import adbutils
import uiautomator2 as u2
from PIL import Image

from mat_shared.ui.fingerprint import normalize_activity
from mat_shared.ui.models import Bounds, Capability, DeviceInfo, PageInfo, UINode
from mat_worker.drivers.base import MobileDeviceDriver, SelfCheckResult

logger = logging.getLogger(__name__)
_BOUNDS_RE = re.compile(r"\[(-?\d+),(-?\d+)\]\[(-?\d+),(-?\d+)\]")
_KEY_MAP = {"BACK": "back", "HOME": "home", "ENTER": "enter", "RECENT": "recent"}

# Common mobile SoC code / platform -> readable Chinese chip name mapping
_SOC_NAME_MAP: dict[str, str] = {
    "sm8750": "高通骁龙 8 Elite (SM8750)",
    "sun": "高通骁龙 8 Elite (SM8750)",
    "sm8650": "高通骁龙 8 Gen 3 (SM8650)",
    "pineapple": "高通骁龙 8 Gen 3 (SM8650)",
    "sm8635": "高通骁龙 8s Gen 3 (SM8635)",
    "sm8550": "高通骁龙 8 Gen 2 (SM8550)",
    "kalama": "高通骁龙 8 Gen 2 (SM8550)",
    "sm8475": "高通骁龙 8+ Gen 1 (SM8475)",
    "sm8450": "高通骁龙 8 Gen 1 (SM8450)",
    "taro": "高通骁龙 8 Gen 1 (SM8450)",
    "sm8350": "高通骁龙 888 (SM8350)",
    "lahaina": "高通骁龙 888 (SM8350)",
    "sm8250": "高通骁龙 865/870 (SM8250)",
    "kona": "高通骁龙 865/870 (SM8250)",
    "sm8150": "高通骁龙 855 (SM8150)",
    "sm7550": "高通骁龙 7 Gen 3 (SM7550)",
    "sm7475": "高通骁龙 7+ Gen 2 (SM7475)",
    "sm7325": "高通骁龙 778G (SM7325)",
    "sm6375": "高通骁龙 695 (SM6375)",
    "sm6225": "高通骁龙 680 (SM6225)",
    "sm6125": "高通骁龙 665 (SM6125)",
    "trinket": "高通骁龙 665 (SM6125)",
    "sm6150": "高通骁龙 675 (SM6150)",
    "sdm660": "高通骁龙 660 (SDM660)",
    "mt6991": "联发科天玑 9400 (MT6991)",
    "mt6989": "联发科天玑 9300 (MT6989)",
    "mt6985": "联发科天玑 9200 (MT6985)",
    "mt6983": "联发科天玑 9000 (MT6983)",
    "mt6897": "联发科天玑 8300 (MT6897)",
    "mt6896": "联发科天玑 8200 (MT6896)",
    "mt6895": "联发科天玑 8100 (MT6895)",
    "kirin9000s": "华为麒麟 9000S",
    "kirin9000": "华为麒麟 9000",
    "kirin990": "华为麒麟 990",
    "kirin980": "华为麒麟 980",
}

_MODEL_MARKET_FALLBACK: dict[str, str] = {
    "23127PN0CC": "Xiaomi 14",
    "23116PN5BC": "Xiaomi 14 Pro",
    "24129PN74C": "Xiaomi 15",
    "V1945A": "vivo Y9s",
}


def _round_ram_gb(mem_kb: int) -> int | None:
    if mem_kb <= 0:
        return None
    raw_gb = mem_kb / (1024 * 1024)
    for tier in (2, 3, 4, 6, 8, 12, 16, 18, 24, 32):
        if raw_gb <= tier + 0.4:
            return tier
    return max(1, round(raw_gb))


def _resolve_soc_name(
    *,
    soc_code: str,
    board_platform: str,
    cpu_model_name: str,
    cpu_hardware: str,
    is_emulator: bool,
    abi: str,
) -> str:
    if is_emulator or abi.startswith("x86"):
        if cpu_model_name:
            clean = re.sub(r"\(R\)|\(TM\)|CPU\s*@.*$", "", cpu_model_name).strip()
            clean = re.sub(r"\s+", " ", clean)
            return f"{clean}（模拟器）"
        return f"{abi or 'x86_64'} 虚拟芯片（模拟器）"

    for cand in (soc_code, board_platform, cpu_hardware):
        key = cand.strip().lower()
        if not key:
            continue
        if key in _SOC_NAME_MAP:
            return _SOC_NAME_MAP[key]
        for k, v in _SOC_NAME_MAP.items():
            if k in key:
                return v

    for cand in (soc_code, cpu_hardware, board_platform, cpu_model_name):
        if cand and cand.lower() not in ("qcom", "aosp-user", "unknown"):
            return cand
    return soc_code or board_platform or abi or "未知芯片"


def parse_hierarchy_xml(xml_text: str, screen_w: int, screen_h: int) -> UINode:
    """Parse Android uiautomator XML dump into normalized UINode tree."""
    root_el = ET.fromstring(xml_text)

    def _to_bool(v: str | None) -> bool:
        return (v or "").lower() == "true"

    def _build(el: ET.Element, depth: int, path: str) -> UINode:
        m = _BOUNDS_RE.match(el.attrib.get("bounds", ""))
        if m:
            bounds = Bounds(x1=int(m[1]), y1=int(m[2]), x2=int(m[3]), y2=int(m[4]))
        else:
            bounds = (
                Bounds(x1=0, y1=0, x2=screen_w, y2=screen_h)
                if depth == 0
                else Bounds(x1=0, y1=0, x2=0, y2=0)
            )

        visible = True if depth == 0 else bounds.intersects_screen(screen_w, screen_h)
        cls_name = el.attrib.get("class", el.tag)
        editable = "EditText" in cls_name or _to_bool(el.attrib.get("editable"))
        children = [_build(child, depth + 1, f"{path}.{idx}") for idx, child in enumerate(el)]
        return UINode(
            id=el.attrib.get("resource-id", ""),
            text=el.attrib.get("text", ""),
            desc=el.attrib.get("content-desc", ""),
            cls=cls_name,
            package=el.attrib.get("package", ""),
            bounds=bounds,
            clickable=_to_bool(el.attrib.get("clickable")),
            long_clickable=_to_bool(el.attrib.get("long-clickable")),
            checkable=_to_bool(el.attrib.get("checkable")),
            checked=_to_bool(el.attrib.get("checked")),
            selected=_to_bool(el.attrib.get("selected")),
            focusable=_to_bool(el.attrib.get("focusable")),
            editable=editable,
            scrollable=_to_bool(el.attrib.get("scrollable")),
            enabled=_to_bool(el.attrib.get("enabled") or "true"),
            visible=visible,
            depth=depth,
            index_path=path,
            children=children,
        )

    return _build(root_el, 0, "0")


class AndroidDriver(MobileDeviceDriver):
    def __init__(self, serial: str, adb_client: adbutils.AdbClient | None = None) -> None:
        self.serial = serial
        self._adb = adb_client or adbutils.adb
        self._adb_dev = self._adb.device(serial=serial)
        self._u2: u2.Device | None = None
        self._original_ime: str = ""
        self._screen_w: int = 1080
        self._screen_h: int = 2400

    def _ensure_u2(self) -> u2.Device:
        if self._u2 is None:
            dev = u2.connect(self.serial)
            # PRD 5.3: reduce waitForIdle timeout to 100ms so carousels/Lottie don't stall 10s
            try:
                dev.settings["wait_timeout"] = 8.0
                if hasattr(dev, "jsonrpc"):
                    dev.jsonrpc.setConfigurator({"waitForIdleTimeout": 100})
            except Exception as exc:
                logger.debug("setConfigurator skipped on %s: %s", self.serial, exc)
            self._u2 = dev
        return self._u2

    def _recover_u2(self) -> u2.Device:
        logger.warning("Attempting single-step uiautomator recovery on %s", self.serial)
        try:
            if self._u2 is not None and hasattr(self._u2, "reset_uiautomator"):
                self._u2.reset_uiautomator()
        except Exception:
            pass
        self._u2 = None
        return self._ensure_u2()

    def capabilities(self) -> set[Capability]:
        return {
            Capability.HIERARCHY,
            Capability.CLEAR_DATA,
            Capability.GRANT_PERMISSION,
            Capability.ACTIVITY_NAME,
            Capability.TOAST,
            Capability.LOGCAT,
            Capability.REMOTE_CONTROL,
            Capability.IME_RESTORE,
        }

    def _shell(self, cmd: str) -> str:
        raw = self._adb_dev.shell(cmd)
        return raw.strip() if isinstance(raw, str) else ""

    def device_info(self) -> DeviceInfo:
        # Batch hardware & model getprop queries in a single adb shell roundtrip
        prop_keys = [
            "ro.product.model",
            "ro.product.brand",
            "ro.product.manufacturer",
            "ro.product.device",
            "ro.build.version.release",
            "ro.build.version.sdk",
            "ro.product.cpu.abi",
            "ro.vivo.market.name",
            "ro.product.marketname",
            "ro.product.vendor.marketname",
            "ro.config.marketing_name",
            "ro.oppo.market.name",
            "ro.oplus.market.name",
            "ro.product.odm.marketname",
            "ro.soc.model",
            "ro.vivo.product.platform",
            "ro.mediatek.platform",
            "ro.hardware.chipname",
            "ro.board.platform",
            "ro.hardware.egl",
        ]
        batch_cmd = "; ".join(f'echo "{k}=$(getprop {k})"' for k in prop_keys)
        raw_props = self._shell(batch_cmd)
        props: dict[str, str] = {}
        for line in raw_props.splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                props[k.strip()] = v.strip()

        model = props.get("ro.product.model") or self.serial
        brand = props.get("ro.product.brand") or ""
        manufacturer = props.get("ro.product.manufacturer") or brand
        device_code = props.get("ro.product.device") or ""
        os_ver = props.get("ro.build.version.release") or ""
        api_str = props.get("ro.build.version.sdk") or ""
        api_level = int(api_str) if api_str.isdigit() else None
        abi = props.get("ro.product.cpu.abi") or ""

        market_name = next(
            (
                props.get(k, "")
                for k in (
                    "ro.vivo.market.name",
                    "ro.product.marketname",
                    "ro.product.vendor.marketname",
                    "ro.config.marketing_name",
                    "ro.oppo.market.name",
                    "ro.oplus.market.name",
                    "ro.product.odm.marketname",
                )
                if props.get(k)
            ),
            "",
        )
        if not market_name:
            market_name = _MODEL_MARKET_FALLBACK.get(model, "")
        if not market_name:
            if brand and brand.lower() not in model.lower():
                market_name = f"{brand} {model}"
            else:
                market_name = model

        # CPU info & RAM total
        cpu_raw = self._shell("cat /proc/cpuinfo")
        cpu_cores = sum(
            1 for ln in cpu_raw.splitlines() if re.match(r"^processor\s*:\s*\d+", ln.strip())
        )
        m_cpu_name = re.search(r"model name\s*:\s*(.+)", cpu_raw, re.IGNORECASE)
        m_cpu_hw = re.search(r"^Hardware\s*:\s*(.+)", cpu_raw, re.IGNORECASE | re.MULTILINE)
        cpu_model_name = m_cpu_name.group(1).strip() if m_cpu_name else ""
        cpu_hardware = m_cpu_hw.group(1).strip() if m_cpu_hw else ""

        mem_raw = self._shell("grep -i MemTotal /proc/meminfo")
        m_mem = re.search(r"(\d+)", mem_raw)
        ram_gb = _round_ram_gb(int(m_mem.group(1))) if m_mem else None

        soc_code = (
            props.get("ro.soc.model")
            or props.get("ro.vivo.product.platform")
            or props.get("ro.mediatek.platform")
            or props.get("ro.hardware.chipname")
            or ""
        )
        board_platform = props.get("ro.board.platform") or ""
        gpu = (props.get("ro.hardware.egl") or "").capitalize()

        # Resolution
        wm = self._shell("wm size")
        m_size = re.findall(r"(\d+)x(\d+)", wm)
        if m_size:
            w, h = int(m_size[-1][0]), int(m_size[-1][1])
            self._screen_w, self._screen_h = w, h
            res_str = f"{w}x{h}"
        else:
            res_str = f"{self._screen_w}x{self._screen_h}"

        # Battery
        batt_raw = self._shell("dumpsys battery")
        m_batt = re.search(r"level:\s*(\d+)", batt_raw)
        battery = int(m_batt.group(1)) if m_batt else None

        is_emulator = self.serial.startswith("emulator-") or abi.startswith("x86")
        conn_type = (
            "EMULATOR"
            if self.serial.startswith("emulator-")
            else ("WIRELESS" if ":" in self.serial else "USB")
        )
        soc_name = _resolve_soc_name(
            soc_code=soc_code,
            board_platform=board_platform,
            cpu_model_name=cpu_model_name,
            cpu_hardware=cpu_hardware,
            is_emulator=is_emulator,
            abi=abi,
        )

        ime = self.current_ime()
        if ime and not self._original_ime:
            self._original_ime = ime

        return DeviceInfo(
            serial=self.serial,
            platform="ANDROID",
            driver_type="ANDROID_U2",
            connection_type=conn_type,
            model=model,
            brand=brand,
            manufacturer=manufacturer,
            market_name=market_name,
            device_code=device_code,
            soc_name=soc_name,
            soc_code=soc_code,
            board_platform=board_platform,
            cpu_cores=cpu_cores or None,
            gpu=gpu,
            ram_gb=ram_gb,
            os_version=f"Android {os_ver}" if os_ver else "",
            api_level=api_level,
            resolution=res_str,
            screen_width=self._screen_w,
            screen_height=self._screen_h,
            abi=abi,
            battery=battery,
            current_ime=ime,
            capabilities=sorted(c.value for c in self.capabilities()),
        )

    def install(self, apk_path: str, options: dict[str, Any] | None = None) -> None:
        opts = options or {}
        flags = []
        if opts.get("replace", True):
            flags.append("-r")
        if opts.get("grant_permissions", True):
            flags.append("-g")
        if opts.get("test_only"):
            flags.append("-t")
        self._adb_dev.install(apk_path, flags=flags)

    def uninstall(self, app_id: str) -> None:
        self._adb_dev.uninstall(app_id)

    def is_installed(self, app_id: str) -> bool:
        out = self._shell(f"pm path {app_id}")
        return "package:" in out

    def installed_version_code(self, app_id: str) -> int | None:
        if not app_id:
            return None
        out = self._shell(f"dumpsys package {app_id} | grep versionCode")
        m = re.search(r"versionCode=(\d+)", out)
        return int(m.group(1)) if m else None

    def launch(self, app_id: str, activity: str | None = None) -> None:
        dev = self._ensure_u2()
        dev.app_start(app_id, activity=activity)

    def stop(self, app_id: str) -> None:
        self._shell(f"am force-stop {app_id}")

    def clear_data(self, app_id: str) -> None:
        self._shell(f"pm clear {app_id}")

    def grant_permissions(self, app_id: str, perms: list[str]) -> None:
        for perm in perms:
            self._shell(f"pm grant {app_id} {perm}")

    def app_pid(self, app_id: str) -> int | None:
        out = self._shell(f"pidof {app_id}")
        first = out.split()[0] if out else ""
        return int(first) if first.isdigit() else None

    def current_page(self) -> PageInfo:
        try:
            info = self._ensure_u2().app_current()
            pkg = str(info.get("package") or "")
            act = normalize_activity(str(info.get("activity") or ""), pkg)
            return PageInfo(package=pkg, activity=act)
        except Exception:
            out = self._shell("dumpsys window windows | grep -E mCurrentFocus")
            m = re.search(r"([A-Za-z0-9_.]+)/([A-Za-z0-9_.$]+)", out)
            if m:
                pkg = m.group(1)
                return PageInfo(package=pkg, activity=normalize_activity(m.group(2), pkg))
            return PageInfo()

    def screenshot(self, quality: int = 80) -> bytes:
        img: Image.Image | None = None
        try:
            img = self._ensure_u2().screenshot()
        except Exception:
            img = self._adb_dev.screenshot()
        if img is None:
            raise RuntimeError("截图返回为空")
        self._screen_w, self._screen_h = img.size
        buf = io.BytesIO()
        img.convert("RGB").save(buf, format="JPEG", quality=quality)
        return buf.getvalue()

    def hierarchy(self) -> UINode:
        last_reason: str = ""
        for attempt in range(3):
            try:
                if attempt == 0:
                    dev = self._ensure_u2()
                elif attempt == 1:
                    time.sleep(0.8)
                    dev = self._ensure_u2()
                else:
                    dev = self._recover_u2()
                    time.sleep(1.2)
                for compressed in (False, True):
                    xml_text = dev.dump_hierarchy(compressed=compressed)
                    if xml_text and "<node" in xml_text:
                        return parse_hierarchy_xml(xml_text, self._screen_w, self._screen_h)
                last_reason = f"控件树 XML 不含有效节点（长度 {len(xml_text or '')}），无障碍服务可能正在初始化"
            except Exception as exc:
                last_reason = str(exc) or type(exc).__name__
        raise RuntimeError(f"获取控件树失败（已重试并自恢复）：{last_reason or '返回为空'}")

    def tap(self, x: int, y: int) -> None:
        try:
            self._ensure_u2().click(x, y)
        except Exception:
            self._shell(f"input tap {x} {y}")

    def double_tap(self, x: int, y: int) -> None:
        self._ensure_u2().double_click(x, y)

    def long_press(self, x: int, y: int, ms: int = 800) -> None:
        self._ensure_u2().long_click(x, y, duration=ms / 1000.0)

    def swipe(self, x1: int, y1: int, x2: int, y2: int, ms: int = 300) -> None:
        try:
            self._ensure_u2().swipe(x1, y1, x2, y2, duration=max(0.05, ms / 1000.0))
        except Exception:
            self._shell(f"input swipe {x1} {y1} {x2} {y2} {ms}")

    def input_text(self, text: str, clear: bool = True) -> None:
        from mat_worker.drivers.secure_keyboard import (
            build_adb_input_text_commands,
            find_secure_keyboard_hide_point,
            is_printable_ascii,
            is_secure_keyboard_visible,
        )

        # Detect OEM security keyboard (e.g. vivo com.vivo.secime.service) which blocks FastInputIME
        sec_kbd_tree = None
        has_sec_kbd = False
        try:
            sec_kbd_tree = self.hierarchy()
            has_sec_kbd = is_secure_keyboard_visible(sec_kbd_tree)
        except Exception:
            has_sec_kbd = False

        if has_sec_kbd and is_printable_ascii(text):
            if clear:
                try:
                    self._shell("input keyevent 123")
                    self._shell("input keyevent " + " ".join(["67"] * 24))
                except Exception:
                    pass
            for cmd in build_adb_input_text_commands(text):
                self._shell(cmd)
            time.sleep(0.25)
            # Dismiss FLAG_SECURE keyboard so subsequent screenshots & buttons aren't blocked/black
            hide_pt = find_secure_keyboard_hide_point(sec_kbd_tree)
            if hide_pt is not None:
                self._shell(f"input tap {hide_pt[0]} {hide_pt[1]}")
            else:
                self._shell("input keyevent 4")
            return

        dev = self._ensure_u2()
        self.set_fast_ime()
        if clear:
            try:
                dev.clear_text()
            except Exception:
                # Some Android views (e.g. read-only Picker EditText) reject ADB_KEYBOARD_CLEAR_TEXT
                pass
        try:
            dev.send_keys(text)
        except Exception:
            if is_printable_ascii(text):
                for cmd in build_adb_input_text_commands(text):
                    self._shell(cmd)
            else:
                raise

    def submit_ime_action(self) -> None:
        try:
            self._ensure_u2().send_action("search")
        except Exception:
            self.press_key("ENTER")

    def press_key(self, key: str) -> None:
        mapped = _KEY_MAP.get(key.upper(), key.lower())
        try:
            self._ensure_u2().press(mapped)
        except Exception:
            code_map = {"back": 4, "home": 3, "enter": 66, "recent": 187}
            if mapped in code_map:
                self._shell(f"input keyevent {code_map[mapped]}")

    def get_toast(self, wait_s: float = 0.5) -> str | None:
        try:
            msg = self._ensure_u2().toast.get_message(wait_timeout=wait_s, default=None)
            return str(msg) if msg else None
        except Exception:
            return None

    def reset_toast(self) -> None:
        try:
            self._ensure_u2().toast.reset()
        except Exception:
            pass

    def wake(self) -> None:
        self._ensure_u2().screen_on()

    def unlock_swipe(self) -> None:
        self.wake()
        time.sleep(0.2)
        cx = self._screen_w // 2
        self.swipe(cx, int(self._screen_h * 0.8), cx, int(self._screen_h * 0.25), 260)

    def current_ime(self) -> str:
        return self._shell("settings get secure default_input_method")

    def set_fast_ime(self) -> None:
        cur = self.current_ime()
        if cur and not self._original_ime:
            self._original_ime = cur
        try:
            self._ensure_u2().set_input_ime(True)
        except Exception as exc:
            logger.debug("set_fast_ime fallback on %s: %s", self.serial, exc)

    def restore_ime(self) -> None:
        try:
            if self._u2 is not None:
                self._u2.set_input_ime(False)
        except Exception:
            pass
        if self._original_ime:
            self._shell(f"ime set {self._original_ime}")

    def self_check(self) -> SelfCheckResult:
        """FR-F02-02: u2 connect, screenshot, hierarchy, key injection check, battery & resolution."""
        try:
            info = self.device_info()
            jpg = self.screenshot(quality=60)
            if len(jpg) < 100:
                return SelfCheckResult(False, "ERROR", "截图数据异常（文件过小）", info)
            root = self.hierarchy()
            if not root.children and not root.cls:
                return SelfCheckResult(False, "ERROR", "控件树返回为空", info)
            # Verify input injection permission (detects Xiaomi/vivo Security Settings restriction)
            inj_out = self._shell("input keyevent 0")
            if "INJECT_EVENTS" in inj_out or "SecurityException" in inj_out:
                return SelfCheckResult(
                    False,
                    "ERROR",
                    "点击注入被拦截：请开启「USB 调试（安全设置）」并重新自检",
                    info,
                )
            return SelfCheckResult(True, "IDLE", "", info)
        except Exception as exc:
            msg = str(exc)
            if "INJECT_EVENTS" in msg or "SecurityException" in msg:
                msg = "点击注入被拦截：请开启「USB 调试（安全设置）」并重新自检"
            return SelfCheckResult(False, "ERROR", f"设备自检失败：{msg}", None)
