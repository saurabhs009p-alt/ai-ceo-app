"""Unit and integration tests for AI CEO Decision OS v2 (runnable via pytest or stdlib)."""

from __future__ import annotations

import os
import tempfile

from app.db import Database
from app.finance import calculate_unit_economics
from app.lifecycle import validate_lifecycle_transition
from app.scoring import compute_competition_score, evaluate_product
from app.service import run_product_evaluation
from app.sources import normalize_keyword, parse_products_csv


def test_landed_cost_and_net_profit_math():
    econ = calculate_unit_economics(
        cost=500,
        selling_price=999,
        shipping_cost=70,
        customs_duty=0,
        taxes=0,
        platform_fee=30,
        payment_fee=20,
        ad_cost=100,
        return_rate_pct=3.0,
        other_cost=20,
        currency="INR",
    )
    assert econ.landed_cost == 570.0
    assert econ.return_provision == 29.97
    assert econ.total_cost == 769.97
    assert econ.net_profit == 229.03
    assert econ.margin_pct > 22.0
    assert econ.roi_pct > 40.0


def test_loss_making_product_is_always_rejected():
    econ = calculate_unit_economics(
        cost=800,
        selling_price=600,
        shipping_cost=100,
        ad_cost=100,
        return_rate_pct=10,
    )
    res = evaluate_product(
        economics=econ,
        listings=0,
        reviews=0,
        demand_score=100,
        demand_source="manual",
    )
    assert econ.net_profit < 0
    assert res.decision == "REJECT"
    assert 0 <= res.total_score <= 100


def test_competition_and_total_score_are_strictly_bounded():
    # Extreme case that previously caused negative competition (-29) and score > 100
    comp = compute_competition_score(listings=0, reviews=0, demand_score=100)
    assert 0 <= comp <= 100

    econ = calculate_unit_economics(
        cost=10,
        selling_price=1000,
        shipping_cost=20,
        platform_fee=50,
        payment_fee=20,
        ad_cost=50,
        return_rate_pct=2,
    )
    res = evaluate_product(
        economics=econ,
        listings=0,
        reviews=0,
        demand_score=100,
        demand_source="manual",
        best_quote={"supplier_name": "Top Factory", "reliability_score": 100, "verified": True, "moq": 10},
    )
    assert 0 <= res.total_score <= 100
    assert res.decision == "SELL"


def test_missing_demand_is_never_faked_as_30():
    econ = calculate_unit_economics(cost=100, selling_price=400, shipping_cost=40, platform_fee=20, ad_cost=30)
    res = evaluate_product(
        economics=econ,
        listings=50,
        reviews=80,
        demand_score=None,
        demand_source="unavailable",
    )
    assert res.confidence_score < 100
    assert any("Demand data unavailable" in r for r in res.decision_reasons)


def test_min_margin_guardrail_blocks_sell():
    econ = calculate_unit_economics(cost=400, selling_price=500, shipping_cost=50, platform_fee=10, ad_cost=5, return_rate_pct=0)
    # Net profit = 35, margin = 7% (< 10%)
    res = evaluate_product(
        economics=econ,
        listings=10,
        reviews=10,
        demand_score=95,
        demand_source="manual",
        best_quote={"supplier_name": "Verified Co", "reliability_score": 95, "verified": True, "moq": 5},
        min_margin_pct=10.0,
    )
    assert res.decision in {"HOLD", "REJECT"}


def test_lifecycle_blocks_premature_removal():
    ok, msg = validate_lifecycle_transition(
        current_stage="TESTING",
        target_stage="REMOVE_CANDIDATE",
        optimization_attempts=1,
        latest_net_profit=120.0,
        force=False,
    )
    assert not ok
    assert "optimization attempts" in msg

    ok2, _ = validate_lifecycle_transition(
        current_stage="WEAK",
        target_stage="REMOVE_CANDIDATE",
        optimization_attempts=3,
        latest_net_profit=120.0,
        force=False,
    )
    assert ok2

    ok3, _ = validate_lifecycle_transition(
        current_stage="TESTING",
        target_stage="REMOVE_CANDIDATE",
        optimization_attempts=0,
        latest_net_profit=-50.0,
        force=False,
    )
    assert ok3


