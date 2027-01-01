import tempfile
import unittest
from pathlib import Path

from integration.property_contexts import FILES, dedupe


class PropertyContextsTest(unittest.TestCase):
    def test_later_duplicates_are_removed_within_and_across_files(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            plat, vendor = root / FILES[0], root / 'vendor/etc/selinux/vendor_property_contexts'
            line = 'ro.telephony.sim_slots.count u:object_r:telephony_config_prop:s0 exact int\n'
            for path, text in ((plat, line + 'a. u:object_r:a:s0\n\n' + line),
                               (vendor, line + 'ro.telephony.sim_slots.count u:object_r:b:s0\nb u:object_r:b:s0\n')):
                path.parent.mkdir(parents=True)
                path.write_text(text)
            removed = dedupe(root)
            self.assertEqual(len(removed), 2)
            self.assertEqual(plat.read_text(), line + 'a. u:object_r:a:s0\n\n')
            # A prefix entry with the same name as an exact one is legal and stays.
            self.assertEqual(vendor.read_text(),
                             'ro.telephony.sim_slots.count u:object_r:b:s0\nb u:object_r:b:s0\n')
            self.assertEqual(dedupe(root), [])


if __name__ == '__main__':
    unittest.main()
