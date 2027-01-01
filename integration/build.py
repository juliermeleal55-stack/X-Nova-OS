#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Fail-closed build stages on a persistent Linux filesystem, with resource logs."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import threading
import time
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from integration.targets import from_marker
from integration.patch_inventory import inventory
from integration.patch_preflight import start as start_preflight
from integration.samloader.metadata import configured_firmwares
from integration.firmware_check import inspect as inspect_firmware
from integration.property_contexts import dedupe as dedupe_property_contexts
from integration.package_inputs import atomic_json, image_caps, load as load_package_inputs, retire
from integration.raw_images import PROOF_ROOT as RAW_PROOF_ROOT
from integration.twrp_package import PROOF_ROOT as TWRP_PROOF_ROOT
from integration.twrp_package import OUTPUT_ROOT as TWRP_OUTPUT_ROOT
from integration.twrp_package import verify_workspace as verify_twrp_package
from integration.static_layout import normalize as normalize_static_layout
from integration.targets import TWRP_ROM_TARGETS

STAGES = ('dependencies', 'source', 'target', 'patch', 'retire', 'package')
OUTPUT_FORMATS = {'twrp-zip', 'artisan-ota'}
RESERVE = 2 * 1024**3


def selected_output_format():
    value = os.environ.get('BEYOUD_OUTPUT_FORMAT', 'twrp-zip')
    if value not in OUTPUT_FORMATS:
        raise ValueError(f'Unsupported ROM output format: {value}')
    return value


def validate_output_target(output_format, codename, model):
    if output_format not in OUTPUT_FORMATS:
        raise ValueError(f'Unsupported ROM output format: {output_format}')
    if output_format == 'twrp-zip' and (codename, model) not in TWRP_ROM_TARGETS:
        raise ValueError('RAW-image TWRP ZIP output is limited to SM-G973F/beyond1lte and SM-G975F/beyond2lte')
    if output_format == 'artisan-ota' and (codename, model) not in {
            ('beyond1lte', 'SM-G973F'), ('beyond2lte', 'SM-G975F')}:
        raise ValueError('Artisan OTA output is limited to the explicit Exynos S10/S10+ candidates')


def digest_path(path):
    """Content hash, including symlink text, without traversing Android links."""
    digest = hashlib.sha256()
    if not path.exists() and not path.is_symlink():
        raise ValueError(f'Missing checkpoint output: {path}')
    paths = [path]
    if path.is_dir() and not path.is_symlink():
        paths = [path] + sorted(path.rglob('*'))
    for entry in paths:
        if '__pycache__' in entry.parts or entry.suffix == '.pyc':
            continue
        relative = str(entry.relative_to(path)) if entry != path else '.'
        digest.update(relative.encode() + b'\0')
        if entry.is_symlink():
            digest.update(b'L' + os.fsencode(os.readlink(entry)))
        elif entry.is_file():
            digest.update(b'F')
            with entry.open('rb') as stream:
                for chunk in iter(lambda: stream.read(1024 * 1024), b''):
                    digest.update(chunk)
        elif entry.is_dir():
            digest.update(b'D')
        else:
            raise ValueError(f'Unsupported checkpoint entry: {entry}')
    return digest.hexdigest()


def identity(workspace):
    scopes = ['BEYOUD-WORKSPACE.json', 'buildenv.sh', 'scripts', 'integration', 'manifests',
              'reference', 'platform', 'target', 'unica', 'security', 'prebuilts',
              'out/firmware-lock.json', 'out/config.sh']
    # Missing optional scopes are represented, never silently confused with data.
    entries = {name: digest_path(workspace / name) if (workspace / name).exists() else None for name in scopes}
    entries['partition_layout'] = os.environ.get('BEYOUD_PARTITION_LAYOUT','stock')
    entries['experimental_patch_failures'] = os.environ.get('BEYOUD_EXPERIMENTAL_ALLOW_PATCH_FAILURES') == '1'
    entries['output_format'] = selected_output_format()
    marker = json.loads((workspace / 'BEYOUD-WORKSPACE.json').read_text())
    codename, device = from_marker(marker)
    validate_output_target(entries['output_format'], codename, device['model'])
    if marker.get('output_format') not in (None, entries['output_format']):
        raise ValueError('Workspace output format differs from the requested build format')
    entries['alpha_version'] = os.environ.get('BEYOUD_ALPHA_VERSION')
    entries['github_run_number'] = os.environ.get('GITHUB_RUN_NUMBER')
    entries['github_run_attempt'] = os.environ.get('GITHUB_RUN_ATTEMPT')
    return hashlib.sha256(json.dumps(entries, sort_keys=True).encode()).hexdigest()


