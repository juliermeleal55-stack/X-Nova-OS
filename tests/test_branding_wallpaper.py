import tempfile
import unittest
from pathlib import Path

from integration.branding import wallpaper


class WallpaperTest(unittest.TestCase):
    def test_only_default_images_are_replaced(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary) / "res/drawable-nodpi"
            folder.mkdir(parents=True)
            for name in ("Wallpaper_001.webp", "Wallpaper_002.webp", "default_wallpaper.jpg"):
                (folder / name).write_bytes(b"donor")
            replaced, images = wallpaper.replace(temporary)
            self.assertEqual(len(images), 3)
            self.assertEqual(replaced, ["res/drawable-nodpi/Wallpaper_001.webp",
                                        "res/drawable-nodpi/default_wallpaper.jpg"])
            self.assertEqual((folder / "Wallpaper_002.webp").read_bytes(), b"donor")
            self.assertEqual((folder / "default_wallpaper.jpg").read_bytes()[:2], b"\xff\xd8")


if __name__ == "__main__":
    unittest.main()
