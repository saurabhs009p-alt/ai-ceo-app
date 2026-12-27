"""Currency conversion helper using explicit rates (INR baseline, zero silent fake FX)."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any

# Conservative reference baseline rates relative to 1 USD (explicitly tagged as manual_reference).
DEFAULT_USD_RATES: dict[str, float] = {
    "USD": 1.0,
    "INR": 84.0,
    "EUR": 0.92,
    "GBP": 0.79,
}


def convert_currency(
    amount: float,
    from_currency: str,
    to_currency: str,
    usd_rates: dict[str, float] | None = None,
) -> float:
    """Convert amount between supported currencies using rates relative to 1 USD."""
    rates = {k.upper(): float(v) for k, v in (usd_rates or DEFAULT_USD_RATES).items() if float(v) > 0}
    src = from_currency.upper()
    dst = to_currency.upper()
    if src == dst:
        return round(float(amount), 2)
    if src not in rates or dst not in rates:
        raise ValueError(f"Unsupported currency conversion: {src} -> {dst}")
    usd_amount = float(amount) / rates[src]
    return round(usd_amount * rates[dst], 2)


def fetch_live_usd_rates(base_currencies: tuple[str, ...] = ("INR", "EUR", "GBP")) -> dict[str, Any]:
    """Optionally fetch live FX rates from open.er-api.com (no API key required)."""
    url = "https://open.er-api.com/v6/latest/USD"
    try:
        req = urllib.request.Request(url, headers={"Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        all_rates = data.get("rates") or {}
        selected = {"USD": 1.0}
        for code in base_currencies:
            if code in all_rates:
                selected[code] = round(float(all_rates[code]), 4)
        return {"source": "open.er-api.com", "rates": selected, "ok": True}
    except (urllib.error.URLError, TimeoutError, ValueError, json.JSONDecodeError) as exc:
        return {"source": "unavailable", "rates": dict(DEFAULT_USD_RATES), "ok": False, "error": type(exc).__name__}
