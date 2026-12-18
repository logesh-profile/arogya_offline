"""Offline CPU Faster-Whisper Small (INT8) STT operating purely in RAM (0 MB GPU VRAM)."""

from __future__ import annotations

import io
import os
from pathlib import Path
import threading
import time
from typing import Any, Dict, Optional

import numpy as np

from app.config import settings

_INDIAN_ENGLISH_PROMPT = (
    "Natural Indian English conversation about work, college, family, exams, viva, sleep, "
    "mood, feelings, and everyday life. Contractions like I'm, don't, you're, yaar, bro."
)
_HALLUCINATIONS = {
    "you", "thank you", "you you", "thanks for watching", "thank you for watching",
    "subtitles by", "amara.org", "subscribe", "silence", "[silence]", "[music]", "[applause]",
}


def decode_audio_bytes_to_float32_16k(audio_bytes: bytes) -> np.ndarray:
    """
    Decode WAV, WebM/Opus, OGG, or MP3 bytes purely in RAM into mono 16 kHz float32 ndarray.
    Uses PyAV (bundled with faster-whisper) with soundfile fallback — zero temp disk files.
    """
    if not audio_bytes or len(audio_bytes) < 200:
        return np.zeros(0, dtype=np.float32)

    try:
        from faster_whisper.audio import decode_audio

        audio = decode_audio(io.BytesIO(audio_bytes), sampling_rate=16000)
        return np.asarray(audio, dtype=np.float32)
    except Exception:
        pass

    import soundfile as sf

    data, sr = sf.read(io.BytesIO(audio_bytes), dtype="float32", always_2d=False)
    if data.ndim > 1:
        data = np.mean(data, axis=1)
    if sr != 16000 and len(data) > 0:
        target_len = max(1, int(round(len(data) * (16000.0 / sr))))
        x_old = np.linspace(0, len(data) - 1, num=len(data))
        x_new = np.linspace(0, len(data) - 1, num=target_len)
        data = np.interp(x_new, x_old, data).astype(np.float32)
    return data


def pcm16_bytes_to_float32(pcm_bytes: bytes) -> np.ndarray:
    """Convert raw 16 kHz mono 16-bit PCM bytes directly to normalized float32 ndarray."""
    if not pcm_bytes:
        return np.zeros(0, dtype=np.float32)
    return np.frombuffer(pcm_bytes, dtype=np.int16).astype(np.float32) / 32768.0


