"""Offline chat, grounded session insights & longitudinal analytics endpoints."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Body, HTTPException, Request, Response
from pydantic import BaseModel, Field

from app.api.dependencies import get_current_user, get_effective_user
from app.api.rate_limiter import api_rate_limit, limiter
from app.companion.chat_service import process_text_turn
from app.db.sqlite_store import (
    get_analytics_summary,
    get_session_insights,
    manage_profile_memory,
    record_grounding_completion,
    save_quick_checkin,
)
from app.realtime import publish_user_turn_sync, sync_hub

router = APIRouter(prefix="/api", tags=["chat"])


class TextChatPayload(BaseModel):
    session_id: str = Field(..., min_length=1, max_length=64)
    text: str = Field(..., min_length=1, max_length=4000)
    language: Optional[str] = Field(default=None, max_length=12)


class GroundingCompletePayload(BaseModel):
    mode: str = Field(default="box", max_length=24)
    cycles_completed: int = Field(default=4, ge=1, le=20)
    duration_seconds: int = Field(default=64, ge=10, le=3600)
    session_id: Optional[str] = Field(default="", max_length=64)


class ProfileMemoryPayload(BaseModel):
    kind: str = Field(..., max_length=24)
    value: str = Field(..., min_length=1, max_length=240)
    new_value: Optional[str] = Field(default=None, max_length=240)


class CheckinPayload(BaseModel):
    mood_score: int = Field(..., ge=1, le=5)
    stress_score: int = Field(..., ge=1, le=5)
    note: Optional[str] = Field(default="", max_length=240)


@router.post("/chat/text")
@limiter.limit(api_rate_limit)
async def post_text_chat(payload: TextChatPayload, request: Request):
    user = get_effective_user(request)
    try:
        return await process_text_turn(
            user=user,
            session_id=payload.session_id,
            user_text=payload.text,
            language_override=payload.language,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))


@router.get("/insights/{session_id}")
def get_insights(session_id: str, request: Request):
    user = get_effective_user(request)
    return get_session_insights(user_id=user["id"], session_id=session_id)


@router.get("/analytics/summary")
def get_user_analytics(request: Request):
    user = get_effective_user(request)
    return get_analytics_summary(user_id=user["id"])


@router.post("/grounding/complete")
async def complete_grounding_exercise(payload: GroundingCompletePayload, request: Request):
    """Log completed Guided Grounding Breath exercise into this user's private vault DB & coping profile."""
    user = get_effective_user(request)
    res = record_grounding_completion(
        user_id=user["id"],
        mode=payload.mode,
        cycles_completed=payload.cycles_completed,
        duration_seconds=payload.duration_seconds,
        session_id=payload.session_id or "",
    )
    await sync_hub.emit_event(
        source="user_app",
        action="grounding",
        actor=user.get("display_name") or "User",
        summary=f"Completed {res['mode']} ({res['cycles_completed']} cycles)",
    )
    return res


@router.post("/checkin")
@limiter.limit(api_rate_limit)
async def submit_quick_checkin(payload: CheckinPayload, request: Request):
    """Save a brief 2-question mood check-in strictly inside this user's private profile."""
    user = get_effective_user(request)
    try:
        res = save_quick_checkin(
            user_id=user["id"],
            mood_score=payload.mood_score,
            stress_score=payload.stress_score,
            note=payload.note or "",
        )
        await publish_user_turn_sync(
            user_id=user["id"],
            display_name=user.get("display_name") or "User",
            channel="Mood Check-In",
            wellness_score=float(res["wellness_estimate"]),
            dominant_state="Strained" if payload.stress_score >= 4 or payload.mood_score <= 2 else "Steady",
            evidence={"stress_tension": {"score": 2 if payload.stress_score >= 4 else 0, "quote": res.get("note") or ""}} if (payload.stress_score >= 4 and res.get("note")) else {},
            user_text=res.get("note") or f"Self check-in mood={payload.mood_score}/5, stress={payload.stress_score}/5",
            extra_summary=f"Mood Check-In: Mood {payload.mood_score}/5, Stress {payload.stress_score}/5",
            confirmed_checkin=True,
        )
        return res
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err))


@router.post("/profile/memory/delete")
@router.delete("/profile/memory")
def remove_profile_memory_item(
    request: Request,
    payload: ProfileMemoryPayload = Body(...),
):
    """Remove an outdated or unwanted fact, stressor, coping item, or strength strictly inside the active user's vault."""
    auth_user = get_current_user(request)
    user = auth_user or get_effective_user(request)
    try:
        return manage_profile_memory(
            user_id=user["id"],
            action="delete",
            kind=payload.kind,
            value=payload.value,
        )
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err))


