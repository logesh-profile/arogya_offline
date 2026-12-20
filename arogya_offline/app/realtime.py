"""Real-time notification hub & laptop activity monitor for User App and Guardian App sync."""

from __future__ import annotations

import asyncio
import base64
from collections import deque
from datetime import datetime, timezone
import json
from pathlib import Path
import time
from typing import Any, Deque, Dict, List, Optional, Set
from urllib import error as urllib_error, parse as urllib_parse, request as urllib_request
import uuid

from fastapi import WebSocket

from app.companion.escalation_notifier import dispatch_trusted_contact_escalation_sync
from app.config import settings


MAX_MONITOR_EVENTS = 120


class RealtimeSyncHub:
    """In-memory pub-sub tracking active mobile clients, laptop monitor feeds, and guardian pushes."""

    def __init__(self) -> None:
        self._events: Deque[Dict[str, Any]] = deque(maxlen=MAX_MONITOR_EVENTS)
        self._guardian_sockets: Dict[str, Set[WebSocket]] = {}
        self._monitor_sockets: Set[WebSocket] = set()
        self._active_user_clients: Dict[str, Dict[str, str]] = {}
        self._active_guardian_clients: Dict[str, Dict[str, str]] = {}

    def _now_iso(self) -> str:
        return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

    def snapshot(self) -> Dict[str, Any]:
        return {
            "connected_user_apps": list(self._active_user_clients.values()),
            "connected_guardian_apps": list(self._active_guardian_clients.values()),
            "user_count": len(self._active_user_clients),
            "guardian_count": len(self._active_guardian_clients),
            "events": list(self._events),
        }

    async def broadcast_monitor(self, payload: Dict[str, Any]) -> None:
        dead: List[WebSocket] = []
        raw = json.dumps(payload)
        for ws in list(self._monitor_sockets):
            try:
                await ws.send_text(raw)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self._monitor_sockets.discard(ws)

    def record_event_sync(
        self,
        *,
        source: str,
        action: str,
        actor: str,
        summary: str,
        severity: str = "info",
    ) -> Dict[str, Any]:
        ev = {
            "id": uuid.uuid4().hex[:10],
            "timestamp": self._now_iso(),
            "source": source,
            "action": action,
            "actor": actor,
            "summary": summary,
            "severity": severity,
        }
        self._events.append(ev)
        return ev

    async def emit_event(
        self,
        *,
        source: str,
        action: str,
        actor: str,
        summary: str,
        severity: str = "info",
    ) -> Dict[str, Any]:
        ev = self.record_event_sync(
            source=source,
            action=action,
            actor=actor,
            summary=summary,
            severity=severity,
        )
        await self.broadcast_monitor({"type": "server_event", "event": ev, "snapshot": self.snapshot()})
        return ev

    async def register_monitor(self, ws: WebSocket) -> None:
        self._monitor_sockets.add(ws)
        try:
            await ws.send_text(json.dumps({"type": "monitor_snapshot", "snapshot": self.snapshot()}))
        except Exception:
            self._monitor_sockets.discard(ws)

    def unregister_monitor(self, ws: WebSocket) -> None:
        self._monitor_sockets.discard(ws)

    async def register_user_client(self, conn_id: str, user_id: str, display_name: str, channel: str) -> None:
        self._active_user_clients[conn_id] = {
            "conn_id": conn_id,
            "user_id": user_id,
            "display_name": display_name,
            "channel": channel,
            "connected_at": self._now_iso(),
        }
        await self.emit_event(
            source="user_app",
            action="connected",
            actor=display_name or "User",
            summary=f"User client connected ({channel})",
        )

    async def unregister_user_client(self, conn_id: str) -> None:
        info = self._active_user_clients.pop(conn_id, None)
        if info:
            await self.emit_event(
                source="user_app",
                action="disconnected",
                actor=info.get("display_name") or "User",
                summary=f"User client disconnected ({info.get('channel', 'voice')})",
            )

    async def register_guardian_ws(self, guardian_id: str, display_name: str, ws: WebSocket) -> str:
        conn_id = f"gws_{uuid.uuid4().hex[:8]}"
        self._guardian_sockets.setdefault(guardian_id, set()).add(ws)
        self._active_guardian_clients[conn_id] = {
            "conn_id": conn_id,
            "guardian_id": guardian_id,
            "display_name": display_name,
            "connected_at": self._now_iso(),
        }
        await self.emit_event(
            source="guardian_app",
            action="connected",
            actor=display_name or "Guardian",
            summary="Guardian mobile subscribed for live wellness updates",
        )
        return conn_id

    async def unregister_guardian_ws(self, guardian_id: str, conn_id: str, ws: WebSocket) -> None:
        bucket = self._guardian_sockets.get(guardian_id)
        if bucket:
            bucket.discard(ws)
            if not bucket:
                self._guardian_sockets.pop(guardian_id, None)
        info = self._active_guardian_clients.pop(conn_id, None)
        if info:
            await self.emit_event(
                source="guardian_app",
                action="disconnected",
                actor=info.get("display_name") or "Guardian",
                summary="Guardian mobile disconnected",
            )

    async def push_to_guardians(self, guardian_ids: List[str], payload: Dict[str, Any]) -> int:
        if not guardian_ids:
            return 0
        raw = json.dumps(payload)
        sent = 0
        for gid in guardian_ids:
            sockets = self._guardian_sockets.get(gid)
            if not sockets:
                continue
            dead: List[WebSocket] = []
            for ws in list(sockets):
                try:
                    await ws.send_text(raw)
                    sent += 1
                except Exception:
                    dead.append(ws)
            for ws in dead:
                sockets.discard(ws)
        return sent


