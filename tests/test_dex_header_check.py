"""ART-incompatible DEX headers are refused; synthetic archives only."""
from pathlib import Path
import struct
import tempfile
import unittest
import zipfile

from integration import dex_header_check

ROOT = Path(__file__).resolve().parents[1]


def jar(directory, version, header_size):
    head = bytearray(0x78)
    head[:8] = b'dex\n' + version + b'\0'
    struct.pack_into('<I', head, 0x24, header_size)
    path = Path(directory) / 'services.jar'
    with zipfile.ZipFile(path, 'w') as archive:
        archive.writestr('classes.dex', bytes(head))
    return path


class DexHeaderCheckTests(unittest.TestCase):
    def test_041_magic_with_legacy_header_is_refused(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError, 'ART needs 0x78'):
                dex_header_check.check(jar(directory, b'041', 0x70))
            dex_header_check.check(jar(directory, b'040', 0x70))
            dex_header_check.check(jar(directory, b'041', 0x78))

    def test_build_never_assembles_above_api_34(self):
        script = (ROOT / 'integration/artisan/apktool.sh').read_text()
        self.assertLess(script.index('DEX_API_LEVEL=34'), script.index('EVAL "smali a '))
        self.assertIn('integration/dex_header_check.py', script)


if __name__ == '__main__':
    unittest.main()
