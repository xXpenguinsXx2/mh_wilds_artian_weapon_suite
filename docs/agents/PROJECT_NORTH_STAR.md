# PROJECT_NORTH_STAR.md

## Purpose

This document exists to help both human contributors and AI coding agents make development decisions that align with the long-term goals of the project.

When architecture, implementation, feature requests, or refactoring opportunities are evaluated, this document should be considered before making decisions based solely on immediate technical convenience.

---

# The North Star

The long-term goal of this project is:

> To become the definitive community-maintained source of knowledge about Monster Hunter Wilds Gog weapon skill progression and to make that knowledge accessible, understandable, and useful to anyone who wishes to use it.

The project is not fundamentally an automation tool.

The project is not fundamentally an OCR tool.

The project is not fundamentally a desktop application.

The project is a knowledge platform.

All current and future tools exist to help collect, preserve, understand, validate, and utilize that knowledge.

---

# The Most Valuable Asset

The most valuable asset in this project is not the codebase.

The most valuable asset is the accumulated weapon skill data and the knowledge derived from it.

Features, interfaces, storage systems, and automation workflows may change over time.

The data should outlive them.

When forced to choose between preserving knowledge and preserving implementation convenience, prioritize preserving knowledge.

---

# Success Criteria

The project is successful if:

- More weapon skill knowledge is preserved than would otherwise be preserved.
- The community understands the data better than before.
- Hunters can make better decisions using the available information.
- Contributors can submit new knowledge with reasonable effort.
- Future maintainers can understand how collected knowledge was obtained and validated.
- The dataset remains useful even if individual tools are replaced.

The project is not successful merely because:
- Automation becomes faster.
- More features are added.
- More code exists.
- More UI screens exist.

Features are valuable only when they improve collection, preservation, understanding, or use of knowledge.

---

# The Four Pillars

Every major feature should support one or more of these pillars.

## 1. Data Acquisition

Capture new information from the game or community.

Examples:
- Screenshot capture
- OCR
- Manual entry
- Import workflows
- Future contribution systems

Question to ask:

> Does this help us collect information we do not currently have?

---

## 2. Data Preservation

Protect knowledge from loss.

Examples:
- Ledgers
- Master tables
- Validation
- Archival
- Backups
- Provenance tracking

Question to ask:

> Does this make the knowledge more durable, trustworthy, or reusable?

---

## 3. Data Intelligence

Transform records into understanding.

Examples:
- Search
- Position finding
- Alignment
- Visualization
- Pattern analysis

Question to ask:

> Does this help us understand the data better?

---

## 4. Player Utility

Provide practical value to hunters.

Keep GUI wording maintainable: add new interface strings to the appropriate `data/gui` dictionary and link controls through `ui_text`, following `AGENT_INSTRUCTIONS.md`. Editable labels must not change stored data or gameplay safety checks.

Examples:
- Search tools
- Position recovery
- Planning tools
- Build support tools
- Mobile utilities

Question to ask:

> Does this help someone make a better decision?

---

# Architectural Guidance

When designing new systems:

Prefer:
- Structured data
- Explicit validation
- Traceable provenance
- Reusable domain logic
- Clear separation of concerns
- Interface-independent data models

Avoid:
- Logic tightly coupled to a specific UI
- Data formats that cannot be reused elsewhere
- Features that require automation when data-only workflows would work
- Hidden assumptions
- Knowledge existing only inside UI state

The project should be able to evolve beyond its current desktop implementation.

---

# AI Agent Guidance

When proposing new features, refactors, or architectures:

Do not optimize solely for:
- Automation speed
- UI convenience
- Code reduction
- Short-term implementation simplicity

Consider:

1. Does this improve the quality of the knowledge base?
2. Does this improve preservation?
3. Does this improve understanding?
4. Does this improve usability of collected knowledge?
5. Does this make future community participation easier?
6. Would this still be valuable if automation were removed?

Features that continue to provide value without game automation are generally aligned with the long-term vision.

---

# Five Year Thought Experiment

Imagine a hunter who never uses the desktop suite.

They open a website on their phone.

They enter several observed weapon skill results.

The system helps them determine where they are within the known sequence and shows relevant future outcomes.

That experience is possible because years of contributors collected, validated, preserved, and organized knowledge.

If the project reaches that point, it has succeeded.

The desktop application, OCR workflows, ledgers, visualizers, and future tools are all stepping stones toward that larger goal.

The knowledge itself is the destination.