#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Run the stock 32-bit Widevine and IVA services from the S10+ legacy runtime.
# Without this init cannot execute them and RescueParty reboots the phone.
set -euo pipefail

system_source="${1:?stock system directory required}"
vendor_source="${2:?stock vendor directory required}"
vendor_work="${3:?workspace vendor directory required}"
runtime="$vendor_work/lib/s10-runtime32"
search_paths=(
    "$system_source/apex/com.android.runtime/lib/bionic"
    "$system_source/apex/com.android.i18n/lib"
    "$system_source/lib"
    "$system_source/apex/com.android.vndk.current/lib"
    "$vendor_source/lib"
)
services=(
    android.hardware.drm@1.3-service.widevine
    vendor.samsung_slsi.hardware.iva@1.0-service
)
needed() { readelf -d "$1" | sed -n 's/.*(NEEDED).*\[\([^]]*\)\].*/\1/p'; }

pending=()
for service in "${services[@]}"; do
    binary="$vendor_work/bin/hw/$service"
    [[ -f "$binary" ]] || { echo "Missing 32-bit service: $service" >&2; exit 1; }
    while IFS= read -r dependency; do pending+=("$dependency"); done < <(needed "$binary")
done

declare -A seen=()
for ((index = 0; index < ${#pending[@]}; index++)); do
    library="${pending[index]}"
    [[ -n "${seen[$library]:-}" ]] && continue
    seen["$library"]=1
    resolved=""
    for search_path in "${search_paths[@]}"; do
        if [[ -f "$search_path/$library" ]]; then resolved="$search_path/$library"; break; fi
    done
    [[ -n "$resolved" ]] || { echo "Missing legacy dependency: $library" >&2; exit 1; }
    while IFS= read -r dependency; do pending+=("$dependency"); done < <(needed "$resolved")
    [[ -f "$runtime/$library" ]] && continue
    cp -L "$resolved" "$runtime/$library"
    if [[ -n "$(needed "$resolved")" ]]; then
        patchelf --set-rpath /vendor/lib/s10-runtime32 "$runtime/$library"
    fi
    # Printed so the caller can record file metadata.
    printf '%s\n' "$library"
done

for service in "${services[@]}"; do
    patchelf --set-interpreter /vendor/bin/s10-linker32 --set-rpath /vendor/lib/s10-runtime32 \
        "$vendor_work/bin/hw/$service"
    rc="$(grep -rlE "^service [^ ]+ /vendor/bin/hw/${service//./\\.}( |\$)" "$vendor_work/etc/init" | head -n 1)" || true
    [[ -n "$rc" ]] || { echo "Missing init entry: $service" >&2; exit 1; }
    sed -i "\#^service [^ ]* /vendor/bin/hw/$service#a\\    setenv LD_LIBRARY_PATH /vendor/lib/s10-runtime32:/vendor/lib:/vendor/lib/hw" "$rc"
done
