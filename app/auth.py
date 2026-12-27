"""Optional constant-time owner API key protection for production deployments."""

from __future__ import annotations

import hmac

from fastapi import HTTPException, Request

from app.config import settings


def is_auth_enabled() -> bool:
    return bool(settings.owner_api_key.strip())


def extract_request_token(request: Request) -> str:
    header_key = request.headers.get("X-API-Key", "").strip()
    if header_key:
        return header_key
    auth_header = request.headers.get("Authorization", "").strip()
    if auth_header.lower().startswith("bearer "):
        return auth_header[7:].strip()
    cookie_key = request.cookies.get("ai_ceo_api_key", "").strip()
    if cookie_key:
        return cookie_key
    return ""


def verify_owner_request(request: Request) -> None:
    """Enforce OWNER_API_KEY on protected API endpoints when configured."""
    expected = settings.owner_api_key.strip()
    if not expected:
        return
    provided = extract_request_token(request)
    if not provided or not hmac.compare_digest(provided, expected):
        raise HTTPException(
            status_code=401,
            detail="Unauthorized: provide valid X-API-Key or Bearer token (OWNER_API_KEY is enabled).",
            headers={"WWW-Authenticate": "Bearer"},
        )
