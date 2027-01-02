# SPDX-License-Identifier: GPL-3.0-or-later
# Adapted from OneROM target/beyond2lte/patches/product_abilist (author: Robertgarciaa),
# commit a6c1c0f4a746143b594ffa230700fdfbfdca81ea. Only boot and hardware fixes are kept.
# Like OneROM, the Android 17 runtime stays in place and the S10 32-bit hardware
# services run from their own closure in /vendor/lib/s10-runtime32.
# Left out: OneROM branding and settings pages, wallpapers, the debug rc that forces
# ADB on, and the Bixby and resolution-menu extras.
NATIVE="$SRC_DIR/integration/onerom/s10plus_native.py"
SYSTEM_ROOT="$WORK_DIR/system/system"

for required in bin/init bin/netd etc/init/netbpfload.rc etc/init/hw/init.rc etc/ueventd.rc \
        etc/selinux/plat_file_contexts apex/com.google.android.tethering_compressed.apex \
        lib64/libui.so lib64/libstagefright.so \
        priv-app/SamsungDeviceHealthManagerService/SamsungDeviceHealthManagerService.apk; do
    if [[ ! -f "$SYSTEM_ROOT/$required" ]]; then
        LOGE "S10+ fixes: expected donor file is missing: /system/$required"
        return 1
    fi
done

ADD_TO_WORK_DIR "$TARGET_FIRMWARE" "system" "system/bin/prepare_param.sh" || return 1

if [[ -f "$SYSTEM_ROOT/lib64/libvkmanager.so" ]]; then
    patchelf --set-rpath /system/lib64 "$SYSTEM_ROOT/lib64/libvkmanager.so" || return 1
fi

# Screen cutout protection draws a black box over the S10+ corner camera.
for rro_bools in "$APKTOOL_DIR"/product/overlay/SystemUI__*auto_generated_rro_product.apk/res/values/bools.xml; do
    [[ -f "$rro_bools" ]] || continue
    sed -i -e '/config_enableDisplayCutoutProtection/d' \
        -e 's|</resources>|    <bool name="config_enableDisplayCutoutProtection">false</bool>\n</resources>|' "$rro_bools"
done

LOG_STEP_IN "- S10+ thermal and performance policies"
IFS=/ read -r sdhms_model sdhms_region _ <<< "$SOURCE_FIRMWARE"
sdhms_output="$(mktemp -d)"
python3 "$MODPATH/sdhms/prepare-policies.py" \
    "$SYSTEM_ROOT/priv-app/SamsungDeviceHealthManagerService/SamsungDeviceHealthManagerService.apk" \
    "$FW_DIR/${sdhms_model}_${sdhms_region}/system/system/etc/floating_feature.xml" \
    "$(GET_FLOATING_FEATURE_CONFIG "SEC_FLOATING_FEATURE_SYSTEM_CONFIG_SIOP_POLICY_FILENAME")" \
    "$SRC_DIR/target/$TARGET_CODENAME/dvfs/siop_model.xml" \
    "$sdhms_output/system/system/etc/s10-sdhms" || return 1
ADD_TO_WORK_DIR "$sdhms_output" "system" "system/etc/s10-sdhms" 0 0 755 "u:object_r:system_file:s0" || return 1
for sdhms_policy in "$SYSTEM_ROOT/etc/s10-sdhms/"*; do
    SET_METADATA "system" "system/etc/s10-sdhms/${sdhms_policy##*/}" 0 0 644 "u:object_r:system_file:s0"
done
rm -rf "$sdhms_output"
LOG_STEP_OUT

LOG_STEP_IN "- S10+ graphics (gralloc2-capable libui)"
# Android 17 libui dropped gralloc2; the S10 Mali vendor only provides mapper 2.1.
ADD_TO_WORK_DIR "$MODPATH/gralloc2" "system" "system/lib64/libui.so" 0 0 644 "u:object_r:system_lib_file:s0" || return 1
ADD_TO_WORK_DIR "$MODPATH/gralloc2" "system" "system/lib64/libui_shim.so" 0 0 644 "u:object_r:system_lib_file:s0" || return 1
SET_PROP "vendor" "service.sf.prime_shader_cache" "0"
python3 "$NATIVE" stagefright "$SYSTEM_ROOT/lib64/libstagefright.so" \
    "$(nm -D --defined-only "$SYSTEM_ROOT/lib64/libstagefright.so" | awk '/reconfigEncoder4OtherApps/ {print $1}')" || return 1
LOG_STEP_OUT

LOG_STEP_IN "- S10+ early boot"
grep -qxF '/dev/ion u:object_r:ion_device:s0' "$SYSTEM_ROOT/etc/selinux/plat_file_contexts" || \
    printf '\n/dev/ion u:object_r:ion_device:s0\n' >> "$SYSTEM_ROOT/etc/selinux/plat_file_contexts"