def test_keyword_normalization_and_csv_parser():
    kw = normalize_keyword("John Hardy Women's Legends Naga Gold & Silver Dragon Station Chain Bracelet")
    assert len(kw.split()) <= 3
    assert "women" not in kw

    csv_text = """name,cost,selling_price,listings,reviews
LED Lamp,120,299,200,300
Bad Row,notanumber,199,10,20
"""
    products, errors = parse_products_csv(csv_text)
    assert len(products) == 1
    assert products[0].name == "LED Lamp"
    assert products[0].demand_score is None
    assert len(errors) == 1


def test_sqlite_idempotency_quotes_and_decisions():
    with tempfile.TemporaryDirectory() as tmp:
        db = Database(os.path.join(tmp, "test.db"))
        p, created = db.upsert_product({
            "name": "Desk Organizer",
            "cost": 150,
            "selling_price": 599,
            "shipping_cost": 50,
            "platform_fee": 35,
            "payment_fee": 15,
            "ad_cost": 60,
            "return_rate_pct": 6,
            "listings": 80,
            "reviews": 90,
            "demand_score": 78,
        })
        assert created

        ev1 = run_product_evaluation(db, p["id"], idempotency_key="eval-key-1")
        ev2 = run_product_evaluation(db, p["id"], idempotency_key="eval-key-1")
        assert ev1["id"] == ev2["id"]

        db.add_quote(p["id"], {
            "supplier_name": "Alpha Factory",
            "unit_cost": 130,
            "shipping_per_unit": 20,
            "reliability_score": 88,
            "verified": True,
            "moq": 25,
        })
        ev3 = run_product_evaluation(db, p["id"], idempotency_key="eval-key-2")
        assert ev3["supplier_bonus"] > ev1["supplier_bonus"]
        assert ev3["confidence_score"] > ev1["confidence_score"]

        d1 = db.save_decision(
            product_id=p["id"],
            evaluation_id=ev3["id"],
            owner_action="APPROVED",
            approved_budget=2500,
            note="Start 20-unit test",
            idempotency_key="dec-key-1",
        )
        d2 = db.save_decision(
            product_id=p["id"],
            evaluation_id=ev3["id"],
            owner_action="APPROVED",
            approved_budget=2500,
            note="Duplicate retry",
            idempotency_key="dec-key-1",
        )
        assert d1["id"] == d2["id"]


def test_orders_refunds_expenses_and_pnl_variance():
    with tempfile.TemporaryDirectory() as tmp:
        db = Database(os.path.join(tmp, "pnl.db"))
        p, _ = db.upsert_product({
            "name": "Wireless Earbuds Case",
            "cost": 120,
            "selling_price": 499,
            "shipping_cost": 50,
            "platform_fee": 30,
            "payment_fee": 15,
            "ad_cost": 60,
            "return_rate_pct": 5,
            "demand_score": 75,
        })
        run_product_evaluation(db, p["id"])

        # Order 1: idempotent delivered order (2 units @ 499 = 998 gross)
        o1, created1 = db.create_order({
            "order_ref": "INV-1001",
            "product_id": p["id"],
            "quantity": 2,
            "unit_price": 499,
            "unit_cost_total": 340,
            "platform_fee": 60,
            "payment_fee": 30,
            "ad_spend": 120,
            "status": "DELIVERED",
        })
        o1_dup, created_dup = db.create_order({
            "order_ref": "INV-1001",
            "product_id": p["id"],
            "quantity": 2,
            "unit_price": 499,
            "unit_cost_total": 340,
        })
        assert created1 and not created_dup and o1["id"] == o1_dup["id"]
        assert o1["actual_net_profit"] == 448.0

        # Order 2: placed then refunded -> auto-refunds gross_revenue
        o2, _ = db.create_order({
            "order_ref": "INV-1002",
            "product_id": p["id"],
            "quantity": 1,
            "unit_price": 499,
            "unit_cost_total": 170,
            "platform_fee": 30,
            "payment_fee": 15,
            "ad_spend": 50,
            "status": "PLACED",
        })
        updated = db.update_order_status(o2["id"], status="REFUNDED")
        assert updated is not None
        assert updated["refund_amount"] == 499.0
        assert updated["actual_net_profit"] == -265.0

        # Extra business overhead expense
        db.create_expense({"category": "packaging", "amount": 80, "description": "Poly mailers"})

        pnl = db.get_pnl_summary()
        assert pnl["order_count"] == 2
        assert pnl["delivered_count"] == 1
        assert pnl["returned_or_refunded_count"] == 1
        assert pnl["return_rate_actual_pct"] == 50.0
        assert pnl["order_profit"] == 183.0
        assert pnl["extra_expenses"] == 80.0
        assert pnl["actual_net_profit"] == 103.0
        assert len(pnl["estimated_vs_actual"]) == 1
        assert pnl["estimated_vs_actual"][0]["variance_per_unit"] is not None


