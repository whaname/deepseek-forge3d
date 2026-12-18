"""Benchmark runner: run tasks, collect QA + reference metrics, write a report."""

from __future__ import annotations

import csv
import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from ..config import Settings
from ..executor import Executor
from ..planner import Planner
from ..reasoning.policy import ReasoningPolicy
from ..registry import Registry
from ..router import IntentRouter
from ..schema import Constraints, Reference
from .metrics import pair_metrics

BENCH_FIELDS = [
    "task_id",
    "kind",
    "pipeline",
    "status",
    "qa_score",
    "qa_passed",
    "watertight",
    "height_m",
    "faces",
    "chamfer_m",
    "fscore",
    "normal_consistency",
    "bbox_iou",
    "scale_error",
    "has_step",
    "rig",
    "llm_calls",
    "reasoning_tokens",
    "duration_s",
]


@dataclass
class BenchResult:
    run_id: str
    backend_label: str
    started_at: float
    finished_at: float = 0.0
    rows: list[dict[str, Any]] = field(default_factory=list)
    tasks_path: str = ""
    metrics_definition: str = "chamfer_m / fscore(2% bbox diag) / normal_consistency / bbox_iou / scale_error; QA from qa_profiles.yaml"

    def summary(self) -> dict[str, Any]:
        total = len(self.rows)
        passed = sum(1 for row in self.rows if row.get("qa_passed"))
        with_ref = [row for row in self.rows if row.get("chamfer_m") is not None]
        def mean(key: str, rows: list[dict[str, Any]]) -> float | None:
            values = [float(row[key]) for row in rows if row.get(key) is not None]
            return sum(values) / len(values) if values else None
        return {
            "run_id": self.run_id,
            "backend_label": self.backend_label,
            "tasks": total,
            "qa_passed": passed,
            "qa_pass_rate": round(passed / total, 4) if total else 0.0,
            "mean_qa_score": round(mean("qa_score", self.rows) or 0.0, 4) if total else 0.0,
            "with_reference": len(with_ref),
            "mean_chamfer_m": (round(mean("chamfer_m", with_ref), 6) if with_ref else None),
            "mean_fscore": (round(mean("fscore", with_ref), 4) if with_ref else None),
            "mean_normal_consistency": (round(mean("normal_consistency", with_ref), 4) if with_ref else None),
            "mean_bbox_iou": (round(mean("bbox_iou", with_ref), 4) if with_ref else None),
            "llm_calls": sum(int(row.get("llm_calls") or 0) for row in self.rows),
            "reasoning_tokens": sum(int(row.get("reasoning_tokens") or 0) for row in self.rows),
        }

    def to_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "backend_label": self.backend_label,
            "tasks_path": self.tasks_path,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "metrics_definition": self.metrics_definition,
            "summary": self.summary(),
            "rows": self.rows,
        }


def load_tasks(path: str | Path) -> list[dict[str, Any]]:
    target = Path(path)
    if target.is_dir():
        tasks: list[dict[str, Any]] = []
        for file in sorted(target.glob("*.yaml")):
            data = yaml.safe_load(file.read_text(encoding="utf-8")) or {}
            for task in data.get("tasks") or []:
                tasks.append(task)
        return tasks
    data = yaml.safe_load(target.read_text(encoding="utf-8")) or {}
    if isinstance(data, list):
        return data
    return list(data.get("tasks") or [])


