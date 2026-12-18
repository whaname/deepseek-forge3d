"""Forge3D model-server template (standard library only).

Runs a single upstream model behind the Forge3D HTTP contract:

    GET  /health        -> {"ok": true, "handler": "handler:generate"}
    POST /v1/generate   -> {"ok": true, "artifacts": [...], "metadata": {...}}

The model-specific work lives in a handler module (default `handler:generate`).

Handler signature:

    def generate(payload: dict, workdir: Path, image_path: Path | None) -> dict

`payload` keys: action, task, prompt, params, seed, image_b64, image_mime.
The handler returns either:

    {"artifacts": [{"kind": "mesh", "format": "glb", "path": "...", "metadata": {}}],
     "metadata": {...}}
or the shorthand {"mesh_path": "..."} / {"step_path": "..."} /
{"scene_dir": "..."} / {"texture_path": "..."}.

Environment:
    FORGE3D_HANDLER      module:function (default handler:generate)
    FORGE3D_SERVER_HOST  bind address (default 0.0.0.0)
    FORGE3D_SERVER_PORT  port (default 8101)
    FORGE3D_WORK_DIR     persistent work root (default system temp)
"""

from __future__ import annotations

import base64
import importlib
import json
import os
import sys
import tempfile
import traceback
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

MAX_BODY_BYTES = 200 * 1024 * 1024

KIND_BY_KEY = {
    "mesh_path": ("mesh", None),
    "step_path": ("cad", "step"),
    "texture_path": ("texture", "png"),
    "render_path": ("render", "png"),
}


def load_handler(spec: str):
    module_name, _, func_name = spec.partition(":")
    module = importlib.import_module(module_name or "handler")
    func = getattr(module, func_name or "generate", None)
    if func is None:
        raise ImportError(f"handler {spec!r} not found")
    return func


def _b64_file(path: Path) -> str:
    return base64.b64encode(path.read_bytes()).decode("ascii")


def normalize_output(raw: dict[str, Any], workdir: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Turn a handler result into protocol artifacts + metadata."""
    artifacts: list[dict[str, Any]] = []
    metadata = dict(raw.get("metadata") or {})

    def add(kind: str, fmt: str, path: Path, extra: dict[str, Any] | None = None) -> None:
        if not path.exists() or not path.is_file():
            return
        artifacts.append(
            {
                "kind": kind,
                "format": fmt or path.suffix.lstrip(".").lower(),
                "filename": path.name,
                "data_b64": _b64_file(path),
                "metadata": extra or {},
            }
        )

    for item in raw.get("artifacts") or []:
        path = Path(str(item.get("path") or ""))
        if not path.is_absolute():
            path = workdir / path
        add(
            str(item.get("kind") or "mesh"),
            str(item.get("format") or path.suffix.lstrip(".").lower()),
            path,
            dict(item.get("metadata") or {}),
        )
    for key, (kind, fmt) in KIND_BY_KEY.items():
        value = raw.get(key)
        if value:
            path = Path(str(value))
            if not path.is_absolute():
                path = workdir / path
            add(kind, fmt or "", path)
    scene_dir = raw.get("scene_dir") or metadata.get("scene_dir")
    if scene_dir:
        metadata["scene_dir"] = str(Path(str(scene_dir)).resolve())
    return artifacts, metadata


class Handler(BaseHTTPRequestHandler):
    server_version = "Forge3D-ModelServer/0.1"

    def log_message(self, fmt: str, *args: Any) -> None:  # pragma: no cover
        if os.environ.get("FORGE3D_SERVER_QUIET", "").lower() in {"1", "true", "yes"}:
            return
        sys.stderr.write("[forge3d-server] " + (fmt % args) + "\n")

    def _json(self, status: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        if self.path.rstrip("/") in {"/health", ""}:
            self._json(
                200,
                {
                    "ok": True,
                    "handler": os.environ.get("FORGE3D_HANDLER", "handler:generate"),
                    "pid": os.getpid(),
                },
            )
        else:
            self._json(404, {"ok": False, "error": "not found"})

    def do_POST(self) -> None:
        if self.path.rstrip("/") != "/v1/generate":
            self._json(404, {"ok": False, "error": "not found"})
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0 or length > MAX_BODY_BYTES:
                self._json(413, {"ok": False, "error": "invalid or oversized body"})
                return
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
            handler = load_handler(os.environ.get("FORGE3D_HANDLER", "handler:generate"))
        except Exception as exc:
            self._json(400, {"ok": False, "error": f"bad request: {type(exc).__name__}: {exc}"})
            return

        root = Path(os.environ.get("FORGE3D_WORK_DIR") or tempfile.gettempdir()) / "forge3d-server"
        workdir = root / f"req_{uuid.uuid4().hex[:12]}"
        workdir.mkdir(parents=True, exist_ok=True)
        image_path: Path | None = None
        try:
            if payload.get("image_b64"):
                mime = str(payload.get("image_mime") or "image/png")
                suffix = ".jpg" if "jpeg" in mime or "jpg" in mime else ".png"
                image_path = workdir / f"input{suffix}"
                image_path.write_bytes(base64.b64decode(payload["image_b64"]))
            raw = handler(payload, workdir, image_path) or {}
            if not isinstance(raw, dict):
                raise TypeError("handler must return a dict")
            artifacts, metadata = normalize_output(raw, workdir)
            if not artifacts and not metadata:
                raise RuntimeError("handler returned no artifacts")
            self._json(
                200,
                {
                    "ok": True,
                    "artifacts": artifacts,
                    "metadata": metadata,
                    "workdir": str(workdir),
                },
            )
        except Exception as exc:
            traceback.print_exc(file=sys.stderr)
            self._json(
                500,
                {
                    "ok": False,
                    "error": f"{type(exc).__name__}: {exc}",
                    "traceback": traceback.format_exc()[-2000:],
                },
            )


def main() -> None:
    host = os.environ.get("FORGE3D_SERVER_HOST", "0.0.0.0")
    port = int(os.environ.get("FORGE3D_SERVER_PORT", "8101"))
    server = ThreadingHTTPServer((host, port), Handler)
    sys.stderr.write(f"[forge3d-server] listening on {host}:{port} handler={os.environ.get('FORGE3D_HANDLER', 'handler:generate')}\n")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
