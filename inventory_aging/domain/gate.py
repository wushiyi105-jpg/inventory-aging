"""Twenty gates over the model output for the inventory disposal plan."""
from __future__ import annotations

import re
from typing import Any

from inventory_aging.domain import spec

ID_PATTERNS = (
    re.compile(r"[A-Z]{2,6}-[0-9][0-9A-Z.\-]*"),
    re.compile(r"[A-Z]{2,6}-[A-Z]{2,6}"),
    re.compile(r"\d{4}-\d{2}-\d{2}"),
    re.compile(r"\d{4}\.\d{1,2}(?:-[A-Z])?"),
)
NUMBER = re.compile(r"\d+(?:\.\d+)?")
TOLERANCE = 0.005


def _scrub(text: str) -> str:
    for pattern in ID_PATTERNS:
        text = pattern.sub(" ", text)
    return text


def _within(value: str, bounds: tuple[int, int]) -> bool:
    low, high = bounds
    return low <= len(value) <= high


def _findings(output: dict[str, Any]) -> list[dict[str, Any]]:
    raw = output.get("findings")
    if not isinstance(raw, list):
        return []
    return [item for item in raw if isinstance(item, dict)]


def _parts(output: dict[str, Any]) -> list[dict[str, Any]]:
    raw = output.get("composition")
    if not isinstance(raw, list):
        return []
    return [item for item in raw if isinstance(item, dict)]


def _texts(output: dict[str, Any]) -> list[str]:
    values: list[str] = []
    summary = output.get("summary")
    if isinstance(summary, str):
        values.append(summary)
    for finding in _findings(output):
        for key in ("recommendation", "execution", "note"):
            value = finding.get(key)
            if isinstance(value, str):
                values.append(value)
    for part in _parts(output):
        value = part.get("explanation")
        if isinstance(value, str):
            values.append(value)
    for key in ("checks", "risks"):
        raw = output.get(key)
        if isinstance(raw, list):
            values.extend(item for item in raw if isinstance(item, str))
    return values


def _corpus(output: dict[str, Any]) -> str:
    return "\n".join(_texts(output))


