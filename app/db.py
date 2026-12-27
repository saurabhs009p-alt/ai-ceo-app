"""SQLite persistence layer (WAL mode, foreign keys, idempotency, seed support)."""

from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator, Optional

from app.config import settings
from app.finance import calculate_quote_landed_cost
from app.sources import normalize_keyword, parse_products_csv


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def normalize_name(name: str) -> str:
    return " ".join(name.strip().lower().split())


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS products (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    name_key TEXT NOT NULL UNIQUE,
    category TEXT NOT NULL DEFAULT 'General',
    sku TEXT,
    currency TEXT NOT NULL DEFAULT 'INR',
    business_model TEXT NOT NULL DEFAULT 'inventory_resale',
    lifecycle_stage TEXT NOT NULL DEFAULT 'TESTING',
    optimization_attempts INTEGER NOT NULL DEFAULT 0,
    cost REAL NOT NULL DEFAULT 0,
    selling_price REAL NOT NULL DEFAULT 0,
    shipping_cost REAL NOT NULL DEFAULT 0,
    customs_duty REAL NOT NULL DEFAULT 0,
    taxes REAL NOT NULL DEFAULT 0,
    platform_fee REAL NOT NULL DEFAULT 0,
    payment_fee REAL NOT NULL DEFAULT 0,
    ad_cost REAL NOT NULL DEFAULT 0,
    return_rate_pct REAL NOT NULL DEFAULT 5.0,
    other_cost REAL NOT NULL DEFAULT 0,
    listings INTEGER NOT NULL DEFAULT 0,
    reviews INTEGER NOT NULL DEFAULT 0,
    demand_score REAL,
    demand_source TEXT NOT NULL DEFAULT 'unavailable',
    demand_keyword TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS supplier_quotes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id INTEGER NOT NULL,
    supplier_name TEXT NOT NULL,
    supplier_type TEXT NOT NULL DEFAULT 'wholesaler',
    country TEXT NOT NULL DEFAULT 'India',
    unit_cost REAL NOT NULL,
    shipping_per_unit REAL NOT NULL DEFAULT 0,
    customs_per_unit REAL NOT NULL DEFAULT 0,
    landed_cost REAL NOT NULL,
    moq INTEGER NOT NULL DEFAULT 1,
    lead_time_days INTEGER NOT NULL DEFAULT 7,
    reliability_score REAL NOT NULL DEFAULT 50,
    payment_terms TEXT NOT NULL DEFAULT 'Advance',
    return_policy TEXT NOT NULL DEFAULT 'Defective only',
    currency TEXT NOT NULL DEFAULT 'INR',
    verified INTEGER NOT NULL DEFAULT 0,
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    FOREIGN KEY (product_id) REFERENCES products(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS evaluations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id INTEGER NOT NULL,
    idempotency_key TEXT UNIQUE,
    landed_cost REAL NOT NULL,
    total_cost REAL NOT NULL,
    net_profit REAL NOT NULL,
    margin_pct REAL NOT NULL,
    roi_pct REAL NOT NULL,
    profit_score REAL NOT NULL,
    demand_score_norm REAL NOT NULL,
    competition_score REAL NOT NULL,
    competition_component REAL NOT NULL,
    supplier_bonus REAL NOT NULL,
    risk_penalty REAL NOT NULL,
    total_score REAL NOT NULL,
    confidence_score REAL NOT NULL,
    decision TEXT NOT NULL,
    decision_reasons_json TEXT NOT NULL,
    business_model_recommended TEXT NOT NULL,
    economics_json TEXT NOT NULL,
    brief_json TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'manual',
    created_at TEXT NOT NULL,
    FOREIGN KEY (product_id) REFERENCES products(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS decisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id INTEGER NOT NULL,
    evaluation_id INTEGER,
    owner_action TEXT NOT NULL,
    approved_budget REAL NOT NULL DEFAULT 0,
    note TEXT NOT NULL DEFAULT '',
    idempotency_key TEXT UNIQUE,
    created_at TEXT NOT NULL,
    FOREIGN KEY (product_id) REFERENCES products(id) ON DELETE CASCADE,
    FOREIGN KEY (evaluation_id) REFERENCES evaluations(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS optimization_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id INTEGER NOT NULL,
    action_type TEXT NOT NULL,
    hypothesis TEXT NOT NULL,
    result TEXT NOT NULL DEFAULT 'pending',
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    FOREIGN KEY (product_id) REFERENCES products(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS missions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    mission_key TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    status TEXT NOT NULL,
    payload_json TEXT NOT NULL DEFAULT '{}',
    result_json TEXT NOT NULL DEFAULT '{}',
    error TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_ref TEXT NOT NULL UNIQUE,
    product_id INTEGER NOT NULL,
    channel TEXT NOT NULL DEFAULT 'direct_store',
    quantity INTEGER NOT NULL DEFAULT 1,
    unit_price REAL NOT NULL,
    gross_revenue REAL NOT NULL,
    unit_cost_total REAL NOT NULL,
    platform_fee REAL NOT NULL DEFAULT 0,
    payment_fee REAL NOT NULL DEFAULT 0,
    ad_spend REAL NOT NULL DEFAULT 0,
    refund_amount REAL NOT NULL DEFAULT 0,
    other_cost REAL NOT NULL DEFAULT 0,
    actual_net_profit REAL NOT NULL,
    status TEXT NOT NULL DEFAULT 'PLACED',
    currency TEXT NOT NULL DEFAULT 'INR',
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (product_id) REFERENCES products(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS expenses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id INTEGER,
    category TEXT NOT NULL DEFAULT 'other',
    amount REAL NOT NULL,
    currency TEXT NOT NULL DEFAULT 'INR',
    description TEXT NOT NULL,
    incurred_at TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (product_id) REFERENCES products(id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_evaluations_product ON evaluations(product_id, id DESC);
CREATE INDEX IF NOT EXISTS idx_quotes_product ON supplier_quotes(product_id, landed_cost ASC);
CREATE INDEX IF NOT EXISTS idx_decisions_product ON decisions(product_id, id DESC);
CREATE INDEX IF NOT EXISTS idx_optimizations_product ON optimization_logs(product_id, id DESC);
CREATE INDEX IF NOT EXISTS idx_orders_product ON orders(product_id, id DESC);
CREATE INDEX IF NOT EXISTS idx_expenses_product ON expenses(product_id, id DESC);
"""


class Database:
    def __init__(self, db_path: str | None = None):
        self.db_path = db_path or settings.database_path
        if self.db_path != ":memory:":
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self.init_schema()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, timeout=15.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        if self.db_path != ":memory:":
            conn.execute("PRAGMA journal_mode = WAL")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def init_schema(self) -> None:
        now = utc_now_iso()
        defaults = {
            "default_currency": settings.default_currency,
            "owner_spending_limit": str(settings.owner_spending_limit),
            "min_margin_pct": str(settings.min_margin_pct),
            "auto_scan_enabled": "true" if settings.auto_scan_enabled else "false",
        }
        with self.connect() as conn:
            conn.executescript(SCHEMA_SQL)
            for k, v in defaults.items():
                conn.execute(
                    "INSERT OR IGNORE INTO settings (key, value, updated_at) VALUES (?, ?, ?)",
                    (k, v, now),
                )

    # ---------- SETTINGS ----------
    def get_settings(self) -> dict[str, Any]:
        with self.connect() as conn:
            rows = conn.execute("SELECT key, value FROM settings").fetchall()
        raw = {r["key"]: r["value"] for r in rows}
        return {
            "default_currency": raw.get("default_currency", settings.default_currency),
            "owner_spending_limit": float(raw.get("owner_spending_limit", settings.owner_spending_limit)),
            "min_margin_pct": float(raw.get("min_margin_pct", settings.min_margin_pct)),
            "auto_scan_enabled": raw.get("auto_scan_enabled", "false").lower() == "true",
        }

    def update_settings(self, updates: dict[str, Any]) -> dict[str, Any]:
        now = utc_now_iso()
        with self.connect() as conn:
            for k, v in updates.items():
                if v is None:
                    continue
                str_val = "true" if isinstance(v, bool) and v else ("false" if isinstance(v, bool) else str(v))
                conn.execute(
                    """
                    INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?)
                    ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
                    """,
                    (k, str_val, now),
                )
        return self.get_settings()

    # ---------- PRODUCTS ----------
    def _row_to_product(self, row: sqlite3.Row) -> dict[str, Any]:
        return dict(row)

    def list_products(self) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM products ORDER BY id DESC").fetchall()
        return [self._row_to_product(r) for r in rows]

    def get_product(self, product_id: int) -> Optional[dict[str, Any]]:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone()
        return self._row_to_product(row) if row else None

    def get_product_by_name(self, name: str) -> Optional[dict[str, Any]]:
        key = normalize_name(name)
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM products WHERE name_key = ?", (key,)).fetchone()
        return self._row_to_product(row) if row else None

    def upsert_product(self, data: dict[str, Any], demand_source: Optional[str] = None) -> tuple[dict[str, Any], bool]:
        now = utc_now_iso()
        name = data["name"].strip()
        name_key = normalize_name(name)
        demand = data.get("demand_score")
        src = demand_source or ("manual" if demand is not None else "unavailable")
        keyword = data.get("demand_keyword") or normalize_keyword(name)

        existing = self.get_product_by_name(name)
        if existing:
            updates = {
                "category": data.get("category", existing["category"]),
                "sku": data.get("sku", existing["sku"]),
                "currency": data.get("currency", existing["currency"]).upper(),
                "business_model": data.get("business_model", existing["business_model"]),
                "cost": data.get("cost", existing["cost"]),
                "selling_price": data.get("selling_price", existing["selling_price"]),
                "shipping_cost": data.get("shipping_cost", existing["shipping_cost"]),
                "customs_duty": data.get("customs_duty", existing["customs_duty"]),
                "taxes": data.get("taxes", existing["taxes"]),
                "platform_fee": data.get("platform_fee", existing["platform_fee"]),
                "payment_fee": data.get("payment_fee", existing["payment_fee"]),
                "ad_cost": data.get("ad_cost", existing["ad_cost"]),
                "return_rate_pct": data.get("return_rate_pct", existing["return_rate_pct"]),
                "other_cost": data.get("other_cost", existing["other_cost"]),
                "listings": data.get("listings", existing["listings"]),
                "reviews": data.get("reviews", existing["reviews"]),
                "demand_score": demand if demand is not None else existing["demand_score"],
                "demand_source": src if demand is not None else existing["demand_source"],
                "demand_keyword": keyword,
                "notes": data.get("notes", existing["notes"]),
            }
            return self.update_product(existing["id"], updates) or existing, False

        with self.connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO products (
                    name, name_key, category, sku, currency, business_model, lifecycle_stage,
                    optimization_attempts, cost, selling_price, shipping_cost, customs_duty, taxes,
                    platform_fee, payment_fee, ad_cost, return_rate_pct, other_cost,
                    listings, reviews, demand_score, demand_source, demand_keyword, notes,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, 'TESTING', 0, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    name,
                    name_key,
                    data.get("category", "General"),
                    data.get("sku"),
                    data.get("currency", "INR").upper(),
                    data.get("business_model", "inventory_resale"),
                    float(data.get("cost", 0)),
                    float(data.get("selling_price", 0)),
                    float(data.get("shipping_cost", 0)),
                    float(data.get("customs_duty", 0)),
                    float(data.get("taxes", 0)),
                    float(data.get("platform_fee", 0)),
                    float(data.get("payment_fee", 0)),
                    float(data.get("ad_cost", 0)),
                    float(data.get("return_rate_pct", 5.0)),
                    float(data.get("other_cost", 0)),
                    int(data.get("listings", 0)),
                    int(data.get("reviews", 0)),
                    demand,
                    src,
                    keyword,
                    data.get("notes", ""),
                    now,
                    now,
                ),
            )
            pid = cur.lastrowid
        return self.get_product(int(pid)), True  # type: ignore[return-value]

    def update_product(self, product_id: int, updates: dict[str, Any]) -> Optional[dict[str, Any]]:
        allowed = {
            "name", "category", "sku", "currency", "business_model", "lifecycle_stage",
            "optimization_attempts", "cost", "selling_price", "shipping_cost", "customs_duty",
            "taxes", "platform_fee", "payment_fee", "ad_cost", "return_rate_pct", "other_cost",
            "listings", "reviews", "demand_score", "demand_source", "demand_keyword", "notes",
        }
        filtered = {k: v for k, v in updates.items() if k in allowed}
        if not filtered:
            return self.get_product(product_id)

        if "name" in filtered and filtered["name"] is not None:
            filtered["name_key"] = normalize_name(str(filtered["name"]))
        if "currency" in filtered and filtered["currency"] is not None:
            filtered["currency"] = str(filtered["currency"]).upper()
        filtered["updated_at"] = utc_now_iso()

        set_clause = ", ".join(f"{k} = ?" for k in filtered)
        values = list(filtered.values()) + [product_id]
        with self.connect() as conn:
            conn.execute(f"UPDATE products SET {set_clause} WHERE id = ?", values)
        return self.get_product(product_id)

    def delete_product(self, product_id: int) -> bool:
        with self.connect() as conn:
            cur = conn.execute("DELETE FROM products WHERE id = ?", (product_id,))
        return cur.rowcount > 0

    # ---------- SUPPLIER QUOTES ----------
    def add_quote(self, product_id: int, data: dict[str, Any]) -> dict[str, Any]:
        landed = calculate_quote_landed_cost(
            data["unit_cost"],
            data.get("shipping_per_unit", 0.0),
            data.get("customs_per_unit", 0.0),
        )
        now = utc_now_iso()
        with self.connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO supplier_quotes (
                    product_id, supplier_name, supplier_type, country, unit_cost,
                    shipping_per_unit, customs_per_unit, landed_cost, moq, lead_time_days,
                    reliability_score, payment_terms, return_policy, currency, verified, notes, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    product_id,
                    data["supplier_name"].strip(),
                    data.get("supplier_type", "wholesaler"),
                    data.get("country", "India").strip(),
                    float(data["unit_cost"]),
                    float(data.get("shipping_per_unit", 0)),
                    float(data.get("customs_per_unit", 0)),
                    landed,
                    int(data.get("moq", 1)),
                    int(data.get("lead_time_days", 7)),
                    float(data.get("reliability_score", 50)),
                    data.get("payment_terms", "Advance"),
                    data.get("return_policy", "Defective only"),
                    data.get("currency", "INR").upper(),
                    1 if data.get("verified") else 0,
                    data.get("notes", ""),
                    now,
                ),
            )
            qid = cur.lastrowid
            row = conn.execute("SELECT * FROM supplier_quotes WHERE id = ?", (qid,)).fetchone()
        return self._format_quote(row)

    def _format_quote(self, row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        d["verified"] = bool(d["verified"])
        return d

    def list_quotes(self, product_id: Optional[int] = None) -> list[dict[str, Any]]:
        with self.connect() as conn:
            if product_id is None:
                rows = conn.execute(
                    """
                    SELECT q.*, p.name AS product_name
                    FROM supplier_quotes q
                    JOIN products p ON p.id = q.product_id
                    ORDER BY q.landed_cost ASC, q.reliability_score DESC
                    """
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT * FROM supplier_quotes
                    WHERE product_id = ?
                    ORDER BY verified DESC, landed_cost ASC, reliability_score DESC
                    """,
                    (product_id,),
                ).fetchall()
        return [self._format_quote(r) for r in rows]

    def get_best_quote(self, product_id: int) -> Optional[dict[str, Any]]:
        quotes = self.list_quotes(product_id)
        if not quotes:
            return None
        # Prefer verified quotes, then lower landed cost & higher reliability.
        quotes.sort(key=lambda q: (0 if q["verified"] else 1, q["landed_cost"], -q["reliability_score"]))
        return quotes[0]

    # ---------- EVALUATIONS ----------
    def _format_evaluation(self, row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        d["decision_reasons"] = json.loads(d.pop("decision_reasons_json"))
        d["economics"] = json.loads(d.pop("economics_json"))
        d["brief"] = json.loads(d.pop("brief_json"))
        return d

    def get_evaluation_by_idempotency_key(self, key: str) -> Optional[dict[str, Any]]:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM evaluations WHERE idempotency_key = ?", (key,)).fetchone()
        return self._format_evaluation(row) if row else None

    def save_evaluation(
        self,
        *,
        product_id: int,
        eval_dict: dict[str, Any],
        brief: dict[str, Any],
        source: str = "manual",
        idempotency_key: Optional[str] = None,
    ) -> dict[str, Any]:
        if idempotency_key:
            existing = self.get_evaluation_by_idempotency_key(idempotency_key)
            if existing:
                return existing

        econ = eval_dict["economics"]
        now = utc_now_iso()
        with self.connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO evaluations (
                    product_id, idempotency_key, landed_cost, total_cost, net_profit, margin_pct, roi_pct,
                    profit_score, demand_score_norm, competition_score, competition_component,
                    supplier_bonus, risk_penalty, total_score, confidence_score, decision,
                    decision_reasons_json, business_model_recommended, economics_json, brief_json,
                    source, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    product_id,
                    idempotency_key,
                    econ["landed_cost"],
                    econ["total_cost"],
                    econ["net_profit"],
                    econ["margin_pct"],
                    econ["roi_pct"],
                    eval_dict["profit_score"],
                    eval_dict["demand_score_norm"],
                    eval_dict["competition_score"],
                    eval_dict["competition_component"],
                    eval_dict["supplier_bonus"],
                    eval_dict["risk_penalty"],
                    eval_dict["total_score"],
                    eval_dict["confidence_score"],
                    eval_dict["decision"],
                    json.dumps(eval_dict["decision_reasons"]),
                    eval_dict["business_model_recommended"],
                    json.dumps(econ),
                    json.dumps(brief),
                    source,
                    now,
                ),
            )
            eid = cur.lastrowid
            row = conn.execute("SELECT * FROM evaluations WHERE id = ?", (eid,)).fetchone()
        return self._format_evaluation(row)

    def get_latest_evaluation(self, product_id: int) -> Optional[dict[str, Any]]:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM evaluations WHERE product_id = ? ORDER BY id DESC LIMIT 1",
                (product_id,),
            ).fetchone()
        return self._format_evaluation(row) if row else None

    def list_evaluations(self, limit: int = 100) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT e.*, p.name AS product_name, p.currency AS currency
                FROM evaluations e
                JOIN products p ON p.id = e.product_id
                ORDER BY e.id DESC
                LIMIT ?
                """,
                (max(1, min(limit, 500)),),
            ).fetchall()
        return [self._format_evaluation(r) for r in rows]

    # ---------- DECISIONS (OWNER APPROVAL GATE) ----------
    def save_decision(
        self,
        *,
        product_id: int,
        evaluation_id: Optional[int],
        owner_action: str,
        approved_budget: float,
        note: str,
        idempotency_key: Optional[str] = None,
    ) -> dict[str, Any]:
        if idempotency_key:
            with self.connect() as conn:
                existing = conn.execute(
                    "SELECT * FROM decisions WHERE idempotency_key = ?", (idempotency_key,)
                ).fetchone()
                if existing:
                    return dict(existing)

        now = utc_now_iso()
        with self.connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO decisions (
                    product_id, evaluation_id, owner_action, approved_budget, note, idempotency_key, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (product_id, evaluation_id, owner_action, round(float(approved_budget), 2), note.strip(), idempotency_key, now),
            )
            did = cur.lastrowid
            row = conn.execute("SELECT * FROM decisions WHERE id = ?", (did,)).fetchone()
        return dict(row)

    def list_decisions(self, product_id: Optional[int] = None, limit: int = 100) -> list[dict[str, Any]]:
        with self.connect() as conn:
            if product_id is not None:
                rows = conn.execute(
                    """
                    SELECT d.*, p.name AS product_name
                    FROM decisions d
                    JOIN products p ON p.id = d.product_id
                    WHERE d.product_id = ?
                    ORDER BY d.id DESC
                    LIMIT ?
                    """,
                    (product_id, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT d.*, p.name AS product_name
                    FROM decisions d
                    JOIN products p ON p.id = d.product_id
                    ORDER BY d.id DESC
                    LIMIT ?
                    """,
                    (limit,),
                ).fetchall()
        return [dict(r) for r in rows]

    # ---------- OPTIMIZATION LOGS ----------
    def add_optimization_log(
        self,
        *,
        product_id: int,
        action_type: str,
        hypothesis: str,
        result: str = "pending",
        notes: str = "",
    ) -> dict[str, Any]:
        now = utc_now_iso()
        with self.connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO optimization_logs (product_id, action_type, hypothesis, result, notes, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (product_id, action_type, hypothesis.strip(), result, notes.strip(), now),
            )
            conn.execute(
                "UPDATE products SET optimization_attempts = optimization_attempts + 1, updated_at = ? WHERE id = ?",
                (now, product_id),
            )
            oid = cur.lastrowid
            row = conn.execute("SELECT * FROM optimization_logs WHERE id = ?", (oid,)).fetchone()
        return dict(row)

    def list_optimizations(self, product_id: int) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM optimization_logs WHERE product_id = ? ORDER BY id DESC",
                (product_id,),
            ).fetchall()
        return [dict(r) for r in rows]

    # ---------- MISSIONS ----------
    def upsert_mission(
        self,
        *,
        mission_key: str,
        title: str,
        status: str,
        payload: dict[str, Any] | None = None,
        result: dict[str, Any] | None = None,
        error: Optional[str] = None,
    ) -> dict[str, Any]:
        now = utc_now_iso()
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO missions (mission_key, title, status, payload_json, result_json, error, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(mission_key) DO UPDATE SET
                    status = excluded.status,
                    result_json = excluded.result_json,
                    error = excluded.error,
                    updated_at = excluded.updated_at
                """,
                (
                    mission_key,
                    title,
                    status,
                    json.dumps(payload or {}),
                    json.dumps(result or {}),
                    error,
                    now,
                    now,
                ),
            )
            row = conn.execute("SELECT * FROM missions WHERE mission_key = ?", (mission_key,)).fetchone()
        d = dict(row)
        d["payload"] = json.loads(d.pop("payload_json"))
        d["result"] = json.loads(d.pop("result_json"))
        return d

    def list_missions(self, limit: int = 50) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM missions ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["payload"] = json.loads(d.pop("payload_json"))
            d["result"] = json.loads(d.pop("result_json"))
            out.append(d)
        return out

    # ---------- ORDERS & ACTUAL P&L LEDGER ----------
    @staticmethod
    def _calc_order_profit(
        *,
        status: str,
        gross_revenue: float,
        unit_cost_total: float,
        platform_fee: float,
        payment_fee: float,
        ad_spend: float,
        refund_amount: float,
        other_cost: float,
    ) -> float:
        if status == "CANCELLED":
            # Cancelled orders earn zero sales revenue; keep unrecoverable fees/ads/other.
            return round(-(payment_fee + ad_spend + other_cost), 2)
        return round(gross_revenue - refund_amount - unit_cost_total - platform_fee - payment_fee - ad_spend - other_cost, 2)

    def create_order(self, data: dict[str, Any]) -> tuple[dict[str, Any], bool]:
        now = utc_now_iso()
        qty = max(1, int(data.get("quantity", 1)))
        unit_price = round(float(data["unit_price"]), 2)
        gross_revenue = round(qty * unit_price, 2)
        unit_cost_total = round(float(data["unit_cost_total"]), 2)
        platform_fee = round(float(data.get("platform_fee", 0)), 2)
        payment_fee = round(float(data.get("payment_fee", 0)), 2)
        ad_spend = round(float(data.get("ad_spend", 0)), 2)
        refund_amount = round(float(data.get("refund_amount", 0)), 2)
        other_cost = round(float(data.get("other_cost", 0)), 2)
        status = data.get("status", "PLACED")
        order_ref = (data.get("order_ref") or "").strip()

        if order_ref:
            with self.connect() as conn:
                existing = conn.execute("SELECT * FROM orders WHERE order_ref = ?", (order_ref,)).fetchone()
                if existing:
                    return dict(existing), False
        else:
            order_ref = f"ORD-{int(datetime.now(timezone.utc).timestamp() * 1000)}"

        actual_profit = self._calc_order_profit(
            status=status,
            gross_revenue=gross_revenue,
            unit_cost_total=unit_cost_total,
            platform_fee=platform_fee,
            payment_fee=payment_fee,
            ad_spend=ad_spend,
            refund_amount=refund_amount,
            other_cost=other_cost,
        )

        product = self.get_product(int(data["product_id"]))
        currency = (data.get("currency") or (product["currency"] if product else settings.default_currency)).upper()

        with self.connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO orders (
                    order_ref, product_id, channel, quantity, unit_price, gross_revenue,
                    unit_cost_total, platform_fee, payment_fee, ad_spend, refund_amount,
                    other_cost, actual_net_profit, status, currency, notes, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    order_ref,
                    int(data["product_id"]),
                    data.get("channel", "direct_store"),
                    qty,
                    unit_price,
                    gross_revenue,
                    unit_cost_total,
                    platform_fee,
                    payment_fee,
                    ad_spend,
                    refund_amount,
                    other_cost,
                    actual_profit,
                    status,
                    currency,
                    data.get("notes", ""),
                    now,
                    now,
                ),
            )
            oid = cur.lastrowid
            row = conn.execute(
                """
                SELECT o.*, p.name AS product_name
                FROM orders o JOIN products p ON p.id = o.product_id
                WHERE o.id = ?
                """,
                (oid,),
            ).fetchone()
        return dict(row), True

    def update_order_status(
        self,
        order_id: int,
        *,
        status: str,
        refund_amount: Optional[float] = None,
        notes: Optional[str] = None,
    ) -> Optional[dict[str, Any]]:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
            if not row:
                return None
            existing = dict(row)
            new_refund = round(float(refund_amount), 2) if refund_amount is not None else existing["refund_amount"]
            if status in {"REFUNDED", "RETURNED"} and refund_amount is None and new_refund == 0:
                new_refund = existing["gross_revenue"]
            new_notes = notes if notes is not None else existing["notes"]
            actual_profit = self._calc_order_profit(
                status=status,
                gross_revenue=existing["gross_revenue"],
                unit_cost_total=existing["unit_cost_total"],
                platform_fee=existing["platform_fee"],
                payment_fee=existing["payment_fee"],
                ad_spend=existing["ad_spend"],
                refund_amount=new_refund,
                other_cost=existing["other_cost"],
            )
            conn.execute(
                """
                UPDATE orders SET status = ?, refund_amount = ?, actual_net_profit = ?, notes = ?, updated_at = ?
                WHERE id = ?
                """,
                (status, new_refund, actual_profit, new_notes, utc_now_iso(), order_id),
            )
            updated = conn.execute(
                """
                SELECT o.*, p.name AS product_name
                FROM orders o JOIN products p ON p.id = o.product_id
                WHERE o.id = ?
                """,
                (order_id,),
            ).fetchone()
        return dict(updated) if updated else None

    def list_orders(self, product_id: Optional[int] = None, limit: int = 200) -> list[dict[str, Any]]:
        with self.connect() as conn:
            if product_id is not None:
                rows = conn.execute(
                    """
                    SELECT o.*, p.name AS product_name
                    FROM orders o JOIN products p ON p.id = o.product_id
                    WHERE o.product_id = ?
                    ORDER BY o.id DESC LIMIT ?
                    """,
                    (product_id, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT o.*, p.name AS product_name
                    FROM orders o JOIN products p ON p.id = o.product_id
                    ORDER BY o.id DESC LIMIT ?
                    """,
                    (limit,),
                ).fetchall()
        return [dict(r) for r in rows]

    def create_expense(self, data: dict[str, Any]) -> dict[str, Any]:
        now = utc_now_iso()
        incurred = data.get("incurred_at") or now[:10]
        with self.connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO expenses (product_id, category, amount, currency, description, incurred_at, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    data.get("product_id"),
                    data.get("category", "other"),
                    round(float(data["amount"]), 2),
                    data.get("currency", settings.default_currency).upper(),
                    data["description"].strip(),
                    incurred,
                    now,
                ),
            )
            eid = cur.lastrowid
            row = conn.execute(
                """
                SELECT e.*, p.name AS product_name
                FROM expenses e LEFT JOIN products p ON p.id = e.product_id
                WHERE e.id = ?
                """,
                (eid,),
            ).fetchone()
        return dict(row)

    def list_expenses(self, limit: int = 200) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT e.*, p.name AS product_name
                FROM expenses e LEFT JOIN products p ON p.id = e.product_id
                ORDER BY e.id DESC LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    def get_pnl_summary(self) -> dict[str, Any]:
        orders = self.list_orders(limit=500)
        expenses = self.list_expenses(limit=500)

        active = [o for o in orders if o["status"] != "CANCELLED"]
        delivered = [o for o in orders if o["status"] == "DELIVERED"]
        returned = [o for o in orders if o["status"] in {"RETURNED", "REFUNDED"}]

        gross_revenue = sum(o["gross_revenue"] for o in active)
        total_refunds = sum(o["refund_amount"] for o in active)
        net_revenue = gross_revenue - total_refunds
        cogs = sum(o["unit_cost_total"] for o in active)
        fees_and_ads = sum(o["platform_fee"] + o["payment_fee"] + o["ad_spend"] + o["other_cost"] for o in active)
        order_profit = sum(o["actual_net_profit"] for o in orders)
        extra_expenses = sum(e["amount"] for e in expenses)
        actual_net_profit = order_profit - extra_expenses

        actual_margin_pct = (actual_net_profit / net_revenue * 100.0) if net_revenue > 0 else 0.0
        return_rate_actual = (len(returned) / len(active) * 100.0) if active else 0.0

        # Estimated vs Actual learning variance per product
        by_product: dict[int, dict[str, Any]] = {}
        for o in active:
            pid = o["product_id"]
            bucket = by_product.setdefault(
                pid,
                {"product_id": pid, "product_name": o["product_name"], "currency": o["currency"], "units": 0, "orders": 0, "actual_profit_total": 0.0, "returns": 0},
            )
            bucket["units"] += o["quantity"]
            bucket["orders"] += 1
            bucket["actual_profit_total"] += o["actual_net_profit"]
            if o["status"] in {"RETURNED", "REFUNDED"}:
                bucket["returns"] += 1

        variance_rows = []
        for pid, b in by_product.items():
            latest = self.get_latest_evaluation(pid)
            est_per_unit = latest["net_profit"] if latest else None
            actual_per_unit = b["actual_profit_total"] / b["units"] if b["units"] else 0.0
            variance_rows.append({
                "product_id": pid,
                "product_name": b["product_name"],
                "currency": b["currency"],
                "orders": b["orders"],
                "units": b["units"],
                "actual_return_rate_pct": round(b["returns"] / b["orders"] * 100.0, 1) if b["orders"] else 0.0,
                "estimated_profit_per_unit": round(est_per_unit, 2) if est_per_unit is not None else None,
                "actual_profit_per_unit": round(actual_per_unit, 2),
                "variance_per_unit": round(actual_per_unit - est_per_unit, 2) if est_per_unit is not None else None,
                "actual_profit_total": round(b["actual_profit_total"], 2),
            })

        return {
            "order_count": len(orders),
            "active_order_count": len(active),
            "delivered_count": len(delivered),
            "returned_or_refunded_count": len(returned),
            "return_rate_actual_pct": round(return_rate_actual, 2),
            "gross_revenue": round(gross_revenue, 2),
            "total_refunds": round(total_refunds, 2),
            "net_revenue": round(net_revenue, 2),
            "cogs_and_shipping": round(cogs, 2),
            "fees_and_ads": round(fees_and_ads, 2),
            "order_profit": round(order_profit, 2),
            "extra_expenses": round(extra_expenses, 2),
            "actual_net_profit": round(actual_net_profit, 2),
            "actual_margin_pct": round(actual_margin_pct, 2),
            "estimated_vs_actual": variance_rows,
            "default_currency": self.get_settings()["default_currency"],
        }

    # ---------- SEED ----------
    def seed_from_csv_if_empty(self, csv_path: str | None = None) -> int:
        with self.connect() as conn:
            count = conn.execute("SELECT COUNT(*) FROM products").fetchone()[0]
        if count > 0:
            return 0
        target = csv_path or settings.seed_csv_path
        if not target or not os.path.exists(target):
            return 0
        text = Path(target).read_text(encoding="utf-8")
        products, _ = parse_products_csv(text, default_currency=settings.default_currency)
        seeded = 0
        for p in products:
            payload = p.model_dump()
            # Provide realistic starter shipping/fee defaults? Keep them explicit & honest at 0
            # so user sees the "Missing ad/platform/payment fees" warning right away!
            self.upsert_product(payload, demand_source="unavailable")
            seeded += 1
        return seeded

    # ---------- BACKUP ----------
    def create_backup(self, backup_dir: str | None = None) -> dict[str, Any]:
        """Create a consistent SQLite snapshot using the built-in online backup API."""
        if self.db_path == ":memory:":
            raise ValueError("Cannot snapshot an in-memory SQLite database to disk")
        target_dir = Path(backup_dir) if backup_dir else (Path(self.db_path).parent / "backups")
        target_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        dest = target_dir / f"ai_ceo_{stamp}.db"
        with sqlite3.connect(self.db_path) as src, sqlite3.connect(str(dest)) as dst:
            src.backup(dst)
        return {
            "filename": dest.name,
            "path": str(dest),
            "size_bytes": dest.stat().st_size,
            "created_at": utc_now_iso(),
        }

