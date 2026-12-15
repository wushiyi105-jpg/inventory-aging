"""SQLite store for inventory disposal plans and their complete provenance."""
from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS inventory_sheets (
    report_id TEXT PRIMARY KEY,
    case_id TEXT NOT NULL,
    title TEXT NOT NULL,
    sources TEXT NOT NULL,
    input_sha256 TEXT NOT NULL,
    version INTEGER NOT NULL,
    status TEXT NOT NULL,
    item_count INTEGER NOT NULL,
    blocking INTEGER NOT NULL,
    payload TEXT NOT NULL,
    facts TEXT NOT NULL,
    marks TEXT NOT NULL,
    markdown TEXT NOT NULL,
    proof TEXT NOT NULL,
    edits TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    case_json TEXT NOT NULL DEFAULT '{}',
    draft TEXT NOT NULL DEFAULT '{}',
    original_output TEXT NOT NULL DEFAULT '{}',
    model_output TEXT NOT NULL DEFAULT '{}',
    gate TEXT NOT NULL DEFAULT '{}',
    plan TEXT NOT NULL DEFAULT 'null',
    digests TEXT NOT NULL DEFAULT '{}',
    stage TEXT NOT NULL DEFAULT 'base',
    render_status TEXT NOT NULL DEFAULT '',
    edited INTEGER NOT NULL DEFAULT 0,
    edit_log TEXT NOT NULL DEFAULT '[]',
    model_meta TEXT NOT NULL DEFAULT '{}'
)
"""

_EXTRA_COLUMNS = {
    "case_json": "TEXT NOT NULL DEFAULT '{}'",
    "draft": "TEXT NOT NULL DEFAULT '{}'",
    "original_output": "TEXT NOT NULL DEFAULT '{}'",
    "model_output": "TEXT NOT NULL DEFAULT '{}'",
    "gate": "TEXT NOT NULL DEFAULT '{}'",
    "plan": "TEXT NOT NULL DEFAULT 'null'",
    "digests": "TEXT NOT NULL DEFAULT '{}'",
    "stage": "TEXT NOT NULL DEFAULT 'base'",
    "render_status": "TEXT NOT NULL DEFAULT ''",
    "edited": "INTEGER NOT NULL DEFAULT 0",
    "edit_log": "TEXT NOT NULL DEFAULT '[]'",
    "model_meta": "TEXT NOT NULL DEFAULT '{}'",
}


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def db_path() -> Path:
    """Resolve the SQLite path from the environment or the build directory."""
    raw = os.environ.get("INVENTORY_AGING_DB") or "build/inventory-aging.sqlite3"
    return Path(raw)


class PlanStore:
    def __init__(self, path: Path | str | None = None) -> None:
        self.path = Path(path) if path is not None else db_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self.path)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute(SCHEMA)
        self._migrate()
        self._conn.commit()

    def _migrate(self) -> None:
        columns = {
            row["name"]
            for row in self._conn.execute("PRAGMA table_info(inventory_sheets)").fetchall()
        }
        for name, definition in _EXTRA_COLUMNS.items():
            if name not in columns:
                self._conn.execute(
                    f"ALTER TABLE inventory_sheets ADD COLUMN {name} {definition}"
                )

    def save(self, record: dict[str, Any]) -> None:
        self._conn.execute(
            """
            INSERT INTO inventory_sheets (report_id, case_id, title, sources, input_sha256,
                                          version, status, item_count, blocking, payload, facts,
                                          marks, markdown, proof, edits, updated_at,
                                          case_json, draft, original_output, model_output, gate,
                                          plan, digests, stage, render_status, edited, edit_log,
                                          model_meta)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                    ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(report_id) DO UPDATE SET
                case_id=excluded.case_id,
                title=excluded.title,
                sources=excluded.sources,
                input_sha256=excluded.input_sha256,
                version=excluded.version,
                status=excluded.status,
                item_count=excluded.item_count,
                blocking=excluded.blocking,
                payload=excluded.payload,
                facts=excluded.facts,
                marks=excluded.marks,
                markdown=excluded.markdown,
                proof=excluded.proof,
                edits=excluded.edits,
                updated_at=excluded.updated_at,
                case_json=excluded.case_json,
                draft=excluded.draft,
                original_output=excluded.original_output,
                model_output=excluded.model_output,
                gate=excluded.gate,
                plan=excluded.plan,
                digests=excluded.digests,
                stage=excluded.stage,
                render_status=excluded.render_status,
                edited=excluded.edited,
                edit_log=excluded.edit_log,
                model_meta=excluded.model_meta
            """,
            (
                record["report_id"],
                record["case_id"],
                record.get("title", ""),
                json.dumps(record.get("sources", []), ensure_ascii=False),
                record["input_sha256"],
                record["version"],
                record["status"],
                record["item_count"],
                record["blocking"],
                json.dumps(record["payload"], ensure_ascii=False),
                json.dumps(record["facts"], ensure_ascii=False),
                json.dumps(record.get("marks", {}), ensure_ascii=False),
                record["markdown"],
                record["proof"],
                json.dumps(record.get("edits", record.get("edit_log", [])), ensure_ascii=False),
                _now(),
                json.dumps(record.get("case", {}), ensure_ascii=False),
                json.dumps(record.get("draft", {}), ensure_ascii=False),
                json.dumps(record.get("original_output", {}), ensure_ascii=False),
                json.dumps(record.get("model_output", {}), ensure_ascii=False),
                json.dumps(record.get("gate", {}), ensure_ascii=False),
                json.dumps(record.get("plan"), ensure_ascii=False),
                json.dumps(record.get("digests", {}), ensure_ascii=False),
                record.get("stage", "base"),
                record.get("render_status", ""),
                1 if record.get("edited") else 0,
                json.dumps(record.get("edit_log", []), ensure_ascii=False),
                json.dumps(record.get("model_meta", {}), ensure_ascii=False),
            ),
        )
        self._conn.commit()

    def get(self, report_id: str) -> dict[str, Any] | None:
        row = self._conn.execute(
            "SELECT * FROM inventory_sheets WHERE report_id = ?", (report_id,)
        ).fetchone()
        return self._row(row) if row else None

    def list(self) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT * FROM inventory_sheets ORDER BY updated_at DESC"
        ).fetchall()
        return [self._row(row) for row in rows]

    def summary(self) -> dict[str, Any]:
        row = self._conn.execute(
            "SELECT COUNT(*) AS total, SUM(status = 'confirmed') AS confirmed, "
            "AVG(item_count) AS avg_items, SUM(blocking) AS blocking FROM inventory_sheets"
        ).fetchone()
        return {
            "sheets": int(row["total"] or 0),
            "confirmed": int(row["confirmed"] or 0),
            "avg_items": round(float(row["avg_items"] or 0), 1),
            "blocking": int(row["blocking"] or 0),
        }

    def close(self) -> None:
        """Close the SQLite connection (notably useful on Windows tests)."""
        self._conn.close()

    @staticmethod
    def _row(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "report_id": row["report_id"],
            "case_id": row["case_id"],
            "title": row["title"],
            "sources": json.loads(row["sources"]),
            "input_sha256": row["input_sha256"],
            "version": row["version"],
            "status": row["status"],
            "item_count": row["item_count"],
            "blocking": row["blocking"],
            "payload": json.loads(row["payload"]),
            "facts": json.loads(row["facts"]),
            "marks": json.loads(row["marks"]),
            "markdown": row["markdown"],
            "proof": row["proof"],
            "edits": json.loads(row["edits"]),
            "updated_at": row["updated_at"],
            "case": json.loads(row["case_json"]),
            "draft": json.loads(row["draft"]),
            "original_output": json.loads(row["original_output"]),
            "model_output": json.loads(row["model_output"]),
            "gate": json.loads(row["gate"]),
            "plan": json.loads(row["plan"]),
            "digests": json.loads(row["digests"]),
            "stage": row["stage"],
            "render_status": row["render_status"],
            "edited": bool(row["edited"]),
            "edit_log": json.loads(row["edit_log"]),
            "model_meta": json.loads(row["model_meta"]),
        }


__all__ = ["PlanStore", "db_path"]