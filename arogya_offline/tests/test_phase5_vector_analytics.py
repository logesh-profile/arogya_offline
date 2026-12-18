"""Phase 5 Verification Suite: Physically Isolated Per-User sqlite-vec Vaults, Semantic Recall & Online-Parity Analytics."""

from __future__ import annotations

from pathlib import Path
import re
import sqlite3
import sys

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.db.sqlite_store import (
    create_chat_session,
    delete_chat_session,
    get_analytics_summary,
    get_clinical_memory_summary,
    get_connection,
    init_db,
    list_user_sessions,
    save_chat_message,
    save_turn_evaluation,
)
from app.db.vector_memory import (
    count_user_memories,
    get_user_vault_path,
    local_embedder,
    search_user_memories,
)
from app.main import app


def _isolate_db_and_skip_heavy_models(tmp_path: Path, monkeypatch, filename: str = "phase5.db") -> Path:
    db_file = tmp_path / filename
    monkeypatch.setattr("app.db.sqlite_store.get_db_path", lambda: db_file)
    monkeypatch.setenv("AROGYA_SKIP_LLM_WARMUP", "1")
    monkeypatch.setenv("AROGYA_SKIP_STT_WARMUP", "1")
    monkeypatch.setenv("AROGYA_SKIP_TTS_WARMUP", "1")
    monkeypatch.setenv("AROGYA_SKIP_EMBED_WARMUP", "0")
    init_db()
    return db_file


def test_minilm_cpu_embedder_and_semantic_paraphrase_recall(tmp_path: Path, monkeypatch) -> None:
    """Verify bundled ONNX all-MiniLM-L6-v2 runs on CPU (0 GPU VRAM) and retrieves paraphrased cross-session facts."""
    _isolate_db_and_skip_heavy_models(tmp_path, monkeypatch)

    assert local_embedder.warmup() is True
    status = local_embedder.status()
    assert status["loaded"] is True
    assert status["embed_dim"] == 384
    assert "CPU" in str(status.get("device", "CPU")).upper()

    with TestClient(app) as client:
        s_res = client.post("/api/auth/signup", json={"name": "Maya", "password": "maya_pin"}).json()
        uid = s_res["user"]["id"]
        health = client.get("/api/health").json()
        assert health["vector_memory"]["loaded"] is True

        create_chat_session(uid, title="Work Check-in", session_id="sess_work_1")
        save_turn_evaluation(
            user_id=uid,
            session_id="sess_work_1",
            conversation_title="Work Check-in",
            overall_wellness=74.0,
            dominant_state="Tired",
            evidence={"fatigue_exhaustion": {"score": 1, "quote": "exhausted after coding all evening"}},
            summary_snippet="Tired after shipping Android builds.",
            profile_updates={
                "key_context": "Mobile engineer in Bangalore",
                "new_stressor": "Release deadlines",
                "effective_coping": "Evening filter coffee walk",
                "personal_facts": [
                    "I am an Android developer living in Bangalore",
                    "Adoptive owner of a rescue puppy named Bruno",
                ],
            },
            user_text="Feeling pretty exhausted after coding all evening on Android builds.",
            assistant_text="Sounds like a long sprint cleanly wrapped up though.",
            voice_semitone_std=2.35,
            strengths=["Takes mindful coffee breaks"],
        )

        # Query using paraphrased semantics from a brand-new session
        vault_hits = search_user_memories(uid, "working on Java mobile app code", top_k=3)
        assert vault_hits, "Expected sqlite-vec paraphrase match from Maya's vault"
        combined_hits = " | ".join(h["text"] for h in vault_hits).lower()
        assert "android" in combined_hits or "bangalore" in combined_hits

        summary_ctx = get_clinical_memory_summary(
            uid,
            current_session_id="sess_new_2",
            query_text="working on Java mobile app code",
        )
        assert "Android developer" in summary_ctx
        assert "Bangalore" in summary_ctx
        assert count_user_memories(uid) >= 1


