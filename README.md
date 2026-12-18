# DeepSeek Forge3D (`forge3d`)

**用 DeepSeek 做“总编排 + 质量闸门”，把已验证的开源 3D 专家模型粘成一套可运行、可评测、可替换的建模栈。**

覆盖五类任务：**人脸头像 / 全身人体 / 硬表面 CAD / 通用物体 / 场景装配**。

> **先说实话**：Forge3D 不是新的 3D 生成模型。真正的几何来自 [TRELLIS.2](https://github.com/microsoft/TRELLIS.2)、[TripoSG](https://github.com/VAST-AI-Research/TripoSG)、[Hunyuan3D 2.1](https://github.com/Tencent-Hunyuan/Hunyuan3D-2.1)、[SAM 3D Body](https://github.com/facebookresearch/sam-3d-body)、[LAM](https://github.com/aigc3d/LAM)、[CadQuery](https://github.com/CadQuery/cadquery) 等上游项目；Forge3D 负责路由、编译、许可证/显存过滤、过程边界适配、确定性 QA、修复、统一场景格式和推理预算。**“比 ChatGPT 更强”是一个需要用 `bench/` 协议证明的假设，不是本仓库的既成结论**；当前仓库提供可复现的评测协议与端到端 mock 验证，真实 GPU 后端适配器以引脚固定的脚手架 + 已测试的服务器协议形式提供。
>
> English summary: [README.en.md](README.en.md)

---

## 1. 为什么需要这一层？

现有开源 3D 项目各自很强，但**彼此不通**：

| 问题 | 例子 | Forge3D 的粘合方式 |
|---|---|---|
| 单位/坐标系不统一 | 图像转 3D 输出 Z-up 任意尺度；STEP 是毫米 | 统一 Scene IR（米、Y-up、右手系），每个后端出口归一化 |
| 没有统一资产结构 | 网格 / 关节 / 部件 / 材质各说各话 | `scene.json` + `meshes/*.glb`：节点图、语义、材质、Rig、来源追踪 |
| 没有质量门槛 | 模型输出破洞、浮壳、错尺度也照单全收 | 确定性 QA（水密/绕序/尺度/对称/骨骼/部件/STEP），未过闸门才升级推理预算 |
| 许可证混乱 | 研究权重混进商业管线 | `configs/backends.yaml` 记录 pin、许可证类别、地区限制；`commercial_use=true` 自动剔除不合规后端 |
| 缺少路由与修复闭环 | 脸/人体/硬表面用同一个万能模型 | 模板管线 + 费用递增级联 + 规则优先修复 + LLM 仅在规则无解时介入 |
| DeepSeek 默认长思考 | thinking 默认开启，路由也要“深度推理” | 分级 `reasoning_effort`、硬预算、缓存、2 轮修复上限、默认从不使用 `max` |

更完整的上游地图见 [docs/LANDSCAPE.md](docs/LANDSCAPE.md)，跨项目缺陷矩阵见 [docs/GAPS.md](docs/GAPS.md)。

---

## 2. 架构一览

```
用户请求（中文/英文/图片/尺寸/公差/导出格式）
        │
        ▼
 IntentRouter（规则优先，歧义才调用 DeepSeek，thinking=off）
        │  Intent：类型、约束(mm/公差/rig/STEP/面数)、复杂度
        ▼
 TaskCompiler（确定性） ──► JobSpec：模板管线 + 级联合并 + 许可证/VRAM 过滤 + 预算
        │
        ▼
 Executor（DAG）
   ├─ 依次尝试阶段候选：http 后端 / cadquery 沙箱 / blender / command / local
   ├─ 每次归一化到 Scene IR，记录 provenance
   ├─ 显式 `qa` 阶段：QA 未过 → 规则修复（最多 2 轮，无改善即停）
   │                  └─ 只有规则映射不到时才允许 DeepSeek 规划修复（带预算）
   └─ 可选 VLM critic（仅当有渲染图且失败/高复杂度）
        │
        ▼
 runs/<job>/{scene/,mesh.glb,qa/report.md,run.json,stages/...}
```

设计原则：

- **深思考只花在有证据的地方**：路由/编译/模板规划默认 `thinking: disabled`；1 次失败 `low`，2 次失败才 `high` + `deepseek-v4-pro`；`max` 默认禁用（详见 [docs/REASONING.md](docs/REASONING.md)）。
- **LLM 不能发明管线或后端**：DeepSeek 只做分类、有限槽位填充、修复选择、可选视觉批评；所有输出经 Pydantic 校验；编译器只从 `configs/pipelines.yaml` 和 `configs/backends.yaml` 选。
- **进程边界**：GPU 模型各自跑在独立 HTTP 服务/容器里（[servers/README.md](servers/README.md)），核心不导入 CUDA 生态；GPL 工具只通过子进程调用。
- **可替换**：模型升级 = 改 `configs/*.yaml` 里的一行 pin/endpoint；格式契约（Scene IR、HTTP 协议、QA profile）不动。

详见 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)。

