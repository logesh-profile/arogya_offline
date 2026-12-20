"""Phase 9 Verification (R5): Multilingual Telugu/Tamil/Hindi Support, Auto-Switch,
Preferences Persistence, Accessible Layout & Onboarding Assets.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

ROOT_DIR = Path(__file__).resolve().parents[1]


@pytest.fixture()
def r5_client(tmp_path, monkeypatch):
    monkeypatch.setenv("AROGYA_LAN_MODE", "0")
    monkeypatch.setenv("AROGYA_SKIP_EMBED_WARMUP", "1")
    monkeypatch.setenv("AROGYA_SKIP_LLM_WARMUP", "1")
    monkeypatch.setenv("AROGYA_SKIP_STT_WARMUP", "1")
    monkeypatch.setenv("AROGYA_SKIP_TTS_WARMUP", "1")
    import app.main as main_mod
    import app.companion.chat_service as chat_mod
    from app.api.rate_limiter import limiter
    from app.db.sqlite_store import init_db

    limiter.reset()
    monkeypatch.setattr("app.db.sqlite_store.get_db_path", lambda: tmp_path / "arogya_r5.db")
    init_db()

    def _fake_reply(msgs, max_tokens=135, temp=0.72, target_lang="en"):
        if target_lang == "ta":
            return "Sari da, naan ingayey irukken — sollunga."
        return "Hey, I hear you."

    with patch.object(chat_mod.local_llm, "generate_natural_reply", side_effect=_fake_reply):
        with TestClient(main_mod.app) as client:
            yield client, main_mod


def test_r5_language_detection_scripts_and_colloquial():
    from app.companion.multilingual import detect_turn_language, get_localized_crisis_reply

    assert detect_turn_language("I feel really tired after work today", "auto") == "en"
    assert detect_turn_language("నాకు చాలా అలసటగా ఉంది", "auto") == "te"
    assert detect_turn_language("chala stress ga undi bro naku", "auto") == "te"
    assert detect_turn_language("ரொம்ப மனசு கஷ்டமா இருக்கு", "auto") == "ta"
    assert detect_turn_language("romba tired ah iruku da machan", "auto") == "ta"
    assert detect_turn_language("आज बहुत थकान लग रही है", "auto") == "hi"
    assert detect_turn_language("bohot tension ho rahi hai yaar", "auto") == "hi"
    # Explicit preference lock overrides auto detection
    assert detect_turn_language("hello there", "te") == "te"

    for code in ("en", "te", "ta", "hi"):
        msg = get_localized_crisis_reply(code)
        assert "14416" in msg
        assert len(msg) > 25


def test_r5_language_preference_and_chat_routing(r5_client):
    client, _ = r5_client

    r_up = client.post("/api/auth/signup", json={"name": "R5 User", "password": "pw"})
    assert r_up.status_code == 200
    token = r_up.json()["session_token"]
    headers = {"Authorization": f"Bearer {token}"}

    # Update language preference to Telugu and verify persistence in /api/auth/me
    r_pref = client.patch("/api/auth/preferences", headers=headers, json={"language_pref": "te"})
    assert r_pref.status_code == 200
    assert r_pref.json()["user"]["language_pref"] == "te"

    r_me = client.get("/api/auth/me", headers=headers)
    assert r_me.status_code == 200
    assert r_me.json()["user"]["language_pref"] == "te"

    # Switch back to auto so English keeps Svara fast path and Tamil routes to device TTS
    r_auto = client.patch("/api/auth/preferences", headers=headers, json={"language_pref": "auto"})
    assert r_auto.status_code == 200

    sess = client.post("/api/sessions", headers=headers, json={"title": "R5 Check"}).json()
    sid = sess["session"]["session_id"]

    r_en = client.post(
        "/api/chat/text",
        headers=headers,
        json={"session_id": sid, "text": "Hey just checking in today", "language": "en"},
    )
    assert r_en.status_code == 200
    d_en = r_en.json()
    assert d_en["language"] == "en"
    assert d_en["tts_lang"] == "en-IN"
    assert d_en["tts_mode"] == "svara"

    r_ta = client.post(
        "/api/chat/text",
        headers=headers,
        json={"session_id": sid, "text": "ரொம்ப கஷ்டமா இருக்கு நண்பா", "language": "auto"},
    )
    assert r_ta.status_code == 200
    d_ta = r_ta.json()
    assert d_ta["language"] == "ta"
    assert d_ta["tts_lang"] == "ta-IN"
    assert d_ta["tts_mode"] == "device"


def test_r5_static_assets_onboarding_mobile_and_offline_compliance():
    index_html = (ROOT_DIR / "static" / "index.html").read_text(encoding="utf-8")
    i18n_js = (ROOT_DIR / "static" / "i18n.js").read_text(encoding="utf-8")
    style_css = (ROOT_DIR / "static" / "css" / "style.css").read_text(encoding="utf-8")
    login_css = (ROOT_DIR / "static" / "css" / "login.css").read_text(encoding="utf-8")

    # Zero external CDNs
    assert not re.search(r"https?://", i18n_js), "External URL found inside static/i18n.js"

    # Required UI controls: language switch, replayable onboarding, speak crisis helpline
    for marker in ("langSelectHeader", "languageModal", "onboardingModal", "menuOnboardingBtn", "speakCrisisBtn"):
        assert marker in index_html, f"Missing {marker} in static/index.html"

    # All 4 languages present in i18n dictionary
    for lang_key in ("en:", "te:", "ta:", "hi:"):
        assert lang_key in i18n_js

    # Responsive 360px rules present in both stylesheets
    assert "@media (max-width: 480px)" in style_css
    assert "@media (max-width: 480px)" in login_css


def test_r5_multilingual_token_budget_and_stt_noise_guard(monkeypatch):
    import numpy as np
    from app.llm.local_engine import _trim_messages_to_budget
    from app.stt.whisper_engine import local_stt
    import app.config as cfg_mod

    # 1. Long Indic conversation history must stay bounded inside Qwen3 n_ctx=2048 budget
    long_msgs = [{"role": "system", "content": "System instructions " * 100}]
    for i in range(12):
        long_msgs.append({"role": "user", "content": "எனக்கு ரொம்ப மனசு கஷ்டமா இருக்கு நண்பா " * 8})
        long_msgs.append({"role": "assistant", "content": "நான் உங்க கூட இருக்கேன் சொல்லுங்க " * 8})
    long_msgs.append({"role": "user", "content": "இப்போ கொஞ்சம் பரவாயில்லை"})

    trimmed = _trim_messages_to_budget(long_msgs, max_tokens_approx=1550)
    assert trimmed[0] == long_msgs[0]
    assert trimmed[-1] == long_msgs[-1]
    assert len(trimmed) < len(long_msgs)

    # 2. Local STT completes quickly across all languages without stalling on quiet/noisy frames
    from dataclasses import replace
    import app.stt.whisper_engine as stt_mod
    monkeypatch.setattr(stt_mod, "settings", replace(cfg_mod.settings, groq_api_key=""))
    local_stt.warmup()
    noise = (np.random.randn(16000 * 2).astype(np.float32) * 0.008)
    for lang in ("en", "hi", "ta", "te", "auto"):
        txt, dl = local_stt.transcribe_float32_with_lang(noise, lang)
        assert dl in {"en", "hi", "ta", "te"}
        assert isinstance(txt, str)

    # 3. Switching back to English drops prior Telugu/Tamil/Hindi turns so English output never echoes Indic script
    from app.companion.persona import build_chat_messages, build_natural_chat_system_instruction

    mixed_history = [
        {"role": "user", "text": "చెప్పేది అర్థం కాలేదు"},
        {"role": "assistant", "text": "సరే కాసేపు రెస్ట్ తీసుకో"},
        {"role": "user", "text": "Hey I am back to English"},
        {"role": "assistant", "text": "Glad you are back, how is your day going?"},
    ]
    en_msgs = build_chat_messages(
        build_natural_chat_system_instruction("Arogya"),
        "Let us talk in English now",
        "Maya",
        mixed_history,
        json_mode=False,
    )
    joined_mid = " ".join(m["content"] for m in en_msgs[1:-1])
    assert "సరే" not in joined_mid
    assert "Glad you are back" in joined_mid
    assert "LANGUAGE OVERRIDE" in en_msgs[0]["content"]

