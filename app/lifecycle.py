"""Product lifecycle rules and optimization suggestions."""

from __future__ import annotations

STAGES = ("TESTING", "GROWING", "STABLE", "WEAK", "REMOVE_CANDIDATE")

OPTIMIZATION_PLAYBOOK = {
    "WEAK": [
        "Run a controlled price test (+5% to +10% or bundle pricing).",
        "Negotiate lower unit cost or MOQ with an alternative supplier.",
        "Improve listing title, images, and value proposition before spending more on ads.",
        "Narrow target audience or pause high-CAC creatives.",
        "Test an alternative sales channel (marketplace vs direct store).",
    ],
    "TESTING": [
        "Collect at least 15–30 real sessions/inquiries before judging demand.",
        "Add at least 2 verified supplier quotes to compare landed cost.",
        "Validate shipping, payment, and return/RTO fees against actual quotes.",
    ],
    "GROWING": [
        "Monitor stock/supplier lead time to prevent stockouts.",
        "Protect margin before scaling ad spend aggressively.",
    ],
    "STABLE": [
        "Audit net profit and refund rate monthly.",
        "Negotiate bulk-tier pricing with top reliable supplier.",
    ],
    "REMOVE_CANDIDATE": [
        "Review logged optimization attempts and confirm negative trend.",
        "Liquidate remaining inventory carefully before archiving SKU.",
    ],
}

MIN_OPTIMIZATION_ATTEMPTS_FOR_REMOVAL = 3


def validate_lifecycle_transition(
    *,
    current_stage: str,
    target_stage: str,
    optimization_attempts: int,
    latest_net_profit: float | None,
    force: bool = False,
) -> tuple[bool, str]:
    """Prevent premature 2-day product removal unless forced or evidence justifies it."""
    if target_stage not in STAGES:
        return False, f"Invalid lifecycle stage: {target_stage}"
    if target_stage == current_stage:
        return True, "Stage unchanged"

    if target_stage == "REMOVE_CANDIDATE" and not force:
        clearly_unprofitable = latest_net_profit is not None and latest_net_profit < 0
        if optimization_attempts < MIN_OPTIMIZATION_ATTEMPTS_FOR_REMOVAL and not clearly_unprofitable:
            return (
                False,
                f"Cannot move to REMOVE_CANDIDATE yet: only {optimization_attempts}/"
                f"{MIN_OPTIMIZATION_ATTEMPTS_FOR_REMOVAL} optimization attempts logged and product is not loss-making. "
                "Move to WEAK and optimize first, or pass force=true with a documented reason.",
            )

    return True, f"Transition allowed: {current_stage} -> {target_stage}"