---

## 3. 五条参考管线

| 任务 | 管线模板 | 首选后端 → 级联 | 关键 QA |
|---|---|---|---|
| 人脸/数字人 | `face_avatar` | `lam` → `deca` → `sam3d_body` → `mock`；可选 `refine`；`rig` | 水密、尺度 0.18–0.32m、左右对称、≥40 blendshapes |
| 全身人体 | `body_avatar` | `sam3d_body` → `smplx` → `mock`；可选 `refine` / `retopo`；`rig` | 水密、尺度 1.4–2.2m、对称、≥15 关节 |
| 硬表面/CAD | `hard_surface_cad` | `cadquery` → `cadrecode` → `text2cad` → `mock`；`validate` | 水密、毫米级包围盒公差、STEP（请求时强制） |
| 通用物体 | `general_object` | `triposg`（草稿）→ `trellis2` → `hunyuan3d21` → `mock`；`texture` / `repair` | 水密、材质、浮壳、面数 |
| 场景装配 | `scene_assembly` | `hunyuan3d_part` → `trellis2` → `triposg` → `mock`；`segment` / `assemble` | 水密、多部件 ≥2 节点、材质、尺度 |

后端会按 `commercial_use` 和 `max_vram_gb` 在编译期过滤：例如商业用途会剔除 LAM(权重待审)、DECA、SMPL-X、SAM 系列、CAD-Recode、Text2CAD 等；`mock` 始终是 CPU 兜底，但**不会伪造 STEP**（请求 `STEP` 时 mock 会诚实 FAIL QA）。详见 [docs/PIPELINES.md](docs/PIPELINES.md)。

---

## 4. 快速开始（纯 CPU，无需 API Key）

环境：Python ≥ 3.10（本仓库开发环境为 3.13）。

```bash
git clone https://github.com/whaname/deepseek-forge3d.git
cd deepseek-forge3d
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"            # 核心 + 测试；[mesh] 额外装 scipy 用于网格简化；[cad] 装 CadQuery
forge3d doctor                     # 查看依赖/后端/DeepSeek key 状态
forge3d plan "做一个80x40x6mm的铝合金支架，带四个安装孔，公差0.1mm" --no-llm
forge3d run  "做一个陶瓷杯子玩具" --no-llm --backend mock
forge3d qa   runs/<job>/scene --profile general
```

不用安装也能直接跑：

```bash
PYTHONPATH=src python scripts/demo.py            # 5 条管线全跑一遍（mock）
PYTHONPATH=src python -m pytest                  # 59 个测试，约 7 秒
PYTHONPATH=src python scripts/pin_backends.py --offline
```

或者直接看 CLI：

```bash
PYTHONPATH=src .venv/bin/python -m forge3d.cli --help
```

每次运行产出：

```
runs/<job_id>/
  run.json              # 状态、阶段、尝试记录、推理 trace、QA 摘要
  scene/scene.json      # Scene IR 源真相（单位、节点、材质、rig、provenance）
  scene/meshes/*.glb    # 每节点几何
  mesh.glb              # 展平的 GLB（可视化/交换用）
  qa/report.json|md     # 确定性 QA 报告
  stages/<stage_id>/    # 各阶段工作目录、stdout/stderr、qa、artifacts
  repairs/round_N/      # 修复轮次（若有）
```

### 开启 DeepSeek（可选）

```bash
cp .env.example .env    # 填入 DEEPSEEK_API_KEY
export DEEPSEEK_API_KEY=sk-...
forge3d models list             # 查看已配置的模型与策略
forge3d models sync             # GET /models，能力快照存到 cache/deepseek_models.json
forge3d plan "做一个有表情的数字人头像，ARKit 52 blendshapes" --fill-slots
forge3d run  "帮我搭建一个客厅场景，包含沙发和茶几"           # 缺省：有 key 时按预算调用
```

- 默认模型 `deepseek-flash`（视觉可用）；`deepseek-v4-pro` 仅用于 2 次失败后的升级。
- 没有 `DEEPSEEK_API_KEY`、或加 `--no-llm` 时，全流程纯规则可运行。
- 更新模型只需改 `configs/deepseek.yaml` 并用 `forge3d models probe` / `python scripts/check_deepseek.py --live --probe` 核对。

