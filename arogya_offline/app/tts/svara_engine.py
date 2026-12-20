"""Embedded Offline Indian-English TTS Engine (Svara-TTS v1 GGUF + SNAC 24kHz)."""

from __future__ import annotations

import io
import os
from pathlib import Path
import re
import threading
import time
from typing import Any, Dict, Generator, List, Optional
import wave

import numpy as np

from app.companion.persona import normalize_text_for_indian_english_speech
from app.config import settings
from app.utils_cuda import ensure_cuda_dlls_loaded, get_free_vram_mib

# Official Kenpath/svara-tts-inference token constants
BOS_TOKEN = 128000
END_OF_TEXT = 128001
END_OF_TURN = 128009
AUDIO_TOKEN = 156939

START_OF_SPEECH = 128257
END_OF_SPEECH = 128258
START_OF_HUMAN = 128259
END_OF_HUMAN = 128260
START_OF_AI = 128261
END_OF_AI = 128262
PAD_TOKEN = 128263

TOKENISER_LENGTH = 128256
AUDIO_TOKENS_START = TOKENISER_LENGTH + 10  # 128266
AUDIO_VOCAB_SIZE = 4096

_STOP_TOKENS = {END_OF_SPEECH, END_OF_AI, END_OF_TURN, END_OF_TEXT}

# Kenpath svara-tts-v1 trained speaker IDs (Language (Gender) from voice_config.get_speaker_id)
VOICE_SPEAKER_MAP = {
    "en_female": "English (Female)",
    "en_male": "English (Male)",
}

_EMOTION_TAGS = {
    "happy": "<happy>",
    "warm": "<happy>",
    "playful": "<happy>",
    "excited": "<happy>",
    "sad": "<sad>",
    "tired": "<sad>",
    "exhausted": "<sad>",
    "anxious": "<clear>",
    "tense": "<clear>",
    "angry": "<clear>",
    "frustrated": "<clear>",
    "fear": "<clear>",
}


