# AI CEO Decision OS (v2)

A clean, SQLite-backed product research, landed-cost economics, supplier quote comparison, product lifecycle, and owner approval system built with FastAPI.

> For the full long-term vision, see [docs/MASTER_BLUEPRINT.md](docs/MASTER_BLUEPRINT.md).  
> For honest build status, see [docs/IMPLEMENTATION_TRACKER.md](docs/IMPLEMENTATION_TRACKER.md).  
> For intentionally parked heavy systems, see [docs/FUTURE_BACKLOG.md](docs/FUTURE_BACKLOG.md).

## What Works Today (v2 Foundation)
- **Real Unit Economics / Landed Cost Engine** ([app/finance.py](app/finance.py)): unit cost, shipping, customs, taxes, platform/payment fees, ad CAC, return/RTO provision, net profit, margin %, and ROI %.
- **Bounded 0–100 Scoring & Hard Guardrails** ([app/scoring.py](app/scoring.py)):
  - Scores are strictly clamped to `0–100` (fixes the legacy unbounded negative competition bug).
  - Loss-making products (`net_profit <= 0`) are **always `REJECT`**.
  - Missing demand is stored as `NULL` (`unavailable`) — **never faked as `30`**.
  - Recommends a fulfilment model (`inventory_resale`, `supplier_direct`, or `marketplace_affiliate`).
- **Product Lifecycle Protection** ([app/lifecycle.py](app/lifecycle.py)): `TESTING → GROWING → STABLE → WEAK → REMOVE_CANDIDATE`. Blocks premature removal until 3 optimization attempts are logged (or the product is loss-making / explicitly forced).
- **Supplier Quote Comparison**: Attach multiple supplier quotes per product, compare true landed cost & reliability, and auto-re-evaluate.
- **Owner Approval Gate & Spending Limit**: Auto-purchasing is locked. Approvals above `owner_spending_limit` or on loss-making products are rejected with clear errors.
- **SQLite Persistence (WAL mode)** ([app/db.py](app/db.py)): Replaces the legacy race-conditioned `data.json`, with idempotency keys on evaluations, decisions, and missions.
- **Owner Approval Dashboard UI** ([app/static/](app/static/)): Served directly at `/` with live landed-cost preview, CSV import, lifecycle board, supplier quote table, and guardrail settings.
- **Backwards-compatible endpoints**: `/analyze`, `/analyze-bulk`, `/auto-products`, and `/logs` remain available and now run on the fixed engine + SQLite.

## Quickstart

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env  # optional
uvicorn main:app --reload
```

Open:
- Dashboard UI: `http://127.0.0.1:8000/`
- API Docs (Swagger): `http://127.0.0.1:8000/docs`

## Running Tests

```bash
pip install -r requirements-dev.txt
pytest -q
```

## Notes on Reality
- This is **not** a magic push-button autonomous business. Official marketplace/supplier integrations, payment reconciliation, and live LLM reasoning keys are tracked as next steps in [docs/IMPLEMENTATION_TRACKER.md](docs/IMPLEMENTATION_TRACKER.md).
- Legacy `data.json` has been removed from the active tree (still accessible in git history).
