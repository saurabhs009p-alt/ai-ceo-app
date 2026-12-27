"""Real unit economics & landed-cost calculation engine."""

from __future__ import annotations

from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class UnitEconomics:
    currency: str
    selling_price: float
    unit_cost: float
    shipping_cost: float
    customs_duty: float
    taxes: float
    landed_cost: float
    platform_fee: float
    payment_fee: float
    ad_cost: float
    return_rate_pct: float
    return_provision: float
    other_cost: float
    total_cost: float
    net_profit: float
    margin_pct: float
    roi_pct: float

    def to_dict(self) -> dict:
        return asdict(self)


def calculate_unit_economics(
    *,
    cost: float,
    selling_price: float,
    shipping_cost: float = 0.0,
    customs_duty: float = 0.0,
    taxes: float = 0.0,
    platform_fee: float = 0.0,
    payment_fee: float = 0.0,
    ad_cost: float = 0.0,
    return_rate_pct: float = 5.0,
    other_cost: float = 0.0,
    currency: str = "INR",
) -> UnitEconomics:
    """Compute landed cost, return provision, total cost, net profit, margin %, and ROI %."""
    unit_cost = max(0.0, float(cost))
    sell = max(0.0, float(selling_price))
    ship = max(0.0, float(shipping_cost))
    customs = max(0.0, float(customs_duty))
    tax = max(0.0, float(taxes))
    plat = max(0.0, float(platform_fee))
    pay = max(0.0, float(payment_fee))
    ads = max(0.0, float(ad_cost))
    ret_rate = min(100.0, max(0.0, float(return_rate_pct)))
    other = max(0.0, float(other_cost))

    landed = unit_cost + ship + customs + tax
    return_provision = sell * (ret_rate / 100.0)
    total_cost = landed + plat + pay + ads + return_provision + other
    net_profit = sell - total_cost

    margin_pct = (net_profit / sell * 100.0) if sell > 0 else (-100.0 if total_cost > 0 else 0.0)
    roi_pct = (net_profit / landed * 100.0) if landed > 0 else (0.0 if net_profit == 0 else (100.0 if net_profit > 0 else -100.0))

    return UnitEconomics(
        currency=currency.upper(),
        selling_price=round(sell, 2),
        unit_cost=round(unit_cost, 2),
        shipping_cost=round(ship, 2),
        customs_duty=round(customs, 2),
        taxes=round(tax, 2),
        landed_cost=round(landed, 2),
        platform_fee=round(plat, 2),
        payment_fee=round(pay, 2),
        ad_cost=round(ads, 2),
        return_rate_pct=round(ret_rate, 2),
        return_provision=round(return_provision, 2),
        other_cost=round(other, 2),
        total_cost=round(total_cost, 2),
        net_profit=round(net_profit, 2),
        margin_pct=round(margin_pct, 2),
        roi_pct=round(roi_pct, 2),
    )


def calculate_quote_landed_cost(unit_cost: float, shipping_per_unit: float = 0.0, customs_per_unit: float = 0.0) -> float:
    return round(max(0.0, float(unit_cost)) + max(0.0, float(shipping_per_unit)) + max(0.0, float(customs_per_unit)), 2)
