# 管线模板（`configs/pipelines.yaml`）

模板是 Forge3D 的“确定性规划”核心：DeepSeek 不设计管线，编译器只从模板生成
`JobSpec`。每个阶段有有序候选列表，执行器按顺序尝试；许可证/VRAM 不合规的后端
在编译期被过滤（`local` 始终保留）。可选阶段失败不阻塞交付。

阶段 `action` 的含义：

| action | 期望后端行为 |
|---|---|
| `generate` / `reconstruct` / `cad` | 从提示词/图片/参数/约束生成几何（Scene 或网格），精确 CAD 额外产出 STEP |
| `texture` | 为已有几何生成/应用 PBR 材质（当前真实后端交接为 TODO，见 GAPS #12） |
| `refine` | 对已有几何做质量精修（当前真实后端交接为 TODO） |
| `rig` | 附加骨架/blendshape（Scene IR `Rig`；完整蒙皮权重待 Blender 集成） |
| `retopo` | 减面/重拓扑到面数预算（Blender Decimate 或 local no-op） |
| `segment` | 把网格拆为部件节点（local 按连通分量；Hunyuan3D-Part/SAM3D 分割） |
| `assemble` | 组装/单位统一（local：结构化场景 passthrough） |
| `validate_cad` | 硬表面验证：检查 STEP 是否存在并跑 `hard_surface` QA |
| `convert` | 导出额外格式 |
| `qa` | 确定性 QA 闸门；未通过时触发修复循环（最多 `max_repair_rounds` 轮） |

---

## 1. `face_avatar`（任务：`face`，QA profile：`face`）

```
reconstruct  [lam → deca → sam3d_body → mock]    params: target=head, rig=arkit
   │
refine (opt) [trellis2 → mock]                    params: preserve_identity, max_triangles=120000
   │
rig          [blender → mock]                     params: scheme=arkit, blendshapes=52
   │
qa           [local]                              profile=face
```

- **输入**：人像图片（`--image`）或文本；约束 `rig=arkit|flame`（关键词“ARKit/表情/blendshape/口型”自动识别）。
- **后端适配**：
  - `lam`：单图秒级可动画高斯头；输出应带 ARKit/FLAME blendshape 列表；权重许可需审查 → 商业用途被过滤。
  - `deca`：FLAME 基线；研究非商业。
  - `sam3d_body`：头部细节弱，仅作后备（并提醒）。
  - `mock`：7 节点程序化头部 + 52 ARKit blendshapes + 2 关节，高约 0.27m。
  - `refine`/`rig` 当前 mock 为 passthrough；`blender` 的 `rig` action 尚未实现（会回退 mock passthrough）。rig 信息来自 reconstruct 后端。
- **QA 重点（阈值 0.75）**：`integrity`(0.30, critical) + `scale`(0.20, critical, 身高 0.18–0.32m) + `symmetry`(0.15) + `rig`(0.20, blendshape ≥40 满分) + `materials`(0.15)。
- **常见修复**：缺洞 → `fill_holes`；尺度错 → `normalize_scale`（默认 0.25m 或 `target_height_m`）；缺材质 → `assign_material`；对称性差只告警（无自动镜像修复）。

**示例**

```bash
forge3d run "做一个有表情的数字人头像，ARKit 52 blendshapes" --image portrait.png --fill-slots
```

---

## 2. `body_avatar`（任务：`body`，QA profile：`body`）

```
reconstruct  [sam3d_body → smplx → mock]          params: target=body, rig=auto
   │
refine (opt) [trellis2 → hunyuan3d21 → mock]      params: preserve_pose, clothed
   │
retopo (opt) [blender → local]                    params: target_quads
   │
rig          [blender → mock]                     params: scheme=auto
   │
qa           [local]                              profile=body
```

- **输入**：全身图片/文本；`rig=mhr|smplx|mixamo` 可由关键词识别；`全身/full body` 让 router 选 body 而非 face。
- **后端适配**：
  - `sam3d_body`：MHR 骨架（`Rig.kind=mhr`），单图全身 SOTA；商业 review。
  - `smplx`：`kind: command` 调用 `scripts/smplx_forward.py`；需要 `smplx` + 注册模型文件（`FORGE3D_SMPLX_MODEL_DIR`）；非商业。
  - `mock`：12 节点 + 20 关节 SMPL-X 风格骨架，高约 1.73m。
  - `retopo`：有 Blender 时减面导出 GLB（但 executor 目前只收集 artifacts，不替换后续场景——见 UPSTREAM 限制）；无 Blender 时 local no-op。
