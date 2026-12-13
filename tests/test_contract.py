"""Contract tests for the inventory_aging package surface."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from typer.testing import CliRunner

from inventory_aging import __version__
from inventory_aging.domain import spec
from inventory_aging.domain.engine import (
    CaseValidationError,
    build_draft,
    canonical_digest,
    load_case,
    validate_case,
)
from inventory_aging.iface.cli import app
from inventory_aging.iface.web import app as web_app

ROOT = Path(__file__).resolve().parents[1]
SAMPLE_PATH = ROOT / "examples" / "inventory-aging-case.json"
runner = CliRunner()
client = TestClient(web_app)


def sample() -> dict[str, Any]:
    return json.loads(SAMPLE_PATH.read_text(encoding="utf-8"))


def test_package_version_is_stage_c() -> None:
    assert __version__ == "0.3.0"
    assert spec.ARTIFACT_KIND == "库存处置建议单"
    assert spec.MODEL_TASK == "结合库龄和业务约束选择清仓调拨停采待确认处置"


def test_sample_is_synthetic_and_complete() -> None:
    case = sample()
    assert case["case_id"] == "inventory-aging-synthetic-001"
    assert case["facts"]["synthetic"] is True
    assert len(case["sources"]) >= 2
    assert len(case["facts"]["warehouses"]) == 5
    assert len(case["facts"]["skus"]) == 8


def test_draft_is_model_pending_and_keeps_source_refs() -> None:
    draft = build_draft(sample())
    assert draft["status"] == "model_pending"
    assert draft["artifact_kind"] == "库存处置建议单"
    assert draft["source_refs"]
    assert len(draft["input_sha256"]) == 64


def test_missing_sources_is_rejected() -> None:
    case = sample()
    case["sources"] = []
    try:
        build_draft(case)
    except CaseValidationError as exc:
        assert "sources" in str(exc)
    else:
        raise AssertionError("empty sources must be rejected")


def test_missing_context_is_rejected() -> None:
    case = sample()
    case["context"] = "  "
    try:
        validate_case(case)
    except CaseValidationError as exc:
        assert "context" in str(exc)
    else:
        raise AssertionError("blank context must be rejected")


def test_digest_is_stable_and_path_independent(tmp_path: Path) -> None:
    case = sample()
    assert canonical_digest(case) == canonical_digest(sample())
    copy = tmp_path / "copy.json"
    copy.write_text(json.dumps(case, ensure_ascii=False), encoding="utf-8")
    assert canonical_digest(load_case(copy)) == canonical_digest(sample())


def test_cli_writes_draft(tmp_path: Path) -> None:
    out = tmp_path / "draft.json"
    result = runner.invoke(app, ["intake", "--input", str(SAMPLE_PATH), "--out", str(out)])
    assert result.exit_code == 0, result.output
    assert json.loads(out.read_text(encoding="utf-8"))["status"] == "model_pending"


def test_cli_doctor_reports_sample() -> None:
    result = runner.invoke(app, ["doctor"])
    assert result.exit_code == 0, result.output
    assert "sample=ok" in result.output


def test_web_intake_reports_draft() -> None:
    response = client.post("/intake", json=sample())
    assert response.status_code == 200
    assert response.json()["artifact_kind"] == "库存处置建议单"


def test_web_intake_rejects_empty_sources() -> None:
    case = sample()
    case["sources"] = []
    response = client.post("/intake", json=case)
    assert response.status_code == 422
    assert "sources" in response.json()["detail"]


def test_web_healthz_and_sample() -> None:
    assert client.get("/healthz").json()["status"] == "ok"
    payload = client.get("/sample").json()
    assert payload["facts"]["synthetic"] is True


def test_cli_exposes_ten_commands_and_settings_group() -> None:
    names = {command.callback.__name__ for command in app.registered_commands}
    assert {
        "intake",
        "run",
        "show",
        "export",
        "revise",
        "confirm",
        "history",
        "doctor",
        "agent_run",
        "agent_confirm",
    } <= names
    assert "settings" in {group.name for group in app.registered_groups}


def test_web_exposes_twenty_four_stage_c_routes() -> None:
    routes = {
        (route.path, tuple(sorted(route.methods or [])))
        for route in web_app.routes
        if hasattr(route, "methods")
    }
    expected = {
        ("/", ("GET",)),
        ("/intake", ("GET",)),
        ("/intake", ("POST",)),
        ("/reports", ("GET",)),
        ("/reports", ("POST",)),
        ("/reports/{report_id}", ("GET",)),
        ("/reports/{report_id}/page", ("GET",)),
        ("/reports/{report_id}/sheet", ("GET",)),
        ("/reports/{report_id}/edits", ("POST",)),
        ("/reports/{report_id}/confirm", ("POST",)),
        ("/sample", ("GET",)),
        ("/healthz", ("GET",)),
        ("/workbench", ("GET",)),
        ("/reports-page", ("GET",)),
        ("/agent", ("GET",)),
        ("/agent/reports", ("POST",)),
        ("/agent/run", ("POST",)),
        ("/agent/{report_id}/confirm", ("POST",)),
        ("/settings", ("GET",)),
        ("/settings/api", ("GET",)),
        ("/settings/api", ("POST",)),
        ("/settings/test", ("POST",)),
        ("/settings/key", ("DELETE",)),
        ("/about", ("GET",)),
    }
    assert expected <= routes
    assert len(expected) == 24