def test_physical_per_user_vault_and_session_isolation(tmp_path: Path, monkeypatch) -> None:
    """Strictly verify zero cross-user data leakage across SQLite tables, vector vaults, REST routes, and WS."""
    _isolate_db_and_skip_heavy_models(tmp_path, monkeypatch, "isolated_users.db")

    with TestClient(app) as client:
        maya = client.post("/api/auth/signup", json={"name": "Maya", "password": "pin_maya"}).json()
        arjun = client.post("/api/auth/signup", json={"name": "Arjun", "password": "pin_arjun"}).json()

        maya_id, maya_tok = maya["user"]["id"], maya["session_token"]
        arjun_id, arjun_tok = arjun["user"]["id"], arjun["session_token"]

        maya_hdr = {"Authorization": f"Bearer {maya_tok}"}
        arjun_hdr = {"Authorization": f"Bearer {arjun_tok}"}

        maya_sid = client.post(
            "/api/sessions",
            json={"title": "Maya Private", "session_id": "sess_maya_secret"},
            headers=maya_hdr,
        ).json()["session"]["session_id"]

        arjun_sid = client.post(
            "/api/sessions",
            json={"title": "Arjun Private", "session_id": "sess_arjun_secret"},
            headers=arjun_hdr,
        ).json()["session"]["session_id"]

        save_turn_evaluation(
            user_id=maya_id,
            session_id=maya_sid,
            conversation_title="Maya Secret Topic",
            overall_wellness=61.0,
            dominant_state="Anxious",
            evidence={"worry_apprehension": {"score": 2, "quote": "worried about my cello audition"}},
            summary_snippet="Nervous before conservatory cello audition.",
            profile_updates={"personal_facts": ["Plays classical cello in Chennai"]},
            user_text="I am super worried about my cello audition tomorrow morning.",
            assistant_text="Audition nerves hit hard, especially when you care deeply.",
            voice_semitone_std=3.40,
            strengths=["Consistent daily practice"],
        )

        save_turn_evaluation(
            user_id=arjun_id,
            session_id=arjun_sid,
            conversation_title="Arjun Calm Walk",
            overall_wellness=86.0,
            dominant_state="Calm",
            evidence={},
            summary_snippet="Enjoyed morning trek near Pune hills.",
            profile_updates={"personal_facts": ["Loves sunrise trekking in Pune"]},
            user_text="Went for a peaceful sunrise trek near Sinhagad Fort today.",
            assistant_text="Morning air up there clears the head completely.",
            voice_semitone_std=1.50,
            strengths=["Active outdoor routine"],
        )

        # 1. Physically separate vault .db files on disk
        maya_vault = get_user_vault_path(maya_id)
        arjun_vault = get_user_vault_path(arjun_id)
        assert maya_vault != arjun_vault
        assert maya_vault.exists() and arjun_vault.exists()

        # 2. Vector searches are physically isolated per vault
        arjun_hits = search_user_memories(arjun_id, "classical cello audition in Chennai", top_k=5)
        for hit in arjun_hits:
            assert "cello" not in hit["text"].lower()
            assert "chennai" not in hit["text"].lower()

        # 3. Cross-user session hijacking returns 403 on REST routes
        r_msg = client.post(
            f"/api/sessions/{maya_sid}/messages",
            json={"role": "user", "text": "intrude"},
            headers=arjun_hdr,
        )
        assert r_msg.status_code == 403

        r_chat = client.post(
            "/api/chat/text",
            json={"session_id": maya_sid, "text": "tell me maya secrets"},
            headers=arjun_hdr,
        )
        assert r_chat.status_code == 403

        r_sess = client.post(
            "/api/sessions",
            json={"title": "Hijack", "session_id": maya_sid},
            headers=arjun_hdr,
        )
        assert r_sess.status_code == 403

        # 4. Cross-user WebSocket connect with Maya's session_id mints a fresh isolated session for Arjun
        with client.websocket_connect(f"/api/ws/voice?token={arjun_tok}&session_id={maya_sid}") as ws:
            ready = ws.receive_json()
            assert ready["type"] == "ready"
            assert ready["user_id"] == arjun_id
            assert ready["session_id"] != maya_sid

        # 5. Analytics & Markdown Export contain ONLY Arjun's data (1 original session + 1 isolated WS voice session)
        arjun_analytics = client.get("/api/analytics/summary", headers=arjun_hdr).json()
        assert arjun_analytics["kpis"]["total_sessions"] == 2
        assert arjun_analytics["kpis"]["average_voice_semitones"] == 1.5
        assert "Sinhagad" in " ".join(
            [str(arjun_analytics["profile"]), str(arjun_analytics["timeline"])]
        ) or "Pune" in str(arjun_analytics)
        assert "cello" not in str(arjun_analytics).lower()

        arjun_md = client.get("/api/analytics/export/download", headers=arjun_hdr)
        assert arjun_md.status_code == 200
        assert "Pune" in arjun_md.text
        assert "cello" not in arjun_md.text.lower()

        # 6. Deleting Maya's session removes its vector memories from Maya's vault
        assert count_user_memories(maya_id) >= 1
        assert delete_chat_session(maya_id, maya_sid) is True
        assert count_user_memories(maya_id) == 0


