"""Phase 4 Verification: Offline Svara-TTS v1 (Indian English), SNAC 24kHz, Streaming Audio & Barge-In."""

from __future__ import annotations

import base64
import io
import os
from pathlib import Path
import sys
import threading
import time
import wave

import numpy as np
import pytest
from fastapi.testclient import TestClient

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.companion.persona import (
    build_chat_messages,
    needs_reply_retry,
    polish_reply_against_history,
    strip_thinking_and_cliches,
)
from app.db.sqlite_store import (
    create_chat_session,
    get_clinical_memory_summary,
    init_db,
    save_chat_message,
    save_turn_evaluation,
)
from app.main import app
from app.stt.whisper_engine import decode_audio_bytes_to_float32_16k, local_stt
from app.tts.svara_engine import (
    AUDIO_TOKENS_START,
    _SNACFrameMapper,
    local_tts,
    pcm24k_to_wav_bytes,
)


def test_snac_mapper_and_wav_wrapper() -> None:
    mapper = _SNACFrameMapper(window_size=28)
    assert mapper.feed_token_id(128000) is None
    last_win = None
    for idx in range(28):
        tok = AUDIO_TOKENS_START + ((idx % 7) * 4096) + (idx + 10)
        last_win = mapper.feed_token_id(tok)
    assert last_win is not None and len(last_win) == 28

    pcm = (np.zeros(2400, dtype=np.int16)).tobytes()
    wav = pcm24k_to_wav_bytes(pcm, sample_rate=24000)
    with wave.open(io.BytesIO(wav), "rb") as wf:
        assert wf.getnchannels() == 1
        assert wf.getframerate() == 24000
        assert wf.getnframes() == 2400

    from app.companion.persona import normalize_text_for_indian_english_speech
    norm = normalize_text_for_indian_english_speech("C’mon, I'm gonna grab chai — don't stress.")
    assert "come on" in norm.lower()
    assert "i'm" in norm.lower()
    assert "gonna" in norm.lower()
    assert "don't" in norm.lower()
    assert "—" not in norm


def test_svara_tts_indian_english_synthesis_and_roundtrip_intelligibility() -> None:
    assert local_tts.is_model_present(), "Svara Q3_K_M GGUF + SNAC 24kHz must be bundled locally in models/."
    assert local_tts.warmup() is True
    assert local_stt.warmup() is True

    test_line = "Hey, slow down for a minute. How is your day actually going?"
    t0 = time.perf_counter()
    first_chunk_ms = None
    chunks = []
    for chunk in local_tts.stream_pcm24k(test_line, voice_id="en_female", emotion="warm"):
        if first_chunk_ms is None:
            first_chunk_ms = round((time.perf_counter() - t0) * 1000, 1)
        chunks.append(chunk)
    total_ms = round((time.perf_counter() - t0) * 1000, 1)

    pcm_all = b"".join(chunks)
    samples = np.frombuffer(pcm_all, dtype=np.int16).astype(np.float32) / 32768.0
    duration_sec = len(samples) / 24000.0
    rms = float(np.sqrt(np.mean(samples ** 2))) if len(samples) else 0.0

    print(
        f"\n[SVARA-TTS EN_FEMALE] TTFA={first_chunk_ms}ms | Total={total_ms}ms | "
        f"Duration={duration_sec:.2f}s | RMS={rms:.4f} | GPU_layers={local_tts.status()['n_gpu_layers']}"
    )
    assert len(chunks) >= 2
    assert duration_sec >= 1.2
    assert rms > 0.01

    # Round-trip Whisper intelligibility check on offline generated speech
    wav_bytes = pcm24k_to_wav_bytes(pcm_all, sample_rate=24000)
    audio_16k = decode_audio_bytes_to_float32_16k(wav_bytes)
    heard = local_stt.transcribe_float32(audio_16k).lower()
    print(f"[WHISPER ROUND-TRIP] Heard: {heard!r}")
    assert any(word in heard for word in ("minute", "day", "going", "slow"))

    # Test cancel_event barge-in stops generation early
    cancel_ev = threading.Event()
    stopped_chunks = []
    for idx, ch in enumerate(local_tts.stream_pcm24k("Take a deep breath and tell me everything.", cancel_event=cancel_ev)):
        stopped_chunks.append(ch)
        if idx >= 1:
            cancel_ev.set()
    assert len(stopped_chunks) <= 4


