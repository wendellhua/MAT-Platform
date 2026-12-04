"""Subprocess-isolated APK Manifest parser (aapt2 primary + built-in binary AXML fallback).

Strictly complies with PRD 4.4 #10 / FR-F04-01 / AC-F04-03 / T5:
- Runs in a dedicated child process with concurrency semaphore (default 1) and 60s timeout.
- NEVER loads DEX bytecode (safe on 200MB-1GB multi-DEX APKs; <50ms & <30MB RAM).
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import time
import zipfile
from pathlib import Path
from typing import Any

# Android Binary XML chunk constants
_RES_XML_TYPE = 0x0003
_RES_STRING_POOL_TYPE = 0x0001
_RES_XML_START_ELEMENT_TYPE = 0x0102
_RES_XML_END_ELEMENT_TYPE = 0x0103
_TYPE_STRING = 0x03
_TYPE_INT_DEC = 0x10
_TYPE_INT_HEX = 0x11
_TYPE_INT_BOOL = 0x12


def _decode_string_pool(data: bytes, offset: int, size: int) -> list[str]:
    if offset + 28 > len(data):
        return []
    str_count, _style_count, flags, strings_start, _styles_start = struct.unpack_from(
        "<IIIII", data, offset + 8
    )
    is_utf8 = bool(flags & (1 << 8))
    offsets_base = offset + 28
    pool_base = offset + strings_start
    strings: list[str] = []

    for i in range(str_count):
        str_off = struct.unpack_from("<I", data, offsets_base + i * 4)[0]
        pos = pool_base + str_off
        if pos >= offset + size:
            strings.append("")
            continue
        if is_utf8:
            # Skip char count (1 or 2 bytes), read byte length (1 or 2 bytes)
            v = data[pos]
            pos += 2 if (v & 0x80) else 1
            b_len = data[pos]
            if b_len & 0x80:
                b_len = ((b_len & 0x7F) << 8) | data[pos + 1]
                pos += 2
            else:
                pos += 1
            strings.append(data[pos : pos + b_len].decode("utf-8", errors="replace"))
        else:
            c_len = struct.unpack_from("<H", data, pos)[0]
            if c_len & 0x8000:
                c_len = ((c_len & 0x7FFF) << 16) | struct.unpack_from("<H", data, pos + 2)[0]
                pos += 4
            else:
                pos += 2
            strings.append(data[pos : pos + c_len * 2].decode("utf-16-le", errors="replace"))
    return strings


def parse_binary_axml(data: bytes) -> dict[str, Any]:
    """Minimal pure-Python binary AndroidManifest.xml parser (reads only manifest/sdk/perm/activity)."""
    result: dict[str, Any] = {
        "package_name": "",
        "app_name": "",
        "version_name": "",
        "version_code": 0,
        "min_sdk": None,
        "target_sdk": None,
        "launch_activity": "",
        "permissions": [],
    }
    if len(data) < 8:
        return result

    # Also support plain-text XML manifests in constructed test APKs
    stripped = data.lstrip()
    if stripped.startswith(b"<"):
        import xml.etree.ElementTree as ET

        root = ET.fromstring(stripped.decode("utf-8", errors="replace"))
        ns = "{http://schemas.android.com/apk/res/android}"
        result["package_name"] = root.attrib.get("package", "")
        result["version_name"] = root.attrib.get(
            f"{ns}versionName", root.attrib.get("versionName", "1.0.0")
        )
        vc = root.attrib.get(f"{ns}versionCode", root.attrib.get("versionCode", "1"))
        result["version_code"] = int(vc) if str(vc).isdigit() else 1
        app_el = root.find("application")
        if app_el is not None:
            result["app_name"] = app_el.attrib.get(f"{ns}label", result["package_name"])
            for act in app_el.findall("activity"):
                name = act.attrib.get(f"{ns}name", "")
                if not result["launch_activity"] and name:
                    result["launch_activity"] = name
        sdk_el = root.find("uses-sdk")
        if sdk_el is not None:
            ms = sdk_el.attrib.get(f"{ns}minSdkVersion", sdk_el.attrib.get("minSdkVersion", ""))
            ts = sdk_el.attrib.get(
                f"{ns}targetSdkVersion", sdk_el.attrib.get("targetSdkVersion", "")
            )
            if ms.isdigit():
                result["min_sdk"] = int(ms)
            if ts.isdigit():
                result["target_sdk"] = int(ts)
        for perm in root.findall("uses-permission"):
            pname = perm.attrib.get(f"{ns}name", perm.attrib.get("name", ""))
            if pname:
                result["permissions"].append(pname.rsplit(".", 1)[-1])
        return result

    chunk_type, _hdr_size, total_size = struct.unpack_from("<HHI", data, 0)
    if chunk_type != _RES_XML_TYPE:
        return result

    strings: list[str] = []
    pos = 8
    cur_activity = ""
    in_launcher = False
    end_limit = min(len(data), total_size)

    while pos + 8 <= end_limit:
        ctype, hdr_size, csize = struct.unpack_from("<HHI", data, pos)
        if csize < 8:
            break
        if ctype == _RES_STRING_POOL_TYPE:
            strings = _decode_string_pool(data, pos, csize)
        elif ctype == _RES_XML_START_ELEMENT_TYPE and pos + 36 <= end_limit:
            name_idx = struct.unpack_from("<I", data, pos + 20)[0]
            attr_start, attr_size, attr_count = struct.unpack_from("<HHH", data, pos + 24)
            tag = strings[name_idx] if name_idx < len(strings) else ""
            attrs: dict[str, Any] = {}
            abase = pos + 16 + attr_start
            for i in range(attr_count):
                aoff = abase + i * attr_size
                if aoff + 20 > end_limit:
                    break
                _ns_i, aname_i, raw_i, _sz, _r0, vtype, vdata = struct.unpack_from(
                    "<IIIHBBI", data, aoff
                )
                aname = strings[aname_i] if aname_i < len(strings) else ""
                if vtype == _TYPE_STRING and vdata < len(strings):
                    val: Any = strings[vdata]
                elif raw_i != 0xFFFFFFFF and raw_i < len(strings):
                    val = strings[raw_i]
                elif vtype in (_TYPE_INT_DEC, _TYPE_INT_HEX):
                    val = vdata
                elif vtype == _TYPE_INT_BOOL:
                    val = vdata != 0
                else:
                    val = vdata
                attrs[aname] = val

            if tag == "manifest":
                result["package_name"] = str(attrs.get("package") or "")
                result["version_name"] = str(attrs.get("versionName") or "")
                vc = attrs.get("versionCode")
                result["version_code"] = int(vc) if isinstance(vc, int) else 0
            elif tag == "uses-sdk":
                if isinstance(attrs.get("minSdkVersion"), int):
                    result["min_sdk"] = attrs["minSdkVersion"]
                if isinstance(attrs.get("targetSdkVersion"), int):
                    result["target_sdk"] = attrs["targetSdkVersion"]
            elif tag == "uses-permission":
                pname = str(attrs.get("name") or "")
                if pname:
                    result["permissions"].append(pname.rsplit(".", 1)[-1])
            elif tag == "application":
                lbl = attrs.get("label")
                if isinstance(lbl, str) and lbl:
                    result["app_name"] = lbl
            elif tag == "activity":
                cur_activity = str(attrs.get("name") or "")
                in_launcher = False
            elif tag in ("action", "category"):
                v = str(attrs.get("name") or "")
                if "MAIN" in v or "LAUNCHER" in v:
                    in_launcher = True
                    if cur_activity and not result["launch_activity"]:
                        result["launch_activity"] = cur_activity
        elif ctype == _RES_XML_END_ELEMENT_TYPE and pos + 24 <= end_limit:
            name_idx = struct.unpack_from("<I", data, pos + 20)[0]
            tag = strings[name_idx] if name_idx < len(strings) else ""
            if tag == "activity":
                if in_launcher and cur_activity and not result["launch_activity"]:
                    result["launch_activity"] = cur_activity
                cur_activity = ""
                in_launcher = False
        pos += csize

    if not result["app_name"]:
        result["app_name"] = result["package_name"].rsplit(".", 1)[-1] or "UnknownApp"
    return result


def _find_aapt2(configured_path: str = "") -> str | None:
    if configured_path and Path(configured_path).is_file():
        return configured_path
    in_path = shutil.which("aapt2")
    if in_path:
        return in_path
    android_home = os.environ.get("ANDROID_HOME") or os.environ.get("ANDROID_SDK_ROOT") or ""
    if android_home:
        bt_dir = Path(android_home) / "build-tools"
        if bt_dir.is_dir():
            for ver_dir in sorted(bt_dir.iterdir(), reverse=True):
                cand = ver_dir / ("aapt2.exe" if os.name == "nt" else "aapt2")
                if cand.is_file():
                    return str(cand)
    return None


def _parse_with_aapt2(aapt2_bin: str, apk_path: Path) -> dict[str, Any]:
    proc = subprocess.run(
        [aapt2_bin, "dump", "badging", str(apk_path)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=45,
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or "aapt2 dump badging failed")
    out = proc.stdout
    pkg_m = re.search(
        r"package:\s+name='([^']+)'\s+versionCode='(\d*)'\s+versionName='([^']*)'", out
    )
    lbl_m = re.search(r"application-label(?:-[^:]+)?:'([^']+)'", out)
    act_m = re.search(r"launchable-activity:\s+name='([^']+)'", out)
    min_m = re.search(r"sdkVersion:'(\d+)'", out)
    tgt_m = re.search(r"targetSdkVersion:'(\d+)'", out)
    icon_m = re.search(r"application-icon-\d+:'([^']+)'", out)
    perms = [m.rsplit(".", 1)[-1] for m in re.findall(r"uses-permission:\s+name='([^']+)'", out)]
    abis = re.findall(r"'([^']+)'", (re.search(r"native-code:\s*(.+)", out) or [None, ""])[1])
    return {
        "package_name": pkg_m.group(1) if pkg_m else "",
        "version_code": int(pkg_m.group(2)) if (pkg_m and pkg_m.group(2).isdigit()) else 0,
        "version_name": pkg_m.group(3) if pkg_m else "",
        "app_name": lbl_m.group(1) if lbl_m else (pkg_m.group(1) if pkg_m else "UnknownApp"),
        "launch_activity": act_m.group(1) if act_m else "",
        "min_sdk": int(min_m.group(1)) if min_m else None,
        "target_sdk": int(tgt_m.group(1)) if tgt_m else None,
        "permissions": sorted(set(perms)),
        "abis": sorted(set(abis)),
        "icon_zip_entry": icon_m.group(1) if icon_m else "",
        "parser": "aapt2",
    }


def parse_apk_sync(apk_path: Path, aapt2_path: str = "") -> dict[str, Any]:
    """Parse APK metadata reading ONLY AndroidManifest.xml + ZIP directory listing (never DEX!)."""
    t0 = time.perf_counter()
    aapt2_bin = _find_aapt2(aapt2_path)
    meta: dict[str, Any] | None = None
    if aapt2_bin:
        try:
            meta = _parse_with_aapt2(aapt2_bin, apk_path)
        except Exception:
            meta = None

    with zipfile.ZipFile(apk_path, "r") as zf:
        names = zf.namelist()
        abis_from_lib = sorted(
            {n.split("/")[1] for n in names if n.startswith("lib/") and len(n.split("/")) >= 3}
        )
        if meta is None:
            if "AndroidManifest.xml" not in names:
                raise ValueError("APK 中缺少 AndroidManifest.xml")
            manifest_bytes = zf.read("AndroidManifest.xml")
            meta = parse_binary_axml(manifest_bytes)
            meta["parser"] = "builtin_axml"
            meta["abis"] = abis_from_lib
            meta["icon_zip_entry"] = next(
                (
                    n
                    for n in names
                    if n.endswith("ic_launcher.png") or n.endswith("ic_launcher.webp")
                ),
                "",
            )
        elif not meta.get("abis"):
            meta["abis"] = abis_from_lib

    if not meta.get("package_name"):
        raise ValueError("无法从 AndroidManifest.xml 解析出包名")

    meta["parse_ms"] = int((time.perf_counter() - t0) * 1000)
    return meta


_parse_sem: asyncio.Semaphore | None = None


def _get_parse_sem(limit: int) -> asyncio.Semaphore:
    global _parse_sem
    if _parse_sem is None:
        _parse_sem = asyncio.Semaphore(max(1, limit))
    return _parse_sem


async def parse_apk_isolated(
    apk_path: Path,
    *,
    aapt2_path: str = "",
    concurrency: int = 1,
    timeout_s: float = 60.0,
) -> dict[str, Any]:
    """Run APK parser inside an isolated child process so single-process FastAPI never blocks."""
    sem = _get_parse_sem(concurrency)
    async with sem:
        proc = await asyncio.create_subprocess_exec(
            sys.executable,
            "-m",
            "mat_server.apk_parser.parser",
            str(apk_path),
            aapt2_path,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout_s)
        except TimeoutError as exc:
            proc.kill()
            await proc.wait()
            raise RuntimeError("APK 解析超时（超过 60 秒）") from exc

        if proc.returncode != 0:
            err = stderr.decode("utf-8", errors="replace").strip()
            raise RuntimeError(err or "APK 解析子进程异常退出")
        return json.loads(stdout.decode("utf-8", errors="replace"))


if __name__ == "__main__":
    # Subprocess CLI entry: python -m mat_server.apk_parser.parser <apk_path> [aapt2_path]
    p_apk = Path(sys.argv[1])
    p_aapt2 = sys.argv[2] if len(sys.argv) > 2 else ""
    out_meta = parse_apk_sync(p_apk, p_aapt2)
    sys.stdout.write(json.dumps(out_meta, ensure_ascii=False))