def test_encrypted_arogya_backup_restores_records_and_vectors(tmp_path: Path, monkeypatch) -> None:
    """Verify .arogya encrypted backup exports & restores longitudinal analytics records and vector vault entries."""
    db_pc1 = tmp_path / "pc1" / "arogya.db"
    db_pc2 = tmp_path / "pc2" / "arogya.db"
    db_pc1.parent.mkdir(parents=True, exist_ok=True)
    db_pc2.parent.mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr("app.db.sqlite_store.get_db_path", lambda: db_pc1)
    monkeypatch.setenv("AROGYA_SKIP_LLM_WARMUP", "1")
    monkeypatch.setenv("AROGYA_SKIP_STT_WARMUP", "1")
    monkeypatch.setenv("AROGYA_SKIP_TTS_WARMUP", "1")
    init_db()

    with TestClient(app) as client1:
        signup = client1.post("/api/auth/signup", json={"name": "Kavya", "password": "vault_key_99"}).json()
        uid = signup["user"]["id"]
        tok = signup["session_token"]
        hdr = {"Authorization": f"Bearer {tok}"}

        sid = client1.post("/api/sessions", json={"title": "Music & Sleep"}, headers=hdr).json()["session"]["session_id"]
        save_turn_evaluation(
            user_id=uid,
            session_id=sid,
            conversation_title="Music & Sleep",
            overall_wellness=79.0,
            dominant_state="Calm",
            evidence={"sleep_restlessness": {"score": 1, "quote": "woke up twice around 3 am"}},
            summary_snippet="Light 3 am waking but calming playlist helped.",
            profile_updates={"personal_facts": ["Practices Carnatic flute every evening"]},
            user_text="I woke up twice around 3 am, then played my flute notes softly.",
            assistant_text="Flute practice is a lovely way to unwind when sleep breaks.",
            voice_semitone_std=2.12,
            strengths=["Uses gentle music for grounding"],
        )

        export_res = client1.post(
            "/api/auth/backup/export",
            json={"passphrase": "vault_key_99"},
            headers=hdr,
        )
        assert export_res.status_code == 200
        bundle = export_res.content
        assert b"Carnatic flute" not in bundle  # Encrypted!

    # Restore onto completely fresh PC 2 storage
    monkeypatch.setattr("app.db.sqlite_store.get_db_path", lambda: db_pc2)
    init_db()

    with TestClient(app) as client2:
        imp = client2.post(
            "/api/auth/backup/import",
            files={"file": ("kavya.arogya", bundle, "application/octet-stream")},
            data={"passphrase": "vault_key_99"},
        )
        assert imp.status_code == 200
        new_tok = imp.json()["session_token"]
        restored_summary = get_analytics_summary(uid)
        assert restored_summary["kpis"]["total_sessions"] == 1
        assert restored_summary["kpis"]["average_voice_semitones"] == 2.12
        assert restored_summary["kpis"]["semantic_memories_count"] >= 1
        assert any(s["key"] == "sleep_restlessness" for s in restored_summary["symptoms"])

        # Confirm restored vector vault answers semantic queries directly
        hits = search_user_memories(uid, "musical instrument evenings", top_k=3)
        assert any("flute" in h["text"].lower() for h in hits)

        md_res = client2.get("/api/analytics/export/download", headers={"Authorization": f"Bearer {new_tok}"})
        assert md_res.status_code == 200
        assert "Music" in md_res.text and "Sleep" in md_res.text
        assert "Score: 79/100" in md_res.text
        assert "2.12 semitones" in md_res.text
        assert "Because of What:" in md_res.text


def test_analytics_ui_zero_cdn_and_parity_elements() -> None:
    """Confirm upgraded offline analytics HTML/CSS/JS retain zero external URLs and online-parity widgets."""
    html = (ROOT / "static" / "analytics.html").read_text(encoding="utf-8")
    css = (ROOT / "static" / "css" / "analytics.css").read_text(encoding="utf-8")
    js = (ROOT / "static" / "js" / "analytics.js").read_text(encoding="utf-8")

    for content in (html, css, js):
        assert not re.findall(r"https?://[^\s\"'<>]+", content)

    assert "trendCanvas" in html
    assert "kpiSemitones" in html
    assert "kpiVaultCount" in html
    assert "exportReportBtn" in html
    assert "arogya_offline_token" in js
    assert "arogya_session_token" not in js
    assert "/api/analytics/export/download" in js


def test_seven_user_prototype_limit_and_isolated_chat_vaults(tmp_path: Path, monkeypatch) -> None:
    """Enforce max 7 separate users, physical per-user session/message vault storage, and unlimited saved sessions."""
    _isolate_db_and_skip_heavy_models(tmp_path, monkeypatch, "cap7.db")

    with TestClient(app) as client:
        tokens = []
        user_ids = []
        for idx in range(1, 8):
            res = client.post("/api/auth/signup", json={"name": f"User{idx}", "password": f"pin_{idx}"})
            assert res.status_code == 200, res.text
            payload = res.json()
            uid = payload["user"]["id"]
            user_ids.append(uid)
            tokens.append(payload["session_token"])
            assert get_user_vault_path(uid).is_file()

        prof = client.get("/api/auth/profiles").json()
        assert prof["count"] == 7
        assert prof["max_users"] == 7

        # 8th separate user creation must be blocked by the prototype 7-user cap
        eighth = client.post("/api/auth/signup", json={"name": "User8", "password": "pin_8"})
        assert eighth.status_code == 400
        assert "7" in eighth.json()["detail"]

        # Save > 50 sessions cleanly for User1 (no 30/50 truncation) and confirm physical DB isolation
        u1_hdr = {"Authorization": f"Bearer {tokens[0]}"}
        for s_num in range(55):
            r = client.post("/api/sessions", json={"title": f"Day {s_num}"}, headers=u1_hdr)
            assert r.status_code == 200
            sid = r.json()["session"]["session_id"]
            if s_num == 0 or s_num == 54:
                client.post(
                    f"/api/sessions/{sid}/messages",
                    json={"role": "user", "text": f"User1 secret note number {s_num}"},
                    headers=u1_hdr,
                )

        saved_sessions = client.get("/api/sessions", headers=u1_hdr).json()["sessions"]
        assert len(saved_sessions) == 55
        u1_analytics = client.get("/api/analytics/summary", headers=u1_hdr).json()
        assert u1_analytics["kpis"]["total_sessions"] == 55
        assert len(u1_analytics["sessions"]) == 55

        # Inspect User2's dedicated vault DB directly: zero User1 rows exist inside User2's vault or root tables
        v2 = sqlite3.connect(str(get_user_vault_path(user_ids[1])))
        assert v2.execute("SELECT COUNT(*) FROM sessions").fetchone()[0] == 0
        assert v2.execute("SELECT COUNT(*) FROM messages").fetchone()[0] == 0
        v2.close()

        root = get_connection()
        assert root.execute("SELECT COUNT(*) FROM sessions").fetchone()[0] == 0
        assert root.execute("SELECT COUNT(*) FROM messages").fetchone()[0] == 0
        root.close()