def _legacy_package_path(workspace, codename):
    candidates = sorted((workspace / 'out').glob(f'*alpha1*{codename}*.zip'))
    if len(candidates) != 1:
        raise ValueError(f'Expected exactly one Artisan OTA ZIP for {codename}, found {len(candidates)}')
    package = candidates[0]
    if package.is_symlink() or not package.is_file():
        raise ValueError('Artisan OTA package must be a regular file')
    marker = json.loads((workspace / 'BEYOUD-WORKSPACE.json').read_text())
    _, device = from_marker(marker)
    from integration.ota_package import check_package
    inputs = load_package_inputs(workspace)
    check_package(package, device['model'], image_caps(inputs))
    raw_images = workspace / 'out/raw-images' / codename
    if raw_images.exists() or raw_images.is_symlink():
        raise ValueError('Artisan OTA output must not include the Alpha 3.2 RAW image staging bundle')
    return package


def output_proof(workspace, stage, codename):
    out = workspace / 'out'
    paths = {
        'dependencies': [out / 'tools/bin'],
        'source': [out / 'fw' / '_'.join(item.split('/')[:2]) for item in configured_firmwares(out / 'config.sh', 'source')],
        'target': [out / 'fw' / '_'.join(item.split('/')[:2]) for item in configured_firmwares(out / 'config.sh', 'target')] + [out / 'beyoud-firmware-inspection.json'],
        'patch': [out / 'target' / codename / 'work_dir'],
        'retire': [out / 'beyoud-package-inputs.json', out / 'beyoud-fw-retired.json'],
    }
    if stage == 'package':
        if selected_output_format() == 'twrp-zip':
            paths[stage] = [workspace / TWRP_OUTPUT_ROOT / codename,
                            workspace / TWRP_PROOF_ROOT / f'{codename}.json',
                            out / 'raw-images' / codename,
                            workspace / RAW_PROOF_ROOT / f'{codename}.json']
            if len(paths[stage]) != 4:
                raise ValueError('Expected one TWRP ROM ZIP, proof and exact RAW image inputs; use a fresh workspace if ambiguous')
            verify_twrp_package(workspace)
        else:
            paths[stage] = [_legacy_package_path(workspace, codename)]
    paths = paths[stage]
    if stage == 'retire' and ((out / 'fw').exists() or json.loads(paths[1].read_text()).get('status') != 'retired'):
        raise ValueError('Firmware retirement is incomplete')
    if stage == 'patch' and not (paths[0] / '.completed').is_file():
        raise ValueError('Patch stage did not produce .completed')
    if stage == 'dependencies' and (not paths[0].is_dir() or not any(paths[0].iterdir())):
        raise ValueError('No compiled tools')
    proof = {str(path.relative_to(workspace)): digest_path(path) for path in paths}
    if stage == 'dependencies':
        for tool in paths[0].iterdir():
            if tool.is_symlink():
                if not tool.is_file():
                    raise ValueError(f'Dangling/non-file build tool link: {tool}')
                proof[str(tool.relative_to(workspace)) + '::resolved'] = digest_path(tool.resolve())
    return proof


def resources(workspace):
    memory = {}
    info = Path('/proc/meminfo')
    if info.is_file():
        for line in info.read_text().splitlines():
            if line.startswith(('MemTotal:', 'MemAvailable:', 'SwapFree:')):
                key, value, *_ = line.split()
                memory[key.rstrip(':')] = int(value) * 1024
    return dict(time=time.time(), disk_free=shutil.disk_usage(workspace).free, memory=memory)


def environment(workspace, codename, jobs):
    output_format = selected_output_format()
    marker = json.loads((workspace / 'BEYOUD-WORKSPACE.json').read_text())
    marked_codename, device = from_marker(marker)
    if marked_codename != codename:
        raise ValueError('Workspace target changed during environment setup')
    validate_output_target(output_format, codename, device['model'])
    if marker.get('output_format') not in (None, output_format):
        raise ValueError('Workspace output format differs from the requested build format')
    env = dict(os.environ, BEYOUD_JOBS=str(jobs), MAKEFLAGS=f'-j{jobs}',
               CMAKE_BUILD_PARALLEL_LEVEL=str(jobs), CARGO_BUILD_JOBS=str(jobs),
               BEYOUD_OUTPUT_FORMAT=output_format)
    env.setdefault('JAVA_TOOL_OPTIONS', '-Xmx1024m')
    env.pop('GITHUB_ACTIONS', None)  # Never let ambient CI perform early cleanup.
    stamp = workspace / 'out/beyoud-build-timestamp'
    if not stamp.exists():
        stamp.write_text(str(int(time.time())) + '\n')
    value = stamp.read_text().strip()
    if not value.isdigit():
        raise ValueError('Invalid persisted build timestamp')
    env['BEYOUD_BUILD_TIMESTAMP'] = value
    result = subprocess.run(['bash', '-c', 'set -e; source ./buildenv.sh "$1" >&2; env -0',
                             'beyoud', codename], cwd=workspace, env=env, stdout=subprocess.PIPE, check=True)
    resolved = dict(item.split('=', 1) for item in result.stdout.decode().split('\0') if item)
    _, device = from_marker(json.loads((workspace / 'BEYOUD-WORKSPACE.json').read_text()))
    if resolved.get('TARGET_CODENAME') != codename or resolved.get('TARGET_FIRMWARE', '').split('/')[0] != device['model']:
        raise ValueError('Generated target environment does not match workspace model')
    return resolved