def check_output(output: dict[str, Any], facts: dict[str, Any]) -> dict[str, Any]:
    """Run all 20 gates and report every failure."""
    checks: list[dict[str, Any]] = []

    def add(check_id: str, ok: bool, message: str) -> None:
        checks.append({"id": check_id, "ok": bool(ok), "message": message})

    findings = _findings(output)
    parts = _parts(output)
    program_by_id = {item["item_id"]: item for item in facts["items"]}
    program_ids = list(facts["item_ids"])
    blocking_ids = list(facts["blocking_ids"])
    program_parts = facts["composition"]
    anchors = facts["anchors"]
    summary = output.get("summary") if isinstance(output.get("summary"), str) else ""
    ids = [finding.get("item_id") for finding in findings]

    low, high = spec.LIMITS["summary"]
    add("G1-1", low <= len(summary) <= high, f"summary length {len(summary)} not in {low}-{high}")

    keys_ok = all(set(finding) == set(spec.FINDING_KEYS) for finding in findings)
    unique_ok = len(set(ids)) == len(ids)
    select_min, select_max = spec.SELECT_MIN, spec.SELECT_MAX
    add(
        "G1-2",
        select_min <= len(findings) <= select_max and keys_ok and unique_ok,
        f"findings={len(findings)} keys_ok={keys_ok} unique={unique_ok}",
    )

    recommendation_ok = all(
        isinstance(finding.get("recommendation"), str)
        and _within(finding["recommendation"], spec.LIMITS["recommendation"])
        for finding in findings
    )
    add("G1-3", recommendation_ok and bool(findings), "recommendation length out of 25-110")

    execution_ok = all(
        isinstance(finding.get("execution"), str)
        and _within(finding["execution"], spec.LIMITS["execution"])
        for finding in findings
    )
    add("G1-4", execution_ok and bool(findings), "execution length out of 12-140")

    part_keys = [part.get("part_key") for part in parts]
    part_order_ok = part_keys == [part["part_key"] for part in program_parts]
    part_fields_ok = all(set(part) == set(spec.COMPOSITION_KEYS) for part in parts)
    part_label_ok = len(parts) == len(program_parts) and all(
        part.get("label") == program_parts[index]["label"]
        for index, part in enumerate(parts)
        if index < len(program_parts)
    )
    part_len_ok = all(
        isinstance(part.get("explanation"), str)
        and _within(part["explanation"], spec.COMPOSITION_LIMITS["explanation"])
        for part in parts
    )
    parts_min, parts_max = spec.COMPOSITION_LIMITS["parts"]
    add(
        "G1-5",
        len(parts) == len(program_parts)
        and parts_min <= len(parts) <= parts_max
        and part_order_ok
        and part_fields_ok
        and part_label_ok
        and part_len_ok,
        f"composition count={len(parts)}/{len(program_parts)} order={part_order_ok} "
        f"fields={part_fields_ok} label={part_label_ok} length={part_len_ok}",
    )

    add(
        "G2-1",
        bool(ids) and set(ids) <= set(program_ids) and len(ids) <= len(program_ids),
        f"unknown item ids: {sorted(str(item) for item in set(ids) - set(program_ids))}",
    )

    missing = [item_id for item_id in blocking_ids if item_id not in ids]
    add("G2-2", not missing, f"blocking items not selected: {missing}")

    action_ok = all(
        finding.get("action_code")
        == program_by_id.get(finding.get("item_id"), {}).get("action_code")
        for finding in findings
    )
    add("G2-3", action_ok and bool(findings), "action_code mismatch")

    value_ok = all(
        finding.get("value_text")
        == program_by_id.get(finding.get("item_id"), {}).get("value_text")
        for finding in findings
    )
    add("G2-4", value_ok and bool(findings), "value_text mismatch")

    add(
        "G3-1",
        anchors["aged_text"] in summary and anchors["value_text"] in summary,
        "summary misses aged SKU count or occupied capital",
    )

    add(
        "G3-2",
        anchors["share_text"] in summary and anchors["warehouse_text"] in summary,
        "summary misses inventory share or warehouse count",
    )

    add(
        "G3-3",
        anchors["clear_text"] in summary
        and anchors["items_text"] in summary
        and anchors["blocking_text"] in summary
        and anchors["distribution_text"] in summary,
        "summary misses clear count, candidate count, blocking count or distribution",
    )

    anchor_ok = True
    for finding in findings:
        item = program_by_id.get(finding.get("item_id"))
        recommendation = finding.get("recommendation")
        if item is None or not isinstance(recommendation, str):
            anchor_ok = False
            continue
        if not all(str(anchor) in recommendation for anchor in item["anchors"]):
            anchor_ok = False
    add("G3-4", anchor_ok and bool(findings), "recommendation misses score, share or signal")

    evidence_ok = True
    for finding in findings:
        item = program_by_id.get(finding.get("item_id"))
        evidence = finding.get("evidence")
        if item is None or not isinstance(evidence, str):
            evidence_ok = False
            continue
        if evidence != item["evidence"] or evidence not in facts["trace_text"]:
            evidence_ok = False
        elif not _within(evidence, spec.LIMITS["evidence"]):
            evidence_ok = False
    add("G4-1", evidence_ok and bool(findings), "evidence is not a traceable ledger excerpt")

    note_ok = True
    for finding in findings:
        note = finding.get("note")
        item_id = finding.get("item_id")
        if not isinstance(note, str) or not isinstance(item_id, str):
            note_ok = False
            continue
        if item_id not in note or not _within(note, spec.LIMITS["note"]):
            note_ok = False
    add("G4-2", note_ok and bool(findings), "note misses item id or length")

    corpus = _corpus(output)
    hits = [phrase for phrase in spec.FORBIDDEN_PHRASES if phrase in corpus]
    add("G5-1", not hits, f"forbidden phrases: {hits}")

    quality_ok = True
    for finding in findings:
        execution = finding.get("execution")
        if not isinstance(execution, str):
            quality_ok = False
            continue
        if not any(word in execution for word in spec.ACTION_WORDS):
            quality_ok = False
        if not NUMBER.search(_scrub(execution)):
            quality_ok = False

    checks_raw = output.get("checks")
    checks_min, checks_max = spec.CHECKS_LIMITS["count"]
    checks_ok = (
        isinstance(checks_raw, list)
        and checks_min <= len(checks_raw) <= checks_max
        and all(
            isinstance(item, str) and _within(item, spec.CHECKS_LIMITS["text"])
            for item in checks_raw
        )
    )
    risks_raw = output.get("risks")
    risks_min, risks_max = spec.RISKS_LIMITS["count"]
    risks_ok = (
        isinstance(risks_raw, list)
        and risks_min <= len(risks_raw) <= risks_max
        and all(
            isinstance(item, str) and _within(item, spec.RISKS_LIMITS["text"])
            for item in risks_raw
        )
    )
    add(
        "G6-1",
        quality_ok and checks_ok and risks_ok and bool(findings),
        f"execution={quality_ok} checks={checks_ok} risks={risks_ok}",
    )

    order_ok = bool(ids) and ids[0] == blocking_ids[0]
    seen_watch = False
    for item_id in ids:
        item = program_by_id.get(item_id, {})
        if item.get("blocking"):
            if seen_watch:
                order_ok = False
        else:
            seen_watch = True
    add("G6-2", order_ok, "execution order must start with the highest scoring blocking item")

    allowed = list(facts["allowed_numbers"])
    bad: list[str] = []
    for token in NUMBER.findall(_scrub(corpus)):
        value = float(token)
        if not any(abs(value - candidate) <= TOLERANCE for candidate in allowed):
            bad.append(token)
    add("G7-1", not bad, f"numbers outside whitelist: {sorted(set(bad))}")

    part_amount_ok = len(parts) == len(program_parts) and all(
        part.get("part_key") in {entry["part_key"] for entry in program_parts}
        and part.get("score_text") == program_parts[index]["score_text"]
        for index, part in enumerate(parts)
        if index < len(program_parts)
    )
    add("G7-2", part_amount_ok, "composition score_text or part_key not copied")

    failed = [check["id"] for check in checks if not check["ok"]]
    messages = [f"{check['id']}: {check['message']}" for check in checks if not check["ok"]]
    return {
        "passed": not failed,
        "failed": failed,
        "messages": messages,
        "checks_count": len(checks),
        "checks": checks,
    }


def run_gate(output: dict[str, Any], facts: dict[str, Any]) -> dict[str, Any]:
    """Alias kept for callers that name the entry point after the gate."""
    return check_output(output, facts)


__all__ = ["check_output", "run_gate"]
