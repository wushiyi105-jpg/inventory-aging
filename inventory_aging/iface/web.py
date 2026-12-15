"""FastAPI entry point for inventory_aging."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from inventory_aging import __version__
from inventory_aging.domain import agent, ai_settings, engine, spec
from inventory_aging.domain.engine import (
    CaseValidationError,
    ConfirmedVersionError,
    EditsRejected,
    FactsError,
    GateFailure,
    ReportNotFound,
    TamperError,
)
from inventory_aging.domain.model import (
    ModelConfigError,
    ModelHTTPError,
    ModelOutputError,
    ModelTimeout,
)
from inventory_aging.domain.plan import PlanError
from inventory_aging.domain.store import PlanStore

app = FastAPI(title="库存呆滞", version=__version__)
templates = Jinja2Templates(directory=str(Path(__file__).resolve().parents[1] / "templates"))
app.mount(
    "/static",
    StaticFiles(directory=str(Path(__file__).resolve().parents[1] / "static")),
    name="static",
)
SAMPLE = Path(__file__).resolve().parents[2] / "examples" / "inventory-aging-case.json"


def _store() -> PlanStore:
    return PlanStore()


def _row_or_404(report_id: str) -> dict[str, Any]:
    row = _store().get(report_id)
    if row is None:
        raise HTTPException(status_code=404, detail=f"unknown report: {report_id}")
    return row


@app.get("/", response_class=HTMLResponse)
def index(request: Request) -> HTMLResponse:
    store = _store()
    rows = store.list()[:8]
    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={
            "title": "库存呆滞",
            "difference": spec.DIFFERENCE,
            "model_task": spec.MODEL_TASK,
            "artifact": spec.ARTIFACT_KIND,
            "summary": store.summary(),
            "rows": rows,
            "gate_checks": spec.GATE_CHECKS,
        },
    )


@app.post("/intake")
def intake(case: dict[str, Any]) -> dict[str, Any]:
    try:
        return engine.build_draft(case)
    except CaseValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/reports")
def create_report(case: dict[str, Any]) -> dict[str, Any]:
    try:
        record, gate = engine.run_report(case, store=_store())
    except (CaseValidationError, FactsError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except ModelConfigError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except GateFailure as exc:
        raise HTTPException(
            status_code=409,
            detail={
                "message": "gate failed",
                "failed": exc.gate["failed"],
                "report_id": exc.record["report_id"],
            },
        ) from exc
    except (ModelTimeout, ModelHTTPError, ModelOutputError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    facts = record["facts"]
    return {
        "report_id": record["report_id"],
        "version": record["version"],
        "status": record["status"],
        "item_count": record["item_count"],
        "blocking": record["blocking"],
        "gate": gate["passed"],
        "gate_checks": gate["checks_count"],
        "product": {
            "company": facts["company"]["name"],
            "network": facts["company"]["network"],
            "aged_text": facts["anchors"]["aged_text"],
            "value_text": facts["anchors"]["value_text"],
            "share_text": facts["anchors"]["share_text"],
            "warehouse_text": facts["anchors"]["warehouse_text"],
            "clear_text": facts["anchors"]["clear_text"],
            "items_text": facts["anchors"]["items_text"],
            "blocking_text": facts["anchors"]["blocking_text"],
            "distribution_text": facts["anchors"]["distribution_text"],
            "verdict": facts["verdict"],
        },
        "selected": [item["item_id"] for item in record["payload"]["findings"]],
    }


@app.get("/reports")
def list_reports() -> dict[str, Any]:
    store = _store()
    return {
        "summary": store.summary(),
        "reports": [
            {
                "report_id": row["report_id"],
                "case_id": row["case_id"],
                "version": row["version"],
                "status": row["status"],
                "item_count": row["item_count"],
                "items": row["item_count"],
                "blocking": row["blocking"],
                "stations": row["facts"]["counts"]["warehouses"],
                "warehouses": row["facts"]["counts"]["warehouses"],
                "anomalous": row["facts"]["counts"]["problem"],
                "rate": row["facts"]["anchors"]["aged_text"],
                "updated_at": row["updated_at"],
            }
            for row in store.list()
        ],
    }


@app.get("/reports/{report_id}")
def get_report(report_id: str) -> dict[str, Any]:
    row = _row_or_404(report_id)
    return {
        "report_id": row["report_id"],
        "case_id": row["case_id"],
        "version": row["version"],
        "status": row["status"],
        "input_sha256": row["input_sha256"],
        "proof": row["proof"],
        "payload": row["payload"],
        "marks": row["marks"],
        "edits": row["edits"],
        "gate": row["marks"],
        "counts": row["facts"]["counts"],
        "facts": {
            "totals": row["facts"]["totals"],
            "counts": row["facts"]["counts"],
            "verdict": row["facts"]["verdict"],
            "anchors": row["facts"]["anchors"],
        },
    }


@app.get("/reports/{report_id}/page", response_class=HTMLResponse)
def report_page(request: Request, report_id: str) -> HTMLResponse:
    row = _row_or_404(report_id)
    return templates.TemplateResponse(
        request=request,
        name="card.html",
        context={
            "row": row,
            "spec": spec,
            "report_id": row["report_id"],
            "version": row["version"],
            "status": row["status"],
            "gate_passed": (row.get("marks") or {}).get("passed", False),
            "counts": row["facts"]["counts"],
            "warehouses": row["facts"]["warehouses"],
            "items": row["facts"]["items"],
            "verdict": row["facts"]["verdict"],
            "markdown": row["markdown"],
            "marks": row.get("marks") or {},
        },
    )


@app.get("/reports/{report_id}/sheet", response_class=PlainTextResponse)
def report_sheet(report_id: str) -> PlainTextResponse:
    row = _row_or_404(report_id)
    return PlainTextResponse(row["markdown"], media_type="text/markdown; charset=utf-8")


@app.post("/reports/{report_id}/edits")
def edit_report(report_id: str, patch: dict[str, Any]) -> dict[str, Any]:
    try:
        record = engine.apply_edits(report_id, patch, store=_store())
    except ReportNotFound as exc:
        raise HTTPException(status_code=404, detail=f"unknown report: {report_id}") from exc
    except ConfirmedVersionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except TamperError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except EditsRejected as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {
        "report_id": record["report_id"],
        "version": record["version"],
        "status": record["status"],
        "gate": {"passed": record["marks"]["passed"], "checks": record["marks"]["checks_count"]},
    }


@app.post("/reports/{report_id}/confirm")
def confirm_report(report_id: str) -> dict[str, Any]:
    try:
        record = engine.confirm_report(report_id, store=_store())
    except ReportNotFound as exc:
        raise HTTPException(status_code=404, detail=f"unknown report: {report_id}") from exc
    except TamperError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {
        "report_id": record["report_id"],
        "version": record["version"],
        "status": record["status"],
        "proof": record["proof"],
    }


@app.get("/sample")
def sample() -> dict[str, Any]:
    if not SAMPLE.exists():
        raise HTTPException(status_code=404, detail="sample case missing")
    return json.loads(SAMPLE.read_text(encoding="utf-8"))


@app.get("/healthz")
def healthz() -> dict[str, str]:
    return {"status": "ok", "version": __version__}


@app.get("/workbench", response_class=HTMLResponse)
def workbench_page(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(
        request=request,
        name="workbench.html",
        context={"title": "工作台", "summary": _store().summary()},
    )


@app.get("/intake", response_class=HTMLResponse)
def intake_page(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(
        request=request, name="intake.html", context={"title": "录入"}
    )


@app.get("/reports-page", response_class=HTMLResponse)
def reports_page(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(
        request=request,
        name="reports.html",
        context={"title": "报告", "summary": _store().summary(), "rows": _store().list()},
    )


@app.get("/agent", response_class=HTMLResponse)
def agent_page(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(
        request=request, name="agent.html", context={"title": "Agent 执行"}
    )


@app.post("/agent/reports")
def agent_reports(case: dict[str, Any]) -> dict[str, Any]:
    try:
        record = agent.run_agent_report(case, store=_store())
    except (CaseValidationError, FactsError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except PlanError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except ModelConfigError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except GateFailure as exc:
        raise HTTPException(
            status_code=409,
            detail={
                "message": "gate failed",
                "failed": exc.gate["failed"],
                "report_id": exc.record["report_id"],
            },
        ) from exc
    except (ModelTimeout, ModelHTTPError, ModelOutputError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    summary = record["agent_plan"]["summary"]
    return {
        "report_id": record["report_id"],
        "status": record["status"],
        "steps": summary["step_count"],
        "tools": summary["tools"],
        "tool_calls": summary["tool_calls"],
        "plan_sha256": record["plan_sha256"],
        "final_sha256": record["final_sha256"],
        "page": f"/reports/{record['report_id']}/page",
    }


@app.post("/agent/run")
def agent_run(case: dict[str, Any]) -> dict[str, Any]:
    response = agent_reports(case)
    return {
        "report_id": response["report_id"],
        "status": response["status"],
        "plan": {"steps": response["steps"], "tools": response["tools"]},
        "plan_sha256": response["plan_sha256"],
        "final_sha256": response["final_sha256"],
    }


@app.post("/agent/{report_id}/confirm")
def agent_confirm(report_id: str) -> dict[str, Any]:
    try:
        record = agent.confirm_agent(report_id, store=_store())
    except ReportNotFound as exc:
        raise HTTPException(status_code=404, detail=f"unknown report: {report_id}") from exc
    except TamperError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {
        "report_id": record["report_id"],
        "status": record["status"],
        "plan_sha256": record.get("plan_sha256", ""),
    }


@app.get("/settings", response_class=HTMLResponse)
def settings_page(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(
        request=request,
        name="settings.html",
        context={"title": "设置", "settings": ai_settings.settings_view()},
    )


@app.get("/settings/api")
def settings_api() -> dict[str, Any]:
    return ai_settings.settings_view()


@app.post("/settings/api")
def settings_save(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        result = ai_settings.save_settings(
            str(payload.get("base_url", "")),
            str(payload.get("model", "")),
            payload.get("api_key"),
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return result


@app.post("/settings/test")
def settings_test() -> dict[str, Any]:
    try:
        return ai_settings.probe_saved()
    except ModelConfigError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.delete("/settings/key")
def settings_clear_key() -> dict[str, Any]:
    return ai_settings.clear_key()


@app.get("/about", response_class=HTMLResponse)
def about_page(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(
        request=request,
        name="about.html",
        context={
            "title": "边界与可靠性",
            "difference": spec.DIFFERENCE,
            "gate_checks": spec.GATE_CHECKS,
        },
    )


