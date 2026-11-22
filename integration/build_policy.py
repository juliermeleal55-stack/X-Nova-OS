# SPDX-License-Identifier: GPL-3.0-or-later
"""Strict transformations of the pinned Artisan scripts; refuse schema drift."""
import os
from pathlib import Path
import re
from integration.debloat import load_profile, render_profile
from integration.targets import TARGETS


def once(text, old, new):
    if text.count(old) != 1:
        raise ValueError(f'Unexpected pinned build anchor: {old[:90]}')
    return text.replace(old, new)


def bound_workers(text):
    append = 'BEYOUD_PIDS+=("$!")'
    if not text.count(append):
        raise ValueError('No tracked worker loops')
    barrier = '''BEYOUD_PIDS+=("$!")
            if [ "${#BEYOUD_PIDS[@]}" -ge "${BEYOUD_JOBS:-1}" ]; then
                BEYOUD_FAILED=0
                for BEYOUD_PID in "${BEYOUD_PIDS[@]}"; do
                    wait "$BEYOUD_PID" || BEYOUD_FAILED=1
                done
                [ "$BEYOUD_FAILED" -eq 0 ] || exit 1
                BEYOUD_PIDS=()
            fi'''
    return text.replace(append, barrier)


def zip_policy(text):
    # Static S10 partitions do not need all images alive for dynamic group sizing.
    # Convert/compress each image immediately; retain the original dynamic path.
    quality = 'BROTLI_QUALITY=6\n$DEBUG && BROTLI_QUALITY=0\n'
    text = once(text, quality, '')
    marker = 'LOG_STEP_IN "- Building OS partitions"'
    helper = '''BROTLI_QUALITY=6
$DEBUG && BROTLI_QUALITY=0
BEYOUD_COMPRESS_PARTITION()
{
    local f="$1"
    local PARTITION="$(basename "$f" .img)"
    python3 "$SRC_DIR/integration/installer_integrity.py" image "$f" "$OUT_DIR/beyoud-logs/$PARTITION-filesystem-check.json" || return 1
    EVAL "img2sdat -o \\"$TMP_DIR\\" \\"$f\\"" || return 1
    rm -f "$f"
    EVAL "brotli --quality=\\"$BROTLI_QUALITY\\" --output=\\"$TMP_DIR/$PARTITION.new.dat.br\\" \\"$TMP_DIR/$PARTITION.new.dat\\"" || return 1
    python3 "$SRC_DIR/integration/installer_integrity.py" brotli "$TMP_DIR/$PARTITION.new.dat.br" "$OUT_DIR/beyoud-logs/$PARTITION-brotli-check.json" --original "$TMP_DIR/$PARTITION.new.dat" || return 1
    rm -f "$TMP_DIR/$PARTITION.new.dat"
}

'''
    text = once(text, marker, helper + marker)
    anchor = '"$WORK_DIR/$PARTITION" "$WORK_DIR/configs/file_context-$PARTITION" "$WORK_DIR/configs/fs_config-$PARTITION" || exit 1\n        LOG_STEP_OUT'
    text = once(text, anchor, anchor.replace('\n        LOG_STEP_OUT', '''
        if [ "$TARGET_SUPER_PARTITION_SIZE" -eq 0 ]; then
            python3 "$SRC_DIR/integration/package_inputs.py" check-image "$SRC_DIR" "$PARTITION" "$TMP_DIR/$PARTITION.img" || exit 1
            BEYOUD_COMPRESS_PARTITION "$TMP_DIR/$PARTITION.img" || exit 1
        fi
        LOG_STEP_OUT'''))
    text = once(text, 'source \"$SRC_DIR/scripts/utils/build_utils.sh\" || exit 1', 'source \"$SRC_DIR/scripts/utils/build_utils.sh\" || exit 1\npython3 \"$SRC_DIR/integration/package_inputs.py\" verify \"$SRC_DIR\" || exit 1')
    text = once(text, 'cp -a "$SRC_DIR/prebuilts/bootable/deprecated-ota/updater"',
                'python3 "$SRC_DIR/integration/installer_integrity.py" updater "$SRC_DIR" "$OUT_DIR/beyoud-logs/artisan-installer-provenance.json" || exit 1\ncp -a "$SRC_DIR/prebuilts/bootable/deprecated-ota/updater"')
    # Explicit per-partition start/end diagnostics; no changes to block_image_update.
    text = once(text, "            echo    'ui_print(\"Patching system image unconditionally...\");'",
                "            echo    'ui_print(\"ArtisanROM S10: writing system; decompression and write may take several minutes.\");'")
    text = once(text, "            echo    '  abort(\"E1001: Failed to update system image.\");'",
                "            echo    '  abort(\"E1001: Failed to update system image. Save /tmp/recovery.log before reboot.\");'\n            echo    'ui_print(\"ArtisanROM S10: system write completed.\");'")
    # No package code may read deleted firmware trees: compact identifiers are
    # captured and checked against the firmware lock by the staged orchestrator.
    source = '$(GET_PROP "$FW_DIR/$SOURCE_FIRMWARE_PATH/system/system/build.prop" "ro.build.product")'
    vendor = '$(GET_PROP "$FW_DIR/$SOURCE_FIRMWARE_PATH/vendor/build.prop" "ro.product.vendor.device")'
    target = '$(GET_PROP "$FW_DIR/$TARGET_FIRMWARE_PATH/system/system/build.prop" "ro.build.product")'
    target_vendor = '$(GET_PROP "$FW_DIR/$TARGET_FIRMWARE_PATH/vendor/build.prop" "ro.product.vendor.device")'
    for old, key in [(source, 'source_product'), (vendor, 'source_vendor'), (target, 'target_product'), (target_vendor, 'target_vendor')]:
        new = '$(python3 "$SRC_DIR/integration/package_inputs.py" get "$SRC_DIR" ' + key + ')'
        text = once(text, old, new)
    # Check physical capacity on the PHONE, not a fixed build ceiling, before writes.
    text = once(text, 'LOG "- Generating updater-script"\nGENERATE_UPDATER_SCRIPT',
                'python3 "$SRC_DIR/integration/package_inputs.py" layout-check "$SRC_DIR" "$TMP_DIR/partition-layout-check.sh" || exit 1\nLOG "- Generating updater-script"\nGENERATE_UPDATER_SCRIPT')
    text = once(text, '        PRINT_HEADER\n', '''        PRINT_HEADER
        echo 'ui_print("ArtisanROM S10: preparing static partitions (no formatting/repartition).");'
        # Recovery owns volume aliases and already unmounts System before OTA.
        # An unknown alias passed to Edify unmount() is fatal on this updater.
        # Keep the read-only block-device mount guard below, not blind unmounts.
        echo 'package_extract_file("partition-layout-check.sh", "/tmp/partition-layout-check.sh") || abort("Cannot extract partition layout check.");'
        echo 'run_program("/sbin/sh", "/tmp/partition-layout-check.sh", "'"$TARGET_BOOT_DEVICE_PATH"'") == 0 || abort("Partition verification failed. See /tmp/partition-layout-check.log and recovery.log for partition, path and actual/required bytes. No automatic repartition performed.");'
''')
    return text


