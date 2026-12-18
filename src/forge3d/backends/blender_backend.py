"""Blender backend (headless CLI). Optional; CPU-friendly.

Supports:
  - retopo: decimate a combined GLB to a triangle budget
  - convert: export OBJ/STL/GLB (FBX depends on Blender build/addons)
  - render: quick Cycles CPU turntable still for VLM critique
Unsupported actions raise UnsupportedAction so the executor falls back.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import time
import trimesh

from ..schema import Artifact, GenerationRequest, GenerationResult
from .base import Backend, BackendError, StageContext, UnsupportedAction

DECIMATE_SCRIPT = r"""
import bpy, sys
argv = sys.argv[sys.argv.index("--") + 1:]
src, dst, ratio = argv[0], argv[1], float(argv[2])
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=src)
meshes = [o for o in bpy.context.scene.objects if o.type == "MESH"]
for obj in meshes:
    mod = obj.modifiers.new("Forge3D_Decimate", "DECIMATE")
    mod.ratio = max(0.01, min(1.0, ratio))
    bpy.context.view_layer.objects.active = obj
    bpy.ops.object.modifier_apply(modifier=mod.name)
bpy.ops.export_scene.gltf(filepath=dst, export_format="GLB")
print("FORGE3D_BLENDER_OK")
"""

CONVERT_SCRIPT = r"""
import bpy, sys
argv = sys.argv[sys.argv.index("--") + 1:]
src, dst, fmt = argv[0], argv[1], argv[2].lower()
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=src)
if fmt == "obj":
    bpy.ops.wm.obj_export(filepath=dst)
elif fmt == "stl":
    bpy.ops.wm.stl_export(filepath=dst)
elif fmt in {"glb", "gltf"}:
    bpy.ops.export_scene.gltf(filepath=dst, export_format="GLB" if fmt == "glb" else "GLTF_SEPARATE")
else:
    raise SystemExit("unsupported format: " + fmt)
print("FORGE3D_BLENDER_OK")
"""

RENDER_SCRIPT = r"""
import bpy, sys, math, mathutils
argv = sys.argv[sys.argv.index("--") + 1:]
src, dst = argv[0], argv[1]
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=src)
meshes = [o for o in bpy.context.scene.objects if o.type == "MESH"]
if not meshes:
    raise SystemExit("no mesh to render")
pts = []
for obj in meshes:
    for corner in obj.bound_box:
        pts.append(obj.matrix_world @ mathutils.Vector(corner))
mn = mathutils.Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
mx = mathutils.Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
center = (mn + mx) / 2
radius = max((mx - mn).length / 2.0, 0.01)
cam_data = bpy.data.cameras.new("Forge3DCam")
cam = bpy.data.objects.new("Forge3DCam", cam_data)
bpy.context.collection.objects.link(cam)
cam.location = center + mathutils.Vector((radius * 2.2, -radius * 2.8, radius * 1.7))
cam.rotation_euler = (center - cam.location).to_track_quat("-Z", "Y").to_euler()
bpy.context.scene.camera = cam
light_data = bpy.data.lights.new("Forge3DSun", type="SUN")
light_data.energy = 3.0
light = bpy.data.objects.new("Forge3DSun", light_data)
bpy.context.collection.objects.link(light)
light.rotation_euler = (math.radians(50), 0.0, math.radians(30))
world = bpy.data.worlds.new("Forge3DWorld")
bpy.context.scene.world = world
world.use_nodes = True
bg = world.node_tree.nodes.get("Background")
if bg is not None:
    bg.inputs[0].default_value = (0.05, 0.05, 0.06, 1.0)
    bg.inputs[1].default_value = 1.0
