"""Official marketplace connector interface (Shopify Admin API ready, zero fake scraping)."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any

from app.config import settings
from app.schemas import ProductCreate
from app.sources import normalize_keyword


def get_connectors_status() -> dict[str, dict[str, Any]]:
    return {
        "shopify": {
            "configured": bool(settings.shopify_store_domain and settings.shopify_access_token),
            "store_domain": settings.shopify_store_domain or None,
            "required_env": ["SHOPIFY_STORE_DOMAIN", "SHOPIFY_ACCESS_TOKEN"],
        },
        "amazon_sp_api": {
            "configured": False,
            "status": "requires_seller_credentials",
            "required_env": ["AMAZON_SP_REFRESH_TOKEN", "AMAZON_LWA_CLIENT_ID", "AMAZON_LWA_CLIENT_SECRET"],
        },
        "indiamart": {
            "configured": False,
            "status": "requires_crm_api_key",
            "required_env": ["INDIAMART_API_KEY"],
        },
    }


def fetch_shopify_products(limit: int = 25, default_currency: str = "INR") -> tuple[list[ProductCreate], dict[str, Any]]:
    """Pull real products from a connected Shopify store using the official Admin REST API.

    Note: Unit cost must be populated in Shopify InventoryItem or edited after import;
    this adapter never invents a fake margin (cost defaults to 0 with a warning flag).
    """
    domain = settings.shopify_store_domain.strip().removeprefix("https://").removeprefix("http://").rstrip("/")
    token = settings.shopify_access_token.strip()
    if not domain or not token:
        return [], {
            "ok": False,
            "status": "not_configured",
            "message": "Set SHOPIFY_STORE_DOMAIN and SHOPIFY_ACCESS_TOKEN to import products from Shopify.",
        }

    url = f"https://{domain}/admin/api/2025-01/products.json?limit={max(1, min(limit, 100))}"
    req = urllib.request.Request(
        url,
        headers={
            "X-Shopify-Access-Token": token,
            "Accept": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        return [], {"ok": False, "status": "error", "message": f"Shopify API request failed: {exc}"}

    raw_products = payload.get("products") or []
    items: list[ProductCreate] = []
    for prod in raw_products:
        variants = prod.get("variants") or [{}]
        first_v = variants[0]
        price = float(first_v.get("price") or 0)
        title = str(prod.get("title") or "").strip()
        if not title:
            continue
        items.append(
            ProductCreate(
                name=title,
                category=str(prod.get("product_type") or "Shopify"),
                sku=str(first_v.get("sku") or "") or None,
                currency=default_currency,
                business_model="inventory_resale",
                cost=0.0,
                selling_price=price,
                demand_keyword=normalize_keyword(title),
                notes="Imported from Shopify Admin API — enter verified supplier unit cost before evaluating margin.",
            )
        )

    return items, {"ok": True, "status": "fetched", "count": len(items)}
