"""Generate a synthetic agent evidence file for CI artifacts."""

from __future__ import annotations

import json
import os
from pathlib import Path

from inventory_aging.domain.agent import run_agent_report
from inventory_aging.domain.facts import build_facts
from inventory_aging.domain.store import PlanStore
from tests.fixture_model import build_output

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    case = json.loads((ROOT / "examples" / "inventory-aging-case.json").read_text("utf-8"))
    facts = build_facts(case)
    warehouse_id = facts["warehouses"][0]["warehouse_id"]
    steps = [
        {"action": "tool", "tool": "inventory_overview", "args": {}, "reason": "先读总览"},
        {
            "action": "tool",
            "tool": "warehouse_detail",
            "args": {"warehouse_id": warehouse_id},
            "reason": "核对首个仓的 SKU 与资金占用",
        },
        {"action": "final", "output": build_output(facts), "reason": "给出处置动作与执行顺序"},
    ]

    def decide(state: dict, trace: list[dict]) -> dict:
        return steps[len(trace)]

    os.environ.setdefault("INVENTORY_AGING_DB", "build/agent-evidence.sqlite3")
    os.environ.setdefault("INVENTORY_AGING_AGENT_EVIDENCE", "build/agent-evidence.json")
    store = PlanStore(ROOT / "build" / "agent-evidence.sqlite3")
    record = run_agent_report(case, decide=decide, store=store)
    print(record["report_id"], record["plan_sha256"], record["final_sha256"])


if __name__ == "__main__":
    main()






