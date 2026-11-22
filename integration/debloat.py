#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Validate and inventory the effective donor/platform/device debloat plan."""
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import sys

ROOT = Path(__file__).resolve().parents[1]
PARTITIONS = ('odm', 'product', 'system', 'system_ext', 'vendor', 'prism', 'optics')
TARGET_MODELS = {'beyond1lte': 'SM-G973F', 'beyond2lte': 'SM-G975F'}
PROFILE_PATHS = {'beyond2lte': ROOT / 'integration/debloat_profiles/beyond2lte.json'}
PROFILE_COMPONENT = re.compile(r'[A-Za-z0-9_.+@-]+\Z')
PROTECTED = {
    'system': ('system/bin/init', 'system/bin/app_process', 'system/bin/app_process32',
               'system/bin/app_process64', 'system/bin/servicemanager', 'system/bin/hwservicemanager',
               'system/bin/surfaceflinger', 'system/bin/vold', 'system/bin/netd', 'system/bin/keystore2',
               'system/etc/init/hw', 'system/etc/init/init.rc',
               'system/etc/init/servicemanager.rc', 'system/etc/init/hwservicemanager.rc',
               'system/etc/init/surfaceflinger.rc', 'system/etc/init/vold.rc',
               'system/etc/init/netd.rc', 'system/framework/framework.jar',
               'system/framework/services.jar', 'system/priv-app/SystemUI',
               'system/priv-app/SecSettings', 'system/priv-app/TelephonyProvider',
               'system/priv-app/TeleService'),
    'product': ('priv-app/SystemUI', 'priv-app/TelephonyProvider', 'priv-app/TeleService'),
    'system_ext': ('priv-app/SystemUI',),
    'vendor': ('etc/selinux', 'build.prop', 'bin/hw'),
}


def _safe_entry(partition, entry):
    if (not isinstance(entry, str) or not entry or entry.startswith('/')
            or any(part in ('', '.', '..') for part in entry.split('/'))
            or any(char in entry for char in '*?[]$`\\\0') or str(PurePosixPath(entry)) != entry):
        raise ValueError(f'Unsafe debloat path: {partition}/{entry}')


def _check_overlap(entries, partition):
    ordered = sorted(entries)
    for index, parent in enumerate(ordered):
        if any(child.startswith(parent + '/') for child in ordered[index + 1:]):
            raise ValueError(f'Overlapping debloat paths: {partition}/{parent}')


def _check_protected(partition, entries, message='Boot-critical debloat deletion requires review'):
    for entry in entries:
        for protected in PROTECTED.get(partition, ()):
            if entry == protected or protected.startswith(entry + '/') or entry.startswith(protected + '/'):
                raise ValueError(f'{message}: {partition}/{entry}')


def plan(values):
    if len(values) != len(PARTITIONS):
        raise ValueError('Expected all partition debloat lists')
    result = {}
    for partition, value in zip(PARTITIONS, values):
        entries = sorted(set(line.strip() for line in value.splitlines() if line.strip()))
        for entry in entries:
            _safe_entry(partition, entry)
        _check_overlap(entries, partition)
        _check_protected(partition, entries)
        result[partition] = entries
    return result


