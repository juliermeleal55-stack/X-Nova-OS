"""Widevine/IVA runtime wiring with stub binutils; no firmware needed."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'integration/onerom/s10plus/extra_services.sh'
SERVICES = ('android.hardware.drm@1.3-service.widevine', 'vendor.samsung_slsi.hardware.iva@1.0-service')


class ExtraServicesTests(unittest.TestCase):
    def test_services_get_interpreter_libraries_and_search_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tools, system, vendor, work = (root / n for n in ('tools', 'system', 'vendor', 'work'))
            for folder in (tools, system / 'lib', vendor / 'lib', work / 'bin/hw', work / 'etc/init',
                           work / 'lib/s10-runtime32'):
                folder.mkdir(parents=True)
            # The stub "ELF" lists its dependencies as text, one NEEDED line each.
            (tools / 'readelf').write_text('#!/bin/sh\ncat "$2"\n')
            (tools / 'patchelf').write_text('#!/bin/sh\necho "$@" >> "%s"\n' % (root / 'patched'))
            for tool in tools.iterdir():
                tool.chmod(0o755)
            (system / 'lib/libc.so').write_text('')
            (vendor / 'lib/libdrm.so').write_text(' (NEEDED) [libc.so]\n')
            for number, service in enumerate(SERVICES):
                (work / 'bin/hw' / service).write_text(' (NEEDED) [libdrm.so]\n')
                (work / f'etc/init/{number}.rc').write_text(f'service s{number} /vendor/bin/hw/{service}\n    class hal\n')
            env = dict(os.environ, PATH=f'{tools}{os.pathsep}{os.environ["PATH"]}')
            result = subprocess.run(['bash', str(SCRIPT), str(system), str(vendor), str(work)],
                                    capture_output=True, text=True, env=env)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(sorted(result.stdout.split()), ['libc.so', 'libdrm.so'])
            patched = (root / 'patched').read_text()
            for number, service in enumerate(SERVICES):
                self.assertIn(f'--set-interpreter /vendor/bin/s10-linker32 --set-rpath /vendor/lib/s10-runtime32 {work}/bin/hw/{service}', patched)
                self.assertIn('setenv LD_LIBRARY_PATH', (work / f'etc/init/{number}.rc').read_text())


if __name__ == '__main__':
    unittest.main()
