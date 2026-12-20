"""Offline Argon2id local authentication, profile switching & encrypted .arogya backup routes."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Body, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app.api.dependencies import (
    extract_session_token,
    get_client_ip,
    get_current_user,
    get_effective_user,
    is_local_request,
)
from app.api.rate_limiter import auth_rate_limit, limiter
from app.auth.security import (
    create_pending_google_token,
    verify_google_id_token_str,
    verify_pending_google_token,
)
from app.config import settings
from app.db.sqlite_store import (
    delete_local_user,
    export_user_backup_bundle,
    find_user_by_google,
    get_user_consent,
    import_user_backup_bundle,
    list_local_profiles,
    login_local_user,
    record_audit_log,
    revoke_session_token,
    signup_local_user,
    update_user_consent,
    update_user_preferences,
    upsert_google_user,
)
from app.realtime import sync_hub

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LocalAuthPayload(BaseModel):
    name: str = Field(..., min_length=1, max_length=64)
    password: Optional[str] = Field(default=None, max_length=128)
    handle: Optional[str] = Field(default=None, max_length=32)
    user_id: Optional[str] = Field(default=None, max_length=32)
    role: str = Field(default="user", pattern="^(user|counsellor|admin)$")


class ConsentUpdatePayload(BaseModel):
    store_audio: Optional[bool] = None
    escalation_notify: Optional[bool] = None
    trusted_contact_name: Optional[str] = Field(default=None, max_length=64)
    trusted_contact_email: Optional[str] = Field(default=None, max_length=120)
    trusted_contact_phone: Optional[str] = Field(default=None, max_length=24)


class GoogleAuthPayload(BaseModel):
    credential: Optional[str] = Field(default=None, max_length=4096)
    id_token: Optional[str] = Field(default=None, max_length=4096)
    pending_google_token: Optional[str] = Field(default=None, max_length=4096)
    mode: str = Field(default="auto", pattern="^(auto|login|signup|signup_check)$")
    name: Optional[str] = Field(default=None, max_length=64)
    password: Optional[str] = Field(default=None, max_length=128)
    role: str = Field(default="user", pattern="^(user|counsellor|admin)$")


class PreferencesPayload(BaseModel):
    companion_name: Optional[str] = Field(default=None, max_length=36)
    voice_id: Optional[str] = Field(default=None, max_length=64)
    companion_vibe: Optional[str] = Field(default=None, max_length=24)
    language_pref: Optional[str] = Field(default=None, max_length=12)


class BackupExportPayload(BaseModel):
    passphrase: str = Field(..., min_length=4, max_length=128)


class DeleteAccountPayload(BaseModel):
    password: Optional[str] = Field(default=None, max_length=128)


def _set_session_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        key="arogya_offline_session",
        value=token,
        httponly=True,
        samesite="lax",
        max_age=30 * 24 * 3600,
    )


@router.get("/google-config")
def get_google_auth_config():
    """Return non-secret OAuth Client ID so Android/browser clients know if 1-time Google login is enabled."""
    cid = (settings.google_client_id or "").strip()
    return {"google_enabled": bool(cid), "google_client_id": cid}


@router.post("/google")
@limiter.limit(auth_rate_limit)
async def google_login(payload: GoogleAuthPayload, request: Request, response: Response):
    """Verify Google ID token once online, handle login vs unknown-account signup prompt cleanly, and return local offline session."""
    ip_addr = get_client_ip(request)
    raw_tok = payload.id_token or payload.credential or ""
    info: Optional[dict] = None
    if payload.pending_google_token:
        info = verify_pending_google_token(payload.pending_google_token, expected_kind="user")
        if not info:
            raise HTTPException(status_code=401, detail="Google signup session expired — please select your Gmail again.")
    else:
        try:
            info = verify_google_id_token_str(raw_tok)
        except ValueError as err:
            raise HTTPException(status_code=400, detail=str(err))
        except PermissionError as err:
            record_audit_log(action="google_login_failed", status="denied_401", detail=str(err)[:120], ip_address=ip_addr)
            raise HTTPException(status_code=401, detail=str(err))
        except RuntimeError as err:
            raise HTTPException(status_code=503, detail=str(err))

    existing = find_user_by_google(info["sub"], info["email"])
    if not existing and payload.mode == "login":
        pending_tok = create_pending_google_token(
            sub=info["sub"],
            email=info["email"],
            name=info["name"],
            kind="user",
        )
        return JSONResponse(
            status_code=404,
            content={
                "detail": "This account is not available — do you want to sign up with this account?",
                "code": "account_not_found",
                "email": info["email"],
                "suggested_name": info["name"],
                "pending_google_token": pending_tok,
            },
        )
    if not existing and payload.mode == "signup_check":
        pending_tok = create_pending_google_token(
            sub=info["sub"],
            email=info["email"],
            name=info["name"],
            kind="user",
        )
        return {
            "exists": False,
            "needs_signup_details": True,
            "email": info["email"],
            "suggested_name": info["name"],
            "pending_google_token": pending_tok,
        }

    try:
        result = upsert_google_user(
            google_sub=info["sub"],
            email=info["email"],
            display_name=info["name"],
            role=payload.role,
            custom_name=payload.name,
            password=payload.password,
        )
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err))

    _set_session_cookie(response, result["session_token"])
    record_audit_log(
        actor_id=str(result["user"].get("id") or ""),
        actor_role=str(result["user"].get("role") or "user"),
        action="google_login",
        target_type="account",
        target_id=str(result["user"].get("id") or ""),
        status="ok",
        detail="Verified via Google Sign-In",
        ip_address=ip_addr,
    )
    await sync_hub.emit_event(
        source="user_app",
        action="google_login",
        actor=result["user"].get("display_name") or "User",
        summary="Verified via 1-time Google Sign-In",
    )
    return result


@router.get("/profiles")
def get_profiles(request: Request):
    """Return profile list locally, or privacy-redacted metadata when exposed remotely over LAN/tunnel."""
    profiles = list_local_profiles()
    if settings.lan_mode and not is_local_request(request):
        return {
            "profiles": [],
            "count": len(profiles),
            "max_users": settings.max_local_users,
            "hidden_for_privacy": True,
        }
    return {
        "profiles": profiles,
        "count": len(profiles),
        "max_users": settings.max_local_users,
        "hidden_for_privacy": False,
    }


@router.get("/me")
def get_me(request: Request):
    user = get_current_user(request)
    return {
        "authenticated": bool(user),
        "user": user or get_effective_user(request),
    }


@router.post("/signup")
@limiter.limit(auth_rate_limit)
async def local_signup(payload: LocalAuthPayload, request: Request, response: Response):
    try:
        result = signup_local_user(payload.name, payload.password, handle=payload.handle, role=payload.role)
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err))

    _set_session_cookie(response, result["session_token"])
    record_audit_log(
        actor_id=str(result["user"].get("id") or ""),
        actor_role=str(result["user"].get("role") or "user"),
        action="signup",
        target_type="account",
        target_id=str(result["user"].get("id") or ""),
        status="ok",
        detail=f"Created {result['user'].get('role', 'user')} account",
        ip_address=get_client_ip(request),
    )
    await sync_hub.emit_event(
        source="user_app",
        action="signup",
        actor=result["user"].get("display_name") or "User",
        summary="New user profile created",
    )
    return result


@router.post("/login")
@limiter.limit(auth_rate_limit)
async def local_login(payload: LocalAuthPayload, request: Request, response: Response):
    ip_addr = get_client_ip(request)
    try:
        result = login_local_user(payload.name, payload.password, user_id=payload.user_id)
    except LookupError as err:
        record_audit_log(action="login_failed", status="not_found_404", detail=f"Unknown profile '{payload.name[:32]}'", ip_address=ip_addr)
        raise HTTPException(status_code=404, detail=str(err))
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err))
    except PermissionError as err:
        record_audit_log(action="login_failed", status="denied_401", detail=f"Wrong PIN for '{payload.name[:32]}'", ip_address=ip_addr)
        raise HTTPException(status_code=401, detail=str(err))

    _set_session_cookie(response, result["session_token"])
    record_audit_log(
        actor_id=str(result["user"].get("id") or ""),
        actor_role=str(result["user"].get("role") or "user"),
        action="login",
        target_type="account",
        target_id=str(result["user"].get("id") or ""),
        status="ok",
        detail="Signed in",
        ip_address=ip_addr,
    )
    await sync_hub.emit_event(
        source="user_app",
        action="login",
        actor=result["user"].get("display_name") or "User",
        summary="User signed in",
    )
    return result


@router.post("/logout")
def local_logout(request: Request, response: Response):
    token = extract_session_token(request)
    revoke_session_token(token)
    response.delete_cookie("arogya_offline_session")
    return {"ok": True}


@router.post("/profile/delete")
@router.delete("/profile")
def delete_current_profile(
    request: Request,
    response: Response,
    payload: Optional[DeleteAccountPayload] = Body(default=None),
):
    """Permanently delete the authenticated user's profile and private DB vault (frees a prototype user slot)."""
    user = get_current_user(request)
    if not user:
        raise HTTPException(status_code=401, detail="Sign in with a local profile before deleting.")
    try:
        delete_local_user(user["id"], password=payload.password if payload else None)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err))
    except PermissionError as err:
        raise HTTPException(status_code=401, detail=str(err))

    response.delete_cookie("arogya_offline_session")
    return {"ok": True, "deleted_user_id": user["id"]}


