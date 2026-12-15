"""Stage C tests: read-only tools, tool-or-final plan, replay and pages."""

from __future__ import annotations

import json

import pytest

from inventory_aging.domain.agent import confirm_agent, run_agent_report
from inventory_aging.domain.engine import TamperError
from inventory_aging.domain.facts import build_facts
from inventory_aging.domain.plan import PlanError
from inventory_aging.domain.store import PlanStore
from inventory_aging.domain.tools import ToolArgumentError, ToolNotFoundError, ToolRegistry
from tests.fixture_model import build_output


def test_seven_tools_and_argument_errors(case: dict, facts: dict) -> None:
    registry = ToolRegistry(facts, case["sources"])
    assert len(registry.describe()) == 7
    overview = registry.call("inventory_overview", {})["observation"]
    assert overview["company"]["name"] == facts["company"]["name"]
    assert overview["totals"]["problem_capital"] == facts["totals"]["problem_capital"]
    warehouse = facts["warehouses"][0]
    detail = registry.call(
        "warehouse_detail", {"warehouse_id": warehouse["warehouse_id"]}
    )["observation"]
    assert detail["name"] == warehouse["name"] and detail["sku_ids"]
    sku = registry.call("sku_detail", {"sku_id": facts["skus"][0]["sku_id"]})["observation"]
    assert sku["bucket_label"] and sku["action_label"]
    transfer = registry.call(
        "transfer_detail", {"sku_id": facts["transfers"][0]["sku_id"]}
    )["observation"]
    assert transfer["option_count"] >= 1
    item = registry.call("item_detail", {"item_id": facts["item_ids"][0]})["observation"]
    assert item["action_code"] in {"CLEAR", "TRANSFER", "STOP", "PENDING"}
    part = registry.call(
        "composition_detail", {"part_key": facts["composition"][0]["part_key"]}
    )["observation"]
    assert part["score_text"]
    source = registry.call("source_lookup", {"source_id": "S1"})["observation"]
    assert source["version"]
    with pytest.raises(ToolNotFoundError):
        registry.call("missing", {})
    with pytest.raises(ToolArgumentError):
        registry.call("item_detail", {"item_id": "NOPE"})
    with pytest.raises(ToolArgumentError):
        registry.call("inventory_overview", {"x": 1})


def test_plan_requires_two_distinct_tools(case: dict, tmp_path) -> None:
    facts = build_facts(case)
    store = PlanStore(tmp_path / "plans.sqlite3")
    steps = iter(
        [
            {"action": "tool", "tool": "inventory_overview", "args": {}, "reason": "总览"},
            {"action": "final", "output": build_output(facts), "reason": "结论"},
        ]
    )
    with pytest.raises(PlanError):
        run_agent_report(case, decide=lambda state, trace: next(steps), store=store)


def test_agent_run_and_confirm_replay(case: dict, tmp_path) -> None:
    facts = build_facts(case)
    store = PlanStore(tmp_path / "plans.sqlite3")
    warehouse_id = facts["warehouses"][0]["warehouse_id"]
    steps = iter(
        [
            {"action": "tool", "tool": "inventory_overview", "args": {}, "reason": "总览"},
            {
                "action": "tool",
                "tool": "warehouse_detail",
                "args": {"warehouse_id": warehouse_id},
                "reason": "仓库",
            },
            {"action": "final", "output": build_output(facts), "reason": "结论"},
        ]
    )
    record = run_agent_report(case, decide=lambda state, trace: next(steps), store=store)
    assert record["status"] == "model_validated"
    assert record["agent_plan"]["summary"]["tools"] == ["inventory_overview", "warehouse_detail"]
    assert len(record["plan_sha256"]) == 64
    assert len(record["final_sha256"]) == 64
    assert confirm_agent(record["report_id"], store)["status"] == "confirmed"


def test_confirm_rejects_tampered_observation(case: dict, tmp_path) -> None:
    facts = build_facts(case)
    store = PlanStore(tmp_path / "plans.sqlite3")
    warehouse_id = facts["warehouses"][0]["warehouse_id"]
    steps = iter(
        [
            {"action": "tool", "tool": "inventory_overview", "args": {}, "reason": "总览"},
            {
                "action": "tool",
                "tool": "warehouse_detail",
                "args": {"warehouse_id": warehouse_id},
                "reason": "仓库",
            },
            {"action": "final", "output": build_output(facts), "reason": "结论"},
        ]
    )
    record = run_agent_report(case, decide=lambda state, trace: next(steps), store=store)
    plan = record["marks"]["agent_plan"]
    plan["trace"][1]["observation"]["name"] = "被篡改的仓库"
    store.save({**record, "marks": {**record["marks"], "agent_plan": plan}})
    with pytest.raises(TamperError):
        confirm_agent(record["report_id"], store)


def test_agent_http_and_pages(client, case: dict, facts: dict, served) -> None:
    warehouse_id = facts["warehouses"][0]["warehouse_id"]
    served.queue[:] = [
        json.dumps(
            {"action": "tool", "tool": "inventory_overview", "args": {}, "reason": "总览"},
            ensure_ascii=False,
        ),
        json.dumps(
            {
                "action": "tool",
                "tool": "warehouse_detail",
                "args": {"warehouse_id": warehouse_id},
                "reason": "仓库",
            },
            ensure_ascii=False,
        ),
        json.dumps(
            {"action": "final", "output": build_output(facts), "reason": "结论"},
            ensure_ascii=False,
        ),
    ]
    response = client.post("/agent/reports", json=case)
    assert response.status_code == 200
    body = response.json()
    assert body["steps"] == 3
    assert body["tools"] == ["inventory_overview", "warehouse_detail"]
    for path in ("/", "/workbench", "/intake", "/reports-page", "/agent", "/settings", "/about"):
        assert client.get(path).status_code == 200
    assert client.get(body["page"]).status_code == 200
    assert client.get("/static/app.css").status_code == 200


def test_agent_endpoint_maps_plan_error(client, case: dict, facts: dict, served) -> None:
    served.queue[:] = [
        json.dumps(
            {
                "action": "final",
                "output": build_output(facts),
                "reason": "跳步",
            },
            ensure_ascii=False,
        )
    ]
    response = client.post("/agent/reports", json=case)
    assert response.status_code == 422
    assert "final before any successful tool call" in response.json()["detail"]


def test_settings_api_masks_key(client, monkeypatch) -> None:
    for name in (
        "LLM_BASE_URL",
        "LLM_MODEL",
        "LLM_API_KEY",
        "LLM_TIMEOUT_SECONDS",
        "INVENTORY_AGING_MODEL_BASE_URL",
        "INVENTORY_AGING_MODEL_NAME",
        "INVENTORY_AGING_MODEL_API_KEY",
        "INVENTORY_AGING_MODEL_TIMEOUT",
    ):
        monkeypatch.delenv(name, raising=False)
    saved = client.post(
        "/settings/api",
        json={
            "base_url": "http://127.0.0.1:9/v1",
            "model": "synthetic-model",
            "api_key": "sk-synthetic-1234",
        },
    )
    assert saved.status_code == 200
    view = saved.json()
    assert view["key_masked"].endswith("1234")
    assert view["source"] == "database"
    assert client.get("/settings/api").json()["has_key"] is True
    cleared = client.delete("/settings/key").json()
    assert cleared["has_key"] is False


