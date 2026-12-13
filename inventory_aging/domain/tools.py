"""Read-only evidence tools for inventory-aging."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from typing import Any

TOOL_VERSION = "1.0"
TOOL_STEP_LIMIT = 5


class ToolError(ValueError):
    """Unknown tool, bad arguments or unavailable object."""


class ToolNotFoundError(ToolError):
    """The requested tool is not registered."""


class ToolArgumentError(ToolError):
    """Arguments do not match the tool contract."""


def _sha(value: Any) -> str:
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _str(args: dict[str, Any], key: str) -> str:
    value = args.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ToolArgumentError(f"argument {key} must be a non-empty string")
    return value.strip()


def _only(args: dict[str, Any], keys: tuple[str, ...]) -> None:
    extra = [key for key in args if key not in keys]
    if extra:
        raise ToolArgumentError(f"unexpected arguments: {sorted(extra)}")


class ToolRegistry:
    """Deterministic read-only view over the recomputed inventory evidence."""

    def __init__(self, facts: dict[str, Any], source_refs: list[dict[str, Any]]) -> None:
        self.facts = facts
        self.source_refs = source_refs
        self._warehouses = {row["warehouse_id"]: row for row in facts["warehouses"]}
        self._skus = {row["sku_id"]: row for row in facts["skus"]}
        self._items = {row["item_id"]: row for row in facts["items"]}
        self._parts = {row["part_key"]: row for row in facts["composition"]}
        self._tools: dict[str, tuple[str, Callable[[dict[str, Any]], dict[str, Any]]]] = {
            "inventory_overview": (
                "总览：仓库数、SKU 数、呆滞条数、占用资金、账面占比、清仓/调拨/停采/待确认计数",
                self._overview,
            ),
            "sku_detail": (
                "按 SKU 编号读取库龄、月需求、覆盖月数、剩余保质、资金占用、处置动作与依据",
                self._sku,
            ),
            "warehouse_detail": (
                "按仓库编号读取容量占用、SKU 数、在库件数、占用资金与呆滞条数",
                self._warehouse,
            ),
            "transfer_detail": (
                "按 SKU 编号读取全部调拨目标仓、目标月需求、单件成本与接收天数",
                self._transfer,
            ),
            "item_detail": (
                "按处置条目编号读取动作、数量、得分、占比、锚点、台账原文与四段证据构成",
                self._item,
            ),
            "composition_detail": ("按构成键读取四类证据得分、占比与算式", self._part),
            "source_lookup": ("按 S 序号读取来源名称与版本", self._source),
        }

    def describe(self) -> list[dict[str, Any]]:
        return [
            {"name": name, "description": desc} for name, (desc, _) in sorted(self._tools.items())
        ]

    def call(self, name: Any, args: Any) -> dict[str, Any]:
        if not isinstance(name, str) or name not in self._tools:
            raise ToolNotFoundError(f"unknown tool: {name!r}")
        if not isinstance(args, dict):
            raise ToolArgumentError("arguments must be an object")
        _, handler = self._tools[name]
        observation = handler(args)
        return {
            "tool": name,
            "args": args,
            "observation": observation,
            "observation_sha256": _sha(observation),
        }

    def _overview(self, args: dict[str, Any]) -> dict[str, Any]:
        _only(args, ())
        facts = self.facts
        return {
            "as_of": facts["as_of"],
            "company": dict(facts["company"]),
            "policy": dict(facts["policy"]),
            "counts": dict(facts["counts"]),
            "totals": dict(facts["totals"]),
            "verdict": facts["verdict"],
            "anchors": dict(facts["anchors"]),
            "item_ids": list(facts["item_ids"]),
            "blocking_ids": list(facts["blocking_ids"]),
        }

    def _row(
        self, mapping: dict[str, dict[str, Any]], args: dict[str, Any], key: str
    ) -> dict[str, Any]:
        value = _str(args, key)
        _only(args, (key,))
        row = mapping.get(value)
        if row is None:
            raise ToolArgumentError(f"unknown {key}: {value}")
        return dict(row)

    def _sku(self, args: dict[str, Any]) -> dict[str, Any]:
        row = self._row(self._skus, args, "sku_id")
        row["item_ids"] = [
            item["item_id"] for item in self._items.values() if item["sku_id"] == row["sku_id"]
        ]
        row["transfer_options"] = [
            option for option in self.facts["transfers"] if option["sku_id"] == row["sku_id"]
        ]
        return row

    def _warehouse(self, args: dict[str, Any]) -> dict[str, Any]:
        row = self._row(self._warehouses, args, "warehouse_id")
        row["sku_ids"] = [
            sku["sku_id"]
            for sku in self._skus.values()
            if sku["warehouse_id"] == row["warehouse_id"]
        ]
        row["item_ids"] = [
            item["item_id"]
            for item in self._items.values()
            if item["warehouse_id"] == row["warehouse_id"]
        ]
        return row

    def _transfer(self, args: dict[str, Any]) -> dict[str, Any]:
        sku_id = _str(args, "sku_id")
        _only(args, ("sku_id",))
        if sku_id not in self._skus:
            raise ToolArgumentError(f"unknown sku_id: {sku_id}")
        options = [
            dict(option) for option in self.facts["transfers"] if option["sku_id"] == sku_id
        ]
        return {"sku_id": sku_id, "options": options, "option_count": len(options)}

    def _item(self, args: dict[str, Any]) -> dict[str, Any]:
        return self._row(self._items, args, "item_id")

    def _part(self, args: dict[str, Any]) -> dict[str, Any]:
        return self._row(self._parts, args, "part_key")

    def _source(self, args: dict[str, Any]) -> dict[str, Any]:
        source_id = _str(args, "source_id")
        _only(args, ("source_id",))
        if not source_id.startswith("S") or not source_id[1:].isdigit():
            raise ToolArgumentError("source_id must look like S1")
        position = int(source_id[1:]) - 1
        if position < 0 or position >= len(self.source_refs):
            raise ToolArgumentError(f"unknown source: {source_id}")
        return {"source_id": source_id, **self.source_refs[position]}


__all__ = [
    "TOOL_STEP_LIMIT",
    "TOOL_VERSION",
    "ToolArgumentError",
    "ToolError",
    "ToolNotFoundError",
    "ToolRegistry",
]