def test_last_session_ending_and_entire_chat_continuity_plus_legacy_migration(tmp_path: Path, monkeypatch) -> None:
    """Verify new sessions receive exact closing turns of the last session + cross-session recall + legacy DB migration."""
    db_file = _isolate_db_and_skip_heavy_models(tmp_path, monkeypatch, "continuity.db")

    # Seed legacy rows directly inside root DB BEFORE calling init_db() again to verify zero-loss migration
    root = sqlite3.connect(str(db_file))
    root.execute(
        "INSERT INTO users (id, username, display_name, companion_name, voice_id, password_hash, created_at, last_login) "
        "VALUES ('usr_legacy1', 'legacy_user', 'Legacy', 'Arogya', 'en_female', '', '2026-01-01T00:00:00', '2026-01-01T00:00:00')"
    )
    root.execute(
        "INSERT INTO sessions (session_id, user_id, title, overall_wellness, dominant_emotion, summary, created_at, last_active) "
        "VALUES ('sess_legacy_old', 'usr_legacy1', 'Family Trip', 82.0, 'Happy', 'Visited Ooty', '2026-01-01T09:00:00', '2026-01-01T09:10:00')"
    )
    root.execute(
        "INSERT INTO messages (session_id, user_id, role, text, created_at) "
        "VALUES ('sess_legacy_old', 'usr_legacy1', 'user', 'My sister Meera plays badminton in Coimbatore every Sunday.', '2026-01-01T09:05:00')"
    )
    root.commit()
    root.close()

    init_db()
    assert get_user_vault_path("usr_legacy1").is_file()
    assert len(list_user_sessions("usr_legacy1")) == 1

    # Add a newer session ending with a specific bedtime farewell, then start Session C
    create_chat_session("usr_legacy1", title="Night Revision", session_id="sess_night_1")
    save_chat_message("usr_legacy1", "sess_night_1", "user", "Heading to sleep now, tomorrow is my DBMS viva at 9 AM.")
    save_chat_message("usr_legacy1", "sess_night_1", "assistant", "Get good rest, you are going to crush that DBMS viva tomorrow.")

    ctx = get_clinical_memory_summary(
        "usr_legacy1",
        current_session_id="sess_morning_new",
        query_text="Hey morning, also remember Meera in Coimbatore?",
    )
    assert "Where your last chat ('Night Revision') ended" in ctx
    assert "DBMS viva at 9 AM" in ctx
    assert "Meera" in ctx and "Coimbatore" in ctx


def test_login_slider_orientation_and_sw_cache_bump() -> None:
    """Ensure /login keeps #loginPanel uncovered by default (overlay on right) and Service Worker cache bumped."""
    css = (ROOT / "static" / "css" / "login.css").read_text(encoding="utf-8")
    html = (ROOT / "static" / "login.html").read_text(encoding="utf-8")
    sw = (ROOT / "static" / "sw.js").read_text(encoding="utf-8")

    # Dark overlay must default to right half (100%) to leave #loginPanel visible, and slide to 0 on .is-signup
    m_def = re.search(r"\.dark-overlay-slider\s*\{[^}]*transform:\s*translateX\(100%\)", css, flags=re.S)
    m_sig = re.search(r"\.sliding-card\.is-signup\s+\.dark-overlay-slider\s*\{[^}]*transform:\s*translateX\(0\)", css, flags=re.S)
    assert m_def, "Default .dark-overlay-slider must be at translateX(100%) so Login is uncovered!"
    assert m_sig, ".is-signup .dark-overlay-slider must slide to translateX(0)"
    assert "login.css?v=2." in html
    assert "arogya-offline-pwa-v1" not in sw
    assert "arogya-offline-pwa-v" in sw

    app_js = (ROOT / "static" / "js" / "app.js").read_text(encoding="utf-8")
    routes_voice = (ROOT / "app" / "api" / "routes_voice.py").read_text(encoding="utf-8")
    assert "lastSentPlaybackState = null;" in app_js
    assert "audioStillPlaying" in app_js
    assert "self.interrupt_armed = True" in routes_voice
    assert "max_tokens=135" in routes_voice


