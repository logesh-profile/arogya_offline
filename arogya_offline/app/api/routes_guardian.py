"""Guardian account auth, 1-time user pairing, full-rationale wellness reports, live sync WS & laptop monitor."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, HTTPException, Request, Response, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field

from app.api.dependencies import (
    extract_guardian_token,
    get_current_guardian,
    get_current_user,
    get_effective_user,
)
from app.db.sqlite_store import (
    acknowledge_guardian_alert,
    build_guardian_markdown_report,
    generate_guardian_pair_code,
    get_guardian_by_token,
    get_guardian_report_for_user,
    list_guardian_linked_users,
    list_guardians,
    login_guardian,
    redeem_guardian_pair_code,
    revoke_guardian_token,
    signup_guardian,
)
from app.realtime import sync_hub

router = APIRouter(tags=["guardian"])


class GuardianAuthPayload(BaseModel):
    name: str = Field(..., min_length=1, max_length=64)
    password: Optional[str] = Field(default=None, max_length=128)
    handle: Optional[str] = Field(default=None, max_length=32)
    guardian_id: Optional[str] = Field(default=None, max_length=32)


class PairCodePayload(BaseModel):
    code: str = Field(..., min_length=4, max_length=16)


def _set_guardian_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        key="arogya_guardian_session",
        value=token,
        httponly=True,
        samesite="lax",
        max_age=30 * 24 * 3600,
    )


def _require_guardian(request: Request):
    guardian = get_current_guardian(request)
    if not guardian:
        raise HTTPException(
            status_code=403,
            detail="Guardian authentication required. Sign in through the Guardian App.",
        )
    return guardian


# ---- User-side 1-time pairing code generation (strictly User-only) ----

@router.post("/api/auth/guardian-pair-code")
async def create_user_pair_code(request: Request):
    user = get_current_user(request)
    if not user:
        # Allow local effective check cleanly, raising 403 if guardian or 401 if unauthenticated
        eff = get_effective_user(request)
        if eff.get("is_guest"):
            raise HTTPException(status_code=401, detail="Sign in with a user profile to generate a pairing code.")
        user = eff
    try:
        res = generate_guardian_pair_code(user["id"])
    except PermissionError as err:
        raise HTTPException(status_code=403, detail=str(err))

    await sync_hub.emit_event(
        source="user_app",
        action="pair_code_generated",
        actor=user.get("display_name") or "User",
        summary="Generated 1-time 6-digit Guardian linking code",
    )
    return res


# ---- Guardian Authentication & Linking ----

@router.get("/api/guardian/profiles")
def guardian_profiles():
    profiles = list_guardians()
    return {"profiles": profiles, "count": len(profiles)}


@router.get("/api/guardian/me")
def guardian_me(request: Request):
    g = get_current_guardian(request)
    if not g:
        return {"authenticated": False, "guardian": None, "linked_users": []}
    return {
        "authenticated": True,
        "guardian": g,
        "linked_users": list_guardian_linked_users(g["id"]),
    }


@router.post("/api/guardian/signup")
async def guardian_signup(payload: GuardianAuthPayload, response: Response):
    try:
        res = signup_guardian(payload.name, payload.password, handle=payload.handle)
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err))

    _set_guardian_cookie(response, res["session_token"])
    await sync_hub.emit_event(
        source="guardian_app",
        action="signup",
        actor=res["guardian"].get("display_name") or "Guardian",
        summary="Guardian account created on server",
    )
    return res


@router.post("/api/guardian/login")
async def guardian_login(payload: GuardianAuthPayload, response: Response):
    try:
        res = login_guardian(payload.name, payload.password, guardian_id=payload.guardian_id)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err))
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err))
    except PermissionError as err:
        raise HTTPException(status_code=401, detail=str(err))

    _set_guardian_cookie(response, res["session_token"])
    await sync_hub.emit_event(
        source="guardian_app",
        action="login",
        actor=res["guardian"].get("display_name") or "Guardian",
        summary="Guardian signed in",
    )
    return res


@router.post("/api/guardian/logout")
def guardian_logout(request: Request, response: Response):
    tok = extract_guardian_token(request)
    revoke_guardian_token(tok)
    response.delete_cookie("arogya_guardian_session")
    return {"ok": True}


@router.post("/api/guardian/link")
async def guardian_link_user(payload: PairCodePayload, request: Request):
    guardian = _require_guardian(request)
    try:
        res = redeem_guardian_pair_code(guardian["id"], payload.code)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err))
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err))

    await sync_hub.emit_event(
        source="guardian_app",
        action="linked",
        actor=guardian.get("display_name") or "Guardian",
        summary=f"1-time link completed with {res['user'].get('display_name', 'User')}",
    )
    return res


@router.get("/api/guardian/linked-users")
def guardian_linked_users(request: Request):
    guardian = _require_guardian(request)
    return {"users": list_guardian_linked_users(guardian["id"])}


# ---- Full-Rationale Guardian Wellness Reports & Alerts ----

@router.get("/api/guardian/report")
async def guardian_report(request: Request, user_id: Optional[str] = None):
    guardian = _require_guardian(request)
    try:
        data = get_guardian_report_for_user(guardian["id"], target_user_id=user_id)
    except PermissionError as err:
        raise HTTPException(status_code=403, detail=str(err))

    await sync_hub.emit_event(
        source="guardian_app",
        action="report_fetched",
        actor=guardian.get("display_name") or "Guardian",
        summary=f"Guardian fetched wellness report for {data['linked_user']['display_name']}",
    )
    return data


@router.get("/api/guardian/report/download")
def guardian_report_download(request: Request, user_id: Optional[str] = None):
    guardian = _require_guardian(request)
    try:
        md_text, fname = build_guardian_markdown_report(guardian["id"], target_user_id=user_id)
    except PermissionError as err:
        raise HTTPException(status_code=403, detail=str(err))

    return Response(
        content=md_text,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@router.post("/api/guardian/alerts/{alert_id}/ack")
async def guardian_ack_alert(alert_id: int, request: Request):
    guardian = _require_guardian(request)
    try:
        ok = acknowledge_guardian_alert(guardian["id"], alert_id)
    except PermissionError as err:
        raise HTTPException(status_code=403, detail=str(err))
    if not ok:
        raise HTTPException(status_code=404, detail="Alert not found.")

    await sync_hub.emit_event(
        source="guardian_app",
        action="alert_ack",
        actor=guardian.get("display_name") or "Guardian",
        summary=f"Guardian acknowledged alert #{alert_id}",
    )
    return {"ok": True, "alert_id": alert_id}


# ---- Guardian Live Push WebSocket ----

@router.websocket("/api/ws/guardian")
async def websocket_guardian_endpoint(websocket: WebSocket):
    q_token = websocket.query_params.get("token")
    if not q_token:
        auth_h = websocket.headers.get("Authorization", "")
        if auth_h.startswith("Bearer "):
            q_token = auth_h.split(" ", 1)[1].strip()
    if not q_token:
        q_token = websocket.cookies.get("arogya_guardian_session")

    guardian = get_guardian_by_token(q_token)
    if not guardian:
        await websocket.close(code=4403, reason="Guardian auth required")
        return

    await websocket.accept()
    conn_id = await sync_hub.register_guardian_ws(
        guardian["id"],
        guardian.get("display_name") or "Guardian",
        websocket,
    )
    await websocket.send_json(
        {
            "type": "ready",
            "guardian": guardian,
            "linked_users": list_guardian_linked_users(guardian["id"]),
        }
    )

    try:
        while True:
            raw = await websocket.receive_json()
            if raw.get("type") == "ping":
                await websocket.send_json({"type": "pong"})
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        await sync_hub.unregister_guardian_ws(guardian["id"], conn_id, websocket)


# ---- Laptop Activity Monitor API + Live WebSocket ----

@router.get("/api/monitor/events")
def monitor_events():
    return sync_hub.snapshot()


@router.websocket("/api/ws/monitor")
async def websocket_monitor_endpoint(websocket: WebSocket):
    await websocket.accept()
    await sync_hub.register_monitor(websocket)
    try:
        while True:
            msg = await websocket.receive_json()
            if msg.get("type") == "ping":
                await websocket.send_json({"type": "pong"})
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        sync_hub.unregister_monitor(websocket)
