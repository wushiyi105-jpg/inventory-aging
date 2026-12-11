"""Markdown rendering for the inventory disposal plan."""
from __future__ import annotations

from typing import Any

from inventory_aging.domain import spec


def _fmt(value: float) -> str:
    return f"{value:.2f}"


def _pct(value: float, digits: int = 1) -> str:
    return f"{value * 100:.{digits}f}%"


def _table(headers: list[str], rows: list[list[str]]) -> list[str]:
    lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join(["---"] * len(headers)) + " |",
    ]
    for row in rows:
        lines.append("| " + " | ".join(row) + " |")
    return lines


def render_markdown(facts: dict[str, Any], output: dict[str, Any], meta: dict[str, Any]) -> str:
    company = facts["company"]
    policy = facts["policy"]
    anchors = facts["anchors"]
    counts = facts["counts"]
    totals = facts["totals"]
    items = facts["items"]
    findings = output["findings"]
    by_id = {item["item_id"]: item for item in items}

    lines: list[str] = []
    lines.append(f"# {spec.ARTIFACT_KIND} · {company['name']}")
    lines.append("")
    lines.append(
        f"- 建议单编号：`{meta['report_id']}`　版本：v{meta['version']}　状态：{meta['status']}"
    )
    lines.append(
        f"- 仓网：{company['network']}　品类重点：{company['focus']}　"
        f"统计窗口：{policy['window']}　口径：{policy['version']}"
    )
    lines.append(
        f"- 门禁：{meta['gate_checks']} 项 / 未通过 {len(meta['gate_failed'])} 项　"
        f"模型请求：{meta['model_requests']} 次"
    )
    lines.append("")

    lines.append("## 1. 处置结论")
    lines.append("")
    lines.append(output["summary"])
    lines.append("")
    lines.append(
        f"程序结论：{anchors['verdict']}；清仓 {counts['clear']} 项、调拨 {counts['transfer']} 项、"
        f"停采 {counts['stop']} 项、待确认 {counts['pending']} 项。"
    )
    lines.append("")

    lines.append("## 2. 仓与库存分布")
    lines.append("")
    lines.append(
        "库容使用率 ≥85% 记为仓容紧张，作为业务约束证据的一部分；呆滞数只统计进入处置单的 SKU。"
    )
    lines.append("")
    lines.extend(
        _table(
            ["仓", "库容使用", "SKU 数", "在库件数", "账面金额", "呆滞 SKU"],
            [
                [
                    f"{warehouse['warehouse_id']} {warehouse['name']}",
                    _pct(warehouse["capacity_used"]),
                    str(warehouse["sku_count"]),
                    str(warehouse["on_hand"]),
                    _fmt(warehouse["capital"]),
                    str(warehouse["problem"]),
                ]
                for warehouse in facts["warehouses"]
            ],
        )
    )
    lines.append("")
    lines.append(
        f"合计：{anchors['aged_text']}，{anchors['value_text']}，{anchors['share_text']}，"
        f"{anchors['warehouse_text']}。"
    )
    lines.append("")

    lines.append("## 3. SKU 库龄与需求覆盖")
    lines.append("")
    lines.append(
        "覆盖月数 = 在库件数 / 月需求；库龄按 30/90/180/365 天分桶；"
        "剩余保质 = 保质期 - 库龄，为负说明已过保质须质量判定。"
    )
    lines.append("")
    lines.extend(
        _table(
            ["SKU", "名称", "仓", "在库", "库龄", "月需求", "覆盖月", "剩余保质", "动作"],
            [
                [
                    sku["sku_id"],
                    sku["name"],
                    sku["warehouse_id"],
                    str(sku["on_hand"]),
                    str(sku["age_days"]),
                    str(sku["monthly_demand"]),
                    _fmt(sku["months"]),
                    str(sku["remaining_shelf_life"]),
                    sku["action_label"],
                ]
                for sku in facts["skus"]
            ],
        )
    )
    lines.append("")

    lines.append("## 4. 处置建议与得分明细")
    lines.append("")
    lines.extend(
        _table(
            ["条目", "SKU", "仓", "动作", "处理件数", "得分", "占比", "级别"],
            [
                [
                    item["item_id"],
                    f"{item['sku_id']} {item['sku_name']}",
                    item["warehouse_id"],
                    item["action_label"],
                    str(item["action_qty"]),
                    _fmt(item["score"]),
                    item["share_text"],
                    "优先执行" if item["blocking"] else "跟进",
                ]
                for item in items
            ],
        )
    )
    lines.append("")
    lines.append(
        "证据构成："
        + "；".join(
            f"{part['label']} {part['score_text']}（{part['share_text']}）"
            for part in facts["composition"]
        )
        + "。"
    )
    lines.append("")

    lines.append("## 5. 执行顺序与优先项")
    lines.append("")
    for index, item in enumerate(items, start=1):
        lines.append(
            f"{index}. **{item['item_id']}** {item['sku_id']} {item['sku_name']} · "
            f"{item['warehouse_name']} · {item['action_label']} {item['action_qty']} 件"
            f"（{item['score_text']}，{'优先执行' if item['blocking'] else '跟进'}）"
        )
    lines.append("")

    lines.append("## 6. 处置意见（模型）")
    lines.append("")
    for index, finding in enumerate(findings, start=1):
        item = by_id.get(finding["item_id"], {})
        lines.append(
            f"### 6.{index} {finding['item_id']} · {item.get('sku_name', '')} · "
            f"{item.get('action_label', '')}"
        )
        lines.append("")
        lines.append(f"- 处置建议：{finding['recommendation']}")
        lines.append(f"- 口径值：{finding['value_text']}")
        lines.append(f"- 执行步骤：{finding['execution']}")
        lines.append(f"- 边界说明：{finding['note']}")
        lines.append(f"- 台账原文：`{finding['evidence']}`")
        lines.append("")
    lines.append("### 6.0 证据构成解释")
    lines.append("")
    for part in output["composition"]:
        lines.append(f"- **{part['label']}（{part['score_text']}）**：{part['explanation']}")
    lines.append("")

    lines.append("## 7. 风险提示与门禁")
    lines.append("")
    lines.append("自检：")
    for item in output["checks"]:
        lines.append(f"- {item}")
    lines.append("")
    lines.append("风险：")
    for item in output["risks"]:
        lines.append(f"- {item}")
    lines.append("")
    gate_lines = []
    for check in meta.get("checks", []):
        mark = "通过" if check["ok"] else "未通过"
        gate_lines.append(f"{check['id']} {mark}")
    lines.append("门禁：" + ("、".join(gate_lines) if gate_lines else "未记录") + "。")
    lines.append("")

    lines.append("## 8. 来源与摘要")
    lines.append("")
    lines.append(f"- 输入摘要：`{meta['input_sha256']}`")
    for source in meta["sources"]:
        version = source.get("version", "")
        lines.append(f"- 来源：{source['name']}（{version}）")
    lines.append(
        f"- 统计：SKU {counts['skus']} 个（呆滞 {counts['problem']} 个 / 健康 "
        f"{counts['healthy']} 个）/ 仓 {counts['warehouses']} 个 / 在库 {totals['qty']} 件"
    )
    lines.append(
        f"- 处置：清仓 {counts['clear']} 项 / 调拨 {counts['transfer']} 项 / "
        f"停采 {counts['stop']} 项 / 待确认 {counts['pending']} 项"
    )
    lines.append(
        f"- 得分：候选 {counts['items']} 条 / 优先执行 {counts['blocking']} 条 / "
        f"跟进 {counts['watch']} 条 / 总分 {_fmt(totals['score'])}"
    )
    lines.append("")
    lines.append(
        "> 本建议单只用于库存处置排期与执行分工，不构成报废销毁、责任认定或收入确认结论；"
        "样例数据为合成数据。"
    )
    return "\n".join(lines) + "\n"
