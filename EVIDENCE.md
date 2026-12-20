# Requirements Evidence Map — Team `HWA26-8VRR`

> Maps every **R2–R5 & NFR** acceptance criterion to exact source files, automated tests, verified screenshots (`docs/screenshots/`), and demo video timestamps (`HWA26-8VRR_demo.mp4`). *(R1 contactless camera/radar vital signs intentionally omitted as scoped.)*

---

## R2: Validated Distress Screening

| Requirement Check | Implementation Files | Automated Verification | Screenshot Evidence | Demo Video (`HWA26-8VRR_demo.mp4`) |
| :--- | :--- | :--- | :--- | :--- |
| Natural PHQ-9 (9 items) & GAD-7 (7 items) woven & scored | `arogya_offline/app/companion/screening.py`, `chat_service.py` | `tests/test_phase8_r2_screening.py::test_r2_demo_low_vs_high_risk_conversations_and_guardian_isolation` | [`r2_distress_screening_card.jpg`](docs/screenshots/r2_distress_screening_card.jpg) | `[00:35]` *(pending final video)* |
| Acoustic features (pitch, energy, speech rate) + text sentiment -> risk level | `arogya_offline/app/companion/acoustics.py`, `scoring.py`, `screening.py` (`TfidfVectorizer` + `StandardScaler` + `LogisticRegression`) | `tests/test_phase8_r2_screening.py::test_acoustic_speech_rate_and_natural_phq_gad_probe` | [`r2_session_log_overthinking.jpg`](docs/screenshots/r2_session_log_overthinking.jpg), [`r2_session_log_mood_baseline.jpg`](docs/screenshots/r2_session_log_mood_baseline.jpg) | `[01:15]` *(pending final video)* |
| `>= 80%` accuracy on `>= 40` labelled samples | `arogya_offline/data/eval_r2_dataset.json`, `scripts/evaluate_r2_screening.py` | `evaluate_r2_screening.py`: **48/48 (100.0%)**, `Missing Reasons: 0` | Tested via `scripts/evaluate_r2_screening.py` | `[01:40]` *(pending final video)* |
| Every risk score displays reasons & verbatim quotes used | `arogya_offline/app/db/sqlite_store.py`, `arogya_guardian_app/lib/screens/guardian_dashboard_screen.dart` | `tests/test_phase10_google_flow_and_quotes.py` | [`r2_grounded_7_dimensions.jpg`](docs/screenshots/r2_grounded_7_dimensions.jpg), [`r2_session_log_depression_quotes.jpg`](docs/screenshots/r2_session_log_depression_quotes.jpg), [`r2_context_semantic_memory.jpg`](docs/screenshots/r2_context_semantic_memory.jpg) | `[02:00]` *(pending final video)* |

---

## R3: Safe Escalation & Helpline Integration

| Requirement Check | Implementation Files | Automated Verification | Screenshot Evidence | Demo Video (`HWA26-8VRR_demo.mp4`) |
| :--- | :--- | :--- | :--- | :--- |
| High risk triggers calm message, **Tele-MANAS (`14416`)** & local helplines + Guardian auto-dialer | `arogya_offline/app/companion/scoring.py`, `sqlite_store.py` (`build_guardian_helpline_trigger`), `arogya_guardian_app/lib/screens/guardian_dashboard_screen.dart`, `MainActivity.kt` | `tests/test_phase10_google_flow_and_quotes.py::test_guardian_helpline_trigger_overall_and_ongoing_session` & `arogya_guardian_app/test/widget_test.dart` (`5/5 pass`) | [`r3_gmail_smtp_alert.jpg`](docs/screenshots/r3_gmail_smtp_alert.jpg) | `[02:30]` *(pending final video)* |
| User-approved trusted contact notified (email/SMTP test) | `arogya_offline/app/companion/escalation_notifier.py`, `app/realtime.py` | `tests/test_phase7_security_escalation.py` & `tests/test_phase10_google_flow_and_quotes.py` | [`r3_gmail_smtp_alert.jpg`](docs/screenshots/r3_gmail_smtp_alert.jpg) *(privacy-blurred)* | `[02:55]` *(pending final video)* |
| Escalation events persisted with consent records | `arogya_offline/app/db/sqlite_store.py` (`consent_records`, `escalation_events`, `consent_snapshot`) | `tests/test_phase7_security_escalation.py`, `test_guardian_consent_on_pair_code_and_alert_title` | [`r3_consent_and_pair_code.jpg`](docs/screenshots/r3_consent_and_pair_code.jpg) | `[03:10]` *(pending final video)* |
| Clinician/counsellor view lists flagged sessions | `arogya_offline/app/api/routes_clinician.py`, `static/clinician.html` | `tests/test_phase7_security_escalation.py` (`403` isolation + status updates) | [`r3_clinician_flagged_queue.png`](docs/screenshots/r3_clinician_flagged_queue.png) *(privacy-blurred)* | `[03:25]` *(pending final video)* |

---

## R4: Role-Based Access & Protection of Voice Recordings & Well-Being Data

