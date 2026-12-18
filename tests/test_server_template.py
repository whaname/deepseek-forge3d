from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx

from forge3d.backends import HTTPBackend, StageContext
from forge3d.schema import BackendSpec, Constraints, GenerationRequest, Intent, JobSpec, StageSpec, TaskKind

ROOT = Path(__file__).resolve().parents[1]


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def test_template_server_contract(tmp_path):
    port = _free_port()
    env = dict(os.environ)
    env.update(
        {
            "FORGE3D_HANDLER": "handler_example:generate",
            "FORGE3D_SERVER_HOST": "127.0.0.1",
            "FORGE3D_SERVER_PORT": str(port),
            "FORGE3D_WORK_DIR": str(tmp_path / "work"),
            "FORGE3D_SERVER_QUIET": "1",
        }
    )
    proc = subprocess.Popen(
        [sys.executable, "server.py"],
        cwd=str(ROOT / "servers" / "_template"),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    url = f"http://127.0.0.1:{port}"
    try:
        deadline = time.time() + 10
        healthy = False
        while time.time() < deadline:
            try:
                response = httpx.get(f"{url}/health", timeout=1.0)
                if response.status_code == 200 and response.json().get("ok"):
                    healthy = True
                    break
            except Exception:
                time.sleep(0.1)
        assert healthy, proc.stderr.read().decode() if proc.stderr else "server did not start"

        spec = BackendSpec(display_name="template", kind="http", default_endpoint=url)
        backend = HTTPBackend(spec)
        intent = Intent(raw="cup", kind=TaskKind.GENERAL_OBJECT, constraints=Constraints())
        job = JobSpec(
            intent=intent,
            pipeline="general_object",
            stages=[StageSpec(id="draft", action="generate", backend="template")],
        )
        ctx = StageContext(workdir=tmp_path / "stage", job=job, stage=job.stages[0])
        req = GenerationRequest(
            task=TaskKind.GENERAL_OBJECT,
            prompt="a cup",
            params={"size_m": 0.2},
            constraints=Constraints(),
        )
        result = backend.execute("generate", req, {}, ctx)
        assert result.ok
        assert result.metadata["adapter"] == "handler_example"
        assert result.metadata["units"] == "m"
        mesh = result.artifacts[0]
        assert mesh.kind == "mesh" and mesh.format == "glb"
        assert Path(mesh.path).exists()

        response = httpx.post(f"{url}/v1/generate", json={"prompt": "x", "action": "generate"}, timeout=10)
        assert response.status_code == 200 and response.json()["ok"] is True
        assert httpx.get(f"{url}/unknown", timeout=2).status_code == 404
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
