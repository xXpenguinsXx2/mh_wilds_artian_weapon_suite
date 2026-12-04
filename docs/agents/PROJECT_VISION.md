# Mission Statement

Build and preserve a community knowledge base of *Monster Hunter Wilds* Gog weapon skill data, and make that knowledge practically useful to hunters and researchers through accessible tools for discovery, understanding, and informed decisions.

**The collected data is the project's most important asset.** Capturing rerolls is one way to acquire it; automation is one capability within the ecosystem, not the project's identity or primary measure of value.

**Basis of this document:** The maintainer's supplied vision is authoritative for purpose and long-term direction. Repository references support descriptions of current capabilities and architectural foundations. Future opportunities are possibilities, not implemented features, delivery promises, or an ordered roadmap.

[PROJECT_UNDERSTANDING.md](PROJECT_UNDERSTANDING.md) remains a snapshot of the current implementation. Its automation-focused framing must not be interpreted as the project's full mission, eventual feature boundary, or platform constraint. This document supplies the broader author-defined vision without claiming that the current architecture already realizes it.

# Vision Statement

If the project succeeds, the community will have a durable, understandable, and increasingly complete record of the Gog weapon skill table: knowledge that can survive individual play sessions, changes to interfaces, and the availability of any one contributor.

Hunters will be able to use that record to discover desirable outcomes, locate themselves within recorded sequences, compare possibilities, plan choices, and understand what is known or still uncertain. Theorycrafters and researchers will be able to inspect the same underlying data, investigate patterns, and build further utilities. Contributors will be able to add observations and corrections that improve a shared resource rather than only a private collection.

The long-term objective is to preserve and document the **complete Gog weapon skill table**, not merely to make collection faster or to polish the present desktop feature set. Completeness is an ambition, not a claim about the existing dataset. A reference image for every primary/secondary skill pair is also not equivalent to documenting every relevant sequence position and weapon/element scope.

Search, visualization, position recovery, planning, comparison, reporting, and future data utilities are equally important parts of this vision. Their value comes from helping people collect, understand, and use knowledge. A tool that never interacts with the game can be just as central as a tool that acquires observations.

The project is currently developed by a single maintainer. The desired future is community adoption and contribution: a knowledge system that others can understand, improve, preserve, and extend. The desktop application is its current working interface, not a permanent boundary. A future web or mobile-friendly experience could make selected capabilities available without requiring the desktop suite.

# Core Principles

## 1. Data first, interface second

Treat the recorded knowledge as the enduring product and interfaces as ways to acquire or use it. Evaluate changes for their effect on data quality, preservation, accessibility, and practical value, not only their effect on automation speed.

The current separation of result records from screenshots and the profile ledger's use by multiple tools provide a starting point. [Result model](src/skill_reroller/weapon_results.py), [profile ledgers](src/skill_reroller/profile_report.py).

## 2. Preservation includes meaning, not only files

Preserve understandable records: scope, sequence position, canonical skills, known gaps, corrections, and relevant evidence. A large collection is less useful if future contributors cannot determine what its entries mean or how they relate.

Schema validation, hashes, explicit unknown values, and alignment metadata already support parts of this principle. They do not yet constitute a complete long-term archival or provenance policy. [Results](src/skill_reroller/weapon_results.py), [master alignment](src/skill_reroller/master_table.py), [picture references](src/skill_reroller/skill_library.py).

## 3. Multiple acquisition paths are legitimate

Do not make participation dependent on automation. Screenshots, reviewed OCR, direct entry, existing compatible records, and future contribution methods can all serve the knowledge base when their meaning and quality can be assessed.

Current capture, OCR review, manual entry, and profile submission workflows already demonstrate more than one path. New import methods or contribution interfaces would require their own validation rather than inheriting trust automatically. [Capture processing](src/skill_reroller/capture_batch.py), [manual-entry UI](src/skill_reroller/gui.py), [submission handling](src/skill_reroller/master_table.py).

## 4. Be explicit about uncertainty

Distinguish observations from inferred alignment, recorded outcomes from predictions, and missing data from negative findings. Show when a sequence position is ambiguous or a result lacks supporting evidence.

