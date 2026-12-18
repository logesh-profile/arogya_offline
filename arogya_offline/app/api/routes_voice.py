"""Offline Voice Upload, Svara-TTS Streaming & Full-Duplex 16 kHz WebSocket Gateway (Phases 3-4)."""

from __future__ import annotations

import asyncio
import base64
import json
import re
import threading
import time
from typing import Any, Dict, List, Optional, Tuple
import uuid

from fastapi import APIRouter, File, Form, HTTPException, Request, Response, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import StreamingResponse
import numpy as np
from pydantic import BaseModel, Field

from app.api.dependencies import get_effective_user
from app.companion.acoustics import classify_voice_emotion, extract_acoustic_features
from app.companion.chat_service import _needs_telemetry_extraction, process_text_turn
from app.companion.persona import (
    build_chat_messages,
    build_smart_fallback_reply,
    build_telemetry_extraction_instruction,
    build_voice_stream_system_instruction,
    needs_reply_retry,
    polish_reply_against_history,
    resolve_vibe_directive,
    strip_thinking_and_cliches,
)
from app.companion.scoring import CRISIS_REPLY, check_crisis_risk, compute_turn_evaluation
from app.db.sqlite_store import (
    create_chat_session,
    get_clinical_memory_summary,
    get_guardian_by_token,
    get_session_messages,
    get_user_by_id,
    get_user_by_token,
    save_turn_evaluation,
)
from app.realtime import publish_user_turn_sync, sync_hub
from app.llm.local_engine import local_llm
from app.stt.vad import SileroVADStream
from app.stt.whisper_engine import (
    decode_audio_bytes_to_float32_16k,
    local_stt,
    pcm16_bytes_to_float32,
)
from app.tts.svara_engine import local_tts

router = APIRouter(tags=["voice"])


class SynthesizePayload(BaseModel):
    text: str = Field(..., min_length=1, max_length=1200)
    voice_id: Optional[str] = Field(default=None, max_length=32)
    emotion: str = Field(default="", max_length=32)


@router.post("/api/tts/synthesize")
async def synthesize_tts_wav(payload: SynthesizePayload, request: Request):
    """Synthesize complete offline 24 kHz Indian-English WAV audio."""
    user = get_effective_user(request)
    voice_id = payload.voice_id or user.get("voice_id") or "en_female"
    t0 = time.perf_counter()
    loop = asyncio.get_running_loop()
    wav_bytes = await loop.run_in_executor(
        None,
        local_tts.synthesize_wav,
        payload.text,
        voice_id,
        payload.emotion,
    )
    tts_ms = round((time.perf_counter() - t0) * 1000, 1)
    return Response(
        content=wav_bytes,
        media_type="audio/wav",
        headers={"X-TTS-Latency-Ms": str(tts_ms), "X-Sample-Rate": "24000"},
    )


@router.post("/api/tts/stream")
async def stream_tts_pcm(payload: SynthesizePayload, request: Request):
    """Stream raw 24 kHz mono PCM16 chunks as soon as Svara-TTS + SNAC decode each 4-frame window."""
    user = get_effective_user(request)
    voice_id = payload.voice_id or user.get("voice_id") or "en_female"
    cancel_ev = threading.Event()
    loop = asyncio.get_running_loop()
    chunk_queue: asyncio.Queue[Optional[bytes]] = asyncio.Queue()

    def _produce_audio() -> None:
        try:
            for pcm_chunk in local_tts.stream_pcm24k(
                payload.text,
                voice_id=voice_id,
                emotion=payload.emotion,
                cancel_event=cancel_ev,
            ):
                if cancel_ev.is_set():
                    break
                loop.call_soon_threadsafe(chunk_queue.put_nowait, pcm_chunk)
        finally:
            loop.call_soon_threadsafe(chunk_queue.put_nowait, None)

    loop.run_in_executor(None, _produce_audio)

    async def _pcm_iter():
        try:
            while True:
                if await request.is_disconnected():
                    cancel_ev.set()
                    break
                try:
                    item = await asyncio.wait_for(chunk_queue.get(), timeout=0.15)
                except asyncio.TimeoutError:
                    continue
                if item is None:
                    break
                yield item
        finally:
            cancel_ev.set()

    return StreamingResponse(
        _pcm_iter(),
        media_type="application/octet-stream",
        headers={"X-Sample-Rate": "24000", "X-Channels": "1", "X-Sample-Width": "2"},
    )


