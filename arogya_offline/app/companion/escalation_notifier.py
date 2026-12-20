"""Free-tier consent-gated trusted-contact escalation notifier (SMTP TLS + offline audit fallback)."""

from __future__ import annotations

from email.message import EmailMessage
import smtplib
from typing import Any, Dict

from app.auth.security import mask_email
from app.config import settings
from app.db.sqlite_store import (
    get_linked_guardian_emails,
    get_user_consent,
    record_audit_log,
    record_escalation_event,
)


def _send_email_sync(recipient: str, subject: str, body: str) -> str:
    """Send calm escalation alert email via free SMTP (Gmail App Password / Brevo) when configured."""
    host = (settings.smtp_host or "").strip()
    user = (settings.smtp_user or "").strip()
    password = "".join((settings.smtp_password or "").split())
    sender = (settings.smtp_from or user or "noreply@arogya.local").strip()

    if not host or not recipient:
        return "queued_smtp_unconfigured"
    if "@" not in recipient or "." not in recipient.split("@")[-1]:
        return "smtp_invalid_recipient"

    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = recipient
    msg["Subject"] = subject
    msg.set_content(body)

    try:
        if int(settings.smtp_port) == 465 and not settings.smtp_use_tls:
            with smtplib.SMTP_SSL(host, int(settings.smtp_port), timeout=10) as server:
                if user and password:
                    server.login(user, password)
                server.send_message(msg)
        else:
            with smtplib.SMTP(host, int(settings.smtp_port), timeout=10) as server:
                server.ehlo()
                if settings.smtp_use_tls:
                    server.starttls()
                    server.ehlo()
                if user and password:
                    server.login(user, password)
                server.send_message(msg)
        return "sent_smtp"
    except Exception as exc:
        return f"smtp_error:{type(exc).__name__}"


def dispatch_trusted_contact_escalation_sync(
    *,
    user_id: str,
    display_name: str,
    alert: Dict[str, Any],
) -> Dict[str, Any]:
    """Record escalation event and notify trusted contact / verified linked Guardian emails if consented."""
    consent = get_user_consent(user_id)
    has_consent = bool(consent.get("escalation_notify"))
    explicit_email = (consent.get("trusted_contact_email") or "").strip()
    contact_name = (consent.get("trusted_contact_name") or "").strip()

    recipients: list[tuple[str, str]] = []
    seen_emails: set[str] = set()
    if explicit_email:
        seen_emails.add(explicit_email.lower())
        recipients.append((contact_name or "Trusted Contact", explicit_email))
    for g in get_linked_guardian_emails(user_id):
        ge = (g.get("email") or "").strip()
        if ge and ge.lower() not in seen_emails:
            seen_emails.add(ge.lower())
            recipients.append((g.get("display_name") or "Guardian", ge))

    masked_rec = ", ".join(mask_email(addr) for _, addr in recipients if mask_email(addr))

    severity = str(alert.get("severity") or "attention")
    title = str(alert.get("title") or "Well-Being Support Triggered")
    reason = str(alert.get("reason") or "")
    quotes = [str(q) for q in (alert.get("quotes") or []) if q]

    if not has_consent:
        delivery_status = "skipped_no_consent"
        channel = "clinician_queue"
    elif not recipients:
        delivery_status = "skipped_no_contact_email"
        channel = "clinician_queue"
    else:
        channel = "email_smtp"
        subject = (
            f"[Arogya Support Alert] Please check in with {display_name}"
            if severity == "critical"
            else f"[Arogya Check-In] {display_name} may appreciate support"
        )
        statuses = []
        for rec_name, rec_email in recipients:
            body = (
                f"Hi {rec_name},\n\n"
                f"You were listed with consent as a trusted guardian/contact for {display_name} on Arogya.\n"
                f"Alert Level: {severity.upper()} — {title}\n"
                f"Context: {reason}\n\n"
                f"Free 24/7 confidential support numbers in India:\n"
                f"- Tele-MANAS: 14416\n"
                f"- KIRAN Helpline: 1800-599-0019\n"
                f"- Emergency: 112\n\n"
                f"Please reach out calmly and warmly when you can."
            )
            statuses.append(_send_email_sync(rec_email, subject, body))
        delivery_status = "sent_smtp" if any(s == "sent_smtp" for s in statuses) else statuses[0]

    ev = record_escalation_event(
        user_id=user_id,
        alert_id=alert.get("id"),
        severity=severity,
        trigger_reason=reason or title,
        quotes=quotes,
        channel=channel,
        recipient_masked=masked_rec,
        delivery_status=delivery_status,
        consent_snapshot=has_consent,
    )
    record_audit_log(
        actor_id=user_id,
        actor_role="user",
        action="escalation_triggered",
        target_type="escalation_event",
        target_id=str(ev["id"]),
        status=delivery_status,
        detail=f"{severity} alert via {channel} (consent={has_consent})",
    )
    return ev
