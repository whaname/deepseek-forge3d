"""Typed contracts shared by every Forge3D module.

The central idea is that no backend talks to another backend directly. Every
backend normalizes into these types, and the executor only moves typed
artifacts between stages. That is what makes swapping a model (or a model
version) a registry change instead of a rewrite.
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class TaskKind(str, Enum):
    FACE = "face"
    BODY = "body"
    HARD_SURFACE = "hard_surface"
    GENERAL_OBJECT = "general_object"
    SCENE = "scene"


class Units(str, Enum):
    M = "m"
    CM = "cm"
    MM = "mm"


class UpAxis(str, Enum):
    Y = "Y"
    Z = "Z"


class Effort(str, Enum):
    NONE = "none"
    LOW = "low"
    HIGH = "high"
    MAX = "max"


class LicenseClass(str, Enum):
    PERMISSIVE = "permissive"
    RESTRICTED = "restricted"
    NONCOMMERCIAL = "noncommercial"
    COPYLEFT = "copyleft"
    UNKNOWN = "unknown"


class RigKind(str, Enum):
    NONE = "none"
    SMPLX = "smplx"
    MHR = "mhr"
    FLAME = "flame"
    ARKIT = "arkit"
    MIXAMO = "mixamo"
    AUTO = "auto"


class Reference(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["image", "video", "pointcloud", "mesh", "text"] = "image"
    path: str = ""
    weight: float = 1.0
    note: str = ""


class Constraints(BaseModel):
    """Hard requirements. These are checked, not "considered"."""

    model_config = ConfigDict(extra="forbid")

    units: Units = Units.M
    target_units: Units | None = None
    target_height_m: float | None = None
    dimensions_mm: dict[str, float] = Field(default_factory=dict)
    watertight: bool = True
    rig: RigKind | None = None
    pbr: bool = True
    part_aware: bool = False
    tolerance_mm: float | None = None
    max_triangles: int | None = None
    commercial_use: bool = False
    max_vram_gb: float | None = None
    exports: list[str] = Field(default_factory=lambda: ["glb"])
    seed: int = 0

    @field_validator("dimensions_mm")
    @classmethod
    def _positive_dimensions(cls, value: dict[str, float]) -> dict[str, float]:
        for key, number in value.items():
            if number <= 0:
                raise ValueError(f"dimension {key!r} must be positive")
        return value

    @field_validator("exports")
    @classmethod
    def _normalize_exports(cls, value: list[str]) -> list[str]:
        return sorted({item.lower().lstrip(".") for item in value if item})


class Intent(BaseModel):
    """The router's output. Small, typed, and safe to cache."""

    model_config = ConfigDict(extra="forbid")

    raw: str
    kind: TaskKind
    subject: str = ""
    style: str = ""
    references: list[Reference] = Field(default_factory=list)
    constraints: Constraints = Field(default_factory=Constraints)
    confidence: float = 0.8
    complexity: float = 0.2
    locale: str = "auto"
    tags: list[str] = Field(default_factory=list)
    rationale: str = ""

    @field_validator("confidence", "complexity")
    @classmethod
    def _unit_interval(cls, value: float) -> float:
        return max(0.0, min(1.0, value))

    def cache_key(self) -> str:
        payload = self.model_dump_json(exclude={"rationale"})
        return sha256_text(payload)


class Budget(BaseModel):
    """A hard cap on deliberation. Exhaustion is a normal, handled state."""

    model_config = ConfigDict(extra="forbid")

    max_llm_calls: int = 4
    max_reasoning_tokens: int = 2048
    max_output_tokens: int = 4096
    deadline_s: float = 180.0
    max_repair_rounds: int = 2
    effort_cap: Effort = Effort.HIGH

    def capped(self, effort: Effort) -> Effort:
        order = [Effort.NONE, Effort.LOW, Effort.HIGH, Effort.MAX]
        return effort if order.index(effort) <= order.index(self.effort_cap) else self.effort_cap


class StageSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    action: str
    backend: str
    fallbacks: list[str] = Field(default_factory=list)
    params: dict[str, Any] = Field(default_factory=dict)
    optional: bool = False
    depends_on: list[str] = Field(default_factory=list)
    gate: bool = False

    def candidates(self) -> list[str]:
        seen: list[str] = []
        for name in [self.backend, *self.fallbacks]:
            if name and name not in seen:
                seen.append(name)
        return seen


class JobSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(default_factory=lambda: new_id("job"))
    intent: Intent
    pipeline: str
    stages: list[StageSpec] = Field(default_factory=list)
    budget: Budget = Field(default_factory=Budget)
    created_at: str = Field(default_factory=utcnow)
    registry_version: str = ""
    planning_mode: Literal["template", "slots", "llm"] = "template"
    feasible: bool = True
    infeasible_reason: str = ""
    notes: list[str] = Field(default_factory=list)


class Artifact(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(default_factory=lambda: new_id("art"))
    kind: Literal["mesh", "scene", "cad", "step", "texture", "render", "report", "code", "params", "other"]
    path: str
    format: str
    bytes: int = 0
    sha256: str = ""
    metadata: dict[str, Any] = Field(default_factory=dict)

    @classmethod
    def from_path(cls, path: str, kind: str, fmt: str = "", **metadata: Any) -> "Artifact":
        from pathlib import Path

        p = Path(path)
        digest = ""
        if p.exists() and p.is_file():
            digest = hashlib.sha256(p.read_bytes()).hexdigest()
        return cls(
            kind=kind,  # type: ignore[arg-type]
            path=str(p),
            format=fmt or p.suffix.lstrip(".").lower(),
            bytes=p.stat().st_size if p.exists() and p.is_file() else 0,
            sha256=digest,
            metadata=metadata,
        )


class GenerationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    task: TaskKind
    prompt: str = ""
    image_path: str | None = None
    references: list[Reference] = Field(default_factory=list)
    params: dict[str, Any] = Field(default_factory=dict)
    output_dir: str = ""
    seed: int = 0
    constraints: Constraints = Field(default_factory=Constraints)


class GenerationResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ok: bool = True
    backend: str = ""
    artifacts: list[Artifact] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)
    duration_s: float = 0.0
    error: str = ""


class BackendSpec(BaseModel):
    """One row of configs/backends.yaml."""

    model_config = ConfigDict(extra="allow")

    display_name: str
    kind: Literal["mock", "http", "command", "cadquery", "blender"]
    upstream: str | None = None
    commit: str | None = None
    license: str = "unknown"
    license_class: LicenseClass = LicenseClass.UNKNOWN
    commercial_ok: str = "review"
    region_restrictions: list[str] = Field(default_factory=list)
    tasks: list[str] = Field(default_factory=list)
    modalities: list[str] = Field(default_factory=list)
    outputs: list[str] = Field(default_factory=list)
    vram_gb: float = 0.0
    quality: float = 0.5
    speed: float = 0.5
    endpoint_env: str | None = None
    default_endpoint: str | None = None
    command: list[str] = Field(default_factory=list)
    notes: str = ""

    @field_validator("commercial_ok", mode="before")
    @classmethod
    def _normalize_commercial(cls, value: Any) -> str:
        if value is True:
            return "yes"
        if value is False:
            return "no"
        return str(value).lower()


