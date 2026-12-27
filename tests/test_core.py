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
