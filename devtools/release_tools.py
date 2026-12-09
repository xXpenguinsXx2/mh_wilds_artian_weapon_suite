"""Validate, wrap, sign, and publish standalone releases."""

import argparse
import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
import urllib.error
import urllib.request
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

ROOT = Path(__file__).resolve().parents[1]
REPO = "xXpenguinsXx2/mh_wilds_artian_weapon_suite"
APP = "Artian-Weapon-Suite"
VERSION = re.compile(r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)\Z")
COMMIT = re.compile(r"[0-9a-f]{40}\Z")
TARGETS = ("windows-x64", "linux-x86_64")
TOOL_URL = "https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-x86_64.AppImage"
TOOL_SHA = "e8c1169c4af66c3184d7ee110713d4be04befe671fa358e2c1591ee840553b03"
RUNTIME_URL = "https://github.com/AppImage/type2-runtime/releases/download/continuous/runtime-x86_64"
RUNTIME_SHA = "617aa77314d57c8b8e4fae9c3f0b35af7b30d5529cb69e98f64f92510ed98a46"


def version_tuple(version):
    match = VERSION.fullmatch(version)
    if not match:
        raise ValueError(f"Not a stable semantic version: {version!r}")
    return tuple(map(int, match.groups()))


def project_version():
    with (ROOT / "pyproject.toml").open("rb") as file:
        value = tomllib.load(file)["project"]["version"]
    version_tuple(value)
    return value


def validate_tag(tag, version):
    version_tuple(version)
    if tag != f"v{version}":
        raise ValueError("Tag must exactly match the project version, prefixed with v.")


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()


def validate_checkout(tag):
    validate_tag(tag, project_version())
    commit = git("rev-parse", "HEAD")
    if not COMMIT.fullmatch(commit) or git("rev-parse", f"refs/tags/{tag}^{{commit}}") != commit:
        raise ValueError("Checkout does not match the requested tag.")
    subprocess.run(["git", "merge-base", "--is-ancestor", commit, "refs/remotes/origin/main"],
                   cwd=ROOT, check=True)
    return commit


def asset_name(version, target):
    version_tuple(version)
    suffixes = {"windows-x64": "windows-x64-setup.exe", "linux-x86_64": "linux-x86_64.AppImage"}
    return f"{APP}-{version}-{suffixes[target]}"


