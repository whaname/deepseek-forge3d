"""Local, deterministic operations: QA, repair, validate, convert, segment.

These are not backends in the registry; the compiler emits the literal
`local` candidate for them and the executor routes them here.
"""

from __future__ import annotations

import time
import trimesh

from ..qa import apply_repairs, auto_actions, evaluate_scene, report_to_markdown
from ..schema import (
    Artifact,
    GenerationRequest,
    GenerationResult,
    Node,
    QAReport,
    Scene,
)
from ..scene import load_scene, save_json
from ..topology import split_components
from .base import BackendError, StageContext, UnsupportedAction, result_from_scene


class LocalOps:
    def __init__(self, registry) -> None:
        self.registry = registry

    def has_step(self, ctx: StageContext) -> bool:
        if ctx.cad_path and ctx.cad_path.exists():
            return True
        return any(
            art.kind in {"cad", "step"} and art.format.lower() in {"step", "stp"}
            for art in ctx.artifacts
        )

    def evaluate(self, ctx: StageContext, profile_name: str, *, persist: bool = True) -> QAReport:
        profile = self.registry.qa_profile(profile_name)
        target = ctx.scene_dir if ctx.scene_dir else ctx.mesh_path
        if target is None:
            raise BackendError("nothing to evaluate: no scene or mesh in context")
        report = evaluate_scene(
            target,
            profile_name=profile_name,
            profile=profile,
            constraints=ctx.job.intent.constraints,
            has_step=self.has_step(ctx),
        )
        ctx.qa = report
        if persist:
            qa_dir = ctx.workdir / "qa"
            qa_dir.mkdir(parents=True, exist_ok=True)
            save_json(qa_dir / "report.json", report.model_dump(mode="json"))
            (qa_dir / "report.md").write_text(report_to_markdown(report), encoding="utf-8")
        return report

    def execute(self, action: str, req: GenerationRequest, params: dict, ctx: StageContext) -> GenerationResult:
        started = time.monotonic()
        ctx.workdir.mkdir(parents=True, exist_ok=True)

        if action == "qa":
            profile_name = str(params.get("profile") or ctx.job.pipeline or "general")
            report = self.evaluate(ctx, profile_name)
            return GenerationResult(
                ok=True,
                backend="local",
                artifacts=[
                    Artifact.from_path(str(ctx.workdir / "qa" / "report.json"), "report", "json"),
                    Artifact.from_path(str(ctx.workdir / "qa" / "report.md"), "report", "md"),
                ],
                metadata={"qa": report.model_dump(mode="json"), "profile": profile_name},
                duration_s=time.monotonic() - started,
            )

        if action == "repair":
            if not ctx.scene_dir:
                raise BackendError("repair needs a scene")
            actions = list(params.get("actions") or [])
            if not actions:  # latest QA or compute a fresh one
                if ctx.qa is None:
                    self.evaluate(ctx, str(params.get("profile") or "general"), persist=True)
                assert ctx.qa is not None
                actions = list(ctx.qa.suggested_repairs) or auto_actions(
                    [finding.code for finding in ctx.qa.findings]
                )
            if not actions:
                return GenerationResult(ok=True, backend="local", metadata={"passthrough": True, "note": "no repairs suggested"}, duration_s=time.monotonic() - started)
            out_dir = ctx.workdir / "repaired_scene"
            outcome = apply_repairs(
                ctx.scene_dir,
                actions,
                constraints=req.constraints,
                profile_name=str(params.get("profile") or "general"),
                out_dir=out_dir,
            )
            scene, meshes = load_scene(outcome.scene_dir)
            result = result_from_scene(
                "local-repair",
                scene,
                meshes,
                ctx.workdir / "repaired_export",
                metadata={
                    "scene_dir": str(outcome.scene_dir),
                    "applied": outcome.applied,
                    "skipped": outcome.skipped,
                    "notes": outcome.notes,
                },
            )
            result.duration_s = time.monotonic() - started
            return result

        if action == "validate_cad":
            if not ctx.scene_dir:
                raise BackendError("validate_cad needs a scene")
            has_step = self.has_step(ctx)
            notes: list[str] = []
            if params.get("require_step", True) and not has_step:
                notes.append("STEP artifact missing; only tessellated geometry available")
            profile_name = "hard_surface"
            report = self.evaluate(ctx, profile_name)
            return GenerationResult(
                ok=True,
                backend="local",
                metadata={"has_step": has_step, "notes": notes, "qa": report.model_dump(mode="json")},
                duration_s=time.monotonic() - started,
            )

        if action in {"segment", "assemble", "retopo"}:
            if action == "retopo":
                return GenerationResult(
                    ok=True,
                    backend="local",
                    metadata={"passthrough": True, "note": "retopo no-op on CPU; configure the blender backend to decimate"},
                    duration_s=time.monotonic() - started,
                )
            if ctx.scene_dir and (ctx.scene_dir / "scene.json").exists():
                return GenerationResult(
                    ok=True,
                    backend="local",
                    metadata={"passthrough": True, "note": f"{action}: scene already structured; nothing to do"},
                    duration_s=time.monotonic() - started,
                )
            if action == "segment" and ctx.mesh_path:
                mesh = trimesh.load(str(ctx.mesh_path), force="mesh")
                if not isinstance(mesh, trimesh.Trimesh):
                    raise BackendError("segment: only single-mesh inputs are supported locally")
                parts = split_components(mesh)[:64]
                scene = Scene(units=req.constraints.units)
                meshes: dict[str, trimesh.Trimesh] = {}
                for index, part in enumerate(parts, start=1):
                    nid = f"part_{index}"
                    scene.nodes.append(Node(id=nid, name=nid, type="mesh", semantic="part"))
                    meshes[nid] = part
                result = result_from_scene("local-segment", scene, meshes, ctx.workdir / "segmented")
                result.duration_s = time.monotonic() - started
                return result
            raise BackendError(f"{action}: no scene available")

        if action == "convert":
            if not ctx.mesh_path:
                raise BackendError("convert needs a mesh")
            formats = params.get("formats") or req.constraints.exports or ["glb"]
            mesh = trimesh.load(str(ctx.mesh_path), force="mesh")
            if not isinstance(mesh, trimesh.Trimesh):
                raise BackendError("convert: combined mesh is not a Trimesh")
            out_dir = ctx.workdir / "converted"
            out_dir.mkdir(parents=True, exist_ok=True)
            artifacts: list[Artifact] = []
            for fmt in formats:
                fmt = str(fmt).lower()
                if fmt in {"step", "stp", "usd", "usdz", "fbx"}:
                    continue  # needs CAD/Blender backend
                target = out_dir / f"asset.{fmt}"
                try:
                    mesh.export(str(target))
                    if target.exists():
                        artifacts.append(Artifact.from_path(str(target), "mesh", fmt))
                except Exception:
                    continue
            return GenerationResult(ok=True, backend="local", artifacts=artifacts, metadata={"formats": [a.format for a in artifacts]}, duration_s=time.monotonic() - started)

        raise UnsupportedAction(f"local ops do not implement {action!r}")
