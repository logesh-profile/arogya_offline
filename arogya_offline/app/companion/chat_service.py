"""Unified Offline Conversational Service (Crisis Triage + Qwen3-4B + Grounded Scoring)."""

from __future__ import annotations

import asyncio
import time
from typing import Any, Dict, Optional

from app.companion.multilingual import (
    TTS_LOCALE_MAP,
    build_colloquial_language_directive,
    detect_turn_language,
    get_colloquial_fallback,
    get_localized_crisis_reply,
)
from app.companion.persona import (
    build_chat_messages,
    build_natural_chat_system_instruction,
    build_smart_fallback_reply,
    build_telemetry_extraction_instruction,
    needs_reply_retry,
    polish_reply_against_history,
    resolve_vibe_directive,
    strip_thinking_and_cliches,
)
from app.companion.scoring import (
    CRISIS_REPLY,
    check_crisis_risk,
    compute_turn_evaluation,
)
from app.companion.screening import (
    evaluate_screening_turn,
    get_next_natural_screening_hint,
)
from app.db.sqlite_store import (
    create_chat_session,
    get_clinical_memory_summary,
    get_latest_session_screening,
    get_session_messages,
    get_user_by_id,
    save_chat_message,
    save_session_screening,
    save_turn_evaluation,
)
from app.llm.local_engine import local_llm
from app.realtime import publish_user_turn_sync


def _fallback_indian_english_reply(user_text: str) -> str:
    t = (user_text or "").lower()
    if any(w in t for w in ["worthless", "failure", "useless", "hate myself"]):
        return "Hey, stop right there—don't talk about yourself like that. Everyone hits a rough patch, and I'm right here in your corner."
    if any(w in t for w in ["stress", "overwhelmed", "tension", "panic", "anxious"]):
        return "Oof, sounds like too much piled up at once—don't try fixing everything tonight. Tell me what's actually bugging you most."
    if any(w in t for w in ["tired", "exhausted", "sleep", "drained"]):
        return "Sounds like you've been running on empty all day. Take it easy for a bit—no need to force anything right now."
    return "Hey, I'm right here and listening—tell me what's going on on your side today."


_CASUAL_SKIP_WORDS = {"ok", "okay", "k", "kk", "hmm", "hm", "yes", "yeah", "no", "nah", "lol", "nice", "cool", "how?", "why?"}


def _needs_telemetry_extraction(user_text: str, tone_emotion: Optional[Dict[str, Any]] = None) -> bool:
    """Skip expensive secondary LLM metadata pass on tiny neutral filler turns to save laptop power."""
    if tone_emotion and str(tone_emotion.get("emotion") or "calm").lower() in {"exhausted", "sad", "anxious", "excited"}:
        return True
    cleaned = (user_text or "").strip().lower()
    words = cleaned.split()
    if len(words) < 4 and cleaned in _CASUAL_SKIP_WORDS:
        return False
    if len(words) >= 4:
        return True
    return any(
        k in cleaned
        for k in (
            "i ", "i'm", "im ", "my ", "not man", "not bro", "feel", "stress",
            "sad", "happy", "tired", "hate", "love", "job", "exam", "viva",
            "vanish", "disappear", "invisible", "numb", "empty", "lonely",
        )
    )