def test_reasoning_llm_fallback_label():
    from app import reasoning
    from app import config

    orig_provider = config.settings.llm_provider
    try:
        object.__setattr__(config.settings, "llm_provider", "gemini")
        econ = calculate_unit_economics(cost=100, selling_price=400, shipping_cost=40, platform_fee=20, ad_cost=30)
        ev = evaluate_product(economics=econ, listings=40, reviews=50, demand_score=70, demand_source="manual")
        brief = reasoning.generate_ceo_brief(
            product={"name": "Test Item", "category": "General", "currency": "INR", "lifecycle_stage": "TESTING", "optimization_attempts": 0, "demand_score": 70},
            evaluation=ev,
            best_quote=None,
            past_decisions=[],
        )
        assert "deterministic (fallback" in brief["provider"]
        assert "summary" in brief and len(brief["next_actions"]) >= 1
    finally:
        object.__setattr__(config.settings, "llm_provider", orig_provider)


def test_daily_digest_and_fx_conversion_and_backup():
    from app.alerts import build_daily_digest, dispatch_daily_digest
    from app.connectors import fetch_shopify_products, get_connectors_status
    from app.fx import convert_currency

    assert convert_currency(10, "USD", "INR") == 840.0
    assert convert_currency(100, "INR", "INR") == 100.0
    assert convert_currency(840, "INR", "USD") == 10.0

    with tempfile.TemporaryDirectory() as tmp:
        db = Database(os.path.join(tmp, "ops.db"))
        p, _ = db.upsert_product({
            "name": "Steel Bottle",
            "cost": 180,
            "selling_price": 599,
            "shipping_cost": 50,
            "platform_fee": 35,
            "payment_fee": 15,
            "ad_cost": 60,
            "return_rate_pct": 5,
            "demand_score": 80,
        })
        db.add_quote(p["id"], {
            "supplier_name": "Verified Steel Co",
            "unit_cost": 165,
            "shipping_per_unit": 30,
            "reliability_score": 90,
            "verified": True,
        })
        run_product_evaluation(db, p["id"])

        digest = build_daily_digest(db)
        assert "Daily Digest" in digest["text"]
        assert len(digest["top_opportunities"]) == 1

        dispatched = dispatch_daily_digest(db, dry_run=True)
        assert dispatched["dry_run"] is True

        backup = db.create_backup(os.path.join(tmp, "backups"))
        assert os.path.exists(backup["path"])
        assert backup["size_bytes"] > 0

    status = get_connectors_status()
    assert "shopify" in status and "amazon_sp_api" in status and "indiamart" in status
    items, meta = fetch_shopify_products()
    assert items == [] and meta["status"] == "not_configured"


def test_owner_api_key_guard():
    from fastapi import HTTPException
    from starlette.requests import Request
    from app import config
    from app.auth import verify_owner_request

    def make_req(headers: dict[str, str]) -> Request:
        scope = {
            "type": "http",
            "method": "GET",
            "path": "/api/products",
            "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()],
        }
        return Request(scope)

    def assert_401(headers: dict[str, str]) -> None:
        try:
            verify_owner_request(make_req(headers))
        except HTTPException as exc:
            assert exc.status_code == 401
            return
        raise AssertionError(f"Expected 401 for headers={headers}")

    orig_key = config.settings.owner_api_key
    try:
        object.__setattr__(config.settings, "owner_api_key", "super-secret-key")
        assert_401({})
        assert_401({"X-API-Key": "wrong"})

        # Valid X-API-Key and Bearer token both pass
        verify_owner_request(make_req({"X-API-Key": "super-secret-key"}))
        verify_owner_request(make_req({"Authorization": "Bearer super-secret-key"}))
    finally:
        object.__setattr__(config.settings, "owner_api_key", orig_key)


