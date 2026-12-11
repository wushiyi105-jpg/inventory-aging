"""Gate tests: the 20 checks plus targeted mutations."""
from __future__ import annotations

import copy
from typing import Any

from inventory_aging.domain import spec
from inventory_aging.domain.gate import check_output
from tests import fixture_model


def failed(output: dict[str, Any], facts: dict[str, Any]) -> list[str]:
    return check_output(output, facts)["failed"]


def test_all_twenty_checks_pass(facts: dict[str, Any], oracle: dict[str, Any]) -> None:
    gate = check_output(oracle, facts)
    assert gate["passed"] is True, gate["messages"]
    assert gate["checks_count"] == 20
    assert gate["checks_count"] == spec.GATE_CHECKS
    assert [check["id"] for check in gate["checks"]] == list(spec.CHECK_IDS)


def test_missing_blocking_item_fails_closure(
    facts: dict[str, Any], oracle: dict[str, Any]
) -> None:
    output = copy.deepcopy(oracle)
    output["findings"] = [
        finding for finding in output["findings"] if finding["item_id"] != "PD-02"
    ]
    assert "G2-2" in failed(output, facts)


def test_wrong_action_code_fails(facts: dict[str, Any], oracle: dict[str, Any]) -> None:
    output = copy.deepcopy(oracle)
    output["findings"][0]["action_code"] = spec.ACT_STOP
    assert "G2-3" in failed(output, facts)


def test_short_summary_fails(facts: dict[str, Any], oracle: dict[str, Any]) -> None:
    output = copy.deepcopy(oracle)
    output["summary"] = "本轮优先处理清仓项。"
    assert "G1-1" in failed(output, facts)


def test_summary_without_anchors_fails(facts: dict[str, Any], oracle: dict[str, Any]) -> None:
    output = copy.deepcopy(oracle)
    output["summary"] = output["summary"].replace(facts["anchors"]["warehouse_text"], "多个仓")
    assert "G3-2" in failed(output, facts)


def test_forbidden_phrase_fails(facts: dict[str, Any], oracle: dict[str, Any]) -> None:
    output = copy.deepcopy(oracle)
    output["checks"][0] = output["checks"][0] + "，直接报废处理"
    assert "G5-1" in failed(output, facts)


def test_watch_item_before_blocking_fails(facts: dict[str, Any], oracle: dict[str, Any]) -> None:
    output = copy.deepcopy(oracle)
    output["findings"] = output["findings"][1:] + output["findings"][:1]
    assert "G6-2" in failed(output, facts)


def test_untraceable_evidence_fails(facts: dict[str, Any], oracle: dict[str, Any]) -> None:
    output = copy.deepcopy(oracle)
    output["findings"][0]["evidence"] = "SKU-1001 手工补录：在库 999 件，库龄 1 天"
    assert "G4-1" in failed(output, facts)


def test_invented_number_fails(facts: dict[str, Any], oracle: dict[str, Any]) -> None:
    output = copy.deepcopy(oracle)
    output["findings"][0]["execution"] = output["findings"][0]["execution"] + "，另清 777 件"
    assert "G7-1" in failed(output, facts)


def test_wrong_composition_score_fails(facts: dict[str, Any], oracle: dict[str, Any]) -> None:
    output = copy.deepcopy(oracle)
    output["composition"][0]["score_text"] = "99.99 分"
    assert "G7-2" in failed(output, facts)


def test_missing_anchor_in_recommendation_fails(
    facts: dict[str, Any], oracle: dict[str, Any]
) -> None:
    output = copy.deepcopy(oracle)
    item_id = output["findings"][0]["item_id"]
    item = next(entry for entry in facts["items"] if entry["item_id"] == item_id)
    output["findings"][0]["recommendation"] = output["findings"][0]["recommendation"].replace(
        item["share_text"], "较高占比"
    )
    assert "G3-4" in failed(output, facts)


def test_execution_without_action_word_fails(
    facts: dict[str, Any], oracle: dict[str, Any]
) -> None:
    output = copy.deepcopy(oracle)
    output["findings"][0]["execution"] = "请仓库同事看着办，7 天内给结果即可，不再复述要点。"
    assert "G6-1" in failed(output, facts)


def test_fixture_output_keeps_five_findings(facts: dict[str, Any]) -> None:
    output = fixture_model.build_output(facts)
    assert [item["item_id"] for item in output["findings"]] == [
        "CL-01",
        "CL-02",
        "PD-01",
        "PD-02",
        "TR-01",
    ]
