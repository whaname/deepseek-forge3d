from __future__ import annotations

import base64
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import trimesh

from forge3d.backends import (
    CommandBackend,
    HTTPBackend,
    StageContext,
    build_backend,
    normalize_result_to_scene,
)
from forge3d.schema import (
    BackendSpec,
    Constraints,
    GenerationRequest,
    Intent,
    JobSpec,
    StageSpec,
    TaskKind,
)


def _job() -> JobSpec:
    intent = Intent(raw="test", kind=TaskKind.GENERAL_OBJECT, constraints=Constraints())
    return JobSpec(
        intent=intent,
        pipeline="general_object",
        stages=[StageSpec(id="draft", action="generate", backend="http")],
    )


def _glb_bytes() -> bytes:
    return trimesh.creation.box(extents=[1.0, 2.0, 0.5]).export(file_type="glb")


class _Handler(BaseHTTPRequestHandler):
    calls: list[dict] = []

    def log_message(self, *args):  # silence
        pass

    def do_GET(self):
        if self.path == "/health":
            body = b'{"ok": true}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_response(404)
            self.end_headers()

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        payload = json.loads(self.rfile.read(length) or b"{}")
        type(self).calls.append(payload)
        if payload.get("prompt") == "fail":
            body = json.dumps({"ok": False, "error": "backend exploded"}).encode()
            self.send_response(200)
        else:
            body = json.dumps(
                {
                    "ok": True,
                    "artifacts": [
                        {
                            "kind": "mesh",
                            "format": "glb",
                            "filename": "cup.glb",
                            "data_b64": base64.b64encode(_glb_bytes()).decode("ascii"),
                        }
                    ],
                    "metadata": {"model": "stub"},
                }
            ).encode()
            self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def test_http_backend_roundtrip(tmp_path):
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        url = f"http://127.0.0.1:{server.server_address[1]}"
        spec = BackendSpec(display_name="stub", kind="http", default_endpoint=url, timeout_s=10)
        backend = HTTPBackend(spec)
        assert backend.available()
        job = _job()
        ctx = StageContext(workdir=tmp_path / "stage", job=job, stage=job.stages[0])
        req = GenerationRequest(
            task=TaskKind.GENERAL_OBJECT,
            prompt="a cup",
            params={"subject": "cup"},
            constraints=Constraints(),
            seed=7,
        )
        result = backend.execute("generate", req, {"quality": "draft"}, ctx)
        assert result.ok and result.backend == "stub"
        mesh_art = next(a for a in result.artifacts if a.kind == "mesh")
        assert Path(mesh_art.path).exists()
        assert _Handler.calls[-1]["action"] == "generate"
        assert _Handler.calls[-1]["params"]["quality"] == "draft"
        assert _Handler.calls[-1]["seed"] == 7

        scene, meshes = normalize_result_to_scene(result, req, ctx)
        assert scene.nodes[0].id == "asset"
        assert meshes["asset"].is_watertight
        assert scene.provenance[0].backend == "stub"

        bad = GenerationRequest(task=TaskKind.GENERAL_OBJECT, prompt="fail")
        try:
            backend.execute("generate", bad, {}, StageContext(workdir=tmp_path / "bad", job=job, stage=job.stages[0]))
        except Exception as exc:
            assert "backend exploded" in str(exc)
        else:  # pragma: no cover
            raise AssertionError("expected BackendError")
    finally:
        server.shutdown()
        server.server_close()


def test_command_backend_writes_artifact(tmp_path):
    script = tmp_path / "gen.py"
    script.write_text(
        "import sys, trimesh\n"
        "trimesh.creation.box(extents=[0.2, 0.3, 0.4]).export(sys.argv[1])\n",
        encoding="utf-8",
    )
    spec = BackendSpec(
        display_name="cli-gen",
        kind="command",
        command=[__import__("sys").executable, str(script), "{out_file}"],
        timeout_s=30,
    )
    backend = CommandBackend(spec)
    assert backend.available()
    job = _job()
    job.stages[0].action = "generate"
    ctx = StageContext(workdir=tmp_path / "cmd_stage", job=job, stage=job.stages[0])
    ctx.workdir.mkdir(parents=True, exist_ok=True)
    req = GenerationRequest(task=TaskKind.GENERAL_OBJECT, prompt="box", output_dir=str(ctx.workdir))
    result = backend.execute("generate", req, {}, ctx)
    assert result.ok
    mesh_art = result.artifacts[0]
    assert mesh_art.format == "glb" and Path(mesh_art.path).exists()
    loaded = trimesh.load(mesh_art.path, force="mesh")
    assert len(loaded.faces) > 0


def test_backend_factory_kinds(registry):
    for name in ("mock", "trellis2", "cadquery", "blender", "pymeshlab"):
        assert build_backend(registry.get_backend(name)) is not None
