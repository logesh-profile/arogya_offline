# Arogya Offline — Complete Local AI Companion & Guardian System

Zero-cloud, privacy-first Indian-English AI emotional companion running locally on your PC, paired with two Flutter mobile apps:

- **`arogya_offline/`** — FastAPI server, Qwen3-4B (CUDA), Faster-Whisper Small (CPU INT8), Silero VAD v6, Svara-TTS + SNAC 24 kHz voice synthesis, MiniLM ONNX + `sqlite-vec` per-user vaults, PWA web UI (`/`, `/login`, `/analytics`, `/monitor`), and Phases 1–6 verification suite.
- **`arogya_user_app/`** — *Arogya Companion* Flutter mobile app (Text Chat, Live Voice Call, Check-In, Grounding Breath, 1-time Guardian Pair Code).
- **`arogya_guardian_app/`** — *Arogya Guardian* Flutter mobile app (Live Wellness Alerts, Trajectory Graph, Vocal Pace Cues, `Because of What` & verbatim `Why` quotes).
- **`Arogya_Offline_Complete_System_Guide.pdf`** — Complete plain-English walkthrough, architecture flow, and file reference.

See [`arogya_offline/README.md`](./arogya_offline/README.md) for setup, Cloudflare Tunnel instructions, and test commands.
