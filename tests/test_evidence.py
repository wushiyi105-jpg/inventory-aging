"""Generate the actual JSON/Markdown evidence bundle used by CI review."""
from __future__ import annotations

import copy
import hashlib
import json
import os
from pathlib import Path

from inventory_aging.domain.agent import run_agent_report
from inventory_aging.domain.ai_settings import clear_key, save_settings, settings_view
from inventory_aging.domain.engine import apply_edits, confirm_report, run_report
from inventory_aging.domain.facts import build_facts
from inventory_aging.domain.model import HttpTransport, ModelConfig
from inventory_aging.domain.store import PlanStore
from tests.fixture_model import build_output


def _write_json(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _write_text(path: Path, value: str) -> None:
    path.write_text(value, encoding="utf-8")


def _variant(facts: dict, label: str) -> dict:
    output = copy.deepcopy(build_output(facts))
    output["summary"] = output["summary"] + f" 复核批次{label}仍按同一事实与来源解释。"
    return output


def _queue(model_env, output: dict) -> None:
    model_env.queue[:] = [json.dumps(output, ensure_ascii=False)]


def _digest_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def test_generate_evidence_bundle(model_env, case, tmp_path, monkeypatch):
    target_value = os.environ.get("INVENTORY_AGING_TEST_EVIDENCE", "").strip()
    if not target_value:
        return
    target = Path(target_value)
    target.mkdir(parents=True, exist_ok=True)
    facts = build_facts(case)
    _write_json(target / "case.json", case)

    base_a = _variant(facts, "A")
    _queue(model_env, base_a)
    base_store = PlanStore(tmp_path / "base-a.sqlite3")
    base_a_record, base_a_gate = run_report(case, store=base_store)
    assert base_a_gate["passed"] is True
    base_confirmed = confirm_report(base_a_record["report_id"], store=base_store)
    assert base_confirmed["status"] == "confirmed"
    _write_json(target / "base-confirm.json", base_confirmed)
    _write_text(target / "base-confirm.md", base_confirmed["markdown"])

    base_b = _variant(facts, "B")
    base_b["checks"] = [
        *base_b["checks"],
        "复核时保留一份原始核对记录并由复核人核实签字。",
    ]
    _queue(model_env, base_b)
    base_b_record, base_b_gate = run_report(
        case, store=PlanStore(tmp_path / "base-b.sqlite3")
    )
    assert base_b_gate["passed"] is True
    assert base_a_record["report_id"] != base_b_record["report_id"]
    assert base_a_record["digests"]["final_sha256"] != base_b_record["digests"]["final_sha256"]

    _write_json(target / "base-a-review.json", base_a_record)
    _write_json(target / "base-b-review.json", base_b_record)
    _write_text(target / "base-a-review.md", base_a_record["markdown"])
    _write_text(target / "base-b-review.md", base_b_record["markdown"])

    output = _variant(facts, "Agent")
    agent_start = len(model_env.exchanges)
    model_env.queue[:] = [
        json.dumps(
            {
                "action": "tool",
                "tool": "item_detail",
                "args": {"item_id": "NOPE"},
                "reason": "先触发一次可恢复的失败",
            },
            ensure_ascii=False,
        ),
        json.dumps(
            {"action": "tool", "tool": "inventory_overview", "args": {}, "reason": "总览"},
            ensure_ascii=False,
        ),
        json.dumps(
            {
                "action": "tool",
                "tool": "warehouse_detail",
                "args": {"warehouse_id": facts["warehouses"][0]["warehouse_id"]},
                "reason": "仓库",
            },
            ensure_ascii=False,
        ),
        json.dumps(
            {
                "action": "tool",
                "tool": "item_detail",
                "args": {"item_id": facts["item_ids"][0]},
                "reason": "处置条目",
            },
            ensure_ascii=False,
        ),
        json.dumps(
            {"action": "final", "output": output, "reason": "给出库存处置建议与执行顺序"},
            ensure_ascii=False,
        ),
    ]
    agent_store = PlanStore(tmp_path / "agent.sqlite3")
    agent_record = run_agent_report(
        case,
        transport=HttpTransport(
            ModelConfig(
                base_url=model_env.base_url,
                model="synthetic-agent",
                api_key="synthetic-key",
            )
        ),
        store=agent_store,
    )
    agent_exchanges = model_env.exchanges[agent_start:]
    assert len(agent_exchanges) == 5
    assert agent_record["agent_plan"]["summary"]["step_count"] == 5
    assert agent_record["agent_plan"]["summary"]["tool_calls"] == 3
    assert agent_record["agent_plan"]["trace"][0]["ok"] is False
    assert "ToolArgumentError" in agent_record["agent_plan"]["trace"][0]["error"]

    _write_json(target / "agent-http-exchanges.json", agent_exchanges)
    _write_json(target / "agent-plan.json", agent_record["agent_plan"])
    _write_json(target / "agent-review.json", agent_record)
    _write_text(target / "agent-review.md", agent_record["markdown"])
    _write_json(
        target / "failure-recovery.json",
        {
            "synthetic": True,
            "failure_step": agent_record["agent_plan"]["trace"][0],
            "trace": agent_record["agent_plan"]["trace"],
            "http_requests": agent_record["agent_plan"]["http_requests"],
            "continued_to_final": agent_record["status"] == "model_validated",
        },
    )

    edit_before = agent_record
    _write_json(target / "edit-before.json", edit_before)
    edited = apply_edits(
        agent_record["report_id"],
        {"summary": agent_record["payload"]["summary"] + "复核后仍按上述事实与来源。"},
        store=agent_store,
    )
    _write_json(target / "edit-after.json", edited)
    _write_json(target / "edit-log.json", edited["edit_log"])
    _write_json(target / "edit-review.json", edited)
    confirmed = confirm_report(edited["report_id"], store=agent_store)
    assert confirmed["status"] == "confirmed"
    _write_json(target / "confirm-review.json", confirmed)
    _write_text(target / "confirm-review.md", confirmed["markdown"])

    # Live BYOK through the real business entry point, never a real key.
    byok_db = tmp_path / "byok.sqlite3"
    monkeypatch.setenv("INVENTORY_AGING_DB", str(byok_db))
    for key in (
        "LLM_BASE_URL",
        "LLM_MODEL",
        "LLM_API_KEY",
        "LLM_TIMEOUT_SECONDS",
        "INVENTORY_AGING_MODEL_BASE_URL",
        "INVENTORY_AGING_MODEL_API_KEY",
        "INVENTORY_AGING_MODEL_NAME",
        "INVENTORY_AGING_MODEL_TIMEOUT",
    ):
        monkeypatch.setenv(key, "")
    save_settings(model_env.base_url, "saved-model", "sk-saved-a")
    _queue(model_env, _variant(facts, "BYOK-A"))
    a_start = len(model_env.exchanges)
    run_report(case, store=PlanStore(byok_db))
    auth_a = model_env.exchanges[a_start]["authorization"]

    save_settings(model_env.base_url, "saved-model", "sk-saved-b")
    _queue(model_env, _variant(facts, "BYOK-B"))
    b_start = len(model_env.exchanges)
    run_report(case, store=PlanStore(byok_db))
    auth_b = model_env.exchanges[b_start]["authorization"]

    clear_key()
    _queue(model_env, _variant(facts, "BYOK-CLEAR"))
    clear_start = len(model_env.exchanges)
    run_report(case, store=PlanStore(byok_db))
    auth_clear = model_env.exchanges[clear_start]["authorization"]

    monkeypatch.setenv("LLM_BASE_URL", model_env.base_url)
    monkeypatch.setenv("LLM_MODEL", "external-model")
    monkeypatch.setenv("LLM_API_KEY", "sk-external-c")
    clear_key()
    assert settings_view()["has_key"] is True
    _queue(model_env, _variant(facts, "BYOK-EXTERNAL"))
    env_start = len(model_env.exchanges)
    run_report(case, store=PlanStore(byok_db))
    auth_env = model_env.exchanges[env_start]["authorization"]
    environment_source = settings_view()["fields"]["base_url"]["source"]
    live = {
        "saved_a_uses_key_a": auth_a == "Bearer sk-saved-a",
        "saved_b_uses_key_b": auth_b == "Bearer sk-saved-b",
        "clear_sends_no_bearer": auth_clear == "",
        "environment_overrides_saved_base": environment_source.startswith("environment"),
        "environment_key_is_used": auth_env == "Bearer sk-external-c",
        "clear_did_not_delete_external": settings_view()["has_key"] is True,
    }
    assert all(live.values())
    _write_json(target / "live-byok.json", live)

    core_files = [
        "case.json",
        "base-a-review.json",
        "base-b-review.json",
        "base-a-review.md",
        "base-b-review.md",
        "base-confirm.json",
        "base-confirm.md",
        "agent-http-exchanges.json",
        "agent-plan.json",
        "agent-review.json",
        "agent-review.md",
        "edit-before.json",
        "edit-after.json",
        "edit-log.json",
        "edit-review.json",
        "confirm-review.json",
        "confirm-review.md",
        "failure-recovery.json",
        "live-byok.json",
    ]
    manifest = {
        "synthetic": True,
        "files": [
            {
                "path": name,
                "sha256": _digest_bytes((target / name).read_bytes()),
                "bytes": (target / name).stat().st_size,
            }
            for name in core_files
        ],
    }
    _write_json(target / "manifest.json", manifest)
    mismatches = []
    for item in manifest["files"]:
        data = (target / item["path"]).read_bytes()
        if len(data) != item["bytes"] or _digest_bytes(data) != item["sha256"]:
            mismatches.append(item["path"])
    verification = {"all_ok": not mismatches, "mismatches": mismatches}
    _write_json(target / "manifest-verification.json", verification)
    assert verification["all_ok"] is True

    original = (target / "agent-plan.json").read_bytes()
    tampered = bytearray(original)
    tampered[len(tampered) // 2] ^= 1
    (target / "agent-plan.tampered.json").write_bytes(bytes(tampered))
    tamper = {
        "file": "agent-plan.json",
        "single_byte_change": True,
        "expected_sha256": _digest_bytes(original),
        "actual_sha256": _digest_bytes(bytes(tampered)),
        "detected": _digest_bytes(bytes(tampered)) != _digest_bytes(original),
        "mismatches": 1,
    }
    assert tamper["detected"] is True
    _write_json(target / "tamper.json", tamper)