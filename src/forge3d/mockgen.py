"""Deterministic procedural geometry for the mock backend.

The mock is not a toy afterthought: it is the reference implementation of the
Scene IR and exercises the full pipeline (route -> compile -> execute -> QA)
on CPU with zero credentials. Real backends replace the geometry, not the
contracts.
"""

from __future__ import annotations

import math
import numpy as np
import trimesh
from trimesh.transformations import rotation_matrix

from .schema import (
    Constraints,
    Intent,
    Joint,
    Material,
    Node,
    Provenance,
    Rig,
    RigKind,
    Scene,
    TaskKind,
    Units,
    UpAxis,
)

ARKIT_BLENDSHAPES = [
    "browDownLeft", "browDownRight", "browInnerUp", "browOuterUpLeft", "browOuterUpRight",
    "cheekPuff", "cheekSquintLeft", "cheekSquintRight", "eyeBlinkLeft", "eyeBlinkRight",
    "eyeLookDownLeft", "eyeLookDownRight", "eyeLookInLeft", "eyeLookInRight",
    "eyeLookOutLeft", "eyeLookOutRight", "eyeLookUpLeft", "eyeLookUpRight",
    "eyeSquintLeft", "eyeSquintRight", "eyeWideLeft", "eyeWideRight", "jawForward",
    "jawLeft", "jawOpen", "jawRight", "mouthClose", "mouthDimpleLeft", "mouthDimpleRight",
    "mouthFrownLeft", "mouthFrownRight", "mouthFunnel", "mouthLeft", "mouthLowerDownLeft",
    "mouthLowerDownRight", "mouthPressLeft", "mouthPressRight", "mouthPucker", "mouthRight",
    "mouthRollLower", "mouthRollUpper", "mouthShrugLower", "mouthShrugUpper",
    "mouthSmileLeft", "mouthSmileRight", "mouthStretchLeft", "mouthStretchRight",
    "mouthUpperUpLeft", "mouthUpperUpRight", "noseSneerLeft", "noseSneerRight", "tongueOut",
]

MATERIALS: dict[str, tuple[tuple[float, float, float, float], float, float]] = {
    "skin": ((0.85, 0.66, 0.52, 1.0), 0.0, 0.55),
    "eye": ((0.08, 0.08, 0.10, 1.0), 0.0, 0.2),
    "cloth": ((0.20, 0.35, 0.60, 1.0), 0.0, 0.7),
    "hair": ((0.15, 0.10, 0.08, 1.0), 0.0, 0.6),
    "aluminum": ((0.72, 0.75, 0.78, 1.0), 0.9, 0.3),
    "ceramic": ((0.90, 0.88, 0.84, 1.0), 0.0, 0.25),
    "wood": ((0.55, 0.35, 0.20, 1.0), 0.0, 0.65),
}


# ---------------------------------------------------------------------------
# Low-level helpers
# ---------------------------------------------------------------------------


def _rotate_x(mesh: trimesh.Trimesh, degrees: float) -> trimesh.Trimesh:
    mesh.apply_transform(rotation_matrix(math.radians(degrees), [1.0, 0.0, 0.0]))
    return mesh


def _y_up(mesh: trimesh.Trimesh) -> trimesh.Trimesh:
    """Rotate a Z-up primitive so +Z becomes +Y."""
    return _rotate_x(mesh, -90.0)


def _capsule(height: float, radius: float) -> trimesh.Trimesh:
    """Capsule whose *total* extent along Y equals `height`."""
    try:
        cylinder_height = max(0.002, height - 2.0 * radius)
        mesh = trimesh.creation.capsule(height=cylinder_height, radius=radius, count=[16, 16])
    except Exception:
        mesh = trimesh.creation.cylinder(radius=radius, height=height, sections=24)
    return _y_up(mesh)


def _sphere(radius: float, subdiv: int = 3) -> trimesh.Trimesh:
    return trimesh.creation.icosphere(subdivisions=subdiv, radius=radius)


def _paint(mesh: trimesh.Trimesh, material: str) -> trimesh.Trimesh:
    rgba = MATERIALS[material][0]
    # Vertex colours (not face colours) keep GLB export free of scipy.sparse.
    colors = np.tile(np.array(rgba, dtype=np.uint8), (len(mesh.vertices), 1))
    mesh.visual = trimesh.visual.ColorVisuals(mesh=mesh, vertex_colors=colors)
    return mesh


