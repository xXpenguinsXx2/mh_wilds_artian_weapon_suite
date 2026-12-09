# Executive Summary

**Evidence snapshot:** 2026-11-21. This document describes the first-party application in this local repository, not an independently verified model of the game or the behavior of every distributed release.

**Problem addressed - fact:** The application automates and records Gogma Artian weapon skill rerolls in *Monster Hunter Wilds*, then lets users process screenshots, search known skill outcomes, recover a saved reroll position, compare weapon tables, and keep targeted and acquired weapons separately. Its primary interaction with the game is screen capture and simulated keyboard input. [README](README.md), [entry point](main.py), [GUI](src/skill_reroller/gui.py), [game logic](src/skill_reroller/game_logic.py).

**Intended users - evidence-based inference:** Hunters who understand the game's reroll/reload workflow and want to catalog or locate weapon outcomes. A second documented audience is community-ledger maintainers who combine submitted profile data. The README explicitly requires knowledge of rerolling and warns that automation is used at the user's risk. No enterprise/customer personas are defined. [README](README.md), [reroll mechanism specification](docs/agents/reroll_mechanism_spec.md), [master compiler](src/skill_reroller/master_table.py).

**Current maturity - assessment, not a release certification:** A working, early-stage Windows desktop suite with substantial persistence safeguards and automated test coverage. Package metadata says `0.2.0` and retains the placeholder description `"Add your description here"`; upgrade planning and reinforcement capture are visibly unavailable. The current source differs from the included release artifacts. These facts do not establish production readiness. [package metadata](pyproject.toml), [GUI](src/skill_reroller/gui.py), [tests](tests), [release builder](devtools/build_dist.py).

## Evidence and interpretation rules

- **Fact:** Directly supported by source, configuration, documentation, tests, or read-only inspection of repository artifacts.
- **Inference/assumption:** An interpretation of that evidence; not presented as an established requirement or game mechanic.
- Source implements current behavior; documentation and test names also reveal intent, but can lag implementation.
- A feature marked **Complete** has an implemented user or library workflow. It does **not** imply perfect reliability or that its tests passed during this analysis.
- **Partial** indicates missing integration or an incomplete documented workflow; **Experimental** indicates a calibration/heuristic workflow without broad environmental verification; **Unknown** indicates insufficient evidence.
- No application/game actions, network requests, or test suite execution were performed for this analysis. Only this document was created.

## GUI text dictionaries

The application loads category-specific JSON files from `data/gui` through `ui_strings.ui_text`. Text is cached until restart except for saves through the source-only developer editor; dynamic entries use placeholders supplied by their call sites. New GUI elements should add an entry to the relevant dictionary and link the control with `ui_text`, as described in [agent instructions](AGENT_INSTRUCTIONS.md). Display strings do not replace stable option values or game OCR safety checks. The release builder includes these dictionaries.

## Standalone release/update implementation addendum

The original inventory below predates the standalone update implementation. Version `0.2.0`
adds native PyInstaller clients with bundled, hash-pinned English OCR models; Windows uses
a per-user Inno Setup installer and Linux uses an AppImage. Source and legacy ZIP workflows
remain available. Native offline OCR/resource smoke tests pass on Windows and WSL Linux;
this is not clean-device or SteamOS/Bazzite hardware certification.

[AppPaths](../../src/skill_reroller/app_paths.py) separates installed resources from durable
platform-directory settings, output, state, and cache. Explicit legacy ZIP import preserves
the old output location and activates a validated settings slot atomically. Source paths
retain their previous behavior.

[Update discovery](../../src/skill_reroller/updates.py) verifies exact-byte Ed25519 manifests,
numeric stable versions, platform/asset metadata, sizes, and hashes. The
[update UI](../../src/skill_reroller/update_view.py) asks before downloading and closing;
existing work locks block installation during active operations. Source and CI candidates
never self-update. The [maintenance helper](../../src/skill_reroller/maintenance.py) runs
outside the replaceable payload, coordinates instances, verifies staged packages again,
waits for shutdown, and requires a version/commit-specific GUI readiness handshake.
Windows retains the previous active-version pointer on failure; Linux retains/restores
the previous AppImage and supports explicit interrupted-replacement recovery.

Main/PR CI builds candidates; tagged releases validate version/main ancestry and build
both native targets before protected signed publication. Production setup and acceptance
remain maintainer gates: configure signing/protections, validate clean target devices,
and exercise an actual signed upgrade before publishing. See the
[release guide](../releases.md) for commands, key continuity, selected-version releases,
recovery, and limitations. No tag or public release is created merely by this implementation.

## Repository scope

Read-only inventory found **25 first-party Python modules**, **23 test modules**, and **246 functions/methods named `test_*`**. The last count is not a collected-test or passing-test count. First-party source, documentation, configuration, development scripts, tests, and release composition were examined. Installed dependencies under `.venv`, bytecode, logs, and generated outputs are not treated as application source.

| Location | Evidenced role |
|---|---|
| [main.py](main.py), [src/skill_reroller](src/skill_reroller) | Flet entry point and application implementation. |
| [README.md](README.md), [docs/agents](docs/agents) | User instructions, architecture/mechanism statements, maintainer workflow. |
| [tests](tests) | Storage, capture, OCR, UI, alignment, targeting, and performance regression intent. |
| [devtools](devtools), [scripts](scripts) | Coordinate/sample-image diagnostics, development launcher, Windows ZIP construction. |
| [data](data) | Local master ledgers, picture references, backgrounds, sample media, and runtime output/log directories. |
| [dist](dist) | Existing ZIP and extracted distribution snapshot; not the authoritative current source. |
| [pyproject.toml](pyproject.toml), [uv.lock](uv.lock), [.python-version](.python-version), [LICENSE](LICENSE) | Dependency/runtime declarations, lockfile, Python selection, and project licensing. |

No `.github` directory, checked-in issue archive, formal roadmap file, or contributor ownership map was found at this project root. External issues and conversation history were not used as evidence.

# Project Goals

| Explicit goal or stated intent | Evidence | Confidence |
|---|---|---|
| Automate skill reapplication and build a useful reroll table. | [README introduction](README.md), [GameLogic](src/skill_reroller/game_logic.py). | High, 99%. |
| Separate each character's captures, results, and settings. | [ProfileStore](src/skill_reroller/profiles.py), [profile tests](tests/test_profiles.py), [shared selector](src/skill_reroller/gui.py). | High, 99%. |
| Capture now and process/OCR later, retaining manual review for uncertain reads. | [GUI `on_run_click` / `review_uncertain_capture`](src/skill_reroller/gui.py), [capture processor](src/skill_reroller/capture_batch.py), [README](README.md). | High, 99%. |
| Find desired outcomes in saved data rather than requiring a live target-search run in the GUI. | [GUI search and capture construction](src/skill_reroller/gui.py), [WeaponResults](src/skill_reroller/weapon_results.py), [capture-mode tests](tests/test_optional_targets.py). | High, 98%. |
| Recover the saved starting position using observed rerolls and existing tables. | [PositionFinder](src/skill_reroller/position_finder.py), [finder GUI](src/skill_reroller/gui.py), [finder tests](tests/test_position_finder.py). | High, 98%. |
| Combine independently numbered profiles through skill-pattern alignment for a community master ledger. | [master compiler](src/skill_reroller/master_table.py), [README maintainer workflow](README.md), [master tests](tests/test_master_table.py). | High, 98%. |
| Keep acquired weapons separate from prospective targets. | [ArmoryStore](src/skill_reroller/armory.py), [TargetedWeaponList](src/skill_reroller/targeted_weapons.py), [Armory UI](src/skill_reroller/armory_view.py). | High, 99%. |
| Reduce unsafe gameplay input and avoid saving scouting/capture progress during app-driven exit. | [InputManager](src/skill_reroller/input_manager.py), [screen highlight checks](src/skill_reroller/screen_reader.py), [focus tests](tests/test_input_focus.py), [README warnings](README.md). | High for implementation intent, 98%; not a guarantee of safety. |
| Distribute a Windows ZIP without personal profile folders or machine-specific calibration. | [release builder](devtools/build_dist.py), [build script](scripts/build_release_zip.bat), [README](README.md). | High, 98%. |
| Plan upgrades across weapon/element scopes and explicitly confirm saved progress. | Disabled **Plan My Upgrades** action and README's **Coming next** wording; [GUI](src/skill_reroller/gui.py), [README](README.md). | High that this is stated intent, 95%; unknown delivery plan. |
| Add Gog/Artian reinforcement capture. | Disabled **Gog/Artian Reinforcements** tab with **Coming soon** tooltip; [GUI](src/skill_reroller/gui.py). | Medium, 85%; only a placeholder, with no implementation specification. |

The repository does not establish release dates, priorities between the two placeholders, staffing, service-level objectives, a monetization model, or a broader product roadmap.

# Current Features

## 1. Shared character profiles - Complete

**Description:** A single **Character Profile** dropdown is mounted below the top AppBar on every route, outside scrolling tool content. Real profiles display a name and UUID suffix. A grey-styled, actionable **New Profile** entry is last in the list.