sync_hub = RealtimeSyncHub()


_fcm_token_cache: Dict[str, Any] = {"access_token": "", "expires_at": 0.0, "project_id": ""}


def _get_fcm_access_token_and_project() -> tuple[Optional[str], Optional[str]]:
    """Obtain an OAuth2 access token for FCM HTTP v1 from Firebase service account JSON if present."""
    sa_path = Path(settings.firebase_service_account_json)
    if not sa_path.is_file():
        return None, None
    now = time.time()
    if _fcm_token_cache["access_token"] and now < (_fcm_token_cache["expires_at"] - 60.0):
        return _fcm_token_cache["access_token"], _fcm_token_cache["project_id"]

    try:
        sa = json.loads(sa_path.read_text(encoding="utf-8"))
        client_email = sa["client_email"]
        private_key_pem = sa["private_key"].encode("utf-8")
        project_id = sa["project_id"]
        token_uri = sa.get("token_uri") or "https://oauth2.googleapis.com/token"
    except Exception:
        return None, None

    try:
        from google.oauth2 import service_account  # type: ignore
        import google.auth.transport.requests  # type: ignore

        creds = service_account.Credentials.from_service_account_file(
            str(sa_path),
            scopes=["https://www.googleapis.com/auth/firebase.messaging"],
        )
        creds.refresh(google.auth.transport.requests.Request())
        _fcm_token_cache.update({"access_token": creds.token, "expires_at": now + 3300.0, "project_id": project_id})
        return creds.token, project_id
    except ImportError:
        pass
    except Exception:
        return None, None

    try:
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import padding

        def _b64u(raw: bytes) -> str:
            return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")

        iat = int(now)
        header = _b64u(json.dumps({"alg": "RS256", "typ": "JWT"}, separators=(",", ":")).encode("utf-8"))
        claims = _b64u(
            json.dumps(
                {
                    "iss": client_email,
                    "scope": "https://www.googleapis.com/auth/firebase.messaging",
                    "aud": token_uri,
                    "iat": iat,
                    "exp": iat + 3600,
                },
                separators=(",", ":"),
            ).encode("utf-8")
        )
        signing_input = f"{header}.{claims}".encode("ascii")
        priv_key = serialization.load_pem_private_key(private_key_pem, password=None)
        sig = priv_key.sign(signing_input, padding.PKCS1v15(), hashes.SHA256())
        assertion = f"{header}.{claims}.{_b64u(sig)}"

        body = urllib_parse.urlencode(
            {
                "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                "assertion": assertion,
            }
        ).encode("utf-8")
        req = urllib_request.Request(
            token_uri,
            data=body,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            method="POST",
        )
        with urllib_request.urlopen(req, timeout=6) as resp:
            tok_data = json.loads(resp.read().decode("utf-8"))
        access_tok = str(tok_data.get("access_token") or "")
        if not access_tok:
            return None, None
        _fcm_token_cache.update(
            {
                "access_token": access_tok,
                "expires_at": now + float(tok_data.get("expires_in") or 3600),
                "project_id": project_id,
            }
        )
        return access_tok, project_id
    except Exception:
        return None, None


