"""Trust-boundary hardening tests for inventory-aging."""
from __future__ import annotations

import copy
import json

import pytest
from typer.testing import CliRunner

from inventory_aging.domain.agent import run_agent_report
from inventory_aging.domain.engine import (
    ConfirmedVersionError,
    EditsRejected,
    TamperError,
    apply_edits,
    confirm_report,
    run_report,
)
from inventory_aging.domain.facts import build_facts
from inventory_aging.domain.store import PlanStore
from inventory_aging.iface.cli import app as cli_app
from tests.fixture_model import build_output

runner = CliRunner()


def _base_record(config, case, tmp_path):
    build_output(build_facts(case))
    record, gate = run_report(case, config=config, store=PlanStore(tmp_path / "base.sqlite3"))
    assert gate["passed"] is True
    return record


def _agent_steps(facts, output):
    warehouse_id = facts["warehouses"][0]["warehouse_id"]
    return iter(
        [
            {
                "action": "tool",
                "tool": "item_detail",
                "args": {"item_id": "NOPE"},
                "reason": "失败恢复",
            },
            {"action": "tool", "tool": "inventory_overview", "args": {}, "reason": "总览"},
            {
                "action": "tool",
                "tool": "warehouse_detail",
                "args": {"warehouse_id": warehouse_id},
                "reason": "仓库",
            },
            {"action": "final", "output": output, "reason": "成稿"},
        ]
    )


def _agent_record(case, tmp_path):
    facts = build_facts(case)
    output = build_output(facts)
    store = PlanStore(tmp_path / "agent.sqlite3")
    steps = _agent_steps(facts, output)
    record = run_agent_report(
        case,
        decide=lambda state, trace: next(steps),
        store=store,
    )
    return record, store


def test_confirm_rebuilds_full_facts_and_case(config, case, tmp_path):
    record = _base_record(config, case, tmp_path)
    store = PlanStore(tmp_path / "base.sqlite3")
    row = store.get(record["report_id"])
    row["facts"] = copy.deepcopy(row["facts"])
    row["facts"]["counts"]["items"] = 999
    store.save(row)
    with pytest.raises(TamperError):
        confirm_report(record["report_id"], store)


def test_confirm_rejects_payload_changed_without_markdown(config, case, tmp_path):
    record = _base_record(config, case, tmp_path)
    store = PlanStore(tmp_path / "base.sqlite3")
    row = store.get(record["report_id"])
    row["payload"]["summary"] = row["payload"]["summary"] + " 额外"
    store.save(row)
    with pytest.raises(TamperError):
        confirm_report(record["report_id"], store)


def test_confirm_rejects_agent_final_output_tamper(case, tmp_path):
    record, store = _agent_record(case, tmp_path)
    row = store.get(record["report_id"])
    row["plan"]["trace"][-1]["output"]["summary"] += " 篡改"
    store.save(row)
    with pytest.raises(TamperError):
        confirm_report(record["report_id"], store)


def test_confirm_rejects_missing_agent_plan(case, tmp_path):
    record, store = _agent_record(case, tmp_path)
    row = store.get(record["report_id"])
    row["plan"] = None
    store.save(row)
    with pytest.raises(TamperError):
        confirm_report(record["report_id"], store)


def test_base_record_has_no_agent_plan(config, case, tmp_path):
    record = _base_record(config, case, tmp_path)
    store = PlanStore(tmp_path / "base.sqlite3")
    row = store.get(record["report_id"])
    assert row["stage"] == "base"
    assert row["plan"] is None
    assert "agent_plan" not in row["marks"]
    assert confirm_report(record["report_id"], store)["status"] == "confirmed"


def test_legal_edit_preserves_plan_and_provenance(case, tmp_path):
    record, store = _agent_record(case, tmp_path)
    original = store.get(record["report_id"])
    new_summary = original["payload"]["summary"] + "复核后仍按上述事实与来源。"
    edited = apply_edits(record["report_id"], {"summary": new_summary}, store=store)
    assert edited["version"] == 2
    assert edited["edited"] is True
    assert edited["plan"] == original["plan"]
    assert edited["original_output"] == original["original_output"]
    assert edited["edit_log"][0]["before"]["summary"] == original["payload"]["summary"]
    assert edited["edit_log"][0]["after"]["summary"] == new_summary
    assert confirm_report(edited["report_id"], store)["status"] == "confirmed"


def test_confirmed_record_cannot_be_edited(case, tmp_path):
    record, store = _agent_record(case, tmp_path)
    confirmed = confirm_report(record["report_id"], store)
    with pytest.raises(ConfirmedVersionError):
        apply_edits(confirmed["report_id"], {"summary": confirmed["payload"]["summary"]}, store)