| Requirement Check | Implementation Files | Automated Verification | Screenshot Evidence | Demo Video (`HWA26-8VRR_demo.mp4`) |
| :--- | :--- | :--- | :--- | :--- |
| RBAC for `user`, `guardian`, `counsellor`, `admin` (`403` on wrong role) | `arogya_offline/app/api/dependencies.py`, `routes_clinician.py`, `routes_guardian.py` | `tests/test_phase7_security_escalation.py` | [`r4_user_private_vault_login.jpg`](docs/screenshots/r4_user_private_vault_login.jpg), [`r4_guardian_signin.jpg`](docs/screenshots/r4_guardian_signin.jpg), [`r4_guardian_one_time_link.jpg`](docs/screenshots/r4_guardian_one_time_link.jpg) | `[03:45]` *(pending final video)* |
| Input validation, `slowapi` rate limiting (`429`), safe exception handling & audit trail | `arogya_offline/app/api/rate_limiter.py`, `main.py`, `sqlite_store.py` (`audit_logs`) | `tests/test_phase7_security_escalation.py` | [`r4_live_sync_monitor.png`](docs/screenshots/r4_live_sync_monitor.png) | `[04:10]` *(pending final video)* |
| Argon2id password hashing, `.env`-only secrets, masked responses | `arogya_offline/app/auth/security.py`, `.env.example`, `arogya_offline/.gitignore` | `tests/test_phase7_security_escalation.py`, `test_phase10_google_flow_and_quotes.py` | [`r4_guardian_profile_settings.jpg`](docs/screenshots/r4_guardian_profile_settings.jpg) | `[04:25]` *(pending final video)* |
| Voice audio processed in RAM and deleted by default; storing needs `store_audio` consent | `arogya_offline/app/api/routes_voice.py`, `sqlite_store.py` (`save_consented_audio_blob`) | `tests/test_phase7_security_escalation.py` | Verified via `test_phase7_security_escalation.py` | `[04:40]` *(pending final video)* |

---

## R5: Telugu, Tamil & Hindi Support & Accessible Voice Companion

| Requirement Check | Implementation Files | Automated Verification | Screenshot Evidence | Demo Video (`HWA26-8VRR_demo.mp4`) |
| :--- | :--- | :--- | :--- | :--- |
| Full `en`, `te`, `ta`, `hi` UI + dynamic switching across Web & Mobile | `arogya_offline/static/i18n.js`, `app/companion/multilingual.py`, `arogya_user_app/lib/l10n/app_strings.dart`, `arogya_guardian_app/lib/l10n/guardian_strings.dart` | `tests/test_phase9_r5_multilingual.py`, `flutter test` | [`r5_language_switcher.jpg`](docs/screenshots/r5_language_switcher.jpg), [`r5_hindi_conversation.jpg`](docs/screenshots/r5_hindi_conversation.jpg) | `[04:55]` *(pending final video)* |
| Spoken TTS results/alerts in selected language (`te-IN`, `ta-IN`, `hi-IN`, `en-IN`) | `arogya_user_app/lib/services/device_tts_helper.dart`, `arogya_guardian_app/lib/services/device_tts_helper.dart`, `tts/svara_engine.py` | `tests/test_phase9_r5_multilingual.py`, `flutter test` (`user_app` & `guardian_app`) | [`r5_live_voice_companion.jpg`](docs/screenshots/r5_live_voice_companion.jpg) | `[05:15]` *(pending final video)* |
| Fits `360 px` screen with no horizontal scroll & passes accessibility checks (`>= 90`) | `arogya_user_app/lib/screens/*.dart`, `arogya_guardian_app/lib/screens/*.dart`, `static/*.html` | `tests/test_phase11_nfr.py::test_web_pages_accessibility_landmarks_and_labels` & Flutter `androidTapTargetGuideline` (`5/5` both apps) | [`r5_mobile_chat_home.jpg`](docs/screenshots/r5_mobile_chat_home.jpg), [`r5_isolated_sessions_drawer.jpg`](docs/screenshots/r5_isolated_sessions_drawer.jpg) | `[05:30]` *(pending final video)* |
| First-run onboarding (`<= 5` steps) + replay option | `arogya_offline/static/index.html`, `arogya_user_app/lib/screens/chat_screen.dart` | `tests/test_phase9_r5_multilingual.py` | [`r5_mobile_menu_helplines.jpg`](docs/screenshots/r5_mobile_menu_helplines.jpg) | `[05:40]` *(pending final video)* |

---

## NFR: Performance, Automated Tests & One-Command Setup

| Requirement Check | Implementation Files | Observed Command & Result | Documentation Reference |
| :--- | :--- | :--- | :--- |
| `< 1.5s p95` latency & `20` concurrent sessions | `arogya_offline/scripts/benchmark_nfr.py`, `tests/test_phase11_nfr.py` | `python scripts/benchmark_nfr.py --concurrency 20` -> **20/20 succeeded**, **`voice_p95 = 0.5779s`** | `README.md` + `HWA26-8VRR_docs.pdf` |
| Automated tests (`>= 60%` coverage) in one command | `arogya_offline/start.ps1`, `pytest.ini`, `tests/test_phase*.py` | `pytest ... --cov=app` -> **72% statement coverage** across `app/` + `5/5` User Flutter + `5/5` Guardian Flutter | `README.md` + `HWA26-8VRR_docs.pdf` |
| End-to-end integration test covering main flows | `tests/test_phase11_nfr.py`, `test_phase10_google_flow_and_quotes.py` | End-to-end Text + Voice-to-Voice -> Screening -> Consent -> SMTP -> Clinician -> Guardian Helpline | `README.md` + `HWA26-8VRR_docs.pdf` |
| One-command setup (`start.ps1` / `docker-compose.yml`) + README | `arogya_offline/start.ps1`, `Dockerfile`, `docker-compose.yml`, `.env.example`, `README.md` | Verified clean container definition & PowerShell one-command bootstrap | `README.md` |
