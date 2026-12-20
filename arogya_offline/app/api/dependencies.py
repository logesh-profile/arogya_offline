"""FastAPI authentication dependencies for strict per-user isolation."""

from __future__ import annotations

import ipaddress
from typing import Any, Dict, Optional

from fastapi import HTTPException, Request
from starlette.requests import HTTPConnection

from app.db.sqlite_store import get_guardian_by_token, get_user_by_token, record_audit_log

_LOCAL_HOSTS = {"127.0.0.1", "::1", "localhost", "testclient"}


def _is_loopback_host(raw_host: str) -> bool:
    host = (raw_host or "").strip().lower()
    if host in _LOCAL_HOSTS:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def is_local_request(conn: HTTPConnection) -> bool:
    """Return True only for direct localhost traffic (never for Cloudflare Tunnel / remote LAN clients)."""
    client_host = (conn.client.host if conn.client else "") or ""
    if not _is_loopback_host(client_host):
        return False
    for hdr in ("cf-connecting-ip", "x-forwarded-for", "x-real-ip"):
        raw = (conn.headers.get(hdr) or "").strip()
        if not raw:
            continue
        first_hop = raw.split(",")[0].strip()
        if first_hop and not _is_loopback_host(first_hop):
            return False
    return True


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


def get_client_ip(conn: HTTPConnection) -> str:
    fwd = (conn.headers.get("cf-connecting-ip") or conn.headers.get("x-forwarded-for") or "").strip()
    if fwd:
        return fwd.split(",")[0].strip()[:64]
    return ((conn.client.host if conn.client else "") or "")[:64]


def get_current_actor(request: Request) -> Optional[Dict[str, Any]]:
    """Resolve the active authenticated user, counsellor, admin, or guardian cleanly."""
    tok = extract_session_token(request)
    if tok:
        u = get_user_by_token(tok)
        if u:
            return u
        g = get_guardian_by_token(tok)
        if g:
            return g
    g_cookie = request.cookies.get("arogya_guardian_session")
    if g_cookie:
        g = get_guardian_by_token(g_cookie)
        if g:
            return g
    return None


def require_actor_role(request: Request, *allowed_roles: str) -> Dict[str, Any]:
    """Enforce strict RBAC returning 401 when unauthenticated and 403 + audit entry for wrong roles."""
    actor = get_current_actor(request)
    if not actor:
        raise HTTPException(status_code=401, detail="Authentication required.")
    role = str(actor.get("role") or "user").lower()
    if role not in {r.lower() for r in allowed_roles}:
        record_audit_log(
            actor_id=str(actor.get("id") or ""),
            actor_role=role,
            action="role_access_denied",
            target_type="endpoint",
            target_id=str(request.url.path),
            status="denied_403",
            detail=f"Role '{role}' blocked from {request.url.path} (allowed: {', '.join(allowed_roles)})",
            ip_address=get_client_ip(request),
        )
        raise HTTPException(
            status_code=403,
            detail=f"Access forbidden for role '{role}'. Required: {', '.join(allowed_roles)}.",
        )
    return actor


def get_effective_user(request: Request) -> Dict[str, Any]:
    """Return authenticated user dict or isolated guest workspace (strictly rejecting guardian/staff roles)."""
    raw_tok = extract_session_token(request)
    if raw_tok and get_guardian_by_token(raw_tok):
        record_audit_log(
            actor_role="guardian",
            action="role_access_denied",
            target_type="endpoint",
            target_id=str(request.url.path),
            status="denied_403",
            detail="Guardian token rejected on user conversation endpoint",
            ip_address=get_client_ip(request),
        )
        raise HTTPException(status_code=403, detail="Guardian accounts cannot access user conversation endpoints.")
    user = get_current_user(request)
    if user:
        role = str(user.get("role") or "user").lower()
        if role != "user":
            record_audit_log(
                actor_id=str(user.get("id") or ""),
                actor_role=role,
                action="role_access_denied",
                target_type="endpoint",
                target_id=str(request.url.path),
                status="denied_403",
                detail=f"Staff role '{role}' cannot access private user conversation endpoint",
                ip_address=get_client_ip(request),
            )
            raise HTTPException(
                status_code=403,
                detail=f"Role '{role}' cannot access private user conversation endpoints.",
            )
        return user
    return {
        "id": "guest_user",
        "username": "guest",
        "display_name": "Guest Space",
        "companion_name": "Arogya",
        "voice_id": "en_female",
        "role": "user",
        "is_guest": True,
    }