**Workflow:** Select a profile globally, or select **New Profile**, enter a unique name, and create it. The action sentinel is restored to the current real selection before the modal opens. Cancelling preserves selection. Successful selection is persisted and refreshes the active search, finder, processing, visualizer, or Armory context. Creation/selection is guarded against ongoing capture/processing.

**Evidence:** [GUI](src/skill_reroller/gui.py), `refresh_profiles`, `on_profile_change`, `on_new_profile`, and `mount_view` (approximately lines 154-320 and 2778 onward); [ProfileStore](src/skill_reroller/profiles.py); [shared-toolbar tests](tests/test_suite_home.py).

## 2. Automatic skill screenshot capture - Complete

**Description:** Performs one configured weapon/element's rerolls, saves indexed PNG crops, and separates screenshot capture from deferred skill-result processing.

**Workflow:** Open **OCR Auto Capture**, select the weapon/element, check GP, set requested rerolls and delay, optionally set TP, then start. Requested rerolls are the target without a startup material scan or cap; `0` runs until stopped or an error occurs. Runtime errors retain the normal capture-failure behavior. Alt+Q latches a stop request and allows an already-started capture cycle to finish before stopping. Resume uses remaining indices within the original requested endpoint. A normal completed run can return to title without saving.

GP is read-only here. Automatic capture saves the profile's capture setup but does not automatically advance saved GP. The normal GUI passes empty live target combinations and disables stop-on-match behavior.

**Evidence:** [GUI `on_run_click`](src/skill_reroller/gui.py) (lines 685-863), [GameLogic](src/skill_reroller/game_logic.py), [capture saving](src/skill_reroller/capture_batch.py), [timing tests](tests/test_capture_timing.py), [capture-mode tests](tests/test_optional_targets.py).

## 3. Manual screenshot capture and manual entry - Complete

**Description:** Two distinct workflows are supported.

- **Manual Capture:** Save the currently displayed skill crop without rerolling, dismissing, doing skill OCR, or returning to title. Uses entered TP, otherwise GP exactly; index must be at least 1. A successful save moves the capture TP field to the next index.
- **Auto off:** The **Auto** switch defaults to on; turning it off allows entering canonical primary/secondary skills directly, revisiting/editing existing indices, and saving result records without requiring screenshots. Its index starts at tracked temporary progress or GP, with a minimum of 1. Successfully saving index N advances the next Auto capture field to at least N + 1 and the ribbon's last-completed TP to at least N, preserving higher positions and GP. Failed saves and `+`/`-` navigation do not update TP; no manual-entry action moves the game or clears capture-error recovery checks.

**Evidence:** [GUI manual capture and manual-entry callbacks](src/skill_reroller/gui.py), [manual result representation](src/skill_reroller/weapon_results.py), [manual capture tests](tests/test_manual_capture.py), [manual-entry test](tests/test_optional_targets.py).

## 4. Deferred OCR processing and review - Complete

**Description:** Processes indexed captures in checked weapon/element groups, reuses unchanged results/corrections, and preserves uncertain or skipped records for retry.

**Workflow:** Open **Process Profile Captures**, select groups with pending images, and click **Process selected PNG's**. Both skill lines must match canonical names at strictly greater than 90% text similarity for automatic acceptance. Otherwise review the screenshot and two skill selectors, confirm, or skip. Suggestions at 75% or higher are preselected but not accepted automatically. Corrections are persisted in digest-aware override files.

Processing detects both new and changed captures. It does not automatically generate CSV or clean up images. This definition of processing-pending is different from the capture screen's display-only **unprocessed** count.

**Evidence:** [capture processor](src/skill_reroller/capture_batch.py), [OCR handler](src/skill_reroller/ocr_handler.py), [similarity helpers](src/skill_reroller/utils.py), [GUI review dialog](src/skill_reroller/gui.py) (lines 972-1053), [capture review tests](tests/test_capture_review.py).

## 5. Recorded-results status and capture warning - Complete

**Description:** Displays processed and not-yet-represented capture information immediately above **Capture Rerolls**.

**Current amber text:** `[total] results successfully resolved for the selected profile ([ahead] ahead | [unprocessed] unprocessed). Make sure this is the proper weapon you'd like to re-roll before proceeding.`

- `total` and `ahead` both count merged Parquet + active JSON results for the selected weapon/element; neither is a GP subtraction.
- `unprocessed` counts indexed PNG positions missing from that merged result set. A changed PNG at an already-recorded position does not increase this display count.
- Amber appears when the highest recorded index exceeds GP or that missing-position count is nonzero.
- Existing results with nothing beyond GP retain the green `known through position ... Nothing is recorded beyond your GP ...` message.
- An entirely empty combination retains the green `no captures or processed results for this combination` message.
- Starting at a position with **more than 50** stored results at or beyond it asks for confirmation before capture.

**Evidence:** [GUI `update_known_progress` / `KNOWN_AHEAD_CONFIRM_LIMIT`](src/skill_reroller/gui.py), [status and confirmation tests](tests/test_optional_targets.py). The label **ahead** is not mathematically equivalent to future-result count; see Open Questions.

## 6. Saved weapon search and targeting - Complete

**Description:** Searches exact canonical skill combinations over the selected profile's merged result scopes.

**Workflow:** Open **Search My Table**, optionally select a weapon and its recorded element, select one or more primary/secondary combinations, then **Find weapons**. Blank scope filters are wildcards. Either skill side may be blank, but at least one skill is required. Up to ten combination rows are supported; matching any populated row qualifies once. Results are sorted by numeric index, weapon, then element.

Weapon choices only contain recorded scopes. Element choices are restricted to the selected weapon and disabled when weapon is unset. Changing global profile or filters clears stale results. **Preview** opens an image modal; **Add to Targeted Weapon List** writes a separate snapshot whose scope is bound to the result, not subsequently changed controls.

**Evidence:** [GUI search](src/skill_reroller/gui.py) (lines 1590-1938), [WeaponResults search](src/skill_reroller/weapon_results.py), [TargetedWeaponList](src/skill_reroller/targeted_weapons.py), [search tests](tests/test_weapon_search.py).

## 7. Find My Position - Complete, with heuristic/coverage limitations

**Description:** Compares a sequence of scouting outcomes to recorded ranges to infer possible current and starting positions.

**Workflow:** Reload the intended save, select a specific recorded weapon/element, and use **Capture 5 Re-Rolls** or **Manual Re-Roll**. Temporary screenshots are processed in order. Unknown OCR or database gaps retain uncertain candidates. Switching weapon/element between observations is supported if the user also changes the in-game weapon. **Check master ledger** replays those observations against the local master separately, without additional rerolls.

Selecting a profile candidate saves `GP = candidate current position - number of observations`, preserving other settings. It does not save or rewind the game. The UI instructs the user to reload the original save without saving scouting rolls. Capture failures require reset/reload. Master comparison does not itself commit GP.

**Evidence:** [PositionFinder](src/skill_reroller/position_finder.py), [finder GUI](src/skill_reroller/gui.py) (lines 2240-2519), [finder tests](tests/test_position_finder.py).

## 8. Weapon Table Visualizer - Complete

**Description:** Aligns selected populated weapon/element tables on a common iterator grid.

**Workflow:** Open the visualizer with no tables selected; choose tables using their checkboxes or select/clear all. Loading a profile clears the selection. Page through 25 rows; jump to a nonnegative iterator; return to saved GP; drag to pan. Two header rows stay pinned vertically, and the bold iterator column stays pinned horizontally. Missing cells show **Unknown**. GP is amber; saved matching targets are yellow.

Only visible/nearby columns are rendered. Pan operations are serialized and update moving layers rather than the whole page. A known cell beyond the current persisted GP can be right-clicked and confirmed into the targeted list; GP is checked at dialog opening and confirmation. Pure viewing actions do not mutate stored results or GP.

**Evidence:** [visualizer](src/skill_reroller/weapon_table_visualizer.py), especially lines 17-110, 123-180, 258-366, and 441-518; [visualizer tests](tests/test_weapon_table_visualizer.py).

## 9. Armory and Quick-add targeted - Complete for recording/display

**Description:** Maintains acquired equipment independently of future-target snapshots.

**Workflow:** Open **Armory**, choose a right-side weapon filter, then **Add weapon**. Weapon types with no acquisitions are disabled. The compact modal collects required weapon, element, and two skills; three optional infusions; optional focus; and five optional reinforcement type/rank rows.

**Quick-add targeted** copies only known weapon/element/skills from a target into a new acquisition; unknown bonuses remain blank. Targets remain unchanged and duplicate acquisitions are allowed. Stale-profile dialogs cannot save into a newly selected context. No implemented edit/delete inventory workflow was found in the current Armory UI.

**Evidence:** [ArmoryStore](src/skill_reroller/armory.py), [Armory UI](src/skill_reroller/armory_view.py), [Armory tests](tests/test_armory.py).

