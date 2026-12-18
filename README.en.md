# DeepSeek Forge3D (`forge3d`) — English summary

**A DeepSeek-native orchestration layer that turns verified open-source 3D
specialists into one runnable, testable, swappable modeling stack for faces,
full bodies, hard-surface CAD, general objects and scenes.**

> **Honesty first.** Forge3D is not a new 3D generative model. Geometry comes
> from upstream projects (TRELLIS.2, TripoSG, Hunyuan3D 2.1, SAM 3D Body, LAM,
> CadQuery, ...). Forge3D adds routing, deterministic pipeline compilation,
> licence/VRAM filtering, process-boundary adapters, a canonical Scene IR,
> deterministic QA gates, repair loops and a reasoning budget for DeepSeek.
> "Stronger than ChatGPT" is a hypothesis to measure with the benchmark
> protocol in `bench/` + `docs/EVAL.md`, not a claim. GPU model adapters are
> pinned scaffolds behind a tested HTTP contract; the CPU mock stack, QA,
> repair, executor and CLI are tested end-to-end.

See the full Chinese documentation in [README.md](README.md), with deep dives
in [`docs/`](docs/): `LANDSCAPE`, `GAPS`, `ARCHITECTURE`, `REASONING`,
`PIPELINES`, `EVAL`, `LICENSES`, `UPSTREAM`, `SECURITY`, `ROADMAP`.

## Quick start (CPU, no API key)

```bash
git clone https://github.com/whaname/deepseek-forge3d.git
cd deepseek-forge3d
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
forge3d doctor
forge3d run "做一个陶瓷杯子玩具" --no-llm --backend mock
forge3d bench --tasks bench/tasks.yaml --backend mock
```

Without installing:

```bash
PYTHONPATH=src python scripts/demo.py   # all five pipelines on the mock backend
PYTHONPATH=src python -m pytest
```

Set `DEEPSEEK_API_KEY` to enable routing on ambiguous inputs, typed slot
filling, repair planning and optional VLM critique. Thinking is disabled for
routing/compilation/planning by default; budgets: 4 calls, 2048 reasoning
tokens, 180 s, 2 repair rounds; escalation only after QA failures; `max`
effort is opt-in.

## Connect real GPU models

Each specialist runs as its own HTTP service/container implementing
`GET /health` and `POST /v1/generate` (see [`servers/README.md`](servers/README.md)).
A zero-dependency template server + example handler is included and tested:

```bash
cd servers/_template
FORGE3D_HANDLER=handler_example:generate FORGE3D_SERVER_PORT=8199 python server.py
```

Per-backend folders (`trellis2`, `hunyuan3d21`, `triposg`, `sam3dobjects`,
`sam3dbody`, `lam`, `cadrecode`) contain the pinned commit, licence gate,
integration notes and a handler scaffold to fill with the upstream inference
call. CadQuery, Blender and arbitrary CLI tools can also be wired as local
process backends (`kind: cadquery | blender | command`).

## What is in the box

- **Scene IR**: `scene.json` + `meshes/*.glb`, metres / Y-up, typed nodes,
  materials, rig metadata and provenance.
- **Five pipelines**: `face_avatar`, `body_avatar`, `hard_surface_cad`,
  `general_object`, `scene_assembly`; licence/VRAM-aware cascades.
- **Deterministic QA + repairs**: watertightness, winding, degenerate faces,
  scale/bbox tolerance, symmetry, rig, materials, triangle budget, components,
  STEP presence; repair actions run without LLM involvement.
- **DeepSeek reasoning policy**: raw HTTP client with explicit
  `thinking: {"type": "disabled"}` / `reasoning_effort`, JSON mode, typed slot
  filling, cache, hard budget, escalation (`deepseek-flash` → `deepseek-v4-pro`
  after two failures), model capability sync/probe commands.
- **Benchmark protocol**: 15 seed tasks across all families; QA, Chamfer,
  F-score, normal consistency, bbox IoU, scale error, STEP/rig checks, LLM
  calls/tokens; reference metrics run with pure NumPy (no SciPy needed).
- **Docs**: landscape with stars/licences/VRAM snapshot (2026-12-18), gap
  matrix, architecture, reasoning, pipelines, eval, licences, upstream pin
  registry, security and roadmap.

## Licence

Apache-2.0 for Forge3D code. Upstream projects and model weights keep their
own licences; nothing is vendored. Read [`docs/LICENSES.md`](docs/LICENSES.md)
before commercial use.
