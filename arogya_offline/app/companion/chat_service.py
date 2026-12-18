"""Unified Offline Conversational Service (Crisis Triage + Qwen3-4B + Grounded Scoring)."""

from __future__ import annotations

import asyncio
import time
from typing import Any, Dict, Optional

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
from app.db.sqlite_store import (
    create_chat_session,
    get_clinical_memory_summary,
    get_session_messages,
    get_user_by_id,
    save_chat_message,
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
) -> Dict[str, Any]:
    """Process one conversational text turn offline: pure ChatGPT-like friend reply + selective grounded extraction."""
    t0 = time.perf_counter()
    user_id = user["id"]
    fresh_user = get_user_by_id(user_id)
    if fresh_user:
        user = {**user, **fresh_user}
    display_name = user.get("display_name", "Friend")
    companion_name = user.get("companion_name", "Arogya")

    # 1. Zero-LLM deterministic crisis safeguard
    is_crisis, crisis_trigger = check_crisis_risk(user_text)
    if is_crisis:
        save_turn_evaluation(
            user_id=user_id,
            session_id=session_id,
            conversation_title="Immediate Support",
            overall_wellness=20.0,
            dominant_state="Crisis Support",
            evidence={"emotional_heaviness": {"score": 3, "quote": crisis_trigger}},
            summary_snippet="Crisis support helplines shared immediately.",
            user_text=user_text,
            assistant_text=CRISIS_REPLY,
            voice_semitone_std=voice_semitone_std,
        )
        await publish_user_turn_sync(
            user_id=user_id,
            display_name=display_name,
            channel="Voice Upload" if voice_semitone_std is not None else "Text Chat",
            wellness_score=20.0,
            dominant_state="Crisis Support",
            evidence={"emotional_heaviness": {"score": 3, "quote": crisis_trigger}},
            user_text=user_text,
            is_crisis=True,
        )
        return {
            "reply_text": CRISIS_REPLY,
            "is_crisis": True,
            "overall_wellness": 20.0,
            "dominant_state": "Crisis Support",
            "conversation_title": "Immediate Support",
            "evidence": {"emotional_heaviness": {"score": 3, "quote": crisis_trigger}},
            "backend": "safety_triage",
            "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
        }

    # 2. Load bounded session history + cumulative cross-session facts/memory (semantic vector recall included)
    history = get_session_messages(user_id, session_id)
    clinical_context = get_clinical_memory_summary(user_id, current_session_id=session_id, query_text=user_text)

    vibe_directive = resolve_vibe_directive(user_text, user.get("companion_vibe", "auto"))
    chat_sys = build_natural_chat_system_instruction(
        companion_name=companion_name,
        vibe_directive=vibe_directive,
        voice_mode=False,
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
    loop = asyncio.get_running_loop()
    raw_reply = await loop.run_in_executor(
        None,
        local_llm.generate_natural_reply,
        chat_messages,
        135,
        0.72,
    )

    backend = "qwen3_4b_local" if raw_reply else "offline_fallback"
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
        raw_retry = await loop.run_in_executor(
            None,
            local_llm.generate_natural_reply,
            retry_messages,
            135,
            0.84,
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

    # 6. Persist messages, facts, vocal biomarkers, semantic vector memories & evaluation atomically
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
    await publish_user_turn_sync(
        user_id=user_id,
        display_name=display_name,
        channel="Voice Upload" if voice_semitone_std is not None else "Text Chat",
        wellness_score=wellness,
        dominant_state=dominant_state,
        evidence=clean_evidence,
        user_text=user_text,
        is_crisis=False,
        tone_label=(tone_emotion or {}).get("tone_label", ""),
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
        "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
    }