def run_command(command, workspace, env, telemetry, reserve=RESERVE, interval=5):
    """Bounded resource sampling; stop the whole subprocess group before ENOSPC."""
    if shutil.disk_usage(workspace).free < reserve:
        raise ValueError('Insufficient disk reserve before stage launch')
    process = subprocess.Popen(command, cwd=workspace, env=env, start_new_session=True)
    stopped = False
    minimum = None
    try:
        while True:
            sample = resources(workspace)
            minimum = sample['disk_free'] if minimum is None else min(minimum, sample['disk_free'])
            telemetry.write(json.dumps(sample) + '\n')
            telemetry.flush()
            if sample['disk_free'] < reserve and process.poll() is None:
                stopped = True
                os.killpg(process.pid, signal.SIGTERM)
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL)
                break
            try:
                process.wait(timeout=interval)
                break
            except subprocess.TimeoutExpired:
                pass
        code = process.wait()
    except BaseException:
        if process.poll() is None:
            os.killpg(process.pid, signal.SIGTERM)
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()
        raise
    if stopped:
        raise ValueError(f'Stopped to preserve the 2 GiB disk reserve; minimum observed free={minimum}')
    if code != 0:
        raise subprocess.CalledProcessError(code, command)
    return minimum


def validate_prior(workspace, stage, source_id, codename):
    state = workspace / 'out/beyoud-stages'
    prior = STAGES[:STAGES.index(stage)]
    records = {}
    for name in prior:
        path = state / f'{name}.json'
        if not path.is_file():
            raise ValueError(f'Run stage {name} first')
        record = json.loads(path.read_text())
        if record.get('status') != 'success' or record.get('identity') != source_id:
            raise ValueError(f'Stage {name} is failed/stale; use matching sources and rerun from that stage')
        records[name] = record
    retired = 'retire' in records
    if retired and records['retire']['outputs'] != output_proof(workspace, 'retire', codename):
        raise ValueError('Retirement inputs changed')
    for name, record in records.items():
        if name in ('source', 'target') and retired:
            continue  # Retired only after verified patch output and identifier capture.
        if record['outputs'] != output_proof(workspace, name, codename):
            raise ValueError(f'Outputs changed after stage {name}; refusing stale resume')


def _legacy_package_budget(workspace, codename):
    """Conservative disk estimate for Artisan img2sdat/Brotli OTA packaging."""
    root = workspace / 'out/target' / codename / 'work_dir'
    sizes = []
    for name in ('system', 'vendor', 'product', 'odm', 'system_ext', 'prism', 'optics',
                 'vendor_dlkm', 'odm_dlkm', 'system_dlkm'):
        path = root / name
        if path.is_symlink():
            raise ValueError(f'Unsafe partition tree for Artisan OTA sizing: {name}')
        if path.is_dir():
            sizes.append(sum(entry.stat().st_size for entry in path.rglob('*')
                             if entry.is_file() and not entry.is_symlink()))
    if not sizes:
        raise ValueError('No partition trees for Artisan OTA package sizing')
    total = sum(sizes)
    required = int(max(total * 3.6, total * 1.2 + max(sizes) * 2.4)) + RESERVE
    free = shutil.disk_usage(workspace).free
    print(f'Artisan OTA planning estimate: free={free}, required={required}', flush=True)
    if free < required:
        raise ValueError('Artisan OTA payload/intermediates exceed available storage; do not bypass the guard')
    return dict(output_format='artisan-ota', free=free, estimated_required=required,
                partition_tree_bytes=sizes)


