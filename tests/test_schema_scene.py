from __future__ import annotations

import numpy as np
import pytest
import trimesh
from pydantic import ValidationError

from forge3d.scene import (
    convert_units,
    convert_up_axis,
    export_glb,
    load_scene,
    save_scene,
    world_transform,
)
from forge3d.schema import (
    Constraints,
    Joint,
    Material,
    Node,
    Rig,
    RigKind,
    Scene,
    Units,
    UpAxis,
)


def test_constraints_validation():
    with pytest.raises(ValidationError):
        Constraints(dimensions_mm={"width": -1})
    c = Constraints(exports=["STEP", ".glb", "glb", ""])
    assert c.exports == ["glb", "step"]
    with pytest.raises(ValidationError):
        Constraints(unknown_field=1)


def test_identity_transform_is_4x4():
    node = Node(id="a")
    assert len(node.transform) == 4 and all(len(row) == 4 for row in node.transform)
    with pytest.raises(ValidationError):
        Node(id="a", transform=[[1, 0], [0, 1]])


def test_scene_roundtrip_and_export(tmp_path):
    scene = Scene(units=Units.M)
    scene.materials["m"] = Material(id="m", name="m")
    mesh = trimesh.creation.box(extents=[1.0, 2.0, 0.5])
    child = Node(id="child", parent="group", materials=["m"], transform=[[1, 0, 0, 1.0], [0, 1, 0, 0.0], [0, 0, 1, 0.0], [0, 0, 0, 1]])
    scene.nodes.append(Node(id="group", type="group", transform=[[1, 0, 0, 0.5], [0, 1, 0, 0.0], [0, 0, 1, 0.0], [0, 0, 0, 1]]))
    scene.nodes.append(child)
    save_scene(scene, {"child": mesh}, tmp_path / "asset")
    loaded, meshes = load_scene(tmp_path / "asset")
    assert loaded.units is Units.M
    assert loaded.mesh_nodes()[0].mesh.watertight is True
    assert np.allclose(meshes["child"].bounds, mesh.bounds)
    matrix = world_transform(loaded, loaded.find("child"))
    assert np.allclose(matrix[:3, 3], [1.5, 0.0, 0.0])
    glb = export_glb(loaded, meshes, tmp_path / "asset.glb")
    assert glb.exists() and glb.stat().st_size > 100
    combined = trimesh.load(str(glb), force="mesh")
    assert np.allclose(combined.bounds[0], [1.0, -1.0, -0.25])
    assert np.allclose(combined.bounds[1], [2.0, 1.0, 0.25])


def test_unit_and_axis_conversion(tmp_path):
    scene = Scene(units=Units.MM, up_axis=UpAxis.Z)
    mesh = trimesh.creation.box(extents=[100.0, 50.0, 20.0])
    joint = Joint(name="j", position=[10.0, 20.0, 30.0])
    node = Node(id="box", rig=Rig(kind=RigKind.SMPLX, joints=[joint]))
    scene.nodes.append(node)
    meshes = {"box": mesh}
    convert_units(scene, meshes, Units.M)
    assert scene.units is Units.M
    assert np.allclose(meshes["box"].bounds[1] - meshes["box"].bounds[0], [0.1, 0.05, 0.02])
    assert np.allclose(node.rig.joints[0].position, [0.01, 0.02, 0.03])
    convert_up_axis(scene, meshes, UpAxis.Y)
    assert scene.up_axis is UpAxis.Y
    assert np.allclose(meshes["box"].bounds[1] - meshes["box"].bounds[0], [0.1, 0.02, 0.05])
    # +Z (up) becomes +Y (up)
    assert np.allclose(node.rig.joints[0].position, [0.01, 0.03, -0.02], atol=1e-6)
