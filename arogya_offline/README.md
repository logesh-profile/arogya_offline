# Arogya Backend & AI Server — `HWA26-8VRR` (R2–R5 & NFR)

> See the root [`README.md`](../README.md) for visual screenshots & system overview, and [`EVIDENCE.md`](../EVIDENCE.md) for the complete R2–R5 & NFR traceability matrix.

Arogya runs neural AI models and isolated per-user encrypted storage locally on your laptop/desktop server (`c:\chatbot\arogya_offline`), paired with two separate Flutter mobile apps:

1. **`Arogya Companion` (`c:\chatbot\arogya_user_app`):** Text chat, full-duplex 16 kHz Voice-to-Voice calls with Silero VAD interruption handling, Quick Mood Check-Ins, Guided Grounding Breath, English / Telugu / Tamil / Hindi support with replayable 4-step onboarding, and 1-time Guardian pairing code. Analytics scorecards stay strictly hidden from the user.
2. **`Arogya Guardian` (`c:\chatbot\arogya_guardian_app`):** Phone-number + PIN authentication (no OTP check; editable Phone Number and Alert Email anytime in Guardian Profile), remote connectivity over Cloudflare Tunnel (`4G/5G` or external Wi-Fi), live PHQ-9/GAD-7 risk screening, vocal pacing cues, 7 grounded symptom dimensions, `"Because of What"` session logs, verbatim user quotes, and spoken alert summaries in 4 languages. Raw chat history endpoints stay strictly blocked (`403`).
3. **Clinician / Admin Portal (`/clinician`) & Live Monitor (`/monitor`):** Role-protected escalation queue (`counsellor` / `admin`), security `audit_logs`, and real-time WebSocket activity feed.

---

## Core Architecture & Features (R2–R5)

* **R2 — Validated Distress Screening (`app/companion/screening.py`, `acoustics.py`):**
  * Natural conversational PHQ-9 (9 items) and GAD-7 (7 items) scoring.
  * Multimodal `scikit-learn` (`TfidfVectorizer` + `StandardScaler` + `LogisticRegression`) combining acoustic features (pitch variance, RMS energy, pause density, speech rate) and text sentiment into `low` / `moderate` / `high` risk with explicit reasons.
  * Verified `>= 80%` accuracy on the 48-sample benchmark (`scripts/evaluate_r2_screening.py`).
* **R3 — Safe Escalation & Helpline Integration (`app/companion/escalation_notifier.py`):**
  * Immediate crisis safeguard sharing **Tele-MANAS (`14416`)**, **KIRAN (`1800-599-0019`)**, and **112**.
  * Consent-gated (`consent_records`) escalation logging (`escalation_events`) and free **Gmail SMTP** alert delivery directly to the Guardian's Profile Alert Email (`escalation_notifier.py`).
  * Clinician/Counsellor dashboard (`/clinician`) lists flagged sessions with review status (`open`, `reviewing`, `resolved`, `referred`).
* **R4 — RBAC, Rate Limiting & Privacy (`app/api/dependencies.py`, `rate_limiter.py`, `auth/security.py`):**
  * JWT/session RBAC enforcing `user`, `guardian`, `counsellor`, and `admin` roles (`403` on unauthorized access).
  * Endpoint rate limiting returning `429` (`slowapi`).
  * Argon2id password hashing, secrets strictly in `.env`, sensitive fields stripped from API outputs, audio processed in memory and deleted by default unless explicit `store_audio` consent is enabled, and immutable `audit_logs`.
* **R5 — Telugu, Tamil, Hindi & Accessible Companion (`static/i18n.js`, `app_strings.dart`, `guardian_strings.dart`):**
  * Full `auto` / `en` / `te` / `ta` / `hi` switching across Web & Flutter apps.
  * Spoken output via Svara-TTS (`en-IN` on GPU) and Android/Web TTS (`te-IN`, `ta-IN`, `hi-IN`).
  * Responsive `360 px` mobile UI, replayable 4-step onboarding, Android `48dp` tap-target + semantic labeling verification, and Web Lighthouse Accessibility scores `>= 90` (`/login`: 100, `/`: 96, `/clinician`: 95).

---

## One-Command Setup & Run (NFR)

### Option A — Windows PowerShell One-Command Launcher (Recommended for Local GPU)
Creates `.env` from `.env.example` if missing, optionally runs `cloudflared` tunnel for 4G/5G remote access, and starts the FastAPI server on port `8010`:

```powershell
powershell -ExecutionPolicy Bypass -File c:\chatbot\arogya_offline\start.ps1
```

* Local Web Chat UI: `http://127.0.0.1:8010`
* Counsellor & Admin Portal: `http://127.0.0.1:8010/clinician`
* Laptop Live Activity Monitor: `http://127.0.0.1:8010/monitor`
* Run automated test suite + `>= 60%` coverage check via one command:
  ```powershell
  powershell -ExecutionPolicy Bypass -File c:\chatbot\arogya_offline\start.ps1 -RunTests
  ```

