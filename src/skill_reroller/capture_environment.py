import json
import math
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile


ENVIRONMENT_FILE = Path(__file__).with_name("capture_environment.json")
SKILL_PRESETS = {
    "1080p": (0.8, 0.49306, 1.0, 0.55556),
    "1440p": (0.8, 0.49306, 1.0, 0.55556),
}


@dataclass(frozen=True)
class CaptureEnvironment:
    preset: str
    skill_area: tuple[float, float, float, float]

    def __post_init__(self):
        if self.preset not in (*SKILL_PRESETS, "Custom"):
            raise ValueError("Select 1080p, 1440p, or Custom.")
        if (
            len(self.skill_area) != 4
            or any(type(value) not in (int, float) or not math.isfinite(value) for value in self.skill_area)
            or not 0 <= self.skill_area[0] < self.skill_area[2] <= 1
            or not 0 <= self.skill_area[1] < self.skill_area[3] <= 1
        ):
            raise ValueError("Skill rectangle must be ordered, nonempty normalized coordinates between 0 and 1.")


def load_environment(default_area: tuple, path: Path | None = None) -> CaptureEnvironment:
    path = ENVIRONMENT_FILE if path is None else path
    if not path.exists():
        return CaptureEnvironment("Custom", tuple(default_area))
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or type(data.get("schema_version")) is not int or data["schema_version"] != 1:
            raise ValueError("Invalid environment settings version.")
        return CaptureEnvironment(data["preset"], tuple(data["skill_area"]))
    except (ValueError, KeyError, TypeError) as ex:
        raise ValueError(f"Invalid capture environment: {path}: {ex}") from ex


def save_environment(settings: CaptureEnvironment, path: Path | None = None) -> None:
    path = ENVIRONMENT_FILE if path is None else path
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = None
    try:
        with NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, prefix=".environment-", suffix=".tmp", delete=False,
        ) as file:
            temp_path = Path(file.name)
            json.dump({
                "schema_version": 1, "preset": settings.preset, "skill_area": settings.skill_area,
            }, file, indent=2)
        temp_path.replace(path)
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)
