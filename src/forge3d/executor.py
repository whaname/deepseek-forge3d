"""DAG executor with budgeted fallback, QA gates and deterministic repair."""

from __future__ import annotations

import shutil
import time
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from .backends import (
    Backend,
    BackendError,
    LocalOps,
    StageContext,
    build_backend,
    normalize_result_to_scene,
)
from .config import Settings
from .llm.deepseek import DeepSeekClient
from .planner import Planner
from .reasoning.cache import JsonCache
from .reasoning.policy import ReasoningPolicy
from .registry import Registry
from .schema import (
    Artifact,
    GenerationRequest,
    JobSpec,
    QAReport,
    StageSpec,
)
from .scene import export_glb, load_scene, save_json, scene_summary

ProgressFn = Callable[[dict[str, Any]], None]


@dataclass
class RunResult:
    job: JobSpec
    ok: bool
    status: str  # passed | qa_failed | infeasible | error
    run_dir: Path
    scene_dir: Path | None = None
    mesh_path: Path | None = None
    report: QAReport | None = None
    artifacts: list[Artifact] = field(default_factory=list)
    stages: list[dict[str, Any]] = field(default_factory=list)
    reasoning: dict[str, Any] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    error: str = ""
    critic: dict[str, Any] | None = None
    payload: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "job": self.job.model_dump(mode="json"),
            "ok": self.ok,
            "status": self.status,
            "run_dir": str(self.run_dir),
            "scene_dir": str(self.scene_dir) if self.scene_dir else None,
            "mesh_path": str(self.mesh_path) if self.mesh_path else None,
            "report": self.report.model_dump(mode="json") if self.report else None,
            "artifacts": [a.model_dump(mode="json") for a in self.artifacts],
            "stages": self.stages,
            "reasoning": self.reasoning,
            "notes": self.notes,
            "error": self.error,
            "critic": self.critic,
        }


