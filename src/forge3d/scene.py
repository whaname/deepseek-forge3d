"""Canonical scene I/O and unit-safe transforms.

A Forge3D asset is a directory:

    asset/
      scene.json          # graph + materials + provenance (Scene)
      meshes/<node>.glb   # geometry, referenced from scene.json

`scene.json` is the source of truth for structure (parts, rig, units, license
provenance). GLB is an export target, not the database.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Iterable

import numpy as np
import trimesh

from .schema import (
    Material,
    MeshRef,
    Node,
    Provenance,
    Scene,
    Units,
    UpAxis,
)

UNIT_SCALE = {Units.M: 1.0, Units.CM: 0.01, Units.MM: 0.001}


def _safe_name(node_id: str) -> str:
    cleaned = "".join(ch if ch.isalnum() or ch in "-_." else "_" for ch in node_id)
    return cleaned.strip(".") or "node"


def mesh_ref(mesh: trimesh.Trimesh, uri: str = "", fmt: str = "glb") -> MeshRef:
    bounds = mesh.bounds
    return MeshRef(
        uri=uri,
        format=fmt,
        bbox_min=[round(float(v), 6) for v in bounds[0]],
        bbox_max=[round(float(v), 6) for v in bounds[1]],
        vertices=int(len(mesh.vertices)),
        faces=int(len(mesh.faces)),
        watertight=bool(mesh.is_watertight),
    )


def save_scene(scene: Scene, meshes: dict[str, trimesh.Trimesh], out_dir: str | Path) -> Path:
    out = Path(out_dir)
    (out / "meshes").mkdir(parents=True, exist_ok=True)
    for node in scene.mesh_nodes():
        mesh = meshes.get(node.id)
        if mesh is None:
            continue
        filename = f"{_safe_name(node.id)}.glb"
        target = out / "meshes" / filename
        mesh.export(str(target))
        ref = mesh_ref(mesh, uri=f"meshes/{filename}")
        ref.materials = list(node.materials)
        node.mesh = ref
        for material_id in node.materials:
            if material_id not in scene.materials:
                scene.materials[material_id] = Material(id=material_id, name=material_id)
    (out / "scene.json").write_text(scene.model_dump_json(indent=2), encoding="utf-8")
    return out / "scene.json"


def load_scene(scene_dir: str | Path) -> tuple[Scene, dict[str, trimesh.Trimesh]]:
    root = Path(scene_dir)
    scene = Scene.model_validate_json((root / "scene.json").read_text(encoding="utf-8"))
    meshes: dict[str, trimesh.Trimesh] = {}
    for node in scene.mesh_nodes():
        assert node.mesh is not None
        path = root / node.mesh.uri
        loaded = trimesh.load(str(path), force="mesh")
        if isinstance(loaded, trimesh.Trimesh):
            meshes[node.id] = loaded
    return scene, meshes


def world_transform(scene: Scene, node: Node) -> np.ndarray:
    """Compose parent transforms. Scene transforms are column-vector 4x4."""
    matrix = np.array(node.transform, dtype=float)
    parent_id = node.parent
    seen = {node.id}
    while parent_id:
        if parent_id in seen:
            break
        seen.add(parent_id)
        parent = scene.find(parent_id)
        if parent is None:
            break
        matrix = np.array(parent.transform, dtype=float) @ matrix
        parent_id = parent.parent
    return matrix


def export_glb(scene: Scene, meshes: dict[str, trimesh.Trimesh], path: str | Path) -> Path:
    """Flatten the scene graph into one GLB (visual export, not the source of truth)."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    merged = trimesh.Scene()
    for node in scene.mesh_nodes():
        mesh = meshes.get(node.id)
        if mesh is None:
            continue
        copy = mesh.copy()
        copy.apply_transform(world_transform(scene, node))
        merged.add_geometry(copy, node_name=node.id, geom_name=node.id)
    merged.export(str(target))
    return target


def convert_units(scene: Scene, meshes: dict[str, trimesh.Trimesh], target: Units) -> None:
    """Scale geometry and node transforms from scene.units to `target` in place."""
    if scene.units is target:
        return
    factor = UNIT_SCALE[scene.units] / UNIT_SCALE[target]
    for name, mesh in meshes.items():
        mesh.apply_scale(factor)
    for node in scene.nodes:
        matrix = np.array(node.transform, dtype=float)
        matrix[:3, 3] *= factor
        node.transform = matrix.tolist()
        if node.mesh is not None:
            for attr in ("bbox_min", "bbox_max"):
                value = getattr(node.mesh, attr)
                if value is not None:
                    setattr(node.mesh, attr, [round(v * factor, 6) for v in value])
        if node.rig is not None:
            for joint in node.rig.joints:
                joint.position = [round(v * factor, 6) for v in joint.position]
    scene.units = target


def up_axis_matrix(source: UpAxis, target: UpAxis) -> np.ndarray:
    """Rotation between Z-up and Y-up (right-handed, +90/-90 about X)."""
    matrix = np.eye(4)
    if source is target:
        return matrix
    angle = -math.pi / 2 if source is UpAxis.Z else math.pi / 2
    c, s = math.cos(angle), math.sin(angle)
    matrix[1, 1] = c
    matrix[1, 2] = -s
    matrix[2, 1] = s
    matrix[2, 2] = c
    return matrix


def convert_up_axis(scene: Scene, meshes: dict[str, trimesh.Trimesh], target: UpAxis) -> None:
    if scene.up_axis is target:
        return
    rotation = up_axis_matrix(scene.up_axis, target)
    for mesh in meshes.values():
        mesh.apply_transform(rotation)
    for node in scene.nodes:
        node.transform = (rotation @ np.array(node.transform, dtype=float)).tolist()
        if node.mesh is not None:
            node.mesh = mesh_ref_from_existing(node.mesh, meshes.get(node.id))
        if node.rig is not None:
            for joint in node.rig.joints:
                pos = np.array(joint.position + [1.0])
                joint.position = [round(float(v), 6) for v in (rotation @ pos)[:3]]
    scene.up_axis = target


def mesh_ref_from_existing(ref: MeshRef, mesh: trimesh.Trimesh | None) -> MeshRef:
    if mesh is None:
        return ref
    updated = mesh_ref(mesh, uri=ref.uri, fmt=ref.format)
    updated.materials = list(ref.materials)
    return updated


def save_json(path: str | Path, payload: dict[str, Any]) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    return target


def load_json(path: str | Path) -> dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def provenance_for(
    *,
    backend: str,
    upstream: str | None = None,
    commit: str | None = None,
    license: str = "unknown",
    prompt: str = "",
    seed: int = 0,
    runtime_s: float = 0.0,
    params: dict[str, Any] | None = None,
) -> Provenance:
    return Provenance(
        backend=backend,
        upstream=upstream,
        commit=commit,
        license=license,
        prompt=prompt,
        seed=seed,
        runtime_s=runtime_s,
        params=params or {},
    )


def scene_summary(scene: Scene) -> dict[str, Any]:
    bounds = scene.bounds()
    return {
        "id": scene.id,
        "units": scene.units.value,
        "up_axis": scene.up_axis.value,
        "nodes": len(scene.nodes),
        "mesh_nodes": len(scene.mesh_nodes()),
        "materials": len(scene.materials),
        "bounds": bounds,
        "height_m": round(bounds[1][1] - bounds[0][1], 5) if bounds else None,
    }


def iter_semantics(scene: Scene, key: str) -> Iterable[Node]:
    return (node for node in scene.nodes if node.semantic == key)
