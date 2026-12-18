# 许可证与合规说明

> **不是法律意见。** 本文件与 `configs/backends.yaml` 中的 `license`、
> `license_class`、`commercial_ok`、`region_restrictions` 是工程路由提示，
> 帮助在编译期避免明显不合规的组合；发布产品前请让法务核对上游 `LICENSE`、
> **模型权重许可**（常与代码许可不同）与数据集条款。

## 1. Forge3D 自身

- 代码：**Apache License 2.0**（`LICENSE`、`NOTICE`）。
- 仓库**不内嵌**任何第三方源代码、模型权重或数据集；上游通过 HTTP 协议、
  命令行子进程或容器调用（`servers/README.md`、`backends/`）。
- 文档与配置中引用的上游名称、star 数与 commit 仅作事实性记录与可复现 pin。

## 2. 许可证分类（`schema.py::LicenseClass`）

| 类别 | 含义 | 例子（详见下表） |
|---|---|---|
| `permissive` | MIT / Apache-2.0 / BSD 类，保留版权与许可声明即可 | TRELLIS.2, TripoSG, LAM 代码（权重另核）, CadQuery, trimesh, Open3D |
| `restricted` | 有自定义条款：地区排除、用户数/营收门槛、商业需额外授权 | Hunyuan3D 2.1/Part（Tencent Community License）, SAM 3D Objects/Body（SAM License） |
| `noncommercial` | 明确禁止商业使用或仅研究用途 | DECA/EMOCA（FLAME/MPI）, SMPL-X, SMPLer-X, CAD-Recode（CC BY-NC 4.0）, Text2CAD（CC BY-NC-SA 4.0） |
| `copyleft` | GPL/AGPL 类；分发衍生作品有源码义务 | Blender（GPL-2.0+）, PyMeshLab（GPL-3.0）, OpenSCAD（GPL-2.0）, blender-mcp（GPL-3.0） |
| `unknown` | 未核实或许可证缺失——不得商用 | — |

`BackendSpec.commercial_ok` 三态：`yes` / `review` / `no`。

**过滤规则（编译期，`Registry.backend_names_for`）**：

- `Constraints.commercial_use == True`：仅保留 `commercial_ok == "yes"` 的后端。当前保留：`mock`、`trellis2`、`triposg`、`cadquery`；其余（含 `blender`、`pymeshlab` 等 copyleft/review）被剔除。`hunyuan3d21`、`hunyuan3d_part`、`sam3d_objects`、`sam3d_body`、`lam`、`deca`、`smplx`、`cadrecode`、`text2cad` 均为 `review`/`no` 而被剔除。
- `Constraints.max_vram_gb`：剔除显存超限后端（CPU 后端为 0 GB）。
- 非商业用途默认 `commercial_use=False`，全部后端可用（仍受 VRAM 过滤）。

## 3. 注册表 15 个后端的许可证

| 后端 id | 上游 | 代码许可证（记录值） | 类别 | commercial_ok | 备注 |
|---|---|---|---|---|---|
| `mock` | 本仓库 | Apache-2.0 | permissive | yes | 程序化几何 |
| `trellis2` | microsoft/TRELLIS.2 | MIT | permissive | yes | **权重模型卡需单独核对**；如模型卡有限制，将 `commercial_ok` 改为 `review` |
| `hunyuan3d21` | Tencent-Hunyuan/Hunyuan3D-2.1 | Tencent Community License | restricted | review | 地区排除 EU/UK/韩国；可能有用户/营收门槛，需读原文 |
| `hunyuan3d_part` | Tencent-Hunyuan/Hunyuan3D-Part | Tencent Community License | restricted | review | 同上 |
| `triposg` | VAST-AI-Research/TripoSG | MIT | permissive | yes | 权重模型卡一并核对 |
| `sam3d_objects` | facebookresearch/sam-3d-objects | SAM License | restricted | review | 自定义 Meta 条款 |
| `sam3d_body` | facebookresearch/sam-3d-body | SAM License | restricted | review | 同上；MHR 资产/权重条款需核对 |
| `lam` | aigc3d/LAM | Apache-2.0（代码）; 权重许可单独 | permissive | review | 见上游 `LICENSE_WEIGHT` |
| `deca` | YadiraF/DECA | MPI 非商业（FLAME） | noncommercial | no | 需注册 FLAME；研究用途 |
| `smplx` | vchoutas/smplx | SMPL-X 研究许可 | noncommercial | no | 模型文件需注册下载；商用需 Max Planck 许可 |
| `cadrecode` | filaPro/cad-recode | CC BY-NC 4.0 | noncommercial | no | 严格非商业；衍生也受限 |
| `text2cad` | SadilKhan/Text2CAD | CC BY-NC-SA 4.0 | noncommercial | no | 非商业 + 相同方式共享（SA） |
| `cadquery` | CadQuery/cadquery | Apache-2.0 | permissive | yes | 依赖 OCCT（LGPL-2.1 with exception，需保留声明） |
| `blender` | blender/blender | GPL-2.0+ | copyleft | review | 仅子进程调用，不链接进核心；分发 Blender 二进制时遵循 GPL |
| `pymeshlab` | cnr-isti-vclab/PyMeshLab | GPL-3.0 | copyleft | review | 仅 CLI 子进程边界；若分发/修改需遵循 GPL |

