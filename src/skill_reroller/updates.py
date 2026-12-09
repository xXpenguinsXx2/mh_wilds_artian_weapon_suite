"""Signed GitHub release discovery and bounded, cancellable package downloads."""

import base64
import binascii
import hashlib
import json
import platform
import re
import shutil
import sys
import tomllib
import uuid
from dataclasses import dataclass
from pathlib import Path
from threading import Event
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from .app_paths import PATHS

REPOSITORY = "xXpenguinsXx2/mh_wilds_artian_weapon_suite"
RELEASES_URL = f"https://github.com/{REPOSITORY}/releases"
API_URL = f"https://api.github.com/repos/{REPOSITORY}/releases/latest"
MAX_PACKAGE_SIZE = 2 * 1024**3
UPDATER_PROTOCOL = 1
TARGETS = {
    "windows-x64": "windows-x64-setup.exe",
    "linux-x86_64": "linux-x86_64.AppImage",
}


class UpdateError(RuntimeError):
    pass


class UpdateCancelled(UpdateError):
    pass


def version_tuple(version: str) -> tuple[int, int, int]:
    if not isinstance(version, str) or len(version) > 60 or not re.fullmatch(
        r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)", version,
    ):
        raise UpdateError(f"Invalid stable version: {version!r}")
    major, minor, patch = (int(value) for value in version.split("."))
    return major, minor, patch


def native_target() -> str:
    if platform.machine().lower() not in {"amd64", "x86_64"}:
        raise UpdateError("Automatic updates currently support x64 only.")
    if sys.platform == "win32":
        return "windows-x64"
    if sys.platform == "linux":
        return "linux-x86_64"
    raise UpdateError("Automatic updates support Windows and Linux only.")


@dataclass(frozen=True)
class BuildInfo:
    version: str
    commit: str
    target: str
    public_key: str | None
    candidate: bool

    @classmethod
    def load(cls):
        if not PATHS.installed:
            data = tomllib.loads((PATHS.resources / "pyproject.toml").read_text(encoding="utf-8"))
            return cls(data["project"]["version"], "", "", None, True)
        data = json.loads((PATHS.resources / "data" / "release.json").read_text(encoding="utf-8"))
        version_tuple(data["version"])
        if (
            data["target"] != native_target() or data["updater_protocol"] != UPDATER_PROTOCOL
            or not isinstance(data["commit"], str) or not re.fullmatch(r"[a-f0-9]{40}", data["commit"])
            or type(data["candidate"]) is not bool
        ):
            raise UpdateError("Invalid application build metadata.")
        if not data["candidate"]:
            public_key_bytes(data["public_key"])
        return cls(data["version"], data["commit"], data["target"], data["public_key"], data["candidate"])


def public_key_bytes(value: str) -> bytes:
    try:
        result = base64.b64decode(value, validate=True)
    except (TypeError, ValueError, binascii.Error) as ex:
        raise UpdateError("Invalid update verification key.") from ex
    if len(result) != 32:
        raise UpdateError("Invalid update verification key length.")
    return result


def asset_name(version: str, target: str) -> str:
    version_tuple(version)
    if target not in TARGETS:
        raise UpdateError(f"Unsupported release target: {target}")
    return f"Artian-Weapon-Suite-{version}-{TARGETS[target]}"


def verify_manifest(raw: bytes, signature: bytes, key: str) -> dict:
    if len(raw) > 65536 or len(signature) > 256:
        raise UpdateError("Update manifest exceeds its size limit.")
    try:
        decoded = base64.b64decode(signature.strip(), validate=True)
        Ed25519PublicKey.from_public_bytes(public_key_bytes(key)).verify(decoded, raw)
    except (InvalidSignature, ValueError, binascii.Error) as ex:
        raise UpdateError("Update manifest signature verification failed.") from ex
    try:
        data = json.loads(raw)
        version_tuple(data["version"])
        if (
            type(data["schema_version"]) is not int or data["schema_version"] != 1
            or data["tag"] != f"v{data['version']}"
            or not isinstance(data["commit"], str) or not re.fullmatch(r"[a-f0-9]{40}", data["commit"])
            or type(data["minimum_updater_protocol"]) is not int
            or not 1 <= data["minimum_updater_protocol"] <= UPDATER_PROTOCOL
        ):
            raise UpdateError("Unsupported or inconsistent update manifest. Use the release page.")
        if not isinstance(data["assets"], list) or len(data["assets"]) != len(TARGETS):
            raise UpdateError("The release does not contain both supported platform packages.")
        found = set()
        for asset in data["assets"]:
            target = asset["target"]
            if (
                target in found or target not in TARGETS
                or asset["name"] != asset_name(data["version"], target)
                or type(asset["size"]) is not int or not 0 < asset["size"] <= MAX_PACKAGE_SIZE
                or not isinstance(asset["sha256"], str)
                or not re.fullmatch(r"[a-f0-9]{64}", asset["sha256"])
            ):
                raise UpdateError("Invalid update package metadata.")
            found.add(target)
        return data
    except (KeyError, TypeError, json.JSONDecodeError) as ex:
        raise UpdateError("Malformed update manifest.") from ex


