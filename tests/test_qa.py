from __future__ import annotations

import trimesh

from forge3d.mockgen import build_mock_scene
from forge3d.qa import apply_repairs, auto_actions, evaluate_scene
from forge3d.qa.checks import REPAIR_HINTS
from forge3d.qa.report import report_to_dict, report_to_markdown
from forge3d.schema import Constraints, Intent, Material, Node, RigKind, Scene, TaskKind
from forge3d.scene import load_scene, save_scene
from forge3d.topology import component_count, split_components


def _profile(registry, name):
    return registry.qa_profile(name)


def _save(tmp_path, scene, meshes, name="asset"):
    save_scene(scene, meshes, tmp_path / name)
    return tmp_path / name


def test_mock_scenes_pass_their_profiles(registry, tmp_path):
    cases = [
        (TaskKind.FACE, "face", Constraints(rig=RigKind.ARKIT)),
        (TaskKind.BODY, "body", Constraints()),
        (TaskKind.HARD_SURFACE, "hard_surface", Constraints(dimensions_mm={"width": 80, "depth": 50, "height": 5})),
        (TaskKind.GENERAL_OBJECT, "general", Constraints()),
        (TaskKind.SCENE, "scene", Constraints()),
    ]
    for kind, profile, constraints in cases:
        intent = Intent(raw="x", kind=kind, constraints=constraints)
        scene, meshes = build_mock_scene(intent)
        target = _save(tmp_path, scene, meshes, name=kind.value)
        report = evaluate_scene(
            target,
            profile_name=profile,
            profile=_profile(registry, profile),
            constraints=constraints,
            has_step=(kind is TaskKind.HARD_SURFACE),
        )
        assert report.passed, (kind, report.score, [(c.name, c.score, c.passed) for c in report.checks], report.findings)
        assert 0.0 <= report.score <= 1.0
        markdown = report_to_markdown(report)
        assert "PASS" in markdown and "QA report" in markdown
        assert report_to_dict(report)["profile"] == profile


def test_hard_surface_rejects_wrong_dimensions(registry, tmp_path):
    built = Constraints(dimensions_mm={"width": 80, "depth": 50, "height": 5})
    asked = Constraints(dimensions_mm={"width": 100, "depth": 50, "height": 5}, exports=["step"])
    scene, meshes = build_mock_scene(Intent(raw="x", kind=TaskKind.HARD_SURFACE, constraints=built))
    target = _save(tmp_path, scene, meshes)
    report = evaluate_scene(
        target,
        profile_name="hard_surface",
        profile=_profile(registry, "hard_surface"),
        constraints=asked,
        has_step=False,
    )
    assert not report.passed
    codes = {f.code for f in report.findings}
    assert "scale_out_of_range" in codes
    assert "missing_step" in codes
    scale = next(c for c in report.checks if c.name == "scale")
    assert not scale.passed and scale.score < 1.0
    hard = next(c for c in report.checks if c.name == "hard_surface")
    assert not hard.passed


def test_open_mesh_fails_integrity_and_fill_holes_repairs(registry, tmp_path):
    box = trimesh.creation.box(extents=[0.2, 0.2, 0.2])
    open_box = trimesh.Trimesh(vertices=box.vertices, faces=box.faces[:-1], process=False)
    assert not open_box.is_watertight
    scene = Scene(nodes=[Node(id="open", type="mesh", semantic="object")])
    target = _save(tmp_path, scene, {"open": open_box}, "open")
    profile = _profile(registry, "general")
    report = evaluate_scene(target, profile_name="general", profile=profile)
    assert not report.passed
    assert any(f.code == "not_watertight" for f in report.findings)
    assert "fill_holes" in report.suggested_repairs

    outcome = apply_repairs(target, ["fill_holes", "fix_normals"], profile_name="general", out_dir=tmp_path / "repaired")
    assert "fill_holes" in outcome.applied
    fixed_report = evaluate_scene(outcome.scene_dir, profile_name="general", profile=profile)
    integrity = next(c for c in fixed_report.checks if c.name == "integrity")
    assert integrity.passed
    assert integrity.score == 1.0


def test_floaters_detected_and_removed(registry, tmp_path):
    main = trimesh.creation.box(extents=[0.2, 0.2, 0.2])
    floater = trimesh.creation.box(extents=[0.02, 0.02, 0.02])
    floater.apply_translation([2.0, 0.0, 0.0])
    combined = trimesh.util.concatenate([main, floater])
    assert component_count(combined) == 2
    assert len(split_components(combined)) == 2

    scene = Scene(
        nodes=[Node(id="obj", type="mesh", materials=["m"], semantic="object")],
        materials={"m": Material(id="m", name="m")},
    )
    target = _save(tmp_path, scene, {"obj": combined}, "floaters")
    profile = _profile(registry, "general")
    report = evaluate_scene(target, profile_name="general", profile=profile)
    comp = next(c for c in report.checks if c.name == "components")
    assert comp.score < 1.0
    assert any(f.code == "floaters" for f in report.findings)
    assert "remove_floaters" in report.suggested_repairs or "remove_floaters" in REPAIR_HINTS.values()

    outcome = apply_repairs(target, ["remove_floaters"], constraints=Constraints(), profile_name="general", out_dir=tmp_path / "clean")
    clean_scene, clean_meshes = load_scene(outcome.scene_dir)
    assert component_count(clean_meshes["obj"]) == 1
    assert len(clean_meshes["obj"].faces) == len(main.faces)


def test_assign_material_and_scale_repair(registry, tmp_path):
    mesh = trimesh.creation.box(extents=[0.5, 0.5, 0.5])
    scene = Scene(nodes=[Node(id="box", type="mesh", semantic="object")])
    target = _save(tmp_path, scene, {"box": mesh}, "plain")
    outcome = apply_repairs(target, ["assign_material"], profile_name="general", out_dir=tmp_path / "mat")
    fixed, _ = load_scene(outcome.scene_dir)
    assert fixed.materials and fixed.nodes[0].materials

    # Body asset at half height -> normalize_scale brings it into the human prior.
    intent = Intent(raw="body", kind=TaskKind.BODY)
    body_scene, body_meshes = build_mock_scene(intent)
    for m in body_meshes.values():
        m.apply_scale(0.5)
    body_target = _save(tmp_path, body_scene, body_meshes, "short_body")
    profile = _profile(registry, "body")
    before = evaluate_scene(body_target, profile_name="body", profile=profile)
    scale_before = next(c for c in before.checks if c.name == "scale")
    assert not scale_before.passed
    outcome = apply_repairs(body_target, ["normalize_scale"], profile_name="body", out_dir=tmp_path / "tall_body")
    after = evaluate_scene(outcome.scene_dir, profile_name="body", profile=profile)
    scale_after = next(c for c in after.checks if c.name == "scale")
    assert scale_after.passed
    assert 1.7 <= after.metrics["height_m"] <= 1.75


def test_auto_actions_maps_findings():
    assert auto_actions(["not_watertight", "no_materials"]) == ["fill_holes", "assign_material"]
    assert auto_actions(["not_watertight"], allowed=["fix_normals"]) == []


def test_qa_on_single_glb(tmp_path):
    glb = tmp_path / "single.glb"
    trimesh.creation.icosphere(subdivisions=2, radius=0.5).export(glb)
    from forge3d.config import Settings
    from forge3d.registry import Registry

    registry = Registry.load(Settings.load())
    report = evaluate_scene(
        glb,
        profile_name="general",
        profile=registry.qa_profile("general"),
        constraints=Constraints(),
    )
    assert report.metrics["mesh_nodes"] == 1
    assert report.metrics["total_faces"] > 0
