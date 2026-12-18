"""Reference geometry metrics for the Forge3D benchmark protocol.

Pure NumPy/trimesh so the protocol can run anywhere. Distances are point-to-
surface (query points sampled on one mesh, exact distance to triangles of the
other). Faces beyond MAX_FACES are uniformly subsampled, which is an
approximation documented in docs/EVAL.md; for large-scale evaluation use GPU
implementations (PyTorch3D, KiUI) with the same metric definitions.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import trimesh

from ..scene import load_scene, world_transform

MAX_EVAL_FACES = 6000


def load_world_mesh(path: str | Path) -> trimesh.Trimesh:
    """Load a mesh or Scene bundle as one world-space Trimesh."""
    target = Path(path)
    if target.is_dir() and (target / "scene.json").exists():
        scene, meshes = load_scene(target)
        parts: list[trimesh.Trimesh] = []
        for node in scene.mesh_nodes():
            mesh = meshes.get(node.id)
            if mesh is None or len(mesh.faces) == 0:
                continue
            copy = mesh.copy()
            copy.apply_transform(world_transform(scene, node))
            parts.append(copy)
        if not parts:
            raise ValueError(f"scene has no mesh geometry: {target}")
        return trimesh.util.concatenate(parts)
    loaded = trimesh.load(str(target), force="mesh")
    if not isinstance(loaded, trimesh.Trimesh):
        raise ValueError(f"not a mesh: {target}")
    return loaded


def _sample(mesh: trimesh.Trimesh, count: int, seed: int = 0) -> tuple[np.ndarray, np.ndarray]:
    """Return (points, face_normals_per_sample)."""
    if len(mesh.faces) == 0:
        return np.zeros((0, 3)), np.zeros((0, 3))
    points, face_index = trimesh.sample.sample_surface(mesh, count, seed=seed)
    try:
        normals = mesh.face_normals[np.asarray(face_index, dtype=np.int64)]
    except Exception:
        normals = np.zeros_like(points)
    return np.asarray(points, dtype=np.float64), np.asarray(normals, dtype=np.float64)


def _triangle_array(mesh: trimesh.Trimesh) -> np.ndarray:
    triangles = np.asarray(mesh.triangles, dtype=np.float64)
    if len(triangles) > MAX_EVAL_FACES:
        step = int(np.ceil(len(triangles) / MAX_EVAL_FACES))
        triangles = triangles[::step]
    return triangles


def _segment_distance(p: np.ndarray, a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """p, a, b: (..., 3) broadcastable; returns squared distance (...,)."""
    ab = b - a
    ap = p - a
    denom = np.einsum("...i,...i->...", ab, ab)
    t = np.einsum("...i,...i->...", ap, ab) / np.maximum(denom, 1e-30)
    t = np.clip(t, 0.0, 1.0)
    closest = a + t[..., None] * ab
    diff = p - closest
    return np.einsum("...i,...i->...", diff, diff)


def _closest_on_triangles(
    p: np.ndarray, a: np.ndarray, b: np.ndarray, c: np.ndarray
) -> np.ndarray:
    """Squared distance from points p to triangles (a,b,c), all (N,3)."""
    ab = b - a
    ac = c - a
    normal = np.cross(ab, ac)
    n_sq = np.maximum(np.einsum("...i,...i->...", normal, normal), 1e-30)
    # Orthogonal projection onto the triangle plane.
    signed = np.einsum("...i,...i->...", a - p, normal) / n_sq
    projected = p + signed[..., None] * normal
    # Barycentric coordinates of the projected point.
    ap = projected - a
    d00 = np.einsum("...i,...i->...", ab, ab)
    d01 = np.einsum("...i,...i->...", ab, ac)
    d11 = np.einsum("...i,...i->...", ac, ac)
    d20 = np.einsum("...i,...i->...", ap, ab)
    d21 = np.einsum("...i,...i->...", ap, ac)
    denom = np.maximum(d00 * d11 - d01 * d01, 1e-30)
    v = (d11 * d20 - d01 * d21) / denom
    w = (d00 * d21 - d01 * d20) / denom
    inside = (v >= -1e-9) & (w >= -1e-9) & (v + w <= 1.0 + 1e-9)
    plane_diff = p - projected
    plane_d2 = np.einsum("...i,...i->...", plane_diff, plane_diff)
    edge_d2 = np.minimum(
        np.minimum(_segment_distance(p, a, b), _segment_distance(p, b, c)),
        _segment_distance(p, c, a),
    )
    return np.where(inside, np.minimum(plane_d2, edge_d2), edge_d2)


def _point_to_surface(
    points: np.ndarray, triangles: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """Exact (within face subsampling) distance to a triangle mesh.

    Returns (squared distances, nearest face index) per query point.
    """
    count = len(points)
    face_count = len(triangles)
    out_d2 = np.empty(count, dtype=np.float64)
    out_face = np.empty(count, dtype=np.int64)
    if count == 0 or face_count == 0:
        return np.full(count, np.inf), np.zeros(count, dtype=np.int64)
    chunk = int(max(1, min(256, 200_000 // max(1, face_count))))
    a = triangles[None, :, 0, :]
    b = triangles[None, :, 1, :]
    c = triangles[None, :, 2, :]
    for start in range(0, count, chunk):
        block = points[start : start + chunk]
        p = block[:, None, :]
        d2 = _closest_on_triangles(p, a, b, c)
        indices = d2.argmin(axis=1)
        out_face[start : start + chunk] = indices
        out_d2[start : start + chunk] = d2[np.arange(len(block)), indices]
    return out_d2, out_face


def _distances(points: np.ndarray, mesh: trimesh.Trimesh) -> tuple[np.ndarray, np.ndarray]:
    d2, faces = _point_to_surface(points, _triangle_array(mesh))
    return np.sqrt(np.maximum(d2, 0.0)), faces


def chamfer_distance(
    pred: trimesh.Trimesh, ref: trimesh.Trimesh, *, samples: int = 1200, seed: int = 0
) -> dict[str, float]:
    pred_points, _ = _sample(pred, samples, seed)
    ref_points, _ = _sample(ref, samples, seed + 1)
    if len(pred_points) == 0 or len(ref_points) == 0:
        return {"chamfer_m": float("inf"), "chamfer_sq_m": float("inf")}
    d_pred, _ = _distances(pred_points, ref)
    d_ref, _ = _distances(ref_points, pred)
    return {
        "chamfer_m": float((d_pred.mean() + d_ref.mean()) / 2.0),
        "chamfer_sq_m": float((np.square(d_pred).mean() + np.square(d_ref).mean()) / 2.0),
    }


def f_score(
    pred: trimesh.Trimesh,
    ref: trimesh.Trimesh,
    *,
    threshold_m: float = 0.02,
    samples: int = 1200,
    seed: int = 0,
) -> dict[str, float]:
    pred_points, _ = _sample(pred, samples, seed)
    ref_points, _ = _sample(ref, samples, seed + 1)
    if len(pred_points) == 0 or len(ref_points) == 0:
        return {"precision": 0.0, "recall": 0.0, "fscore": 0.0}
    d_pred, _ = _distances(pred_points, ref)
    d_ref, _ = _distances(ref_points, pred)
    precision = float((d_pred < threshold_m).mean())
    recall = float((d_ref < threshold_m).mean())
    f = 0.0 if precision + recall == 0 else 2 * precision * recall / (precision + recall)
    return {"precision": precision, "recall": recall, "fscore": float(f)}


def normal_consistency(
    pred: trimesh.Trimesh, ref: trimesh.Trimesh, *, samples: int = 1200, seed: int = 0
) -> float:
    pred_points, pred_normals = _sample(pred, samples, seed)
    if len(pred_points) == 0 or len(ref.faces) == 0:
        return 0.0
    _, nearest_face = _distances(pred_points, ref)
    ref_normals = np.asarray(ref.face_normals, dtype=np.float64)
    cosine = np.abs(np.einsum("ij,ij->i", pred_normals, ref_normals[nearest_face]))
    return float(np.clip(cosine, 0.0, 1.0).mean())


def bbox_iou(a: trimesh.Trimesh, b: trimesh.Trimesh) -> float:
    a_min, a_max = a.bounds
    b_min, b_max = b.bounds
    inter = np.maximum(0.0, np.minimum(a_max, b_max) - np.maximum(a_min, b_min))
    inter_vol = float(np.prod(inter))
    vol_a = float(np.prod(np.maximum(0.0, a_max - a_min)))
    vol_b = float(np.prod(np.maximum(0.0, b_max - b_min)))
    union = vol_a + vol_b - inter_vol
    return 0.0 if union <= 0 else inter_vol / union


def scale_error(pred: trimesh.Trimesh, ref: trimesh.Trimesh) -> dict[str, float]:
    pred_ext = np.asarray(pred.bounds[1] - pred.bounds[0], dtype=float)
    ref_ext = np.asarray(ref.bounds[1] - ref.bounds[0], dtype=float)
    if np.any(ref_ext <= 0):
        return {"scale_error": float("inf"), "height_ratio": float("nan")}
    rel = np.abs(pred_ext - ref_ext) / np.maximum(ref_ext, 1e-9)
    height_ratio = float(pred_ext[1] / ref_ext[1]) if ref_ext[1] > 0 else float("nan")
    return {"scale_error": float(rel.max()), "height_ratio": height_ratio}


def pair_metrics(
    pred_path: str | Path,
    ref_path: str | Path,
    *,
    f_threshold_m: float = 0.02,
    samples: int = 1200,
) -> dict[str, Any]:
    pred = load_world_mesh(pred_path)
    ref = load_world_mesh(ref_path)
    out: dict[str, Any] = {
        "watertight": bool(pred.is_watertight),
        "faces": int(len(pred.faces)),
        "bbox_iou": bbox_iou(pred, ref),
        **chamfer_distance(pred, ref, samples=samples),
        **f_score(pred, ref, threshold_m=f_threshold_m, samples=samples),
        "normal_consistency": normal_consistency(pred, ref, samples=samples),
        **scale_error(pred, ref),
    }
    return out
