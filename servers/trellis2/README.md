# TRELLIS.2 adapter

| | |
|---|---|
| Upstream | [`microsoft/TRELLIS.2`](https://github.com/microsoft/TRELLIS.2) |
| Pinned commit | `75fbf0183001ed9876c8dbb35de6b68552ee08bd` |
| License | MIT (weights: check the Hugging Face model card) |
| VRAM | ~24 GB (4B model) |
| Forge3D registry id | `trellis2` |
| Default endpoint | `http://127.0.0.1:8101` (`FORGE3D_TRELLIS2_URL`) |
| Actions | `generate`, `reconstruct`, `refine`, `texture` |

TRELLIS.2 is the strongest permissively licensed general image-to-3D model in
the current landscape: 1536³ O-Voxel field, PBR materials, handles open
surfaces and internal structure, ~60 s on an H100. It has **no rig, no
semantic parts and no CAD/B-rep output** — Forge3D uses it for geometry and
texture, then hands off to rig/repair/CAD stages.

## Install

```bash
git clone https://github.com/microsoft/TRELLIS.2 upstream
cd upstream && git checkout 75fbf0183001ed9876c8dbb35de6b68552ee08bd
# follow upstream README for CUDA extensions and weights (24 GB class GPU)
```

## Expected handler behaviour

- Load the pipeline **once** at module import (the template server keeps the
  process alive; do not reload weights per request).
- Use `image_path` when present; text-only requests are best-effort (TRELLIS.2
  is image-conditioned).
- For `action=refine`: accept the previous mesh via `params.mesh_path` or an
  input artifact (Forge3D currently passes the scene directory in the stage
  workdir — see `docs/UPSTREAM.md` for the limitation: cross-stage image/mesh
  handoff for refinement is still a TODO, so `refine` is effectively optional
  and mocked/bypassed when no input is provided).
- For `action=texture`: apply the PBR texture branch to the existing mesh and
  return the textured GLB.
- Export **metres, Y-up GLB**. TRELLIS.2 internally works in a normalised
  cube; scale to the prompt's target height/units before returning.

## Docker

See the generic pattern in [`../README.md`](../README.md). Mount the HF cache
and expose 8101. The upstream repo needs compiled CUDA rasterisers; build them
inside the image so the runtime container is self-contained.

## Known gaps

- No armature / blendshapes; face and body rigs are added by later stages.
- No semantic part labels; use `hunyuan3d_part` or SAM 3D Objects for parts.
- High VRAM; on a 12-16 GB card use `triposg` as the draft tier.
- License of the released **weights** must be re-checked independently of the
  MIT code licence before commercial shipping; `configs/backends.yaml` marks
  `commercial_ok: yes` based on the repository licence and should be updated
  if the model card differs.
