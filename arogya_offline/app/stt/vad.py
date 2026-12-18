"""CPU-only Silero VAD v6 streaming detector (0 MB GPU VRAM, 16 kHz PCM)."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Dict, Optional

import numpy as np
import onnxruntime as ort

from app.config import settings


def resolve_silero_onnx_path() -> Path:
    """Locate bundled silero_vad_v6.onnx without network access."""
    local_candidate = settings.models_dir / "silero_vad_v6.onnx"
    if local_candidate.is_file():
        return local_candidate
    try:
        from faster_whisper.utils import get_assets_path

        fw_path = Path(get_assets_path()) / "silero_vad_v6.onnx"
        if fw_path.is_file():
            return fw_path
    except Exception:
        pass
    raise FileNotFoundError("silero_vad_v6.onnx not found in models/ or faster_whisper/assets/.")


class SileroVADStream:
    """
    Stateful streaming Silero VAD v6 operating on 16 kHz mono 16-bit PCM.
    Uses 512-sample frames (32 ms) preceded by a 64-sample context tail, matching Silero v6 spec.
    """

    WINDOW_SAMPLES = 512
    CONTEXT_SAMPLES = 64
    SAMPLE_RATE = 16000

    def __init__(self, speech_threshold: float = 0.34, silence_ms: Optional[int] = None) -> None:
        model_path = str(resolve_silero_onnx_path())
        opts = ort.SessionOptions()
        opts.inter_op_num_threads = 1
        opts.intra_op_num_threads = 1
        opts.enable_cpu_mem_arena = False
        opts.log_severity_level = 4

        self.session = ort.InferenceSession(model_path, providers=["CPUExecutionProvider"], sess_options=opts)
        self.speech_threshold = speech_threshold
        self.silence_threshold_s = (silence_ms if silence_ms is not None else settings.vad_silence_ms) / 1000.0
        self.reset()

    def reset(self) -> None:
        self.h = np.zeros((1, 1, 128), dtype=np.float32)
        self.c = np.zeros((1, 1, 128), dtype=np.float32)
        self.context = np.zeros((1, self.CONTEXT_SAMPLES), dtype=np.float32)
        self.pcm_buffer = bytearray()
        self.is_speech_active = False
        self.has_spoken = False
        self.consecutive_speech_frames = 0
        self.consecutive_silence_frames = 0
        self.audio_time = 0.0
        self.last_speech_time = 0.0
        self.speech_start_time = 0.0

    def feed_pcm16(self, pcm_bytes: bytes) -> Dict[str, Any]:
        """Feed raw 16 kHz mono 16-bit PCM bytes and return live VAD transition flags."""
        self.pcm_buffer.extend(pcm_bytes)
        frame_bytes = self.WINDOW_SAMPLES * 2  # 512 * 2 = 1024 bytes (32 ms)
        frame_dur = self.WINDOW_SAMPLES / float(self.SAMPLE_RATE)

        last_prob = 0.0
        speech_ended = False

        while len(self.pcm_buffer) >= frame_bytes:
            raw_chunk = bytes(self.pcm_buffer[:frame_bytes])
            del self.pcm_buffer[:frame_bytes]
            self.audio_time += frame_dur

            samples = (np.frombuffer(raw_chunk, dtype=np.int16).astype(np.float32) / 32768.0).reshape(
                1, self.WINDOW_SAMPLES
            )
            vad_input = np.concatenate([self.context, samples], axis=1)
            self.context = samples[:, -self.CONTEXT_SAMPLES :]

            prob_out, self.h, self.c = self.session.run(
                None,
                {"input": vad_input, "h": self.h, "c": self.c},
            )
            last_prob = float(np.asarray(prob_out).reshape(-1)[0])

            if last_prob >= self.speech_threshold:
                self.consecutive_speech_frames += 1
                self.consecutive_silence_frames = 0
                if self.consecutive_speech_frames >= 2:
                    if not self.is_speech_active:
                        self.is_speech_active = True
                        self.speech_start_time = self.audio_time
                    self.has_spoken = True
                    self.last_speech_time = self.audio_time
            else:
                self.consecutive_speech_frames = max(0, self.consecutive_speech_frames - 1)
                if self.is_speech_active:
                    self.consecutive_silence_frames += 1
                    silence_dur = self.audio_time - self.last_speech_time
                    if silence_dur >= self.silence_threshold_s and self.consecutive_silence_frames >= 3:
                        speech_ended = True
                        self.is_speech_active = False

        return {
            "speech_prob": round(last_prob, 3),
            "is_speech": self.is_speech_active,
            "has_spoken": self.has_spoken,
            "speech_ended": speech_ended,
        }
