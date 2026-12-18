"""Capability registry: the only place that knows which model can do what.

Selection is deterministic and explainable. The LLM may *request* a capability,
but it cannot invent a backend or bypass a license/VRAM constraint.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

import yaml

from .config import Settings
from .schema import BackendSpec, Constraints, LicenseClass, TaskKind

TASK_TO_PIPELINE: dict[TaskKind, str] = {
    TaskKind.FACE: "face_avatar",
    TaskKind.BODY: "body_avatar",
    TaskKind.HARD_SURFACE: "hard_surface_cad",
    TaskKind.GENERAL_OBJECT: "general_object",
    TaskKind.SCENE: "scene_assembly",
}

LICENSE_BONUS = {
    LicenseClass.PERMISSIVE: 0.20,
    LicenseClass.RESTRICTED: 0.10,
    LicenseClass.COPYLEFT: 0.05,
    LicenseClass.NONCOMMERCIAL: 0.0,
    LicenseClass.UNKNOWN: 0.0,
}


@dataclass(frozen=True)
class RankedBackend:
    spec: BackendSpec
    score: float
    reason: str


class Registry:
    def __init__(
        self,
        settings: Settings,
        backends: dict[str, BackendSpec],
        pipelines: dict[str, dict[str, Any]],
        qa_profiles: dict[str, dict[str, Any]],
        deepseek: dict[str, Any],
        version: str,
    ) -> None:
        self.settings = settings
        self.backends = backends
        self.pipelines = pipelines
        self.qa_profiles = qa_profiles
        self.deepseek = deepseek
        self.version = version

    @classmethod
    def load(cls, settings: Settings | None = None) -> "Registry":
        settings = settings or Settings.load()
        raw_backends = _read_yaml(settings.config("backends.yaml"))
        raw_pipelines = _read_yaml(settings.config("pipelines.yaml"))
        raw_qa = _read_yaml(settings.config("qa_profiles.yaml"))
        raw_ds = _read_yaml(settings.config("deepseek.yaml"))

        backends: dict[str, BackendSpec] = {}
        for name, payload in (raw_backends.get("backends") or {}).items():
            backends[name] = BackendSpec(**payload)

        digest = hashlib.sha256()
        for name in ("backends.yaml", "pipelines.yaml", "qa_profiles.yaml", "deepseek.yaml"):
            path = settings.config(name)
            if path.exists():
                digest.update(path.read_bytes())

        return cls(
            settings=settings,
            backends=backends,
            pipelines=raw_pipelines.get("pipelines") or {},
            qa_profiles=raw_qa.get("profiles") or {},
            deepseek=raw_ds,
            version=digest.hexdigest()[:16],
        )

    # -- queries ---------------------------------------------------------

    def get_backend(self, name: str) -> BackendSpec:
        if name not in self.backends:
            raise KeyError(f"unknown backend: {name!r}")
        return self.backends[name]

    def pipeline_for(self, task: TaskKind) -> dict[str, Any]:
        name = TASK_TO_PIPELINE[task]
        if name not in self.pipelines:
            raise KeyError(f"pipeline {name!r} is not configured")
        return self.pipelines[name]

    def qa_profile(self, name: str) -> dict[str, Any]:
        return self.qa_profiles.get(name) or self.qa_profiles.get("general") or {}

    def select(
        self,
        task: str | TaskKind,
        *,
        constraints: Constraints | None = None,
        prefer: Iterable[str] = (),
        exclude: Iterable[str] = (),
        include_mock: bool = True,
    ) -> list[RankedBackend]:
        """Rank backends for a task.

        Hard filters run before scoring: license, VRAM, modality. A higher
        quality model that the user cannot legally ship is not a candidate.
        """
        constraints = constraints or Constraints()
        task_name = task.value if isinstance(task, TaskKind) else str(task)
        excluded = set(exclude)
        preferred = list(prefer)
        ranked: list[RankedBackend] = []

        for name, spec in self.backends.items():
            if name in excluded:
                continue
            if spec.kind == "mock" and not include_mock:
                continue
            if task_name not in spec.tasks:
                continue
            if constraints.commercial_use and spec.commercial_ok != "yes":
                continue
            if constraints.max_vram_gb is not None and spec.vram_gb > constraints.max_vram_gb:
                continue
            score = spec.quality * 0.55 + spec.speed * 0.25 + LICENSE_BONUS[spec.license_class]
            reason = (
                f"quality={spec.quality:.2f} speed={spec.speed:.2f} "
                f"license={spec.license_class.value} vram={spec.vram_gb:g}GB"
            )
            if name in preferred:
                score += 1.0 - 0.01 * preferred.index(name)
                reason = "preferred; " + reason
            ranked.append(RankedBackend(spec=spec, score=round(score, 4), reason=reason))

        ranked.sort(key=lambda item: item.score, reverse=True)
        return ranked

    def candidate_names(
        self,
        task: str | TaskKind,
        *,
        constraints: Constraints | None = None,
        prefer: Iterable[str] = (),
        exclude: Iterable[str] = (),
        include_mock: bool = True,
    ) -> list[str]:
        return [
            item.spec.display_name
            for item in self.select(
                task,
                constraints=constraints,
                prefer=prefer,
                exclude=exclude,
                include_mock=include_mock,
            )
        ]

    def backend_names_for(self, stage_backends: list[str], constraints: Constraints) -> list[str]:
        """Expand a pipeline's ordered backend list, dropping illegal options.

        Explicit pipeline order is respected; the registry only removes
        candidates that violate a hard constraint (license/VRAM).
        """
        names: list[str] = []
        for name in stage_backends:
            if name == "local":
                names.append(name)
                continue
            spec = self.backends.get(name)
            if spec is None:
                continue
            if constraints.commercial_use and spec.commercial_ok != "yes":
                continue
            if constraints.max_vram_gb is not None and spec.vram_gb > constraints.max_vram_gb:
                continue
            names.append(name)
        return names

    def table(self) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for name, spec in self.backends.items():
            rows.append(
                {
                    "id": name,
                    "name": spec.display_name,
                    "kind": spec.kind,
                    "upstream": spec.upstream or "-",
                    "license": spec.license,
                    "commercial_ok": spec.commercial_ok,
                    "vram_gb": spec.vram_gb,
                    "quality": spec.quality,
                    "tasks": ",".join(spec.tasks),
                }
            )
        return rows


def _read_yaml(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise FileNotFoundError(f"missing config: {path}")
    with path.open("r", encoding="utf-8") as handle:
        data = yaml.safe_load(handle) or {}
    if not isinstance(data, dict):
        raise ValueError(f"{path} must contain a mapping")
    return data
