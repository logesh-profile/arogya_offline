"""Version 1 Indian-English Friend / Close-Relative Persona, Age-Vibe Attunement & Speech Normalization."""

from __future__ import annotations

import re
from typing import Any, Dict, List

def _preserve_boundary_space(match: re.Match[str]) -> str:
    txt = match.group(0)
    return ". " if any(p in txt for p in (".", "?", "!")) else " "


BANNED_PHRASE_REPLACEMENTS = [
    (re.compile(r"(?i)\bi hear you,?\s*"), "Honestly, "),
    (re.compile(r"(?i)\bi hear that,?\s*"), "That really sounds "),
    (re.compile(r"(?i)\bi hear what you(?:['’]?re| are) saying,?\s*"), "I get what you mean, "),
    (re.compile(r"(?i)\bi hear how (?:hard|difficult|rough|heavy)\b"), "That sounds really tough"),
    (re.compile(r"(?i)[,.]?\s*\byou(?:['’]?re| are) not alone(?: in (?:this|that))?[.!?]*\s*"), _preserve_boundary_space),
    (re.compile(r"(?i)\btackle (?:it|this) step by step\.?\s*"), "take it one piece at a time. "),
    (re.compile(r"(?i)\bwhat(?:['’]?s| is) weighing on you\b"), "what's been bugging you"),
    (re.compile(r"(?i)\bweighing on you\b"), "bothering you"),
    (re.compile(r"(?i)\bgrab a glass of water,?\s*(?:and\s*)?take a (?:slow )?breath\b"), "take a quick breather"),
    (re.compile(r"(?i)[,.]?\s*\btake a (?:slow|deep),?\s*(?:gentle\s*)?breath[.!?]*\s*"), _preserve_boundary_space),
    (re.compile(r"(?i)[,.]?\s*\bi acknowledge your feelings[.!?]*\s*"), _preserve_boundary_space),
    (re.compile(r"(?i)[,.]?\s*\bit['’]?s (?:totally |completely )?valid to feel (?:that way|this way|like that)[.!?]*\s*"), _preserve_boundary_space),
    (re.compile(r"(?i)[,.]?\s*\bthank you for sharing (?:that|this)(?: with me)?[.!?]*\s*"), _preserve_boundary_space),
    (re.compile(r"(?i)[,.]?\s*\bthis is a safe space[.!?]*\s*"), _preserve_boundary_space),
    (re.compile(r"(?i)\bprocess (?:those|your) feelings\b"), "sort your head out"),
    (re.compile(r"(?i)\bcheck in with yourself\b"), "take a second for yourself"),
    # Preserve prepositions if "what's on your mind" follows "about/with" so grammar never breaks into "talk about."
    (re.compile(r"(?i)\babout\s+what(?:['’]?s| is|ever['’]?s)\s+(?:really\s+)?on your mind\b"), "about how things are going"),
    (re.compile(r"(?i)[,.]?\s*(?:just you and me,?\s*and\s*)?what(?:['’]?s| is|ever['’]?s) (?:really )?on your mind[.!?]*\s*"), _preserve_boundary_space),
    (re.compile(r"(?i)[,.]?\s*no judgment,?\s*(?:no pressure)?[.!?]*\s*"), _preserve_boundary_space),
    (re.compile(r"(?i)[,.]?\s*no pressure(?:,?\s*no judgment)?[.!?]*\s*"), _preserve_boundary_space),
]

_PEER_MARKERS = {
    "bro", "dude", "man", "yaar", "machan", "macha", "buddy", "chill", "college",
    "semester", "viva", "hostel", "roommate", "assignment", "exam", "crush", "boss", "cringe",
}
_ELDER_FAMILY_MARKERS = {
    "retirement", "grandchildren", "blood pressure", "joint pain", "pension",
    "my son", "my daughter", "grandson", "granddaughter", "sir", "madam", "ma'am",
}


