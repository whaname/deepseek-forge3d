# LAM adapter (animatable Gaussian head)

| | |
|---|---|
| Upstream | [`aigc3d/LAM`](https://github.com/aigc3d/LAM) |
| Pinned commit | `339573649dd93df4cba8093a964e85a80d1b61f3` |
| License | Apache-2.0 for code; **separate weight licence** (see `LICENSE_WEIGHT` in the repo) |
| VRAM | ~12 GB |
| Forge3D registry id | `lam` |
| Default endpoint | `http://127.0.0.1:8105` (`FORGE3D_LAM_URL`) |
| Actions | `reconstruct` (face) |

One-shot animatable head from a single portrait in seconds. Output is a
Gaussian head with FLAME-style expression blendshapes. The mesh export path
(`MeshLAM`) is newer than the Gaussian path — verify topology and normals on
your pinned commit.

## Expected output

- A head mesh GLB in metres, Y-up, facing +Z (camera), neutral expression,
  target height in the face QA prior (0.18–0.32 m).
- A rig on the head node with `kind: "arkit"` (or `flame` mapped to ARKit
  names) and the ARKit blendshape list. The QA `rig` check requires ≥40
  blendshapes for the face profile; QA `symmetry` checks mirror-X geometry.
- If you only have Gaussians: return `mesh.glb` from the upstream mesh
  extraction plus an `other` artifact for the Gaussian PLY, and set
  `metadata.mesh_extraction = "experimental"` so callers know.

## Licence gate

`commercial_ok: review` because the code licence (Apache-2.0) and weight
licence can differ. The compiler drops this backend for `commercial_use=True`.
