# SPDX-License-Identifier: GPL-3.0-or-later
"""Drop optional features whose patches do not apply to the S24 FE donor.

Evidence: docs/evidence/s24fe-logical-dex-diagnostic.json. Removing them explicitly
replaces "tolerate the failure", which also aborted the rest of the module.
These features are NOT ported; restore an entry only with a rebased patch.
"""
from pathlib import Path
import re

SETTINGS = 'unica/mods/settings/smali/system/'
EXCLUDED_PATCHES = (
    'unica/mods/knoxpatch/smali/system/framework/services.jar/0001-Bypass-ICD-verification.patch',
    SETTINGS + 'framework/semwifi-service.jar/0001-Disable-5GHz-Hotspot-Country-Check.patch',
    SETTINGS + 'framework/services.jar/0003-Set-auto-confirm-PIN-min-digits-to-4.patch',
    SETTINGS + 'framework/services.jar/0004-Allow-Zipped-Overlay-APKs.patch',
    SETTINGS + 'framework/framework.jar/0001-Allow-unlimited-storage-for-Google-Photos.patch',
    SETTINGS + 'priv-app/SecSettings/SecSettings.apk/0002-Set-auto-confirm-PIN-min-digits-to-4.patch',
    SETTINGS + 'priv-app/SecSettings/SecSettings.apk/0004-Enable-gestures-by-default.patch',
    SETTINGS + 'priv-app/SettingsProvider/SettingsProvider.apk/0001-Enable-gestures-by-default.patch',
)
# Whole conditional blocks, so feature flags never advertise a missing patch.
EXCLUDED_BLOCKS = (
    'if ! $SOURCE_HAS_QHD_DISPLAY; then',
    'if ! $SOURCE_MDNIE_SUPPORT_HDR_EFFECT; then',
    'if [[ "$TARGET_DISPLAY_CUTOUT_TYPE" == "right" ]]; then',
)
# Both patches fail on this donor; the S10 import already disables it, the S10+ base does not.
EXCLUDED_MODULE = 'platform/exynos9820/patches/extradim'
PRODUCT_FEATURE = 'unica/patches/product_feature/customize.sh'


def install(workspace):
    workspace = Path(workspace)
    recipe = workspace / PRODUCT_FEATURE
    text = recipe.read_text()
    # Validate everything before changing anything.
    for opening in EXCLUDED_BLOCKS:
        pattern = r'(?ms)^' + re.escape(opening) + r'\n.*?^fi\n'
        text, count = re.subn(pattern, lambda _: f'# X-Nova: excluded on this donor: {opening}\n', text)
        if count != 1:
            raise ValueError(f'Unexpected product feature block: {opening}')
    patches = [workspace / name for name in EXCLUDED_PATCHES]
    for path in patches:
        if path.is_symlink() or not path.is_file():
            raise ValueError(f'Excluded patch missing/unsafe: {path}')
    recipe.write_text(text)
    if (workspace / EXCLUDED_MODULE).is_dir():
        (workspace / EXCLUDED_MODULE / 'disable').touch()
    for path in patches:
        path.unlink()
