"""Flow tests: run, edit, confirm, tamper and the HTTP surface."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from inventory_aging.domain import engine, spec
from inventory_aging.domain.store import PlanStore


def test_run_report_stores_and_renders(
    report: dict[str, Any], store: PlanStore
) -> None:
    assert report["report_id"].startswith("IA-")
    assert report["status"] == "model_validated"
    assert report["marks"]["passed"] is True
    assert report["marks"]["checks_count"] == 20
    stored = store.get(report["report_id"])
    assert stored is not None
    assert stored["item_count"] == 7
    assert stored["blocking"] == 4
    sheet = report["markdown"]
    headings = [
        "## 1. 处置结论",
        "## 2. 仓与库存分布",
        "## 3. SKU 库龄与需求覆盖",
        "## 4. 处置建议与得分明细",
        "## 5. 执行顺序与优先项",
        "## 6. 处置意见（模型）",
        "## 7. 风险提示与门禁",
        "## 8. 来源与摘要",
    ]
    for heading in headings:
        assert heading in sheet, heading
    assert len(sheet.encode("utf-8")) > 6000
    assert store.summary()["sheets"] == 1


def test_evidence_file_records_run(
    case: dict[str, Any],
    config: Any,
    store: PlanStore,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    target = tmp_path / "evidence.json"
    monkeypatch.setenv("INVENTORY_AGING_SYNTHETIC_EVIDENCE", str(target))
    record, gate = engine.run_report(case, config=config, store=store)
    payload = json.loads(target.read_text(encoding="utf-8"))
    assert payload["gate_passed"] is True
    assert payload["gate_checks"] == 20
    assert payload["http_requests"] == 1
    assert payload["counts"]["items"] == 7
    assert payload["blocking_ids"] == ["CL-01", "CL-02", "PD-01", "PD-02"]
    assert payload["report_id"] == record["report_id"]
    assert payload["digests"]["markdown_sha256"] == record["proof"]
    assert payload["digests"]["final_sha256"] == record["digests"]["final_sha256"]
    assert payload["sheet_bytes"] == len(record["markdown"].encode("utf-8"))


def test_apply_edits_creates_new_version(report: dict[str, Any], store: PlanStore) -> None:
    patch = {
        "checks": [
            "改稿后优先项顺序不变，仍按得分排列。",
            "执行步骤保留仓库、件数与回传时限。",
        ]
    }
    edited = engine.apply_edits(report["report_id"], patch, store=store)
    assert edited["version"] == 2
    assert edited["report_id"] != report["report_id"]
    assert edited["status"] == "edited"
    assert edited["marks"]["passed"] is True


def test_apply_edits_rejects_unknown_keys(report: dict[str, Any], store: PlanStore) -> None:
    with pytest.raises(engine.EditsRejected):
        engine.apply_edits(report["report_id"], {"totals": {}}, store=store)


def test_apply_edits_rejects_gate_breaking_patch(
    report: dict[str, Any], store: PlanStore
) -> None:
    with pytest.raises(engine.EditsRejected):
        engine.apply_edits(report["report_id"], {"summary": "太短"}, store=store)


def test_confirm_locks_and_blocks_edits(report: dict[str, Any], store: PlanStore) -> None:
    locked = engine.confirm_report(report["report_id"], store=store)
    assert locked["status"] == "confirmed"
    again = engine.confirm_report(report["report_id"], store=store)
    assert again["status"] == "confirmed"
    with pytest.raises(engine.ConfirmedVersionError):
        engine.apply_edits(report["report_id"], {"checks": ["优先项顺序不变。"]}, store=store)


def test_tampered_markdown_is_rejected(report: dict[str, Any], store: PlanStore) -> None:
    row = store.get(report["report_id"])
    assert row is not None
    store.save({**row, "markdown": row["markdown"] + "\n改写一行"})
    with pytest.raises(engine.TamperError):
        engine.confirm_report(report["report_id"], store=store)


def test_unknown_report_id_raises(store: PlanStore) -> None:
    with pytest.raises(engine.ReportNotFound):
        engine.confirm_report("IA-NOTFOUND000", store=store)
    assert store.get("IA-NOTFOUND000") is None


def test_web_report_lifecycle(client: Any) -> None:
    case = client.get("/sample").json()
    created = client.post("/reports", json=case)
    assert created.status_code == 200, created.text
    body = created.json()
    report_id = body["report_id"]
    assert body["gate"] is True
    assert report_id.startswith("IA-")

    listing = client.get("/reports").json()
    assert listing["summary"]["sheets"] == 1
    assert listing["reports"][0]["report_id"] == report_id
    assert listing["reports"][0]["blocking"] == 4

    detail = client.get(f"/reports/{report_id}").json()
    assert detail["counts"]["items"] == 7
    assert detail["payload"]["findings"][0]["item_id"] == "CL-01"

    page = client.get(f"/reports/{report_id}/page")
    assert page.status_code == 200
    assert "库存处置建议单" in page.text
    assert "优先执行" in page.text

    sheet = client.get(f"/reports/{report_id}/sheet")
    assert sheet.status_code == 200
    assert "## 1. 处置结论" in sheet.text

    edited = client.post(
        f"/reports/{report_id}/edits",
        json={
            "checks": [
                "改稿后优先项顺序不变，仍按得分排列。",
                "执行步骤保留仓库、件数与回传时限。",
            ]
        },
    )
    assert edited.status_code == 200, edited.text
    new_id = edited.json()["report_id"]
    assert edited.json()["version"] == 2

    confirmed = client.post(f"/reports/{new_id}/confirm")
    assert confirmed.status_code == 200
    assert confirmed.json()["status"] == "confirmed"

    second_edit = client.post(f"/reports/{new_id}/edits", json={"checks": ["仅一条。"]})
    assert second_edit.status_code == 409


def test_web_rejects_bad_case(client: Any) -> None:
    case = client.get("/sample").json()
    case["facts"]["skus"] = []
    response = client.post("/reports", json=case)
    assert response.status_code == 422
    assert "skus" in str(response.json()["detail"])


def test_web_unknown_report_and_page(client: Any) -> None:
    assert client.get("/reports/IA-UNKNOWN0000").status_code == 404
    assert client.get("/reports/IA-UNKNOWN0000/page").status_code == 404
    assert client.post("/reports/IA-UNKNOWN0000/confirm").status_code == 404


def test_artifact_names_are_final() -> None:
    assert spec.ARTIFACT_KIND == "库存处置建议单"
    assert spec.GATE_CHECKS == 20
    assert spec.SELECT_MIN <= 5 <= spec.SELECT_MAX