scene = bpy.context.scene
scene.render.engine = "CYCLES"
scene.cycles.device = "CPU"
scene.cycles.samples = 16
scene.render.resolution_x = 512
scene.render.resolution_y = 512
scene.render.image_settings.file_format = "PNG"
scene.render.filepath = dst
bpy.ops.render.render(write_still=True)
print("FORGE3D_RENDER_OK")
"""


class BlenderBackend(Backend):
    def binary(self) -> str | None:
        return shutil.which(os.environ.get("FORGE3D_BLENDER_BIN", "blender"))

    def available(self) -> bool:
        return self.binary() is not None

    def _run(self, ctx: StageContext, script: str, args: list[str], timeout: float = 300.0) -> str:
        binary = self.binary()
        if not binary:
            raise BackendError("blender binary not found")
        work = ctx.workdir
        work.mkdir(parents=True, exist_ok=True)
        script_path = work / "blender_job.py"
        script_path.write_text(script, encoding="utf-8")
        proc = subprocess.run(
            [binary, "-b", "--factory-startup", "--python", str(script_path), "--", *args],
            cwd=str(work),
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        (work / "blender_stdout.log").write_text(proc.stdout or "", encoding="utf-8")
        (work / "blender_stderr.log").write_text(proc.stderr or "", encoding="utf-8")
        if proc.returncode != 0 or "FORGE3D_" not in (proc.stdout or ""):
            tail = (proc.stderr or proc.stdout or "").strip().splitlines()[-3:]
            raise BackendError(f"blender failed: {' | '.join(tail)[:300]}")
        return proc.stdout or ""

    def execute(self, action, req: GenerationRequest, params, ctx: StageContext) -> GenerationResult:
        started = time.monotonic()
        if action in {"rig", "uv", "segment", "generate", "reconstruct", "cad", "refine", "texture", "assemble"}:
            raise UnsupportedAction(f"blender backend does not implement {action!r}")
        if not ctx.mesh_path or not ctx.mesh_path.exists():
            raise BackendError("blender backend needs an existing combined GLB")

        if action == "retopo":
            mesh = trimesh.load(str(ctx.mesh_path), force="mesh")
            faces = len(mesh.faces) if isinstance(mesh, trimesh.Trimesh) else 0
            budget = req.constraints.max_triangles or int(params.get("target_triangles") or 0)
            ratio = 0.5 if not budget or not faces else max(0.01, min(1.0, budget / faces))
            out = ctx.workdir / "retopo.glb"
            self._run(ctx, DECIMATE_SCRIPT, [str(ctx.mesh_path), str(out), f"{ratio:.4f}"])
            return GenerationResult(
                ok=True,
                backend="blender",
                artifacts=[Artifact.from_path(str(out), "mesh", "glb")],
                metadata={"blender_action": "retopo", "ratio": ratio},
                duration_s=time.monotonic() - started,
            )

        if action == "convert":
            formats = [fmt for fmt in req.constraints.exports if fmt in {"obj", "stl", "glb"}]
            if params.get("formats"):
                formats = [str(f).lower() for f in params["formats"]]
            artifacts: list[Artifact] = []
            for fmt in formats or ["obj"]:
                out = ctx.workdir / f"converted.{fmt}"
                self._run(ctx, CONVERT_SCRIPT, [str(ctx.mesh_path), str(out), fmt])
                if out.exists():
                    artifacts.append(Artifact.from_path(str(out), "mesh", fmt))
            if not artifacts:
                raise BackendError("blender convert produced no artifacts")
            return GenerationResult(
                ok=True, backend="blender", artifacts=artifacts,
                metadata={"blender_action": "convert"}, duration_s=time.monotonic() - started,
            )

        if action == "render":
            out = ctx.workdir / "render.png"
            self._run(ctx, RENDER_SCRIPT, [str(ctx.mesh_path), str(out)], timeout=600.0)
            if not out.exists():
                raise BackendError("blender render produced no PNG")
            return GenerationResult(
                ok=True, backend="blender",
                artifacts=[Artifact.from_path(str(out), "render", "png")],
                metadata={"blender_action": "render", "render_path": str(out)},
                duration_s=time.monotonic() - started,
            )

        raise UnsupportedAction(f"blender backend does not implement {action!r}")
