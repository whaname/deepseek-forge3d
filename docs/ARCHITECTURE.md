# 架构

## 1. 分层

```
┌──────────────────────────────────────────────────────────────────────┐
│ CLI / HTTP API / Python API                                          │
│  forge3d run|plan|qa|bench|doctor|models ...   server/app.py         │
└───────────────┬──────────────────────────────────────────────────────┘
                │ text / image / constraints
┌───────────────▼───────────────┐      ┌───────────────────────────────┐
│ IntentRouter (router.py)      │─────►│ DeepSeekClient (llm/)         │
│ 规则关键词 + 约束正则；歧义才 │      │ 原始 HTTP，显式 thinking/effort│
│ 调 DeepSeek JSON 模式         │      │ JSON 模式 + Pydantic 校验      │
└───────────────┬───────────────┘      └───────────────────────────────┘
                │ Intent (typed)
┌───────────────▼───────────────┐
│ Planner (planner.py)          │  可选：槽位填充（仅受控字段）、修复选择、VLM critic
│ TaskCompiler (compiler.py)    │  确定性：模板 -> StageSpec 级联 + 许可证/VRAM 过滤 + 预算
└───────────────┬───────────────┘
                │ JobSpec (typed)
┌───────────────▼───────────────┐
│ Executor (executor.py)        │  拓扑排序、候选级联、Scene 归一化、QA 闸门、
│                               │  修复轮次、run.json、稳定导出 scene/ + mesh.glb
└───┬───────────┬───────────┬───┘
    │           │           │
┌───▼────┐ ┌────▼─────┐ ┌───▼──────────────┐
│HTTP 后端│ │CadQuery  │ │Command / Blender │
│模型容器 │ │子进程沙箱│ │子进程            │
└───┬────┘ └────┬─────┘ └───┬──────────────┘
    └───────────┴───────────┘
                │ 统一 Scene IR（scene.json + meshes/*.glb）
┌───────────────▼───────────────┐
│ QA (qa/checks.py) + Repair    │  纯几何/结构检查；修复不经过 LLM
│ Eval (eval/metrics.py)        │  Chamfer/F-score/法线/IoU/尺度
└───────────────────────────────┘
```

## 2. 核心类型（`src/forge3d/schema.py`）

所有模块只通过这些 Pydantic 模型交换数据（`extra="forbid"`，防止字段漂移）：

| 类型 | 作用 | 关键字段 |
|---|---|---|
| `Intent` | 路由输出 | `kind`(5 类)、`subject/style`、`references`、`constraints`、`confidence`、`complexity`、`rationale` |
| `Constraints` | 硬约束（被检查，不是“参考”） | `units`、`target_height_m`、`dimensions_mm`、`tolerance_mm`、`watertight`、`rig`、`pbr`、`max_triangles`、`commercial_use`、`max_vram_gb`、`exports`、`seed` |
| `Budget` | 推理预算 | `max_llm_calls`、`max_reasoning_tokens`、`max_output_tokens`、`deadline_s`、`max_repair_rounds`、`effort_cap` |
| `JobSpec` | 可执行计划 | `intent`、`pipeline`、`stages: [StageSpec]`、`budget`、`registry_version`、`planning_mode`、`feasible`、`notes` |
| `StageSpec` | 一个阶段 | `id`、`action`、`backend`、`fallbacks`（`candidates()` = backend + fallbacks）、`params`、`optional`、`depends_on`、`gate` |
| `GenerationRequest/Result` | 后端边界 DTO | 请求：`task/prompt/image_path/params/seed/constraints`；结果：`ok/artifacts/metadata/duration_s/error` |
| `Scene` | 资产源真相 | `units`、`up_axis`、`nodes`、`materials`、`provenance`、`metadata` |
| `Node` | 场景节点 | `id`、`type`(mesh/group/...)、`parent`、`transform`(4x4 行列表)、`mesh: MeshRef`、`materials`、`semantic`、`rig` |
| `MeshRef` | 网格引用 | `uri`、`format`、`bbox_min/max`、`vertices/faces`、`watertight` |
| `Rig`/`Joint` | 绑定元数据 | `kind`(arkit/flame/smplx/mhr/mixamo/auto)、`joints`（name/parent/position/rotation）、`blendshapes` |
| `Provenance` | 来源追踪 | `backend`、`upstream`、`commit`、`license`、`prompt`、`seed`、`runtime_s`、`params` |
| `QAReport` | QA 结果 | `profile`、`score`、`passed`、`threshold`、`checks`、`findings`、`metrics`、`suggested_repairs` |
| `BackendSpec` | 注册表一行 | `kind`、`upstream/commit/license/license_class/commercial_ok/region_restrictions`、`tasks/modalities/outputs`、`vram_gb/quality/speed`、`endpoint_env/default_endpoint`、`command` |

