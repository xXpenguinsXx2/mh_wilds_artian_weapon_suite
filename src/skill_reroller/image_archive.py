import base64
import binascii
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

from .config import ELEMENTS, WEAPONS
from .skill_library import SkillPictureLibrary, validate_png as _validate_png
from .weapon_results import WeaponResults


class ImageArchive:
    """Legacy per-weapon/element PNG archive. Read for exact previews and library seeding only."""

    def __init__(self, root: Path, weapon: str, element: str):
        if (
            not re.fullmatch(r"[0-9a-f]{6}", root.name)
            or weapon not in WEAPONS or element not in ELEMENTS
        ):
            raise ValueError("Invalid image archive profile, weapon, or element.")
        self.root, self.weapon, self.element = root, weapon, element
        safe_element = element.replace(" / ", " - ")
        filename = f"{root.name}_{weapon}_{safe_element}_images.json"
        self.path = root / weapon / safe_element / filename
        previous_paths = (root / weapon / filename, root / filename)
        existing_paths = [path for path in previous_paths if path.exists()]
        if self.path.exists():
            if any(path.read_bytes() != self.path.read_bytes() for path in existing_paths):
                raise ValueError(
                    f"Conflicting image archives exist at {self.path} and a previous location."
                )
            source_path = self.path
            duplicate_paths = existing_paths
        elif existing_paths:
            source_path = existing_paths[0]
            duplicate_paths = existing_paths[1:]
        else:
            source_path = self.path
            duplicate_paths = []
        self.images: dict[str, str] = {}
        self.dirty = False
        if source_path.exists():
            try:
                data = json.loads(source_path.read_text(encoding="utf-8"))
                if (
                    not isinstance(data, dict) or type(data.get("schema_version")) is not int
                    or data["schema_version"] != 1 or data.get("profile") != root.name
                    or data.get("weapon") != weapon or data.get("element") != element
                    or not isinstance(data.get("images"), dict)
                ):
                    raise ValueError("Invalid image archive metadata.")
                for digest, image in data["images"].items():
                    if not isinstance(image, dict) or set(image) != {"png_base64"}:
                        raise ValueError("Invalid image archive entry.")
                    self.images[digest] = image["png_base64"]
                    self.get(digest)
                self._finish_storage_migration(source_path, duplicate_paths)
            except (ValueError, TypeError, binascii.Error) as ex:
                raise ValueError(f"Invalid image archive {source_path}: {ex}") from ex

    def _finish_storage_migration(
        self, source_path: Path, duplicate_paths: list[Path],
    ) -> None:
        if source_path != self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            if self.path.exists():
                if source_path.read_bytes() != self.path.read_bytes():
                    raise ValueError(
                        f"Conflicting image archives exist at {self.path} and {source_path}."
                    )
                source_path.unlink()
            else:
                source_path.rename(self.path)
        for duplicate_path in duplicate_paths:
            if self.path.read_bytes() != duplicate_path.read_bytes():
                raise ValueError(
                    f"Conflicting image archives exist at {self.path} and {duplicate_path}."
                )
            duplicate_path.unlink()

    def get(self, digest: str) -> bytes:
        encoded = self.images.get(digest)
        if encoded is None:
            raise FileNotFoundError(f"No archived PNG for SHA-256 {digest} in {self.path.name}.")
        if not isinstance(encoded, str):
            raise ValueError("Archived PNG must be a Base64 string.")
        try:
            data = base64.b64decode(encoded, validate=True)
        except (ValueError, binascii.Error) as ex:
            raise ValueError(f"Invalid archived PNG encoding: {digest}") from ex
        _validate_png(data, digest)
        return data

    def add(self, data: bytes, digest: str) -> None:
        _validate_png(data, digest)
        encoded = base64.b64encode(data).decode("ascii")
        if self.images.get(digest) != encoded:
            self.images[digest] = encoded
            self.dirty = True

    def save(self) -> None:
        if self.dirty:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary = None
            try:
                with NamedTemporaryFile(
                    mode="w", encoding="utf-8", dir=self.path.parent,
                    prefix=".images-", suffix=".tmp", delete=False,
                ) as file:
                    temporary = Path(file.name)
                    json.dump({
                        "schema_version": 1, "profile": self.root.name,
                        "weapon": self.weapon, "element": self.element,
                        "images": {digest: {"png_base64": value} for digest, value in self.images.items()},
                    }, file)
                verified = json.loads(temporary.read_text(encoding="utf-8"))
                if verified["images"] != {
                    digest: {"png_base64": value} for digest, value in self.images.items()
                }:
                    raise OSError("Image archive write verification failed.")
                temporary.replace(self.path)
            finally:
                if temporary is not None:
                    temporary.unlink(missing_ok=True)
            self.dirty = False
        verified = ImageArchive(self.root, self.weapon, self.element)
        if verified.images != self.images:
            raise OSError("Saved image archive verification failed.")


@dataclass(frozen=True)
class ArchivedCapture:
    root: Path
    weapon: str
    element: str
    path: Path
    key: str
    sha256: str
    primary: str
    secondary: str


@dataclass(frozen=True)
class CapturePreview:
    png: bytes
    exact: bool


