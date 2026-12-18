"""Deterministic geometric QA.

Every check is a pure function of geometry + constraints. The VLM critic is a
separate, optional layer (planner.critic); it never replaces these numbers.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import trimesh

from ..scene import load_scene, world_transform
from ..schema import (
    Constraints,
    QACheck,
    QAFinding,
    QAReport,
    Scene,
    UpAxis,
)

REPAIR_HINTS = {
    "not_watertight": "fill_holes",
    "non_manifold": "repair_non_manifold",
    "inconsistent_winding": "fix_normals",
    "degenerate_faces": "fix_normals",
    "floaters": "remove_floaters",
    "scale_out_of_range": "normalize_scale",
    "off_center": "center_origin",
    "too_many_triangles": "decimate",
    "no_materials": "assign_material",
}


def _load(path: str | Path) -> tuple[Scene, dict[str, trimesh.Trimesh]]:
    target = Path(path)
    if target.is_dir() and (target / "scene.json").exists():
        return load_scene(target)
    loaded = trimesh.load(str(target), force="mesh")
    if not isinstance(loaded, trimesh.Trimesh):
        raise ValueError(f"cannot evaluate non-mesh path: {target}")
    from ..schema import Node

    scene = Scene(metadata={"qa_input": str(target)})
    scene.nodes.append(Node(id="asset", type="mesh", semantic="asset"))
    return scene, {"asset": loaded}


def _world_vertices(scene: Scene, node, mesh: trimesh.Trimesh) -> np.ndarray:
    return trimesh.transform_points(mesh.vertices, world_transform(scene, node))


def _shell_count(mesh: trimesh.Trimesh) -> int:
    if len(mesh.faces) > 200_000:
        # Splitting a huge non-watertight mesh is too expensive for a gate.
        return 1 if mesh.is_watertight else 2
    try:
        from ..topology import component_count

        return component_count(mesh)
    except Exception:
        return 1


def _clamp(value: float) -> float:
    return max(0.0, min(1.0, float(value)))


def evaluate_scene(
    path: str | Path,
    *,
    profile_name: str,
    profile: dict[str, Any],
    constraints: Constraints | None = None,
    has_step: bool = False,
    extra_metadata: dict[str, Any] | None = None,
) -> QAReport:
    constraints = constraints or Constraints()
    scene, meshes = _load(path)
    weights: dict[str, float] = {k: float(v) for k, v in (profile.get("weights") or {"integrity": 1.0}).items()}
    critical: set[str] = set(profile.get("critical") or [])
    threshold = float(profile.get("threshold", 0.7))
    priors: dict[str, Any] = profile.get("priors") or {}

    checks: dict[str, QACheck] = {}
    findings: list[QAFinding] = []

    mesh_nodes = [node for node in scene.mesh_nodes() if node.id in meshes]
    total_faces = sum(len(meshes[n.id].faces) for n in mesh_nodes)
    total_vertices = sum(len(meshes[n.id].vertices) for n in mesh_nodes)

    # ---- integrity -------------------------------------------------------
    watertight_nodes = 0
    winding_nodes = 0
    degenerate_faces = 0
    shell_counts: dict[str, int] = {}
    empty_nodes = 0
    affected: list[str] = []
    for node in mesh_nodes:
        mesh = meshes[node.id]
        if len(mesh.faces) == 0:
            empty_nodes += 1
            continue
        wt = bool(mesh.is_watertight)
        wc = bool(mesh.is_winding_consistent)
        watertight_nodes += int(wt)
        winding_nodes += int(wc)
        try:
            deg = int((mesh.area_faces < 1e-12).sum())
        except Exception:
            deg = 0
        degenerate_faces += deg
        shell_counts[node.id] = _shell_count(mesh)
        if not wt:
            affected.append(node.id)

    node_total = max(1, len(mesh_nodes))
    integrity_value = (
        0.55 * (watertight_nodes / node_total)
        + 0.30 * (winding_nodes / node_total)
        + 0.15 * (1.0 - min(1.0, degenerate_faces / max(1, total_faces)))
    )
    if empty_nodes:
        integrity_value *= max(0.0, 1.0 - empty_nodes / node_total)
    integrity_required = bool(constraints.watertight)
    watertight_ok = (watertight_nodes == len(mesh_nodes)) if integrity_required else True
    integrity_passed = bool(watertight_ok and winding_nodes == len(mesh_nodes) and degenerate_faces == 0 and empty_nodes == 0)
    integrity_score = 1.0 if integrity_passed else _clamp(integrity_value)

    if empty_nodes:
        findings.append(QAFinding(code="empty_mesh", severity="critical", message=f"{empty_nodes} mesh node(s) have zero faces", suggestion="regenerate with a real backend"))
    if not watertight_ok:
        findings.append(
            QAFinding(
                code="not_watertight",
                severity="critical" if integrity_required else "warn",
                message=f"{len(mesh_nodes) - watertight_nodes}/{len(mesh_nodes)} mesh node(s) are not watertight: {', '.join(affected[:5])}",
                node=affected[0] if affected else "",
                suggestion="fill holes, weld duplicate vertices, remove non-manifold edges",
            )
        )
    if winding_nodes != len(mesh_nodes):
        findings.append(QAFinding(code="inconsistent_winding", severity="error", message="some meshes have inconsistent face winding", suggestion="run fix_normals / repair"))
    if degenerate_faces:
        findings.append(QAFinding(code="degenerate_faces", severity="warn", message=f"{degenerate_faces} degenerate (zero-area) faces", suggestion="merge vertices / remove degenerate faces"))

    checks["integrity"] = QACheck(
        name="integrity",
        score=round(integrity_score, 4),
        passed=integrity_passed,
        weight=weights.get("integrity", 0.0),
        detail=f"watertight={watertight_nodes}/{len(mesh_nodes)}, winding={winding_nodes}/{len(mesh_nodes)}, degenerate={degenerate_faces}",
        metrics={"watertight_nodes": watertight_nodes, "nodes": len(mesh_nodes), "degenerate_faces": degenerate_faces},
    )

    # ---- geometric extents ----------------------------------------------
    up_index = 1 if scene.up_axis is UpAxis.Y else 2
    all_points: list[np.ndarray] = []
    for node in mesh_nodes:
        all_points.append(_world_vertices(scene, node, meshes[node.id]))
    if all_points:
        stacked = np.vstack(all_points)
        gmin = stacked.min(axis=0)
        gmax = stacked.max(axis=0)
        extents = gmax - gmin
        height = float(extents[up_index])
    else:
        gmin = gmax = np.zeros(3)
        extents = np.zeros(3)
        height = 0.0

    # ---- scale ------------------------------------------------------------
    scale_findings: list[QAFinding] = []
    scale_score = 1.0
    scale_target: tuple[str, float] | None = None
    height_range = priors.get("height_m")
    hmin, hmax = (float(height_range[0]), float(height_range[1])) if height_range and len(height_range) == 2 else (None, None)

    if profile_name == "hard_surface" and constraints.dimensions_mm:
        expected = sorted(v / 1000.0 for v in constraints.dimensions_mm.values())
        actual = sorted(float(v) for v in extents)
        if len(expected) == len(actual) and len(expected) >= 2:
            parts: list[float] = []
            tol = (constraints.tolerance_mm or 0.5) / 1000.0
            for exp, act in zip(expected, actual):
                allowed = max(tol, 0.005 * exp, 0.0002)
                parts.append(abs(act - exp) / allowed)
            worst = max(parts)
            scale_score = 1.0 if worst <= 1.0 else _clamp(1.0 / worst)
            scale_target = ("dimensions", worst)
            if worst > 1.0:
                scale_findings.append(
                    QAFinding(
                        code="scale_out_of_range",
                        severity="critical",
                        message=f"bounding box {actual} m does not match expected {expected} m (worst {worst:.2f}x tolerance)",
                        suggestion="re-run CAD with exact dimensions from constraints",
                    )
                )
    elif hmin is not None and hmax is not None:
        scale_target = ("height", height)
        if height <= 0:
            scale_score = 0.0
            scale_findings.append(QAFinding(code="scale_out_of_range", severity="critical", message="asset has zero height", suggestion="regenerate geometry"))
        elif height < hmin or height > hmax:
            reference = constraints.target_height_m or (hmin + hmax) / 2.0
            error = abs(height - reference) / reference
            scale_score = _clamp(1.0 - min(1.0, error / 0.5))
            scale_findings.append(
                QAFinding(
                    code="scale_out_of_range",
                    severity="critical",
                    message=f"height {height:.3f} m outside [{hmin:.2f}, {hmax:.2f}] m",
                    suggestion="normalize scale to the semantic prior or target_height_m",
                )
            )
    elif constraints.target_height_m and height > 0:
        error = abs(height - constraints.target_height_m) / constraints.target_height_m
        scale_score = _clamp(1.0 - min(1.0, error / 0.25))
        scale_target = ("height", height)
        if error > 0.1:
            scale_findings.append(
                QAFinding(
                    code="scale_out_of_range",
                    severity="critical",
                    message=f"height {height:.3f} m differs from target {constraints.target_height_m:.3f} m",
                    suggestion="normalize_scale",
                )
            )

    scale_passed = not any(f.severity in {"critical", "error"} for f in scale_findings)
    findings.extend(scale_findings)
    checks["scale"] = QACheck(
        name="scale",
        score=round(scale_score, 4),
        passed=scale_passed,
        weight=weights.get("scale", 0.0),
        detail=f"height={height:.4f}m extents={[round(float(v), 4) for v in extents]}",
        metrics={"height_m": round(height, 5), "extents_m": [round(float(v), 5) for v in extents]},
    )

    # ---- symmetry (face/body) ----------------------------------------------
    if "symmetry" in weights:
        sym_score = 1.0
        largest = max(mesh_nodes, key=lambda n: len(meshes[n.id].vertices), default=None)
        if largest is not None and height > 0:
            points = _world_vertices(scene, largest, meshes[largest.id])
            if len(points) > 500:
                idx = np.linspace(0, len(points) - 1, 500).astype(int)
                points = points[idx]
            mirrored = points.copy()
            mirrored[:, 0] = -mirrored[:, 0]
            # nearest neighbour distance mirrored -> original
            diff = mirrored[:, None, :] - points[None, :, :]
            nearest = np.sqrt((diff**2).sum(axis=2)).min(axis=1)
            mean_rel = float(nearest.mean() / max(height, 1e-9))
            sym_score = _clamp(1.0 - mean_rel / 0.04)
            if sym_score < 0.8:
                findings.append(QAFinding(code="asymmetry", severity="warn", message=f"symmetry error {mean_rel:.3f} of height", suggestion="mirror/retarget the left-right axis or repair the asymmetric side"))
        checks["symmetry"] = QACheck(
            name="symmetry",
            score=round(sym_score, 4),
            passed=sym_score >= 0.7,
            weight=weights.get("symmetry", 0.0),
            detail="mirror-X nearest-neighbour distance normalized by height",
        )

    # ---- rig ----------------------------------------------------------------
    if "rig" in weights:
        rigs = [(node, node.rig) for node in scene.nodes if node.rig is not None and node.rig.kind.value != "none"]
        rig_score = 0.0
        rig_detail = "no rig"
        if rigs:
            rig_node, rig = max(rigs, key=lambda item: len(item[1].joints) + len(item[1].blendshapes))
            if profile_name == "face":
                count = len(rig.blendshapes)
                rig_score = 1.0 if count >= 40 else _clamp(count / 40.0)
                rig_detail = f"blendshapes={count}, joints={len(rig.joints)}, kind={rig.kind.value}"
            else:
                count = len(rig.joints)
                rig_score = 1.0 if count >= 15 else _clamp(count / 15.0)
                rig_detail = f"joints={count}, kind={rig.kind.value}"
        if rig_score < 0.6:
            findings.append(QAFinding(code="missing_rig", severity="warn", message=f"rig weak or missing ({rig_detail})", suggestion="run the rig stage (ARKit blendshapes for face, humanoid skeleton for body)"))
        checks["rig"] = QACheck(
            name="rig", score=round(rig_score, 4), passed=rig_score >= 0.6, weight=weights.get("rig", 0.0), detail=rig_detail
        )

    # ---- materials -----------------------------------------------------------
    if "materials" in weights:
        has_material = bool(scene.materials) or any(
            node.materials for node in mesh_nodes
        )
        pbr_ok = True
        if constraints.pbr and scene.materials:
            pbr_ok = any(
                (m.metallic > 0 or m.roughness > 0 or bool(m.textures)) for m in scene.materials.values()
            )
        elif constraints.pbr and not scene.materials:
            pbr_ok = False
        mat_score = (0.7 if has_material else 0.0) + (0.3 if pbr_ok else 0.0)
        if mat_score < 0.9:
            findings.append(QAFinding(code="no_materials", severity="warn", message="materials/PBR data missing or incomplete", suggestion="run texture stage or assign_material"))
        checks["materials"] = QACheck(
            name="materials", score=round(mat_score, 4), passed=mat_score >= 0.6, weight=weights.get("materials", 0.0), detail=f"materials={len(scene.materials)}, pbr_ok={pbr_ok}"
        )

    # ---- triangles -------------------------------------------------------------
    if "triangles" in weights:
        tri_score = 1.0
        if constraints.max_triangles and total_faces > constraints.max_triangles:
            tri_score = _clamp(1.0 - (total_faces - constraints.max_triangles) / max(1, constraints.max_triangles))
            findings.append(QAFinding(code="too_many_triangles", severity="warn", message=f"{total_faces} faces exceed budget {constraints.max_triangles}", suggestion="decimate to the triangle budget"))
        checks["triangles"] = QACheck(
            name="triangles", score=round(tri_score, 4), passed=tri_score >= 0.5, weight=weights.get("triangles", 0.0), detail=f"faces={total_faces}, vertices={total_vertices}, budget={constraints.max_triangles}"
        )

    # ---- components -------------------------------------------------------------
    if "components" in weights:
        if profile_name == "scene":
            comp_score = 1.0 if len(mesh_nodes) >= 2 else 0.4
            if comp_score < 0.8:
                findings.append(QAFinding(code="missing_parts", severity="warn", message=f"scene has only {len(mesh_nodes)} mesh node(s)", suggestion="segment into parts and assemble"))
            detail = f"mesh_nodes={len(mesh_nodes)}"
        else:
            floaters = [nid for nid, count in shell_counts.items() if count > 1]
            comp_score = _clamp(1.0 - len(floaters) / max(1, len(mesh_nodes)))
            if floaters:
                findings.append(QAFinding(code="floaters", severity="warn", message=f"extra disconnected shells in: {', '.join(floaters[:5])}", suggestion="remove floaters / keep the largest connected component"))
            detail = f"single_shell_nodes={len(mesh_nodes) - len(floaters)}/{len(mesh_nodes)}"
        checks["components"] = QACheck(
            name="components", score=round(comp_score, 4), passed=comp_score >= 0.6, weight=weights.get("components", 0.0), detail=detail
        )

    # ---- hard-surface ---------------------------------------------------------------
    if "hard_surface" in weights:
        hs_score = 0.0
        if has_step:
            hs_score += 0.6
        else:
            findings.append(
                QAFinding(
                    code="missing_step",
                    severity="warn",
                    message="no STEP/B-rep artifact; only tessellated geometry is available",
                    suggestion="use the cadquery backend for exact parametric output",
                )
            )
        # Dimensions matching is already scored under `scale`; reuse result here.
        if scale_passed:
            hs_score += 0.4
        else:
            findings.append(QAFinding(code="hard_surface_mismatch", severity="error", message="dimensions do not match CAD constraints", suggestion="regenerate CAD from exact constraints"))
        checks["hard_surface"] = QACheck(
            name="hard_surface",
            score=round(_clamp(hs_score), 4),
            passed=bool(has_step and scale_passed),
            weight=weights.get("hard_surface", 0.0),
            detail=f"has_step={has_step}, dims_ok={scale_passed}",
        )

    # ---- aggregate -------------------------------------------------------------------
    weighted_sum = 0.0
    weight_total = 0.0
    for name, check in checks.items():
        w = float(weights.get(name, 0.0))
        check.weight = w
        weighted_sum += w * check.score
        weight_total += w
    score = weighted_sum / weight_total if weight_total > 0 else 0.0

    critical_failed = [
        name
        for name in critical
        if name in checks
        and not checks[name].passed
        and (name != "hard_surface" or "step" in constraints.exports or "stp" in constraints.exports)
    ]
    passed = bool(score >= threshold and not critical_failed)

    suggestions: list[str] = []
    for finding in findings:
        hint = REPAIR_HINTS.get(finding.code)
        if hint and hint not in suggestions:
            suggestions.append(hint)

    report = QAReport(
        profile=profile_name,
        score=round(score, 4),
        passed=passed,
        threshold=threshold,
        checks=list(checks.values()),
        findings=findings,
        metrics={
            "height_m": round(height, 5),
            "extents_m": [round(float(v), 5) for v in extents],
            "total_faces": total_faces,
            "total_vertices": total_vertices,
            "mesh_nodes": len(mesh_nodes),
            "watertight_nodes": watertight_nodes,
            "winding_consistent_nodes": winding_nodes,
            "bounds_min": [round(float(v), 5) for v in gmin],
            "bounds_max": [round(float(v), 5) for v in gmax],
            **(extra_metadata or {}),
        },
        suggested_repairs=suggestions,
    )
    return report
