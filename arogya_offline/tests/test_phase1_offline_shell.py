"""Phase 1 Full Verification Suite: Offline Shell, Self-Hosted Assets, Immutable User IDs, Argon2id Auth & Encrypted Backup."""

from __future__ import annotations

from pathlib import Path
import re
import sys

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.auth.security import hash_password, verify_password, verify_signed_token
from app.db.sqlite_store import init_db
from app.main import app


def test_zero_external_cdns_in_frontend() -> None:
    """Verify HTML/CSS/JS contain zero external internet URLs (100% offline-safe)."""
    static_dir = ROOT / "static"
    for ext in ("*.html", "*.css", "*.js"):
        for path in static_dir.rglob(ext):
            content = path.read_text(encoding="utf-8")
            matches = re.findall(r"https?://[^\s\"'<>]+", content)
            assert not matches, f"External URL found in {path}: {matches}"


def test_argon2id_hashing() -> None:
    hashed = hash_password("arogya_pin_2026")
    assert hashed.startswith("$argon2id$")
    assert verify_password(hashed, "arogya_pin_2026") is True
    assert verify_password(hashed, "wrong_pin") is False


def test_all_pages_and_self_hosted_assets(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr("app.db.sqlite_store.get_db_path", lambda: tmp_path / "assets.db")
    init_db()

    with TestClient(app) as client:
        routes = [
            "/",
            "/login",
            "/analytics",
            "/manifest.json",
            "/sw.js",
            "/api/health",
            "/static/fonts/fonts.css",
            "/static/css/style.css",
            "/static/css/login.css",
            "/static/css/analytics.css",
            "/static/js/app.js",
            "/static/js/login.js",
            "/static/js/analytics.js",
            "/static/assets/icon-192.png",
            "/static/assets/icon-512.png",
            "/static/assets/companion_login.svg",
            "/static/assets/companion_signup.svg",
        ]
        for route in routes:
            res = client.get(route)
            assert res.status_code == 200, f"Asset/Route failed: {route}"

        h = client.get("/api/health").json()
        assert h["offline_only"] is True
        assert h["visualizer_max_fps"] == 30


def test_immutable_ids_strict_login_and_isolation(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr("app.db.sqlite_store.get_db_path", lambda: tmp_path / "users.db")
    init_db()

    with TestClient(app) as client:
        # 1. Strict Login rejects typos / unknown users with 404 (never creates ghost account)
        typo = client.post("/api/auth/login", json={"name": "NonExistentUser", "password": "abc"})
        assert typo.status_code == 404

        # 2. Two distinct people named "Arjun" get unique immutable IDs without collision
        a1 = client.post("/api/auth/signup", json={"name": "Arjun", "password": "pin_one"}).json()
        a2 = client.post("/api/auth/signup", json={"name": "Arjun", "password": "pin_two"}).json()

        id1, id2 = a1["user"]["id"], a2["user"]["id"]
        assert id1 != id2
        assert id1.startswith("usr_") and id2.startswith("usr_")
        assert a1["user"]["username"] != a2["user"]["username"]
        assert verify_signed_token(a1["session_token"]) == id1

        # Bare ambiguous display name login is rejected cleanly (asks for unique User ID or pill)
        ambig = client.post("/api/auth/login", json={"name": "Arjun", "password": "pin_one"})
        assert ambig.status_code == 400

        # Login using immutable User ID fetches exact right account + sessions
        tok1 = a1["session_token"]
        tok2 = a2["session_token"]
        s1 = client.post(
            "/api/sessions",
            json={"title": "Arjun-1 Private Session"},
            headers={"Authorization": f"Bearer {tok1}"},
        ).json()["session"]["session_id"]

        login_by_id = client.post("/api/auth/login", json={"name": id1, "password": "pin_one"})
        assert login_by_id.status_code == 200
        new_tok1 = login_by_id.json()["session_token"]
        fetched_sessions = client.get("/api/sessions", headers={"Authorization": f"Bearer {new_tok1}"}).json()["sessions"]
        assert any(s["session_id"] == s1 for s in fetched_sessions)

        # Arjun-2 cannot view or delete Arjun-1's session
        a2_list = client.get("/api/sessions", headers={"Authorization": f"Bearer {tok2}"}).json()["sessions"]
        assert all(s["session_id"] != s1 for s in a2_list)
        assert client.delete(f"/api/sessions/{s1}", headers={"Authorization": f"Bearer {tok2}"}).status_code == 404

        # Logout permanently revokes the session token even if resent in Authorization header
        out = client.post("/api/auth/logout", headers={"Authorization": f"Bearer {tok1}"})
        assert out.status_code == 200
        me_after = client.get("/api/auth/me", headers={"Authorization": f"Bearer {tok1}"}).json()
        assert me_after["authenticated"] is False


def test_portable_encrypted_backup_export_and_cross_pc_restore(tmp_path: Path, monkeypatch) -> None:
    db_pc1 = tmp_path / "pc1.db"
    db_pc2 = tmp_path / "pc2_fresh.db"

    # --- PC 1: Create profile, preferences, session & messages, then export encrypted .arogya ---
    monkeypatch.setattr("app.db.sqlite_store.get_db_path", lambda: db_pc1)
    init_db()

    with TestClient(app) as client1:
        signup = client1.post("/api/auth/signup", json={"name": "Logesh", "password": "logesh_pin"}).json()
        orig_uid = signup["user"]["id"]
        tok = signup["session_token"]

        client1.patch(
            "/api/auth/preferences",
            json={"companion_name": "Dost", "voice_id": "en_male"},
            headers={"Authorization": f"Bearer {tok}"},
        )
        sid = client1.post(
            "/api/sessions",
            json={"title": "Exam Calmness Check-in"},
            headers={"Authorization": f"Bearer {tok}"},
        ).json()["session"]["session_id"]

        client1.post(
            f"/api/sessions/{sid}/messages",
            json={"role": "user", "text": "Feeling a bit tense about tomorrow's viva."},
            headers={"Authorization": f"Bearer {tok}"},
        )
        client1.post(
            f"/api/sessions/{sid}/messages",
            json={"role": "assistant", "text": "Take a slow breath, you prepared well."},
            headers={"Authorization": f"Bearer {tok}"},
        )

        export_res = client1.post(
            "/api/auth/backup/export",
            json={"passphrase": "my_usb_backup_key"},
            headers={"Authorization": f"Bearer {tok}"},
        )
        assert export_res.status_code == 200
        backup_bytes = export_res.content
        assert b"Feeling a bit tense" not in backup_bytes  # Confirm data is encrypted!

    # --- PC 2 (Completely fresh offline database): Wrong passphrase rejected, correct passphrase restores all ---
    monkeypatch.setattr("app.db.sqlite_store.get_db_path", lambda: db_pc2)
    init_db()

    with TestClient(app) as client2:
        bad_import = client2.post(
            "/api/auth/backup/import",
            files={"file": ("backup.arogya", backup_bytes, "application/octet-stream")},
            data={"passphrase": "wrong_passphrase"},
        )
        assert bad_import.status_code == 401

        good_import = client2.post(
            "/api/auth/backup/import",
            files={"file": ("backup.arogya", backup_bytes, "application/octet-stream")},
            data={"passphrase": "my_usb_backup_key"},
        )
        assert good_import.status_code == 200
        restored = good_import.json()
        assert restored["user"]["id"] == orig_uid
        assert restored["user"]["companion_name"] == "Dost"
        assert restored["user"]["voice_id"] == "en_male"

        new_tok = restored["session_token"]
        restored_sessions = client2.get("/api/sessions", headers={"Authorization": f"Bearer {new_tok}"}).json()["sessions"]
        assert len(restored_sessions) == 1
        assert restored_sessions[0]["title"] == "Exam Calmness Check-in"

        restored_msgs = client2.get(
            f"/api/sessions/{sid}/messages",
            headers={"Authorization": f"Bearer {new_tok}"},
        ).json()["messages"]
        assert len(restored_msgs) == 2
        assert restored_msgs[0]["text"] == "Feeling a bit tense about tomorrow's viva."
