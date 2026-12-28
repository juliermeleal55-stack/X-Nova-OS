from pathlib import Path
import tempfile
import unittest

from integration import donor_exclusions as ex


def fixture(root):
    recipe = root / ex.PRODUCT_FEATURE
    recipe.parent.mkdir(parents=True)
    recipe.write_text('keep_before\n' + ''.join(
        f'{opening}\n    if true; then\n        APPLY_PATCH x\n    fi\nfi\n' for opening in ex.EXCLUDED_BLOCKS
    ) + 'keep_after\n')
    for name in ex.EXCLUDED_PATCHES:
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text('patch')
    return recipe


class DonorExclusionTests(unittest.TestCase):
    def test_removes_only_listed_features(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); recipe = fixture(root)
            (root / ex.EXCLUDED_MODULE).mkdir(parents=True)
            ex.install(root)
            self.assertTrue((root / ex.EXCLUDED_MODULE / 'disable').is_file())
            text = recipe.read_text()
            self.assertNotIn('APPLY_PATCH', text)
            self.assertIn('keep_before', text); self.assertIn('keep_after', text)
            self.assertFalse(any((root / n).exists() for n in ex.EXCLUDED_PATCHES))

    def test_schema_drift_changes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); recipe = fixture(root)
            (root / ex.EXCLUDED_PATCHES[-1]).unlink()
            before = recipe.read_text()
            with self.assertRaises(ValueError):
                ex.install(root)
            self.assertEqual(recipe.read_text(), before)
            self.assertTrue((root / ex.EXCLUDED_PATCHES[0]).exists())
