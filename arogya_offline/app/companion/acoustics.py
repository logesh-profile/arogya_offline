"""CPU-only NumPy Acoustic Biomarker DSP & Tone Classifier (0 MB GPU VRAM)."""

from __future__ import annotations

from typing import Any, Dict

import numpy as np

EMOTION_FACE_MAP = {
    "sad": {"listen": "caring", "speak": "love"},
    "concerned": {"listen": "concerned", "speak": "calm"},
    "frustrated": {"listen": "concerned", "speak": "calm"},
    "anxious": {"listen": "concerned", "speak": "calm"},
    "sleepy": {"listen": "sleepy", "speak": "caring"},
    "exhausted": {"listen": "sleepy", "speak": "caring"},
    "thinking": {"listen": "thinking", "speak": "happy"},
    "calm": {"listen": "calm", "speak": "caring"},
    "happy": {"listen": "happy", "speak": "excited"},
    "excited": {"listen": "happy", "speak": "excited"},
}


def extract_acoustic_features(
    audio_f32: np.ndarray,
    sample_rate: int = 16000,
    transcript: str = "",
) -> Dict[str, Any]:
    """Extract RMS energy, pause ratio, pitch semitone std, speech rate (syllables/s), and vocal pace on CPU."""
    if audio_f32.size == 0:
        return {
            "duration": 0.0,
            "rms_energy": 0.0,
            "pause_ratio": 1.0,
            "pitch_semitone_std": None,
            "speech_rate_sps": 0.0,
            "speech_rate_wpm": 0,
            "bpm": 66,
            "is_valid_speech": False,
        }

    duration = round(float(audio_f32.size) / float(sample_rate), 2)
    rms = float(np.sqrt(np.mean(audio_f32 * audio_f32)))

    # 30ms frame energy for pause ratio
    frame_len = max(1, int(0.03 * sample_rate))
    n_frames = audio_f32.size // frame_len
    pause_ratio = 0.0
    frame_rms = np.zeros(0, dtype=np.float32)
    if n_frames > 0:
        frames = audio_f32[: n_frames * frame_len].reshape(n_frames, frame_len)
        frame_rms = np.sqrt(np.mean(frames * frames, axis=1))
        silent_frames = int(np.sum(frame_rms < max(0.008, rms * 0.25)))
        pause_ratio = round(silent_frames / float(n_frames), 3)

    # Lightweight autocorrelation F0 estimation across voiced frames (80Hz - 340Hz)
    f0_vals = []
    min_lag = int(sample_rate / 340.0)
    max_lag = int(sample_rate / 80.0)
    step_samples = max(1, int(0.04 * sample_rate))
    win_samples = max(max_lag * 2, int(0.05 * sample_rate))

    for start in range(0, max(0, audio_f32.size - win_samples), step_samples):
        seg = audio_f32[start : start + win_samples]
        seg_rms = float(np.sqrt(np.mean(seg * seg)))
        if seg_rms < 0.012:
            continue
        seg_zero = seg - np.mean(seg)
        corr = np.correlate(seg_zero, seg_zero, mode="full")[len(seg_zero) - 1 :]
        if corr[0] <= 1e-8:
            continue
        norm_corr = corr[min_lag:max_lag] / corr[0]
        if norm_corr.size == 0:
            continue
        best_idx = int(np.argmax(norm_corr))
        if norm_corr[best_idx] > 0.42:
            lag = min_lag + best_idx
            f0_vals.append(float(sample_rate) / float(lag))

    semitone_std = None
    if len(f0_vals) >= 4:
        f0_arr = np.asarray(f0_vals, dtype=np.float32)
        med = float(np.median(f0_arr))
        if med > 0:
            semitones = 12.0 * np.log2(f0_arr / med)
            semitone_std = round(float(np.std(semitones)), 2)

    # Estimate syllable-onset speech rate (syllables/sec across voiced duration) on CPU
    speech_rate_sps = 0.0
    voiced_s = max(0.25, duration * (1.0 - pause_ratio))
    if rms >= 0.008 and audio_f32.size >= int(0.25 * sample_rate):
        hop = max(1, int(0.02 * sample_rate))  # 20ms envelope (~50 Hz)
        env_n = audio_f32.size // hop
        if env_n >= 5:
            env = np.sqrt(np.mean(audio_f32[: env_n * hop].reshape(env_n, hop) ** 2, axis=1))
            thresh = max(0.010, float(np.percentile(env, 45)) * 1.15, rms * 0.42)
            syllable_peaks = 0
            last_peak = -5  # min ~100ms between syllable nuclei
            for idx in range(1, env_n - 1):
                if env[idx] >= thresh and env[idx] >= env[idx - 1] and env[idx] > env[idx + 1]:
                    if (idx - last_peak) >= 5:
                        syllable_peaks += 1
                        last_peak = idx
            speech_rate_sps = round(min(9.0, syllable_peaks / voiced_s), 2)

    words_n = len((transcript or "").split())
    speech_rate_wpm = int(round((words_n / (voiced_s / 60.0)))) if words_n > 0 else int(round(speech_rate_sps * 40.0))

    # Derive calm-vs-arousal BPM estimate cleanly from speech energy & pause density
    arousal = min(1.0, max(0.0, (rms * 7.5) + ((1.0 - pause_ratio) * 0.3)))
    bpm = int(round(62 + arousal * 28))

    return {
        "duration": duration,
        "rms_energy": round(rms, 4),
        "pause_ratio": pause_ratio,
        "pitch_semitone_std": semitone_std,
        "speech_rate_sps": speech_rate_sps,
        "speech_rate_wpm": speech_rate_wpm,
        "bpm": bpm,
        "is_valid_speech": bool(duration >= 0.35 and rms >= 0.008),
    }


def classify_voice_emotion(features: Dict[str, Any], transcript: str = "") -> Dict[str, str]:
    """Tone-first emotional state & co-regulation avatar tagger."""
    rms = float(features.get("rms_energy") or 0.0)
    pause = float(features.get("pause_ratio") or 0.0)
    std = features.get("pitch_semitone_std")
    valid = bool(features.get("is_valid_speech"))
    low = (transcript or "").lower()

    if valid and rms < 0.020 and pause > 0.42:
        state = "exhausted"
    elif valid and std is not None and std < 1.1 and pause > 0.30:
        state = "sad"
    elif valid and rms > 0.095 and std is not None and std > 2.6:
        state = "excited" if any(w in low for w in ("great", "awesome", "happy", "haha", "yay")) else "anxious"
    elif any(w in low for w in ("stress", "anxious", "worried", "panic", "viva", "exam", "deadline")):
        state = "anxious"
    elif any(w in low for w in ("tired", "exhausted", "sleepy", "drained")):
        state = "exhausted"
    elif any(w in low for w in ("sad", "lonely", "down", "hurt", "cry")):
        state = "sad"
    elif any(w in low for w in ("happy", "awesome", "haha", "great", "good")):
        state = "happy"
    else:
        state = "calm"

    faces = EMOTION_FACE_MAP.get(state, {"listen": "calm", "speak": "caring"})
    label_map = {
        "exhausted": "Tired & Low Energy",
        "sad": "Soft & Heavy",
        "anxious": "Tense & Fast",
        "excited": "Bright & Expressive",
        "happy": "Warm & Upbeat",
        "calm": "Calm & Steady",
    }
    return {
        "emotion": state,
        "tone_label": label_map.get(state, "Calm & Steady"),
        "listening_face": faces["listen"],
        "speaking_face": faces["speak"],
    }