def test_unknown_edit_key_is_rejected(case, tmp_path):
    record, store = _agent_record(case, tmp_path)
    with pytest.raises(EditsRejected):
        apply_edits(record["report_id"], {"magic": 1}, store=store)


def test_web_and_cli_confirm_share_full_verifier(config, case, client, tmp_path, monkeypatch):
    record = _base_record(config, case, tmp_path)
    db = tmp_path / "base.sqlite3"
    monkeypatch.setenv("INVENTORY_AGING_DB", str(db))
    store = PlanStore(db)
    row = store.get(record["report_id"])
    row["markdown"] = row["markdown"] + " 篡改"
    store.save(row)
    response = client.post(f"/reports/{record['report_id']}/confirm")
    assert response.status_code == 409
    result = runner.invoke(cli_app, ["confirm", "-r", record["report_id"]])
    assert result.exit_code == 4


def test_web_and_cli_agent_confirm_share_full_verifier(case, client, tmp_path, monkeypatch):
    record, store = _agent_record(case, tmp_path)
    db = tmp_path / "agent.sqlite3"
    monkeypatch.setenv("INVENTORY_AGING_DB", str(db))
    row = store.get(record["report_id"])
    row["markdown"] = row["markdown"] + " 篡改"
    store.save(row)
    response = client.post(f"/agent/{record['report_id']}/confirm")
    assert response.status_code == 409
    result = runner.invoke(cli_app, ["agent-confirm", "-r", record["report_id"]])
    assert result.exit_code == 4


def test_edit_log_is_replayed(case, tmp_path):
    record, store = _agent_record(case, tmp_path)
    edited = apply_edits(
        record["report_id"],
        {"summary": record["payload"]["summary"] + "复核后仍按上述事实与来源。"},
        store=store,
    )
    row = store.get(edited["report_id"])
    row["edit_log"][0]["after"]["summary"] = row["edit_log"][0]["before"]["summary"]
    store.save(row)
    with pytest.raises(TamperError):
        confirm_report(edited["report_id"], store)


def test_agent_plan_rejects_changed_tool_observation(case, tmp_path):
    record, store = _agent_record(case, tmp_path)
    row = store.get(record["report_id"])
    row["plan"]["trace"][1]["observation"]["totals"]["qty"] = 999
    row["marks"]["agent_plan"]["trace"][1]["observation"]["totals"]["qty"] = 999
    store.save(row)
    with pytest.raises(TamperError):
        confirm_report(record["report_id"], store)


def test_agent_plan_rejects_missing_final(case, tmp_path):
    record, store = _agent_record(case, tmp_path)
    row = store.get(record["report_id"])
    row["plan"]["trace"].pop()
    row["marks"]["agent_plan"]["trace"].pop()
    store.save(row)
    with pytest.raises(TamperError):
        confirm_report(record["report_id"], store)


def test_agent_confirm_is_idempotent(case, tmp_path):
    record, store = _agent_record(case, tmp_path)
    first = confirm_report(record["report_id"], store)
    second = confirm_report(record["report_id"], store)
    assert first["status"] == "confirmed"
    assert second["status"] == "confirmed"
    assert second["digests"] == first["digests"]
    assert second["plan"] == first["plan"]


def test_confirm_rejects_tampered_case_json(config, case, tmp_path):
    record = _base_record(config, case, tmp_path)
    store = PlanStore(tmp_path / "base.sqlite3")
    row = store.get(record["report_id"])
    row["case"]["title"] = "被篡改的标题"
    store.save(row)
    with pytest.raises(TamperError):
        confirm_report(record["report_id"], store)


def test_confirmed_payload_is_complete(config, case, tmp_path):
    record = _base_record(config, case, tmp_path)
    store = PlanStore(tmp_path / "base.sqlite3")
    confirmed = confirm_report(record["report_id"], store)
    payload = json.loads(json.dumps(confirmed, ensure_ascii=False))
    assert payload["case"]["case_id"] == case["case_id"]
    assert payload["draft"]["status"] == "model_pending"
    assert payload["original_output"] == payload["model_output"]
    assert payload["digests"]["input_sha256"] == payload["input_sha256"]
    assert payload["markdown"].startswith("# 库存处置建议单")


def test_confirm_is_idempotent(config, case, tmp_path):
    record = _base_record(config, case, tmp_path)
    store = PlanStore(tmp_path / "base.sqlite3")
    first = confirm_report(record["report_id"], store)
    second = confirm_report(record["report_id"], store)
    assert first["status"] == "confirmed"
    assert second["status"] == "confirmed"
    assert second["digests"] == first["digests"]
    assert second["report_id"] == first["report_id"]