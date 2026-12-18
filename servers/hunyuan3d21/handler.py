"""Hunyuan3D 2.1 handler scaffold. See README.md for pin and licence gate."""

from __future__ import annotations

from pathlib import Path
from typing import Any

_SHAPE = None
_PAINT = None


def _load():
    global _SHAPE, _PAINT
    if _SHAPE is None:
        # TODO: load shape pipeline from the pinned upstream repo.
        # Build the custom rasteriser first (see upstream README).
        raise NotImplementedError(
            "Wire Hunyuan3D 2.1 shape/texture pipelines here; follow the pinned upstream README."
        )
    return _SHAPE


def generate(payload: dict[str, Any], workdir: Path, image_path: Path | None) -> dict[str, Any]:
    _load()
    action = str(payload.get("action") or "generate")
    params = payload.get("params") or {}
    if action in {"generate", "reconstruct"}:
        # TODO: shape = _SHAPE(image_path, seed=payload.get("seed", 0), ...)
        #       shape.export(str(workdir / "raw.glb"))
        #       if params.get("texture") and image_path: run _PAINT(...)
        raise NotImplementedError("call Hunyuan3D 2.1 shape (+ optional texture) pipeline")
    if action == "texture":
        raise NotImplementedError("call Hunyuan3D 2.1 texture pipeline on existing mesh")
    raise NotImplementedError(f"unsupported action: {action}")
