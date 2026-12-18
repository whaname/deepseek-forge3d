"""SAM 3D Objects handler scaffold. See README.md."""

from __future__ import annotations

from pathlib import Path
from typing import Any


def generate(payload: dict[str, Any], workdir: Path, image_path: Path | None) -> dict[str, Any]:
    action = str(payload.get("action") or "generate")
    # TODO: load the SAM 3D Objects checkpoint once, run object/scene
    # reconstruction, write a Scene IR directory (scene.json + meshes/*.glb)
    # for multi-object outputs, or mesh.glb for single objects.
    raise NotImplementedError(
        f"SAM 3D Objects adapter not wired (action={action!r}); follow the pinned upstream README."
    )