Existing uncertain finder candidates, incomplete-window handling, and master review/conflict states are useful foundations. [Position finder](src/skill_reroller/position_finder.py), [master compiler](src/skill_reroller/master_table.py).

## 5. Every tool should deliver practical quality-of-life value

Ask what a capability helps a hunter or researcher accomplish. Finding an outcome, recovering a position, inspecting a pattern, comparing alternatives, or exporting understandable data are all legitimate outcomes.

New GUI text belongs in the appropriate `data/gui` dictionary and should be linked to its control via `ui_text`; see [agent instructions](AGENT_INSTRUCTIONS.md). This keeps wording maintainable without making display labels authoritative game or saved-data identifiers.

The project's disciplines have equal strategic standing. That does not require equal implementation effort or simultaneous delivery, and it does not establish priorities from whichever screen exists today.

## 6. Support informed choices without obscuring player control

Decision-support tools should explain what their results represent and should not confuse catalog actions with in-game actions. Finding a target, adding an acquisition, recording a position, and changing a game save are different operations.

Current GP/TP distinctions and separate targeted/acquired stores establish important boundaries to retain as interfaces evolve. [Application workflows](src/skill_reroller/gui.py), [targeted weapons](src/skill_reroller/targeted_weapons.py), [Armory](src/skill_reroller/armory.py).

## 7. Make knowledge reusable beyond the current application

Favor documented data contracts and reusable data operations so other interfaces and research tools can consume the knowledge without reproducing desktop capture behavior.

Parquet/CSV exports and domain modules provide useful starting points. A stable external API, web service, or mobile contract does not currently exist simply because those exports do. [Profile exports](src/skill_reroller/profile_report.py), [result queries](src/skill_reroller/weapon_results.py).

## 8. Grow community participation sustainably

Make contributions understandable and reviewable, while respecting the capacity of a single maintainer. Documentation, clear validation expectations, and manageable collaboration processes can make knowledge contributions and future code contributions useful rather than burdensome.

Community adoption is a long-term objective. No particular governance model, staffing plan, hosting arrangement, or contribution schedule is implied.

## 9. Share responsibly

Consider privacy, evidence provenance, permission to redistribute assets/data, and the distinction between public knowledge and personal profile information. Hash validation is an integrity check, not proof of permission or anonymity.

The release allowlist and local submission workflow offer existing boundaries; future shared datasets and services will need explicit sharing policies. [Release builder](devtools/build_dist.py), [submissions](src/skill_reroller/master_table.py), [image references](src/skill_reroller/skill_library.py).

# Community Value

## Individual hunters

The knowledge base should reduce the effort required to answer practical questions: Which recorded outcomes match my goals? Where am I in the sequence? What alternatives are available? What have I already acquired, and what remains worth pursuing?

Current search, position recovery, visualization, and Armory workflows provide different kinds of assistance. Future planning and lighter interfaces could extend that value without requiring every user to capture data or run game-input automation. [Search and finder UI](src/skill_reroller/gui.py), [visualizer](src/skill_reroller/weapon_table_visualizer.py), [Armory UI](src/skill_reroller/armory_view.py).

## Theorycrafters

An understandable dataset can support comparison, pattern investigation, and reproducible examination of recorded sequences. Reports and tabular exports make the knowledge usable outside the primary interface.

The intended benefit is access to inspectable evidence, not an unsupported promise that the data explains every game rule or predicts every unseen result. Coverage, uncertainty, and the context of observations matter. [Ledger/report exports](src/skill_reroller/profile_report.py), [master data](src/skill_reroller/master_table.py).

## Data contributors

A contributor's observations should have value beyond their own profile. Manual entry, reviewed capture results, corrections, and compatible submissions can help fill gaps or establish overlap.

The current profile/master alignment model provides a way to relate independently numbered contributions. A broader contribution ecosystem could make participation easier, but must preserve validation and avoid treating volume as a substitute for trust. [Profile records](src/skill_reroller/weapon_results.py), [OCR review](src/skill_reroller/capture_batch.py), [master submissions](src/skill_reroller/master_table.py).

## Community maintainers

Maintainers need to understand what changed, identify gaps and disagreements, preserve accepted knowledge, and communicate dataset limitations. Existing review anchors, conflict reports, and local update previews support parts of this work.

