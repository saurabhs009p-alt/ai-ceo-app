"""Bounded 0-100 product scoring, hard risk guardrails, and business model selection."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Optional

from app.finance import UnitEconomics


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


@dataclass(frozen=True)
class EvaluationResult:
    profit_score: float
    demand_score_norm: float
    competition_score: float
    competition_component: float
    supplier_bonus: float
    risk_penalty: float
    total_score: float
    confidence_score: float
    decision: str
    decision_reasons: list[str]
    business_model_recommended: str
    economics: dict

    def to_dict(self) -> dict:
        return asdict(self)


def compute_competition_score(listings: int, reviews: int, demand_score: Optional[float]) -> float:
    """Return bounded 0-100 competition pressure score (higher = harder competition)."""
    lst = max(0, int(listings))
    rev = max(0, int(reviews))

    listing_pressure = min(lst / 500.0, 1.0) * 45.0
    review_pressure = min(rev / 1000.0, 1.0) * 40.0
    # Strong demand absorbs some competition, but never pushes pressure negative.
    demand_relief = ((clamp(demand_score, 0.0, 100.0) / 100.0) * 20.0) if demand_score is not None else 0.0

    # Add modest base so zero-listing markets with unknown demand don't claim zero competition.
    base_uncertainty = 15.0 if (lst == 0 and rev == 0 and demand_score is None) else 0.0
    raw = listing_pressure + review_pressure + base_uncertainty - demand_relief
    return round(clamp(raw, 0.0, 100.0), 2)


def recommend_business_model(econ: UnitEconomics, best_quote: Optional[dict]) -> str:
    """Choose the most suitable fulfilment model from unit economics and supplier terms."""
    moq = int(best_quote["moq"]) if best_quote else 0
    if econ.net_profit <= 0:
        return "marketplace_affiliate"
    if econ.margin_pct >= 25 and moq <= 50 and econ.return_rate_pct <= 12:
        return "inventory_resale"
    if econ.landed_cost >= 1000 or moq > 100 or econ.return_rate_pct > 15:
        return "supplier_direct"
    return "supplier_direct" if best_quote is None else "inventory_resale"


def evaluate_product(
    *,
    economics: UnitEconomics,
    listings: int,
    reviews: int,
    demand_score: Optional[float],
    demand_source: str,
    best_quote: Optional[dict] = None,
    min_margin_pct: float = 10.0,
) -> EvaluationResult:
    """Evaluate a product with strictly bounded 0-100 scoring and hard loss guardrails."""
    reasons: list[str] = []
    confidence = 100.0

    # 1. Profit score (0-40), currency-agnostic via Margin % and ROI %.
    if economics.net_profit <= 0:
        profit_score = 0.0
        reasons.append(f"Loss-making unit economics: net profit {economics.currency} {economics.net_profit:.2f}")
    else:
        margin_pts = clamp(economics.margin_pct / 35.0, 0.0, 1.0) * 24.0
        roi_pts = clamp(economics.roi_pct / 80.0, 0.0, 1.0) * 16.0
        profit_score = margin_pts + roi_pts
        reasons.append(f"Net margin {economics.margin_pct:.1f}% | ROI {economics.roi_pct:.1f}% ({economics.currency} {economics.net_profit:.2f}/unit)")

    # 2. Demand score (0-25). Missing demand is NEVER faked as 30.
    if demand_score is None:
        demand_norm = 10.0
        confidence -= 25.0
        reasons.append("Demand data unavailable (neutral placeholder used; confidence reduced)")
    else:
        clamped_demand = clamp(float(demand_score), 0.0, 100.0)
        demand_norm = (clamped_demand / 100.0) * 25.0
        reasons.append(f"Demand signal {clamped_demand:.0f}/100 (source: {demand_source})")

    # 3. Competition component (0-20), derived from bounded 0-100 competition pressure.
    comp_score = compute_competition_score(listings, reviews, demand_score)
    comp_component = (1.0 - comp_score / 100.0) * 20.0
    if comp_score >= 65:
        reasons.append(f"High competition pressure ({comp_score:.1f}/100)")
    elif comp_score <= 30:
        reasons.append(f"Manageable competition ({comp_score:.1f}/100)")

    # 4. Supplier reliability bonus (0-15).
    if best_quote is None:
        supplier_bonus = 6.0
        confidence -= 15.0
        reasons.append("No supplier quote attached yet (add verified quotes before buying)")
    else:
        rel = clamp(float(best_quote.get("reliability_score", 50.0)), 0.0, 100.0)
        verified = bool(best_quote.get("verified"))
        supplier_bonus = (rel / 100.0) * (15.0 if verified else 11.0)
        if not verified:
            confidence -= 10.0
            reasons.append(f"Best supplier '{best_quote['supplier_name']}' is unverified")
        else:
            reasons.append(f"Verified supplier '{best_quote['supplier_name']}' ({rel:.0f}/100 reliability)")

    # 5. Risk penalty (0-20).
    risk_penalty = 0.0
    if economics.return_rate_pct >= 25:
        risk_penalty += 12.0
        reasons.append(f"Very high return rate assumption ({economics.return_rate_pct:.1f}%)")
    elif economics.return_rate_pct >= 12:
        risk_penalty += 6.0
        reasons.append(f"Elevated return risk ({economics.return_rate_pct:.1f}%)")

    if economics.ad_cost == 0 and economics.platform_fee == 0 and economics.payment_fee == 0:
        risk_penalty += 4.0
        confidence -= 10.0
        reasons.append("Missing ad/platform/payment fees — profit estimate may be optimistic")

    if best_quote is not None and int(best_quote.get("moq", 1)) >= 200:
        risk_penalty += 4.0
        reasons.append(f"High MOQ ({best_quote['moq']} units) locks up working capital")

    risk_penalty = clamp(risk_penalty, 0.0, 20.0)
    confidence = round(clamp(confidence, 10.0, 100.0), 1)
    total_score = round(clamp(profit_score + demand_norm + comp_component + supplier_bonus - risk_penalty, 0.0, 100.0), 2)

    # 6. Hard decision guardrails (profit, margin, risk, confidence are ALL enforced).
    if economics.selling_price <= 0:
        decision = "REJECT"
        reasons.append("Guardrail: selling price must be greater than zero")
    elif economics.net_profit <= 0:
        decision = "REJECT"
        reasons.append("Guardrail: rejected because net profit is zero or negative")
    elif economics.return_rate_pct >= 30:
        decision = "HOLD" if total_score >= 45 else "REJECT"
        reasons.append("Guardrail: return rate >= 30% blocks SELL rating")
    elif economics.margin_pct < min_margin_pct:
        decision = "HOLD" if total_score >= 40 else "REJECT"
        reasons.append(f"Guardrail: net margin below minimum threshold ({min_margin_pct:.1f}%)")
    elif total_score >= 70 and confidence >= 60 and economics.margin_pct >= 18:
        if demand_score is None and best_quote is None:
            decision = "TEST"
            reasons.append("Guardrail: missing both demand signal and supplier quote — capped at TEST")
        else:
            decision = "SELL"
            reasons.append("Strong opportunity — requires Owner Approval Gate before purchasing")
    elif total_score >= 45:
        decision = "TEST"
        reasons.append("Worth a small capped test once missing data/quotes are verified")
    elif total_score >= 30:
        decision = "HOLD"
        reasons.append("Needs better supplier cost, pricing, or demand proof before testing")
    else:
        decision = "REJECT"
        reasons.append("Weak overall score across profit, demand, competition, and risk")

    recommended_model = recommend_business_model(economics, best_quote)

    return EvaluationResult(
        profit_score=round(profit_score, 2),
        demand_score_norm=round(demand_norm, 2),
        competition_score=comp_score,
        competition_component=round(comp_component, 2),
        supplier_bonus=round(supplier_bonus, 2),
        risk_penalty=round(risk_penalty, 2),
        total_score=total_score,
        confidence_score=confidence,
        decision=decision,
        decision_reasons=reasons,
        business_model_recommended=recommended_model,
        economics=economics.to_dict(),
    )