class Executor:
    def __init__(
        self,
        registry: Registry,
        settings: Settings | None = None,
        *,
        allow_llm: bool = True,
        allow_repair: bool = True,
        runs_dir: str | Path | None = None,
        llm: DeepSeekClient | None = None,
        cache: JsonCache | None = None,
    ) -> None:
        self.registry = registry
        self.settings = settings or registry.settings
        self.settings.ensure_dirs()
        self.allow_llm = allow_llm
        self.allow_repair = allow_repair
        self.runs_dir = Path(runs_dir) if runs_dir else self.settings.runs
        self.runs_dir.mkdir(parents=True, exist_ok=True)

        policy_cfg = registry.deepseek.get("policy") or {}
        cache_cfg = policy_cfg.get("cache") or {}
        self.cache = cache or JsonCache(
            self.settings.cache / "llm",
            ttl_s=int(cache_cfg.get("ttl_s", 86400)),
            enabled=bool(cache_cfg.get("enabled", True)),
        )
        if llm is not None:
            self.llm: DeepSeekClient | None = llm
        elif allow_llm:
            self.llm = DeepSeekClient.from_config(registry.deepseek, cache=self.cache)
        else:
            self.llm = None
        self._backends: dict[str, Backend] = {}

    # -- helpers ---------------------------------------------------------

    def _backend(self, name: str) -> Backend:
        if name not in self._backends:
            spec = self.registry.get_backend(name)
            self._backends[name] = build_backend(spec)
        return self._backends[name]

    def _profile_name(self, job: JobSpec) -> str:
        pipeline = self.registry.pipelines.get(job.pipeline) or {}
        return str(pipeline.get("qa_profile") or "general")

    @staticmethod
    def _order(stages: list[StageSpec]) -> list[StageSpec]:
        by_id = {stage.id: stage for stage in stages}
        ordered: list[StageSpec] = []
        visiting: set[str] = set()
        done: set[str] = set()

        def visit(stage: StageSpec) -> None:
            if stage.id in done:
                return
            if stage.id in visiting:
                raise ValueError(f"cycle in pipeline at stage {stage.id!r}")
            visiting.add(stage.id)
            for dep in stage.depends_on:
                if dep in by_id:
                    visit(by_id[dep])
            visiting.discard(stage.id)
            done.add(stage.id)
            ordered.append(stage)

        for stage in stages:
            visit(stage)
        return ordered

    @staticmethod
    def _request(job: JobSpec, stage: StageSpec, workdir: Path) -> GenerationRequest:
        image_path: str | None = None
        for ref in job.intent.references:
            if ref.kind == "image" and ref.path:
                image_path = ref.path
                break
        return GenerationRequest(
            task=job.intent.kind,
            prompt=job.intent.raw,
            image_path=image_path,
            references=job.intent.references,
            params={"subject": job.intent.subject, "style": job.intent.style, **stage.params},
            output_dir=str(workdir),
            seed=job.intent.constraints.seed,
            constraints=job.intent.constraints,
        )

    # -- main ------------------------------------------------------------

    def run(self, job: JobSpec, progress: ProgressFn | None = None) -> RunResult:
        run_dir = self.runs_dir / job.id
        run_dir.mkdir(parents=True, exist_ok=True)
        policy = ReasoningPolicy.from_config(self.registry.deepseek, budget=job.budget)
        planner = Planner(self.registry, self.llm, self.cache)
        local = LocalOps(self.registry)
        profile_name = self._profile_name(job)
        stages_log: list[dict[str, Any]] = []
        artifacts: list[Artifact] = []
        notes: list[str] = list(job.notes)
        ctx: StageContext | None = None
        status = "running"
        error = ""
        critic: dict[str, Any] | None = None

        def emit(event: dict[str, Any]) -> None:
            if progress is not None:
                try:
                    progress(event)
                except Exception:
                    pass

        if not job.feasible:
            status = "infeasible"
            error = job.infeasible_reason or "job is infeasible"
            result = RunResult(
                job=job, ok=False, status=status, run_dir=run_dir, stages=stages_log,
                reasoning=policy.summary(), notes=notes, error=error,
            )
            save_json(run_dir / "run.json", result.to_dict())
            return result

        try:
            ordered = self._order(job.stages)
            for stage in ordered:
                stage_dir = run_dir / "stages" / stage.id
                stage_dir.mkdir(parents=True, exist_ok=True)
                if ctx is None:
                    ctx = StageContext(workdir=stage_dir, job=job, stage=stage)
                ctx.stage = stage
                ctx.workdir = stage_dir
                req = self._request(job, stage, stage_dir)
                emit({"event": "stage_start", "stage": stage.id, "action": stage.action, "candidates": stage.candidates()})

                attempts: list[dict[str, Any]] = []
                result = None
                used: str | None = None
                started = time.monotonic()
                executable = self.registry.backend_names_for(stage.candidates(), job.intent.constraints)
                # local is always allowed; explicit candidates already license-filtered by compiler
                for name in stage.candidates():
                    if name not in executable and name != "local":
                        attempts.append({"backend": name, "status": "filtered"})
                        continue
                    if name == "local":
                        try:
                            result = local.execute(stage.action, req, stage.params, ctx)
                            used = "local"
                            break
                        except Exception as exc:
                            attempts.append({"backend": "local", "status": "error", "error": f"{type(exc).__name__}: {exc}"[:300]})
                            continue
                    spec = self.registry.backends.get(name)
                    if spec is None:
                        attempts.append({"backend": name, "status": "unknown"})
                        continue
                    try:
                        backend = self._backend(name)
                        if not backend.available():
                            attempts.append({"backend": name, "status": "unavailable"})
                            continue
                        result = backend.execute(stage.action, req, stage.params, ctx)
                        if not result.ok:
                            raise BackendError(result.error or "backend returned ok=false")
                        used = name
                        break
                    except Exception as exc:
                        attempts.append({"backend": name, "status": "error", "error": f"{type(exc).__name__}: {exc}"[:300]})
                        continue

                duration = round(time.monotonic() - started, 3)
                if result is None or used is None:
                    stage_record = {
                        "id": stage.id, "action": stage.action, "ok": False, "optional": stage.optional,
                        "attempts": attempts, "duration_s": duration,
                        "error": "all candidates failed or were unavailable",
                    }
                    stages_log.append(stage_record)
                    emit({"event": "stage_failed", "stage": stage.id, "attempts": attempts})
                    if stage.optional:
                        notes.append(f"optional stage {stage.id} skipped")
                        continue
                    status = "error"
                    error = f"stage {stage.id!r} failed: {stage_record['error']}"
                    if attempts:
                        error += f" ({attempts[-1].get('error') or attempts[-1].get('status')})"
                    break

                # Merge artifacts (dedupe by path+kind).
                for art in result.artifacts:
                    if not any(existing.path == art.path and existing.kind == art.kind for existing in artifacts):
                        artifacts.append(art)
                ctx.artifacts = list(artifacts)

                step_meta: dict[str, Any] = {}
                has_scene_output = any(
                    art.kind in {"scene", "mesh"} and art.format.lower() in {"scene-json", "glb", "gltf", "obj", "stl", "ply"}
                    for art in result.artifacts
                )
                if result.metadata.get("step_path"):
                    ctx.cad_path = Path(result.metadata["step_path"])
                for art in result.artifacts:
                    if art.format.lower() in {"step", "stp"}:
                        ctx.cad_path = Path(art.path)

                if (
                    has_scene_output
                    and not result.metadata.get("passthrough")
                    and stage.action not in {"qa", "validate_cad", "convert"}
                ):
                    try:
                        normalize_result_to_scene(result, req, ctx)
                        quick = local.evaluate(ctx, profile_name, persist=False)
                        step_meta["qa"] = {"score": quick.score, "passed": quick.passed, "profile": quick.profile}
                    except Exception as exc:
                        attempts.append({"backend": used, "status": "normalize_error", "error": f"{type(exc).__name__}: {exc}"[:300]})
                        if not stage.optional:
                            status = "error"
                            error = f"stage {stage.id!r} produced unusable geometry: {exc}"
                            stages_log.append({"id": stage.id, "action": stage.action, "ok": False, "optional": False, "backend": used, "attempts": attempts, "duration_s": duration, "error": error})
                            break
                elif stage.action == "repair":
                    if result.metadata.get("scene_dir"):
                        scene, meshes = load_scene(result.metadata["scene_dir"])
                        ctx.scene_dir = Path(result.metadata["scene_dir"])
                        ctx.mesh_path = Path(result.metadata.get("glb") or "")
                        quick = local.evaluate(ctx, profile_name, persist=False)
                        step_meta["qa"] = {"score": quick.score, "passed": quick.passed, "profile": quick.profile}
                    step_meta["applied"] = result.metadata.get("applied", [])
                    step_meta["skipped_repairs"] = result.metadata.get("skipped", [])
                elif stage.action == "qa":
                    qa_data = result.metadata.get("qa")
                    if qa_data:
                        ctx.qa = QAReport.model_validate(qa_data)
                    step_meta["qa"] = {"score": ctx.qa.score, "passed": ctx.qa.passed, "profile": ctx.qa.profile} if ctx.qa else None
                elif stage.action == "validate_cad":
                    qa_data = result.metadata.get("qa")
                    if qa_data:
                        ctx.qa = QAReport.model_validate(qa_data)
                    step_meta["notes"] = result.metadata.get("notes", [])
                    step_meta["has_step"] = bool(result.metadata.get("has_step"))
                elif stage.action == "convert":
                    step_meta["formats"] = result.metadata.get("formats", [])

                if result.metadata.get("note"):
                    notes.append(str(result.metadata["note"]))

                record: dict[str, Any] = {
                    "id": stage.id, "action": stage.action, "ok": True, "optional": stage.optional,
                    "backend": used, "attempts": attempts, "duration_s": duration,
                    "artifacts": [art.model_dump(mode="json") for art in result.artifacts],
                    "metadata": {k: v for k, v in result.metadata.items() if k not in {"qa", "cad_script"}},
                    **step_meta,
                }

                # QA gate: only the explicit `qa` stage triggers LLM-assisted repair.
                if stage.action == "qa" and ctx.qa is not None and not ctx.qa.passed:
                    rounds_log = self._gate_repair(
                        ctx, job, policy, planner, local, req, run_dir, profile_name, emit
                    )
                    record["repair_rounds"] = rounds_log
                    if ctx.qa is not None:
                        record["qa"] = {"score": ctx.qa.score, "passed": ctx.qa.passed, "profile": ctx.qa.profile}
                        for art in ctx.artifacts:
                            if not any(a.path == art.path and a.kind == art.kind for a in artifacts):
                                artifacts.append(art)
                        ctx.artifacts = list(artifacts)

                stages_log.append(record)
                emit({"event": "stage_done", "stage": stage.id, "backend": used, "duration_s": duration, "qa": record.get("qa")})

            if ctx is None:
                raise BackendError("job has no stages")

            # Final QA, persisted at run_dir/qa/, plus stable top-level exports:
            #   run_dir/scene/scene.json + meshes/*.glb
            #   run_dir/mesh.glb   (flattened visual export)
            if ctx.scene_dir and (ctx.scene_dir / "scene.json").exists():
                ctx.workdir = run_dir
                report = local.evaluate(ctx, profile_name, persist=True)
                stable_scene = run_dir / "scene"
                if ctx.scene_dir.resolve() != stable_scene.resolve():
                    shutil.copytree(ctx.scene_dir, stable_scene, dirs_exist_ok=True)
                    ctx.scene_dir = stable_scene
                scene_obj, scene_meshes = load_scene(ctx.scene_dir)
                stable_glb = run_dir / "mesh.glb"
                try:
                    export_glb(scene_obj, scene_meshes, stable_glb)
                    ctx.mesh_path = stable_glb
                except Exception as exc:
                    notes.append(f"final GLB export skipped: {type(exc).__name__}: {exc}")
                for rel, kind, fmt in (
                    ("qa/report.json", "report", "json"),
                    ("qa/report.md", "report", "md"),
                    ("scene/scene.json", "scene", "scene-json"),
                    ("mesh.glb", "mesh", "glb"),
                ):
                    candidate = run_dir / rel
                    if not candidate.exists():
                        continue
                    art = Artifact.from_path(str(candidate), kind, fmt)
                    if not any(a.path == art.path and a.kind == art.kind for a in artifacts):
                        artifacts.append(art)
                ctx.artifacts = list(artifacts)
            else:
                report = ctx.qa

            # Optional VLM critic, only when there is a render and a concrete trigger.
            render_path = next((a.path for a in artifacts if a.kind == "render"), None)
            if render_path is None:
                import os

                render_path = os.environ.get("FORGE3D_CRITIC_IMAGE")
            if (
                render_path
                and self.llm is not None
                and self.llm.available
                and policy.allow("critic")
                and (report is None or not report.passed or job.intent.complexity >= 0.7)
            ):
                constraints_text = job.intent.constraints.model_dump_json()
                critic = planner.critic(
                    render_path,
                    subject=job.intent.subject,
                    constraints_text=constraints_text,
                    policy=policy,
                )

            if status != "error":
                status = "passed" if (report is not None and report.passed) else "qa_failed"
            scene_info = None
            if ctx.scene_dir and (ctx.scene_dir / "scene.json").exists():
                scene, _ = load_scene(ctx.scene_dir)
                scene_info = scene_summary(scene)

            run = RunResult(
                job=job,
                ok=status == "passed",
                status=status,
                run_dir=run_dir,
                scene_dir=ctx.scene_dir,
                mesh_path=ctx.mesh_path,
                report=report,
                artifacts=artifacts,
                stages=stages_log,
                reasoning=policy.summary(),
                notes=notes,
                error=error,
                critic=critic,
                payload={"scene": scene_info} if scene_info else {},
            )
            save_json(run_dir / "run.json", run.to_dict())
            emit({"event": "run_done", "status": status, "run_dir": str(run_dir)})
            return run

        except Exception as exc:  # never lose partial diagnostics
            error = f"{type(exc).__name__}: {exc}"
            trace = traceback.format_exc()
            (run_dir / "error.log").write_text(trace, encoding="utf-8")
            result = RunResult(
                job=job, ok=False, status="error", run_dir=run_dir,
                scene_dir=ctx.scene_dir if ctx else None,
                mesh_path=ctx.mesh_path if ctx else None,
                artifacts=artifacts, stages=stages_log, reasoning=policy.summary(),
                notes=notes, error=error,
            )
            save_json(run_dir / "run.json", result.to_dict())
            return result

    # -- repair loop -------------------------------------------------------

    def _gate_repair(
        self,
        ctx: StageContext,
        job: JobSpec,
        policy: ReasoningPolicy,
        planner: Planner,
        local: LocalOps,
        req: GenerationRequest,
        run_dir: Path,
        profile_name: str,
        emit: ProgressFn,
    ) -> list[dict[str, Any]]:
        rounds: list[dict[str, Any]] = []
        if not self.allow_repair or ctx.qa is None or ctx.qa.passed:
            return rounds
        previous_score: float | None = ctx.qa.score
        for round_index in range(job.budget.max_repair_rounds):
            if ctx.qa is None or ctx.qa.passed:
                break
            decision = planner.repair_decision(ctx.qa, policy, failures=round_index)
            emit({"event": "repair_decision", "round": round_index + 1, "actions": decision.actions, "source": decision.source})
            if not decision.actions:
                rounds.append({"round": round_index + 1, "actions": [], "source": decision.source, "reason": decision.reason, "skipped": True})
                break
            repair_dir = run_dir / "repairs" / f"round_{round_index + 1}"
            sub = StageContext(
                workdir=repair_dir,
                job=job,
                stage=StageSpec(id=f"repair_round_{round_index + 1}", action="repair", backend="local"),
                artifacts=list(ctx.artifacts),
                mesh_path=ctx.mesh_path,
                scene_dir=ctx.scene_dir,
                cad_path=ctx.cad_path,
                qa=ctx.qa,
            )
            try:
                result = local.execute("repair", req, {"actions": decision.actions, "profile": profile_name}, sub)
                if result.metadata.get("scene_dir"):
                    normalize_result_to_scene(result, req, sub)
                    ctx.scene_dir = sub.scene_dir
                    ctx.mesh_path = sub.mesh_path
                    ctx.workdir = sub.workdir
                    ctx.artifacts = sub.artifacts
                    for art in result.artifacts:
                        if not any(a.path == art.path for a in ctx.artifacts):
                            ctx.artifacts.append(art)
                    ctx.qa = local.evaluate(ctx, profile_name, persist=False)
                applied = result.metadata.get("applied", decision.actions)
            except Exception as exc:
                rounds.append({"round": round_index + 1, "actions": decision.actions, "source": decision.source, "error": f"{type(exc).__name__}: {exc}"[:200]})
                break
            rounds.append(
                {
                    "round": round_index + 1, "actions": decision.actions, "source": decision.source,
                    "applied": applied, "skipped": result.metadata.get("skipped", []),
                    "notes": result.metadata.get("notes", []),
                    "score": ctx.qa.score if ctx.qa else None,
                    "passed": ctx.qa.passed if ctx.qa else None,
                }
            )
            stop, reason = policy.should_stop(
                qa=ctx.qa, round_index=round_index + 1, previous_score=previous_score
            )
            rounds[-1]["stop_reason"] = reason
            previous_score = ctx.qa.score if ctx.qa else previous_score
            if stop:
                break
        ctx.workdir = run_dir
        return rounds