def test_phase4_tts_endpoints_and_websocket_audio_streaming(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr("app.db.sqlite_store.get_db_path", lambda: tmp_path / "phase4_tts.db")
    monkeypatch.delenv("AROGYA_SKIP_LLM_WARMUP", raising=False)
    monkeypatch.delenv("AROGYA_SKIP_STT_WARMUP", raising=False)
    monkeypatch.delenv("AROGYA_SKIP_TTS_WARMUP", raising=False)
    init_db()

    with TestClient(app) as client:
        health = client.get("/api/health").json()
        assert health["llm"]["loaded"] is True
        assert health["stt"]["loaded"] is True
        assert health["tts"]["loaded"] is True

        # Create session & test REST WAV synthesis
        sres = client.post("/api/sessions", json={"title": "Voice Test"}).json()
        sid = sres["session"]["session_id"]

        r_wav = client.post(
            "/api/tts/synthesize",
            json={"text": "Everything looks calm right now.", "voice_id": "en_male", "emotion": "calm"},
        )
        assert r_wav.status_code == 200
        assert r_wav.headers["content-type"].startswith("audio/wav")
        assert r_wav.content[:4] == b"RIFF"
        assert len(r_wav.content) > 12000

        # Test streaming PCM endpoint
        r_stream = client.post("/api/tts/stream", json={"text": "Take it easy, buddy.", "voice_id": "en_female"})
        assert r_stream.status_code == 200
        assert len(r_stream.content) >= 8192

        # Test WebSocket live voice turn streams audio_chunk frames
        sample_wav = Path(r"C:\chatbot\can_delete\voice_samples\test_female1_clean_english.wav").read_bytes()
        speech_16k = decode_audio_bytes_to_float32_16k(sample_wav)[:48000]  # first 3s
        pcm_speech = (np.clip(speech_16k, -1.0, 1.0) * 32767.0).astype(np.int16).tobytes()
        silence = np.zeros(16000, dtype=np.int16).tobytes()

        with client.websocket_connect(f"/api/ws/voice?session_id={sid}") as ws:
            ready = ws.receive_json()
            assert ready["type"] == "ready"
            for i in range(0, len(pcm_speech), 1024):
                ws.send_bytes(pcm_speech[i : i + 1024])
            for i in range(0, len(silence), 1024):
                ws.send_bytes(silence[i : i + 1024])

            events = []
            audio_bytes_total = 0
            for _ in range(400):
                ev = ws.receive_json()
                events.append(ev)
                if ev["type"] == "audio_chunk":
                    audio_bytes_total += len(base64.b64decode(ev["pcm16_b64"]))
                if ev["type"] == "turn_complete":
                    break

            ev_types = {e["type"] for e in events}
            print(f"\n[WS PHASE 4] Events={ev_types} | AudioBytes={audio_bytes_total}")
            assert "transcript" in ev_types
            assert "audio_chunk" in ev_types
            assert "turn_complete" in ev_types
            assert audio_bytes_total > 16000

            # Verify barge-in interruption emits "interrupted" even after server queued audio completed
            active_speech = pcm_speech[16000:48000] if len(pcm_speech) >= 48000 else pcm_speech
            for i in range(0, len(active_speech), 1024):
                ws.send_bytes(active_speech[i : i + 1024])
            barge_events = [ws.receive_json() for _ in range(2)]
            assert any(ev.get("type") == "interrupted" for ev in barge_events)


def test_user_id_hidden_and_natural_full_sentence_chat(tmp_path: Path, monkeypatch) -> None:
    app_js = (ROOT_DIR / "static" / "js" / "app.js").read_text(encoding="utf-8")
    login_js = (ROOT_DIR / "static" / "js" / "login.js").read_text(encoding="utf-8")
    login_html = (ROOT_DIR / "static" / "login.html").read_text(encoding="utf-8")
    assert "ID: ${currentUser.id}" not in app_js
    assert "nameInput.value = p.id" not in login_js
    assert "usr_..." not in login_html

    monkeypatch.setattr("app.db.sqlite_store.get_db_path", lambda: tmp_path / "natural_chat.db")
    monkeypatch.delenv("AROGYA_SKIP_LLM_WARMUP", raising=False)
    monkeypatch.delenv("AROGYA_SKIP_STT_WARMUP", raising=False)
    monkeypatch.delenv("AROGYA_SKIP_TTS_WARMUP", raising=False)
    init_db()

    with TestClient(app) as client:
        s = client.post("/api/auth/signup", json={"name": "Logesh", "password": "pin"}).json()
        tok = s["session_token"]
        headers = {"Authorization": f"Bearer {tok}"}
        sid = client.post("/api/sessions", json={"title": "Hangout"}, headers=headers).json()["session"]["session_id"]

        # Seed personal life facts in session 1 and verify recall + non-repetitive chat in session 2
        seed = client.post(
            "/api/chat/text",
            json={"session_id": sid, "text": "I work as an Android developer in Bangalore and love filter coffee on rainy evenings."},
            headers=headers,
        )
        assert seed.status_code == 200

        sid2 = client.post("/api/sessions", json={"title": "Next Chat"}, headers=headers).json()["session"]["session_id"]
        for msg in ["nothing bro , just want to speak with u", "u start a conversation", "what do you remember about me?"]:
            r = client.post("/api/chat/text", json={"session_id": sid2, "text": msg}, headers=headers)
            assert r.status_code == 200
            reply = r.json()["reply_text"]
            assert len(reply.split()) >= 8
            assert "logesh" not in reply.lower()
            assert "what's on your mind" not in reply.lower()
            # Consecutive TTS synthesis must succeed reliably without deadlock
            tts_res = client.post("/api/tts/stream", json={"text": reply, "voice_id": "en_female"}, headers=headers)
            assert tts_res.status_code == 200
            assert len(tts_res.content) > 8192

        recall_reply = r.json()["reply_text"].lower()
        assert any(k in recall_reply for k in ("android", "bangalore", "coffee"))

        # Verify identity correction ("im maya , not man") & direct conversation starter do not repeat "Man," or hollow loops
        for check_msg in ["im maya , not man", "answer this first"]:
            rc = client.post("/api/chat/text", json={"session_id": sid2, "text": check_msg}, headers=headers)
            assert rc.status_code == 200
            rep = rc.json()["reply_text"]
            low_rep = rep.lower()
            assert not low_rep.startswith(("man,", "man ", "bro,", "bro "))
            assert "i'm here for you. let's talk" not in low_rep
            assert "youlet" not in low_rep


def test_persona_punctuation_and_identity_guard() -> None:
    # Ensure stripped banned clichés preserve sentence spacing instead of gluing words like "youLet's"
    cleaned = strip_thinking_and_cliches("I'm here for you, what's on your mind? Let's talk.")
    assert "youLet" not in cleaned
    assert cleaned == "I'm here for you. Let's talk."

    # CamelCase brand words remain untouched
    brands = strip_thinking_and_cliches("Check YouTube or WhatsApp on your iPhone later.")
    assert "YouTube" in brands and "WhatsApp" in brands and "iPhone" in brands

    # Identity correction strips leading/inline "Man" and replaces empty cliché loops cleanly
    fixed = polish_reply_against_history(
        "Man, I'm here for you. Let's talk.",
        user_text="im maya , not man",
        history=[{"role": "assistant", "text": "Man, let's chill."}],
    )
    assert not fixed.lower().startswith("man")
    assert "drop" in fixed.lower() or "holding up" in fixed.lower()

    # Never leave dangling preposition from "talk about what's on your mind"
    dangling = strip_thinking_and_cliches("Let's chill and talk about what's on your mind.")
    assert "talk about." not in dangling.lower()
    assert "how things are going" in dangling.lower()

    # Hollow loops and repeats must trigger needs_reply_retry
    assert needs_reply_retry("You’re being real. Let’s chat. What’s up?", "im just literally vanished", [])
    assert needs_reply_retry("Ayoo? Let's chat.", "ayoo?", [])

    # Clinical filler phrases scrubbed cleanly
    non_clin = strip_thinking_and_cliches("This is a safe space. It's completely valid to feel that way. Take a slow breath.")
    assert "safe space" not in non_clin.lower()
    assert "valid to feel" not in non_clin.lower()
    assert "slow breath" not in non_clin.lower()


def test_full_system_verification_text_voice_memory_echo_and_ui(tmp_path: Path, monkeypatch) -> None:
    """Comprehensive system check: poisoned history resilience, vanishing empathy, WS voice text_turn, echo damping & DB facts."""
    monkeypatch.setattr("app.db.sqlite_store.get_db_path", lambda: tmp_path / "full_sys.db")
    monkeypatch.delenv("AROGYA_SKIP_LLM_WARMUP", raising=False)
    monkeypatch.delenv("AROGYA_SKIP_STT_WARMUP", raising=False)
    monkeypatch.delenv("AROGYA_SKIP_TTS_WARMUP", raising=False)
    init_db()

    app_js = (ROOT_DIR / "static" / "js" / "app.js").read_text(encoding="utf-8")
    index_html = (ROOT_DIR / "static" / "index.html").read_text(encoding="utf-8")
    analytics_html = (ROOT_DIR / "static" / "analytics.html").read_text(encoding="utf-8")
    assert "sendPlaybackState" in app_js and "text_turn" in app_js and "transcript_replace" in app_js
    assert "liveAnalyserSource" in app_js
    assert "jitterBufferedSec >= 2.0" in app_js and "playbackStopDebounceTimer" in app_js
    assert "Starting microphone..." in app_js
    assert "Phase 1 Ready" not in analytics_html
    assert "wire in Phases 2–4" not in index_html
    assert "Awaiting Reflection" not in index_html

    with TestClient(app) as client:
        s = client.post("/api/auth/signup", json={"name": "Maya", "password": "pin"}).json()
        uid = s["user"]["id"]
        tok = s["session_token"]
        headers = {"Authorization": f"Bearer {tok}"}
        sid = client.post("/api/sessions", json={"title": "Check"}, headers=headers).json()["session"]["session_id"]

        # Seed noisy/poisoned assistant history + noisy meta fact exactly like reported failure screenshots
        save_turn_evaluation(
            user_id=uid,
            session_id=sid,
            conversation_title="Hi There",
            overall_wellness=78.0,
            dominant_state="Calm",
            evidence={},
            summary_snippet="Noisy prior session",
            profile_updates={"key_context": "Starting a new conversation", "personal_facts": ["Starting a new conversation", "prefers green tea"]},
            user_text="im maya , not man",
            assistant_text="Man, I'm here for you. Let's talk.",
        )
        save_chat_message(uid, sid, "user", "bro")
        save_chat_message(uid, sid, "assistant", "You’re being real. Let’s chat. What’s up?")

        mem = get_clinical_memory_summary(uid, current_session_id=sid)
        assert "starting a new conversation" not in mem.lower()
        assert "prefers green tea" in mem.lower()

        # Verify build_chat_messages strips poisoned canned loops from few-shot history
        built = build_chat_messages("sys", "im just literally vanished", "Maya", [{"role": "assistant", "text": "You’re being real. Let’s chat. What’s up?"}], mem, json_mode=False)
        assert not any("you’re being real" in m["content"].lower() for m in built)

        # Emotional vulnerability inside poisoned session must NEVER return generic filler
        r_vanish = client.post("/api/chat/text", json={"session_id": sid, "text": "im just literally vanished"}, headers=headers)
        assert r_vanish.status_code == 200
        rep_vanish = r_vanish.json()["reply_text"]
        low_v = rep_vanish.lower()
        assert "you're being real" not in low_v and "you’re being real" not in low_v
        assert "let's chat. what's up" not in low_v
        assert not low_v.startswith(("man,", "bro,"))
        assert len(rep_vanish.split()) >= 12

        # Banter / ping / gibberish / casual boredom must not repeat canned loops or assume stress
        for probe in ["ayoo?", "dbhjh", "u start a conversation", "nothing much, just bored today"]:
            rp = client.post("/api/chat/text", json={"session_id": sid, "text": probe}, headers=headers)
            assert rp.status_code == 200
            rep = rp.json()["reply_text"]
            assert not needs_reply_retry(rep, probe, [])
            if "bored" in probe:
                for clin_word in ("safe space", "process your feelings", "valid to feel", "stressed", "therapy"):
                    assert clin_word not in rep.lower()

        # WebSocket Voice Gateway: self-echo damping + inline text_turn + voice memory fact saving
        sid_ws = create_chat_session(uid, title="Voice Test")["session_id"]
        with client.websocket_connect(f"/api/ws/voice?token={tok}&session_id={sid_ws}") as ws:
            ready = ws.receive_json()
            assert ready["type"] == "ready"

            # Simulated low-energy speaker bleed during active playback should NOT trigger spurious interrupt
            ws.send_json({"type": "playback_state", "playing": True})
            soft_noise = (np.random.default_rng(7).normal(0, 0.005, 4096).clip(-1, 1) * 32767).astype(np.int16).tobytes()
            for i in range(0, len(soft_noise), 1024):
                ws.send_bytes(soft_noise[i : i + 1024])
            ws.send_json({"type": "ping"})
            pong = ws.receive_json()
            assert pong["type"] == "pong"  # proves no premature "interrupted" emitted before pong!

            ws.send_json({"type": "playback_state", "playing": False})
            ws.send_json({"type": "text_turn", "text": "I work as a nurse in Chennai and feel tired today."})

            ws_events = []
            ws_audio = 0
            for _ in range(200):
                ev = ws.receive_json()
                ws_events.append(ev)
                if ev["type"] == "audio_chunk":
                    ws_audio += len(base64.b64decode(ev["pcm16_b64"]))
                if ev["type"] == "turn_complete":
                    break

            types = {e["type"] for e in ws_events}
            assert "transcript_chunk" in types
            assert "audio_chunk" in types and ws_audio > 8192
            assert "turn_complete" in types

        # Verify OfflineVoiceGatewaySession self-echo filter drops Arogya's own repeated words
        from app.api.routes_voice import OfflineVoiceGatewaySession
        dummy_ws_sess = OfflineVoiceGatewaySession(None)  # type: ignore[arg-type]
        dummy_ws_sess.last_assistant_spoken = "Hey bro, don't stress. Still here, just hanging out."
        dummy_ws_sess.last_assistant_at = time.monotonic()
        assert dummy_ws_sess._is_self_echo("Hey bro, don't stress.") is True
        assert dummy_ws_sess._is_self_echo("No, listen, I had a weird day at work.") is False

        # Confirm facts from voice text_turn persisted in clinical memory
        mem_after = get_clinical_memory_summary(uid)
        assert "nurse" in mem_after.lower() or "chennai" in mem_after.lower()