@router.patch("/preferences")
def update_preferences(payload: PreferencesPayload, request: Request):
    user = get_current_user(request)
    if not user:
        raise HTTPException(status_code=401, detail="Sign in to save personal companion preferences.")
    updated = update_user_preferences(
        user_id=user["id"],
        companion_name=payload.companion_name,
        voice_id=payload.voice_id,
        companion_vibe=payload.companion_vibe,
        language_pref=payload.language_pref,
    )
    return {"user": updated}


@router.get("/consent")
def read_consent(request: Request):
    """Return current user's explicit audio storage & trusted-contact escalation consent."""
    user = get_effective_user(request)
    c = dict(get_user_consent(user["id"]))
    c.pop("trusted_contact_email", None)
    c.pop("trusted_contact_phone", None)
    return {"consent": c}


@router.put("/consent")
@limiter.limit(auth_rate_limit)
def save_consent(payload: ConsentUpdatePayload, request: Request):
    """Record explicit opt-in/opt-out consent for audio retention and trusted-contact escalation."""
    user = get_effective_user(request)
    try:
        updated = update_user_consent(
            user["id"],
            store_audio=payload.store_audio,
            escalation_notify=payload.escalation_notify,
            trusted_contact_name=payload.trusted_contact_name,
            trusted_contact_email=payload.trusted_contact_email,
            trusted_contact_phone=payload.trusted_contact_phone,
        )
    except PermissionError as err:
        raise HTTPException(status_code=401, detail=str(err))
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err))

    record_audit_log(
        actor_id=user["id"],
        actor_role=str(user.get("role") or "user"),
        action="consent_updated",
        target_type="consent_records",
        target_id=user["id"],
        status="ok",
        detail=f"store_audio={updated['store_audio']}, escalation_notify={updated['escalation_notify']}",
        ip_address=get_client_ip(request),
    )
    safe = dict(updated)
    safe.pop("trusted_contact_email", None)
    safe.pop("trusted_contact_phone", None)
    return {"ok": True, "consent": safe}


