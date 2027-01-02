import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "integration/onerom/s10plus/product_abilist.sh"


class S10PlusDensityTest(unittest.TestCase):
    def test_qhd_density_is_set(self):
        text = SCRIPT.read_text()
        for prop in ("ro.sf.lcd_density", "ro.sf.init.lcd_density"):
            self.assertIn(f'SET_PROP "$part" "{prop}" "560"', text)


if __name__ == "__main__":
    unittest.main()
