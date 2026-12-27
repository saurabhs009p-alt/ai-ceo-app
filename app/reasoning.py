"""AI CEO structured reasoning layer (deterministic offline engine + optional Gemini/OpenAI HTTP hook)."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Optional

from app.config import settings
from app.lifecycle import OPTIMIZATION_PLAYBOOK
from app.scoring import EvaluationResult


def _build_prompt(product: dict, evaluation: EvaluationResult, best_quote: dict | None, past_decisions: list[dict]) -> str:
    payload = {
        "product": {
            "name": product["name"],
            "category": product["category"],
            "currency": product["currency"],
            "lifecycle_stage": product["lifecycle_stage"],
            "optimization_attempts": product["optimization_attempts"],
        },
        "evaluation": {
            "score": evaluation.total_score,
            "confidence": evaluation.confidence_score,
            "decision": evaluation.decision,
            "recommended_model": evaluation.business_model_recommended,
            "economics": evaluation.economics,
            "reasons": evaluation.decision_reasons,
        },
        "best_quote": best_quote,
        "past_decisions": past_decisions[:3],
    }
    return (
        "You are an objective, zero-hype e-commerce business analyst. "
        "Given the JSON below, respond ONLY with valid JSON containing keys: "
        '"summary" (2 concise sentences citing exact numbers), '
        '"next_actions" (list of 2-4 concrete actions), and '
        '"risk_flags" (list of concrete risks/missing data). '
        "Never contradict the hard decision guardrail (loss-making products must stay REJECT).\n\n"
        f"{json.dumps(payload)}"
    )


def _call_gemini(prompt: str) -> Optional[dict]:
    if not settings.gemini_api_key:
        return None
    model = settings.llm_model or "gemini-2.0-flash"
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={settings.gemini_api_key}"
    body = json.dumps({
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.2},
    }).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=12) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    text = data["candidates"][0]["content"]["parts"][0]["text"]
    parsed = json.loads(text)
    if not isinstance(parsed, dict) or "summary" not in parsed:
        return None
    return parsed


def _call_openai(prompt: str) -> Optional[dict]:
    if not settings.openai_api_key:
        return None
    model = settings.llm_model or "gpt-4o-mini"
    url = "https://api.openai.com/v1/chat/completions"
    body = json.dumps({
        "model": model,
        "response_format": {"type": "json_object"},
        "temperature": 0.2,
        "messages": [
            {"role": "system", "content": "Respond only with valid JSON."},
            {"role": "user", "content": prompt},
        ],
    }).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {settings.openai_api_key}",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=12) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    text = data["choices"][0]["message"]["content"]
    parsed = json.loads(text)
    if not isinstance(parsed, dict) or "summary" not in parsed:
        return None
    return parsed


def generate_ceo_brief(
    *,
    product: dict,
    evaluation: EvaluationResult,
    best_quote: dict | None,
    past_decisions: list[dict],
) -> dict:
    """Produce a transparent, evidence-backed executive brief.

    Uses Gemini or OpenAI only when explicitly configured via env vars.
    Falls back cleanly to the deterministic engine with an honest provider label.
    """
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

    deterministic_summary = (
        f"{product['name']} scores {evaluation.total_score:.1f}/100 ({evaluation.decision}) "
        f"with {evaluation.confidence_score:.0f}% confidence. "
        f"Net profit is {econ['currency']} {econ['net_profit']:.2f}/unit ({econ['margin_pct']:.1f}% margin, {econ['roi_pct']:.1f}% ROI). "
        f"Recommended model: {evaluation.business_model_recommended.replace('_', ' ')}."
    )
    default_risks = [
        r for r in evaluation.decision_reasons
        if "Guardrail" in r or "risk" in r.lower() or "unavailable" in r.lower() or "unverified" in r.lower() or "Missing" in r
    ]

    provider_label = "deterministic"
    summary = deterministic_summary
    final_actions = next_actions
    final_risks = default_risks

    req_provider = settings.llm_provider
    if req_provider in {"gemini", "openai"}:
        prompt = _build_prompt(product, evaluation, best_quote, past_decisions)
        try:
            llm_out = _call_gemini(prompt) if req_provider == "gemini" else _call_openai(prompt)
            if llm_out:
                provider_label = req_provider
                summary = str(llm_out.get("summary") or deterministic_summary)
                if isinstance(llm_out.get("next_actions"), list) and llm_out["next_actions"]:
                    final_actions = [str(x) for x in llm_out["next_actions"][:5]]
                if isinstance(llm_out.get("risk_flags"), list):
                    final_risks = [str(x) for x in llm_out["risk_flags"][:6]]
            else:
                provider_label = f"deterministic (fallback; {req_provider} API key missing)"
        except (urllib.error.URLError, TimeoutError, ValueError, KeyError, json.JSONDecodeError) as exc:
            provider_label = f"deterministic (fallback; {req_provider} error: {type(exc).__name__})"

    return {
        "provider": provider_label,
        "summary": summary,
        "recommended_action": evaluation.decision,
        "recommended_model": evaluation.business_model_recommended,
        "memory_context": memory_note,
        "next_actions": final_actions,
        "risk_flags": final_risks,
    }
