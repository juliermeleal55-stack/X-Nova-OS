#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Refuse rebuilt archives holding DEX files that ART rejects at load time.

DEX 041 needs a 0x78-byte header; 035-040 need 0x70. Smali at API 35 writes the
041 magic with the 0x70 layout, which left services.jar unloadable at boot.
"""
import struct
import sys
import zipfile


def check(path):
    with zipfile.ZipFile(path) as archive:
        for name in archive.namelist():
            if '/' in name or not (name.startswith('classes') and name.endswith('.dex')):
                continue
            with archive.open(name) as stream:
                head = stream.read(0x28)
            if len(head) < 0x28 or head[:4] != b'dex\n':
                raise ValueError(f'{name}: not a DEX file')
            expected = 0x78 if head[4:7] >= b'041' else 0x70
            size = struct.unpack_from('<I', head, 0x24)[0]
            if size != expected:
                raise ValueError(f'{name}: DEX {head[4:7].decode()} header is {size:#x}, ART needs {expected:#x}')


if __name__ == '__main__':
    try:
        check(sys.argv[1])
    except (OSError, ValueError, IndexError, zipfile.BadZipFile) as error:
        sys.exit(f'DEX header check failed: {error}')