def capture_pngs(root: Path, weapon: str, element: str) -> list[Path]:
    if not re.fullmatch(r"[0-9a-f]{6}", root.name) or weapon not in WEAPONS or element not in ELEMENTS:
        raise ValueError("Invalid PNG cleanup scope.")
    folder = root / weapon / element.replace(" / ", " - ")
    if not folder.is_dir():
        return []
    return sorted(
        (path for path in folder.iterdir() if path.is_file() and path.suffix.casefold() == ".png"),
        key=lambda path: path.name.casefold(),
    )


def _profile_library(root: Path) -> SkillPictureLibrary:
    return SkillPictureLibrary(root.parent, reference_only=True)


@dataclass(frozen=True)
class CleanupPlan:
    eligible: list[ArchivedCapture]
    kept: list[tuple[Path, str]]


def plan_capture_cleanup(
    root: Path, weapon: str | None = None, element: str | None = None,
) -> CleanupPlan:
    """Split PNGs into processed (deletable) ones and ones kept with a reason."""
    library = _profile_library(root)
    eligible: list[ArchivedCapture] = []
    kept: list[tuple[Path, str]] = []
    for selected_weapon in ([weapon] if weapon is not None else WEAPONS):
        for selected_element in ([element] if element is not None else ELEMENTS):
            paths = capture_pngs(root, selected_weapon, selected_element)
            if not paths:
                continue
            store = WeaponResults(root, root.name, selected_weapon, selected_element)
            for path in paths:
                key = path.relative_to(root).as_posix().casefold()
                record = store.records.get(key)
                if path.is_symlink():
                    kept.append((path, "symbolic link"))
                elif record is None:
                    kept.append((path, "not processed yet"))
                elif hashlib.sha256(path.read_bytes()).hexdigest() != record["sha256"]:
                    kept.append((path, "changed since it was processed"))
                elif library.get(record["primary"], record["secondary"]) is None:
                    kept.append((path, "skill pair has no Skill Picture Library picture"))
                else:
                    eligible.append(ArchivedCapture(
                        root, selected_weapon, selected_element, path, key, record["sha256"],
                        record["primary"], record["secondary"],
                    ))
    return CleanupPlan(eligible, kept)


def find_archived_captures(
    root: Path, weapon: str | None = None, element: str | None = None,
) -> list[ArchivedCapture]:
    """PNGs whose saved result is unchanged and whose skill pair has a library picture."""
    return plan_capture_cleanup(root, weapon, element).eligible

def cleanup_archived_captures(captures: list[ArchivedCapture]) -> int:
    """Revalidate durable results, library references and sources again after confirmation."""
    verified = {}
    libraries = {}
    deleted = 0
    try:
        for capture in captures:
            scope = (capture.root, capture.weapon, capture.element)
            if scope not in verified:
                verified[scope] = WeaponResults(
                    capture.root, capture.root.name, capture.weapon, capture.element,
                )
            if capture.root.parent not in libraries:
                libraries[capture.root.parent] = _profile_library(capture.root)
            store, library = verified[scope], libraries[capture.root.parent]
            record = store.records.get(capture.key)
            if (
                record is None or record["sha256"] != capture.sha256
                or (record["primary"], record["secondary"]) != (capture.primary, capture.secondary)
                or capture.path.is_symlink()
                or capture.path.resolve().parent
                != (capture.root / capture.weapon / capture.element.replace(" / ", " - ")).resolve()
                or capture.path.relative_to(capture.root).as_posix().casefold() != capture.key
            ):
                raise ValueError(f"Cleanup source or saved result changed: {capture.path}")
            if library.get(capture.primary, capture.secondary) is None:
                raise ValueError(
                    f"No Skill Picture Library reference for {capture.primary} + {capture.secondary}."
                )
            if hashlib.sha256(capture.path.read_bytes()).hexdigest() != capture.sha256:
                raise ValueError(f"PNG changed after cleanup was offered: {capture.path}")
            capture.path.unlink()
            deleted += 1
    except (OSError, ValueError) as ex:
        raise RuntimeError(f"Cleanup stopped after removing {deleted} PNG(s): {ex}") from ex
    return deleted


def read_capture_image(
    root: Path, key: str, digest: str, primary: str | None = None, secondary: str | None = None,
) -> CapturePreview:
    """Exact PNG from disk or a legacy archive, else the library reference for the skill pair."""
    parts = key.split("/")
    if len(parts) != 3 or parts[-1] in (".", "..") or "\\" in key or ":" in key:
        raise ValueError("Invalid capture image path.")
    weapon, safe_element, _ = parts
    weapon = next((name for name in WEAPONS if name.casefold() == weapon), None)
    element = next((name for name in ELEMENTS if name.replace(" / ", " - ").casefold() == safe_element), None)
    if weapon is None or element is None:
        raise ValueError("Invalid capture image scope.")
    if digest:
        path = root.joinpath(*parts)
        changed = False
        try:
            data = path.read_bytes()
        except FileNotFoundError:
            pass
        else:
            if hashlib.sha256(data).hexdigest() == digest:
                return CapturePreview(data, True)
            changed = True
        archive = ImageArchive(root, weapon, element)
        if digest in archive.images:
            return CapturePreview(archive.get(digest), True)
        if changed:
            raise ValueError("Screenshot has changed since it was recorded; preview blocked.")
    if primary is not None and secondary is not None:
        picture = _profile_library(root).get(primary, secondary)
        if picture is not None:
            return CapturePreview(picture.png, picture.sha256 == digest)
    if not digest:
        raise FileNotFoundError("This result was entered by hand and has no screenshot or library picture.")
    raise FileNotFoundError(f"Screenshot is missing and no archived or library picture exists: {key}")