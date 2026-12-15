# 自检报告（IA-R1/R2/R3 整改）

- 项目：`inventory-aging`（库存处置建议单）
- 批次：`next40-20261210`，第 32/40 项
- 版本：`0.3.1`
- 整改任务：`next40-32-inventory-aging-fix-171d407-20261215`
- 同 SHA CI：Python 3.10 / 3.12 双 job，28 步，JUnit 各 86 项、0 失败 / 0 错误 / 0 跳过（run 号与 SHA 见 `reviews/.../DOUBAO_FIX_REPORT.md`）
- 证据：10 个 artifact（junit ×2、sheet ×2、synthetic ×2、agent ×2、test-evidence ×2）
- 自评：**93 / 100**（指定整改范围）

## 1. 整改后的可信边界

| 项目 | 实现 |
| --- | --- |
| 完整持久化 | 原 case、草稿、原稿/模型稿、gate、plan、digests、stage、render_status、edited、edit_log、model_meta 全部入库；旧表自动迁移 |
| 确认验真 | 从原始 case 重建 draft/facts，核对来源/标识/输入 SHA/计数/gate/stage/计划/原稿/编辑日志，重渲染 Markdown 逐字节比较，并复算 report_id、final_sha256、plan_sha256 |
| 计划验真 | 完整键集、连续步号、唯一末步 final、失败工具同错误重放、成功 observation 正文与 SHA、至少两个不同工具、final 绑定原稿/模型稿、summary/explain 从 trace 重算 |
| 编辑来源 | 保留 plan、原稿和模型元信息；记录具体 before/after 与前后 SHA；确认后禁止编辑；Web 返回 409、CLI 返回 4 |
| 有效配置 | 每次调用逐字段解析：非空 `LLM_*` > `INVENTORY_AGING_MODEL_*` > SQLite；base、Agent、Web、CLI、probe 共用；空 Key 可用；清除只删 SQLite，不删显式外部 Key |
| 证据闭环 | 每版 23 个文件（19 核心 + manifest + verification + tamper + tampered），覆盖原始 case、双合法 base、confirmed、Agent HTTP/plan、失败恢复、编辑前后/日志/确认、BYOK |

## 2. 本地自检结果

- `ruff check .`：All checks passed。
- `compileall`：退出码 0。
- 合成证据：20/20 门禁、1 次 HTTP；5 仓 / 8 SKU（呆滞 7）/ 12780 件 / 账面 193480.00 元 / 呆滞占用 180680.00 元 / 93.4%；候选 7 条、优先 4 条；清仓 2、调拨 1、停采 2、待确认 2；总分 405.4597；成稿 10361B。
- Agent 证据：5 步、3 个成功工具、5 次 HTTP；首步 `ToolArgumentError` 后可恢复并成稿；计划 8397B。
- 测试证据：每版 19 个核心文件；manifest 19/19、`all_ok=true`、`mismatches=[]`；单字节损坏 `detected=true`、`mismatches=1`；BYOK 六项全 true。
- 按批次约束未在本机运行项目 pytest/E2E；测试结论以同 SHA 远端 CI JUnit 为准。

## 3. 评分明细

| 维度 | 满分 | 得分 | 说明 |
| --- | ---: | ---: | --- |
| 功能完整与业务正确性 | 25 | 24 | 四类证据、处置动作、优先项与 20 门禁齐备 |
| 运行时模型真实参与 | 25 | 24 | 先取证再取舍再生成；计划/轨迹/成稿三重 SHA |
| 多页 UI 与交互 | 20 | 18 | 8 页与 24 路由；详情页信息密度较高 |
| 可靠性设计 | 15 | 15 | 完整 case/计划/编辑重放，空 Key 与外部配置边界明确 |
| 文档、证据与可复现性 | 15 | 12 | 10 artifact、19 核心文件与损坏负例；真实模型效果未记录 |
| **合计** | **100** | **93** | 指定整改范围完成，等待 Codex 独立复验 |

## 4. 已知边界与风险

- 桩模型为确定性输出，未接真实模型或真实 ERP/仓储数据；合成证据不代表真实库存处置效果。
- 跨 Python 3.10/3.12 的本地桩端口不同，`model_meta.base_url` 不同；`final_sha256` 不含该运行元信息，内容摘要按同版本可复现，`model_meta_sha256` 单独记录。
- 已确认版本的 Markdown 保留生成时状态（`model_validated` 或 `edited`），确认状态在 JSON 与摘要中；重渲染比较使用 `render_status`。
- 署名沿用仓库既有「Arabella Windsor」，未擅自改动作者元数据；用户长期偏好“统一署名 shiyi”与仓库现状不一致。
- 指定整改通过不等于整仓通过；Codex 复验前不声明通过。

## 5. 复现命令

```powershell
py -3.12 -m pip install -e .[dev]
ruff check .
py -3.12 -m compileall -q inventory_aging tests scripts
$env:INVENTORY_AGING_TEST_EVIDENCE='build/test-evidence'
py -3.12 -m pytest -q --junitxml=junit.xml
py -3.12 scripts/synthetic_evidence.py
py -3.12 scripts/agent_evidence.py
```