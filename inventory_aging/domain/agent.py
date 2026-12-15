"""Runtime tool loop and plan replay for inventory aging."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any

from inventory_aging.domain.engine import (
    GateFailure,
    ReportNotFound,
    TamperError,
    _model_meta,
    assemble,
    confirm_report,
)
from inventory_aging.domain.facts import build_facts
from inventory_aging.domain.gate import check_output
from inventory_aging.domain.model import (
    HttpTransport,
    ModelConfig,
    build_messages,
    parse_envelope,
    resolve_config,
)
from inventory_aging.domain.plan import (
    PlanError,
    explain_trace,
    plan_summary,
    validate_plan,
)
from inventory_aging.domain.plan import run_agent_plan as run_tool_plan
from inventory_aging.domain.store import PlanStore
from inventory_aging.domain.tools import TOOL_STEP_LIMIT, TOOL_VERSION


def _parse_decision(content: str) -> dict[str, Any]:
    text = content.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if len(lines) >= 3 and lines[-1].strip().startswith("```"):
            text = "\n".join(lines[1:-1])
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise PlanError("model decision is not a JSON object") from exc
    if not isinstance(data, dict):
        raise PlanError("model decision must be a JSON object")
    return data


def run_agent_report(
    case: dict[str, Any],
    decide: Any = None,
    transport: Any = None,
    store: PlanStore | None = None,
    config: ModelConfig | None = None,
) -> dict[str, Any]:
    facts = build_facts(case)
    store = store or PlanStore()
    source_refs = [
        {"name": item["name"].strip(), "version": item["version"].strip()}
        for item in case["sources"]
    ]
    if decide is None:
        if transport is None:
            config = config or resolve_config()
            transport = HttpTransport(config)

        def decide(state: dict[str, Any], trace: list[dict[str, Any]]) -> dict[str, Any]:
            instruction = (
                "你可以调用只读工具读取呆滞 SKU、库龄/资金/覆盖/约束证据、处置候选与仓库明细，"
                "然后一次性给出库存处置建议单。"
                "每步只输出一个 JSON 对象：\n"
                '调用工具时：{"action":"tool","tool":"工具名","args":{...},'
                '"reason":"为什么查"}\n'
                '给出终稿时：{"action":"final","output":{summary,findings,composition,'
                'checks,risks},"reason":"结论"}\n'
                f"可用工具：{json.dumps(state['tools'], ensure_ascii=False)}\n"
                f"已执行步骤：{json.dumps(trace, ensure_ascii=False, default=str)}\n"
                f"当前是第 {state['step']} 步，最多 {TOOL_STEP_LIMIT} 步。"
                "至少先调用两个不同工具读取证据，再给终稿；终稿必须通过全部确定性门禁。"
            )
            envelope = transport.post(
                build_messages(facts) + [{"role": "user", "content": instruction}]
            )
            return _parse_decision(parse_envelope(envelope))

    output, trace = run_tool_plan(facts, source_refs, decide)
    gate = check_output(output, facts)
    plan = {
        "tool_version": TOOL_VERSION,
        "step_limit": TOOL_STEP_LIMIT,
        "trace": trace,
        "summary": plan_summary(trace),
        "explain": explain_trace(trace),
        "http_requests": getattr(transport, "requests_made", 0),
    }
    validate_plan(facts, source_refs, plan, output, output)
    record_config = config or getattr(transport, "config", None)
    model_meta = _model_meta(
        record_config,
        requests=plan["http_requests"],
        source="effective_config" if record_config is not None else "callback",
    )
    record = assemble(
        case,
        facts,
        output,
        gate,
        plan=plan,
        status="model_validated" if gate["passed"] else "gate_failed",
        stage="agent",
        original_output=output,
        model_output=output,
        model_meta=model_meta,
        requests=plan["http_requests"],
    )
    record["requests"] = plan["http_requests"]
    store.save(record)
    if not gate["passed"]:
        raise GateFailure(gate, record)
    _write_agent_evidence(record, gate, plan)
    return record


def _write_agent_evidence(
    record: dict[str, Any], gate: dict[str, Any], plan: dict[str, Any]
) -> None:
    target = os.environ.get("INVENTORY_AGING_AGENT_EVIDENCE", "").strip()
    if not target:
        return
    trace_sha256 = hashlib.sha256(
        json.dumps(
            plan["trace"], ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")
    ).hexdigest()
    payload = {
        "synthetic": True,
        "mode": "agent-tool-or-final",
        "review_id": record["report_id"],
        "status": record["status"],
        "gate_passed": gate["passed"],
        "gate_checks": gate["checks_count"],
        "gate_failed": gate["failed"],
        "tools": plan["summary"]["tools"],
        "tool_calls": plan["summary"]["tool_calls"],
        "step_count": plan["summary"]["step_count"],
        "plan_sha256": record["plan_sha256"],
        "final_sha256": record["final_sha256"],
        "plan_bytes": len(
            json.dumps(plan, ensure_ascii=False, sort_keys=True).encode("utf-8")
        ),
        "input_sha256": record["input_sha256"],
        "trace_sha256": trace_sha256,
        "summary_length": len(record["payload"]["summary"]),
        "findings_count": len(record["payload"]["findings"]),
        "digests": record.get("digests", {}),
        "model_meta": record.get("model_meta", {}),
    }
    Path(target).parent.mkdir(parents=True, exist_ok=True)
    body = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    Path(target).write_text(body, encoding="utf-8")


def confirm_agent(report_id: str, store: PlanStore | None = None) -> dict[str, Any]:
    """Compatibility alias: web, CLI and agent records share one full verifier."""
    return confirm_report(report_id, store)


__all__ = ["ReportNotFound", "TamperError", "confirm_agent", "run_agent_report"]