def test_signup_chat_logout_login_session_restore_and_delete_account(tmp_path: Path, monkeypatch) -> None:
    """Verify full lifecycle: signup -> save chat -> logout -> strict sign in restores chats -> delete frees slot."""
    _isolate_db_and_skip_heavy_models(tmp_path, monkeypatch, "lifecycle.db")

    with TestClient(app) as client:
        s1 = client.post("/api/auth/signup", json={"name": "Logesh", "password": "secret_pin"}).json()
        tok1 = s1["session_token"]
        uid1 = s1["user"]["id"]
        hdr1 = {"Authorization": f"Bearer {tok1}"}

        sid = client.post("/api/sessions", json={"title": "Saved Talk"}, headers=hdr1).json()["session"]["session_id"]
        client.post(f"/api/sessions/{sid}/messages", json={"role": "user", "text": "Testing logout and login persistence."}, headers=hdr1)
        client.post("/api/auth/logout", headers=hdr1)

        # Log back in with same name + password -> must restore exact user & saved chats (never mint duplicate)
        log_res = client.post("/api/auth/login", json={"name": "Logesh", "password": "secret_pin"})
        assert log_res.status_code == 200
        tok_back = log_res.json()["session_token"]
        assert log_res.json()["user"]["id"] == uid1

        hdr_back = {"Authorization": f"Bearer {tok_back}"}
        sessions = client.get("/api/sessions", headers=hdr_back).json()["sessions"]
        assert len(sessions) == 1
        assert sessions[0]["session_id"] == sid
        msgs = client.get(f"/api/sessions/{sid}/messages", headers=hdr_back).json()["messages"]
        assert msgs[0]["text"] == "Testing logout and login persistence."

        # Fill remaining 6 prototype slots (total 7) and verify 8th blocked
        for idx in range(2, 8):
            r = client.post("/api/auth/signup", json={"name": f"Friend{idx}", "password": "p"})
            assert r.status_code == 200
        assert client.post("/api/auth/signup", json={"name": "Extra8", "password": "p"}).status_code == 400

        # Wrong PIN rejected; valid PIN deletes account + vault and frees 1 prototype slot cleanly
        bad_del = client.post("/api/auth/profile/delete", json={"password": "wrong"}, headers=hdr_back)
        assert bad_del.status_code == 401
        ok_del = client.post("/api/auth/profile/delete", json={"password": "secret_pin"}, headers=hdr_back)
        assert ok_del.status_code == 200
        assert not get_user_vault_path(uid1).exists()

        # Now slot 7 is free again
        assert client.post("/api/auth/signup", json={"name": "Replacement", "password": "p"}).status_code == 200