@router.patch("/profile/memory")
def update_profile_memory_item(payload: ProfileMemoryPayload, request: Request):
    """Update a stored fact, stressor, coping item, or strength strictly inside the active user's vault."""
    auth_user = get_current_user(request)
    user = auth_user or get_effective_user(request)
    try:
        return manage_profile_memory(
            user_id=user["id"],
            action="update",
            kind=payload.kind,
            value=payload.value,
            new_value=payload.new_value,
        )
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err))


@router.get("/analytics/export/download")
def download_user_analytics_report(request: Request):
    """Download a 100% offline Markdown Wellness Report scoped strictly to the authenticated user."""
    user = get_effective_user(request)
    data = get_analytics_summary(user_id=user["id"])
    kpis = data.get("kpis") or {}
    profile = data.get("profile") or {}
    symptoms = data.get("symptoms") or []
    timeline = data.get("timeline") or []
    strengths = data.get("observed_strengths") or []

    safe_name = re.sub(r"[^a-zA-Z0-9_-]", "_", user.get("display_name") or "user")[:24] or "user"
    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    avg_bpm = kpis.get("average_voice_bpm")
    if avg_bpm is None:
        pace_label = "No voice samples yet"
    elif avg_bpm >= 76:
        pace_label = "Faster vocal pace"
    elif avg_bpm <= 67:
        pace_label = "Softer / slower pace"
    else:
        pace_label = "Steady voice pace"
    lines = [
        f"# Arogya Personal Wellness Report — {user.get('display_name', 'User')}",
        f"- **Generated:** {now_str}",
        "- **Privacy:** Private on this device",
        "",
        "## Longitudinal Summary",
        f"- **Total Sessions:** {kpis.get('total_sessions', 0)}",
        f"- **Baseline Wellness Score:** {kpis.get('baseline_wellness') if kpis.get('baseline_wellness') is not None else 'N/A'}/100",
        f"- **Recent Wellness Average:** {kpis.get('recent_wellness') if kpis.get('recent_wellness') is not None else 'N/A'}/100",
        f"- **Wellness Trend:** {kpis.get('trajectory_delta', 0):+g} pts ({kpis.get('trajectory_status', 'Steady')})",
        f"- **Voice Pitch Variation:** {kpis.get('average_voice_semitones') if kpis.get('average_voice_semitones') is not None else 'N/A'} semitones",
        f"- **Vocal Delivery & Pauses:** {pace_label} (pause ratio: {kpis.get('average_voice_pause_ratio') if kpis.get('average_voice_pause_ratio') is not None else 'N/A'})",
        f"- **Quick Mood Check-Ins:** {kpis.get('checkin_count', 0)}",
        f"- **Grounding Breath Sessions:** {kpis.get('grounding_count', 0)} ({kpis.get('grounding_minutes', 0)} min)",
        f"- **Remembered Details:** {kpis.get('semantic_memories_count', 0)}",
        "",
        "## Long-Term Memory & Profile",
        f"- **Context:** {profile.get('key_context') or 'Still learning about you.'}",
        f"- **Personal Facts:** {', '.join(profile.get('personal_facts') or []) or 'None recorded yet'}",
        f"- **Recurring Themes:** {', '.join(profile.get('recurring_stressors') or []) or 'None'}",
        f"- **Effective Coping:** {', '.join(profile.get('effective_coping') or []) or 'None noted yet'}",
        f"- **Observed Strengths:** {', '.join(strengths) or 'None noted yet'}",
        "",
        "## Grounded Symptom Breakdown",
    ]
    if symptoms:
        for sym in symptoms:
            lines.append(f"- **{sym.get('label', sym.get('key'))}** — {sym.get('quote_count', 0)} quotes (avg {sym.get('average_score', 0)}/3)")
            for q in (sym.get("quotes") or [])[:3]:
                lines.append(f"  - \"{q}\"")
    else:
        lines.append("- No significant emotional symptom markers logged yet.")

    lines.extend(["", "## Session Timeline"])
    if timeline:
        for item in timeline:
            dt = f"{item.get('date', '')} {item.get('time', '')}".strip()
            score = item.get("wellness") if item.get("wellness") is not None else "N/A"
            lines.append(
                f"- **{item.get('title', 'Conversation')}** ({dt}) — Score: {score}/100 | Mood: {item.get('dominant_emotion', 'Calm')}"
            )
            if item.get("because_of_what"):
                lines.append(f"  - *Because of What:* {item['because_of_what']}")
    else:
        lines.append("- No analyzed sessions yet.")

    report_md = "\n".join(lines) + "\n"
    return Response(
        content=report_md,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="arogya_wellness_{safe_name}.md"'},
    )