class QAFinding(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str
    severity: Literal["info", "warn", "error", "critical"] = "warn"
    message: str
    node: str = ""
    suggestion: str = ""


class QACheck(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    score: float
    passed: bool
    weight: float = 0.0
    detail: str = ""
    metrics: dict[str, Any] = Field(default_factory=dict)


class QAReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    profile: str
    score: float
    passed: bool
    threshold: float
    checks: list[QACheck] = Field(default_factory=list)
    findings: list[QAFinding] = Field(default_factory=list)
    metrics: dict[str, Any] = Field(default_factory=dict)
    suggested_repairs: list[str] = Field(default_factory=list)
    created_at: str = Field(default_factory=utcnow)

    def critical_findings(self) -> list[QAFinding]:
        return [item for item in self.findings if item.severity == "critical"]


# ---------------------------------------------------------------------------
# Canonical Scene IR
# ---------------------------------------------------------------------------


def identity_matrix() -> list[list[float]]:
    return [
        [1.0, 0.0, 0.0, 0.0],
        [0.0, 1.0, 0.0, 0.0],
        [0.0, 0.0, 1.0, 0.0],
        [0.0, 0.0, 0.0, 1.0],
    ]


class MeshRef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    uri: str
    format: str = "glb"
    bbox_min: list[float] | None = None
    bbox_max: list[float] | None = None
    vertices: int | None = None
    faces: int | None = None
    watertight: bool | None = None
    materials: list[str] = Field(default_factory=list)


class Joint(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    parent: str | None = None
    position: list[float] = Field(default_factory=lambda: [0.0, 0.0, 0.0])
    rotation: list[float] = Field(default_factory=lambda: [0.0, 0.0, 0.0, 1.0])

    @field_validator("position")
    @classmethod
    def _position_len(cls, value: list[float]) -> list[float]:
        if len(value) != 3:
            raise ValueError("joint position must have 3 components")
        return value


class Rig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: RigKind = RigKind.NONE
    joints: list[Joint] = Field(default_factory=list)
    blendshapes: list[str] = Field(default_factory=list)
    skin: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class Material(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str = ""
    base_color: list[float] = Field(default_factory=lambda: [0.8, 0.8, 0.8, 1.0])
    metallic: float = 0.0
    roughness: float = 0.5
    alpha: float = 1.0
    textures: dict[str, str] = Field(default_factory=dict)


class Node(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str = ""
    type: Literal["mesh", "group", "joint", "light", "camera"] = "mesh"
    parent: str | None = None
    transform: list[list[float]] = Field(default_factory=identity_matrix)
    mesh: MeshRef | None = None
    materials: list[str] = Field(default_factory=list)
    semantic: str = ""
    rig: Rig | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("transform")
    @classmethod
    def _matrix_4x4(cls, value: list[list[float]]) -> list[list[float]]:
        if len(value) != 4 or any(len(row) != 4 for row in value):
            raise ValueError("transform must be a 4x4 matrix")
        return value


class Provenance(BaseModel):
    model_config = ConfigDict(extra="forbid")

    backend: str
    upstream: str | None = None
    commit: str | None = None
    license: str = "unknown"
    prompt: str = ""
    seed: int = 0
    created_at: str = Field(default_factory=utcnow)
    runtime_s: float = 0.0
    params: dict[str, Any] = Field(default_factory=dict)


class Scene(BaseModel):
    """Portable asset bundle. Mesh bytes live beside this file; this is the graph."""

    model_config = ConfigDict(extra="forbid")

    version: str = "1.0"
    id: str = Field(default_factory=lambda: new_id("scene"))
    units: Units = Units.M
    up_axis: UpAxis = UpAxis.Y
    nodes: list[Node] = Field(default_factory=list)
    materials: dict[str, Material] = Field(default_factory=dict)
    provenance: list[Provenance] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)

    def mesh_nodes(self) -> list[Node]:
        return [node for node in self.nodes if node.type == "mesh"]

    def find(self, node_id: str) -> Node | None:
        return next((node for node in self.nodes if node.id == node_id), None)

    def bounds(self) -> tuple[list[float], list[float]] | None:
        lows: list[list[float]] = []
        highs: list[list[float]] = []
        for node in self.mesh_nodes():
            if node.mesh and node.mesh.bbox_min and node.mesh.bbox_max:
                lows.append(node.mesh.bbox_min)
                highs.append(node.mesh.bbox_max)
        if not lows:
            return None
        low = [min(vec[i] for vec in lows) for i in range(3)]
        high = [max(vec[i] for vec in highs) for i in range(3)]
        return low, high

    def height_m(self) -> float | None:
        bounds = self.bounds()
        if not bounds:
            return None
        low, high = bounds
        return high[1] - low[1]