- **QA 重点（阈值 0.75）**：`integrity` 0.25 + `scale` 0.20（critical，1.40–2.20m）+ `symmetry` 0.10 + `rig` 0.25（≥15 关节满分）+ `materials` 0.10 + `triangles` 0.10。
- **常见修复**：`fill_holes`、`normalize_scale`（默认 1.72m 或目标身高）、`remove_floaters`、`decimate`（可选依赖）。

**示例**

```bash
forge3d run "帮我生成一个全身人物模型，站立姿势，需要绑定骨骼" --image fullbody.png
forge3d run "rigged full-body avatar, commercial use" --no-llm   # 自动剔除 SAM3D Body/SMPL-X
```

---

## 3. `hard_surface_cad`（任务：`hard_surface`，QA profile：`hard_surface`）

```
cad          [cadquery → cadrecode → text2cad → mock]   params: export=[step,stl,glb], tolerance_mm=0.1
   │
validate     [local]                                    action=validate_cad, require_step=true
   │
qa           [local]                                    profile=hard_surface
```

- **输入**：尺寸（`80x40x6mm` 或 `宽/深/高/厚`）、公差、STEP/STL 导出、3D 打印关键词。任何 ≥2 个尺寸或公差或 STEP 证据都会把任务判为硬表面。
- **后端适配**：
  - `cadquery`（Apache-2.0，精确 B-rep）：从 prompt（若本身是 `import cadquery...` 脚本）、`params.cad_script` 或默认四孔板脚本生成；AST 白名单 + `python -I` + rlimit 子进程；输出 `part.step` + `part.stl`，STL 毫米/Z-up → Scene 米/Y-up；provenance 记录脚本。**需要 `pip install 'forge3d[cad]'`；本仓库当前环境未安装，此路径未实测**。
  - `cadrecode`（CC BY-NC 4.0）：点云→CadQuery 代码；非商业；`commercial_use=true` 时被过滤。
  - `text2cad`（CC BY-NC-SA 4.0）：文本→CAD 序列；非商业；研究级。
  - `mock`：按 `dimensions_mm` 生成带 4 孔板件（`manifold3d` 布尔差集），无 STEP。请求 STEP 时 `hard_surface` 检查为 critical → mock **故意失败**，不会伪造精确 CAD。
- **QA 重点（阈值 0.80）**：`integrity` 0.30(critical) + `scale` 0.25(critical，排序后包围盒与期望三边在 `max(tol, 0.5%, 0.2mm)` 内) + `hard_surface` 0.25（0.6×STEP + 0.4×尺寸；`exports` 含 step 时为 critical）+ `materials` 0.10 + `triangles` 0.10。
- **LLM 的关系**：最小闭环里 DeepSeek 的角色是*写 CadQuery 脚本*（通过 `cad_script` 参数或 prompt 传入，由 `validate_cad_script` 校验）；当前 `Planner` 尚未自动生成 CAD 脚本（路线图 v0.3）。文本→脚本→沙箱执行→QA 尺寸失败→带 QA 反馈重写，是设计好的升级路径，复用同一推理预算与升级策略。

**示例**

```bash
forge3d run "做一个80x40x6mm的铝合金支架，带四个安装孔，公差0.1mm" --no-llm
forge3d run "make a 60x30x5 mm steel bracket, export STEP" --backend mock --no-llm   # 演示 mock 诚实失败
```

---

## 4. `general_object`（任务：`general_object`，QA profile：`general`）

```
draft        [triposg → trellis2 → hunyuan3d21 → mock]  params: texture=false, quality=draft
   │
texture (opt) [trellis2 → hunyuan3d21 → mock]           params: pbr=true
   │
repair       [local → pymeshlab]                        params: watertight=true, remove_floaters=true
   │
qa           [local]                                    profile=general
```