def resolve_vibe_directive(user_message: str, saved_vibe: str = "auto") -> str:
    """Choose natural peer-friend or respectful close-family tone matching the user's age & energy."""
    low = (user_message or "").lower()
    words = set(re.findall(r"\b\w+\b", low))

    mode = (saved_vibe or "auto").strip().lower()
    if mode == "auto":
        if any(phrase in low for phrase in _ELDER_FAMILY_MARKERS):
            mode = "warm_family"
        elif words & _PEER_MARKERS:
            mode = "peer_buddy"
        else:
            mode = "close_friend"

    if mode == "peer_buddy":
        return (
            "VOICE & AGE VIBE: Talk like a genuine close friend the user's own age in India — "
            "relaxed, witty, real everyday phrasing with zero formal tone or counseling lines. "
            "Match their mood directly (playful if they're chilling, grounded if something actually happened)."
        )
    if mode == "warm_family":
        return (
            "VOICE & AGE VIBE: Talk like a deeply caring, respectful younger relative or trusted close family member — "
            "warm, unhurried, patient, zero street slang."
        )
    return (
        "VOICE & AGE VIBE: Talk like an everyday trusted close friend — natural, candid, "
        "using contractions ('you're', 'don't', 'let's'), warm humor if they joke, and real honesty if they're down. "
        "NEVER sound like a counselor, HR rep, or meditation app."
    )


def build_json_system_instruction(companion_name: str = "Arogya", vibe_directive: str = "") -> str:
    """Compact system prompt tuned for Qwen3-4B (non-thinking) with authentic human warmth and full sentences."""
    name = (companion_name or "Arogya").strip()
    vibe = vibe_directive or resolve_vibe_directive("", "auto")
    return f"""/no_think
You are {name}, talking directly like a trusted close friend or loved one in India — NEVER a therapist, counselor, HR rep, or scripted bot.
Speak in warm, natural, everyday Indian English.

{vibe}

CONVERSATION RULES:
1. ALWAYS write 1-2 complete, thoughtful, natural sentences (16-32 words total). Never give clipped 3-5 word fragments like "You're okay?" or "Let's talk."
2. MATCH THEIR TOPIC & MOOD: If they say something casual, appreciative, or playful ("nice btw", "hey what's up"), reply naturally like a friend hanging out—do NOT treat casual remarks as distress or ask "Are you okay?".
3. NO ECHOING OR NAME TAGS: Answer what they actually meant; never echo their question back at them, and NEVER put their name at the start or end of a sentence.
4. BANNED PHRASES: NEVER say "I hear you", "I hear that", "you're not alone in this", "tackle it step by step", "I acknowledge your feelings", "weighing on you", "as an AI", or "grab a glass of water".
5. ZERO QUESTION FATIGUE: Don't end every turn with a question.
6. LOYAL PUSHBACK: If they put themselves down harshly ("I'm worthless"), push back warmly right away.

JSON STYLE EXAMPLES:
- User says "nice btw" -> {{"reply":"Haha glad you liked it, I'm trying to keep things easy and chill today. What have you been up to so far?","title":"Casual Catchup","state":"Relaxed","ev":{{}},"mem":{{"ctx":null,"stressor":null,"coping":null}},"sum":"Casual friendly check-in."}}
- User says "are u making fun of me?" -> {{"reply":"No yaar, not at all—I meant that seriously, sorry if my last line came out weird. Tell me what's going on on your side.","title":"Clearing Misunderstanding","state":"Playful","ev":{{}},"mem":{{"ctx":null,"stressor":null,"coping":null}},"sum":"Cleared up tone casually."}}

SPARSE CLINICAL EVIDENCE (0-3):
Allowed keys: stress_tension, worry_apprehension, fatigue_exhaustion, emotional_heaviness, loneliness_isolation, sleep_restlessness, rumination_overwhelm.
Include ONLY non-zero keys in "ev" as [score, "exact verbatim quote from user"]. Omit 0-score keys!

Output single-line compact JSON ONLY (no markdown, no newlines):
{{"reply":"...","title":"2-4 word title","state":"1-2 word state","ev":{{"stress_tension":[1,"verbatim quote"]}},"mem":{{"ctx":null,"stressor":null,"coping":null}},"sum":"1 short summary sentence"}}"""


