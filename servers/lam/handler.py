"""LAM handler scaffold. See README.md."""

from __future__ import annotations

from pathlib import Path
from typing import Any


def generate(payload: dict[str, Any], workdir: Path, image_path: Path | None) -> dict[str, Any]:
    action = str(payload.get("action") or "reconstruct")
    if action not in {"reconstruct", "generate"}:
        raise NotImplementedError(f"LAM does not implement action {action!r}")
    if image_path is None:
        raise ValueError("LAM requires an input portrait image")
    # TODO: load the pinned LAM model once, run head reconstruction, export the
    # mesh GLB (metres, Y-up) and attach ARKit/FLAME blendshape names.
    raise NotImplementedError(
        "LAM adapter not wired; follow the pinned upstream README and document the mesh export path."
    )