### Scene IR 目录

```
scene/
  scene.json            # Scene 模型（JSON）
  meshes/<node>.glb     # 每个 mesh 节点的几何（glTF 二进制，节点局部坐标）
```

- `scene.json` 是源真相；`mesh.glb` 是所有节点按 `world_transform` 展平后的交换文件。
- 单位统一 **米**、**Y-up**、右手系（接口允许 `Units.M/CM/MM` 与 `UpAxis.Y/Z`，转换函数在 `scene.py`）。GLB 下载/交换按米；毫米尺寸的 CAD 在 `cadquery` 后端内转换后再入 IR。
- `world_transform(scene, node)` 递归乘父节点 4x4 矩阵（列向量约定）。
- `Rig` 位于节点上（如头部节点挂 ARKit blendshape，pelvis 挂 SMPL-X 关节）。它目前是**元数据**，不含蒙皮权重。
- `Provenance` 每个阶段可追加一条，便于审计哪个模型/脚本产生了几何。

## 3. 路由与约束解析（`router.py`）

- 中文/英文加权关键词五类打分；约束证据额外加权：≥2 个尺寸/公差/STEP → `hard_surface`；`arkit/flame` → `face`；`smplx/mhr/mixamo` → `body`；`全身/full body` 额外 +6 并压 `face`。
- 正则抽取：
  - 三围 `80x40x6mm` / `10 x 5 x 2 cm` → `dimensions_mm={width,depth,height}`
  - 命名尺寸 `宽120mm 深60mm 厚8mm` → `{width,depth,thickness}`
  - `公差0.05mm` / `tolerance 0.1` → `tolerance_mm`
  - `身高/target height 175cm` → `target_height_m`
  - `面数/triangles 50k` → `max_triangles`
  - `rig` 关键词；`STEP/CAD/可编辑` → `exports += step,glb`；`3D打印/STL` → `exports += stl,glb`
- 置信度 `0.55 + 0.08*margin`（最高 0.96），`ambiguity = 1 - confidence`。仅当 `ambiguity >= 0.6` 且有可用 DeepSeek 客户端时调用 LLM 路由（`thinking: disabled`，最多 200 output tokens，JSON 模式），解析失败/超预算回退规则结果。
- 复杂度 `complexity` 由参考数量、部件感知、rig、公差、面数、多导出、场景类、复杂关键词、长度相加得到，用于预算与槽位填充触发。

## 4. 编译与后端选择（`compiler.py` + `registry.py`）

`TaskCompiler.compile(intent)`：

1. 按 `TaskKind` 选模板（`TASK_TO_PIPELINE`）。
2. 对每个阶段的声明后端列表 `backends` 顺序调用 `Registry.backend_names_for`，它只剔除**违规**后端：`commercial_use` 要求 `commercial_ok == "yes"`；`max_vram_gb` 要求 `vram_gb <= max`。`local` 始终保留。
3. `FORGE3D_DISABLE_MOCK=1` 可去掉 mock；`prefer` 仅把**已在合法候选中的**后端提前；`exclude` 移除。
4. 某个必需阶段无合法候选 → `JobSpec.feasible=False`，写明原因；可选阶段无候选则跳过并记录 note。
5. 阶段串成链（`depends_on` 前一阶段）；`qa/validate/validate_cad` 标记为 gate；`qa` 阶段参数自动注入模板的 `qa_profile`。
6. 预算基于 `deepseek.yaml`；`complexity >= 0.7` 时调用上限 +2、推理 token 上限 ×2（封顶 8192）、deadline +120s。

`Registry.select()` 另提供按任务排序的 API（质量 0.55 + 速度 0.25 + 许可证加成），用于 `backends` 命令与未来动态选型；管线模板的顺序本身已表达优先策略。

## 5. 执行器（`executor.py`）

1. 生成 `run_dir = runs_dir/<job.id>`（`--out` 时即该目录）。
2. 预检 `job.feasible`；不可行直接写 `run.json` 返回 `status=infeasible`。
3. 拓扑排序阶段（检测环）。每个阶段：
   - 建立 `GenerationRequest`（prompt、首张图片引用、`subject/style` + 阶段参数、seed、constraints）。
   - 依次尝试 `stage.candidates()`，跳过非法的/不可用的；记录 `attempts: [{backend, status, error}]`。
   - `local` → `LocalOps.execute`；其他 → `build_backend(spec).execute`。
   - 后端输出若含 `scene`/mesh 产物且非 passthrough、非 qa/validate/convert，则 `normalize_result_to_scene`：有 `scene_dir` 直接加载；否则把第一个 mesh 产物包装成单节点 Scene（约定后端已归一化为米/Y-up）。随后做一次不落盘的快速 QA 记入阶段记录。
   - `repair`：读取修复后的 scene，重新评估 QA。
   - `qa`：解析 QA 报告；若未通过且允许修复，进入 `_gate_repair`。
   - 任何阶段候选全部失败：可选阶段继续并记 note；必需阶段置 `status=error` 并中断。
