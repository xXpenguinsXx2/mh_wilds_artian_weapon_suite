from difflib import SequenceMatcher


def is_fuzzy_match(target: str, skill: str, threshold: float) -> bool:
    """
    Determine whether the target text is contained in or similar to the skill text.
    """
    if target in skill:
        return True

    len_t = len(target)
    len_s = len(skill)

    if len_s < len_t:
        ratio = SequenceMatcher(None, target, skill).ratio()
        return ratio >= threshold

    # Compare similarity using a sliding window.
    for i in range(len_s - len_t + 1):
        window = skill[i : i + len_t]
        ratio = SequenceMatcher(None, target, window).ratio()
        if ratio >= threshold:
            return True
    return False


def calculate_similarity(text1: str, text2: str) -> float:
    """
    Calculate the similarity between two strings (0.0–1.0).
    """
    return SequenceMatcher(None, text1, text2).ratio()


def closest_skill(text: str, skills: list[str]) -> tuple[str | None, float]:
    normalized = " ".join(text.casefold().split())
    if not normalized or not skills:
        return None, 0.0
    best = max(
        skills,
        key=lambda skill: calculate_similarity(normalized, " ".join(skill.casefold().split())),
    )
    score = calculate_similarity(normalized, " ".join(best.casefold().split()))
    return best, score


def suggest_skill(text: str, skills: list[str]) -> str | None:
    best, score = closest_skill(text, skills)
    return best if score >= 0.75 else None


def confident_skill(text: str, skills: list[str]) -> str | None:
    best, score = closest_skill(text, skills)
    return best if score > 0.90 else None