- **成本优先级联**：TripoSG（12GB，MIT）先出无贴图几何；TRELLIS.2（24GB，MIT）质量更高；Hunyuan3D 2.1（29GB，Tencent 许可）提供 PBR，但商业过滤时被剔除。
- **repair 阶段**：`local` 实现始终可用：若没有显式 actions，则用最新 QA 的 `suggested_repairs` 或 finding 映射；`pymeshlab` 是 `kind: command` 占位（需要用户在路径上提供 `pymeshlab-cli` 包装；不存在时 `available()` 为 False，回退/跳过）。
- **QA 重点（阈值 0.65）**：`integrity` 0.40(critical) + `scale` 0.10 + `materials` 0.20 + `triangles` 0.15 + `components` 0.15（浮壳）。
- **mock**：带把手陶瓷杯（布尔运算），高 0.09m，单壳水密。

**示例**

```bash
forge3d run "做一个陶瓷杯子玩具" --no-llm --backend mock
forge3d run "a futuristic sneaker with PBR texture" --image shoe.png --backend trellis2
forge3d run "low poly chest, under 8k triangles" --no-llm    # 面数预算进入约束与 QA
```

---

## 5. `scene_assembly`（任务：`scene`，QA profile：`scene`）

```
generate     [hunyuan3d_part → trellis2 → triposg → mock]  params: per_part=true, prompt_key=scene
   │
segment (opt) [hunyuan3d_part → local]                     params: min_parts=2
   │
assemble     [local]                                       params: units=m
   │
qa           [local]                                       profile=scene
```

- **目标**：输出多节点 Scene（每部件一个 mesh 节点、语义标签、材质、可选父子变换）。
- **后端适配**：
  - `hunyuan3d_part`：部件分割 + 部件生成（Tencent 许可，商业 review）。
  - `trellis2` / `triposg`：整场景单图生成，通常只返回单个网格（QA `components` 会低于满分）。
  - `mock`：6 节点场景（桌面、4 腿、马克杯），语义/材质齐全。
  - `segment`（local）：如果当前只有单网格，按连通分量拆成最多 64 个部件节点并输出 Scene；如果已有 Scene 则 passthrough。`assemble`（local）在已有 Scene 时 passthrough。
- **当前限制**：真实的“按部件逐件生成 → 合并”调度尚未实现；`hunyuan3d_part` 若返回含 `scene_dir` 的结果会被直接加载保留，但不会自动对每个部件调用生成后端（GAPS #16）。
- **QA 重点（阈值 0.65）**：`integrity` 0.25(critical) + `components` 0.25（≥2 mesh 节点满分）+ `scale` 0.15 + `materials` 0.15 + `triangles` 0.10 + `hard_surface` 0.10（仅告警，因场景导出通常无 STEP）。

**示例**

```bash
forge3d run "帮我搭建一个客厅场景，包含沙发和茶几" --no-llm
```

---

## 6. 级联、过滤与失败语义速查

| 约束 | 过滤效果（编译期） |
|---|---|
| `commercial_use=true` | 只保留 `commercial_ok == "yes"`：`mock`, `trellis2`, `triposg`, `cadquery`（以及任何标记 yes 的后端）；剔除 `hunyuan3d21`, `hunyuan3d_part`, `sam3d_objects`, `sam3d_body`, `lam`, `deca`, `smplx`, `cadrecode`, `text2cad`, `blender`, `pymeshlab`（review） |
| `max_vram_gb=N` | 剔除 `vram_gb > N` 的后端；CPU 后端（mock/cadquery/blender/command）为 0GB 始终保留 |
| `FORGE3D_DISABLE_MOCK=1` | 去掉 mock 候选；若某必需阶段无剩余合法候选 → `JobSpec.feasible=false`，运行直接返回 `infeasible` 并说明原因 |
| `--backend X` | 重新编译并在每个阶段把**已在合法候选中的 X** 提前（不绕过许可证/VRAM）；若提前后不可行则保留原计划并记 note |
| 可选阶段失败 | 记 `notes`，继续后续阶段；必需阶段失败 → `status=error`，保留已产生 artifacts |
| QA 未过 | `status=qa_failed`（退出码 1）；仍保留 scene/glb 与报告；修复循环最多 2 轮 |

**一个重要的诚实失败**：`forge3d run "做一个80x40x6mm的铝合金支架，导出 STEP" --no-llm` 在只有 mock 可用时返回 `qa_failed`，报告 `missing_step`，而不是拿网格冒充 STEP。
