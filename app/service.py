"""Service orchestration layer combining DB, finance, scoring, lifecycle, and reasoning."""

from __future__ import annotations

from typing import Any, Optional

from app.db import Database
from app.finance import calculate_unit_economics
from app.reasoning import generate_ceo_brief
from app.scoring import evaluate_product
from app.sources import fetch_demand_score


def run_product_evaluation(
    db: Database,
    product_id: int,
    *,
    source: str = "manual",
    idempotency_key: Optional[str] = None,
    fetch_live_demand: bool = False,
) -> dict[str, Any]:
    """Evaluate one product cleanly using the single unified pipeline."""
    if idempotency_key:
        existing = db.get_evaluation_by_idempotency_key(idempotency_key)
        if existing:
            return existing

    product = db.get_product(product_id)
    if not product:
        raise KeyError(f"Product {product_id} not found")

    demand_score = product.get("demand_score")
    demand_source = product.get("demand_source", "unavailable")

    if fetch_live_demand:
        live_score, live_src, kw = fetch_demand_score(product.get("demand_keyword") or product["name"], enable_live=True)
        if live_score is not None:
            demand_score = live_score
            demand_source = live_src
            product = db.update_product(
                product_id,
                {"demand_score": live_score, "demand_source": live_src, "demand_keyword": kw},
            ) or product

    best_quote = db.get_best_quote(product_id)
    cfg = db.get_settings()

    econ = calculate_unit_economics(
        cost=product["cost"],
        selling_price=product["selling_price"],
        shipping_cost=product["shipping_cost"],
        customs_duty=product["customs_duty"],
        taxes=product["taxes"],
        platform_fee=product["platform_fee"],
        payment_fee=product["payment_fee"],
        ad_cost=product["ad_cost"],
        return_rate_pct=product["return_rate_pct"],
        other_cost=product["other_cost"],
        currency=product["currency"],
    )

    result = evaluate_product(
        economics=econ,
        listings=product["listings"],
        reviews=product["reviews"],
        demand_score=demand_score,
        demand_source=demand_source,
        best_quote=best_quote,
        min_margin_pct=cfg["min_margin_pct"],
    )

    past_decisions = db.list_decisions(product_id=product_id, limit=5)
    brief = generate_ceo_brief(
        product=product,
        evaluation=result,
        best_quote=best_quote,
        past_decisions=past_decisions,
    )

    saved = db.save_evaluation(
        product_id=product_id,
        eval_dict=result.to_dict(),
        brief=brief,
        source=source,
        idempotency_key=idempotency_key,
    )

    # Record idempotent mission status
    mission_key = idempotency_key or f"eval-product-{product_id}-{saved['id']}"
    db.upsert_mission(
        mission_key=mission_key,
        title=f"Evaluate {product['name']}",
        status="AWAITING_APPROVAL" if saved["decision"] in {"SELL", "TEST"} else "COMPLETED",
        payload={"product_id": product_id, "source": source},
        result={"evaluation_id": saved["id"], "score": saved["total_score"], "decision": saved["decision"]},
    )

    return saved


def build_product_view(db: Database, product: dict[str, Any]) -> dict[str, Any]:
    """Attach latest evaluation, quotes count, and latest owner decision to a product."""
    latest_eval = db.get_latest_evaluation(product["id"])
    quotes = db.list_quotes(product["id"])
    decisions = db.list_decisions(product_id=product["id"], limit=1)
    return {
        **product,
        "latest_evaluation": latest_eval,
        "quotes_count": len(quotes),
        "best_quote": quotes[0] if quotes else None,
        "latest_decision": decisions[0] if decisions else None,
    }


def evaluate_unscored_products(db: Database, source: str = "seed") -> list[dict[str, Any]]:
    results = []
    for p in db.list_products():
        if db.get_latest_evaluation(p["id"]) is None:
            results.append(run_product_evaluation(db, p["id"], source=source))
    return results
