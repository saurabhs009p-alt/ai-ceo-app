"""AI CEO Decision OS v2 — FastAPI application entry point."""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api import create_public_router, create_router, mount_ui
from app.config import settings
from app.db import Database
from app.service import evaluate_unscored_products, run_product_evaluation

logger = logging.getLogger("ai_ceo")


async def _periodic_scan(db: Database, interval_minutes: int) -> None:
    """Optional background refresh loop (disabled by default)."""
    while True:
        await asyncio.sleep(interval_minutes * 60)
        try:
            cfg = db.get_settings()
            if not cfg["auto_scan_enabled"]:
                continue
            for product in db.list_products():
                run_product_evaluation(db, product["id"], source="scheduler")
            logger.info("Periodic scan completed.")
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.exception("Periodic scan failed: %s", exc)


def create_app(db_path: str | None = None, seed_csv: bool = True) -> FastAPI:
    db = Database(db_path=db_path or settings.database_path)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if seed_csv:
            seeded = db.seed_from_csv_if_empty()
            if seeded:
                logger.info("Seeded %d products from CSV.", seeded)
            evaluate_unscored_products(db, source="seed")

        task: asyncio.Task | None = None
        if settings.auto_scan_enabled:
            task = asyncio.create_task(_periodic_scan(db, settings.auto_scan_interval_minutes))
        try:
            yield
        finally:
            if task is not None:
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass

    application = FastAPI(
        title="AI CEO Decision OS",
        description="Real unit economics, bounded 0-100 scoring, supplier quote comparison, product lifecycle, P&L ledger, alerts, and owner approval gates.",
        version="2.1.0",
        lifespan=lifespan,
    )
    application.state.db = db
    application.include_router(create_public_router())
    application.include_router(create_router(db))
    mount_ui(application)
    return application


app = create_app()