---

## 5. 接入真实 3D 后端（GPU）

每个 GPU 后端一个目录/容器，遵守极简 HTTP 协议（`GET /health` + `POST /v1/generate`，见 [servers/README.md](servers/README.md)）。仓库自带**零依赖、已测试**的模板服务器：

```bash
# 1) 先验证协议（CPU，返回一个盒子）
cd servers/_template
FORGE3D_HANDLER=handler_example:generate FORGE3D_SERVER_PORT=8199 python server.py

# 2) 按 servers/<backend>/README.md 在固定 commit 上装上游模型并补全 handler.py
#    然后启动，例如 TRELLIS.2：
#    cd servers/trellis2 && FORGE3D_HANDLER=handler:generate FORGE3D_SERVER_PORT=8101 python ../_template/server.py

# 3) 告诉 Forge3D 后端地址
export FORGE3D_TRELLIS2_URL=http://127.0.0.1:8101
forge3d doctor --probe
forge3d run "做一个陶瓷杯子玩具" --backend trellis2 --no-llm
```

已提供协议与脚手架的后端：`trellis2`、`hunyuan3d21`、`triposg`、`sam3dobjects`、`sam3dbody`、`lam`、`cadrecode`（见 [servers/README.md](servers/README.md) 表格与各目录 README，包含 pin、许可证闸门、字段约束与常见坑）。

其他接入方式（都在 `configs/backends.yaml` 里配置）：

- `kind: http`：任何符合协议的服务器；
- `kind: command`：调用已有 CLI，`{image} {prompt} {out} {out_file} ...` 占位符（如 `pymeshlab`、`smplx`）；
- `kind: cadquery`：受限 AST 白名单 + 子进程 + `RLIMIT` 的 CadQuery 脚本执行（精确 B-rep/STEP）；
- `kind: blender`：`blender -b --python` 做 decimate/转换/渲染（CPU 可跑）；
- `kind: mock`：确定性程序化几何，用于 CI、契约测试和演示。

> **当前真实后端状态（诚实说明）**：服务器协议、模板、HTTP/command/mock 后端、QA/修复/编译/调度均已在本环境测试通过；GPU 模型推理本身（TRELLIS.2 等）**没有在本机运行验证**，`servers/<backend>/handler.py` 是带 pinned commit 的待接线脚手架。`cadquery` 后端代码已完成但本机未安装 CadQuery，未实测 STEP 导出。`blender` 后端同理需要本机有 Blender。

---

## 6. 基准：怎么证明“更强”？

```bash
forge3d bench --tasks bench/tasks.yaml --backend mock --out bench/results/mock-baseline --label mock-smoke
```

- `bench/tasks.yaml` 是 15 个跨五类的种子任务（含尺寸/公差/STEP/rig/商业用途/面数预算等约束）。
- 指标：QA 通过率/均分、水密、Chamfer 距离(m)、F-score@阈值、法线一致性、包围盒 IoU、尺度误差、STEP 存在性、rig 完整度、LLM 调用数/推理 token/耗时。
- 任务可加 `reference: path/to/ref.glb` 启用几何配对指标（参考实现为纯 NumPy 点到三角面距离，大网格用 GPU 版替换）。
- **基线对比必须同题同硬件**：Forge3D 完整栈 vs 单模型直出 vs “ChatGPT/DeepSeek 直接生成 Three.js/OBJ 文本”的 LLM-only 基线。协议、指标定义、报告模板与统计注意事项见 [docs/EVAL.md](docs/EVAL.md)。
- 当前仓库**没有**真实模型跑分，也没有“已超过 ChatGPT”的结论；mock 跑分只证明协议与管线可执行。

---

## 7. 配置与目录

```
configs/
  backends.yaml      # 15 个后端的 pin、许可证、VRAM、任务、endpoint/命令
  pipelines.yaml     # 5 条模板管线与阶段级联
  qa_profiles.yaml   # 5+1 个 QA profile：权重、阈值、critical 检查、先验尺寸
  deepseek.yaml      # 模型能力、阶段 effort、预算、升级与停止规则、缓存
src/forge3d/
  schema.py          # 所有类型契约（Intent/JobSpec/Scene/QAReport/...）
  router.py          # 规则路由 + 约束解析（尺寸/公差/rig/STEP/面数）
  compiler.py        # Intent -> JobSpec（许可证/VRAM 过滤、预算）
  planner.py         # 槽位填充、修复选择、可选视觉批评
  executor.py        # DAG 执行、级联、QA 闸门、修复轮次、run.json
  backends/          # mock/http/command/cadquery/blender/local
  qa/                # checks.py / repair.py / report.py
  reasoning/         # policy.py（预算/升级/停止）、cache.py
  llm/               # deepseek.py（原始 HTTP，显式 thinking/effort）、prompts.py
  eval/              # metrics.py、runner.py
  server/            # 可选 FastAPI 服务（pip install 'forge3d[server]'）
servers/             # HTTP 协议、模板服务器、各后端 README+handler 脚手架
bench/               # tasks.yaml、结果目录（git 忽略）
scripts/             # demo.py、pin_backends.py、check_deepseek.py、smplx_forward.py
tests/               # 59 个测试
docs/                # 架构/推理/管线/评测/许可证/上游/差距/路线图/安全
```

