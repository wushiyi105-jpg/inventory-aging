"""Shared fixtures for the inventory aging test suite."""
from __future__ import annotations

import copy
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from inventory_aging.domain import engine
from inventory_aging.domain.facts import build_facts
from inventory_aging.domain.model import ModelConfig
from inventory_aging.domain.store import PlanStore
from tests import fixture_model

REPO = Path(__file__).resolve().parents[1]
CASE_PATH = REPO / "examples" / "inventory-aging-case.json"


@pytest.fixture(scope="session")
def sample_case() -> dict[str, Any]:
    return json.loads(CASE_PATH.read_text(encoding="utf-8"))


@pytest.fixture()
def case(sample_case: dict[str, Any]) -> dict[str, Any]:
    # Each negative test mutates the payload, so hand out an isolated copy.
    return copy.deepcopy(sample_case)


@pytest.fixture(scope="session")
def facts(sample_case: dict[str, Any]) -> dict[str, Any]:
    return build_facts(sample_case)


@pytest.fixture()
def oracle(facts: dict[str, Any]) -> dict[str, Any]:
    return fixture_model.build_output(facts)


@pytest.fixture()
def store(tmp_path: Path) -> Iterator[PlanStore]:
    plan_store = PlanStore(tmp_path / "plans.sqlite3")
    yield plan_store
    plan_store.close()


@pytest.fixture()
def served(facts: dict[str, Any]) -> Iterator[fixture_model.StubModel]:
    with fixture_model.StubModel(fixture_model.build_output(facts)) as stub:
        yield stub


@pytest.fixture()
def config(served: fixture_model.StubModel) -> ModelConfig:
    return ModelConfig(
        base_url=served.base_url,
        api_key="synthetic-key",
        model="synthetic-model",
        timeout=10.0,
    )


@pytest.fixture()
def report(case: dict[str, Any], config: ModelConfig, store: PlanStore) -> dict[str, Any]:
    record, _ = engine.run_report(case, config=config, store=store)
    return record


@pytest.fixture()
def model_env(
    served: fixture_model.StubModel, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[fixture_model.StubModel]:
    monkeypatch.setenv("INVENTORY_AGING_DB", str(tmp_path / "settings.sqlite3"))
    monkeypatch.setenv("INVENTORY_AGING_MODEL_BASE_URL", served.base_url)
    monkeypatch.setenv("INVENTORY_AGING_MODEL_API_KEY", "synthetic-key")
    monkeypatch.setenv("INVENTORY_AGING_MODEL_NAME", "synthetic-model")
    monkeypatch.setenv("INVENTORY_AGING_MODEL_TIMEOUT", "10")
    for name in ("LLM_BASE_URL", "LLM_MODEL", "LLM_API_KEY", "LLM_TIMEOUT_SECONDS"):
        monkeypatch.setenv(name, "")
    monkeypatch.delenv("INVENTORY_AGING_SYNTHETIC_EVIDENCE", raising=False)
    monkeypatch.delenv("INVENTORY_AGING_AGENT_EVIDENCE", raising=False)
    yield served


@pytest.fixture()
def client(
    case: dict[str, Any],
    served: fixture_model.StubModel,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[Any]:
    monkeypatch.setenv("INVENTORY_AGING_DB", str(tmp_path / "web.sqlite3"))
    monkeypatch.setenv("INVENTORY_AGING_MODEL_BASE_URL", served.base_url)
    monkeypatch.setenv("INVENTORY_AGING_MODEL_API_KEY", "synthetic-key")
    monkeypatch.setenv("INVENTORY_AGING_MODEL_NAME", "synthetic-model")
    monkeypatch.setenv("INVENTORY_AGING_MODEL_TIMEOUT", "10")
    for name in ("LLM_BASE_URL", "LLM_MODEL", "LLM_API_KEY", "LLM_TIMEOUT_SECONDS"):
        monkeypatch.setenv(name, "")
    from fastapi.testclient import TestClient

    from inventory_aging.iface.web import app

    with TestClient(app) as test_client:
        yield test_client