if ! grep -qF 'mount tmpfs tmpfs /metadata' "$SYSTEM_ROOT/etc/init/hw/init.rc"; then
    sed -i '/^on early-init$/a\    mkdir /metadata 0755 root root\n    mount tmpfs tmpfs /metadata mode=0755,uid=0,gid=0\n    restorecon_recursive /metadata' \
        "$SYSTEM_ROOT/etc/init/hw/init.rc"
    grep -qF 'mount tmpfs tmpfs /metadata' "$SYSTEM_ROOT/etc/init/hw/init.rc" || { LOGE "init.rc has no 'on early-init' section"; return 1; }
fi
grep -qxF 'import /vendor/ueventd.rc' "$SYSTEM_ROOT/etc/ueventd.rc" || \
    printf '\nimport /vendor/ueventd.rc\n' >> "$SYSTEM_ROOT/etc/ueventd.rc"
DELETE_FROM_WORK_DIR "system" "system/bin/fabric_crypto"
DELETE_FROM_WORK_DIR "system" "system/etc/init/fabric_crypto.rc"
DELETE_FROM_WORK_DIR "system" "system/etc/vintf/manifest/fabric_crypto_manifest.xml"
DELETE_FROM_WORK_DIR "system" "system/lib64/vendor.samsung.hardware.security.fkeymaster-V1-cpp.so"
DELETE_FROM_WORK_DIR "system" "system/lib64/vendor.samsung.hardware.security.fkeymaster-V1-ndk.so"
LOG_STEP_OUT

LOG_STEP_IN "- S10+ network (BPF on the 4.14 kernel)"
NETBPF_RC="$SYSTEM_ROOT/etc/init/netbpfload.rc"
sed -i '/^[[:space:]]*wait_for_prop bpf\.progs_loaded 1[[:space:]]*$/d' "$NETBPF_RC"
# netbpfload refuses kernels older than 5.10/5.15: run a gate-patched copy from /system.
NBL_TMP="$(mktemp -d)"
unzip -p "$SYSTEM_ROOT/apex/com.google.android.tethering_compressed.apex" original_apex > "$NBL_TMP/original.apex" || return 1
unzip -p "$NBL_TMP/original.apex" apex_payload.img > "$NBL_TMP/payload.img" || return 1
7z e -y "$NBL_TMP/payload.img" bin/netbpfload -o"$NBL_TMP" > /dev/null || return 1
python3 "$NATIVE" netbpfload "$NBL_TMP/netbpfload" "$SYSTEM_ROOT/bin/netbpfload_s10" || return 1
SET_METADATA "system" "system/bin/netbpfload_s10" 0 2000 750 "u:object_r:bpfloader_exec:s0"
7z x -y "$NBL_TMP/payload.img" 'javalib/*' -o"$NBL_TMP" > /dev/null || return 1
baksmali d -a 34 --ac false --di false -l -j 4 -o "$NBL_TMP/smali" "$NBL_TMP/javalib/service-connectivity.jar" || return 1
for connectivity_patch in "$MODPATH/connectivity/"*.patch; do
    ( cd "$NBL_TMP/smali" && git apply --verbose "$connectivity_patch" ) || return 1
done
smali a -a 34 -j 4 -o "$NBL_TMP/classes.dex" "$NBL_TMP/smali" || return 1
zip -q -j "$NBL_TMP/javalib/service-connectivity.jar" "$NBL_TMP/classes.dex" || return 1
mkdir -p "$NBL_TMP/system/framework"
mv "$NBL_TMP/javalib" "$NBL_TMP/system/framework/s10-connectivity-javalib"
ADD_TO_WORK_DIR "$NBL_TMP" "system" "system/framework/s10-connectivity-javalib" 0 0 755 "u:object_r:system_file:s0" || return 1
for connectivity_file in "$SYSTEM_ROOT/framework/s10-connectivity-javalib/"*; do
    SET_METADATA "system" "system/framework/s10-connectivity-javalib/${connectivity_file##*/}" 0 0 644 "u:object_r:system_file:s0"
done
rm -rf "$NBL_TMP"
if ! grep -q '^service bpfloader_s10 ' "$NETBPF_RC"; then
    sed -i 's/^\([[:space:]]*\)exec_start bpfloader$/\1exec_start bpfloader_s10/' "$NETBPF_RC"
    grep -q '^[[:space:]]*exec_start bpfloader_s10$' "$NETBPF_RC" || { LOGE "netbpfload.rc has no 'exec_start bpfloader' line"; return 1; }
    cat >> "$NETBPF_RC" <<'RC'

