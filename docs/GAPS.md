# 跨项目缺陷矩阵与 Forge3D 的粘合点

本文件回答两个问题：**现有开源项目之间缺什么？Forge3D 具体用什么机制补？哪些还没补？**
状态图例：✅ 已实现并测试（mock/CPU 范围）｜🟡 已实现但未在真实 GPU 后端验证｜🧱 协议/脚手架已就绪，待接线｜❌ 未实现，列在路线图。

| # | 缺口 | 受影响的上游 | Forge3D 机制 | 状态 |
|---|---|---|---|---|
| 1 | **单位/坐标系不一致**：TRELLIS/TripoSG 常输出归一化/Z-up，SMPL-X/MHR 为米/Y-up，STEP 为毫米 | 几乎所有 3D 模型 | 统一 Scene IR（`units`、`up_axis`），`scene.convert_units/convert_up_axis`，各后端出口归一化；QA `scale` 按约束/先验检查 | ✅（scene 转换与 QA 已测） |
| 2 | **没有统一资产格式**：网格、关节、部件、材质、来源分散 | 全部 | `scene.json` + `meshes/*.glb`：节点图、语义标签、`Rig`、`Material`、`Provenance`；展平 GLB 仅作可视化导出 | ✅ |
| 3 | **模型只产出网格，没有语义/部件** | TRELLIS.2、TripoSG、Hunyuan3D 2.1 | `scene_assembly` 管线 + Hunyuan3D-Part / SAM 3D Objects 候选；Scene IR 支持多 mesh 节点与语义 | 🧱（mock 多节点已测；真实分件调度未实现） |
| 4 | **没有确定性质量门槛**：破洞、翻转法线、浮壳、错尺度、缺 STEP 都会直接交付 | 全部 | `qa/checks.py`：水密、绕序、退化面、尺度/公差、对称、rig、材质、面数、连通分量、硬表面/STEP；QA profile 权重 + critical 检查 | ✅ |
| 5 | **修复要么靠人工，要么靠 LLM 幻觉** | 全部 | 规则修复（`fill_holes` 纯 NumPy 补洞、法线、浮壳清理、尺度归一、居中、材质、减面接口）不经过 LLM；LLM 只在规则无映射且预算允许时选动作 | ✅（减面需可选 decimator 依赖） |
| 6 | **许可证风险不可见**：研究权重被默认用于商业管线 | DECA/EMOCA/SAM/SMPL-X/CAD-Recode/Text2CAD/LAM 权重/Hunyuan3D | `backends.yaml` 记录 license_class / commercial_ok / region_restrictions；编译期 `backend_names_for` 按 `commercial_use`、`max_vram_gb` 过滤；mock 不伪造 STEP | ✅ |
| 7 | **DeepSeek/LLM 过度思考**：thinking 默认开，路由/模板选择也长思考，token 与延迟失控 | 所有 LLM 编排方案 | 规则路由优先；阶段 effort 映射（route/compile/plan=none，repair=low，critic=high）；4 次调用/2048 reasoning tokens/180s/2 轮修复硬预算；QA 失败才升级；缓存 | ✅（策略/客户端构造已测；真实 API 调用需 key） |
| 8 | **LLM 发明不存在的管线/后端**：输出无法校验、不可复现 | 纯 prompt 编排 | 编译器只读模板与注册表；LLM 输出 Pydantic 校验的槽位/修复动作/路由 JSON；无效输出回退规则 | ✅ |
| 9 | **人脸与人体模型割裂**：LAM/FLAME/ARKit 头 vs SMPL-X/MHR 身体；表示、拓扑、骨骼不同 | LAM、DECA、EMOCA、SAM 3D Body、SMPL-X | 拆成 `face_avatar` / `body_avatar`；`Rig.kind` 显式标注（arkit/flame/smplx/mhr/mixamo）；QA 分别检查 blendshape 数量与关节数量 | 🟡（元数据统一；蒙皮/retarget 未实现） |
| 10 | **Rig 只是参数，不是可交付绑定**：上游输出关节/ blendshape 名，缺权重与 GLB skin | LAM、SAM 3D Body、SMPL-X | Scene IR `Rig` 存关节列表与 blendshape 名；`rig` 阶段候选 Blender；QA rig 检查最低要求 | ❌/🧱（Blender rig 动作仅 scaffold，尚不改蒙皮） |
| 11 | **文本→精确 CAD 不可靠**：CAD-Recode/Text2CAD 非商业且只覆盖简单件；通用图像模型无 B-rep | CAD-Recode、Text2CAD、通用 3D | `cadquery` 后端：LLM 写受限 CadQuery 脚本，AST 白名单 + 子进程 + rlimit；输出 STEP+STL；QA 校验尺寸公差；不合规时 mock 诚实失败 | 🟡（沙箱/后端代码完成，未在本机装 CadQuery 实测） |
| 12 | **跨阶段交接缺失**：几何生成后要 refine/texture/retopo，但 HTTP 协议只发图片/文本 | TRELLIS.2、Hunyuan3D、PyMeshLab、Blender | 阶段目录与 `StageContext.mesh_path/scene_dir` 已贯通本地阶段；HTTP 请求体尚未携带上游网格 artifact | 🧱（本地 retopo/blender/repair 可用；远程 refine/texture 的 mesh 上传待补） |
| 13 | **许可证/依赖冲突**：GPL 工具（Blender/PyMeshLab/OpenSCAD）与非 GPL 核心混用 | Blender、PyMeshLab、OpenSCAD | 所有外部工具通过进程/HTTP 边界调用，不 import/link 进 Apache-2.0 核心；服务协议与 Docker 模板隔离 CUDA 依赖 | ✅（架构约束；GPL 合规最终需法务确认） |
| 14 | **没有可比较的评测协议**：各家展示图、指标不一致 | 全部 | `bench/tasks.yaml`、`eval/metrics.py`（Chamfer/F-score/法线/bbox IoU/尺度误差/STEP/rig）、`eval/runner.py` 输出 JSON/CSV/MD；`docs/EVAL.md` 定义基线与报告规则 | ✅（协议与实现；参考几何与真实模型跑分待补） |
| 15 | **缺少“该用哪个模型”的可解释决策** | 全部 | `Router`（关键词权重 + 约束证据 + 可选 LLM 仅歧义时）、`Registry.select` 排序（质量/速度/许可证加成，硬过滤在先）、`JobSpec.notes` 解释选择 | ✅ |
| 16 | **场景/装配体的部件级生成与装配关系** | Hunyuan3D-Part、SAM 3D Objects | Scene IR 支持父子变换与语义；`scene_assembly` 模板；mock 生成 6 节点桌椅场景 | ❌/🧱（真实逐件生成、装配约束、碰撞/落地检测未实现） |
| 17 | **人脸/人体身份一致性（同一人多视角/表情）** | LAM、DECA、SAM 3D Body、SMPLer-X | 以 Scene 为单位保存输入参考与 provenance，便于后续绑定同一身份；当前无身份嵌入/检索 | ❌（路线图） |
| 18 | **PBR 贴图与几何解耦后难合并** | Hunyuan3D 2.1、TRELLIS.2 | `texture` 阶段与 `Material.textures` 字段；本地纯色材质 fallback | 🧱（字段与阶段在；真实贴图写回 GLB 未接线） |
| 19 | **安全执行模型生成的代码/脚本** | CAD-Recode、earthtojake/text-to-cad 风格方案 | CadQuery 后端 AST 白名单（仅 cadquery/math、禁 dunder/危险内建）、`python -I` 子进程、CPU/内存/文件大小/超时限制；文档明确不等同强隔离 | ✅（单元测试待补；设计见 SECURITY） |
| 20 | **模型/API 快速迭代导致编排层过时** | DeepSeek V4.x、各 3D 模型 | 能力配置在 `configs/deepseek.yaml`；`forge3d models sync/probe`、`scripts/check_deepseek.py`；`scripts/pin_backends.py` 巡检上游 pin 漂移 | ✅ |