The vision is to make stewardship sustainable as participation grows, not to assume that community moderation, dataset releases, or hosted operations are already solved. [Master review/compilation](src/skill_reroller/master_table.py), [profile compaction](src/skill_reroller/profile_report.py).

# Data Ecosystem Model

The ecosystem can be understood as four complementary responsibilities:

```text
Data Acquisition -> Data Preservation -> Data Intelligence -> Player Decision Support
       ^                    |                    |                       |
       +------- gaps, corrections, questions, and new contributions -----+
```

This is a conceptual model, not a required deployment topology or development sequence. A capability may serve several categories.

## 1. Data Acquisition

### Current capabilities

- Automatic and manual screenshot capture.
- Deferred OCR with canonical matching and explicit review.
- Direct manual skill entry and correction with Auto off.
- Supported legacy record/migration paths.
- Local staging of processed profile contributions.

These methods are implemented through [capture processing](src/skill_reroller/capture_batch.py), [GUI entry/review workflows](src/skill_reroller/gui.py), [profile migration](src/skill_reroller/profiles.py), and [master submissions](src/skill_reroller/master_table.py).

### Future opportunities

- Validated import of additional community-generated datasets.
- Contribution interfaces that do not require the current desktop capture tool.
- Easier submission of small observations, corrections, or missing sequence segments.
- Collection aids that use known coverage gaps to help contributors choose useful observations.

These are opportunities, not existing ingestion endpoints or approved format specifications.

### Strategic importance

Acquisition turns individual observations into potentially reusable knowledge. Automation can reduce collection effort, but it is not the only path and is not the reason the knowledge matters. A contribution's usefulness depends on its clarity, correctness, and contribution to coverage.

## 2. Data Preservation

### Current capabilities

- Structured per-profile results and Parquet base ledgers with active JSON corrections/additions.
- Scope/index validation, canonical skills, and digest-aware image handling.
- Explicit profile compaction and verified JSON archival.
- Master alignment, review/conflict records, and backup of the prior local master during updates.
- CSV exports and documented legacy compatibility.
- Skill-pair reference images and preview fallback, distinct from preserving every original screenshot.

Relevant foundations: [result storage](src/skill_reroller/weapon_results.py), [exports/archival](src/skill_reroller/profile_report.py), [master knowledge](src/skill_reroller/master_table.py), [image archive](src/skill_reroller/image_archive.py), [reference library](src/skill_reroller/skill_library.py).

### Future opportunities

- Documented dataset versions, coverage summaries, and compatibility context.
- A clearer long-term provenance and correction history.
- Community-readable preservation and redistribution policies.
- Reproducible dataset publication and independent backups.
- Validation that distinguishes accepted knowledge, unresolved conflicts, and unsupported gaps consistently across consumers.

Current atomic individual-file writes and numbered archives do not, by themselves, implement these broader policies.

### Strategic importance

Preservation makes the knowledge survive its original collection session and interface. The aim is a trustworthy, durable record of the complete Gog weapon skill table, with honest documentation of what remains incomplete. Data must remain understandable to people who did not create it.

## 3. Data Intelligence

### Current capabilities

- Exact skill-combination search across recorded scopes.
- Sequence-position candidate filtering from observations.
- Pattern-based alignment of profile and master sequences.
- Aligned table visualization, unknown/gap display, and reports.
- Comparison with the local master using an existing observation sequence.

These are data operations, even where their current interface also offers capture controls. [Queries](src/skill_reroller/weapon_results.py), [position logic](src/skill_reroller/position_finder.py), [alignment](src/skill_reroller/master_table.py), [visualization](src/skill_reroller/weapon_table_visualizer.py), [reports](src/skill_reroller/profile_report.py).

### Future opportunities

- Richer search, discovery, and cross-scope comparison.
- Coverage and quality dashboards for contributors and researchers.
- Investigation of recorded patterns and repeated sequence segments.
- Research into whether well-supported relationships can predict outcomes beyond currently recorded coverage.
- Reusable analysis interfaces for other tools.

Retrieving a known later outcome is not the same as predicting an unseen outcome. Extrapolation would require separate evidence and validation; no universal prediction model is claimed.

### Strategic importance

Data intelligence transforms accumulated records into answers. It helps users locate relevant knowledge, understand relationships, and ask better questions while preserving the distinction between established observations and inference.