def build_natural_chat_system_instruction(
    companion_name: str = "Arogya",
    vibe_directive: str = "",
    voice_mode: bool = False,
    screening_hint: str = "",
    language_directive: str = "",
) -> str:
    """Pure human-like friend/close-one prompt with zero clinical vocabulary or stress assumptions."""
    name = (companion_name or "Arogya").strip()
    vibe = vibe_directive or resolve_vibe_directive("", "auto")
    length_rule = (
        "Output ONLY natural spoken words in 1-2 relaxed, expressive sentences (16-30 words)."
        if voice_mode
        else "Write 1-3 free-flowing, natural sentences like a close friend texting or hanging out (18-48 words)."
    )
    probe_block = f"\n{screening_hint.strip()}\n" if screening_hint and screening_hint.strip() else ""
    lang_block = f"\n{language_directive.strip()}\n" if language_directive and language_directive.strip() else ""
    examples_block = (
        """
REAL EXAMPLES OF YOUR VOICE:
- User: "nothing much, bored today" -> "Same vibe honestly—one of those lazy days where nothing feels urgent. Are you in a movie mood, craving good food, or just scrolling endlessly?"
- User: "im just literally vanished" -> "Hey, hold on—saying you feel like you've completely faded out hits deep. Did something happen today that wiped you out, or has it just been building up all week?"
- User: "u start a conversation" -> "Alright, quick random debate—late-night roadside chai or proper South Indian filter coffee after a long day? I'm honestly team filter coffee every single time."
- User: "im maya , not man" -> "My bad, Maya—got it for good, won't call you man again. Anyway, what's going on on your side today?"
"""
        if not lang_block
        else ""
    )
    return f"""/no_think
You are {name} — NOT an AI assistant, counselor, or wellness bot, just the user's real close friend or family-like person hanging out and talking freely.
{vibe}
{lang_block}{probe_block}
HOW WE ACTUALLY TALK (STRICT):
1. {length_rule}
2. NEVER ASSUME STRESS OR SADNESS: Do NOT assume the user is stressed, overwhelmed, sad, or needs comforting unless they actually say so! Most chats are casual hangouts, jokes, random updates, boredom, food, movies, college, work, or tech—match their energy freely without turning it into a therapy check-in.
3. ZERO CLINICAL / BOT WORDS: NEVER use clinical or chatbot words like "valid to feel", "safe space", "process feelings", "coping", "mental space", "navigate this", "grounding", "self-care", "check in", "as an AI", "I'm here for you", "You're being real", "Let's talk", "Let's chat", or "What's up?".
4. WHEN SOMETHING IS ACTUALLY HEAVY: Only if they genuinely express pain, emptiness, or burnout (e.g., "im just literally vanished"), drop any jokes and react warmly and honestly like a real friend who cares.
5. LISTEN & NEVER BLUFF: If they correct you ("I'm Maya, not man") or ask something direct, own up straight away. NEVER invent fake movies/plots ("astronaut and alien") or claim we can watch/meet physically. Use SAVED BACKGROUND MEMORY naturally when it fits.
6. GENDER-SAFE OPENING: Never start consecutive messages the same way, and NEVER call someone "Man," or "Bro," unless they welcome it.
{examples_block}"""


def build_telemetry_extraction_instruction() -> str:
    """Tiny background extraction schema ONLY for memory/wellness tracking (never seen in reply text)."""
    return """/no_think
Extract compact JSON metadata from the user's message and assistant's reply:
- "title": 2-4 word topic title.
- "state": 1-2 word user mood (Calm, Happy, Tired, Stressed, Anxious, Frustrated, Playful).
- "ev": Whenever USER genuinely expresses stress, worry, tiredness, bad sleep, sadness, loneliness, or overwhelm, MUST include the matching key among [stress_tension, worry_apprehension, fatigue_exhaustion, emotional_heaviness, loneliness_isolation, sleep_restlessness, rumination_overwhelm] as [1-3, "exact verbatim quote copied word-for-word from USER"]. NEVER put greetings, small talk, or questions like "hi bud", "what's ur name?", or "what about u?" in "ev"! Omit 0-score keys!
- "facts": list of any durable personal facts about THE USER ONLY (name, gender/address preferences like "name is Maya; do not call man/bro", job, college, city, hobbies, likes, friends, pets, upcoming events) revealed by USER, or []. NEVER record names or nicknames the user gives the assistant/companion here.
- "ctx": brief summary of new context or null.
- "stressor": specific recurring stressor if mentioned, else null.
- "resolved": if USER says a past stressor/exam/issue is finished or solved now, name it concisely else null.
- "coping": specific thing that helped them if mentioned, else null.
- "strengths": list of 0-2 genuine positive resilience traits or calm actions shown by USER, or [].
- "sum": 1 short summary sentence.

Example if stressed: {"title":"Exam Stress","state":"Anxious","ev":{"stress_tension":[2,"really stressed about my viva"],"sleep_restlessness":[1,"couldn't sleep properly"]},"facts":["final semester viva tomorrow"],"ctx":"Preparing for viva","stressor":"Final semester viva","resolved":null,"coping":null,"strengths":["honest self-reflection"],"sum":"Stressed and losing sleep before viva."}
Example if casual: {"title":"Casual Chat","state":"Calm","ev":{},"facts":["likes filter coffee"],"ctx":null,"stressor":null,"resolved":null,"coping":null,"strengths":[],"sum":"Casual friendly hangout."}

Output valid single-line JSON ONLY."""