def pcm24k_to_wav_bytes(pcm_bytes: bytes, sample_rate: int = 24000) -> bytes:
    """Wrap raw mono 16-bit PCM bytes inside a standard WAV container."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm_bytes)
    return buf.getvalue()


class _SNACFrameMapper:
    """Maps Svara-TTS token IDs (>=128266) into overlapping 4-frame SNAC windows."""

    def __init__(self, window_size: int = 28) -> None:
        self.window_size = window_size
        self.codes: List[int] = []
        self.good = 0

    def feed_token_id(self, token_id: int) -> Optional[List[int]]:
        if token_id < AUDIO_TOKENS_START:
            return None
        raw_num = token_id - TOKENISER_LENGTH
        code = raw_num - 10 - ((self.good % 7) * AUDIO_VOCAB_SIZE)
        if code < 0 or code >= AUDIO_VOCAB_SIZE:
            return None
        self.codes.append(code)
        self.good += 1
        if self.good % 7 == 0 and self.good >= self.window_size:
            return self.codes[-self.window_size :]
        return None


class LocalSvaraTTSEngine:
    """Thread-safe offline Indian-English TTS backed by Svara-TTS v1 GGUF + SNAC 24kHz."""

    def __init__(self) -> None:
        self._tts_llm: Any = None
        self._snac: Any = None
        self._snac_device: str = "cpu"
        self._gpu_layers_used: int = 0
        self._lock = threading.Lock()
        self._seq_lock = threading.Lock()
        self._req_seq: int = 0
        self._active_cancel: Optional[threading.Event] = None
        self._init_error: Optional[str] = None
        self._load_seconds: Optional[float] = None

    def preempt_active(self) -> None:
        """Invalidate older queued requests and abort any active TTS token generation."""
        with self._seq_lock:
            self._req_seq += 1
            if self._active_cancel is not None:
                self._active_cancel.set()

    def is_model_present(self) -> bool:
        gguf_ok = Path(settings.tts_model_path).is_file()
        snac_dir = Path(settings.snac_model_dir)
        snac_ok = (snac_dir / "config.json").is_file() and (
            (snac_dir / "pytorch_model.bin").is_file() or (snac_dir / "model.safetensors").is_file()
        )
        return gguf_ok and snac_ok

    def is_loaded(self) -> bool:
        return self._tts_llm is not None and self._snac is not None

    def status(self) -> Dict[str, Any]:
        return {
            "loaded": self.is_loaded(),
            "model_present": self.is_model_present(),
            "model_path": str(settings.tts_model_path),
            "snac_dir": str(settings.snac_model_dir),
            "snac_device": self._snac_device,
            "n_gpu_layers": self._gpu_layers_used,
            "sample_rate": settings.tts_sample_rate,
            "load_seconds": self._load_seconds,
            "error": self._init_error,
        }

    def _resolve_gpu_layers(self) -> int:
        if settings.tts_n_gpu_layers != -99:
            return settings.tts_n_gpu_layers
        free_mib = get_free_vram_mib()
        if free_mib is None:
            return 0
        if free_mib >= 2350:
            return -1  # Full offload when >=2.35 GB VRAM is free
        if free_mib >= 1750:
            return 20  # Leaves >1.0 GB free VRAM on 6 GB GPUs
        if free_mib >= 1200:
            return 14
        return 0

    def warmup(self) -> bool:
        if self.is_loaded():
            return True
        with self._lock:
            if self.is_loaded():
                return True
            gguf_path = Path(settings.tts_model_path)
            if not gguf_path.is_file():
                self._init_error = f"Svara GGUF missing at {gguf_path}"
                return False

            try:
                t0 = time.perf_counter()
                ensure_cuda_dlls_loaded()

                import torch
                from snac import SNAC
                from llama_cpp import Llama

                snac_dev = (settings.snac_device or "auto").strip().lower()
                if snac_dev == "auto":
                    free_mib = get_free_vram_mib()
                    snac_dev = "cuda" if (torch.cuda.is_available() and (free_mib is None or free_mib >= 400)) else "cpu"
                elif snac_dev == "cuda" and not torch.cuda.is_available():
                    snac_dev = "cpu"
                self._snac_device = snac_dev

                snac_dir = Path(settings.snac_model_dir)
                if (snac_dir / "config.json").is_file():
                    self._snac = SNAC.from_pretrained(str(snac_dir)).eval().to(snac_dev)
                else:
                    self._snac = SNAC.from_pretrained("hubertsiuzdak/snac_24khz").eval().to(snac_dev)

                # Pre-warm SNAC Conv1d kernels with cuDNN disabled (avoids Windows ctranslate2/torch cuDNN symbol mismatch)
                t_dummy = torch.zeros((4, 7), dtype=torch.int32, device=snac_dev)
                with torch.inference_mode(), torch.backends.cudnn.flags(enabled=False):
                    _ = self._snac.decode([
                        t_dummy[:, 0].reshape(1, -1),
                        t_dummy[:, [1, 4]].reshape(1, -1),
                        t_dummy[:, [2, 3, 5, 6]].reshape(1, -1),
                    ])

                layers = self._resolve_gpu_layers()
                self._gpu_layers_used = layers
                n_threads = max(2, min(8, (os.cpu_count() or 4) // 2))
                try:
                    self._tts_llm = Llama(
                        model_path=str(gguf_path),
                        n_ctx=settings.tts_n_ctx,
                        n_gpu_layers=layers,
                        n_batch=256,
                        n_threads=n_threads,
                        flash_attn=(layers != 0),
                        verbose=False,
                    )
                except Exception as gpu_exc:
                    if layers != 0:
                        print(f"[!] Svara GPU load failed ({gpu_exc}); retrying on CPU.")
                        self._gpu_layers_used = 0
                        self._tts_llm = Llama(
                            model_path=str(gguf_path),
                            n_ctx=settings.tts_n_ctx,
                            n_gpu_layers=0,
                            n_batch=256,
                            n_threads=n_threads,
                            verbose=False,
                        )
                    else:
                        raise

                self._load_seconds = round(time.perf_counter() - t0, 2)
                self._init_error = None
                print(
                    f"[+] Local TTS loaded ({gguf_path.name}, gpu_layers={self._gpu_layers_used}, "
                    f"snac={self._snac_device}) in {self._load_seconds}s"
                )
                return True
            except Exception as exc:
                self._init_error = str(exc)
                print(f"[!] Local TTS load error: {exc}")
                return False

    def build_prompt_tokens(self, text: str, voice_id: str = "en_female", emotion: str = "") -> List[int]:
        """Construct the exact Orpheus/Svara token sequence for Indian-English speech."""
        spoken = normalize_text_for_indian_english_speech(text)
        if not spoken:
            return []

        tag = _EMOTION_TAGS.get((emotion or "").strip().lower(), "")
        if tag and not spoken.endswith(">"):
            spoken = f"{spoken} {tag}"

        speaker_label = VOICE_SPEAKER_MAP.get(voice_id, VOICE_SPEAKER_MAP["en_female"])
        prompt_str = f"{speaker_label}: {spoken}"
        text_ids = self._tts_llm.tokenize(prompt_str.encode("utf-8"), add_bos=False, special=False)
        return [
            BOS_TOKEN,
            START_OF_HUMAN,
            AUDIO_TOKEN,
            *text_ids,
            END_OF_HUMAN,
            END_OF_TURN,
            START_OF_AI,
            START_OF_SPEECH,
        ]

    def _decode_snac_frames_f32(self, frame_tokens: List[int]) -> np.ndarray:
        """Decode an exact list of SNAC tokens (multiple of 7) into float32 mono 24 kHz samples."""
        import torch

        if not frame_tokens or len(frame_tokens) < 7:
            return np.zeros(0, dtype=np.float32)
        frames = len(frame_tokens) // 7
        tokens = frame_tokens[: frames * 7]

        t = torch.tensor(tokens, dtype=torch.int32, device=self._snac_device).view(frames, 7)
        c0 = t[:, 0].reshape(1, -1)
        c1 = t[:, [1, 4]].reshape(1, -1)
        c2 = t[:, [2, 3, 5, 6]].reshape(1, -1)

        with torch.inference_mode(), torch.backends.cudnn.flags(enabled=False):
            audio = self._snac.decode([c0, c1, c2])  # [1, 1, frames * 2048]

        samples = audio.detach().float().cpu().numpy().reshape(-1)
        if self._snac_device == "cuda":
            del audio, c0, c1, c2, t
        return samples

    def _decode_snac_window(self, window: List[int], slice_mode: str = "full") -> bytes:
        samples = self._decode_snac_frames_f32(window)
        if samples.size == 0:
            return b""
        if slice_mode == "head":
            samples = samples[:4096]
        elif slice_mode == "tail":
            samples = samples[4096:] if samples.size > 4096 else samples
        elif slice_mode == "center" and samples.size >= 4096:
            samples = samples[2048:4096]
        pcm16 = (np.clip(samples, -1.0, 1.0) * 32767.0).astype(np.int16)
        return pcm16.tobytes()

    @staticmethod
    def _pack_speech_segments(text: str, max_chars: int = 210) -> List[str]:
        """Keep normal 1-3 sentence replies in one pass so full stops & commas have zero multi-second stalls."""
        cleaned = (text or "").strip()
        if not cleaned:
            return []
        if len(cleaned) <= max_chars:
            return [cleaned]
        sentences = [p.strip() for p in re.split(r"(?<=[.!?])\s+", cleaned) if p.strip()]
        packed: List[str] = []
        buf = ""
        for s in sentences:
            if buf and len(buf) + 1 + len(s) > max_chars:
                packed.append(buf)
                buf = s
            else:
                buf = f"{buf} {s}".strip() if buf else s
        if buf:
            packed.append(buf)
        return packed or [cleaned]

    def _stream_sentence_pcm(
        self,
        sentence: str,
        voice_id: str,
        emotion: str,
        max_tokens: int,
        cancel_event: threading.Event,
        my_ticket: int,
    ) -> Generator[bytes, None, None]:
        """Stream 24 kHz PCM16 incrementally via lookahead SNAC windows (zero clicks, ~3-4x lower latency)."""
        prompt_tokens = self.build_prompt_tokens(sentence, voice_id=voice_id, emotion=emotion)
        if not prompt_tokens:
            return

        safe_cap = min(max_tokens, max(120, settings.tts_n_ctx - len(prompt_tokens) - 16))
        mapper = _SNACFrameMapper(window_size=28)

        SAMPLES_PER_FRAME = 2048
        CHUNK_FRAMES = 6  # ~0.512s per streamed PCM chunk
        LEFT_CTX = 3
        RIGHT_CTX = 2
        OVERLAP_SAMPLES = 256  # 10.67ms wave-to-wave crossfade over matching frame overlap
        emitted_frames = 0
        prev_overlap: Optional[np.ndarray] = None

        def _emit_slice(start_frame: int, end_frame: int, include_tail: bool) -> bytes:
            nonlocal prev_overlap
            ctx_start = max(0, start_frame - LEFT_CTX)
            ctx_end = end_frame if include_tail else (end_frame + RIGHT_CTX)
            tok_slice = mapper.codes[ctx_start * 7 : ctx_end * 7]
            full_samps = self._decode_snac_frames_f32(tok_slice)
            if full_samps.size == 0:
                return b""
            left_skip = (start_frame - ctx_start) * SAMPLES_PER_FRAME
            if include_tail:
                out = full_samps[left_skip:].copy()
                next_overlap = None
            else:
                out_len = (end_frame - start_frame) * SAMPLES_PER_FRAME
                out = full_samps[left_skip : left_skip + out_len].copy()
                tail_start = left_skip + out_len
                if full_samps.size >= tail_start + OVERLAP_SAMPLES:
                    next_overlap = full_samps[tail_start : tail_start + OVERLAP_SAMPLES].copy()
                else:
                    next_overlap = None
            if out.size == 0:
                return b""
            # Raised-linear 256-sample crossfade between overlapping decodes eliminates boundary clicks cleanly
            if start_frame > 0 and prev_overlap is not None and out.size >= OVERLAP_SAMPLES:
                w = np.linspace(0.0, 1.0, OVERLAP_SAMPLES, dtype=np.float32)
                out[:OVERLAP_SAMPLES] = (1.0 - w) * prev_overlap + w * out[:OVERLAP_SAMPLES]
            prev_overlap = next_overlap
            return (np.clip(out, -1.0, 1.0) * 32767.0).astype(np.int16).tobytes()

        try:
            self._tts_llm.reset()
            for tok in self._tts_llm.generate(
                prompt_tokens,
                temp=0.72,
                top_p=0.9,
                top_k=40,
                min_p=0.0,
                repeat_penalty=1.1,
            ):
                if cancel_event.is_set() or my_ticket != self._req_seq:
                    return
                if tok in _STOP_TOKENS or mapper.good >= safe_cap:
                    break
                mapper.feed_token_id(int(tok))

                total_frames = len(mapper.codes) // 7
                chunk_target = 4 if emitted_frames == 0 else CHUNK_FRAMES
                if total_frames - emitted_frames >= chunk_target + RIGHT_CTX:
                    pcm_chunk = _emit_slice(emitted_frames, emitted_frames + chunk_target, include_tail=False)
                    emitted_frames += chunk_target
                    if pcm_chunk:
                        yield pcm_chunk

            if cancel_event.is_set() or my_ticket != self._req_seq:
                return
            total_frames = len(mapper.codes) // 7
            if total_frames > emitted_frames and total_frames >= 1:
                pcm_tail = _emit_slice(emitted_frames, total_frames, include_tail=True)
                if pcm_tail:
                    yield pcm_tail
        finally:
            if self._snac_device == "cuda":
                try:
                    import torch
                    torch.cuda.empty_cache()
                except Exception:
                    pass

    def _synthesize_sentence_pcm(
        self,
        sentence: str,
        voice_id: str,
        emotion: str,
        max_tokens: int,
        cancel_event: threading.Event,
        my_ticket: int,
    ) -> bytes:
        return b"".join(
            self._stream_sentence_pcm(
                sentence,
                voice_id=voice_id,
                emotion=emotion,
                max_tokens=max_tokens,
                cancel_event=cancel_event,
                my_ticket=my_ticket,
            )
        )

    def stream_pcm24k(
        self,
        text: str,
        voice_id: str = "en_female",
        emotion: str = "",
        max_tokens: int = 1500,
        cancel_event: Optional[threading.Event] = None,
    ) -> Generator[bytes, None, None]:
        """Yield smooth 24 kHz mono PCM16 audio incrementally with instant preemption."""
        if not self.warmup():
            return

        local_cancel = cancel_event or threading.Event()
        with self._seq_lock:
            self._req_seq += 1
            my_ticket = self._req_seq
            if self._active_cancel is not None and self._active_cancel is not local_cancel:
                self._active_cancel.set()
            self._active_cancel = local_cancel

        segments = self._pack_speech_segments(normalize_text_for_indian_english_speech(text))
        if not segments:
            return

        with self._lock:
            if local_cancel.is_set() or my_ticket != self._req_seq:
                return
            for idx, seg in enumerate(segments):
                if local_cancel.is_set() or my_ticket != self._req_seq:
                    break
                tag_emo = emotion if idx == len(segments) - 1 else ""
                for pcm_chunk in self._stream_sentence_pcm(
                    seg,
                    voice_id=voice_id,
                    emotion=tag_emo,
                    max_tokens=max_tokens,
                    cancel_event=local_cancel,
                    my_ticket=my_ticket,
                ):
                    if local_cancel.is_set() or my_ticket != self._req_seq:
                        break
                    yield pcm_chunk

    def synthesize_wav(
        self,
        text: str,
        voice_id: str = "en_female",
        emotion: str = "",
        max_tokens: int = 1280,
    ) -> bytes:
        """Synthesize complete 24 kHz mono WAV bytes for REST playback."""
        chunks = list(self.stream_pcm24k(text, voice_id=voice_id, emotion=emotion, max_tokens=max_tokens))
        return pcm24k_to_wav_bytes(b"".join(chunks), sample_rate=settings.tts_sample_rate)


local_tts = LocalSvaraTTSEngine()
