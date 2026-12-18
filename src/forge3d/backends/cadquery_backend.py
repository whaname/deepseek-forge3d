"""CadQuery backend: exact B-rep from a restricted Python script.

Security model (defense in depth, not a claim of perfect sandboxing):
  1. AST whitelist: only `cadquery` and `math` imports, no dunder attributes,
     no dangerous builtins.
  2. A fresh subprocess launched with `python -I`, no shell, stripped env,
     CPU/address-space/file-size limits and a wall-clock timeout.
  3. The script must assign `result` (a CadQuery Workplane or Shape).

For untrusted multi-tenant input, run the whole backend in a container with no
network and a read-only rootfs. See docs/SECURITY.md.
"""

from __future__ import annotations

import ast
import os
import subprocess
import sys
import time
import trimesh

from ..mockgen import _dimensions_m, _add_material
from ..schema import (
    Artifact,
    GenerationRequest,
    GenerationResult,
    Node,
    Provenance,
    Scene,
    Units,
    UpAxis,
)
from ..scene import convert_units, convert_up_axis
from .base import Backend, BackendError, StageContext, UnsupportedAction, result_from_scene

ALLOWED_IMPORTS = {"cadquery", "math"}
BLOCKED_NAMES = {
    "eval", "exec", "compile", "open", "input", "__import__", "globals", "locals",
    "vars", "getattr", "setattr", "delattr", "breakpoint", "exit", "quit", "help",
    "type", "object", "super", "memoryview", "classmethod", "staticmethod", "property",
}
MAX_SCRIPT_CHARS = 20_000

RUNNER = r'''
import sys, math, cadquery as cq

_ALLOWED = {"cadquery", "math"}
def _safe_import(name, globals=None, locals=None, fromlist=(), level=0):
    if level != 0 or name.split(".")[0] not in _ALLOWED:
        raise ImportError("import not allowed: " + name)
    return __import__(name, globals, locals, fromlist, level)

_SAFE = {
    "abs": abs, "all": all, "any": any, "bool": bool, "dict": dict, "divmod": divmod,
    "enumerate": enumerate, "filter": filter, "float": float, "format": format,
    "frozenset": frozenset, "int": int, "isinstance": isinstance, "len": len,
    "list": list, "map": map, "max": max, "min": min, "pow": pow, "print": print,
    "range": range, "reversed": reversed, "round": round, "set": set, "sorted": sorted,
    "str": str, "sum": sum, "tuple": tuple, "zip": zip,
    "Exception": Exception, "ValueError": ValueError, "TypeError": TypeError,
    "True": True, "False": False, "None": None,
}
_SAFE["__import__"] = _safe_import

src_path, out_dir = sys.argv[1], sys.argv[2]
with open(src_path, encoding="utf-8") as handle:
    source = handle.read()

ns = {"__builtins__": _SAFE, "__name__": "__forge3d__", "cq": cq, "math": math}
exec(compile(source, "cad_script.py", "exec"), ns)

result = ns.get("result")
if result is None:
    raise SystemExit("script must assign `result`")
shape = result.val() if hasattr(result, "val") else result
shape.exportStep(out_dir + "/part.step")
cq.exporters.export(result, out_dir + "/part.stl")
print("FORGE3D_CAD_OK")
'''


class CADScriptError(BackendError):
    pass


def validate_cad_script(script: str) -> None:
    if len(script) > MAX_SCRIPT_CHARS:
        raise CADScriptError("CAD script is too large")
    try:
        tree = ast.parse(script)
    except SyntaxError as exc:
        raise CADScriptError(f"CAD script syntax error: {exc}") from exc

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.split(".")[0] not in ALLOWED_IMPORTS:
                    raise CADScriptError(f"import not allowed: {alias.name}")
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if node.level != 0 or module.split(".")[0] not in ALLOWED_IMPORTS:
                raise CADScriptError(f"import not allowed: {module}")
        elif isinstance(node, ast.Attribute):
            if node.attr.startswith("_"):
                raise CADScriptError(f"private attribute access not allowed: {node.attr}")
        elif isinstance(node, ast.Name):
            if node.id in BLOCKED_NAMES or node.id.startswith("__"):
                raise CADScriptError(f"unsafe name: {node.id}")
        elif isinstance(node, ast.Global | ast.Nonlocal):
            raise CADScriptError("global/nonlocal statements are not allowed")


def default_bracket_script(constraints) -> str:
    width_m, plate_h_m, thickness_m = _dimensions_m(constraints)
    width, height, thickness = width_m * 1000.0, plate_h_m * 1000.0, thickness_m * 1000.0
    small = min(width, height)
    hole_r = max(1.0, small * 0.085)
    inset = max(hole_r * 2.2, small * 0.18)
    return f"""import cadquery as cq

width, height, thickness = {width:.3f}, {height:.3f}, {thickness:.3f}
hole_r = {hole_r:.3f}
inset = {inset:.3f}

result = (
    cq.Workplane("XY")
    .box(width, height, thickness)
    .faces(">Z")
    .workplane()
    .rect(width - 2 * inset, height - 2 * inset)
    .vertices()
    .hole(hole_r * 2)
)
"""


