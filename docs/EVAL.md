# 评测协议：如何验证“比 LLM 直出 / 单模型更强”

> 目标：把“更强”拆成可复现的数字，而不是演示图。**当前仓库只提供了协议、实现与 mock 冒烟结果；尚无真实模型或 ChatGPT 基线的跑分数据，因此不作任何“已更强”的结论。**

## 1. 对比组（arms）

| 代号 | 说明 | 运行方式 |
|---|---|---|
| `forge3d-full` | Forge3D 路由 + 模板级联 + QA + 修复（可开/关 LLM、指定后端） | `forge3d bench --tasks bench/tasks.yaml --label forge3d-full [--backend X]` |
| `forge3d-cascade` | 与 full 相同但不启用 LLM 规划/批评（确定性） | 默认 `forge3d bench`（`allow_llm=False`） |
| `single-backend:<id>` | 只允许一个后端（如 `trellis2`） | `forge3d bench --backend trellis2 --label single-trellis2` |
| `llm-only`（LLM 直接生成文本几何） | 让基座 LLM 直接输出 OBJ/Three.js/OpenSCAD 代码或网格文本；没有专门 3D 工具 | 外部基线：用同一题面把提示词喂给 ChatGPT/DeepSeek，保存输出并转换/执行成 GLB；用同一指标脚本 `forge3d.eval.metrics.pair_metrics` 评分 |
| `mock` | 程序化几何（仅冒烟，不代表模型能力） | `forge3d bench --backend mock --label mock-smoke` |

要求在报告中同时给出：模型/版本（DeepSeek 模型 ID、3D 后端及其 pin）、硬件（GPU/CPU）、日期、随机种子、每任务耗时与费用。

## 2. 任务集（`bench/tasks.yaml`）

15 个种子任务覆盖五类：

- 硬表面 4：`hs_bracket_mm`（80×40×6 尺寸+公差）、`hs_bracket_step`（强制 STEP）、`hs_enclosure_print`（2mm 壁厚+STL/STEP）、`hs_gear`（参数化齿轮，探测文本→CAD 短板）。
- 人脸 3：`face_arkit`（ARKit 52）、`face_photo_zh`（图片驱动口型眨眼）、`face_stylized`（风格化+面数预算）。
- 人体 3：`body_standing_rig`、`body_photo_pose`（MHR 骨架）、`body_clothed`（商业用途过滤）。
- 通用物体 3：`obj_mug`（水密可打印）、`obj_shoe`（PBR）、`obj_lowpoly_prop`（8k 面预算）。
- 场景 2：`scene_living_room`（≥2 部件）、`scene_diorama`（分件+装配语义）。

每个任务可带：

```yaml
reference: fixtures/hs_bracket_mm.glb   # 可选：参考几何，启用几何配对指标
f_threshold_m: 0.02                     # 可选：F-score 阈值（默认 0.02m；CAD 建议 0.001m 或按尺寸）
constraints: {...}                      # 硬约束（与文本解析合并，显式字段优先）
notes: "..."                            # 评分注意点
```

当前仓库**未内置参考几何**（GLB/STEP 被 `.gitignore` 排除；`tests/fixtures/` 可放小样本），所以默认 `with_reference=0`，配对指标显示 `n/a`。建立参考集的建议：
- 硬表面：用 CadQuery/FreeCAD 制作同名 STEP+GLB 基准件，`f_threshold_m` 取 0.0005–0.001（米），并单独报告 STEP 是否有效（能否被 OCCT 重新加载、体积/包围盒误差）。
- 通用物体/人脸/人体：使用 Objaverse / 自有扫描件 + 人工确认的语义标签；人脸/人体应同时报告身份相似度（ArcFace/InsightFace 余弦）与绑定可用性，Chamfer 单独不足以评价人脸。
- 场景：部件级匹配（预测节点 vs 参考部件标签的 Hungarian 匹配）+ 布局误差。

## 3. 指标定义

### 3.1 自动化 QA（`forge3d run/bench`）

- **QA pass**：修复循环（最多 2 轮）结束后的最终 `report.passed` 任务比例（Forge3D 的交付门槛）。首次 QA 分数记录在每个阶段的 `stages[].qa`，可用于单独统计“修复前 pass”。
- **mean QA score**：`QAReport.score` 均值（0–1，按 profile 加权）。
- **watertight**：水密 mesh 节点数 / 总节点数（`metrics.watertight_nodes`）。
- **STEP**：是否产出 `.step` 且非空（严格测试应进一步用 OCCT 验证可读与实体有效性）。
- **rig**：face 的 blendshape 数（满分 ≥40）；body 的关节数（满分 ≥15）；真实模型还需检查关节坐标合法性与单位。
- **尺度误差**：`metrics.height_m` 与先验/目标身高，或硬表面三边与 `dimensions_mm`。

### 3.2 几何配对指标（`src/forge3d/eval/metrics.py`）

对预测 `P` 与参考 `R`（展平到世界坐标，单位米）：

- **Chamfer 距离** `chamfer_m = ½(E_{p~P}[d(p,R)] + E_{r~R}[d(r,P)])`：在各自表面采样 `samples`（默认 1200）个点，`d(x, M)` 是点到三角面的**精确**最近距离（限制 `MAX_EVAL_FACES=6000` 面，超过时均匀抽样面，属近似）。同时报告 `chamfer_sq_m`。
- **F-score@τ**：`precision = mean(d(p,R) < τ)`，`recall = mean(d(r,P) < τ)`，`F = 2PR/(P+R)`；默认 `τ=0.02m`，可由任务 `f_threshold_m` 覆盖。
- **法线一致性**：预测采样点法线与参考最近面法线的 `|cos|` 均值。
- **bbox IoU**：世界包围盒体积交并比（对错位/错尺度敏感）。
- **尺度误差**：三个轴相对包围盒长误差的最大值；`height_ratio` 附报。

