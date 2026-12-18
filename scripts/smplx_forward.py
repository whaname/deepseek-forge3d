#!/usr/bin/env python3
"""Forward an SMPL-X parameter dict to a mesh GLB.

Referenced by the `smplx` command backend in configs/backends.yaml. Requires
`pip install smplx` and the licensed SMPL-X model files in
FORGE3D_SMPLX_MODEL_DIR (download after registration at smplx.is.tue.mpg.de).

Input (--params): JSON string or path with optional keys:
    betas [10], expression [10], pose [21*3] or {body_pose, global_orient, ...},
    transl [3], gender ("neutral"|"male"|"female")
Output: --out directory; writes smplx.glb (metres, Y-up), smplx_joints.json,
        smplx_params.json.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--params", default="{}")
    parser.add_argument("--out", required=True)
    parser.add_argument("--model-dir", default=os.environ.get("FORGE3D_SMPLX_MODEL_DIR", ""))
    args = parser.parse_args()

    try:
        import torch
        import trimesh
        import smplx
    except Exception as exc:
        print(f"smplx backend unavailable: {type(exc).__name__}: {exc}. pip install 'smplx' torch torchvision", file=sys.stderr)
        return 2
    if not args.model_dir or not Path(args.model_dir).is_dir():
        print("set FORGE3D_SMPLX_MODEL_DIR to a folder containing SMPL-X .npz model files (registration required)", file=sys.stderr)
        return 2

    raw = json.loads(args.params) if args.params.strip().startswith("{") else json.loads(Path(args.params).read_text(encoding="utf-8"))
    gender = raw.get("gender", "neutral")
    if gender not in {"neutral", "male", "female"}:
        gender = "neutral"
    model = smplx.create(
        args.model_dir,
        model_type="smplx",
        gender=gender,
        use_pca=False,
        batch_size=1,
        num_betas=10,
        num_expression_coeffs=10,
    )

    def tensor(key, shape, default=0.0):
        value = raw.get(key)
        if value is None:
            return torch.full(shape, float(default), dtype=torch.float32)
        return torch.tensor(value, dtype=torch.float32).reshape(shape)

    kwargs = {
        "betas": tensor("betas", (1, 10)),
        "expression": tensor("expression", (1, 10)),
        "transl": tensor("transl", (1, 3)),
        "global_orient": tensor("global_orient", (1, 3)),
        "body_pose": tensor("body_pose", (1, 21 * 3)),
        "left_hand_pose": tensor("left_hand_pose", (1, 45)),
        "right_hand_pose": tensor("right_hand_pose", (1, 45)),
        "jaw_pose": tensor("jaw_pose", (1, 3)),
        "leye_pose": tensor("leye_pose", (1, 3)),
        "reye_pose": tensor("reye_pose", (1, 3)),
    }
    with torch.no_grad():
        output = model(**kwargs)
    vertices = output.vertices[0].cpu().numpy()
    faces = model.faces.astype("int64")
    joints = output.joints[0].cpu().numpy() if hasattr(output, "joints") else None

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    # SMPL-X is metres, Y-up, with feet near the origin in the canonical frame.
    mesh = trimesh.Trimesh(vertices=vertices, faces=faces, process=False)
    mesh.export(str(out / "smplx.glb"))
    (out / "smplx_params.json").write_text(json.dumps(raw, indent=2), encoding="utf-8")
    if joints is not None:
        (out / "smplx_joints.json").write_text(
            json.dumps({"joints": [[round(float(x), 5) for x in row] for row in joints]}), encoding="utf-8"
        )
    print(f"wrote {out / 'smplx.glb'} ({len(mesh.faces)} faces)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
