from __future__ import annotations

import json
from pathlib import Path

import trimesh
from typer.testing import CliRunner

from forge3d.cli import app
from forge3d.executor import Executor
from forge3d.planner import Planner
from forge3d.reasoning.policy import ReasoningPolicy
from forge3d.router import IntentRouter
from forge3d.scene import load_scene

CASES = [
    ("做一个80x40x6mm的铝合金支架，带四个安装孔，公差0.1mm", "hard_surface", "hard_surface_cad"),
    ("做一个有表情的数字人头像，ARKit 52 blendshapes", "face", "face_avatar"),
    ("帮我生成一个全身人物模型，站立姿势，需要绑定骨骼", "body", "body_avatar"),
    ("做一个陶瓷杯子玩具", "general_object", "general_object"),
    ("帮我搭建一个客厅场景，包含沙发和茶几", "scene", "scene_assembly"),
]


def _run(registry, settings, text: str, **kwargs):
    policy = ReasoningPolicy.from_config(registry.deepseek)
    intent = IntentRouter().route(text, policy=policy)
    job = Planner(registry).plan(intent, policy)
    executor = Executor(registry, settings, allow_llm=False, **kwargs)
    return intent, job, executor.run(job)


def test_all_five_pipelines_pass_with_mock(registry, settings):
    for text, kind, pipeline in CASES:
        intent, job, result = _run(registry, settings, text)
        assert intent.kind.value == kind
        assert job.pipeline == pipeline
        assert result.ok, (text, result.status, result.error, result.report.score if result.report else None)
        assert result.status == "passed"
        assert result.report is not None and result.report.passed
        assert result.scene_dir and (result.scene_dir / "scene.json").exists()
        assert result.mesh_path and result.mesh_path.exists()
        scene, meshes = load_scene(result.scene_dir)
        assert scene.provenance and scene.provenance[0].backend == "mock"
        assert len(scene.mesh_nodes()) == len(meshes) >= 1
        # flatten GLB is loadable and non-empty
        glb = trimesh.load(str(result.mesh_path), force="mesh")
        assert len(glb.faces) > 0
        run_json = json.loads((result.run_dir / "run.json").read_text(encoding="utf-8"))
        assert run_json["status"] == "passed"
        assert run_json["ok"] is True
        assert (result.run_dir / "qa" / "report.md").exists()
        # zero LLM calls without a key / with --no-llm
        assert result.reasoning["llm_calls"] == 0
        # stage fallback attempts were recorded
        first_stage = result.stages[0]
        assert first_stage["ok"] is True
        assert first_stage["backend"] == "mock"


def test_step_request_cannot_be_faked_by_mock(registry, settings):
    text = "做一个80x40x6mm的铝合金支架，导出 STEP，公差 0.1mm"
    intent, job, result = _run(registry, settings, text)
    assert intent.kind.value == "hard_surface"
    assert "step" in intent.constraints.exports
    assert not result.ok
    assert result.status == "qa_failed"
    assert result.report is not None and not result.report.passed
    assert any(f.code == "missing_step" for f in result.report.findings)


def test_cli_plan_run_qa_backends_doctor(settings, monkeypatch):
    monkeypatch.chdir(settings.home)
    monkeypatch.setenv("FORGE3D_RUNS", str(settings.runs))
    monkeypatch.setenv("FORGE3D_CACHE", str(settings.cache))
    runner = CliRunner()

    res = runner.invoke(app, ["plan", "做一个陶瓷杯子玩具", "--no-llm", "--json"])
    assert res.exit_code == 0, res.output
    plan_data = json.loads(res.output)
    job = plan_data["job"]
    assert job["pipeline"] == "general_object"
    assert plan_data["reasoning"]["llm_calls"] == 0

    out = settings.runs / "cli-test-cup"
    res = runner.invoke(
        app,
        ["run", "做一个陶瓷杯子玩具", "--no-llm", "--backend", "mock", "--out", str(out), "--json"],
    )
    assert res.exit_code == 0, res.output
    data = json.loads(res.output)
    assert data["ok"] is True
    assert data["run_dir"] == str(out)
    assert Path(data["mesh_path"]).exists()

    res = runner.invoke(app, ["qa", str(out / "scene"), "--profile", "general", "--json"])
    assert res.exit_code == 0, res.output
    report = json.loads(res.output)
    assert report["passed"] is True

    res = runner.invoke(app, ["backends", "--json"])
    assert res.exit_code == 0, res.output
    rows = json.loads(res.output)
    ids = {row["id"] for row in rows}
    assert {"mock", "trellis2", "cadquery", "cadrecode", "blender"} <= ids

    res = runner.invoke(app, ["doctor"])
    assert res.exit_code == 0, res.output
    assert "backend:mock" in res.output


def test_cli_help_and_version():
    runner = CliRunner()
    assert runner.invoke(app, ["version"]).exit_code == 0
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    for command in ("plan", "run", "qa", "backends", "models", "serve", "doctor"):
        assert command in result.output
