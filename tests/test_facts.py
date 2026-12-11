"""Facts tests: buckets, disposal decisions and composition."""
from __future__ import annotations

from typing import Any

import pytest

from inventory_aging.domain import spec
from inventory_aging.domain.facts import FactsError, build_facts


def by_sku(facts: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {sku["sku_id"]: sku for sku in facts["skus"]}


def test_counts_match_sample(facts: dict[str, Any]) -> None:
    counts = facts["counts"]
    assert counts["skus"] == 8
    assert counts["items"] == 7
    assert counts["healthy"] == 1
    assert counts["warehouses"] == 5
    assert counts["blocking"] == 4
    assert counts["watch"] == 3
    assert counts["clear"] == 2
    assert counts["transfer"] == 1
    assert counts["stop"] == 2
    assert counts["pending"] == 2
    assert counts["parts"] == 4
    assert counts["rules"] == 4


def test_totals_match_sample(facts: dict[str, Any]) -> None:
    totals = facts["totals"]
    assert totals["qty"] == 12780
    assert totals["inventory_value"] == 193480.0
    assert totals["problem_capital"] == 180680.0
    assert totals["blocking"] == 4
    assert abs(totals["score"] - 405.4597) < 0.001


def test_bucket_mapping() -> None:
    assert spec.AGING_BUCKETS[0][2] == "新鲜"
    assert spec.AGING_BUCKETS[-1][2] == "死滞"
    assert spec.AGING_BUCKETS[-1][0] >= 365


def test_disposal_actions_are_deterministic(facts: dict[str, Any]) -> None:
    skus = by_sku(facts)
    assert skus["SKU-1001"]["action"] == spec.ACT_CLEAR
    assert skus["SKU-1001"]["action_qty"] == 1200
    assert skus["SKU-1002"]["action"] == spec.ACT_CLEAR
    assert skus["SKU-1003"]["action"] == spec.ACT_TRANSFER
    assert skus["SKU-1003"]["action_qty"] == 220
    assert skus["SKU-1004"]["action"] == spec.ACT_STOP
    assert skus["SKU-1004"]["action_qty"] == 900
    assert skus["SKU-1005"]["action"] == spec.ACT_STOP
    assert skus["SKU-1005"]["action_qty"] == 140
    assert skus["SKU-1006"]["action"] == spec.ACT_PENDING
    assert skus["SKU-1007"]["action"] == spec.ACT_PENDING
    assert skus["SKU-1008"]["action"] == spec.ACT_KEEP


def test_quality_hold_beats_clear_rules(facts: dict[str, Any]) -> None:
    skus = by_sku(facts)
    assert skus["SKU-1006"]["quality_hold"] is True
    assert skus["SKU-1006"]["age_days"] >= 181
    assert skus["SKU-1006"]["action"] == spec.ACT_PENDING
    assert "质检冻结" in skus["SKU-1006"]["action_reason"]


def test_transfer_needs_absorption_and_gain(facts: dict[str, Any]) -> None:
    skus = by_sku(facts)
    assert skus["SKU-1003"]["action"] == spec.ACT_TRANSFER
    assert "净收益" in skus["SKU-1003"]["action_reason"]
    # SKU-1004 also has a transfer option, but the target warehouse cannot absorb 40%.
    assert skus["SKU-1004"]["action"] == spec.ACT_STOP
    assert "无可行调拨" in skus["SKU-1004"]["action_reason"]


def test_healthy_sku_is_not_in_plan(facts: dict[str, Any]) -> None:
    ids = {item["sku_id"] for item in facts["items"]}
    assert "SKU-1008" not in ids
    assert facts["counts"]["healthy"] == 1


def test_blocking_items_come_first_and_are_ordered(facts: dict[str, Any]) -> None:
    items = facts["items"]
    blocking = [item for item in items if item["blocking"]]
    assert [item["item_id"] for item in blocking] == facts["blocking_ids"]
    assert [item["item_id"] for item in items[: len(blocking)]] == facts["blocking_ids"]
    scores = [item["score"] for item in blocking]
    assert scores == sorted(scores, reverse=True)


def test_composition_parts_sum_to_total(facts: dict[str, Any]) -> None:
    total = sum(part["amount"] for part in facts["composition"])
    assert abs(total - facts["totals"]["score"]) < 0.01
    assert [part["part_key"] for part in facts["composition"]] == list(spec.PART_ORDER)
    assert all(part["amount"] > 0 for part in facts["composition"])


def test_evidence_is_traceable_and_bounded(facts: dict[str, Any]) -> None:
    low, high = spec.LIMITS["evidence"]
    for item in facts["items"]:
        assert low <= len(item["evidence"]) <= high
        assert item["evidence"] in facts["trace_text"]


def test_item_ids_follow_action_prefixes(facts: dict[str, Any]) -> None:
    for item in facts["items"]:
        assert item["item_id"].startswith(spec.ACTION_PREFIX[item["action_code"]])
    assert facts["item_ids"][0] == "CL-01"
    assert facts["blocking_ids"] == ["CL-01", "CL-02", "PD-01", "PD-02"]


def test_unknown_warehouse_is_rejected(case: dict[str, Any]) -> None:
    case["facts"]["skus"][0]["warehouse_id"] = "WH-NOWHERE"
    with pytest.raises(FactsError) as excinfo:
        build_facts(case)
    assert "unknown warehouse_id" in str(excinfo.value)


def test_duplicate_sku_is_rejected(case: dict[str, Any]) -> None:
    case["facts"]["skus"][1]["sku_id"] = case["facts"]["skus"][0]["sku_id"]
    with pytest.raises(FactsError) as excinfo:
        build_facts(case)
    assert "duplicate sku_id" in str(excinfo.value)


def test_transfer_to_same_warehouse_is_rejected(case: dict[str, Any]) -> None:
    case["facts"]["transfer_options"][0]["to_warehouse_id"] = "WH-WH"
    with pytest.raises(FactsError) as excinfo:
        build_facts(case)
    assert "must differ" in str(excinfo.value)


def test_missing_skus_is_rejected(case: dict[str, Any]) -> None:
    case["facts"]["skus"] = []
    with pytest.raises(FactsError) as excinfo:
        build_facts(case)
    assert "skus" in str(excinfo.value)
