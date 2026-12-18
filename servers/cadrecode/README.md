# CAD-Recode adapter

| | |
|---|---|
| Upstream | [`filaPro/cad-recode`](https://github.com/filaPro/cad-recode) |
| Pinned commit | `03e3262119b38939feaa44b8368ad8db99243d47` |
| License | **CC BY-NC 4.0** — non-commercial, no exceptions in this repo |
| VRAM | ~8 GB |
| Forge3D registry id | `cadrecode` |
| Default endpoint | `http://127.0.0.1:8106` (`FORGE3D_CADRECODE_URL`) |
| Actions | `cad` |

CAD-Recode converts a point cloud into CadQuery Python code. Forge3D uses it
as a fallback when the LLM cannot write a correct parametric script, or when a
point cloud reference is provided. Exactness is "exact-ish": the generated
script must be executed and QA-checked against the requested dimensions.

## Handler notes

- Input: `params.point_cloud` path or generated from an image by an upstream
  depth/point-cloud step. Document which input modality your deployment uses.
- Output: write `part.step`, `part.glb` and `cad_script.py` into the work dir
  and return them as artifacts:
  `{"artifacts": [{"kind": "cad", "format": "step", "path": "..."},
                  {"kind": "mesh", "format": "glb", "path": "..."}],
    "metadata": {"cad_script": "...", "model": "CAD-Recode v1.5"}}`.
- Execute generated code with the same restrictions as
  `forge3d/backends/cadquery_backend.py` (`validate_cad_script` + subprocess).
  Never `exec()` model-generated code in the server process.
- `commercial_ok: no` in the registry: the compiler excludes it whenever
  `Constraints.commercial_use` is true. If you need commercial exact CAD,
  use the `cadquery` backend with a deterministic/LLM-written script.

## Related gap

Text-to-CAD models are still far behind image-to-3D on general objects and
gears/assemblies. See `docs/GAPS.md`.