class CADQueryBackend(Backend):
    def available(self) -> bool:
        try:
            import cadquery  # noqa: F401

            return True
        except Exception:
            return False

    def _build_script(self, req: GenerationRequest, params: dict) -> str:
        supplied = params.get("cad_script") or req.params.get("cad_script")
        if supplied:
            return str(supplied)
        prompt = req.prompt.strip()
        if prompt.startswith(("import cadquery", "import cadquery as cq")) and "result" in prompt:
            return prompt
        return default_bracket_script(req.constraints)

    def execute(self, action, req: GenerationRequest, params, ctx: StageContext) -> GenerationResult:
        if action not in {"cad", "generate"}:
            raise UnsupportedAction(f"cadquery backend does not implement {action!r}")
        if not self.available():
            raise BackendError("cadquery is not installed (pip install 'forge3d[cad]')")

        started = time.monotonic()
        script = self._build_script(req, params)
        validate_cad_script(script)

        work = ctx.workdir
        work.mkdir(parents=True, exist_ok=True)
        script_path = work / "cad_script.py"
        script_path.write_text(script, encoding="utf-8")
        out_dir = work / "cad_out"
        out_dir.mkdir(parents=True, exist_ok=True)
        runner_path = work / "_runner.py"
        runner_path.write_text(RUNNER, encoding="utf-8")

        timeout = float(params.get("timeout_s", 45.0))
        env = {"PATH": os.environ.get("PATH", ""), "HOME": str(work), "MPLCONFIGDIR": str(work)}

        def _limits() -> None:
            try:
                import resource

                cpu = int(timeout) + 5
                resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu))
                resource.setrlimit(resource.RLIMIT_FSIZE, (512 * 1024 * 1024, 512 * 1024 * 1024))
                mem = 6 * 1024 * 1024 * 1024
                resource.setrlimit(resource.RLIMIT_AS, (mem, mem))
            except Exception:
                pass

        try:
            proc = subprocess.run(
                [sys.executable, "-I", str(runner_path), str(script_path), str(out_dir)],
                cwd=str(work),
                env=env,
                capture_output=True,
                text=True,
                timeout=timeout,
                preexec_fn=_limits if sys.platform.startswith("linux") else None,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise BackendError(f"cadquery timed out after {timeout:.0f}s") from exc
        (work / "cad_stdout.log").write_text(proc.stdout or "", encoding="utf-8")
        (work / "cad_stderr.log").write_text(proc.stderr or "", encoding="utf-8")
        if proc.returncode != 0 or "FORGE3D_CAD_OK" not in (proc.stdout or ""):
            tail = (proc.stderr or proc.stdout or "").strip().splitlines()[-3:]
            raise BackendError(f"cadquery failed: {' | '.join(tail)[:400]}")

        step_path = out_dir / "part.step"
        stl_path = out_dir / "part.stl"
        if not step_path.exists() or step_path.stat().st_size == 0:
            raise BackendError("cadquery produced no STEP file")

        mesh = trimesh.load(str(stl_path), force="mesh")
        if not isinstance(mesh, trimesh.Trimesh) or len(mesh.faces) == 0:
            raise BackendError("cadquery produced an empty mesh")

        # STL from OCCT is in millimetres, Z-up. Normalize to the Scene IR.
        scene = Scene(units=Units.MM, up_axis=UpAxis.Z, metadata={"cad_mode": True})
        node = Node(id="part", name="part", type="mesh", semantic="part", materials=["aluminum"])
        _add_material(scene, "aluminum")
        scene.nodes.append(node)
        meshes = {"part": mesh}
        convert_units(scene, meshes, Units.M)
        convert_up_axis(scene, meshes, UpAxis.Y)
        scene.provenance.append(
            Provenance(
                backend="cadquery",
                upstream="CadQuery/cadquery",
                license="Apache-2.0",
                prompt=req.prompt,
                seed=req.seed,
                runtime_s=time.monotonic() - started,
                params={"cad_script": script},
            )
        )
        scene.metadata["dimensions_mm"] = {
            k: v for k, v in req.constraints.dimensions_mm.items()
        }

        artifacts = [
            Artifact.from_path(str(step_path), "cad", "step"),
            Artifact.from_path(str(script_path), "code", "py"),
        ]
        result = result_from_scene(
            "cadquery",
            scene,
            meshes,
            work / "cad_scene",
            artifacts=artifacts,
            metadata={
                "cad_script": script,
                "step_path": str(step_path),
                "volume_m3": float(abs(mesh.volume) * 1e-9),
                "bbox_mm": (mesh.bounds[1] - mesh.bounds[0]).tolist(),
            },
        )
        result.duration_s = time.monotonic() - started
        ctx.cad_path = step_path
        return result