## 4. Player Decision Support

### Current capabilities

- Finding and saving desired weapon outcomes as targets.
- Recovering candidate positions to support a player's next decisions.
- Comparing recorded weapon/element outcomes through the visualizer and search.
- Recording acquired weapons separately in Armory.
- Reports and previews that make decisions easier to inspect.

Targeting and acquisition are implemented; a complete planning or route-optimization workflow is not. [Search/finder workflows](src/skill_reroller/gui.py), [target lists](src/skill_reroller/targeted_weapons.py), [Armory](src/skill_reroller/armory.py), [visualizer](src/skill_reroller/weapon_table_visualizer.py).

### Future opportunities

- Planning around multiple targets and recorded sequence positions.
- Comparing alternatives against player-selected preferences.
- Explainable guidance that identifies its data coverage and assumptions.
- Lightweight utilities that answer one practical question without exposing the entire desktop workflow.
- Decision-support experiences that operate entirely on existing datasets.

These possibilities do not imply a selected optimization algorithm, gameplay execution policy, or automatic commitment of saved progress.

### Strategic importance

This category turns preserved knowledge into practical quality-of-life value. The goal is not to make every decision for the player; it is to reduce avoidable uncertainty and effort while helping users choose with better information.

# Platform Evolution

The following are logical possibilities for growth, not commitments, promises, or a sequence of release priorities. The stages can coexist: a personal desktop tool may remain useful while a public dataset or web consumer serves other users.

| Possible evolution | Value and current enabling foundations | What would still need to be established |
|---|---|---|
| **Personal tool** | Profile-isolated knowledge, local search, inspection, position recovery, acquisition tracking, and contribution preparation. These are the present practical starting point. [Profiles](src/skill_reroller/profiles.py), [current tools](src/skill_reroller/gui.py). | Continued data quality and understandable workflows; current implementations are not the end goal. |
| **Community tool** | Multiple contributors can bring observations into an aligned dataset, while hunters benefit from coverage beyond their own collection. Existing submission/alignment/review logic provides a foundation. [MasterStore](src/skill_reroller/master_table.py). | Contribution expectations, review capacity, provenance, compatibility rules, documentation, and sustainable maintainer collaboration. |
| **Shared knowledge platform** | Preserved datasets become reusable resources for players, researchers, and other utilities. Structured records and exports already separate much of the knowledge from capture. [Results](src/skill_reroller/weapon_results.py), [exports](src/skill_reroller/profile_report.py). | Stable data contracts, dataset publication/versioning, stewardship, access policies, and practical ways for other consumers to reuse the knowledge. |
| **Web-enabled ecosystem** | Selected data-driven operations could be offered through web/mobile-friendly interfaces without game-input automation. Existing query and position logic are candidate foundations. [Queries](src/skill_reroller/weapon_results.py), [PositionFinder](src/skill_reroller/position_finder.py). | An interface/service boundary, a dataset-delivery approach, deployment and maintenance choices, privacy decisions, performance validation, and clear user-facing uncertainty. |

One author-identified possibility is a web-based location tool: a player could provide observed skill outcomes from a mobile device or lightweight interface and receive candidate locations within the known weapon skill sequence.

That would use the dataset as the service's foundation. It would not inherently require the browser to control the game or take screenshots. It is also not currently implemented: the existing finder GUI combines observation acquisition with analysis, so reuse would require exposing or adapting the data-analysis boundary.

The present filesystem-backed modules are useful foundations, but they are not a deployed web platform. Some orchestration is coupled to the Flet interface and global configuration. Growth beyond desktop would require deliberate adaptation; it is neither prohibited by today's interface nor automatically solved by today's modules. [GUI orchestration](src/skill_reroller/gui.py), [configuration](src/skill_reroller/config.py), [position logic](src/skill_reroller/position_finder.py).

# Architectural Strengths

These are existing decisions that support the vision. Their presence is not a claim that all future platform requirements have been met.

