---
name: sangtachi-document-workflow
description: Follow Sangtachi-specific documentation rules and validation workflow. Use whenever editing, restructuring, reviewing, reducing, or adding claims to docs/kor or docs/eng, changing a living specification, synchronizing Korean/English mirrors, modifying document links or structure, or preparing documentation for review or commit.
---

# Sangtachi Documentation Workflow

Follow the global `document-workflow` skill. This file adds only what is specific to Sangtachi.
The repository's `CLAUDE.md` wins over both.
The shared skills come from the owner's AI-Setup repository (`skills/<name>/SKILL.md`) and are installed in the agent's global skill folder.

## Source of truth

The living documents and what each owns are in the table in `CLAUDE.md` ("문서별 단일 출처").
Use that table, not the defaults in `document-workflow`.

## Language mirror

Sangtachi keeps a mirror. `docs/kor` is authoritative and `docs/eng` mirrors it.
`docs/kor/plan.md` is Korean-only and must not exist in `docs/eng`.

## Document gate

Run the repository's own copy, not the one in the global skill:

```bash
python tools/docgate/docgate.py
python tools/docgate/docgate.py --claims
```

The repository copy has one extra check, `counter`: counter names in the living documents must
match `client/src/counters.cpp`. When a counter is implemented, remove its name from
`PENDING_COUNTERS`. Details are in `tools/docgate/README.md`.

The normal gate must end with `VERDICT: pass`. There are no allowed broken-link exceptions.

## Records that are never edited

`docs/{kor,eng}/decisions/first_design.md` is the original project proposal. Do not edit it.
