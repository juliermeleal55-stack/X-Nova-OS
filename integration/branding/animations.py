"""Halve the factory animation scales in a decoded SettingsProvider.apk."""
import re
import sys
from pathlib import Path

NAMES = ("def_window_animation_scale", "def_window_transition_scale")


def apply(decoded):
    """Return the names of the defaults changed to 50%."""
    changed = []
    for xml in sorted(Path(decoded).glob("res/values/*.xml")):
        text = xml.read_text(encoding="utf-8")
        for name in NAMES:
            pattern = rf'(<(?:item|fraction)\b[^>]*name="{name}"[^>]*>)[^<]*(<)'
            text, count = re.subn(pattern, r"\g<1>50%\g<2>", text)
            if count:
                changed.append(name)
                xml.write_text(text, encoding="utf-8")
    return changed


if __name__ == "__main__":
    changed = apply(sys.argv[1])
    if changed:
        print("Animation defaults set to 50%: " + ", ".join(changed))
    else:
        print("WARNING: animation defaults not found, keeping the donor values")
