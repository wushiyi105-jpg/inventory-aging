# AGENTS.md

本仓属于 `next40-20261210`，任务 ID `next40-32-inventory-aging-20261210`。

## 必读

1. `docs/PRODUCT_STANDARD.md`：立项与商用交付标准。
2. `docs/AI_CAPABILITIES.md`：本仓模型任务、规则边界与当前阶段。
3. `docs/BUILD_STATUS.md`：当前构建事实，不得把骨架写成完成。

## 工程入口

- 正式入口：`python -m inventory_aging run --input examples/inventory-aging-case.json`
- 草稿壳：`python -m inventory_aging intake --input examples/inventory-aging-case.json --out build/draft.json`
- Web：`uvicorn inventory_aging.iface.web:app`
- 合成证据：`INVENTORY_AGING_SYNTHETIC_EVIDENCE=build/synthetic-http-evidence.json python scripts/synthetic_evidence.py`
- 测试：`pytest -q`
- 静态检查：`ruff check .`

## 硬约束

- 模型必须参与正式核心结果；规则只能完成可复算硬事实，不能假装模型成功。
- 库龄、覆盖月数、处置动作、件数、得分、排序由程序先算，模型不得改写。
- 无 Key、超时、非法输出、未知引用时保留失败状态和输入草稿。
- 不使用真实 Key 提交或截图；合成端点与真实模型效果分开记录。
- 不 fork、不导入第三方仓库历史、不复制成品改标。
