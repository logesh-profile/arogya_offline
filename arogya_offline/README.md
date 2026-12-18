# Arogya — Local AI Server + User & Guardian Mobile Architecture

Arogya runs all neural AI models and private per-user SQLite/vector databases locally on your laptop/desktop server (`c:\chatbot\arogya_offline`), paired with two separate Flutter mobile apps:

1. **`Arogya Companion` (`c:\chatbot\arogya_user_app`):** For the user (at home on Wi-Fi or mobile internet). Pure companion experience — text chat, full-duplex live voice calls, Quick Mood Check-Ins, Guided Grounding Breath, and 1-time Guardian pairing code — with **zero** clinical wellness scorecards shown to the user.
2. **`Arogya Guardian` (`c:\chatbot\arogya_guardian_app`):** For the trusted guardian (anywhere outside on 4G/5G or Wi-Fi). Displays real-time wellness trends, live distress/crisis alerts, vocal pacing cues, 7 grounded symptom dimensions, `"Because of What"` session logs, and **exact verbatim words used** (`Why`), while keeping raw chat message endpoints strictly blocked (`403`).
3. **Laptop Activity Monitor (`/monitor`):** Real-time WebSocket dashboard on the laptop showing connected User/Guardian mobile clients, sync events, and alerts pushed from the server.

---

## Architecture Overview

- **GPU / CPU Local Server (`c:\chatbot\arogya_offline`):**
  - **LLM:** `Qwen3-4B (Q4_K_M GGUF)` via `llama-cpp-python` (`n_ctx=2048`)
  - **VAD + STT:** Silero VAD + Faster-Whisper `small` (`INT8` on CPU)
  - **Neural Voice (v1 Indian English):** `Svara-TTS v1 (Q3_K_M GGUF)` + `SNAC 24 kHz`
  - **Semantic Memory & Storage:** `all-MiniLM-L6-v2` quantized ONNX + `sqlite-vec` isolated per user (`data/user_vaults/<user_id>.db`, Argon2id PIN/password + `.arogya` portable encrypted backups)
  - **Hardware Reality Check:** Running `Qwen3-4B` + `Svara-TTS` requires a CUDA GPU (or an always-on Mini-GPU/Jetson host on power/UPS in future deployments). A battery-powered Raspberry Pi CPU is too slow for real-time Svara voice generation.

---

## Project Layout

- `c:\chatbot\arogya_offline\` — FastAPI laptop AI server, SQLite vaults, self-hosted laptop UI (`/`, `/login`, `/analytics`, `/monitor`), and Phases 1–6 verification suite (`tests/`).
- `c:\chatbot\arogya_user_app\` — Flutter Android/iOS Companion App (minimized release APK: `build\app\outputs\flutter-apk\app-arm64-v8a-release.apk`, ~18 MB).
- `c:\chatbot\arogya_guardian_app\` — Flutter Android/iOS Guardian App (minimized release APK: `build\app\outputs\flutter-apk\app-arm64-v8a-release.apk`, ~18 MB).

---

## Running & Connecting Both Mobile Apps

### 1. Start the Laptop AI Server (Home Network + Tunnel Ready)
Set Windows power options to **"Never sleep when plugged in"**, then run:
```powershell
powershell -ExecutionPolicy Bypass -File c:\chatbot\arogya_offline\scripts\start_mobile_server.ps1
```
- Local Laptop Chat UI: `http://127.0.0.1:8010`
- Laptop Live Communication Monitor: `http://127.0.0.1:8010/monitor`

### 2. Connect From Outside Home Wi-Fi (Cloudflare Tunnel)
To reach your laptop securely from **anywhere on 4G/5G or external Wi-Fi** without opening home router ports:
1. Install Cloudflare Tunnel once:
   ```powershell
   winget install Cloudflare.cloudflared
   ```
2. Run a tunnel pointing to port `8010` (or bind a permanent Cloudflare domain for production so the URL never rotates):
   ```powershell
   cloudflared tunnel --url http://127.0.0.1:8010
   ```
3. Paste the `https://...` URL (or your home Wi-Fi `http://<laptop-ip>:8010` when testing on the same Wi-Fi) into the **Server URL** icon (`⇄`) on both the **Arogya Companion** and **Arogya Guardian** login screens.

### 3. One-Time Pairing Flow
1. On **Arogya Companion** (User App): Sign Up / Sign In -> open top-right menu (`⋮`) -> **Link Guardian (1-Time Code)** -> note the 6-digit single-use code.
2. On **Arogya Guardian** (Guardian App): Create Guardian Account / Sign In -> enter the 6-digit code once -> live analysis, alerts, `"Because of What"` rationale, and verbatim quotes immediately stream into the dashboard.

---

## Verification Commands

### Backend & Full-Stack Automated Suite (Phases 1–6)
*(Stop any running `run.py` server first so full GPU VRAM is available for Phases 2–4 tests.)*
```powershell
cd c:\chatbot\arogya_offline
c:\chatbot\venv\Scripts\python.exe -m pytest tests -v --tb=short
```

### Flutter User App Tests & Minimized Android APK Build
```powershell
cd c:\chatbot\arogya_user_app
flutter test
flutter build apk --release --split-per-abi
```

### Flutter Guardian App Tests & Minimized Android APK Build
```powershell
cd c:\chatbot\arogya_guardian_app
flutter test
flutter build apk --release --split-per-abi
```
