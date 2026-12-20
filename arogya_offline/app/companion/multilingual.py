"""R5 Multilingual Colloquial Companion Engine: English, Telugu (te), Tamil (ta), Hindi (hi) + Auto-Detect."""

from __future__ import annotations

import re
from typing import Optional

TTS_LOCALE_MAP = {
    "en": "en-IN",
    "te": "te-IN",
    "ta": "ta-IN",
    "hi": "hi-IN",
}

_TAMIL_SCRIPT_RE = re.compile(r"[\u0B80-\u0BFF]")
_TELUGU_SCRIPT_RE = re.compile(r"[\u0C00-\u0C7F]")
_HINDI_SCRIPT_RE = re.compile(r"[\u0900-\u097F]")

_TANGLISH_CUES = {
    "machan", "macha", "machaa", "da", "di", "enna", "epdi", "eppadi", "sollu",
    "romba", "konjam", "seri", "illai", "illa", "iruku", "irukku", "panna", "pannu",
    "theriyala", "nallairuku", "kastam", "kashtam", "thookam", "pasikuthu", "dei", "ama", "aama",
}
_TENGLISH_CUES = {
    "mava", "mama", "ra", "ela", "undi", "emiti", "cheppu", "chala", "bagundi",
    "baadha", "nidra", "ledu", "manchidi", "avunu", "kadu", "kaadu", "enduku", "enti",
}
_HINGLISH_CUES = {
    "kya", "kaise", "theek", "thik", "nahi", "haan", "bahut", "bohot", "bahot",
    "neend", "thak", "bata", "batao", "karna", "accha", "acha", "pareshan",
    "samajh", "bhai", "dost", "yaar", "koi", "rahi", "raha", "hai", "hoon",
    "mujhe", "mera", "mere", "hum",
}

CRISIS_REPLIES_BY_LANG = {
    "en": (
        "I care about your safety, and you do not have to carry this alone right now. "
        "Please reach out immediately to free, confidential 24/7 support at Tele-MANAS (dial 14416) "
        "or KIRAN (1800-599-0019), or speak to someone you trust near you."
    ),
    "ta": (
        "உங்க பாதுகாப்பு எனக்கு ரொம்ப முக்கியம். இப்போ நீங்க தனியா இல்ல — "
        "தயவுசெய்து உடனே இலவச 24/7 உதவிக்கு Tele-MANAS (14416) அல்லது KIRAN (1800-599-0019) நம்பருக்கு கால் பண்ணுங்க, "
        "அல்லது பக்கத்துல இருக்குற நம்பிக்கையானவங்க கிட்ட பேசுங்க."
    ),
    "te": (
        "మీ భద్రత నాకు చాలా ముఖ్యం, ఇప్పుడు మీరు ఒంటరిగా లేరు. "
        "దయచేసి వెంటనే ఉచిత 24/7 సహాయం కోసం Tele-MANAS (14416) లేదా KIRAN (1800-599-0019) కి కాల్ చేయండి, "
        "లేదా మీకు నమ్మకమైన వారితో మాట్లాడండి."
    ),
    "hi": (
        "आपकी सुरक्षा सबसे ज़रूरी है, अभी आप बिल्कुल अकेले नहीं हैं। "
        "प्लीज़ तुरंत मुफ़्त 24/7 मदद के लिए Tele-MANAS (14416) या KIRAN (1800-599-0019) पर कॉल करें, "
        "या अपने किसी भरोसेमंद इंसान से बात करें।"
    ),
}


def detect_turn_language(
    text: str,
    user_pref: str = "auto",
    whisper_lang: str = "",
) -> str:
    """Resolve response language ('en', 'te', 'ta', 'hi') cleanly from script, colloquial markers, or Whisper hint."""
    pref = (user_pref or "auto").strip().lower()
    raw = text or ""

    # Native script always wins (even if saved preference was different, user clearly wrote in that script)
    if _TAMIL_SCRIPT_RE.search(raw):
        return "ta"
    if _TELUGU_SCRIPT_RE.search(raw):
        return "te"
    if _HINDI_SCRIPT_RE.search(raw):
        return "hi"

    tokens = set(re.findall(r"[a-zA-Z]+", raw.lower()))
    ta_hits = len(tokens & _TANGLISH_CUES)
    te_hits = len(tokens & _TENGLISH_CUES)
    hi_hits = len(tokens & _HINGLISH_CUES)

    if ta_hits >= 2 or (ta_hits >= 1 and any(w in tokens for w in ("machan", "macha", "epdi", "eppadi", "romba", "irukku", "iruku", "theriyala"))):
        return "ta"
    if te_hits >= 2 or (te_hits >= 1 and any(w in tokens for w in ("emiti", "cheppu", "bagundi", "baadha", "manchidi", "chala"))):
        return "te"
    if hi_hits >= 2 or (hi_hits >= 1 and any(w in tokens for w in ("kya", "kaise", "nahi", "bahut", "pareshan", "theek"))):
        return "hi"

    w_lang = (whisper_lang or "").strip().lower()
    if w_lang in {"ta", "te", "hi"} and pref in {"auto", w_lang}:
        return w_lang

    if pref in {"en", "te", "ta", "hi"}:
        return pref
    return "en"


