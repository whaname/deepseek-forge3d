from __future__ import annotations

import importlib.util

import pytest

from forge3d.compiler import TaskCompiler
from forge3d.planner import Planner
from forge3d.reasoning.policy import ReasoningPolicy
from forge3d.router import IntentRouter
from forge3d.schema import Constraints, Intent, TaskKind


def _intent(kind: TaskKind, constraints: Constraints | None = None) -> Intent:
    return Intent(raw="test", kind=kind, constraints=constraints or Constraints())


def test_compile_all_templates(registry):
    compiler = TaskCompiler(registry)
    expected = {
        TaskKind.FACE: ("face_avatar", "face"),
        TaskKind.BODY: ("body_avatar", "body"),
        TaskKind.HARD_SURFACE: ("hard_surface_cad", "hard_surface"),
        TaskKind.GENERAL_OBJECT: ("general_object", "general"),
        TaskKind.SCENE: ("scene_assembly", "scene"),
    }
    for kind, (pipeline, profile) in expected.items():
        job = compiler.compile(_intent(kind))
        assert job.pipeline == pipeline
        assert job.feasible, job.notes
        qa_stage = next(stage for stage in job.stages if stage.action == "qa")
        assert qa_stage.backend == "local"
        assert qa_stage.params["profile"] == profile
        order = [stage.id for stage in job.stages]
        assert order[-1] == "qa"
        for earlier, later in zip(job.stages, job.stages[1:]):
            assert later.depends_on == [earlier.id]


def test_commercial_filters_noncommercial_and_review(registry):
    compiler = TaskCompiler(registry)
    job = compiler.compile(_intent(TaskKind.FACE, Constraints(commercial_use=True)))
    reconstruct = job.stages[0]
    assert reconstruct.backend == "mock"
    assert "lam" not in reconstruct.candidates()
    assert "deca" not in reconstruct.candidates()
    assert "sam3d_body" not in reconstruct.candidates()

    cad = compiler.compile(_intent(TaskKind.HARD_SURFACE, Constraints(commercial_use=True))).stages[0]
    assert cad.candidates()[0] == "cadquery"
    assert "cadrecode" not in cad.candidates() and "text2cad" not in cad.candidates()


def test_vram_filter(registry):
    compiler = TaskCompiler(registry)
    job = compiler.compile(_intent(TaskKind.GENERAL_OBJECT, Constraints(max_vram_gb=12)))
    draft = job.stages[0]
    assert draft.backend == "triposg"
    assert "trellis2" not in draft.candidates()
    assert "hunyuan3d21" not in draft.candidates()


def test_infeasible_when_no_legal_backend(registry, monkeypatch):
    monkeypatch.setenv("FORGE3D_DISABLE_MOCK", "1")
    compiler = TaskCompiler(registry)
    job = compiler.compile(
        _intent(TaskKind.FACE, Constraints(commercial_use=True, max_vram_gb=0))
    )
    assert not job.feasible
    assert "no legal backend" in job.infeasible_reason
    assert job.stages == []


def test_prefer_promotes_legal_candidate(registry):
    compiler = TaskCompiler(registry)
    job = compiler.compile(_intent(TaskKind.GENERAL_OBJECT), prefer=["trellis2", "mock"])
    assert job.stages[0].candidates()[:2] == ["trellis2", "mock"]


def test_effort_cap_and_complexity_budget(registry):
    compiler = TaskCompiler(registry)
    simple = compiler.compile(_intent(TaskKind.GENERAL_OBJECT))
    assert simple.budget.max_llm_calls == 4
    assert simple.budget.effort_cap.value == "high"
    from forge3d.schema import Effort

    capped = compiler.compile(_intent(TaskKind.GENERAL_OBJECT), effort_cap=Effort.NONE)
    assert capped.budget.effort_cap.value == "none"
    complex_intent = _intent(TaskKind.SCENE)
    complex_intent.complexity = 0.9
    bigger = compiler.compile(complex_intent)
    assert bigger.budget.max_llm_calls > simple.budget.max_llm_calls


def test_planner_plan_without_llm(routes_registry):
    registry = routes_registry
    policy = ReasoningPolicy.from_config(registry.deepseek)
    intent = IntentRouter().route("做一个 50x20x3mm 的底板，公差 0.1mm")
    job = Planner(registry).plan(intent, policy, fill_slots=True)
    assert job.pipeline == "hard_surface_cad"
    assert job.planning_mode == "template"
    assert policy.llm_calls == 0


@pytest.fixture()
def routes_registry(registry):
    return registry


def test_cli_plan_json(settings, monkeypatch):
    if importlib.util.find_spec("typer") is None:
        pytest.skip("typer not installed")
    from typer.testing import CliRunner

    from forge3d.cli import app

    monkeypatch.chdir(settings.home)
    runner = CliRunner()
    result = runner.invoke(app, ["plan", "做一个80x40x6mm的铝合金支架", "--no-llm", "--json"])
    assert result.exit_code == 0, result.output
    assert '"pipeline": "hard_surface_cad"' in result.output
    assert '"llm_calls": 0' in result.output
