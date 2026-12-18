"""Per-user isolated session and message CRUD routes."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from app.api.dependencies import get_effective_user
from app.db.sqlite_store import (
    create_chat_session,
    delete_chat_session,
    get_session_messages,
    list_user_sessions,
    rename_chat_session,
    save_chat_message,
)

router = APIRouter(prefix="/api/sessions", tags=["sessions"])


class CreateSessionPayload(BaseModel):
    title: str = Field(default="New Conversation", max_length=64)
    session_id: Optional[str] = Field(default=None, max_length=48)


class RenameSessionPayload(BaseModel):
    title: str = Field(..., min_length=1, max_length=64)


class SaveMessagePayload(BaseModel):
    role: str = Field(..., pattern="^(user|assistant)$")
    text: str = Field(..., min_length=1, max_length=4000)


@router.get("")
def get_sessions(request: Request):
    user = get_effective_user(request)
    return {"sessions": list_user_sessions(user["id"])}


@router.post("")
def create_session(payload: CreateSessionPayload, request: Request):
    user = get_effective_user(request)
    try:
        sess = create_chat_session(user["id"], title=payload.title, session_id=payload.session_id)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    return {"session": sess}


@router.get("/{session_id}/messages")
def get_messages(session_id: str, request: Request):
    user = get_effective_user(request)
    return {"messages": get_session_messages(user["id"], session_id)}


@router.post("/{session_id}/messages")
def post_message(session_id: str, payload: SaveMessagePayload, request: Request):
    user = get_effective_user(request)
    try:
        msg_id = save_chat_message(user["id"], session_id, payload.role, payload.text)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    return {"ok": True, "id": msg_id}


@router.patch("/{session_id}")
def patch_session(session_id: str, payload: RenameSessionPayload, request: Request):
    user = get_effective_user(request)
    ok = rename_chat_session(user["id"], session_id, payload.title)
    if not ok:
        raise HTTPException(status_code=404, detail="Session not found for active user.")
    return {"ok": True}


@router.delete("/{session_id}")
def remove_session(session_id: str, request: Request):
    user = get_effective_user(request)
    ok = delete_chat_session(user["id"], session_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Session not found for active user.")
    return {"ok": True}
