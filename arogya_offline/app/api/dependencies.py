"""FastAPI authentication dependencies for strict per-user isolation."""

from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import HTTPException, Request

from app.db.sqlite_store import get_guardian_by_token, get_user_by_token


def extract_session_token(request: Request) -> Optional[str]:
    """Extract session token from Bearer header, HTTP-only cookie, or query string."""
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        token = auth_header.split(" ", 1)[1].strip()
        if token:
            return token

    cookie_token = request.cookies.get("arogya_offline_session")
    if cookie_token:
        return cookie_token.strip()

    query_token = request.query_params.get("token")
    if query_token:
        return query_token.strip()

    return None


def get_current_user(request: Request) -> Optional[Dict[str, Any]]:
    token = extract_session_token(request)
    if not token:
        return None
    return get_user_by_token(token)


def extract_guardian_token(request: Request) -> Optional[str]:
    """Extract guardian session token from Bearer header, guardian cookie, or query string."""
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        token = auth_header.split(" ", 1)[1].strip()
        if token:
            return token

    cookie_token = request.cookies.get("arogya_guardian_session")
    if cookie_token:
        return cookie_token.strip()

    query_token = request.query_params.get("token")
    if query_token:
        return query_token.strip()

    return None


def get_current_guardian(request: Request) -> Optional[Dict[str, Any]]:
    token = extract_guardian_token(request)
    if not token:
        return None
    return get_guardian_by_token(token)


def get_effective_user(request: Request) -> Dict[str, Any]:
    """Return authenticated user dict or isolated guest workspace (strictly rejecting guardian tokens)."""
    raw_tok = extract_session_token(request)
    if raw_tok and raw_tok.startswith("grd_") and get_guardian_by_token(raw_tok):
        raise HTTPException(status_code=403, detail="Guardian accounts cannot access user conversation endpoints.")
    user = get_current_user(request)
    if user:
        return user
    return {
        "id": "guest_user",
        "username": "guest",
        "display_name": "Guest Space",
        "companion_name": "Arogya",
        "voice_id": "en_female",
        "is_guest": True,
    }
