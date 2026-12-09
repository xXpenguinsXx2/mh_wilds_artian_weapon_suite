# Gogma Artian Weapon Skill Reroll Automation

This repository contains tools for automating skill rerolls on Gogma Artian weapons in *Monster Hunter Wilds*. The current tools automate skill reapplication to find desired results and build a reroll table.

## Skill Reroll Automation

- **Understand how skill rerolling works in Wilds before using this tool.**
- This is not a cheat, but it does automate gameplay inputs (a macro). Use it at your own risk. If you are unfamiliar with macros, think of it as similar to assigning a specific button combination to a controller's back buttons.

![](data/attachments/appearances.jpg)

The wording or appearance shown in the image may differ slightly after game updates.

### Launching the Tool

Standalone releases are downloaded from the [release page](https://github.com/xXpenguinsXx2/mh_wilds_artian_weapon_suite/releases/latest).
Choose the Windows x64 **setup.exe** or Linux x64 **AppImage**, not a source archive.
Windows installs for the current user without administrator rights. On Linux, save the
AppImage in a user-writable folder, mark it executable in the file manager, and open it
in desktop mode. These clients include Python, dependencies, and English OCR models;
normal use does not require an internet connection.

Installed stable releases check for updates after opening. **Settings > Application updates** shows
the current version and a manual check. Downloads, installation, and closing the app
each require consent; installation is blocked while another operation is active.
Settings and local data remain outside the replaceable application files.
Source checkouts and CI candidate builds do not self-update.

The first standalone release still requires maintainer signing setup and the clean-device
acceptance checks described in the [release guide](docs/releases.md). SteamOS/Bazzite
desktop compatibility is a validation target, not a completed hardware certification.
Gameplay automation remains Windows-only.

#### Legacy ZIP releases

1. Download and extract the release ZIP file. Do not download the **Source code** archive.
2. Open the extracted folder and double-click **Start Artian Weapon Suite** (`Start Artian Weapon Suite.bat` if Windows shows file extensions). The first launch needs internet access to set up the app. A console window will appear, and startup may take a little while. Later launches should start more quickly.
3. Optional: To launch from your desktop, right-click **Start Artian Weapon Suite**, choose **Show more options** if shown, then choose **Send to > Desktop (create shortcut)**. Double-click that desktop shortcut whenever you want to open the app. Keep the extracted folder where it is; don't copy the launcher by itself.

When moving from a ZIP to the standalone client, install manually once, then use
**Settings > Storage > Import settings from an old release ZIP** to select the old extracted folder.
Restart afterward. Import preserves the existing output/profile location and leaves
the old folder untouched; it does not move captures or profiles.

### Running from source on Linux

Run [setup_linux.sh](scripts/setup_linux.sh) once to install `uv` (if missing), the pinned Python version, and all locked dependencies into `.venv`. Then launch the GUI with [run_skill_reroller.sh](scripts/run_skill_reroller.sh).

Game automation (rerolling, auto-capture, return to title) requires Windows and is disabled on other platforms; the data, search, analysis, and visualization tools remain available.

### Build a ZIP to share

Double-click [build_release_zip.bat](scripts/build_release_zip.bat). It uses the project Python environment (or Python 3.11+ via the Windows `py` launcher) and downloads the Windows x64 `uv` launcher. The finished ZIP is `dist\Artian-Weapon-Suite-Windows.zip`.

The ZIP includes the current app, GUI text dictionaries, locked dependencies for first-run setup, and the bundled `data/master_gl.parquet` as-is. It excludes profile folders, captures, logs, the local environment, and machine-specific capture overrides. The packaged config starts with a fresh relative output folder and no saved character or reroll position; the working config is not changed. Recipients extract the ZIP and open **Start Artian Weapon Suite**. The first launch needs internet access to install dependencies.

### Standalone packaging (maintainers)

Main-branch CI builds and tests candidate clients. Version tags produce the Windows
installer and Linux AppImage, and the protected publishing job signs the update manifest.
See the [release guide](docs/releases.md) for signing setup, tag/version rules, selected-version
rebuilds, packaging commands, recovery, and first-release acceptance. Existing ZIP and
source workflows remain available.

On the target OS, install the locked build/test dependencies with
`uv sync --locked --group build --group test`, then run
`uv run --locked --group build --group test python -m devtools.build_standalone`.
Linux build hosts need `libgomp1` available to the loader; no root/system changes are
made by the builder. Build Windows on Windows and Linux on Linux, using x64 Python.

Native payloads go into `dist/standalone/windows/Artian-Weapon-Suite` or
`dist/standalone/linux/Artian-Weapon-Suite`; the release tooling wraps them into installers
under `dist/releases`. This does not replace the existing release ZIP.
The builder downloads two immutable, SHA-256-verified Apache-2.0 OCR models and freezes
the app with Python and native dependencies. Its resource allowlist excludes local
profiles, calibration overrides, developer tools, logs, and saved selections.
Model cards, pinned model revisions, and license/notice files accompany the bundled models.

Every build must pass an executable `--smoke-test`: verify model checksums, load GUI
dictionaries/backgrounds and the master Parquet ledger, and recognize a generated
**Scaling Prowess** image with an empty model cache and Python socket connections refused.
The packaged test also runs from outside the application folder and without the builder's
Linux library search path. You can run `--smoke-test` on a payload again independently.
Installed English OCR uses the bundled models explicitly; it never falls back to model downloads.

These checks do **not** certify GUI startup on a clean Windows system, SteamOS/Bazzite
compatibility, or an end-to-end update. Complete the release guide's acceptance gate
before publishing supported standalone releases.

### Source control and local data

Git tracks source, tests, documentation, the GUI text dictionaries, the approved master Parquet ledger, and bundled landscape backgrounds. Local profiles, captures, logs, image libraries, generated releases, and machine-specific calibration are excluded by [.gitignore](.gitignore). These files remain on disk; Git is not a backup of the excluded data.

The initial committed [config.toml](src/skill_reroller/config.toml) uses a relative output folder with no saved character, position, or target combinations. Local application settings can make this file appear modified; review changes before committing so personal paths and saved selections are not pushed.

### Editing interface text

The JSON dictionaries in [data/gui](data/gui) contain interface labels, buttons, messages, and errors. Edit an entry's `text` and restart the app to see changes. Preserve placeholders such as `{label}` and `{score:.2%}`; they are filled at runtime. Some entries are pieces of longer messages. A few inventory entries have a `note` identifying internal values that are not connected to display text; editing those entries has no effect. Missing or invalid dictionaries and templates are reported as errors. Dictionary `source` references are informational and may become outdated as code changes.

These dictionaries change display text, not game OCR labels, saved values, or controls. Keep safety warnings accurate. Contributors adding a GUI element should add its text under a new category-specific ID in the relevant dictionary and use `ui_text()` to link it to the element; see [agent instructions](docs/agents/AGENT_INSTRUCTIONS.md).

From a source checkout, run `scripts\run_skill_reroller.bat --dev` on Windows or `scripts/run_skill_reroller.sh --dev` on Linux to enable the code-icon text editor. It opens a separate window for the current page; enable the checkbox to include referenced hidden text and messages. Saving updates the JSON dictionary and currently displayed dictionary-backed controls immediately. Text shared with other pages also changes there. Templates must retain their placeholders, and edits made externally since the editor loaded are rejected. Weapon, element, and skill catalog values are not editable here. The release ZIP does not include developer mode.

### Basic Usage

**GP (Global Position)** is the profile's saved reroll position. **TP (Temporary Position)** is the temporary position used while capturing or scouting. The capture field sets the position of the next capture; during automatic capture, the red ribbon shows the last verified, successfully saved capture index and how far it is ahead of GP. For example, GP 896 plus 900 saved captures gives ribbon TP 1796 and next capture 1797. It does not advance merely because reroll keys were sent.

The app opens to the **MH Wilds Artian Weapon Suite** home screen. Use the profile icon beside the settings, developer, and feedback actions in the top bar to choose or create a character; the selected profile applies across every tool. The persistent profile dropdown has been removed from page content to reclaim space. To change the shared output folder, open **Settings → Storage**, enter or browse to a folder, and click **Save output folder**. This switches which profiles the suite loads; it doesn't move or copy data.

- **OCR Auto Capture** — Opens the **Re-Roll Automation Tool**. The **Gogma Skills** tab at the top shows the skill capture setup, with **Auto** on by default; turn it off for manual entry. The **Gog/Artian Reinforcements** tab is disabled and shows **Coming soon** on hover.
- **Find My Position** — compare consecutive scouting rerolls against existing profile data to recover your starting table position.
- **Search My Table** — open **Search saved weapons** to search recorded results, preview captures, and save targeted upgrades.
- **Weapon Table Visualizer** — compare the selected profile's populated weapon/element JSON tables on their shared iterator, with its saved position highlighted.
- **Plan My Upgrades** — **Coming next**. Intended to plan across weapon types and elements toward targeted upgrades and explicitly confirm saved progress.
- **Process Profile Captures** — process captures for the selected profile, export a CSV report, or compile a `[6-Hash]_gl.parquet` file to share with the community.
- **Armory** — manually record weapons you've already acquired for the selected character.

**TOOLKIT** uses two columns for the existing tools, with a full-width **Armory** button below. Descriptions appear in hover tooltips instead of numbered cards. Upgrade planning remains unavailable.

The home screen is a guided graphical launcher, not a conversational AI assistant. Route optimization and committing planned upgrade progress are not implemented yet. Recording future results does not itself advance a hunter's saved in-game position. **Find My Position** can explicitly update **GP** to the inferred starting position.

### Backgrounds

Open **Settings → Appearance → Background** to pick a Wilds-inspired landscape. It appears immediately behind the current screen and stays selected when you navigate or restart. Choose **Off** (the default) to restore the solid theme background. The photos are darkened for legibility and bundled for offline use. They are real landscapes, not game artwork.

- **Windward Plains:** [White Sands dunes](https://commons.wikimedia.org/wiki/File:Yardangs_in_dunes,_White_Sands_National_Park,_New_Mexico,_United_States.jpg), Ken Redeker / National Park Service, U.S. public domain.
- **Scarlet Forest:** [Hoh Rain Forest](https://commons.wikimedia.org/wiki/File:Hoh_moss_forest_cbubar_(17116539749).jpg), Olympic National Park / National Park Service, U.S. public domain.
- **Oilwell Basin:** [Kilauea lava fountain](https://www.usgs.gov/media/images/lava-fountain-halemaumau-crater-june-7-2023), N. Deligne / U.S. Geological Survey, public domain.

### Feedback

Click **Send feedback** in the top bar of any screen. Type your comment and choose **Open email draft**. The app includes only your comment in the draft; review it and click **Send** in your default email app. If no email app is available, choose **Copy comment**.

Before sharing the app, set `email` under `[feedback]` in [config.toml](src/skill_reroller/config.toml) to a public project inbox. The address is visible to anyone with the ZIP. Leave it blank to allow copying comments without enabling email drafts. Restart the app after editing the setting.

### Armory

Open **Armory** and select your character. Switch between **My Armory** and **My Target Weapons** in the chest. The fixed left sidebar stacks weapon filters in two columns of seven above element/status filters in two columns of five, separated by a horizontal divider. Elements occupy the left column; statuses and non-elemental occupy the right. Both sections share the full available height and resize with the window; only the chest grid or details scroll, not the sidebar. Click icons to show or hide multiple choices; selected choices have a yellow background. A weapon appears when both its type and element are selected. Available choices are selected initially and when switching profiles; newly available choices are selected automatically. Each tab retains its own filters. Choices without entries in the active tab remain disabled.

Both tabs show weapon icons with their elements or statuses overlaid. Hover over or keyboard-focus an icon to see its primary and secondary skills; click it to inspect details. **Back to inventory** returns to the filtered grid. In details, the trash icon deletes the selected entry after confirmation. The pencil edits an Armory acquisition, including legacy free-text bonuses. The plus on a target adds its known fields to My Armory with unknown bonuses blank, without deleting the target.

The compact **Add weapon** dialog asks for a weapon type, element or status, primary skill, and secondary skill. Production Bonuses offer exactly three optional infusion dropdowns (Attack, Affinity, or Element) and one separate optional Focus dropdown. Active Skills show the two selected skill choices. Reinforcement Bonuses offer exactly five optional rows; each row can select one of Attack, Affinity, Element, or Sharpness/Ammo Boost and a rank from 1–4. A partial reinforcement row is rejected rather than silently saved.

Choose **Quick-add targeted** in the dialog to select a saved entry from this profile's Targeted Weapon List. It copies the known weapon, element, primary skill, and secondary skill; all infusions, Focus, and reinforcement rows remain blank because the target does not contain that information. The target stays in the list, duplicate Armory acquisitions are allowed, and adding one does not change GP or TP. Read and save errors are reported without changing the source target.

Armory remains backward compatible with older saved files. Existing free-text infusion and reinforcement slots are loaded and displayed unchanged; new typed/ranked entries use the dropdown schema. No legacy text is converted or discarded, and acquisitions remain separate even when selections are identical.

The Armory is saved locally in `[output folder]\[profile folder]\[6UUID]_armory.json`. If the file is malformed, the app reports the error and leaves it untouched. Armory entries are separate from targeted upgrades, aren't included in community submissions, and don't send game input or change your saved position.

### Weapon Table Visualizer

Open **Weapon Table Visualizer** from the home toolkit. The stacked left weapon and element rails filter independently; selected icons are yellow and scopes without data are disabled. Both rails start with nothing selected when a profile loads. A populated weapon/element column appears when both filters are selected. **Clear all** deselects both rails and **Select all** selects every available choice.

The shared iterator grid aligns sparse and unequal weapon tables. Known cells show the weapon icon with its element and iterator overlaid; hover for the primary and secondary skills. Missing cells are labeled **Unknown**. **Previous page** and **Next page** limit rendering to 25 rows at a time; the numeric jump can open any non-negative iterator, including an iterator absent from the known JSON rows. **Go to saved position** returns to the selected profile's saved iterator. The table fills the available viewport: **left-click and drag** to pan horizontally and vertically, or use the mouse wheel to scroll rows (horizontal wheel/trackpad scrolling pans columns). Use **Reset pan** to return to the top-left corner. Changing pages keeps the horizontal position and returns to the top row; jumps bring the requested iterator into view.

The fixed sidebar fills the grid's height, with weapon filters in two columns of seven above a thin bronze divider and element/status filters in two columns of five. Elements appear on the left and statuses and non-elemental on the right. The sidebar has no background panel; buttons stretch with the available height while their icons retain their normal size limits. Icons shrink in smaller panes, and the sidebar does not scroll. Skills appear only in cell tooltips, not in a separate preview row. Routine row-status and selected-table counts are omitted; errors remain visible. Usage guidance is available from the information icon beside GP.

The icon headers stay pinned at the top during vertical panning, and the bold iterator column stays pinned on the left during horizontal panning. The headers still move horizontally with their weapon columns, and the iterator numbers move vertically with their rows.

Only rows and weapon columns in or near the viewport are rendered, even with every table selected. Drag and wheel updates are limited to the moving panes rather than the whole screen. Resizing remeasures the actual grid area and keeps panning within its new bounds. Profile records are loaded once per refresh for both display and targeting; no CSV export is required.

The amber band marks **GP**, not the next upgrade: the next upgrade is one count later, and a saved count of `0` means before the first roll. The saved row is included even when it is missing from every table. Changing filters, paging, or jumping does not update the saved count, capture settings, target lists, screenshots, or databases.

**Right-click a known weapon cell** to review its profile, weapon/element, iterator, and skills in a confirmation dialog. Choose **Add weapon** to save that exact record to its profile's **Targeted Weapon List**, or **Cancel** to leave the list unchanged. Closing the dialog also leaves the list unchanged. This uses the same persistent target-upgrades file and duplicate handling as Search My Table. Unknown cells and iterator/header cells cannot be targeted. Only cells **ahead of the saved iterator** (saved count + 1 or later) can be targeted; cells at or before it show an error instead of the dialog. The profile's saved iterator is re-read from disk when you right-click and again when you choose **Add weapon**, so a position saved elsewhere in the meantime is respected. Success, duplicates, and save errors are reported without changing your resolved position or source weapon tables.

The desktop window supports resizing and normal Windows maximization without an application-imposed maximum width or height. Maximize it to give the visualizer more room; its table still scrolls horizontally when the selected columns exceed the available width.

Saved targeted weapon cells are highlighted **yellow**, with dark text, including when they fall on the amber saved-iterator row. Highlights load from the selected profile's Targeted Weapon List and update immediately after confirming an add. They persist while filtering or paging. A target snapshot whose skills or image hash no longer match the current record is not highlighted as though it were the same result.

### Find My Position

Initial candidates are bounded by the selected table's **first and last recorded indices**, not by row 1. For example, a table covering 897–1796 does not create unknown candidates for 1–896. Missing rows inside that range remain uncertain and can be narrowed using another weapon/element.

Load your character from its save, open the in-game **Reapply Skills** screen, and choose the matching profile, weapon, and element in **Find My Position**. A processed table for that exact selection is required before any game input is sent. The grey, disabled **GP** field shows the profile's saved position (including zero), or stays empty when no profile is selected. It refreshes when you select a profile or a found iterator; scouting captures alone do not change it. There are no editable reroll count, GP, or TP fields in this tool.

**Capture 5 Re-Rolls** captures five consecutive rerolls, then processes their screenshots in order to narrow the results. **Manual Re-Roll**, directly below it, captures one reroll using the same automation. You may mix batches and single clicks in the same session; all screenshots count toward recovering your starting position. Both use the existing capture/dismissal sequence and do not return to title. OCR uses the usual strictly-above-90% canonical acceptance rule; uncertain reads open the normal confirmation dialog. Skipping/dismissing review still counts that reroll as an unknown observation. A batch stopped early processes its completed screenshots and reports the shorter count; runtime errors follow the normal capture-failure path rather than lowering the target based on materials. Scouting PNGs are temporary and do not overwrite your catalog or change its JSON.

After at least one observation has been checked against your profile, **Check master ledger** compares the same sequence against [the bundled master ledger](data/master_gl.parquet), initially a snapshot of the `672c19` profile ledger. It reports comparison candidates separately, without taking more screenshots or changing the profile's saved position. **Reset finder session** is available only after a scouting session starts and clears both sets of results.

Possible current iterators appear below, with the current and next recorded skill pairs where known. Each successive observation checks consecutive rows and eliminates incompatible candidates. Gaps within the recorded range are retained and explicitly marked uncertain; reaching a gap after a previous match also retains that candidate. Initial possibilities are bounded to the table's recorded coverage, so sparse tables may not give a unique answer. A single candidate with unknown observations is not proof of an exact match.

Clicking a candidate immediately saves **GP = selected TP − total scouting screenshots** to that profile's registry entry, preserving other capture settings. For example, selecting iterator 903 after three screenshots saves 900: the position before those scouting rolls. The regular capture form is updated too. This does not save or rewind the game. **Reload your original save without saving scouting rolls before using that starting count.**

You may change weapon type and/or element **between** scouting clicks to bridge missing table rows. Select the corresponding weapon in-game too: the app does not equip it for you. Switching preserves all observations, candidates, and the total screenshot count, and does not itself advance the iterator. Each observation is matched against the table used for that particular reroll; displayed current/next skills use the currently selected table. A selection without recorded data reports an error and cannot be captured until a populated table is chosen.

Do not manually reroll or reload mid-sequence. Use **Reset finder session** only when starting again from your original loaded save. Capture/OCR failures stop the session and require resetting/reloading because game progress may be uncertain. Changing character/output root requires a new session. Navigation and profile/table controls are locked during capture/review; no result is applied automatically.

### Environment settings and OCR calibration

Click the **cogwheel** on the suite home screen to open **Environment Settings**. These settings are global, not tied to character profiles. This first calibration screen configures **only the two-line weapon skill region**; material-count OCR rectangles and other automation settings are unchanged.

- **1080p** (1920 x 1080) and **1440p** (2560 x 1440) presets use the same normalized 16:9 rectangle. The original 1440p crop is preserved; 1080p is its proportional starting point, not an independently verified HUD layout. Use the primary display with the game in fullscreen/borderless, then verify using the OCR test. HUD scaling, a moved window, black bars, or a different aspect ratio may require custom selection.
- **Select custom region** focuses the game and opens a frozen screenshot in a drag selector. Include both skill lines, with the primary line in the upper half and secondary in the lower half. Drag a rectangle, then press **Enter/Space** to accept or **C/Esc** to cancel. The selection display is scaled down to fit; normalized coordinates are mapped back to the full primary-screen capture. This does not save settings or send reroll inputs.
- **Test OCR readability** focuses the game and captures the currently entered rectangle, even before saving it. Return to the app to inspect the crop, raw OCR text, per-line likeness percentages, and whether both skills pass the normal strictly-above-90% rule. Missing text is shown as uncertain/unreadable, not successful. Text likeness is not statistical confidence. No profile results, screenshots, or confirmations are saved by this test.
- **Save settings** atomically writes `src/skill_reroller/capture_environment.json`. New automatic/manual/finder captures use it immediately; no app restart is required. Existing screenshots and JSON results are not changed. Before any override is saved, the existing `config.toml` skill rectangle remains in effect. The global override takes precedence afterward. Keep this file when backing up machine calibration. Settings cannot be changed while capture/processing/calibration is running.
- **Reroll delay test** finds the shortest wait after a reroll before the skills are readable. Open the Artian reroll screen (where Capture Rerolls starts), then click **Run delay test**. Starting at 5 s, it rerolls, waits, captures the skill region and checks for `?????`, lowering the wait by 0.5 s each step until the skills are still unrevealed or 0.5 s is reached. Each result is dismissed with No. Press **Alt+Q** to stop after the current step. The lowest delay that revealed both skills is reported; adding 0.5 s gives a safety margin. **Save X s to profile** stores it as the selected character profile's **Reroll delay (s)**. **This uses real rerolls**: each step consumes reroll materials and advances the weapon's in-game reroll sequence, so test on a save you can reload and reload without saving afterwards so your GP still matches the game.

For a standalone drag-selection script, run from the project root using the project's Python environment:

```powershell
& '.\.venv\Scripts\python.exe' -m src.skill_reroller.capture_region
```

The script saves an accepted region directly to the same global configuration; cancellation leaves it unchanged. It does not start the suite or reroll weapons. Capture is primary-display-relative, not game-window-relative, and does not currently support choosing a secondary monitor.

The **Hunter Profile** section displays the selected profile's saved **GP**, including zero. It updates when selecting a profile or returning home and is hidden when no profile is selected. This is the persisted profile value, not unsaved scouting progress.

The back arrow returns to the menu without resetting the capture form. Finish capture or processing before leaving the tool. Report generation is available inside **Process Profile Captures**, not as a separate home-screen section.

Inside **Process Profile Captures**, choose your character. The checklist shows weapon/element groups with new or changed PNGs and a count for each. Groups are checked by default; uncheck any you want to leave for later, then click **Process selected PNG's**. Unchanged results are left alone, and uncertain reads open the usual OCR review dialog. Processing alone never generates CSV.

Then use **Generate report** to export saved results without running OCR. The report reads the profile ledger and any newer result JSON. The compiled file is saved as `[profile folder]/[6UUID]_report.csv` (for example `3f7e07/3f7e07_report.csv`). It merges results by `Index`, with paired `Weapon_Element_Primary` and `Weapon_Element_Secondary` columns; missing values are blank. Results without a current image are included. Skipped reads retain any prior saved result. Errors preserve the previous report, and completed processing batches remain saved for retry.

In **Community Master Table**, use **Compile profile data** to save the profile's General Ledger as `[6-Hash]_gl.parquet` (for example `3f7e07_gl.parquet` in the profile folder). A matching `[6-Hash]_gl.csv` sits beside it for spot checks, with the same rows and columns and blank cells for Parquet nulls. **Prepare submission** also creates both profile files, but stages only the Parquet for sharing. Neither action runs OCR, uploads a file, or builds the community ledger.

After compiling, the app offers to archive weapon/element result JSON files whose records are verified in the ledger. **Keep JSON files active** leaves them untouched. **Archive compiled JSON files** saves each verified file under its element folder's `archive` directory, with a suffix such as `_part_1.json` or `_part_2.json`, before clearing the active copy. The app reads the Parquet and any active result JSON, not the numbered archives. Screenshots, OCR overrides, and other profile files are not changed. The spot-check CSV is not used as a data source.

The profile ledger has one `Iterator` row (int64) for every index from 1 to the highest explored index. Every configured weapon and element gets four string columns: `Weapon_Element_Primary`, `Weapon_Element_Secondary`, `Weapon_Element_Image`, and `Weapon_Element_SHA256`. Weapons, elements and iterators that have not been explored are filled with `Unknown` rather than null.

Each weapon/element also gets two join keys: `Weapon_Element_Plus5Hash` and `Weapon_Element_Minus5Hash`. Each is a SHA-256 of six `Primary+Secondary` pairs joined with `|` in ascending iterator order. Plus5 covers this row and the next 5 rows; Minus5 covers the previous 5 rows and this row. A hash is only calculated when all six rows are known; otherwise it is null, never `Unknown`, so an incomplete window can never join. The hash does not include the iterator. A profile's Plus5Hash therefore matches the master's Plus5Hash (and its Minus5Hash matches the master's Minus5Hash) at the aligned row, whatever the offset. A row's Plus5Hash also equals the Minus5Hash five rows later. The file is written atomically. A failure keeps the previous parquet, and a profile with no processed results reports an error. Open it with pandas (`pd.read_parquet`), Polars, DuckDB, or Power BI.

#### Community General Ledger (maintainers)

In **Process Profile Captures → Community Master Table**, choose **Link profile to master** to compare the selected profile's processed results (including active JSON changes) with the local [master ledger](data/master_gl.parquet). If the profile meets the automatic linking rule below, the app previews how many missing skill pairs it can add. Confirm **Update master ledger** to save. Existing master pairs win any disagreements. Earlier rolls shift the master numbering so it still starts at 1, without changing your profile's positions. The app writes a matching CSV and keeps the previous Parquet as `data/master_gl.previous.parquet`. This action does not run OCR, stage a submission, or upload anything.

The community compiler aligns profiles **by skill pattern, not by iterator**. A matching `Plus5Hash` window (6 consecutive known pairs in the same weapon/element) suggests an offset of `master_iterator - profile_iterator`. The app checks the full overlap at every suggested offset and rejects offsets with more than one disagreement per 10 agreeing cells. If no window matches, the profile is **pending**. If every offset fails the overlap check, it is **conflicting**. If multiple offsets pass, it is **ambiguous** and is not linked.

A profile **links automatically** only when exactly one offset passes and its matching windows span at least **5 different weapon/element columns**. With 1-4 matching columns, the local update does not write anything; the community compiler instead queues the submission in `master_review.json` (see below). The community compiler rechecks links on every compile and flags tolerated disagreements without overwriting existing master pairs.

**Review queue:** each `master_review.json` entry lists the profile UUID, the offset, the matched column and window counts, agreeing/disagreeing cells, and an `anchor` (one matched window's column, profile iterator and Plus5Hash). To approve, copy `"<profile UUID>": <anchor>` into `approved_links.json`, or call `MasterStore(folder).approve("<profile UUID>")`. With the GitHub workflow, the approval is a reviewed pull request. An approval holds only while that anchor window still matches the master at the reviewed offset. Approvals are tied to the window rather than an offset number, so they survive a new base submission or master re-numbering. A queued submission also links automatically once later data brings it to 5 matching columns.

- **Submission folder** defaults to `[output folder]/master`.
- **Prepare submission** regenerates the profile's `[6-Hash]_gl.parquet` and copies it to `submissions/<profile UUID>.parquet` in that folder.
- Maintainers build `master_gl.parquet` from the staged submissions by calling `MasterStore(folder).compile()`.

Compiling starts from the largest submission and repeatedly links the others. A newly linked submission can bridge ones that did not match before. Linked cells fill the master's `Unknown` cells. Disagreements keep the master value and are flagged for review in `master_conflicts.json`. Submissions that cannot link yet stay **pending** or **review** and are retried on every compile, because more data may connect them later. The compiled files are:

```text
master/
  submissions/<profile UUID>.parquet   one per submitted profile
  master_gl.parquet                    Iterator + Weapon_Element_Primary/Secondary/Sources (Unknown where nobody has data)
                                       + Weapon_Element_Plus5Hash/Minus5Hash join keys (null when the window is incomplete)
  master_gl.csv                        same rows and columns for spot checks
  master_links.json                    status (base/linked/review/pending/ambiguous/conflicting), offset, matched windows/columns, cells added
  master_conflicts.json                flagged disagreements
  master_review.json                   submissions matching 1-4 columns, waiting for approval
  approved_links.json                  maintainer-approved review anchors (optional)
```

Master iterators start at 1 at the earliest linked roll. For a linked profile, profile iterator `N` is master iterator `N + offset`, with the offset recorded in `master_links.json`. `Sources` lists the 6-character profile suffixes that reported each cell.

**Sharing through GitHub:** set **Submission folder** to a local clone of the shared repository. Prepare the submission, then commit `submissions/<your UUID>.parquet` and open a pull request. The maintainer compiles after merging. Submissions are keyed by the profile UUID and do not include character names or screenshot contents.

### Search saved weapons

From the main menu, choose **Search My Table**. Choose the character profile and optionally narrow the weapon or element. Both default to blank, with grey placeholder labels, so you can search a skill pair across every weapon/element table in that profile. Select primary and secondary skills under **Target skill combinations**, then click **Find weapons**. Each result identifies its weapon and element. You can add up to ten combinations: either skill may be blank to match any skill on that side, and a result matching any populated combination is included once. At least one skill must be selected. Searches match saved canonical skill names exactly, not fuzzy OCR text.

The weapon dropdown only offers types with saved results in the selected profile. Select a weapon to enable the element dropdown, which only lists elements recorded for that weapon. Switching to a weapon without the selected element clears that element. The clear icons reset either filter; clearing the weapon also clears and disables the element selector. A blank element matches every recorded element for the chosen weapon.

**Find My Position** also only offers weapon types with saved profile results and elements recorded for the selected weapon. Changing weapons clears an unavailable element selection. Unlike search, scouting needs a specific weapon and element; capture buttons remain disabled until a recorded table is selected.

Matches appear below the button in numeric Index order, showing both saved skills and the capture filename. Click **Preview** on a match to view its PNG. If the original was cleaned up, preview shows the exact image from an older archive when available, otherwise the Skill Picture Library reference for the same skill pair (labelled as such). A changed capture with no archived original reports a preview error while retaining the saved result. Changing filters or skill combinations clears previous results so they cannot be mistaken for the new selection.

Click **Add to Targeted Weapon List**, immediately left of **Preview**, to save a found weapon for later route planning. Each character has a persistent `[6UUID]_target_upgrades.json` in their profile folder (for example `3f7e07_target_upgrades.json`). Existing `targeted_weapons.json` lists are read if the new filename is absent and copied into the new format on the next add; the old file is preserved. Entries retain weapon type, element, Index, primary/secondary skills, the profile-relative screenshot path, and SHA-256. Adding the same weapon/element/Index again does not duplicate it; a newer saved result replaces its prior snapshot. Save errors are shown explicitly. This builds the list only; multi-weapon navigation assistance will be added later.

Search reads the profile ledger and active JSON for the selected weapon/element scopes (including supported legacy combined JSON), does not run OCR, and does not change capture settings, target settings, images, result JSON, or CSV files. Only explicitly adding a weapon writes the separate targeted list. Use **Process Profile Captures** first if results have not been saved yet. The back arrow returns to the main menu.

### Using the reroll tool

**Click Help at the top of the reroll interface to show detailed workflow instructions above the settings. Click Help again to hide them; instructions are hidden initially.**

1. **Prepare the game**

   - Set the game to Windowed or Windowed Fullscreen mode.
   - Open the Gogma Artian weapon **Reapply Skills** screen, as shown below.

     ![](data/dev/sample/reset_skills.png)

2. **Configure the tool**

   - **Character Profile**: Select an existing profile or click **New profile** to create one.
   - **Weapon and element**: Select the weapon type and element to reroll.
   - Skill combination search is available separately from the main menu under **Search saved weapons**.
   - **Attempts**: Set the target number of rerolls. Materials are not checked at startup and do not cap the target; errors stop the run normally. A value of `0` runs until stopped or an error occurs.
   - **Reroll delay (s)**: Seconds to wait after each reroll for the skill reveal animation before the screenshot (default `5`, allowed `0.5`-`30`). Lower it to capture faster; if the animation has not finished, the question-mark safety check stops the run. It is locked while a capture is running. It is saved per character profile (`reroll_delay` in `profiles.json`) when automatic capture starts or from the Environment Settings **Reroll delay test**; new profiles default to `reroll_animation` in `config.toml`.
   - **Global Position (GP)**: Your profile's saved reroll position. It's read-only here; change it with **Find My Position**.
   - **Temporary Position (TP)**: The position to use for the next capture. When blank, auto capture uses GP + 1 and manual capture uses GP.

3. **Run**

   The **Recorded results** section just above **Capture Rerolls** uses the profile ledger and active JSON for the selected weapon/element. When results extend beyond GP or PNG positions are absent from saved results, its amber message reads: "[total] results successfully resolved for the selected profile ([ahead] ahead | [unprocessed] unprocessed). Make sure this is the proper weapon you'd like to re-roll before proceeding." Both total and ahead count the merged Parquet + active JSON results without duplicates, not a GP subtraction; unprocessed counts indexed PNG positions absent from that merged data. Changed PNGs at already-resolved positions do not increase this label's unprocessed count; capture processing still detects changed files. Otherwise, the original green messages remain: nothing recorded beyond current GP for existing results, or no captures or processed results for an empty combination. This information is only displayed here, not repeated in Capture setup. You can still reroll to verify previous results. If more than 50 results are recorded at or after the run's starting index, **Capture Rerolls** asks you to confirm before starting.

   The status also shows how many captured PNGs still await processing, including screenshots changed since their last processed result. Pending captures appear in amber even when there are no processed results yet; they do not count as confirmed skill results or advance GP.

   Click the start button to begin automation. The red ribbon reminds you not to use the keyboard, mouse, or controller during capture. Press **Alt+Q** to pause after the current capture, then click **Resume Capture** when ready. If a reroll has already started, the tool finishes its animation wait, saves the screenshot, and completes the current capture cycle before stopping; it never starts another reroll. As soon as Alt+Q is detected, an amber status says capture will stop once the current roll has been captured, and the run button changes to **Stopping after current capture...** until the run ends. Keep the game visible until capture finishes. After a run stopped with Alt+Q, **Return to Title (no save)** (beside Manual Capture, otherwise greyed out) becomes available. Use it from the reroll result/menu where the run stopped.

   The red ribbon shows your unsaved position as **TP: 901 (+5)**, where `+5` means five rerolls ahead of the saved index.

   Both manual and automatic return to title locate round yellow cursor-dot candidates and OCR a horizontal region immediately to each dot's right, no wider than one-quarter of the screen. Exactly one candidate must read **Return to Title Screen** at a stable position in two frames. If the initial check fails, the tool navigates left one tab and up twice, then checks again; it stops before confirmation if the second check fails. If the initial check succeeds, navigation is skipped, allowing **Return to Title Screen** to be set as the first menu option. Candidate coordinates and OCR readings are logged. Use the English menu at 16:9 (at least 720 pixels high); fallback navigation assumes the default menu layout. The separate final **Return without Saving** highlight and exact-text safeguards remain unchanged.

   Before the final two confirmation presses, a second guard checks two fresh screenshots for **Return to the title screen?**, the exact middle option **Return without Saving**, and its highlighted borders. Neither **Save and Return** nor **Cancel** may be highlighted. A final fresh screenshot rechecks the highlight after OCR finishes. Any failed OCR, highlight, or focus check stops before those confirmations and leaves the warning active. This uses the configured confirmation key; it does not change key bindings. Visual verification is a safeguard, not a guarantee: keep the game unobstructed and do not interact during the sequence.

   The red warning at the bottom of every tool shows your tracked TP and how far it is ahead of GP. If you pause auto capture with **Alt+Q**, it reminds you to click **resume capture** or return to title without saving and reload your character. Automatic capture updates TP only after the image passes the question-mark safety check and is successfully saved, using its exact index across pauses/resumes. While a reroll is awaiting verification, any displayed TP is the last verified position. If capture fails in that state, TP remains explicitly unconfirmed, but **resume capture** remains available. It requires confirmation that the failed reroll did NOT advance the game and you are back at the Reset Skills material-selection screen before retrying the same failed index. Cancelling sends no game inputs and leaves the error intact. If the game advanced or you are unsure, return without saving, reload, and reset TP to GP instead. Manual Capture stays disabled until the uncertainty is resolved; failed Return to Title checks still block capture. Position scouting and the delay test retain their input-based tracking. A successful app-driven return clears tracked TP. If you return manually, reload your character before clicking the reset icon. Reset clears the tracked TP and capture override without sending game input or changing saved captures or profile settings.

   The ribbon also shows the capture's **Start time** in local date/time and keeps that original time through Alt+Q pauses/resumes. **End time** appears only after automatic capture completes and returns to title without saving successfully; pausing, capture errors, failed returns, and completion with automatic return disabled do not set it. After success, the ribbon stays visible with both times and a completion/reload message, not an instruction to return again. A new capture starts fresh timing, and resetting the ribbon clears it. Timing is kept only for the current app session.

   Its first line stays in the compact format `TP: 897 (+1) | Status: (Validating - Pausing)`. Capturing OCR covers rerolling, waiting, screenshot acquisition, and dismissal; Validating covers the safety check and verified PNG save. Returning to Title and Completed describe the final exit, and failures show Errored. Alt+Q latches the `- Pausing` suffix until the active capture finishes, then the status becomes Paused. TP does not advance just because the step changes. The keyboard-safety message stays unchanged between normal capture steps; unconfirmed-TP details appear after an error rather than alternating during each animation. Start/end times and no-save error safeguards are retained.

   Capture and return-to-title errors also attempt to save a full-screen PNG in `data/logs`, with the error context and timestamp in its filename. The log records the screenshot path; screenshot failures are logged separately without replacing the original operation error. Menu-check errors distinguish failed highlights, unexpected OCR labels, and a selection changing during verification. These screenshots stay local and are excluded from Git; review them before sharing because other visible windows may be included. The return guards remain fail-closed, including the final Return without Saving checks.

4. **Review the results**

   - Every completed capture saves a PNG directly in `output folder/profile-id-suffix/Weapon/Element`. Runs do not create dated output directories. Material-OCR failure screenshots also go in the weapon/element folder. Existing dated folders are left untouched.
   - OCR processing is no longer on the capture screen. Click **Open Process Profile Captures** to go to the suite's processing tool, which saves results to `output folder/profile-id-suffix/Weapon/Element/profile-id-suffix_Weapon_Element.json`. No per-weapon CSVs are generated or updated.
   - Depending on the selected options, the tool may return to the title screen when it finishes. Review the settings before starting.

### Capture now, process later

Every GUI run captures indexed PNG screenshots; there is no capture-only checkbox. Use **Open Process Profile Captures** afterward to populate the weapon JSON. **Return to title without saving after completion** is directly below **TP**, defaults to checked, and applies to all automatic captures. Starting a run saves this preference per profile.

The reroll screen focuses on capture and processing. The former **Find specific weapons** and **Run Options** section, including live target matching and **Stop on match**, has been removed. Captures do not use saved target combinations. Search processed results from the main menu instead. The independent return-to-title setting remains available below the TP field.

**TP** optionally overrides the next screenshot's index. Leave it blank to use GP + 1. After an interrupted run (including Alt+Q), or a completed run with **Return to title without saving after completion** unchecked, it fills with the starting index + the number of successfully saved captures if any captures were saved. Alt+Q waits for any started reroll to be captured, so this includes the final screenshot even if you requested a stop during its animation. The request remains active after releasing the keys, and return-to-title is skipped. Normal completion with return-to-title enabled leaves the field unchanged because the game's position may reset. This value lasts for the current app session and clears when the output folder, profile, weapon, element, or resolved count changes. It changes numbering only, not the game's reroll position. A failed screenshot or question-mark safety check still stops immediately without counting that result as a saved capture; check the game state before resuming after an error. Return to the weapon menu at the correct reroll position before restarting.

**Rerolls to capture** is the total for the whole run, ending at index GP + Rerolls to capture (for example, 896 + 900 ends at 1796). When resuming at a later index, only the remaining rerolls up to that final index are captured (resuming at 943 captures 854 more), so stopping and resuming does not extend the run. A TP past the final index is rejected; increase Rerolls to capture to continue further. With Rerolls to capture set to 0, each run still uses the material estimate.

1. Select the weapon type, element, and **Character Profile**, or use **New profile** to create a named profile. Each profile receives a full UUID, stored with its name and the last selected profile in `profiles.json` in the output root. The last six UUID characters identify its data folder; collisions with registered profiles or existing folders are rejected/retried. Profile names are case-insensitively unique within an output root. Keep the registry when copying or backing up data.
2. Check that **GP** matches the number of rerolls already saved and confirmed for this profile (use **Find My Position** to change it). The first new capture uses that count + 1: `0` begins at index `1`, and `896` begins at index `897`. Click **Capture Rerolls**. Each result saves a lossless skill-area crop named `[last six UUID characters]_[weapon alias]_[first two element letters]_[index].png`, for example `output folder/a1b2c3/Bow/Fire/a1b2c3_Bo_Fi_897.png`. No character name is included. Existing captures with that filename are overwritten using a verified temporary file and atomic replacement; a failed save preserves the old image and stops the run. Changed image contents invalidate saved OCR confirmations automatically. Reprocess captures to update saved results after overwriting images. Different profiles can use the same indices. The non-elemental folder is named `None - Non-elemental` because `/` cannot appear in a Windows folder name.
3. When ready, open **Process Profile Captures**, check the weapon/element groups you want, and click **Process selected PNG's**. Only new or changed PNGs in those groups are processed. Fire Bow results update `output folder/a1b2c3/Bow/Fire/a1b2c3_Bow_Fire.json`, grouped by the filename's index, regardless of the confirmed count on the form. If OCR cannot identify both known skills, a **Confirm OCR: FileName** dialog shows the image, OCR text, and two dropdowns. Select both skills and click **Confirm skills**, or **Skip image** to leave the previously saved result unchanged. Skipped images remain pending and are not renumbered or deleted.

   Manual confirmations are saved immediately in `OCR_Overides.json` inside each profile's weapon/element folder and included in the weapon JSON at batch completion. Entries include the weapon/element/image path and an image-content hash so changed images cannot reuse the wrong confirmation. Keep the overrides file with its images. Skips are not remembered. JSON results and manual confirmations are reused for unchanged images. New manual confirmations replace the saved choices.

### Authoritative weapon/element JSON and progress

The review dialog shows **OCR Likeness %:** directly below **OCR read:**, with each line's similarity to its closest valid skill and that skill's name. Missing or empty lines show **N/A**. These scores describe the original OCR text, not your dropdown selections.

During Process Captures, both OCR lines must score **strictly above 90% text similarity** to valid skills to be accepted automatically, using the canonical skill names. This is text similarity, not a probability that OCR is correct. If either line scores 90% or lower, or the image does not yield exactly two lines, the result stays uncertain. The confirmation dialog preselects the closest valid skill for each line at **75% or higher**. Matching ignores case and extra whitespace and uses separate primary/secondary skill lists. Check the screenshot, change either suggestion if needed, and click **Confirm skills**. Lower-similarity or missing lines remain unselected.

Each character's entry in `profiles.json` also stores `max_attempts` (**Rerolls to capture**), `current_confirmed_count` (**GP**), `weapon`, `element`, `return_to_title`, and `reroll_delay` (**Reroll delay (s)**). New profiles, and older entries missing these fields, default to **10**, **0**, the first configured weapon and element, **true** for return-to-title, and `reroll_animation` (5 s) for the delay. Starting automatic capture saves all six values for that profile without material-based capping; editing fields or using Manual Capture/Process Captures does not save them. Selecting a profile or restarting restores its last saved setup. GP is the run's starting value and is not automatically advanced when capture finishes. No separate profile settings file is created.

Each weapon/element JSON holds results not yet compiled into its profile ledger:

```text
output folder/
  profiles.json
  skill_picture_library.json
  a1b2c3/
    Bow/
      a1b2c3_Bow_Fire.json
      a1b2c3_Bow_Ice.json
      Fire/
        a1b2c3_Bo_Fi_897.png
        OCR_Overides.json
    Hammer/
      a1b2c3_Hammer_Fire.json
```

The filename uses the full configured weapon and element names, not capture aliases. The non-elemental filename uses `None - Non-elemental` to avoid a Windows-invalid slash. Each file stores only its selected element's results. The lowercase profile-relative screenshot path remains the record key; each record contains only `sha256`, numeric `index`, `primary`, and `secondary`:

```json
{
  "schema_version": 2,
  "profile": "a1b2c3",
  "weapon": "Bow",
  "element": "Fire",
  "results": {
    "bow/fire/a1b2c3_bo_fi_897.png": {
      "sha256": "<64-character SHA-256>",
      "index": 897,
      "primary": "Rey Dau's Voltage",
      "secondary": "Lord's Fury"
    }
  }
}
```

The profile's Parquet is the base for search, progress, reports, and capture processing. New JSON results are added to it in memory; if both have a result at the same weapon, element, and index, JSON wins. The next compile merges both sources. Before a profile has a Parquet or an element JSON, the app can still read older combined weapon JSON or import the old `processed_images.json` ledger during processing. These legacy files are left untouched. CSV-only rows have no verified image hash and must be processed from captures.

Identical images at different indices remain separate records. Changed hashes trigger OCR again. Manual corrections take precedence for unchanged images. Processing preserves other elements and indices, including records whose image is no longer present. Skipping an overwritten image keeps its prior record with the prior hash, so it will be retried next time.

The selected weapon/element JSON is saved atomically at batch completion. A failed replacement preserves the previous file. Invalid JSON, metadata, or result fields stop processing rather than overwrite existing data. Immediate manual-correction saves still survive an interrupted batch. Keep the JSON files and manual overrides with their profile when backing up.

A visible progress bar and percentage track processing. The first 90% covers images, including reused or skipped results; the remaining stage saves the weapon JSON. Status text identifies the current image, review wait, or save phase. This is an estimated work percentage, not a time estimate; 100% is shown only after saving succeeds.

### Skill Picture Library and optional PNG cleanup

The [mastered Skill Picture Library](data/master_skill_picture_library.json) has one reference PNG for each of the 294 configured Primary + Secondary pairs (21 × 14), all scored 100% on both lines. Previews and cleanup use this read-only reference across profiles. If the master isn't installed, the app can still read an existing output folder's `skill_picture_library.json`. Normal capture processing still OCRs new captures and asks about uncertain skill reads, but never scores or replaces the references.

```json
{
  "schema_version": 1,
  "pictures": [
    {
      "primary": "Rey Dau's Voltage", "secondary": "Lord's Fury",
      "sha256": "<64-character SHA-256>", "png_base64": "<lossless Base64 PNG bytes>",
      "primary_score": 0.97, "secondary_score": 1.0,
      "source": "ocr", "origin": "a1b2c3 / Bow / Fire / iterator 897"
    }
  ],
  "declined": [],
  "migrated_archives": {}
}
```

- **Maintenance:** the comparison and replacement logic remains available for explicitly opted-in maintenance on a separate working library. The master is not a maintenance target.
- **Older image archives:** existing `*_images.json` files still provide exact originals when available. They are kept on disk and are not used to update the master.

Reference PNGs are hash-checked when the library is read. Capture PNGs stay in place during processing; there is **no automatic cleanup or post-processing cleanup prompt**.

Use **Clean up processed PNGs** when ready, in either **OCR Auto Capture** or **Process Profile Captures**. Cleanup covers the **whole selected profile**, regardless of which weapon and element groups are checked for processing. The warning lists how many PNGs will be deleted per weapon/element and which PNGs will be kept and why. Its three actions are **Cancel**, **Verify PNG backups**, and **Delete PNGs**.

A PNG is deleted only if it has a saved result with the same SHA-256 (processed and unchanged since) and its skill pair has a library reference. Unprocessed or changed PNGs and pairs without a reference are **kept and listed**. Reprocess new or changed PNGs before trying cleanup again. Original pixels are not kept for every PNG—only the pair's reference.

**Delete PNGs** stays disabled until **Verify PNG backups** finds at least one deletable PNG. Verification never deletes files. After confirmation, each file is rechecked before removal; files that changed meanwhile are skipped. Errors stop cleanup and report any already-deleted count. Results, the library, archives, overrides, unrelated files, and saved profile progress are never deleted.
**Preview** shows the exact PNG when it is still on disk or in an older archive; otherwise it shows the library reference for that record's skill pair, with a note that it is not the original capture. Excel-imported entries without screenshots preview the library reference when one exists. Report export, table search, position finding, and visualization read only the lightweight results. Keep `skill_picture_library.json` alongside the profile folders when backing up.

To migrate older named data, create a profile with exactly the old character name in the same output root. Its `Name_Idx_#.png` captures (including diagnostics), named CSV, and all three previous OCR-confirmation layouts are moved into the UUID-suffix folder, with image names and confirmation keys updated. Images are copied and verified before original files are removed; differing destination files or conflicting confirmations stop migration instead of overwriting data. Migration retries when selecting or using that profile after an interruption. Old dated folders and unnamed legacy data remain untouched, since their owner cannot be identified safely. All GUI operations require a selected profile. Confirm that the restored GP matches your in-game position before capturing.

To compare weapons, start each run from the same in-game save state and use the same **GP**. Runs use the requested target without checking materials at startup and wait **Reroll delay (s)** seconds (saved per profile; default 5 from `reroll_animation` in the configuration) after reroll inputs for the animation; use the same delay when comparing runs. Each capture performs its question-mark OCR safety check and saves the verified PNG before any next input. A failed save stops the run. Identical images or skill results are allowed.

Automatic capture requires the game window to be focused at startup. Before every gameplay key (reroll, result dismissal, cancel, and return-to-title), the shared input handler checks focus, reactivates the game if needed, and verifies that it is foreground before sending the key. An already focused window avoids the activation delay. If focus cannot be restored or a key fails, the operation stops rather than continuing the sequence in another window. This also applies to Find My Position rerolls. Avoid switching windows while automation runs: Windows can still change focus between a check and an input.

### Manual capture

Use **Manual Capture**, directly below **Capture Rerolls**, to save a missed result while it is still displayed in-game. It focuses the game window and saves the same skill-area crop to the selected profile/weapon/element folder using the normal encoded PNG filename. It does not reroll, dismiss the result, run OCR, or return to title.

To enter skills without screenshots, open **OCR Auto Capture** and turn **Auto** off (it defaults to on). It starts at the selected profile's tracked TP, or at GP if no temporary position is tracked (minimum 1). Reroll in the game yourself. Select the **Primary skill** and **Secondary skill**, click **Save result**, and use **+** and **-** to move through result indices. Revisiting an index shows its saved skills so you can correct them. Successfully saving index N advances the next Auto capture TP field to at least N + 1 and the ribbon's last-completed TP to at least N; neither is moved backward if already higher. Failed saves and index navigation do not change tracked positions. GP and the game itself are never changed by manual entry, and existing capture-error recovery checks still apply. Hand-entered rows are included in searches and ledger exports with no screenshot required.

The index is **TP** when filled; otherwise it is **GP exactly**, not count + 1. The index must be at least 1. A successful save updates the TP field to the saved index + 1, leaving GP unchanged. An existing PNG at that filename is overwritten atomically. Failed focus, capture, or save leaves the TP field unchanged and reports an error. Manual capture is unavailable while auto capture or OCR processing is running.

After saving, manually return the game to the reroll menu at the correct position before starting auto capture. Use **Process Profile Captures** afterward to import or refresh its JSON result. Manual captures are deliberate snapshots and do not perform the automatic question-mark OCR safety check; ensure the result is fully revealed first.

### Capture filename aliases

| Weapon | Alias | Weapon | Alias |
|---|---|---|---|
| Great Sword | GS | Long Sword | LS |
| Sword & Shield | SnS | Dual Blades | DB |
| Hammer | Ha | Hunting Horn | HH |
| Lance | La | Gunlance | GL |
| Switch Axe | SA | Charge Blade | CB |
| Insect Glaive | IG | Light Bowgun | LBG |
| Heavy Bowgun | HBG | Bow | Bo |

Element codes preserve the first two letters: `Fi`, `Wa`, `Th`, `Ic`, `Dr`, `Po`, `Pa`, `Sl`, `Bl`, and `No`. Diagnostic PNGs use the same encoded names inside the `diagnostics` subfolder.

Existing `Run_Index#.png` files inside a profile remain readable without renaming. If both old and encoded filenames exist for an index, Process Captures uses the encoded capture and logs which legacy file it supersedes; the old file stays untouched. Only encoded filenames matching the selected UUID suffix, weapon, and element are processed.

### Legacy CSV skill columns

Older CSVs remain on disk but are no longer generated or updated by the GUI. Legacy CSV utilities retain the following layout:

Each weapon/element has two adjacent columns, for example:

```csv
Index,Bow_Fire_Primary,Bow_Fire_Secondary
897,Mizutsune's Prowess,Imparted Wisdom
```

The primary skill is the first OCR line; the secondary skill is the second. Legacy CSV utilities write the filename index in the `Index` column. Older `Attempt` and `_Primary_Skill`/`_Secondary_Skill` headers remain readable by those utilities and are converted on their next save without changing their values. Existing combined-column CSVs also remain readable. Conversion splits old cells at the first `+`; any additional `+` fragments from older OCR remain in the secondary cell without guessing their word boundaries. Process the original captures to recover clean lines in the new weapon JSON.

### OCR troubleshooting

The OCR model is configured for English. The skill crop (`skill_area` in [`config.toml`](src/skill_reroller/config.toml)) is relative to the captured screen and was tuned against 2560×1440 captures. If the game window is moved or resized, the crop may miss the skill text. If long names are clipped, move the crop's left edge slightly left, but keep the neighboring skill column outside it.

Live skill OCR and deferred capture processing join detected word fragments from each row left to right, inserting spaces. A successful skill read returns exactly two strings: the top skill and the bottom skill. Both rows must contain text; an incomplete read is logged as a failure rather than padded with a guessed skill. Keep the two skill rows in the top and bottom halves of the configured crop. Material-number OCR is unchanged.

Capture-only performs one OCR safety check per screenshot before saving it as an indexed result. The five-question-mark placeholder `?????` (including spaced or full-width question marks) stops capture as a possible failed reroll; fewer than five question marks do not trigger this check. A read returning no text also stops capture because the safety check could not be completed. The image is saved under the weapon/element folder's `diagnostics` subfolder, outside the bulk importer. No dismissal, return-to-title, or next-reroll inputs are sent after detection. This check adds OCR time to capture; it does not search for target combinations or reject repeated valid results. Detection depends on OCR recognizing the question marks.
