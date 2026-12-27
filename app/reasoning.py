"""AI CEO structured reasoning layer (deterministic offline engine + LLM-ready hook)."""

from __future__ import annotations

from app.config import settings
from app.lifecycle import OPTIMIZATION_PLAYBOOK
from app.scoring import EvaluationResult


def generate_ceo_brief(
    *,
    product: dict,
    evaluation: EvaluationResult,
    best_quote: dict | None,
    past_decisions: list[dict],
) -> dict:
    """Produce a transparent, evidence-backed executive brief without requiring paid API keys."""
    econ = evaluation.economics
    next_actions: list[str] = []

    if evaluation.decision == "REJECT":
        if econ["net_profit"] <= 0:
            next_actions.append("Do NOT stock or advertise at current pricing/cost structure.")
            next_actions.append(
                f"To break even before profit, selling price must exceed {econ['currency']} {econ['total_cost']:.2f} "
                f"or landed cost must drop below {econ['currency']} {(econ['selling_price'] - (econ['total_cost'] - econ['landed_cost'])):.2f}."
            )
        else:
            next_actions.append("Park this SKU and prioritize higher-margin or lower-risk opportunities.")
    elif evaluation.decision == "HOLD":
        next_actions.extend(OPTIMIZATION_PLAYBOOK["WEAK"][:2])
    elif evaluation.decision == "TEST":
        next_actions.extend(OPTIMIZATION_PLAYBOOK["TESTING"][:3])
    else:
        next_actions.append("Submit a small capped test order through Owner Approval Gate.")
        next_actions.append("Verify supplier sample quality, packaging, and real delivery SLA.")

    if product.get("demand_score") is None:
        next_actions.append("Add a real demand score (marketplace search volume or Trends) to raise confidence.")

    if best_quote is None:
        next_actions.append("Attach at least 2 supplier quotes to compare landed cost and reliability.")

    if past_decisions:
        last = past_decisions[0]
        memory_note = (
            f"Memory: previous owner action was {last['owner_action']}"
            + (f" (budget {econ['currency']} {last['approved_budget']:.2f})" if last.get("approved_budget") else "")
            + f" on {last['created_at'][:10]}."
        )
    else:
        memory_note = "Memory: no prior owner decisions recorded for this product."

    summary = (
        f"{product['name']} scores {evaluation.total_score:.1f}/100 ({evaluation.decision}) "
        f"with {evaluation.confidence_score:.0f}% confidence. "
        f"Net profit is {econ['currency']} {econ['net_profit']:.2f}/unit ({econ['margin_pct']:.1f}% margin, {econ['roi_pct']:.1f}% ROI). "
        f"Recommended model: {evaluation.business_model_recommended.replace('_', ' ')}."
    )

    return {
        "provider": "deterministic" if settings.llm_provider == "deterministic" else f"deterministic (fallback; {settings.llm_provider} not wired)",
        "summary": summary,
        "recommended_action": evaluation.decision,
        "recommended_model": evaluation.business_model_recommended,
        "memory_context": memory_note,
        "next_actions": next_actions,
        "risk_flags": [r for r in evaluation.decision_reasons if "Guardrail" in r or "risk" in r.lower() or "unavailable" in r.lower() or "unverified" in r.lower() or "Missing" in r],
    }