class LocalWhisperSTT:
    """Thread-safe CPU INT8 Faster-Whisper singleton with local models/ pre-bundling."""

    def __init__(self) -> None:
        self._model: Any = None
        self._lock = threading.Lock()
        self._load_seconds: Optional[float] = None
        self._error: Optional[str] = None
        self._resolved_source: str = ""

    def _model_source(self) -> str:
        bundled_small = settings.models_dir / "whisper-small"
        if (bundled_small / "model.bin").is_file():
            return str(bundled_small)
        return settings.whisper_model_size

    def is_bundled_locally(self) -> bool:
        return (settings.models_dir / "whisper-small" / "model.bin").is_file()

    def status(self) -> Dict[str, Any]:
        return {
            "loaded": self._model is not None,
            "bundled_small_present": self.is_bundled_locally(),
            "device": settings.whisper_device,
            "compute_type": settings.whisper_compute_type,
            "source": self._resolved_source or self._model_source(),
            "load_seconds": self._load_seconds,
            "error": self._error,
        }

    def warmup(self) -> bool:
        if self._model is not None:
            return True
        with self._lock:
            if self._model is not None:
                return True
            try:
                from faster_whisper import WhisperModel
                from app.utils_cuda import ensure_cuda_dlls_loaded, get_free_vram_mib

                t0 = time.perf_counter()
                src = self._model_source()
                threads = max(2, min(8, os.cpu_count() or 4))

                req_dev = (settings.whisper_device or "auto").strip().lower()
                ctype = settings.whisper_compute_type

                if req_dev == "auto":
                    free_mib = get_free_vram_mib()
                    dev = "cuda" if (ensure_cuda_dlls_loaded() and (free_mib is not None and free_mib >= 1000)) else "cpu"
                elif req_dev == "cuda":
                    ensure_cuda_dlls_loaded()
                    dev = "cuda"
                else:
                    dev = req_dev

                try:
                    self._model = WhisperModel(
                        src,
                        device=dev,
                        compute_type=ctype,
                        cpu_threads=threads,
                        local_files_only=self.is_bundled_locally(),
                    )
                    # Pre-compile kernels on 0.25s silence so first real speech is sub-second
                    list(self._model.transcribe(np.zeros(4000, dtype=np.float32), language="en", beam_size=1, vad_filter=False)[0])
                except Exception as gpu_exc:
                    if dev == "cuda":
                        print(f"[!] CUDA Whisper init failed ({gpu_exc}); falling back to CPU int8.")
                        dev = "cpu"
                        self._model = WhisperModel(
                            src,
                            device="cpu",
                            compute_type="int8",
                            cpu_threads=threads,
                            local_files_only=self.is_bundled_locally(),
                        )
                    else:
                        raise
                print(f"[+] Local STT loaded ({src}, device={dev}, compute={ctype}) in {time.perf_counter() - t0:.2f}s")
                self._resolved_source = src
                self._load_seconds = round(time.perf_counter() - t0, 2)
                self._error = None
                print(
                    f"[+] Offline STT loaded ({src}, {settings.whisper_device}/{settings.whisper_compute_type}) "
                    f"in {self._load_seconds}s"
                )
                return True
            except Exception as exc:
                self._error = str(exc)
                print(f"[!] Offline STT load error: {exc}")
                return False

    def transcribe_float32(self, audio_f32: np.ndarray) -> str:
        """Transcribe 16 kHz mono float32 audio array synchronously on CPU."""
        if audio_f32.size < 3200:  # < 200 ms
            return ""
        rms = float(np.sqrt(np.mean(audio_f32 * audio_f32)))
        if rms < 0.0018:
            return ""
        if not self.warmup():
            return ""

        with self._lock:
            try:
                segments, _ = self._model.transcribe(
                    audio_f32,
                    language="en",
                    beam_size=1,
                    vad_filter=False,
                    condition_on_previous_text=False,
                    initial_prompt=_INDIAN_ENGLISH_PROMPT,
                )
                text = " ".join(seg.text.strip() for seg in segments if seg.text).strip()
            except RuntimeError as exc:
                if "out of memory" in str(exc).lower() and (settings.whisper_device or "auto") != "cpu":
                    from faster_whisper import WhisperModel
                    print(f"[!] Whisper CUDA OOM ({exc}); switching STT to CPU int8.")
                    self._model = WhisperModel(
                        self._model_source(),
                        device="cpu",
                        compute_type="int8",
                        cpu_threads=max(2, min(8, os.cpu_count() or 4)),
                        local_files_only=self.is_bundled_locally(),
                    )
                    segments, _ = self._model.transcribe(
                        audio_f32,
                        language="en",
                        beam_size=1,
                        vad_filter=False,
                        condition_on_previous_text=False,
                        initial_prompt=_INDIAN_ENGLISH_PROMPT,
                    )
                    text = " ".join(seg.text.strip() for seg in segments if seg.text).strip()
                else:
                    raise

        clean_low = text.lower().strip(" .,!?-")
        words = clean_low.split()
        if not clean_low or clean_low in _HALLUCINATIONS or (words and all(w == "you" for w in words)):
            return ""
        return text

    def transcribe_pcm16(self, pcm_bytes: bytes) -> str:
        return self.transcribe_float32(pcm16_bytes_to_float32(pcm_bytes))

    def transcribe_audio_bytes(self, audio_bytes: bytes) -> str:
        return self.transcribe_float32(decode_audio_bytes_to_float32_16k(audio_bytes))


local_stt = LocalWhisperSTT()
