"""Forge3D: a DeepSeek-native conductor for verified 3D specialists."""

from __future__ import annotations

from .schema import (  # noqa: F401
    Artifact,
    BackendSpec,
    Budget,
    Constraints,
    Effort,
    GenerationRequest,
    GenerationResult,
    Intent,
    JobSpec,
    LicenseClass,
    QAReport,
    RigKind,
    Scene,
    TaskKind,
    Units,
)

__version__ = "0.1.0"

__all__ = [
    "Artifact",
    "BackendSpec",
    "Budget",
    "Constraints",
    "Effort",
    "GenerationRequest",
    "GenerationResult",
    "Intent",
    "JobSpec",
    "LicenseClass",
    "QAReport",
    "RigKind",
    "Scene",
    "TaskKind",
    "Units",
    "__version__",
]
