# 自检报告（阶段 C）

- 项目：`inventory-aging`（库存处置建议单）
- 批次：`next40-20261210`，第 32/40 项
- 版本：`0.3.0`
- 同 SHA CI：Python 3.10 / 3.12 双 job（run 号与实际 SHA 见 `reviews/.../inventory-aging-REPORT.md`）
- 证据：8 个 artifact（junit ×2、sheet ×2、synthetic-evidence ×2、agent-evidence ×2）
- 自评：**92 / 100**

## 1. 能力与实现

| 能力 | 实现 |
| --- | --- |
| 只读取证 | 7 个工具：总览、SKU、仓库、调拨、条目、构成、来源；observation 带 SHA |
| 归因/解释 | 模型基于 observation 解释库龄、资金占用、需求覆盖与业务约束四段证据 |
| 生成 | 8 节 Markdown 处置建议单，20 项门禁校验结构与数字 |
| 规划 | tool-or-final，最多 5 步，成稿前至少两个不同工具；计划与轨迹可回放 |
| 独立领取并执行返回 | CLI `agent-run` / `agent-confirm`；Web `/agent` 与 4 个 Agent 接口 |
| BYOK | SQLite 设置、异或加密、仅回末四位、真实探活 |
| 多页 UI | 8 页、24 个 `@app` 路由 + `/static`、10 张截图 |

## 2. 本地自检结果

- `ruff check inventory_aging tests scripts`：All checks passed。
- `compileall`：退出码 0。
- 合成证据：`IA-F3112FFC400C`，20/20 门禁、1 次 HTTP；5 仓 / 8 SKU（呆滞 7）/ 12780 件 / 账面 193480.00 元 / 呆滞占用 180680.00 元 / 93.4%；候选 7 条、优先 4 条；清仓 2、调拨 1、停采 2、待确认 2；总分 405.4597；成稿 10361B，`final_sha256=9ef5c7d4…`。
- Agent 证据：3 步、2 个不同工具、20 门禁；`plan_sha256=ea94f482…`、`final_sha256=88ed9e29…`、`trace_sha256=7970072d…`。
- 页面冒烟：8 页与 `/static/app.css` 全 200；Edge headless 实拍 10 张（8 桌面 1440×1000 + 2 移动 390×844）。
- 测试：新增 7 个 Agent/UI/BYOK 用例与 2 个契约用例；总用例 68 例（Python 3.10 / 3.12 各 68 tests、0 failures、0 errors，同 SHA CI JUnit）。
- 按批次约束未在本机运行项目 pytest/E2E。

## 3. 评分明细

| 维度 | 满分 | 得分 | 说明 |
| --- | ---: | ---: | --- |
| 功能完整与业务正确性 | 25 | 24 | 四类证据、处置动作、优先项与 20 门禁齐备 |
| 运行时模型真实参与 | 25 | 24 | 先取证再取舍再生成；计划/轨迹/成稿三重 SHA |
| 多页 UI 与交互 | 20 | 18 | 8 页与 24 路由；详情页信息密度较高 |
| 可靠性设计 | 15 | 14 | 工具步数上限、参数报错、逐工具重放、门禁与 artifact |
| 文档、证据与可复现性 | 15 | 12 | README/PAGES/AI_CAPABILITIES/CHANGELOG/10 截图/8 artifact；真实模型效果未记录 |
| **合计** | **100** | **92** | 高于 85 分达标线 |

## 4. 已知边界与风险

- 桩模型为 `tests/fixture_model.py` 的确定性输出，未接真实模型或真实 ERP/仓储数据。
- 截图来自本地种子运行 `IA-F3112FFC400C`，与 CI artifact 不是同一进程，但同一代码路径。
- 跨 Python 3.10/3.12 的 Agent 计划/成稿 SHA 可能不同；CI 只断言同版本内复现。
- 署名沿用仓库既有「大钊 · 17382987315」，与用户长期偏好“统一署名 shiyi”不一致，未擅自改动。
- 40 仓统一审核仍 hold，本仓不请求单仓 Codex 提前审核。

## 5. 复现命令

```powershell
py -3.12 -m pip install -e .[dev]
ruff check inventory_aging tests scripts
py -3.12 scripts/synthetic_evidence.py
py -3.12 scripts/agent_evidence.py
py -3.12 -m pytest -q
```