def _boolean(op: str, meshes: list[trimesh.Trimesh]) -> trimesh.Trimesh | None:
    try:
        func = getattr(trimesh.boolean, op)
        result = func(meshes, engine="manifold")
        if isinstance(result, trimesh.Trimesh) and len(result.faces) > 0:
            return result
    except Exception:
        return None
    return None


def _add_material(scene: Scene, material_id: str) -> None:
    if material_id in scene.materials:
        return
    rgba, metallic, roughness = MATERIALS[material_id]
    scene.materials[material_id] = Material(
        id=material_id,
        name=material_id,
        base_color=list(rgba),
        metallic=metallic,
        roughness=roughness,
        alpha=rgba[3],
    )


def _node(
    scene: Scene,
    meshes: dict[str, trimesh.Trimesh],
    node_id: str,
    mesh: trimesh.Trimesh,
    *,
    semantic: str,
    material: str,
    parent: str | None = None,
) -> Node:
    _add_material(scene, material)
    node = Node(
        id=node_id,
        name=node_id,
        type="mesh",
        parent=parent,
        materials=[material],
        semantic=semantic,
    )
    _paint(mesh, material)
    meshes[node_id] = mesh
    scene.nodes.append(node)
    return node


# ---------------------------------------------------------------------------
# Face
# ---------------------------------------------------------------------------


def build_face(constraints: Constraints) -> tuple[Scene, dict[str, trimesh.Trimesh]]:
    scene = Scene(units=Units.M, up_axis=UpAxis.Y, metadata={"mock": True, "kind": "face"})
    meshes: dict[str, trimesh.Trimesh] = {}

    head = _sphere(1.0, subdiv=4)
    head.apply_scale([0.092, 0.115, 0.100])
    head.apply_translation([0.0, 0.155, 0.0])
    _node(scene, meshes, "head", head, semantic="head", material="skin", parent="neck")

    neck = _capsule(0.10, 0.045)
    neck.apply_translation([0.0, 0.05, 0.0])
    _node(scene, meshes, "neck", neck, semantic="neck", material="skin")

    nose = _sphere(1.0, subdiv=2)
    nose.apply_scale([0.017, 0.027, 0.030])
    nose.apply_translation([0.0, 0.145, 0.102])
    _node(scene, meshes, "nose", nose, semantic="nose", material="skin", parent="head")

    for side, x in (("l", -0.034), ("r", 0.034)):
        eye = _sphere(0.0115, subdiv=2)
        eye.apply_translation([x, 0.182, 0.089])
        _node(scene, meshes, f"eye_{side}", eye, semantic=f"eye_{side}", material="eye", parent="head")

    for side, x in (("l", -0.092), ("r", 0.092)):
        ear = _sphere(1.0, subdiv=2)
        ear.apply_scale([0.014, 0.032, 0.020])
        ear.apply_translation([x, 0.16, 0.0])
        _node(scene, meshes, f"ear_{side}", ear, semantic=f"ear_{side}", material="skin", parent="head")

    rig = Rig(
        kind=RigKind.ARKIT,
        joints=[
            Joint(name="neck", parent=None, position=[0.0, 0.05, 0.0]),
            Joint(name="head", parent="neck", position=[0.0, 0.155, 0.0]),
        ],
        blendshapes=list(ARKIT_BLENDSHAPES),
        metadata={"scheme": "arkit", "blendshape_count": len(ARKIT_BLENDSHAPES)},
    )
    head_node = scene.find("head")
    assert head_node is not None
    head_node.rig = rig
    scene.metadata["rig"] = "arkit"
    return scene, meshes


# ---------------------------------------------------------------------------
# Body
# ---------------------------------------------------------------------------


