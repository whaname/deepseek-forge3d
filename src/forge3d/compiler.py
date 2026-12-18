"""Compile an Intent + the capability registry into an executable JobSpec.

Compilation is deterministic. The planner may refine *slots* (subject, style,
dimensions), but it cannot add stages, choose an unregistered model, or drop a
QA gate. That property is what lets the stack follow model updates safely.
"""

from __future__ import annotations

import os
from typing import Iterable

from .registry import Registry
from .schema import Budget, Effort, Intent, JobSpec, StageSpec, TaskKind


class TaskCompiler:
    def __init__(self, registry: Registry) -> None:
        self.registry = registry

    def _budget(self, intent: Intent, effort_cap: Effort | None = None) -> Budget:
        policy_cfg = (self.registry.deepseek.get("policy") or {})
        raw = dict(policy_cfg.get("budgets") or {})
        allowed = {k: v for k, v in raw.items() if k in Budget.model_fields}
        if effort_cap is not None:
            allowed["effort_cap"] = effort_cap
        budget = Budget(**allowed)
        if intent.complexity >= 0.7:
            # Complex requests earn more room, but still bounded.
            budget.max_llm_calls += 2
            budget.max_reasoning_tokens = min(8192, budget.max_reasoning_tokens * 2)
            budget.deadline_s += 120.0
        return budget

    def compile(
        self,
        intent: Intent,
        *,
        effort_cap: Effort | None = None,
        exclude: Iterable[str] = (),
        prefer: Iterable[str] = (),
        planning_mode: str = "template",
    ) -> JobSpec:
        pipeline = self.registry.pipeline_for(intent.kind)
        constraints = intent.constraints
        budget = self._budget(intent, effort_cap)
        excluded = set(exclude)
        preferred = [name for name in prefer]
        disable_mock = os.environ.get("FORGE3D_DISABLE_MOCK", "").lower() in {"1", "true", "yes"}

        pipeline_name = self.registry.pipeline_for(intent.kind)
        notes: list[str] = [
            f"pipeline={pipeline_name}",
            f"registry={self.registry.version}",
            f"constraints: units={constraints.units.value}, watertight={constraints.watertight}, "
            f"rig={constraints.rig.value if constraints.rig else 'none'}, commercial={constraints.commercial_use}",
        ]
        stages: list[StageSpec] = []
        feasible = True
        infeasible_reason = ""
        previous_id: str | None = None

        for raw in pipeline.get("stages") or []:
            stage_id = str(raw.get("id") or raw.get("action"))
            action = str(raw.get("action") or stage_id)
            optional = bool(raw.get("optional", False))
            declared = [str(item) for item in (raw.get("backends") or [])]

            candidates = self.registry.backend_names_for(declared, constraints)
            if disable_mock:
                candidates = [name for name in candidates if name != "mock"]
            if excluded:
                candidates = [name for name in candidates if name not in excluded]
            if preferred:
                # Only promote explicitly preferred backends that are legal here.
                front = [name for name in preferred if name in candidates]
                rest = [name for name in candidates if name not in front]
                candidates = front + rest

            if not candidates:
                if optional:
                    notes.append(f"stage {stage_id}: skipped (no legal backend)")
                    continue
                feasible = False
                infeasible_reason = (
                    f"no legal backend for required stage {stage_id!r}; "
                    f"declared={declared}, commercial={constraints.commercial_use}, "
                    f"max_vram_gb={constraints.max_vram_gb}"
                )
                notes.append(infeasible_reason)
                break

            params = dict(raw.get("params") or {})
            if action == "qa":
                params.setdefault("profile", pipeline.get("qa_profile", "general"))

            stages.append(
                StageSpec(
                    id=stage_id,
                    action=action,
                    backend=candidates[0],
                    fallbacks=candidates[1:],
                    params=params,
                    optional=optional,
                    depends_on=[previous_id] if previous_id else [],
                    gate=action in {"qa", "validate", "validate_cad"},
                )
            )
            previous_id = stage_id
            notes.append(
                f"stage {stage_id}: {candidates[0]}"
                + (f" -> {' -> '.join(candidates[1:])}" if len(candidates) > 1 else "")
            )

        return JobSpec(
            intent=intent,
            pipeline=_pipeline_name(self.registry, intent.kind),
            stages=stages,
            budget=budget,
            registry_version=self.registry.version,
            planning_mode=planning_mode,  # type: ignore[arg-type]
            feasible=feasible,
            infeasible_reason=infeasible_reason,
            notes=notes,
        )


def _pipeline_name(registry: Registry, kind: TaskKind) -> str:
    from .registry import TASK_TO_PIPELINE

    return TASK_TO_PIPELINE[kind]
