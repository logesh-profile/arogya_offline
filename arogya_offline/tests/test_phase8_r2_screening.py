"""Phase B (R2) Verification: Speech Rate Acoustics, Natural PHQ-9/GAD-7 Conversation Weaving & Scoring, Demo Conversations & 48-Sample Benchmark (>= 80%)."""

from __future__ import annotations

from pathlib import Path
import sys

from fastapi.testclient import TestClient
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import app.main as main_mod
from app.api.rate_limiter import limiter
from app.companion.acoustics import extract_acoustic_features
from app.companion.screening import get_next_natural_screening_hint
from app.db.sqlite_store import init_db
from scripts.evaluate_r2_screening import run_benchmark


def _make_syllable_speech_pcm(syllables_per_sec: float = 4.0, seconds: float = 2.0, amp: float = 0.25) -> np.ndarray:
    """Synthesize a clean AM-modulated voiced signal simulating syllable nuclei at syllables_per_sec."""
    sr = 16000
    t = np.linspace(0.0, seconds, int(sr * seconds), endpoint=False, dtype=np.float32)
    f0 = 160.0 + 18.0 * np.sin(2.0 * np.pi * 1.3 * t)
    carrier = np.sin(2.0 * np.pi * f0 * t)
    env = np.maximum(0.0, np.sin(np.pi * syllables_per_sec * t)) ** 2
    return (amp * carrier * env).astype(np.float32)


def test_acoustic_speech_rate_and_natural_phq_gad_probe() -> None:
    slow_audio = _make_syllable_speech_pcm(syllables_per_sec=2.0, seconds=2.0, amp=0.14)
    fast_audio = _make_syllable_speech_pcm(syllables_per_sec=5.0, seconds=2.0, amp=0.28)

    slow_feat = extract_acoustic_features(slow_audio, 16000, transcript="feeling really slow today")
    fast_feat = extract_acoustic_features(fast_audio, 16000, transcript="running around fast all morning nonstop")

    assert slow_feat["is_valid_speech"] is True and fast_feat["is_valid_speech"] is True
    assert slow_feat["speech_rate_sps"] > 0 and fast_feat["speech_rate_sps"] > slow_feat["speech_rate_sps"]
    assert slow_feat["pitch_semitone_std"] is not None

    # Natural PHQ-9/GAD-7 probe skips pure jokes/greetings and rotates unasked items
    assert get_next_natural_screening_hint(None, "haha nice", 0) == ""
    hint1 = get_next_natural_screening_hint(None, "Rough busy day at office today", 0)
    assert "NATURAL CHECK-IN WEAVE" in hint1 and "never clinical" in hint1.lower()


def test_r2_demo_low_vs_high_risk_conversations_and_guardian_isolation(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr("app.db.sqlite_store.get_db_path", lambda: tmp_path / "r2_demo.db")
    monkeypatch.setenv("AROGYA_SKIP_EMBED_WARMUP", "1")
    monkeypatch.setenv("AROGYA_SKIP_LLM_WARMUP", "1")
    monkeypatch.setenv("AROGYA_SKIP_STT_WARMUP", "1")
    monkeypatch.setenv("AROGYA_SKIP_TTS_WARMUP", "1")
    monkeypatch.setenv("AROGYA_RATE_LIMIT_AUTH", "40/minute")
    monkeypatch.setenv("AROGYA_RATE_LIMIT_API", "60/minute")
    limiter.reset()
    init_db()

    with TestClient(main_mod.app) as client:
        # Pair User 1 (Low-Risk Script) & User 2 (High-Risk Script) to separate Guardians
        g1 = client.post("/api/guardian/signup", json={"name": "Parent1", "password": "p1"}).json()["session_token"]
        u1 = client.post("/api/auth/signup", json={"name": "Karthik", "password": "u1"}).json()["session_token"]
        code1 = client.post("/api/auth/guardian-pair-code", headers={"Authorization": f"Bearer {u1}"}).json()["code"]
        client.post("/api/guardian/link", json={"code": code1}, headers={"Authorization": f"Bearer {g1}"})

        sid1 = client.post("/api/sessions", json={"title": "Low Risk"}, headers={"Authorization": f"Bearer {u1}"}).json()["session"]["session_id"]
        low_res = client.post(
            "/api/chat/text",
            json={"session_id": sid1, "text": "Feeling relaxed and happy after finishing my project cleanly"},
            headers={"Authorization": f"Bearer {u1}"},
        )
        assert low_res.status_code == 200
        # PHQ-9 / GAD-7 stays hidden from casual user chat reply
        assert "phq9_score" not in low_res.json()

        rep1 = client.get("/api/guardian/report", headers={"Authorization": f"Bearer {g1}"}).json()
        assert rep1["screening"]["risk_level"] == "low"
        assert rep1["screening"]["phq9_score"] == 0 and rep1["screening"]["gad7_score"] == 0
        assert len(rep1["screening"]["reasons"]) >= 1

        # High-Risk Scripted Multi-Turn Conversation accumulates PHQ-9 + GAD-7 items cleanly
        g2 = client.post("/api/guardian/signup", json={"name": "Parent2", "password": "p2"}).json()["session_token"]
        u2 = client.post("/api/auth/signup", json={"name": "Meera", "password": "u2"}).json()["session_token"]
        code2 = client.post("/api/auth/guardian-pair-code", headers={"Authorization": f"Bearer {u2}"}).json()["code"]
        client.post("/api/guardian/link", json={"code": code2}, headers={"Authorization": f"Bearer {g2}"})

        sid2 = client.post("/api/sessions", json={"title": "High Risk"}, headers={"Authorization": f"Bearer {u2}"}).json()["session"]["session_id"]
        for line in (
            "I haven't slept in days and zero energy to even get out of bed.",
            "Nothing feels fun anymore, I am deeply depressed and skipping all meals.",
            "Panicking non-stop, mind won't stop racing and feel like a total failure.",
        ):
            r = client.post("/api/chat/text", json={"session_id": sid2, "text": line}, headers={"Authorization": f"Bearer {u2}"})
            assert r.status_code == 200

        rep2 = client.get("/api/guardian/report", headers={"Authorization": f"Bearer {g2}"}).json()
        scr2 = rep2["screening"]
        assert scr2["risk_level"] == "high"
        assert scr2["phq9_score"] >= 12
        assert scr2["gad7_score"] >= 5
        assert len(scr2["reasons"]) >= 4
        assert any("PHQ-9" in reason for reason in scr2["reasons"])
        assert any("GAD-7" in reason for reason in scr2["reasons"])

        md = client.get("/api/guardian/report/download", headers={"Authorization": f"Bearer {g2}"})
        assert md.status_code == 200 and "PHQ-9" in md.text and "GAD-7" in md.text


def test_r2_48_sample_benchmark_exceeds_80_percent_accuracy() -> None:
    summary = run_benchmark()
    assert summary["total"] >= 40
    assert summary["accuracy_pct"] >= 80.0
    assert summary["missing_reasons"] == 0
