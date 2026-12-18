# Hunyuan3D 2.1 adapter

| | |
|---|---|
| Upstream | [`Tencent-Hunyuan/Hunyuan3D-2.1`](https://github.com/Tencent-Hunyuan/Hunyuan3D-2.1) |
| Pinned commit | `82920d643c0dc2f7bfd7255f45f62d386edfe60c` |
| License | Tencent Community License (exclusions: EU, UK, South Korea; separate commercial terms above thresholds) |
| VRAM | ~29 GB full (shape-only DiT fits ~10 GB) |
| Forge3D registry id | `hunyuan3d21` |
| Default endpoint | `http://127.0.0.1:8102` (`FORGE3D_HUNYUAN3D_URL`) |
| Actions | `generate`, `texture` |

Strength: hole-free shape generation plus production-grade PBR texture
painting. Weakness: heavy dependency (custom rasteriser, differentiable
renderer), restrictive licence, and the texture stage is image-conditioned.

## Install

```bash
git clone https://github.com/Tencent-Hunyuan/Hunyuan3D-2.1 upstream
cd upstream && git checkout 82920d643c0dc2f7bfd7255f45f62d386edfe60c
pip install -r requirements.txt
# build the rasteriser extension per upstream README
```

## Handler notes

- `generate` (action `generate`/`reconstruct`): shape pipeline → GLB (metres,
  Y-up). If `params.texture` is true and an image exists, chain the texture
  pipeline.
- `texture`: runs the multiview texture pipeline on the supplied mesh + image.
  For text-only prompts, return the untextured mesh and say so in metadata
  (Forge3D's optional texture stage then leaves materials as-is).
- VRAM knob: `params.quality == "draft"` should prefer the shape-only
  pipeline on ≤12 GB cards.

## Licence gate

`configs/backends.yaml` sets `commercial_ok: review` and
`region_restrictions: [EU, UK, South Korea]`. With `Constraints.commercial_use
= True` the compiler removes this backend automatically. That is a routing
hint, not a legal opinion — read the upstream `LICENSE` before shipping.