## 10. Reports, profile compaction, and legacy migration - Complete

**Description:** Exports saved results and supports verified consolidation of active JSON into profile Parquet.

**Workflow:** **Generate report** writes a paired-skill CSV without OCR. **Compile profile data** writes a profile General Ledger Parquet and matching CSV. A subsequent confirmation can archive active JSON records already verified in the ledger into numbered `_part_N.json` files; those archives are not active overlays.

Creating/selecting a profile with a matching legacy character name can migrate named images, CSVs, and supported OCR confirmations. Migration verifies copies and stops on conflicts rather than overwriting unrelated data. It is distinct from simply changing the output root, which loads different data without moving it.

**Evidence:** [profile reports/archival](src/skill_reroller/profile_report.py), [profile migration](src/skill_reroller/profiles.py), [GUI export flow](src/skill_reroller/gui.py) (lines 1975-2164), [report tests](tests/test_profile_report.py), [profile tests](tests/test_profiles.py).

## 11. Local/community master ledgers - Complete locally; Partial sharing integration

**Description:** Aligns known patterns across profiles and preserves established master skill pairs during conflict handling.

**Workflow:** **Link profile to master** creates a read-only preview, then explicit **Update master ledger** applies eligible additions and keeps the previous Parquet backup. **Prepare submission** stages a profile Parquet locally. Maintainers call `MasterStore.compile()` and can approve review anchors programmatically or through the documented approval JSON.

The documented GitHub workflow requires users to commit/push/open a PR outside this application. The app neither uploads submissions nor provides a hosted community service or automatic maintainer UI.

**Evidence:** [MasterStore / MasterUpdate](src/skill_reroller/master_table.py), [GUI master actions](src/skill_reroller/gui.py), [README community instructions](README.md), [master tests](tests/test_master_table.py).

## 12. Skill picture references, previews, and explicit PNG cleanup - Complete with a lossy-to-originals tradeoff

**Description:** Uses one reference image per skill pair for preview fallback and eligibility for removing processed originals. README describes a mastered 21 x 14 = 294-pair library; that completeness is a documentation claim, not a fresh pixel/OCR audit in this analysis.

**Workflow:** Preview uses the unchanged original PNG, then a matching legacy archive original, then a clearly identified pair reference. **Clean up processed PNGs** covers the whole profile. **Verify PNG backups** checks eligibility; **Delete PNGs** rechecks before removal. Changed/unprocessed images and pairs without references are kept.

Normal GUI processing does not maintain the picture dictionary. Explicit library-level maintenance remains available. The installed master is read-only; if absent, reference readers can fall back to an existing output-root working library. The release builder does not include the local master picture dictionary.

**Evidence:** [SkillPictureLibrary](src/skill_reroller/skill_library.py), [image archive/cleanup](src/skill_reroller/image_archive.py), [GUI cleanup](src/skill_reroller/gui.py) (lines 1114-1238), [image archive tests](tests/test_image_archive.py), [release inputs](devtools/build_dist.py).

## 13. Environment calibration, backgrounds, feedback, and packaging

| Feature | Workflow and status | Evidence |
|---|---|---|
| Skill-region calibration | **Experimental:** choose 1080p/1440p or a custom normalized region, test a frozen crop with OCR, then save globally. Both named presets use the same rectangle; different HUD environments are not independently certified. | [environment UI](src/skill_reroller/environment_view.py), [environment model](src/skill_reroller/capture_environment.py), [region selector](src/skill_reroller/capture_region.py), [environment tests](tests/test_capture_environment.py). |
| Reroll delay test | **Experimental:** perform real rerolls at decreasing waits from 5 seconds in 0.5-second steps; report a workable minimum and optionally save it to the selected profile. User must account for consumed materials and unsaved progression. | [delay test](src/skill_reroller/environment_view.py), [GUI temporary progression](src/skill_reroller/gui.py), [delay tests](tests/test_optional_targets.py). |
| Backgrounds | **Complete:** choose one of three bundled landscapes or Off; persist choice for navigation/restart. Attribution is documented in README. | [GUI background callbacks](src/skill_reroller/gui.py), [background assets](data/backgrounds), [README](README.md). |
| Feedback | **Complete:** validate a nonempty comment; open a configured `mailto:` draft or copy the comment. No automatic submission or attachment collection is implemented. Checked-in recipient is blank. | [GUI `open_feedback`](src/skill_reroller/gui.py), [configuration](src/skill_reroller/config.toml), [feedback tests](tests/test_optional_targets.py). |
| Windows release ZIP | **Complete build implementation; current artifact stale:** build an allowlisted ZIP with source, configuration, master ledger, backgrounds, lockfile, and downloaded `uv.exe`. First-run launcher executes `uv run --locked main.py`. | [builder](devtools/build_dist.py), [build script](scripts/build_release_zip.bat), [existing ZIP](dist/Artian-Weapon-Suite-Windows.zip). |
| Upgrade planner / reinforcement capture | **Partial:** named, disabled UI placeholders only. Manual reinforcement metadata in Armory is implemented, but reinforcement capture is not. | [GUI disabled tools/tabs](src/skill_reroller/gui.py), [README](README.md), [Armory UI](src/skill_reroller/armory_view.py). |

# Application Architecture

## Architecture style and boundaries

**Fact:** This is a local, file-backed Python desktop application, launched by Flet. There is no first-party API server, relational database layer, authentication system, hosted synchronization client, or queue service in the examined implementation. This is not a claim about all networking performed internally by installed dependencies. [main.py](main.py), [package initializer](src/skill_reroller/__init__.py), [GUI imports](src/skill_reroller/gui.py), [package dependencies](pyproject.toml).

The application is organized into domain-oriented modules, but `create_app()` is also a large orchestration/state boundary: it owns routes, shared profile selection, capture options, temporary-progress warnings, processing/review dialogs, search, finder sessions, and master actions. Separate view modules exist for Armory, environment settings, and the visualizer.

## Component responsibilities

| Component | Responsibility | Main dependencies |
|---|---|---|
| [main.py](main.py), [__init__.py](src/skill_reroller/__init__.py) | Launch Flet and export `create_app`. | Flet, GUI. |
| [gui.py](src/skill_reroller/gui.py) | Shared application state, navigation, workflow dispatch, dialogs, warnings, profile/tool refresh. | Almost all domain modules and view factories. |
| [config.py](src/skill_reroller/config.py), [config.toml](src/skill_reroller/config.toml) | Load global options, keybindings, skill/weapon catalogs, paths, timing defaults at import time. | Standard-library TOML reader; GUI writes TOML through `toml`. |
| [profiles.py](src/skill_reroller/profiles.py) | Registry, selected profile, saved capture setup, validation, legacy migration. | Filesystem, UUIDs, configuration. |
| [game_logic.py](src/skill_reroller/game_logic.py) | Reroll cycle, requested target, stop/wait behavior, optional lower-level live matching, capture execution. | InputManager, ScreenReader, OCR, capture/table utilities. |
| [input_manager.py](src/skill_reroller/input_manager.py), [screen_reader.py](src/skill_reroller/screen_reader.py) | Foreground checks, simulated keys, screenshots, normalized crops, visual menu guards. | Windows APIs, pydirectinput, Pillow, OpenCV. |
| [capture_batch.py](src/skill_reroller/capture_batch.py), [ocr_handler.py](src/skill_reroller/ocr_handler.py), [utils.py](src/skill_reroller/utils.py) | Capture filenames/saving; pending detection; deferred OCR; review reuse; canonical similarity. | PaddleOCR, OpenCV/NumPy, WeaponResults, optional working library/legacy tables. |
| [weapon_results.py](src/skill_reroller/weapon_results.py) | Lightweight record validation, profile-ledger base plus JSON overlay, manual results, scope discovery, exact search. | PyArrow, filesystem, configured catalogs. |
| [profile_report.py](src/skill_reroller/profile_report.py) | Read merged records, export CSV/Parquet, calculate six-pair hashes, compact/archive verified deltas. | WeaponResults, PyArrow, capture processing. |
| [master_table.py](src/skill_reroller/master_table.py) | Submission staging, candidate-offset alignment, review approval, compilation, local update preview/apply. | PyArrow, hashing, file-backed ledgers. |
| [position_finder.py](src/skill_reroller/position_finder.py) | Candidate filtering across observations and recorded scopes, uncertainty, master replay. | Result snapshots, master records. |
| [targeted_weapons.py](src/skill_reroller/targeted_weapons.py), [armory.py](src/skill_reroller/armory.py) | Separate prospective-target and acquired-equipment stores. | Filesystem, catalog validation; Armory includes write locking. |
| [skill_library.py](src/skill_reroller/skill_library.py), [image_archive.py](src/skill_reroller/image_archive.py) | Reference/legacy image storage, hash verification, preview fallback, cleanup planning. | PNG bytes, OpenCV, filesystem, result records. |
| [table_manager.py](src/skill_reroller/table_manager.py), [weapon_tables.py](src/skill_reroller/weapon_tables.py) | Legacy CSV normalization and weapon partitions; TableManager is also reused in memory for visualization. | CSV files or in-memory rows. |
| [armory_view.py](src/skill_reroller/armory_view.py), [environment_view.py](src/skill_reroller/environment_view.py), [weapon_table_visualizer.py](src/skill_reroller/weapon_table_visualizer.py) | Dedicated UI factories; passed callbacks/context keep them connected to global selection. | Flet and relevant domain modules. |
| [capture_environment.py](src/skill_reroller/capture_environment.py), [capture_region.py](src/skill_reroller/capture_region.py) | Validated global skill-region override and interactive frozen-screen selection. | JSON, OpenCV, ScreenReader. |

