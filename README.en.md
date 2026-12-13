# inventory-aging · inventory ageing

Turn an ageing stock list into a schedulable **inventory disposal plan**: code first computes
ageing buckets, locked capital, demand coverage and business constraints, decides one action per
SKU (clear / transfer / stop-purchase / pending), and scores urgency; the runtime model then picks
the items to execute this round and writes the execution order, steps and conclusion.

## Core model task

> Choose clear / transfer / stop-purchase / pending disposal from ageing and business constraints

The model only selects and explains. Actions, quantities, scores and ordering are computed by code
and cannot be rewritten.

## Hard rules (code side)

1. Ageing buckets at 30 / 90 / 180 / 365 days; bucket factor x 40 gives the ageing evidence score.
2. Remaining shelf life <= 45 days, age >= 365 days, or coverage >= 18 months locks the action to **clear**.
3. Coverage > 6 months: **transfer** when the target warehouse can absorb 40% of the surplus within
   three months and the transfer net gain is positive; otherwise **stop-purchase**.
4. Quality hold, custom-only parts and expired shelf life go to **pending** for a quality or business owner.
5. Score >= 60, or a clear item with <= 30 days of shelf life, is **priority** and never skipped for
   a low total score.
6. Four evidence parts add up to the candidate total: ageing 40 / capital 30 / coverage 20 / constraints 10.

## Quick start

```bash
pip install -e ".[dev]"
inventory_aging intake --input examples/inventory-aging-case.json --out build/draft.json
inventory_aging run --input examples/inventory-aging-case.json
```

The runtime model uses an OpenAI-compatible endpoint and needs three environment variables:
`INVENTORY_AGING_MODEL_BASE_URL`, `INVENTORY_AGING_MODEL_NAME`, `INVENTORY_AGING_MODEL_API_KEY`.
Missing configuration exits with 3, timeouts or unreachable endpoints with 4, invalid output or a
failed gate with 5.

## Commands and endpoints

CLI: `intake` / `run` / `show` / `export` / `revise` / `confirm` / `history` / `doctor`.

Web: `GET /`, `POST /intake`, `POST /reports`, `GET /reports`, `GET /reports/{id}`,
`GET /reports/{id}/page`, `GET /reports/{id}/sheet`, `POST /reports/{id}/edits`,
`POST /reports/{id}/confirm`, `GET /sample`, `GET /healthz`.

## Twenty gates

Seven families: structure (G1), candidate closure (G2), anchors (G3), ledger traceability (G4),
wording (G5), action quality and order (G6), number whitelist (G7). A failed run is stored with
status `gate_failed`; `revise` re-runs all twenty checks and bumps the version.

## Sample

The bundled sample is synthetic: 5 warehouses, 8 SKUs (7 ageing + 1 healthy), 12,780 units,
193,480 CNY book value, of which 180,680 CNY (93.4%) is ageing stock. It yields 7 disposal items:
4 priority (2 clear + 2 pending) and 3 follow-ups (1 transfer + 2 stop-purchase).

## Boundaries

- The plan recommends disposal actions and execution steps; it does not issue scrap orders, post
  accounting entries, or replace quality judgement.
- Synthetic data is for pipeline validation only and does not represent real records.

Arabella Windsor · GitHub @wushiyi105-jpg · BeatrizHeinbach@outlook.com
