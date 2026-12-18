# TripoSG adapter

| | |
|---|---|
| Upstream | [`VAST-AI-Research/TripoSG`](https://github.com/VAST-AI-Research/TripoSG) |
| Pinned commit | `fc5c40990181e2a756c4e0b1c2f4d6b5202faf8c` |
| License | MIT |
| VRAM | ~12 GB (1.5B rectified-flow model) |
| Forge3D registry id | `triposg` |
| Default endpoint | `http://127.0.0.1:8103` (`FORGE3D_TRIPOSG_URL`) |
| Actions | `generate` (draft tier) |

TripoSG is the cheap first tier in `general_object`: untextured geometry at
~8–12 GB, then TRELLIS.2/Hunyuan3D handle texture when needed. MIT licensed.

## Install

```bash
git clone https://github.com/VAST-AI-Research/TripoSG upstream
cd upstream && git checkout fc5c40990181e2a756c4e0b1c2f4d6b5202faf8c
pip install -r requirements.txt   # includes the custom mesh decoder extension
```

## Handler notes

- Image input is required by the upstream model. If Forge3D sends a text-only
  prompt, fail with a clear `{"ok": false}` so the cascade moves to the next
  backend; do not invent an image.
- Export GLB in metres, Y-up. TripoSG's decoder produces a normalised mesh;
  scale by `params.target_height_m` or the constraint prior when available.
- No texture; `params.texture` is ignored (the next stage handles PBR).
- `decode_formula`/remeshing parameters in upstream are quality/latency knobs
  you can expose through stage `params`.