4. 所有阶段成功结束后：若存在 scene，在 `run_dir` 再做一次落盘 QA（`qa/report.json|md`），把最终 scene 复制到 `run_dir/scene/`，展平导出 `run_dir/mesh.glb`，加入 artifacts。
5. 可选 VLM critic：仅当存在渲染/`FORGE3D_CRITIC_IMAGE`、DeepSeek 可用、预算允许、且（QA 未过或 complexity ≥ 0.7）时，用 `deepseek-flash` 视觉 + thinking off 输出 JSON。
6. 状态：`passed`（QA 通过）、`qa_failed`（有报告但未过）、`error`、`infeasible`。写 `run.json`（job、状态、路径、report、stages、reasoning trace、notes、critic）。
7. 异常兜底：写 `error.log` 与 `run.json`，保留已完成阶段。

### 修复闸门（`_gate_repair`）

- 条件：`allow_repair`、`ctx.qa` 存在且未通过。
- 每轮：`Planner.repair_decision(ctx.qa, policy, failures=round_index)`：
  - 先把 QA finding code 映射到允许动作（最多 2 个），映射命中即用规则，**不调用 LLM**；
  - 只有 QA 有 findings 但规则映射不到、且预算允许时，才让 DeepSeek 以 `repair_plan` 阶段（`low`，失败 ≥2 次升 `high` + `v4-pro`）从白名单选动作。
- `LocalOps.repair` → `apply_repairs` 生成新 scene 目录（不改原目录）→ 重新归一化进 Context → 重新评估 QA。
- `ReasoningPolicy.should_stop` 停止条件：`qa_passed`、`max_repair_rounds`、`no_improvement`（score 提升 < 0.03）、`budget_exhausted`、首轮高置信度。
- 修复动作：`fill_holes`（自研边界环三角扇补洞，纯 NumPy）、`fix_normals`、`repair_non_manifold`、`remove_floaters`（按面连通分量取最大壳）、`normalize_scale`（脸/身体按先验/目标身高）、`center_origin`、`decimate`（需可选减面依赖，失败则记录 skipped）、`assign_material`。

## 6. 后端抽象（`backends/`）

`Backend.execute(action, req, params, ctx) -> GenerationResult`，`StageContext` 携带工作目录、job、stage、已有 artifacts、当前 `mesh_path/scene_dir/cad_path/qa`。

| kind | 类 | 说明 |
|---|---|---|
| `mock` | `MockBackend` | 程序化几何覆盖 5 类任务；`refine/texture/rig/segment/assemble` 在有场景时 passthrough 并追加 provenance |
| `http` | `HTTPBackend` | `GET /health`（2s 超时，10s 缓存）+ `POST /v1/generate`（JSON + base64 图片/产物）；落盘 artifacts 到阶段目录 |
| `command` | `CommandBackend` | 无 shell 子进程；占位符 `{image}{prompt}{params_json}{out}{out_file}{stage_dir}{task}{action}`；超时；收集最新网格与 `.step`；写 stdout/stderr 日志 |
| `cadquery` | `CADQueryBackend` | 受限脚本（默认带四孔板件脚本，或 prompt/param 自带脚本）→ AST 校验 → `python -I` 子进程 + rlimit（CPU/AS/FSIZE）+ 超时 → STEP+STL；STL 毫米/Z-up 归一化为米/Y-up Scene；降级时清理 |
| `blender` | `BlenderBackend` | `retopo`（Decimate 到面数预算导出 GLB）、`convert`（obj/stl/glb）、`render`（Cycles CPU 512px PNG，供 VLM critic）；需要本机 `blender` |
| local | `LocalOps` | 不是注册后端：`qa`、`repair`、`validate_cad`、`segment`（按连通分量拆分）、`assemble`（结构化场景 passthrough）、`retopo`（CPU no-op）、`convert`（trimesh 导出 glb/obj/stl/ply） |

`backends/base.py` 的 `result_from_scene` 持久化 `scene/` + `mesh.glb` 并构建 artifacts；`normalize_result_to_scene` 保证任何成功后端都产出一个 Scene + mesh map。

## 7. Mock 参考实现（`mockgen.py`）

mock 不是玩具：它是 Scene IR 的参考实现，覆盖 5 条管线的全部契约，并让 QA 在 CPU 零凭据下全部通过：