def build_body(constraints: Constraints) -> tuple[Scene, dict[str, trimesh.Trimesh]]:
    scene = Scene(units=Units.M, up_axis=UpAxis.Y, metadata={"mock": True, "kind": "body"})
    meshes: dict[str, trimesh.Trimesh] = {}

    torso = _capsule(0.44, 0.16)
    torso.apply_scale([1.18, 1.0, 0.72])
    torso.apply_translation([0.0, 1.24, 0.0])
    _node(scene, meshes, "torso", torso, semantic="torso", material="cloth")

    pelvis = _capsule(0.34, 0.15)
    pelvis.apply_scale([1.15, 1.0, 0.78])
    pelvis.apply_translation([0.0, 0.96, 0.0])
    _node(scene, meshes, "pelvis", pelvis, semantic="pelvis", material="cloth")

    neck = _capsule(0.12, 0.048)
    neck.apply_translation([0.0, 1.51, 0.0])
    _node(scene, meshes, "neck", neck, semantic="neck", material="skin")

    head = _sphere(0.10, subdiv=3)
    head.apply_translation([0.0, 1.63, 0.0])
    _node(scene, meshes, "head", head, semantic="head", material="skin")

    for side, sign in (("l", -1.0), ("r", 1.0)):
        arm = _capsule(0.56, 0.052)
        arm.apply_translation([sign * 0.31, 1.13, 0.0])
        _node(scene, meshes, f"arm_{side}", arm, semantic=f"arm_{side}", material="skin")

        hand = _sphere(0.055, subdiv=2)
        hand.apply_translation([sign * 0.31, 0.81, 0.0])
        _node(scene, meshes, f"hand_{side}", hand, semantic=f"hand_{side}", material="skin")

        leg = _capsule(0.80, 0.075)
        leg.apply_translation([sign * 0.095, 0.48, 0.0])
        _node(scene, meshes, f"leg_{side}", leg, semantic=f"leg_{side}", material="cloth")

        foot = trimesh.creation.box(extents=[0.10, 0.06, 0.24])
        foot.apply_translation([sign * 0.095, 0.03, 0.06])
        _node(scene, meshes, f"foot_{side}", foot, semantic=f"foot_{side}", material="skin")

    joints = [
        Joint(name="pelvis", position=[0.0, 0.98, 0.0]),
        Joint(name="spine1", parent="pelvis", position=[0.0, 1.10, 0.0]),
        Joint(name="spine2", parent="spine1", position=[0.0, 1.24, 0.0]),
        Joint(name="spine3", parent="spine2", position=[0.0, 1.38, 0.0]),
        Joint(name="neck", parent="spine3", position=[0.0, 1.51, 0.0]),
        Joint(name="head", parent="neck", position=[0.0, 1.63, 0.0]),
    ]
    for side, sign in (("l", -1.0), ("r", 1.0)):
        joints.extend(
            [
                Joint(name=f"collar_{side}", parent="spine3", position=[sign * 0.10, 1.42, 0.0]),
                Joint(name=f"shoulder_{side}", parent=f"collar_{side}", position=[sign * 0.28, 1.40, 0.0]),
                Joint(name=f"elbow_{side}", parent=f"shoulder_{side}", position=[sign * 0.31, 1.12, 0.0]),
                Joint(name=f"wrist_{side}", parent=f"elbow_{side}", position=[sign * 0.31, 0.84, 0.0]),
                Joint(name=f"hip_{side}", parent="pelvis", position=[sign * 0.095, 0.94, 0.0]),
                Joint(name=f"knee_{side}", parent=f"hip_{side}", position=[sign * 0.095, 0.50, 0.0]),
                Joint(name=f"ankle_{side}", parent=f"knee_{side}", position=[sign * 0.095, 0.08, 0.0]),
            ]
        )

    rig = Rig(kind=RigKind.SMPLX, joints=joints, metadata={"scheme": "smplx-like", "mock": True})
    pelvis_node = scene.find("pelvis")
    assert pelvis_node is not None
    pelvis_node.rig = rig
    scene.metadata["rig"] = "smplx"
    return scene, meshes


# ---------------------------------------------------------------------------
# Hard surface
# ---------------------------------------------------------------------------


def _dimensions_m(constraints: Constraints) -> tuple[float, float, float]:
    dims = constraints.dimensions_mm
    width_mm = float(dims.get("width") or dims.get("length") or 80.0)
    if "depth" in dims and "height" in dims:
        plate_h_mm = float(dims["depth"])
        thickness_mm = float(dims.get("thickness") or dims["height"])
    elif "height" in dims:
        plate_h_mm = float(dims["height"])
        thickness_mm = float(dims.get("thickness") or 6.0)
    else:
        plate_h_mm = float(dims.get("depth") or dims.get("thickness") or 40.0)
        thickness_mm = 6.0
    return width_mm / 1000.0, plate_h_mm / 1000.0, thickness_mm / 1000.0


