"""SAM 3D Body handler scaffold. See README.md."""

from __future__ import annotations

from pathlib import Path
from typing import Any


def generate(payload: dict[str, Any], workdir: Path, image_path: Path | None) -> dict[str, Any]:
    action = str(payload.get("action") or "reconstruct")
    if image_path is None:
        raise ValueError("SAM 3D Body requires an input image")
    # TODO: load the checkpoint once, run MHR inference, export GLB (metres,
    # Y-up) and optionally a Scene IR directory with the MHR skeleton rig.
    raise NotImplementedError(
        f"SAM 3D Body adapter not wired (action={action!r}); follow the pinned upstream README."
    )