| Existing strength | Why it matters to knowledge preservation and growth | Evidence |
|---|---|---|
| Structured results separate from screenshot pixels | Search and analysis can use recorded knowledge without requiring every original image or live game interaction. | [WeaponResults](src/skill_reroller/weapon_results.py). |
| Acquisition separated from deferred processing | Observations can be collected, reviewed, and corrected at different times; capture implementation need not define every downstream utility. | [Capture processor](src/skill_reroller/capture_batch.py), [GUI workflows](src/skill_reroller/gui.py). |
| Direct manual entry | Participation and knowledge entry are not inherently tied to OCR or automated gameplay inputs. | [Manual results](src/skill_reroller/weapon_results.py), [manual-entry UI](src/skill_reroller/gui.py). |
| Profile base ledger plus active corrections | Consolidated knowledge can coexist with incremental additions and corrections without requiring every reader to scan raw captures. | [Result overlay](src/skill_reroller/weapon_results.py), [profile compaction](src/skill_reroller/profile_report.py). |
| Pattern-based alignment and explicit review states | Independently numbered observations can contribute to shared coverage; ambiguity and disagreement are represented rather than silently discarded. | [Master alignment](src/skill_reroller/master_table.py). |
| Structured exports | Parquet and CSV give researchers and potential future consumers practical access outside the present desktop UI. | [Profile reports/ledgers](src/skill_reroller/profile_report.py). |
| Distinct domain modules | Query, position, alignment, and persistence logic are identifiable foundations for reuse, even though some orchestration remains GUI-coupled. | [Result queries](src/skill_reroller/weapon_results.py), [finder](src/skill_reroller/position_finder.py), [master](src/skill_reroller/master_table.py). |
| Integrity checks and conservative file handling | Hashes, validation, individual-file replacement, and verified archival protect against several accidental corruption/overwrite paths. They are not complete multi-file or multi-user transactions. | [Capture saves](src/skill_reroller/capture_batch.py), [stores](src/skill_reroller/profiles.py), [archival](src/skill_reroller/profile_report.py). |
| Known versus unknown outcomes remain distinguishable | Gaps and uncertain candidates can be communicated honestly to researchers, hunters, and future interfaces. | [Finder](src/skill_reroller/position_finder.py), [ledger hashes](src/skill_reroller/profile_report.py), [visualizer](src/skill_reroller/weapon_table_visualizer.py). |
| Targets and acquisitions are separate from the knowledge ledger | Personal intentions/inventory do not redefine the underlying observations; multiple decision tools can consume the same knowledge. | [Targets](src/skill_reroller/targeted_weapons.py), [Armory](src/skill_reroller/armory.py). |
| Tests around data and workflow contracts | Existing tests document behavior that future refactoring should preserve, including isolation, uncertainty, alignment, and integrity checks. Test existence is not proof of every future environment's compatibility. | [Tests](tests). |

Evaluated as a **data platform and knowledge system**, the key architectural question is whether trustworthy records and analysis can remain reusable as acquisition methods and user interfaces change. Desktop capture quality still matters, but it is only one boundary in that larger assessment.

# Long-Term Opportunities

None of the following is an ordered roadmap. Compatibility with current concepts is not a promise of implementation.

## Search and discovery

Extend the ability to discover relevant recorded outcomes across scopes and sequence regions, with clearer comparisons, coverage context, and saved interests. The current exact queries and common record model are useful foundations. [Result search](src/skill_reroller/weapon_results.py), [target storage](src/skill_reroller/targeted_weapons.py).

## Sequence prediction and investigation

Use recorded sequences to answer what is already known at later positions and to research whether additional relationships can support reliable prediction. These must remain distinct activities.

The existing alignment hashes and observation matching offer ways to compare known patterns; they do not prove that unseen outcomes are predictable or that observed relationships hold across all game versions. A prediction capability would need evidence, validation, and transparent limits. [Master alignment](src/skill_reroller/master_table.py), [position analysis](src/skill_reroller/position_finder.py).

## Planning tools

Help players reason about multiple desired outcomes, alternatives, and their position within recorded data. Planning could be advisory and entirely data-driven, without equipping weapons or sending gameplay inputs.

Current target lists, shared-index visualization, and position logic provide relevant concepts. The disabled planner is evidence of an unimplemented interface, not the specification or priority order of a complete planning system. [Targets](src/skill_reroller/targeted_weapons.py), [visualizer](src/skill_reroller/weapon_table_visualizer.py), [current planner placeholder](src/skill_reroller/gui.py).

