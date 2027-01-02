import tempfile
import unittest
from pathlib import Path

from integration.branding import animations


class AnimationDefaultsTest(unittest.TestCase):
    def test_both_scales_are_halved(self):
        with tempfile.TemporaryDirectory() as temporary:
            values = Path(temporary) / "res/values"
            values.mkdir(parents=True)
            xml = values / "defaults.xml"
            xml.write_text('<resources>\n'
                           '<fraction name="def_window_animation_scale">100%</fraction>\n'
                           '<item type="fraction" name="def_window_transition_scale">100%</item>\n'
                           '<fraction name="other">100%</fraction>\n</resources>\n')
            self.assertEqual(animations.apply(temporary), list(animations.NAMES))
            self.assertEqual(xml.read_text().count("50%"), 2)
            self.assertIn('name="other">100%', xml.read_text())


if __name__ == "__main__":
    unittest.main()
