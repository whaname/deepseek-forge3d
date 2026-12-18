"""Command backend: wrap an existing upstream CLI without importing its code.

Example config:
    kind: command
    command: ["python", "inference.py", "--image", "{image}", "--prompt", "{prompt}", "--out", "{out}"]

Placeholders:
    {image}        input image path (fails cleanly if none)
    {prompt}       prompt text
    {params_json}  JSON of stage+request params
    {out}          fresh output directory (always exists)
    {out_file}     a suggested output file path ending in .glb
    {stage_dir}    stage working directory
    {task}         task kind

The command runs without a shell, in the stage directory, with a timeout. If
`{out}` is used, Forge3D picks up the newest mesh file written there.
"""

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import time
from pathlib import Path

from ..schema import Artifact, GenerationRequest, GenerationResult
from .base import Backend, BackendError, StageContext

MESH_EXTS = {".glb", ".gltf", ".obj", ".stl", ".ply", ".fbx"}


class CommandBackend(Backend):
    def available(self) -> bool:
        command = self.spec.command
        if not command:
            return False
        program = command[0]
        resolved = shutil.which(program) or (program if Path(program).exists() else None)
        if not resolved:
            return False
        # If the command points at a script in the repo, require it to exist.
        for arg in command[1:]:
            if arg.endswith(".py") and not arg.startswith("{") and not Path(arg).exists():
                return False
        return True

    def _substitute(self, template: list[str], mapping: dict[str, str]) -> list[str]:
        return [os.path.expandvars(arg.format_map(_SafeDict(mapping))) for arg in template]

    def execute(self, action, req: GenerationRequest, params, ctx: StageContext) -> GenerationResult:
        started = time.monotonic()
        if not self.spec.command:
            raise BackendError(f"{self.spec.display_name}: no command configured")

        out_dir = ctx.workdir / "out"
        out_dir.mkdir(parents=True, exist_ok=True)
        mapping = {
            "image": str(Path(req.image_path).expanduser()) if req.image_path else "",
            "prompt": req.prompt,
            "params_json": json.dumps({**req.params, **params}, ensure_ascii=False),
            "out": str(out_dir),
            "out_file": str(out_dir / "output.glb"),
            "stage_dir": str(ctx.workdir),
            "task": req.task.value,
            "action": action,
        }
        if "{image}" in " ".join(self.spec.command) and not mapping["image"]:
            raise BackendError(f"{self.spec.display_name}: image input required")

        command = self._substitute(self.spec.command, mapping)
        timeout = float(self.spec.model_extra.get("timeout_s", 900) if self.spec.model_extra else 900)
        env = dict(os.environ)
        env.update({str(k): str(v) for k, v in (self.spec.model_extra.get("env") or {}).items()})
        env["FORGE3D_STAGE_PARAMS"] = mapping["params_json"]
        env["FORGE3D_TASK"] = req.task.value
        env["FORGE3D_ACTION"] = action

        try:
            proc = subprocess.run(
                command,
                cwd=str(ctx.workdir),
                env=env,
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise BackendError(f"{self.spec.display_name}: timed out after {timeout:.0f}s") from exc
        except OSError as exc:
            raise BackendError(f"{self.spec.display_name}: could not start command: {exc}") from exc

        (ctx.workdir / "stdout.log").write_text(proc.stdout or "", encoding="utf-8")
        (ctx.workdir / "stderr.log").write_text(proc.stderr or "", encoding="utf-8")
        if proc.returncode != 0:
            tail = (proc.stderr or proc.stdout or "").strip().splitlines()[-3:]
            raise BackendError(
                f"{self.spec.display_name}: command exited {proc.returncode}: {' | '.join(tail)[:300]}"
            )

        artifacts: list[Artifact] = []
        mesh_files = sorted(
            (p for p in [*out_dir.rglob("*"), *ctx.workdir.glob("*")] if p.is_file() and p.suffix.lower() in MESH_EXTS),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        if mesh_files:
            chosen = mesh_files[0]
            artifacts.append(Artifact.from_path(str(chosen), "mesh", chosen.suffix.lstrip(".").lower()))
            if chosen.suffix.lower() in {".glb", ".gltf"}:
                ctx.mesh_path = chosen
        for step in out_dir.rglob("*.step"):
            artifacts.append(Artifact.from_path(str(step), "cad", "step"))
            ctx.cad_path = step
            break
        if not artifacts:
            raise BackendError(
                f"{self.spec.display_name}: command succeeded but wrote no mesh to {out_dir}"
            )

        return GenerationResult(
            ok=True,
            backend=self.spec.display_name,
            artifacts=artifacts,
            metadata={"command": shlex.join(command), "out_dir": str(out_dir)},
            duration_s=time.monotonic() - started,
        )


class _SafeDict(dict):
    def __missing__(self, key: str) -> str:
        return "{" + key + "}"
