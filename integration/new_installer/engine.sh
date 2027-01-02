# SPDX-License-Identifier: GPL-3.0-or-later
# X-Nova raw-v1 engine. No automatic mounts, formats, resize or repartition.
# It does unmount target partitions that recovery left mounted.
# Caller supplies validated private paths and UI functions. No test-mode bypass.
abort() { ui "ERROR $*"; exit 1; }
# Only the native TWRP bar shows progress; the screen keeps one line per step.
done_bytes=0
total_bytes=0
show_progress()
{
    # $1 = overall percent (0-100)
    set_progress "$(awk -v p="$1" 'BEGIN {printf "%.6f", p/100}')"
}
percent() { awk -v a="$1" -v w="$2" -v d="$3" -v t="$total_bytes" 'BEGIN {printf "%d", a + (t>0 ? w*d/t : 0)}'; }
validate_manifest()
{
    seen=' '
    image_count=0
    while read -r name bytes digest extra; do
        case "$name" in system|vendor|product|odm|prism|optics|system_ext|vendor_dlkm|odm_dlkm|system_dlkm|dtb|dtbo|init_boot|vendor_boot|boot) ;; *) abort MANIFEST_NAME;; esac
        case "$seen" in *" $name "*) abort MANIFEST_DUPLICATE;; esac
        seen="$seen$name "
        case "$bytes" in ''|0*|*[!0-9]*) abort MANIFEST_SIZE;; esac
        # Exact integer arithmetic in awk up to 2^53; not a device size ceiling.
        [ "${#bytes}" -le 16 ] || abort MANIFEST_SIZE_RANGE
        awk -v n="$bytes" 'BEGIN {exit !(n < 9007199254740992)}' || abort MANIFEST_SIZE_RANGE
        case "$digest" in *[!a-f0-9]*) abort MANIFEST_HASH;; esac
        [ "${#digest}" -eq 64 ] && [ -z "$extra" ] || abort MANIFEST_FIELDS
        image_count=$((image_count + 1))
    done < "$manifest"
    for required in system vendor product dtb dtbo boot; do
        case "$seen" in *" $required "*) ;; *) abort MANIFEST_REQUIRED;; esac
    done
    # Boot is written last. Reject a reordered manifest rather than infer intent.
    [ "$(tail -n 1 "$manifest" | awk '{print $1}')" = boot ] || abort MANIFEST_BOOT_ORDER
}
mount_table() { cat /proc/mounts; }
# Recovery often keeps system/vendor/product mounted. Unmounting destroys nothing;
# the guard below still refuses to write if a target stays mounted.
release_targets()
{
    while read -r name bytes digest extra; do
        wanted=$(readlink -f "$device_base/$name") || continue
        # Newest mounts first, so stacked/bind mounts are released in order.
        mount_table | awk '{a[NR] = $1 " " $2} END {for (i = NR; i > 0; i--) print a[i]}' |
        while read -r source point; do
            case "$source" in /*) ;; *) continue ;; esac
            resolved=$(readlink -f "$source") || continue
            [ "$resolved" = "$wanted" ] || continue
            ui "Unmounting $name ($point)"
            umount "$point" >> "$log" 2>&1 || ui "Could not unmount $point"
        done
    done < "$manifest"
}
# Show WHY the read-only guard refused, not only an error code.
report_guard()
{
    [ -f "$stage/layout.log" ] || return 0
    awk '/^ERR_/' "$stage/layout.log" | while read -r line; do ui "$line"; done
}
check_staging_space()
{
    available=$(df -Pk "$stage" | awk 'NR==2 {printf "%.0f", $4 * 1024}')
    case "$available" in ''|*[!0-9]*) abort STAGING_SPACE_READ;; esac
    needed=$(awk '{total += $2} END {printf "%.0f", total + 67108864}' "$manifest")
    awk -v free="$available" -v need="$needed" 'BEGIN {exit !(free >= need)}' || abort "STAGING_SPACE_SMALL /data free_bytes=$available needed_bytes=$needed (free space; old /data/local/tmp/xnova-stage.* folders count)"
}
check_targets()
(
    # The existing read-only guard checks ALL capacities/mounts before any write.
    PARTITION_CHECK_LOG="$stage/layout.log" sh "$guard" "$device_base" >> "$log" 2>&1 || { report_guard; abort TARGET_GUARD; }
    resolved_seen=' '
    while read -r name bytes digest extra; do
        device=$(readlink -f "$device_base/$name") || abort TARGET_RESOLVE
        [ -b "$device" ] || abort TARGET_NOT_BLOCK
        case "$resolved_seen" in *" $device "*) abort TARGET_ALIAS_COLLISION;; esac
        resolved_seen="$resolved_seen$device "
    done < "$manifest"
)
stage_images()
{
    total_bytes=$(awk '{t += $2} END {printf "%.0f", t}' "$manifest")
    done_bytes=0
    show_progress 0
    ui "Conferindo arquivos..."
    while read -r name bytes digest extra; do
        printf 'Checking %s\n' "$name" >> "$log"
        timeout 1800 unzip -p "$zip" "images/$name.img" > "$stage/$name.partial" 2>> "$log" || abort STAGE_EXTRACT
        actual=$(stat -c %s "$stage/$name.partial") || abort STAGE_STAT
        [ "$actual" = "$bytes" ] || abort STAGE_SIZE
        actual_hash=$(sha256sum "$stage/$name.partial") || abort STAGE_HASH_READ
        [ "${actual_hash%% *}" = "$digest" ] || abort STAGE_HASH_MISMATCH
        mv "$stage/$name.partial" "$stage/$name.img" || abort STAGE_RENAME
        done_bytes=$(awk -v a="$done_bytes" -v b="$bytes" 'BEGIN {printf "%.0f", a+b}')
        show_progress "$(percent 0 40 "$done_bytes")"
    done < "$manifest"
}
write_one()
{
    name=$1; bytes=$2; digest=$3
    target="$device_base/$name"
    blocks=$(awk -v n="$bytes" 'BEGIN {printf "%.0f", int((n + 1048575)/1048576)}')
    # Chunk offsets must fit recovery shell integer arithmetic.
    awk -v n="$blocks" 'BEGIN {exit !(n <= 2147483647)}' || abort WRITE_OFFSET_RANGE
    done_blocks=0
    while [ "$done_blocks" -lt "$blocks" ]; do
        remaining=$((blocks - done_blocks))
        chunk=32
        [ "$remaining" -ge 32 ] || chunk=$remaining
        printf 'Writing %s: chunk from MiB block %s (timeout 180s)\n' "$name" "$done_blocks" >> "$log"
        if timeout 180 dd if="$stage/$name.img" of="$target" bs=1048576 count="$chunk" skip="$done_blocks" seek="$done_blocks" conv=notrunc,fsync >> "$log" 2>&1; then
            :
        else
            code=$?
            abort "WRITE_CHUNK partition=$name exit=$code (124 means timeout)"
        fi
        done_blocks=$((done_blocks + chunk))
        printf '%s: completed %s/%s MiB blocks\n' "$name" "$done_blocks" "$blocks" >> "$log"
        partial=$(awk -v d="$done_bytes" -v n="$bytes" -v p="$done_blocks" -v t="$blocks" 'BEGIN {if (p>t) p=t; printf "%.0f", d + 0.9*n*p/t}')
        show_progress "$(percent 40 60 "$partial")"
    done
    printf 'Readback verification: %s\n' "$name" >> "$log"
    actual_hash=$(timeout 900 head -c "$bytes" "$target" | sha256sum) || abort READBACK_IO
    [ "${actual_hash%% *}" = "$digest" ] || abort READBACK_HASH_MISMATCH
    printf 'Verified on target: %s\n' "$name" >> "$log"
    done_bytes=$(awk -v a="$done_bytes" -v b="$bytes" 'BEGIN {printf "%.0f", a+b}')
    show_progress "$(percent 40 60 "$done_bytes")"
}
write_images()
{
    image_index=0
    done_bytes=0
    while read -r name bytes digest extra; do
        # Recheck mounts/capacity immediately before each partition write.
        check_targets || abort TARGET_RECHECK
        image_index=$((image_index + 1))
        ui "Instalando $name..."
        write_one "$name" "$bytes" "$digest"
    done < "$manifest"
    sync || abort SYNC
}