def validate_profile(profile):
    """Validate a target-scoped optional-app profile before rendering shell."""
    if (not isinstance(profile, dict) or profile.get('schema_version') != 1
            or profile.get('target_model') != 'SM-G975F'
            or profile.get('target_codename') != 'beyond2lte'
            or profile.get('profile') != 'optional-apps-and-telemetry'):
        raise ValueError('Debloat profile must be scoped to the SM-G975F/beyond2lte candidate')
    policy = profile.get('policy')
    entries = profile.get('entries')
    if not isinstance(policy, str) or not policy.strip() or not isinstance(entries, list):
        raise ValueError('Debloat profile requires a scope policy and explicit entries')
    authorization = profile.get('authorization_basis')
    if not isinstance(authorization, str) or not authorization.strip() or profile.get('requires_build_inventory') is not True:
        raise ValueError('Debloat profile must document its authorization basis and require target-work-tree inventory')
    source_reference = profile.get('source_reference')
    if source_reference != 'reference/cross-audit/artisan_current/unica/debloat.sh':
        raise ValueError('Target-specific debloat profile must use the retained Artisan reference list')
    source_path = ROOT / source_reference
    if source_path.is_symlink() or not source_path.is_file():
        raise ValueError('Retained Artisan debloat reference is missing/unsafe')
    source_text = source_path.read_text(encoding='utf-8')
    source_entries = {partition: set() for partition in PARTITIONS}
    newline = chr(10)
    assignment = re.compile(r'(?m)^([A-Z_]+)_DEBLOAT\+="[ \t]*$')
    for match in assignment.finditer(source_text):
        partition = match.group(1).lower()
        if partition not in source_entries:
            continue
        start = match.end()
        if source_text.startswith(newline, start):
            start += 1
        finish = source_text.find(newline + '"', start)
        if finish < 0:
            raise ValueError(f'Malformed retained debloat list for {partition}')
        source_entries[partition].update(
            line.strip() for line in source_text[start:finish].splitlines()
            if line.strip() and not line.lstrip().startswith('#')
        )
    values = {partition: [] for partition in PARTITIONS}
    seen = set()
    for item in entries:
        if not isinstance(item, dict):
            raise ValueError('Malformed target-specific debloat profile entry')
        partition = item.get('partition')
        path = item.get('path')
        category = item.get('category')
        reason = item.get('reason')
        if partition not in values or not isinstance(path, str) or not isinstance(category, str) or not isinstance(reason, str):
            raise ValueError('Target-specific debloat entry is missing a partition, path, category or reason')
        if (not category.strip() or not reason.strip()
                or any(char in category + reason for char in '\r\0')
                or '\n' in category):
            raise ValueError(f'Invalid rationale for target-specific debloat path: {path}')
        if any(not PROFILE_COMPONENT.fullmatch(part) for part in path.split('/')):
            raise ValueError(f'Unsafe target-specific debloat path: {partition}/{path}')
        _safe_entry(partition, path)
        if path not in source_entries[partition]:
            raise ValueError(f'Target debloat path lacks retained Artisan reference evidence: {partition}/{path}')
        key = (partition, path)
        if key in seen:
            raise ValueError(f'Duplicate target-specific debloat path: {partition}/{path}')
        seen.add(key)
        values[partition].append(path)
    normalized = plan(['\n'.join(values[partition]) for partition in PARTITIONS])
    for partition, partition_entries in normalized.items():
        _check_protected(partition, partition_entries, 'Target profile overlaps boot-critical path')
    if sum(len(items) for items in normalized.values()) != len(entries):
        raise ValueError('Target-specific debloat profile contains duplicate paths')
    return normalized


def load_profile(codename='beyond2lte', path=None):
    if codename not in PROFILE_PATHS:
        raise ValueError(f'No additional debloat profile is approved for {codename}')
    source = Path(path) if path is not None else PROFILE_PATHS[codename]
    if source.is_symlink() or not source.is_file():
        raise ValueError('Target-specific debloat profile is missing/unsafe')
    profile = json.loads(source.read_text(encoding='utf-8'))
    validate_profile(profile)
    return profile


def render_profile(profile):
    """Render an approved JSON profile as UN1CA's sourced shell-list format."""
    normalized = validate_profile(profile)
    by_partition_category = {partition: {} for partition in PARTITIONS}
    for item in profile['entries']:
        by_partition_category[item['partition']].setdefault(item['category'], []).append(item['path'])
    lines = [
        '# Generated from integration/debloat_profiles/beyond2lte.json; do not edit in the workspace.',
        '# Optional consumer apps, factory utilities and telemetry only. Core device services are preserved.',
        '',
    ]
    for partition in PARTITIONS:
        variable = partition.upper() + '_DEBLOAT'
        for category, paths in sorted(by_partition_category[partition].items()):
            if not paths:
                continue
            lines.append(f'# {category}')
            lines.append(f'{variable}+=\"')
            lines.extend(sorted(paths))
            lines.extend(('\"', ''))
    if not any(normalized.values()):
        raise ValueError('Target-specific debloat profile has no effective entries')
    return '\n'.join(lines).rstrip() + '\n'


