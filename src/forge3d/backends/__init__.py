"""Backend factory. Registry kind -> concrete adapter."""

from __future__ import annotations

from ..schema import BackendSpec
from .base import Backend, BackendError, StageContext, UnsupportedAction, normalize_result_to_scene, result_from_scene
from .blender_backend import BlenderBackend
from .cadquery_backend import CADQueryBackend, validate_cad_script
from .command_backend import CommandBackend
from .http_backend import HTTPBackend
from .local import LocalOps
from .mock import MockBackend


def build_backend(spec: BackendSpec) -> Backend:
    mapping = {
        "mock": MockBackend,
        "http": HTTPBackend,
        "command": CommandBackend,
        "cadquery": CADQueryBackend,
        "blender": BlenderBackend,
    }
    cls = mapping.get(spec.kind)
    if cls is None:
        raise BackendError(f"unknown backend kind: {spec.kind}")
    return cls(spec)


__all__ = [
    "Backend",
    "BackendError",
    "BlenderBackend",
    "CADQueryBackend",
    "CommandBackend",
    "HTTPBackend",
    "LocalOps",
    "MockBackend",
    "StageContext",
    "UnsupportedAction",
    "build_backend",
    "normalize_result_to_scene",
    "result_from_scene",
    "validate_cad_script",
]