## 4. 生态其他项目的许可证（LANDSCAPE 中出现但未进注册表）

| 项目 | 许可证（记录值） | 使用建议 |
|---|---|---|
| microsoft/TRELLIS | MIT | 宽松 |
| Tencent-Hunyuan/Hunyuan3D-2 / Omni | Tencent 系列 | 同 2.1 条款族 |
| SMPLer-X | 非商业（SMPL-X 派生） | 研究 |
| 4D-Humans | MIT（代码；权重另核） | 核对权重 |
| EMOCA | FLAME 系非商业 | 研究 |
| MoGe | 见上游 | 核对 |
| earthtojake/text-to-cad | MIT | 宽松；注意它依赖宿主代理 |
| OpenSCAD | GPL-2.0 | 子进程 |
| blender-mcp | GPL-3.0 | 子进程/独立服务 |
| trimesh | MIT | 宽松（核心依赖） |
| Open3D | MIT | 宽松 |
| InstantMesh | Apache-2.0 | 宽松 |
| stable-fast-3d | Stability 许可 | 核对 |
| threestudio | Apache-2.0 | 宽松 |
| PyTorch3D / nvdiffrast | 见上游（BSD 风格等） | 核对 |
| DeepSeek API 输出 | 受 DeepSeek 服务条款约束 | 核对 API 条款与数据使用政策 |

## 5. 合规操作清单

**MIT / Apache-2.0 / BSD**
- 发行包含上游代码/二进制的镜像时，保留版权声明、LICENSE 文本与 NOTICE（Apache-2.0 第 4 条）；修改过的 Apache 文件需标注。
- 通过 HTTP/子进程调用而不分发上游代码时，通常不触发 Forge3D 核心的源码义务；但模型**权重**与**输出**可能另有条款。

**GPL / 类 copyleft（Blender、PyMeshLab、OpenSCAD）**
- Forge3D 核心不 import、不链接、不复制 GPL 代码；仅通过 `subprocess` / 网络协议在独立进程中调用，属于“聚合/独立程序”边界的工程实践。
- 若你**分发**包含 GPL 程序的 Docker 镜像，需要履行 GPL 的源码提供等义务；只在自己的机器上运行风险较低。最终请咨询法务。

**非商业 / 受限（CC BY-NC、SMPL-X、FLAME、SAM、Tencent、LAM 权重）**
- 不要把对应后端的输出用于商业交付；Forge3D 的 `commercial_use=true` 会自动过滤 `review`/`no` 后端，但**如果用户把非商业后端生成的资产手动导入商业项目**，过滤器无法阻止。
- 商业用途推荐组合：通用物体 `trellis2`/`triposg`（核对权重模型卡）；硬表面 `cadquery` + DeepSeek 脚本；face/body 目前缺少完全宽松许可的高质量可动画资产——这是生态现状（见 GAPS/ROADMAP），需要自有权重、商业授权或自建数据。
- 地区限制（Hunyuan3D 的 EU/UK/韩国）需要服务部署侧额外检查，Forge3D 仅记录在 `region_restrictions` 中，尚未在路由时自动判定地域。

**模型权重**
- 代码许可证 ≠ 权重许可证。TRELLIS.2、TripoSG、LAM、SAM 3D Body、4D-Humans 等都要读 Hugging Face/发布页的模型卡与 `LICENSE_WEIGHT`（如有）；发现不一致时更新 `configs/backends.yaml` 并跑 `scripts/pin_backends.py` 记录。`scripts/pin_backends.py` 抓取的 `spdx` 来自 GitHub 仓库许可证 API，不覆盖权重。

## 6. 贡献者注意

- 新增后端时必须在 `configs/backends.yaml` 填 `license`、`license_class`、`commercial_ok`、`region_restrictions`、`upstream`、`commit`，并在 PR 描述中贴出上游许可证链接/权重许可来源。
- 不要提交上游代码、权重、数据集或 `.env`；`.gitignore` 已排除 `weights/`、`*.glb`（测试夹具除外）等。
- 不要修改既有后端的 `commercial_ok` 而没有许可证依据或链接。
