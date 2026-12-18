"""Deterministic repairs. No LLM is involved in the actual mesh surgery."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import trimesh

from ..schema import Constraints, Provenance
from ..scene import load_scene, save_scene
from ..schema import Material
from ..topology import fill_holes, split_components
from .checks import REPAIR_HINTS

DEFAULT_HEIGHTS = {"face": 0.25, "body": 1.72}


@dataclass
class RepairOutcome:
    scene_dir: Path
    applied: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def _largest_component(mesh: trimesh.Trimesh) -> tuple[trimesh.Trimesh, int]:
    parts = split_components(mesh)
    if len(parts) <= 1:
        return mesh, 0
    parts = sorted(parts, key=lambda m: float(m.area), reverse=True)
    if len(parts[0].faces) == len(mesh.faces):
        return mesh, 0
    return parts[0], len(parts) - 1


def _paint(mesh: trimesh.Trimesh, rgba: tuple[int, int, int, int] = (180, 180, 185, 255)) -> None:
    colors = np.tile(np.array(rgba, dtype=np.uint8), (len(mesh.vertices), 1))
    mesh.visual = trimesh.visual.ColorVisuals(mesh=mesh, vertex_colors=colors)


def apply_repairs(
    scene_dir: str | Path,
    actions: list[str],
    *,
    constraints: Constraints | None = None,
    profile_name: str = "general",
    out_dir: str | Path,
) -> RepairOutcome:
    """Apply a subset of ALLOWED_REPAIRS to every mesh in a scene.

    Returns a new scene directory; the input is never modified. Repairs that
    cannot help are reported as skipped instead of silently failing.
    """
    started = time.monotonic()
    constraints = constraints or Constraints()
    scene, meshes = load_scene(scene_dir)
    outcome = RepairOutcome(scene_dir=Path(out_dir))

    for action in actions:
        applied_here = False
        for node in scene.mesh_nodes():
            mesh = meshes.get(node.id)
            if mesh is None or len(mesh.faces) == 0:
                continue
            try:
                if action == "fill_holes":
                    before = bool(mesh.is_watertight)
                    mesh.merge_vertices()
                    filled, holes = fill_holes(mesh)
                    if holes:
                        meshes[node.id] = filled
                        mesh = filled
                    trimesh.repair.fix_winding(mesh)
                    trimesh.repair.fix_normals(mesh)
                    if not before and mesh.is_watertight:
                        applied_here = True
                        outcome.notes.append(f"{node.id}: filled {holes} hole loop(s); now watertight")
                    elif before:
                        applied_here = True
                    else:
                        outcome.notes.append(f"{node.id}: holes remain after fill_holes")
                elif action == "fix_normals":
                    trimesh.repair.fix_winding(mesh)
                    trimesh.repair.fix_normals(mesh)
                    applied_here = True
                elif action == "repair_non_manifold":
                    mesh.merge_vertices()
                    mesh.update_faces(mesh.unique_faces())
                    mesh.remove_unreferenced_vertices()
                    filled, holes = fill_holes(mesh)
                    if holes:
                        meshes[node.id] = filled
                        mesh = filled
                    trimesh.repair.fix_winding(mesh)
                    trimesh.repair.fix_normals(mesh)
                    applied_here = True
                elif action == "remove_floaters":
                    cleaned, removed = _largest_component(mesh)
                    if removed:
                        meshes[node.id] = cleaned
                        outcome.notes.append(f"{node.id}: removed {removed} floater shell(s)")
                    applied_here = True
                elif action == "normalize_scale":
                    if profile_name in {"face", "body"}:
                        all_pts = np.vstack([m.vertices for m in meshes.values() if len(m.vertices)])
                        height = float(all_pts[:, 1].max() - all_pts[:, 1].min())
                        target = constraints.target_height_m or DEFAULT_HEIGHTS.get(profile_name, 1.72)
                        if height > 1e-9:
                            factor = target / height
                            for other in meshes.values():
                                other.apply_scale(factor)
                            outcome.notes.append(f"scaled by {factor:.3f} to height {target:.2f} m")
                            applied_here = True
                    else:
                        outcome.notes.append("normalize_scale skipped: fixed dimensions are owned by CAD constraints")
                elif action == "center_origin":
                    all_pts = np.vstack([m.vertices for m in meshes.values() if len(m.vertices)])
                    center = all_pts.mean(axis=0)
                    low = all_pts.min(axis=0)
                    shift = np.array([-center[0], -low[1], -center[2]])
                    for other in meshes.values():
                        other.apply_translation(shift)
                    applied_here = True
                elif action == "decimate":
                    budget = constraints.max_triangles
                    total = sum(len(m.faces) for m in meshes.values())
                    if budget and total > budget:
                        ratio = max(0.05, min(0.95, budget / total))
                        for key, other in list(meshes.items()):
                            try:
                                simplified = other.simplify_quadric_decimation(percent=ratio)
                                if isinstance(simplified, trimesh.Trimesh) and len(simplified.faces):
                                    meshes[key] = simplified
                            except Exception as exc:  # optional dependency
                                outcome.notes.append(f"decimate skipped ({type(exc).__name__})")
                                break
                        applied_here = True
                    else:
                        outcome.notes.append("decimate skipped: no triangle budget exceeded")
                elif action == "assign_material":
                    material_id = "forge3d_default"
                    if material_id not in scene.materials:
                        scene.materials[material_id] = Material(
                            id=material_id, name="forge3d_default", base_color=[0.72, 0.72, 0.75, 1.0]
                        )
                    if material_id not in node.materials:
                        node.materials.append(material_id)
                    _paint(mesh)
                    applied_here = True
                else:
                    outcome.skipped.append(action)
                    break
            except Exception as exc:
                outcome.notes.append(f"{node.id}: {action} failed ({type(exc).__name__}: {exc})")

        if applied_here and action not in outcome.applied:
            outcome.applied.append(action)
        elif not applied_here and action not in outcome.skipped and action not in outcome.applied:
            outcome.skipped.append(action)

    scene.provenance.append(
        Provenance(
            backend="local-repair",
            license="Apache-2.0",
            runtime_s=time.monotonic() - started,
            params={"actions": actions, "profile": profile_name},
        )
    )
    scene.metadata.setdefault("repairs", []).append(actions)
    save_scene(scene, meshes, outcome.scene_dir)
    return outcome


def auto_actions(findings_codes: list[str], allowed: list[str] | None = None) -> list[str]:
    allowed = allowed or []
    actions: list[str] = []
    for code in findings_codes:
        action = REPAIR_HINTS.get(code)
        if action and (not allowed or action in allowed) and action not in actions:
            actions.append(action)
    return actions[:2]
