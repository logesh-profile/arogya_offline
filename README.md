<div align="center">

# Arogya — Offline Privacy-First AI Companion & Guardian Care System

[![Team Code](https://img.shields.io/badge/Team%20Code-HWA26--8VRR-0f766e?style=for-the-badge)](./EVIDENCE.md)
[![Phase](https://img.shields.io/badge/Submission-Phase%202%20Final-1d4ed8?style=for-the-badge)](#-requirements-coverage-r2r5--nfr)
[![R2 Screening](https://img.shields.io/badge/R2%20Screening-100%25%20(48%2F48)-15803d?style=for-the-badge)](#-r2--validated-distress-screening)
[![Concurrency](https://img.shields.io/badge/20%20Concurrent-0.58s%20p95-b45309?style=for-the-badge)](#-nfr--performance-tests--one-command-setup)
[![Languages](https://img.shields.io/badge/Languages-EN%20%7C%20%E0%B0%A4%E0%B1%86%E0%B0%B2%E0%B1%81%E0%B0%97%E0%B1%81%20%7C%20%E0%AE%A4%E0%AE%AE%E0%AE%BF%E0%AE%B4%E0%AF%8D%20%7C%20%E0%A4%B9%E0%A4%BF%E0%A4%A8%E0%A5%8D%E0%A4%A6%E0%A5%80-7c3aed?style=for-the-badge)](#-r5--telugu-tamil-hindi--accessible-companion)

**Privacy-preserving local AI mental wellness companion (`Arogya Companion`) paired with an independent real-time caregiver & clinician alerting system (`Arogya Guardian` + `/clinician`).**

[System Architecture](#-one-page-architecture) • [R2 Screening](#-r2--validated-distress-screening) • [R3 Helplines & Escalation](#-r3--safe-escalation--helpline-integration) • [R4 RBAC & Privacy](#-r4--role-based-access--data-protection) • [R5 Multilingual](#-r5--telugu-tamil-hindi--accessible-companion) • [Run & Tests](#-nfr--performance-tests--one-command-setup) • [Traceability (`EVIDENCE.md`)](./EVIDENCE.md)

</div>

---

## Scope Overview (R2–R5 & NFR)

> **Submitted Scope:** Full implementation and verification of **R2, R3, R4, R5, and NFR** *(R1 contactless camera/radar vital signs intentionally omitted as scoped)*. All models, databases, and vector stores run **locally on the laptop/desktop host** inside per-user isolated SQLite vaults.

| Module | Directory | Responsibility |
| :--- | :--- | :--- |
| **Local AI Server & Web Portals** | [`arogya_offline/`](./arogya_offline) | FastAPI REST + WebSockets, Qwen3-4B (CUDA), Faster-Whisper INT8, Silero VAD v6, Svara-TTS 24 kHz + SNAC, MiniLM ONNX Semantic Vault, PHQ-9/GAD-7 + `scikit-learn` screening, Gmail SMTP alerts, `/clinician` & `/monitor` |
| **User Companion Mobile App** | [`arogya_user_app/`](./arogya_user_app) | Flutter Android/iOS client — Text chat, Full-Duplex 16 kHz Voice-to-Voice, Check-Ins, Grounding Breath, EN/TE/TA/HI language switcher & replayable onboarding *(zero wellness grades shown to user)* |
| **Guardian Mobile App** | [`arogya_guardian_app/`](./arogya_guardian_app) | Flutter Android/iOS client — Remote Cloudflare/LAN live sync, PHQ-9/GAD-7 scorecard, 7 grounded symptom dimensions, `"Because of What"` quotes, spoken alerts & **auto-dial Tele-MANAS (`14416`)** safety trigger |
| **Requirement Traceability** | [`EVIDENCE.md`](./EVIDENCE.md) | Complete mapping from R2–R5 & NFR criteria -> files, automated tests, labeled screenshots & demo timestamps |

---

## One-Page Architecture

```mermaid
flowchart LR
    subgraph UserSide["1. User Companion (Zero Analytics Clutter)"]
        UAPP["Arogya Companion App<br/>EN / TE / TA / HI + Onboarding<br/>Text & 16kHz Live Voice"]
    end

    subgraph HostServer["2. Local Laptop AI Server (arogya_offline · Port 8010)"]
        API["FastAPI Gateway<br/>RBAC (user/guardian/counsellor/admin)<br/>SlowAPI 429 + Audit Trail"]
        AI["Local AI Inference<br/>Whisper Small STT · Qwen3-4B GGUF<br/>Svara-TTS SNAC · MiniLM Embeddings"]
        SCREEN["R2 Clinical Engine<br/>PHQ-9 / GAD-7 + Acoustics<br/>TF-IDF + LogReg Risk Classifier"]
        VAULT["Isolated Per-User Storage<br/>SQLite WAL Vaults + Encrypted Backups<br/>Audio Deleted by Default"]
        ESC["R3 Safe Escalation<br/>Consent Snapshot Gate<br/>Gmail SMTP · Helplines 14416"]
    end

    subgraph CareSide["3. Caregiver & Clinical Oversight"]
        GAPP["Arogya Guardian App (4G/5G/Wi-Fi)<br/>Alerts · Exact Quotes · Because of What<br/>Auto-Trigger Helpline Dialer (14416)"]
        PORTAL["/clinician Portal & /monitor<br/>Counsellor Escalation Queue<br/>Admin Audit Logs (HTTP 403 Isolated)"]
    end

    UAPP <-->|"LAN / Cloudflare WSS + REST"| API
    API --> AI
    API --> VAULT
    AI --> SCREEN
    SCREEN --> ESC
    ESC -->|"Real-Time WS + FCM + SMTP"| GAPP
    ESC --> PORTAL
```

---

## Visual Verification Gallery (R2–R5)

> Every screenshot below is uniquely mapped and privacy-sanitized (`Team Code: HWA26-8VRR`, blind-review compliant — zero personal names/emails, zero duplicate frames).

### R2 — Validated Distress Screening

* **PHQ-9 & GAD-7 conversational probing** (`app/companion/screening.py`) woven naturally alongside text sentiment + vocal prosody (**pitch semitone std, RMS energy, pause density, speech rate syllables/sec** in `app/companion/acoustics.py`).
* Verified **100.0% accuracy (`48/48`)** across `low`, `moderate`, and `high` risk classes with **`0` missing reason explanations**.

<table>
  <tr>
    <td align="center" width="33%">
      <img src="docs/screenshots/r2_distress_screening_card.jpg" width="230" alt="Fig R2-1"/><br/>
      <b>Fig R2-1: Multimodal Screening Card</b><br/>
      <sub>PHQ-9 &amp; GAD-7 Moderate Risk badge, 74/100 score, 3.37 st pitch swing, 5.2 syl/s speech rate &amp; explicit reasons used.</sub>
    </td>
    <td align="center" width="33%">
      <img src="docs/screenshots/r2_grounded_7_dimensions.jpg" width="230" alt="Fig R2-2"/><br/>
      <b>Fig R2-2: 7 Grounded Symptom Dimensions</b><br/>
      <sub>Word-grounded severity bars (Stress, Worry, Fatigue, Heaviness, Loneliness, Sleep, Overthinking) backed by verbatim quotes.</sub>
    </td>
    <td align="center" width="33%">
      <img src="docs/screenshots/r2_session_log_overthinking.jpg" width="230" alt="Fig R2-3"/><br/>
      <b>Fig R2-3: Per-Session "Because of What" Log</b><br/>
      <sub>Shows per-chat scores (72–79/100), vocal energy warnings &amp; exact quoted triggers without guesswork.</sub>
    </td>
  </tr>
  <tr>
    <td align="center" width="33%">
      <img src="docs/screenshots/r2_session_log_mood_baseline.jpg" width="230" alt="Fig R2-4"/><br/>
      <b>Fig R2-4: Vocal vs Calm Trajectory</b><br/>
      <sub>Contrasts casual baseline chats (81/100) against strained vocal delivery sessions (66/100 Sad).</sub>
    </td>
    <td align="center" width="33%">
      <img src="docs/screenshots/r2_session_log_depression_quotes.jpg" width="230" alt="Fig R2-5"/><br/>
      <b>Fig R2-5: Quoted Distress Evidence</b><br/>
      <sub>Multi-dimension quote grounding linking user wording directly to guardian-visible session explanations.</sub>
    </td>
    <td align="center" width="33%">
      <img src="docs/screenshots/r2_context_semantic_memory.jpg" width="230" alt="Fig R2-6"/><br/>
      <b>Fig R2-6: Longitudinal Context Memory</b><br/>
      <sub>Recurring themes &amp; remembered details extracted cleanly inside the user's isolated semantic vault.</sub>
    </td>
  </tr>
</table>

---

### R3 — Safe Escalation & Helpline Integration

* Crisis detection (`app/companion/scoring.py`) and sustained/ongoing wellness drops (`<= 55/100`) trigger immediate calm safety guidance displaying **Tele-MANAS (`14416`)**, **KIRAN (`1800-599-0019`)**, **Emergency (`112`)**, and **iCall (`9152987821`)**.
* Consent-gated (`consent_records`) escalation dispatcher sends real **Gmail SMTP email alerts** (`escalation_notifier.py`), logs `escalation_events`, feeds `/clinician`, and automatically opens the Guardian phone dialer (`14416` via `MainActivity.kt` `MethodChannel`).

<table>
  <tr>
    <td align="center" width="33%">
      <img src="docs/screenshots/r3_consent_and_pair_code.jpg" width="230" alt="Fig R3-1"/><br/>
      <b>Fig R3-1: Consent-Gated Guardian Pairing</b><br/>
      <sub>15-min one-time 6-digit link code paired with explicit user toggle allowing urgent trusted-contact email alerts.</sub>
    </td>
    <td align="center" width="33%">
      <img src="docs/screenshots/r3_gmail_smtp_alert.jpg" width="230" alt="Fig R3-2"/><br/>
      <b>Fig R3-2: Live Gmail SMTP Alert Delivery</b><br/>
      <sub>Real email delivered with wellness dip context (52/100) and Tele-MANAS (14416), KIRAN &amp; 112 numbers (sender blurred).</sub>
    </td>
    <td align="center" width="33%">
      <img src="docs/screenshots/r3_clinician_flagged_queue.png" width="420" alt="Fig R3-3"/><br/>
      <b>Fig R3-3: Counsellor Flagged Queue (/clinician)</b><br/>
      <sub>Displays open escalations, consent snapshot (Yes/No), <code>sent_smtp</code> delivery &amp; review actions without exposing raw chat logs.</sub>
    </td>
  </tr>
</table>

---

### R4 — Role-Based Access & Data Protection

* Enforces `user`, `guardian`, `counsellor`, and `admin` roles across API & WebSocket boundaries (`403` on wrong role), `slowapi` rate caps (`429`), **Argon2id** password hashing, `.env`-only secrets, audio deletion by default (storage blocked unless `store_audio` consent granted), and `audit_logs`.

<table>
  <tr>
    <td align="center" width="25%">
      <img src="docs/screenshots/r4_user_private_vault_login.jpg" width="200" alt="Fig R4-1"/><br/>
      <b>Fig R4-1: Private User Login</b><br/>
      <sub>Scoped strictly to isolated user vault; zero dashboard scores exposed.</sub>
    </td>
    <td align="center" width="25%">
      <img src="docs/screenshots/r4_guardian_signin.jpg" width="200" alt="Fig R4-2"/><br/>
      <b>Fig R4-2: Dedicated Guardian Auth</b><br/>
      <sub>Separate guardian role login over LAN or Cloudflare HTTPS tunnel.</sub>
    </td>
    <td align="center" width="25%">
      <img src="docs/screenshots/r4_guardian_one_time_link.jpg" width="200" alt="Fig R4-3"/><br/>
      <b>Fig R4-3: 1-Time Link Gate</b><br/>
      <sub>Requires active 6-digit code redemption before accessing any report.</sub>
    </td>
    <td align="center" width="25%">
      <img src="docs/screenshots/r4_guardian_profile_settings.jpg" width="200" alt="Fig R4-4"/><br/>
      <b>Fig R4-4: Guardian Contact Profile</b><br/>
      <sub>Editable login phone &amp; alert email isolated from server secrets.</sub>
    </td>
  </tr>
  <tr>
    <td align="center" colspan="4">
      <img src="docs/screenshots/r4_live_sync_monitor.png" width="680" alt="Fig R4-5"/><br/>
      <b>Fig R4-5: Localhost-Restricted Live Communication Monitor (/monitor)</b><br/>
      <sub>HTTP 403 over remote internet; tracks mobile socket connections &amp; sync events locally without leaking message content.</sub>
    </td>
  </tr>
</table>

---

### R5 — Telugu, Tamil, Hindi & Accessible Companion

* Full UI localization + localized TTS (`en-IN`, `te-IN`, `ta-IN`, `hi-IN`) across Web & both Flutter apps (`app_strings.dart`, `guardian_strings.dart`, `static/i18n.js`).
* Replayable 4-step first-run onboarding guide, `360 px` zero-horizontal-overflow mobile layout, `48dp` tap targets (`flutter test` accessibility guidelines passed), and **Lighthouse Accessibility >= 95**.

<table>
  <tr>
    <td align="center" width="33%">
      <img src="docs/screenshots/r5_language_switcher.jpg" width="220" alt="Fig R5-1"/><br/>
      <b>Fig R5-1: 4-Language Switcher</b><br/>
      <sub>Switch seamlessly across Auto, English, తెలుగు (Telugu), தமிழ் (Tamil) &amp; हिन्दी (Hindi).</sub>
    </td>
    <td align="center" width="33%">
      <img src="docs/screenshots/r5_hindi_conversation.jpg" width="220" alt="Fig R5-2"/><br/>
      <b>Fig R5-2: Live Hindi Conversation</b><br/>
      <sub>Natural empathetic Hindi chat with voice playback &amp; zero hard-coded clutter.</sub>
    </td>
    <td align="center" width="33%">
      <img src="docs/screenshots/r5_live_voice_companion.jpg" width="220" alt="Fig R5-3"/><br/>
      <b>Fig R5-3: Accessible Voice-to-Voice Call</b><br/>
      <sub>Hands-free 16 kHz mic stream, interruption handling &amp; clear tone feedback.</sub>
    </td>
  </tr>
  <tr>
    <td align="center" width="33%">
      <img src="docs/screenshots/r5_mobile_menu_helplines.jpg" width="220" alt="Fig R5-4"/><br/>
      <b>Fig R5-4: Onboarding Replay &amp; Menu</b><br/>
      <sub>One-tap access to Language, Replay Guide, Quick Check-In, Calm Breathing &amp; 14416 Helplines.</sub>
    </td>
    <td align="center" width="33%">
      <img src="docs/screenshots/r5_mobile_chat_home.jpg" width="220" alt="Fig R5-5"/><br/>
      <b>Fig R5-5: Clean 360px Mobile Layout</b><br/>
      <sub>Zero horizontal scrolling, high-contrast typography &amp; intuitive starter prompts.</sub>
    </td>
    <td align="center" width="33%">
      <img src="docs/screenshots/r5_isolated_sessions_drawer.jpg" width="220" alt="Fig R5-6"/><br/>
      <b>Fig R5-6: Per-User Saved Sessions</b><br/>
      <sub>All conversations persisted strictly inside the signed-in user's private SQLite vault.</sub>
    </td>
  </tr>
</table>

---

## NFR — Performance, Tests & One-Command Setup

### Verified Test & Benchmark Results

| Check | Command | Observed Result | Threshold |
| :--- | :--- | :--- | :--- |
| **R2 Screening Benchmark** | `python scripts/evaluate_r2_screening.py` | **48/48 correct (100.0%)**, `0` missing reasons | `>= 80%` (`>= 40` items) |
| **NFR 20 Concurrent Sessions** | `python scripts/benchmark_nfr.py --concurrency 20` | **20/20 succeeded**, `voice_p95 = 0.5779s` | `< 1.5s` p95 |
| **Automated Test Coverage** | `pytest tests/test_phase1*.py ... --cov=app` | **72% total statement coverage** (`5,462` stmts) | `>= 60%` |
| **Flutter Unit & A11y Tests** | `flutter test` (`user_app` & `guardian_app`) | **5/5 User tests** & **5/5 Guardian tests** passing | `100%` pass |

---

### Quick Start (One-Command Setup)

#### Option 1 — Windows PowerShell Launcher (With Optional Cloudflare Remote Tunnel)
```powershell
powershell -ExecutionPolicy Bypass -File .\arogya_offline\start.ps1
```
Runs automatically on `http://127.0.0.1:8010` (`/` User Chat, `/clinician` Counsellor/Admin Portal, `/monitor` Localhost Monitor).

Run automated tests + coverage gate (`>= 60%`) in one command:
```powershell
powershell -ExecutionPolicy Bypass -File .\arogya_offline\start.ps1 -RunTests
```

#### Option 2 — Docker Compose (Clean Machine Setup)
```bash
cd arogya_offline
cp .env.example .env
docker compose up --build
```

---

### Environment Variables (`arogya_offline/.env.example`)

| Variable | Default | Purpose |
| :--- | :--- | :--- |
| `AROGYA_OFFLINE_ONLY` | `1` | Keeps core English inference, STT, TTS & vector search offline |
| `AROGYA_LAN_MODE` | `0` (`1` for mobile) | Enables LAN/tunnel mobile access while privacy-hiding public username lists |
| `APP_HOST` / `APP_PORT` | `127.0.0.1` / `8010` | Server bind address & port |
| `SESSION_SECRET` | *(auto-generated)* | JWT / signed token key (never committed to git) |
| `AROGYA_RATE_LIMIT_AUTH` | `25/minute` | `slowapi` auth burst limit (`429` when exceeded) |
| `AROGYA_RATE_LIMIT_API` | `90/minute` | API endpoint rate limit (`429` when exceeded) |
| `DATABASE_URL` | *(empty = SQLite)* | Optional PostgreSQL DSN override |
| `SMTP_HOST` / `SMTP_PORT` | `smtp.gmail.com` / `587` | Free Gmail SMTP config (`SMTP_USER` / `SMTP_PASS` kept strictly in `.env`) |
| `GROQ_API_KEY` | *(optional)* | Optional multilingual translation fluency boost (`te` / `ta` / `hi`) |
| `LLM_MODEL_PATH` / `WHISPER_MODEL_SIZE` / `TTS_MODEL_PATH` | `./models/...` | Local Qwen3-4B, Whisper Small & Svara-TTS weights (excluded from git) |

---

### Exact Verification Commands

```powershell
# 1. R2 48-Sample Screening Benchmark
cd arogya_offline
python scripts\evaluate_r2_screening.py

# 2. NFR 20 Concurrent Sessions Latency Benchmark (< 1.5s p95)
python scripts\benchmark_nfr.py --concurrency 20

# 3. Phase 11 NFR Automated Verification (Concurrency + Text/Voice Sync + Web A11y)
python -m pytest tests\test_phase11_nfr.py -v --tb=short

# 4. API, RBAC, R2 Screening, Multilingual & Guardian Flow Suite + Coverage
python -m pytest tests\test_phase1_offline_shell.py tests\test_phase6_guardian_sync.py tests\test_phase7_security_escalation.py tests\test_phase8_r2_screening.py tests\test_phase9_r5_multilingual.py tests\test_phase10_google_flow_and_quotes.py tests\test_phase11_nfr.py --cov=app --cov-report=term-missing -q

# 5. Flutter Mobile Tests (360px Accessibility + Auto-Helpline Dialer)
cd ..\arogya_user_app ; flutter test
cd ..\arogya_guardian_app ; flutter test
```
