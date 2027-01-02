# SPDX-License-Identifier: GPL-3.0-or-later
"""Put the ONEXT OS banner in Settings > Software information."""
from pathlib import Path
import shutil

HERE = Path(__file__).resolve().parent
MODULE = Path('unica/mods/settings')
LOGO = MODULE / 'SecSettings.apk/res/drawable/logo.png'
PATCH = MODULE / 'smali/system/priv-app/SecSettings/SecSettings.apk/0005-Add-ExtremeROM-Logo.patch'
TINT = ' app:tint="?colorPrimary" app:tintMode="src_in"'


def apply(workspace):
    workspace = Path(workspace)
    if not (workspace / MODULE).is_dir():
        return  # Partial workspaces carry no Settings module.
    logo, patch = workspace / LOGO, workspace / PATCH
    text = patch.read_text()
    if not logo.is_file() or text.count(TINT) != 1:
        raise ValueError('Settings banner module differs from the expected one')
    shutil.copyfile(HERE / 'logo.png', logo)
    # The banner keeps its own colour instead of following the system theme.
    patch.write_text(text.replace(TINT, ''))
