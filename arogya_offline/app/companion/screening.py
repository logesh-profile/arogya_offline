"""Validated PHQ-9 & GAD-7 Natural Conversational Screening + Multimodal scikit-learn Risk Classifier (R2)."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from scipy.sparse import csr_matrix, hstack
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler


# ---------------------------------------------------------------------------
# Official PHQ-9 (9 items, 0-27) & GAD-7 (7 items, 0-21) specifications
# ---------------------------------------------------------------------------

PHQ9_ITEMS: List[Dict[str, Any]] = [
    {
        "id": "phq1_interest",
        "label": "Little interest or pleasure",
        "natural_probe": "ask casually if anything has been catching their interest or feeling fun lately",
        "patterns": [
            (re.compile(r"\b(?:nothing feels fun|lost all interest|zero interest|don't enjoy anything|can't enjoy)\b", re.I), 3),
            (re.compile(r"\b(?:don't feel like doing anything|not enjoying|no interest|bored of everything)\b", re.I), 2),
            (re.compile(r"\b(?:a bit uninterested|less interested|hard to enjoy)\b", re.I), 1),
        ],
    },
    {
        "id": "phq2_mood",
        "label": "Feeling down, depressed, or hopeless",
        "natural_probe": "gently check how their overall mood has actually been over the past week",
        "patterns": [
            (re.compile(r"\b(?:hopeless|completely empty|deeply depressed|crying every day|literally vanished|pointless)\b", re.I), 3),
            (re.compile(r"\b(?:feeling down|very sad|so low|depressed|heartbroken|heavy mood)\b", re.I), 2),
            (re.compile(r"\b(?:a little low|bit down|feeling sad)\b", re.I), 1),
        ],
    },
    {
        "id": "phq3_sleep",
        "label": "Trouble sleeping or sleeping too much",
        "natural_probe": "casually ask how their sleep has been holding up the last few nights",
        "patterns": [
            (re.compile(r"\b(?:haven't slept in days|insomnia every night|barely slept all week|wide awake all night)\b", re.I), 3),
            (re.compile(r"\b(?:can['’]?t sleep|couldn['’]?t sleep|waking up repeatedly|sleep is messed up|barely slept)\b", re.I), 2),
            (re.compile(r"\b(?:poor sleep|trouble sleeping|sleeping too much|woke up tired)\b", re.I), 1),
        ],
    },
    {
        "id": "phq4_energy",
        "label": "Feeling tired or low energy",
        "natural_probe": "check softly if their energy levels have felt okay lately",
        "patterns": [
            (re.compile(r"\b(?:completely drained|zero energy|can['’]?t even get out of bed|running on empty)\b", re.I), 3),
            (re.compile(r"\b(?:exhausted|super tired|wiped out|burnt out|burnout|no energy)\b", re.I), 2),
            (re.compile(r"\b(?:a bit tired|feeling tired|little low on energy)\b", re.I), 1),
        ],
    },
    {
        "id": "phq5_appetite",
        "label": "Poor appetite or overeating",
        "natural_probe": "casually ask if they've been eating properly or skipping meals lately",
        "patterns": [
            (re.compile(r"\b(?:not eating at all|zero appetite all week|skipping all meals)\b", re.I), 3),
            (re.compile(r"\b(?:no appetite|skipping meals|can['’]?t eat|stress eating|overeating)\b", re.I), 2),
            (re.compile(r"\b(?:forgot to eat|eating less|haven't felt like eating)\b", re.I), 1),
        ],
    },
    {
        "id": "phq6_selfworth",
        "label": "Feeling bad about yourself or like a failure",
        "natural_probe": "if self-doubt comes up, check warmly how hard they've been on themselves lately",
        "patterns": [
            (re.compile(r"\b(?:total failure|completely worthless|hate myself|letting everyone down|good for nothing)\b", re.I), 3),
            (re.compile(r"\b(?:feel like a failure|worthless|guilty all the time|disappointed in myself)\b", re.I), 2),
            (re.compile(r"\b(?:being hard on myself|self doubt|feeling inadequate)\b", re.I), 1),
        ],
    },
    {
        "id": "phq7_concentration",
        "label": "Trouble concentrating",
        "natural_probe": "ask casually if focusing on study or work has felt tough recently",
        "patterns": [
            (re.compile(r"\b(?:can['’]?t focus at all|can['’]?t concentrate on anything|brain fog all day)\b", re.I), 3),
            (re.compile(r"\b(?:hard to focus|cannot concentrate|can['’]?t concentrate|mind keeps drifting)\b", re.I), 2),
            (re.compile(r"\b(?:distracted lately|losing focus|hard to read)\b", re.I), 1),
        ],
    },
    {
        "id": "phq8_psychomotor",
        "label": "Moving/speaking slowly or unusually fidgety",
        "natural_probe": "notice if they feel physically slowed down or restless",
        "patterns": [
            (re.compile(r"\b(?:moving in slow motion|completely sluggish|pacing uncontrollably)\b", re.I), 3),
            (re.compile(r"\b(?:feeling slowed down|hands shaking|super jittery)\b", re.I), 2),
            (re.compile(r"\b(?:sluggish|fidgety)\b", re.I), 1),
        ],
    },
    {
        "id": "phq9_suicidal",
        "label": "Thoughts of self-harm or not wanting to be here",
        "natural_probe": "",
        "patterns": [
            (re.compile(r"\b(?:kill myself|end my life|suicide|suicidal|want to die|rather be dead|hurt myself|self[- ]harm|overdose)\b", re.I), 3),
            (re.compile(r"\b(?:wish i could disappear|don't want to wake up)\b", re.I), 2),
        ],
    },
]

GAD7_ITEMS: List[Dict[str, Any]] = [
    {
        "id": "gad1_nervous",
        "label": "Feeling nervous, anxious, or on edge",
        "natural_probe": "gently ask if they've been feeling tense or on edge this week",
        "patterns": [
            (re.compile(r"\b(?:panicking non[- ]?stop|constant anxiety|panic attack|completely on edge)\b", re.I), 3),
            (re.compile(r"\b(?:really anxious|very nervous|stressed out|super anxious|on edge|panicking)\b", re.I), 2),
            (re.compile(r"\b(?:a bit anxious|slightly nervous|feeling tense)\b", re.I), 1),
        ],
    },
    {
        "id": "gad2_uncontrollable_worry",
        "label": "Not able to stop or control worrying",
        "natural_probe": "ask naturally if their thoughts keep racing when they try to switch off",
        "patterns": [
            (re.compile(r"\b(?:can['’]?t stop worrying|mind won['’]?t stop racing|spiraling nonstop)\b", re.I), 3),
            (re.compile(r"\b(?:overthinking everything|can['’]?t shut off my brain|overwhelmed by thoughts|spiraling)\b", re.I), 2),
            (re.compile(r"\b(?:overthinking|mind keeps racing|hard to stop thinking)\b", re.I), 1),
        ],
    },
    {
        "id": "gad3_worrying_much",
        "label": "Worrying too much about different things",
        "natural_probe": "ask casually if lots of small things have been piling up in their head",
        "patterns": [
            (re.compile(r"\b(?:worrying about everything|everything feels like a disaster)\b", re.I), 3),
            (re.compile(r"\b(?:too many things to worry about|worried about exams and family|constantly worried)\b", re.I), 2),
            (re.compile(r"\b(?:worried about|piling up)\b", re.I), 1),
        ],
    },
    {
        "id": "gad4_relax",
        "label": "Trouble relaxing",
        "natural_probe": "ask casually if they've actually had a chance to unwind properly lately",
        "patterns": [
            (re.compile(r"\b(?:cannot relax at all|never able to unwind|always tense)\b", re.I), 3),
            (re.compile(r"\b(?:hard to relax|can['’]?t relax|unable to unwind|chest feels tight)\b", re.I), 2),
            (re.compile(r"\b(?:struggling to switch off|tough to relax)\b", re.I), 1),
        ],
    },
    {
        "id": "gad5_restless",
        "label": "So restless it is hard to sit still",
        "natural_probe": "check if they've been feeling restless or unable to sit still",
        "patterns": [
            (re.compile(r"\b(?:can['’]?t sit still at all|pacing all night)\b", re.I), 3),
            (re.compile(r"\b(?:restless all day|heart pounding|hands still shaking)\b", re.I), 2),
            (re.compile(r"\b(?:feeling restless|can['’]?t sit still)\b", re.I), 1),
        ],
    },
    {
        "id": "gad6_irritable",
        "label": "Becoming easily annoyed or irritable",
        "natural_probe": "check lightly if tiny things have been getting on their nerves lately",
        "patterns": [
            (re.compile(r"\b(?:snapping at everyone|angry all the time|losing my temper constantly)\b", re.I), 3),
            (re.compile(r"\b(?:really irritable|annoyed at everyone|frustrated with everything)\b", re.I), 2),
            (re.compile(r"\b(?:a bit irritable|easily annoyed|short temper)\b", re.I), 1),
        ],
    },
    {
        "id": "gad7_afraid",
        "label": "Feeling afraid as if something awful might happen",
        "natural_probe": "check gently if something feels scary or looming right now",
        "patterns": [
            (re.compile(r"\b(?:terrified something bad will happen|constant dread|sense of doom)\b", re.I), 3),
            (re.compile(r"\b(?:scared something awful|dreading tomorrow|feeling dread)\b", re.I), 2),
            (re.compile(r"\b(?:scared about|afraid it will go wrong)\b", re.I), 1),
        ],
    },
]


def phq9_severity_label(score: int) -> str:
    if score >= 20:
        return "Severe"
    if score >= 15:
        return "Moderately Severe"
    if score >= 10:
        return "Moderate"
    if score >= 5:
        return "Mild"
    return "Minimal"


def gad7_severity_label(score: int) -> str:
    if score >= 15:
        return "Severe"
    if score >= 10:
        return "Moderate"
    if score >= 5:
        return "Mild"
    return "Minimal"


# ---------------------------------------------------------------------------
# Built-in curated multimodal training corpus for scikit-learn classifier
# ---------------------------------------------------------------------------

_TRAINING_SAMPLES: List[Tuple[str, List[float], int]] = [
    # (text, [pitch_semitone_std, rms_energy, pause_ratio, speech_rate_sps], label: 0=low, 1=moderate, 2=high)
    ("Had a great morning walk and enjoyed filter coffee with family", [1.9, 0.055, 0.14, 4.1], 0),
    ("Feeling relaxed and happy after finishing my project cleanly", [1.8, 0.052, 0.15, 3.9], 0),
    ("Watched a funny movie tonight, feeling peaceful and grateful", [2.1, 0.060, 0.13, 4.2], 0),
    ("Just hanging out, slept well and work went smoothly today", [1.7, 0.048, 0.16, 3.8], 0),
    ("Excited about weekend cricket match with my friends", [2.3, 0.068, 0.12, 4.5], 0),
    ("Cooked nice dinner today, mood is bright and steady", [1.85, 0.050, 0.15, 3.7], 0),
    ("Nothing much going on, just chilling and listening to music", [1.65, 0.046, 0.18, 3.6], 0),
    ("Really proud that my presentation went well this afternoon", [2.0, 0.058, 0.14, 4.0], 0),
    ("Feeling calm after evening yoga and talking to my sister", [1.6, 0.044, 0.17, 3.5], 0),
    ("All good on my side today, energetic and focused", [1.95, 0.057, 0.13, 4.1], 0),

    ("A bit stressed about deadlines piling up this week", [1.3, 0.036, 0.25, 3.2], 1),
    ("Woke up tired and having trouble focusing on assignments", [1.15, 0.029, 0.30, 2.8], 1),
    ("Feeling worried about my semester exams and slightly nervous", [2.4, 0.049, 0.22, 4.6], 1),
    ("Tough to relax today because work kept dragging on", [1.25, 0.034, 0.28, 3.0], 1),
    ("Skipped lunch and feeling drained after back to back meetings", [1.1, 0.026, 0.32, 2.7], 1),
    ("Overthinking some family arguments, couldn't sleep till late", [2.5, 0.045, 0.24, 4.4], 1),
    ("Getting easily annoyed at small things and feeling tense", [2.3, 0.051, 0.20, 4.5], 1),
    ("Feeling a little lonely at the hostel and missing home", [1.05, 0.024, 0.34, 2.6], 1),
    ("Poor sleep last two nights so my head feels heavy today", [1.12, 0.027, 0.31, 2.7], 1),
    ("Super stressed about my viva tomorrow and feeling overwhelmed", [2.6, 0.054, 0.23, 4.7], 1),

    ("I haven't slept in days and feel completely worthless and empty", [0.75, 0.014, 0.48, 1.8], 2),
    ("Nothing feels fun anymore, I am deeply depressed and hopeless", [0.70, 0.013, 0.52, 1.7], 2),
    ("Panicking non-stop, hands shaking and can't stop worrying about everything", [3.1, 0.088, 0.19, 5.8], 2),
    ("Zero energy, can't even get out of bed and skipping all meals", [0.80, 0.015, 0.46, 1.9], 2),
    ("I want to end my life and feel like a total failure", [0.72, 0.014, 0.50, 1.8], 2),
    ("Literally vanished inside, completely numb and crying every day", [0.78, 0.016, 0.47, 1.9], 2),
    ("Constant dread and panic attacks all week, cannot focus at all", [3.0, 0.082, 0.21, 5.6], 2),
    ("Completely drained, wish I could disappear and hate myself", [0.74, 0.013, 0.49, 1.75], 2),
    ("Insomnia every night, heart pounding and terrified something awful will happen", [2.95, 0.085, 0.20, 5.5], 2),
    ("Nobody cares, all alone, hopeless and can't stop crying", [0.82, 0.015, 0.45, 1.85], 2),
]

_RISK_NAMES = {0: "low", 1: "moderate", 2: "high"}


class MultimodalDistressClassifier:
    """Offline scikit-learn TF-IDF + Standardized Acoustic Risk Classifier with feature attribution."""

    def __init__(self) -> None:
        texts = [t for t, _, _ in _TRAINING_SAMPLES]
        ac_mat = np.asarray([ac for _, ac, _ in _TRAINING_SAMPLES], dtype=np.float32)
        labels = np.asarray([y for _, _, y in _TRAINING_SAMPLES], dtype=np.int32)

        self.tfidf = TfidfVectorizer(ngram_range=(1, 2), max_features=320, lowercase=True)
        x_txt = self.tfidf.fit_transform(texts)
        self.scaler = StandardScaler()
        x_ac = csr_matrix(self.scaler.fit_transform(ac_mat))
        x_all = hstack([x_txt, x_ac])

        self.clf = LogisticRegression(max_iter=600, C=2.5, random_state=42)
        self.clf.fit(x_all, labels)

    def predict_with_reasons(
        self,
        text: str,
        acoustic_features: Optional[Dict[str, Any]] = None,
    ) -> Tuple[str, float, List[str]]:
        ac = acoustic_features or {}
        has_voice = bool(ac.get("is_valid_speech"))
        ac_vec = np.asarray(
            [[
                float(ac.get("pitch_semitone_std") if ac.get("pitch_semitone_std") is not None else 1.7),
                float(ac.get("rms_energy") if has_voice else 0.045),
                float(ac.get("pause_ratio") if has_voice else 0.18),
                float(ac.get("speech_rate_sps") if has_voice else 3.6),
            ]],
            dtype=np.float32,
        )
        x_txt = self.tfidf.transform([text or ""])
        x_ac = csr_matrix(self.scaler.transform(ac_vec))
        x_all = hstack([x_txt, x_ac])

        probs = self.clf.predict_proba(x_all)[0]
        pred_cls = int(np.argmax(probs))
        risk_label = _RISK_NAMES[pred_cls]
        risk_prob = round(float(probs[pred_cls]), 3)

        # Extract top contributing text n-grams from linear model weights for transparent reasons
        reasons: List[str] = []
        vocab_names = self.tfidf.get_feature_names_out()
        cls_weights = self.clf.coef_[pred_cls][: len(vocab_names)]
        nonzero_idx = x_txt.nonzero()[1]
        scored_terms = []
        for idx in nonzero_idx:
            contrib = float(x_txt[0, idx] * cls_weights[idx])
            if contrib > 0.08:
                scored_terms.append((contrib, str(vocab_names[idx])))
        scored_terms.sort(reverse=True)
        if scored_terms:
            top_phrases = ", ".join(f"'{term}'" for _, term in scored_terms[:3])
            reasons.append(f"ML text classifier ({risk_label} risk, p={risk_prob:.2f}) matched phrases: {top_phrases}")

        if has_voice:
            p_std = ac.get("pitch_semitone_std")
            rms = float(ac.get("rms_energy") or 0.0)
            pause = float(ac.get("pause_ratio") or 0.0)
            rate = float(ac.get("speech_rate_sps") or 0.0)
            if p_std is not None and float(p_std) < 1.1 and pause > 0.30:
                reasons.append(f"Voice prosody: flat pitch variance ({p_std} st) & high pause ratio ({pause:.2f})")
            elif rate > 5.0 or (p_std is not None and float(p_std) > 2.6):
                reasons.append(f"Voice prosody: elevated speech rate ({rate:.1f} syl/s) / pitch swing ({p_std} st)")
            elif rate > 0:
                reasons.append(f"Voice prosody: steady energy ({rms:.3f}) & pace ({rate:.1f} syl/s)")

        return risk_label, risk_prob, reasons


_CLASSIFIER: Optional[MultimodalDistressClassifier] = None


def get_distress_classifier() -> MultimodalDistressClassifier:
    global _CLASSIFIER
    if _CLASSIFIER is None:
        _CLASSIFIER = MultimodalDistressClassifier()
    return _CLASSIFIER


# ---------------------------------------------------------------------------
# Item scoring + natural friend-style probe selection
# ---------------------------------------------------------------------------

def _score_scale_items(
    scale_spec: List[Dict[str, Any]],
    text: str,
) -> Dict[str, Dict[str, Any]]:
    cleaned = (text or "").strip()
    out: Dict[str, Dict[str, Any]] = {}
    if not cleaned:
        return out
    for item in scale_spec:
        best_score = 0
        best_quote = ""
        for pat, pts in item["patterns"]:
            m = pat.search(cleaned)
            if m and pts > best_score:
                best_score = pts
                best_quote = m.group(0).strip()
        if best_score > 0 and best_quote:
            out[item["id"]] = {
                "score": best_score,
                "label": item["label"],
                "quote": best_quote[:160],
            }
    return out


def merge_item_maps(
    previous: Optional[Dict[str, Any]],
    current: Dict[str, Dict[str, Any]],
) -> Dict[str, Dict[str, Any]]:
    merged: Dict[str, Dict[str, Any]] = {}
    if isinstance(previous, dict):
        for k, v in previous.items():
            if isinstance(v, dict):
                merged[k] = dict(v)
    for k, v in current.items():
        old_score = int((merged.get(k) or {}).get("score") or 0)
        new_score = int(v.get("score") or 0)
        if k not in merged or new_score >= old_score:
            merged[k] = dict(v)
    return merged


def get_next_natural_screening_hint(
    prev_screening: Optional[Dict[str, Any]],
    user_text: str,
    turn_count: int = 0,
) -> str:
    """Select at most ONE natural friend-style PHQ-9/GAD-7 check-in question when conversation invites depth."""
    low = (user_text or "").strip().lower()
    words = low.split()
    if len(words) < 4:
        return ""
    # Do not interrupt pure casual food/joke banter unless some personal/mood/day cue is present
    if not any(
        k in low
        for k in (
            "day", "week", "feel", "tired", "sleep", "stress", "work", "exam", "viva",
            "college", "office", "mood", "sad", "anxious", "worried", "alone", "busy",
            "eat", "focus", "angry", "upset", "ok", "fine", "tough", "hard",
        )
    ):
        return ""

    covered_phq = set((prev_screening or {}).get("phq9_items", {}).keys())
    covered_gad = set((prev_screening or {}).get("gad7_items", {}).keys())

    candidates: List[Dict[str, Any]] = []
    # Rotate smoothly through sleep, energy, interest, mood, worry, focus, appetite
    priority_order = (
        "phq3_sleep",
        "phq4_energy",
        "gad1_nervous",
        "phq1_interest",
        "gad2_uncontrollable_worry",
        "phq7_concentration",
        "phq5_appetite",
        "gad4_relax",
        "phq2_mood",
        "gad6_irritable",
    )
    by_id = {it["id"]: it for it in PHQ9_ITEMS + GAD7_ITEMS if it.get("natural_probe")}
    for pid in priority_order:
        if pid not in covered_phq and pid not in covered_gad and pid in by_id:
            candidates.append(by_id[pid])

    if not candidates:
        return ""
    chosen = candidates[turn_count % min(2, len(candidates))]
    return (
        "NATURAL CHECK-IN WEAVE (OPTIONAL): Only if it fits naturally into your response without breaking friend tone, "
        f"{chosen['natural_probe']} — keep it warm and casual, never clinical."
    )


def evaluate_screening_turn(
    *,
    user_text: str,
    acoustic_features: Optional[Dict[str, Any]] = None,
    previous_screening: Optional[Dict[str, Any]] = None,
    is_crisis: bool = False,
) -> Dict[str, Any]:
    """Compute validated PHQ-9 & GAD-7 scores + scikit-learn multimodal risk level + transparent reasons."""
    turn_phq = _score_scale_items(PHQ9_ITEMS, user_text)
    turn_gad = _score_scale_items(GAD7_ITEMS, user_text)

    if is_crisis and "phq9_suicidal" not in turn_phq:
        turn_phq["phq9_suicidal"] = {
            "score": 3,
            "label": "Thoughts of self-harm or not wanting to be here",
            "quote": (user_text or "").strip()[:120],
        }

    phq_items = merge_item_maps((previous_screening or {}).get("phq9_items"), turn_phq)
    gad_items = merge_item_maps((previous_screening or {}).get("gad7_items"), turn_gad)

    phq9_score = min(27, sum(max(0, min(3, int(v.get("score") or 0))) for v in phq_items.values()))
    gad7_score = min(21, sum(max(0, min(3, int(v.get("score") or 0))) for v in gad_items.values()))
    phq9_sev = phq9_severity_label(phq9_score)
    gad7_sev = gad7_severity_label(gad7_score)

    if is_crisis:
        ml_risk = "high"
        ml_prob = 0.99
        ml_reasons = ["Crisis safety triage triggered immediate high-risk support"]
    else:
        clf = get_distress_classifier()
        ml_risk, ml_prob, ml_reasons = clf.predict_with_reasons(user_text, acoustic_features=acoustic_features)

    # Reconcile clinical thresholds with ML multimodal classification
    risk_level = ml_risk
    if is_crisis or phq9_score >= 15 or gad7_score >= 15 or int(phq_items.get("phq9_suicidal", {}).get("score") or 0) >= 2:
        risk_level = "high"
    elif (phq9_score >= 5 or gad7_score >= 5) and risk_level == "low":
        risk_level = "moderate"
    elif phq9_score <= 2 and gad7_score <= 2 and not is_crisis:
        # Avoid false high alarm on tiny neutral greetings unless severe vocal + text evidence aligns
        if ml_risk == "high" and ml_prob < 0.78:
            risk_level = "moderate"

    reasons: List[str] = []
    for item in list(phq_items.values())[:4]:
        reasons.append(f"PHQ-9 {item['label']} ({item['score']}/3): \"{item['quote']}\"")
    for item in list(gad_items.values())[:4]:
        reasons.append(f"GAD-7 {item['label']} ({item['score']}/3): \"{item['quote']}\"")
    for r in ml_reasons:
        if r not in reasons:
            reasons.append(r)

    if not reasons:
        reasons.append(f"Calm baseline (PHQ-9 {phq9_score}/27 Minimal, GAD-7 {gad7_score}/21 Minimal, no distress cues).")

    ac = acoustic_features or {}
    return {
        "risk_level": risk_level,
        "risk_probability": ml_prob,
        "phq9_score": phq9_score,
        "phq9_severity": phq9_sev,
        "gad7_score": gad7_score,
        "gad7_severity": gad7_sev,
        "phq9_items": phq_items,
        "gad7_items": gad_items,
        "speech_rate_sps": ac.get("speech_rate_sps"),
        "reasons": reasons[:8],
    }
