# Standalone releases

The candidate workflow runs tests, native builds, installer/AppImage packaging and
packaged smoke checks on pull requests and main. Its artifacts are candidates only,
not update-authorized releases. Linux builds use Ubuntu 22.04 and `libgomp1`.
Linux support is x86_64 SteamOS/Bazzite Desktop Mode; the AppImage runs without a
root installation. Windows installs per user.

## Release preparation

The repository variable `ARTIAN_UPDATE_PUBLIC_KEY` must contain the base64 raw
32-byte Ed25519 public key. Configure a protected GitHub environment named
`release` with appropriate reviewers and its secret `ARTIAN_UPDATE_PRIVATE_KEY`
containing the corresponding base64 raw 32-byte private seed. Protect main and
restrict who may create or move release tags and modify workflows. Do not commit
the private key. Do not casually replace the signing identity: existing clients
trust their embedded key. Rotation requires a separately designed transition
authorized by the old key; changing the public key in a new build alone cannot
update existing installations.

Commit the desired `pyproject.toml` version to main, create a matching stable tag
`vMAJOR.MINOR.PATCH` on a commit reachable from main, and push it. Alternatively
dispatch the release workflow **from main** with the existing tag. Tags with
prerelease/build suffixes are rejected. The workflow tests and builds that exact
commit on both platforms with read-only permissions. Only after both jobs pass
does the protected publish job download artifacts from that workflow run, verify
their build metadata and signing key, and create a draft release. It signs the
exact bytes of `update-manifest.json`, uploads both assets, the signature and
`SHA256SUMS`, then publishes the draft. Existing releases, including drafts,
are never reused or overwritten. If a partial draft remains, investigate and
resolve it manually rather than rerunning into the same tag.

Automatic tag runs request `latest`. Manual dispatch provides an explicit
`make_latest` option; either request takes effect only when the new stable version
is newer than the current latest. A tag push also triggers an automatic run, so
avoid racing a manual dispatch against it. The workflow serializes its own publishes, but repository
operators must avoid racing it with external release automation or manual edits.
GitHub environment protection and repository/tag rules must be configured by a
maintainer; merely naming the environment does not enable protection.

The manifest contains the commit, stable version and exactly the Windows and
Linux target names, filenames, byte sizes and SHA-256 digests. Its detached
`update-manifest.sig` is base64 Ed25519 signature text. Release notes link the
GPL source at the matching tag; bundled OCR notices and licenses are in the
payload. Verify signatures against a separately trusted public key, not one
downloaded alongside the manifest.

## Local commands and layout

Use the locked project environment. On each native platform:

```
uv run --locked --group build --group test python -m pytest
uv run --locked --group build --group test python -m devtools.build_standalone
uv run --locked --group build --group test python -m devtools.release_tools package-windows
uv run --locked --group build --group test python -m devtools.release_tools package-linux
```

Run only the packaging command matching the build OS; Windows needs Inno Setup 6
(`ISCC` can specify an existing compiler path). CI uses `release\setup_inno.ps1`
to verify and install Inno Setup 6.7.1 in portable per-user mode under `build`:
the official release installer SHA-256 is
`4d11e8050b6185e0d49bd9e8cc661a7a59f44959a621d31d11033124c4e8a7b0`.
Add `--release` to both the builder and
the matching packaging command for a production payload, with the public key in
the environment. Packaging validates `_internal/data/release.json`, the main
executable and the maintenance executable plus both `_internal` directories.
Outputs and build metadata are placed in `dist/releases`.

The Windows installer keeps immutable version payloads under
`versions/<version>`, a stable maintenance launcher under `launcher`, and the
`.artian-install` marker at the install root. It refuses to overwrite an existing
version or install into an unrelated nonempty directory. Normal install invokes
`Artian-Maintenance.exe activate --root <root> --version <version>` and fails if
activation fails; the previous `current.json` remains in place. Setup does not
close or restart running applications. The Start Menu invokes
`launch --root <root>`. The updater
must pass `/ARTIANUPDATE=1 /DIR=<existing-root>`; this copies files without
activating or launching. The running maintenance helper subsequently performs
activation. Prior payloads and AppData/settings are not removed. The stable
launcher is not overwritten on upgrades because it may be running; launcher
replacement or protocol migration must be designed separately.

### Windows launcher recovery and future upgrades

The stable `launcher` is intentionally retained to avoid replacing its running
executable during an update. This also means a normal upgrade **does not deliver
launcher bug fixes**. The app's update worker instead comes from the current
version's `maintenance` directory, so helper fixes in a newer payload can be used
by subsequent updates; the original stable launcher still handles Start Menu
launches and manual-installer activation.

If that launcher fails, close the app and maintenance processes normally, and
preserve the install root, `current.json`, old versions, and user AppData.
For a known-good, already installed version, its own helper can bypass the stable
launcher. For the default root, in PowerShell:

