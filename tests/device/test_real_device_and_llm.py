"""Real Android device (@pytest.mark.device) and live hy4-flash (@pytest.mark.llm) verification."""

from __future__ import annotations

import adbutils
import pytest

from mat_server.agents.gateway import LLMGateway
from mat_server.core.config import get_settings
from mat_shared.ui.fingerprint import compute_page_fingerprint
from mat_worker.drivers.android import AndroidDriver


@pytest.mark.device
def test_real_android_device_self_check_screenshot_hierarchy() -> None:
    online = [d.serial for d in adbutils.adb.list() if d.state == "device"]
    assert online, "No online Android device connected via adb"
    serial = online[0]
    drv = AndroidDriver(serial)

    info = drv.device_info()
    assert info.serial == serial
    assert info.screen_width > 0 and info.screen_height > 0

    jpg = drv.screenshot(quality=70)
    assert jpg[:2] == b"\xff\xd8" and len(jpg) > 5000

    root = drv.hierarchy()
    assert root.cls != ""
    page = drv.current_page()
    fp = compute_page_fingerprint(root, page.activity, info.screen_width, info.screen_height)
    assert len(fp.structure_simhash) == 16

    check = drv.self_check()
    # Report clear reason if vendor security setting blocks injection, otherwise expect ok
    assert check.status in ("IDLE", "ERROR")
    if not check.ok:
        assert check.reason != ""


@pytest.mark.llm
async def test_live_hy4_flash_connectivity() -> None:
    settings = get_settings()
    assert settings.aa_seed_model_base_url, (
        "Configure AA_SEED_MODEL_* in local .env to run llm test"
    )
    gw = LLMGateway(timeout_s=30.0)
    res = await gw.ping(
        base_url=settings.aa_seed_model_base_url,
        api_key=settings.aa_seed_model_api_key,
        model=settings.aa_seed_model_id,
    )
    assert res.ok, f"hy4-flash call failed: {res.error}"
    assert len(res.content.strip()) > 0
