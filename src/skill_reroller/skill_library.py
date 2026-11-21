"""Shared reference pictures: at most one PNG per Primary + Secondary skill pair."""

import base64
import binascii
from collections.abc import Callable
from dataclasses import dataclass
import hashlib
import json
import logging
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

import cv2
import numpy as np

from .config import ELEMENTS, GROUP_SKILLS, SERIES_SKILLS, WEAPONS
from .utils import calculate_similarity
from .weapon_results import WeaponResults


LIBRARY_FILE_NAME = "skill_picture_library.json"
MASTER_PICTURE_LIBRARY = Path(__file__).resolve().parents[2] / "data" / "master_skill_picture_library.json"
SOURCES = ("ocr", "manual", "archive", "result")


def validate_png(data: bytes, digest: str) -> None:
    if (
        not re.fullmatch(r"[0-9a-f]{64}", digest)
        or hashlib.sha256(data).hexdigest() != digest
        or not data.startswith(b"\x89PNG\r\n\x1a\n")
        or cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_UNCHANGED) is None
    ):
        raise ValueError(f"Invalid PNG or SHA-256 mismatch: {digest}")


def _normalize(text: str) -> str:
    return " ".join(text.casefold().split())


def picture_scores(texts: list[str] | None, primary: str, secondary: str) -> tuple[float | None, float | None]:
    """OCR likeness of each skill line to the skill it was recorded as (None when unread)."""
    if texts is None:
        return None, None
    return tuple(
        calculate_similarity(_normalize(texts[index]), _normalize(skill)) if index < len(texts) else 0.0
        for index, skill in enumerate((primary, secondary))
    )


@dataclass(frozen=True)
class SkillPicture:
    primary: str
    secondary: str
    sha256: str
    png: bytes
    primary_score: float | None
    secondary_score: float | None
    source: str
    origin: str

    @property
    def score(self) -> float | None:
        if self.primary_score is None or self.secondary_score is None:
            return None
        return (self.primary_score + self.secondary_score) / 2


