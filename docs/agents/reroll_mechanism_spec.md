# Reroll Mechanism Specification

## Overview

This document describes the project's understanding of how the game assigns skills to weapons through its weapon-enhancement system, as well as the concept behind creating a reroll table.

## Skill Assignment Mechanics

### 1. Shared Randomization Table

The randomization table (an internal progression counter) used to determine skill-assignment results is shared across **all weapon types and elements**. In other words, the player's save data tracks one current position in the table.

### 2. Table Progression

Every skill-assignment attempt advances the shared table by one step, regardless of the weapon or element.

- Assigning skills to weapon A or weapon B advances the same internal counter by one.
- The result (the skills that appear) depends on both the current table position and the selected weapon type and element.

### 3. Rollback (Reset)

Returning to the title screen without saving and then loading the save data restores the table to its position before the unsaved attempts.

## Reroll Table Concept

With the mechanics above, future results can be recorded in advance to help plan which weapon to use at each step. This recorded data is called a **reroll table**.

### How to Build a Table

1. Make or retain a save at a known point.
2. Choose a weapon and element (for example, a fire-element bow). Without saving, perform several consecutive skill assignments and record the results for each attempt.
3. Reload the save to restore the previous table position.
4. Repeat the process with a different weapon and element (for example, a fire-element long sword), recording those results as well.
5. Repeat for each weapon type and element you want to include.

### Using the Table

At each step, choose the weapon and element that produce the most useful result.

- **Example**:
  - Attempt 1: The fire-element bow produces an unhelpful result, but the fire-element long sword produces a desirable skill combination. Use the long sword and save.
  - Attempt 2: None of the weapons produce useful skills. Use an expendable weapon to advance the table.

## Automation Tool Scope

### Implementation Approach

- **One run** performs consecutive skill assignments and records the results for a single weapon type and element.
  - Automating a sequence across multiple weapons—including reloading, navigating menus, changing weapons, and assigning skills—is out of scope.
- **Output**: Recorded results are written to a CSV file.