## Primary data flows

```text
main.py -> Flet create_app -> shared selected profile + current tool

Capture:
profile setup + global coordinates/keybindings
  -> foreground-checked reroll inputs
  -> wait -> skill crop -> question-mark safety OCR
  -> verified indexed PNG
  -> optional guarded return without saving

Deferred processing:
indexed PNG + digest-aware corrections/prior records
  -> OCR/canonical matching -> optional human confirmation
  -> active weapon/element JSON delta

Read/compile:
profile Parquet base + active JSON overlays
  -> search / status / finder / visualizer / CSV report
  -> profile General Ledger Parquet + CSV
  -> optional verified JSON archival

Master:
processed profile ledger -> local submission or local update preview
  -> six-pair matching windows -> candidate offsets -> overlap validation
  -> explicit apply/compile -> master ledger + review/conflict metadata

Equipment:
search/visualizer result -> targeted snapshot
targeted snapshot or manual form -> separate Armory acquisition
```

The filesystem catalog and the actual game state are **not one transaction**. Saving a PNG/result or GP value does not move, save, or rewind the game. Conversely, a reroll can advance unsaved game state even if a later screenshot/write fails. [GUI temporary-progress tracking](src/skill_reroller/gui.py), [GameLogic](src/skill_reroller/game_logic.py), [finder](src/skill_reroller/position_finder.py).

## Concurrency and UI updates

Long-running capture, processing, calibration, delay-test, cleanup, and finder actions use daemon threads. A shared GUI `threading.Lock` serializes major operations, blocks navigation/profile changes, and coordinates disabled controls. Review dialogs use `threading.Event` to suspend a worker until confirmation/dismissal. Targeted writes and visualizer panning have additional in-process locks. [GUI](src/skill_reroller/gui.py), [environment UI](src/skill_reroller/environment_view.py), [visualizer](src/skill_reroller/weapon_table_visualizer.py).

These are in-process coordination mechanisms, not distributed or inter-process locks. UI updates occur from worker callbacks in this implementation; behavior under every Flet lifecycle/shutdown condition is not established by the repository.

## External dependencies and services

| Boundary | What is evidenced |
|---|---|
| *Monster Hunter Wilds* | External desktop program located by configured title; screen pixels and input are the integration, not a documented game API. [config](src/skill_reroller/config.toml), [input manager](src/skill_reroller/input_manager.py). |
| PaddleOCR/PaddlePaddle | In-process OCR dependency. Code configures English and disables orientation/unwarping helpers. Exact model identifiers, caches, and download policy are not specified by first-party code. [OCR handler](src/skill_reroller/ocr_handler.py), [dependencies](pyproject.toml). |
| Package registries | Lockfile contains registry/wheel sources; first-run ZIP instructions require internet for setup. [uv.lock](uv.lock), [README](README.md), [launcher generation](devtools/build_dist.py). |
| GitHub/uv distribution | Builder downloads the latest Windows x64 uv ZIP and its MIT license. This is a build-time dependency, not application data upload. [builder](devtools/build_dist.py). |
| Email/clipboard | User-directed `mailto:` draft or local clipboard copy; no direct email-send API. [feedback implementation](src/skill_reroller/gui.py). |
| Community GitHub sharing | Documented manual submission/PR workflow; application writes local files only. No repository identity or hosted endpoint is configured for it. [README](README.md), [MasterStore](src/skill_reroller/master_table.py). |

## Development tooling and test evidence

The scripts below are development/calibration aids, not additional user-facing suite screens. Several operate on bundled sample images and write reports or marked-up images when run; none was executed for this analysis.

| Tool | Responsibility |
|---|---|
| [convert_coords.py](devtools/skill_reroller/convert_coords.py) | Convert example pixel coordinates to normalized coordinates, using a default 2560 x 1440 basis. |
| [materials_analyzer.py](devtools/skill_reroller/materials_analyzer.py) | Inspect sample material OCR text, positions, and scores. |
| [materials_area_verifier.py](devtools/skill_reroller/materials_area_verifier.py) | Draw configured material-row regions on a sample image. |
| [skills_area_verifier.py](devtools/skill_reroller/skills_area_verifier.py) | Draw the configured skill region and auto-select point. |
| [skills_layout_detector.py](devtools/skill_reroller/skills_layout_detector.py), [debug variant](devtools/skill_reroller/skills_layout_detector_debug.py) | Inspect sample OCR boxes/normalized positions or dump raw OCR structure. |
| [weapon_info_verifier.py](devtools/skill_reroller/weapon_info_verifier.py) | Draw configured weapon-name/element regions for visual inspection. |
| [window_lister.py](devtools/skill_reroller/window_lister.py) | List desktop window titles through pygetwindow. |
| [build_dist.py](devtools/build_dist.py) | Construct the allowlisted Windows release ZIP, sanitize packaged settings, and verify archive integrity. |
| [run_skill_reroller.bat](scripts/run_skill_reroller.bat), [build_release_zip.bat](scripts/build_release_zip.bat) | Development launch and Windows build convenience entry points. |

The test suite is primarily `unittest`-style, with temporary directories and mocks for gameplay/UI boundaries. Its module families cover profile/migration validation; result/CSV/Parquet behavior; capture timing/focus/manual/review; OCR/region calibration; skill/image references and cleanup; finder/master alignment; targeting/Armory; and suite/search/visualizer controls. Test coverage is evidence of intended contracts, not verified live-game compatibility. Some devtool OCR initialization differs from the application's English runtime configuration; sample tools are not an authoritative supported-language matrix. [tests](tests), [runtime OCR](src/skill_reroller/ocr_handler.py), [sample OCR tools](devtools/skill_reroller).

# Data Model

## Storage strategy

There is no application-owned SQL database or ORM. The principal persistence mechanisms are JSON, Parquet, CSV, PNG, and a small preference text file. Logical relationships are validated in code rather than enforced by database foreign keys.

```text
output-root/
  profiles.json
  skill_picture_library.json                 optional existing working references
  <profile-suffix>/
    <profile-suffix>_gl.parquet               profile base ledger
    <profile-suffix>_gl.csv                   spot-check export, not authority
    <profile-suffix>_report.csv               paired-skill report
    <profile-suffix>_target_upgrades.json      prospective targets
    <profile-suffix>_armory.json               acquired equipment
    <weapon>/
      <safe-element>/
        <profile-suffix>_<weapon>_<safe-element>.json
        <suffix>_<weapon-alias>_<element-code>_<index>.png
        OCR_Overides.json
        archive/<result-basename>_part_<N>.json
        diagnostics/<diagnostic-image>.png
```

This tree describes current profile-scoped storage. Legacy file locations can also be read/migrated; it is not a claim that every folder currently contains every file. Safe non-elemental folders use `None - Non-elemental`. [result paths](src/skill_reroller/weapon_results.py), [capture names](src/skill_reroller/capture_batch.py), [report paths/archival](src/skill_reroller/profile_report.py).

Application-relative assets/preferences include [data/master_gl.parquet](data/master_gl.parquet), its prior-version backup/CSV when written, [data/master_skill_picture_library.json](data/master_skill_picture_library.json), background images and `data/background.txt`. Machine calibration is [capture_environment.json](src/skill_reroller/capture_environment.json); global application defaults are [config.toml](src/skill_reroller/config.toml).

## Primary entities and schemas

### Profile and selected profile

`profiles.json` has a `profiles` array and `selected_id` UUID or null; there is no registry schema-version field. Each entry stores:

| Field | Meaning/validation |
|---|---|
| `id`, `name` | Full UUID and validated character label; names are case-insensitively unique within one output root. |
| Derived folder suffix | Last six UUID characters; collisions with registered profiles/existing folders are rejected or retried on creation. |
| `max_attempts` | Nonnegative integer target; zero means run until stopped or an error occurs. |
| `current_confirmed_count` | Nonnegative saved GP. |
| `weapon`, `element` | Members of configured catalogs. |
| `return_to_title` | Boolean per-profile preference. |
| `reroll_delay` | Finite bounded delay, 0.5-30 seconds. |

Older entries missing capture settings receive defaults: 10 attempts, GP 0, first configured weapon/element, return enabled, and configured animation delay. These are not identical to all checked-in legacy TOML values. Selection must refer to an existing profile. [profiles](src/skill_reroller/profiles.py) (lines 17-200), [profile tests](tests/test_profiles.py).

### Weapon result

