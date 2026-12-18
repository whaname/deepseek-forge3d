# SAM 3D Objects adapter

| | |
|---|---|
| Upstream | [`facebookresearch/sam-3d-objects`](https://github.com/facebookresearch/sam-3d-objects) |
| Pinned commit | `f91db411c50efee93d8db7aeb323885650f6f722` |
| License | SAM License (custom, research-friendly; review before commercial use) |
| VRAM | ~16–24 GB |
| Forge3D registry id | `sam3d_objects` |
| Default endpoint | `http://127.0.0.1:8108` (`FORGE3D_SAM3DOBJECTS_URL`) |
| Actions | `generate`, `segment`, `assemble` |

Strength: object/scene reconstruction from a single image, with segmentation
masks and layout. Useful as the part-aware glue for `scene` tasks, in
combination with `hunyuan3d_part` or as a fallback.

## Handler notes

- For `segment`: return a Scene IR directory (`scene_dir`) with one mesh node
  per detected object (semantic labels in `node.semantic`, world transforms
  in `node.transform`). The template supports `{"scene_dir": "..."}`.
- For `generate`: reconstruct each detected object and return either a
  multi-node scene or a combined GLB.
- SAM 3D Objects can emit Gaussian/splat representations; return a mesh GLB
  as the primary artifact and attach Gaussians as an `other` artifact if
  wanted.
- Licence: `commercial_ok: review` in the registry.
