import base64
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

import flet as ft
import numpy as np

from src.skill_reroller.capture_batch import capture_folder, process_captures, profile_capture_prefix, save_capture
from src.skill_reroller.gui import create_app
from src.skill_reroller.image_archive import (
    ImageArchive, cleanup_archived_captures, find_archived_captures, read_capture_image,
    plan_capture_cleanup,
)
from src.skill_reroller.profiles import ProfileStore
from src.skill_reroller.skill_library import LIBRARY_FILE_NAME, SkillPictureLibrary
from src.skill_reroller.weapon_results import WeaponResults


SKILLS = ["Jin Dahaad's Revolt", "Buttery Leathercraft"]


def walk(control):
    yield control
    for child in getattr(control, "controls", None) or []:
        yield from walk(child)
    content = getattr(control, "content", None)
    if isinstance(content, ft.Control):
        yield from walk(content)


class SkillPictureLibraryTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name) / "abcdef"
        self.root.mkdir()
        self.library_path = self.root.parent / LIBRARY_FILE_NAME
        master = patch("src.skill_reroller.skill_library.MASTER_PICTURE_LIBRARY", self.root.parent / "master.json")
        master.start()
        self.addCleanup(master.stop)

    def capture(self, index=1, value=0, element="Fire"):
        folder = capture_folder(self.root, "Bow", element)
        folder.mkdir(parents=True, exist_ok=True)
        return save_capture(
            folder, index, np.full((90, 512, 3), value, dtype=np.uint8),
            filename_prefix=profile_capture_prefix(self.root.name, "Bow", element),
        )

    def process(self, texts_by_value=None, **kwargs):
        texts_by_value = texts_by_value or {}
        with patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr:
            ocr.return_value.extract_text.side_effect = (
                lambda image, skill_lines: texts_by_value.get(int(image[0, 0, 0]), SKILLS)
            )
            return process_captures(
                self.root, "Bow", "Fire", profile_suffix=self.root.name, maintain_library=True, **kwargs,
            )

    def library(self):
        return SkillPictureLibrary(self.root.parent)

    def test_one_picture_per_pair_no_weapon_archive_cleanup_and_reference_preview(self):
        first, second = self.capture(), self.capture(2, 50)
        original = first.read_bytes()
        self.assertEqual(self.process(), (2, 0))
        picture = self.library().get(*SKILLS)
        self.assertEqual(picture.png, original)
        self.assertEqual((picture.score, picture.source), (1.0, "ocr"))
        self.assertEqual(len(self.library().pictures), 1)
        self.assertFalse(list(self.root.rglob("*_images.json")))
        before = self.library_path.read_bytes()
        self.assertEqual(self.process(), (2, 0))
        self.assertEqual(self.library_path.read_bytes(), before)
        eligible = find_archived_captures(self.root)
        self.assertEqual(cleanup_archived_captures(eligible), 2)
        self.assertFalse(first.exists() or second.exists())
        keys = {capture.path: capture for capture in eligible}
        exact = read_capture_image(self.root, keys[first].key, keys[first].sha256, *SKILLS)
        reference = read_capture_image(self.root, keys[second].key, keys[second].sha256, *SKILLS)
        self.assertEqual((exact.png, exact.exact), (original, True))
        self.assertEqual((reference.png, reference.exact), (original, False))
        self.assertEqual(len(WeaponResults(self.root, "abcdef", "Bow", "Fire").records), 2)

    def test_better_reading_prompts_once_and_declined_picture_is_not_asked_again(self):
        self.capture()
        typo = {
            0: ["Jin Dahaad's Revolx", "Buttery Leathercrafx"],
            50: ["Jin Dahaad's Revolx", SKILLS[1]],
            60: ["Jin Dahaad's Revolx", SKILLS[1]],
        }
        self.process(typo)
        weak = self.library().get(*SKILLS)
        self.capture(2, 50)
        self.capture(3, 60)
        choose = Mock(return_value=False)
        self.process(typo, choose_library_picture=choose)
        choose.assert_called_once()
        current, candidate = choose.call_args.args
        self.assertEqual(current.sha256, weak.sha256)
        self.assertGreater(candidate.score, weak.score)
        self.assertEqual(self.library().get(*SKILLS), weak)
        choose.reset_mock()
        self.process(typo, choose_library_picture=choose, ignore_confirmations=True)
        choose.assert_not_called()
        newest = self.capture(4, 70)
        choose.return_value = True
        self.process(typo, choose_library_picture=choose)
        choose.assert_called_once()
        self.assertEqual(self.library().get(*SKILLS).png, newest.read_bytes())

    def test_manual_review_can_seed_missing_pair(self):
        path = self.capture()
        with patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr:
            ocr.return_value.extract_text.return_value = ["???"]
            self.assertEqual(process_captures(
                self.root, "Bow", "Fire", profile_suffix="abcdef",
                review_uncertain=Mock(return_value=tuple(SKILLS)), maintain_library=True,
            ), (1, 0))
        picture = self.library().get(*SKILLS)
        self.assertEqual((picture.png, picture.source), (path.read_bytes(), "manual"))
        self.assertEqual(len(find_archived_captures(self.root)), 1)

    def test_legacy_archive_seeds_once_is_kept_and_unscored_reference_is_ocr_scored(self):
        legacy = self.capture(1, 30)
        key = legacy.relative_to(self.root).as_posix().casefold()
        png = legacy.read_bytes()
        digest = hashlib.sha256(png).hexdigest()
        legacy.unlink()
        store = WeaponResults(self.root, "abcdef", "Bow", "Fire")
        store.set_result(key, 1, digest, *SKILLS)
        store.save()
        archive = ImageArchive(self.root, "Bow", "Fire")
        archive.add(png, digest)
        archive.save()
        self.capture(2, 0)
        choose = Mock(return_value=True)
        self.process({30: ["Jin Dahaad's Revolx", SKILLS[1]]}, choose_library_picture=choose)
        current, candidate = choose.call_args.args
        self.assertEqual((current.source, current.sha256), ("archive", digest))
        self.assertLess(current.score, 1.0)
        self.assertEqual(candidate.score, 1.0)
        self.assertEqual(self.library().get(*SKILLS).source, "ocr")
        self.assertTrue(archive.path.exists())
        self.assertEqual(len(self.library().migrated_archives), 1)
        preview = read_capture_image(self.root, key, digest, *SKILLS)
        self.assertEqual((preview.png, preview.exact), (png, True))

    def test_existing_archive_moves_into_element_folder(self):
        png = self.capture().read_bytes()
        digest = hashlib.sha256(png).hexdigest()
        archive = ImageArchive(self.root, "Bow", "Fire")
        archive.add(png, digest)
        archive.save()
        previous_path = self.root / "Bow" / archive.path.name
        archive.path.replace(previous_path)

        moved = ImageArchive(self.root, "Bow", "Fire")

        self.assertEqual(moved.path, self.root / "Bow" / "Fire" / previous_path.name)
        self.assertTrue(moved.path.is_file())
        self.assertFalse(previous_path.exists())
        self.assertEqual(moved.get(digest), png)

    def test_only_confirmed_valid_results_are_eligible(self):
        accepted = self.capture()
        skipped = self.capture(2, 100)
        invalid = self.capture(3)
        invalid.write_bytes(b"not a PNG")
        with patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr:
            ocr.return_value.extract_text.side_effect = [SKILLS, ["uncertain"]]
            self.assertEqual(process_captures(
                self.root, "Bow", "Fire", profile_suffix="abcdef",
                review_uncertain=Mock(return_value=None), maintain_library=True,
            ), (1, 2))
        eligible = find_archived_captures(self.root)
        self.assertEqual([item.path for item in eligible], [accepted])
        cleanup_archived_captures(eligible)
        self.assertTrue(skipped.exists())
        self.assertTrue(invalid.exists())

    def test_changed_source_or_missing_library_after_offer_preserves_source(self):
        path = self.capture()
        self.process()
        eligible = find_archived_captures(self.root)
        self.capture(value=255)
        self.assertFalse(find_archived_captures(self.root))
        with self.assertRaisesRegex(RuntimeError, "changed after cleanup"):
            cleanup_archived_captures(eligible)
        self.assertTrue(path.exists())
        self.capture()
        eligible = find_archived_captures(self.root)
        self.library_path.unlink()
        with self.assertRaisesRegex(RuntimeError, "No Skill Picture Library reference"):
            cleanup_archived_captures(eligible)
        self.assertTrue(path.exists())
        self.process()
        eligible = find_archived_captures(self.root)
        store = WeaponResults(self.root, "abcdef", "Bow", "Fire")
        store.records.clear()
        store.save()
        with self.assertRaisesRegex(RuntimeError, "saved result changed"):
            cleanup_archived_captures(eligible)
        self.assertTrue(path.exists())

    def test_library_atomic_failure_retains_source_and_retry_uses_cached_result(self):
        path = self.capture()
        original_replace = Path.replace

        def replace(source, target):
            if Path(target).name == LIBRARY_FILE_NAME:
                raise OSError("library locked")
            return original_replace(source, target)

        with patch.object(Path, "replace", replace):
            with self.assertRaisesRegex(OSError, "library locked"):
                self.process()
        self.assertFalse(self.library_path.exists())
        self.assertTrue(path.exists())
        self.assertFalse(find_archived_captures(self.root))
        self.assertFalse(list(self.root.parent.glob(".skill-pictures-*.tmp")))
        with patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr:
            self.assertEqual(process_captures(
                self.root, "Bow", "Fire", profile_suffix="abcdef",
                maintain_library=True,
            ), (1, 0))
            ocr.assert_not_called()
        self.assertEqual(self.library().get(*SKILLS).source, "result")
        self.assertEqual(len(find_archived_captures(self.root)), 1)

    def test_corrupt_library_is_explicit_and_never_deletes(self):
        path = self.capture()
        self.process()
        data = json.loads(self.library_path.read_text())
        for value in ("not base64", base64.b64encode(b"not png").decode()):
            data["pictures"][0]["png_base64"] = value
            self.library_path.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, "Invalid skill picture library"):
                find_archived_captures(self.root)
            self.assertTrue(path.exists())

    def test_missing_imported_images_have_no_fabricated_picture(self):
        with self.assertRaisesRegex(FileNotFoundError, "no archived or library picture"):
            read_capture_image(self.root, "bow/fire/abcdef_bo_fi_488.png", "a" * 64, *SKILLS)
        self.assertFalse(find_archived_captures(self.root))
        self.assertFalse(list(self.root.parent.rglob("*_images.json")))
        self.assertFalse(self.library_path.exists())

    def test_plan_covers_every_weapon_element_and_keeps_unprocessed_or_changed_pngs(self):
        fire = self.capture()
        self.process()
        ice = self.capture(element="Ice")
        with patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr:
            ocr.return_value.extract_text.return_value = SKILLS
            process_captures(self.root, "Bow", "Ice", profile_suffix=self.root.name)
        unknown = self.capture(2, value=200)
        changed = self.capture(element="Ice", value=90)
        plan = plan_capture_cleanup(self.root)
        self.assertEqual({capture.path for capture in plan.eligible}, {fire})
        self.assertEqual(dict(plan.kept), {
            unknown: "not processed yet", changed: "changed since it was processed",
        })
        self.assertEqual(cleanup_archived_captures(plan.eligible), 1)
        self.assertFalse(fire.exists())
        self.assertTrue(unknown.exists() and changed.exists() and ice == changed)


class ImageArchiveGuiTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.master = Path(temporary.name) / "master.json"
        master = patch("src.skill_reroller.skill_library.MASTER_PICTURE_LIBRARY", self.master)
        master.start()
        self.addCleanup(master.stop)

    def test_cleanup_deletes_processed_pngs_across_profile_and_keeps_unprocessed(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            profile = ProfileStore(root).create("Hunter")
            output = profile.output_dir(root)
            folder = capture_folder(output, "Bow", "Fire")
            folder.mkdir(parents=True)
            original = save_capture(
                folder, 1, np.zeros((90, 512, 3), dtype=np.uint8),
                filename_prefix=profile_capture_prefix(profile.folder, "Bow", "Fire"),
            )
            hammer_folder = capture_folder(output, "Hammer", "Water")
            hammer_folder.mkdir(parents=True)
            hammer = save_capture(
                hammer_folder, 1, np.zeros((90, 512, 3), dtype=np.uint8),
                filename_prefix=profile_capture_prefix(profile.folder, "Hammer", "Water"),
            )
            with patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr:
                ocr.return_value.extract_text.return_value = SKILLS
                process_captures(output, "Bow", "Fire", profile_suffix=profile.folder, maintain_library=True)
                process_captures(output, "Hammer", "Water", profile_suffix=profile.folder, maintain_library=True)
            unprocessed = save_capture(
                folder, 2, np.full((90, 512, 3), 255, dtype=np.uint8),
                filename_prefix=profile_capture_prefix(profile.folder, "Bow", "Fire"),
            )
            page = Mock(views=[], route="/process")
            page.go.side_effect = lambda value: (
                setattr(page, "route", value), page.on_route_change(None),
            )
            with patch("src.skill_reroller.gui.OUTPUT_DIR", str(root)):
                create_app(page)
            controls = list(walk(page.views[0]))
            self.assertFalse(any(getattr(c, "value", None) == "PNG cleanup selection" for c in controls))
            cleanup = next(c for c in controls if isinstance(c, ft.TextButton)
                           and c.text == "Clean up processed PNGs")
            dialogs = []

            def opened(dialog):
                if not isinstance(dialog, ft.AlertDialog):
                    return
                dialogs.append(dialog)
                text = "\n".join(c.value for c in walk(dialog.content) if isinstance(c, ft.Text))
                self.assertIn("ALL 2 processed .png files", text)
                self.assertIn("Bow / Fire: 1", text)
                self.assertIn("Hammer / Water: 1", text)
                self.assertIn("not processed yet", text)
                self.assertTrue(dialog.actions[2].disabled)
                dialog.actions[1].on_click(None)
                self.assertFalse(dialog.actions[2].disabled)
                dialog.actions[2].on_click(None)

            with (
                patch.object(page, "open", side_effect=opened),
                patch("src.skill_reroller.gui.threading.Thread", side_effect=lambda target, daemon: Mock(start=target)),
            ):
                cleanup.on_click(None)
            self.assertEqual(len(dialogs), 1)
            self.assertFalse(original.exists() or hammer.exists())
            self.assertTrue(unprocessed.exists())
            self.assertFalse(cleanup.disabled)

    def test_search_preview_reconstructs_cleaned_png_without_recreating_file(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            profile = ProfileStore(root).create("Hunter")
            output = profile.output_dir(root)
            folder = capture_folder(output, "Bow", "Fire")
            folder.mkdir(parents=True)
            path = save_capture(
                folder, 1, np.zeros((90, 512, 3), dtype=np.uint8),
                filename_prefix=profile_capture_prefix(profile.folder, "Bow", "Fire"),
            )
            original = path.read_bytes()
            with patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr:
                ocr.return_value.extract_text.return_value = SKILLS
                process_captures(output, "Bow", "Fire", profile_suffix=profile.folder, maintain_library=True)
            cleanup_archived_captures(find_archived_captures(output))
            page = Mock(views=[], route="/search")
            page.go.side_effect = lambda value: (
                setattr(page, "route", value), page.on_route_change(None),
            )
            with patch("src.skill_reroller.gui.OUTPUT_DIR", str(root)):
                create_app(page)
            controls = list(walk(page.views[0]))
            for label, value in (("Weapon type", "Bow"), ("Element / status", "Fire")):
                next(c for c in controls if getattr(c, "hint_text", None) == label).value = value
            next(c for c in controls if isinstance(c, ft.Dropdown)
                 and c.hint_text == "Primary Skill").value = SKILLS[0]
            next(c for c in controls if isinstance(c, ft.ElevatedButton)
                 and c.text == "Find weapons").on_click(None)
            next(c for c in walk(page.views[0]) if isinstance(c, ft.ElevatedButton)
                 and c.text == "Preview").on_click(None)
            dialog = page.open.call_args.args[0]
            image = next(c for c in walk(dialog.content) if isinstance(c, ft.Image))
            self.assertEqual(base64.b64decode(image.src_base64), original)
            self.assertFalse(path.exists())

    def test_processing_does_not_replace_master_or_offer_a_better_reading(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            profile = ProfileStore(root).create("Hunter")
            output = profile.output_dir(root)
            folder = capture_folder(output, "Bow", "Fire")
            folder.mkdir(parents=True)
            for index, value in ((1, 0), (2, 50)):
                save_capture(
                    folder, index, np.full((90, 512, 3), value, dtype=np.uint8),
                    filename_prefix=profile_capture_prefix(profile.folder, "Bow", "Fire"),
                )
            with patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr:
                ocr.return_value.extract_text.side_effect = lambda image, skill_lines: (
                    ["Jin Dahaad's Revolx", SKILLS[1]] if image[0, 0, 0] == 0 else ["???"]
                )
                process_captures(output, "Bow", "Fire", profile_suffix=profile.folder, maintain_library=True)
            local = SkillPictureLibrary(root)
            png = local.get(*SKILLS).png
            local.path.rename(self.master)
            before = self.master.read_bytes()
            page = Mock(views=[], route="/process")
            page.go.side_effect = lambda value: (
                setattr(page, "route", value), page.on_route_change(None),
            )
            with patch("src.skill_reroller.gui.OUTPUT_DIR", str(root)):
                create_app(page)
            controls = list(walk(page.views[0]))
            button = next(c for c in controls if isinstance(c, ft.ElevatedButton) and c.text == "Process selected PNG's")
            dialogs = []

            def opened(dialog):
                if isinstance(dialog, ft.AlertDialog) and dialog.title.value.startswith("Update skill picture"):
                    dialogs.append(dialog)
                    self.assertEqual(len([c for c in walk(dialog.content) if isinstance(c, ft.Image)]), 2)
                    dialog.actions[1].on_click(None)

            with (
                patch.object(page, "open", side_effect=opened),
                patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr,
                patch("src.skill_reroller.gui.threading.Thread", side_effect=lambda target, daemon: Mock(start=target)),
            ):
                ocr.return_value.extract_text.return_value = SKILLS
                button.on_click(None)
                ocr.return_value.extract_text.assert_called_once()
            self.assertEqual(len(dialogs), 0)
            self.assertTrue(button.disabled)
            self.assertEqual(self.master.read_bytes(), before)
            self.assertFalse(local.path.exists())
            fallback = read_capture_image(output, "bow/fire/missing.png", "a" * 64, *SKILLS)
            self.assertEqual((fallback.png, fallback.exact), (png, False))

    def test_processing_never_prompts_then_separate_cleanup_confirms_and_deletes(self):
        for route in ("/process",):
            with self.subTest(route=route), TemporaryDirectory() as temporary:
                root = Path(temporary)
                profile = ProfileStore(root).create("Hunter")
                output = profile.output_dir(root)
                folder = capture_folder(output, "Bow", "Fire")
                folder.mkdir(parents=True)
                path = save_capture(
                    folder, 1, np.zeros((90, 512, 3), dtype=np.uint8),
                    filename_prefix=profile_capture_prefix(profile.folder, "Bow", "Fire"),
                )
                with patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr:
                    ocr.return_value.extract_text.return_value = SKILLS
                    process_captures(output, "Bow", "Fire", profile_suffix=profile.folder, maintain_library=True)
                SkillPictureLibrary(root).path.rename(self.master)
                save_capture(
                    folder, 1, np.full((90, 512, 3), 25, dtype=np.uint8),
                    filename_prefix=profile_capture_prefix(profile.folder, "Bow", "Fire"),
                )
                page = Mock(views=[], route=route)
                page.go.side_effect = lambda value: (
                    setattr(page, "route", value), page.on_route_change(None),
                )
                with patch("src.skill_reroller.gui.OUTPUT_DIR", str(root)):
                    create_app(page)
                controls = list(walk(page.views[0]))
                for label, value in (("Weapon type", "Bow"), ("Element / status", "Fire")):
                    for control in controls:
                        if getattr(control, "label", None) == label:
                            control.value = value
                button = next(c for c in controls if isinstance(c, ft.ElevatedButton)
                              and c.text == "Process selected PNG's")
                cleanup = next(c for c in controls if isinstance(c, ft.TextButton)
                               and c.text == "Clean up processed PNGs")
                dialogs = []
                decision = [0]

                def opened(dialog):
                    if not isinstance(dialog, ft.AlertDialog):
                        return
                    self.assertEqual(dialog.title.value, "Clean up processed PNGs?")
                    self.assertTrue(path.exists())
                    self.assertEqual(len(find_archived_captures(output)), 1)
                    warning = "\n".join(c.value for c in walk(dialog.content) if isinstance(c, ft.Text))
                    self.assertIn(f"profile {profile.folder}, across every weapon and element", warning)
                    self.assertIn("Bow / Fire: 1", warning)
                    self.assertIn("permanently delete ALL 1 processed .png", warning)
                    page.go("/")
                    self.assertEqual(page.route, route)
                    dialogs.append(dialog)
                    self.assertTrue(dialog.actions[2].disabled)
                    if decision[0] == 2:
                        dialog.actions[1].on_click(None)
                        self.assertFalse(dialog.actions[2].disabled)
                    dialog.actions[decision[0]].on_click(None)

                with (
                    patch.object(page, "open", side_effect=opened),
                    patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr,
                    patch("src.skill_reroller.gui.threading.Thread", side_effect=lambda target, daemon: Mock(start=target)),
                ):
                    ocr.return_value.extract_text.return_value = SKILLS
                    button.on_click(None)
                    self.assertEqual(len(dialogs), 0)
                    self.assertTrue(path.exists())
                    cleanup.on_click(None)
                    self.assertEqual(len(dialogs), 1)
                    self.assertTrue(path.exists())
                    decision[0] = 2
                    cleanup.on_click(None)
                    self.assertEqual(len(dialogs), 2)
                    self.assertFalse(path.exists())
                    cleanup.on_click(None)
                    self.assertEqual(len(dialogs), 2)
                self.assertFalse(cleanup.disabled)
                self.assertEqual(len(WeaponResults(output, profile.folder, "Bow", "Fire").records), 1)


if __name__ == "__main__":
    unittest.main()