Current JSON schema version is `2`:

```json
{
  "schema_version": 2,
  "profile": "<six-character profile suffix>",
  "weapon": "Bow",
  "element": "Fire",
  "results": {
    "bow/fire/<encoded-capture-name>.png": {
      "sha256": "<64-character SHA-256>",
      "index": 1,
      "primary": "<configured series skill>",
      "secondary": "<configured group skill>"
    }
  }
}
```

Keys are lowercase profile-relative paths belonging to the declared scope. Indices are positive integers and unique within that scope; valid canonical skills and image/hash representation are required. Manual rows have a `.manual` key and empty digest rather than fabricated image bytes. Legacy schema/location support is explicit; conflicting duplicate sources can raise rather than silently choose. [WeaponResults](src/skill_reroller/weapon_results.py) (lines 67-244 and manual-result methods), [result tests](tests/test_weapon_results.py).

**Overlay relationship:** Load the profile Parquet base, then apply active JSON by weapon/element/index. JSON wins at an overlapping position. Save only differences from the ledger where possible. An absent image does not invalidate its skill record. Numbered archived JSON is not loaded as another active delta. [WeaponResults](src/skill_reroller/weapon_results.py), [profile report](src/skill_reroller/profile_report.py).

### Capture and OCR correction

A capture belongs to a profile, weapon, element, and positive result index. PNG content hashes identify whether pixels have changed; identical pixels at different indices remain separate results. Encoded names include profile suffix, weapon alias, element code, and index. Legacy `Run_Index#.png` remains readable; an encoded capture supersedes an old filename for the same index without deleting it. Diagnostic images are excluded from normal indexed processing.

`OCR_Overides.json` is the implemented filename spelling. Corrections retain image identity/hash and selected skills so overwritten pixels cannot reuse an unrelated correction. The processor also supports older confirmation layouts. [capture processor](src/skill_reroller/capture_batch.py), [migration](src/skill_reroller/profiles.py), [capture alias tests](tests/test_capture_aliases.py), [review tests](tests/test_capture_review.py).

### Profile General Ledger and CSV report

The profile Parquet contains:

- `Iterator`: int64 rows from 1 to the highest known index, including gaps.
- Six string columns per configured scope: `<Weapon>_<Element>_Primary`, `_Secondary`, `_Image`, `_SHA256`, `_Plus5Hash`, `_Minus5Hash`.
- Missing/unexplored skill/image/hash values represented as `"Unknown"`. Manual results have skills but no capture/hash.
- Plus/Minus hashes are null when their six-row known window is incomplete.

With 14 configured weapons and 10 elements, the generated profile ledger has `1 + 6 * 140 = 841` columns. This is a schema calculation from code/configuration, not a claim about every legacy Parquet. A matching ledger CSV has the same columns; a separate report uses `Index` and paired skill columns with blank missing cells. Neither CSV is the canonical source for current GUI searches. [profile ledger generator](src/skill_reroller/profile_report.py) (lines 89-178), [catalog configuration](src/skill_reroller/config.toml), [report tests](tests/test_profile_report.py).

### Master alignment and submissions

Alignment uses a SHA-256 of six ascending `Primary+Secondary` pairs joined by `|`:

- Plus5: current row and next five.
- Minus5: prior five and current row.
- Iterator is not included in the hash.
- A matching same-scope window proposes `offset = master iterator - profile iterator`.
- All overlapping known cells are checked for each proposed offset.
- Reject if `disagreements * 10 > agreements`; exactly one disagreement per ten agreements is tolerated.
- Require a single surviving offset; multiple survivors are **ambiguous**.
- At least five distinct scope columns with matching windows voting for that offset are needed for automatic **linked** status. Fewer require **review**.

`MasterStore.compile()` picks the largest submitted fragment as **base**, then retries others as links expand coverage. Statuses include base, linked, review, pending, ambiguous, and conflicting. Master numbering is normalized to start at 1; existing pairs win conflicts. Sources are recorded per scope/cell.

Files include `submissions/<full-UUID>.parquet`, master Parquet/CSV, `master_links.json`, `master_conflicts.json`, `master_review.json`, and optional `approved_links.json`. Review approvals are anchored to a matched window, not just a mutable numeric offset.

Submission validation requires a UUID, readable Iterator-bearing Parquet, and known canonical cells, but is not an exhaustive validation of every profile-ledger column or positive/unique iterator at submission time. Local preview performs additional iterator checks. [master module](src/skill_reroller/master_table.py) (lines 35-39, 88-182, 216-308, 348-470), [master tests](tests/test_master_table.py).

### Targeted weapon

Schema version `1`, root `profile` is a six-character suffix, and `weapons` entries contain exactly weapon, element, image, SHA-256, index, primary, and secondary. Identity is `(weapon, element, index)` within a profile; a changed snapshot replaces the prior one, while an identical snapshot need not write. The legacy `targeted_weapons.json` fallback is retained. [target store](src/skill_reroller/targeted_weapons.py), [target tests](tests/test_targeted_weapons.py).

Targets describe a desired recorded outcome, not proof that an item was acquired. Visualizer targeting enforces index beyond current GP; search additions use the shared target writer without that visualizer-specific gate. [visualizer gate](src/skill_reroller/weapon_table_visualizer.py), [GUI search add](src/skill_reroller/gui.py), [target store](src/skill_reroller/targeted_weapons.py).

### Armory acquisition

Root fields are `schema_version`, `profile` (full UUID), and `weapons`. Required entry fields are weapon, element, primary, secondary, infusion, and reinforcement; focus is optional.

- Three infusion string slots, each blank or a typed Attack/Affinity/Element choice for new typed entries.
- Optional focus: blank or Attack/Affinity/Element.
- Five reinforcement slots: legacy strings or `{ "type": ..., "rank": ... }`.
- Typed reinforcement choices: Attack, Affinity, Element, Sharpness/Ammo Boost; rank 1-4.
- A typed row requires both type and rank or both blank.
- Schema 1 accommodates legacy free text; schema 2 accommodates typed values. The loader accepts both but does not fully require entry representation to match the declared version.
- Duplicate acquisitions remain separate. No target-index or capture identity is required for an acquisition.

**Relationship:** Quick-add is a one-way copy of known target properties, not a foreign-key link or target removal. [ArmoryStore](src/skill_reroller/armory.py), [quick-add UI](src/skill_reroller/armory_view.py), [Armory tests](tests/test_armory.py).

### Skill pictures and older image archives

Picture-library schema version `1` contains `pictures`, `declined`, and `migrated_archives`. A picture stores primary/secondary pair, digest, Base64 lossless PNG, optional scores, source, and origin. At most one selected reference is kept per pair. PNG signature, decode, and digest are checked. Scores indicate text similarity, not statistical correctness.

Older per-scope `*_images.json` archives retain exact pixels for preview where available. Pair references do not preserve every original capture. Origin metadata and images can carry identifying/contextual information even though hashes are verified. [skill library](src/skill_reroller/skill_library.py), [image archive](src/skill_reroller/image_archive.py), [README](README.md).

## Data integrity and transaction limits

Many JSON/PNG writes use temporary files, verification, and replacement; failures preserve prior individual files. Registry changes restore in-memory state when persistence fails. Cleanup and archival revalidate eligibility before deletion.

These protections are **not a multi-file transaction**: Parquet and CSV targets are replaced sequentially; master backup/update and migration comprise several writes/deletions. Shared GUI locks do not protect against another application process editing the same root. Global `config.toml` saving writes directly rather than using the same atomic replacement pattern. [profiles](src/skill_reroller/profiles.py), [capture saving](src/skill_reroller/capture_batch.py), [profile exports](src/skill_reroller/profile_report.py), [master update](src/skill_reroller/master_table.py), [GUI `save_settings`](src/skill_reroller/gui.py).

# User Interface

## Screen and navigation map

All routes receive the shared profile toolbar, feedback action, and common temporary-progress/return-warning panel through `mount_view()`. The warning is only visible when its state requires it. The app uses a dark amber-seeded theme and a resizable/maximizable window, initially 720 x 960 with a 720 x 320 minimum. [GUI](src/skill_reroller/gui.py), [home/toolbar tests](tests/test_suite_home.py).

| Route | Screen | Principal actions |
|---|---|---|
| `/` | MH Wilds Artian Weapon Suite | Launch OCR Auto Capture, Find My Position, Search My Table, Process Profile Captures, Visualizer, Armory; settings cog. Plan My Upgrades disabled. |
| `/reroll` | Re-Roll Automation Tool | Help, active Gogma Skills tab, Auto switch (on by default; off for manual entry), weapon/element setup, GP/TP, delay, capture/resume, manual capture, guarded return, cleanup, open processing/search. |
| `/search` | Search saved weapons | Optional scope filters, skill combination rows, Find weapons, target add, modal preview. |
| `/process` | Process Profile Captures | Pending-group checklist, processing/review, CSV report, profile compile, submission staging, local master link/update, cleanup. |
| `/position` | Find My Position | Specific recorded scope, read-only GP, 5-roll/single-roll scouting, candidate selection, master comparison, reset. |
| `/visualize` | Weapon Table Visualizer | Table selection, paging/jump/GP navigation, pan/reset, known-cell targeting. |
| `/armory` | Armory | Chest-style acquisition display, weapon filters, manual add or quick-add target modal. |
| `/settings` | Environment Settings | Shared output storage, background choice, skill-region selection/test/save, delay measurement/save. |

