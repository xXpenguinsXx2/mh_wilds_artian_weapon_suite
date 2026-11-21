import hashlib
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import cv2
import numpy as np

from src.skill_reroller.capture_batch import (
    WEAPON_ALIASES, capture_folder, process_captures, profile_capture_prefix, save_capture,
)
from src.skill_reroller.config import ELEMENTS, WEAPONS
from src.skill_reroller.weapon_results import load_profile_results


class CaptureAliasTests(unittest.TestCase):
    def test_exact_weapon_aliases_and_element_codes(self):
        expected = {
            "Great Sword": "GS", "Long Sword": "LS", "Sword & Shield": "SnS",
            "Dual Blades": "DB", "Hammer": "Ha", "Hunting Horn": "HH",
            "Lance": "La", "Gunlance": "GL", "Switch Axe": "SA",
            "Charge Blade": "CB", "Insect Glaive": "IG", "Light Bowgun": "LBG",
            "Heavy Bowgun": "HBG", "Bow": "Bo",
        }
        self.assertEqual(WEAPON_ALIASES, expected)
        self.assertEqual(set(WEAPON_ALIASES), set(WEAPONS))
        for weapon, alias in expected.items():
            for element in ELEMENTS:
                with self.subTest(weapon=weapon, element=element):
                    self.assertEqual(
                        profile_capture_prefix("a1b2c3", weapon, element),
                        f"a1b2c3_{alias}_{element[:2]}_",
                    )
        for suffix, weapon, element in [
            ("../123", "Bow", "Fire"), ("abcdefg", "Bow", "Fire"),
            ("abcdef", "Unknown", "Fire"), ("abcdef", "Bow", "Unknown"),
        ]:
            with self.subTest(suffix=suffix, weapon=weapon, element=element):
                with self.assertRaises(ValueError):
                    profile_capture_prefix(suffix, weapon, element)

    def test_named_png_overwrites_atomically_and_processing_ignores_foreign_codes(self):
        with TemporaryDirectory() as temp:
            root = Path(temp) / "a1b2c3"
            folder = capture_folder(root, "Bow", "Fire")
            folder.mkdir(parents=True)
            image = np.zeros((90, 512, 3), dtype=np.uint8)
            prefix = profile_capture_prefix(root.name, "Bow", "Fire")
            path = save_capture(folder, 897, image, filename_prefix=prefix)
            self.assertEqual(path.name, "a1b2c3_Bo_Fi_897.png")
            replacement = np.full_like(image, 255)
            self.assertEqual(save_capture(folder, 897, replacement, filename_prefix=prefix), path)
            np.testing.assert_array_equal(cv2.imread(str(path)), replacement)
            original = path.read_bytes()
            with patch.object(Path, "replace", side_effect=OSError("disk full")):
                with self.assertRaisesRegex(OSError, "disk full"):
                    save_capture(folder, 897, image, filename_prefix=prefix)
            self.assertEqual(path.read_bytes(), original)
            self.assertFalse(list(folder.glob(".capture-*")))
            for foreign in ("abcdef_Bo_Fi_", "a1b2c3_GS_Fi_", "a1b2c3_Bo_Ic_"):
                save_capture(folder, 900, image, filename_prefix=foreign)
            with patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr:
                ocr.return_value.extract_text.return_value = [
                    "Jin Dahaad's Revolt", "Buttery Leathercraft",
                ]
                self.assertEqual(
                    process_captures(root, "Bow", "Fire", profile_suffix=root.name), (1, 0),
                )
                ocr.return_value.extract_text.assert_called_once()
            self.assertEqual(set(load_profile_results(root).data), {897})
            self.assertFalse(list(root.rglob("*.csv")))

    def test_legacy_and_encoded_captures_share_indices_and_keep_confirmation_reuse(self):
        with TemporaryDirectory() as temp:
            root = Path(temp) / "a1b2c3"
            folder = capture_folder(root, "Bow", "Fire")
            folder.mkdir(parents=True)
            image = np.zeros((90, 512, 3), dtype=np.uint8)
            legacy = save_capture(folder, 897, image)
            prefix = profile_capture_prefix(root.name, "Bow", "Fire")
            encoded = save_capture(folder, 897, np.full_like(image, 255), filename_prefix=prefix)
            second = save_capture(folder, 899, image)
            records = {
                path.relative_to(root).as_posix().casefold(): {
                    "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                    "primary": primary, "secondary": "Buttery Leathercraft",
                }
                for path, primary in [
                    (legacy, "Arkveld's Hunger"),
                    (encoded, "Jin Dahaad's Revolt"),
                    (second, "Arkveld's Hunger"),
                ]
            }
            (folder / "OCR_Overides.json").write_text(json.dumps(records))
            with patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr:
                self.assertEqual(
                    process_captures(root, "Bow", "Fire", profile_suffix=root.name), (2, 0),
                )
                ocr.assert_not_called()
            table = load_profile_results(root)
            self.assertEqual(set(table.data), {897, 899})
            self.assertEqual(table.data[897]["Bow_Fire"], "Jin Dahaad's Revolt+Buttery Leathercraft")
            self.assertTrue(legacy.exists())


if __name__ == "__main__":
    unittest.main()