def build_hard_surface(constraints: Constraints) -> tuple[Scene, dict[str, trimesh.Trimesh]]:
    scene = Scene(units=Units.M, up_axis=UpAxis.Y, metadata={"mock": True, "kind": "hard_surface"})
    meshes: dict[str, trimesh.Trimesh] = {}
    width, plate_h, thickness = _dimensions_m(constraints)

    plate = trimesh.creation.box(extents=[width, plate_h, thickness])
    plate.apply_translation([0.0, plate_h / 2.0, 0.0])

    hole_r = max(0.0015, min(width, plate_h) * 0.085)
    inset = max(hole_r * 2.2, min(width, plate_h) * 0.18)
    holes: list[trimesh.Trimesh] = []
    for sx in (-1.0, 1.0):
        for sy in (-1.0, 1.0):
            hole = trimesh.creation.cylinder(radius=hole_r, height=thickness * 3.0, sections=32)
            hole.apply_translation([sx * (width / 2.0 - inset), plate_h / 2.0 + sy * (plate_h / 2.0 - inset), 0.0])
            holes.append(hole)

    result = _boolean("difference", [plate, *holes]) or plate

    _node(scene, meshes, "part", result, semantic="part", material="aluminum")
    scene.metadata.update(
        {
            "dimensions_m": [width, plate_h, thickness],
            "hole_count": len(holes),
            "hole_radius_m": hole_r,
        }
    )
    return scene, meshes


# ---------------------------------------------------------------------------
# General object
# ---------------------------------------------------------------------------


def _mug() -> trimesh.Trimesh:
    outer = trimesh.creation.cylinder(radius=0.040, height=0.090, sections=48)
    outer.apply_translation([0.0, 0.0, 0.045])
    inner = trimesh.creation.cylinder(radius=0.0335, height=0.058, sections=48)
    inner.apply_translation([0.0, 0.0, 0.049])
    cup = _boolean("difference", [outer, inner]) or outer

    handle = trimesh.creation.torus(major_radius=0.028, minor_radius=0.008, major_sections=32, minor_sections=16)
    handle.apply_transform(rotation_matrix(math.radians(90.0), [1.0, 0.0, 0.0]))
    handle.apply_translation([0.052, 0.0, 0.047])
    merged = _boolean("union", [cup, handle])
    result = merged if merged is not None else cup
    return _y_up(result)


def build_general_object(constraints: Constraints) -> tuple[Scene, dict[str, trimesh.Trimesh]]:
    scene = Scene(units=Units.M, up_axis=UpAxis.Y, metadata={"mock": True, "kind": "general_object"})
    meshes: dict[str, trimesh.Trimesh] = {}
    mug = _mug()
    _node(scene, meshes, "object", mug, semantic="object", material="ceramic")
    scene.metadata.update({"mock_object": "mug", "height_m": float(mug.bounds[1][1] - mug.bounds[0][1])})
    return scene, meshes


# ---------------------------------------------------------------------------
# Scene / assembly
# ---------------------------------------------------------------------------


def build_scene(constraints: Constraints) -> tuple[Scene, dict[str, trimesh.Trimesh]]:
    scene = Scene(units=Units.M, up_axis=UpAxis.Y, metadata={"mock": True, "kind": "scene"})
    meshes: dict[str, trimesh.Trimesh] = {}

    top = trimesh.creation.box(extents=[1.20, 0.04, 0.70])
    top.apply_translation([0.0, 0.72, 0.0])
    _node(scene, meshes, "table_top", top, semantic="table_top", material="wood")

    for index, (sx, sz) in enumerate([(-1, -1), (1, -1), (-1, 1), (1, 1)], start=1):
        leg = trimesh.creation.cylinder(radius=0.03, height=0.70, sections=24)
        leg.apply_translation([sx * 0.52, 0.35, sz * 0.27])
        _node(scene, meshes, f"leg_{index}", leg, semantic="table_leg", material="wood")

    mug = _mug()
    mug.apply_translation([0.22, 0.74, 0.10])
    _node(scene, meshes, "prop_mug", mug, semantic="prop", material="ceramic")

    scene.metadata["parts"] = len(scene.nodes)
    return scene, meshes


BUILDERS = {
    TaskKind.FACE: build_face,
    TaskKind.BODY: build_body,
    TaskKind.HARD_SURFACE: build_hard_surface,
    TaskKind.GENERAL_OBJECT: build_general_object,
    TaskKind.SCENE: build_scene,
}


def build_mock_scene(intent: Intent, *, prompt: str = "", seed: int = 0) -> tuple[Scene, dict[str, trimesh.Trimesh]]:
    scene, meshes = BUILDERS[intent.kind](intent.constraints)
    scene.provenance.append(
        Provenance(
            backend="mock",
            upstream=None,
            commit=None,
            license="Apache-2.0",
            prompt=prompt or intent.raw,
            seed=seed,
            params={"kind": intent.kind.value},
        )
    )
    scene.metadata["subject"] = intent.subject
    scene.metadata["style"] = intent.style
    return scene, meshes