**Navigation facts:** Most back arrows return home. Search preserves its origin route when opened from the reroll toolbar and uses that origin for back navigation. Ongoing locked work blocks tool changes. Profile changes are global rather than an independent search-only selection. [GUI routing/search origin](src/skill_reroller/gui.py), [dedicated view modules](src/skill_reroller), [navigation tests](tests/test_optional_targets.py), [search tests](tests/test_weapon_search.py).

## Important workflow distinctions

1. **Screenshot capture is not result resolution:** indexed PNGs can exist with no saved skills.
2. **Processing is not exporting:** the processing button writes result JSON; reports/Parquet are separate explicit actions.
3. **GP is not TP:** GP is persisted saved progress; the TP input and warning tracker are temporary application state. The capture TP input is the next screenshot index, whereas the warning ribbon tracks current unsaved game progress.
4. **Position selection is not game reload:** it writes GP; the user must reload without saving.
5. **Targeting is not acquisition or progression:** a targeted snapshot and an Armory record do not advance GP or equip an item in-game.
6. **Changing output storage is not migration:** it switches the active registry/root.
7. **Cleanup verification is not a backup of every original:** a pair-reference picture can satisfy eligibility even though exact original pixels will be lost.

**Evidence:** [GUI](src/skill_reroller/gui.py), [GameLogic](src/skill_reroller/game_logic.py), [result/report model](src/skill_reroller/weapon_results.py), [finder](src/skill_reroller/position_finder.py), [Armory](src/skill_reroller/armory.py), [cleanup](src/skill_reroller/image_archive.py).

## User-visible safeguards

Foreground checks precede gameplay keys. Return navigation is fail-closed: verify the selected Items & Equipment/Crafting List state, then verify the final **Return to the title screen? / Return without Saving** prompt and middle highlight twice, with a final fresh highlight check. Neighbor options must not be highlighted. Failed verification stops before final confirmations and preserves a red warning.

The checked-in confirmation key is **Space**, not hard-coded F. Menu checks require English strings, 16:9 captures, minimum 720-pixel height, and fixed normalized/HSV regions. These safeguards do not guarantee immunity to focus changes or user input between verification and a key. [input manager](src/skill_reroller/input_manager.py) (lines 86-154), [screen reader](src/skill_reroller/screen_reader.py) (lines 8-41), [keybindings](src/skill_reroller/config.toml), [focus tests](tests/test_input_focus.py).

# Technical Constraints

| Source of constraint | Evidenced constraint and consequence |
|---|---|
| Platform | Windows input/foreground APIs and Windows launchers establish Windows as the implemented delivery target. Lockfile markers for other platforms do not demonstrate cross-platform automation support. [input manager](src/skill_reroller/input_manager.py), [builder](devtools/build_dist.py), [uv.lock](uv.lock). |
| Runtime/dependencies | Python `>=3.13`; `.python-version` selects 3.13. Flet 0.28.3, keyboard 0.13.5, OpenCV 4.12.0.88, PaddleOCR 3.3.2, PaddlePaddle 3.2.2, Pillow 12.0.0, pydirectinput 1.0.4; PyArrow has a lower-bound declaration and is resolved by the lockfile. [pyproject](pyproject.toml), [.python-version](.python-version), [lockfile](uv.lock). |
| Screen capture | Primary-display-relative normalized crops, not a configurable game-window/secondary-monitor coordinate system. HUD scaling/window movement/aspect ratio can invalidate crops. [screen reader](src/skill_reroller/screen_reader.py), [environment UI](src/skill_reroller/environment_view.py). |
| OCR | Exactly two populated spatial skill rows and configured catalogs are required for confident acceptance. Similarity thresholds are fixed helper behavior, separate from the legacy live-match threshold in TOML. [OCR](src/skill_reroller/ocr_handler.py), [helpers](src/skill_reroller/utils.py), [config](src/skill_reroller/config.toml). |
| Capture target | Requested attempts are not capped by materials or changed by runtime errors. No startup material OCR is performed; zero runs until stopped or an error occurs. [GameLogic](src/skill_reroller/game_logic.py). |
| Input safety | Focus and OCR/highlight guards rely on recognizable current menus and fixed regions. No game API confirms a save-state transaction. [input manager](src/skill_reroller/input_manager.py), [screen reader](src/skill_reroller/screen_reader.py). |
| Scope/index model | Records require known configured weapon/element/skills; progression is modeled on integer indices shared across scopes. Introducing catalogs or alternate iteration semantics affects validation, hashes, exports, and comparisons. [config](src/skill_reroller/config.toml), [results](src/skill_reroller/weapon_results.py), [master](src/skill_reroller/master_table.py). |
| Ledger size | Profile Parquet is dense from iterator 1 through max result index across all configured scopes. Sparse/high-index imports can make compilation and in-memory tables large. [profile generator](src/skill_reroller/profile_report.py). |
| UI performance | Visualizer virtualizes horizontal columns and pages rows, but loads available result data on refresh. Search builds a card for every match; no search-result pagination was found. [visualizer](src/skill_reroller/weapon_table_visualizer.py), [GUI search](src/skill_reroller/gui.py). |
| Flet workaround | Shared tool ListViews set `build_controls_on_demand=False`; the code comment identifies a Flet 0.28 hidden-child count issue. This avoids that lazy-list path but can increase control count in long forms/results. [GUI `mount_view`](src/skill_reroller/gui.py), [list tests](tests/test_optional_targets.py). |
| Filesystem portability | Result keys are lowercase and scope-normalized; filesystem names avoid `/` in the non-elemental name. The release builder rejects symlinked/out-of-root inputs. [results](src/skill_reroller/weapon_results.py), [builder](devtools/build_dist.py). |
| Offline/setup | README requires internet for first launch; dependencies/models are not supplied as a guaranteed fully offline runtime. The builder's uv binary is downloaded separately. [README](README.md), [builder](devtools/build_dist.py), [OCR](src/skill_reroller/ocr_handler.py). |
| Configuration | Global defaults load at module import. Skill-region overrides are loaded for new captures and have explicit precedence. Directly editing other TOML constants may require restart. [config](src/skill_reroller/config.py), [capture environment](src/skill_reroller/capture_environment.py). |
| Distribution licensing | Project declares GPL-3.0-or-later; builder includes GPL text and uv MIT notices. Landscape attribution appears in README. Rights/provenance for all game-image references and master data are not established by those declarations. [LICENSE](LICENSE), [pyproject](pyproject.toml), [README](README.md), [builder](devtools/build_dist.py). |

# Assumptions Being Made By The Software

## Explicit assumptions/statements

| Assumption | Repository evidence | What this analysis can conclude |
|---|---|---|
| Different weapon/element rerolls can be compared through a shared progression index. | [mechanism specification](docs/agents/reroll_mechanism_spec.md), [finder](src/skill_reroller/position_finder.py), [ledger schema](src/skill_reroller/profile_report.py). | The software is built around this model; it does not prove the model for every game update/save. |
| Reloading after return without saving restores the appropriate original sequence state. | [README workflows](README.md), [mechanism spec](docs/agents/reroll_mechanism_spec.md), [return warning](src/skill_reroller/gui.py). | This is a user/game workflow expectation. The app does not observe a successful later reload. |
| Primary skill is the top/series row and secondary the bottom/group row. | [OCR row grouping](src/skill_reroller/ocr_handler.py), [review UI](src/skill_reroller/gui.py), [catalogs](src/skill_reroller/config.toml). | Matching, data columns, and reference pairs use this ordering. |
| 1080p/1440p normalized layouts are starting points, not universal calibration. | [environment UI](src/skill_reroller/environment_view.py), [presets](src/skill_reroller/capture_environment.py), [README](README.md). | User verification/custom selection is required for differing environments. |
| Question-mark placeholder or unreadable safety OCR means a capture cycle should stop. | [OCR safety check](src/skill_reroller/ocr_handler.py), [GameLogic](src/skill_reroller/game_logic.py). | Fail-stop intent is implemented; detection still depends on OCR recognizing the display. |
| Incomplete six-pair windows must not link profiles. | [window hashes](src/skill_reroller/profile_report.py), [alignment](src/skill_reroller/master_table.py). | Null-window behavior is explicit, reducing unsupported alignment. |

## Implicit assumptions/inferences from implementation

