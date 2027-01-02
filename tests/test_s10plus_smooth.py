import json
import tempfile
import unittest
from pathlib import Path

from integration.onerom.s10plus_smooth import disable_sead, widen_sf_cpuset


class S10PlusSmoothTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def write(self, name, text):
        path = self.root / name
        path.write_text(text)
        return path

    def test_sead_is_disabled_and_not_persistent(self):
        path = self.write("AndroidManifest.xml",
                          '<manifest package="com.samsung.android.sead">'
                          '<application android:persistent="true"><service/></application></manifest>')
        self.assertTrue(disable_sead(path))
        self.assertIn('<application android:enabled="false" android:persistent="false">', path.read_text())

    def test_other_package_is_left_alone(self):
        text = '<manifest package="com.example"><application/></manifest>'
        path = self.write("AndroidManifest.xml", text)
        self.assertFalse(disable_sead(path))
        self.assertEqual(path.read_text(), text)

    def test_only_the_blur_cpuset_changes(self):
        path = self.write("task_profiles.json", json.dumps({"Profiles": [
            {"Name": "GpisSfCpusetEnable", "Actions": [{"Params": {"Name": "GpisSfCpuset", "Value": "4-7"}}]},
            {"Name": "Other", "Actions": [{"Params": {"Name": "GpisSfCpuset", "Value": "4-7"}}]}]}))
        self.assertTrue(widen_sf_cpuset(path))
        values = [p["Actions"][0]["Params"]["Value"] for p in json.loads(path.read_text())["Profiles"]]
        self.assertEqual(values, ["0-7", "4-7"])

    def test_missing_profile_changes_nothing(self):
        text = '{"Profiles": []}'
        path = self.write("task_profiles.json", text)
        self.assertFalse(widen_sf_cpuset(path))
        self.assertEqual(path.read_text(), text)


if __name__ == "__main__":
    unittest.main()