参考实现只依赖 NumPy/trimesh（无需 SciPy/PyTorch3D），适合小规模可复现基准。**大规模/论文级评测**应换用 GPU Chamfer（PyTorch3D / KiUI）并保持指标定义一致；在报告中注明实现与采样数。若网格非水密/有自交，采样仍可用，但应在报告中同时给出水密状态。

### 3.3 效率与成本

- **LLM 调用数** `llm_calls`、**reasoning tokens**、输入/输出 tokens（`run.json.reasoning`）。
- **端到端耗时**（各阶段耗时和 + 路由/规划耗时；bench 的 `duration_s` 目前是阶段耗时和）。
- **GPU 秒/任务**、云端费用估算（需在真实后端报告中单独采集）。
- **修复轮数**与每轮动作（`stages[].repair_rounds`）。

### 3.4 人工/语义指标（协议要求，工具待扩展）

- 人脸：身份相似度（同一人 ArcFace 余弦 ≥ 阈值）、表情可控性（blendshape 驱动后的几何变化合理）、头发/牙齿/耳朵完整性（1–5 分）。
- 人体：姿态合理性、手/脚细节、与输入身份一致性、绑定后形变质量。
- 硬表面：STEP 可编辑性、特征树是否参数化、尺寸/公差、可制造性（壁厚/悬垂）。
- 通用物体/场景：语义一致性、部件完整性、纹理质量（人工盲评 1–5 分，至少 20 样本/任务族，双人标注 + 一致性报告）。

## 4. 运行流程

```bash
# 1) 冒烟（CPU，无参考几何）
forge3d bench --tasks bench/tasks.yaml --backend mock --out bench/results/mock --label mock-smoke

# 2) 真实栈（需要先按 servers/README.md 启动后端；--llm 才允许 DeepSeek 参与）
forge3d bench --tasks bench/tasks.yaml --backend trellis2 --out bench/results/stack-YYYYMMDD --label forge3d-trellis2

# 3) 单模型基线
forge3d bench --tasks bench/tasks.yaml --backend triposg --label single-triposg

# 4) LLM-only 基线：外部运行后把结果放入 bench/results/<name>/runs/...，
#    用同一任务集与 metrics.pair_metrics 评分（见下）
```

`run_bench` 输出：

```
bench/results/<run_id>/
  results.json   # 配置、summary、逐任务行（prompt、run_dir、QA、指标、LLM 调用、错误）
  results.csv    # BENCH_FIELDS 列
  report.md      # 人读摘要表
  runs/<job>/    # 每个任务的完整 run 目录（scene、glb、qa、run.json）
```

LLM-only 基线接入建议：把每个任务生成的 GLB/OBJ 保存为 `bench/results/llm-only/runs/<task_id>/mesh.glb`，然后运行一个小脚本调用 `pair_metrics(pred, reference)` 并写入同结构 `results.json`；或直接给 `forge3d.eval.metrics.pair_metrics` 传路径。注意保证单位/坐标系一致（LLM 生成的 OBJ 通常尺度随意，应按其声明归一化并在报告中说明）。

## 5. 报告模板

```markdown
# Forge3D benchmark report — <date>
## Setup
- Arms: forge3d-full (DeepSeek model=..., 3D backends pins=...), single-..., llm-only (model=...)
- Hardware: GPU/CPU, driver, quantization; task suite version + hash; seed; sampling settings
- Metrics implementation: forge3d eval (samples=1200, f_threshold=task default)
## Headline table
| arm | QA pass | mean QA | Chamfer↓ | F-score↑ | NC↑ | bbox IoU↑ | STEP valid | rig ok | LLM calls | reasoning tokens | p50 latency | cost |
## Per-family breakdown
硬表面 / 人脸 / 人体 / 通用物体 / 场景 各自一行（人数、成功数、均值±95% CI）
## Failure taxonomy
- 破洞/非流形：n；尺度错：n；缺 STEP：n；缺 rig：n；超面数：n；生成失败/不可用：n
## Reproducibility
commit of Forge3D, registry version (sha256[:16] of configs), backend commits, commands, raw results path
## Threats to validity
sample size（15 题种子集不足以做显著性结论）、参考几何来源偏差、人工评分一致性、模型版本漂移
```

`results.json.summary` 已包含大部分头部指标，`registry_version` 在 `run.json.job.registry_version` 与 `plan` 输出中可查。

## 6. 统计与诚实性规则

1. **不拿 mock 跑分当模型能力**；mock 结果只用于冒烟/回归。
2. **同题、同硬件、同预处理**；每条 arm 至少 3 个 seed（如果后端支持随机性），报告均值与置信区间。
3. **种子集 15 题只能做定性/回归**；要做“是否更强”的统计结论，每个任务族至少 30–50 题并预注册指标与阈值。
4. **分类报告失败**（超时、不可用、QA 未过分别计），不要只统计成功样本的 Chamfer。
5. **区分首次 pass 与修复后 pass**；修复轮数与 LLM 调用/延迟一并报告。
6. **许可证合规写进报告**：商业组只允许 `commercial_ok == "yes"` 的后端；若对比包含非商业模型，必须单独标注 arm 并说明不可商用。
7. 任何“超过 ChatGPT/Claude/其他系统”的表述必须引用相应基线配置与原始 `results.json`、`report.md`；当前仓库不包含此类结论。
