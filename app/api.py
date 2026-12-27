"""FastAPI routes for AI CEO Decision OS v2 (plus backwards-compatible legacy routes)."""

from __future__ import annotations

import csv
import io
from pathlib import Path
from typing import Any, List, Optional

from fastapi import APIRouter, Body, Depends, FastAPI, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from app.alerts import build_daily_digest, dispatch_daily_digest, get_configured_channels
from app.auth import is_auth_enabled, verify_owner_request
from app.config import settings
from app.connectors import fetch_shopify_products, get_connectors_status
from app.db import Database
from app.finance import calculate_unit_economics
from app.fx import DEFAULT_USD_RATES, convert_currency, fetch_live_usd_rates
from app.lifecycle import OPTIMIZATION_PLAYBOOK, validate_lifecycle_transition
from app.schemas import (
    EvaluateRequest,
    ExpenseCreate,
    LegacyProductInput,
    LifecycleTransitionRequest,
    OptimizationLogCreate,
    OrderCreate,
    OrderStatusUpdate,
    OwnerDecisionCreate,
    ProductCreate,
    ProductUpdate,
    SettingsUpdate,
    SupplierQuoteCreate,
)
from app.service import build_product_view, run_product_evaluation
from app.sources import parse_products_csv

STATIC_DIR = Path(__file__).resolve().parent / "static"


def create_public_router() -> APIRouter:
    import hmac

    pub = APIRouter()

    @pub.get("/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "version": "2.1.0",
            "database": "sqlite",
            "auto_purchase": "locked_requires_owner_approval",
            "auth_enabled": is_auth_enabled(),
        }

    @pub.post("/api/auth/session")
    def create_auth_session(payload: dict[str, Any] = Body(default={})) -> Response:
        expected = settings.owner_api_key.strip()
        if not expected:
            return JSONResponse({"auth_enabled": False, "authenticated": True})
        provided = str(payload.get("api_key") or "").strip()
        if not provided or not hmac.compare_digest(provided, expected):
            raise HTTPException(status_code=401, detail="Invalid owner access key")
        resp = JSONResponse({"auth_enabled": True, "authenticated": True})
        resp.set_cookie(
            key="ai_ceo_api_key",
            value=provided,
            httponly=True,
            samesite="lax",
            path="/",
        )
        return resp

    @pub.post("/api/auth/logout")
    def clear_auth_session() -> Response:
        resp = JSONResponse({"authenticated": False})
        resp.delete_cookie(key="ai_ceo_api_key", path="/")
        return resp

    return pub


