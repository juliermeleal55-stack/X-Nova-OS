"""Pinned S10+ fix import and guarded binary patches; synthetic data, no network or firmware."""
import json
from pathlib import Path
import shutil
import struct
import tempfile
import unittest
from unittest import mock

from integration.onerom import s10plus, s10plus_native as native


SWAP = b'fixture runtime swap\n'


@mock.patch.object(s10plus, 'DESIXTIFICATION_BLOB', s10plus.blob_id(SWAP))
class S10PlusImportTests(unittest.TestCase):
    def tree(self, root):
        source, workspace = root / 'source', root / 'workspace'
        manifest = s10plus.load_manifest()
        rows = []
        for row in manifest['files']:
            content = ('fixture ' + row['path']).encode()
            path = source / row['path']
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
            rows.append(dict(path=row['path'], sha=s10plus.blob_id(content), size=len(content)))
        fake = root / 'manifest.json'
        fake.write_text(json.dumps(dict(manifest, files=rows)))
        camera = workspace / s10plus.CAMERA
        camera.parent.mkdir(parents=True)
        shutil.copyfile(s10plus.CAMERA_REPLACED, camera)
        swap = workspace / s10plus.DESIXTIFICATION
        swap.parent.mkdir(parents=True)
        swap.write_bytes(SWAP)
        return source, workspace, fake

    def test_manifest_excludes_debug_and_branding(self):
        paths = [row['path'] for row in s10plus.load_manifest()['files']]
        for unwanted in ('init.s10-debug.rc', 'settings-native', 'wallpaper', '/disable', 'beyond1lte'):
            self.assertFalse([p for p in paths if unwanted in p], unwanted)
        self.assertIn('target/beyond2lte/patches/product_abilist/gralloc2/system/lib64/libui.so', paths)

    def test_install_writes_modules_and_replaces_only_the_reviewed_camera_file(self):
        with tempfile.TemporaryDirectory() as directory:
            source, workspace, manifest = self.tree(Path(directory))
            result = s10plus.install(workspace, source_root=source, manifest=manifest)
            patches = workspace / 'target/beyond2lte/patches'
            for module in ('cutout', 'product_abilist', 'statusbar_cutout'):
                self.assertTrue((patches / module / 'module.prop').is_file(), module)
                self.assertTrue((patches / module / 'customize.sh').is_file(), module)
            self.assertTrue((workspace / s10plus.CAMERA).read_bytes().startswith(b'fixture'))
            self.assertEqual(result['commit'], s10plus.COMMIT)
            swap = (workspace / s10plus.DESIXTIFICATION).read_text()
            self.assertNotIn('ADD_TO_WORK_DIR', swap)
            self.assertIn('SET_PROP "vendor" "ro.zygote" "zygote64"', swap)

    def test_changed_upstream_or_base_file_is_refused(self):
        with tempfile.TemporaryDirectory() as directory:
            source, workspace, manifest = self.tree(Path(directory))
            (workspace / s10plus.CAMERA).write_bytes(b'other base')
            with self.assertRaisesRegex(ValueError, 'differs from the reviewed one'):
                s10plus.install(workspace, source_root=source, manifest=manifest)
        with tempfile.TemporaryDirectory() as directory:
            source, workspace, manifest = self.tree(Path(directory))
            (source / s10plus.CAMERA).write_bytes(b'tampered')
            with self.assertRaisesRegex(ValueError, 'pinned blob'):
                s10plus.install(workspace, source_root=source, manifest=manifest)


class S10PlusNativePatchTests(unittest.TestCase):
    def test_module_uses_its_variables_before_unsetting_them(self):
        script = (s10plus.HERE / 'product_abilist.sh').read_text()
        before, after = script.split('\nunset NATIVE ', 1)
        self.assertIn('python3 "$NATIVE" init "$SYSTEM_ROOT/bin/init"', before)
        self.assertNotIn('$', after)

    def test_init_keyword_is_renamed_and_missing_token_refused(self):
        patched = native.ignore_reboot_on_failure(b'a reboot_on_failure b')
        self.assertEqual(patched, b'a xeboot_on_failure b')
        self.assertEqual(native.ignore_reboot_on_failure(patched), patched)
        with self.assertRaises(ValueError):
            native.ignore_reboot_on_failure(b'other')

    def test_exact_sites_are_patched_once_and_anything_else_is_refused(self):
        for patches in (native.NETD, native.NETBPFLOAD):
            original = b'\0' * 8 + b''.join(old + b'\0' * 4 for old, _new in patches)
            patched = native.patch_exact(original, patches, 'x')
            self.assertEqual(len(patched), len(original))
            for _old, new in patches:
                self.assertEqual(patched.count(new), 1)
            self.assertEqual(native.patch_exact(patched, patches, 'x'), patched)
            with self.assertRaisesRegex(ValueError, 'exactly once'):
                native.patch_exact(b'different donor', patches, 'x')
            with self.assertRaisesRegex(ValueError, 'exactly once'):
                native.patch_exact(original + original, patches, 'x')

    def test_symbol_address_is_mapped_through_load_segments(self):
        header = bytearray(64 + 56)
        header[:6] = b'\x7fELF\x02\x01'
        struct.pack_into('<Q', header, 0x20, 64)
        struct.pack_into('<HH', header, 0x36, 56, 1)
        # Segment at file offset 0x80 is loaded at address 0x2000.
        struct.pack_into('<IIQQQQQQ', header, 64, 1, 5, 0x80, 0x2000, 0x2000, 0x40, 0x40, 0x1000)
        data = bytes(header) + b'\xaa' * 128
        patched = native.return_zero(data, '2010')
        self.assertEqual(patched[0x90:0x98], native.RETURN_ZERO)
        self.assertEqual(patched[:0x90] + patched[0x98:], data[:0x90] + data[0x98:])
        self.assertEqual(native.return_zero(data, ''), data)
        with self.assertRaises(ValueError):
            native.return_zero(data, '9000')


if __name__ == '__main__':
    unittest.main()
