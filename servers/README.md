# Forge3D model servers

Forge3D never imports a model's CUDA stack into its own process. Every GPU
specialist runs behind a small HTTP contract, in its own environment or
container. That is the process boundary that lets Forge3D mix MIT, Apache,
research-only and copyleft tools without turning the core into a dependency
heap — and lets you upgrade one model without touching the rest.

```
DeepSeek (route / slots / critic)  ->  JobSpec (typed stages)
                                           |
                    +----------------------+----------------------+
                    v                      v                      v
          HTTP backend (this dir)   CadQuery sandbox      command / blender
          POST /v1/generate         (local subprocess)    (local subprocess)
                    |
            model container (TRELLIS.2, TripoSG, ...)
```

## The contract (v1)

Every server exposes two endpoints.

### `GET /health`

```json
{"ok": true, "handler": "handler:generate"}
```

Forge3D calls this with a 2 s timeout and caches the result for 10 s. A
non-200 or connection error marks the backend unavailable and the executor
falls through to the next candidate in the stage cascade.

### `POST /v1/generate`

Request (JSON, produced by `forge3d/backends/http_backend.py`):

```json
{
  "action": "generate",
  "task": "general_object",
  "prompt": "a ceramic mug",
  "image_b64": "iVBORw0KGgo...",
  "image_mime": "image/png",
  "params": {"texture": false, "quality": "draft"},
  "seed": 0
}
```

- `action`: pipeline stage action (`generate`, `reconstruct`, `cad`, `texture`, `rig`, `refine`, `segment`, `assemble`, ...). Handlers that do not support an action should return HTTP 200 with `{"ok": false, "error": "unsupported action ..."}`; the executor then tries the next candidate.
- `image_b64` is omitted for text-only requests.
- `params` merges request-level params (`subject`, `style`) with stage params from `configs/pipelines.yaml`.

Response:

```json
{
  "ok": true,
  "artifacts": [
    {
      "kind": "mesh",
      "format": "glb",
      "filename": "asset.glb",
      "data_b64": "Z2xURgI...",
      "metadata": {}
    }
  ],
  "metadata": {"model": "TripoSG", "units": "m", "up_axis": "Y"}
}
```

- `kind`: `mesh` | `cad` | `step` | `texture` | `render` | `report` | `other`.
- Artifact bytes are base64 in `data_b64` (or the server and Forge3D share a
  filesystem and the artifact can return `"path"` instead).
- Alternatively return top-level `scene_dir` pointing to a Scene IR directory
  (`scene.json` + `meshes/*.glb`) for parts/rigs. Otherwise Forge3D wraps the
  first mesh artifact into a one-node Scene.
- Failure: HTTP 500 or `{"ok": false, "error": "..."}`. Include the last lines
  of the traceback in `error`, not the full log.

### Hard output rules

1. **Metres, Y-up, right-handed.** GLB is metres by glTF spec. OBJ/STL/PLY
   outputs from upstream code are often millimetres or Z-up; normalise before
   returning (or return the raw file plus `metadata.units`/`metadata.up_axis`
   — the template returns normalised GLB).
2. **One request = one fresh work directory.** The template server does this
   under `FORGE3D_WORK_DIR/forge3d-server/req_<id>` automatically.
3. **No hidden global state in the handler.** `seed` must be honoured when the
   model supports it; gradients/autocast context resets belong in the handler.
4. **Preserve the upstream license.** Put the upstream repo, commit and license
   in `metadata`; the proxy fills `Scene.provenance` from the registry.

## Template server (`servers/_template/`)

Standard library only, so you can run it anywhere:

```bash
cd servers/_template
FORGE3D_HANDLER=handler_example:generate FORGE3D_SERVER_PORT=8199 \
  python server.py
```

Then point Forge3D at it:

```bash
export FORGE3D_TRIPOSG_URL=http://127.0.0.1:8199   # or any *_URL var
forge3d doctor --probe
```

A handler has a tiny signature:

```python
def generate(payload: dict, workdir: Path, image_path: Path | None) -> dict:
    ...
    return {"mesh_path": str(workdir / "mesh.glb"), "metadata": {"model": "..."}}
```

The template server decodes `image_b64`, calls the handler, base64-encodes
every artifact, and returns the protocol JSON shown above.

## Generic Docker pattern

