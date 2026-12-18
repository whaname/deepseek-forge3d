# 安全模型与最佳实践

Forge3D 执行三类潜在危险输入：**LLM 生成的 CAD 脚本**、**外部命令行/服务器进程**、
**不可信的模型产物文件**。以下说明当前防护、边界与部署建议；没有“完美沙箱”的宣称。

## 1. CadQuery 脚本后端（`backends/cadquery_backend.py`）

纵深防御（defense in depth）：

1. **长度限制**：脚本 ≤ 20,000 字符。
2. **AST 白名单**（`validate_cad_script`）：
   - 仅允许 `import cadquery` / `import math`（及 `from ... import`），禁止相对导入；
   - 禁止任何下划线开头的属性访问（`x.__class__` 等）与 `__` 开头名称；
   - 禁止 `eval/exec/compile/open/input/__import__/globals/locals/vars/getattr/setattr/delattr/breakpoint/exit/quit/help/type/object/super/memoryview/classmethod/staticmethod/property`；
   - 禁止 `global` / `nonlocal`。
3. **独立子进程**：`sys.executable -I`（隔离模式，忽略 PYTHONPATH/USER_SITE）、无 shell、精简 env（PATH/HOME/MPLCONFIGDIR）、`cwd` 为阶段目录；`preexec_fn` 在 Linux 上设置 `RLIMIT_CPU`（超时+5s）、`RLIMIT_AS`（6 GiB）、`RLIMIT_FSIZE`（512 MiB）；`subprocess.run(timeout=45s)`。
4. **子进程内再限制**：runner 自行注入受限 `__builtins__`（仅安全内建），`__import__` 仅允许 `cadquery`/`math`；脚本必须赋值 `result`。
5. **输出校验**：要求 stdout 出现 `FORGE3D_CAD_OK`，STEP 非空，STL 可加载且非空。
6. **模型生成的脚本优先/强制走同一校验**（handler 中使用 `validate_cad_script`；CAD-Recode handler 也必须如此）。

**局限（必须知道）**：
- Python 层白名单不是强隔离：`cadquery`/`math` 暴露的对象图可能被组合利用；`RLIMIT_AS` 对某些原生库行为有限；`preexec_fn` 在多线程进程中不安全（当前 CLI/Executor 为单进程调用，HTTP 服务端若并发需改用 `start_new_session`/容器）。
- **多租户/不可信输入**：把 `cadquery` 后端放进无网络（`--network none`）、只读根文件系统、非 root、丢弃 capabilities 的容器，并对 CPU/内存/磁盘/时间做外部限额。不要把 `forge3d serve` 直接暴露到公网。
- 不要通过 `params.cad_script` 传入未校验的脚本绕过 `validate_cad_script`（当前后端总会校验）。

## 2. 命令后端（`CommandBackend`）

- 无 shell 执行，参数列表来自 `configs/backends.yaml`（**受信任配置**），占位符由 Forge3D 替换并 `os.path.expandvars`。
- 子进程继承当前环境变量（可能含 `DEEPSEEK_API_KEY`，若你把命令后端指向第三方脚本需注意）；可设置超时（默认 900s）。
- 任何能修改 `configs/backends.yaml` 的人都能让 Forge3D 执行任意命令——把仓库配置视为代码权限管理。
- `{prompt}` 作为单个 argv 元素传递（无 shell 注入），但下游脚本若自己拼接 shell 需自行转义。
- `available()` 会检查命令首项在 PATH 或路径存在，并检查以 `.py` 结尾的字面参数存在。

## 3. HTTP 后端与模板服务器

- `HTTPBackend` 通过 `endpoint_env` 或 `default_endpoint` 连接；默认 `http://127.0.0.1:*`，不要默认绑定公网。`GET /health` 2s 超时、10s 缓存；`POST /v1/generate` 默认 900s 超时。
- 服务端响应大小未设上限（解码 base64 到内存）；产物文件名 `Path(name).name` 去路径穿越。
- 模板服务器（`servers/_template/server.py`）：标准库 `ThreadingHTTPServer`，**无鉴权/TLS/限流**，请求体上限 200 MiB；工作目录在 `FORGE3D_WORK_DIR/forge3d-server/req_<id>`。仅用于可信内网/本机。面向不可信网络时前面加反向代理（鉴权、TLS、限流）或改写为带配额的队列服务。
- 模板服务器会执行 `FORGE3D_HANDLER` 指定的 Python handler——这是代码执行入口，环境变量由运维控制。

## 4. DeepSeek / LLM 交互

- API key 只从环境变量 `DEEPSEEK_API_KEY` 读取，不写入日志/run.json；`.env` 在 `.gitignore` 中。
- 发给 DeepSeek 的内容：用户 prompt（路由/槽位）、QA findings 与允许动作（修复规划）、可选渲染图片（critic，base64）。不做训练/微调，但受 DeepSeek 服务条款约束；敏感图片/提示不要在 critic 开启时送入。
- 提示注入防护：LLM 输出仅被当作**受限 JSON** 解析并在本地校验：任务类型枚举、槽位字符串/数值、修复动作白名单（`ALLOWED_REPAIRS`）；LLM 不能选择未注册后端、不能新增阶段、不能执行代码、不能写入任意路径。`extract_json` 失败或预算超限时回退规则。
- 重定向/网络：`DEEPSEEK_BASE_URL` 可被环境覆盖（用于代理/自建网关）；确保其可信。

## 5. 服务 API（`forge3d serve`）

- 可选依赖 `fastapi/uvicorn`，默认绑定 `127.0.0.1:8000`。
- `/v1/jobs/{job_id}` 使用 `Path(job_id).name` 防止路径穿越。
- `POST /v1/jobs` 是同步长任务（GPU 后端可能数分钟），无鉴权/队列/配额；生产使用需加 API key、限流、异步队列与超时控制。
- 请求中的 `image_path` 由服务端进程读取本地文件——不要把服务暴露给不可信调用者（任意文件读取风险）。

## 6. 文件与运行产物

- 运行目录 `runs/<job_id>`；`--out` 允许写到任意用户指定目录。
- 读取的模型/网格/STEP 文件都经 trimesh 或子进程加载；恶意构造的网格可能触发解析器漏洞（上游库的责任），不要在宿主高权限下处理完全不可信文件。
- `scene.json`/artifacts 记录 prompt 与参数，可能包含用户敏感文本；`runs/` 与 `cache/` 在 `.gitignore` 中，共享运行产物前请审查。

## 7. 上报漏洞

请**不要**在公开 issue 中贴出敏感细节；通过 GitHub Security Advisory（仓库 Security 标签页 “Report a vulnerability”）私下联系，或发邮件给维护者。请附：受影响版本/commit、最小复现、影响说明。我们会在确认后致谢并发布修复说明。
