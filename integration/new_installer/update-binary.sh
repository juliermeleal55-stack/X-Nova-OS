#!/sbin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Recovery entrypoint: API-version output-fd ZIP-path. Candidate, not HW validated.
set -eu
(set -o pipefail) 2>/dev/null || { case "${2:-}" in ''|*[!0-9]*) :;; *) printf 'ui_print ERROR RECOVERY_SHELL_WITHOUT_PIPEFAIL\n' > "/proc/self/fd/$2";; esac; exit 1; }
set -o pipefail
[ "$#" -eq 3 ] || exit 1
case "$2" in ''|*[!0-9]*) exit 1;; esac
outfd=$2
zip=$3
umask 077
# busybox/toybox mktemp require the template to END in XXXXXX.
log=$(mktemp /tmp/xnova-installer-log.XXXXXX) || { printf 'ui_print ERROR LOG_CREATE\n' > "/proc/self/fd/$2"; exit 1; }
ui() { printf '%s\n' "$*" >> "$log"; printf 'ui_print %s\nui_print\n' "$*" > "/proc/self/fd/$outfd"; }
set_progress() { printf 'set_progress %s\n' "$1" > "/proc/self/fd/$outfd"; }
fail() { ui "ERROR $*; log=$log"; exit 1; }
for tool in cat mkdir rmdir rm awk tail sed unzip sha256sum dd timeout head stat df readlink mktemp mv sh sync getprop id umount; do
    command -v "$tool" >/dev/null 2>&1 || fail "TOOL_MISSING $tool"
done
[ "$(id -u)" = 0 ] || fail NOT_ROOT
model=$(getprop ro.boot.em.model)
[ "$model" = "@@TARGET_MODEL@@" ] || fail "WRONG_MODEL detected=$model"
battery=$(cat /sys/class/power_supply/battery/capacity) || fail BATTERY_READ
case "$battery" in ''|*[!0-9]*) fail BATTERY_READ;; esac
[ "$battery" -ge 30 ] || fail "BATTERY_LOW_CHARGE_FIRST battery=$battery% minimum=30%"
# Never stage multi-GB images on RAM/tmpfs or silently mount/decrypt userdata.
awk '$2=="/data" {type=$3} END {exit (type=="")}' /proc/mounts || fail DATA_NOT_MOUNTED
# The ROM fstab mounts userdata as F2FS only. Refuse before writing; never format here.
awk '$2=="/data" {type=$3} END {exit (type!="f2fs")}' /proc/mounts || fail "DATA_NOT_F2FS: back up, then format data as F2FS in TWRP (ERASES ALL DATA)"
for path in /data /data/local /data/local/tmp; do
    [ ! -L "$path" ] || fail STAGING_SYMLINK
    [ -d "$path" ] || mkdir "$path" || fail STAGING_PARENT
 done
stage=$(mktemp -d /data/local/tmp/xnova-stage.XXXXXX) || fail STAGING_CREATE
lock=/tmp/xnova-installer.lock
mkdir "$lock" || fail ANOTHER_INSTALLER_OR_STALE_LOCK
writing=0
# Before any partition write, staged copies are disposable; afterwards keep them for recovery.
drop_staged() { rm -f "$stage"/*.img "$stage"/*.partial; }
# /tmp is lost on reboot, so also leave a copy of the log beside the ZIP.
save_log() { saved="${zip%/*}/xnova-install-log.txt"; if cat "$log" > "$saved" 2>/dev/null; then ui "Log saved to $saved"; fi; }
trap 'code=$?; [ "$code" -eq 0 ] || [ "$writing" -ne 0 ] || drop_staged; rmdir "$lock" 2>/dev/null || :; if [ "$code" -ne 0 ]; then if [ "$writing" -eq 0 ]; then ui "FAILED before writing: the phone partitions were NOT changed"; else ui "FAILED during writing: partitions are partially written. Do NOT reboot to system; keep $stage and restore your backup or stock firmware"; fi; save_log || :; fi' EXIT
trap 'exit 130' INT TERM HUP
ui '************************************'
ui ' __  __    _   _  _____     ___'
ui ' \ \/ /   | \ | |/ _ \ \   / / \'
ui '  \  /___ |  \| | | | \ \ / / _ \'
ui '  /  \___|| |\  | |_| |\ V / ___ \'
ui ' /_/\_\   |_| \_|\___/  \_/_/   \_\'
ui '************************************'
ui "X-Nova OS Alpha 3.2 - by Julier"
ui "One UI 9 | Android 17"
ui "Modelo: $(getprop ro.boot.em.model)"
ui '************************************'
printf 'Log: %s\n' "$log" >> "$log"
printf 'progress 1.000000 0\n' > "/proc/self/fd/$outfd"
# Tiny ZIP64 entry is deliberately LAST in the package, exercising large ZIP offsets.
probe=$(timeout 30 unzip -p "$zip" installer/zip64-probe.txt 2>> "$log") || fail ZIP64_UNSUPPORTED
[ "$probe" = XNOVA_RAW_V1 ] || fail ZIP64_PROBE
for entry in engine.sh manifest.tsv layout-check.sh device-base; do
    timeout 30 unzip -p "$zip" "installer/$entry" > "$stage/$entry" 2>> "$log" || fail BOOTSTRAP_EXTRACT
 done
manifest="$stage/manifest.tsv"
guard="$stage/layout-check.sh"
device_base=$(cat "$stage/device-base") || fail DEVICE_BASE
case "$device_base" in /dev/block/*) ;; *) fail DEVICE_BASE;; esac
case "$device_base" in *..*|*[!a-zA-Z0-9_./-]*) fail DEVICE_BASE;; esac
# Probe the exact dd options on private files BEFORE any target write.
printf 'self-test\n' > "$stage/tool-test"
timeout 5 dd if="$stage/tool-test" of="$stage/tool-test.out" bs=1048576 conv=notrunc,fsync >> "$log" 2>&1 || fail DD_UNSUPPORTED
test_hash=$(sha256sum "$stage/tool-test"); output_hash=$(sha256sum "$stage/tool-test.out")
[ "${test_hash%% *}" = "${output_hash%% *}" ] || fail DD_SELF_TEST
. "$stage/engine.sh"
validate_manifest
release_targets
check_staging_space
check_targets
stage_images
ui 'Gravando. NAO desligue nem desconecte.'
writing=1
write_images
drop_staged
show_progress 100
ui '************************************'
ui 'SUCCESS - X-Nova OS instalado!'
ui 'Antes de ligar: Wipe > Format Data'
ui '(apaga o armazenamento interno)'
ui '************************************'
# Staged images are removed; logs stay for inspection. No recursive deletion on userdata.