class SkillPictureLibrary:
    """Lossless reference PNGs stored once for every profile, weapon, and element."""

    def __init__(self, output_root: Path, *, reference_only: bool = False):
        self.root = Path(output_root)
        self.path = MASTER_PICTURE_LIBRARY if reference_only and MASTER_PICTURE_LIBRARY.is_file() else (
            self.root / LIBRARY_FILE_NAME
        )
        self.pictures: dict[tuple[str, str], SkillPicture] = {}
        self.declined: dict[tuple[str, str], dict[str, float]] = {}
        self.migrated_archives: dict[str, str] = {}
        self.dirty = False
        if not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if (
                not isinstance(data, dict) or type(data.get("schema_version")) is not int
                or data["schema_version"] != 1 or not isinstance(data.get("pictures"), list)
                or not isinstance(data.get("declined", []), list)
                or not isinstance(data.get("migrated_archives", {}), dict)
            ):
                raise ValueError("Invalid library metadata.")
            for item in data["pictures"]:
                picture = self._read_picture(item)
                pair = (picture.primary, picture.secondary)
                if pair in self.pictures:
                    raise ValueError(f"Duplicate picture for {pair[0]} + {pair[1]}.")
                self.pictures[pair] = picture
            for item in data.get("declined", []):
                if (
                    not isinstance(item, dict) or set(item) != {"primary", "secondary", "sha256", "score"}
                    or item["primary"] not in SERIES_SKILLS or item["secondary"] not in GROUP_SKILLS
                    or not isinstance(item["sha256"], str)
                    or not re.fullmatch(r"[0-9a-f]{64}", item["sha256"])
                    or type(item["score"]) not in (int, float) or not 0 <= item["score"] <= 1
                ):
                    raise ValueError("Invalid declined picture entry.")
                self.declined.setdefault(
                    (item["primary"], item["secondary"]), {},
                )[item["sha256"]] = float(item["score"])
            for name, stamp in data.get("migrated_archives", {}).items():
                if not isinstance(name, str) or not isinstance(stamp, str):
                    raise ValueError("Invalid migrated archive entry.")
                self.migrated_archives[name] = stamp
        except (ValueError, TypeError, KeyError, binascii.Error) as ex:
            raise ValueError(f"Invalid skill picture library {self.path}: {ex}") from ex

    @staticmethod
    def _read_picture(item) -> SkillPicture:
        fields = {
            "primary", "secondary", "sha256", "png_base64",
            "primary_score", "secondary_score", "source", "origin",
        }
        if not isinstance(item, dict) or set(item) != fields:
            raise ValueError("Invalid picture entry.")
        if item["primary"] not in SERIES_SKILLS or item["secondary"] not in GROUP_SKILLS:
            raise ValueError("Picture entry has an unknown skill.")
        if item["source"] not in SOURCES or not isinstance(item["origin"], str):
            raise ValueError("Invalid picture source.")
        scores = (item["primary_score"], item["secondary_score"])
        if (scores[0] is None) != (scores[1] is None) or any(
            score is not None and (type(score) not in (int, float) or not 0 <= score <= 1)
            for score in scores
        ):
            raise ValueError("Invalid picture scores.")
        if not isinstance(item["png_base64"], str) or not isinstance(item["sha256"], str):
            raise ValueError("Invalid picture encoding.")
        png = base64.b64decode(item["png_base64"], validate=True)
        validate_png(png, item["sha256"])
        return SkillPicture(
            item["primary"], item["secondary"], item["sha256"], png,
            None if scores[0] is None else float(scores[0]),
            None if scores[1] is None else float(scores[1]),
            item["source"], item["origin"],
        )

    def get(self, primary: str, secondary: str) -> SkillPicture | None:
        return self.pictures.get((primary, secondary))

    def offer(self, picture: SkillPicture) -> str:
        """Add a missing pair, or report whether this picture reads better than the reference."""
        if picture.primary not in SERIES_SKILLS or picture.secondary not in GROUP_SKILLS:
            raise ValueError("Library pictures need a valid Primary and Secondary skill.")
        validate_png(picture.png, picture.sha256)
        pair = (picture.primary, picture.secondary)
        current = self.pictures.get(pair)
        if current is None:
            self.pictures[pair] = picture
            self.dirty = True
            return "added"
        declined = self.declined.get(pair, {})
        if current.sha256 == picture.sha256 or picture.sha256 in declined:
            return "known"
        if picture.score is None:
            return "ignored"
        # Once a reading was declined, only a strictly better reading is worth asking about.
        if declined and picture.score <= max(declined.values()):
            return "known"
        if current.score is None:
            return "unscored"
        return "better" if picture.score > current.score else "ignored"

    def set_scores(
        self, primary: str, secondary: str, scores: tuple[float | None, float | None],
    ) -> None:
        current = self.pictures[(primary, secondary)]
        self.pictures[(primary, secondary)] = SkillPicture(
            current.primary, current.secondary, current.sha256, current.png,
            scores[0], scores[1], current.source, current.origin,
        )
        self.dirty = True

    def replace(self, picture: SkillPicture) -> None:
        validate_png(picture.png, picture.sha256)
        self.pictures[(picture.primary, picture.secondary)] = picture
        self.declined.pop((picture.primary, picture.secondary), None)
        self.dirty = True

    def decline(self, picture: SkillPicture) -> None:
        if picture.score is None:
            raise ValueError("Only scored pictures can be declined.")
        self.declined.setdefault((picture.primary, picture.secondary), {})[picture.sha256] = picture.score
        self.dirty = True

    def seed_from_profile_archives(self, profile_dir: Path) -> int:
        """Copy one picture per missing pair from a profile's older per-weapon archives (kept on disk)."""
        added = 0
        code = profile_dir.name
        if not re.fullmatch(r"[0-9a-f]{6}", code):
            return 0
        for weapon in WEAPONS:
            for element in ELEMENTS:
                safe_element = element.replace(" / ", " - ")
                filename = f"{code}_{weapon}_{safe_element}_images.json"
                path = profile_dir / weapon / safe_element / filename
                previous_paths = (profile_dir / weapon / filename, profile_dir / filename)
                source_path = path if path.is_file() else next(
                    (previous for previous in previous_paths if previous.is_file()), None,
                )
                if source_path is None:
                    continue
                status = source_path.stat()
                stamp = f"{status.st_size}:{status.st_mtime_ns}"
                name = path.relative_to(self.root).as_posix() if path.is_relative_to(self.root) else str(path)
                has_legacy_copy = any(previous.is_file() for previous in previous_paths)
                if self.migrated_archives.get(name) == stamp and not has_legacy_copy:
                    continue
                try:
                    from .image_archive import ImageArchive

                    archive = ImageArchive(profile_dir, weapon, element)
                    path = archive.path
                    records = sorted(
                        WeaponResults(profile_dir, code, weapon, element).records.items(),
                        key=lambda item: item[1]["index"],
                    )
                    missing = [
                        (key, record) for key, record in records
                        if (record["primary"], record["secondary"]) not in self.pictures
                    ]
                    if missing:
                        for key, record in missing:
                            pair = (record["primary"], record["secondary"])
                            if pair in self.pictures or record["sha256"] not in archive.images:
                                continue
                            png = archive.get(record["sha256"])
                            self.offer(SkillPicture(
                                *pair, record["sha256"], png, None, None, "archive",
                                f"{code} / {weapon} / {element} / iterator {record['index']}",
                            ))
                            added += 1
                except (OSError, ValueError, TypeError, binascii.Error) as ex:
                    logging.getLogger(__name__).warning("Could not seed skill pictures from %s: %s", path, ex)
                    continue
                status = path.stat()
                self.migrated_archives[name] = f"{status.st_size}:{status.st_mtime_ns}"
                self.dirty = True
        return added

    def _payload(self) -> dict:
        return {
            "schema_version": 1,
            "pictures": [
                {
                    "primary": picture.primary, "secondary": picture.secondary,
                    "sha256": picture.sha256,
                    "png_base64": base64.b64encode(picture.png).decode("ascii"),
                    "primary_score": picture.primary_score,
                    "secondary_score": picture.secondary_score,
                    "source": picture.source, "origin": picture.origin,
                }
                for _, picture in sorted(self.pictures.items())
            ],
            "declined": [
                {"primary": pair[0], "secondary": pair[1], "sha256": digest, "score": score}
                for pair, digests in sorted(self.declined.items())
                for digest, score in sorted(digests.items())
            ],
            "migrated_archives": dict(sorted(self.migrated_archives.items())),
        }

    def save(self) -> None:
        if self.path == MASTER_PICTURE_LIBRARY:
            raise ValueError("The mastered skill picture library is read-only.")
        if not self.dirty:
            return
        self.root.mkdir(parents=True, exist_ok=True)
        payload = self._payload()
        temporary = None
        try:
            with NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=self.root,
                prefix=".skill-pictures-", suffix=".tmp", delete=False,
            ) as file:
                temporary = Path(file.name)
                json.dump(payload, file, indent=2, ensure_ascii=False)
                file.write("\n")
            if json.loads(temporary.read_text(encoding="utf-8")) != payload:
                raise OSError("Skill picture library write verification failed.")
            temporary.replace(self.path)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
        self.dirty = False
        if SkillPictureLibrary(self.root).pictures != self.pictures:
            raise OSError("Saved skill picture library verification failed.")


def keep_best_candidate(
    candidates: dict[tuple[str, str], SkillPicture], picture: SkillPicture,
) -> None:
    pair = (picture.primary, picture.secondary)
    current = candidates.get(pair)
    if current is None or (picture.score or 0.0) > (current.score or 0.0):
        candidates[pair] = picture


def resolve_candidates(
    library: SkillPictureLibrary,
    candidates: dict[tuple[str, str], SkillPicture],
    choose: Callable[[SkillPicture, SkillPicture], bool] | None,
) -> int:
    """Ask once per pair whose best new screenshot reads better than its reference."""
    replaced = 0
    for pair in sorted(candidates):
        candidate = candidates[pair]
        current = library.get(*pair)
        if current is None:
            library.offer(candidate)
            continue
        if library.offer(candidate) != "better" or choose is None:
            continue
        if choose(current, candidate):
            library.replace(candidate)
            replaced += 1
        else:
            library.decline(candidate)
    candidates.clear()
    return replaced
