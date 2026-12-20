"""Role-gated Clinician / Counsellor flagged-sessions & Admin audit trail endpoints (R3 + R4)."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from app.api.dependencies import get_client_ip, require_actor_role
from app.api.rate_limiter import api_rate_limit, limiter
from app.db.sqlite_store import (
    list_audit_logs,
    list_flagged_sessions_for_clinician,
    record_audit_log,
    update_escalation_review,
)

router = APIRouter(tags=["clinician", "admin"])


class EscalationReviewPayload(BaseModel):
    status: str = Field(..., pattern="^(open|reviewing|resolved|referred)$")
    note: str = Field(default="", max_length=300)


@router.get("/api/clinician/flagged")
@limiter.limit(api_rate_limit)
def get_flagged_sessions(request: Request, limit: int = 50):
    """Counsellor & Admin only: inspect flagged alerts, escalation consent status, and clinical cues (no raw chat logs)."""
    actor = require_actor_role(request, "counsellor", "admin")
    items = list_flagged_sessions_for_clinician(limit=limit)
    record_audit_log(
        actor_id=str(actor.get("id") or ""),
        actor_role=str(actor.get("role") or ""),
        action="clinician_viewed_flagged",
        target_type="escalation_queue",
        status="ok",
        detail=f"Listed {len(items)} flagged escalation event(s)",
        ip_address=get_client_ip(request),
    )
    return {"flagged": items, "count": len(items), "viewer_role": actor.get("role")}


@router.post("/api/clinician/escalations/{escalation_id}/review")
@limiter.limit(api_rate_limit)
def review_flagged_escalation(
    escalation_id: int,
    payload: EscalationReviewPayload,
    request: Request,
):
    """Counsellor & Admin only: mark an escalation event reviewing/resolved/referred with timestamped audit log."""
    actor = require_actor_role(request, "counsellor", "admin")
    try:
        updated = update_escalation_review(
            escalation_id,
            reviewer_id=str(actor.get("display_name") or actor.get("id") or "Clinician"),
            status=payload.status,
            note=payload.note,
        )
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err))
    if not updated:
        raise HTTPException(status_code=404, detail="Escalation event not found.")

    record_audit_log(
        actor_id=str(actor.get("id") or ""),
        actor_role=str(actor.get("role") or ""),
        action="clinician_reviewed_escalation",
        target_type="escalation_event",
        target_id=str(escalation_id),
        status=payload.status,
        detail=f"Updated escalation #{escalation_id} -> {payload.status}",
        ip_address=get_client_ip(request),
    )
    return {"ok": True, "escalation": updated}


@router.get("/api/admin/audit-logs")
@limiter.limit(api_rate_limit)
def get_admin_audit_logs(request: Request, limit: int = 100, action: Optional[str] = None):
    """Admin only: view immutable security, consent, RBAC 403, rate-limit 429, and escalation audit trail."""
    actor = require_actor_role(request, "admin")
    logs = list_audit_logs(limit=limit, action_filter=action)
    record_audit_log(
        actor_id=str(actor.get("id") or ""),
        actor_role="admin",
        action="admin_viewed_audit_logs",
        target_type="audit_logs",
        status="ok",
        detail=f"Viewed {len(logs)} audit entries",
        ip_address=get_client_ip(request),
    )
    return {"logs": logs, "count": len(logs)}
