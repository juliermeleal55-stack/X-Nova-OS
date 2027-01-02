#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Guarded binary patches for the S10+ build, adapted from OneROM (Robertgarciaa).

Every instruction sequence must occur exactly once, so a different donor build
stops the build instead of producing a silently broken ROM.
"""
import struct
import sys


def _words(*values):
    return struct.pack('<%dI' % len(values), *values)


NOP, MOV_W0_WZR, RET = 0xd503201f, 0x2a1f03e0, 0xd65f03c0

# netbpfload refuses the kernel: 25Q4 requires 5.10, 26Q3 requires 5.15; the last
# gate drops the object-versus-executable same-device check.
NETBPFLOAD = (
    (_words(0x3944914a, 0x360000ca, 0xb0ffffc1), _words(0x3944914a, 0x14000006, 0xb0ffffc1)),
    (_words(0x3944a108, 0x36000128, 0xb0ffffc1), _words(0x3944a108, 0x14000009, 0xb0ffffc1)),
    (_words(0xeb05009f, 0x54002141, 0xf9401be1), _words(0xeb05009f, NOP, 0xf9401be1)),
)

# Kernel 4.14 lacks Android 17 netd BPF support: skip libnetd_updatable_init and
# tolerate the BandwidthController failure.
NETD = (
    (_words(0x940193fa, 0x35000320), _words(MOV_W0_WZR, 0x35000320)),
    (_words(0x90fffbe0, 0x91133400, 0x910bc3ff, 0xa9434ff4, 0xf9400bfc, 0xa94257f6, 0xa8c47bfd, 0xd50323bf, 0x14019424),
     _words(MOV_W0_WZR, NOP, 0x910bc3ff, 0xa9434ff4, 0xf9400bfc, 0xa94257f6, 0xa8c47bfd, 0xd50323bf, RET)),
    (_words(0x97ffc5c2, 0x35003aa0, 0x940130f2), _words(0x97ffc5c2, NOP, 0x940130f2)),
)

# mov w0, #0; ret
RETURN_ZERO = _words(0x52800000, RET)


def patch_exact(data, patches, label):
    data = bytearray(data)
    for number, (old, new) in enumerate(patches, 1):
        if data.count(old) == 0 and data.count(new) == 1:
            continue
        if data.count(old) != 1:
            raise ValueError(f'{label} patch {number} of {len(patches)}: site not found exactly once')
        at = data.find(old)
        data[at:at + len(old)] = new
    return bytes(data)


def file_offset(data, address):
    """Map a symbol virtual address to its file offset through the ELF64 LOAD segments."""
    if data[:6] != b'\x7fELF\x02\x01':
        raise ValueError('Not a little-endian ELF64 library')
    table, = struct.unpack_from('<Q', data, 0x20)
    size, count = struct.unpack_from('<HH', data, 0x36)
    for index in range(count):
        kind, _flags, offset, vaddr, _paddr, filesz = struct.unpack_from('<IIQQQQ', data, table + index * size)
        if kind == 1 and vaddr <= address < vaddr + filesz:
            return offset + address - vaddr
    raise ValueError('Symbol address is outside every loadable segment')


def return_zero(data, symbols):
    """Make the one crashing encoder helper return immediately."""
    addresses = symbols.split()
    if not addresses:
        print('reconfigEncoder4OtherApps is not exported; nothing to patch')
        return data
    if len(addresses) != 1:
        raise ValueError('reconfigEncoder4OtherApps is ambiguous')
    at = file_offset(data, int(addresses[0], 16))
    return data[:at] + RETURN_ZERO + data[at + len(RETURN_ZERO):]


def ignore_reboot_on_failure(data):
    """Rename the init.rc keyword so init no longer recognises it (as OneROM does)."""
    old, new = b'reboot_on_failure', b'xeboot_on_failure'
    if old in data:
        return data.replace(old, new)
    if new not in data:
        raise ValueError('init: reboot_on_failure token was not found')
    return data


def main(argv):
    command = argv[1]
    if command == 'netbpfload' and len(argv) == 4:
        source, destination = argv[2], argv[3]
    elif command in ('init', 'netd', 'stagefright') and len(argv) == (4 if command == 'stagefright' else 3):
        source = destination = argv[2]
    else:
        raise ValueError('usage: netbpfload SRC DST | init FILE | netd FILE | stagefright FILE ADDRESS')
    with open(source, 'rb') as stream:
        data = stream.read()
    if command == 'netbpfload':
        data = patch_exact(data, NETBPFLOAD, 'netbpfload')
    elif command == 'init':
        data = ignore_reboot_on_failure(data)
    elif command == 'netd':
        data = patch_exact(data, NETD, 'netd')
    else:
        data = return_zero(data, argv[3])
    with open(destination, 'wb') as stream:
        stream.write(data)
    print(f'S10+ native patch applied: {command}')


if __name__ == '__main__':
    try:
        main(sys.argv)
    except (OSError, ValueError, struct.error) as error:
        sys.exit(f'S10+ native patch refused: {error}')
