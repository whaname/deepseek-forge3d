"""Reasoning budget: make deliberation a cost centre, not a personality.

DeepSeek V4.x turns thinking ON by default. That is excellent for hard
debugging and terrible for a routing decision that a 20-line rule already
settles. Forge3D therefore maps every stage to an explicit effort level, caps
the number of calls/tokens/seconds, and only escalates when QA evidence says
the cheap attempt failed.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

from ..schema import Budget, Effort, QAReport

EFFORT_ORDER = [Effort.NONE, Effort.LOW, Effort.HIGH, Effort.MAX]


class BudgetExhausted(RuntimeError):
    pass


@dataclass
class TraceEntry:
    stage: str
    effort: str
    model: str
    reason: str
    latency_s: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0
    reasoning_tokens: int = 0
    cached: bool = False
    ok: bool = True


@dataclass
class ReasoningTrace:
    entries: list[TraceEntry] = field(default_factory=list)
    started_at: float = field(default_factory=time.monotonic)

    @property
    def llm_calls(self) -> int:
        return sum(1 for entry in self.entries if not entry.cached)

    @property
    def reasoning_tokens(self) -> int:
        return sum(entry.reasoning_tokens for entry in self.entries)

    @property
    def elapsed_s(self) -> float:
        return time.monotonic() - self.started_at

    def add(self, entry: TraceEntry) -> None:
        self.entries.append(entry)

    def to_dict(self) -> dict[str, Any]:
        return {
            "llm_calls": self.llm_calls,
            "reasoning_tokens": self.reasoning_tokens,
            "elapsed_s": round(self.elapsed_s, 3),
            "entries": [entry.__dict__ for entry in self.entries],
        }


class ReasoningPolicy:
    """Deterministic effort selection + hard budget enforcement."""

    def __init__(
        self,
        budget: Budget,
        stage_effort: dict[str, str] | None = None,
        escalation: list[dict[str, Any]] | None = None,
        default_model: str = "deepseek-flash",
        fallback_model: str = "deepseek-v4-pro",
        trace: ReasoningTrace | None = None,
    ) -> None:
        self.budget = budget
        self.stage_effort = stage_effort or {}
        self.escalation = escalation or []
        self.default_model = default_model
        self.fallback_model = fallback_model
        self.trace = trace or ReasoningTrace()
        self._calls = 0
        self._reasoning_tokens = 0
        self._started = time.monotonic()

    @classmethod
    def from_config(cls, config: dict[str, Any], budget: Budget | None = None) -> "ReasoningPolicy":
        policy = config.get("policy") or {}
        raw_budget = dict(policy.get("budgets") or {})
        if budget is not None:
            raw_budget = {**raw_budget, **budget.model_dump()}
        allowed_fields = set(Budget.model_fields)
        raw_budget = {k: v for k, v in raw_budget.items() if k in allowed_fields}
        api = config.get("api") or {}
        return cls(
            budget=Budget(**raw_budget),
            stage_effort=policy.get("stage_effort") or {},
            escalation=policy.get("escalation") or [],
            default_model=api.get("default_model", "deepseek-flash"),
            fallback_model=api.get("fallback_model", "deepseek-v4-pro"),
        )

    # -- effort selection ------------------------------------------------

    def effort_for(
        self,
        stage: str,
        *,
        failures: int = 0,
        ambiguity: float = 0.0,
        complexity: float = 0.0,
    ) -> Effort:
        base = Effort(str(self.stage_effort.get(stage, "none")))

        if stage in {"route", "compile", "explain"}:
            if ambiguity >= 0.6:
                base = Effort.LOW
        elif stage == "plan":
            if ambiguity >= 0.5 or complexity >= 0.7:
                base = Effort.LOW
        elif stage in {"repair_plan", "critic"}:
            # Escalate on failures, never silently downgrade the configured floor.
            if failures >= 1:
                base = max(base, Effort.LOW, key=EFFORT_ORDER.index)
            if failures >= 2:
                base = max(base, Effort.HIGH, key=EFFORT_ORDER.index)

        if failures >= 3 and self.budget.effort_cap is Effort.MAX:
            base = Effort.MAX

        return self.budget.capped(base)

    def model_for(self, stage: str, failures: int = 0) -> str:
        if failures >= 2:
            return self.fallback_model
        for rule in self.escalation:
            if failures >= int(rule.get("after_failures", 99)):
                return str(rule.get("model") or self.default_model)
        return self.default_model

    # -- budget ----------------------------------------------------------

    @property
    def llm_calls(self) -> int:
        return self._calls

    @property
    def remaining_calls(self) -> int:
        return max(0, self.budget.max_llm_calls - self._calls)

    def elapsed_s(self) -> float:
        return time.monotonic() - self._started

    def allow(self, stage: str) -> bool:
        if self._calls >= self.budget.max_llm_calls:
            return False
        if self.elapsed_s() >= self.budget.deadline_s:
            return False
        if self._reasoning_tokens >= self.budget.max_reasoning_tokens:
            return False
        return True

    def begin(self, stage: str) -> None:
        if not self.allow(stage):
            raise BudgetExhausted(
                f"reasoning budget exhausted before {stage!r}: "
                f"calls={self._calls}/{self.budget.max_llm_calls}, "
                f"reasoning_tokens={self._reasoning_tokens}/{self.budget.max_reasoning_tokens}, "
                f"elapsed={self.elapsed_s():.1f}s/{self.budget.deadline_s:.0f}s"
            )

    def record(
        self,
        *,
        stage: str,
        effort: Effort,
        model: str,
        reason: str,
        latency_s: float = 0.0,
        input_tokens: int = 0,
        output_tokens: int = 0,
        reasoning_tokens: int = 0,
        cached: bool = False,
        ok: bool = True,
    ) -> None:
        if not cached:
            self._calls += 1
            self._reasoning_tokens += max(0, reasoning_tokens)
        self.trace.add(
            TraceEntry(
                stage=stage,
                effort=effort.value,
                model=model,
                reason=reason,
                latency_s=round(latency_s, 3),
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                reasoning_tokens=reasoning_tokens,
                cached=cached,
                ok=ok,
            )
        )

    # -- stopping --------------------------------------------------------

    def should_stop(
        self,
        *,
        qa: QAReport | None,
        round_index: int,
        previous_score: float | None,
        confidence: float = 0.0,
    ) -> tuple[bool, str]:
        if qa is not None and qa.passed:
            return True, "qa_passed"
        if round_index >= self.budget.max_repair_rounds:
            return True, "max_repair_rounds"
        if previous_score is not None and qa is not None:
            if qa.score - previous_score < 0.03:
                return True, "no_improvement"
        if not self.allow("repair_plan"):
            return True, "budget_exhausted"
        if confidence >= 0.85 and round_index == 0:
            return True, "high_confidence_first_pass"
        return False, "continue"

    def summary(self) -> dict[str, Any]:
        return {
            "llm_calls": self._calls,
            "max_llm_calls": self.budget.max_llm_calls,
            "reasoning_tokens": self._reasoning_tokens,
            "max_reasoning_tokens": self.budget.max_reasoning_tokens,
            "elapsed_s": round(self.elapsed_s(), 3),
            "deadline_s": self.budget.deadline_s,
            "trace": self.trace.to_dict(),
        }