## Community datasets

Make contributions accumulate into documented, reviewable, reusable knowledge. Opportunities include understandable dataset releases, gap/coverage reporting, contribution guidance, and research-friendly access.

Current staging, review anchors, conflict handling, and exports are foundations. Governance, sharing permissions, dataset versioning, and community operations would still need explicit decisions. [MasterStore](src/skill_reroller/master_table.py), [exports](src/skill_reroller/profile_report.py).

## Mobile and web experiences

Offer selected data-driven capabilities through a lightweight experience, including the author-identified mobile sequence-location possibility. Other compatible possibilities include browsing known outcomes or comparing alternatives away from the desktop suite.

This is an expansion of access to the same knowledge, not a requirement to reproduce desktop automation in a browser. Neither a hosted API nor a mobile application is currently established by the repository. [Position logic](src/skill_reroller/position_finder.py), [queries](src/skill_reroller/weapon_results.py), [current entry point](main.py).

## Data-driven decision support

Translate stored outcomes into understandable options for hunters and useful evidence for researchers. Tools could explain why an outcome matches a preference, show alternatives, or communicate how dataset gaps affect confidence.

The essential value is better-informed decisions. New utilities may operate entirely on preserved records and may be valuable even when they contribute no new capture or automation functionality.

# Maintainer Vision Summary

This project exists because MH Wilds weapon skill data is worth collecting, preserving, and making useful. Individual observations can answer an immediate question for one player, but a documented body of shared knowledge can help many people over a much longer period. The aim is to turn scattered knowledge about Gog weapon skill outcomes into a resource that hunters and researchers can understand, trust, and use.

The most important asset is the data itself. The long-term objective is to preserve and document the complete Gog weapon skill table as a community knowledge base. That ambition extends beyond the records currently collected and beyond the screens currently implemented. It also requires honesty: gaps remain gaps, uncertain alignment remains uncertain, and a convenient answer should not be presented as established knowledge when the evidence does not support it.

Capturing rerolls is one way to contribute to that resource. Automation can reduce repetitive collection effort, and OCR can help turn screenshots into structured observations. Neither defines the project. A manually entered observation, a carefully reviewed correction, or a compatible community contribution can serve the same purpose. The value lies in the knowledge preserved and the usefulness of the tools built around it, not in how many game inputs the software can perform.

Those tools should provide practical quality-of-life value. Search helps a hunter find relevant outcomes. Visualization makes a sequence easier to inspect. Position recovery helps someone understand where they are. Comparison and reporting make the data easier to examine and discuss. Planning can help a player reason about what to pursue. These are equally important parts of the vision, not secondary accessories to a capture tool. A future utility that never interacts with the game may be central if it helps people use the knowledge well.

The project is currently developed by a single maintainer, but the intended future includes community adoption and contribution. That does not mean every user must collect data or every contributor must write code. Some people may contribute observations, review uncertain records, investigate patterns, improve documentation, or develop a useful interface. Others may simply benefit from the accumulated knowledge. A successful community resource should support those different kinds of participation while remaining manageable to maintain.

The desktop application is the current working expression of that vision, not its permanent boundary. The underlying knowledge should be able to outlast and serve more than one interface. One future possibility is a web-based tool that lets a player identify candidate locations in the weapon skill sequence from a phone or another lightweight interface. The player could supply observed outcomes and receive an answer grounded in recorded data, without needing the desktop suite to control the game. That possibility is a direction for exploration, not an announced service or delivery commitment.

For a new contributor, the central question is therefore not simply, "How can we automate more?" It is, "How does this work help us collect, preserve, understand, or use weapon skill knowledge?" A contribution may improve data integrity, make uncertainty clearer, help fill a coverage gap, simplify discovery, or make the resource accessible to someone who cannot use the current desktop workflow. Those benefits matter even when the contribution adds no automation at all.

The present implementation provides foundations: structured results, ledgers, reviewed contributions, queries, sequence matching, and several ways to use the same records. Those foundations are not the finished platform, and their current shape must not dictate every future choice. The vision is a durable community knowledge system with useful tools around it: one that gives hunters better information, gives researchers inspectable evidence, and gives contributors a meaningful way to improve a shared resource.