def run_bench(
    tasks: list[dict[str, Any]],
    *,
    settings: Settings | None = None,
    registry: Registry | None = None,
    backend: str | None = None,
    allow_llm: bool = False,
    allow_repair: bool = True,
    out_dir: str | Path | None = None,
    tasks_path: str = "",
    backend_label: str | None = None,
    progress=None,
) -> BenchResult:
    settings = settings or Settings.load()
    registry = registry or Registry.load(settings)
    run_id = time.strftime("bench_%Y%m%d_%H%M%S", time.gmtime())
    out_root = Path(out_dir) if out_dir else settings.home / "bench" / "results" / run_id
    out_root.mkdir(parents=True, exist_ok=True)
    result = BenchResult(
        run_id=run_id,
        backend_label=backend_label or backend or "default-cascade",
        started_at=time.time(),
        tasks_path=tasks_path,
    )

    for task in tasks:
        task_id = str(task.get("id") or "task")
        text = str(task.get("prompt") or "")
        constraints = Constraints(**(task.get("constraints") or {}))
        references = [Reference(**ref) for ref in (task.get("references") or [])]
        cache_dir = settings.cache / "llm"
        from ..llm.deepseek import DeepSeekClient
        from ..reasoning.cache import JsonCache

        cache = JsonCache(cache_dir)
        llm = None if not allow_llm else DeepSeekClient.from_config(registry.deepseek, cache=cache)
        policy = ReasoningPolicy.from_config(registry.deepseek)
        intent = IntentRouter(llm=llm).route(
            text, references=references, constraints=constraints, policy=policy, allow_llm=allow_llm
        )
        job = Planner(registry, llm, cache).plan(intent, policy)
        if backend:
            from ..compiler import TaskCompiler

            preferred = TaskCompiler(registry).compile(
                intent,
                effort_cap=job.budget.effort_cap,
                prefer=[backend],
                planning_mode=job.planning_mode,
            )
            if preferred.feasible:
                job = preferred.model_copy(update={"id": job.id})
        runs_dir = out_root / "runs"
        executor = Executor(
            registry,
            settings,
            allow_llm=allow_llm,
            allow_repair=allow_repair,
            runs_dir=runs_dir,
            llm=llm,
            cache=cache,
        )
        run = executor.run(job)
        if progress is not None:
            progress({"task_id": task_id, "status": run.status})

        row: dict[str, Any] = {
            "task_id": task_id,
            "kind": intent.kind.value,
            "pipeline": job.pipeline,
            "prompt": text,
            "run_dir": str(run.run_dir),
            "status": run.status,
            "qa_score": run.report.score if run.report else None,
            "qa_passed": bool(run.report.passed) if run.report else False,
            "watertight": None,
            "height_m": None,
            "faces": None,
            "chamfer_m": None,
            "fscore": None,
            "normal_consistency": None,
            "bbox_iou": None,
            "scale_error": None,
            "has_step": bool(any(a.format.lower() in {"step", "stp"} for a in run.artifacts)),
            "rig": None,
            "llm_calls": (run.reasoning or {}).get("llm_calls", 0),
            "reasoning_tokens": (run.reasoning or {}).get("reasoning_tokens", 0),
            "duration_s": round(sum(float(s.get("duration_s") or 0) for s in run.stages), 3),
            "error": run.error,
        }
        if run.report:
            row["watertight"] = run.report.metrics.get("watertight_nodes")
            row["height_m"] = run.report.metrics.get("height_m")
            row["faces"] = run.report.metrics.get("total_faces")
            for check in run.report.checks:
                if check.name == "rig":
                    row["rig"] = check.detail
        ref = task.get("reference")
        if ref:
            ref_path = Path(str(ref))
            if not ref_path.is_absolute():
                base = Path(tasks_path).parent if tasks_path and not Path(tasks_path).is_dir() else Path(tasks_path)
                ref_path = (base / ref_path).resolve()
            if ref_path.exists() and run.mesh_path and run.mesh_path.exists():
                try:
                    threshold = float(task.get("f_threshold_m", 0.02))
                    metrics = pair_metrics(run.mesh_path, ref_path, f_threshold_m=threshold)
                    for key in ("chamfer_m", "fscore", "normal_consistency", "bbox_iou", "scale_error"):
                        row[key] = metrics.get(key)
                    row["reference_geometry"] = str(ref_path)
                except Exception as exc:
                    row["error"] = f"reference metrics failed: {type(exc).__name__}: {exc}"
            else:
                row["error"] = row["error"] or f"reference missing or no mesh produced: {ref_path}"
        result.rows.append(row)

    result.finished_at = time.time()
    _write_outputs(result, out_root)
    return result


def _write_outputs(result: BenchResult, out_root: Path) -> None:
    payload = result.to_dict()
    (out_root / "results.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )
    with (out_root / "results.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=BENCH_FIELDS, extrasaction="ignore")
        writer.writeheader()
        for row in result.rows:
            writer.writerow({key: row.get(key) for key in BENCH_FIELDS})
    summary = payload["summary"]
    lines = [
        f"# Forge3D benchmark `{result.run_id}`",
        "",
        f"- backend label: `{result.backend_label}`",
        f"- tasks: {summary['tasks']}",
        f"- QA pass rate: {summary['qa_passed']}/{summary['tasks']} ({summary['qa_pass_rate'] * 100:.1f}%)",
        f"- mean QA score: {summary['mean_qa_score']}",
        f"- LLM calls: {summary['llm_calls']} · reasoning tokens: {summary['reasoning_tokens']}",
        f"- tasks with reference geometry: {summary['with_reference']}",
        f"- mean Chamfer (m): {summary['mean_chamfer_m']} · mean F-score: {summary['mean_fscore']} · normal consistency: {summary['mean_normal_consistency']}",
        "",
        "| task | kind | status | QA | Chamfer (m) | F-score | Step | LLM calls |",
        "|---|---|---|---:|---:|---:|:---:|---:|",
    ]
    for row in result.rows:
        lines.append(
            f"| {row['task_id']} | {row['kind']} | {row['status']} | "
            f"{row['qa_score'] if row['qa_score'] is not None else '-'} | "
            f"{row['chamfer_m'] if row['chamfer_m'] is not None else 'n/a'} | "
            f"{row['fscore'] if row['fscore'] is not None else 'n/a'} | "
            f"{'yes' if row['has_step'] else 'no'} | {row['llm_calls']} |"
        )
    lines.append("")
    lines.append(
        "> Reference metrics are only computed when `reference` geometry is provided. "
        "See docs/EVAL.md for the full protocol and baseline instructions."
    )
    (out_root / "report.md").write_text("\n".join(lines), encoding="utf-8")
