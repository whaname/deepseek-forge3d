# 开源 3D 生成与工具生态地图（2026-12-18 快照）

> 数据来源：GitHub API / 仓库 README（star 数、默认分支 HEAD、许可证）与模型卡。
> star 数是当天快照，会变化；许可证以各仓库 `LICENSE` / 权重许可原文为准。
> `configs/backends.yaml` 是 Forge3D 实际使用的机器可读版本，本文件解释取舍。

## 1. 通用物体 / 图像转 3D

| 项目 | Stars | 许可证 | 显存 | 默认分支 HEAD（2026-12-18） | 定位与取舍 |
|---|---:|---|---:|---|---|
| [microsoft/TRELLIS.2](https://github.com/microsoft/TRELLIS.2) | 13,784 | MIT（权重需另行核对模型卡） | ~24 GB | `75fbf01` | 4B，1536³ O-Voxel，PBR，开放表面/内部结构，H100 上约 60s。**当前最强宽松许可通用模型**；无 rig、无部件语义、非 CAD |
| [microsoft/TRELLIS](https://github.com/microsoft/TRELLIS) | 14,606 | MIT | ~16 GB | `193e050` | 上一代，生态成熟，显存更低；被 TRELLIS.2 在质量上超越 |
| [Tencent-Hunyuan/Hunyuan3D-2.1](https://github.com/Tencent-Hunyuan/Hunyuan3D-2.1) | 4,784 | Tencent Community License（EU/UK/韩排除，商用需看条款） | ~29 GB（仅形状 ~10 GB） | `82920d6` | 无破洞几何 + 量产级 PBR 贴图；依赖重（自研光栅器），许可证限制明显 |
| [Tencent-Hunyuan/Hunyuan3D-2](https://github.com/Tencent-Hunyuan/Hunyuan3D-2) | 15,942 | Tencent Community License | ~16–24 GB | `f8db630` | 高 star 基线；2.1 的 PBR 与形状更好，Forge3D 默认选 2.1 |
| [Tencent-Hunyuan/Hunyuan3D-Omni](https://github.com/Tencent-Hunyuan/Hunyuan3D-Omni) | 676 | Tencent 系列 | ~16 GB+ | `4d47c0c` | 统一控制（点云/骨架/bbox 等）方向，年轻项目；未进默认管线 |
| [Tencent-Hunyuan/Hunyuan3D-Part](https://github.com/Tencent-Hunyuan/Hunyuan3D-Part) | 572 | Tencent 系列 | ~16 GB | `e96be06` | 部件分割 + 部件生成，场景/装配管线的粘合候选；较新，拓扑质量需验证 |
| [VAST-AI-Research/TripoSG](https://github.com/VAST-AI-Research/TripoSG) | 2,019 | MIT | ~12 GB | `fc5c409` | 1.5B rectified flow，无贴图高模；**便宜的第一档草稿**，贴图/绑定交给下游 |
| [facebookresearch/sam-3d-objects](https://github.com/facebookresearch/sam-3d-objects) | 7,869 | SAM License | ~24 GB | `f91db41` | 单图物体/场景重建 + 掩码，in-the-wild 物体强；许可证需审查 |
| [TencentARC/InstantMesh](https://github.com/TencentARC/InstantMesh) | 4,668 | Apache-2.0 | ~12 GB | `08822c5` | 多视图扩散 + 重建的经典路线；质量/速度已落后于 TRELLIS.2 |
| [Stability-AI/stable-fast-3d](https://github.com/Stability-AI/stable-fast-3d) | 2,008 | 见上游（Stability 社区许可） | ~8 GB | `ff21fc4` | 快速单图转带 UV 网格；对复杂拓扑/背面一致性一般 |
| [threestudio-project/threestudio](https://github.com/threestudio-project/threestudio) | 7,072 | Apache-2.0 | 视配置 | `28d9d80` | SDS/多视图研究框架，不是开箱产品；作为实验后端而非默认 |

**结论**：通用物体默认级联 `triposg`（草稿/省显存）→ `trellis2`（主质量）→ `hunyuan3d21`（PBR 贴图，但受许可证/显存约束）。TRELLIS.2 是唯一同时满足 MIT + 顶级质量 + 可接受速度的选项，因此是 `commercial_ok: yes` 的主推。

## 2. 人脸 / 数字人头部

| 项目 | Stars | 许可证 | 显存 | HEAD | 定位与取舍 |
|---|---:|---|---:|---|---|
| [aigc3d/LAM](https://github.com/aigc3d/LAM) | 1,125 | Apache-2.0（代码）；权重许可单独（见 `LICENSE_WEIGHT`） | ~12 GB | `3395736` | 单图秒级可动画高斯头，支持表情 blendshape；网格导出（MeshLAM）较新，需要验证拓扑；**默认 face 首选**（商用标记为 review） |
| [YadiraF/DECA](https://github.com/YadiraF/DECA) | 2,547 | MPI 非商业（FLAME 相关） | ~8 GB | `a11554a` | 可靠的 FLAME 表情/细节基线；固定拓扑，无头发/牙齿，研究许可 |
| [radekd91/emoca](https://github.com/radekd91/emoca) | 865 | 见上游（FLAME 非商业影响） | ~8 GB | `e0be0db`（`release/EMOCA_v2`） | 情绪/表情细节更强，工程复杂；未进默认级联，可做研究增强 |
| [vchoutas/smplx](https://github.com/vchoutas/smplx) | 2,800 | SMPL-X 研究许可（需注册下载，商用另购） | 0（参数化） | `1265df7` | SMPL-X 参数化人体/头手模型；Forge3D 通过 `command` 后端 `scripts/smplx_forward.py` 调用 |
| [SMPLer-X](https://github.com/caizhongang/SMPLer-X) | 1,240 | 见上游（SMPL-X 派生，非商业） | ~12 GB | `064baef` | 单图全身参数回归强基线；未进默认管线 |
| [facebookresearch/sam-3d-body](https://github.com/facebookresearch/sam-3d-body) | 3,850 | SAM License | ~16 GB | `b5c765a` | SOTA 全身 HMR，MHR 模型，可 prompt 2D 关键点/掩码；头部细节弱，作为 face 后备（及 body 首选） |
| [microsoft/MoGe](https://github.com/microsoft/MoGe) | 3,249 | 见上游 | ~4 GB | `7ff472d` | 单目几何/点云估计；为 CAD-Recode 等提供点云输入，不在默认管线 |

**结论**：头部与身体是两套表示（FLAME/ARKit vs SMPL-X/MHR）。当前没有单一开源模型能同时覆盖“秒级可动画头 + 全身 MHR + 商业友好权重”。Forge3D 把它们拆成 `face_avatar` 与 `body_avatar` 两条管线，并在 Scene IR 里用 `Rig.kind` 显式标注参数化，避免混用。

## 3. 人体 / 动作

| 项目 | Stars | 许可证 | 显存 | HEAD | 定位与取舍 |
|---|---:|---|---:|---|---|
| [facebookresearch/sam-3d-body](https://github.com/facebookresearch/sam-3d-body) | 3,850 | SAM License | ~16 GB | `b5c765a` | 单图全身、脚/手/遮挡好；MHR 骨架；**body 首选**（商用 review） |
| [vchoutas/smplx](https://github.com/vchoutas/smplx) | 2,800 | SMPL-X 研究许可 | 0 | `1265df7` | 参数化 + 关节；需要注册模型文件；适合参数驱动与 retarget |
| [SMPLer-X](https://github.com/caizhongang/SMPLer-X) | 1,240 | 非商业（SMPL-X 派生） | ~12 GB | `064baef` | 单图 SMPL-X 回归；可作 smplx 参数来源 |
| [shubham-goel/4D-Humans](https://github.com/shubham-goel/4D-Humans) | 1,754 | MIT（模型权重另核） | ~8 GB | `efe18de` | 视频 4D 人体（SMPL）；静态单图非首选，但 MIT 代码友好 |

**缺口**：MHR 与 SMPL-X 的骨架/蒙皮不互通；Forge3D 目前只统一“关节列表 + 命名”的 Rig 元数据，蒙皮权重与 retarget 未实现。

## 4. 硬表面 / CAD

| 项目 | Stars | 许可证 | 显存 | HEAD | 定位与取舍 |
|---|---:|---|---:|---|---|
| [earthtojake/text-to-cad](https://github.com/earthtojake/text-to-cad) | 29,012 | MIT | 0 | `5ee29e3` | 爆火的“agent skill”：让编码代理写 build123d/OCCT 脚本做 CAD；**不是**独立模型，本质是给 LLM 的 CAD 工作流/技能包。启发 Forge3D 的“LLM 写受限 CadQuery 脚本 + 确定性内核执行”路线 |
| [CadQuery/cadquery](https://github.com/CadQuery/cadquery) | 6,333 | Apache-2.0 | 0 | `037c089` | Python 参数化 B-rep（OCCT），精确 STEP 导出；**Forge3D 精确 CAD 内核**，脚本在子进程沙箱执行 |
| [filaPro/cad-recode](https://github.com/filaPro/cad-recode) | 291 | **CC BY-NC 4.0** | ~8 GB | `03e3262` | 点云→CadQuery 代码，精确-ish 参数化；非商业，作为研究/非商用回退 |
| [SadilKhan/Text2CAD](https://github.com/SadilKhan/Text2CAD) | 509 | **CC BY-NC-SA 4.0** | ~8 GB | `669a814` | 文本→CAD 构造序列；研究级，仅简单零件；非商业 |
| [openscad/openscad](https://github.com/openscad/openscad) | 10,934 | GPL-2.0 | 0 | `cbcbbda` | 脚本化 CSG，适合 3D 打印；GPL，进程边界调用 |
| [blender/blender](https://github.com/blender/blender) | —（官方仓库） | GPL-2.0+ | 0（CPU/GPU 渲染可选） | 见本机安装 | 网格重拓扑/UV/绑定/渲染/格式转换；GPL 但只通过 CLI 子进程调用 |

**结论**：文本→精确 CAD 仍是最大短板（CAD-Recode/Text2CAD 均非商业且只覆盖简单零件）；最务实路线是让 DeepSeek 写 CadQuery 脚本 + 白名单沙箱 + QA 尺寸校验 + 最多两轮确定性修复/重试。`earthtojake/text-to-cad` 证明了这条路线在社区的需求量，但 Forge3D 用 CadQuery/OCCT 固定了 Python 栈与可审计约束。

## 5. 场景 / 部件 / 后处理 / 基础设施

| 项目 | Stars | 许可证 | HEAD | 用途 |
|---|---:|---|---|---|
| [Tencent-Hunyuan/Hunyuan3D-Part](https://github.com/Tencent-Hunyuan/Hunyuan3D-Part) | 572 | Tencent 系列 | `e96be06` | 部件分割/生成（场景管线候选） |
| [facebookresearch/sam-3d-objects](https://github.com/facebookresearch/sam-3d-objects) | 7,869 | SAM License | `f91db41` | 物体/场景重建与分割 |
| [mikedh/trimesh](https://github.com/mikedh/trimesh) | 3,772 | MIT | `b185452` | Forge3D 核心网格 I/O、布尔（manifold3d）、场景导出 |
| [isl-org/Open3D](https://github.com/isl-org/Open3D) | 14,357 | MIT | `d40a92d` | 点云/网格处理、重建、可视化；可作为后续 local ops 加速器 |
| [cnr-isti-vclab/PyMeshLab](https://github.com/cnr-isti-vclab/PyMeshLab) | 1,007 | GPL-3.0 | `9c30334` | 修复/重网格/简化；GPL，经 CLI 子进程调用 |
| [facebookresearch/pytorch3d](https://github.com/facebookresearch/pytorch3d) | 10,023 | 见上游（BSD 风格） | `47f40e3` | 可微渲染/Chamfer 等；GPU 基准与训练用，不在核心依赖 |
| [NVlabs/nvdiffrast](https://github.com/NVlabs/nvdiffrast) | 1,957 | 见上游 | `253ac4f` | 可微光栅化，多为上游模型依赖（Hunyuan3D 等） |
| [ahujasid/blender-mcp](https://github.com/ahujasid/blender-mcp) | 39,823 | GPL-3.0 | `4cae3ff` | Blender MCP 服务器（社区高热度）；Forge3D 不内嵌 MCP，直接用 `blender -b --python`；可桥接其场景能力 |
| [TencentARC/InstantMesh](https://github.com/TencentARC/InstantMesh) | 4,668 | Apache-2.0 | `08822c5` | 备选多视图重建 |
| [Stability-AI/stable-fast-3d](https://github.com/Stability-AI/stable-fast-3d) | 2,008 | Stability 许可 | `ff21fc4` | 备选快速带 UV 网格 |
| [threestudio-project/threestudio](https://github.com/threestudio-project/threestudio) | 7,072 | Apache-2.0 | `28d9d80` | 研究框架 |

> 注：`earthtojake/text-to-cad` 的 star 数（~2.9 万）显著高于多数 3D 生成模型，说明社区对“代理 + CAD 脚本”路线的关注强于对又一个端到端网格模型的关注；但它本身依赖宿主代理（Claude/Cursor 等），Forge3D 的差异在于 DeepSeek 原生、跨任务路由、可替换后端与可测协议。

## 6. 各维度的“最好选择”（截至 2026-12）

| 维度 | 首选（宽松许可优先） | 备选 / 受限 |
|---|---|---|
| 通用物体几何质量 | TRELLIS.2 (MIT, 24GB) | Hunyuan3D 2.1（PBR 强，许可证受限，29GB） |
| 低成本草稿 | TripoSG (MIT, 12GB) | TRELLIS（16GB） |
| PBR 贴图 | Hunyuan3D 2.1 | TRELLIS.2 PBR 分支 |
| 单图全身人体 | SAM 3D Body (MHR) | SMPLer-X / 4D-Humans（SMPL） |
| 参数化人体 | SMPL-X（需注册/许可） | — |
| 可动画头部 | LAM（代码 Apache，权重待审） | DECA / EMOCA（FLAME 非商业） |
| 分部件场景 | Hunyuan3D-Part + SAM 3D Objects | 自研分割 + local ops |
| 精确 CAD / STEP | CadQuery + LLM 脚本（Apache-2.0 内核） | CAD-Recode / Text2CAD（非商业） |
| 网格修复 | local 确定性修复 + PyMeshLab（GPL） | Open3D |
| 重建/绑定/渲染 | Blender 子进程 | blender-mcp |

## 7. 对 Forge3D 的直接启示

1. **不要重新训练/封装一个万能模型**：按任务路由到最佳专家，比堆一个模型更现实。
2. **许可证是一等路由约束**：同一任务在商业/非商业模式下可能走完全不同的后端，配置必须机器可读。
3. **显存是级联设计依据**：先把 TripoSG/LLM 脚本/CadQuery 放第一档，再升到 24–29GB 级模型。
4. **缺口在“连接件”**：单位、坐标系、Scene 结构、rig 语义、QA、修复、评测协议——这些正是本仓库的核心代码。
5. **“更强”必须按任务族分别测量**：人脸看 blendshape/身份/拓扑，人体看 MHR/SMPL-X 对齐与脚部，硬表面看 STEP 与尺寸公差，通用物体看 Chamfer/F-score，场景看部件正确率。