def test_companion_rename_purges_stale_aliases_and_prevents_name_mixup(tmp_path: Path, monkeypatch) -> None:
    """Renaming companion from Bud to Loki must purge stale alias facts/vectors and lock User vs Companion names."""
    _isolate_db_and_skip_heavy_models(tmp_path, monkeypatch, "identity_lock.db")

    from app.companion.persona import (
        build_chat_messages,
        build_natural_chat_system_instruction,
        needs_reply_retry,
        polish_reply_against_history,
    )
    from app.db.sqlite_store import get_user_by_id, update_user_preferences
    from app.db.vector_memory import index_user_memory

    with TestClient(app) as client:
        s = client.post("/api/auth/signup", json={"name": "Maya", "password": "pin"}).json()
        uid = s["user"]["id"]
        create_chat_session(uid, title="Old Alias Chat", session_id="sess_old_alias")
        save_turn_evaluation(
            user_id=uid,
            session_id="sess_old_alias",
            conversation_title="Old Alias Chat",
            overall_wellness=80.0,
            dominant_state="Playful",
            evidence={},
            summary_snippet="User joked about nickname",
            profile_updates={
                "personal_facts": [
                    "name is Maya; do not call man/bro",
                    "likes filter coffee",
                    "calls assistant 'butt'",
                    "prefers 'bud' or 'me'",
                ]
            },
            user_text="I like filter coffee on rainy evenings.",
            assistant_text="Filter coffee beats everything on rainy days!",
        )
        # Seed a noisy raw alias vector entry as in reported screenshot
        index_user_memory(uid, "sess_old_alias", "turn", "I just named you buddy.")

        # Rename companion to Loki -> must purge stale companion alias facts & vector rows
        updated = update_user_preferences(uid, companion_name="Loki")
        assert updated["companion_name"] == "Loki"
        assert get_user_by_id(uid)["companion_name"] == "Loki"

        mem_ctx = get_clinical_memory_summary(uid, current_session_id="sess_new_ask", query_text="whats ur name?")
        assert "prefers 'bud'" not in mem_ctx.lower()
        assert "calls assistant" not in mem_ctx.lower()
        assert "buddy" not in mem_ctx.lower()
        assert "filter coffee" in mem_ctx.lower()

        sys_inst = build_natural_chat_system_instruction(companion_name="Loki")
        msgs = build_chat_messages(
            system_instruction=sys_inst,
            user_message="whats ur name?",
            user_display_name="Maya",
            history=[],
            clinical_context=mem_ctx,
            json_mode=False,
            companion_name="Loki",
        )
        assert "YOUR OWN NAME (who YOU are right now): Loki" in msgs[0]["content"]
        assert "THE USER'S NAME (the person talking TO you): Maya" in msgs[0]["content"]

        # Guard must reject & rewrite if LLM confuses User name ("Maya") or omits Companion name ("Loki")
        bad_llm = "My name's Maya. You can call me bud or me. What's up?"
        assert needs_reply_retry(bad_llm, user_text="whats ur name?", companion_name="Loki", user_display_name="Maya")
        fixed = polish_reply_against_history(bad_llm, user_text="whats ur name?", companion_name="Loki", user_display_name="Maya")
        assert "Loki" in fixed
        assert "My name's Maya" not in fixed and "bud" not in fixed.lower()

        # Verify generalization for ANY second user account & arbitrary custom companion names ("Jarvis" -> "Sam")
        s2 = client.post("/api/auth/signup", json={"name": "Arjun", "password": "pin2"}).json()
        uid2 = s2["user"]["id"]
        create_chat_session(uid2, title="Nicknames", session_id="sess_arjun_nick")
        save_turn_evaluation(
            user_id=uid2,
            session_id="sess_arjun_nick",
            conversation_title="Nicknames",
            overall_wellness=82.0,
            dominant_state="Calm",
            evidence={},
            summary_snippet="Chat about nickname",
            profile_updates={"personal_facts": ["plays tabla", "calls assistant 'Jarvis'"]},
            user_text="From now on I will call you Jarvis.",
            assistant_text="Cool, Jarvis works for me!",
        )
        index_user_memory(uid2, "sess_arjun_nick", "turn", "I will call you Jarvis.")
        update_user_preferences(uid2, companion_name="Sam")
        ctx2 = get_clinical_memory_summary(uid2, current_session_id="sess_arjun_2", query_text="what do i call u?")
        assert "jarvis" not in ctx2.lower()
        assert "plays tabla" in ctx2.lower()
        assert needs_reply_retry("My name is Arjun!", user_text="what do i call u?", companion_name="Sam", user_display_name="Arjun")
        fixed2 = polish_reply_against_history("I'm Jarvis!", user_text="what do i call u?", companion_name="Sam", user_display_name="Arjun")
        assert "Sam" in fixed2 and "Jarvis" not in fixed2