---

## 8. 文档索引

- [docs/LANDSCAPE.md](docs/LANDSCAPE.md) — 开源 3D 生态地图（star/许可证/VRAM/取舍，2026-12-18 快照）
- [docs/GAPS.md](docs/GAPS.md) — 跨项目缺陷矩阵与 Forge3D 的粘合点
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — 组件、Scene IR、执行器、进程边界、安全
- [docs/REASONING.md](docs/REASONING.md) — DeepSeek V4.x API 特性、effort 策略、预算、缓存、升级、模型更新流程
- [docs/PIPELINES.md](docs/PIPELINES.md) — 五条管线逐阶段说明
- [docs/EVAL.md](docs/EVAL.md) — 基准协议、指标定义、基线设置、报告模板
- [docs/UPSTREAM.md](docs/UPSTREAM.md) — 每个上游的 pin、适配状态、已验证/未验证清单、升级方式
- [docs/LICENSES.md](docs/LICENSES.md) — 许可证分类、商业过滤、义务与非法律建议声明
- [docs/SECURITY.md](docs/SECURITY.md) — CadQuery 沙箱、命令后端、服务边界、密钥与上报
- [docs/ROADMAP.md](docs/ROADMAP.md) — 已交付 / 下一步 / 贡献方向
- [CONTRIBUTING.md](CONTRIBUTING.md) — 开发与提交流程

## 9. 已知限制

1. GPU 推理适配器是脚手架，需要在目标 GPU 上接线并实测；本仓库只验证了协议、mock 和 CPU 路径。
2. mock 后端是程序化几何（球/胶囊/布尔板件/马克杯/桌椅），用于契约与 CI，不代表神经模型质量。
3. `refine` / `texture` 阶段复用上一阶段网格的跨阶段 artifact 传递尚未打通（HTTP 请求体目前不携带上游网格二进制）；当前这些阶段为可选，未接通时会走 passthrough/mock 并记录。
4. Rig 是 Scene IR 元数据（关节列表 + blendshape 名称），**不是**完整 GLB 蒙皮权重；真正绑定/权重需要 Blender 或上游模型输出。
5. 场景管线的 `hunyuan3d_part` 分部件生成与 `segment`/`assemble` 目前为原型：mock 直接生成多节点场景；真实后端返回的 Scene 目录会被保留，但自动分件-逐件生成-装配的调度尚未实现。
6. QA 是确定性几何/结构门槛，不衡量语义相似度、审美或身份一致性；配对指标需要参考几何或人工评测。
7. `cadquery` / `blender` / `pymeshlab` / `smplx` 运行时依赖未随核心安装，需要按 extras 或各自 README 安装。
8. CadQuery 沙箱是纵深防御的一部分，不等同于强隔离；多租户不可信输入请放容器运行（见 [docs/SECURITY.md](docs/SECURITY.md)）。

## 10. 许可证

Forge3D 自身代码采用 **Apache-2.0**（见 [LICENSE](LICENSE) 与 [NOTICE](NOTICE)）。仓库**不内嵌**任何第三方源码或权重；上游通过进程/网络边界调用，保留各自许可证。商业使用前请阅读 [docs/LICENSES.md](docs/LICENSES.md) 与各上游仓库的 LICENSE / 权重许可。本仓库不提供法律意见。

## 11. 致谢

感谢以下上游项目及其作者（pins 与提交号见 `configs/backends.yaml`）：

TRELLIS.2, TripoSG, Hunyuan3D-2 / 2.1 / Part, SAM 3D Objects, SAM 3D Body, LAM, DECA, EMOCA, SMPL-X, SMPLer-X, 4D-Humans, MoGe, CAD-Recode, Text2CAD, earthtojake/text-to-cad, CadQuery, OpenSCAD, Blender, blender-mcp, trimesh, Open3D, PyMeshLab, PyTorch3D, nvdiffrast, InstantMesh, stable-fast-3d, threestudio.
