# 上游集成登记表（Pins, Adapters, Status）

`configs/backends.yaml` 是机器可读的 pin 登记表；本文件记录每个上游在 Forge3D 中的
接入方式、已验证项、未验证项与升级步骤。所有 commit 快照日期：**2026-12-18**。

## 1. 状态图例

- ✅ **已在本环境验证**：有自动化测试或端到端运行证据（CPU/mock）。
- 🧱 **脚手架/协议就绪，未接真实推理**：代码与协议已测，但模型权重/GPU 未在本机运行。
- 🟡 **代码已实现，缺运行时依赖未实测**：逻辑由测试或设计覆盖，但本环境缺少该重依赖。

| 后端 id | 上游 / pin (2026-12-18) | 许可证（记录） | 接入方式 | 状态 | 说明 |
|---|---|---|---|---|---|
| `mock` | 本仓库 `mockgen.py` | Apache-2.0 | 进程内 | ✅ | 5 类程序化生成 + passthrough；`tests/test_pipeline.py::test_all_five_pipelines_pass_with_mock` 覆盖 |
| `trellis2` | `microsoft/TRELLIS.2` `75fbf01` | MIT | `kind: http` + `servers/trellis2/` | 🧱 | 24GB 4B O-Voxel；handler 需按上游推理 API 接线；`refine`/`texture` 复用上一阶段网格待实现 |
| `hunyuan3d21` | `Tencent-Hunyuan/Hunyuan3D-2.1` `82920d6` | Tencent Community | `kind: http` + `servers/hunyuan3d21/` | 🧱 | 29GB（shape-only ~10GB）；自研光栅器构建复杂；texture 需图片 |
| `hunyuan3d_part` | `Tencent-Hunyuan/Hunyuan3D-Part` `e96be06` | Tencent Community | `kind: http`（无独立目录） | 🧱 | 场景阶段候选；分件-逐件生成-装配调度未实现 |
| `triposg` | `VAST-AI-Research/TripoSG` `fc5c409` | MIT | `kind: http` + `servers/triposg/` | 🧱 | 12GB 草稿层；需要图片输入；自定义解码器扩展需编译 |
| `sam3d_objects` | `facebookresearch/sam-3d-objects` `f91db41` | SAM License | `kind: http` + `servers/sam3dobjects/` | 🧱 | 物体/场景重建 + 掩码；可返回 Scene 目录 |
| `sam3d_body` | `facebookresearch/sam-3d-body` `b5c765a` | SAM License | `kind: http` + `servers/sam3dbody/` | 🧱 | MHR 全身；rig 元数据由 handler 写 Scene IR；头部细节弱 |
| `lam` | `aigc3d/LAM` `3395736` | Apache-2.0 code / 权重另核 | `kind: http` + `servers/lam/` | 🧱 | 高斯头；网格导出路径需按 pin 验证；ARKit blendshape 命名需对齐 |
| `deca` | `YadiraF/DECA` `a11554a` | MPI 非商业 | `kind: http`（无目录） | 🧱 | FLAME 基线；商业过滤器移除 |
| `smplx` | `vchoutas/smplx` `1265df7` | SMPL-X 研究许可 | `kind: command` → `scripts/smplx_forward.py` | 🟡 | 脚本已实现：读取参数 JSON，加载 SMPL-X 模型，导出 GLB/关节 JSON；本机无 smplx/torch/模型文件，未实测 |
| `cadrecode` | `filaPro/cad-recode` `03e3262` | CC BY-NC 4.0 | `kind: http` + `servers/cadrecode/` | 🧱 | 点云→CadQuery 脚本；脚本必须经 `validate_cad_script` + 子进程执行 |
| `text2cad` | `SadilKhan/Text2CAD` `669a814` | CC BY-NC-SA 4.0 | `kind: http`（无目录） | 🧱 | 研究级；商业移除 |
| `cadquery` | `CadQuery/cadquery` `037c089` | Apache-2.0 | `kind: cadquery`（本机子进程沙箱） | 🟡 | 后端代码完成：AST 校验、`python -I`、rlimit、STEP/STL→Scene；本机未装 CadQuery，未实测 STEP；默认脚本为带 4 孔板件 |
| `blender` | blender/blender（无固定 commit，使用本机版本） | GPL-2.0+ | `kind: blender`（`blender -b --python`） | 🟡 | `retopo`/`convert`/`render` 脚本已写；本机无 Blender，未实测；`rig` action 不支持（回退） |
| `pymeshlab` | `cnr-isti-vclab/PyMeshLab` `9c30334` | GPL-3.0 | `kind: command` | 🧱 | 默认命令 `pymeshlab-cli repair {mesh} {out}` 是占位约定；需提供包装 CLI 或在 `configs/backends.yaml` 改命令；本机未安装 |

**mock/http/command 基础设施** ✅ 已验证：`tests/test_backends.py`（HTTP 协议桩、command 子进程）、`tests/test_server_template.py`（真实启动模板服务器 + `handler_example`）、`tests/test_pipeline.py`（五条管线 + CLI）、`tests/test_qa.py`、`tests/test_eval.py`、`tests/test_router.py`、`tests/test_compiler.py`、`tests/test_reasoning.py`、`tests/test_schema_scene.py`。

## 2. 升级/刷新上游 pin

```bash
python scripts/pin_backends.py --offline            # 结构自检
python scripts/pin_backends.py                      # 查询 GitHub：打印 pin vs HEAD、star、spdx
GITHUB_TOKEN=... python scripts/pin_backends.py --write   # 更新 configs/backends.yaml 的 commit 行
python scripts/pin_backends.py --write --check      # CI 漂移检查（有变化退出码 1）
```

