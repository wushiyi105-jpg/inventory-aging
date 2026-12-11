"""Deterministic validation, orchestration and persistence for inventory_aging."""
from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any

from inventory_aging.domain import spec
from inventory_aging.domain.facts import FactsError, build_facts
from inventory_aging.domain.gate import check_output
from inventory_aging.domain.model import ModelConfig, generate
from inventory_aging.domain.render import render_markdown
from inventory_aging.domain.store import PlanStore

REQUIRED_FIELDS = ("case_id", "title", "context", "facts", "sources")
ARTIFACT_KIND = spec.ARTIFACT_KIND
MODEL_TASK = spec.MODEL_TASK

EDITABLE_KEYS = spec.OUTPUT_KEYS


class CaseValidationError(ValueError):
    """Raised when an input case misses required facts or sources."""


class ReportNotFound(KeyError):
    """Raised when a report id is unknown."""


class ConfirmedVersionError(RuntimeError):
    """Raised when editing a confirmed version."""


class EditsRejected(ValueError):
    """Raised when an edit patch carries unknown keys or breaks the gates."""


class GateFailure(RuntimeError):
    """Raised when the model output fails one or more gates."""

    def __init__(self, gate: dict[str, Any], record: dict[str, Any]) -> None:
        super().__init__(f"gate failed: {gate['failed']}")
        self.gate = gate
        self.record = record


class TamperError(RuntimeError):
    """Raised when a stored plan no longer matches its proof digest."""


