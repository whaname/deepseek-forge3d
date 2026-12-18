"""HTTP backend: talk to any model server implementing servers/README.md.

Contract (JSON):
  GET  /health           -> 200 {"ok": true}
  POST /v1/generate      -> {
        "ok": true,
        "artifacts": [{"kind": "mesh", "format": "glb", "data_b64": "...", "metadata": {}}],
        "metadata": {"...": "..."}
      }

Request body: action, task, prompt, image_b64, image_mime, params, seed.
Servers run one model per container; Forge3D never imports their CUDA stack.
"""

from __future__ import annotations

import base64
import json
import mimetypes
import os
import time
from pathlib import Path
from typing import Any

import httpx

from ..schema import GenerationRequest, GenerationResult, Artifact
from .base import Backend, BackendError, StageContext


class HTTPBackend(Backend):
    def __init__(self, spec) -> None:
        super().__init__(spec)
        self._health_checked_at = 0.0
        self._healthy = False

    @property
    def endpoint(self) -> str:
        if self.spec.endpoint_env:
            value = os.environ.get(self.spec.endpoint_env)
            if value:
                return value.rstrip("/")
        if self.spec.default_endpoint:
            return self.spec.default_endpoint.rstrip("/")
        raise BackendError(f"backend {self.spec.display_name!r} has no endpoint configured")

    def available(self) -> bool:
        now = time.monotonic()
        if now - self._health_checked_at < 10.0:
            return self._healthy
        self._health_checked_at = now
        try:
            with httpx.Client(timeout=2.0) as client:
                response = client.get(f"{self.endpoint}/health")
            self._healthy = response.status_code == 200
        except Exception:
            self._healthy = False
        return self._healthy

    def execute(self, action, req: GenerationRequest, params, ctx: StageContext) -> GenerationResult:
        started = time.monotonic()
        payload: dict[str, Any] = {
            "action": action,
            "task": req.task.value,
            "prompt": req.prompt,
            "params": {**req.params, **params},
            "seed": req.seed,
        }
        if req.image_path:
            image = Path(req.image_path).expanduser()
            if not image.exists():
                raise BackendError(f"image not found: {image}")
            payload["image_b64"] = base64.b64encode(image.read_bytes()).decode("ascii")
            payload["image_mime"] = mimetypes.guess_type(str(image))[0] or "image/png"

        timeout = float(self.spec.model_extra.get("timeout_s", 900) if self.spec.model_extra else 900)
        try:
            with httpx.Client(timeout=timeout) as client:
                response = client.post(f"{self.endpoint}/v1/generate", json=payload)
        except httpx.HTTPError as exc:
            raise BackendError(f"{self.spec.display_name}: request failed: {exc}") from exc
        if response.status_code >= 400:
            raise BackendError(
                f"{self.spec.display_name}: HTTP {response.status_code}: {response.text[:300]}"
            )
        try:
            data = response.json()
        except json.JSONDecodeError as exc:
            raise BackendError(f"{self.spec.display_name}: invalid JSON response") from exc
        if not data.get("ok", False):
            raise BackendError(f"{self.spec.display_name}: {data.get('error') or 'generation failed'}")

        out_dir = ctx.workdir / "artifacts"
        out_dir.mkdir(parents=True, exist_ok=True)
        artifacts: list[Artifact] = []
        for index, item in enumerate(data.get("artifacts") or []):
            kind = str(item.get("kind") or "other")
            fmt = str(item.get("format") or "bin").lstrip(".").lower()
            name = str(item.get("filename") or f"{kind}_{index}.{fmt}")
            name = Path(name).name
            target = out_dir / name
            if item.get("data_b64"):
                target.write_bytes(base64.b64decode(item["data_b64"]))
            elif item.get("path"):
                source = Path(item["path"])
                if not source.exists():
                    raise BackendError(f"{self.spec.display_name}: artifact path missing: {source}")
                target.write_bytes(source.read_bytes())
            else:
                continue
            artifacts.append(
                Artifact.from_path(str(target), kind, fmt, **dict(item.get("metadata") or {}))
            )

        if not artifacts:
            raise BackendError(f"{self.spec.display_name}: server returned no artifacts")

        metadata = dict(data.get("metadata") or {})
        if data.get("scene_dir"):
            metadata["scene_dir"] = data["scene_dir"]
        result = GenerationResult(
            ok=True,
            backend=self.spec.display_name,
            artifacts=artifacts,
            metadata=metadata,
            duration_s=time.monotonic() - started,
        )
        if any(art.kind == "mesh" for art in artifacts):
            ctx.note(f"{self.spec.display_name}: {len(artifacts)} artifact(s)")
        return result