- **Pixel-layout stability:** normalized rectangles, highlight-color thresholds, and exact English prompts imply reasonably stable HUD/menu design. [screen reader](src/skill_reroller/screen_reader.py), [input manager](src/skill_reroller/input_manager.py).
- **No external sequence changes during scouting:** candidate advancement assumes each observation follows the prior one by exactly one reroll; switching weapon scopes is modeled, manual reload/rerolls mid-session are not. [PositionFinder](src/skill_reroller/position_finder.py), [finder UI instructions](src/skill_reroller/gui.py).
- **One operational writer/context:** GUI locks imply one coordinated app session; atomic file replacement alone does not resolve concurrent writers. [GUI](src/skill_reroller/gui.py), [stores](src/skill_reroller/profiles.py), [Armory](src/skill_reroller/armory.py).
- **Catalog compatibility:** reading stored results assumes configured skill and scope names remain valid. Unknown/new game content is not automatically added to the catalogs. [config](src/skill_reroller/config.toml), [record validation](src/skill_reroller/weapon_results.py).
- **Repeated patterns can indicate alignment but are not inherently unique:** the code explicitly tests all proposed offsets and refuses ambiguous survivors; no statistical uniqueness guarantee is established. [master alignment](src/skill_reroller/master_table.py).
- **A pair reference can substitute for a preview, not original provenance:** cleanup eligibility assumes users accept reference-image fallback after deletion. [image archive](src/skill_reroller/image_archive.py), [cleanup dialog](src/skill_reroller/gui.py).
- **Runtime packaging supplies transitive imports:** first-party code uses packages such as `toml` and NumPy that are not individually listed as direct project dependencies. Current lockfile resolves transitive dependencies, but their long-term availability is a dependency-chain assumption. [GUI imports](src/skill_reroller/gui.py), [screen/OCR dependencies](src/skill_reroller/screen_reader.py), [manifest](pyproject.toml), [lockfile](uv.lock).

# Known Risks

These are architecture/maintenance risks evidenced in the repository, not claims of demonstrated crashes, exploits, or data loss during this analysis.

| Risk | Evidence and implication |
|---|---|
| Large orchestration module and closure-coupled state | [gui.py](src/skill_reroller/gui.py) is approximately 2,973 lines and owns many workflows. Changes to profile selection, TP, dialogs, or locks can have cross-tool effects. Separate view modules reduce but do not remove coupling. |
| Heuristic automation at a safety-sensitive boundary | Exact labels, coordinates, OCR, and color thresholds can fail after game/HUD/language changes. Guards stop on uncertainty, but cannot eliminate check-to-input races or verify subsequent manual reload. [input manager](src/skill_reroller/input_manager.py), [screen reader](src/skill_reroller/screen_reader.py), [README](README.md). |
| Tracking divergence after failures | A reroll can happen before a screenshot/save fails; TP field counts and game progress are not always the same. Warning tracking mitigates this, but recovery still relies on user action. [GUI tracking/capture completion](src/skill_reroller/gui.py), [GameLogic](src/skill_reroller/game_logic.py). |
| Partial multi-file updates | CSV/Parquet export, master update/backup, and migration are not a single filesystem transaction. [profile exports](src/skill_reroller/profile_report.py), [master update](src/skill_reroller/master_table.py), [migration](src/skill_reroller/profiles.py). |
| Incomplete input-schema validation at some boundaries | Master submit validates selected requirements but not the full ledger/positive-unique iterator contract; Armory accepts v1/v2 content without strict representation/version correspondence. [master](src/skill_reroller/master_table.py), [Armory](src/skill_reroller/armory.py). |
| Potential large-data cost | Dense ledgers span to maximum index; search renders every match; eager lists bypass lazy rendering. Visualizer controls are reduced, but no hard supported data-size limit is specified. [profile generator](src/skill_reroller/profile_report.py), [GUI](src/skill_reroller/gui.py), [visualizer](src/skill_reroller/weapon_table_visualizer.py). |
| Library absence in clean release | Builder includes master ledger but not mastered/working picture libraries. Clean recipients may have saved skills but no reference fallback after original PNG removal. Cleanup requires references and therefore may offer no eligible images. [builder](devtools/build_dist.py), [library resolution](src/skill_reroller/skill_library.py), [cleanup](src/skill_reroller/image_archive.py). |
| Release/source drift | Read-only hash comparison found eight differing modules between current source and both included ZIP/extracted distribution: armory, armory_view, environment_view, gui, input_manager, screen_reader, weapon_results, weapon_table_visualizer. The included artifact does not represent all current behavior. [current source](src/skill_reroller), [distribution](dist), [builder](devtools/build_dist.py). |
| Build reproducibility outside Python lockfile | uv binary is downloaded from `latest`, license from `main`; builder checks archive structure/ZIP integrity, not a pinned binary digest. Python package locking does not pin this bootstrap tool. [builder](devtools/build_dist.py), [uv.lock](uv.lock). |
| Documentation/test drift | README has older profile-workspace wording, an outdated JSON tree, and inconsistent pending-count wording. Some search tests still expect inline preview/filename display or red in-view errors while implementation uses modal preview/SnackBars. These are observed mismatches, not freshly executed failures. [README](README.md), [search tests](tests/test_weapon_search.py) (lines 277-366), [GUI search/preview](src/skill_reroller/gui.py). |
| Legacy paths enlarge the maintenance surface | CSV utilities, combined/older JSON locations, several confirmation layouts, old image archives, and character-name migration remain supported alongside current storage. [tables](src/skill_reroller/weapon_tables.py), [results](src/skill_reroller/weapon_results.py), [migration](src/skill_reroller/profiles.py), [image archive](src/skill_reroller/image_archive.py). |
| No repository-evidenced release gate/ownership policy | Tests are substantial, but no local CI configuration, lint/type-check configuration, formal compatibility matrix, or component ownership map was found. Package metadata remains generic. [tests](tests), [pyproject](pyproject.toml), [root inventory](.). |
| Data/image provenance and disclosure | Profile UUIDs/suffixes, relative image names, picture origins, captures, and logs can carry identifying/contextual information. Submission excludes screenshot pixels/names by design, but that is not complete anonymization. Builder's allowlist is narrower than a general backup. [master submit](src/skill_reroller/master_table.py), [skill library](src/skill_reroller/skill_library.py), [logging](src/skill_reroller/gui.py), [builder](devtools/build_dist.py). |

# Open Questions

## Purpose, scope, and roadmap

1. Which game builds and reroll mechanisms are formally supported? The [mechanism specification](docs/agents/reroll_mechanism_spec.md) describes shared progression/rollback, but there is no game-version compatibility matrix or external proof in the repository.
2. Is **Plan My Upgrades** intended to advise only, or eventually send multi-weapon inputs/commit GP? [README](README.md) and [GUI placeholder](src/skill_reroller/gui.py) mention planning and explicit confirmation but do not specify algorithms, safety rules, or delivery.
3. What is the intended scope and schema for reinforcement capture? A disabled tab exists; manual reinforcement recording is not a capture specification. [GUI](src/skill_reroller/gui.py), [Armory](src/skill_reroller/armory.py).
4. What constitutes stable/production-ready support, and who owns releases, calibration, master reviews, and schema decisions? [pyproject](pyproject.toml), [README](README.md), [tests](tests) do not establish responsibility or acceptance criteria.

## Data semantics and conflicting interpretations

5. **What should "ahead" mean?** Current amber implementation uses the total merged resolved count, while its amber/green decision uses maximum index versus GP. It could mean "all cataloged results" (current formula), "number of known results beyond GP," or "maximum index minus GP." Only the first is currently implemented in that label. [GUI `update_known_progress`](src/skill_reroller/gui.py), [status tests](tests/test_optional_targets.py).
6. **What should "unprocessed" mean across tools?** Capture status counts absent positions; processing checklist also counts changed hashes. These can legitimately differ, but README still describes changed screenshots in status wording. Is this distinction intentional terminology? [GUI](src/skill_reroller/gui.py), [capture processor](src/skill_reroller/capture_batch.py), [README](README.md).
7. **Which JSON location is canonical in documentation?** Code uses the element folder; README's later tree places element JSON at weapon-folder level. Legacy read support can explain both locations, but the tree does not label itself legacy. [WeaponResults](src/skill_reroller/weapon_results.py), [README](README.md).
8. **Is CSV still a primary output goal or only export/legacy compatibility?** The [mechanism spec](docs/agents/reroll_mechanism_spec.md) says CSV output; current profile workflows use PNG -> JSON delta -> Parquet, with explicit CSV export. The most plausible explanation is older specification text, but no versioning policy resolves it.
9. Should visualizer-only targeting beyond GP also apply to search targeting? Current paths differ. [visualizer](src/skill_reroller/weapon_table_visualizer.py), [GUI target writer/search](src/skill_reroller/gui.py).
10. How should stale target snapshots be reviewed or retired? Highlighting checks snapshot match, and re-adding updates a target, but no broad reconciliation/removal workflow is established. [target store](src/skill_reroller/targeted_weapons.py), [visualizer](src/skill_reroller/weapon_table_visualizer.py).
11. Are Armory edit/delete, acquisition identity, timestamps, or ownership history intended? Current store preserves repeated acquisitions, but the UI is add/display/filter only. [ArmoryStore](src/skill_reroller/armory.py), [Armory UI](src/skill_reroller/armory_view.py).

