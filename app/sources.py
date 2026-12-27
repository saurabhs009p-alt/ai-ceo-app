"""Pluggable data source adapters (CSV import and optional keyword-normalized Google Trends)."""

from __future__ import annotations

import csv
import io
import re
from typing import Optional

from app.config import settings
from app.schemas import ProductCreate

_STOPWORDS = {
    "with", "for", "and", "the", "new", "premium", "casual", "slim", "fit", "mens", "womens",
    "women", "men", "portable", "mini", "best", "pack", "set", "no", "fits", "inch", "size",
}


def normalize_keyword(title: str, max_words: int = 3) -> str:
    """Shorten verbose product titles into searchable 2-3 word keywords."""
    cleaned = re.sub(r"[^a-zA-Z0-9\s]", " ", title).lower()
    tokens = [t for t in cleaned.split() if len(t) > 2 and t not in _STOPWORDS]
    if not tokens:
        return " ".join(cleaned.split()[:max_words]).strip()
    return " ".join(tokens[:max_words]).strip()


def fetch_demand_score(name_or_keyword: str, enable_live: Optional[bool] = None) -> tuple[Optional[float], str, str]:
    """Fetch optional Google Trends demand score.

    Returns (score_or_none, source, normalized_keyword).
    Never returns a fake hardcoded score like 30 on failure.
    """
    keyword = normalize_keyword(name_or_keyword)
    use_live = settings.enable_pytrends if enable_live is None else enable_live

    if not use_live or not keyword:
        return None, "unavailable", keyword

    try:
        from pytrends.request import TrendReq  # type: ignore

        pytrends = TrendReq(hl="en-US", tz=330, timeout=(5, 10))
        pytrends.build_payload([keyword], timeframe="today 7-d")
        data = pytrends.interest_over_time()
        if data is None or data.empty or keyword not in data.columns:
            return None, "unavailable", keyword
        return round(float(data[keyword].mean()), 2), "pytrends", keyword
    except Exception:
        return None, "unavailable", keyword


def _opt_float(row: dict[str, str], key: str, default: float = 0.0) -> float:
    raw = (row.get(key) or "").strip()
    return float(raw) if raw != "" else default


def _opt_int(row: dict[str, str], key: str, default: int = 0) -> int:
    raw = (row.get(key) or "").strip()
    return int(float(raw)) if raw != "" else default


def parse_products_csv(csv_text: str, default_currency: str = "INR") -> tuple[list[ProductCreate], list[dict]]:
    """Parse CSV text into validated ProductCreate objects.

    Supports both legacy 5-column CSV (name,cost,selling_price,listings,reviews)
    and extended unit-economics columns.
    """
    reader = csv.DictReader(io.StringIO(csv_text.lstrip("\ufeff")))
    if not reader.fieldnames:
        return [], [{"row": 0, "error": "CSV file is empty or missing header row"}]

    required = {"name", "cost", "selling_price"}
    headers = {h.strip().lower() for h in reader.fieldnames if h}
    missing = required - headers
    if missing:
        return [], [{"row": 0, "error": f"Missing required CSV columns: {', '.join(sorted(missing))}"}]

    products: list[ProductCreate] = []
    errors: list[dict] = []

    for idx, raw_row in enumerate(reader, start=2):
        row = {(k or "").strip().lower(): (v or "").strip() for k, v in raw_row.items()}
        if not any(row.values()):
            continue
        try:
            demand_raw = row.get("demand_score") or row.get("demand") or ""
            demand_val = float(demand_raw) if demand_raw != "" else None
            products.append(
                ProductCreate(
                    name=row["name"],
                    category=row.get("category") or "General",
                    sku=row.get("sku") or None,
                    currency=(row.get("currency") or default_currency).upper(),
                    business_model=row.get("business_model") or "inventory_resale",  # type: ignore[arg-type]
                    cost=float(row["cost"]),
                    selling_price=float(row["selling_price"]),
                    shipping_cost=_opt_float(row, "shipping_cost", 0.0),
                    customs_duty=_opt_float(row, "customs_duty", 0.0),
                    taxes=_opt_float(row, "taxes", 0.0),
                    platform_fee=_opt_float(row, "platform_fee", 0.0),
                    payment_fee=_opt_float(row, "payment_fee", 0.0),
                    ad_cost=_opt_float(row, "ad_cost", 0.0),
                    return_rate_pct=_opt_float(row, "return_rate_pct", 5.0),
                    other_cost=_opt_float(row, "other_cost", 0.0),
                    listings=_opt_int(row, "listings", 0),
                    reviews=_opt_int(row, "reviews", 0),
                    demand_score=demand_val,
                    demand_keyword=row.get("demand_keyword") or normalize_keyword(row["name"]),
                    notes=row.get("notes") or "",
                )
            )
        except Exception as exc:
            errors.append({"row": idx, "name": row.get("name", ""), "error": str(exc)})

    return products, errors
