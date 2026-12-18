# DeepSeek 推理策略：让思考成为预算，而不是默认姿势

> 核对时间：2026-12-18。API 细节以 [api-docs.deepseek.com](https://api-docs.deepseek.com/) 为准；
> 本仓库实现见 `src/forge3d/reasoning/policy.py`、`src/forge3d/llm/deepseek.py`、`configs/deepseek.yaml`。

## 1. 已核对的 DeepSeek API 事实

| 项目 | 现状（2026-12） | 对 Forge3D 的影响 |
|---|---|---|
| 模型 | `deepseek-flash`（DeepSeek-V4.1-Flash，**支持视觉**）、`deepseek-v4-pro`（**不支持视觉**） | 默认用 flash；视觉批评/看图必须用 flash；v4-pro 仅在证据充分时启用 |
| 上下文 / 输出 | 1M context，最大 384K output | Forge3D 主动把每次输出限制在 200–1200 tokens（结构化 JSON 足够），避免长输出 |
| 思考默认值 | `thinking` **默认开启** | 每个结构化调用显式发送 `thinking: {"type":"disabled"}` 或 enabled，绝不依赖默认值 |
| 思考控制 | `thinking: {"type":"enabled"|"disabled"}`；`reasoning_effort: none/low/high/max`（`thinking` 对象优先） | 仅用这两组显式字段；`Effort.NONE` → `thinking disabled`，其余 → `enabled` + `reasoning_effort` |
| 温度 | 思考开启时 `temperature` 无效 | 只在 thinking disabled 时传 `temperature: 0`；思考时不传，避免无效参数造成误解 |
| JSON 模式 | `response_format: {"type":"json_object"}` | 所有结构化调用都用 JSON 模式 + 本地 `extract_json` + Pydantic 校验 |
| 旧模型名 | `deepseek-reasoner` / `deepseek-chat` 已不在当前模型列表 | 新代码不要使用；能力配置集中在 `deepseek.yaml`，用 `forge3d models sync/probe` 跟随更新 |

> 如果 DeepSeek 再次更新模型 ID/参数，只需改 `configs/deepseek.yaml`，
> 运行 `forge3d models sync`、`forge3d models probe` 和 `python scripts/check_deepseek.py --live --probe`
> 验证；调用代码不需要改。

## 2. 反对“过度思考”的七条机制

### 2.1 模板优先：多数请求零 LLM 调用

`Router` 用加权关键词 + 硬约束证据（尺寸/公差/STEP/rig/全身）做分类。只有当 `ambiguity = 1 - confidence >= 0.6` 且有 key 时才调用 DeepSeek 分类（200 tokens 上限）。典型请求（“做一个80x40x6mm的铝合金支架，公差0.1mm”）得到 `confidence≈0.96`，**0 次 LLM 调用**。

`TaskCompiler` 永远从 `configs/pipelines.yaml` 的 5 个模板编译，**不让模型设计管线**。运行 `forge3d plan "..." --json` 可在 `reasoning.llm_calls` 看到实际调用数（通常为 0）。

### 2.2 显式阶段 → effort 映射

`configs/deepseek.yaml`：

| 阶段 | 默认 effort | 何时升级 | 理由 |
|---|---|---|---|
| `route` | none | 歧义 ≥ 0.6 → low | 5 类分类不需要推理链 |
| `compile` | none | —（编译器是确定性代码，不调用 LLM） | 规则/模板足够 |
| `plan`（槽位填充） | none | 复杂度 ≥ 0.55 → low；且需 `--fill-slots` 或 `auto_slots` + 高复杂度长文本 | 大多数约束已由正则解析，最便宜的 token 是不生成的 token |
| `repair_plan` | low | 1 次失败 low；≥2 次失败 high + `deepseek-v4-pro`；≥3 次且 `effort_cap=max` 才允许 max | 仅规则映射不到 finding 时才调用 |
| `critic`（VLM） | high | 只升不降；≥3 次且 cap=max → max；模型固定为视觉模型 `vision_model`（`deepseek-flash`，因为 `deepseek-v4-pro` 无视觉） | 只在有渲染图且 QA 未过或高复杂度时触发 |
| `explain` | none | — | 不主动输出长篇解释 |

说明：`effort_for` 对 `repair_plan/critic` 只升不降（配置 high 的 critic 不会因一次失败被降到 low）；`Budget.capped()` 保证任何阶段不会超过 `effort_cap`（CLI 默认 `high`；`--effort-cap none|low|high|max` 可收紧/放宽）。**`max` 永远不会默认启用**：只有调用方显式 `--effort-cap max` 且失败 ≥3 次才可能出现。

### 2.3 硬预算

`configs/deepseek.yaml -> policy.budgets`：

```yaml
max_llm_calls: 4          # 跨 route/plan/repair/critic 的未缓存调用总数
max_reasoning_tokens: 2048 # 累计 reasoning tokens 上限
max_output_tokens: 4096    # 单次输出上限（实际调用更小：200/400/500/1200）
deadline_s: 180            # 墙钟预算
max_repair_rounds: 2
```

- `ReasoningPolicy.allow(stage)` 在每次调用前检查 calls / reasoning tokens / elapsed；超限抛 `BudgetExhausted`，各调用点捕获后**优雅回退**到规则结果（路由保留规则分类、槽位填充跳过、修复选空动作、critic 返回 error 字段），不会让整个任务崩溃。
- 复杂请求（`complexity ≥ 0.7`）编译时预算适度放大：calls +2、reasoning tokens ×2（封顶 8192）、deadline +120s，仍然有界。
- 缓存命中（`JsonCache`，默认 TTL 24h）不计调用次数与 reasoning tokens；`run.json` 的 trace 会标 `cached: true`。
- `usage` 里读取 `completion_tokens_details.reasoning_tokens`（缺失时回退 `usage.reasoning_tokens`）并累计。

### 2.4 证据驱动的升级

- 路由/规划不会“预防性”升级到 high/max。
- 修复循环里 `failures` 是已失败的轮数；只有 QA 实际失败并且规则无映射时，才用 `low` 调 DeepSeek；到第 2 轮才升 `high` 并把模型切到 `deepseek-v4-pro`（`model_for(stage, failures>=2)`）。
- `stage_effort` 配置是下限，`effort_for` 在失败时取较高者。

### 2.5 停止规则

`ReasoningPolicy.should_stop(qa, round_index, previous_score, confidence)` 命中任一即停止修复/升级：

1. `qa_passed` — QA 通过；
2. `round_index >= max_repair_rounds`（默认 2）；
3. `no_improvement` — 新一轮 QA 分数提升 < 0.03；
4. `budget_exhausted` — 无预算做下一次 `repair_plan`；
5. `high_confidence_first_pass`（首轮且 confidence ≥ 0.85 的特殊分支）。

`deepseek.yaml` 的 `stop_when` 是同一策略的声明式镜像（`qa_passed`、`no_improvement_for_rounds: 1`、`budget_exhausted`、`confidence_at_least: 0.85`）。

### 2.6 结构化输出 + 本地校验

- `DeepSeekClient.complete_json` 固定：system + user + “Return a JSON object with this shape: …”，`response_format=json_object`，`extract_json` 容忍 ```json 围栏和前后解释文字，再交给 `RouterOutput.parse` / `SlotFill` / `Planner.repair_decision` 白名单校验。
- 任何解析失败、未知枚举值、非法修复动作都会被拒绝并回退，不进入执行路径。
- 系统提示（`llm/prompts.py`）明确要求“只输出 JSON、不发明后端/阶段、不输出多余文字”。

### 2.7 缓存

`cache/llm/<sha256>.json` 缓存路由（文本）与槽位填充（文本 + registry 版本）结果；注册表变化会改变槽位缓存 key，避免旧计划污染新后端列表。TTL 默认 86400s，`forge3d` 不提供长期隐藏状态，删除 `cache/` 即可清空。

## 3. 一次请求的典型调用轨迹

| 请求 | 规则路由 | 槽位填充 | 修复 | critic | 总调用 |
|---|---|---:|---:|---:|---:|
| `做一个80x40x6mm的铝合金支架，公差0.1mm`（`--no-llm` 或默认） | 0 | 0（未开 `--fill-slots`） | 0（规则映射） | 0（无渲染） | **0** |
| 同上 + `--fill-slots` | 0 | 1（none 或 low） | 0 | 0 | 1 |
| 模糊请求 + 有 key | 1（low） | 0/1 | 0 | 0 | 1–2 |
| QA 失败、规则可映射 | 0 | 0 | 0（规则修复） | 0 | 0 |
| QA 失败、规则无映射、有 key | 0 | 0 | ≤2（low → high/v4-pro） | 可能 1（有渲染时） | ≤3 |

`run.json` 的 `reasoning` 字段记录 `llm_calls`、`reasoning_tokens`、`max_*`、`elapsed_s`、`deadline_s` 与逐条 trace（stage/effort/model/reason/latency/input/output/reasoning_tokens/cached/ok），便于回归与成本审计。

## 4. 模型更新流程（当 DeepSeek 发布新版本）

1. `forge3d models sync`：`GET /models`，保存 `cache/deepseek_models.json`，打印模型 ID 列表。
2. `python scripts/check_deepseek.py --live --probe`：对比配置与线上模型、验证 thinking-off JSON 模式；`--image` 可验证视觉。
3. 更新 `configs/deepseek.yaml` 的 `models`、`api.default_model`、`fallback_model`、`policy.*`；如视觉模型换人，更新 `DEEPSEEK_VISION_MODEL`。
4. 运行 `PYTHONPATH=src python -m pytest`（离线单测）与 `forge3d plan "..." --json`（真实 API 小样本）。
5. 若新模型支持新的 effort 档位或参数，只改 `schema.py::Effort` 与 `deepseek.py::chat` 的映射，以及 `reasoning/policy.py` 的排序表；其余模块不受影响。

## 5. 反面清单（不要做）

- 不要省略 `thinking` 字段依赖默认值（默认是开启，会静默烧推理 token）。
- 不要在 thinking 开启时传 `temperature` 并期待它起作用（会被忽略）。
- 不要让模型输出自由文本再正则解析（本仓库只用 JSON 模式 + Pydantic）。
- 不要把 `max` 设为默认 effort 或让模型自己决定升级。
- 不要让 critic 使用 `deepseek-v4-pro`（无视觉）。
- 不要用已退役的 `deepseek-chat`/`deepseek-reasoner` 名称。
- 不要用 LLM 执行修复（几何修复全部是确定性代码）。
