import unittest

from src.skill_reroller.utils import calculate_similarity, confident_skill, suggest_skill


class SkillSuggestionTests(unittest.TestCase):
    def test_auto_accept_requires_strictly_more_than_90_percent(self):
        skill = "abcdefghijklmnopqrst"
        boundary = "abcdefghijklmnopqrXX"
        self.assertEqual(calculate_similarity(boundary, skill), 0.90)
        self.assertIsNone(confident_skill(boundary, [skill]))
        self.assertEqual(confident_skill(skill + "s", [skill]), skill)
        self.assertEqual(confident_skill("abcdefghijklmnopqrsX", [skill]), skill)
        self.assertIsNone(confident_skill("abcdefghijklmnopqXXX", [skill]))
        self.assertIsNone(confident_skill("", [skill]))
        self.assertEqual(confident_skill("  LORD'S   FURY ", ["Lord's Fury"]), "Lord's Fury")

    def test_exact_and_duplicated_letter_select_valid_skill(self):
        skills = ["Blangonga's Spirit", "Gogmapocalypse", "Arkveld's Hunger"]
        self.assertEqual(suggest_skill("Blangonga'ss Spirit", skills), skills[0])
        self.assertEqual(suggest_skill("Gogmapocalypse", skills), skills[1])

    def test_threshold_is_inclusive_and_applied_to_full_text(self):
        self.assertEqual(suggest_skill("abce", ["abcd"]), "abcd")
        self.assertIsNone(suggest_skill("abxx", ["abcd"]))
        self.assertIsNone(suggest_skill("Spirit", ["Blangonga's Spirit"]))

    def test_selects_best_candidate_not_first_passing_candidate(self):
        self.assertEqual(suggest_skill("abcde", ["abcd", "abcde"]), "abcde")

    def test_normalizes_case_and_whitespace_but_returns_canonical_name(self):
        self.assertEqual(
            suggest_skill("  LORD'S   FURY  ", ["Lord's Favor", "Lord's Fury"]),
            "Lord's Fury",
        )

    def test_empty_or_unrelated_text_does_not_select(self):
        for text, skills in (("", ["abcd"]), ("   ", ["abcd"]), ("xyz", ["abcd"]), ("abc", [])):
            with self.subTest(text=text, skills=skills):
                self.assertIsNone(suggest_skill(text, skills))


if __name__ == "__main__":
    unittest.main()
