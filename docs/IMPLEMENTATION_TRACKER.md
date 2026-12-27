# Implementation Tracker

Last updated: 2026-12-27 (v2.1 Production Ops & Hardening)

Status legend:
- `DONE` — Implemented and verified with automated tests
- `READY_FOR_KEYS` — Code complete and honest; requires user's external API credentials to activate live traffic
- `BACKLOG` — Intentionally deferred (see [FUTURE_BACKLOG.md](FUTURE_BACKLOG.md))

## Audit Fixes (Replaced Legacy Prototype)
| Item | Previous State | Current State | Status |
|---|---|---|---|
| `.gitignore` | UTF-16 LE with duplicate entries | Clean UTF-8 ignoring DB/secrets/cache | `DONE` |
| Dependencies | Missing `requirements.txt` | `requirements.txt` & `requirements-dev.txt` | `DONE` |
| Storage | `data.json` (3,474 lines, 434 duplicates, race condition) | SQLite (WAL mode, FK constraints, unique idempotency keys) | `DONE` |
| Demand Engine | Bare `except` returning hardcoded `30` (94.2% fake) | Keyword normalizer + optional `pytrends`; returns `NULL` when unavailable | `DONE` |
| Scoring Math | Unbounded score (>100), unused `profit`/`comp_score` | Strictly 0–100 clamped + margin/ROI/supplier/risk + hard guardrails | `DONE` |
| Unit Economics | `selling_price - cost` only | Full Landed Cost + Return Provision + Net Profit + Margin % + ROI % | `DONE` |
| Scheduler | Duplicate `run_scheduler()` + deprecated `on_event("startup")` | FastAPI `lifespan`, opt-in `AUTO_SCAN_ENABLED=false` default | `DONE` |
| Legacy `fakestoreapi` dummy feed | Hardcoded 5 dummy items, fake 40% margin | Replaced with CSV import, manual entry, quotes, and official Shopify connector | `DONE` |

## Completed v2 / v2.1 Modules
| Module | Details | Status |
|---|---|---|
| Real Finance & Landed Cost (`app/finance.py`) | Cost, shipping, customs, taxes, fees, ads, return provision, margin %, ROI % | `DONE` |
| Scoring & Guardrails (`app/scoring.py`) | 0–100 clamped score, confidence, loss rejection, missing-data `SELL` cap | `DONE` |
| Product Lifecycle (`app/lifecycle.py`) | `TESTING → GROWING → STABLE → WEAK → REMOVE_CANDIDATE` + 3-attempt protection | `DONE` |
| Supplier Quote Comparison (`app/db.py`, `app/api.py`) | Multi-quote landed cost & reliability ranking, auto-re-evaluation | `DONE` |
| Owner Approval Gate & Spending Limit | Approve/Reject/Optimize with hard spending-limit enforcement + audit log | `DONE` |
| Orders, Refunds & Actual P&L Ledger | Idempotent orders, refund math, extra expenses, Estimated vs Actual variance | `DONE` |
| CSV Import & CSV Export | Import products CSV + export `/api/export/products.csv` & `/api/export/orders.csv` | `DONE` |
| Safe SQLite Online Backup (`POST /api/admin/backup`) | Consistent snapshot using `sqlite3.Connection.backup()` | `DONE` |
| Currency FX Helper (`app/fx.py`) | Explicit reference baseline conversion + optional live FX refresh endpoint | `DONE` |
| Optional Owner API Auth (`app/auth.py`) | Constant-time `OWNER_API_KEY` guard protecting API routes when configured | `DONE` |
| Daily Digest & Alert Delivery (`app/alerts.py`) | Preview + Telegram / Webhook / SMTP Email dispatch | `READY_FOR_KEYS` |
| AI CEO Reasoning (`app/reasoning.py`) | Deterministic offline brief + optional Gemini/OpenAI HTTP hooks | `READY_FOR_KEYS` |
| Shopify Admin API Connector (`app/connectors.py`) | Official REST import; Amazon SP-API & IndiaMART marked honestly as requiring seller keys | `READY_FOR_KEYS` |
| Docker, Compose & GitHub Actions CI | Non-root `Dockerfile`, `docker-compose.yml`, `.github/workflows/ci.yml` | `DONE` |
| Owner Approval Dashboard UI (`app/static/`) | 5 tabs including Orders & P&L, Daily Digest, Exports, Backup, and Integration Status | `DONE` |
| Automated Tests (`tests/test_core.py`) | Unit + DB + guardrail + P&L + digest + FX + backup + auth tests | `DONE` |
