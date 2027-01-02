"""Replace the factory default wallpaper inside a decoded wallpaper-res.apk."""
import re
import shutil
import sys
from pathlib import Path

ASSETS = Path(__file__).resolve().parent
DEFAULT_NAME = re.compile(r"^(wallpaper_0*[01]|default_wallpaper.*)$", re.IGNORECASE)
IMAGES = {".webp", ".jpg", ".png"}


def replace(decoded):
    """Return (replaced, all images) as paths relative to the decoded APK."""
    decoded = Path(decoded)
    images = sorted(p for p in decoded.glob("res/drawable*/*") if p.suffix in IMAGES)
    replaced = []
    for image in images:
        if DEFAULT_NAME.match(image.stem):
            shutil.copyfile(ASSETS / f"wallpaper{image.suffix}", image)
            replaced.append(image)
    names = lambda paths: [p.relative_to(decoded).as_posix() for p in paths]
    return names(replaced), names(images)


if __name__ == "__main__":
    replaced, images = replace(sys.argv[1])
    print("Wallpaper images in the donor APK: " + ", ".join(images))
    if replaced:
        print("Replaced with the ONEXT OS wallpaper: " + ", ".join(replaced))
    else:
        print("WARNING: no default wallpaper name matched, the donor wallpaper stays")
