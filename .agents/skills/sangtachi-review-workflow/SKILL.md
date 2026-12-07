---
name: sangtachi-review-workflow
description: Run Sangtachi-specific review and cross-review procedures. Use when reviewing code or documentation changes, performing a Phase audit, repairing review findings, preparing a staged diff for commit, deciding review scope or lenses, or validating that a cross-model review is complete.
---

# Sangtachi Review Workflow

Follow the global `review-workflow` skill, alongside `code-review-and-quality`. This file adds
only what is specific to Sangtachi. The repository's `CLAUDE.md` wins over both.
The shared skills come from the owner's AI-Setup repository (`skills/<name>/SKILL.md`) and are installed in the agent's global skill folder.

## Deterministic gates in this repository

`review-workflow` runs deterministic gates before external review. In this repository they are:

- documents: `python tools/docgate/docgate.py` (see `sangtachi-document-workflow`)
- client code: `python tools/platformgate/platformgate.py`
- tests: `pwsh -NoProfile -File scripts/test.ps1`, with `-Full` or `-Slow` when `CLAUDE.md`
  requires it

## Commit gate

The repository has a git `pre-commit` hook with the `cross-review` marker contract. Stamp the
marker only after a real review of the exact staged diff.