service bpfloader_s10 /system/bin/netbpfload_s10
    disabled
    capabilities CHOWN SYS_ADMIN NET_ADMIN SYSLOG
    group root graphics network_stack net_admin net_bw_acct net_bw_stats net_raw system
    user root
    file /dev/kmsg w
    rlimit memlock 1073741824 1073741824
    oneshot
RC
fi
python3 "$NATIVE" netd "$SYSTEM_ROOT/bin/netd" || return 1
LOG_STEP_OUT

LOG_STEP_IN "- S10+ 32-bit hardware services (separate runtime in /vendor)"
IFS=/ read -r legacy_model legacy_region legacy_build <<< "$TARGET_FIRMWARE"
legacy_source="$FW_DIR/${legacy_model}_${legacy_region}"
legacy_output="$(mktemp -d)"
bash "$MODPATH/legacy32/stage-runtime.sh" "$legacy_source/system/system" "$legacy_source/vendor" "$legacy_output" || return 1
mkdir -p "$legacy_output/vendor/lib" "$legacy_output/vendor/bin/hw"
mv "$legacy_output/lib" "$legacy_output/vendor/lib/s10-runtime32"
mv "$legacy_output/bin/s10-linker32" "$legacy_output/vendor/bin/s10-linker32"
mv "$legacy_output/bin/android.hardware.audio.service" "$legacy_output/vendor/bin/hw/android.hardware.audio.service"
mv "$legacy_output/bin/s10-soundtrigger32" "$legacy_output/vendor/bin/hw/s10-soundtrigger32"
mv "$legacy_output/bin/s10-bluetooth-audio64" "$legacy_output/vendor/bin/hw/s10-bluetooth-audio64"
mv "$legacy_output/bin/android.hardware.media.omx@1.0-service" "$legacy_output/vendor/bin/hw/android.hardware.media.omx@1.0-service"
mv "$legacy_output/bin/vendor.samsung.hardware.camera.provider@4.0-service" "$legacy_output/vendor/bin/hw/vendor.samsung.hardware.camera.provider@4.0-service"
ADD_TO_WORK_DIR "$legacy_output" "vendor" "lib/s10-runtime32" 0 0 755 "u:object_r:vendor_file:s0" || return 1
for legacy_library in "$WORK_DIR/vendor/lib/s10-runtime32/"*; do
    SET_METADATA "vendor" "lib/s10-runtime32/${legacy_library##*/}" 0 0 644 "u:object_r:vendor_file:s0"
done
cp "$legacy_source/system/system/lib/libGLESv1_CM.so" "$WORK_DIR/vendor/lib/libGLESv1_CM.so" || return 1
SET_METADATA "vendor" "lib/libGLESv1_CM.so" 0 0 644 "u:object_r:vendor_file:s0"
ADD_TO_WORK_DIR "$legacy_output" "vendor" "bin/s10-linker32" 0 2000 755 "u:object_r:system_linker_exec:s0" || return 1
ADD_TO_WORK_DIR "$legacy_output" "vendor" "bin/hw/android.hardware.audio.service" 0 2000 755 "u:object_r:hal_audio_default_exec:s0" || return 1
ADD_TO_WORK_DIR "$legacy_output" "vendor" "bin/hw/s10-soundtrigger32" 0 2000 755 "u:object_r:hal_audio_default_exec:s0" || return 1
ADD_TO_WORK_DIR "$legacy_output" "vendor" "bin/hw/s10-bluetooth-audio64" 0 2000 755 "u:object_r:hal_audio_default_exec:s0" || return 1
ADD_TO_WORK_DIR "$legacy_output" "vendor" "bin/hw/android.hardware.media.omx@1.0-service" 0 2000 755 "u:object_r:mediacodec_exec:s0" || return 1
ADD_TO_WORK_DIR "$legacy_output" "vendor" "bin/hw/vendor.samsung.hardware.camera.provider@4.0-service" 0 2000 755 "u:object_r:hal_camera_default_exec:s0" || return 1
ADD_TO_WORK_DIR "$MODPATH" "vendor" "etc/init/android.hardware.media.omx@1.0-service.rc" 0 0 644 "u:object_r:vendor_configs_file:s0" || return 1
if [[ -f "$WORK_DIR/vendor/etc/init/android.hardware.audio.service.rc" ]]; then
    if ! grep -q 'setenv LD_LIBRARY_PATH' "$WORK_DIR/vendor/etc/init/android.hardware.audio.service.rc"; then
        sed -i '/service vendor.audio-hal/a\    setenv LD_LIBRARY_PATH /vendor/lib/s10-runtime32:/vendor/lib:/vendor/lib/hw' \
            "$WORK_DIR/vendor/etc/init/android.hardware.audio.service.rc"
    fi
