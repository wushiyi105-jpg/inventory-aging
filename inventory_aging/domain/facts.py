"""Deterministic aging buckets, demand coverage and disposal decisions."""
from __future__ import annotations

import math
import re
from typing import Any

from inventory_aging.domain import spec


class FactsError(ValueError):
    """Raised when inventory facts cannot be turned into a disposal plan."""


def _num(value: Any, field: str, *, minimum: float | None = None) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise FactsError(f"{field} must be a number")
    number = float(value)
    if minimum is not None and number < minimum:
        raise FactsError(f"{field} must be >= {minimum}")
    return number


def _int(value: Any, field: str, *, minimum: int = 0) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise FactsError(f"{field} must be an integer")
    if value < minimum:
        raise FactsError(f"{field} must be >= {minimum}")
    return value


def _flag(raw: dict[str, Any], key: str) -> bool:
    value = raw.get(key, False)
    if not isinstance(value, bool):
        raise FactsError(f"{key} must be a boolean")
    return value


def _text(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise FactsError(f"{field} must be a non-empty string")
    return value.strip()


def _obj(value: Any, field: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise FactsError(f"{field} must be an object")
    return value


def _pick(source: dict[str, Any], key: str, field: str) -> Any:
    if key not in source:
        raise FactsError(f"missing field: {field}.{key}")
    return source[key]


def _list(value: Any, field: str, *, minimum: int = 1) -> list[Any]:
    if not isinstance(value, list) or len(value) < minimum:
        raise FactsError(f"{field} must list at least {minimum} entries")
    return value


def _pct(value: float, digits: int = 1) -> str:
    return f"{value * 100:.{digits}f}%"


def _fmt(value: float) -> str:
    return f"{value:.2f}"


def _bucket(age_days: int) -> tuple[float, str]:
    for limit, factor, label in spec.AGING_BUCKETS:
        if age_days <= limit:
            return factor, label
    return 1.0, "死滞"


def _warehouse(raw: Any, index: int) -> dict[str, Any]:
    warehouse = _obj(raw, f"warehouses[{index}]")
    capacity = _num(
        _pick(warehouse, "capacity_used", "warehouse"), "warehouse.capacity_used", minimum=0
    )
    if capacity > 1.5:
        raise FactsError("warehouse.capacity_used must be <= 1.5")
    return {
        "warehouse_id": _text(_pick(warehouse, "warehouse_id", "warehouse"), "warehouse_id"),
        "name": _text(_pick(warehouse, "name", "warehouse"), "warehouse.name"),
        "capacity_used": capacity,
    }


def _sku(raw: Any, index: int, warehouses: dict[str, dict[str, Any]]) -> dict[str, Any]:
    sku = _obj(raw, f"skus[{index}]")
    warehouse_id = _text(_pick(sku, "warehouse_id", "sku"), "sku.warehouse_id")
    if warehouse_id not in warehouses:
        raise FactsError(f"unknown warehouse_id: {warehouse_id}")
    on_hand = _int(_pick(sku, "on_hand", "sku"), "sku.on_hand", minimum=0)
    unit_cost = _num(_pick(sku, "unit_cost", "sku"), "sku.unit_cost", minimum=0)
    age_days = _int(_pick(sku, "age_days", "sku"), "sku.age_days", minimum=0)
    demand = _int(_pick(sku, "monthly_demand", "sku"), "sku.monthly_demand", minimum=0)
    shelf_life = _int(_pick(sku, "shelf_life_days", "sku"), "sku.shelf_life_days", minimum=1)
    months = on_hand / demand if demand > 0 else 24.0
    return {
        "sku_id": _text(_pick(sku, "sku_id", "sku"), "sku.sku_id"),
        "name": _text(_pick(sku, "name", "sku"), "sku.name"),
        "category": _text(_pick(sku, "category", "sku"), "sku.category"),
        "warehouse_id": warehouse_id,
        "on_hand": on_hand,
        "unit_cost": unit_cost,
        "age_days": age_days,
        "monthly_demand": demand,
        "shelf_life_days": shelf_life,
        "remaining_shelf_life": shelf_life - age_days,
        "months": months,
        "capital": on_hand * unit_cost,
        "min_stock": _int(sku.get("min_stock", 0), "sku.min_stock", minimum=0),
        "quality_hold": _flag(sku, "quality_hold"),
        "custom_only": _flag(sku, "custom_only"),
        "seasonal_closed": _flag(sku, "seasonal_closed"),
    }


def _transfer(raw: Any, index: int, skus: dict[str, dict[str, Any]],
              warehouses: dict[str, dict[str, Any]]) -> dict[str, Any]:
    option = _obj(raw, f"transfer_options[{index}]")
    sku_id = _text(_pick(option, "sku_id", "transfer"), "transfer.sku_id")
    if sku_id not in skus:
        raise FactsError(f"unknown transfer sku_id: {sku_id}")
    to_warehouse = _text(
        _pick(option, "to_warehouse_id", "transfer"), "transfer.to_warehouse_id"
    )
    if to_warehouse not in warehouses:
        raise FactsError(f"unknown transfer to_warehouse_id: {to_warehouse}")
    if to_warehouse == skus[sku_id]["warehouse_id"]:
        raise FactsError("transfer target must differ from the source warehouse")
    return {
        "sku_id": sku_id,
        "to_warehouse_id": to_warehouse,
        "monthly_demand": _int(
            _pick(option, "monthly_demand", "transfer"), "transfer.monthly_demand", minimum=1
        ),
        "unit_transfer_cost": _num(
            _pick(option, "unit_transfer_cost", "transfer"), "transfer.unit_transfer_cost",
            minimum=0,
        ),
        "accepts_within_days": _int(
            _pick(option, "accepts_within_days", "transfer"),
            "transfer.accepts_within_days",
            minimum=1,
        ),
    }


def _best_transfer(sku: dict[str, Any], options: list[dict[str, Any]]) -> dict[str, Any] | None:
    surplus = sku["on_hand"] - sku["monthly_demand"] * spec.TARGET_MONTHS
    if surplus <= 0:
        return None
    best: dict[str, Any] | None = None
    for option in options:
        absorb = option["monthly_demand"] * 3
        if absorb < spec.TRANSFER_DEMAND_RATIO * surplus:
            continue
        qty = int(min(surplus, absorb))
        if qty <= 0:
            continue
        unit_gain = sku["unit_cost"] * spec.TRANSFER_SAVING_RATE - option["unit_transfer_cost"]
        net = qty * unit_gain
        if net <= 0:
            continue
        if best is None or net > best["net_gain"]:
            best = {
                "to_warehouse_id": option["to_warehouse_id"],
                "qty": qty,
                "net_gain": net,
                "absorb": absorb,
                "unit_transfer_cost": option["unit_transfer_cost"],
                "accepts_within_days": option["accepts_within_days"],
            }
    return best


def _decide(
    sku: dict[str, Any], options: list[dict[str, Any]]
) -> tuple[str, int, str, dict[str, Any] | None]:
    if sku["quality_hold"]:
        return spec.ACT_PENDING, sku["on_hand"], "质检冻结，需质量负责人判定", None
    if sku["custom_only"]:
        return spec.ACT_PENDING, sku["on_hand"], "定制专用件，需业务确认替代渠道", None
    if sku["remaining_shelf_life"] < 0:
        return spec.ACT_PENDING, sku["on_hand"], "已过保质期，需质量判定后处置", None
    if (
        sku["remaining_shelf_life"] <= spec.CLEAR_SHELF_LIFE_DAYS
        or sku["age_days"] >= spec.CLEAR_AGE_DAYS
        or sku["months"] >= spec.CLEAR_MONTHS
    ):
        return spec.ACT_CLEAR, sku["on_hand"], "触碰保质、库龄或覆盖上限，直接清仓", None
    if sku["months"] > spec.STOP_MONTHS or (
        sku["age_days"] >= 181 and sku["months"] > spec.TARGET_MONTHS
    ):
        transfer = _best_transfer(sku, options)
        if transfer is not None:
            reason = (
                f"目标仓 {transfer['to_warehouse_id']} 可吸收 {transfer['qty']} 件，"
                f"净收益 {_fmt(transfer['net_gain'])} 元"
            )
            return spec.ACT_TRANSFER, transfer["qty"], reason, transfer
        stop_qty = math.ceil(sku["on_hand"] - sku["monthly_demand"] * spec.TARGET_MONTHS)
        if stop_qty <= 0:
            return spec.ACT_KEEP, 0, "覆盖与库龄均在阈值内", None
        return spec.ACT_STOP, stop_qty, "超出目标周转且无可行调拨，停采消化", None
    return spec.ACT_KEEP, 0, "覆盖与库龄均在阈值内", None


def _ledger(sku: dict[str, Any]) -> str:
    return (
        f"{sku['sku_id']} {sku['name']}：在库 {sku['on_hand']} 件，库龄 {sku['age_days']} 天，"
        f"月需求 {sku['monthly_demand']} 件，覆盖 {_fmt(sku['months'])} 个月"
    )


def _constraint_score(sku: dict[str, Any], warehouse: dict[str, Any]) -> float:
    flags = {
        "quality_hold": sku["quality_hold"],
        "custom_only": sku["custom_only"],
        "near_expiry": 0 <= sku["remaining_shelf_life"] <= 90,
        "seasonal_closed": sku["seasonal_closed"],
        "capacity_pressure": warehouse["capacity_used"] >= spec.CAPACITY_PRESSURE,
    }
    total = sum(spec.CONSTRAINT_WEIGHT[key] for key, on in flags.items() if on)
    return min(1.0, total)


def build_facts(case: dict[str, Any]) -> dict[str, Any]:
    facts = _obj(_pick(case, "facts", "facts"), "facts")
    company = _obj(_pick(facts, "company", "facts"), "company")
    policy = _obj(_pick(facts, "policy", "facts"), "policy")
    as_of = _text(_pick(facts, "as_of", "facts"), "facts.as_of")
    synthetic = bool(facts.get("synthetic", False))
    company_name = _text(_pick(company, "name", "company"), "company.name")
    network = _text(_pick(company, "network", "company"), "company.network")
    focus = _text(_pick(company, "focus", "company"), "company.focus")
    policy_version = _text(_pick(policy, "version", "policy"), "policy.version")
    window = _text(_pick(policy, "window", "policy"), "policy.window")

    raw_warehouses = _list(_pick(facts, "warehouses", "facts"), "facts.warehouses", minimum=2)
    warehouses: dict[str, dict[str, Any]] = {}
    wh_order: list[str] = []
    for index, item in enumerate(raw_warehouses):
        warehouse = _warehouse(item, index)
        if warehouse["warehouse_id"] in warehouses:
            raise FactsError(f"duplicate warehouse_id: {warehouse['warehouse_id']}")
        warehouses[warehouse["warehouse_id"]] = {**warehouse, "skus": []}
        wh_order.append(warehouse["warehouse_id"])

    raw_skus = _list(_pick(facts, "skus", "facts"), "facts.skus", minimum=3)
    skus: dict[str, dict[str, Any]] = {}
    sku_order: list[str] = []
    for index, item in enumerate(raw_skus):
        sku = _sku(item, index, warehouses)
        if sku["sku_id"] in skus:
            raise FactsError(f"duplicate sku_id: {sku['sku_id']}")
        skus[sku["sku_id"]] = sku
        sku_order.append(sku["sku_id"])
        warehouses[sku["warehouse_id"]]["skus"].append(sku["sku_id"])

    raw_transfers = facts.get("transfer_options") or []
    options: dict[str, list[dict[str, Any]]] = {sku_id: [] for sku_id in sku_order}
    for index, item in enumerate(
        _list(raw_transfers, "facts.transfer_options", minimum=0)
    ):
        option = _transfer(item, index, skus, warehouses)
        options[option["sku_id"]].append(option)

    inventory_value = sum(sku["capital"] for sku in skus.values()) or 1.0
    total_qty = sum(sku["on_hand"] for sku in skus.values())

    decided: list[dict[str, Any]] = []
    for sku_id in sku_order:
        sku = skus[sku_id]
        warehouse = warehouses[sku["warehouse_id"]]
        action, qty, reason, transfer = _decide(sku, options[sku_id])
        sku["action"] = action
        sku["action_label"] = spec.ACTION_LABELS[action]
        sku["action_qty"] = qty
        sku["action_reason"] = reason
        sku["transfer"] = transfer
        sku["warehouse_name"] = warehouse["name"]
        sku["capacity_used"] = warehouse["capacity_used"]
        sku["bucket_factor"], sku["bucket_label"] = _bucket(sku["age_days"])
        sku["constraint_score"] = _constraint_score(sku, warehouse)
        sku["constraint_parts"] = {
            key: spec.CONSTRAINT_WEIGHT[key]
            for key in spec.CONSTRAINT_WEIGHT
            if (
                (key == "quality_hold" and sku["quality_hold"])
                or (key == "custom_only" and sku["custom_only"])
                or (
                    key == "near_expiry"
                    and 0 <= sku["remaining_shelf_life"] <= 90
                )
                or (key == "seasonal_closed" and sku["seasonal_closed"])
                or (
                    key == "capacity_pressure"
                    and warehouse["capacity_used"] >= spec.CAPACITY_PRESSURE
                )
            )
        }
        if action == spec.ACT_KEEP:
            continue
        age_part = spec.PART_MAX[spec.PART_AGE] * sku["bucket_factor"]
        value_part = spec.PART_MAX[spec.PART_VALUE] * sku["capital"] / inventory_value
        cover_gap = max(0.0, sku["months"] - spec.TARGET_MONTHS)
        cover_part = spec.PART_MAX[spec.PART_COVER] * min(1.0, cover_gap / 12.0)
        constraint_part = spec.PART_MAX[spec.PART_CONSTRAINT] * sku["constraint_score"]
        score = age_part + value_part + cover_part + constraint_part
        if score < spec.CANDIDATE_MIN_SCORE:
            sku["action"] = spec.ACT_KEEP
            sku["action_label"] = spec.ACTION_LABELS[spec.ACT_KEEP]
            continue
        decided.append(
            {
                "sku_id": sku_id,
                "action": action,
                "action_label": sku["action_label"],
                "score": score,
                "parts": {
                    spec.PART_AGE: age_part,
                    spec.PART_VALUE: value_part,
                    spec.PART_COVER: cover_part,
                    spec.PART_CONSTRAINT: constraint_part,
                },
            }
        )

    if not decided:
        raise FactsError("no SKU passes the disposal evidence threshold")

    total_score = sum(item["score"] for item in decided) or 1.0
    for candidate in decided:
        sku = skus[candidate["sku_id"]]
        candidate["blocking"] = candidate["score"] >= spec.BLOCK_SCORE or (
            candidate["action"] == spec.ACT_CLEAR
            and 0 <= sku["remaining_shelf_life"] <= spec.CRITICAL_SHELF_LIFE_DAYS
        )

    decided.sort(
        key=lambda item: (
            0 if item["blocking"] else 1,
            -item["score"],
            wh_order.index(skus[item["sku_id"]]["warehouse_id"]),
            sku_order.index(item["sku_id"]),
        )
    )
    counters = {action: 0 for action in spec.ACTIONS}
    items: list[dict[str, Any]] = []
    for candidate in decided:
        sku = skus[candidate["sku_id"]]
        action = candidate["action"]
        counters[action] += 1
        item_id = f"{spec.ACTION_PREFIX[action]}-{counters[action]:02d}"
        score = candidate["score"]
        score_text = f"{_fmt(score)}/100 分"
        share_text = _pct(score / total_score)
        signal_text = (
            f"库龄 {sku['age_days']} 天、覆盖 {_fmt(sku['months'])} 个月、"
            f"剩余保质 {sku['remaining_shelf_life']} 天"
        )
        metric_text = (
            f"在库 {sku['on_hand']} 件 / 月需求 {sku['monthly_demand']} 件 / "
            f"覆盖 {_fmt(sku['months'])} 个月"
        )
        value_text = (
            f"处置{sku['action_label']} {sku['action_qty']} 件，账面 "
            f"{_fmt(sku['action_qty'] * sku['unit_cost'])} 元，得分 {score_text}"
        )
        if not spec.LIMITS["value_text"][0] <= len(value_text) <= spec.LIMITS["value_text"][1]:
            raise FactsError(f"{item_id} value_text length {len(value_text)} out of limits")
        evidence = _ledger(sku)
        if not spec.LIMITS["evidence"][0] <= len(evidence) <= spec.LIMITS["evidence"][1]:
            raise FactsError(f"{item_id} evidence length {len(evidence)} out of limits")
        items.append(
            {
                "item_id": item_id,
                "sku_id": sku["sku_id"],
                "sku_name": sku["name"],
                "category": sku["category"],
                "warehouse_id": sku["warehouse_id"],
                "warehouse_name": sku["warehouse_name"],
                "action": action,
                "action_code": action,
                "action_label": sku["action_label"],
                "action_hint": spec.ACTION_HINTS[action],
                "action_qty": sku["action_qty"],
                "action_reason": sku["action_reason"],
                "blocking": candidate["blocking"],
                "score": score,
                "score_text": score_text,
                "share": score / total_score,
                "share_text": share_text,
                "signal_text": signal_text,
                "metric_text": metric_text,
                "value_text": value_text,
                "evidence": evidence,
                "anchors": [score_text, share_text, signal_text],
                "parts": candidate["parts"],
                "numbers": {
                    "score": score,
                    "share": score / total_score,
                    "qty": float(sku["on_hand"]),
                    "action_qty": float(sku["action_qty"]),
                    "capital": sku["capital"],
                    "months": sku["months"],
                    "age": float(sku["age_days"]),
                },
            }
        )

    blocking_ids = [item["item_id"] for item in items if item["blocking"]]
    blocking = len(blocking_ids)

    parts: list[dict[str, Any]] = []
    for part_key in spec.PART_ORDER:
        amount = sum(item["parts"][part_key] for item in items)
        parts.append(
            {
                "part_key": part_key,
                "label": spec.PART_LABELS[part_key],
                "amount": amount,
                "score_text": f"{_fmt(amount)} 分",
                "share": amount / total_score,
                "share_text": _pct(amount / total_score),
                "formula": f"四维证据上限 {spec.PART_MAX[part_key]:.0f} 分",
            }
        )
    part_sum = sum(part["amount"] for part in parts)
    if abs(part_sum - sum(item["score"] for item in items)) > 0.01:
        raise FactsError("composition parts do not add up to the disposal total")

    problem_capital = sum(skus[item["sku_id"]]["on_hand"] * skus[item["sku_id"]]["unit_cost"]
                          for item in items)
    clear_count = sum(1 for item in items if item["action"] == spec.ACT_CLEAR)
    transfer_count = sum(1 for item in items if item["action"] == spec.ACT_TRANSFER)
    stop_count = sum(1 for item in items if item["action"] == spec.ACT_STOP)
    pending_count = sum(1 for item in items if item["action"] == spec.ACT_PENDING)
    warehouse_count = len({item["warehouse_id"] for item in items})
    distribution = f"{blocking} 条优先、{len(items) - blocking} 条跟进"
    verdict = (
        f"优先执行 {blocking} 条处置（含临近保质清仓项），"
        f"其余 {len(items) - blocking} 条列入跟进"
    )

    trace_parts = [
        f"{company_name} {network} 品类 {focus} 库存处置口径 {policy_version} "
        f"窗口 {window} 截止 {as_of} 仓 {len(warehouses)} 个 SKU {len(skus)} 个",
        f"库存账面合计 {_fmt(inventory_value)} 元，在库合计 {total_qty} 件，"
        f"呆滞 SKU {len(items)} 个，占用 {_fmt(problem_capital)} 元",
    ]
    for sku_id in sku_order:
        sku = skus[sku_id]
        trace_parts.append(_ledger(sku))
        trace_parts.append(
            f"{sku['sku_id']} 账面 {_fmt(sku['capital'])} 元，库龄桶 {sku['bucket_label']}，"
            f"动作依据 {sku['action_reason']}"
        )
    for sku_id in sku_order:
        for option in options[sku_id]:
            trace_parts.append(
                f"{sku_id} 可调拨至 {option['to_warehouse_id']}，目标月需求 "
                f"{option['monthly_demand']} 件，"
                f"单件调拨成本 {_fmt(option['unit_transfer_cost'])} 元，"
                f"{option['accepts_within_days']} 天内可接收"
            )
    for rule in spec.RULES:
        trace_parts.append(f"{rule['code']} {rule['text']}")
    trace_text = "\n".join(trace_parts)

    counts = {
        "skus": len(skus),
        "problem": len(items),
        "items": len(items),
        "healthy": len(skus) - len(items),
        "warehouses": len(warehouses),
        "blocking": blocking,
        "watch": len(items) - blocking,
        "clear": clear_count,
        "transfer": transfer_count,
        "stop": stop_count,
        "pending": pending_count,
        "parts": len(parts),
        "rules": len(spec.RULES),
    }

    anchors = {
        "aged_text": f"呆滞 SKU {len(items)} 个",
        "value_text": f"占用资金 {_fmt(problem_capital)} 元",
        "share_text": f"占库存账面 {_pct(problem_capital / inventory_value)}",
        "warehouse_text": f"涉及 {warehouse_count} 个仓",
        "clear_text": f"清仓 {clear_count} 项",
        "items_text": f"候选处置 {len(items)} 条",
        "blocking_text": f"优先执行 {blocking} 条",
        "distribution_text": distribution,
        "policy_version": policy_version,
        "window": window,
        "verdict": verdict,
    }

    warehouse_rows = []
    for warehouse_id in wh_order:
        warehouse = warehouses[warehouse_id]
        owned = [skus[sku_id] for sku_id in warehouse["skus"]]
        warehouse_rows.append(
            {
                "warehouse_id": warehouse_id,
                "name": warehouse["name"],
                "capacity_used": warehouse["capacity_used"],
                "sku_count": len(owned),
                "on_hand": sum(sku["on_hand"] for sku in owned),
                "capital": sum(sku["capital"] for sku in owned),
                "problem": sum(
                    1 for sku in owned if sku["action"] != spec.ACT_KEEP
                ),
            }
        )

    busy = {
        "as_of": as_of,
        "synthetic": synthetic,
        "company": {"name": company_name, "network": network, "focus": focus},
        "policy": {"version": policy_version, "window": window},
        "warehouses": warehouse_rows,
        "skus": [
            {
                key: value
                for key, value in skus[sku_id].items()
                if key
                in {
                    "sku_id",
                    "name",
                    "category",
                    "warehouse_id",
                    "warehouse_name",
                    "on_hand",
                    "unit_cost",
                    "age_days",
                    "monthly_demand",
                    "shelf_life_days",
                    "remaining_shelf_life",
                    "months",
                    "capital",
                    "bucket_label",
                    "action",
                    "action_label",
                    "action_qty",
                    "action_reason",
                }
            }
            for sku_id in sku_order
        ],
        "transfers": [
            {"sku_id": sku_id, **option}
            for sku_id in sku_order
            for option in options[sku_id]
        ],
        "items": items,
        "item_ids": [item["item_id"] for item in items],
        "blocking_ids": blocking_ids,
        "composition": parts,
        "totals": {
            "skus": len(skus),
            "qty": total_qty,
            "inventory_value": inventory_value,
            "problem_capital": problem_capital,
            "score": sum(item["score"] for item in items),
            "items": len(items),
            "blocking": blocking,
            "clear_qty": sum(
                item["action_qty"] for item in items if item["action"] == spec.ACT_CLEAR
            ),
        },
        "anchors": anchors,
        "counts": counts,
        "verdict": verdict,
        "trace_text": trace_text,
    }

    numbers: set[float] = set()
    _collect_numbers(busy, numbers)
    busy["allowed_numbers"] = sorted(numbers)
    return busy


def _collect_numbers(value: Any, out: set[float]) -> None:
    if isinstance(value, bool) or value is None:
        return
    if isinstance(value, (int, float)):
        out.add(round(float(value), 4))
        return
    if isinstance(value, str):
        for token in re.findall(r"\d+(?:\.\d+)?", value):
            out.add(round(float(token), 4))
        return
    if isinstance(value, dict):
        for item in value.values():
            _collect_numbers(item, out)
        return
    if isinstance(value, (list, tuple)):
        for item in value:
            _collect_numbers(item, out)


__all__ = ["FactsError", "build_facts"]