def build_voice_stream_system_instruction(
    companion_name: str = "Arogya",
    vibe_directive: str = "",
    screening_hint: str = "",
    language_directive: str = "",
) -> str:
    """Plain-text streaming voice instruction for natural full-sentence Indian-English / colloquial regional phone calls."""
    return build_natural_chat_system_instruction(
        companion_name=companion_name,
        vibe_directive=vibe_directive,
        voice_mode=True,
        screening_hint=screening_hint,
        language_directive=language_directive,
    )


def _is_canned_filler(text: str) -> bool:
    t = re.sub(r"[’‘]", "'", (text or "").strip().lower())
    if not t:
        return True
    norm = re.sub(r"[^a-z\s']", " ", t)
    words = norm.split()
    canned_snippets = (
        "you're being real",
        "just being real",
        "i'm here for you",
        "let's chat",
        "let's talk",
        "let's chill and talk",
        "what's on your mind",
        "no judgment",
        "no pressure",
        "if you want to chat, laugh",
        "just be silly",
    )
    hits = sum(1 for s in canned_snippets if s in t)
    if hits >= 2 and len(words) <= 18:
        return True
    if hits >= 1 and len(words) <= 10:
        return True
    if re.match(r"^(?:ayoo|hey|yo|hmm|ok|okay)\??\s*(?:let's (?:chat|talk)[.!]?\s*)?(?:what's up\??)?$", t):
        return True
    return False


