# Implementation Tracker

Last updated: 2026-12-26 (v2 Foundation Rebuild)

Status legend:
- `DONE` — Implemented and verified with automated tests
- `PARTIAL` — Working foundation in place; external integration or scale layer pending
- `PLANNED` — Next logical milestone
- `BACKLOG` — Intentionally deferred (see [FUTURE_BACKLOG.md](FUTURE_BACKLOG.md))

## Audit Fixes (Replaced Legacy Prototype)
| Item | Previous State | Current State | Status |
|---|---|---|---|
| `.gitignore` | UTF-16 LE with duplicate entries | Clean UTF-8 ignoring DB/secrets/cache | `DONE` |
| Dependencies | Missing `requirements.txt` | `requirements.txt` & `requirements-dev.txt` | `DONE` |
| Storage | `data.json` (3,474 lines, 434 duplicates, race condition) | SQLite (WAL mode, FK constraints, unique idempotency keys) | `DONE` |
| Demand Engine | Bare `except` returning hardcoded `30` (94.2% fake) | Keyword normalizer + optional `pytrends`; returns `NULL` when unavailable | `DONE` |
| Scoring Math | Unbounded score (>100), unused `profit`/`comp_score` | Strictly 0–100 clamped + margin/ROI/supplier/risk + hard loss guardrail | `DONE` |
| Unit Economics | `selling_price - cost` only | Full Landed Cost + Return Provision + Net Profit + Margin % + ROI % | `DONE` |
| Scheduler | Duplicate `run_scheduler()` + deprecated `on_event("startup")` | FastAPI `lifespan`, opt-in `AUTO_SCAN_ENABLED=false` default | `DONE` |
| Legacy `fakestoreapi` dummy feed | Hardcoded 5 dummy items, fake 40% margin | Replaced with real CSV import, manual entry, and supplier quote model | `DONE` |

## Phase 1 & Core Phase 2 Modules
| Module | Details | Status |
|---|---|---|
| Real Finance & Landed Cost Engine (`app/finance.py`) | Cost, shipping, customs, taxes, platform/payment fees, ads, return provision, margin %, ROI % | `DONE` |
| Scoring, Guardrails & Business Model (`app/scoring.py`) | Bounded 0–100 score, confidence score, evidence reasons, loss rejection, business model recommendation | `DONE` |
| Product Lifecycle Engine (`app/lifecycle.py`) | `TESTING`, `GROWING`, `STABLE`, `WEAK`, `REMOVE_CANDIDATE` + optimization logs | `DONE` |
| Supplier Quote Comparison (`app/db.py`, `app/api.py`) | Store multiple quotes per product, compare landed cost & reliability, link to scoring | `DONE` |
| Owner Approval Gate & Spending Limit | Approve/Reject/Optimize actions with hard `owner_spending_limit` enforcement + audit log | `DONE` |
| Idempotent Mission Tracking | Unique `idempotency_key` on evaluations, decisions, and missions | `DONE` |
| CSV Import Adapter (`app/sources.py`) | Validates rows, supports both legacy 5-col CSV and extended landed-cost CSV | `DONE` |
| AI CEO Reasoning Layer (`app/reasoning.py`) | Deterministic evidence-backed brief + optional Gemini/OpenAI zero-dep HTTP hooks with honest fallback | `DONE` |
| Owner Approval Dashboard UI (`app/static/`) | Opportunities, Lifecycle Board, Supplier Quotes, **Orders & P&L**, Decisions & Settings | `DONE` |
| Orders, Refunds & Actual P&L Ledger (`app/db.py`, `app/api.py`) | Idempotent orders, refund/return profit math, extra expenses, Estimated vs Actual variance per product | `DONE` |
| Automated Tests (`tests/`) | Unit + DB + API integration tests covering math, guardrails, lifecycle, CSV, approvals, P&L, LLM fallback | `DONE` |
| Live Marketplace / Supplier APIs | Amazon/Flipkart/Shopify/IndiaMART official connectors | `PLANNED` |
| Notifications / Alerts | Daily digest via email/Telegram/webhook | `PLANNED` |
