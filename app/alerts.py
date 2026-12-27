"""Daily executive digest builder and zero-dependency alert delivery (Telegram, Webhook, Email)."""

from __future__ import annotations

import json
import smtplib
import urllib.error
import urllib.request
from email.message import EmailMessage
from typing import Any

from app.config import settings
from app.db import Database
from app.service import build_product_view


def build_daily_digest(db: Database) -> dict[str, Any]:
    """Build a structured, honest daily digest of opportunities, risks, and actual P&L."""
    products = [build_product_view(db, p) for p in db.list_products()]
    cfg = db.get_settings()
    pnl = db.get_pnl_summary()

    scored = [p for p in products if p["latest_evaluation"] is not None]
    scored.sort(key=lambda p: p["latest_evaluation"]["total_score"], reverse=True)

    top = [
        {
            "id": p["id"],
            "name": p["name"],
            "decision": p["latest_evaluation"]["decision"],
            "score": p["latest_evaluation"]["total_score"],
            "net_profit": p["latest_evaluation"]["net_profit"],
            "margin_pct": p["latest_evaluation"]["margin_pct"],
            "currency": p["currency"],
        }
        for p in scored
        if p["latest_evaluation"]["decision"] in {"SELL", "TEST"}
    ][:3]

    missing_demand = [p["name"] for p in products if p["demand_score"] is None]
    missing_quotes = [p["name"] for p in products if p["quotes_count"] == 0]
    weak_or_remove = [
        f"{p['name']} ({p['lifecycle_stage']})"
        for p in products
        if p["lifecycle_stage"] in {"WEAK", "REMOVE_CANDIDATE"}
    ]

    lines = [
        "AI CEO Decision OS — Daily Digest",
        f"Tracked Products: {len(products)} | Spending Limit: {cfg['default_currency']} {cfg['owner_spending_limit']:.2f}",
        "",
        "Top Opportunities (up to 3):",
    ]
    if top:
        for i, item in enumerate(top, start=1):
            lines.append(
                f"  {i}. {item['name']} — {item['decision']} | Score {item['score']:.1f}/100 | "
                f"{item['currency']} {item['net_profit']:.2f}/unit ({item['margin_pct']:.1f}% margin)"
            )
    else:
        lines.append("  None currently meet SELL/TEST thresholds.")

    lines.append("")
    lines.append(
        f"Actual P&L: {pnl['order_count']} orders | Net Rev {pnl['default_currency']} {pnl['net_revenue']:.2f} | "
        f"Net Profit {pnl['default_currency']} {pnl['actual_net_profit']:.2f} | "
        f"Return Rate {pnl['return_rate_actual_pct']:.1f}%"
    )
    if weak_or_remove:
        lines.append(f"Lifecycle Attention: {', '.join(weak_or_remove[:5])}")
    if missing_demand:
        lines.append(f"Missing Demand Data ({len(missing_demand)}): {', '.join(missing_demand[:5])}")
    if missing_quotes:
        lines.append(f"Missing Supplier Quotes ({len(missing_quotes)}): {', '.join(missing_quotes[:5])}")
    lines.append("")
    lines.append("Reminder: Auto-purchasing is locked. All orders require owner approval.")

    return {
        "title": "AI CEO Decision OS — Daily Digest",
        "text": "\n".join(lines),
        "top_opportunities": top,
        "missing_demand_count": len(missing_demand),
        "missing_quotes_count": len(missing_quotes),
        "weak_or_remove": weak_or_remove,
        "pnl": {
            "order_count": pnl["order_count"],
            "net_revenue": pnl["net_revenue"],
            "actual_net_profit": pnl["actual_net_profit"],
            "return_rate_actual_pct": pnl["return_rate_actual_pct"],
            "currency": pnl["default_currency"],
        },
        "configured_channels": get_configured_channels(),
    }


def get_configured_channels() -> dict[str, bool]:
    return {
        "telegram": bool(settings.telegram_bot_token and settings.telegram_chat_id),
        "webhook": bool(settings.alert_webhook_url),
        "email": bool(settings.smtp_host and settings.alert_email_to),
    }


def send_telegram(text: str) -> dict[str, Any]:
    if not (settings.telegram_bot_token and settings.telegram_chat_id):
        return {"channel": "telegram", "status": "not_configured"}
    url = f"https://api.telegram.org/bot{settings.telegram_bot_token}/sendMessage"
    payload = json.dumps({"chat_id": settings.telegram_chat_id, "text": text}).encode("utf-8")
    req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=10) as resp:
        return {"channel": "telegram", "status": "sent", "http_status": resp.status}


def send_webhook(digest: dict[str, Any]) -> dict[str, Any]:
    if not settings.alert_webhook_url:
        return {"channel": "webhook", "status": "not_configured"}
    payload = json.dumps({"text": digest["text"], "digest": digest}).encode("utf-8")
    req = urllib.request.Request(
        settings.alert_webhook_url,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=10) as resp:
        return {"channel": "webhook", "status": "sent", "http_status": resp.status}


def send_email(subject: str, text: str) -> dict[str, Any]:
    if not (settings.smtp_host and settings.alert_email_to):
        return {"channel": "email", "status": "not_configured"}
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = settings.smtp_from or settings.smtp_user or "ai-ceo@localhost"
    msg["To"] = settings.alert_email_to
    msg.set_content(text)
    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10) as server:
        if settings.smtp_use_tls:
            server.starttls()
        if settings.smtp_user and settings.smtp_password:
            server.login(settings.smtp_user, settings.smtp_password)
        server.send_message(msg)
    return {"channel": "email", "status": "sent"}


def dispatch_daily_digest(db: Database, *, dry_run: bool = False) -> dict[str, Any]:
    digest = build_daily_digest(db)
    if dry_run:
        return {"dry_run": True, "digest": digest, "deliveries": []}

    deliveries: list[dict[str, Any]] = []
    for name, fn in (
        ("telegram", lambda: send_telegram(digest["text"])),
        ("webhook", lambda: send_webhook(digest)),
        ("email", lambda: send_email(digest["title"], digest["text"])),
    ):
        try:
            deliveries.append(fn())
        except (urllib.error.URLError, smtplib.SMTPException, TimeoutError, OSError) as exc:
            deliveries.append({"channel": name, "status": "failed", "error": str(exc)})

    return {"dry_run": False, "digest": digest, "deliveries": deliveries}