def _send_fcm_blind_push_sync(guardian_ids: List[str], alert: Dict[str, Any]) -> int:
    """Send privacy-safe blind wakeup ping (ZERO scores or quotes) via FCM HTTP v1 if configured."""
    from app.db.sqlite_store import delete_guardian_push_token, get_guardian_push_tokens

    tokens = get_guardian_push_tokens(guardian_ids)
    if not tokens:
        return 0
    access_token, project_id = _get_fcm_access_token_and_project()
    if not access_token or not project_id:
        return 0

    endpoint = f"https://fcm.googleapis.com/v1/projects/{project_id}/messages:send"
    sent = 0
    for rec in tokens:
        fcm_token = rec["token"]
        payload = json.dumps(
            {
                "message": {
                    "token": fcm_token,
                    "notification": {
                        "title": "Arogya Guardian",
                        "body": "New wellness update ready — tap to view privately.",
                    },
                    "android": {"priority": "high"},
                    "data": {
                        "type": "guardian_alert_wakeup",
                        "alert_id": str(alert.get("id", "")),
                        "severity": str(alert.get("severity", "attention")),
                    },
                }
            }
        ).encode("utf-8")
        req = urllib_request.Request(
            endpoint,
            data=payload,
            headers={
                "Authorization": f"Bearer {access_token}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urllib_request.urlopen(req, timeout=6):
                sent += 1
        except urllib_error.HTTPError as http_err:
            if http_err.code in {404, 410}:
                delete_guardian_push_token(fcm_token)
        except Exception:
            pass
    return sent


async def publish_user_turn_sync(
    *,
    user_id: str,
    display_name: str,
    channel: str,
    wellness_score: float,
    dominant_state: str,
    evidence: Optional[Dict[str, Any]] = None,
    user_text: str = "",
    is_crisis: bool = False,
    tone_label: str = "",
    extra_summary: str = "",
    confirmed_checkin: bool = False,
    screening: Optional[Dict[str, Any]] = None,
    session_id: Optional[str] = None,
    session_title: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Record monitor telemetry, persist guardian alert if triggered, and push live update to linked guardians."""
    from app.db.sqlite_store import (
        build_guardian_helpline_trigger,
        evaluate_and_record_guardian_alert,
        get_analytics_summary,
        get_guardian_alerts,
        get_linked_guardian_ids,
    )

    loop = asyncio.get_running_loop()
    alert = None
    if user_id and user_id != "guest_user":
        try:
            alert = await loop.run_in_executor(
                None,
                lambda: evaluate_and_record_guardian_alert(
                    user_id=user_id,
                    wellness_score=wellness_score,
                    dominant_state=dominant_state,
                    evidence=evidence,
                    user_text=user_text,
                    is_crisis=is_crisis,
                    tone_label=tone_label,
                    confirmed_checkin=confirmed_checkin,
                    cooldown_minutes=settings.guardian_alert_cooldown_minutes,
                ),
            )
        except Exception:
            alert = None

    sev = "critical" if is_crisis else ("attention" if alert else "info")
    summary = extra_summary or (
        f"{channel} turn analyzed · {int(round(wellness_score))}/100 ({dominant_state})"
    )
    await sync_hub.emit_event(
        source="user_app",
        action="turn_analyzed",
        actor=display_name or "User",
        summary=summary,
        severity=sev,
    )

    if not user_id or user_id == "guest_user":
        return alert

    if alert is not None:
        if (settings.smtp_host or "").strip():
            loop = asyncio.get_running_loop()
            esc = await loop.run_in_executor(
                None,
                lambda: dispatch_trusted_contact_escalation_sync(
                    user_id=user_id,
                    display_name=display_name or "User",
                    alert=alert,
                ),
            )
        else:
            esc = dispatch_trusted_contact_escalation_sync(
                user_id=user_id,
                display_name=display_name or "User",
                alert=alert,
            )
        await sync_hub.emit_event(
            source="server",
            action="escalation_logged",
            actor=display_name or "User",
            summary=f"Escalation #{esc['id']} ({esc['severity']}) -> {esc['delivery_status']}",
            severity=sev,
        )

    guardian_ids = await loop.run_in_executor(None, get_linked_guardian_ids, user_id)
    if not guardian_ids:
        return alert

    def _compute_trigger():
        analytics = get_analytics_summary(user_id)
        recent_alerts = get_guardian_alerts(user_id, limit=10)
        return build_guardian_helpline_trigger(
            kpis=analytics.get("kpis"),
            screening=screening,
            alerts=recent_alerts,
            live_wellness=wellness_score,
            session_id=session_id,
            session_title=session_title,
            is_crisis=is_crisis,
        )

    try:
        helpline_trigger = await loop.run_in_executor(None, _compute_trigger)
    except Exception:
        helpline_trigger = build_guardian_helpline_trigger(
            screening=screening,
            alerts=[alert] if alert else [],
            live_wellness=wellness_score,
            session_id=session_id,
            session_title=session_title,
            is_crisis=is_crisis,
        )

    delivered = await sync_hub.push_to_guardians(
        guardian_ids,
        {
            "type": "report_updated",
            "user_id": user_id,
            "display_name": display_name,
            "session_id": session_id,
            "session_title": session_title,
            "wellness_score": round(float(wellness_score), 1),
            "dominant_state": dominant_state,
            "channel": channel,
            "alert": alert,
            "screening": screening,
            "helpline_trigger": helpline_trigger,
        },
    )
    push_sent = 0
    if alert is not None or helpline_trigger.get("triggered"):
        loop = asyncio.get_running_loop()
        push_payload = alert or {
            "id": 0,
            "severity": "critical" if helpline_trigger.get("trigger_source") == "critical_alert" else "attention",
        }
        push_sent = await loop.run_in_executor(None, _send_fcm_blind_push_sync, guardian_ids, push_payload)
    if delivered > 0 or push_sent > 0 or alert is not None:
        await sync_hub.emit_event(
            source="guardian_app",
            action="guardian_alert" if alert else "report_pushed",
            actor=display_name or "User",
            summary=(
                f"Alert pushed to {len(guardian_ids)} guardian(s): {alert['title']}"
                + (f" (FCM wakeups: {push_sent})" if push_sent else "")
                if alert
                else f"Live wellness update pushed to {delivered} connected guardian client(s)"
            ),
            severity=sev,
        )
    return alert


def schedule_async(coro: Any) -> None:
    """Safely schedule a coroutine from sync code if an asyncio event loop is running."""
    try:
        loop = asyncio.get_running_loop()
        loop.create_task(coro)
    except RuntimeError:
        pass