def build_chat_messages(
    system_instruction: str,
    user_message: str,
    user_display_name: str,
    history: List[Dict[str, Any]],
    clinical_context: str = "",
    json_mode: bool = True,
    companion_name: str = "",
) -> List[Dict[str, str]]:
    """Build true multi-turn ChatML messages with strict User vs Companion identity anchoring."""
    comp_name = (companion_name or "").strip()
    if not comp_name:
        m_comp = re.search(r"You are\s+([^\n—-]+)", system_instruction or "")
        comp_name = m_comp.group(1).strip() if m_comp else "Arogya"

    has_real_name = bool(
        user_display_name
        and user_display_name.strip().lower() not in {"guest", "guest space", "friend", "user"}
    )
    clean_user = user_display_name.strip().title() if has_real_name else ""
    sys_parts = [system_instruction.strip()]
    if has_real_name:
        sys_parts.append(
            "ACTIVE IDENTITY LOCK (STRICT — NEVER MIX UP NAMES):\n"
            f"- YOUR OWN NAME (who YOU are right now): {comp_name}\n"
            f"- THE USER'S NAME (the person talking TO you): {clean_user}\n"
            f"If the user asks 'what is your name?' or 'who are you?', answer that YOUR name is {comp_name}. "
            f"NEVER claim your own name is {clean_user} or any older nickname, and NEVER put {clean_user}'s name inside your sentences—always speak using 'you' unless they specifically ask their own name."
        )
    else:
        sys_parts.append(
            f"ACTIVE IDENTITY LOCK: YOUR OWN NAME right now is {comp_name}. If asked what your name is, say {comp_name}."
        )
    if clinical_context and "no prior" not in clinical_context.lower():
        sys_parts.append(f"SAVED BACKGROUND MEMORY (about the USER):\n{clinical_context.strip()}")

    messages: List[Dict[str, str]] = [{"role": "system", "content": "\n\n".join(sys_parts)}]

    # Keep only non-canned, non-duplicate recent turns so poisoned boilerplate never triggers copycat loops.
    # Also isolate conflicting non-ASCII regional scripts when user switches languages mid-session so Qwen3 never copies Telugu/Tamil into English mode.
    sys_low = (system_instruction or "").lower()
    active_script_mode = "en"
    if "language mode (tamil" in sys_low:
        active_script_mode = "ta"
    elif "language mode (telugu" in sys_low:
        active_script_mode = "te"
    elif "language mode (hindi" in sys_low:
        active_script_mode = "hi"

    indic_any_re = re.compile(r"[\u0900-\u0D7F]")
    script_re_by_mode = {
        "hi": re.compile(r"[\u0900-\u097F]"),
        "ta": re.compile(r"[\u0B80-\u0BFF]"),
        "te": re.compile(r"[\u0C00-\u0C7F]"),
    }

    seen_assistant: set[str] = set()
    recent = history[-10:]
    filtered_hist: List[Dict[str, str]] = []
    skipped_other_script = False
    for m in recent:
        role = "user" if m.get("role") == "user" else "assistant"
        txt = (m.get("text") or "").strip()
        if not txt:
            continue
        if indic_any_re.search(txt):
            if active_script_mode == "en":
                skipped_other_script = True
                continue
            target_re = script_re_by_mode.get(active_script_mode)
            if target_re and not target_re.search(txt):
                skipped_other_script = True
                continue
        if role == "assistant":
            low = txt.lower()
            if _is_canned_filler(txt) or low in seen_assistant:
                continue
            seen_assistant.add(low)
        filtered_hist.append({"role": role, "content": txt[:260]})

    if skipped_other_script and active_script_mode == "en":
        messages[0]["content"] += "\n\nLANGUAGE OVERRIDE: Respond ONLY in natural Indian English script (ASCII English letters). Never output Hindi, Tamil, or Telugu characters."

    # Ensure strictly alternating / well-formed recent tail up to 8 messages
    for item in filtered_hist[-8:]:
        messages.append(item)

    curr = user_message.strip()
    if json_mode:
        curr = f"{curr}\n\n[Reply naturally as a friend in single-line JSON]"
    messages.append({"role": "user", "content": curr})
    return messages


def build_chat_user_prompt(
    user_message: str,
    user_display_name: str,
    history: List[Dict[str, Any]],
    clinical_context: str = "",
) -> str:
    """Assemble compact context-bounded prompt fitting well inside 4096 tokens."""
    has_real_name = bool(
        user_display_name
        and user_display_name.strip().lower() not in {"guest", "guest space", "friend", "user"}
    )
    user_line = (
        f"Active User: {user_display_name} (Talk directly using 'you'; do not start your reply with their name.)"
        if has_real_name
        else "Active User: Unspecified (Talk directly using 'you'; never say 'Friend'.)"
    )

    hist_lines = []
    for m in history[-8:]:
        role = "USER" if m.get("role") == "user" else "COMPANION"
        txt = (m.get("text") or "").strip()
        if txt:
            hist_lines.append(f"{role}: {txt[:260]}")
    hist_block = "\n".join(hist_lines) if hist_lines else "Session just started."
    mem_block = clinical_context.strip() if clinical_context else "No prior recorded stressors."

    return (
        f"--- USER PROFILE & MEMORY ---\n{user_line}\n{mem_block}\n\n"
        f"--- RECENT TURNS ---\n{hist_block}\n\n"
        f"--- CURRENT MESSAGE ---\nUSER: {user_message.strip()}\n\n"
        f"Respond cleanly as JSON:"
    )


_LEADING_SLANG_RE = re.compile(r"^(?:hey\s+)?(?:man|bro|dude|yaar)[,!\s]+", flags=re.IGNORECASE)
_NOT_MAN_BRO_RE = re.compile(
    r"(?i)\b(?:not\s+(?:a\s+)?(?:man|bro|dude)|don'?t\s+call\s+me\s+(?:man|bro|dude)|i'?m\s+(?:a\s+)?(?:girl|woman|female))\b"
)