def stream_lz4(text):
    start = '        EVAL "tar xf \\"$TAR\\" -C \\"$FW_DIR/${MODEL}_${CSC}\\" \\"$FILE.lz4\\"" || return 1'
    end = '        EVAL "lz4 -d --rm \\"$FW_DIR/${MODEL}_${CSC}/$FILE.lz4\\" \\"$FW_DIR/${MODEL}_${CSC}/$FILE\\"" || return 1'
    text = once(text, start, '''        # Stream the compressed member: do not retain a second .lz4 copy.
        if ! (set -o pipefail
            tar -xOf "$TAR" "$FILE.lz4" | lz4 -d -c > "$FW_DIR/${MODEL}_${CSC}/$FILE.beyoud-partial"
        ); then
            rm -f "$FW_DIR/${MODEL}_${CSC}/$FILE.beyoud-partial"
            return 1
        fi''')
    return once(text, end, '''        [ -s "$FW_DIR/${MODEL}_${CSC}/$FILE.beyoud-partial" ] || return 1
        mv -f "$FW_DIR/${MODEL}_${CSC}/$FILE.beyoud-partial" "$FW_DIR/${MODEL}_${CSC}/$FILE" || return 1''')


def partition_policy(text):
    begin = '    local PARTITION\n    for f in $FILES; do\n'
    finish = '\n    LOG_STEP_OUT\n}\n\nGET_IMAGE_FILE_SYSTEM()'
    if text.count(begin) != 1 or text.count(finish) != 1:
        raise ValueError('Unexpected OS extraction loop')
    a, b = text.index(begin), text.index(finish)
    loop = text[a:b]
    head = '    local PARTITION\n    for f in $FILES; do\n'
    if not loop.endswith('    done\n'):
        raise ValueError('Unexpected OS extraction loop ending')
    body = loop[len(head):-len('    done\n')]
    body = once(body, '[ -f "$FW_DIR/${MODEL}_${CSC}/$f" ] || continue', '[ -f "$FW_DIR/${MODEL}_${CSC}/$f" ] || return 0')
    function = '''BEYOUD_UNPACK_PARTITION()
{
    local f="$1"
    local PARTITION
''' + body + '}\n\n'
    text = text[:a] + '    for f in $FILES; do\n        BEYOUD_UNPACK_PARTITION "$f" || exit 1\n    done\n' + text[b:]
    text = once(text, 'EXTRACT_OS_PARTITIONS()\n', function + 'EXTRACT_OS_PARTITIONS()\n')
    text = once(text, '    LOG_STEP_IN \"- Extracting OS partitions\"', '    local BEYOUD_SUPER_PARTITIONS=\"\"\n    LOG_STEP_IN \"- Extracting OS partitions\"')
    # Keep metadata and all partitions, but unpack and release each child image
    # before lpunpack produces the next one. Never punch the shared super image.
    anchor = '        for p in $(grep "partition_list"'
    text = once(text, anchor, '        BEYOUD_SUPER_PARTITIONS="$(grep "partition_list" "$FW_DIR/${MODEL}_${CSC}/os_partitions_metadata.txt" | cut -d "=" -f 2 -s)"\n' + anchor)
    end = '            fi\n        done\n\n        rm -f "$FW_DIR/${MODEL}_${CSC}/super.img"'
    text = once(text, end, '            fi\n            BEYOUD_UNPACK_PARTITION "${p}.img" || exit 1\n        done\n\n        rm -f "$FW_DIR/${MODEL}_${CSC}/super.img"')
    anchor = '    for f in $FILES; do\n        [ -f "$FW_DIR/${MODEL}_${CSC}/$f" ] && continue'
    text = once(text, anchor, '''    for f in $FILES; do
        case " ${BEYOUD_SUPER_PARTITIONS:-} " in *" ${f%.img} "*) continue ;; esac
        [ -f "$FW_DIR/${MODEL}_${CSC}/$f" ] && continue''')
    return text


