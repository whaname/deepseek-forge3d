from __future__ import annotations

import json
from pathlib import Path

import yaml
import trimesh

from forge3d.eval import load_tasks, pair_metrics, run_bench
from forge3d.mockgen import build_mock_scene
from forge3d.schema import Constraints, Intent, TaskKind
from forge3d.scene import export_glb, save_scene


def test_pair_metrics_identical_and_shifted(tmp_path):
    box = trimesh.creation.box(extents=[1.0, 2.0, 0.5])
    a = tmp_path / "a.glb"
    box.export(a)
    metrics = pair_metrics(a, a, samples=400)
    assert metrics["chamfer_m"] < 1e-6
    assert metrics["fscore"] == 1.0
    assert metrics["normal_consistency"] > 0.99
    assert metrics["bbox_iou"] > 0.999
    assert metrics["scale_error"] < 1e-6
    assert metrics["watertight"] is True

    shifted = box.copy()
    shifted.apply_translation([3.0, 0.0, 0.0])
    b = tmp_path / "b.glb"
    shifted.export(b)
    shifted_metrics = pair_metrics(a, b, f_threshold_m=0.05, samples=300)
    assert shifted_metrics["chamfer_m"] > 1.0
    assert shifted_metrics["fscore"] == 0.0
    assert shifted_metrics["bbox_iou"] == 0.0


def test_run_bench_with_reference_and_report(tmp_path, settings, registry):
    # Build a reference GLB from the same deterministic mock so metrics are exact.
    constraints = Constraints(dimensions_mm={"width": 80, "depth": 40, "height": 6})
    scene, meshes = build_mock_scene(
        Intent(raw="bracket", kind=TaskKind.HARD_SURFACE, constraints=constraints)
    )
    ref_dir = tmp_path / "ref"
    save_scene(scene, meshes, ref_dir)
    ref_glb = tmp_path / "ref.glb"
    export_glb(scene, meshes, ref_glb)

    tasks = [
        {
            "id": "hs_ref",
            "prompt": "做一个80x40x6mm的铝合金支架，带四个安装孔，公差0.1mm",
            "reference": str(ref_glb.name),
            "f_threshold_m": 0.01,
        },
        {
            "id": "obj_cup",
            "prompt": "做一个陶瓷杯子玩具",
        },
    ]
    tasks_path = tmp_path / "tasks.yaml"
    tasks_path.write_text(yaml.safe_dump({"tasks": tasks}), encoding="utf-8")
    loaded = load_tasks(tasks_path)
    assert len(loaded) == 2

    out_dir = tmp_path / "bench_out"
    result = run_bench(
        loaded,
        settings=settings,
        registry=registry,
        backend="mock",
        allow_llm=False,
        out_dir=out_dir,
        tasks_path=str(tasks_path),
        backend_label="mock-test",
    )
    assert result.rows[0]["task_id"] == "hs_ref"
    assert (out_dir / "results.json").exists()
    assert (out_dir / "results.csv").exists()
    assert (out_dir / "report.md").exists()
    payload = json.loads((out_dir / "results.json").read_text(encoding="utf-8"))
    summary = payload["summary"]
    assert summary["tasks"] == 2
    assert summary["qa_passed"] == 2
    assert summary["llm_calls"] == 0
    assert summary["with_reference"] == 1
    assert summary["mean_chamfer_m"] is not None and summary["mean_chamfer_m"] < 0.005
    assert summary["mean_bbox_iou"] is not None and summary["mean_bbox_iou"] > 0.95
    row = next(r for r in payload["rows"] if r["task_id"] == "hs_ref")
    assert row["has_step"] is False  # mock never fabricates a STEP file
    assert row["watertight"] == 1


def test_repo_task_suite_loads():
    tasks = load_tasks(Path(__file__).resolve().parents[1] / "bench" / "tasks.yaml")
    ids = {task["id"] for task in tasks}
    assert len(tasks) >= 12
    assert {"hs_bracket_mm", "hs_bracket_step", "face_arkit", "body_standing_rig", "scene_living_room"} <= ids
    kinds = {task.get("kind") for task in tasks}
    assert kinds == {"face", "body", "hard_surface", "general_object", "scene"}
