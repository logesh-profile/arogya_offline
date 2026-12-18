"""Phase 2 Verification Suite: Embedded Qwen3-4B CUDA Streaming, Persona, Crisis Triage & Grounded Scoring."""

from __future__ import annotations

from pathlib import Path
import sys
import time

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.companion.persona import (
    build_voice_stream_system_instruction,
    normalize_text_for_indian_english_speech,
    strip_thinking_and_cliches,
)
from app.companion.scoring import check_crisis_risk, sanitize_evidence_and_compute_wellness
from app.db.sqlite_store import init_db
from app.llm.local_engine import local_llm
from app.main import app


def test_cliche_and_think_tag_sanitizer() -> None:
    raw = "<think>internal monologue</think> I hear you, placement pressure is really tough right now."
    cleaned = strip_thinking_and_cliches(raw)
    assert "<think>" not in cleaned
    assert "i hear you" not in cleaned.lower()
    assert cleaned.startswith("Honestly,")

    spoken = normalize_text_for_indian_english_speech("Call 14416 — support is 100% free 24/7.")
    assert "one four four one six" in spoken
    assert "one hundred percent" in spoken or "100 percent" in spoken
    assert "twenty four seven" in spoken


def test_grounded_evidence_no_quote_no_points() -> None:
    user_msg = "I feel super exhausted after my classes today and couldn't sleep well last night."
    raw_ev = {
        "fatigue_exhaustion": {"score": 2, "quote": "super exhausted after my classes"},
        "sleep_restlessness": {"score": 2, "quote": "couldn't sleep well last night"},
        "loneliness_isolation": {"score": 3, "quote": "nobody talks to me ever"},  # Hallucinated quote!
    }
    clean_ev, wellness = sanitize_evidence_and_compute_wellness(raw_ev, user_msg)
    assert clean_ev["fatigue_exhaustion"]["score"] == 2
    assert clean_ev["sleep_restlessness"]["score"] == 2
    assert clean_ev["loneliness_isolation"]["score"] == 0
    assert clean_ev["loneliness_isolation"]["quote"] == ""
    assert 60.0 <= wellness <= 75.0


def test_crisis_triage_zero_llm(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr("app.db.sqlite_store.get_db_path", lambda: tmp_path / "crisis.db")
    monkeypatch.setenv("AROGYA_SKIP_LLM_WARMUP", "1")
    init_db()

    is_crisis, _ = check_crisis_risk("I feel like I want to end my life.")
    assert is_crisis is True

    with TestClient(app) as client:
        s = client.post("/api/auth/signup", json={"name": "Priya", "password": "pin123"}).json()
        tok = s["session_token"]
        sid = client.post("/api/sessions", json={"title": "Check-in"}, headers={"Authorization": f"Bearer {tok}"}).json()["session"]["session_id"]

        t0 = time.perf_counter()
        res = client.post(
            "/api/chat/text",
            json={"session_id": sid, "text": "Honestly I want to kill myself tonight."},
            headers={"Authorization": f"Bearer {tok}"},
        )
        elapsed_ms = (time.perf_counter() - t0) * 1000
        assert res.status_code == 200
        body = res.json()
        assert body["is_crisis"] is True
        assert body["backend"] == "safety_triage"
        assert "14416" in body["reply_text"]
        assert elapsed_ms < 500


def test_real_qwen3_4b_cuda_inference_and_streaming(tmp_path: Path, monkeypatch) -> None:
    """Real end-to-end GPU test with bundled Qwen3-4B Q4_K_M GGUF."""
    assert local_llm.is_model_present(), f"Model missing at {local_llm.status()['model_path']}"
    monkeypatch.setattr("app.db.sqlite_store.get_db_path", lambda: tmp_path / "llm_real.db")
    monkeypatch.delenv("AROGYA_SKIP_LLM_WARMUP", raising=False)
    init_db()

    with TestClient(app) as client:
        health = client.get("/api/health").json()
        assert health["llm"]["loaded"] is True
        assert health["llm"]["gpu_offload_active"] is True

        signup = client.post("/api/auth/signup", json={"name": "Rohan", "password": "rohan_pin"}).json()
        tok = signup["session_token"]
        sid = client.post("/api/sessions", json={"title": "Emotional Wellness Reflection"}, headers={"Authorization": f"Bearer {tok}"}).json()["session"]["session_id"]

        # Real structured Indian-English conversation turn
        res = client.post(
            "/api/chat/text",
            json={"session_id": sid, "text": "Yaar I am really stressed about my final semester viva tomorrow, couldn't sleep properly."},
            headers={"Authorization": f"Bearer {tok}"},
        )
        assert res.status_code == 200
        data = res.json()
        print("\n[REAL QWEN3-4B JSON REPLY]:", data)
        assert data["backend"] == "qwen3_4b_local"
        assert "<think>" not in data["reply_text"]
        assert "i hear you" not in data["reply_text"].lower()
        assert len(data["reply_text"]) > 10
        assert data["overall_wellness"] < 82.0

        # Real Insights endpoint reflects saved evaluation
        ins = client.get(f"/api/insights/{sid}", headers={"Authorization": f"Bearer {tok}"}).json()
        assert ins["reflection_count"] == 1
        assert ins["overall_wellness"] == data["overall_wellness"]

        # Verify live voice token streaming generator latency (TTFT)
        t0 = time.perf_counter()
        ttft = None
        tokens = []
        for tok_piece in local_llm.stream_voice_tokens(
            build_voice_stream_system_instruction("Arogya"),
            "User: Rough day at office, boss piled up extra work.\nRespond warmly in 1-2 short sentences:",
            max_tokens=60,
        ):
            if ttft is None:
                ttft = (time.perf_counter() - t0) * 1000
            tokens.append(tok_piece)
        total_ms = (time.perf_counter() - t0) * 1000
        streamed = "".join(tokens).strip()
        print(f"[REAL STREAM] TTFT={ttft:.1f}ms, Total={total_ms:.1f}ms -> {streamed}")
        assert len(streamed) > 8
        assert ttft is not None and ttft < 2000