def debloat_workers(text):
    pattern = r'\[ "\$(?P<name>[A-Z_]+_DEBLOAT)" \] && (?P<command>xargs[^\n]*\n[^\n]*\n[ \t]*<<< "\$(?P=name)")'
    def replacement(match):
        command = match['command'].replace('$(nproc)', '${BEYOUD_JOBS:-1}')
        return f'if [ -n "${match["name"]}" ]; then\n    {command} || exit 1\nfi'
    result, count = re.subn(pattern, replacement, text)
    if count != 7:
        raise ValueError('Unexpected seven-partition debloat worker schema')
    return result.rstrip() + '\nreturn 0\n'


def apply(workspace, output_format=None, codename=None):
    """Patch the pinned Artisan build for the selected package and target format."""
    if codename is None:
        codename = os.environ.get('TARGET_CODENAME')
    if codename not in TARGETS:
        raise ValueError('Unknown or unapproved target for build debloat policy')
    output_format = output_format or os.environ.get('BEYOUD_OUTPUT_FORMAT', 'twrp-zip')
    if output_format not in {'twrp-zip', 'artisan-ota'}:
        raise ValueError(f'Unsupported ROM output format: {output_format}')
    make = workspace / 'scripts/make_rom.sh'
    legacy_zip_file = workspace / 'scripts/internal/build_flashable_zip.sh'
    fw_utils = workspace / 'scripts/utils/firmware_utils.sh'
    extract = workspace / 'scripts/extract_fw.sh'
    # Validate all transforms before writing any scripts.
    make_text = bound_workers(make.read_text())
    cleanup = 'if [ -n "$GITHUB_ACTIONS" ]; then\n    bash "$SRC_DIR/scripts/cleanup.sh" fw kernel\nfi\n\n'
    make_text = once(make_text, cleanup, '')
    outputs = {make: make_text,
               fw_utils: stream_lz4(fw_utils.read_text()), extract: partition_policy(extract.read_text())}
    if output_format == 'artisan-ota':
        # Restore Artisan's historical TWRP OTA payload (.new.dat.br +
        # transfer.list), with current fs/Brotli/updater and mount-safety checks.
        outputs[legacy_zip_file] = zip_policy(legacy_zip_file.read_text())
    config = workspace / 'scripts/internal/gen_config_file.sh'
    outputs[config] = once(config.read_text(), 'GET_BUILD_VAR "ROM_BUILD_TIMESTAMP" "$(date +%s)"',
                           'GET_BUILD_VAR "ROM_BUILD_TIMESTAMP" "${BEYOUD_BUILD_TIMESTAMP:-$(date +%s)}"')
    # Bound the pinned host scripts' explicit nproc parallelism too. Third-party
    # nested build systems remain separately audited rather than silently edited.
    for path in list((workspace / 'scripts').rglob('*.sh')) + [workspace / 'external/make.sh']:
        if path.is_file() and (path != legacy_zip_file or output_format == 'artisan-ota'):
            content = outputs.get(path, path.read_text())
            outputs[path] = content.replace('$(nproc --all)', '${BEYOUD_JOBS:-1}').replace('$(nproc)', '${BEYOUD_JOBS:-1}')
    module_utils = workspace / 'scripts/utils/module_utils.sh'
    module_utils_anchor = 'source "$SRC_DIR/scripts/utils/smali_utils.sh"\n'
    if module_utils.is_symlink() or not module_utils.is_file():
        raise ValueError('Pinned module utility file is missing/unsafe')
    module_utils_text = outputs.get(module_utils, module_utils.read_text())
    delete_helper = workspace / 'integration/debloat_delete.sh'
    if delete_helper.is_symlink() or not delete_helper.is_file():
        raise ValueError('Safe debloat deletion helper is missing/unsafe')
    delete_source = 'source "$SRC_DIR/integration/debloat_delete.sh"\n'
    outputs[module_utils] = once(module_utils_text, module_utils_anchor,
                                 module_utils_anchor + delete_source)
    debloat = workspace / 'unica/patches/debloat/customize.sh'
    anchor = 'ODM_DEBLOAT="$(sed'
    command = ('python3 "$SRC_DIR/integration/debloat.py" "$OUT_DIR/beyoud-logs/debloat-plan.json" '
               '--workspace "$SRC_DIR" --work-dir "$WORK_DIR" --target-codename "$TARGET_CODENAME"')
    for partition in ('ODM', 'PRODUCT', 'SYSTEM', 'SYSTEM_EXT', 'VENDOR', 'PRISM', 'OPTICS'):
        command += f' "${{{partition}_DEBLOAT:-}}"'
    outputs[debloat] = debloat_workers(once(debloat.read_text(), anchor, command + ' || exit 1\n\n' + anchor))
    target_config = workspace / 'target' / codename / 'config.sh'
    if target_config.is_symlink() or not target_config.is_file():
        raise ValueError('Target config required for debloat policy')
    target_config_text = target_config.read_text()
    target_model = TARGETS[codename]['model']
    if (f'TARGET_CODENAME="{codename}"' not in target_config_text
            or not re.search(r'^TARGET_ASSERT_MODEL=\([^\n]*"' + re.escape(target_model) + r'"',
                             target_config_text, re.MULTILINE)):
        raise ValueError('Debloat policy differs from the selected target config')
    if codename == 'beyond2lte':
        staged_profile = workspace / 'integration/debloat_profiles/beyond2lte.json'
        source_profile = Path(__file__).resolve().parents[1] / 'integration/debloat_profiles/beyond2lte.json'
        if staged_profile.is_symlink():
            raise ValueError('Staged beyond2lte debloat profile is a symlink')
        load_profile('beyond2lte', staged_profile if staged_profile.exists() else source_profile)
        profile_data = source_profile.read_bytes()
        if staged_profile.exists():
            if staged_profile.is_symlink() or not staged_profile.is_file():
                raise ValueError('Staged beyond2lte debloat profile is unsafe')
            if staged_profile.read_bytes() != profile_data:
                raise ValueError('Staged beyond2lte debloat profile differs from the reviewed source')
        else:
            staged_profile.parent.mkdir(parents=True, exist_ok=True)
            staged_profile.write_bytes(profile_data)
        profile = load_profile('beyond2lte', staged_profile)
        reference_source = Path(__file__).resolve().parents[1] / profile['source_reference']
        staged_reference = workspace / profile['source_reference']
        if reference_source.is_symlink() or not reference_source.is_file():
            raise ValueError('Pinned Artisan debloat reference is missing/unsafe')
        for ancestor in reversed(staged_reference.parents):
            if ancestor == workspace:
                continue
            if ancestor.exists() or ancestor.is_symlink():
                if ancestor.is_symlink() or not ancestor.is_dir():
                    raise ValueError('Staged Artisan debloat reference directory is unsafe')
        staged_reference.parent.mkdir(parents=True, exist_ok=True)
        if staged_reference.is_symlink():
            raise ValueError('Staged Artisan debloat reference is a symlink')
        if staged_reference.exists():
            if not staged_reference.is_file() or staged_reference.read_bytes() != reference_source.read_bytes():
                raise ValueError('Staged Artisan debloat reference differs from its pinned source')
        else:
            staged_reference.write_bytes(reference_source.read_bytes())
        target_root = workspace / 'target'
        target_dir = target_root / 'beyond2lte'
        recipe = target_dir / 'debloat.sh'
        if any(path.is_symlink() or not path.is_dir() for path in (target_root, target_dir)):
            raise ValueError('Missing/unsafe beyond2lte target directory for debloat recipe')
        if recipe.exists() or recipe.is_symlink():
            if recipe.is_symlink() or not recipe.is_file() or recipe.read_text() != render_profile(profile):
                raise ValueError('Refusing to overwrite an existing beyond2lte debloat recipe')
        else:
            recipe.write_text(render_profile(profile), encoding='utf-8')
    elif codename == 'beyond1lte':
        target_recipe = workspace / 'target/beyond2lte/debloat.sh'
        if target_recipe.exists() or target_recipe.is_symlink():
            raise ValueError('Refusing cross-target target-specific debloat recipe bleed')
    for path, content in outputs.items():
        path.write_text(content)
