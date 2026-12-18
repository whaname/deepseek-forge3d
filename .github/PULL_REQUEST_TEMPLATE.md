## Summary

What does this PR change and why?

## Checklist

- [ ] Tests added/updated and `PYTHONPATH=src python -m pytest` passes
- [ ] Docs updated (`README.md` / `docs/` / `servers/<id>/README.md`) if behavior or config changed
- [ ] No API keys, model weights, datasets or large generated assets committed
- [ ] If adding/changing an upstream backend: `configs/backends.yaml` has `upstream`, pinned `commit`, `license`, `license_class`, `commercial_ok`, `region_restrictions`, `vram_gb`; LICENSE links (code + weights) included below
- [ ] If changing LLM calls: goes through `ReasoningPolicy` budget/cache and JSON validation; no default `max` effort; thinking-off where appropriate
- [ ] If claiming quality/perf gains: link reproducible benchmark config and `bench/results/` output (same task set / hardware)

## Verification

Commands run and key results:

```
```

## License impact

New/changed upstream projects and their license links:

## Known limitations / follow-ups
