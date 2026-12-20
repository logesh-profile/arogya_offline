"""Phase 10 Verification: Strict Google Login vs Signup Flow, Permanent Guardian Pairing Across Reinstall & Clean Analysis Quotes."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
import sys

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import app.main as main_mod
from app.api.rate_limiter import limiter
from app.companion.scoring import is_meaningful_symptom_quote
from app.config import settings
from app.db.sqlite_store import init_db


def _setup_isolated_env(tmp_path: Path, monkeypatch, db_name: str = "phase10.db") -> None:
    monkeypatch.setattr("app.db.sqlite_store.get_db_path", lambda: tmp_path / db_name)
    monkeypatch.setenv("AROGYA_SKIP_EMBED_WARMUP", "1")
    monkeypatch.setenv("AROGYA_SKIP_LLM_WARMUP", "1")
    monkeypatch.setenv("AROGYA_SKIP_STT_WARMUP", "1")
    monkeypatch.setenv("AROGYA_SKIP_TTS_WARMUP", "1")
    monkeypatch.setenv("AROGYA_RATE_LIMIT_AUTH", "60/minute")
    monkeypatch.setenv("AROGYA_RATE_LIMIT_API", "120/minute")
    test_settings = replace(settings, google_client_id="test-client-id.apps.googleusercontent.com")
    monkeypatch.setattr("app.auth.security.settings", test_settings)
    monkeypatch.setattr("app.api.routes_auth.settings", test_settings)
    monkeypatch.setattr("app.api.routes_guardian.settings", test_settings)
    limiter.reset()
    init_db()


def test_google_login_signup_flow_and_permanent_guardian_pairing(tmp_path: Path, monkeypatch) -> None:
    _setup_isolated_env(tmp_path, monkeypatch, "phase10_auth.db")

    def _fake_verify(tok, req, aud):
        if tok == "user_google_tok":
            return {
                "sub": "sub_maya_001",
                "email": "maya.user@gmail.com",
                "email_verified": True,
                "name": "Maya R",
            }
        if tok == "guardian_google_tok":
            return {
                "sub": "sub_mom_001",
                "email": "mom.guardian@gmail.com",
                "email_verified": True,
                "name": "Lakshmi Care",
            }
        raise ValueError("invalid fake token")

    monkeypatch.setattr("google.oauth2.id_token.verify_oauth2_token", _fake_verify)

    with TestClient(main_mod.app) as client:
        # 1. User Login mode with unknown Gmail MUST return 404 account_not_found + prefill token
        u_unknown = client.post(
            "/api/auth/google",
            json={"id_token": "user_google_tok", "mode": "login"},
        )
        assert u_unknown.status_code == 404
        u_err = u_unknown.json()
        assert u_err["code"] == "account_not_found"
        assert u_err["email"] == "maya.user@gmail.com"
        assert u_err["suggested_name"] == "Maya R"
        pending_user_tok = u_err["pending_google_token"]
        assert pending_user_tok

        # 2. User Signup Check with same new Gmail returns needs_signup_details without creating yet
        u_check = client.post(
            "/api/auth/google",
            json={"id_token": "user_google_tok", "mode": "signup_check"},
        )
        assert u_check.status_code == 200
        assert u_check.json()["needs_signup_details"] is True

        # 3. Complete Google Signup with custom display name & offline PIN
        u_signup = client.post(
            "/api/auth/google",
            json={
                "pending_google_token": pending_user_tok,
                "mode": "signup",
                "name": "Maya Priya",
                "password": "2468",
            },
        )
        assert u_signup.status_code == 200
        u_signup_body = u_signup.json()
        assert u_signup_body["created"] is True
        assert u_signup_body["user"]["display_name"] == "Maya Priya"
        uid = u_signup_body["user"]["id"]
        u_hdr = {"Authorization": f"Bearer {u_signup_body['session_token']}"}

        # Create a session & chat before checking re-login continuity
        sid = client.post("/api/sessions", json={"title": "Daily Check"}, headers=u_hdr).json()["session"]["session_id"]
        assert client.post(
            "/api/chat/text",
            json={"session_id": sid, "text": "feeling too exhausted and stressed about exams today"},
            headers=u_hdr,
        ).status_code == 200

        # 4. Subsequent Login with same Gmail OR Password+Name returns exact SAME user & sessions
        u_relogin = client.post(
            "/api/auth/google",
            json={"id_token": "user_google_tok", "mode": "login"},
        )
        assert u_relogin.status_code == 200
        assert u_relogin.json()["created"] is False
        assert u_relogin.json()["user"]["id"] == uid

        u_pin_login = client.post(
            "/api/auth/login",
            json={"name": "Maya Priya", "password": "2468"},
        )
        assert u_pin_login.status_code == 200
        assert u_pin_login.json()["user"]["id"] == uid

        u_dup_check = client.post(
            "/api/auth/google",
            json={"id_token": "user_google_tok", "mode": "signup_check"},
        )
        assert u_dup_check.status_code == 200
        assert u_dup_check.json().get("needs_signup_details") is not True
        assert u_dup_check.json()["user"]["id"] == uid

        # 5. Guardian Login mode with unknown Gmail returns 404 account_not_found
        g_unknown = client.post(
            "/api/guardian/google",
            json={"id_token": "guardian_google_tok", "mode": "login"},
        )
        assert g_unknown.status_code == 404
        g_err = g_unknown.json()
        assert g_err["code"] == "account_not_found"
        assert g_err["email"] == "mom.guardian@gmail.com"
        pending_guard_tok = g_err["pending_google_token"]
        assert pending_guard_tok

        # Complete Guardian Signup with name + PIN
        g_signup = client.post(
            "/api/guardian/google",
            json={
                "pending_google_token": pending_guard_tok,
                "mode": "signup",
                "name": "Lakshmi Care",
                "password": "9753",
            },
        )
        assert g_signup.status_code == 200
        g_body = g_signup.json()
        gid = g_body["guardian"]["id"]
        assert g_body["linked_users"] == []
        g_hdr = {"Authorization": f"Bearer {g_body['session_token']}"}

        # 6. Pair User <-> Guardian ONCE using OTP code
        pair_code = client.post("/api/auth/guardian-pair-code", headers=u_hdr).json()["code"]
        link_res = client.post("/api/guardian/link", json={"code": pair_code}, headers=g_hdr)
        assert link_res.status_code == 200

        # 7. Simulate Guardian App Uninstall/Reinstall (fresh client state -> login again)
        g_relogin_google = client.post(
            "/api/guardian/google",
            json={"id_token": "guardian_google_tok", "mode": "login"},
        )
        assert g_relogin_google.status_code == 200
        g_rg_body = g_relogin_google.json()
        assert g_rg_body["guardian"]["id"] == gid
        assert len(g_rg_body["linked_users"]) == 1
        assert g_rg_body["linked_users"][0]["user_id"] == uid

        g_relogin_pin = client.post(
            "/api/guardian/login",
            json={"name": "Lakshmi Care", "password": "9753"},
        )
        assert g_relogin_pin.status_code == 200
        assert g_relogin_pin.json()["guardian"]["id"] == gid
        assert len(g_relogin_pin.json()["linked_users"]) == 1
        assert g_relogin_pin.json()["linked_users"][0]["user_id"] == uid

        # Duplicate guardian signup with exact same display name must NOT create a duplicate blank account
        g_dup_signup = client.post(
            "/api/guardian/signup",
            json={"name": "Lakshmi Care", "password": "9753"},
        )
        assert g_dup_signup.status_code in (400, 409)
        assert "detail" in g_dup_signup.json()

        # Linked guardian immediately accesses real-time user report after reinstall login
        fresh_hdr = {"Authorization": f"Bearer {g_relogin_google.json()['session_token']}"}
        rep = client.get(f"/api/guardian/report?user_id={uid}", headers=fresh_hdr)
        assert rep.status_code == 200
        linked_u = rep.json()["linked_user"]
        assert (linked_u.get("id") or linked_u.get("user_id")) == uid
        assert linked_u.get("display_name") == "Maya Priya"


def test_meaningful_symptom_quotes_exclude_casual_small_talk(tmp_path: Path, monkeypatch) -> None:
    _setup_isolated_env(tmp_path, monkeypatch, "phase10_quotes.db")

    for casual in ("yeah man what about u?", "what's ur name?", "hi bud", "hello", "nice btw", "how are you"):
        assert not is_meaningful_symptom_quote("stress", casual)
        assert not is_meaningful_symptom_quote("worry", casual)
        assert not is_meaningful_symptom_quote("depression", casual)
        assert not is_meaningful_symptom_quote("sleep", casual)

    assert is_meaningful_symptom_quote("fatigue", "im feeling too exhausted")
    assert is_meaningful_symptom_quote("depression", "im going through a depressed daily routine")
    assert is_meaningful_symptom_quote("loneliness", "feeling lonely today")
    assert is_meaningful_symptom_quote("sleep", "cannot sleep at all for 3 nights")

    with TestClient(main_mod.app) as client:
        u = client.post("/api/auth/signup", json={"name": "Riya", "password": "1111"}).json()
        g = client.post("/api/guardian/signup", json={"name": "Father", "password": "2222"}).json()
        u_hdr = {"Authorization": f"Bearer {u['session_token']}"}
        g_hdr = {"Authorization": f"Bearer {g['session_token']}"}
        uid = u["user"]["id"]

        code = client.post("/api/auth/guardian-pair-code", headers=u_hdr).json()["code"]
        assert client.post("/api/guardian/link", json={"code": code}, headers=g_hdr).status_code == 200

        sid = client.post("/api/sessions", json={"title": "Natural Chat"}, headers=u_hdr).json()["session"]["session_id"]
        for msg in (
            "hi bud",
            "whats ur name?",
            "yeah man what about u?",
            "im feeling too exhausted after work",
            "feeling lonely today",
            "im going through a depressed daily routine",
        ):
            assert client.post("/api/chat/text", json={"session_id": sid, "text": msg}, headers=u_hdr).status_code == 200

        report = client.get(f"/api/guardian/report?user_id={uid}", headers=g_hdr)
        assert report.status_code == 200
        data = report.json()

        banned_fragments = ("yeah man what about u", "what's ur name", "whats ur name", "hi bud")
        for sym in data.get("symptoms", []):
            quotes = sym.get("quotes", [])
            qcount = int(sym.get("quote_count", 0))
            avg = float(sym.get("average_score", 0.0))
            for q in quotes:
                q_low = q.lower()
                for banned in banned_fragments:
                    assert banned not in q_low, f"Casual chat leaked into {sym['label']}: {q!r}"
            # Never display a misleading 0.0/3 average when meaningful quotes are attached
            if qcount > 0:
                assert avg > 0.0, f"Misleading 0.0/3 average on {sym['label']} with {qcount} quotes"

        for alert in data.get("alerts", []):
            reason_low = (alert.get("reason") or "").lower()
            for banned in banned_fragments:
                assert banned not in reason_low
            for q in alert.get("quotes", []):
                q_low = q.lower()
                for banned in banned_fragments:
                    assert banned not in q_low


def test_guardian_phone_login_editable_profile_and_smtp_alert(tmp_path: Path, monkeypatch) -> None:
    _setup_isolated_env(tmp_path, monkeypatch, "phase10_phone.db")
    sent_emails = []

    class FakeSMTP:
        def __init__(self, host: str, port: int, timeout: int = 10) -> None:
            self.host = host
            self.port = port

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def ehlo(self):
            pass

        def starttls(self):
            pass

        def login(self, user: str, password: str):
            sent_emails.append({"auth_pass": password})

        def send_message(self, msg):
            sent_emails.append({"to": msg["To"], "subject": msg["Subject"], "body": msg.get_content()})

    smtp_settings = replace(
        settings,
        smtp_host="smtp.gmail.com",
        smtp_port=587,
        smtp_user="sender@gmail.com",
        smtp_password="abcd efgh ijkl mnop",
        smtp_from="sender@gmail.com",
        smtp_use_tls=True,
    )
    monkeypatch.setattr("app.companion.escalation_notifier.settings", smtp_settings)
    monkeypatch.setattr("app.companion.escalation_notifier.smtplib.SMTP", FakeSMTP)

    with TestClient(main_mod.app) as client:
        u = client.post("/api/auth/signup", json={"name": "Arun", "password": "1234"}).json()
        u_hdr = {"Authorization": f"Bearer {u['session_token']}"}
        uid = u["user"]["id"]

        # 1. Guardian creates account with Phone Number + PIN + optional email (no OTP check!)
        g_signup = client.post(
            "/api/guardian/signup",
            json={
                "name": "Amma",
                "phone": "+91 9876543210",
                "email": "old.amma@gmail.com",
                "password": "4321",
            },
        )
        assert g_signup.status_code == 200
        g_data = g_signup.json()
        gid = g_data["guardian"]["id"]
        assert g_data["guardian"]["phone"] == "+91 9876543210"
        assert g_data["guardian"]["email"] == "old.amma@gmail.com"
        g_hdr = {"Authorization": f"Bearer {g_data['session_token']}"}

        # Pair once
        code = client.post("/api/auth/guardian-pair-code", headers=u_hdr).json()["code"]
        assert client.post("/api/guardian/link", json={"code": code}, headers=g_hdr).status_code == 200
        assert client.put("/api/auth/consent", json={"escalation_notify": True}, headers=u_hdr).status_code == 200

        # 2. Guardian can save ANY email/phone text without strict validation blocking them;
        # malformed emails fail safely without crashing, and updating to a valid email sends alerts cleanly
        upd_bad = client.put(
            "/api/guardian/profile",
            json={"email": "not-checked-email"},
            headers=g_hdr,
        )
        assert upd_bad.status_code == 200
        assert upd_bad.json()["guardian"]["email"] == "not-checked-email"

        sid = client.post("/api/sessions", json={"title": "Urgent"}, headers=u_hdr).json()["session"]["session_id"]
        res_bad = client.post(
            "/api/chat/text",
            json={"session_id": sid, "text": "I want to end my life"},
            headers=u_hdr,
        )
        assert res_bad.status_code == 200

        upd = client.put(
            "/api/guardian/profile",
            json={
                "display_name": "Amma Care",
                "phone": "9123456789",
                "email": "new.amma@gmail.com",
            },
            headers=g_hdr,
        )
        assert upd.status_code == 200
        upd_g = upd.json()["guardian"]
        assert upd_g["display_name"] == "Amma Care"
        assert upd_g["phone"] == "9123456789"
        assert upd_g["email"] == "new.amma@gmail.com"

        # 3. Re-login using the new Phone Number (+91 format variation) keeps exact ID and paired user
        g_phone_login = client.post(
            "/api/guardian/login",
            json={"name": "+91 9123456789", "password": "4321"},
        )
        assert g_phone_login.status_code == 200
        pl_body = g_phone_login.json()
        assert pl_body["guardian"]["id"] == gid
        assert len(pl_body["linked_users"]) == 1
        assert pl_body["linked_users"][0]["user_id"] == uid

        # 4. Urgent escalation sends Gmail alert directly to the updated Profile email with spaces stripped from App Password
        res = client.post(
            "/api/chat/text",
            json={"session_id": sid, "text": "I want to kill myself"},
            headers=u_hdr,
        )
        assert res.status_code == 200
        email_msgs = [m for m in sent_emails if "to" in m]
        auth_events = [m for m in sent_emails if "auth_pass" in m]
        assert len(email_msgs) == 1
        assert email_msgs[0]["to"] == "new.amma@gmail.com"
        assert auth_events[0]["auth_pass"] == "abcdefghijklmnop"


def test_guardian_consent_on_pair_code_and_alert_title(tmp_path: Path, monkeypatch) -> None:
    """Consent works while pairing code is shown, linking defaults ON without overriding explicit opt-out, and titles stay accurate."""
    from app.db import sqlite_store

    _setup_isolated_env(tmp_path, monkeypatch, "consent_pair_test.db")

    with TestClient(main_mod.app) as client:
        # 1. User toggles escalation_notify ON right after generating a pairing code (before Guardian redeems it)
        u1 = client.post("/api/auth/signup", json={"name": "Meera", "password": "1234"}).json()
        u1_hdr = {"Authorization": f"Bearer {u1['session_token']}"}
        code1 = client.post("/api/auth/guardian-pair-code", headers=u1_hdr).json()["code"]
        assert client.put("/api/auth/consent", json={"escalation_notify": True}, headers=u1_hdr).status_code == 200

        # Guardian without email/phone initially links via code1
        g1 = client.post("/api/guardian/signup", json={"name": "Caregiver1", "password": "4321"}).json()
        g1_hdr = {"Authorization": f"Bearer {g1['session_token']}"}
        assert client.post("/api/guardian/link", json={"code": code1}, headers=g1_hdr).status_code == 200
        assert client.get("/api/auth/consent", headers=u1_hdr).json()["consent"]["escalation_notify"] is True

        # 2. User generates pair code with NO prior consent row -> linking auto-enables urgent alerts
        u2 = client.post("/api/auth/signup", json={"name": "Kavya", "password": "1234"}).json()
        u2_hdr = {"Authorization": f"Bearer {u2['session_token']}"}
        code2 = client.post("/api/auth/guardian-pair-code", headers=u2_hdr).json()["code"]
        assert client.post("/api/guardian/link", json={"code": code2}, headers=g1_hdr).status_code == 200
        assert client.get("/api/auth/consent", headers=u2_hdr).json()["consent"]["escalation_notify"] is True

        # 3. User explicitly opts out BEFORE Guardian links -> opt-out is preserved on redeem
        u3 = client.post("/api/auth/signup", json={"name": "Divya", "password": "1234"}).json()
        u3_hdr = {"Authorization": f"Bearer {u3['session_token']}"}
        code3 = client.post("/api/auth/guardian-pair-code", headers=u3_hdr).json()["code"]
        assert client.put("/api/auth/consent", json={"escalation_notify": False}, headers=u3_hdr).status_code == 200
        assert client.post("/api/guardian/link", json={"code": code3}, headers=g1_hdr).status_code == 200
        assert client.get("/api/auth/consent", headers=u3_hdr).json()["consent"]["escalation_notify"] is False

    # 4. Elevated alert title maps benign dominant states ('Calm') to 'Distress'
    alert = sqlite_store.evaluate_and_record_guardian_alert(
        user_id=u1["user"]["id"],
        wellness_score=52.0,
        dominant_state="Calm",
        user_text="feeling overwhelmed today",
        is_crisis=False,
        confirmed_checkin=True,
    )
    assert alert is not None
    assert alert["severity"] == "attention"
    assert alert["title"] == "Elevated Distress Detected"


def test_guardian_helpline_trigger_overall_and_ongoing_session(tmp_path: Path, monkeypatch) -> None:
    """Guardian report triggers Tele-MANAS (14416) & local helplines if overall OR any ongoing chat drops."""
    from app.db import sqlite_store

    _setup_isolated_env(tmp_path, monkeypatch, "helpline_trigger_test.db")

    with TestClient(main_mod.app) as client:
        u = client.post("/api/auth/signup", json={"name": "Riya", "password": "1234"}).json()
        u_hdr = {"Authorization": f"Bearer {u['session_token']}"}
        uid = u["user"]["id"]

        g = client.post("/api/guardian/signup", json={"name": "Appa", "password": "4321"}).json()
        g_hdr = {"Authorization": f"Bearer {g['session_token']}"}
        code = client.post("/api/auth/guardian-pair-code", headers=u_hdr).json()["code"]
        assert client.post("/api/guardian/link", json={"code": code}, headers=g_hdr).status_code == 200

        # 1. Healthy earlier session (86/100) + one ongoing low-score session (44/100) -> average is 65 (>55)
        s_ok = client.post("/api/sessions", json={"title": "Morning Chat"}, headers=u_hdr).json()["session"]["session_id"]
        sqlite_store.save_turn_evaluation(
            user_id=uid,
            session_id=s_ok,
            conversation_title="Morning Chat",
            overall_wellness=86.0,
            dominant_state="Happy",
            evidence={},
            summary_snippet="Feeling good this morning.",
            user_text="Feeling happy and great today!",
            assistant_text="Glad to hear that!",
            is_meaningful_turn=True,
        )

        s_low = client.post("/api/sessions", json={"title": "Evening Strain"}, headers=u_hdr).json()["session"]["session_id"]
        sqlite_store.save_turn_evaluation(
            user_id=uid,
            session_id=s_low,
            conversation_title="Evening Strain",
            overall_wellness=44.0,
            dominant_state="Overwhelmed",
            evidence={"rumination_overwhelm": {"score": 3, "quote": "completely overwhelmed and spiraling"}},
            summary_snippet="Ongoing distress in evening chat.",
            user_text="I feel completely overwhelmed and spiraling right now.",
            assistant_text="I am right here with you.",
            is_meaningful_turn=True,
        )

        rep = client.get("/api/guardian/report", headers=g_hdr)
        assert rep.status_code == 200
        data = rep.json()
        assert data["kpis"]["lowest_ongoing_wellness"] == 44
        trig = data["helpline_trigger"]
        assert trig["triggered"] is True
        assert trig["trigger_source"] == "ongoing_session"
        assert trig["session_id"] == s_low
        assert trig["primary_number"] == "14416"
        nums = {h["number"] for h in trig["helplines"]}
        assert {"14416", "18005990019", "112"}.issubset(nums)
        assert "tele-manas" in trig["calm_message"].lower()

        # 2. Pure helper test for overall wellness drop when ongoing is absent/matched
        overall_trig = sqlite_store.build_guardian_helpline_trigger(
            kpis={"recent_wellness": 48, "lifetime_wellness": 50},
            screening={"risk_level": "moderate", "phq9_score": 11, "gad7_score": 9},
            alerts=[],
        )
        assert overall_trig["triggered"] is True
        assert overall_trig["trigger_source"] == "overall_wellness"
        assert overall_trig["primary_number"] == "14416"
