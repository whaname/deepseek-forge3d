# 路线图

## v0.1（当前已交付）

- [x] 五类任务契约与 Scene IR（米/Y-up、节点图、材质、Rig 元数据、Provenance）
- [x] 规则路由 + 约束解析（尺寸/公差/身高/面数/rig/STEP/STL）+ 歧义时可选 DeepSeek JSON 路由
- [x] 确定性编译器：5 条模板管线、级联、许可证/VRAM 过滤、不可行原因、预算
- [x] DeepSeek 推理策略：阶段 effort、显式 `thinking`/`reasoning_effort`、4 次调用/2048 reasoning tokens/180s/2 轮修复预算、升级、停止规则、缓存、trace
- [x] 执行器：DAG、级联尝试记录、失败回退、QA 闸门、修复轮次、稳定导出 `scene/`+`mesh.glb`+`qa/`+`run.json`
- [x] 确定性 QA：完整性/尺度/对称/rig/材质/面数/连通分量/硬表面与 STEP 强制；6 个 profile
- [x] 确定性修复：补洞（纯 NumPy）、法线、非流形、浮壳、尺度、居中、材质、减面接口
- [x] 后端：mock（程序化 5 类参考实现）、http、command、cadquery（AST 沙箱，未本机实测）、blender（未本机实测）、local ops
- [x] 模板 HTTP 服务器（纯标准库）+ 示例 handler + 协议测试
- [x] GPU 适配器目录与 README/handler 脚手架：trellis2、hunyuan3d21、triposg、sam3dobjects、sam3dbody、lam、cadrecode
- [x] 基准协议与实现：15 个种子任务、QA/Chamfer/F-score/法线/bbox IoU/尺度指标、JSON/CSV/MD 报告
- [x] 文档：README（中/英）、生态地图、缺陷矩阵、架构、推理、管线、评测、许可证、上游、安全、路线图
- [x] 测试：59 个 pytest（含 CadQuery 沙箱校验、mock 五管线、路由、编译、推理策略、QA/修复、Scene I/O、HTTP/command 后端、模板服务器、评测、CLI）
- [x] 工具脚本：`demo.py`、`pin_backends.py`、`check_deepseek.py`、`smplx_forward.py`
- [x] Apache-2.0 LICENSE、NOTICE、Makefile、GitHub Actions CI、issue/PR 模板

## v0.2 — 真实后端接线与首个真实基准（优先）

- [ ] 在目标 GPU 上完成至少两个真实适配器并合入实测记录：`trellis2`（通用/MIT）与 `sam3dbody` 或 `lam`（人体/人脸）
- [ ] CadQuery 安装与端到端测试：LLM/规则脚本 → STEP → QA 尺寸通过；将 `cadquery` 加入 CI 可选任务
- [ ] Blender 实测 `retopo` 与 `render`；把 retopo 结果回写为后续阶段 Scene（而非仅收集 artifact）
- [ ] 扩展 HTTP 协议支持 artifact 传递（上传/共享路径/引用）：
  - `refine`/`texture` 消费上游网格（GAPS #12）
  - 统一 `scene_dir`/GLB 上传，避免服务器读任意宿主路径
- [ ] 参考几何夹具：硬表面用 CadQuery 生成 2–3 个 STEP+GLB 基准；报告第一个真实 `bench`（仍标注样本量限制）
- [ ] 用真实 API key 验证 DeepSeek 路径：`models sync/probe`、`--fill-slots`、修复规划、视觉 critic；记录真实 token/延迟

## v0.3 — 让 DeepSeek 真正参与“难”的部分（仍受预算约束）

- [ ] **CAD 脚本闭环**：DeepSeek 写 CadQuery 脚本 → `validate_cad_script` → 沙箱执行 → QA 尺寸/STEP 失败反馈（finding + 测量值）→ 最多 2 轮重写；与 `earthtojake/text-to-cad` 思路一致但嵌入预算与确定性验证
- [ ] **绑定/蒙皮**：Blender 子进程生成骨架 + 权重并回写 Scene IR/GLB skin；支持 VRM/glTF rig 导出；LAM/SAM3D Body 骨架映射
- [ ] **参数一致性**：`smplx` command 后端输出关节写入 Scene；推进 MHR ↔ SMPL-X 的 rig 元数据映射（不做权重转换前先保证关节语义）
- [ ] **纹理回写**：Hunyuan3D 2.1/TRELLIS.2 贴图保存到 `scene/materials` 与 GLB 材质，QA `materials` 检查实际贴图引用
- [ ] `pymeshlab` 真实 CLI 包装与 fallback 规则（修复优先级：local → pymeshlab → blender）

## v0.4 — 场景/部件与质量深化

- [ ] `hunyuan3d_part` / SAM 3D Objects 分件 → 逐件调用生成后端 → 装配图（父子变换、落地/碰撞/尺寸约束）
- [ ] 场景 QA：部件语义匹配、重叠/悬浮检测、比例先验
- [ ] 人脸/人体身份一致性：同一参考图/身份的嵌入校验；表情可控性测试（驱动 blendshape 后几何变化）
- [ ] 对称修复、自动镜像、法线/UV/重拓扑质量检查
- [ ] 模型安全/许可元数据：可选的权重模型卡核对、地区规则路由

## v0.5 — 评测与产品化

- [ ] 扩展任务集：每类 ≥30 题，加入参考几何与人工评分表（盲评流程、标注一致性）
- [ ] GPU 加速指标（PyTorch3D/KiUI），大网格评测；CI 夜间真实基准（按标签触发）
- [ ] 发布 `bench/results/` 排行榜与可复现实验卡片（含许可证 arm 标注）
- [ ] 异步任务队列、API 鉴权/配额、对象存储产物、容器化部署（GPU 服务 + CPU 编排）
- [ ] `hunyuan3d_part`/`deca`/`text2cad` 适配器目录补齐；社区贡献模板

## 贡献方向（欢迎 PR）

- 任一 `servers/<backend>/handler.py` 的真实可运行实现（附 pinned commit、许可证核对、至少一个真实任务输出）
- 新的 3D 后端注册（需在 `configs/backends.yaml` 填全许可证/显存字段并更新文档）
- `bench/` 参考几何与任务扩展、指标实现（GPU 版需保持定义一致）
- 确定性 QA/修复算法（尤其对称修复、重拓扑、CAD 特征验证）
- 文档纠错、翻译、安装脚本与平台兼容性（Windows/macOS）

提交前请看 [CONTRIBUTING.md](../CONTRIBUTING.md) 与 [SECURITY.md](SECURITY.md)。