```dockerfile
# Example: one image per upstream adapter
FROM pytorch/pytorch:2.5.1-cuda12.4-cudnn9-runtime
ARG UPSTREAM_REPO=https://github.com/microsoft/TRELLIS.2
ARG UPSTREAM_COMMIT=75fbf0183001ed9876c8dbb35de6b68552ee08bd
WORKDIR /app
RUN git clone "$UPSTREAM_REPO" upstream \
 && cd upstream && git checkout "$UPSTREAM_COMMIT" \
 && pip install --no-cache-dir -r requirements.txt
COPY _template/server.py ./
COPY trellis2/handler.py ./
# Pre-download weights at build time (pin the revision too) or mount a cache:
#   -v $HOME/.cache/huggingface:/root/.cache/huggingface
ENV FORGE3D_HANDLER=handler:generate FORGE3D_SERVER_PORT=8101
EXPOSE 8101
CMD ["python", "server.py"]
```

Run with the GPU and mount a model cache; Forge3D stays outside:

```bash
docker build -f servers/trellis2/Dockerfile -t forge3d/trellis2:75fbf01 servers/
docker run --gpus all -p 8101:8101 -v ~/.cache/huggingface:/root/.cache/huggingface forge3d/trellis2:75fbf01
export FORGE3D_TRELLIS2_URL=http://127.0.0.1:8101
forge3d run "做一个陶瓷杯子玩具" --backend trellis2
```

## Backend adapters in this repo

Each folder has the pinned upstream commit, the licence gate and a handler
scaffold. The scaffolds are deliberately thin; they are the place where the
upstream inference call goes, not a second framework.

| Folder | Upstream (pinned) | License | VRAM | Forge3D actions |
|---|---|---|---|---|
| [`trellis2/`](trellis2/README.md) | microsoft/TRELLIS.2 `75fbf01` | MIT | 24 GB | generate, refine, texture |
| [`hunyuan3d21/`](hunyuan3d21/README.md) | Tencent-Hunyuan/Hunyuan3D-2.1 `82920d6` | Tencent Community | 29 GB (shape 10 GB) | generate, texture |
| [`triposg/`](triposg/README.md) | VAST-AI-Research/TripoSG `fc5c409` | MIT | 12 GB | generate (draft) |
| [`sam3dobjects/`](sam3dobjects/README.md) | facebookresearch/sam-3d-objects `f91db41` | SAM License | 24 GB | generate, segment |
| [`sam3dbody/`](sam3dbody/README.md) | facebookresearch/sam-3d-body `b5c765a` | SAM License | 16 GB | reconstruct body (MHR) |
| [`lam/`](lam/README.md) | aigc3d/LAM `3395736` | Apache-2.0 code / weight licence | 12 GB | reconstruct head (ARKit) |
| [`cadrecode/`](cadrecode/README.md) | filaPro/cad-recode `03e3262` | CC BY-NC 4.0 | 8 GB | cad (CadQuery script) |

Not yet scaffolded as servers (still selectable via `kind: command` or `http` in `configs/backends.yaml`):
`deca`, `smplx`, `text2cad`, `hunyuan3d_part`. Contributions welcome — copy
`_template/` and add a README with the pin and licence gate.

## Common adapter pitfalls

- **Units.** Upstream demos frequently export OBJ in arbitrary units. Check the
  bounding box against your prompt dimensions and scale to metres in the
  handler, not in Forge3D (the QA gate will catch a wrong scale anyway, but a
  normalised handler passes on the first attempt).
- **Coordinate system.** GLB is Y-up. Most image-to-3D repos produce Z-up
  meshes in memory; rotate before export (TRELLIS/TripoSG pipelines differ).
- **Gaussian outputs.** LAM and SAM 3D Objects may produce Gaussians or
  splats; return a mesh GLB plus optional `gaussian.ply` artifact. If mesh
  extraction is experimental, say so in the README and keep the mesh path
  behind an explicit parameter.
- **Texturing needs an image.** Hunyuan3D 2.1's texture stage is image-driven.
  For text-only prompts the pipeline skips/falls back to geometry only; do not
  hallucinate a texture.
- **Action dispatch.** Image-to-3D models answer `generate`/`reconstruct`;
  `refine`/`texture`/`rig` can be implemented as no-op passthroughs that copy
  the previous scene forward, but declare that in metadata so QA does not
  mistake a passthrough for a real rig.
- **Licences are not enforced by servers.** They are encoded in
  `configs/backends.yaml` (`commercial_ok`, `region_restrictions`) and
  filtered by `Registry.backend_names_for` before the request is ever sent.
  Keep that table truthful when you bump a model.

## Testing an adapter without a GPU

1. Run the template server with `handler_example:generate` (covered by
   `tests/test_server_template.py`).
2. Use `forge3d doctor --probe` to verify `/health`.
3. Run a single task with `forge3d run "<prompt>" --backend <id> --no-repair`
   and inspect `runs/<job>/stages/<stage>/` for stdout/stderr and the QA report
   under `runs/<job>/qa/report.md`.
