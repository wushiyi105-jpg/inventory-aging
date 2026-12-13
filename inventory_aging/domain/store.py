"""SQLite store for inventory disposal plans."""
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
    updated_at TEXT NOT NULL
)
"""


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def db_path() -> Path:
    """Resolve the SQLite path from the environment or the build directory."""
    raw = os.environ.get("INVENTORY_AGING_DB") or "build/inventory-aging.sqlite3"
    return Path(raw)


class PlanStore:
    def __init__(self, db_path: Path | str | None = None) -> None:
        if db_path is None:
            db_path = (
                os.environ.get("INVENTORY_AGING_DB") or "build/inventory-aging.sqlite3"
            )
        self.path = Path(db_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self.path)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute(SCHEMA)
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    def save(self, record: dict[str, Any]) -> None:
        self._conn.execute(
            """
            INSERT INTO inventory_sheets (report_id, case_id, title, sources, input_sha256,
                                          version, status, item_count, blocking, payload, facts,
                                          marks, markdown, proof, edits, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(report_id) DO UPDATE SET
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
                updated_at=excluded.updated_at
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
                json.dumps(record.get("edits", []), ensure_ascii=False),
                _now(),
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
        }


__all__ = ["PlanStore"]
