import time
import logging
from collections.abc import Callable
import cv2
import re
import keyboard
from pathlib import Path
from datetime import datetime
from difflib import SequenceMatcher
from .capture_batch import (
    capture_folder, character_table_filename, profile_capture_prefix, save_capture,
    validate_character_name,
)
from .config import (
    COORDINATES,
    DELAYS,
    OUTPUT_DIR,
    TARGET_COMBINATIONS,
    MATCH_THRESHOLD,
    MAX_ATTEMPTS,
    STOP_KEY,
    REPORT_NAME,
    SERIES_SKILLS,
    GROUP_SKILLS,
)
from .ocr_handler import OCRHandler
from .screen_reader import ScreenReader
from .input_manager import InputManager
from .table_manager import TableManager
from .utils import calculate_similarity


ALL_SKILLS = SERIES_SKILLS + GROUP_SKILLS


class GameLogic:
    def __init__(
        self,
        max_attempts: int = MAX_ATTEMPTS,
        timestamp: str = None,
        target_combination: list = None,
        stop_on_match: bool = True,
        return_to_title: bool = True,
        weapon_name: str = "Unknown",
        weapon_element: str = "Unknown",
        confirmed_count: int = 0,
        *,
        output_dir: str | Path = OUTPUT_DIR,
        capture_start_index: int | None = None,
        character_name: str | None = None,
        profile_suffix: str | None = None,
        on_stop_requested: Callable[[], None] | None = None,
        on_reroll_started: Callable[[], None] | None = None,
        reroll_delay: float | None = None,
    ):
        self.logger = logging.getLogger(__name__)
        if timestamp is None:
            timestamp = datetime.now().strftime("%Y%m%d%H%M%S")
        self.output_dir = Path(output_dir)
        self.character_name = (
            validate_character_name(character_name) if character_name is not None else None
        )
        if capture_start_index is not None and capture_start_index < 1:
            raise ValueError("Starting run index must be at least 1.")
        self.capture_start_index = capture_start_index
        self.captures_saved = 0

        self.session_timestamp = timestamp

        self.initial_materials = []
        self.history = []

        self.current_session_results = []

        self.total_points_start = 0
        if weapon_name is None:
            weapon_name = "Unknown"
        if weapon_element is None:
            weapon_element = "Unknown"

        self.weapon_name = weapon_name
        self.weapon_element = weapon_element
        self.capture_filename_prefix = (
            profile_capture_prefix(profile_suffix, weapon_name, weapon_element)
            if profile_suffix is not None else None
        )
        self.session_dir = self.output_dir / weapon_name / weapon_element.replace(" / ", " - ")
        self.confirmed_count = confirmed_count

        self.max_attempts = max_attempts
        self.current_attempt = 0
        self.stop_requested = False
        self.on_stop_requested = on_stop_requested
        self.on_reroll_started = on_reroll_started
        self.reroll_delay = (
            DELAYS["REROLL_ANIMATION"] if reroll_delay is None else float(reroll_delay)
        )

        self.stop_on_match = stop_on_match
        self.return_to_title_enabled = return_to_title

        # Configure target combinations.
        if target_combination is not None:
            self.target_combinations = target_combination
        else:
            self.target_combinations = (
                [] if capture_start_index is not None else TARGET_COMBINATIONS
            )

        self.ocr = OCRHandler()
        self.screen_reader = ScreenReader()
        self.input_manager = InputManager()

        self.logger.info(
            f"GameLogic initialized. Weapon: {self.weapon_name} ({self.weapon_element}), ConfirmedCount: {self.confirmed_count}"
        )

    def run(self):
        self.input_manager.focus_window(required=True)
        available_attempts = self._calculate_available_attempts()

        if self.max_attempts == 0:
            self.max_attempts = available_attempts
            self.logger.info(
                f"Mode: Auto (0). Max attempts set to {self.max_attempts} based on materials."
            )
        else:
            self.logger.info(
                f"Mode: Manual ({self.max_attempts}). Available materials for: {available_attempts} attempts."
            )
            if self.max_attempts > available_attempts:
                self.logger.warning(
                    f"Warning: Configured attempts ({self.max_attempts}) exceeds available materials ({available_attempts}). Capping to {available_attempts}."
                )
                self.max_attempts = available_attempts

        self.logger.info(
            f"Starting reroll loop. Press '{STOP_KEY}' to stop gracefully."
        )
        self.logger.info("Sequence: G -> Space -> Space -> Wait -> Up -> Space")

        start_index = self.capture_start_index
        stopped_on_match = False
        folder = None
        if start_index is not None:
            folder = capture_folder(self.output_dir, self.weapon_name, self.weapon_element)
            folder.mkdir(parents=True, exist_ok=True)

        try:
            for i in range(self.max_attempts):
                # Check for the stop key.
                if self._check_stop_key():
                    break

                self.current_attempt = i + 1
                self.logger.info(
                    f"--- Attempt {self.current_attempt} / {self.max_attempts} ---"
                )

                # Perform the reroll.
                self._perform_reroll_action()
                if self.on_reroll_started is not None:
                    self.on_reroll_started()

                interrupted = self._sleep_with_check(
                    self.reroll_delay, finish_on_stop=folder is not None,
                )
                if interrupted and folder is None:
                    break

                if folder is not None and start_index is not None:
                    self._check_stop_key()
                    image = self.screen_reader.get_skill_area_image()
                    try:
                        if self.ocr.has_unrevealed_skills(image):
                            raise RuntimeError(
                                "Question-mark skill placeholder detected; the weapon "
                                "may not have rerolled."
                            )
                    except RuntimeError as error:
                        diagnostics = folder / "diagnostics"
                        diagnostics.mkdir(parents=True, exist_ok=True)
                        diagnostic_path = save_capture(
                            diagnostics, start_index + i, image, self.character_name,
                            filename_prefix=self.capture_filename_prefix,
                        )
                        raise RuntimeError(
                            f"Capture stopped at index {start_index + i}: {error} "
                            f"Diagnostic saved to {diagnostic_path}. "
                            "No further game inputs were sent."
                        ) from error
                    save_capture(
                        folder, start_index + i, image, self.character_name,
                        filename_prefix=self.capture_filename_prefix,
                    )
                    self.captures_saved += 1
                    self._check_stop_key()
                    if self.target_combinations:
                        skills = self.ocr.extract_text(image, skill_lines=True)
                        is_target, _ = self._check_combination_target(skills)
                        if is_target:
                            self.logger.info("Target combination found at index %s.", start_index + i)
                            if self.stop_on_match:
                                self.logger.info("Stopping at confirmation screen; capture saved.")
                                stopped_on_match = True
                                break
                    self.input_manager.select_no_and_confirm()
                    if self._check_stop_key():
                        break
                    continue

                # Detect skills.
                skills = self._analyze_result()

                skills_str_for_csv = "+".join(skills) if skills else ""
                self.current_session_results.append(skills_str_for_csv)

                self.logger.info(f"Detected skills: {skills}")

                # Check for a target match.
                is_target, is_exact_match = self._check_combination_target(skills)

                self.history.append(
                    {
                        "attempt": self.current_attempt,
                        "skills": skills,
                        "target": is_target,
                        "timestamp": datetime.now().strftime("%H:%M:%S"),
                    }
                )

                if self.target_combinations:
                    if is_target:
                        self.logger.info("!!! TARGET COMBINATION FOUND !!!")
                        self._save_screenshot(
                            skills, prefix="", exact_match=is_exact_match
                        )
                        self.logger.info(f"Target found: {skills}.")

                        if self.stop_on_match:
                            self.logger.info(
                                "Stop on Match enabled. Stopping at confirmation screen."
                            )
                            break
                        else:
                            self.logger.info("Stop on Match disabled. Continuing...")
                            # Continue to the next attempt.
                            self.logger.info("Discarding result and continuing...")
                            self.input_manager.select_no_and_confirm()
                    else:
                        self.logger.info("Target not matched. Continuing...")
                        # Continue to the next attempt.
                        self.logger.info("Discarding result and continuing...")
                        self.input_manager.select_no_and_confirm()
                else:
                    if skills:
                        self._save_screenshot(skills)
                    # Continue to the next attempt.
                    self.logger.info("Discarding result and continuing...")
                    self.input_manager.select_no_and_confirm()

            self.logger.info("Loop finished.")

            if not self.stop_requested:
                if self.return_to_title_enabled and not stopped_on_match:
                    self.logger.info(
                        "Attempts exhausted or target found. Executing return_to_title sequence."
                    )
                    self.input_manager.return_to_title()
                else:
                    self.logger.info(
                        "Return to title disabled. Staying on current screen."
                    )
            else:
                self.logger.info("Process interrupted. Skipping return_to_title.")

        except KeyboardInterrupt:
            self.logger.info("Stopped by user (Ctrl+C).")
            self.stop_requested = True
        except Exception as e:
            self.logger.error(f"An error occurred: {e}", exc_info=True)
            self.stop_requested = True
            if start_index is not None:
                raise
        finally:
            if start_index is None:
                self._finalize()

    def _check_stop_key(self) -> bool:
        if self.stop_requested:
            return True
        if keyboard.is_pressed(STOP_KEY):
            self.logger.info(
                "Stop key '%s' pressed. Finishing any active capture before stopping.",
                STOP_KEY,
            )
            self.stop_requested = True
            if self.on_stop_requested is not None:
                try:
                    self.on_stop_requested()
                except Exception:
                    self.logger.exception("Stop notification failed")
            return True
        return False

    def _sleep_with_check(
        self, duration: float, interval: float = 0.1, *, finish_on_stop: bool = False,
    ) -> bool:
        end_time = time.time() + duration
        while time.time() < end_time:
            if self._check_stop_key() and not finish_on_stop:
                return True
            time.sleep(min(interval, end_time - time.time()))
        return self.stop_requested

    def _calculate_available_attempts(self) -> int:
        self.logger.info("Calculating available attempts from materials...")
        full_img = self.screen_reader.capture_screen()

        total_points = 0
        self.initial_materials = []

        for i, area in enumerate(COORDINATES["MATERIAL_ROWS"]):
            cropped = self.screen_reader.crop_from_rect(full_img, area)
            texts = self.ocr.extract_text(cropped)
            self.logger.info(f"Row {i+1} texts: {texts}")

            numbers = []
            for t in texts:
                nums = re.findall(r"\d+", t)
                for n in nums:
                    numbers.append(int(n))

            if len(numbers) >= 2:
                val = numbers[0]
                count = numbers[1]
                if val not in [250, 500]:
                    self.logger.warning(f"Unexpected point value: {val}.")

                points = val * count
                total_points += points
                self.initial_materials.append(
                    {"row": i + 1, "value": val, "count": count, "subtotal": points}
                )
                self.logger.info(f"Row {i+1}: {val} pts * {count} items = {points} pts")
            else:
                self.logger.warning(
                    f"Could not detect 2 numbers in row {i+1}. Detected: {numbers}"
                )

        if total_points > 0:
            calc = total_points // 1500
            self.logger.info(
                f"Total Points: {total_points}. Calculated Max Attempts: {calc}"
            )
            self.total_points_start = total_points
            return calc
        else:
            self.logger.error("Failed to calculate points using OCR.")
            # Save a debug image.
            try:
                self.session_dir.mkdir(parents=True, exist_ok=True)
                debug_path = self.session_dir / "debug_failed_calc.jpg"
                cv2.imwrite(str(debug_path), full_img)
                self.logger.error(
                    f"Saved debug screenshot to {debug_path} for investigation."
                )
            except Exception as e:
                self.logger.error(f"Failed to save debug screenshot: {e}")

            raise RuntimeError(
                "Could not calculate max attempts from screen. Check debug image."
            )

    def _perform_reroll_action(self):
        self.input_manager.execute_reroll_sequence()

    def _analyze_result(self) -> list[str]:
        cropped_img = self.screen_reader.get_skill_area_image()
        skills = self.ocr.extract_text(cropped_img, skill_lines=True)
        valid_skills = [s.strip() for s in skills if s.strip()]
        return valid_skills

    def _check_combination_target(
        self, detected_skills: list[str]
    ) -> tuple[bool, bool]:
        if not self.target_combinations:
            return False, False

        for combination in self.target_combinations:
            all_match_in_combo = True
            all_exact_match = True

            for target_skill in combination:
                found_this_skill = False
                found_exact_skill = False

                for detected in detected_skills:
                    if self._is_fuzzy_match(target_skill, detected):
                        # Verify that the detected text is actually the target skill.
                        # Check whether another skill in the full list is a closer match.
                        score_target = calculate_similarity(detected, target_skill)

                        best_match_other_score = 0.0
                        best_match_other_skill = ""

                        for skill in ALL_SKILLS:
                            if skill == target_skill:
                                continue

                            score = calculate_similarity(detected, skill)
                            if score > best_match_other_score:
                                best_match_other_score = score
                                best_match_other_skill = skill

                        # Treat the detection as a false positive if another skill is clearly closer.
                        # Keep it as a possible target when the scores are tied.
                        if best_match_other_score > score_target:
                            self.logger.info(
                                f"Filtered out false positive: '{detected}' matched '{target_skill}' ({score_target:.2f}) "
                                f"but matches '{best_match_other_skill}' ({best_match_other_score:.2f}) better."
                            )
                            continue

                        found_this_skill = True
                        if target_skill in detected:
                            found_exact_skill = True
                        break

                if not found_this_skill:
                    all_match_in_combo = False
                    break

                if not found_exact_skill:
                    all_exact_match = False

            if all_match_in_combo:
                self.logger.info(f"Combination Matched: {combination}")
                return True, all_exact_match

        return False, False

    def _is_fuzzy_match(self, target: str, skill: str) -> bool:
        if target in skill:
            return True

        len_t = len(target)
        len_s = len(skill)

        if len_s < len_t:
            ratio = SequenceMatcher(None, target, skill).ratio()
            return ratio >= MATCH_THRESHOLD

        for i in range(len_s - len_t + 1):
            window = skill[i : i + len_t]
            ratio = SequenceMatcher(None, target, window).ratio()
            if ratio >= MATCH_THRESHOLD:
                return True
        return False

    def _save_screenshot(
        self, skills: list[str], prefix: str = "", exact_match: bool = True
    ):
        safe_skills = (
            "+".join(skills).replace("/", "_").replace("\\", "_").replace(":", "_")
        )
        if len(safe_skills) > 50:
            safe_skills = safe_skills[:50] + "..."

        suffix = "" if exact_match else " (possible OCR false positive)"
        filename = f"{prefix}Attempt {self.current_attempt} {safe_skills}{suffix}.jpg"
        profile_prefix = f"{self.character_name}_" if self.character_name else ""
        filepath = self.session_dir / f"{profile_prefix}{self.session_timestamp}_{filename}"

        full_img = self.screen_reader.capture_screen()

        try:
            self.session_dir.mkdir(parents=True, exist_ok=True)
            success, encoded_img = cv2.imencode(".jpg", full_img)
            if success:
                # Write in binary mode to support non-ASCII filenames.
                with open(filepath, "wb") as f:
                    f.write(encoded_img)
                self.logger.info(f"Screenshot saved: {filepath}")
            else:
                self.logger.error(f"Failed to encode image for: {filepath}")
        except Exception as e:
            self.logger.error(f"Failed to save screenshot: {e}")

    def _finalize(self):
        self.logger.info("Finishing process...")

        if self.current_session_results:
            self.logger.info(
                f"Updating table with {len(self.current_session_results)} results..."
            )
            try:
                TableManager(
                    self.output_dir, character_table_filename(self.character_name)
                ).update_table(
                    weapon=self.weapon_name,
                    element=self.weapon_element,
                    new_results=self.current_session_results,
                    confirmed_count=self.confirmed_count,
                )
            except Exception as e:
                self.logger.error(f"Failed to update table: {e}", exc_info=True)
        else:
            self.logger.warning("No results to update in table.")

        self._generate_report()

    def _generate_report(self):
        profile_prefix = f"{self.character_name}_" if self.character_name else ""
        report_path = self.session_dir / f"{profile_prefix}{self.session_timestamp}_{REPORT_NAME}.md"
        try:
            self.session_dir.mkdir(parents=True, exist_ok=True)
            with open(report_path, "w", encoding="utf-8") as f:
                f.write(f"# {REPORT_NAME}\n\n")
                f.write(f"- **Run timestamp**: {self.session_timestamp}\n")
                if self.character_name:
                    f.write(f"- **Character**: {self.character_name}\n")
                f.write(f"- **Weapon**: {self.weapon_name}\n")
                f.write(f"- **Element**: {self.weapon_element}\n")
                f.write(f"- **Starting total points**: {self.total_points_start}\n")
                f.write(f"- **Reroll attempts**: {self.current_attempt}\n")
                f.write(f"- **Target combinations**:\n")
                if self.target_combinations:
                    for combo in self.target_combinations:
                        f.write(f"  - {combo}\n")
                else:
                    f.write("  - (none)\n")
                f.write("\n")

                f.write("## Material Status\n\n")
                f.write("| Row | Unit value | Quantity | Subtotal |\n")
                f.write("| :--- | :--- | :--- | :--- |\n")
                for mat in self.initial_materials:
                    f.write(
                        f"| {mat['row']} | {mat['value']} | {mat['count']} | {mat['subtotal']} |\n"
                    )
                if not self.initial_materials:
                    f.write("| - | - | - | - |\n")
                f.write("\n")

                f.write("## Reroll History\n\n")
                f.write("| Attempt | Time | Detected Skills | Target Match |\n")
                f.write("| :--- | :--- | :--- | :--- |\n")
                for entry in self.history:
                    skills_str = (
                        ", ".join(entry["skills"]) if entry["skills"] else "(none)"
                    )
                    target_mark = "**yes**" if entry["target"] else "-"
                    safe_skills = skills_str.replace("\n", " ")
                    f.write(
                        f"| {entry['attempt']} | {entry['timestamp']} | {safe_skills} | {target_mark} |\n"
                    )
        except Exception as e:
            self.logger.error(f"Failed to generate report: {e}")
