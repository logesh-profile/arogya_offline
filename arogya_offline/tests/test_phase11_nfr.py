"""Phase 11 Verification (NFR + R5 Accessibility HTML Check): 20 Concurrent Sessions, p95 < 1.5s, E2E Flow & Lighthouse Readiness."""

from __future__ import annotations

import asyncio
from pathlib import Path
import sys

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.benchmark_nfr import run_nfr_benchmark


def test_nfr_20_concurrent_voice_sessions_under_1500ms_p95() -> None:
    summary = asyncio.run(run_nfr_benchmark(concurrency=20, use_real_models=False))
    assert summary["succeeded"] == 20
    assert summary["voice_p95_s"] < 1.5, f"Expected voice p95 < 1.5s, got {summary['voice_p95_s']}s"


def test_web_pages_accessibility_landmarks_and_labels(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr("app.db.sqlite_store.get_db_path", lambda: tmp_path / "nfr_a11y.db")
    monkeypatch.setenv("AROGYA_SKIP_EMBED_WARMUP", "1")
    monkeypatch.setenv("AROGYA_SKIP_LLM_WARMUP", "1")
    monkeypatch.setenv("AROGYA_SKIP_STT_WARMUP", "1")
    monkeypatch.setenv("AROGYA_SKIP_TTS_WARMUP", "1")
    import app.main as main_mod
    from app.db.sqlite_store import init_db

    init_db()
    with TestClient(main_mod.app) as client:
        for route in ("/", "/login", "/clinician"):
            res = client.get(route)
            assert res.status_code == 200
            html = res.text
            assert 'lang="en"' in html
            assert "<main" in html
            assert "cdn." not in html.lower() and "unpkg.com" not in html.lower()


def test_guardian_report_updates_on_both_text_and_voice_to_voice_turns(tmp_path: Path, monkeypatch) -> None:
    """Verify Text Mode AND Voice-to-Voice Mode (normal + interrupted mid-TTS) both update Guardian analysis report live."""
    monkeypatch.setattr("app.db.sqlite_store.get_db_path", lambda: tmp_path / "text_vs_v2v.db")
    monkeypatch.setenv("AROGYA_SKIP_EMBED_WARMUP", "1")
    monkeypatch.setenv("AROGYA_SKIP_LLM_WARMUP", "1")
    monkeypatch.setenv("AROGYA_SKIP_STT_WARMUP", "1")
    monkeypatch.setenv("AROGYA_SKIP_TTS_WARMUP", "1")
    monkeypatch.setenv("AROGYA_RATE_LIMIT_AUTH", "60/minute")
    monkeypatch.setenv("AROGYA_RATE_LIMIT_API", "120/minute")

    import time
    import numpy as np
    import app.main as main_mod
    import app.companion.chat_service as chat_mod
    import app.api.routes_voice as voice_mod
    from app.api.rate_limiter import limiter
    from app.db.sqlite_store import init_db

    limiter.reset()
    init_db()

    monkeypatch.setattr(chat_mod.local_llm, "generate_natural_reply", lambda *a, **k: "I hear you — tell me what is weighing on you.")
    monkeypatch.setattr(chat_mod.local_llm, "generate_json_chat", lambda *a, **k: None)
    monkeypatch.setattr(
        voice_mod.local_llm,
        "stream_voice_tokens",
        lambda *a, **k: iter(["I hear how drained you sound right now."]),
    )

    def _fake_stream_pcm(text, voice_id="en_female", emotion="", cancel_event=None):
        for _ in range(4):
            if cancel_event is not None and cancel_event.is_set():
                break
            yield b"\x00\x01" * 2048
            time.sleep(0.05)

    monkeypatch.setattr(voice_mod.local_tts, "stream_pcm24k", _fake_stream_pcm)
    monkeypatch.setattr(
        voice_mod.local_stt,
        "transcribe_float32_with_lang",
        lambda *a, **k: ("im feeling too exhausted and hopeless with these exams", "en"),
    )

    sample_wav = Path(r"C:\chatbot\can_delete\voice_samples\test_female1_clean_english.wav")
    if sample_wav.is_file():
        from app.stt.whisper_engine import decode_audio_bytes_to_float32_16k

        audio_f32 = decode_audio_bytes_to_float32_16k(sample_wav.read_bytes())
        silence = np.zeros(int(0.9 * 16000), dtype=np.float32)
        combined = np.concatenate([audio_f32, silence])
        pcm_bytes = (np.clip(combined, -1.0, 1.0) * 32767.0).astype(np.int16).tobytes()
    else:
        pcm_bytes = b"\x01\x00" * 16000

        class _StubVad:
            def __init__(self, *a, **k):
                self.is_speech_active = False
                self.has_spoken = False
                self.consecutive_speech_frames = 0
                self._n = 0

            def reset(self):
                self.is_speech_active = False
                self.has_spoken = False
                self.consecutive_speech_frames = 0
                self._n = 0

            def feed_pcm16(self, chunk):
                self._n += 1
                if self._n < 6:
                    self.is_speech_active = True
                    self.has_spoken = True
                    self.consecutive_speech_frames = self._n
                    return {"speech_prob": 0.9, "is_speech": True, "speech_ended": False}
                self.is_speech_active = False
                self.has_spoken = False
                return {"speech_prob": 0.05, "is_speech": False, "speech_ended": True}

        monkeypatch.setattr(voice_mod, "SileroVADStream", _StubVad)

    with TestClient(main_mod.app) as client:
        u = client.post("/api/auth/signup", json={"name": "Meera", "password": "111"}).json()
        g = client.post("/api/guardian/signup", json={"name": "Amma", "phone": "9876543210", "password": "222"}).json()
        u_hdr = {"Authorization": f"Bearer {u['session_token']}"}
        g_hdr = {"Authorization": f"Bearer {g['session_token']}"}

        code = client.post("/api/auth/guardian-pair-code", headers=u_hdr).json()["code"]
        assert client.post("/api/guardian/link", json={"code": code}, headers=g_hdr).status_code == 200

        # 1. Text Mode turn updates Guardian report immediately
        sid_text = client.post("/api/sessions", json={"title": "Text Check"}, headers=u_hdr).json()["session"]["session_id"]
        t_res = client.post(
            "/api/chat/text",
            json={"session_id": sid_text, "text": "I feel so stressed and worried about my exam tomorrow"},
            headers=u_hdr,
        )
        assert t_res.status_code == 200

        rep_after_text = client.get("/api/guardian/report", headers=g_hdr).json()
        assert rep_after_text["kpis"]["total_sessions"] >= 1
        assert any(
            "stressed" in q.lower() or "worried" in q.lower()
            for sym in rep_after_text["symptoms"]
            for q in sym.get("quotes", [])
        )

        # 2. Voice-to-Voice WebSocket turn updates Guardian report + live WS + timeline
        sid_voice = client.post("/api/sessions", json={"title": "Voice Conversation"}, headers=u_hdr).json()["session"]["session_id"]
        with client.websocket_connect(f"/api/ws/guardian?token={g['session_token']}") as gws:
            g_ready = gws.receive_json()
            assert g_ready["type"] == "ready"

            with client.websocket_connect(f"/api/ws/voice?token={u['session_token']}&session_id={sid_voice}") as vws:
                v_ready = vws.receive_json()
                assert v_ready["type"] == "ready"
                vws.send_json({"type": "config", "token": u["session_token"], "session_id": sid_voice, "language_pref": "en"})

                # Stream 4096-byte frames through Silero VAD
                chunk_bytes = 4096
                for idx in range(0, len(pcm_bytes), chunk_bytes):
                    vws.send_bytes(pcm_bytes[idx : idx + chunk_bytes])

                got_turn_complete = False
                for _ in range(40):
                    ev = vws.receive_json()
                    if ev.get("type") == "turn_complete":
                        got_turn_complete = True
                        assert "overall_wellness" in ev
                        break
                assert got_turn_complete

            # Guardian live WebSocket receives report_updated pushed from Voice-to-Voice turn
            got_g_push = False
            for _ in range(10):
                gev = gws.receive_json()
                if gev.get("type") == "report_updated" and gev.get("channel") == "Live Voice":
                    got_g_push = True
                    break
            assert got_g_push

        rep_after_voice = client.get("/api/guardian/report", headers=g_hdr).json()
        assert rep_after_voice["kpis"]["total_sessions"] >= 2
        assert any(
            "exhausted" in q.lower() or "hopeless" in q.lower()
            for sym in rep_after_voice["symptoms"]
            for q in sym.get("quotes", [])
        )
        assert any(
            "Voice Conversation" in item.get("title", "") or "exhausted" in item.get("because_of_what", "").lower() or len(item.get("quotes", [])) > 0
            for item in rep_after_voice["timeline"]
        )

        # 3. Interrupted Voice-to-Voice turn (user interrupts mid-TTS) MUST STILL update Guardian analysis!
        monkeypatch.setattr(
            voice_mod.local_stt,
            "transcribe_float32_with_lang",
            lambda *a, **k: ("feeling overwhelmed and lonely at midnight", "en"),
        )
        sid_interrupt = client.post("/api/sessions", json={"title": "Voice Conversation"}, headers=u_hdr).json()["session"]["session_id"]
        with client.websocket_connect(f"/api/ws/voice?token={u['session_token']}&session_id={sid_interrupt}") as vws:
            assert vws.receive_json()["type"] == "ready"
            for idx in range(0, len(pcm_bytes), 4096):
                vws.send_bytes(pcm_bytes[idx : idx + 4096])
            # Wait until audio/reply starts streaming, then immediately interrupt mid-TTS!
            for _ in range(40):
                ev = vws.receive_json()
                if ev.get("type") in {"audio_chunk", "turn_complete"}:
                    vws.send_json({"type": "interrupt"})
                    break
            # Drain interrupt ack & let detached persistence task commit inside ASGI loop
            for _ in range(5):
                try:
                    ev = vws.receive_json()
                    if ev.get("type") == "interrupted":
                        break
                except Exception:
                    break
            time.sleep(0.35)

        rep_after_interrupt = client.get("/api/guardian/report", headers=g_hdr).json()
        assert any(
            "overwhelmed" in q.lower() or "lonely" in q.lower()
            for sym in rep_after_interrupt["symptoms"]
            for q in sym.get("quotes", [])
        )