## Reliability, performance, and deployment

12. What exact OCR models/cache policy does a clean recipient get, and is verified offline operation a requirement? First-party [OCR initialization](src/skill_reroller/ocr_handler.py) does not pin model artifacts.
13. Which HUD scales, resolutions, window modes, DPI settings, controllers/keybindings, and monitors have been validated? Both presets share coordinates; screen capture is primary-display-relative. [environment settings](src/skill_reroller/environment_view.py), [screen reader](src/skill_reroller/screen_reader.py).
14. What is the supported maximum profile index/result count and memory/latency target? Tests include all-table virtualization, but no product threshold or benchmark requirement is checked in. [visualizer tests](tests/test_weapon_table_visualizer.py), [profile generator](src/skill_reroller/profile_report.py).
15. Is simultaneous use of an output folder from multiple app processes or synced filesystems supported? In-process locking and file replacement do not establish cross-process merge/conflict behavior. [stores](src/skill_reroller/profiles.py), [GUI](src/skill_reroller/gui.py).
16. What is the intended shutdown/cancellation policy for workers awaiting review or performing writes? Threads are daemonized and dialogs use Events; no comprehensive shutdown lifecycle is documented. [GUI](src/skill_reroller/gui.py), [environment UI](src/skill_reroller/environment_view.py).
17. Should master submission validation reject negative/duplicate iterators and unsupported columns earlier? Current submission and local preview contracts differ. [master](src/skill_reroller/master_table.py).
18. Which distribution is authoritative and when is the included ZIP refreshed? Current source and packaged files differ; no artifact release identifier connects them. [dist](dist), [builder](devtools/build_dist.py), [metadata](pyproject.toml).
19. Is there a supported contribution/test command and release gate? The suite contains `unittest` tests, but no project-owned CI configuration or explicit development-tool dependency group was found. [tests](tests), [pyproject](pyproject.toml).
20. How are legacy format support and schema migrations eventually retired or versioned? Multiple readers coexist without a formal lifecycle policy. [profiles](src/skill_reroller/profiles.py), [results](src/skill_reroller/weapon_results.py), [tables](src/skill_reroller/table_manager.py).

## Community, provenance, and retention

21. Which shared repository/inbox is official? Sharing instructions are generic and checked-in feedback email is blank. [README](README.md), [config](src/skill_reroller/config.toml).
22. What approval/provenance requirements apply to distributing master ledger contents or game-derived reference images? Project/code licensing alone does not answer asset/data ownership. [LICENSE](LICENSE), [README](README.md), [release allowlist](devtools/build_dist.py).
23. How should recipients initialize picture references when the mastered library is intentionally absent from the ZIP and default processing does not build one? [builder](devtools/build_dist.py), [library](src/skill_reroller/skill_library.py), [processor](src/skill_reroller/capture_batch.py).
24. What retention policy is intended for logs, diagnostics, legacy image archives, numbered JSON archives, and master backups? Supported preservation/cleanup actions exist, but not a complete lifecycle policy. [logging/cleanup UI](src/skill_reroller/gui.py), [archive](src/skill_reroller/image_archive.py), [reports](src/skill_reroller/profile_report.py), [master](src/skill_reroller/master_table.py).

# Recommended Project Description

The MH Wilds Artian Weapon Suite is a local Windows desktop application for documenting and using Gogma Artian weapon skill-reroll outcomes in *Monster Hunter Wilds*. It is written in Python and uses Flet for its interface, Windows-aware keyboard automation for game inputs, Pillow/OpenCV for screenshots and image work, PaddleOCR for text recognition, and JSON/Parquet/CSV files for persistent data. It does not integrate through a game API or provide a hosted backend. [entry point](main.py), [dependencies](pyproject.toml), [input manager](src/skill_reroller/input_manager.py), [GUI](src/skill_reroller/gui.py).

The basic user workflow is to choose a character profile, verify the in-game saved position, select a weapon and element, and capture rerolls. Automatic capture performs one selected scope at a time and saves indexed skill-area screenshots. A stop request finishes the current started capture before pausing; a successful normal run can return to title without saving through checked menu safeguards. Users can also capture a currently displayed result manually or enter known skills without screenshots. The application cannot guarantee that its recorded position matches a user's game save, so it consistently distinguishes saved GP from temporary capture/scouting progress and warns users to reload without saving when appropriate. [GUI capture/temporary progression](src/skill_reroller/gui.py), [GameLogic](src/skill_reroller/game_logic.py), [manual capture tests](tests/test_manual_capture.py).

Capture and result processing are separate activities. The processing screen selects groups with new or changed screenshots, performs OCR, and asks for human confirmation when either line does not confidently match the configured primary/secondary catalogs. Human corrections are tied to image content. The active result JSON files contain small structured records; screenshots are not embedded there. Reports and profile General Ledgers are separate explicit exports. Current read workflows combine a profile's Parquet base with active JSON additions/corrections, with JSON taking precedence for overlapping positions. Verified compiled JSON can be archived without losing the ledger-backed results. [capture processor](src/skill_reroller/capture_batch.py), [result model](src/skill_reroller/weapon_results.py), [report/ledger module](src/skill_reroller/profile_report.py).

Once results exist, users can search exact skill combinations across all recorded weapons/elements or narrow the scope. Search and the visualizer can save prospective outcomes to a per-profile targeted list. The visualizer aligns sparse tables by iterator, pages rows, virtualizes visible columns, pins orientation headers, and highlights GP and matching saved targets. Acquired weapons belong to a different store: the Armory records required weapon/element/skills plus optional infusion, focus, and reinforcement metadata. Quick-add copies known target information into an acquisition and leaves unknown bonuses blank. None of those catalog actions equips a weapon, moves the game, or commits saved progression. [search GUI](src/skill_reroller/gui.py), [visualizer](src/skill_reroller/weapon_table_visualizer.py), [targets](src/skill_reroller/targeted_weapons.py), [Armory](src/skill_reroller/armory.py).

Find My Position uses real scouting rerolls and recorded outcomes to narrow possible sequence positions. It retains uncertainty where screenshots or stored rows are unknown and supports observations from different recorded scopes. Choosing a candidate writes the starting GP before scouting, not the game's current unsaved position; users must reload their original save before continuing from that starting point. A local master ledger can also be consulted for comparison. Community maintenance is file-based: profile submissions are aligned through six-outcome hashes and overlap checks, reviewed when coverage is insufficient, and compiled while preserving existing master values on conflicts. GitHub sharing is documented as a manual external workflow, not an automatic upload feature. [finder](src/skill_reroller/position_finder.py), [finder GUI](src/skill_reroller/gui.py), [master compiler](src/skill_reroller/master_table.py), [README](README.md).

For contributors, the main architectural entry is `create_app()` in the GUI module; dedicated modules own persistence, capture/input, OCR, alignment, references, and three major tool views. Preserve the separation between game state, temporary application state, and saved file data. Existing tests document key contracts around atomic individual-file writes, profile isolation, duplicate handling, uncertain OCR, input focus, no-save guards, and read-only visualization. The repository currently contains legacy compatibility paths and documentation/test drift, so confirm behavior in source rather than treating every README tree or test name as current authority. Use the root source rather than the included stale distribution as the development baseline. [GUI](src/skill_reroller/gui.py), [tests](tests), [release builder](devtools/build_dist.py).

Upgrade planning and reinforcement capture are named but disabled future capabilities. Contributor onboarding should describe them as unimplemented, not as available workflows or committed milestones. Calibration and return guards remain dependent on screen layout, language, OCR, and game behavior; broad environmental compatibility and delivery dates are not established in the repository. [disabled UI](src/skill_reroller/gui.py), [environment settings](src/skill_reroller/environment_view.py), [README](README.md).

# Confidence Assessment

Percentages are subjective confidence in this document's understanding, not statistical probabilities, coverage percentages, or correctness guarantees.

| Area | Confidence | Basis and limitation |
|---|---:|---|
| Project purpose | **98%** | README, mechanism spec, entry point, and workflows agree on the reroll-catalog purpose. Real game mechanics and user personas are not independently validated. |
| Feature list | **95%** | Current routes, callbacks, domain modules, and tests establish implemented/disabled features. No live UI or end-to-end game execution was performed. |
| Architecture understanding | **96%** | First-party components, imports, persistence boundaries, workers, view factories, and release tools were traced. Dependency-internal networking/lifecycle behavior was not audited. |
| Data model understanding | **96%** | Code defines records, validation, overlays, hashes, file paths, and compatibility readers. Every real-world legacy data variant and binary artifact's contents were not exhaustively validated. |
| Roadmap understanding | **40%** | Explicit planner/reinforcement placeholders and sharing intentions exist. There is no formal roadmap, schedule, requirements specification for those features, or ownership evidence. |

**Overall boundary:** High confidence in the application's current first-party structure and intended workflows; materially lower confidence in roadmap commitments, environmental compatibility, game-version invariants, and operational readiness.