async def process_text_turn(
    user: Dict[str, Any],
    session_id: str,
    user_text: str,
    voice_semitone_std: Optional[float] = None,
    acoustic_features: Optional[Dict[str, Any]] = None,
    tone_emotion: Optional[Dict[str, Any]] = None,
    language_override: Optional[str] = None,
    whisper_lang: str = "",
) -> Dict[str, Any]:
    """Process one conversational text turn offline: pure ChatGPT-like friend reply + selective grounded extraction."""
    t0 = time.perf_counter()
    user_id = user["id"]
    fresh_user = get_user_by_id(user_id)
    if fresh_user:
        user = {**user, **fresh_user}
    display_name = user.get("display_name", "Friend")
    companion_name = user.get("companion_name", "Arogya")
    pref_lang = (language_override or user.get("language_pref") or "auto").strip().lower()
    target_lang = detect_turn_language(user_text, user_pref=pref_lang, whisper_lang=whisper_lang)
    tts_lang = TTS_LOCALE_MAP.get(target_lang, "en-IN")
    tts_mode = "svara" if target_lang == "en" else "device"

    # 1. Zero-LLM deterministic crisis safeguard
    is_crisis, crisis_trigger = check_crisis_risk(user_text)
    if is_crisis:
        crisis_reply = get_localized_crisis_reply(target_lang)
        prev_screen = get_latest_session_screening(user_id, session_id)
        crisis_screen = evaluate_screening_turn(
            user_text=user_text,
            acoustic_features=acoustic_features,
            previous_screening=prev_screen,
            is_crisis=True,
        )
        crisis_quote = user_text.strip()[:180] if len(user_text.strip().split()) >= 2 else crisis_trigger
        crisis_ev = {"emotional_heaviness": {"score": 3, "quote": crisis_quote}}
        save_turn_evaluation(
            user_id=user_id,
            session_id=session_id,
            conversation_title="Immediate Support",
            overall_wellness=20.0,
            dominant_state="Crisis Support",
            evidence=crisis_ev,
            summary_snippet="Crisis support helplines shared immediately.",
            user_text=user_text,
            assistant_text=crisis_reply,
            voice_semitone_std=voice_semitone_std,
            acoustic_features=acoustic_features,
            tone_emotion=tone_emotion,
            is_meaningful_turn=True,
            screening=crisis_screen,
            index_memory=False,
        )
        save_session_screening(user_id, session_id, crisis_screen)
        await publish_user_turn_sync(
            user_id=user_id,
            display_name=display_name,
            channel="Voice Upload" if voice_semitone_std is not None else "Text Chat",
            wellness_score=20.0,
            dominant_state="Crisis Support",
            evidence=crisis_ev,
            user_text=user_text,
            is_crisis=True,
            tone_label=(tone_emotion or {}).get("tone_label", ""),
            screening=crisis_screen,
            session_id=session_id,
            session_title="Immediate Support",
        )
        return {
            "reply_text": crisis_reply,
            "is_crisis": True,
            "overall_wellness": 20.0,
            "dominant_state": "Crisis Support",
            "conversation_title": "Immediate Support",
            "evidence": crisis_ev,
            "backend": "safety_triage",
            "language": target_lang,
            "tts_lang": tts_lang,
            "tts_mode": tts_mode,
            "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
        }

    # 2. Load bounded session history + cumulative cross-session facts/memory (offloaded from event loop)
    loop = asyncio.get_running_loop()

    def _load_turn_ctx():
        h = get_session_messages(user_id, session_id)
        c = get_clinical_memory_summary(user_id, current_session_id=session_id, query_text=user_text)
        ps = get_latest_session_screening(user_id, session_id)
        return h, c, ps

    history, clinical_context, prev_screen = await loop.run_in_executor(None, _load_turn_ctx)
    screen_hint = get_next_natural_screening_hint(prev_screen, user_text, len(history))

    vibe_directive = resolve_vibe_directive(user_text, user.get("companion_vibe", "auto"))
    lang_directive = build_colloquial_language_directive(target_lang)
    chat_sys = build_natural_chat_system_instruction(
        companion_name=companion_name,
        vibe_directive=vibe_directive,
        voice_mode=False,
        screening_hint=screen_hint,
        language_directive=lang_directive,
    )
    chat_messages = build_chat_messages(
        system_instruction=chat_sys,
        user_message=user_text,
        user_display_name=display_name,
        history=history,
        clinical_context=clinical_context,
        json_mode=False,
        companion_name=companion_name,
    )

    # 3. Pure human friend reply first (no JSON clinical bias), with automatic anti-loop retry
    if target_lang == "en":
        raw_reply = await loop.run_in_executor(
            None,
            local_llm.generate_natural_reply,
            chat_messages,
            135,
            0.72,
        )
    else:
        raw_reply = await loop.run_in_executor(
            None,
            local_llm.generate_natural_reply,
            chat_messages,
            135,
            0.72,
            target_lang,
        )

    backend = "qwen3_4b_local" if raw_reply else "offline_fallback"
    if target_lang == "en":
        reply_text = polish_reply_against_history(
            raw_reply or "",
            user_text=user_text,
            history=history,
            clinical_context=clinical_context,
            companion_name=companion_name,
            user_display_name=display_name,
        )
        if raw_reply and needs_reply_retry(
            reply_text,
            user_text,
            history,
            companion_name=companion_name,
            user_display_name=display_name,
        ):
            retry_messages = list(chat_messages[:-1]) + [
                {
                    "role": "system",
                    "content": (
                        "CRITICAL: Do NOT output generic phrases like 'You're being real', 'Let's chat', 'Let's talk', "
                        "'What's up?', or echo the user's words. React directly and thoughtfully to what the user just wrote."
                    ),
                },
                chat_messages[-1],
            ]
            if target_lang == "en":
                raw_retry = await loop.run_in_executor(
                    None,
                    local_llm.generate_natural_reply,
                    retry_messages,
                    135,
                    0.84,
                )
            else:
                raw_retry = await loop.run_in_executor(
                    None,
                    local_llm.generate_natural_reply,
                    retry_messages,
                    135,
                    0.84,
                    target_lang,
                )
            candidate = polish_reply_against_history(
                raw_retry or "",
                user_text=user_text,
                history=history,
                clinical_context=clinical_context,
                companion_name=companion_name,
                user_display_name=display_name,
            )
            if candidate and not needs_reply_retry(
                candidate,
                user_text,
                history,
                companion_name=companion_name,
                user_display_name=display_name,
            ):
                reply_text = candidate
            else:
                reply_text = build_smart_fallback_reply(user_text, history, clinical_context)

        if not reply_text:
            reply_text = build_smart_fallback_reply(user_text, history, clinical_context) or _fallback_indian_english_reply(user_text)
    else:
        reply_text = strip_thinking_and_cliches(raw_reply or "")
        if not reply_text:
            reply_text = get_colloquial_fallback(target_lang, user_text)

    # 4. Selective compact extraction for emotional scoring + durable personal facts (including vocal tone cue when present)
    raw_meta: Dict[str, Any] = {}
    if raw_reply and _needs_telemetry_extraction(user_text, tone_emotion=tone_emotion):
        extract_sys = build_telemetry_extraction_instruction()
        vocal_hint = ""
        if acoustic_features and acoustic_features.get("is_valid_speech"):
            tl = (tone_emotion or {}).get("tone_label") or "Natural"
            vocal_hint = (
                f"\nVOCAL DELIVERY: {tl} "
                f"(pitch variance={acoustic_features.get('pitch_semitone_std')} st, "
                f"pause ratio={acoustic_features.get('pause_ratio')}, bpm={acoustic_features.get('bpm')})"
            )
        extract_prompt = f"USER: {user_text.strip()}{vocal_hint}\nASSISTANT: {reply_text}"
        extracted = await loop.run_in_executor(
            None,
            local_llm.generate_json_chat,
            extract_sys,
            extract_prompt,
            240,
            0.15,
            None,
        )
        if isinstance(extracted, dict):
            raw_meta = extracted

    raw_ev = raw_meta.get("ev") if isinstance(raw_meta.get("ev"), dict) else raw_meta.get("evidence")
    normalized_ev: Dict[str, Any] = {}
    if isinstance(raw_ev, dict):
        for dim, val in raw_ev.items():
            if isinstance(val, list) and len(val) >= 2:
                normalized_ev[dim] = {"score": val[0], "quote": val[1]}
            elif isinstance(val, dict):
                normalized_ev[dim] = val

    raw_facts = raw_meta.get("facts") if isinstance(raw_meta.get("facts"), list) else []
    raw_strengths = [str(s).strip() for s in (raw_meta.get("strengths") or []) if str(s).strip()] if isinstance(raw_meta.get("strengths"), list) else []
    raw_dom_state = str(raw_meta.get("state") or raw_meta.get("dominant_state") or "").strip()[:32]
    conv_title = str(raw_meta.get("title") or raw_meta.get("conversation_title") or "").strip()[:64] or None
    summary_snippet = str(raw_meta.get("sum") or raw_meta.get("summary_snippet") or "").strip()[:240]
    resolved_stressor = str(raw_meta.get("resolved") or "").strip()[:80] or None

    # 5. Deterministic Words + Vocal Prosody scoring fusion (NO QUOTE = NO POINTS)
    eval_res = compute_turn_evaluation(
        normalized_ev,
        user_text,
        dominant_state=raw_dom_state,
        acoustic_features=acoustic_features,
        tone_emotion=tone_emotion,
        strengths=raw_strengths,
    )
    clean_evidence = eval_res["evidence"]
    wellness = eval_res["overall_wellness"]
    dominant_state = eval_res["effective_state"]
    vocal_adjustment = eval_res["vocal_adjustment"]
    is_meaningful_turn = eval_res["is_meaningful_turn"]

    profile_updates = {
        "key_context": raw_meta.get("ctx"),
        "new_stressor": raw_meta.get("stressor"),
        "resolved_stressor": resolved_stressor,
        "effective_coping": raw_meta.get("coping"),
        "personal_facts": raw_facts,
    }

    # 6. Persist messages, facts, vocal biomarkers, semantic vector memories & evaluation off the event loop
    def _persist_turn_and_screen():
        save_turn_evaluation(
            user_id=user_id,
            session_id=session_id,
            conversation_title=conv_title,
            overall_wellness=wellness,
            dominant_state=dominant_state,
            evidence=clean_evidence,
            summary_snippet=summary_snippet,
            profile_updates=profile_updates,
            user_text=user_text,
            assistant_text=reply_text,
            voice_semitone_std=voice_semitone_std,
            strengths=raw_strengths,
            acoustic_features=acoustic_features,
            tone_emotion=tone_emotion,
            vocal_adjustment=vocal_adjustment,
            is_meaningful_turn=is_meaningful_turn,
            resolved_stressor=resolved_stressor,
        )
        scr = evaluate_screening_turn(
            user_text=user_text,
            acoustic_features=acoustic_features,
            previous_screening=prev_screen,
            is_crisis=False,
        )
        save_session_screening(user_id, session_id, scr)
        return scr

    screening_res = await loop.run_in_executor(None, _persist_turn_and_screen)
    eff_alert_wellness = min(wellness, 52.0) if screening_res["risk_level"] == "high" else wellness
    await publish_user_turn_sync(
        user_id=user_id,
        display_name=display_name,
        channel="Voice Upload" if voice_semitone_std is not None else "Text Chat",
        wellness_score=eff_alert_wellness,
        dominant_state=dominant_state,
        evidence=clean_evidence,
        user_text=user_text,
        is_crisis=False,
        tone_label=(tone_emotion or {}).get("tone_label", ""),
        screening=screening_res,
        session_id=session_id,
        session_title=conv_title,
    )

    return {
        "reply_text": reply_text,
        "is_crisis": False,
        "overall_wellness": wellness,
        "dominant_state": dominant_state,
        "conversation_title": conv_title,
        "evidence": clean_evidence,
        "vocal_adjustment": vocal_adjustment,
        "strengths": raw_strengths,
        "backend": backend,
        "language": target_lang,
        "tts_lang": tts_lang,
        "tts_mode": tts_mode,
        "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
    }
