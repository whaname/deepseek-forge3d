"""Minimal working handler for the Forge3D model-server template.

Replace the geometry with a real upstream model call. This example exists so
the server contract can be tested end-to-end on CPU:

    cd servers/_template
    FORGE3D_HANDLER=handler_example:generate FORGE3D_SERVER_PORT=8199 \\
        python server.py
"""

from __future__ import annotations

from pathlib import Path
from typing import Any


def generate(payload: dict[str, Any], workdir: Path, image_path: Path | None) -> dict[str, Any]:
    import trimesh

    params = payload.get("params") or {}
    size = float(params.get("size_m", 0.1))
    mesh = trimesh.creation.box(extents=[size, size * 1.5, size * 0.8])
    out = workdir / "result.glb"
    mesh.export(str(out))
    return {
        "mesh_path": str(out),
        "metadata": {
            "adapter": "handler_example",
            "prompt": payload.get("prompt", ""),
            "has_image": image_path is not None,
            "units": "m",
            "up_axis": "Y",
        },
    }
