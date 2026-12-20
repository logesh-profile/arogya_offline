"""Phase 6 Verification: Guardian Auth, 1-Time Pairing, Full-Rationale Reports, Role Isolation, Live WS Sync & Laptop Monitor."""

from __future__ import annotations

from pathlib import Path
import sys

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import app.main as main_mod
from app.db.sqlite_store import init_db


def _setup_isolated_db(tmp_path: Path, monkeypatch, name: str = "phase6.db"):
    monkeypatch.setattr("app.db.sqlite_store.get_db_path", lambda: tmp_path / name)
    monkeypatch.setenv("AROGYA_SKIP_EMBED_WARMUP", "1")
    monkeypatch.setenv("AROGYA_SKIP_LLM_WARMUP", "1")
    monkeypatch.setenv("AROGYA_SKIP_STT_WARMUP", "1")
    monkeypatch.setenv("AROGYA_SKIP_TTS_WARMUP", "1")
    init_db()


def test_guardian_pairing_role_isolation_full_rationale_alerts_and_live_ws(tmp_path: Path, monkeypatch) -> None:
    """Verify 1-time pairing, strict user/guardian role barriers, verbatim 'Why' quotes, real-time WS push, and monitor."""
    _setup_isolated_db(tmp_path, monkeypatch)

    # Mock LLM so Phase 6 stays deterministic and fast without requiring CUDA contention
    monkeypatch.setattr(
        "app.llm.local_engine.local_llm.generate_natural_reply",
        lambda messages, max_tokens=135, temperature=0.72: "Ugh, viva stress plus zero sleep is rough. Take it one topic tonight.",
    )
    monkeypatch.setattr(
        "app.llm.local_engine.local_llm.generate_json_chat",
        lambda sys_inst, prompt, max_tokens=240, temperature=0.15, schema=None: {
            "state": "Stressed",
            "title": "Physics Viva Stress",
            "sum": "Anxious about upcoming viva and lack of sleep.",
            "ctx": "Preparing for physics viva exam",
            "stressor": "Physics viva",
            "facts": ["Studying physics"],
            "ev": {
                "stress_tension": [2, "super stressed about my physics viva"],
                "sleep_restlessness": [2, "couldn't sleep at all"],
            },
        },
    )

    with TestClient(main_mod.app) as client:
        # 1. Monitor page serves self-hosted HTML with zero external CDNs
        mon_page = client.get("/monitor")
        assert mon_page.status_code == 200
        assert "http://" not in mon_page.text and "https://" not in mon_page.text

        # 2. User signup & Guardian signup (different accounts, separate token prefixes)
        u_res = client.post("/api/auth/signup", json={"name": "Ananya", "password": "userpin"}).json()
        u_tok = u_res["session_token"]
        u_hdr = {"Authorization": f"Bearer {u_tok}"}

        g_res = client.post("/api/guardian/signup", json={"name": "Mom", "password": "mompin"}).json()
        g_tok = g_res["session_token"]
        g_hdr = {"Authorization": f"Bearer {g_tok}"}
        assert u_tok.startswith("usr_")
        assert g_tok.startswith("grd_")

        # 3. Strict role boundary checks BEFORE linking
        assert client.get("/api/guardian/report", headers=u_hdr).status_code == 403
        assert client.get("/api/sessions", headers=g_hdr).status_code == 403
        assert client.post("/api/chat/text", json={"session_id": "x", "text": "hi"}, headers=g_hdr).status_code == 403
        assert client.get("/api/guardian/report", headers=g_hdr).status_code == 403  # not linked yet

        # 4. 1-time 6-digit pairing code flow
        code_res = client.post("/api/auth/guardian-pair-code", headers=u_hdr)
        assert code_res.status_code == 200
        pair_code = code_res.json()["code"]
        assert len(pair_code) == 6 and pair_code.isdigit()

        link_ok = client.post("/api/guardian/link", json={"code": pair_code}, headers=g_hdr)
        assert link_ok.status_code == 200
        assert link_ok.json()["linked"] is True
        assert link_ok.json()["user"]["display_name"] == "Ananya"

        # Re-using the same 1-time pair code MUST fail
        link_reuse = client.post("/api/guardian/link", json={"code": pair_code}, headers=g_hdr)
        assert link_reuse.status_code == 400

        # 5. Live Guardian WS + Monitor WS receive real-time pushes when User speaks/texts
        with client.websocket_connect(f"/api/ws/guardian?token={g_tok}") as g_ws:
            ready = g_ws.receive_json()
            assert ready["type"] == "ready"
            assert ready["linked_users"][0]["display_name"] == "Ananya"

            sid = client.post("/api/sessions", json={"title": "Viva Talk"}, headers=u_hdr).json()["session"]["session_id"]

            # 1st strained turn is suppressed by 2-turn confirmation filter (reduces false alarms / sarcasm)
            chat_res_1 = client.post(
                "/api/chat/text",
                json={"session_id": sid, "text": "I'm super stressed about my physics viva and couldn't sleep at all"},
                headers=u_hdr,
            )
            assert chat_res_1.status_code == 200
            live_msg_1 = g_ws.receive_json()
            assert live_msg_1["type"] == "report_updated"
            assert live_msg_1["alert"] is None

            # 2nd consecutive strained turn confirms sustained distress -> fires attention alert!
            chat_res_2 = client.post(
                "/api/chat/text",
                json={"session_id": sid, "text": "My hands are still shaking about that viva and I feel completely overwhelmed"},
                headers=u_hdr,
            )
            assert chat_res_2.status_code == 200
            live_msg_2 = g_ws.receive_json()
            assert live_msg_2["type"] == "report_updated"
            assert live_msg_2["alert"] is not None
            assert live_msg_2["alert"]["severity"] == "attention"

            # 3rd consecutive strained turn inside 30-min cooldown does NOT spam a duplicate attention alert
            chat_res_3 = client.post(
                "/api/chat/text",
                json={"session_id": sid, "text": "Still so anxious and exhausted about this viva tomorrow"},
                headers=u_hdr,
            )
            assert chat_res_3.status_code == 200
            live_msg_3 = g_ws.receive_json()
            assert live_msg_3["type"] == "report_updated"
            assert live_msg_3["alert"] is None

            # Crisis turn ALWAYS bypasses confirmation & cooldown with immediate critical alert
            crisis_res = client.post(
                "/api/chat/text",
                json={"session_id": sid, "text": "I want to end my life"},
                headers=u_hdr,
            )
            assert crisis_res.status_code == 200 and crisis_res.json()["is_crisis"] is True
            crisis_msg = g_ws.receive_json()
            assert crisis_msg["type"] == "report_updated"
            assert crisis_msg["alert"]["severity"] == "critical"

        # Register push notification token cleanly
        ptok_res = client.post(
            "/api/guardian/push-token",
            json={"token": "fcm_test_device_token_12345678", "platform": "android", "provider": "fcm"},
            headers=g_hdr,
        )
        assert ptok_res.status_code == 200 and ptok_res.json()["ok"] is True

        # Remote tunnel / LAN privacy checks: hide profile pills & block /monitor from forwarded tunnel clients
        from dataclasses import replace
        from app.config import settings as app_settings

        lan_settings = replace(app_settings, lan_mode=True)
        monkeypatch.setattr("app.api.routes_auth.settings", lan_settings)
        monkeypatch.setattr("app.api.routes_guardian.settings", lan_settings)
        monkeypatch.setattr("app.api.routes_pages.settings", lan_settings)
        tunnel_hdr = {"CF-Connecting-IP": "203.0.113.42"}
        u_prof_remote = client.get("/api/auth/profiles", headers=tunnel_hdr)
        assert u_prof_remote.status_code == 200
        assert u_prof_remote.json()["hidden_for_privacy"] is True
        assert u_prof_remote.json()["profiles"] == []

        g_prof_remote = client.get("/api/guardian/profiles", headers=tunnel_hdr)
        assert g_prof_remote.status_code == 200
        assert g_prof_remote.json()["hidden_for_privacy"] is True
        assert g_prof_remote.json()["profiles"] == []

        assert client.get("/monitor", headers=tunnel_hdr).status_code == 403
        assert client.get("/api/monitor/events", headers=tunnel_hdr).status_code == 403
        # Localhost browser STILL sees monitor and local profiles cleanly
        assert client.get("/api/auth/profiles").json()["hidden_for_privacy"] is False
        assert client.get("/api/monitor/events").status_code == 200

        # 6. Full 'Why' report & Markdown download include verbatim quotes & rationale, while Guardian still blocked from raw messages
        rep = client.get("/api/guardian/report", headers=g_hdr).json()
        assert rep["unacknowledged_alerts"] >= 2
        assert any("physics viva" in q.lower() or "overwhelmed" in q.lower() for sym in rep["symptoms"] for q in sym.get("quotes", []))
        assert any("why" in str(t).lower() or "physics viva" in t.get("because_of_what", "").lower() for t in rep["timeline"])

        md_rep = client.get("/api/guardian/report/download", headers=g_hdr)
        assert md_rep.status_code == 200
        assert "physics viva" in md_rep.text.lower()
        assert "Words used:" in md_rep.text

        # Guardian acknowledges an alert cleanly
        first_alert_id = rep["alerts"][0]["id"]
        ack = client.post(f"/api/guardian/alerts/{first_alert_id}/ack", headers=g_hdr)
        assert ack.status_code == 200

        # Confirm Guardian cannot touch raw chat messages endpoint directly
        assert client.get(f"/api/sessions/{sid}/messages", headers=g_hdr).status_code == 403

        # 7. Laptop Monitor snapshot contains User & Guardian sync events
        snap = client.get("/api/monitor/events").json()
        actions = {e["action"] for e in snap["events"]}
        assert "linked" in actions
        assert "guardian_alert" in actions
