"""Phase A Verification (R3 + R4): RBAC (user/guardian/counsellor/admin 403), JWT, Rate Limiting (429), Audio Consent & Audit Trail, SMTP Escalation & Clinician Review."""

from __future__ import annotations

from pathlib import Path
import sys

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import app.main as main_mod
from app.api.rate_limiter import limiter
from app.auth.security import verify_jwt_token
from app.config import settings
from app.db.sqlite_store import init_db, save_consented_audio_blob


def _setup_isolated_db(tmp_path: Path, monkeypatch, name: str = "phase7.db") -> None:
    monkeypatch.setattr("app.db.sqlite_store.get_db_path", lambda: tmp_path / name)
    monkeypatch.setenv("AROGYA_SKIP_EMBED_WARMUP", "1")
    monkeypatch.setenv("AROGYA_SKIP_LLM_WARMUP", "1")
    monkeypatch.setenv("AROGYA_SKIP_STT_WARMUP", "1")
    monkeypatch.setenv("AROGYA_SKIP_TTS_WARMUP", "1")
    limiter.reset()
    init_db()


def test_rbac_jwt_consent_audio_privacy_escalation_and_rate_limit(tmp_path: Path, monkeypatch) -> None:
    _setup_isolated_db(tmp_path, monkeypatch)
    monkeypatch.setenv("AROGYA_RATE_LIMIT_AUTH", "40/minute")
    monkeypatch.setenv("AROGYA_RATE_LIMIT_API", "60/minute")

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
            pass

        def send_message(self, msg):
            sent_emails.append({"to": msg["To"], "subject": msg["Subject"], "body": msg.get_content()})

    from dataclasses import replace

    smtp_settings = replace(
        settings,
        smtp_host="smtp.example.local",
        smtp_port=587,
        smtp_user="alerts@arogya.local",
        smtp_password="app_password_test",
        smtp_from="alerts@arogya.local",
        smtp_use_tls=True,
    )
    monkeypatch.setattr("app.companion.escalation_notifier.settings", smtp_settings)
    monkeypatch.setattr("app.companion.escalation_notifier.smtplib.SMTP", FakeSMTP)

    with TestClient(main_mod.app) as client:
        # 1. Create accounts across distinct roles: user, guardian, counsellor, admin
        u_signup = client.post("/api/auth/signup", json={"name": "Asha", "password": "pin1", "role": "user"})
        c_signup = client.post("/api/auth/signup", json={"name": "Dr. Kavya", "password": "pin2", "role": "counsellor"})
        a_signup = client.post("/api/auth/signup", json={"name": "SysAdmin", "password": "pin3", "role": "admin"})
        g_signup = client.post("/api/guardian/signup", json={"name": "Mom", "password": "pin4"})

        assert u_signup.status_code == 200 and c_signup.status_code == 200
        assert a_signup.status_code == 200 and g_signup.status_code == 200

        u_jwt = u_signup.json()["access_token"]
        c_jwt = c_signup.json()["access_token"]
        a_jwt = a_signup.json()["access_token"]
        g_jwt = g_signup.json()["access_token"]

        assert verify_jwt_token(u_jwt)["role"] == "user"
        assert verify_jwt_token(c_jwt)["role"] == "counsellor"
        assert verify_jwt_token(a_jwt)["role"] == "admin"
        assert verify_jwt_token(g_jwt)["role"] == "guardian"
        assert "password_hash" not in u_signup.json()["user"]

        u_hdr = {"Authorization": f"Bearer {u_jwt}"}
        c_hdr = {"Authorization": f"Bearer {c_jwt}"}
        a_hdr = {"Authorization": f"Bearer {a_jwt}"}
        g_hdr = {"Authorization": f"Bearer {g_jwt}"}

        # 2. Role-Based Access Control (403 checks across all 4 roles)
        assert client.get("/api/clinician/flagged", headers=u_hdr).status_code == 403
        assert client.get("/api/clinician/flagged", headers=g_hdr).status_code == 403
        assert client.get("/api/admin/audit-logs", headers=u_hdr).status_code == 403
        assert client.get("/api/admin/audit-logs", headers=g_hdr).status_code == 403
        assert client.get("/api/admin/audit-logs", headers=c_hdr).status_code == 403

        sid = client.post("/api/sessions", json={"title": "Check"}, headers=u_hdr).json()["session"]["session_id"]
        assert client.post("/api/chat/text", json={"session_id": sid, "text": "hi"}, headers=c_hdr).status_code == 403
        assert client.post("/api/chat/text", json={"session_id": sid, "text": "hi"}, headers=a_hdr).status_code == 403
        assert client.post("/api/chat/text", json={"session_id": sid, "text": "hi"}, headers=g_hdr).status_code == 403

        # 3. Audio deleted by default unless explicit store_audio consent granted
        uid = u_signup.json()["user"]["id"]
        assert save_consented_audio_blob(uid, sid, b"RAW_PCM_SECRET_1234") is None

        consent_res = client.put(
            "/api/auth/consent",
            json={
                "store_audio": True,
                "escalation_notify": True,
                "trusted_contact_name": "Dad",
                "trusted_contact_email": "dad@example.com",
            },
            headers=u_hdr,
        )
        assert consent_res.status_code == 200
        assert consent_res.json()["consent"]["trusted_contact_email_masked"] == "da***@example.com"
        assert "trusted_contact_email" not in consent_res.json()["consent"]

        enc_name = save_consented_audio_blob(uid, sid, b"RAW_PCM_SECRET_1234")
        assert enc_name is not None
        enc_path = tmp_path / "user_vaults" / f"{uid}_audio" / enc_name
        assert enc_path.is_file()
        assert b"RAW_PCM_SECRET" not in enc_path.read_bytes()

        # 4. Crisis triggers calm 14416 reply, SMTP trusted-contact email, escalation record, and clinician review
        crisis_res = client.post(
            "/api/chat/text",
            json={"session_id": sid, "text": "I want to end my life"},
            headers=u_hdr,
        )
        assert crisis_res.status_code == 200 and crisis_res.json()["is_crisis"] is True
        assert "14416" in crisis_res.json()["reply_text"]
        assert len(sent_emails) == 1
        assert sent_emails[0]["to"] == "dad@example.com"
        assert "14416" in sent_emails[0]["body"]

        flagged = client.get("/api/clinician/flagged", headers=c_hdr)
        assert flagged.status_code == 200 and flagged.json()["count"] == 1
        esc_id = flagged.json()["flagged"][0]["id"]
        assert flagged.json()["flagged"][0]["delivery_status"] == "sent_smtp"
        assert flagged.json()["flagged"][0]["consent_snapshot"] is True

        rev = client.post(
            f"/api/clinician/escalations/{esc_id}/review",
            json={"status": "resolved", "note": "Called user & confirmed support."},
            headers=c_hdr,
        )
        assert rev.status_code == 200 and rev.json()["escalation"]["status"] == "resolved"

        # 5. Rate limiting returns 429 cleanly and writes rate_limit_exceeded audit record
        limiter.reset()
        monkeypatch.setenv("AROGYA_RATE_LIMIT_AUTH", "2/minute")
        assert client.post("/api/auth/login", json={"name": "Asha", "password": "pin1"}).status_code == 200
        assert client.post("/api/auth/login", json={"name": "Asha", "password": "pin1"}).status_code == 200
        limited = client.post("/api/auth/login", json={"name": "Asha", "password": "pin1"})
        assert limited.status_code == 429

        # 6. Verified Google Sign-In (1-time online verify -> offline session + Guardian auto-Gmail alert)
        def _fake_verify(tok, req, aud):
            if tok == "fake_user_google_tok":
                return {"sub": "gsub_u1", "email": "asha.google@gmail.com", "email_verified": True, "name": "Asha G"}
            if tok == "fake_guardian_google_tok":
                return {"sub": "gsub_g1", "email": "mom.verified@gmail.com", "email_verified": True, "name": "Mom G"}
            raise ValueError("bad token")

        monkeypatch.setattr("google.oauth2.id_token.verify_oauth2_token", _fake_verify)
        monkeypatch.setenv("AROGYA_RATE_LIMIT_AUTH", "40/minute")
        limiter.reset()

        gu = client.post("/api/auth/google", json={"id_token": "fake_user_google_tok"})
        gg = client.post("/api/guardian/google", json={"id_token": "fake_guardian_google_tok"})
        assert gu.status_code == 200 and gg.status_code == 200
        gu_hdr = {"Authorization": f"Bearer {gu.json()['access_token']}"}
        gg_hdr = {"Authorization": f"Bearer {gg.json()['session_token']}"}

        # Pair once & enable urgent alert consent WITHOUT typing any manual email
        pcode = client.post("/api/auth/guardian-pair-code", headers=gu_hdr).json()["code"]
        assert client.post("/api/guardian/link", json={"code": pcode}, headers=gg_hdr).status_code == 200
        assert client.put("/api/auth/consent", json={"escalation_notify": True}, headers=gu_hdr).status_code == 200

        gu_sid = client.post("/api/sessions", json={"title": "Offline Session"}, headers=gu_hdr).json()["session"]["session_id"]
        sent_before = len(sent_emails)
        assert client.post("/api/chat/text", json={"session_id": gu_sid, "text": "I want to end my life"}, headers=gu_hdr).status_code == 200
        assert len(sent_emails) == sent_before + 1
        assert sent_emails[-1]["to"] == "mom.verified@gmail.com"

        # 7. Admin audit trail captures RBAC 403, consent, escalation, Google verify, clinician review & 429 rate-limit
        audit_res = client.get("/api/admin/audit-logs", headers=a_hdr)
        assert audit_res.status_code == 200
        actions = {row["action"] for row in audit_res.json()["logs"]}
        assert "role_access_denied" in actions
        assert "consent_updated" in actions
        assert "escalation_triggered" in actions
        assert "clinician_reviewed_escalation" in actions
        assert "rate_limit_exceeded" in actions
        assert "google_login" in actions
        assert "guardian_google_login" in actions