def package_budget(workspace, codename):
    """Estimate the selected package format and its intermediate image footprint."""
    if selected_output_format() == 'artisan-ota':
        return _legacy_package_budget(workspace, codename)
    root = workspace / 'out/target' / codename / 'work_dir'
    inputs = load_package_inputs(workspace)
    caps = image_caps(inputs)
    image_estimates = {}
    for name in ('system', 'vendor', 'product', 'odm', 'prism', 'optics', 'system_ext',
                 'vendor_dlkm', 'odm_dlkm', 'system_dlkm'):
        path = root / name
        if path.is_symlink():
            raise ValueError(f'Unsafe partition tree for raw-image sizing: {name}')
        if not path.exists():
            continue
        if not path.is_dir() or name not in caps:
            raise ValueError(f'Missing partition tree/declared image-size cap for raw image: {name}')
        payload = 0
        files = 0
        for entry in path.rglob('*'):
            if entry.is_symlink():
                continue
            if entry.is_file():
                payload += entry.stat().st_size
                files += 1
        cap = caps[name]
        if type(cap) is int and cap > 0:
            estimate = cap  # Conservative upper bound from the selected target firmware/profile.
        elif cap is None:
            estimate = int((payload + files * 4096 + 64 * 1024**2) * 1.25)
        else:
            raise ValueError(f'Invalid raw image capacity for {name}: {cap}')
        image_estimates[name] = estimate
    selected_profile = inputs.get('partition_layout', {})
    if selected_profile.get('id') == 'extreme-structure':
        required = set(selected_profile.get('image_partitions', ()))
        if required != {'system', 'vendor', 'product', 'odm', 'prism', 'optics'} or not required <= set(image_estimates):
            raise ValueError('ExtremeROM structure-only profile requires its six separate filesystem image trees')
    if not image_estimates:
        raise ValueError('No partition trees for raw-image sizing')
    kernel = root / 'kernel'
    if kernel.is_symlink() or not kernel.is_dir():
        raise ValueError('Missing/unsafe kernel image directory for raw-image sizing')
    boot_bytes = 0
    for name in ('dtb', 'dtbo', 'init_boot', 'vendor_boot', 'boot'):
        image = kernel / f'{name}.img'
        required = name in {'dtb', 'dtbo', 'boot'}
        if image.is_symlink():
            raise ValueError(f'Unsafe raw boot component for sizing: {image.name}')
        if not image.exists() and not required:
            continue
        if not image.is_file() or image.stat().st_size <= 0:
            raise ValueError(f'Missing/invalid raw boot component for sizing: {image.name}')
        boot_bytes += image.stat().st_size
    image_bound = sum(image_estimates.values()) + boot_bytes
    temporary_bound = max(image_estimates.values())
    # Keep the expanded image directory and an uncompressed ZIP containing a
    # second copy of those images at the same time. Include one builder scratch
    # image plus the existing reserve; compression cannot be assumed.
    zip_bound = image_bound
    required = image_bound + zip_bound + temporary_bound + RESERVE
    free = shutil.disk_usage(workspace).free
    print(f'TWRP ZIP planning estimate: free={free}, required={required}', flush=True)
    if free < required:
        raise ValueError('RAW images plus TWRP ZIP exceed available storage; do not bypass the guard')
    return dict(free=free, estimated_required=required, estimated_image_bytes=image_estimates,
                estimated_raw_image_bytes=image_bound, estimated_twrp_zip_bytes=zip_bound,
                concurrent_builder_intermediate_bytes=temporary_bound)


