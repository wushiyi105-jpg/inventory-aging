# inventory-aging · 库存呆滞

把「一堆超期、超量、被冻结的 SKU」变成一张可排期的**库存处置建议单**：程序先算库龄、
资金占用、需求覆盖与业务约束，定下每个 SKU 的处置动作（清仓 / 调拨 / 停采 / 待确认）与执行得分；
运行时模型再做取舍，写出优先执行顺序、执行步骤与处置结论。

## 核心模型任务

> 结合库龄和业务约束选择清仓调拨停采待确认处置

模型只做取舍与表述：不改处置动作、不改得分、不改排序；动作、数量、得分与排序全部由程序先算定。

## 硬规则（程序侧）

1. 库龄按 30 / 90 / 180 / 365 天分桶，桶位系数 × 40 分得到库龄证据得分。
2. 剩余保质 ≤45 天、库龄 ≥365 天或库存覆盖 ≥18 个月 → 处置动作锁定**清仓**。
3. 覆盖 >6 个月：目标仓近 3 个月需求 ≥ 富余量 40% 且调拨净收益为正 → **调拨**；否则 **停采**。
4. 质检冻结、定制专用、已过保质 → **待确认**，由质量或业务负责人判定。
5. 得分 ≥60，或剩余保质 ≤30 天的清仓项 → **优先执行**，不因总分低而跳过。
6. 四类证据合计 = 候选总分：库龄 40 / 资金占用 30 / 需求覆盖 20 / 业务约束 10。

## 快速开始

```bash
pip install -e ".[dev]"
inventory_aging intake --input examples/inventory-aging-case.json --out build/draft.json
inventory_aging run --input examples/inventory-aging-case.json
inventory_aging history
```

运行时模型走 OpenAI 兼容接口，需要三个环境变量（见 `.env.example`）：

```bash
export INVENTORY_AGING_MODEL_BASE_URL=https://your-endpoint/v1
export INVENTORY_AGING_MODEL_NAME=your-model
export INVENTORY_AGING_MODEL_API_KEY=***
```

未配置这三个变量时 `run` 以退出码 3 失败；超时/不可达 4；非法输出或门禁未过 5。

## 阶段 C 增量

在阶段 B 之上补齐运行时 Agent 只读取证、可回放计划、独立领取与返回、8 页 UI 与 BYOK：

- 7 个只读工具：`inventory_overview`、`sku_detail`、`warehouse_detail`、`transfer_detail`、`item_detail`、`composition_detail`、`source_lookup`；observation 带 SHA-256。
- tool-or-final 最多 5 步，成稿前至少两个不同工具；计划、轨迹与终稿均可回放，确认时逐工具重放 observation 与 SHA 再跑门禁。
- CLI 10 主命令 + `settings` 4 子命令；Web 24 个 `@app` 路由与 8 个页面；BYOK 设置落 SQLite，接口只回 Key 末四位。

## 命令与接口

CLI：`intake` / `run` / `show` / `export` / `revise` / `confirm` / `history` / `doctor` / `agent-run` / `agent-confirm`，另有 `settings show/save/test/clear`。

Web：8 页（`/`、`/workbench`、`/intake`、`/reports-page`、`/agent`、`/settings`、`/about`、`/reports/{id}/page`）与 24 个 `@app` 路由 + `/static`；页面清单见 `docs/PAGES.md`。

```bash
uvicorn inventory_aging.iface.web:app --port 8123
```

## 20 项门禁

分七族：结构（G1）、候选闭包（G2）、锚点（G3）、原文回溯（G4）、话术（G5）、
动作质量与顺序（G6）、数字白名单（G7）。任何一项不过，`run` 以退出码 5 失败并保存
`gate_failed` 记录；`revise` 改稿同样重跑 20 项，改稿后 version+1。

## 样例

`examples/inventory-aging-case.json` 为合成数据：5 个仓、8 个 SKU（7 个呆滞 + 1 个健康）、
1.28 万件在库、账面 19.35 万元，其中呆滞占用 18.07 万元（93.4%）。运行结果为
7 条候选处置（4 条优先执行：2 条清仓 + 2 条待确认；3 条跟进：1 条调拨 + 2 条停采）。

## 边界

- 本仓只出处置建议与执行步骤，不生成报废单、不做账务处理、不替代质量判定。
- 合成样例仅用于验证流程，不代表真实业务记录。

## 来源

- 批次：`next40-20261210`，任务 `next40-32-inventory-aging-20261210`
- 口径：`IA-POL-2026.4`（合成口径，见样例 `sources`）

Arabella Windsor · GitHub @wushiyi105-jpg · BeatrizHeinbach@outlook.com