```powershell
$root = "$env:LOCALAPPDATA\Programs\Artian-Weapon-Suite"
$version = '0.2.0' # Replace with a known-good installed version.
$helper = "$root\versions\$version\maintenance\Artian-Maintenance.exe"
& $helper launch --root $root
```

`launch` reads the existing `current.json`; it does not repair it or the stable
launcher. If the pointer needs to change, and the selected version and helper are
known-good, use `& $helper activate --root $root --version $version` instead.
Activation starts that version and writes the pointer only after readiness; on
failure it leaves the previous pointer unchanged. Do not retry while an app is
running. These are recovery options, not a tested repair for every failure. If no
installed version's helper works, seek support and use a separately verified
official release; an in-place launcher repair path is not yet implemented or
validated. Do not delete the marker, existing payloads, or settings to force an
installer through. A manual installer into the same root also retains the old
launcher and refuses to overwrite an existing version.

Before copying files, setup chooses once whether to install the whole launcher
or retain it unchanged. It retains an existing launcher only when its files and
directories match a versioned `maintenance` tree, including file hashes; an
incomplete, mixed, unreadable, or unrecognized launcher causes an explicit
failure. Keep the corresponding old version payload so setup can verify it.
This comparison cannot prove integrity if both copies have suffered identical
damage; it is not a substitute for verifying the original release.

To repair a refused launcher, close the app and all helpers normally, back up
the install root, and move the entire `launcher` directory aside without deleting
it. Then install a separately verified **different version** into the same
marked root: setup will copy that version's complete launcher. The installer
still refuses to overwrite an already-present version, even if its launcher was
moved aside. This manual repair has not yet been validated on a clean target.

A future launcher fix needs a separately designed and tested handoff that stages
a complete compatible launcher, waits for processes to exit without killing them,
atomically switches or safely rolls back, and preserves a recovery route.
Protocol changes likewise require a compatible, old-key-authorized bridge before
raising the manifest's minimum protocol. Clients that never install the bridge
need a separately verified manual recovery path; retain compatibility for them
until that path is tested. Never assume that merely shipping a new version
upgrades the stable launcher or rotates existing clients' signing key.

Both workflows run `release\test_windows_installer.ps1` to exercise the production
file-copy and Pascal validation logic with dummy payloads. The test removes shortcut
creation and uninstall registration, disables previous-install path reuse, and uses
update mode so no application or helper is launched. It checks refusal of unmarked
updates, complete initial launcher copying, immutable version directories, incomplete
or mixed launcher rejection before file copying, whole-tree retention, versioned helper
updates, and preservation of `current.json`. Each run uses a unique folder under
`build\installer-tests`, retaining diagnostics there.

On Windows with trusted local script execution permitted, run:

```powershell
.\release\test_windows_installer.ps1 -Compiler "$PWD\build\release-tools\inno-6.7.1\ISCC.exe"
```

The local runtime check remains pending: Windows execution policy blocked the script
and the maintainer chose to defer it. Do not bypass machine policy to run this check.
Successful compilation or workflow lint alone does not validate installer behavior.

The AppImage wrapper places the complete native payload under `usr/bin` and
executes its main binary in place, retaining its `maintenance` directory.
The helper uses the AppImage runtime's `APPIMAGE` environment variable to locate
the original image. Linux update rollback retains the previous image and records
a `recovery.json` transaction in the user's cache; recovery can be invoked with
`Artian-Maintenance recover --request <recovery.json>` from the extracted
payload's `maintenance` directory.
The continuous upstream appimagetool and type2 runtime downloads are pinned by
SHA-256 and fail closed on changes. Updating them requires reviewing upstream
artifacts and changing the recorded digests; the runtime is passed explicitly so
appimagetool cannot silently fetch a newer one. Action references use full
reviewed commit SHAs.

Smoke checks do not replace acceptance tests on clean target Windows and
SteamOS/Bazzite machines, real desktop sessions, install/update/rollback, or
user-data preservation. Complete those before enabling public updates.

Before the final wrapper-only changes, the standalone-update development
snapshot passed the full regression suite on both Windows and WSL Linux:
317 tests and 305 subtests on each, with no skips. Native Win32 and DirectInput
dependencies are mocked in unit tests;
production platform restrictions remain in effect. Actual-device validation
and an end-to-end upgrade using a real signed release remain pending. Candidate
wrappers have since been rebuilt from the final helper/import code.
The updated Windows candidate GUI was also manually checked for its home,
settings and persistent output path, legacy-import control, and refusal to
self-update from a candidate. A Linux candidate AppImage passed its offline OCR
smoke test in WSL using extraction rather than FUSE. No gameplay or update
install was exercised. After resuming the packaging checks, 42 focused
release/storage/updater/UI tests and Actionlint passed. The isolated installer test
still needs runtime execution, followed by clean-target installation and real signed
upgrade/recovery acceptance before production publication.
