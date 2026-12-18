---
name: Bug report
about: Report a bug in Forge3D core, CLI, QA, adapters or docs
title: "[bug] "
labels: bug
assignees: ""
---

## What happened

A clear description of the bug.

## Reproduction

```bash
# exact commands; include prompt text, flags (--no-llm, --backend, ...)
```

## Expected vs actual

- Expected:
- Actual (paste key error lines):

## Environment

- Forge3D version / commit:
- OS / Python:
- Installed extras (`pip install -e ".[...]"`):
- `forge3d doctor` output (remove any keys):
- Backend involved (mock / http / cadquery / command / blender) and its upstream commit if relevant:

## Run artifacts

Attach or paste relevant parts of `runs/<job>/run.json` (`status`, `error`, `stages[].attempts`, QA findings) — **do not include API keys or sensitive prompts**.