def _entry_bytes(path):
    """Estimate removable bytes without ever following symlinks."""
    if path.is_symlink():
        return path.lstat().st_size
    if path.is_file():
        return path.stat().st_size
    if not path.is_dir():
        return 0
    total = 0
    for current, directories, files in os.walk(path, followlinks=False):
        current_path = Path(current)
        retained_directories = []
        for name in directories:
            child = current_path / name
            if child.is_symlink():
                total += child.lstat().st_size
            else:
                retained_directories.append(name)
        directories[:] = retained_directories
        for name in files:
            child = current_path / name
            try:
                metadata = child.lstat()
            except FileNotFoundError:
                continue
            if stat.S_ISREG(metadata.st_mode) or stat.S_ISLNK(metadata.st_mode):
                total += metadata.st_size
    return total


def inventory(work_dir, partitions):
    """Estimate present/missing paths and reclaimable bytes in one exact work tree."""
    work_dir = Path(work_dir)
    if work_dir.is_symlink() or not work_dir.is_dir():
        raise ValueError('Debloat work directory is missing/unsafe')
    work_dir = work_dir.resolve(strict=True)
    details = {}
    total_present = 0
    total_missing = 0
    total_bytes = 0
    for partition in PARTITIONS:
        root = work_dir / partition
        if root.is_symlink():
            raise ValueError(f'Debloat partition root is a symlink: {partition}')
        root_exists = root.is_dir()
        if root_exists:
            root = root.resolve(strict=True)
            if not root.is_relative_to(work_dir):
                raise ValueError(f'Debloat partition root escaped work directory: {partition}')
        present = []
        missing = []
        bytes_estimate = 0
        for entry in partitions[partition]:
            relative = PurePosixPath(entry)
            candidate = root if root_exists else work_dir / partition
            for component in relative.parts[:-1]:
                candidate = candidate / component
                if candidate.is_symlink():
                    raise ValueError(f'Debloat path traverses a symlink: {partition}/{entry}')
            candidate = candidate / relative.parts[-1]
            if candidate.is_symlink() or candidate.exists():
                size = _entry_bytes(candidate)
                present.append({'path': entry, 'bytes': size})
                bytes_estimate += size
            else:
                missing.append(entry)
        details[partition] = {
            'planned_entries': len(partitions[partition]),
            'present_entries': len(present),
            'missing_entries': len(missing),
            'estimated_bytes': bytes_estimate,
            'present': present,
            'missing': missing,
        }
        total_present += len(present)
        total_missing += len(missing)
        total_bytes += bytes_estimate
    return {
        'planned_entries': total_present + total_missing,
        'present_entries': total_present,
        'missing_entries': total_missing,
        'estimated_bytes_reclaimed': total_bytes,
        'partitions': details,
    }