def test_words_plus_vocal_prosody_and_grounding_isolation(tmp_path: Path, monkeypatch) -> None:
    """Verify Words+Vocal scoring, 7-dim Insights Drawer, Grounding persistence, Memory CRUD & per-user isolation."""
    db_pc1 = tmp_path / "pc1_v2" / "arogya.db"
    db_pc2 = tmp_path / "pc2_v2" / "arogya.db"
    db_pc1.parent.mkdir(parents=True, exist_ok=True)
    db_pc2.parent.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr("app.db.sqlite_store.get_db_path", lambda: db_pc1)
    monkeypatch.setenv("AROGYA_SKIP_LLM_WARMUP", "1")
    monkeypatch.setenv("AROGYA_SKIP_STT_WARMUP", "1")
    monkeypatch.setenv("AROGYA_SKIP_TTS_WARMUP", "1")
    monkeypatch.setenv("AROGYA_SKIP_EMBED_WARMUP", "0")
    init_db()

    from app.companion.scoring import compute_turn_evaluation

    # 1. Calibrated positive mood > 85 (never flat 82)
    pos = compute_turn_evaluation({}, "Feeling super happy and proud today!", dominant_state="Happy", strengths=["Grateful outlook"])
    assert pos["overall_wellness"] >= 86.0

    # 2. Neutral words ("I'm fine") spoken with exhausted flat vocal prosody drops wellness & keeps Exhausted state
    exhausted_voice = compute_turn_evaluation(
        {},
        "I am okay just talking",
        dominant_state="Calm",
        acoustic_features={"is_valid_speech": True, "pitch_semitone_std": 0.85, "pause_ratio": 0.46, "bpm": 63, "rms_energy": 0.015},
        tone_emotion={"emotion": "exhausted", "tone_label": "Tired & Low Energy"},
    )
    assert exhausted_voice["effective_state"] == "Exhausted"
    assert exhausted_voice["vocal_adjustment"] == -6.0
    assert exhausted_voice["overall_wellness"] < 72.0

    # 3. Deterministic verbatim fallback catches clear stress/sleep cues even if LLM output raw_ev is empty
    fb = compute_turn_evaluation({}, "Feeling exhausted and couldn't sleep well last night", dominant_state="Calm")
    assert fb["evidence"]["fatigue_exhaustion"]["score"] >= 1
    assert fb["evidence"]["sleep_restlessness"]["score"] >= 1
    assert fb["overall_wellness"] < 78.0

    # 4. End-to-end per-user isolation across Grounding, 7-dim Insights, Memory Edit/Delete, Schema v2 & Backup
    with TestClient(app) as client:
        u1 = client.post("/api/auth/signup", json={"name": "Maya", "password": "pin1"}).json()
        u2 = client.post("/api/auth/signup", json={"name": "Arjun", "password": "pin2"}).json()
        m_id, m_hdr = u1["user"]["id"], {"Authorization": f"Bearer {u1['session_token']}"}
        a_hdr = {"Authorization": f"Bearer {u2['session_token']}"}

        sid = client.post("/api/sessions", json={"title": "Voice Wellness"}, headers=m_hdr).json()["session"]["session_id"]
        save_turn_evaluation(
            user_id=m_id,
            session_id=sid,
            conversation_title="Voice Wellness",
            overall_wellness=exhausted_voice["overall_wellness"],
            dominant_state=exhausted_voice["effective_state"],
            evidence=fb["evidence"],
            summary_snippet="Tired vocal delivery with poor sleep.",
            profile_updates={
                "new_stressor": "Final Viva",
                "personal_facts": ["Studies CSE in Trichy", "Drinks green tea"],
            },
            user_text="Feeling exhausted and couldn't sleep well",
            assistant_text="Get some proper rest tonight.",
            strengths=["Honest check-in"],
            acoustic_features={"is_valid_speech": True, "pitch_semitone_std": 0.85, "pause_ratio": 0.46, "bpm": 63},
            tone_emotion={"emotion": "exhausted", "tone_label": "Tired & Low Energy"},
            vocal_adjustment=-6.0,
            is_meaningful_turn=True,
        )

        # Log Grounding completion strictly for Maya
        g_res = client.post(
            "/api/grounding/complete",
            json={"mode": "478", "cycles_completed": 4, "duration_seconds": 76, "session_id": sid},
            headers=m_hdr,
        )
        assert g_res.status_code == 200
        assert g_res.json()["grounding_count"] == 1

        # Insights drawer returns all 7 dimensions + voice biomarkers + strengths
        ins = client.get(f"/api/insights/{sid}", headers=m_hdr).json()
        assert len(ins["dimensions"]) == 7
        assert ins["voice_biomarkers"]["semitone_std"] == 0.85
        assert ins["voice_biomarkers"]["pause_ratio"] == 0.46
        assert ins["voice_biomarkers"]["bpm"] == 63
        assert "Honest check-in" in ins["strengths"]

        # Delete outdated fact & update stressor safely inside Maya's vault
        assert client.post("/api/profile/memory/delete", json={"kind": "fact", "value": "Drinks green tea"}, headers=m_hdr).json()["changed"] is True
        assert client.patch("/api/profile/memory", json={"kind": "stressor", "value": "Final Viva", "new_value": "Placement Prep"}, headers=m_hdr).json()["changed"] is True

        m_sum = client.get("/api/analytics/summary", headers=m_hdr).json()
        assert m_sum["schema_version"] == 3
        assert m_sum["kpis"]["grounding_count"] == 1
        assert m_sum["kpis"]["average_voice_pause_ratio"] == 0.46
        assert "Placement Prep" in m_sum["profile"]["recurring_stressors"]
        assert "Drinks green tea" not in m_sum["profile"]["personal_facts"]

        # Arjun sees zero grounding or biomarker leakage from Maya
        a_sum = client.get("/api/analytics/summary", headers=a_hdr).json()
        assert a_sum["kpis"]["grounding_count"] == 0
        assert a_sum["kpis"]["average_voice_semitones"] is None

        # Export & import on PC2 preserves grounding_logs + vocal biomarkers cleanly
        bundle = client.post("/api/auth/backup/export", json={"passphrase": "key55"}, headers=m_hdr).content

    monkeypatch.setattr("app.db.sqlite_store.get_db_path", lambda: db_pc2)
    init_db()
    with TestClient(app) as client2:
        imp = client2.post("/api/auth/backup/import", files={"file": ("m.arogya", bundle, "application/octet-stream")}, data={"passphrase": "key55"})
        assert imp.status_code == 200
        tok2 = imp.json()["session_token"]
        restored = client2.get("/api/analytics/summary", headers={"Authorization": f"Bearer {tok2}"}).json()
        assert restored["kpis"]["grounding_count"] == 1
        assert restored["kpis"]["average_voice_pause_ratio"] == 0.46

    app_js = (ROOT / "static" / "js" / "app.js").read_text(encoding="utf-8")
    ana_js = (ROOT / "static" / "js" / "analytics.js").read_text(encoding="utf-8")
    assert "/api/grounding/complete" in app_js and "cycleTrackerText" in app_js
    assert "refreshInsightsUI(currentSessionId)" in app_js
    assert "/api/profile/memory/delete" in ana_js


