"""Phase 3 Verification Suite: Peer/Family Vibe Persona, CPU Silero VAD v6, Whisper-Small INT8, DSP & WebSocket Stream."""

from __future__ import annotations

import io
from pathlib import Path
import sys
import time
import wave

from fastapi.testclient import TestClient
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.companion.acoustics import classify_voice_emotion, extract_acoustic_features
from app.companion.persona import resolve_vibe_directive, strip_thinking_and_cliches
from app.db.sqlite_store import init_db
from app.main import app
from app.stt.vad import SileroVADStream
from app.stt.whisper_engine import decode_audio_bytes_to_float32_16k, local_stt

ENGLISH_SAMPLE_WAV = Path(r"C:\chatbot\can_delete\voice_samples\test_female1_clean_english.wav")


def _load_sample_16k_pcm_with_silence() -> bytes:
    """Load real English sample WAV, resample to 16 kHz PCM16, and append 0.9s silence."""
    raw = ENGLISH_SAMPLE_WAV.read_bytes()
    audio_f32 = decode_audio_bytes_to_float32_16k(raw)
    silence = np.zeros(int(0.9 * 16000), dtype=np.float32)
    combined = np.concatenate([audio_f32, silence])
    pcm16 = (np.clip(combined, -1.0, 1.0) * 32767.0).astype(np.int16)
    return pcm16.tobytes()


def test_friend_vibe_and_cliche_removal() -> None:
    peer = resolve_vibe_directive("Bro honestly college viva is making me stress out", "auto")
    assert "own age" in peer
    fam = resolve_vibe_directive("After retirement I feel lonely when grandchildren visit rarely", "auto")
    assert "respectful" in fam

    cleaned = strip_thinking_and_cliches(
        "<think>hmm</think> I hear you, you're not alone in this. Let's tackle this step by step."
    )
    assert "not alone" not in cleaned.lower()
    assert "step by step" not in cleaned.lower()
    assert "i hear you" not in cleaned.lower()


def test_silero_vad_v6_real_speech_and_silence() -> None:
    assert ENGLISH_SAMPLE_WAV.is_file(), f"Missing sample wav: {ENGLISH_SAMPLE_WAV}"
    pcm_with_silence = _load_sample_16k_pcm_with_silence()

    vad = SileroVADStream(silence_ms=600)
    saw_speech = False
    saw_end = False
    chunk_bytes = 2048
    for i in range(0, len(pcm_with_silence), chunk_bytes):
        res = vad.feed_pcm16(pcm_with_silence[i : i + chunk_bytes])
        if res["is_speech"]:
            saw_speech = True
        if res["speech_ended"]:
            saw_end = True
            break

    assert saw_speech is True, "Silero VAD v6 did not trigger speech on real voice sample"
    assert saw_end is True, "Silero VAD v6 did not trigger speech_ended after 0.9s silence"


def test_offline_whisper_small_int8_and_dsp() -> None:
    assert local_stt.is_bundled_locally(), "whisper-small should be bundled in models/whisper-small"
    local_stt.warmup()

    raw_bytes = ENGLISH_SAMPLE_WAV.read_bytes()
    audio_f32 = decode_audio_bytes_to_float32_16k(raw_bytes)

    acoustics = extract_acoustic_features(audio_f32, 16000)
    assert acoustics["is_valid_speech"] is True
    assert acoustics["duration"] > 1.0
    assert 60 <= acoustics["bpm"] <= 100
    tone = classify_voice_emotion(acoustics, "feeling calm")
    assert "tone_label" in tone

    t0 = time.perf_counter()
    transcript = local_stt.transcribe_float32(audio_f32)
    stt_ms = (time.perf_counter() - t0) * 1000
    print(f"\n[CPU WHISPER-SMALL INT8] {stt_ms:.1f}ms -> '{transcript}'")
    assert len(transcript.strip()) > 10


def test_voice_upload_and_websocket_full_turn(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr("app.db.sqlite_store.get_db_path", lambda: tmp_path / "phase3_voice.db")
    monkeypatch.delenv("AROGYA_SKIP_LLM_WARMUP", raising=False)
    monkeypatch.delenv("AROGYA_SKIP_STT_WARMUP", raising=False)
    init_db()

    with TestClient(app) as client:
        health = client.get("/api/health").json()
        assert health["llm"]["loaded"] is True
        assert health["llm"]["gpu_offload_active"] is True
        assert health["stt"]["loaded"] is True
        assert health["stt"]["device"] in ("auto", "cuda", "cpu")

        signup = client.post("/api/auth/signup", json={"name": "Kiran", "password": "pin99"}).json()
        tok = signup["session_token"]

        # Update vibe preference to peer_buddy
        pref = client.patch(
            "/api/auth/preferences",
            json={"companion_name": "Buddy", "companion_vibe": "peer_buddy"},
            headers={"Authorization": f"Bearer {tok}"},
        )
        assert pref.status_code == 200
        assert pref.json()["user"]["companion_vibe"] == "peer_buddy"

        sid = client.post(
            "/api/sessions",
            json={"title": "Voice Test"},
            headers={"Authorization": f"Bearer {tok}"},
        ).json()["session"]["session_id"]

        # 1. Test POST /api/chat/voice upload
        raw_wav = ENGLISH_SAMPLE_WAV.read_bytes()
        up_res = client.post(
            "/api/chat/voice",
            files={"file": ("sample.wav", raw_wav, "audio/wav")},
            data={"session_id": sid},
            headers={"Authorization": f"Bearer {tok}"},
        )
        assert up_res.status_code == 200
        up_body = up_res.json()
        print(f"[VOICE UPLOAD] STT={up_body['stt_ms']}ms | User='{up_body['transcript']}' -> AI='{up_body['reply_text']}'")
        assert len(up_body["transcript"]) > 5
        assert len(up_body["reply_text"]) > 5

        # 2. Test Live WebSocket /api/ws/voice full PCM -> VAD -> STT -> Qwen3 Stream
        pcm_stream = _load_sample_16k_pcm_with_silence()
        with client.websocket_connect(f"/api/ws/voice?token={tok}&session_id={sid}") as ws:
            ready = ws.receive_json()
            assert ready["type"] == "ready"

            for i in range(0, len(pcm_stream), 4096):
                ws.send_bytes(pcm_stream[i : i + 4096])

            seen_types = set()
            chunks = []
            full_text = ""
            for _ in range(40):
                msg = ws.receive_json()
                seen_types.add(msg["type"])
                if msg["type"] == "transcript_chunk":
                    chunks.append(msg["text"])
                elif msg["type"] == "turn_complete":
                    full_text = msg["full_text"]
                    break

            print(f"[WS LIVE VOICE] Events={seen_types} | Streamed='{full_text}'")
            assert "transcript" in seen_types
            assert "telemetry" in seen_types
            assert "turn_complete" in seen_types
            assert len(full_text) > 5

        # Confirm both voice turns saved cleanly to Kiran's isolated session
        msgs = client.get(f"/api/sessions/{sid}/messages", headers={"Authorization": f"Bearer {tok}"}).json()["messages"]
        assert len(msgs) >= 4