- `--write` 只改 `commit:` 行（保留注释与其他字段）；快照写入 `docs/upstream_snapshot.json`。
- 升级模型后请：更新 `servers/<id>/README.md` 的 pin、检查 handler 兼容性、跑对应测试与至少一个真实任务；如果是新模型 ID/新模型族，在 `backends.yaml` 新增条目而不是覆盖旧 pin，便于复现历史结果。
- `blender` 无固定 commit（使用本机安装）；可在 `backend.model_extra` 记录版本，`doctor` 会显示二进制路径。

## 3. 架构级集成限制（必须知道）

1. **跨阶段 artifact 传递**：`StageContext` 在本地维护 `scene_dir/mesh_path/cad_path/qa`，local/blender 阶段可以使用；但 `HTTPBackend` 的请求体只包含 `prompt/image_b64/params/seed`，**不会上传上一阶段生成的网格**。因此 `refine`（TRELLIS.2/ Hunyuan3D）与 `texture`（Hunyuan3D 2.1）在真实远程后端上目前无法消费上游几何；它们在模板中是 `optional`，实现时应把 `scene_dir` 或网格路径放入 `params`（共享卷）或扩展协议支持 artifact 上传/引用（ROADMAP v0.3）。
2. **rig / retopo 产物未回写场景**：`blender retopo` 返回独立的 `retopo.glb` artifact，executor 仅收集 artifact，不会用它替换后续 QA 的 Scene；`blender rig` 未实现。`mock` 的 `rig`/`retopo` 阶段在有场景时是 passthrough（rig 信息实际来自 reconstruct 阶段）。
3. **质量/默认参数**：`configs/backends.yaml` 的 `quality`/`speed` 是工程估计，用于排序与展示，不是实测基准值。`docs/EVAL.md` 的真实跑分会更新它们。
4. **场景分件**：`hunyuan3d_part` 若返回 `scene_dir` 会被 executor 直接加载；本地 `segment` 只在输入为单个 GLB 时按连通分量拆分。按语义逐件生成再装配尚未实现。
5. **CadQuery 后端脚本来源**：当前从 `params.cad_script`、`req.params.cad_script`、以 `import cadquery` 开头的 prompt，或默认板件模板取脚本；LLM 自动写 CAD 脚本的闭环尚未接入（ROADMAP v0.3）。

## 4. 各上游接入要点（与 `servers/*/README.md` 对应）

| 上游 | 关键陷阱 | 输出契约 |
|---|---|---|
| TRELLIS.2 | 归一化尺度、Y-up 转换、权重许可核对；PBR 输出要写回 GLB | 网格 GLB（米/Y-up）+ 可选贴图；24GB |
| Hunyuan3D 2.1 | 自研光栅器/可微渲染扩展编译；texture 必须图片；地区/商业条款 | shape GLB 或 textured GLB；29GB / 10GB shape-only |
| TripoSG | 必须图片；解码器扩展；质量参数；无贴图 | 网格 GLB；12GB |
| SAM 3D Body | MHR 骨架而非 SMPL-X；相机坐标→规范米/Y-up；≥15 关节写进 `Rig`；身份/头部弱 | Scene 目录（mesh + rig）或 mesh GLB + metadata |
| SAM 3D Objects | 掩码/部件、Splat/高斯输出需转网格；SAM License | Scene 目录多节点或 GLB |
| LAM | 高斯表示与网格导出版本差异；权重许可；ARKit blendshape 命名 | 网格 GLB + `Rig(kind=arkit, blendshapes≥40)`；可选高斯 PLY |
| CAD-Recode | 点云输入；生成代码必须沙箱执行；CC BY-NC 4.0 | artifacts: cad(step) + mesh(stl/glb) + code(py) + metadata.cad_script |
| CadQuery（本地） | 脚本安全（AST 白名单）、毫米→米、Z-up→Y-up、STL 由 OCCT 导出后转 Scene | `part.step` + `scene/mesh.glb` + provenance.cad_script |
| SMPL-X（command） | 模型文件注册许可、smplx/torch 依赖、FLAME 与 SMPL-X 参数格式 | `smplx.glb` + `smplx_joints.json`（当前 command 后端只收集网格 artifact，关节尚未写入 Scene Rig —— 限制） |

## 5. 本地未验证依赖清单（给贡献者）

要在目标机器上完成真实端到端验证，需要：

- CadQuery：`pip install 'forge3d[cad]'`（含 OCCT 轮子，约数百 MB）；运行 `forge3d run "做一个80x40x6mm的铝合金支架，导出 STEP，公差0.1mm" --backend cadquery --no-llm`，确认 `qa` 通过且 `stages/cad/cad_out/part.step` 存在、可被 FreeCAD/OCCT 打开。
- Blender 4.x：安装后设 `FORGE3D_BLENDER_BIN`，测试 `retopo`（带 `max_triangles`）与 `render`（会产 `render.png`，可进一步触发 VLM critic）。
- GPU 后端：按 `servers/<id>/README.md` 在固定 commit 上安装并实现 handler；用 `forge3d doctor --probe` 与单任务验证；再把真实结果反馈进 `bench/results/`（不要提交大文件/权重）。
- DeepSeek：设置 `DEEPSEEK_API_KEY`，运行 `forge3d models sync`、`forge3d models probe`、`python scripts/check_deepseek.py --live --probe`，至少验证一次 `--fill-slots` 与一次真实修复规划/视觉批评。
