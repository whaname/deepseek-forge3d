from __future__ import annotations

from forge3d.router import IntentRouter, parse_constraints, parse_dimensions_mm
from forge3d.schema import Reference, RigKind, TaskKind


def test_dimensions_triple_mm():
    assert parse_dimensions_mm("做一个80x40x6mm的铝合金支架") == {
        "width": 80.0,
        "depth": 40.0,
        "height": 6.0,
    }


def test_dimensions_cm_and_named():
    dims = parse_dimensions_mm("bracket 10 x 5 x 2 cm")
    assert dims == {"width": 100.0, "depth": 50.0, "height": 20.0}
    named = parse_dimensions_mm("宽 120mm 深 60mm 厚 8mm")
    assert named == {"width": 120.0, "depth": 60.0, "thickness": 8.0}


def test_constraints_parse_step_and_print():
    c = parse_constraints("做一个齿轮，导出 STEP，可3D打印，公差0.05mm，面数 50k")
    assert c.tolerance_mm == 0.05
    assert "step" in c.exports and "stl" in c.exports
    assert c.max_triangles == 50_000
    assert c.rig is None


def test_constraints_rig_hints():
    assert parse_constraints("需要 ARKit 52 blendshapes").rig is RigKind.ARKIT
    assert parse_constraints("full body rigged asset").rig is RigKind.MIXAMO
    assert parse_constraints("做一个杯子").rig is None


def test_route_hard_surface():
    intent = IntentRouter().route("做一个80x40x6mm的铝合金支架，带四个安装孔，公差0.1mm")
    assert intent.kind is TaskKind.HARD_SURFACE
    assert intent.constraints.dimensions_mm["width"] == 80.0
    assert intent.constraints.tolerance_mm == 0.1
    assert intent.constraints.part_aware


def test_route_face_and_body_precedence():
    router = IntentRouter()
    face = router.route("做一个有表情的数字人头像，ARKit 52 blendshapes")
    assert face.kind is TaskKind.FACE
    body = router.route("帮我生成一个全身人物模型，站起来，需要绑定骨骼")
    assert body.kind is TaskKind.BODY


def test_route_scene_and_object():
    router = IntentRouter()
    assert router.route("帮我搭建一个客厅场景，包含沙发和茶几").kind is TaskKind.SCENE
    assert router.route("做一个陶瓷杯子玩具").kind is TaskKind.GENERAL_OBJECT
    fallback = router.route("something unusual")
    assert fallback.kind in set(TaskKind)
    assert fallback.confidence >= 0.0


def test_route_english_and_references():
    router = IntentRouter()
    bracket = router.route("make a 60x30x5 mm steel bracket with 4 mounting holes, export STEP")
    assert bracket.kind is TaskKind.HARD_SURFACE
    assert "step" in bracket.constraints.exports
    scene = router.route("build a room layout with a sofa", references=[Reference(kind="image", path="x.png")])
    assert scene.kind is TaskKind.SCENE
    body = router.route("full-body character, standing pose")
    assert body.kind is TaskKind.BODY