def build_colloquial_language_directive(lang_code: str) -> str:
    """Instruct natural, everyday colloquial speech (never stiff literary/textbook prose)."""
    code = (lang_code or "en").strip().lower()
    if code == "ta":
        return (
            "LANGUAGE MODE (TAMIL — STRICT TAMIL SCRIPT, EVERYDAY COLLOQUIAL SPEECH): "
            "ALWAYS reply ONLY in natural everyday spoken Tamil script (தமிழ் எழுத்துக்கள் — NEVER English or Romanized Tanglish), "
            "even if earlier turns were in English (e.g. 'என்னாச்சு, ரொம்ப யோசிக்காதீங்க', 'சரி விடுங்க, கொஞ்சம் ரிலாக்ஸ் பண்ணுங்க'). "
            "Keep it 1-2 short warm spoken sentences."
        )
    if code == "te":
        return (
            "LANGUAGE MODE (TELUGU — STRICT TELUGU SCRIPT, EVERYDAY COLLOQUIAL SPEECH): "
            "ALWAYS reply ONLY in natural everyday spoken Telugu script (తెలుగు లిపి — NEVER English or Romanized Tenglish), "
            "even if earlier turns or the transcript are in English (e.g. 'ఏమైంది చెప్పు, ఎక్కువ టెన్షన్ పడకు', 'సరే కాసేపు రెస్ట్ తీసుకో'). "
            "Keep it 1-2 short warm spoken sentences."
        )
    if code == "hi":
        return (
            "LANGUAGE MODE (HINDI — STRICT DEVANAGARI SCRIPT, EVERYDAY CONVERSATIONAL SPEECH): "
            "ALWAYS reply ONLY in natural everyday spoken Hindi using Devanagari script (देवनागरी लिपि — NEVER Romanized Hinglish or English), "
            "even if earlier turns or the transcript are in English (e.g. 'अरे क्या हुआ बताओ, ज़्यादा टेंशन मत लो', 'थोड़ा आराम कर लो अभी'). "
            "Keep it 1-2 short warm spoken sentences."
        )
    return ""


def get_localized_crisis_reply(lang_code: str) -> str:
    return CRISIS_REPLIES_BY_LANG.get((lang_code or "en").lower(), CRISIS_REPLIES_BY_LANG["en"])


def get_colloquial_fallback(lang_code: str, user_text: str = "") -> str:
    code = (lang_code or "en").strip().lower()
    low = (user_text or "").lower()
    stressed = any(k in low for k in ("stress", "tired", "sleep", "kastam", "baadha", "thookam", "nidra", "pareshan", "tension"))
    if code == "ta":
        return (
            "அய்யோ, ரொம்ப அழுத்தமா இருக்கு போலத் தெரியுது. இப்போ என்ன ரொம்ப கஷ்டமா இருக்குனு கொஞ்சம் சொல்லுங்க, நான் கேக்குறேன்."
            if stressed
            else "ஹாய், நான் இங்கதான் இருக்கேன்! இன்னைக்கு நாள் எப்படிப் போகுது, சாப்பிட்டீங்களா?"
        )
    if code == "te":
        return (
            "అయ్యో, చాలా ఒత్తిడిగా ఉన్నట్టు ఉంది. అసలు ఏమైందో చెప్పు, నేను వింటున్నాను."
            if stressed
            else "హాయ్, నేను ఇక్కడే ఉన్నాను! ఈరోజు ఎలా గడుస్తోంది?"
        )
    if code == "hi":
        return (
            "अरे, काफी थकान और टेंशन लग रही है। बताओ अभी सबसे ज़्यादा क्या परेशान कर रहा है, मैं सुन रहा हूँ।"
            if stressed
            else "हे! मैं यहीं हूँ, बताओ आज का दिन कैसा चल रहा है?"
        )
    return ""
