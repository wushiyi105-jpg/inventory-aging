"""Typer command line for inventory_aging."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console

from inventory_aging import __version__
from inventory_aging.domain.engine import (
    CaseValidationError,
    ConfirmedVersionError,
    EditsRejected,
    FactsError,
    GateFailure,
    ReportNotFound,
    TamperError,
    apply_edits,
    build_draft,
    confirm_report,
    load_case,
    run_report,
)
from inventory_aging.domain.model import (
    ModelConfig,
    ModelConfigError,
    ModelHTTPError,
    ModelOutputError,
    ModelTimeout,
)
from inventory_aging.domain.store import PlanStore

app = typer.Typer(help="库存呆滞：库存处置建议单")
console = Console()

FAILURE_CODES = {
    CaseValidationError: 2,
    ModelConfigError: 3,
    FactsError: 2,
    ModelTimeout: 4,
    ModelHTTPError: 4,
    ModelOutputError: 5,
    GateFailure: 5,
    EditsRejected: 6,
    ConfirmedVersionError: 6,
    ReportNotFound: 7,
    TamperError: 8,
}


def _store(db: Path | None) -> PlanStore:
    return PlanStore(db)


@app.command()
def intake(
    input_path: Annotated[Path, typer.Option("--input", "-i", exists=True, dir_okay=False)],
    out: Annotated[Path, typer.Option("--out", "-o", dir_okay=False)],
) -> None:
    """Validate a case and write a model-pending draft."""
    try:
        case = load_case(input_path)
        draft = build_draft(case)
    except (CaseValidationError, json.JSONDecodeError, OSError) as exc:
        console.print(f"[red]输入无效：{exc}[/red]")
        raise typer.Exit(2) from exc
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(draft, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    console.print(f"[green]已写出草稿：{out}[/green]")
    console.print("状态：model_pending（尚未调用运行时模型）")


@app.command()
def run(
    input_path: Annotated[Path, typer.Option("--input", "-i", exists=True, dir_okay=False)],
    db: Annotated[Path | None, typer.Option("--db", dir_okay=False)] = None,
) -> None:
    """Score disposals, call the runtime model and store a disposal plan."""
    try:
        case = load_case(input_path)
        record, gate = run_report(case, config=ModelConfig.from_env(), store=_store(db))
    except Exception as exc:  # noqa: BLE001 - mapped to explicit exit codes
        code = next((value for kind, value in FAILURE_CODES.items() if isinstance(exc, kind)), 1)
        console.print(f"[red]生成失败（退出 {code}）：{exc}[/red]")
        raise typer.Exit(code) from exc
    console.print(f"[green]建议单 {record['report_id']} 已保存（v{record['version']}）[/green]")
    console.print(f"门禁 {gate['checks_count']} 项，未通过 {len(gate['failed'])} 项")
    console.print(
        f"候选处置 {record['facts']['counts']['items']} 条，优先执行 {record['blocking']} 条"
    )


@app.command()
def show(
    report_id: Annotated[str, typer.Option("--report-id", "-r")],
    db: Annotated[Path | None, typer.Option("--db", dir_okay=False)] = None,
) -> None:
    """Print one stored disposal plan."""
    row = _store(db).get(report_id)
    if row is None:
        console.print(f"[red]未找到建议单：{report_id}[/red]")
        raise typer.Exit(7)
    console.print(row["markdown"])


@app.command()
def export(
    report_id: Annotated[str, typer.Option("--report-id", "-r")],
    out: Annotated[Path, typer.Option("--out", "-o", dir_okay=False)],
    db: Annotated[Path | None, typer.Option("--db", dir_okay=False)] = None,
) -> None:
    """Export the stored markdown plan."""
    row = _store(db).get(report_id)
    if row is None:
        console.print(f"[red]未找到建议单：{report_id}[/red]")
        raise typer.Exit(7)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(row["markdown"], encoding="utf-8")
    console.print(f"[green]已导出：{out}[/green]")


@app.command()
def revise(
    report_id: Annotated[str, typer.Option("--report-id", "-r")],
    patch_path: Annotated[Path, typer.Option("--patch", exists=True, dir_okay=False)],
    db: Annotated[Path | None, typer.Option("--db", dir_okay=False)] = None,
) -> None:
    """Apply a JSON edit patch and re-run the gates."""
    try:
        patch = json.loads(patch_path.read_text(encoding="utf-8"))
        record = apply_edits(report_id, patch, store=_store(db))
    except Exception as exc:  # noqa: BLE001
        code = next((value for kind, value in FAILURE_CODES.items() if isinstance(exc, kind)), 1)
        console.print(f"[red]改稿失败（退出 {code}）：{exc}[/red]")
        raise typer.Exit(code) from exc
    console.print(f"[green]已生成新版本 {record['report_id']}（v{record['version']}）[/green]")


@app.command()
def confirm(
    report_id: Annotated[str, typer.Option("--report-id", "-r")],
    db: Annotated[Path | None, typer.Option("--db", dir_okay=False)] = None,
) -> None:
    """Verify the digest and lock the plan."""
    try:
        record = confirm_report(report_id, store=_store(db))
    except Exception as exc:  # noqa: BLE001
        code = next((value for kind, value in FAILURE_CODES.items() if isinstance(exc, kind)), 1)
        console.print(f"[red]确认失败（退出 {code}）：{exc}[/red]")
        raise typer.Exit(code) from exc
    console.print(f"[green]建议单 {record['report_id']} 已确认锁定[/green]")


@app.command()
def history(
    db: Annotated[Path | None, typer.Option("--db", dir_okay=False)] = None,
) -> None:
    """List stored plans and summary counters."""
    store = _store(db)
    rows = store.list()
    if not rows:
        console.print("暂无建议单")
        return
    for row in rows:
        console.print(
            f"{row['report_id']} v{row['version']} {row['status']} "
            f"候选 {row['facts']['counts']['items']} 条 优先 {row['blocking']} 条"
        )
    console.print(f"汇总：{json.dumps(store.summary(), ensure_ascii=False)}")


@app.command()
def doctor() -> None:
    """Report package and sample availability."""
    sample = Path(__file__).resolve().parents[2] / "examples" / "inventory-aging-case.json"
    console.print(f"package=inventory_aging version={__version__}")
    console.print(f"sample={'ok' if sample.exists() else 'missing'} path={sample}")
    if not sample.exists():
        raise typer.Exit(1)


if __name__ == "__main__":
    app()
