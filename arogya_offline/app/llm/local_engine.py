"""Embedded in-process GGUF LLM Engine (Qwen3-4B Q4_K_M on CUDA, 4096 ctx cap)."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import threading
import time
from typing import Any, Dict, Generator, List, Optional

import httpx

from app.config import settings
from app.utils_cuda import ensure_cuda_dlls_loaded


def _trim_messages_to_budget(messages: List[Dict[str, str]], max_tokens_approx: int = 1550) -> List[Dict[str, str]]:
    """Trim oldest middle turns so multi-turn Telugu/Tamil/Hindi UTF-8 history never exceeds Qwen3 n_ctx=2048."""
    if not messages or len(messages) <= 2:
        return messages

    def _est_tokens(txt: str) -> int:
        # Indic scripts use ~1-2 BPE tokens per character; English uses ~1 token per ~3.5 chars
        non_ascii = sum(1 for c in txt if ord(c) > 127)
        ascii_n = len(txt) - non_ascii
        return int(non_ascii * 1.4 + ascii_n / 3.2) + 8

    sys_msg = messages[0]
    curr_msg = messages[-1]
    budget = max(200, max_tokens_approx - _est_tokens(sys_msg.get("content", "")) - _est_tokens(curr_msg.get("content", "")))
    kept_mid: List[Dict[str, str]] = []
    for m in reversed(messages[1:-1]):
        cost = _est_tokens(m.get("content", ""))
        if cost <= budget:
            kept_mid.append(m)
            budget -= cost
        else:
            break
    kept_mid.reverse()
    return [sys_msg, *kept_mid, curr_msg]


class LocalLlamaEngine:
    """Thread-safe embedded llama-cpp-python inference engine (zero external daemons)."""

    def __init__(self) -> None:
        self._llm: Any = None
        self._lock = threading.Lock()
        self._init_error: Optional[str] = None
        self._load_seconds: Optional[float] = None
        self._gpu_offload: bool = False

    def is_model_present(self) -> bool:
        return Path(settings.llm_model_path).is_file()

    def is_loaded(self) -> bool:
        return self._llm is not None

    def status(self) -> Dict[str, Any]:
        return {
            "loaded": self._llm is not None,
            "model_present": self.is_model_present(),
            "model_path": str(settings.llm_model_path),
            "n_ctx": settings.llm_n_ctx,
            "n_gpu_layers": settings.llm_n_gpu_layers,
            "gpu_offload_active": self._gpu_offload,
            "load_seconds": self._load_seconds,
            "error": self._init_error,
        }

    def warmup(self) -> bool:
        """Load the GGUF model once into GPU VRAM / RAM. Safe to call repeatedly."""
        if self._llm is not None:
            return True
        with self._lock:
            if self._llm is not None:
                return True
            model_path = Path(settings.llm_model_path)
            if not model_path.is_file():
                self._init_error = f"Model file not found at {model_path}"
                return False

            try:
                ensure_cuda_dlls_loaded()

                import llama_cpp
                from llama_cpp import Llama

                t0 = time.perf_counter()
                n_threads = max(2, min(8, (os.cpu_count() or 4) // 2))

                self._llm = Llama(
                    model_path=str(model_path),
                    n_ctx=settings.llm_n_ctx,
                    n_gpu_layers=settings.llm_n_gpu_layers,
                    n_batch=512,
                    n_threads=n_threads,
                    flash_attn=True,
                    verbose=False,
                )
                self._gpu_offload = bool(llama_cpp.llama_supports_gpu_offload())
                self._load_seconds = round(time.perf_counter() - t0, 2)
                self._init_error = None
                print(
                    f"[+] Local LLM loaded ({model_path.name}, n_ctx={settings.llm_n_ctx}, "
                    f"gpu_offload={self._gpu_offload}) in {self._load_seconds}s"
                )
                return True
            except Exception as exc:
                self._init_error = str(exc)
                print(f"[!] Local LLM load error: {exc}")
                return False

    def generate_natural_reply(
        self,
        messages: List[Dict[str, str]],
        max_tokens: int = 120,
        temperature: float = 0.68,
        target_lang: str = "en",
    ) -> Optional[str]:
        """Run ChatML friend conversation offline on Qwen3-4B (with optional Groq boost only for non-English if key is configured)."""
        trimmed = _trim_messages_to_budget(messages)
        if target_lang in {"ta", "te", "hi"} and settings.groq_api_key:
            cloud_reply = self._try_groq_multilingual(trimmed, max_tokens=max_tokens, temperature=temperature)
            if cloud_reply:
                return cloud_reply
        if not self.warmup():
            return None
        if not self._lock.acquire(timeout=15.0):
            return None
        try:
            resp = self._llm.create_chat_completion(
                messages=trimmed,
                max_tokens=max_tokens,
                temperature=temperature,
                top_p=0.92,
                repeat_penalty=1.12,
            )
            raw = (resp["choices"][0]["message"]["content"] or "").strip()
            return re.sub(r"<think>[\s\S]*?</think>", "", raw).strip() or None
        except Exception as exc:
            print(f"[!] Local LLM natural chat error: {exc}")
            return None
        finally:
            self._lock.release()

    def _try_groq_multilingual(
        self,
        messages: List[Dict[str, str]],
        max_tokens: int = 180,
        temperature: float = 0.7,
    ) -> Optional[str]:
        """Optional free Groq API helper exclusively for colloquial Telugu/Tamil/Hindi when online."""
        api_key = (settings.groq_api_key or "").strip()
        if not api_key:
            return None
        try:
            model_id = (settings.groq_model or "qwen/qwen3.8-27b").strip()
            r = httpx.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                    "User-Agent": "ArogyaCompanion/1.0",
                },
                json={
                    "model": model_id,
                    "messages": messages,
                    "max_tokens": max(160, int(max_tokens)),
                    "temperature": temperature,
                },
                timeout=6.0,
            )
            if r.status_code != 200:
                return None
            data = r.json()
            txt = (data["choices"][0]["message"].get("content") or "").strip()
            return re.sub(r"<think>[\s\S]*?</think>", "", txt).strip() or None
        except Exception:
            return None

    def generate_json_chat(
        self,
        system_instruction: str,
        user_prompt: str,
        max_tokens: int = 220,
        temperature: float = 0.45,
        messages: Optional[List[Dict[str, str]]] = None,
    ) -> Optional[Dict[str, Any]]:
        """Run synchronous non-thinking chat completion returning parsed structured JSON."""
        if not self.warmup():
            return None

        chat_messages = _trim_messages_to_budget(
            messages
            or [
                {"role": "system", "content": system_instruction},
                {"role": "user", "content": user_prompt},
            ]
        )

        if not self._lock.acquire(timeout=15.0):
            return None
        try:
            resp = self._llm.create_chat_completion(
                messages=chat_messages,
                max_tokens=max_tokens,
                temperature=temperature,
                top_p=0.9,
                repeat_penalty=1.08,
            )
            raw = (resp["choices"][0]["message"]["content"] or "").strip()
            return self._parse_json_payload(raw)
        except Exception as exc:
            print(f"[!] Local LLM JSON generation error: {exc}")
            return None
        finally:
            self._lock.release()

    def stream_voice_tokens(
        self,
        system_instruction: str,
        user_prompt: str,
        max_tokens: int = 110,
        temperature: float = 0.5,
        messages: Optional[List[Dict[str, str]]] = None,
        target_lang: str = "en",
    ) -> Generator[str, None, None]:
        """Yield spoken tokens progressively for sub-second voice clause slicing."""
        chat_messages = _trim_messages_to_budget(
            messages
            or [
                {"role": "system", "content": system_instruction},
                {"role": "user", "content": user_prompt},
            ]
        )

        if target_lang in {"ta", "te", "hi"} and settings.groq_api_key:
            cloud_reply = self._try_groq_multilingual(chat_messages, max_tokens=max(max_tokens, 160), temperature=temperature)
            if cloud_reply:
                yield cloud_reply
                return

        if not self.warmup():
            return

        if not self._lock.acquire(timeout=15.0):
            return
        try:
            stream = self._llm.create_chat_completion(
                messages=chat_messages,
                max_tokens=max_tokens,
                temperature=temperature,
                top_p=0.9,
                repeat_penalty=1.08,
                stream=True,
            )
            in_think = False
            for chunk in stream:
                delta = chunk["choices"][0].get("delta", {}).get("content") or ""
                if not delta:
                    continue
                if "<think>" in delta:
                    in_think = True
                    continue
                if "</think>" in delta:
                    in_think = False
                    continue
                if not in_think:
                    yield delta
        except Exception as exc:
            print(f"[!] Local LLM stream error: {exc}")
        finally:
            self._lock.release()

    @staticmethod
    def _parse_json_payload(raw: str) -> Optional[Dict[str, Any]]:
        cleaned = re.sub(r"<think>[\s\S]*?</think>", "", raw).strip()
        if cleaned.startswith("```"):
            cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
            cleaned = re.sub(r"\s*```$", "", cleaned)
        match = re.search(r"(\{[\s\S]*\})", cleaned)
        candidate = match.group(1) if match else cleaned
        try:
            obj = json.loads(candidate)
            if isinstance(obj, dict) and any(k in obj for k in ("reply", "reply_text", "ev", "facts", "state", "title")):
                return obj
        except json.JSONDecodeError:
            pass
        # Salvage partial/unclosed JSON reply field cleanly so raw JSON braces never reach UI
        m_reply = re.search(r'"reply(?:_text)?"\s*:\s*"((?:[^"\\]|\\.)*)', candidate)
        if m_reply:
            return {"reply": m_reply.group(1).replace('\\"', '"')}
        if cleaned and not cleaned.startswith("{"):
            return {"reply": cleaned}
        return None


local_llm = LocalLlamaEngine()