## 明确不解决 / 不宣称的

- **不宣称**“比 ChatGPT/Claude 更强”：这是一个需要按任务族用 `docs/EVAL.md` 协议实测的假设；本仓库提供测量工具与待接线适配器，不提供未经测量的营销结论。
- **不提供** 3D 基础模型训练、权重分发、数据集。
- **不评估** 语义正确性/审美/身份相似度（需要人工或 CLIP/身份嵌入等额外评测，放在 `bench/` 扩展中）。
- **不保证** 上游许可证解读正确；`commercial_ok` 是工程路由提示，最终需法务确认。
- **不实现** 多租户在线服务所需的强沙箱、排队与鉴权（提供了可选 FastAPI 同步接口与安全建议，生产化在路线图）。

## 粘合逻辑总结

Forge3D 把每个上游当作**只回答一个子问题的专家**：

```
DeepSeek：这是哪类任务？还缺哪些硬约束？QA 失败后允许试哪两个修复动作？渲染图里有没有可见缺陷？
Router/Compiler：选模板、过滤许可证/显存、排级联（确定性，可解释）。
各个模型：只负责它最强的一段（形状 / 贴图 / 分件 / 头部 / 身体 / CAD 脚本）。
CadQuery / trimesh / 自研 topology：精确几何与确定性修复。
QA + Bench：用数字决定是否交付、是否升级思考、是否重试。
```

任何一个上游被替换或升级，变化的只是 `configs/backends.yaml` 一行 pin/endpoint 或一个 handler；契约、QA 与评测协议保持不变。