@router.post("/api/chat/voice")
async def process_voice_upload(
    request: Request,
    file: UploadFile = File(...),
    session_id: str = Form(...),
):
    """Push-to-talk offline audio endpoint: CPU DSP + Faster-Whisper STT -> Qwen3-4B reply."""
    t0 = time.perf_counter()
    user = get_effective_user(request)
    audio_bytes = await file.read()

    loop = asyncio.get_running_loop()
    audio_f32 = await loop.run_in_executor(None, decode_audio_bytes_to_float32_16k, audio_bytes)

    t_stt = time.perf_counter()
    transcript, acoustic_features = await asyncio.gather(
        loop.run_in_executor(None, local_stt.transcribe_float32, audio_f32),
        loop.run_in_executor(None, extract_acoustic_features, audio_f32),
    )
    stt_ms = round((time.perf_counter() - t_stt) * 1000, 1)

    if not transcript or not transcript.strip():
        return {
            "transcript": "",
            "reply_text": "Didn't catch that clearly—try speaking a bit closer to your mic.",
            "acoustic_features": acoustic_features,
            "tone_emotion": classify_voice_emotion(acoustic_features, ""),
            "stt_ms": stt_ms,
            "total_ms": round((time.perf_counter() - t0) * 1000, 1),
        }

    tone_emotion = classify_voice_emotion(acoustic_features, transcript)
    try:
        chat_res = await process_text_turn(
            user=user,
            session_id=session_id,
            user_text=transcript,
            voice_semitone_std=acoustic_features.get("pitch_semitone_std"),
            acoustic_features=acoustic_features,
            tone_emotion=tone_emotion,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    chat_res.update(
        {
            "transcript": transcript,
            "acoustic_features": acoustic_features,
            "tone_emotion": tone_emotion,
            "stt_ms": stt_ms,
            "total_ms": round((time.perf_counter() - t0) * 1000, 1),
        }
    )
    return chat_res


class OfflineVoiceGatewaySession:
    """Manages one full-duplex 16 kHz WebSocket voice session with Silero VAD & barge-in."""

    def __init__(self, ws: WebSocket) -> None:
        self.ws = ws
        self.vad = SileroVADStream()
        self.user: Dict[str, Any] = {
            "id": "guest_user",
            "display_name": "Guest Space",
            "companion_name": "Arogya",
            "companion_vibe": "auto",
            "voice_id": "en_female",
        }
        self.session_id: str = f"sess_{uuid.uuid4().hex[:10]}"
        self.turn_id: int = 0
        self.is_interrupted: bool = False
        self.interrupt_armed: bool = False
        self.client_playing: bool = False
        self.client_playing_since: float = 0.0
        self._barge_in_hits: int = 0
        self._echo_cooldown_until: float = 0.0
        self.last_assistant_spoken: str = ""
        self.last_assistant_at: float = 0.0
        self.tts_cancel_event: threading.Event = threading.Event()
        self.active_task: Optional[asyncio.Task] = None
        self.pre_speech_ring = bytearray()
        self.turn_pcm = bytearray()

    def _is_self_echo(self, transcript: str) -> bool:
        """Detect speaker-to-mic bleed of Arogya's own recent voice."""
        if not self.last_assistant_spoken or (time.monotonic() - self.last_assistant_at) > 9.0:
            return False
        t_clean = re.sub(r"[^a-z0-9\s']", "", (transcript or "").lower()).strip()
        a_clean = re.sub(r"[^a-z0-9\s']", "", self.last_assistant_spoken.lower()).strip()
        if not t_clean or not a_clean:
            return False
        t_words = t_clean.split()
        a_words = set(a_clean.split())
        if len(t_words) <= 9 and t_clean in a_clean:
            return True
        if t_words and a_words:
            overlap = sum(1 for w in t_words if w in a_words) / float(len(t_words))
            if overlap >= 0.72 and len(t_words) <= 10:
                return True
        return False

    async def send_json(self, payload: Dict[str, Any]) -> None:
        try:
            await self.ws.send_text(json.dumps(payload))
        except Exception:
            pass

    def interrupt(self) -> None:
        self.is_interrupted = True
        self.interrupt_armed = False
        self.client_playing = False
        self.client_playing_since = 0.0
        self._barge_in_hits = 0
        self.tts_cancel_event.set()
        local_tts.preempt_active()
        if self.active_task and not self.active_task.done():
            self.active_task.cancel()

    async def _stream_clause_tts(
        self,
        clause_text: str,
        turn_id: int,
        chunk_index: int,
        voice_id: str,
        emotion: str,
        cancel_ev: threading.Event,
    ) -> None:
        """Synthesize Svara-TTS incrementally and push each 24 kHz PCM16 window over WebSocket immediately."""
        if cancel_ev.is_set() or self.is_interrupted or turn_id != self.turn_id:
            return
        loop = asyncio.get_running_loop()
        pcm_queue: asyncio.Queue[Optional[bytes]] = asyncio.Queue()

        def _synth_stream() -> None:
            try:
                for pcm in local_tts.stream_pcm24k(
                    clause_text,
                    voice_id=voice_id,
                    emotion=emotion,
                    cancel_event=cancel_ev,
                ):
                    if cancel_ev.is_set() or self.is_interrupted or turn_id != self.turn_id:
                        break
                    if pcm:
                        try:
                            loop.call_soon_threadsafe(pcm_queue.put_nowait, pcm)
                        except RuntimeError:
                            break
            except Exception as tts_exc:
                print(f"[!] Voice TTS stream fallback (text turn preserved): {tts_exc}")
            finally:
                try:
                    loop.call_soon_threadsafe(pcm_queue.put_nowait, None)
                except RuntimeError:
                    pass

        synth_future = loop.run_in_executor(None, _synth_stream)
        emit_idx = chunk_index
        try:
            while True:
                pcm_chunk = await pcm_queue.get()
                if pcm_chunk is None:
                    break
                if cancel_ev.is_set() or self.is_interrupted or turn_id != self.turn_id:
                    continue
                self.interrupt_armed = True
                await self.send_json(
                    {
                        "type": "audio_chunk",
                        "turn_id": turn_id,
                        "chunk_index": emit_idx,
                        "sample_rate": 24000,
                        "pcm16_b64": base64.b64encode(pcm_chunk).decode("ascii"),
                    }
                )
                emit_idx += 1
        except asyncio.CancelledError:
            cancel_ev.set()
            local_tts.preempt_active()
            try:
                await asyncio.shield(synth_future)
            except BaseException:
                pass
            raise
        except Exception as send_exc:
            cancel_ev.set()
            print(f"[!] Voice audio dispatch error: {send_exc}")
        finally:
            try:
                await asyncio.shield(synth_future)
            except BaseException:
                pass

    async def process_utterance(self, pcm_bytes: bytes, turn_id: int) -> None:
        loop = asyncio.get_running_loop()
        turn_cancel = self.tts_cancel_event
        voice_id = self.user.get("voice_id") or "en_female"
        try:
            audio_f32 = pcm16_bytes_to_float32(pcm_bytes)
            t_stt = time.perf_counter()
            transcript, acoustics = await asyncio.gather(
                loop.run_in_executor(None, local_stt.transcribe_float32, audio_f32),
                loop.run_in_executor(None, extract_acoustic_features, audio_f32),
            )
            stt_ms = round((time.perf_counter() - t_stt) * 1000, 1)

            if not transcript or not transcript.strip():
                self.interrupt_armed = False
                self.client_playing = False
                self.vad.reset()
                await self.send_json({"type": "status", "state": "listening"})
                return

            transcript = transcript.strip()
            if self._is_self_echo(transcript):
                self.interrupt_armed = False
                self.client_playing = False
                self.vad.reset()
                await self.send_json({"type": "status", "state": "listening"})
                return
            tone = classify_voice_emotion(acoustics, transcript)

            await self.send_json(
                {
                    "type": "transcript",
                    "role": "user",
                    "turn_id": turn_id,
                    "text": transcript,
                    "stt_ms": stt_ms,
                }
            )
            await self.send_json(
                {
                    "type": "telemetry",
                    "turn_id": turn_id,
                    "emotion": tone["emotion"],
                    "tone_label": tone["tone_label"],
                    "listening_face": tone["listening_face"],
                    "speaking_face": tone["speaking_face"],
                    "bpm": acoustics.get("bpm", 66),
                    "semitone_std": acoustics.get("pitch_semitone_std"),
                }
            )

            user_id = self.user["id"]
            fresh_u = get_user_by_id(user_id)
            if fresh_u:
                self.user = {**self.user, **fresh_u}
                voice_id = self.user.get("voice_id") or voice_id
            companion_name = self.user.get("companion_name", "Arogya")
            display_name = self.user.get("display_name", "Friend")

            # Zero-LLM crisis safeguard
            is_crisis, trigger = check_crisis_risk(transcript)
            if is_crisis:
                await self.send_json(
                    {
                        "type": "transcript_chunk",
                        "turn_id": turn_id,
                        "chunk_index": 0,
                        "text": CRISIS_REPLY,
                        "is_crisis": True,
                    }
                )
                await self.send_json({"type": "status", "state": "speaking"})
                await self._stream_clause_tts(CRISIS_REPLY, turn_id, 0, voice_id, "clear", turn_cancel)
                if not turn_cancel.is_set() and not self.is_interrupted and turn_id == self.turn_id:
                    await self.send_json({"type": "turn_complete", "turn_id": turn_id, "full_text": CRISIS_REPLY, "is_crisis": True})
                    await self.send_json({"type": "status", "state": "listening"})
                save_turn_evaluation(
                    user_id=user_id,
                    session_id=self.session_id,
                    conversation_title="Immediate Support",
                    overall_wellness=20.0,
                    dominant_state="Crisis Support",
                    evidence={"emotional_heaviness": {"score": 3, "quote": trigger}},
                    summary_snippet="Crisis support helplines shared in voice call.",
                    user_text=transcript,
                    assistant_text=CRISIS_REPLY,
                    voice_semitone_std=acoustics.get("pitch_semitone_std"),
                )
                asyncio.create_task(
                    publish_user_turn_sync(
                        user_id=user_id,
                        display_name=display_name,
                        channel="Live Voice",
                        wellness_score=20.0,
                        dominant_state="Crisis Support",
                        evidence={"emotional_heaviness": {"score": 3, "quote": trigger}},
                        user_text=transcript,
                        is_crisis=True,
                        tone_label=tone.get("tone_label", ""),
                    )
                )
                return

            history = get_session_messages(user_id, self.session_id)
            clinical_ctx = get_clinical_memory_summary(
                user_id,
                current_session_id=self.session_id,
                query_text=transcript,
            )
            vibe = resolve_vibe_directive(transcript, self.user.get("companion_vibe", "auto"))
            sys_inst = build_voice_stream_system_instruction(companion_name=companion_name, vibe_directive=vibe)
            chat_messages = build_chat_messages(
                system_instruction=sys_inst,
                user_message=transcript,
                user_display_name=display_name,
                history=history,
                clinical_context=clinical_ctx,
                json_mode=False,
                companion_name=companion_name,
            )

            # Bridge synchronous llama-cpp token generator into async stream safely
            token_queue: asyncio.Queue[Optional[str]] = asyncio.Queue()

            def _produce_tokens() -> None:
                try:
                    for tok in local_llm.stream_voice_tokens(
                        sys_inst,
                        transcript,
                        max_tokens=135,
                        temperature=0.68,
                        messages=chat_messages,
                    ):
                        if self.is_interrupted or turn_id != self.turn_id:
                            break
                        loop.call_soon_threadsafe(token_queue.put_nowait, tok)
                finally:
                    loop.call_soon_threadsafe(token_queue.put_nowait, None)

            producer_future = loop.run_in_executor(None, _produce_tokens)

            buffer = ""
            full_parts: List[str] = []
            clauses: List[Tuple[int, str]] = []
            chunk_idx = 0
            sentence_end = {".", "?", "!", "\n"}
            clause_end = {",", ";", "-"}

            while True:
                if self.is_interrupted or turn_id != self.turn_id:
                    break
                tok = await token_queue.get()
                if tok is None:
                    break
                buffer += tok
                full_parts.append(tok)

                words = len(buffer.strip().split())
                has_term = any(p in buffer for p in sentence_end)
                has_clause = any(p in buffer for p in clause_end)

                should_slice = (
                    (chunk_idx == 0 and ((has_clause and words >= 5) or (has_term and words >= 3) or words >= 8))
                    or (chunk_idx > 0 and ((has_term and words >= 3) or words >= 10))
                )
                if should_slice:
                    clean_chunk = (
                        polish_reply_against_history(
                            buffer,
                            user_text=transcript,
                            history=history,
                            clinical_context=clinical_ctx,
                            companion_name=companion_name,
                            user_display_name=display_name,
                        )
                        if chunk_idx == 0
                        else strip_thinking_and_cliches(buffer)
                    )
                    buffer = ""
                    if clean_chunk and not self.is_interrupted:
                        clauses.append((chunk_idx, clean_chunk))
                        await self.send_json(
                            {
                                "type": "transcript_chunk",
                                "turn_id": turn_id,
                                "chunk_index": chunk_idx,
                                "text": clean_chunk,
                            }
                        )
                        chunk_idx += 1

            tail = (
                polish_reply_against_history(
                    buffer,
                    user_text=transcript,
                    history=history,
                    clinical_context=clinical_ctx,
                    companion_name=companion_name,
                    user_display_name=display_name,
                )
                if chunk_idx == 0
                else strip_thinking_and_cliches(buffer)
            )
            if tail and not self.is_interrupted and turn_id == self.turn_id:
                clauses.append((chunk_idx, tail))
                await self.send_json(
                    {
                        "type": "transcript_chunk",
                        "turn_id": turn_id,
                        "chunk_index": chunk_idx,
                        "text": tail,
                    }
                )

            await producer_future

            full_reply = polish_reply_against_history(
                "".join(full_parts),
                user_text=transcript,
                history=history,
                clinical_context=clinical_ctx,
                companion_name=companion_name,
                user_display_name=display_name,
            )
            if not self.is_interrupted and turn_id == self.turn_id and needs_reply_retry(
                full_reply,
                transcript,
                history,
                companion_name=companion_name,
                user_display_name=display_name,
            ):
                retry_messages = list(chat_messages[:-1]) + [
                    {
                        "role": "system",
                        "content": (
                            "CRITICAL: Do NOT say generic filler like 'You're being real', 'Let's chat', 'Let's talk', "
                            "'What's up?', or echo the user's words. React directly and naturally in 1-2 spoken sentences."
                        ),
                    },
                    chat_messages[-1],
                ]
                raw_retry = await loop.run_in_executor(
                    None,
                    local_llm.generate_natural_reply,
                    retry_messages,
                    115,
                    0.82,
                )
                cand = polish_reply_against_history(
                    raw_retry or "",
                    user_text=transcript,
                    history=history,
                    clinical_context=clinical_ctx,
                    companion_name=companion_name,
                    user_display_name=display_name,
                )
                full_reply = (
                    cand
                    if (
                        cand
                        and not needs_reply_retry(
                            cand,
                            transcript,
                            history,
                            companion_name=companion_name,
                            user_display_name=display_name,
                        )
                    )
                    else build_smart_fallback_reply(transcript, history, clinical_ctx)
                )
                await self.send_json({"type": "transcript_replace", "turn_id": turn_id, "text": full_reply})

            if not full_reply:
                full_reply = build_smart_fallback_reply(transcript, history, clinical_ctx)
                await self.send_json({"type": "transcript_replace", "turn_id": turn_id, "text": full_reply})

            # Stream smooth single-pass Svara-TTS 24 kHz audio (eliminates pauses at commas/periods; still barge-in cancellable)
            if full_reply and not turn_cancel.is_set() and not self.is_interrupted and turn_id == self.turn_id:
                self.last_assistant_spoken = full_reply
                self.last_assistant_at = time.monotonic()
                await self.send_json({"type": "status", "state": "speaking"})
                await self._stream_clause_tts(
                    full_reply,
                    turn_id=turn_id,
                    chunk_index=0,
                    voice_id=voice_id,
                    emotion=tone.get("emotion", ""),
                    cancel_ev=turn_cancel,
                )

            if not turn_cancel.is_set() and not self.is_interrupted and turn_id == self.turn_id:
                # Extract durable facts, vocal prosody fusion & clinical evidence after audio finishes (0ms TTS delay)
                norm_ev: Dict[str, Any] = {}
                raw_dom_state = tone["emotion"].capitalize()
                conv_title: Optional[str] = None
                sum_snip = transcript[:160]
                profile_updates: Optional[Dict[str, Any]] = None
                strengths_list: List[str] = []
                resolved_stressor: Optional[str] = None
                if _needs_telemetry_extraction(transcript, tone_emotion=tone):
                    vocal_hint = ""
                    if acoustics.get("is_valid_speech"):
                        vocal_hint = (
                            f"\nVOCAL DELIVERY: {tone.get('tone_label', 'Natural')} "
                            f"(pitch variance={acoustics.get('pitch_semitone_std')} st, "
                            f"pause ratio={acoustics.get('pause_ratio')}, bpm={acoustics.get('bpm')})"
                        )
                    extract_prompt = f"USER: {transcript}{vocal_hint}\nASSISTANT: {full_reply}"
                    extracted = await loop.run_in_executor(
                        None,
                        local_llm.generate_json_chat,
                        build_telemetry_extraction_instruction(),
                        extract_prompt,
                        240,
                        0.15,
                        None,
                    )
                    if isinstance(extracted, dict):
                        raw_ev = extracted.get("ev") if isinstance(extracted.get("ev"), dict) else extracted.get("evidence")
                        if isinstance(raw_ev, dict):
                            for dim, val in raw_ev.items():
                                if isinstance(val, list) and len(val) >= 2:
                                    norm_ev[dim] = {"score": val[0], "quote": val[1]}
                                elif isinstance(val, dict):
                                    norm_ev[dim] = val
                        raw_dom_state = str(extracted.get("state") or raw_dom_state).strip()[:32]
                        conv_title = str(extracted.get("title") or "").strip()[:64] or None
                        sum_snip = str(extracted.get("sum") or sum_snip).strip()[:240]
                        raw_facts = extracted.get("facts") if isinstance(extracted.get("facts"), list) else []
                        if isinstance(extracted.get("strengths"), list):
                            strengths_list = [str(s).strip() for s in extracted["strengths"] if str(s).strip()]
                        resolved_stressor = str(extracted.get("resolved") or "").strip()[:80] or None
                        profile_updates = {
                            "key_context": extracted.get("ctx"),
                            "new_stressor": extracted.get("stressor"),
                            "resolved_stressor": resolved_stressor,
                            "effective_coping": extracted.get("coping"),
                            "personal_facts": raw_facts,
                        }

                eval_res = compute_turn_evaluation(
                    norm_ev,
                    transcript,
                    dominant_state=raw_dom_state,
                    acoustic_features=acoustics,
                    tone_emotion=tone,
                    strengths=strengths_list,
                )
                clean_ev = eval_res["evidence"]
                wellness = eval_res["overall_wellness"]
                dom_state = eval_res["effective_state"]

                save_turn_evaluation(
                    user_id=user_id,
                    session_id=self.session_id,
                    conversation_title=conv_title,
                    overall_wellness=wellness,
                    dominant_state=dom_state,
                    evidence=clean_ev,
                    summary_snippet=sum_snip,
                    profile_updates=profile_updates,
                    user_text=transcript,
                    assistant_text=full_reply,
                    voice_semitone_std=acoustics.get("pitch_semitone_std"),
                    strengths=strengths_list,
                    acoustic_features=acoustics,
                    tone_emotion=tone,
                    vocal_adjustment=eval_res["vocal_adjustment"],
                    is_meaningful_turn=eval_res["is_meaningful_turn"],
                    resolved_stressor=resolved_stressor,
                )
                asyncio.create_task(
                    publish_user_turn_sync(
                        user_id=user_id,
                        display_name=display_name,
                        channel="Live Voice",
                        wellness_score=wellness,
                        dominant_state=dom_state,
                        evidence=clean_ev,
                        user_text=transcript,
                        is_crisis=False,
                        tone_label=tone.get("tone_label", ""),
                    )
                )
                await self.send_json(
                    {
                        "type": "turn_complete",
                        "turn_id": turn_id,
                        "full_text": full_reply,
                        "overall_wellness": wellness,
                        "dominant_state": dom_state,
                        "evidence": clean_ev,
                        "vocal_adjustment": eval_res["vocal_adjustment"],
                    }
                )
                await self.send_json({"type": "status", "state": "listening"})
        except asyncio.CancelledError:
            turn_cancel.set()
            if turn_id == self.turn_id:
                self.interrupt_armed = False
                self.client_playing = False
        except Exception as exc:
            turn_cancel.set()
            print(f"[!] Voice turn error: {exc}")
            if turn_id == self.turn_id:
                self.interrupt_armed = False
                self.client_playing = False
                self.vad.reset()
                await self.send_json({"type": "error", "message": "Voice turn recovered — ready to listen."})
                await self.send_json({"type": "status", "state": "listening"})

    async def process_text_in_voice(self, text: str, turn_id: int) -> None:
        """Handle inline typed input inside the Live Voice Modal cleanly on one synchronized audio stream."""
        turn_cancel = self.tts_cancel_event
        voice_id = self.user.get("voice_id") or "en_female"
        try:
            await self.send_json({"type": "status", "state": "processing"})
            res = await process_text_turn(user=self.user, session_id=self.session_id, user_text=text)
            reply = res.get("reply_text") or ""
            if turn_cancel.is_set() or self.is_interrupted or turn_id != self.turn_id:
                return
            await self.send_json(
                {
                    "type": "transcript_chunk",
                    "turn_id": turn_id,
                    "chunk_index": 0,
                    "text": reply,
                    "is_crisis": bool(res.get("is_crisis")),
                }
            )
            self.last_assistant_spoken = reply
            self.last_assistant_at = time.monotonic()
            await self.send_json({"type": "status", "state": "speaking"})
            await self._stream_clause_tts(
                reply,
                turn_id=turn_id,
                chunk_index=0,
                voice_id=voice_id,
                emotion=str(res.get("dominant_state") or "").lower(),
                cancel_ev=turn_cancel,
            )
            if not turn_cancel.is_set() and not self.is_interrupted and turn_id == self.turn_id:
                await self.send_json(
                    {
                        "type": "turn_complete",
                        "turn_id": turn_id,
                        "full_text": reply,
                        "is_crisis": bool(res.get("is_crisis")),
                    }
                )
                await self.send_json({"type": "status", "state": "listening"})
        except asyncio.CancelledError:
            turn_cancel.set()
            if turn_id == self.turn_id:
                self.interrupt_armed = False
                self.client_playing = False
        except Exception as exc:
            turn_cancel.set()
            print(f"[!] Voice text-turn error: {exc}")
            if turn_id == self.turn_id:
                self.interrupt_armed = False
                self.client_playing = False
                self.vad.reset()
                await self.send_json({"type": "error", "message": "Could not process message — ready to listen."})
                await self.send_json({"type": "status", "state": "listening"})


@router.websocket("/api/ws/voice")
async def websocket_voice_endpoint(websocket: WebSocket):
    session = OfflineVoiceGatewaySession(websocket)

    q_token = websocket.query_params.get("token")
    q_sid = websocket.query_params.get("session_id")
    if q_token and q_token.startswith("grd_") and get_guardian_by_token(q_token):
        await websocket.close(code=4403, reason="Guardian tokens cannot open voice chat")
        return
    if q_token:
        verified = get_user_by_token(q_token)
        if verified:
            session.user = verified
    if q_sid and q_sid not in {"null", "undefined", ""}:
        session.session_id = q_sid

    try:
        create_chat_session(session.user["id"], title="Voice Conversation", session_id=session.session_id)
    except PermissionError:
        session.session_id = f"sess_{uuid.uuid4().hex[:12]}"
        create_chat_session(session.user["id"], title="Voice Conversation", session_id=session.session_id)

    await websocket.accept()
    voice_conn_id = f"uws_{uuid.uuid4().hex[:8]}"
    await sync_hub.register_user_client(
        voice_conn_id,
        session.user["id"],
        session.user.get("display_name") or "User",
        "Live Voice WS",
    )
    await session.send_json(
        {
            "type": "ready",
            "session_id": session.session_id,
            "user_id": session.user["id"],
            "message": "Connected to Arogya Offline Voice Gateway",
        }
    )

    try:
        while True:
            msg = await websocket.receive()
            if "text" in msg:
                try:
                    payload = json.loads(msg["text"])
                except json.JSONDecodeError:
                    continue
                mtype = payload.get("type")
                if mtype == "config":
                    tok = payload.get("token")
                    if tok:
                        verified = get_user_by_token(tok)
                        if verified:
                            session.user = verified
                    if payload.get("voice_id") in {"en_female", "en_male"}:
                        session.user = {**session.user, "voice_id": payload["voice_id"]}
                    if payload.get("companion_name"):
                        session.user = {**session.user, "companion_name": str(payload["companion_name"])[:36]}
                    if payload.get("companion_vibe") in {"auto", "peer_buddy", "warm_family"}:
                        session.user = {**session.user, "companion_vibe": payload["companion_vibe"]}
                    sid = payload.get("session_id")
                    if sid and sid not in {"null", "undefined", ""}:
                        session.session_id = sid
                    try:
                        create_chat_session(session.user["id"], title="Voice Conversation", session_id=session.session_id)
                    except PermissionError:
                        session.session_id = f"sess_{uuid.uuid4().hex[:12]}"
                        create_chat_session(session.user["id"], title="Voice Conversation", session_id=session.session_id)
                elif mtype == "playback_state":
                    was_playing = session.client_playing
                    session.client_playing = bool(payload.get("playing"))
                    session.client_playing_since = time.monotonic() if session.client_playing else 0.0
                    session._barge_in_hits = 0
                    if not session.client_playing:
                        if was_playing:
                            session._echo_cooldown_until = time.monotonic() + 0.22
                        session.interrupt_armed = False
                        session.vad.reset()
                elif mtype == "text_turn":
                    inline_txt = str(payload.get("text") or "").strip()
                    if inline_txt:
                        session.interrupt()
                        session.turn_id += 1
                        session.is_interrupted = False
                        session.interrupt_armed = False
                        session.tts_cancel_event = threading.Event()
                        session.active_task = asyncio.create_task(
                            session.process_text_in_voice(inline_txt, session.turn_id)
                        )
                elif mtype == "interrupt":
                    session.client_playing = False
                    session.interrupt_armed = False
                    session.interrupt()
                    await session.send_json({"type": "interrupted", "turn_id": session.turn_id})
                    await session.send_json({"type": "status", "state": "listening"})
                elif mtype == "ping":
                    await session.send_json({"type": "pong"})

            elif "bytes" in msg:
                pcm_chunk = msg["bytes"]
                if not pcm_chunk:
                    continue
                if time.monotonic() < session._echo_cooldown_until:
                    session.pre_speech_ring.clear()
                    session.turn_pcm.clear()
                    continue
                vad_state = session.vad.feed_pcm16(pcm_chunk)

                # Auto-expire client_playing safety guard so dropped playback_state packets never lock the mic
                if session.client_playing and session.client_playing_since > 0 and (time.monotonic() - session.client_playing_since) > 18.0:
                    session.client_playing = False
                    session.client_playing_since = 0.0
                    session._barge_in_hits = 0

                # Strong echo shield during active speaker playback: ignore speaker bleed unless loud near-field speech sustains
                if session.client_playing:
                    samples = np.frombuffer(pcm_chunk[: (len(pcm_chunk) // 2) * 2], dtype=np.int16).astype(np.float32) / 32768.0
                    chunk_rms = float(np.sqrt(np.mean(samples * samples))) if samples.size > 0 else 0.0
                    if vad_state["speech_prob"] >= 0.88 and chunk_rms >= 0.095:
                        session._barge_in_hits += 1
                    else:
                        session._barge_in_hits = 0

                    if session._barge_in_hits >= 4:
                        session._barge_in_hits = 0
                        session.client_playing = False
                        session.interrupt_armed = False
                        session.interrupt()
                        await session.send_json({"type": "interrupted", "turn_id": session.turn_id})
                        await session.send_json({"type": "status", "state": "listening"})
                        session.turn_pcm.extend(pcm_chunk)
                    continue

                if session.interrupt_armed and vad_state["is_speech"]:
                    samples = np.frombuffer(pcm_chunk[: (len(pcm_chunk) // 2) * 2], dtype=np.int16).astype(np.float32) / 32768.0
                    chunk_rms = float(np.sqrt(np.mean(samples * samples))) if samples.size > 0 else 0.0
                    if chunk_rms >= 0.025 and session.vad.consecutive_speech_frames >= 3:
                        session.interrupt_armed = False
                        session.interrupt()
                        await session.send_json({"type": "interrupted", "turn_id": session.turn_id})
                        await session.send_json({"type": "status", "state": "listening"})
                        if len(session.turn_pcm) == 0 and len(session.pre_speech_ring) > 0:
                            session.turn_pcm.extend(session.pre_speech_ring)
                            session.pre_speech_ring.clear()
                        session.turn_pcm.extend(pcm_chunk)
                        continue

                if not session.vad.is_speech_active and not session.vad.has_spoken:
                    session.pre_speech_ring.extend(pcm_chunk)
                    if len(session.pre_speech_ring) > 9600:  # 300ms @ 16kHz 16-bit
                        del session.pre_speech_ring[:-9600]

                if vad_state["is_speech"]:
                    if len(session.turn_pcm) == 0 and len(session.pre_speech_ring) > 0:
                        session.turn_pcm.extend(session.pre_speech_ring)
                        session.pre_speech_ring.clear()
                    session.turn_pcm.extend(pcm_chunk)

                elif vad_state["speech_ended"]:
                    captured = bytes(session.turn_pcm)
                    session.turn_pcm.clear()
                    session.vad.reset()

                    if len(captured) >= 8000:  # >= 250ms of speech (catches brief "Hi"/"Yes" cleanly)
                        await session.send_json({"type": "status", "state": "processing"})
                        session.turn_id += 1
                        session.is_interrupted = False
                        session.interrupt_armed = False
                        session.tts_cancel_event = threading.Event()
                        session.active_task = asyncio.create_task(
                            session.process_utterance(captured, session.turn_id)
                        )
                    else:
                        await session.send_json({"type": "status", "state": "listening"})

    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        session.interrupt()
        await sync_hub.unregister_user_client(voice_conn_id)
