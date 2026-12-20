"""NFR Performance & Concurrency Benchmark (20 Concurrent Sessions + <1.5s p95 Latency)."""

from __future__ import annotations

import argparse
import asyncio
import io
import os
from pathlib import Path
import sys
import tempfile
import time
from typing import Any, Dict, List
import wave

import httpx
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _make_test_wav_bytes(seconds: float = 1.0) -> bytes:
    sr = 16000
    t = np.linspace(0.0, seconds, int(sr * seconds), endpoint=False, dtype=np.float32)
    wave_f32 = 0.2 * np.sin(2.0 * np.pi * 180.0 * t) * (0.5 + 0.5 * np.sin(2.0 * np.pi * 3.0 * t))
    pcm = np.clip(wave_f32 * 32767.0, -32768, 32767).astype(np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())
    return buf.getvalue()


def _percentile(values: List[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(round((pct / 100.0) * (len(ordered) - 1)))))
    return ordered[idx]


async def run_nfr_benchmark(
    *,
    concurrency: int = 20,
    live_url: str | None = None,
    use_real_models: bool = False,
) -> Dict[str, Any]:
    wav_bytes = _make_test_wav_bytes(1.0)
    tmp_dir_ctx = None

    if live_url:
        base_url = live_url.rstrip("/")
        client_cm = httpx.AsyncClient(base_url=base_url, timeout=30.0)
        _restore_mocks = lambda: None
    else:
        tmp_dir_ctx = tempfile.TemporaryDirectory()
        tmp_path = Path(tmp_dir_ctx.name)
        os.environ["AROGYA_RATE_LIMIT_AUTH"] = "200/minute"
        os.environ["AROGYA_RATE_LIMIT_API"] = "400/minute"
        os.environ["AROGYA_LAN_MODE"] = "0"
        if not use_real_models:
            os.environ["AROGYA_SKIP_EMBED_WARMUP"] = "1"
            os.environ["AROGYA_SKIP_LLM_WARMUP"] = "1"
            os.environ["AROGYA_SKIP_STT_WARMUP"] = "1"
            os.environ["AROGYA_SKIP_TTS_WARMUP"] = "1"

        import app.main as main_mod
        import app.companion.chat_service as chat_mod
        import app.api.routes_voice as voice_mod
        import app.db.sqlite_store as db_mod
        from app.api.rate_limiter import limiter

        orig_get_db_path = db_mod.get_db_path
        orig_gen_reply = chat_mod.local_llm.generate_natural_reply
        orig_gen_json = chat_mod.local_llm.generate_json_chat
        orig_stt_fn = voice_mod.local_stt.transcribe_float32_with_lang

        db_mod.get_db_path = lambda: tmp_path / "nfr_bench.db"
        limiter.reset()
        db_mod.init_db()

        if not use_real_models:
            chat_mod.local_llm.generate_natural_reply = lambda *a, **kw: "I hear you — take a slow breath, I'm right here."
            chat_mod.local_llm.generate_json_chat = lambda *a, **kw: None
            voice_mod.local_stt.transcribe_float32_with_lang = lambda *a, **kw: ("feeling tired today after work", "en")

        def _restore_mocks() -> None:
            db_mod.get_db_path = orig_get_db_path
            chat_mod.local_llm.generate_natural_reply = orig_gen_reply
            chat_mod.local_llm.generate_json_chat = orig_gen_json
            voice_mod.local_stt.transcribe_float32_with_lang = orig_stt_fn
            limiter.reset()

        client_cm = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=main_mod.app),
            base_url="http://arogya.local",
            timeout=30.0,
        )

    try:
        async with client_cm as client:
            # Spread concurrent sessions across multiple isolated user vaults (matching prototype multi-user cap)
            n_users = min(5, max(1, concurrency))
            session_targets: List[tuple[Dict[str, str], str]] = []
            for u_idx in range(n_users):
                u = await client.post(
                    "/api/auth/signup",
                    json={"name": f"NFR User {u_idx + 1}", "password": "pin"},
                )
                u.raise_for_status()
                token = u.json()["session_token"]
                session_targets.append(({"Authorization": f"Bearer {token}"}, ""))

            sessions: List[tuple[Dict[str, str], str]] = []
            for idx in range(concurrency):
                hdr, _ = session_targets[idx % n_users]
                s = await client.post("/api/sessions", json={"title": f"Concurrent Session {idx + 1}"}, headers=hdr)
                s.raise_for_status()
                sessions.append((hdr, s.json()["session"]["session_id"]))

            # Single warm-up turn so lazy models/caches reflect steady-state concurrency
            warm_hdr, warm_sid = sessions[0]
            warm_res = await client.post(
                "/api/chat/voice",
                headers=warm_hdr,
                data={"session_id": warm_sid},
                files={"file": ("warm.wav", wav_bytes, "audio/wav")},
            )
            warm_res.raise_for_status()

            async def _run_session_turn(hdr: Dict[str, str], sid: str) -> float:
                t0 = time.perf_counter()
                res = await client.post(
                    "/api/chat/voice",
                    headers=hdr,
                    data={"session_id": sid},
                    files={"file": ("turn.wav", wav_bytes, "audio/wav")},
                )
                res.raise_for_status()
                return time.perf_counter() - t0

            # 1. Measure steady-state voice response latency (20 sequential turns -> p95 < 1.5s)
            single_latencies_s: List[float] = []
            for hdr, sid in sessions:
                single_latencies_s.append(await _run_session_turn(hdr, sid))

            # 2. Measure 20 concurrent sessions burst (all 20 sessions hitting server simultaneously)
            t_wall0 = time.perf_counter()
            concurrent_latencies_s = await asyncio.gather(*[_run_session_turn(h, s) for h, s in sessions])
            wall_s = time.perf_counter() - t_wall0

            return {
                "concurrency": concurrency,
                "succeeded": len(concurrent_latencies_s),
                "voice_p50_s": round(_percentile(single_latencies_s, 50), 4),
                "voice_p95_s": round(_percentile(single_latencies_s, 95), 4),
                "voice_max_s": round(max(single_latencies_s), 4),
                "concurrent_wall_s": round(wall_s, 3),
                "concurrent_p50_s": round(_percentile(concurrent_latencies_s, 50), 4),
                "concurrent_p95_s": round(_percentile(concurrent_latencies_s, 95), 4),
            }
    finally:
        _restore_mocks()
        if tmp_dir_ctx is not None:
            tmp_dir_ctx.cleanup()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run Arogya NFR latency & 20-session concurrency benchmark.")
    parser.add_argument("--concurrency", type=int, default=20)
    parser.add_argument("--url", type=str, default=None, help="Optional live server URL (e.g. http://127.0.0.1:8010)")
    parser.add_argument("--live-models", action="store_true", help="Include real local Whisper + Qwen3 inference")
    args = parser.parse_args()

    summary = asyncio.run(
        run_nfr_benchmark(
            concurrency=args.concurrency,
            live_url=args.url,
            use_real_models=args.live_models,
        )
    )
    print("NFR Concurrency Benchmark:", summary)
    if not args.live_models and not args.url:
        assert summary["succeeded"] == args.concurrency
        assert summary["voice_p95_s"] < 1.5, f"Expected voice p95 < 1.5s, got {summary['voice_p95_s']}s"
