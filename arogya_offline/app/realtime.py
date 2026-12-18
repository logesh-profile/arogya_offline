"""Real-time notification hub & laptop activity monitor for User App and Guardian App sync."""

from __future__ import annotations

import asyncio
from collections import deque
from datetime import datetime, timezone
import json
from typing import Any, Deque, Dict, List, Optional, Set
import uuid

from fastapi import WebSocket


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
) -> Optional[Dict[str, Any]]:
    """Record monitor telemetry, persist guardian alert if triggered, and push live update to linked guardians."""
    from app.db.sqlite_store import evaluate_and_record_guardian_alert, get_linked_guardian_ids

    alert = None
    if user_id and user_id != "guest_user":
        try:
            alert = evaluate_and_record_guardian_alert(
                user_id=user_id,
                wellness_score=wellness_score,
                dominant_state=dominant_state,
                evidence=evidence,
                user_text=user_text,
                is_crisis=is_crisis,
                tone_label=tone_label,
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

    guardian_ids = get_linked_guardian_ids(user_id)
    if not guardian_ids:
        return alert

    delivered = await sync_hub.push_to_guardians(
        guardian_ids,
        {
            "type": "report_updated",
            "user_id": user_id,
            "display_name": display_name,
            "wellness_score": round(float(wellness_score), 1),
            "dominant_state": dominant_state,
            "channel": channel,
            "alert": alert,
        },
    )
    if delivered > 0 or alert is not None:
        await sync_hub.emit_event(
            source="guardian_app",
            action="guardian_alert" if alert else "report_pushed",
            actor=display_name or "User",
            summary=(
                f"Alert pushed to {len(guardian_ids)} guardian(s): {alert['title']}"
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
