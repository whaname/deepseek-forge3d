"""Planner: typed slot filling + repair selection, never pipeline invention."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from .compiler import TaskCompiler
from .llm.deepseek import DeepSeekClient, DeepSeekError
from .llm.prompts import (
    REPAIR_PLAN_SYSTEM,
    REPAIR_SCHEMA,
    SLOT_FILL_SCHEMA,
    SLOT_FILL_SYSTEM,
    vision_prompt,
)
from .reasoning.cache import JsonCache
from .reasoning.policy import BudgetExhausted, ReasoningPolicy
from .registry import Registry
from .schema import Effort, Intent, JobSpec, QAReport

ALLOWED_REPAIRS = [
    "fill_holes",
    "fix_normals",
    "repair_non_manifold",
    "remove_floaters",
    "normalize_scale",
    "center_origin",
    "decimate",
    "assign_material",
]


class SlotFill(BaseModel):
    model_config = ConfigDict(extra="ignore")

    subject: str = ""
    style: str = ""
    dimensions_mm: dict[str, float] = Field(default_factory=dict)
    target_height_m: float | None = None
    part_aware: bool = False
    notes: str = ""
    confidence: float = 0.0


@dataclass
class RepairDecision:
    actions: list[str] = field(default_factory=list)
    source: str = "none"  # "rules" | "llm" | "none"
    reason: str = ""


class Planner:
    def __init__(
        self,
        registry: Registry,
        llm: DeepSeekClient | None = None,
        cache: JsonCache | None = None,
    ) -> None:
        self.registry = registry
        self.compiler = TaskCompiler(registry)
        self.llm = llm
        self.cache = cache

    # -- planning ---------------------------------------------------------

    def plan(
        self,
        intent: Intent,
        policy: ReasoningPolicy,
        *,
        fill_slots: bool = False,
        auto_slots: bool = False,
        effort_cap: Effort | None = None,
    ) -> JobSpec:
        """Compile a template. Optionally let DeepSeek fill *only* typed slots.

        `auto_slots` is off by default: parsed constraints already cover most
        requests, and the cheapest token is the one never generated.
        """
        job = self.compiler.compile(intent, effort_cap=effort_cap, planning_mode="template")
        if not fill_slots and not (auto_slots and self._worth_slots(intent)):
            return job
        if self.llm is None or not self.llm.available or not policy.allow("plan"):
            return job

        try:
            data = self.llm.complete_json(
                stage="plan",
                system=SLOT_FILL_SYSTEM,
                user=(
                    f"Request: {intent.raw}\n"
                    f"Detected kind: {intent.kind.value}\n"
                    f"Hard constraints (do not contradict): {intent.constraints.model_dump_json()}"
                ),
                schema_hint=SLOT_FILL_SCHEMA,
                policy=policy,
                effort=Effort.LOW if intent.complexity >= 0.55 else Effort.NONE,
                max_tokens=int((self.registry.deepseek.get("policy") or {}).get("budgets", {}).get("max_plan_tokens", 500)),
                cache_key=JsonCache.key("slots", intent.raw.strip().lower(), self.registry.version),
            )
            fill = SlotFill.model_validate(data)
        except (DeepSeekError, BudgetExhausted, ValueError, TypeError) as exc:
            job.notes.append(f"slot fill skipped: {type(exc).__name__}")
            return job

        if fill.confidence < 0.35:
            job.notes.append("slot fill rejected: low confidence")
            return job

        merged = intent.model_copy(deep=True)
        if fill.subject:
            merged.subject = fill.subject[:100]
        if fill.style:
            merged.style = fill.style[:60]
        for key, value in fill.dimensions_mm.items():
            if value > 0 and key not in merged.constraints.dimensions_mm:
                merged.constraints.dimensions_mm[key] = float(value)
        if fill.target_height_m and merged.constraints.target_height_m is None:
            merged.constraints.target_height_m = float(fill.target_height_m)
        if fill.part_aware:
            merged.constraints.part_aware = True

        job2 = self.compiler.compile(merged, effort_cap=effort_cap, planning_mode="slots")
        if not job2.feasible:
            job.notes.append("slot-filled job infeasible; kept template")
            return job
        job2.notes.append(f"slots: subject={merged.subject!r} style={merged.style!r}")
        return job2

    @staticmethod
    def _worth_slots(intent: Intent) -> bool:
        return intent.complexity >= 0.6 and len(intent.raw) > 40

    # -- repair selection ---------------------------------------------------

    def repair_decision(
        self,
        qa: QAReport,
        policy: ReasoningPolicy,
        *,
        failures: int = 0,
        allowed: list[str] | None = None,
    ) -> RepairDecision:
        allowed = [item for item in (allowed or ALLOWED_REPAIRS) if item in ALLOWED_REPAIRS]
        mapping = {
            "not_watertight": "fill_holes",
            "non_manifold": "repair_non_manifold",
            "degenerate_faces": "fix_normals",
            "inconsistent_winding": "fix_normals",
            "floaters": "remove_floaters",
            "scale_out_of_range": "normalize_scale",
            "off_center": "center_origin",
            "too_many_triangles": "decimate",
            "no_materials": "assign_material",
        }
        actions: list[str] = []
        for finding in qa.findings:
            action = mapping.get(finding.code)
            if action in allowed and action not in actions:
                actions.append(action)
        if actions:
            return RepairDecision(actions=actions[:2], source="rules", reason="mapped QA findings")

        # Only consult the LLM when rules have nothing to offer and budget allows.
        if (
            not qa.findings
            or self.llm is None
            or not self.llm.available
            or not allowed
            or not policy.allow("repair_plan")
        ):
            return RepairDecision(actions=[], source="none", reason="no mapped repair")

        try:
            data = self.llm.complete_json(
                stage="repair_plan",
                system=REPAIR_PLAN_SYSTEM,
                user=(
                    f"QA findings: {[f.model_dump() for f in qa.findings]}\n"
                    f"Allowed actions: {allowed}\nFailures so far: {failures}"
                ),
                schema_hint=REPAIR_SCHEMA,
                policy=policy,
                failures=failures,
                effort=policy.effort_for("repair_plan", failures=failures),
                max_tokens=200,
            )
            chosen = [str(item) for item in (data.get("actions") or []) if str(item) in allowed][:2]
            return RepairDecision(actions=chosen, source="llm", reason=str(data.get("reason") or "")[:120])
        except (DeepSeekError, BudgetExhausted, ValueError) as exc:
            return RepairDecision(actions=[], source="none", reason=f"llm unavailable: {type(exc).__name__}")

    # -- vision critic (optional) ---------------------------------------------

    def critic(
        self,
        render_path: str | None,
        *,
        subject: str,
        constraints_text: str,
        policy: ReasoningPolicy,
    ) -> dict[str, Any] | None:
        if not render_path or self.llm is None or not self.llm.available:
            return None
        if not policy.allow("critic"):
            return None
        try:
            return self.llm.vision_json(
                render_path,
                prompt=vision_prompt(subject, constraints_text),
                policy=policy,
                stage="critic",
            )
        except (DeepSeekError, BudgetExhausted, OSError) as exc:
            return {"error": f"{type(exc).__name__}: {exc}", "complete": None, "defects": []}