### Option B — Docker Compose (Clean Machine Setup)
```bash
cp .env.example .env
docker compose up --build
```
*(Mounts `./data`, `./models`, and `.env` and verifies container health via `/api/health`.)*

### Connecting Mobile Apps Anywhere Outside Home Wi-Fi (Cloudflare Tunnel)
`tools/cloudflared.exe` is included cleanly (or start via `start_remote_tunnel.ps1`). When started, copy the `https://....trycloudflare.com` URL into the server field (`⇄`) on **Arogya Guardian** (and **Arogya Companion** if outside home Wi-Fi; inside home Wi-Fi you can also use `http://<laptop-ip>:8010`).

---

## Environment Variables (`.env`)

| Variable | Default / Example | Purpose |
| :--- | :--- | :--- |
| `AROGYA_OFFLINE_ONLY` | `1` | Offline-first default (`1` keeps English fully local) |
| `AROGYA_LAN_MODE` | `1` | Binds `0.0.0.0` and hides public username lists on remote access |
| `APP_HOST` / `APP_PORT` | `127.0.0.1` / `8010` | Local server bind host and port |
| `SESSION_SECRET` | *(auto-generated)* | HMAC & JWT signing key (persisted in `data/.session_secret` if blank) |
| `MAX_LOCAL_USERS` | `7` | Local prototype user vault limit (max `20`) |
| `AROGYA_RATE_LIMIT_AUTH` | `25/minute` | Auth endpoint `slowapi` rate cap (`429` when exceeded) |
| `AROGYA_RATE_LIMIT_API` | `90/minute` | Chat/voice/clinician API `slowapi` rate cap (`429` when exceeded) |
| `SMTP_HOST` / `SMTP_PORT` / `SMTP_USE_TLS` | `smtp.gmail.com` / `587` / `1` | Free Gmail SMTP server settings for Guardian escalation emails |
| `SMTP_USER` / `SMTP_PASS` / `SMTP_FROM` | Gmail + 16-char App Password | Sender credentials (never committed to git) |
| `GROQ_API_KEY` / `GROQ_MODEL` | *(optional)* | Optional online translation/fluency boost for `te`/`ta`/`hi` |
| `GOOGLE_CLIENT_ID` | *(optional)* | Optional Google OAuth verification config |
| `DATABASE_URL` | *(empty -> SQLite)* | Optional PostgreSQL DSN override |
| `LLM_MODEL_PATH` / `LLM_N_CTX` | `models/qwen3-4b-q4_k_m.gguf` / `2048` | Local GGUF chat model & context budget |
| `WHISPER_MODEL_SIZE` / `WHISPER_DEVICE` | `small` / `cpu` | Faster-Whisper INT8 speech recognition |
| `TTS_MODEL_PATH` / `TTS_SNAC_PATH` | `models/svara-tts-v1.Q3_K_M.gguf` | Local Svara-TTS + 24 kHz SNAC neural voice |
| `GUARDIAN_ALERT_COOLDOWN_MINUTES` | `30` | Cooldown window for non-crisis `"attention"` alerts |

---

## Automated Tests, Coverage (`>= 60%`) & Performance Benchmarks (NFR)

> Stop any running `run.py` process before running GPU tests (`test_phase2`–`test_phase4`) so VRAM is free.

### 1. Full Backend Test Suite + Coverage (`>= 60%`) — One Command
```powershell
cd c:\chatbot\arogya_offline
c:\chatbot\venv\Scripts\python.exe -m pytest --cov=app --cov-report=term-missing --cov-fail-under=60 -v --tb=short
```

### 2. R2 Screening Accuracy Benchmark (`>= 80%` on 48 Samples)
```powershell
cd c:\chatbot\arogya_offline
c:\chatbot\venv\Scripts\python.exe scripts\evaluate_r2_screening.py
```

### 3. NFR Performance & 20 Concurrent Sessions Script (`< 1.5s p95`)
```powershell
cd c:\chatbot\arogya_offline
c:\chatbot\venv\Scripts\python.exe scripts\benchmark_nfr.py --concurrency 20
# Optional live-server probe (includes real local Whisper + Qwen3 inference):
c:\chatbot\venv\Scripts\python.exe scripts\benchmark_nfr.py --concurrency 20 --url http://127.0.0.1:8010
```

### 4. Flutter App Tests & Minimized Android Split APKs
```powershell
cd c:\chatbot\arogya_user_app
flutter test
flutter build apk --release --split-per-abi

cd c:\chatbot\arogya_guardian_app
flutter test
flutter build apk --release --split-per-abi
```
