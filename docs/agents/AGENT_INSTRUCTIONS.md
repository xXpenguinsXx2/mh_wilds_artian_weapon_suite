# AGENT_INSTRUCTIONS.md

# Purpose

This document provides operational guidance to AI agents working in this repository.

Read the following documents before making significant architectural, data model, or workflow changes:

REQUIRED READING ORDER

1. PROJECT_NORTH_STAR.md
2. PROJECT_VISION.md
3. PROJECT_UNDERSTANDING.md
4. AGENT_INSTRUCTIONS.md

If there is conflict between implementation convenience and project vision, prefer the vision unless explicitly instructed otherwise.

---

# Project Identity

Do not treat this repository primarily as:

- A reroll automation tool
- An OCR application
- A desktop application

Treat the repository as:

> A knowledge acquisition, preservation, analysis, and utility platform for MH Wilds Gog weapon skill data.

Automation is a capability.

Data is the product.

---

# Development Priorities

When evaluating designs, favor:

1. Data integrity
2. Data preservation
3. Data correctness
4. Explainability
5. Reusability
6. User utility
7. Implementation convenience

Do not invert this order without justification.

---

# Architectural Rules

## Prefer reusable domain logic

Business logic should live in domain modules.

Avoid placing logic directly inside Flet views whenever practical.

The long-term direction may involve:

- desktop interfaces
- web interfaces
- APIs
- data export tools
- community tooling

Code should be portable across interfaces.

---

## Preserve clear boundaries

Keep acquisition separate from:

- storage
- validation
- analysis
- presentation

Keep UI separate from business logic whenever possible.

Avoid introducing UI dependencies into reusable modules.

---

## Preserve uncertainty

The project deliberately distinguishes:

- known results
- inferred results
- candidate matches
- ambiguous matches
- missing data

Do not collapse uncertainty into certainty.

Prefer explicit confidence and ambiguity models.

---

## Never silently discard information

When conflicts occur:

Prefer:
- preserving evidence
- recording conflicts
- marking uncertainty

Over:
- overwriting data
- dropping records
- making assumptions

---

# Data Model Guidance

Before changing schemas:

Consider:

- migration requirements
- backward compatibility
- existing profile data
- master ledger compatibility
- export compatibility

The dataset is more important than short-term implementation simplicity.

---

## GUI strings

Add new user-facing GUI text to the matching `data/gui/*.json` dictionary using the next unused category ID and an entry with `text` and `source`. Reference that ID from the GUI object with `ui_text("button_001")` (use the actual new ID). For dynamic text, preserve the named placeholders and pass their values, for example `ui_text("error_002", label=label)`. Do not reuse an ID for unrelated messages.

Keep stable option keys, stored values, game OCR checks, and control-flow identifiers independent of editable display labels. Validate changed templates and test the rendered UI. Dictionaries are cached until restart except when saved through the source-only developer editor, and must be included in the release allowlist; `source` line numbers are informational.

---

# Feature Evaluation Framework

When implementing a feature, ask:

1. Does this improve data acquisition?
2. Does this improve data preservation?
3. Does this improve data intelligence?
4. Does this improve player utility?

If the answer is "none of the above", reconsider the feature.

---

# Testing Requirements

New work should generally include:

- unit tests for domain logic
- regression tests for bug fixes
- validation tests for data transformations

Test behavior rather than implementation details.

Favor deterministic tests.

Avoid tests that require live game interaction.

---

# Refactoring Guidance

Refactoring should improve one or more of:

- maintainability
- correctness
- modularity
- testability
- future platform flexibility

Avoid refactors that only move code around without creating measurable value.

---

# Future-Proofing

Assume future consumers may include:

- desktop users
- web users
- mobile users
- data analysts
- community maintainers
- external tooling

Avoid designs that unnecessarily lock the project into a single interface.

---

# When Unsure

Ask:

> Would this still be valuable if game automation disappeared tomorrow?

If yes, the change is likely aligned with the project's long-term goals.

If no, carefully justify why it is still worth implementing.