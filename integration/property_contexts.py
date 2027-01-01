# SPDX-License-Identifier: GPL-3.0-or-later
"""Drop duplicate property_contexts entries; Android init panics on them at boot."""
from pathlib import Path

# Same order as init loads them: the first declaration of a property wins.
FILES = (
    'system/system/etc/selinux/plat_property_contexts',
    'system/system/system_ext/etc/selinux/system_ext_property_contexts',
    'system_ext/etc/selinux/system_ext_property_contexts',
    'vendor/etc/selinux/vendor_property_contexts',
    'product/etc/selinux/product_property_contexts',
    'system/system/product/etc/selinux/product_property_contexts',
    'odm/etc/selinux/odm_property_contexts',
    'vendor/odm/etc/selinux/odm_property_contexts',
)


def dedupe(work_dir):
    """Comment out nothing else: remove later (name, match kind) repeats only."""
    root = Path(work_dir).resolve(strict=True)
    if not (root / FILES[0]).is_file():
        raise ValueError('Missing plat_property_contexts in the patched work directory')
    seen, visited, removed = {}, set(), []
    for relative in FILES:
        path = root / relative
        if not path.is_file():
            continue
        real = path.resolve(strict=True)
        if not real.is_relative_to(root):
            raise ValueError(f'Unsafe property_contexts path: {relative}')
        if real in visited:
            continue
        visited.add(real)
        kept, changed = [], False
        for line in real.read_bytes().splitlines(keepends=True):
            fields = line.split(b'#', 1)[0].split()
            if len(fields) >= 2:
                key = (fields[0], b'exact' if fields[2:3] == [b'exact'] else b'prefix')
                if key in seen:
                    removed.append({'file': relative, 'property': fields[0].decode(errors='replace'),
                                    'conflicting': fields[1:] != seen[key]})
                    changed = True
                    continue
                seen[key] = fields[1:]
            kept.append(line)
        if changed:
            real.write_bytes(b''.join(kept))
    return removed
