"""TripoSG handler scaffold. See README.md for pin and install."""

from __future__ import annotations

from pathlib import Path
from typing import Any

_PIPE = None


def _load():
    global _PIPE
    if _PIPE is None:
        # TODO: sys.path.insert(0, os.environ.get("TRIPOSG_REPO", "upstream"))
        # load the image-to-mesh pipeline once, following the upstream README
        raise NotImplementedError("Wire TripoSG pipeline at the pinned commit")
    return _PIPE


def generate(payload: dict[str, Any], workdir: Path, image_path: Path | None) -> dict[str, Any]:
    _load()
    action = str(payload.get("action") or "generate")
    if action not in {"generate", "reconstruct"}:
        raise NotImplementedError(f"TripoSG does not implement action {action!r}")
    if image_path is None:
        raise ValueError("TripoSG requires an input image")
    # TODO:
    #   mesh = _PIPE(image_path, seed=payload.get("seed", 0))
    #   export as GLB, normalise to metres / Y-up -> workdir / "mesh.glb"
    raise NotImplementedError("call TripoSG inference here")
