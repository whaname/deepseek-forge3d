"""FastAPI surface. Optional extra: pip install 'forge3d[server]'.

Endpoints:
  GET  /health
  GET  /v1/capabilities
  POST /v1/plan
  POST /v1/jobs          (synchronous; heavy runs should use a worker queue)
  GET  /v1/jobs/{job_id}
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .. import __version__
from ..compiler import TaskCompiler
from ..config import Settings
from ..executor import Executor
from ..llm.deepseek import DeepSeekClient
from ..planner import Planner
from ..reasoning.cache import JsonCache
from ..reasoning.policy import ReasoningPolicy
from ..registry import Registry
from ..router import IntentRouter
from ..schema import Constraints, Effort, Reference


def create_app(registry: Registry | None = None, settings: Settings | None = None):
    try:
        from fastapi import FastAPI, HTTPException
        from pydantic import BaseModel, Field
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError("pip install 'forge3d[server]' to run the API") from exc

    settings = settings or Settings.load()
    registry = registry or Registry.load(settings)

    class PlanIn(BaseModel):
        prompt: str
        image_path: str | None = None
        constraints: dict[str, Any] = Field(default_factory=dict)
        fill_slots: bool = False
        allow_llm: bool = True
        effort_cap: str = "high"

    class RunIn(PlanIn):
        backend: str | None = None
        allow_repair: bool = True

    app = FastAPI(title="Forge3D", version=__version__)

    def _plan(payload: PlanIn):
        cache = JsonCache(settings.cache / "llm")
        llm = DeepSeekClient.from_config(registry.deepseek, cache=cache) if payload.allow_llm else None
        policy = ReasoningPolicy.from_config(registry.deepseek)
        refs = [Reference(kind="image", path=payload.image_path)] if payload.image_path else []
        base = Constraints(**payload.constraints) if payload.constraints else None
        intent = IntentRouter(llm=llm).route(payload.prompt, references=refs, constraints=base, policy=policy, allow_llm=payload.allow_llm)
        try:
            effort = Effort(payload.effort_cap.lower())
        except ValueError:
            raise HTTPException(status_code=422, detail="effort_cap must be none|low|high|max")
        job = Planner(registry, llm, cache).plan(intent, policy, fill_slots=payload.fill_slots, effort_cap=effort)
        return job, policy

    @app.get("/health")
    def health() -> dict[str, Any]:
        return {"ok": True, "version": __version__, "registry": registry.version}

    @app.get("/v1/capabilities")
    def capabilities() -> dict[str, Any]:
        return {
            "version": __version__,
            "registry": registry.version,
            "backends": registry.table(),
            "pipelines": list(registry.pipelines.keys()),
            "deepseek": registry.deepseek.get("models") or {},
            "policy": registry.deepseek.get("policy") or {},
        }

    @app.post("/v1/plan")
    def plan(payload: PlanIn) -> dict[str, Any]:
        job, policy = _plan(payload)
        return {"job": job.model_dump(mode="json"), "reasoning": policy.summary()}

    @app.post("/v1/jobs")
    def create_job(payload: RunIn) -> dict[str, Any]:
        cache = JsonCache(settings.cache / "llm")
        llm = DeepSeekClient.from_config(registry.deepseek, cache=cache) if payload.allow_llm else None
        policy = ReasoningPolicy.from_config(registry.deepseek)
        refs = [Reference(kind="image", path=payload.image_path)] if payload.image_path else []
        base = Constraints(**payload.constraints) if payload.constraints else None
        intent = IntentRouter(llm=llm).route(payload.prompt, references=refs, constraints=base, policy=policy, allow_llm=payload.allow_llm)
        try:
            effort = Effort(payload.effort_cap.lower())
        except ValueError:
            raise HTTPException(status_code=422, detail="effort_cap must be none|low|high|max")
        job = Planner(registry, llm, cache).plan(intent, policy, fill_slots=payload.fill_slots, effort_cap=effort)
        if payload.backend:
            job = TaskCompiler(registry).compile(
                intent, effort_cap=effort, prefer=[payload.backend], planning_mode=job.planning_mode
            ).model_copy(update={"id": job.id})
        executor = Executor(registry, settings, allow_llm=payload.allow_llm, allow_repair=payload.allow_repair, llm=llm, cache=cache)
        result = executor.run(job)
        return result.to_dict()

    @app.get("/v1/jobs/{job_id}")
    def get_job(job_id: str) -> dict[str, Any]:
        safe = Path(job_id).name
        path = settings.runs / safe / "run.json"
        if not path.exists():
            raise HTTPException(status_code=404, detail="job not found")
        return json.loads(path.read_text(encoding="utf-8"))

    return app
