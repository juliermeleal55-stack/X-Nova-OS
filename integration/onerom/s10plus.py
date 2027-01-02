#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Import a pinned subset of OneROM's beyond2lte fixes into the S10+ workspace.

Every upstream file is listed with its Git blob id in manifests/onerom-s10plus.json.
The build scripts that drive them are kept in this project (s10plus/) because only
part of the upstream module is wanted.
"""
import hashlib
import json
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
URL = 'https://github.com/DaDevMikey/OneROM.git'
COMMIT = 'a6c1c0f4a746143b594ffa230700fdfbfdca81ea'
MANIFEST = ROOT / 'manifests/onerom-s10plus.json'
HERE = Path(__file__).resolve().parent / 's10plus'
TARGET = PurePosixPath('target/beyond2lte')
DESIXTIFICATION = 'unica/patches/_desixtification/customize.sh'
DESIXTIFICATION_BLOB = '315832e4efa68cd713470901527b7cc0f5b3483e'
# The only upstream file that replaces one already in the workspace.
CAMERA = 'target/beyond2lte/patches/camera/system/cameradata/camera-feature.xml'
CAMERA_REPLACED = ROOT / 'reference/artisan-s10' / CAMERA


def load_manifest(path=MANIFEST):
    data = json.loads(Path(path).read_text())
    if data.get('commit') != COMMIT or data.get('repository') != URL or not data.get('files'):
        raise ValueError('S10+ OneROM manifest does not match the approved commit')
    seen = set()
    for row in data['files']:
        relative = PurePosixPath(row['path'])
        if (relative.is_absolute() or '..' in relative.parts or relative.parts[:2] != TARGET.parts
                or str(relative) in seen):
            raise ValueError('Unsafe or duplicate S10+ manifest path: ' + row['path'])
        seen.add(str(relative))
    return data


def blob_id(content):
    return hashlib.sha1(b'blob %d\0' % len(content) + content).hexdigest()


def fetch(destination):
    """Sparse, blob-filtered fetch of the single pinned commit."""
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=False)

    def git(*args):
        return subprocess.run(['git', '-C', str(destination), *args], check=True, text=True,
                              capture_output=True).stdout.strip()

    subprocess.run(['git', 'init', '--quiet', str(destination)], check=True)
    git('remote', 'add', 'origin', URL)
    git('config', 'core.sparseCheckout', 'true')
    git('config', 'remote.origin.promisor', 'true')
    git('config', 'remote.origin.partialclonefilter', 'blob:none')
    (destination / '.git/info/sparse-checkout').write_text(
        '/target/beyond2lte/patches/\n/target/beyond2lte/dvfs/\n')
    git('-c', 'protocol.version=2', 'fetch', '--quiet', '--no-tags', '--depth=1',
        '--filter=blob:none', 'origin', COMMIT)
    git('checkout', '--quiet', '--detach', 'FETCH_HEAD')
    if git('rev-parse', 'HEAD') != COMMIT:
        raise ValueError('Fetched OneROM HEAD does not match the approved commit')
    return destination


def _verified(source_root, rows):
    contents = {}
    for row in rows:
        path = source_root / row['path']
        if path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(source_root.resolve()):
            raise ValueError('Missing or unsafe OneROM file: ' + row['path'])
        content = path.read_bytes()
        if len(content) != row['size'] or blob_id(content) != row['sha']:
            raise ValueError('OneROM file differs from the pinned blob: ' + row['path'])
        contents[row['path']] = content
    return contents


def _write(workspace, relative, content, *, replaces=None):
    destination = workspace / relative
    if destination.is_symlink() or not destination.parent.resolve().is_relative_to(workspace.resolve()):
        raise ValueError(f'Unsafe S10+ destination: {relative}')
    if replaces is None:
        if destination.exists():
            raise ValueError(f'S10+ destination already exists: {relative}')
    elif not destination.is_file() or destination.read_bytes() != replaces:
        raise ValueError(f'S10+ file to replace differs from the reviewed one: {relative}')
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(content)


def install(workspace, *, source_root=None, manifest=MANIFEST):
    workspace = Path(workspace)
    data = load_manifest(manifest)
    with tempfile.TemporaryDirectory() as temporary:
        source_root = Path(source_root) if source_root else fetch(Path(temporary) / 'onerom')
        contents = _verified(source_root, data['files'])
    swap = workspace / DESIXTIFICATION
    if swap.is_symlink() or not swap.is_file() or blob_id(swap.read_bytes()) != DESIXTIFICATION_BLOB:
        raise ValueError('S10+ runtime-swap module differs from the reviewed one')
    _write(workspace, DESIXTIFICATION, (HERE / 'desixtification.sh').read_bytes(),
           replaces=swap.read_bytes())
    for relative, content in contents.items():
        if relative == CAMERA:
            _write(workspace, relative, content, replaces=CAMERA_REPLACED.read_bytes())
        else:
            _write(workspace, relative, content)
    patches = TARGET / 'patches'
    for relative, template in (('product_abilist/module.prop', 'module.prop'),
                               ('product_abilist/customize.sh', 'product_abilist.sh'),
                               ('cutout/module.prop', 'cutout.prop'),
                               ('cutout/customize.sh', 'cutout.sh')):
        _write(workspace, str(patches / relative), (HERE / template).read_bytes())
    return {'repository': URL, 'commit': COMMIT, 'files': len(data['files']),
            'modules': ['target/beyond2lte/patches/' + name
                        for name in ('cutout', 'product_abilist', 'statusbar_cutout')]}
