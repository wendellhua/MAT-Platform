"""Record live Android screenshot + UINode hierarchy snapshot into tests/fixtures JSON (FR-F02-05)."""

from __future__ import annotations

import argparse
import base64
import json
from pathlib import Path

from mat_worker.drivers.android import AndroidDriver


def main() -> None:
    parser = argparse.ArgumentParser(description="Record Android screen + hierarchy fixture")
    parser.add_argument("--serial", required=True, help="adb device serial")
    parser.add_argument("--state-name", default="screen_01", help="fixture state name")
    parser.add_argument("--out", required=True, help="output JSON path")
    args = parser.parse_args()

    drv = AndroidDriver(args.serial)
    info = drv.device_info()
    page = drv.current_page()
    jpg = drv.screenshot(quality=75)
    tree = drv.hierarchy()

    payload = {
        "device_info": info.model_dump(),
        "initial_state": args.state_name,
        "installed_apps": [page.package] if page.package else [],
        "states": {
            args.state_name: {
                "package": page.package,
                "activity": page.activity,
                "screenshot_b64": base64.b64encode(jpg).decode("ascii"),
                "hierarchy": tree.model_dump(),
            }
        },
        "transitions": [],
    }
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Fixture saved to {out_path} ({len(jpg)} bytes JPEG)")


if __name__ == "__main__":
    main()