def trusted_url(url: str) -> None:
    parsed = urlparse(url)
    if (
        parsed.scheme != "https" or parsed.username or parsed.password or parsed.port not in {None, 443}
        or parsed.hostname not in {
            "api.github.com", "github.com", "release-assets.githubusercontent.com",
            "objects.githubusercontent.com", "github-releases.githubusercontent.com",
        }
    ):
        raise UpdateError("Untrusted update download destination.")


class ReleaseRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        trusted_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


@dataclass(frozen=True)
class UpdateOffer:
    manifest: dict
    raw: bytes
    signature: bytes
    asset: dict
    notes: str

    @property
    def url(self) -> str:
        return f"{RELEASES_URL}/download/{self.manifest['tag']}/{self.asset['name']}"


class ReleaseClient:
    def __init__(self):
        self.opener = build_opener(ReleaseRedirects())

    def open(self, url: str):
        trusted_url(url)
        request = Request(url, headers={
            "User-Agent": "Artian-Weapon-Suite-Updater/1",
            "Accept": "application/vnd.github+json" if url == API_URL else "application/octet-stream",
        })
        try:
            return self.opener.open(request, timeout=15)
        except HTTPError as ex:
            if ex.code == 404:
                raise UpdateError("No public stable release or required release asset is available.") from ex
            if ex.code in {403, 429}:
                raise UpdateError("GitHub update access is rate-limited or forbidden. Try later.") from ex
            raise UpdateError(f"GitHub update request failed: HTTP {ex.code}.") from ex
        except URLError as ex:
            raise UpdateError(f"Cannot reach GitHub for updates: {ex.reason}") from ex

    def read(self, url: str, limit: int) -> bytes:
        with self.open(url) as response:
            data = response.read(limit + 1)
        if len(data) > limit:
            raise UpdateError("GitHub update response exceeds its size limit.")
        return data

    def check(self, current: BuildInfo) -> UpdateOffer | None:
        if current.candidate or not current.public_key:
            raise UpdateError("Source/CI candidate builds do not install updates. Download a stable release.")
        try:
            release = json.loads(self.read(API_URL, 1024 * 1024))
            if release["draft"] is not False or release["prerelease"] is not False:
                raise UpdateError("The latest release is not a published stable release.")
            tag = release["tag_name"]
            if not isinstance(tag, str) or not tag.startswith("v"):
                raise UpdateError("The published release has an invalid version tag.")
            if version_tuple(tag[1:]) <= version_tuple(current.version):
                return None
            prefix = f"{RELEASES_URL}/download/{tag}/"
            assets = release["assets"]
            if not isinstance(assets, list) or any(not isinstance(item, dict) for item in assets):
                raise UpdateError("Malformed release assets.")
            for name in ("update-manifest.json", "update-manifest.sig"):
                matches = [item for item in assets if item.get("name") == name]
                if len(matches) != 1 or matches[0]["browser_download_url"] != prefix + name:
                    raise UpdateError(f"Missing or untrusted release asset: {name}")
            raw = self.read(prefix + "update-manifest.json", 65536)
            signature = self.read(prefix + "update-manifest.sig", 256)
            manifest = verify_manifest(raw, signature, current.public_key)
            if manifest["tag"] != tag:
                raise UpdateError("Release tag and signed manifest disagree.")
            asset = next(item for item in manifest["assets"] if item["target"] == current.target)
            matches = [item for item in assets if item.get("name") == asset["name"]]
            if (
                len(matches) != 1 or matches[0]["browser_download_url"] != prefix + asset["name"]
                or matches[0]["size"] != asset["size"]
            ):
                raise UpdateError("Published package and signed manifest disagree.")
            notes = release.get("body") or ""
            if not isinstance(notes, str):
                raise UpdateError("Malformed release notes.")
            return UpdateOffer(manifest, raw, signature, asset, notes[:20000])
        except (KeyError, TypeError, StopIteration, json.JSONDecodeError) as ex:
            raise UpdateError("Malformed GitHub release response.") from ex

    def download(self, offer: UpdateOffer, cache: Path, cancel: Event, progress) -> Path:
        cache.mkdir(parents=True, exist_ok=True)
        if shutil.disk_usage(cache).free < offer.asset["size"] * 3 + 64 * 1024**2:
            raise UpdateError("Not enough free disk space to safely stage this update.")
        directory = cache / uuid.uuid4().hex
        directory.mkdir()
        destination = directory / offer.asset["name"]
        temporary = directory / "package.part"
        received, digest = 0, hashlib.sha256()
        try:
            if cancel.is_set():
                raise UpdateCancelled("Update download cancelled.")
            with self.open(offer.url) as response, temporary.open("xb") as file:
                while chunk := response.read(1024 * 1024):
                    if cancel.is_set():
                        raise UpdateCancelled("Update download cancelled.")
                    received += len(chunk)
                    if received > offer.asset["size"]:
                        raise UpdateError("Update download exceeds its signed size.")
                    digest.update(chunk)
                    file.write(chunk)
                    progress(received / offer.asset["size"])
            if received != offer.asset["size"] or digest.hexdigest() != offer.asset["sha256"]:
                raise UpdateError("Update package checksum or size verification failed.")
            if cancel.is_set():
                raise UpdateCancelled("Update download cancelled.")
            temporary.replace(destination)
            (directory / "update-manifest.json").write_bytes(offer.raw)
            (directory / "update-manifest.sig").write_bytes(offer.signature)
            return destination
        finally:
            temporary.unlink(missing_ok=True)
