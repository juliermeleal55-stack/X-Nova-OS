# SPDX-License-Identifier: GPL-3.0-or-later
# Adapted from OneROM target/beyond2lte/patches/cutout, commit a6c1c0f.
# SystemUI loads punch_hole_ic_b2*.json for the S10+ PUNCHHOLE_VI type:b2.
LOG_STEP_IN "- Adding S10+ (b2) punch hole animation to SystemUI"
DECODE_APK "system_ext" "priv-app/SystemUI/SystemUI.apk" || return 1
mkdir -p "$APKTOOL_DIR/system_ext/priv-app/SystemUI/SystemUI.apk/assets"
cp -a "$MODPATH/assets/"*.json "$APKTOOL_DIR/system_ext/priv-app/SystemUI/SystemUI.apk/assets/" || return 1
LOG_STEP_OUT

# The stock S10+ screen corner radius.
IFS=/ read -r cutout_model cutout_region _ <<< "$TARGET_FIRMWARE"
CUTOUT_CORNER="$(grep -o -P '(?<=<SEC_FLOATING_FEATURE_SYSTEMUI_CONFIG_CORNER_ROUND>)[^<]+' \
    "$FW_DIR/${cutout_model}_${cutout_region}/system/system/etc/floating_feature.xml" 2> /dev/null || true)"
if [[ -n "$CUTOUT_CORNER" ]]; then
    SET_FLOATING_FEATURE_CONFIG "SEC_FLOATING_FEATURE_SYSTEMUI_CONFIG_CORNER_ROUND" "$CUTOUT_CORNER"
else
    LOG "- Stock firmware declares no corner radius; keeping the current value"
fi
unset CUTOUT_CORNER cutout_model cutout_region
