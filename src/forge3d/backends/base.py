"""Backend protocol and stage context.

A backend's only job: consume a typed request + params, produce artifact files
(and optionally a Scene directory), and return a GenerationResult. It never
mutates the job, never talks to another backend, and never makes routing or
license decisions.
"""

from __future__ import annotations

import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import trimesh

from ..schema import (
    Artifact,
    BackendSpec,
    GenerationRequest,
    GenerationResult,
    JobSpec,
    Node,
    Provenance,
    QAReport,
    Scene,
    StageSpec,
    Units,
    UpAxis,
)
from ..scene import export_glb, load_scene, save_scene


class BackendError(RuntimeError):
    pass


class UnsupportedAction(BackendError):
    pass


@dataclass
class StageContext:
    workdir: Path
    job: JobSpec
    stage: StageSpec
    artifacts: list[Artifact] = field(default_factory=list)
    mesh_path: Path | None = None
    scene_dir: Path | None = None
    cad_path: Path | None = None
    qa: QAReport | None = None
    notes: list[str] = field(default_factory=list)

    def note(self, text: str) -> None:
        self.notes.append(text)


class Backend(ABC):
    def __init__(self, spec: BackendSpec) -> None:
        self.spec = spec

    @property
    def name(self) -> str:
        return self.spec.display_name

    def available(self) -> bool:
        return True

    @abstractmethod
    def execute(
        self,
        action: str,
        req: GenerationRequest,
        params: dict[str, Any],
        ctx: StageContext,
    ) -> GenerationResult:
        raise NotImplementedError

    # Convenience for direct use in scripts/tests.
    def generate(self, req: GenerationRequest, ctx: StageContext) -> GenerationResult:
        return self.execute("generate", req, {}, ctx)


def result_from_scene(
    backend: str,
    scene: Scene,
    meshes: dict[str, trimesh.Trimesh],
    workdir: str | Path,
    *,
    artifacts: list[Artifact] | None = None,
    metadata: dict[str, Any] | None = None,
) -> GenerationResult:
    """Persist a Scene bundle + flattened GLB and build the standard result."""
    started = time.monotonic()
    work = Path(workdir)
    scene_dir = work / "scene"
    save_scene(scene, meshes, scene_dir)
    glb = work / "mesh.glb"
    try:
        export_glb(scene, meshes, glb)
    except Exception:
        # Some invalid meshes cannot be flattened; keep individual GLBs.
        glb = work / "meshes" / "missing.glb"
    out = list(artifacts or [])
    out.append(Artifact.from_path(str(scene_dir / "scene.json"), "scene", "scene-json"))
    if glb.exists():
        out.append(Artifact.from_path(str(glb), "mesh", "glb"))
    return GenerationResult(
        ok=True,
        backend=backend,
        artifacts=out,
        metadata={"scene_dir": str(scene_dir), "glb": str(glb), **(metadata or {})},
        duration_s=time.monotonic() - started,
    )


def normalize_result_to_scene(
    result: GenerationResult,
    req: GenerationRequest,
    ctx: StageContext,
) -> tuple[Scene, dict[str, trimesh.Trimesh]]:
    """Ensure every successful backend yields a Scene + mesh map."""
    scene_dir = result.metadata.get("scene_dir")
    if scene_dir and (Path(scene_dir) / "scene.json").exists():
        scene, meshes = load_scene(scene_dir)
        ctx.scene_dir = Path(scene_dir)
        if result.metadata.get("glb"):
            candidate = Path(result.metadata["glb"])
            if candidate.exists():
                ctx.mesh_path = candidate
        return scene, meshes

    mesh_art = next(
        (
            art
            for art in result.artifacts
            if art.kind == "mesh" and art.format.lower() in {"glb", "gltf", "obj", "stl", "ply"}
        ),
        None,
    )
    if mesh_art is None:
        raise BackendError(f"backend {result.backend!r} succeeded without a mesh artifact")

    loaded = trimesh.load(mesh_art.path, force="mesh")
    if not isinstance(loaded, trimesh.Trimesh):
        raise BackendError(f"could not load mesh from {mesh_art.path}")
    mesh = loaded
    # Contract: mesh backends deliver metres. GLB is metres by spec; OBJ/STL
    # wrappers must scale before returning (see servers/README.md).
    scene = Scene(units=Units.M, up_axis=UpAxis.Y, metadata={"normalized_from": mesh_art.path})
    node_id = "asset"
    node = Node(
        id=node_id,
        name=node_id,
        type="mesh",
        semantic=req.task.value,
        metadata={"source_backend": result.backend},
    )
    scene.nodes.append(node)
    scene.provenance.append(
        Provenance(
            backend=result.backend,
            upstream=_upstream_for(result.backend),
            license="see registry",
            prompt=req.prompt,
            seed=req.seed,
            runtime_s=result.duration_s,
            params={**req.params, **req.params},
        )
    )
    stage_dir = ctx.workdir / "normalized"
    normalized = result_from_scene(
        result.backend,
        scene,
        {node_id: mesh},
        stage_dir,
        artifacts=list(result.artifacts),
        metadata=dict(result.metadata),
    )
    # Merge artifact lists while keeping the normalized scene as the source.
    seen = {(a.kind, a.path) for a in normalized.artifacts}
    for art in result.artifacts:
        if (art.kind, art.path) not in seen:
            normalized.artifacts.append(art)
            seen.add((art.kind, art.path))
    result.metadata = normalized.metadata
    result.artifacts = normalized.artifacts
    ctx.scene_dir = Path(normalized.metadata["scene_dir"])
    ctx.mesh_path = Path(normalized.metadata["glb"])
    return scene, {node_id: mesh}


def _upstream_for(backend: str) -> str | None:
    return None if backend in {"mock", "local"} else backend
