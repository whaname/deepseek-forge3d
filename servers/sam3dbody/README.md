# SAM 3D Body adapter (MHR)

| | |
|---|---|
| Upstream | [`facebookresearch/sam-3d-body`](https://github.com/facebookresearch/sam-3d-body) |
| Pinned commit | `b5c765a0d89d789985e186d396315e7590887b94` |
| License | SAM License (review commercial use) |
| VRAM | ~16 GB |
| Forge3D registry id | `sam3d_body` |
| Default endpoint | `http://127.0.0.1:8104` (`FORGE3D_SAM3DBODY_URL`) |
| Actions | `reconstruct` (body) |

Current strongest single-image full-body human reconstruction: MHR body model,
handles feet/hands/occlusion, promptable with 2D keypoints and masks. Forge3D
maps it to `body` (and as a face fallback with a warning — head detail is weak).

## Expected output

Return a mesh GLB in metres, Y-up, standing on +Y with a humanoid height in
the QA prior (1.4–2.2 m), plus rig metadata. Ideally emit a Scene IR directory
with the skeleton joints on the pelvis/root node:

```json
"rig": {
  "kind": "mhr",
  "joints": [{"name": "pelvis", "parent": null, "position": [0, 0.95, 0]}, ...],
  "blendshapes": [],
  "metadata": {"scheme": "mhr", "upstream": "sam-3d-body"}
}
```

The QA `rig` check only requires ≥15 joints; a real MHR skeleton has far more.
Root joint positions must be in metres in scene coordinates.

## Handler notes

- Image input required (`image_b64` → PNG). Optional 2D keypoints/masks can be
  passed through `params` by callers of the API.
- SAM 3D Body predicts camera-space meshes; transform to a canonical Y-up,
  root-at-origin frame before returning.
- MHR is not interchangeable with SMPL-X: keep `Rig.kind = "mhr"` so
  downstream rigging/retargeting knows the parameterisation.
- Head detail remains a gap: Forge3D's `face_avatar` pipeline keeps LAM/DECA
  for faces.
