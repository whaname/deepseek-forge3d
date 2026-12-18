"""TRELLIS.2 handler scaffold (see README.md for the pinned commit).

Fill in the two calls marked TODO using the upstream inference script at the
pinned revision. The template server handles HTTP, base64 and work directories.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

_PIPELINE = None


def _load():
    global _PIPELINE
    if _PIPELINE is None:
        # TODO: import and load the TRELLIS.2 pipeline once, e.g.
        #   sys.path.insert(0, os.environ.get("TRELLIS2_REPO", "upstream"))
        #   from trellis2.pipelines import ...   # exact API depends on pinned commit
        #   _PIPELINE = ... .from_pretrained(...)
        raise NotImplementedError(
            "TRELLIS.2 pipeline not wired yet. Follow servers/trellis2/README.md "
            "and implement _load()/generate() at the pinned commit."
        )
    return _PIPELINE


def _normalize_to_glb(raw_mesh_path: Path, out_path: Path, target_height_m: float | None) -> None:
    """Convert/scale upstream output to a metres, Y-up GLB."""
    import trimesh

    mesh = trimesh.load(str(raw_mesh_path), force="mesh")
    if not isinstance(mesh, trimesh.Trimesh):
        raise TypeError("expected a single mesh from upstream")
    # TODO: apply the upstream-specific axis conversion (most Z-up pipelines
    # need a -90 deg X rotation). Then scale to target height if provided.
    if target_height_m:
        height = float(mesh.bounds[1][1] - mesh.bounds[0][1])
        if height > 1e-9:
            mesh.apply_scale(target_height_m / height)
    mesh.export(str(out_path))


def generate(payload: dict[str, Any], workdir: Path, image_path: Path | None) -> dict[str, Any]:
    pipeline = _load()
    action = str(payload.get("action") or "generate")
    params = payload.get("params") or {}
    raw_out = workdir / "raw.glb"

    if action in {"generate", "reconstruct"}:
        if image_path is None:
            raise ValueError("TRELLIS.2 requires an input image")
        # TODO:
        #   result = pipeline.run(image_path, seed=payload.get("seed", 0))
        #   result.export(str(raw_out))   # or save as GLB
        raise NotImplementedError("call TRELLIS.2 inference here (see upstream README)")
    elif action == "texture":
        raise NotImplementedError("texture branch: re-use existing mesh from params/scene")
    elif action == "refine":
        raise NotImplementedError("refine branch: optional; upstream has no dedicated refiner")
    else:
        raise NotImplementedError(f"unsupported action: {action}")

    out = workdir / "mesh.glb"
    _normalize_to_glb(raw_out, out, params.get("target_height_m"))
    return {
        "mesh_path": str(out),
        "metadata": {
            "adapter": "trellis2",
            "upstream": "microsoft/TRELLIS.2",
            "commit": "75fbf0183001ed9876c8dbb35de6b68552ee08bd",
            "license": "MIT",
            "units": "m",
            "up_axis": "Y",
        },
    }