@router.post("/backup/export")
@limiter.limit(auth_rate_limit)
def export_backup(payload: BackupExportPayload, request: Request):
    """Export the authenticated user's complete offline profile as an encrypted .arogya file."""
    user = get_current_user(request)
    if not user:
        raise HTTPException(status_code=401, detail="Sign in with a local profile before exporting.")
    try:
        encrypted_bytes, filename = export_user_backup_bundle(user["id"], payload.passphrase)
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err))
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err))

    record_audit_log(
        actor_id=user["id"],
        actor_role=str(user.get("role") or "user"),
        action="backup_exported",
        target_type="vault",
        target_id=user["id"],
        status="ok",
        detail=f"Exported encrypted bundle {filename}",
        ip_address=get_client_ip(request),
    )
    return Response(
        content=encrypted_bytes,
        media_type="application/octet-stream",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/backup/import")
@limiter.limit(auth_rate_limit)
async def import_backup(
    request: Request,
    response: Response,
    file: UploadFile = File(...),
    passphrase: str = Form(...),
):
    """Decrypt and restore a portable .arogya backup on any offline machine."""
    raw_bytes = await file.read()
    try:
        result = import_user_backup_bundle(raw_bytes, passphrase)
    except PermissionError as err:
        raise HTTPException(status_code=401, detail=str(err))
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err))

    _set_session_cookie(response, result["session_token"])
    record_audit_log(
        actor_id=str(result["user"].get("id") or ""),
        actor_role=str(result["user"].get("role") or "user"),
        action="backup_imported",
        target_type="vault",
        target_id=str(result["user"].get("id") or ""),
        status="ok",
        detail="Restored encrypted profile backup",
        ip_address=get_client_ip(request),
    )
    return result
