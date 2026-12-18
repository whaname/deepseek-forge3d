"""CAD-Recode handler scaffold. See README.md."""

from __future__ import annotations

from pathlib import Path
from typing import Any


def generate(payload: dict[str, Any], workdir: Path, image_path: Path | None) -> dict[str, Any]:
    action = str(payload.get("action") or "cad")
    if action not in {"cad", "generate"}:
        raise NotImplementedError(f"CAD-Recode does not implement action {action!r}")
    # TODO: load the pinned CAD-Recode checkpoint once, feed a point cloud
    # (params["point_cloud"], or derived from image_path), decode a CadQuery
    # script, validate it with forge3d.backends.cadquery_backend.validate_cad_script,
    # execute in a subprocess, export STEP + STL/GLB.
    raise NotImplementedError(
        "CAD-Recode adapter not wired; remember the CC BY-NC 4.0 licence gate."
    )
