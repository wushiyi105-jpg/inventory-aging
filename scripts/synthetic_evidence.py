"""Run the sample case against a local stub model and print evidence facts."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from inventory_aging.domain.engine import run_report  # noqa: E402
from inventory_aging.domain.facts import build_facts  # noqa: E402
from inventory_aging.domain.model import ModelConfig  # noqa: E402
from inventory_aging.domain.store import PlanStore  # noqa: E402
from tests.fixture_model import build_output, envelope  # noqa: E402


def main() -> int:
    case = json.loads((ROOT / "examples" / "inventory-aging-case.json").read_text("utf-8"))
    facts = build_facts(case)
    body = json.dumps(envelope(build_output(facts)), ensure_ascii=False).encode("utf-8")
    seen: list[dict[str, object]] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802
            length = int(self.headers.get("Content-Length", "0"))
            seen.append(json.loads(self.rfile.read(length).decode("utf-8")))
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args: object) -> None:
            return None

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    config = ModelConfig(
        base_url=f"http://127.0.0.1:{server.server_port}/v1",
        api_key="synthetic-key",
        model="synthetic-model",
        timeout=10,
    )
    workdir = Path(tempfile.mkdtemp(prefix="inventory-aging-evidence-"))
    requested = os.environ.get("INVENTORY_AGING_SYNTHETIC_EVIDENCE", "").strip()
    evidence = Path(requested) if requested else workdir / "synthetic-http-evidence.json"
    evidence.parent.mkdir(parents=True, exist_ok=True)
    os.environ["INVENTORY_AGING_SYNTHETIC_EVIDENCE"] = str(evidence)
    try:
        record, gate = run_report(case, config=config, store=PlanStore(workdir / "plans.db"))
    finally:
        server.shutdown()
        server.server_close()

    payload = json.loads(evidence.read_text("utf-8"))
    print(f"report_id={record['report_id']}")
    print(f"gate={gate['passed']} checks={gate['checks_count']} failed={gate['failed']}")
    print(f"http_requests={len(seen)}")
    print(f"counts={payload['counts']}")
    print(f"warehouse_ids={payload['warehouse_ids']}")
    print(f"totals={payload['totals']}")
    print(f"blocking={payload['blocking_ids']}")
    print(f"selected={payload['selected_ids']}")
    print(f"summary_length={payload['summary_length']} findings={payload['findings']}")
    print(f"composition={payload['composition_scores']}")
    print(f"sheet_bytes={payload['sheet_bytes']} evidence_bytes={len(evidence.read_bytes())}")
    print(f"input_sha256={payload['digests']['input_sha256']}")
    print(f"final_sha256={payload['digests']['final_sha256']}")
    if not gate["passed"]:
        print("\n".join(gate["messages"]))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