- **face**：7 个网格节点（头、颈、鼻、双眼、双耳），ARKit 52 blendshapes + 2 关节，高约 0.27m，X 轴对称。
- **body**：12 个节点（躯干、骨盆、颈、头、四肢/手脚），SMPL-X 风格 20 关节，高约 1.73m（含脚底在 y≈0）。
- **hard_surface**：80×40×6mm 默认（从约束解析）板件 + 4 个安装孔；用 `manifold3d` 布尔差集（失败则退回无孔板），质心/包围盒精确匹配公差。
- **general_object**：带把手的马克杯（圆柱差集 + 圆环并集，`manifold3d`）。
- **scene**：桌面 + 4 桌腿 + 马克杯共 6 节点，含木质/陶瓷材质。

失败路径同样重要：请求 `STEP` 时 mock 只返回网格，`hard_surface` 的 STEP 关键检查会失败，演示“不伪造精确 CAD”。

## 8. QA 与评分（`qa/`）

`evaluate_scene(path, profile_name, profile, constraints, has_step)`：

| 检查 | 计算方式 | 备注 |
|---|---|---|
| `integrity` | 0.55×水密节点比 + 0.30×绕序一致节点比 + 0.15×(1-退化面比)；空网格额外惩罚 | `constraints.watertight=True` 时未水密即不通过 |
| `scale` | 硬表面：排序后的世界包围盒三边与 `dimensions_mm` 比较（容差 `max(tol, 0.5%×dim, 0.2mm)`）；其他：身高先验范围 + `target_height_m` | `scale_out_of_range` 为 critical；错误按倍率衰减得分 |
| `symmetry`（face/body） | 最大网格 X 镜像最近邻平均距离 / 身高，减去 0.04 归一 | 仅当 profile 有权重时计算 |
| `rig` | face：blendshape 数 / 40；其他：关节数 / 15 | <0.6 报 `missing_rig` |
| `materials` | 有材质 0.7 + PBR 合理 0.3（`constraints.pbr` 时检查 metallic/roughness/textures） | |
| `triangles` | 超过 `max_triangles` 按超出比例衰减 | |
| `components` | scene profile：≥2 mesh 节点；其他：单壳节点占比（>1 个连通壳 → `floaters`） | 连通分量用纯 NumPy 并查集（按共享边），不依赖 scipy |
| `hard_surface` | 0.6×有 STEP + 0.4×尺寸通过 | 仅当 `exports` 含 step/stp 时作为 critical 强制 |

`score = Σ(weight×score)/Σweight`；`passed = score >= threshold 且无 critical 失败`（`hard_surface` critical 仅在请求 STEP 时生效）。QA profile 在 `configs/qa_profiles.yaml`。

`qa/report.json` 与 `qa/report.md` 落盘；`suggested_repairs` 按 finding 映射生成。

## 9. 进程边界与扩展点

- **新增 GPU 模型**：写服务器（复制 `servers/_template/`）→ 在 `configs/backends.yaml` 加一行（pin、license、task、vram、endpoint_env）→ 加进目标 `configs/pipelines.yaml` 阶段的 `backends` 列表 → `forge3d doctor --probe` → `forge3d run ... --backend <id>`。
- **新增管线/任务族**：扩展 `TaskKind`、`TASK_TO_PIPELINE`、`pipelines.yaml`、`mockgen`（测试用）与 router 关键词。
- **新增后端种类**：实现 `Backend` 子类并在 `backends/__init__.py` 的 `build_backend` 注册 `kind`。
- **新增 QA 检查**：在 `qa/checks.py` 计算并加入 `checks`，在 `qa_profiles.yaml` 给权重，在 `qa/repair.py`/`planner.py` 映射修复动作。

## 10. 运行产物与可观测性

```
runs/<job_id>/
  run.json              # RunResult.to_dict()
  scene/scene.json, scene/meshes/*.glb
  mesh.glb
  qa/report.json, qa/report.md
  stages/<stage_id>/
    mock_out/scene/... | normalized/scene/... | artifacts/...
    cad_out/part.step|part.stl, cad_script.py, *_stdout.log, *_stderr.log
    qa/report.json (qa 阶段)
  repairs/round_N/...
  error.log             # 仅异常
```

`run.json` 包含每个阶段的候选尝试与错误（可解释性）、QA 分数与 findings、推理 trace（阶段/effort/模型/延迟/usage/是否缓存）与预算使用情况。HTTP API 见 `src/forge3d/server/app.py`（`/health`、`/v1/capabilities`、`/v1/plan`、`/v1/jobs`、`/v1/jobs/{id}`），生产化需外部队列/鉴权（见 ROADMAP）。