fi
for codec_library in "$WORK_DIR"/vendor/lib/omx/*.so "$WORK_DIR/vendor/lib/libstagefright_softomx_plugin.so" "$WORK_DIR"/vendor/lib/hw/camera.*.so "$WORK_DIR/vendor/lib/hw/gralloc.exynos9820.so" "$WORK_DIR"/vendor/lib/hw/*audio*.so "$WORK_DIR"/vendor/lib/hw/audio.*.so; do
    [[ -f "$codec_library" ]] || continue
    patchelf --set-rpath /vendor/lib/s10-runtime32 "$codec_library" || return 1
done
rm -rf "$legacy_output"
extra_libraries="$(bash "$SRC_DIR/integration/onerom/s10plus/extra_services.sh" \
    "$legacy_source/system/system" "$legacy_source/vendor" "$WORK_DIR/vendor")" || return 1
while IFS= read -r legacy_library; do
    [[ -n "$legacy_library" ]] || continue
    SET_METADATA "vendor" "lib/s10-runtime32/$legacy_library" 0 0 644 "u:object_r:vendor_file:s0"
done <<< "$extra_libraries"
LOG_STEP_OUT

# A failing service must not reboot the whole phone while the port is being brought up.
python3 "$NATIVE" init "$SYSTEM_ROOT/bin/init" || return 1

LOG_STEP_IN "- ONEXT OS default wallpaper"
if [[ -f "$SYSTEM_ROOT/priv-app/wallpaper-res/wallpaper-res.apk" ]]; then
    DECODE_APK "system" "system/priv-app/wallpaper-res/wallpaper-res.apk" || return 1
    python3 "$SRC_DIR/integration/branding/wallpaper.py" \
        "$APKTOOL_DIR/system/priv-app/wallpaper-res/wallpaper-res.apk" || return 1
else
    LOGW "wallpaper-res.apk not found, keeping the donor wallpaper"
fi
LOG_STEP_OUT

LOG_STEP_IN "- Launcher smoothness (adapted from OneROM)"
SMOOTH="$SRC_DIR/integration/onerom/s10plus_smooth.py"
# Frame pacing and rendering.
SET_PROP "vendor" "debug.sf.enable_gl_backpressure" "0" || return 1
SET_PROP "vendor" "debug.sf.disable_backpressure" "1" || return 1
SET_PROP "vendor" "renderthread.skia.reduceopstasksplitting" "true" || return 1
SET_PROP "vendor" "debug.hwui.render_dirty_regions" "false" || return 1
SET_PROP "vendor" "debug.hwui.skia_tracing_enabled" "false" || return 1
SET_PROP "vendor" "debug.hwui.skia_use_perfetto_track_events" "false" || return 1
# Keep apps in memory without thrashing (8 GB RAM).
SET_PROP "product" "ro.lmk.use_psi" "true" || return 1
SET_PROP "product" "ro.lmk.thrashing_limit" "30" || return 1
SET_PROP "product" "ro.lmk.thrashing_limit_decay" "50" || return 1
SET_PROP "product" "ro.lmk.swap_free_low_percentage" "15" || return 1
SET_PROP "product" "ro.lmk.psi_partial_stall_ms" "70" || return 1
SET_PROP "product" "ro.lmk.psi_complete_stall_ms" "500" || return 1
# Background app optimization stays on the little cores.
SET_PROP "system" "dalvik.vm.background-dex2oat-threads" "2" || return 1
SET_PROP "system" "dalvik.vm.background-dex2oat-cpu-set" "0,1,2,3" || return 1
if [[ -f "$SYSTEM_ROOT/etc/task_profiles.json" ]]; then
    python3 "$SMOOTH" cpuset "$SYSTEM_ROOT/etc/task_profiles.json" || return 1
fi
if [[ -f "$SYSTEM_ROOT/priv-app/EnvironmentAdaptiveDisplay/EnvironmentAdaptiveDisplay.apk" ]]; then
    DECODE_APK "system" "system/priv-app/EnvironmentAdaptiveDisplay/EnvironmentAdaptiveDisplay.apk" || return 1
    python3 "$SMOOTH" sead \
        "$APKTOOL_DIR/system/priv-app/EnvironmentAdaptiveDisplay/EnvironmentAdaptiveDisplay.apk/AndroidManifest.xml" || return 1
fi
unset SMOOTH
LOG_STEP_OUT

# The donor density is meant for a 1080p panel; the S10+ runs at 1440x3040
# (OneROM TARGET_LCD_DENSITY). Without this everything renders very small.
for part in system vendor product; do
    SET_PROP "$part" "ro.sf.lcd_density" "560" || return 1
    SET_PROP "$part" "ro.sf.init.lcd_density" "560" || return 1
done

unset NATIVE SYSTEM_ROOT NETBPF_RC NBL_TMP sdhms_output sdhms_model sdhms_region
