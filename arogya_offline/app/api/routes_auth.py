"""Offline Argon2id local authentication, profile switching & encrypted .arogya backup routes."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Body, File, Form, HTTPException, Request, Response, UploadFile
from pydantic import BaseModel, Field

from app.api.dependencies import extract_session_token, get_current_user, get_effective_user
from app.config import settings
from app.db.sqlite_store import (
    delete_local_user,
    export_user_backup_bundle,
    import_user_backup_bundle,
    list_local_profiles,
    login_local_user,
    revoke_session_token,
    signup_local_user,
    update_user_preferences,
)
from app.realtime import sync_hub

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LocalAuthPayload(BaseModel):
    name: str = Field(..., min_length=1, max_length=64)
    password: Optional[str] = Field(default=None, max_length=128)
    handle: Optional[str] = Field(default=None, max_length=32)
    user_id: Optional[str] = Field(default=None, max_length=32)


class PreferencesPayload(BaseModel):
    companion_name: Optional[str] = Field(default=None, max_length=36)
    voice_id: Optional[str] = Field(default=None, max_length=64)
    companion_vibe: Optional[str] = Field(default=None, max_length=24)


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


@router.get("/profiles")
def get_profiles():
    """Return non-sensitive profile list and prototype user limit for local profile switching."""
    profiles = list_local_profiles()
    return {
        "profiles": profiles,
        "count": len(profiles),
        "max_users": settings.max_local_users,
    }


@router.get("/me")
def get_me(request: Request):
    user = get_current_user(request)
    return {
        "authenticated": bool(user),
        "user": user or get_effective_user(request),
    }


@router.post("/signup")
async def local_signup(payload: LocalAuthPayload, response: Response):
    try:
        result = signup_local_user(payload.name, payload.password, handle=payload.handle)
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err))

    _set_session_cookie(response, result["session_token"])
    await sync_hub.emit_event(
        source="user_app",
        action="signup",
        actor=result["user"].get("display_name") or "User",
        summary="New user profile created",
    )
    return result


@router.post("/login")
async def local_login(payload: LocalAuthPayload, response: Response):
    try:
        result = login_local_user(payload.name, payload.password, user_id=payload.user_id)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err))
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err))
    except PermissionError as err:
        raise HTTPException(status_code=401, detail=str(err))

    _set_session_cookie(response, result["session_token"])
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
    )
    return {"user": updated}


@router.post("/backup/export")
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

    return Response(
        content=encrypted_bytes,
        media_type="application/octet-stream",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/backup/import")
async def import_backup(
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
    return result
