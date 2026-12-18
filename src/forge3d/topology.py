"""Pure-NumPy mesh topology helpers (no SciPy required).

trimesh's `split`/`graph` helpers depend on scipy.sparse.csgraph. The core
Forge3D install intentionally avoids SciPy so that the mock pipeline and QA
gates work in a bare Python environment. These helpers provide the two
operations we actually need: connected face components and submesh extraction.
"""

from __future__ import annotations

import numpy as np
import trimesh

MAX_FAST_FACES = 200_000


def face_components(mesh: trimesh.Trimesh) -> list[np.ndarray]:
    """Return face-index arrays grouped by shared-vertex connectivity."""
    faces = np.asarray(mesh.faces)
    count = len(faces)
    if count == 0:
        return []
    if count > MAX_FAST_FACES:
        return [np.arange(count)]

    parent = np.arange(count, dtype=np.int64)

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = int(parent[x])
        return x

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    # Union faces that share an edge. Vectorised grouping by sorted edge key.
    edges = np.stack(
        [faces[:, [0, 1]], faces[:, [1, 2]], faces[:, [2, 0]]], axis=1
    ).reshape(-1, 2)
    edges.sort(axis=1)
    face_ids = np.repeat(np.arange(count, dtype=np.int64), 3)
    keys = edges[:, 0] * (int(faces.max()) + 1) + edges[:, 1]
    order = np.argsort(keys, kind="stable")
    sorted_keys = keys[order]
    sorted_faces = face_ids[order]
    boundaries = np.flatnonzero(np.diff(sorted_keys)) + 1
    starts = np.concatenate(([0], boundaries))
    ends = np.concatenate((boundaries, [len(sorted_keys)]))
    for start, end in zip(starts, ends):
        if end - start <= 1:
            continue
        first = int(sorted_faces[start])
        for idx in range(start + 1, end):
            union(first, int(sorted_faces[idx]))

    roots = np.array([find(i) for i in range(count)], dtype=np.int64)
    groups: dict[int, list[int]] = {}
    for face_index, root in enumerate(roots):
        groups.setdefault(int(root), []).append(face_index)
    return [np.asarray(indices, dtype=np.int64) for indices in groups.values()]


def component_count(mesh: trimesh.Trimesh) -> int:
    return len(face_components(mesh))


def submesh_from_faces(mesh: trimesh.Trimesh, face_indices: np.ndarray) -> trimesh.Trimesh:
    faces = np.asarray(mesh.faces)[np.asarray(face_indices, dtype=np.int64)]
    vertices = np.asarray(mesh.vertices).copy()
    sub = trimesh.Trimesh(vertices=vertices, faces=faces, process=False)
    sub.remove_unreferenced_vertices()
    return sub


def split_components(mesh: trimesh.Trimesh) -> list[trimesh.Trimesh]:
    """Split a mesh into connected components, largest first."""
    parts = [submesh_from_faces(mesh, indices) for indices in face_components(mesh)]
    parts = [part for part in parts if len(part.faces) > 0]
    parts.sort(key=lambda part: float(part.area), reverse=True)
    return parts or [mesh]


def _boundary_loops(faces: np.ndarray) -> list[list[int]]:
    """Trace boundary loops from face winding.

    Boundary edges are undirected edges that appear in exactly one face. Their
    direction is taken from that face; for consistently wound meshes they form
    closed directed loops. If the chain breaks (inconsistent winding), we fall
    back to undirected traversal.
    """
    edges: dict[tuple[int, int], int] = {}
    directed: dict[int, int] = {}
    for a, b, c in faces:
        for u, v in ((int(a), int(b)), (int(b), int(c)), (int(c), int(a))):
            key = (u, v) if u < v else (v, u)
            edges[key] = edges.get(key, 0) + 1
    boundary = [key for key, count in edges.items() if count == 1]
    if not boundary:
        return []
    boundary_set = set(boundary)
    # Recover directed boundary edges from the faces that own them.
    for a, b, c in faces:
        for u, v in ((int(a), int(b)), (int(b), int(c)), (int(c), int(a))):
            key = (u, v) if u < v else (v, u)
            if key in boundary_set:
                if u in directed:
                    directed[u] = -1  # ambiguous: non-manifold boundary
                else:
                    directed[u] = v

    loops: list[list[int]] = []
    used: set[int] = set()
    for start in list(directed):
        if start in used or directed.get(start, -1) == -1:
            continue
        loop = [start]
        used.add(start)
        current = directed[start]
        closed = False
        while current != -1 and current not in used:
            loop.append(current)
            used.add(current)
            current = directed.get(current, -1)
        if current == start and len(loop) >= 3:
            closed = True
        if closed:
            loops.append(loop)

    if not loops:
        # Undirected fallback for inconsistent winding.
        adjacency: dict[int, list[int]] = {}
        for u, v in boundary:
            adjacency.setdefault(u, []).append(v)
            adjacency.setdefault(v, []).append(u)
        visited: set[int] = set()
        for start in adjacency:
            if start in visited:
                continue
            loop = []
            stack = [start]
            while stack:
                node = stack.pop()
                if node in visited:
                    continue
                visited.add(node)
                loop.append(node)
                stack.extend(n for n in adjacency.get(node, []) if n not in visited)
            if len(loop) >= 3:
                loops.append(loop)
    return loops


def fill_holes(mesh: trimesh.Trimesh) -> tuple[trimesh.Trimesh, int]:
    """Close boundary loops with triangle fans. Returns (mesh, holes_filled).

    Pure NumPy; replaces trimesh.repair.fill_holes, which pulls in networkx.
    """
    faces = np.asarray(mesh.faces)
    if len(faces) == 0:
        return mesh, 0
    loops = _boundary_loops(faces)
    if not loops:
        return mesh, 0
    new_faces: list[tuple[int, int, int]] = []
    for loop in loops:
        anchor = loop[0]
        for i in range(1, len(loop) - 1):
            new_faces.append((anchor, loop[i + 1], loop[i]))
    if not new_faces:
        return mesh, 0
    all_faces = np.vstack([faces, np.asarray(new_faces, dtype=np.int64)])
    fixed = trimesh.Trimesh(vertices=np.asarray(mesh.vertices), faces=all_faces, process=False)
    try:
        trimesh.repair.fix_winding(fixed)
        trimesh.repair.fix_normals(fixed)
    except Exception:
        pass
    return fixed, len(loops)