def validate_workspace_target(workspace, work_dir, codename):
    if codename not in TARGET_MODELS:
        raise ValueError('Debloat audit target is not an approved S10 codename')
    workspace = Path(workspace)
    if workspace.is_symlink() or not workspace.is_dir():
        raise ValueError('Debloat audit workspace is missing/unsafe')
    workspace = workspace.resolve(strict=True)
    marker_path = workspace / 'BEYOUD-WORKSPACE.json'
    if marker_path.is_symlink() or not marker_path.is_file():
        raise ValueError('Debloat audit workspace marker is missing/unsafe')
    marker = json.loads(marker_path.read_text(encoding='utf-8'))
    if marker.get('codename') != codename or marker.get('target') != TARGET_MODELS[codename]:
        raise ValueError('Debloat audit target differs from the exact workspace model')
    if codename == 'beyond2lte':
        policy = marker.get('debloat_policy')
        if (not isinstance(policy, dict)
                or policy.get('status') != 'target-scoped-optional-apps-and-telemetry-profile'
                or policy.get('target_model') != TARGET_MODELS[codename]
                or policy.get('target_codename') != codename
                or policy.get('profile') != 'integration/debloat_profiles/beyond2lte.json'
                or policy.get('source_reference') != 'reference/cross-audit/artisan_current/unica/debloat.sh'):
            raise ValueError('Workspace marker does not authorize this exact target-scoped debloat policy')
        staged_profile = workspace / policy['profile']
        staged_reference = workspace / policy['source_reference']
        if (staged_profile.is_symlink() or not staged_profile.is_file()
                or hashlib.sha256(staged_profile.read_bytes()).hexdigest() != policy.get('profile_sha256')):
            raise ValueError('Staged target debloat profile differs from the workspace marker')
        if (staged_reference.is_symlink() or not staged_reference.is_file()
                or hashlib.sha256(staged_reference.read_bytes()).hexdigest() != policy.get('source_reference_sha256')):
            raise ValueError('Staged Artisan debloat evidence differs from the workspace marker')
    requested_work = Path(work_dir)
    if requested_work.is_symlink() or not requested_work.is_dir():
        raise ValueError('Debloat work tree is missing/unsafe')
    expected_work = workspace / 'out/target' / codename / 'work_dir'
    if expected_work.is_symlink() or not expected_work.is_dir():
        raise ValueError('Expected target debloat work tree is missing/unsafe')
    if requested_work.resolve(strict=True) != expected_work.resolve(strict=True):
        raise ValueError('Debloat work directory does not match the selected target workspace')
    return TARGET_MODELS[codename]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('destination', type=Path)
    parser.add_argument('--workspace', required=True, type=Path)
    parser.add_argument('--work-dir', required=True, type=Path)
    parser.add_argument('--target-codename', required=True)
    parser.add_argument('partition_lists', nargs=len(PARTITIONS))
    args = parser.parse_args(argv)
    try:
        model = validate_workspace_target(args.workspace, args.work_dir, args.target_codename)
        base_plan = plan(args.partition_lists)
        effective = {partition: list(entries) for partition, entries in base_plan.items()}
        target_profile = {partition: [] for partition in PARTITIONS}
        if args.target_codename == 'beyond2lte':
            profile = load_profile('beyond2lte', Path(args.workspace) / 'integration/debloat_profiles/beyond2lte.json')
            target_profile = validate_profile(profile)
            for partition, entries in target_profile.items():
                effective[partition] = sorted(set(effective[partition]) | set(entries))
                _check_overlap(effective[partition], partition)
                _check_protected(partition, effective[partition])
            rendered_recipe = render_profile(profile)
            recipe_path = Path(args.workspace) / 'target/beyond2lte/debloat.sh'
            if (recipe_path.is_symlink() or not recipe_path.is_file()
                    or recipe_path.read_text(encoding='utf-8') != rendered_recipe):
                raise ValueError('Target-specific debloat shell recipe is missing or differs from approved profile')
        actual = inventory(args.work_dir, effective)
        profile_inventory = inventory(args.work_dir, target_profile) if any(target_profile.values()) else None
        report = {
            'schema_version': 2,
            'target_model': model,
            'target_codename': args.target_codename,
            'base_partitions': base_plan,
            'target_profile': target_profile,
            'target_profile_inventory': profile_inventory,
            'partitions': effective,
            'inventory': actual,
        }
        if args.destination.is_symlink():
            raise ValueError('Debloat report destination is a symlink')
        args.destination.parent.mkdir(parents=True, exist_ok=True)
        args.destination.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(f'Debloat blocked: {exc}', file=sys.stderr)
        return 1
    print(
        f'Debloat plan checked: {actual["planned_entries"]} effective paths; '
        f'{actual["present_entries"]} present; '
        f'estimated {actual["estimated_bytes_reclaimed"]} bytes before image creation; '
        f'{args.destination}',
        flush=True,
    )
    if profile_inventory is not None:
        profile_summary = (
            f'{profile_inventory["present_entries"]}/{profile_inventory["planned_entries"]} '
            f'target-profile paths present; estimated '
            f'{profile_inventory["estimated_bytes_reclaimed"]} bytes before image creation'
        )
        print(f'Target-specific debloat inventory: {profile_summary}', flush=True)
        if os.environ.get('GITHUB_ACTIONS') == 'true':
            print(f'::notice title=SM-G975F-Debloat-Inventory::{profile_summary}')
            for partition, detail in profile_inventory['partitions'].items():
                for item in detail['present']:
                    print(f'::notice title=Debloat-Candidate-Size::{partition}/{item["path"]}: {item["bytes"]} bytes')
                for path in detail['missing']:
                    print(f'::notice title=Debloat-Candidate-Absent::{partition}/{path} is absent from the exact target tree; no bytes removed')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
