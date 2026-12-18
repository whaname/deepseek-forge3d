# Contributing to Forge3D

感谢你愿意改进 Forge3D！这是一个以“可验证的开源专家 + 确定性编排 + 诚实评测”为核心的项目。请先读完本文件再提交 PR。

## 开发环境

```bash
git clone https://github.com/whaname/deepseek-forge3d.git
cd deepseek-forge3d
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"          # 核心 + pytest；[mesh] 可选 scipy；[cad] 可选 CadQuery；[server] 可选 FastAPI
make test                        # 或 PYTHONPATH=src python -m pytest
make demo                        # CPU 五管线演示（mock）
make check                       # 离线结构检查（pin_backends --offline + check_deepseek）
```

- 运行环境：Python ≥ 3.10（CI 覆盖 3.10–3.13）；核心依赖仅 pydantic、PyYAML、numpy、trimesh、httpx、typer、rich。
- 不需要 GPU 或 API key 即可跑通全部测试（mock + 本地 HTTP 桩 + 模板服务器子进程）。
- 如你的改动涉及新的可选依赖，请加到 `pyproject.toml` 的对应 `optional-dependencies` 并在文档说明。

## 代码风格

- 保持模块边界：后端不能直接调用另一个后端；编排逻辑放在 `compiler.py`/`executor.py`；几何/结构检查放在 `qa/`；LLM 交互只走 `llm/deepseek.py` 且必须走 `ReasoningPolicy` 预算。
- 所有跨模块数据用 `schema.py` 里的 Pydantic 模型（默认 `extra="forbid"`）；不要用裸 dict 穿越边界。
- 新 LLM 调用必须是 JSON 模式 + 本地校验 + 预算/缓存检查；不要依赖 thinking 默认值；不要默认使用 `max` effort；视觉调用只能用支持视觉的模型（当前 `deepseek-flash`）。
- 新后端注册到 `configs/backends.yaml` 时必须填：`upstream`、`commit`（固定 SHA）、`license`、`license_class`、`commercial_ok`、`region_restrictions`、`tasks`、`modalities`、`outputs`、`vram_gb`、`quality`、`speed`、`endpoint_env`/`command`、`notes`。在 PR 中附许可证链接（代码与权重）。
- 不要提交模型权重、数据集、生成的 `runs/`/`bench/results/`/`cache/`、`.env` 或大于必要体积的 GLB；测试夹具放 `tests/fixtures/`。
- 不引入 SciPy 到核心依赖路径（mock/QA 测试必须能在裸环境运行）；需要时用纯 NumPy 实现（参考 `topology.py`）或放进 optional extra。

## 测试要求

- Bug 修复必须带回归测试；新功能至少覆盖：正常路径、边界/失败路径、预算/许可证过滤（若相关）。
- 运行 `PYTHONPATH=src python -m pytest` 必须全绿；CI 会跑同样命令（以及 `python -m compileall src`、`scripts/pin_backends.py --offline`、`scripts/check_deepseek.py`）。
- 涉及真实 GPU/上游 API 的改动无法在 CI 运行：请在 PR 描述中提供硬件、pinned commit、运行命令、输出摘要（不要贴 key/权重路径），并更新 `docs/UPSTREAM.md` 的状态。

## 提交 PR

1. Fork → 分支（`feat/...`、`fix/...`、`docs/...`）。
2. 保持变更聚焦；一个 PR 只做一件事；更新相关文档（README/docs/CHANGELOG 如果需要）。
3. PR 描述包含：动机、改动点、测试命令与结果、许可证影响（若新增/更换上游）、已知限制。
4. 请遵循行为准则：尊重、就事论事、不夸大未验证的结论（尤其是性能/“更强”类声明——必须附可复现数据）。

## 报告问题

- Bug/功能请求请用 issue 模板；安全漏洞请走私密渠道（见 [docs/SECURITY.md](docs/SECURITY.md)），不要公开细节。
- 报告模型适配问题时请附：`forge3d doctor` 输出（隐藏密钥）、`runs/<job>/run.json` 的关键字段（`error`、`stages[].attempts`）、后端 `/health` 响应、上游 commit。

## 许可证

贡献即表示你同意以 Apache-2.0 许可贡献你的代码。你新增的第三方依赖/适配器由你确认许可证信息准确，并同意在 `configs/backends.yaml` 与文档中如实记录。
