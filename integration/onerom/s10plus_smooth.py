# SPDX-License-Identifier: GPL-3.0-or-later
"""S10+ smoothness fixes adapted from OneROM (platform/exynos9820/patches/miscs).

Neither fix is needed to boot, so an unexpected input warns and changes nothing.
"""
import json
import re
import sys
from pathlib import Path


def disable_sead(manifest):
    """Disable the adaptive display app: OneROM reports it crash-looping on S10."""
    path = Path(manifest)
    text = path.read_text(encoding="utf-8")
    match = re.search(r"<application\b[^>]*>", text)
    if 'package="com.samsung.android.sead"' not in text or not match:
        return False
    tag = match.group(0).replace('android:persistent="true"', 'android:persistent="false"')
    if "android:enabled=" in tag:
        tag = re.sub(r'android:enabled="[^"]*"', 'android:enabled="false"', tag)
    else:
        tag = tag.replace("<application", '<application android:enabled="false"', 1)
    path.write_text(text[:match.start()] + tag + text[match.end():], encoding="utf-8")
    return True


def widen_sf_cpuset(profiles):
    """Let SurfaceFlinger use every core while blurring, not only cores 4-7."""
    path = Path(profiles)
    data = json.loads(path.read_text(encoding="utf-8"))
    changed = 0
    for profile in data.get("Profiles", []):
        if profile.get("Name") != "GpisSfCpusetEnable":
            continue
        for action in profile.get("Actions", []):
            params = action.get("Params", {})
            if params.get("Name") == "GpisSfCpuset":
                params["Value"] = "0-7"
                changed += 1
    if changed:
        path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return changed > 0


if __name__ == "__main__":
    command, target = sys.argv[1:]
    apply = {"sead": disable_sead, "cpuset": widen_sf_cpuset}[command]
    if apply(target):
        print(f"Smoothness fix applied: {command}")
    else:
        print(f"WARNING: smoothness fix not applied, unexpected input: {command}")