def test_ui_declutter_hidden_ids_checkin_and_safe_voice_interruption(tmp_path: Path, monkeypatch):
    """Verify duplicate buttons/jargon/BPM removed, handles/IDs hidden, duplicate-name pill login works, check-ins isolate, and WS interrupts safely."""
    import app.main as main_mod
    from fastapi.testclient import TestClient
    from app.db.sqlite_store import init_db

    _isolate_db_and_skip_heavy_models(tmp_path, monkeypatch, "declutter_pc1.db")
    db_pc2 = tmp_path / "pc2.db"

    # 1. Static HTML / JS declutter & hidden-ID assertions
    idx_html = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
    ana_html = (ROOT / "static" / "analytics.html").read_text(encoding="utf-8")
    log_html = (ROOT / "static" / "login.html").read_text(encoding="utf-8")
    log_js = (ROOT / "static" / "js" / "login.js").read_text(encoding="utf-8")
    app_js = (ROOT / "static" / "js" / "app.js").read_text(encoding="utf-8")
    ana_js = (ROOT / "static" / "js" / "analytics.js").read_text(encoding="utf-8")

    for removed_id in ('id="sidebarAuthBtn"', 'id="sidebarVoiceSelectorBtn"', 'id="modalMinimizeBtn"', 'id="headerScorePill"'):
        assert removed_id not in idx_html

    for jargon in ("OFFLINE V1", "30 FPS", "Qwen3-4B", "Phase 4", "Phases 2–5", "BPM"):
        assert jargon not in idx_html
        assert jargon not in ana_html
        assert jargon not in log_html

    assert "BPM" not in ana_js
    assert "BPM`" not in app_js
    assert "@${p.username}" not in log_js
    assert "@${currentUser.username}" not in app_js
    assert "minAcceptedTurnId" in app_js
    assert "menuCheckinBtn" in idx_html and "/api/checkin" in app_js

    # 2. Duplicate display name pill login via user_id, Check-In isolation, Markdown export privacy, & WS interrupt recovery
    with TestClient(main_mod.app) as client:
        m1 = client.post("/api/auth/signup", json={"name": "Maya", "password": "p1"}).json()
        m2 = client.post("/api/auth/signup", json={"name": "Maya", "password": "p2"}).json()
        m1_hdr = {"Authorization": f"Bearer {m1['session_token']}"}
        m2_hdr = {"Authorization": f"Bearer {m2['session_token']}"}

        # Clicking pill #2 passes user_id silently alongside display_name="Maya" without showing handles in UI
        login_res = client.post(
            "/api/auth/login",
            json={"name": "Maya", "password": "p2", "user_id": m2["user"]["id"]},
        )
        assert login_res.status_code == 200
        assert login_res.json()["user"]["id"] == m2["user"]["id"]

        # Quick Mood Check-In isolated strictly to Maya #1
        ck_res = client.post(
            "/api/checkin",
            json={"mood_score": 4, "stress_score": 2, "note": "Good morning walk"},
            headers=m1_hdr,
        )
        assert ck_res.status_code == 200
        assert ck_res.json()["checkin_count"] == 1

        s1 = client.get("/api/analytics/summary", headers=m1_hdr).json()
        s2 = client.get("/api/analytics/summary", headers=m2_hdr).json()
        assert s1["kpis"]["checkin_count"] == 1
        assert s1["checkin_logs"][0]["note"] == "Good morning walk"
        assert s2["kpis"]["checkin_count"] == 0

        # Markdown export must NOT leak internal usr_ ID or raw BPM
        md_res = client.get("/api/analytics/export/download", headers=m1_hdr)
        assert md_res.status_code == 200
        assert m1["user"]["id"] not in md_res.text
        assert "BPM" not in md_res.text

        # Live Voice WebSocket interrupt & recovery state check
        with client.websocket_connect(f"/api/ws/voice?token={m1['session_token']}") as ws:
            ready = ws.receive_json()
            assert ready["type"] == "ready"
            ws.send_json({"type": "interrupt"})
            msg1 = ws.receive_json()
            msg2 = ws.receive_json()
            assert msg1["type"] == "interrupted"
            assert msg2 == {"type": "status", "state": "listening"}
            ws.send_json({"type": "ping"})
            assert ws.receive_json()["type"] == "pong"

        bundle = client.post("/api/auth/backup/export", json={"passphrase": "ck99"}, headers=m1_hdr).content

    monkeypatch.setattr("app.db.sqlite_store.get_db_path", lambda: db_pc2)
    init_db()
    with TestClient(main_mod.app) as client2:
        imp = client2.post("/api/auth/backup/import", files={"file": ("ck.arogya", bundle, "application/octet-stream")}, data={"passphrase": "ck99"})
        assert imp.status_code == 200
        tok2 = imp.json()["session_token"]
        s_restored = client2.get("/api/analytics/summary", headers={"Authorization": f"Bearer {tok2}"}).json()
        assert s_restored["kpis"]["checkin_count"] == 1
        assert s_restored["checkin_logs"][0]["note"] == "Good morning walk"