def create_router(db: Database) -> APIRouter:
    router = APIRouter(dependencies=[Depends(verify_owner_request)])

    # ---------- SYSTEM STATUS ----------
    @router.get("/api/system/status")
    def system_status() -> dict[str, Any]:
        return {
            "version": "2.1.0",
            "auth_enabled": is_auth_enabled(),
            "llm_provider": settings.llm_provider,
            "llm_key_present": bool(
                (settings.llm_provider == "gemini" and settings.gemini_api_key)
                or (settings.llm_provider == "openai" and settings.openai_api_key)
            ),
            "pytrends_enabled": settings.enable_pytrends,
            "alert_channels": get_configured_channels(),
            "connectors": get_connectors_status(),
            "auto_purchase": "locked_requires_owner_approval",
        }

    # ---------- DASHBOARD SUMMARY ----------
    @router.get("/api/dashboard/summary")
    def dashboard_summary() -> dict[str, Any]:
        products = db.list_products()
        views = [build_product_view(db, p) for p in products]
        cfg = db.get_settings()

        lifecycle_counts = {s: 0 for s in ("TESTING", "GROWING", "STABLE", "WEAK", "REMOVE_CANDIDATE")}
        decision_counts = {"SELL": 0, "TEST": 0, "HOLD": 0, "REJECT": 0, "UNSCORED": 0}
        scored: list[dict[str, Any]] = []
        demand_unavailable = 0

        for v in views:
            stage = v["lifecycle_stage"]
            lifecycle_counts[stage] = lifecycle_counts.get(stage, 0) + 1
            if v["demand_score"] is None:
                demand_unavailable += 1
            ev = v["latest_evaluation"]
            if ev:
                decision_counts[ev["decision"]] = decision_counts.get(ev["decision"], 0) + 1
                scored.append(v)
            else:
                decision_counts["UNSCORED"] += 1

        scored.sort(key=lambda x: x["latest_evaluation"]["total_score"], reverse=True)
        top_opportunities = [
            x for x in scored if x["latest_evaluation"]["decision"] in {"SELL", "TEST"}
        ][:3]

        avg_margin = (
            round(sum(x["latest_evaluation"]["margin_pct"] for x in scored) / len(scored), 2)
            if scored
            else 0.0
        )
        all_quotes = db.list_quotes()
        recent_decisions = db.list_decisions(limit=10)

        return {
            "total_products": len(views),
            "scored_products": len(scored),
            "demand_unavailable_count": demand_unavailable,
            "total_quotes": len(all_quotes),
            "avg_margin_pct": avg_margin,
            "lifecycle_counts": lifecycle_counts,
            "decision_counts": decision_counts,
            "top_opportunities": top_opportunities,
            "owner_spending_limit": cfg["owner_spending_limit"],
            "default_currency": cfg["default_currency"],
            "min_margin_pct": cfg["min_margin_pct"],
            "recent_decisions_count": len(recent_decisions),
        }

    # ---------- UNIT ECONOMICS PREVIEW ----------
    @router.post("/api/preview-economics")
    def preview_economics(payload: ProductCreate) -> dict[str, Any]:
        econ = calculate_unit_economics(
            cost=payload.cost,
            selling_price=payload.selling_price,
            shipping_cost=payload.shipping_cost,
            customs_duty=payload.customs_duty,
            taxes=payload.taxes,
            platform_fee=payload.platform_fee,
            payment_fee=payload.payment_fee,
            ad_cost=payload.ad_cost,
            return_rate_pct=payload.return_rate_pct,
            other_cost=payload.other_cost,
            currency=payload.currency,
        )
        return econ.to_dict()

    # ---------- PRODUCTS CRUD ----------
    @router.get("/api/products")
    def list_products(
        stage: Optional[str] = Query(default=None),
        decision: Optional[str] = Query(default=None),
        q: Optional[str] = Query(default=None),
    ) -> list[dict[str, Any]]:
        views = [build_product_view(db, p) for p in db.list_products()]
        if stage:
            views = [v for v in views if v["lifecycle_stage"] == stage.upper()]
        if decision:
            dec = decision.upper()
            views = [
                v for v in views
                if (v["latest_evaluation"] and v["latest_evaluation"]["decision"] == dec)
                or (dec == "UNSCORED" and not v["latest_evaluation"])
            ]
        if q:
            needle = q.strip().lower()
            views = [
                v for v in views
                if needle in v["name"].lower() or needle in v["category"].lower()
            ]
        views.sort(
            key=lambda v: v["latest_evaluation"]["total_score"] if v["latest_evaluation"] else -1,
            reverse=True,
        )
        return views

    @router.post("/api/products", status_code=201)
    def create_product(payload: ProductCreate) -> dict[str, Any]:
        product, created = db.upsert_product(
            payload.model_dump(),
            demand_source="manual" if payload.demand_score is not None else "unavailable",
        )
        run_product_evaluation(db, product["id"], source="manual")
        view = build_product_view(db, product)
        view["created"] = created
        return view

    @router.get("/api/products/{product_id}")
    def get_product_detail(product_id: int) -> dict[str, Any]:
        product = db.get_product(product_id)
        if not product:
            raise HTTPException(status_code=404, detail="Product not found")
        view = build_product_view(db, product)
        view["quotes"] = db.list_quotes(product_id)
        view["decisions"] = db.list_decisions(product_id=product_id, limit=20)
        view["optimizations"] = db.list_optimizations(product_id)
        view["playbook"] = OPTIMIZATION_PLAYBOOK.get(product["lifecycle_stage"], [])
        return view

    @router.patch("/api/products/{product_id}")
    def update_product(product_id: int, payload: ProductUpdate) -> dict[str, Any]:
        existing = db.get_product(product_id)
        if not existing:
            raise HTTPException(status_code=404, detail="Product not found")
        updates = payload.model_dump(exclude_unset=True)
        if "demand_score" in updates:
            updates["demand_source"] = "manual" if updates["demand_score"] is not None else "unavailable"
        updated = db.update_product(product_id, updates)
        assert updated is not None
        run_product_evaluation(db, product_id, source="manual")
        return build_product_view(db, updated)

    @router.delete("/api/products/{product_id}")
    def delete_product(product_id: int) -> dict[str, Any]:
        deleted = db.delete_product(product_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="Product not found")
        return {"deleted": True, "product_id": product_id}

    # ---------- EVALUATE ----------
    @router.post("/api/products/{product_id}/evaluate")
    def evaluate_single(product_id: int, req: Optional[EvaluateRequest] = Body(default=None)) -> dict[str, Any]:
        options = req or EvaluateRequest()
        try:
            return run_product_evaluation(
                db,
                product_id,
                source="manual",
                idempotency_key=options.idempotency_key,
                fetch_live_demand=options.fetch_live_demand,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    # ---------- SUPPLIER QUOTES ----------
    @router.get("/api/quotes")
    def list_all_quotes() -> list[dict[str, Any]]:
        return db.list_quotes()

    @router.get("/api/products/{product_id}/quotes")
    def list_product_quotes(product_id: int) -> list[dict[str, Any]]:
        if not db.get_product(product_id):
            raise HTTPException(status_code=404, detail="Product not found")
        return db.list_quotes(product_id)

    @router.post("/api/products/{product_id}/quotes", status_code=201)
    def create_quote(product_id: int, payload: SupplierQuoteCreate) -> dict[str, Any]:
        if not db.get_product(product_id):
            raise HTTPException(status_code=404, detail="Product not found")
        quote = db.add_quote(product_id, payload.model_dump())
        # Re-evaluate product so supplier reliability & verification reflect immediately.
        run_product_evaluation(db, product_id, source="supplier_quote")
        return quote

    # ---------- OWNER APPROVAL GATE ----------
    @router.post("/api/products/{product_id}/decision", status_code=201)
    def record_owner_decision(product_id: int, payload: OwnerDecisionCreate) -> dict[str, Any]:
        product = db.get_product(product_id)
        if not product:
            raise HTTPException(status_code=404, detail="Product not found")

        cfg = db.get_settings()
        if payload.owner_action == "APPROVED" and payload.approved_budget > cfg["owner_spending_limit"]:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"Approved budget ({product['currency']} {payload.approved_budget:.2f}) exceeds "
                    f"Owner Spending Limit ({cfg['default_currency']} {cfg['owner_spending_limit']:.2f}). "
                    "Increase the limit in Settings or reduce the test budget."
                ),
            )

        latest_eval = db.get_latest_evaluation(product_id)
        if payload.owner_action == "APPROVED" and latest_eval and latest_eval["net_profit"] <= 0:
            raise HTTPException(
                status_code=400,
                detail="Guardrail blocked approval: product has zero or negative net profit. Fix pricing/costs first.",
            )

        decision = db.save_decision(
            product_id=product_id,
            evaluation_id=latest_eval["id"] if latest_eval else None,
            owner_action=payload.owner_action,
            approved_budget=payload.approved_budget,
            note=payload.note,
            idempotency_key=payload.idempotency_key,
        )

        # Update lifecycle sensibly on owner action.
        if payload.owner_action == "REQUEST_OPTIMIZATION" and product["lifecycle_stage"] not in {"WEAK", "REMOVE_CANDIDATE"}:
            db.update_product(product_id, {"lifecycle_stage": "WEAK"})
        elif payload.owner_action == "APPROVED" and product["lifecycle_stage"] == "TESTING":
            db.update_product(product_id, {"lifecycle_stage": "GROWING"})

        db.upsert_mission(
            mission_key=payload.idempotency_key or f"decision-{decision['id']}",
            title=f"Owner {payload.owner_action}: {product['name']}",
            status="COMPLETED",
            payload=payload.model_dump(),
            result={"decision_id": decision["id"], "approved_budget": decision["approved_budget"]},
        )

        return decision

    @router.get("/api/decisions")
    def list_all_decisions(limit: int = Query(default=100, ge=1, le=500)) -> list[dict[str, Any]]:
        return db.list_decisions(limit=limit)

    # ---------- LIFECYCLE & OPTIMIZATION ----------
    @router.post("/api/products/{product_id}/lifecycle")
    def transition_lifecycle(product_id: int, req: LifecycleTransitionRequest) -> dict[str, Any]:
        product = db.get_product(product_id)
        if not product:
            raise HTTPException(status_code=404, detail="Product not found")
        latest_eval = db.get_latest_evaluation(product_id)
        allowed, msg = validate_lifecycle_transition(
            current_stage=product["lifecycle_stage"],
            target_stage=req.target_stage,
            optimization_attempts=product["optimization_attempts"],
            latest_net_profit=latest_eval["net_profit"] if latest_eval else None,
            force=req.force,
        )
        if not allowed:
            raise HTTPException(status_code=400, detail=msg)
        updated = db.update_product(product_id, {"lifecycle_stage": req.target_stage})
        return {"product": updated, "message": msg}

    @router.get("/api/products/{product_id}/optimizations")
    def get_optimizations(product_id: int) -> list[dict[str, Any]]:
        if not db.get_product(product_id):
            raise HTTPException(status_code=404, detail="Product not found")
        return db.list_optimizations(product_id)

    @router.post("/api/products/{product_id}/optimizations", status_code=201)
    def create_optimization(product_id: int, req: OptimizationLogCreate) -> dict[str, Any]:
        if not db.get_product(product_id):
            raise HTTPException(status_code=404, detail="Product not found")
        return db.add_optimization_log(
            product_id=product_id,
            action_type=req.action_type,
            hypothesis=req.hypothesis,
            result=req.result,
            notes=req.notes,
        )

    # ---------- CSV IMPORT ----------
    @router.post("/api/import/csv")
    async def import_csv(file: Optional[UploadFile] = File(default=None), request: Request = None) -> dict[str, Any]:  # type: ignore[assignment]
        if file is not None:
            raw = (await file.read()).decode("utf-8", errors="replace")
        elif request is not None:
            body = await request.body()
            raw = body.decode("utf-8", errors="replace")
        else:
            raise HTTPException(status_code=400, detail="Provide a CSV file or raw CSV text body")

        cfg = db.get_settings()
        parsed, errors = parse_products_csv(raw, default_currency=cfg["default_currency"])
        imported = []
        created_count = 0
        updated_count = 0

        for item in parsed:
            product, created = db.upsert_product(
                item.model_dump(),
                demand_source="csv" if item.demand_score is not None else "unavailable",
            )
            ev = run_product_evaluation(db, product["id"], source="csv")
            if created:
                created_count += 1
            else:
                updated_count += 1
            imported.append({"product_id": product["id"], "name": product["name"], "score": ev["total_score"], "decision": ev["decision"]})

        return {
            "imported_count": len(imported),
            "created_count": created_count,
            "updated_count": updated_count,
            "error_count": len(errors),
            "imported": imported,
            "errors": errors,
        }

    # ---------- ORDERS, EXPENSES & ACTUAL P&L ----------
    @router.get("/api/orders")
    def list_orders(product_id: Optional[int] = Query(default=None), limit: int = Query(default=200, ge=1, le=500)) -> list[dict[str, Any]]:
        return db.list_orders(product_id=product_id, limit=limit)

    @router.post("/api/orders", status_code=201)
    def create_order(payload: OrderCreate) -> dict[str, Any]:
        if not db.get_product(payload.product_id):
            raise HTTPException(status_code=404, detail="Product not found")
        order, created = db.create_order(payload.model_dump())
        order["created"] = created
        return order

    @router.patch("/api/orders/{order_id}")
    def update_order(order_id: int, payload: OrderStatusUpdate) -> dict[str, Any]:
        updated = db.update_order_status(
            order_id,
            status=payload.status,
            refund_amount=payload.refund_amount,
            notes=payload.notes,
        )
        if not updated:
            raise HTTPException(status_code=404, detail="Order not found")
        return updated

    @router.get("/api/expenses")
    def list_expenses(limit: int = Query(default=200, ge=1, le=500)) -> list[dict[str, Any]]:
        return db.list_expenses(limit=limit)

    @router.post("/api/expenses", status_code=201)
    def create_expense(payload: ExpenseCreate) -> dict[str, Any]:
        if payload.product_id is not None and not db.get_product(payload.product_id):
            raise HTTPException(status_code=404, detail="Product not found")
        return db.create_expense(payload.model_dump())

    @router.get("/api/pnl/summary")
    def get_pnl_summary() -> dict[str, Any]:
        return db.get_pnl_summary()

    # ---------- MISSIONS & SETTINGS ----------
    @router.get("/api/missions")
    def list_missions(limit: int = Query(default=50, ge=1, le=200)) -> list[dict[str, Any]]:
        return db.list_missions(limit=limit)

    @router.get("/api/settings")
    def get_settings() -> dict[str, Any]:
        return db.get_settings()

    @router.patch("/api/settings")
    def patch_settings(payload: SettingsUpdate) -> dict[str, Any]:
        return db.update_settings(payload.model_dump(exclude_unset=True))

    # ---------- DAILY DIGEST & ALERTS ----------
    @router.get("/api/digest")
    def preview_digest() -> dict[str, Any]:
        return build_daily_digest(db)

    @router.post("/api/digest/send")
    def send_digest(dry_run: bool = Query(default=False)) -> dict[str, Any]:
        return dispatch_daily_digest(db, dry_run=dry_run)

    # ---------- FX CURRENCY CONVERSION ----------
    @router.get("/api/fx/rates")
    def get_fx_rates() -> dict[str, Any]:
        return {"source": "reference_baseline", "base": "USD", "rates": DEFAULT_USD_RATES}

    @router.get("/api/fx/refresh")
    def refresh_fx_rates() -> dict[str, Any]:
        return fetch_live_usd_rates()

    @router.get("/api/fx/convert")
    def fx_convert(
        amount: float = Query(..., ge=0),
        from_currency: str = Query(..., min_length=3, max_length=3),
        to_currency: str = Query(..., min_length=3, max_length=3),
    ) -> dict[str, Any]:
        try:
            converted = convert_currency(amount, from_currency, to_currency)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {
            "amount": amount,
            "from_currency": from_currency.upper(),
            "to_currency": to_currency.upper(),
            "converted_amount": converted,
            "rate_source": "reference_baseline",
        }

    # ---------- CSV EXPORTS & SAFE SQLITE BACKUP ----------
    @router.get("/api/export/products.csv")
    def export_products_csv() -> Response:
        views = [build_product_view(db, p) for p in db.list_products()]
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow([
            "id", "name", "category", "currency", "business_model", "lifecycle_stage",
            "cost", "selling_price", "shipping_cost", "customs_duty", "taxes",
            "platform_fee", "payment_fee", "ad_cost", "return_rate_pct", "other_cost",
            "listings", "reviews", "demand_score", "demand_source",
            "score", "confidence", "decision", "net_profit", "margin_pct", "roi_pct",
        ])
        for v in views:
            ev = v["latest_evaluation"] or {}
            writer.writerow([
                v["id"], v["name"], v["category"], v["currency"], v["business_model"], v["lifecycle_stage"],
                v["cost"], v["selling_price"], v["shipping_cost"], v["customs_duty"], v["taxes"],
                v["platform_fee"], v["payment_fee"], v["ad_cost"], v["return_rate_pct"], v["other_cost"],
                v["listings"], v["reviews"], "" if v["demand_score"] is None else v["demand_score"], v["demand_source"],
                ev.get("total_score", ""), ev.get("confidence_score", ""), ev.get("decision", ""),
                ev.get("net_profit", ""), ev.get("margin_pct", ""), ev.get("roi_pct", ""),
            ])
        return Response(
            content=buf.getvalue(),
            media_type="text/csv",
            headers={"Content-Disposition": 'attachment; filename="ai_ceo_products.csv"'},
        )

    @router.get("/api/export/orders.csv")
    def export_orders_csv() -> Response:
        orders = db.list_orders(limit=500)
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow([
            "id", "order_ref", "product_id", "product_name", "channel", "quantity",
            "unit_price", "gross_revenue", "unit_cost_total", "platform_fee", "payment_fee",
            "ad_spend", "refund_amount", "other_cost", "actual_net_profit", "status", "currency", "created_at",
        ])
        for o in orders:
            writer.writerow([
                o["id"], o["order_ref"], o["product_id"], o.get("product_name", ""), o["channel"], o["quantity"],
                o["unit_price"], o["gross_revenue"], o["unit_cost_total"], o["platform_fee"], o["payment_fee"],
                o["ad_spend"], o["refund_amount"], o["other_cost"], o["actual_net_profit"], o["status"], o["currency"], o["created_at"],
            ])
        return Response(
            content=buf.getvalue(),
            media_type="text/csv",
            headers={"Content-Disposition": 'attachment; filename="ai_ceo_orders.csv"'},
        )

    @router.post("/api/admin/backup")
    def trigger_backup() -> dict[str, Any]:
        try:
            return db.create_backup()
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    # ---------- MARKETPLACE CONNECTORS ----------
    @router.get("/api/connectors")
    def list_connectors() -> dict[str, Any]:
        return get_connectors_status()

    @router.post("/api/connectors/shopify/sync")
    def sync_shopify(limit: int = Query(default=25, ge=1, le=100)) -> dict[str, Any]:
        cfg = db.get_settings()
        items, meta = fetch_shopify_products(limit=limit, default_currency=cfg["default_currency"])
        if not meta.get("ok"):
            return {**meta, "imported_count": 0}
        imported = []
        for item in items:
            product, created = db.upsert_product(item.model_dump(), demand_source="unavailable")
            ev = run_product_evaluation(db, product["id"], source="shopify")
            imported.append({"product_id": product["id"], "name": product["name"], "created": created, "decision": ev["decision"]})
        return {**meta, "imported_count": len(imported), "imported": imported}

    # ---------- LEGACY-COMPATIBLE ROUTES ----------
    @router.post("/analyze")
    def legacy_analyze(item: LegacyProductInput) -> dict[str, Any]:
        product, _ = db.upsert_product(
            {
                "name": item.name,
                "cost": item.cost,
                "selling_price": item.selling_price,
                "listings": item.listings,
                "reviews": item.reviews,
                "demand_score": item.demand,
                "currency": item.currency,
                "shipping_cost": item.shipping_cost,
                "customs_duty": item.customs_duty,
                "taxes": item.taxes,
                "platform_fee": item.platform_fee,
                "payment_fee": item.payment_fee,
                "ad_cost": item.ad_cost,
                "return_rate_pct": item.return_rate_pct,
                "other_cost": item.other_cost,
            },
            demand_source="manual" if item.demand is not None else "unavailable",
        )
        ev = run_product_evaluation(db, product["id"], source="legacy_analyze")
        return {
            "product_id": product["id"],
            "product": product["name"],
            "profit": ev["net_profit"],
            "net_profit": ev["net_profit"],
            "landed_cost": ev["landed_cost"],
            "margin_pct": ev["margin_pct"],
            "roi_pct": ev["roi_pct"],
            "competition_score": ev["competition_score"],
            "demand": product["demand_score"],
            "demand_source": product["demand_source"],
            "score": ev["total_score"],
            "confidence": ev["confidence_score"],
            "decision": ev["decision"],
            "reasons": ev["decision_reasons"],
            "business_model_recommended": ev["business_model_recommended"],
        }

    @router.post("/analyze-bulk")
    def legacy_analyze_bulk(items: List[LegacyProductInput]) -> dict[str, Any]:
        results = [legacy_analyze(i) for i in items]
        results.sort(key=lambda x: x["score"], reverse=True)
        return {"top_products": results[:3], "all_products": results}

    @router.get("/auto-products")
    def legacy_auto_products() -> dict[str, Any]:
        products = [build_product_view(db, p) for p in db.list_products()]
        formatted = [
            {
                "product_id": p["id"],
                "product": p["name"],
                "score": p["latest_evaluation"]["total_score"] if p["latest_evaluation"] else 0,
                "decision": p["latest_evaluation"]["decision"] if p["latest_evaluation"] else "UNSCORED",
                "margin_pct": p["latest_evaluation"]["margin_pct"] if p["latest_evaluation"] else 0,
            }
            for p in products
        ]
        formatted.sort(key=lambda x: x["score"], reverse=True)
        return {"top_products": formatted[:3], "all_products": formatted}

    @router.get("/logs")
    def legacy_logs(limit: int = Query(default=100, ge=1, le=500)) -> list[dict[str, Any]]:
        return db.list_evaluations(limit=limit)

    return router


def mount_ui(app: FastAPI) -> None:
    if STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.get("/", include_in_schema=False)
    def serve_dashboard():
        index = STATIC_DIR / "index.html"
        if index.exists():
            return FileResponse(str(index))
        return JSONResponse({"message": "AI CEO Decision OS v2 Running", "docs": "/docs"})