def load_case(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise CaseValidationError("case root must be a JSON object")
    return data


def _text(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise CaseValidationError(f"{field} must be a non-empty string")
    return value.strip()


def validate_case(case: dict[str, Any]) -> None:
    for field in REQUIRED_FIELDS:
        if field not in case:
            raise CaseValidationError(f"missing field: {field}")
    for field in ("case_id", "title", "context"):
        _text(case[field], field)
    facts = case["facts"]
    if not isinstance(facts, (dict, list)) or not facts:
        raise CaseValidationError("facts must be a non-empty object or array")
    sources = case["sources"]
    if not isinstance(sources, list) or not sources:
        raise CaseValidationError("sources must be a non-empty array")
    for index, source in enumerate(sources):
        if not isinstance(source, dict):
            raise CaseValidationError(f"sources[{index}] must be an object")
        _text(source.get("name"), f"sources[{index}].name")
        _text(source.get("version"), f"sources[{index}].version")


def canonical_digest(case: dict[str, Any]) -> str:
    payload = json.dumps(case, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _digest(payload: Any) -> str:
    text = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _report_id(input_sha256: str, version: int, output: dict[str, Any]) -> str:
    digest = _digest({"input": input_sha256, "version": version, "output": output})
    return "IA-" + digest[:12].upper()


def build_draft(case: dict[str, Any]) -> dict[str, Any]:
    validate_case(case)
    facts = case["facts"]
    source_refs = [
        {"name": item["name"].strip(), "version": item["version"].strip()}
        for item in case["sources"]
    ]
    return {
        "schema_version": spec.SCHEMA_VERSION,
        "case_id": case["case_id"].strip(),
        "status": "model_pending",
        "stage": "bootstrap",
        "artifact_kind": ARTIFACT_KIND,
        "model_task": MODEL_TASK,
        "input_sha256": canonical_digest(case),
        "hard_fact_summary": {
            "fact_groups": len(facts),
            "source_count": len(source_refs),
            "source_versions": sorted({item["version"] for item in source_refs}),
        },
        "source_refs": source_refs,
        "notice": (
            "草稿壳只做输入校验；正式结果必须由运行时模型基于程序算出的库龄、资金占用、"
            "需求覆盖、处置动作与执行得分做取舍并写执行步骤，经 20 项门禁校验后由用户确认保存。"
        ),
    }


def _meta(
    case_id: str,
    sources: list[dict[str, Any]],
    report_id: str,
    version: int,
    status: str,
    gate: dict[str, Any],
    input_sha: str,
    requests: int,
) -> dict[str, Any]:
    return {
        "report_id": report_id,
        "case_id": case_id,
        "version": version,
        "status": status,
        "gate_passed": gate["passed"],
        "gate_checks": gate["checks_count"],
        "gate_failed": gate["failed"],
        "checks": gate.get("checks", []),
        "input_sha256": input_sha,
        "model_requests": requests,
        "sources": sources,
    }


def _render(
    facts: dict[str, Any],
    output: dict[str, Any],
    gate: dict[str, Any],
    case_id: str,
    sources: list[dict[str, Any]],
    report_id: str,
    version: int,
    status: str,
    input_sha: str,
    requests: int,
) -> tuple[str, str]:
    markdown = render_markdown(
        facts,
        output,
        _meta(case_id, sources, report_id, version, status, gate, input_sha, requests),
    )
    proof = hashlib.sha256(markdown.encode("utf-8")).hexdigest()
    return markdown, proof


def assemble(
    case: dict[str, Any],
    facts: dict[str, Any],
    output: dict[str, Any],
    gate: dict[str, Any],
    version: int = 1,
    status: str = "model_validated",
    requests: int = 1,
) -> dict[str, Any]:
    input_sha = canonical_digest(case)
    report_id = _report_id(input_sha, version, output)
    markdown, proof = _render(
        facts,
        output,
        gate,
        case["case_id"],
        case["sources"],
        report_id,
        version,
        status,
        input_sha,
        requests,
    )
    return {
        "report_id": report_id,
        "case_id": case["case_id"],
        "title": case["title"],
        "sources": case["sources"],
        "input_sha256": input_sha,
        "version": version,
        "status": status,
        "item_count": facts["counts"]["items"],
        "blocking": facts["counts"]["blocking"],
        "payload": output,
        "marks": gate,
        "markdown": markdown,
        "edits": [],
        "facts": facts,
        "proof": proof,
    }


def _write_evidence(record: dict[str, Any], gate: dict[str, Any], requests: int) -> Path | None:
    target = os.environ.get("INVENTORY_AGING_SYNTHETIC_EVIDENCE", "").strip()
    if not target or not gate["passed"]:
        return None
    facts = record["facts"]
    payload = {
        "synthetic": True,
        "model_run_status": record["status"],
        "http_requests": requests,
        "gate_passed": gate["passed"],
        "gate_checks": gate["checks_count"],
        "gate_failed": gate["failed"],
        "counts": facts["counts"],
        "verdict": facts["verdict"],
        "company": facts["company"]["name"],
        "network": facts["company"]["network"],
        "policy_version": facts["policy"]["version"],
        "totals": {
            "skus": facts["totals"]["skus"],
            "qty": facts["totals"]["qty"],
            "inventory_value": round(facts["totals"]["inventory_value"], 2),
            "problem_capital": round(facts["totals"]["problem_capital"], 2),
            "score": round(facts["totals"]["score"], 4),
            "items": facts["totals"]["items"],
            "blocking": facts["totals"]["blocking"],
            "clear_qty": facts["totals"]["clear_qty"],
        },
        "warehouse_ids": [warehouse["warehouse_id"] for warehouse in facts["warehouses"]],
        "item_ids": list(facts["item_ids"]),
        "blocking_ids": list(facts["blocking_ids"]),
        "selected_ids": [item["item_id"] for item in record["payload"]["findings"]],
        "items": [
            {
                "item_id": item["item_id"],
                "sku_id": item["sku_id"],
                "action": item["action_code"],
                "blocking": item["blocking"],
                "score": round(item["score"], 4),
            }
            for item in facts["items"]
        ],
        "composition_keys": [part["part_key"] for part in facts["composition"]],
        "composition_scores": [part["score_text"] for part in facts["composition"]],
        "report_id": record["report_id"],
        "digests": {
            "input_sha256": record["input_sha256"],
            "final_sha256": record["proof"],
            "report_id": record["report_id"],
        },
        "summary_length": len(record["payload"]["summary"]),
        "findings": len(record["payload"]["findings"]),
        "composition": len(record["payload"]["composition"]),
        "sheet_bytes": len(record["markdown"].encode("utf-8")),
    }
    path = Path(target)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def run_report(
    case: dict[str, Any],
    config: ModelConfig | None = None,
    store: PlanStore | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    validate_case(case)
    store = store or PlanStore()
    facts = build_facts(case)
    config = config or ModelConfig.from_env()
    output, requests = generate(config, facts)
    gate = check_output(output, facts)
    status = "model_validated" if gate["passed"] else "gate_failed"
    record = assemble(case, facts, output, gate, status=status, requests=requests)
    store.save(record)
    if not gate["passed"]:
        raise GateFailure(gate, record)
    _write_evidence(record, gate, requests)
    return record, gate


def apply_edits(
    report_id: str, patch: dict[str, Any], store: PlanStore | None = None
) -> dict[str, Any]:
    store = store or PlanStore()
    row = store.get(report_id)
    if row is None:
        raise ReportNotFound(report_id)
    if row["status"] == "confirmed":
        raise ConfirmedVersionError(f"{report_id} is confirmed and cannot be edited")
    if not isinstance(patch, dict) or not patch:
        raise EditsRejected("patch must be a non-empty object")
    unknown = [key for key in patch if key not in EDITABLE_KEYS]
    if unknown:
        raise EditsRejected(f"unknown keys: {unknown}")
    merged = {**row["payload"], **patch}
    gate = check_output(merged, row["facts"])
    if not gate["passed"]:
        raise EditsRejected(f"edited plan fails gates: {gate['failed']}")
    version = row["version"] + 1
    new_id = _report_id(row["input_sha256"], version, merged)
    markdown, proof = _render(
        row["facts"],
        merged,
        gate,
        row["case_id"],
        row["sources"],
        new_id,
        version,
        "edited",
        row["input_sha256"],
        1,
    )
    edits = [
        *row["edits"],
        {
            "at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "keys": sorted(patch),
        },
    ]
    record = {
        "report_id": new_id,
        "case_id": row["case_id"],
        "title": row["title"],
        "sources": row["sources"],
        "input_sha256": row["input_sha256"],
        "version": version,
        "status": "edited",
        "item_count": row["facts"]["counts"]["items"],
        "blocking": row["facts"]["counts"]["blocking"],
        "payload": merged,
        "marks": gate,
        "markdown": markdown,
        "edits": edits,
        "facts": row["facts"],
        "proof": proof,
    }
    store.save(record)
    return record


def confirm_report(report_id: str, store: PlanStore | None = None) -> dict[str, Any]:
    store = store or PlanStore()
    row = store.get(report_id)
    if row is None:
        raise ReportNotFound(report_id)
    actual = hashlib.sha256(row["markdown"].encode("utf-8")).hexdigest()
    if actual != row["proof"]:
        raise TamperError(f"{report_id} markdown changed after generation")
    check = check_output(row["payload"], row["facts"])
    if not check["passed"]:
        raise TamperError(f"{report_id} payload no longer passes gates: {check['failed']}")
    if row["status"] == "confirmed":
        return row
    record = {**row, "status": "confirmed", "marks": check, "proof": actual}
    store.save(record)
    return store.get(report_id) or record


__all__ = [
    "ARTIFACT_KIND",
    "MODEL_TASK",
    "CaseValidationError",
    "ConfirmedVersionError",
    "EditsRejected",
    "FactsError",
    "GateFailure",
    "ReportNotFound",
    "TamperError",
    "apply_edits",
    "assemble",
    "build_draft",
    "canonical_digest",
    "confirm_report",
    "load_case",
    "run_report",
    "validate_case",
]