def execute(workspace, stage, jobs=1):
    diagnostic_only=stage=='diagnostic'
    if diagnostic_only:stage='patch'
    if stage not in STAGES or jobs not in range(1, 5):
        raise ValueError('Invalid stage/job budget')
    workspace = workspace.resolve()
    codename, _ = from_marker(json.loads((workspace / 'BEYOUD-WORKSPACE.json').read_text()))
    out = workspace / 'out'
    if out.is_symlink():
        raise ValueError('Workspace out/ must not be a symlink')
    out.mkdir(exist_ok=True)
    state = out / 'beyoud-stages'
    if state.is_symlink():
        raise ValueError('Unsafe stage-state directory')
    state.mkdir(exist_ok=True)
    logs = out / 'beyoud-logs'
    if logs.is_symlink():
        raise ValueError('Unsafe log directory')
    logs.mkdir(exist_ok=True)
    with (state / '.lock').open('w') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError('Another build stage is active in this workspace')
        env = environment(workspace, codename, jobs)
        if not (out / 'firmware-lock.json').is_file():
            raise ValueError('Run probe_firmware.sh before build stages')
        source_id = identity(workspace)
        validate_prior(workspace, stage, source_id, codename)
        for name in STAGES[STAGES.index(stage):]:
            (state / f'{name}.json').unlink(missing_ok=True)
        receipt_stage='diagnostic' if diagnostic_only else stage
        receipt = dict(schema_version=1, stage=receipt_stage, codename=codename, identity=source_id,
                       status='running', started=time.time(), before=resources(workspace), jobs=jobs)
        receipt_path = state / f'{receipt_stage}.json'
        atomic_json(receipt_path, receipt)
        try:
            if stage == 'retire':
                retire(workspace)
            else:
                if stage == 'patch':
                    inventory(workspace, codename, env)
                if stage == 'package':
                    receipt['package_budget'] = package_budget(workspace, codename)
                package_command = (
                    ['./scripts/internal/build_flashable_zip.sh']
                    if selected_output_format() == 'artisan-ota'
                    else [sys.executable, './integration/twrp_package.py', str(workspace)]
                )
                command = {
                    'dependencies': ['./scripts/build_dependencies.sh'],
                    'source': [sys.executable, './integration/samloader/stage.py', str(workspace), 'source'],
                    'target': [sys.executable, './integration/samloader/stage.py', str(workspace), 'target'],
                    'patch': ['./scripts/make_rom.sh', '--force', '--no-rom-zip'],
                    'package': package_command,
                }[stage]
                with (logs / f'resources-{stage}-{time.time_ns()}.jsonl').open('w') as telemetry:
                    if stage == 'patch':
                        env = dict(env)
                        env.pop('BEYOUD_PATCH_PREFLIGHT', None)
                        start_preflight(workspace)
                        run_command(command, workspace, dict(env, BEYOUD_PATCH_PREFLIGHT='1'), telemetry)
                        accepted = {'passed'}
                        if env.get('BEYOUD_EXPERIMENTAL_ALLOW_PATCH_FAILURES') == '1':
                            accepted.add('experimental-with-failures')
                        if json.loads((logs / 'patch-preflight.json').read_text()).get('status') not in accepted:
                            raise ValueError('No successful donor patch preflight; real build blocked')
                        if diagnostic_only:
                            if identity(workspace)!=source_id:
                                raise ValueError('Recipes changed during diagnostics')
                            receipt.update(status='diagnostic-complete',outputs={'preflight_sha256':digest_path(logs/'patch-preflight.json')},
                                           scope='Patch/module preflight only; no kernel, APK/JAR assembly, partition image or ROM ZIP')
                            print('Diagnostic complete: report retained; no real build launched',flush=True)
                            return receipt
                        normalize_static_layout(workspace, codename, check_only=True)
                        if env.get('BEYOUD_EXPERIMENTAL_ALLOW_PATCH_FAILURES') == '1':
                            shutil.copyfile(logs / 'patch-preflight.json', logs / 'diagnostic-preflight.json')
                            start_preflight(workspace)
                            receipt['experimental_patch_failures'] = True
                        # --force reconstructs work_dir from retained firmware and
                        # clears decoded APKs. Diagnostic edits are never packaged.
                    receipt['minimum_observed_free'] = run_command(command, workspace, env, telemetry)
                if stage == 'target':
                    inspect_firmware(workspace)
                if stage == 'patch':
                    # A duplicated entry makes init panic before Android starts.
                    removed = dedupe_property_contexts(out / 'target' / codename / 'work_dir')
                    print(f'Duplicate property_contexts entries removed: {removed}', flush=True)
                    receipt['static_layout'] = normalize_static_layout(workspace, codename)
            receipt['outputs'] = output_proof(workspace, stage, codename)
            if identity(workspace) != source_id:
                raise ValueError('Build recipes/configuration changed during stage')
            receipt['status'] = 'success'
        except BaseException as exc:
            receipt.update(status='failed', error=str(exc))
            raise
        finally:
            receipt.update(finished=time.time(), after=resources(workspace))
            atomic_json(receipt_path, receipt)
        print(f'Checkpoint saved: {stage}', flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('workspace', type=Path)
    parser.add_argument('stage', choices=STAGES + ('firmware', 'alpha', 'rom', 'diagnostic'))
    parser.add_argument('--jobs', type=int, choices=range(1, 5), default=1)
    args = parser.parse_args()
    groups = {'alpha': ('source', 'target', 'patch', 'retire', 'package'),
              'rom': ('source', 'target', 'patch'), 'firmware': ('source', 'target')}
    stages = groups.get(args.stage, (args.stage,))
    try:
        for stage in stages:
            execute(args.workspace, stage, args.jobs)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        print(f'Build stage stopped: {exc}', file=sys.stderr)
        sys.exit(1)