def digest(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def read_key(name):
    try:
        value = base64.b64decode(os.environ[name], validate=True)
    except (KeyError, ValueError) as exc:
        raise ValueError(f"{name} must be a base64-encoded raw Ed25519 key") from exc
    if len(value) != 32:
        raise ValueError(f"{name} must decode to 32 bytes")
    return value


def validate_payload(payload, target, release):
    exe = ".exe" if target == "windows-x64" else ""
    for path in (payload / (APP + exe), payload / "_internal",
                 payload / "maintenance" / ("Artian-Maintenance" + exe),
                 payload / "maintenance" / "_internal"):
        if not path.exists():
            raise ValueError(f"Missing payload component: {path}")
    metadata = json.loads((payload / "_internal" / "data" / "release.json").read_text(encoding="utf-8"))
    public_key = metadata.get("public_key")
    if release or public_key is not None:
        expected_key = base64.b64encode(read_key("ARTIAN_UPDATE_PUBLIC_KEY")).decode()
    else:
        expected_key = None
    expected = {
        "version": project_version(), "commit": git("rev-parse", "HEAD"),
        "target": target, "updater_protocol": 1,
        "public_key": expected_key,
        "candidate": not release,
    }
    if metadata != expected:
        raise ValueError(f"Unexpected payload release metadata: {metadata!r}")
    return metadata


def save_payload_metadata(output, target, metadata):
    (output / f"{target}.release.json").write_text(json.dumps(metadata), encoding="utf-8")


def package_windows(release):
    payload = ROOT / "dist" / "standalone" / "windows" / APP
    metadata = validate_payload(payload, "windows-x64", release)
    output = ROOT / "dist" / "releases"
    output.mkdir(parents=True, exist_ok=True)
    compiler = os.environ.get("ISCC", "iscc")
    subprocess.run([compiler, "/Q", f"/DVERSION={project_version()}", f"/DPAYLOAD={payload}",
                    f"/DOUTPUT={output}", str(ROOT / "release" / "windows.iss")], check=True)
    save_payload_metadata(output, "windows-x64", metadata)
    return output / asset_name(project_version(), "windows-x64")


def download_verified(url, sha, dest):
    with urllib.request.urlopen(url, timeout=120) as response, dest.open("wb") as file:
        shutil.copyfileobj(response, file)
    if digest(dest) != sha:
        dest.unlink()
        raise ValueError(f"Checksum mismatch: {url}")
    dest.chmod(0o755)


def copy_appimage_metadata(source, appdir):
    from PIL import Image, ImageDraw

    for name in ("AppRun", "artian-weapon-suite.desktop", "artian-weapon-suite.svg"):
        data = (source / name).read_bytes().replace(b"\r\n", b"\n")
        (appdir / name).write_bytes(data)
    image = Image.new("RGBA", (256, 256))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((0, 0, 255, 255), radius=40, fill="#222c35")
    draw.polygon([(128, 26), (222, 216), (182, 216), (128, 96), (74, 216), (34, 216)], fill="#e1ae55")
    draw.line((92, 172, 164, 172), fill="#e1ae55", width=18)
    image.save(appdir / "artian-weapon-suite.png")
    shutil.copyfile(appdir / "artian-weapon-suite.png", appdir / ".DirIcon")
    (appdir / "AppRun").chmod(0o755)


def package_linux(release):
    payload = ROOT / "dist" / "standalone" / "linux" / APP
    metadata = validate_payload(payload, "linux-x86_64", release)
    work = ROOT / "build" / "appimage"
    appdir = work / "AppDir"
    if appdir.exists():
        shutil.rmtree(appdir)
    work.mkdir(parents=True, exist_ok=True)
    shutil.copytree(payload, appdir / "usr" / "bin")
    copy_appimage_metadata(ROOT / "release", appdir)
    tool, runtime = work / "appimagetool", work / "runtime"
    download_verified(TOOL_URL, TOOL_SHA, tool)
    download_verified(RUNTIME_URL, RUNTIME_SHA, runtime)
    output = ROOT / "dist" / "releases"
    output.mkdir(parents=True, exist_ok=True)
    result = output / asset_name(project_version(), "linux-x86_64")
    scratch = work / "scratch"
    scratch.mkdir(exist_ok=True)
    env = dict(os.environ, ARCH="x86_64", APPIMAGE_EXTRACT_AND_RUN="1", TMPDIR=str(scratch))
    subprocess.run([str(tool), "--runtime-file", str(runtime), str(appdir), str(result)],
                   env=env, check=True)
    save_payload_metadata(output, "linux-x86_64", metadata)
    return result


def manifest(version, commit, directory):
    version_tuple(version)
    if not COMMIT.fullmatch(commit):
        raise ValueError("Commit must be a lowercase 40-digit Git SHA.")
    assets = []
    for target in TARGETS:
        name = asset_name(version, target)
        path = directory / name
        size = path.stat().st_size
        if not path.is_file() or path.is_symlink() or not 0 < size <= 2 * 1024**3:
            raise ValueError(f"Invalid release asset: {path}")
        assets.append({"target": target, "name": name, "size": size, "sha256": digest(path)})
    return {"schema_version": 1, "version": version, "tag": "v" + version, "commit": commit,
            "minimum_updater_protocol": 1, "assets": assets}


def sign_manifest(version, commit, directory):
    private = Ed25519PrivateKey.from_private_bytes(read_key("ARTIAN_UPDATE_PRIVATE_KEY"))
    public = private.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    if public != read_key("ARTIAN_UPDATE_PUBLIC_KEY"):
        raise ValueError("Signing key does not match the embedded public key.")
    data = (json.dumps(manifest(version, commit, directory), indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    (directory / "update-manifest.json").write_bytes(data)
    (directory / "update-manifest.sig").write_text(base64.b64encode(private.sign(data)).decode() + "\n", encoding="ascii")
    names = [asset_name(version, target) for target in TARGETS] + ["update-manifest.json", "update-manifest.sig"]
    (directory / "SHA256SUMS").write_text("".join(f"{digest(directory / name)}  {name}\n" for name in names), encoding="ascii")


def should_make_latest(version, latest_tag, requested):
    current = version_tuple(version)
    if not requested:
        return False
    if latest_tag is None:
        return True
    if not latest_tag.startswith("v"):
        raise ValueError("Existing latest release is not a stable version tag.")
    return current > version_tuple(latest_tag[1:])


def github_get(path):
    request = urllib.request.Request(f"https://api.github.com/repos/{REPO}/{path}", headers={
        "Accept": "application/vnd.github+json",
        "Authorization": "Bearer " + os.environ["GH_TOKEN"],
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": APP,
    })
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        raise


def ensure_absent(existing):
    if existing is not None:
        raise ValueError("Release already exists; refusing to replace or reuse any assets.")


def ensure_remote_tag(tag, commit):
    remote = git("ls-remote", "--tags", "origin", f"refs/tags/{tag}", f"refs/tags/{tag}^{{}}").splitlines()
    refs = {ref: sha for sha, ref in (line.split() for line in remote)}
    remote_commit = refs.get(f"refs/tags/{tag}^{{}}", refs.get(f"refs/tags/{tag}"))
    if remote_commit != commit:
        raise ValueError("Remote tag moved or disappeared.")


def publish(tag, make_latest):
    commit = validate_checkout(tag)
    version = project_version()
    ensure_absent(github_get(f"releases/tags/{tag}"))
    latest = github_get("releases/latest")
    latest_tag = latest["tag_name"] if latest else None
    should_make_latest(version, latest_tag, make_latest)
    directory = ROOT / "dist" / "releases"
    public_key = base64.b64encode(read_key("ARTIAN_UPDATE_PUBLIC_KEY")).decode()
    for target in TARGETS:
        metadata = json.loads((directory / f"{target}.release.json").read_text(encoding="utf-8"))
        if metadata != {"version": version, "commit": commit, "target": target,
                        "updater_protocol": 1, "public_key": public_key, "candidate": False}:
            raise ValueError(f"Invalid built payload metadata for {target}.")
    sign_manifest(version, commit, directory)
    notes = directory / "release-notes.txt"
    notes.write_text(
        f"Source (GPL-3.0-or-later): https://github.com/{REPO}/tree/{tag}\n"
        "Third-party notices and model licenses are included in each packaged payload.\n"
        "SHA256SUMS lists the SHA-256 digests; update-manifest.json is signed with Ed25519.\n"
        "Linux: x86_64 Desktop Mode on SteamOS/Bazzite; no root installation.\n",
        encoding="utf-8")
    files = [directory / asset_name(version, target) for target in TARGETS]
    files += [directory / "update-manifest.json", directory / "update-manifest.sig", directory / "SHA256SUMS"]
    # Do not let gh create a tag if it disappeared or moved remotely.
    ensure_remote_tag(tag, commit)
    subprocess.run(["gh", "release", "create", tag, "--repo", REPO, "--verify-tag", "--draft",
                    "--title", tag, "--notes-file", str(notes), *map(str, files)], cwd=ROOT, check=True)
    # Re-check the tag and latest release immediately before promotion.
    ensure_remote_tag(tag, commit)
    latest = github_get("releases/latest")
    promote_latest = should_make_latest(version, latest["tag_name"] if latest else None, make_latest)
    subprocess.run(["gh", "release", "edit", tag, "--repo", REPO, "--draft=false",
                    f"--latest={'true' if promote_latest else 'false'}"], cwd=ROOT, check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    tag_parser = sub.add_parser("validate-tag")
    tag_parser.add_argument("tag")
    for name in ("package-windows", "package-linux"):
        sub.add_parser(name).add_argument("--release", action="store_true")
    pub = sub.add_parser("publish")
    pub.add_argument("tag")
    pub.add_argument("--make-latest", action="store_true")
    args = parser.parse_args()
    if args.command == "validate-tag":
        print(validate_checkout(args.tag))
    elif args.command == "package-windows":
        print(package_windows(args.release))
    elif args.command == "package-linux":
        print(package_linux(args.release))
    else:
        publish(args.tag, args.make_latest)


if __name__ == "__main__":
    main()
