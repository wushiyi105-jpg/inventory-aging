"""Model client tests: message payload, parsing and the stub round trip."""
from __future__ import annotations

import json
from typing import Any

import pytest

from inventory_aging.domain import spec
from inventory_aging.domain.model import (
    ModelConfig,
    ModelConfigError,
    ModelOutputError,
    build_messages,
    generate,
    parse_output,
)
from tests import fixture_model


def user_payload(messages: list[dict[str, str]]) -> dict[str, Any]:
    content = messages[1]["content"]
    return json.loads(content.split("\n", 1)[1])


def test_messages_carry_candidates_and_blocking(facts: dict[str, Any]) -> None:
    payload = user_payload(build_messages(facts))
    assert payload["candidate_ids"] == facts["item_ids"]
    assert payload["blocking_ids"] == facts["blocking_ids"]
    assert payload["top_blocking"] == facts["blocking_ids"][0]
    assert payload["counts"]["blocking"] == 4
    assert {item["item_id"] for item in payload["items"]} == set(facts["item_ids"])
    assert payload["output_schema"]["findings"][0]["action_code"] == "string"


def test_messages_do_not_leak_trace_text(facts: dict[str, Any]) -> None:
    payload = user_payload(build_messages(facts))
    assert "trace_text" not in payload
    assert "allowed_numbers" not in payload


def test_parse_output_accepts_fenced_json(facts: dict[str, Any]) -> None:
    body = fixture_model.build_output(facts)
    fenced = "```json\n" + json.dumps(body, ensure_ascii=False) + "\n```"
    parsed = parse_output(fenced)
    assert set(parsed) == set(spec.OUTPUT_KEYS)


def test_parse_output_rejects_missing_keys(facts: dict[str, Any]) -> None:
    body = fixture_model.build_output(facts)
    body.pop("risks")
    with pytest.raises(ModelOutputError) as excinfo:
        parse_output(json.dumps(body, ensure_ascii=False))
    assert "risks" in str(excinfo.value)


def test_parse_output_rejects_non_object() -> None:
    with pytest.raises(ModelOutputError):
        parse_output("[1, 2, 3]")


def test_generate_uses_one_request(facts: dict[str, Any], config: ModelConfig) -> None:
    output, requests = generate(config, facts)
    assert requests == 1
    assert len(output["findings"]) == spec.SELECT_MIN
    assert output["findings"][0]["item_id"] == facts["blocking_ids"][0]


def test_generate_reports_unreachable_endpoint(facts: dict[str, Any]) -> None:
    bad = ModelConfig(
        base_url="http://127.0.0.1:1/v1",
        api_key="synthetic-key",
        model="synthetic-model",
        timeout=2.0,
    )
    with pytest.raises(Exception) as excinfo:
        generate(bad, facts)
    assert "unreachable" in str(excinfo.value) or "HTTP" in str(excinfo.value)


def test_config_requires_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "INVENTORY_AGING_MODEL_BASE_URL",
        "INVENTORY_AGING_MODEL_API_KEY",
        "INVENTORY_AGING_MODEL_NAME",
    ):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(ModelConfigError):
        ModelConfig.from_env()
