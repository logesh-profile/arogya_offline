"""Deterministic clinical scoring, Words + Vocal Prosody fusion, crisis triage & verbatim-quote verification."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

CLINICAL_DIMENSIONS = [
    "stress_tension",
    "worry_apprehension",
    "fatigue_exhaustion",
    "emotional_heaviness",
    "loneliness_isolation",
    "sleep_restlessness",
    "rumination_overwhelm",
]

CRISIS_PATTERNS = [
    re.compile(r"\b(kill myself|end my life|commit suicide|suicidal|want to die|rather be dead)\b", re.I),
    re.compile(r"\b(hurt myself|self[- ]harm|cut myself|overdose)\b", re.I),
]

CRISIS_REPLY = (
    "I care about your safety, and you do not have to carry this alone right now. "
    "Please reach out immediately to free, confidential 24/7 support at Tele-MANAS (dial 14416) "
    "or KIRAN (1800-599-0019), or speak to someone you trust near you."
)

_DETERMINISTIC_DIM_CUES: Dict[str, Tuple[re.Pattern[str], int]] = {
    "stress_tension": (re.compile(r"\b(?:stressed(?:\s+out)?|high\s+pressure|tense|burnout|burnt\s+out|deadline\s+pressure)\b", re.I), 1),
    "worry_apprehension": (re.compile(r"\b(?:worried|anxious|anxiety|nervous|panicking|panic\s+attack|scared\s+about)\b", re.I), 1),
    "fatigue_exhaustion": (re.compile(r"\b(?:exhausted|super\s+tired|so\s+tired|completely\s+drained|wiped\s+out|no\s+energy|running\s+on\s+empty)\b", re.I), 1),
    "emotional_heaviness": (re.compile(r"\b(?:feeling\s+empty|literally\s+vanished|completely\s+numb|hopeless|crying\s+a\s+lot|heartbroken|miserable|worthless)\b", re.I), 2),
    "loneliness_isolation": (re.compile(r"\b(?:so\s+lonely|feel\s+lonely|all\s+alone|isolated|nobody\s+cares|no\s+one\s+to\s+talk)\b", re.I), 1),
    "sleep_restlessness": (re.compile(r"\b(?:can['’]?t\s+sleep|couldn['’]?t\s+sleep|did\s+not\s+sleep|insomnia|woke\s+up\s+(?:tired|repeatedly|twice)|barely\s+slept)\b", re.I), 1),
    "rumination_overwhelm": (re.compile(r"\b(?:overthinking|overwhelmed|can['’]?t\s+stop\s+thinking|mind\s+racing|spiraling|head\s+is\s+spinning)\b", re.I), 1),
}

_POSITIVE_MOOD_RE = re.compile(
    r"\b(?:happy|awesome|great|excited|relieved|grateful|proud|peaceful|relaxed|wonderful|chilling|amazing|feeling\s+good)\b",
    re.I,
)
_LOW_STATES = {"sad", "tired", "exhausted", "anxious", "frustrated", "stressed", "numb", "lonely", "overwhelmed"}
_HIGH_STATES = {"happy", "excited", "playful", "relaxed", "grateful", "proud", "relieved"}

_CASUAL_QUOTE_BLACKLIST_RE = re.compile(
    r"^(?:"
    r"hi(?:\s+(?:bro|bud|man|mate|there|yaar|friend))?|"
    r"hello(?:\s+\w+)?|hey(?:\s+\w+)?|yo|ok(?:ay)?|k|hmm+|cool|nice|lol|haha+|"
    r"what(?:'s|\s+is)?\s+(?:ur|your)\s+name\??|"
    r"who\s+are\s+you\??|"
    r"(?:yeah|yes|no|nah)?\s*(?:man|bro|bud|yaar)?\s*,?\s*what\s+about\s+(?:u|you)\??|"
    r"how\s+(?:are|r)\s+(?:u|you)\??|"
    r"nothing\s+much(?:\s+\w+)?|all\s+good|i(?:'m|\s+am)?\s+(?:fine|good|ok|okay)"
    r")[.!?\s]*$",
    re.I,
)

_SYMPTOM_RELEVANCE_RE = re.compile(
    r"\b(?:"
    r"stress\w*|pressur\w*|tens\w*|burnout|burnt|deadline\w*|exam\w*|viva\w*|manager|overload\w*|"
    r"worr\w*|anxi\w*|nervous\w*|panic\w*|scared|afraid|fear\w*|shak\w*|"
    r"tired\w*|exhaust\w*|drain\w*|wiped|fatigue\w*|weak\w*|letharg\w*|no\s+energy|empty|"
    r"sad\w*|depress\w*|heavy|heaviness|cry\w*|tear\w*|heartbrok\w*|miserabl\w*|hopeless\w*|worthless\w*|numb|vanish\w*|down|low|hurt\w*|pain\w*|upset|bad|"
    r"lone\w*|alone|isolat\w*|nobody|no\s+one|friendless|"
    r"sleep\w*|insomnia|awake|restless\w*|nightmare\w*|slept|"
    r"overthink\w*|overwhelm\w*|racing|spiral\w*|spinning|confus\w*|headache|can['’]?t\s+focus|struggl\w*|roughest|rough|tough|hard|"
    r"suicid\w*|kill\s+myself|end\s+my\s+life|self[- ]harm|hurt\s+myself"
    r")\b",
    re.I,
)


def is_meaningful_symptom_quote(dim: str, quote: str) -> bool:
    """Reject casual small-talk, greetings, and identity questions masquerading as distress evidence."""
    cleaned = _norm_apostrophes(quote).strip(" \"'.,!?-")
    if not cleaned or len(cleaned) < 4:
        return False
    if _CASUAL_QUOTE_BLACKLIST_RE.match(cleaned):
        return False
    if _SYMPTOM_RELEVANCE_RE.search(cleaned):
        return True
    # Reject short non-symptom questions / banter (e.g. "what about u?", "whats ur name?")
    return False


def _norm_apostrophes(text: str) -> str:
    return (text or "").replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"').lower()


def check_crisis_risk(text: str) -> Tuple[bool, str]:
    """Deterministic zero-LLM crisis triage safeguard."""
    cleaned = (text or "").strip()
    for pat in CRISIS_PATTERNS:
        m = pat.search(cleaned)
        if m:
            return True, m.group(0)
    return False, ""


def sanitize_evidence_and_compute_wellness(
    raw_evidence: Dict[str, Any] | None,
    user_transcript: str,
    enable_fallback: bool = False,
) -> Tuple[Dict[str, Dict[str, Any]], float]:
    """
    Enforce NO QUOTE = NO POINTS strictly and compute base words-grounded wellness (0-100) deterministically in Python.
    """
    transcript_lower = _norm_apostrophes(user_transcript)
    clean_evidence: Dict[str, Dict[str, Any]] = {}
    total_points = 0

    for dim in CLINICAL_DIMENSIONS:
        entry = (raw_evidence or {}).get(dim)
        score = 0
        quote = ""
        if isinstance(entry, dict):
            raw_score = entry.get("score", 0)
            try:
                score = max(0, min(3, int(raw_score)))
            except (TypeError, ValueError):
                score = 0

            quote = str(entry.get("quote") or "").strip()
            quote_clean = _norm_apostrophes(quote).strip(" \"'.,!?")
            is_grounded = bool(
                quote_clean
                and len(quote_clean) >= 3
                and (
                    quote_clean in transcript_lower
                    or any(w in transcript_lower for w in quote_clean.split() if len(w) >= 4)
                )
            )
            if score <= 0:
                score = 0
                quote = ""
            elif not is_grounded or not is_meaningful_symptom_quote(dim, quote):
                score = 0
                quote = ""

        # Deterministic verbatim fallback ONLY when enabled & LLM omitted a clearly stated cue
        if score == 0 and enable_fallback and transcript_lower:
            cue = _DETERMINISTIC_DIM_CUES.get(dim)
            if cue:
                pat, default_pts = cue
                m = pat.search(user_transcript or "")
                if m:
                    score = default_pts
                    quote = m.group(0).strip()

        if score <= 0:
            quote = ""
        clean_evidence[dim] = {"score": score, "quote": quote}
        total_points += score

    if total_points == 0:
        wellness = 82.0
    else:
        wellness = max(15.0, min(95.0, round(82.0 - (total_points * 3.2), 1)))

    return clean_evidence, wellness


def compute_turn_evaluation(
    raw_evidence: Dict[str, Any] | None,
    user_transcript: str,
    dominant_state: str = "",
    acoustic_features: Optional[Dict[str, Any]] = None,
    tone_emotion: Optional[Dict[str, Any]] = None,
    strengths: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Fuse grounded text evidence + mood calibration + mic-gain-independent vocal prosody into an accurate wellness scorecard."""
    clean_evidence, base_wellness = sanitize_evidence_and_compute_wellness(
        raw_evidence,
        user_transcript,
        enable_fallback=True,
    )
    total_points = sum(int(v.get("score") or 0) for v in clean_evidence.values())
    transcript_low = _norm_apostrophes(user_transcript)

    ac = acoustic_features or {}
    has_voice = bool(ac.get("is_valid_speech"))
    semitone_std = ac.get("pitch_semitone_std")
    pause_ratio = float(ac.get("pause_ratio") or 0.0)
    bpm = int(ac.get("bpm") or 66)
    v_emo = str((tone_emotion or {}).get("emotion") or "").strip().lower()

    # Reconcile dominant state: vocal prosody wins over generic "Calm" fallback
    raw_dom = (dominant_state or "").strip()
    if (not raw_dom or raw_dom.lower() == "calm") and v_emo in {"exhausted", "sad", "anxious", "happy", "excited"}:
        effective_state = v_emo.capitalize()
    else:
        effective_state = raw_dom or (v_emo.capitalize() if v_emo else "Calm")

    # Calibrate 0-distress-point baseline using true positive vs subdued mood & strengths
    if total_points == 0:
        eff_low = effective_state.lower()
        if eff_low in _HIGH_STATES or _POSITIVE_MOOD_RE.search(transcript_low):
            base_wellness = 89.0 if (strengths and len(strengths) > 0) else 86.0
        elif eff_low in _LOW_STATES or v_emo in {"exhausted", "sad", "anxious"}:
            base_wellness = 72.0
        elif strengths:
            base_wellness = 85.0
        else:
            base_wellness = 81.0

    # Bounded vocal prosody fusion (uses pitch semitone std & pause ratio so mic volume never triggers false alarms)
    vocal_adj = 0.0
    if has_voice:
        if (semitone_std is not None and float(semitone_std) < 1.1 and pause_ratio > 0.32) or v_emo == "exhausted":
            vocal_adj = -6.0
        elif (
            (semitone_std is not None and float(semitone_std) > 2.6 and bpm >= 74 and not _POSITIVE_MOOD_RE.search(transcript_low))
            or v_emo == "anxious"
        ):
            vocal_adj = -5.0
        elif semitone_std is not None and 1.2 <= float(semitone_std) <= 2.5 and pause_ratio < 0.30 and (
            _POSITIVE_MOOD_RE.search(transcript_low) or bool(strengths)
        ):
            vocal_adj = 3.0

    overall_wellness = round(max(15.0, min(96.0, base_wellness + vocal_adj)), 1)
    is_meaningful = bool(
        total_points > 0
        or abs(vocal_adj) >= 3.0
        or effective_state.lower() != "calm"
        or bool(strengths)
        or len((user_transcript or "").split()) >= 5
    )

    return {
        "evidence": clean_evidence,
        "overall_wellness": overall_wellness,
        "vocal_adjustment": vocal_adj,
        "effective_state": effective_state[:32],
        "is_meaningful_turn": is_meaningful,
    }