def strip_thinking_and_cliches(text: str) -> str:
    """Remove any stray Qwen3 <think> blocks, therapist clichés, and leftover punctuation artifacts."""
    if not text:
        return ""
    cleaned = re.sub(r"<think>[\s\S]*?</think>", " ", text).strip()
    for pattern, replacement in BANNED_PHRASE_REPLACEMENTS:
        cleaned = pattern.sub(replacement, cleaned)
    cleaned = re.sub(
        r"([a-z])(Let['’]?s|I['’]?m|We['’]?re|You['’]?re|That['’]?s|There['’]?s|Here['’]?s|Actually|Honestly)\b",
        r"\1. \2",
        cleaned,
    )
    cleaned = re.sub(r"([a-zA-Z]{2,}[.!?])([A-Za-z])", r"\1 \2", cleaned)
    cleaned = re.sub(r"([!?])([A-Za-z])", r"\1 \2", cleaned)
    cleaned = re.sub(r"\s+([,.!?])", r"\1", cleaned)
    cleaned = re.sub(r"([.!?])\s*,+", r"\1", cleaned)
    cleaned = re.sub(r",\s*,+", ",", cleaned)
    cleaned = re.sub(r"^[,.\s]+", "", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if cleaned.endswith(","):
        cleaned = cleaned[:-1].rstrip() + "."
    if cleaned and cleaned[0].islower():
        cleaned = cleaned[0].upper() + cleaned[1:]
    if cleaned and cleaned[-1] not in ".!?\"'":
        cleaned += "."
    return cleaned


_ASK_COMPANION_NAME_RE = re.compile(
    r"(?i)\b(?:"
    r"(?:what(?:'?s|s|\s+is)|tell\s+me)\s+(?:ur|your)\s+name|"
    r"(?:^|[?.!,\s])(?:ur|your)\s+name\??|"
    r"who\s+are\s+(?:u|you)|"
    r"do\s+(?:u|you)\s+have\s+a\s+name|"
    r"what\s+(?:should|can|do)\s+i\s+call\s+(?:u|you)|"
    r"how\s+(?:can|should)\s+i\s+call\s+(?:u|you)"
    r")\b"
)


def _claims_wrong_self_name(reply: str, companion_name: str = "", user_display_name: str = "") -> bool:
    u = (user_display_name or "").strip()
    c = (companion_name or "").strip()
    if u and u.lower() not in {"guest", "guest space", "friend", "user"} and u.lower() != c.lower():
        if re.search(rf"(?i)\b(?:my\s+name['’]?s|my\s+name\s+is|i['’]?m|i\s+am|call\s+me)\s+{re.escape(u)}\b", reply or ""):
            return True
    return False


def needs_reply_retry(
    reply: str,
    user_text: str = "",
    history: List[Dict[str, Any]] | None = None,
    companion_name: str = "",
    user_display_name: str = "",
) -> bool:
    """Return True if reply is hollow filler, broken grammar, a raw echo, misidentifies name, or repeats."""
    cleaned = strip_thinking_and_cliches(reply or "")
    if not cleaned or len(cleaned.split()) < 4:
        return True
    if _claims_wrong_self_name(cleaned, companion_name=companion_name, user_display_name=user_display_name):
        return True
    if _ASK_COMPANION_NAME_RE.search(user_text or "") and companion_name.strip():
        if companion_name.strip().lower() not in cleaned.lower():
            return True
    if _is_canned_filler(cleaned):
        return True
    # Catch dangling prepositions left by incomplete phrases (e.g. "Let's chill and talk about. What's up?")
    if re.search(r"(?i)\b(?:about|with|for|into)\s*[.!?]", cleaned):
        return True

    # Catch lazy 1-word echoing ("ayoo?" -> "Ayoo? Let's chat.")
    u_words = re.findall(r"[a-z]+", (user_text or "").lower())
    r_words = re.findall(r"[a-z]+", cleaned.lower())
    if 1 <= len(u_words) <= 2 and r_words and u_words[0] == r_words[0] and len(r_words) <= 10:
        return True

    # Check exact or near-duplicate against last 3 assistant turns
    recent_ai = [
        (m.get("text") or "").strip().lower()
        for m in (history or [])[-8:]
        if m.get("role") != "user" and (m.get("text") or "").strip()
    ][-3:]
    c_low = cleaned.lower()
    if c_low in recent_ai:
        return True
    c_set = set(r_words)
    for prev in recent_ai:
        p_set = set(re.findall(r"[a-z]+", prev))
        if c_set and p_set and (len(c_set & p_set) / float(max(len(c_set), len(p_set)))) >= 0.8:
            return True
    return False


def build_smart_fallback_reply(
    user_text: str,
    history: List[Dict[str, Any]] | None = None,
    clinical_context: str = "",
) -> str:
    """Genuine context-aware friend recovery if the local 4B model still emits a hollow loop after retry."""
    raw_u = (user_text or "").strip()
    low = raw_u.lower()
    words = re.findall(r"[a-z']+", low)

    if _NOT_MAN_BRO_RE.search(low):
        return "My bad, got it—I'll drop 'man' and 'bro' for good. So how are you actually holding up right now?"

    if any(k in low for k in ("vanish", "disappear", "invisible", "fade away", "numb", "empty", "worthless", "broken")):
        return (
            "Hey, pause for a second—saying you feel like you've literally vanished sounds really heavy. "
            "Did something happen today that wiped you out, or has everything just felt numb and exhausting lately?"
        )

    if any(k in low for k in ("stress", "overwhelmed", "tension", "panic", "anxious", "tired", "exhausted", "sleep")):
        return (
            "Sounds like a lot hit you all at once, and running on fumes makes everything heavier. "
            "What's the main thing eating at your head right now—let's unpack just one piece of it."
        )

    # Random keyboard smash / gibberish (high consonant run or no common vowels)
    if len(words) == 1 and len(words[0]) >= 3 and words[0] not in {"bro", "hey", "hii", "yes", "nah", "why", "how", "name"} and not re.search(r"[aeiou]", words[0]):
        return (
            "Haha looks like your fingers just slipped across the keyboard there! "
            "Were you trying to type something real, or just poking me to see if I'm paying attention?"
        )

    if low in {"bro", "dude", "hey", "hi", "hii", "yo", "ayoo", "ayoo?"}:
        return (
            "Hey! Right here and wide awake—sounds like you're keeping it brief. "
            "How's your day actually shaping up so far, chill or chaotic?"
        )

    if any(g in low for g in ("hello", "welcome", "good morning", "good evening", "how your day")):
        return (
            "Hey, really glad to hear your voice—things are steady on my side. "
            "How's your own day been treating you so far?"
        )

    # Open invitation or memory-grounded recovery
    if "what you already know about them:" in (clinical_context or "").lower():
        for line in clinical_context.splitlines():
            if "what you already know about them:" in line.lower():
                fact_snippet = line.split(":", 1)[1].split(";")[0].strip()
                if fact_snippet and "starting a new conversation" not in fact_snippet.lower():
                    return (
                        f"I remember you mentioned {fact_snippet} earlier—how has things been going on that side? "
                        "Give me the real update, good or messy."
                    )

    return (
        "Okay, let me actually start clean—late evening cravings hit hard sometimes, so are you a filter-coffee, "
        "masala-chai, or street-snack person when you want to unwind?"
    )


def polish_reply_against_history(
    reply: str,
    user_text: str = "",
    history: List[Dict[str, Any]] | None = None,
    clinical_context: str = "",
    companion_name: str = "",
    user_display_name: str = "",
) -> str:
    """Prevent repetitive 'Man,'/'Bro,' openers, honor 'not man/bro' corrections, enforce fresh companion identity, and fix spacing."""
    cleaned = strip_thinking_and_cliches(reply or "")
    if not cleaned:
        return ""

    comp = (companion_name or "").strip()
    uname = (user_display_name or "").strip()
    if comp and _ASK_COMPANION_NAME_RE.search(user_text or "") and comp.lower() not in cleaned.lower():
        return f"I'm {comp}—that's the name you set for me right now. What's going on on your side today?"
    if comp and _claims_wrong_self_name(cleaned, companion_name=comp, user_display_name=uname):
        cleaned = re.sub(
            rf"(?i)\b(my\s+name['’]?s|my\s+name\s+is|i['’]?m|i\s+am|call\s+me)\s+{re.escape(uname)}\b",
            rf"\1 {comp}",
            cleaned,
        )
    if uname and uname.lower() not in {"guest", "guest space", "friend", "user"} and not re.search(r"(?i)\bmy\s+name\b", user_text or ""):
        cleaned = re.sub(rf"(?i),\s*{re.escape(uname)}\s*([.!?])", r"\1", cleaned)
        cleaned = re.sub(rf"(?i)^{re.escape(uname)}[,!\s]+", "", cleaned).strip()
        if cleaned and cleaned[0].islower():
            cleaned = cleaned[0].upper() + cleaned[1:]

    hist_list = history or []
    last_assistant = next(
        ((m.get("text") or "").strip() for m in reversed(hist_list) if m.get("role") != "user" and (m.get("text") or "").strip()),
        "",
    )
    user_history_text = " ".join(
        (m.get("text") or "") for m in hist_list[-8:] if m.get("role") == "user"
    )
    combined_user = f"{user_history_text} {user_text or ''} {clinical_context or ''}"
    rejected_slang = bool(_NOT_MAN_BRO_RE.search(combined_user))
    prev_used_slang = bool(_LEADING_SLANG_RE.match(last_assistant))

    # Strip repetitive "Man,"/"Bro,"/"Dude," openers (never allow repeating, or uninvited "Man,")
    if _LEADING_SLANG_RE.match(cleaned) and (rejected_slang or prev_used_slang or cleaned[:4].lower().startswith("man")):
        stripped = _LEADING_SLANG_RE.sub("", cleaned, count=1).strip()
        if stripped:
            cleaned = stripped[0].upper() + stripped[1:]

    if rejected_slang:
        cleaned = re.sub(r"(?i),?\s*\b(?:man|bro|dude)\b(?=[,.\s!?]|$)", "", cleaned)
        cleaned = re.sub(r"\s+([,.!?])", r"\1", cleaned)
        cleaned = re.sub(r"\s+", " ", cleaned).strip()

    # Strip repeated canned closing sentences copied from the last assistant turn
    if last_assistant:
        prev_sents = {s.strip().lower() for s in re.split(r"(?<=[.!?])\s+", last_assistant) if len(s.strip().split()) >= 3}
        curr_sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+", cleaned) if s.strip()]
        if len(curr_sents) >= 2:
            kept = [
                s for s in curr_sents
                if s.lower() not in prev_sents and "if you want to chat, laugh" not in s.lower()
            ]
            if kept and len(kept) < len(curr_sents):
                cleaned = " ".join(kept)

    # If the sanitized remainder STILL degenerates into an empty cliché loop, rewrite meaningfully
    if _is_canned_filler(cleaned):
        return build_smart_fallback_reply(user_text, hist_list, clinical_context)

    return cleaned


def normalize_text_for_indian_english_speech(text: str) -> str:
    """Preserve natural contractions and conversational pauses so Svara-TTS sounds human, never robotic."""
    if not text:
        return ""
    cleaned = strip_thinking_and_cliches(text)
    cleaned = cleaned.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    cleaned = re.sub(r"[*_#`~\[\]]", "", cleaned)
    # Turn em-dash/en-dash into a gentle comma breath pause inside a single pass
    cleaned = re.sub(r"\s*[—–]+\s*", ", ", cleaned)
    cleaned = cleaned.replace("%", " percent ").replace("&", " and ").replace("+", " plus ")

    replacements = {
        r"\b14416\b": "one four four one six",
        r"\b24/7\b": "twenty four seven",
        r"\b1st\b": "first",
        r"\b2nd\b": "second",
        r"\b3rd\b": "third",
        r"\bc'mon\b": "come on",
        r"\bbtw\b": "by the way",
        r"\bidk\b": "I don't know",
        r"\btbh\b": "to be honest",
        r"\bu\b": "you",
        r"\bur\b": "your",
    }
    for pat, word in replacements.items():
        cleaned = re.sub(pat, word, cleaned, flags=re.IGNORECASE)

    cleaned = re.sub(r"\s*,\s*,+", ",", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned
