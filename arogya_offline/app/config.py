"""Typed configuration for Arogya Offline v1."""

from dataclasses import dataclass
from pathlib import Path
import os
import secrets
from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parent.parent
load_dotenv(ROOT_DIR / ".env")

_PLACEHOLDER_SECRETS = {
    "",
    "change_me_to_a_random_local_secret",
    "arogya_offline_dev_secret_change_in_prod",
}


def _resolve_session_secret() -> str:
    env_val = (os.getenv("SESSION_SECRET") or "").strip()
    if env_val not in _PLACEHOLDER_SECRETS:
        return env_val
    secret_file = ROOT_DIR / "data" / ".session_secret"
    secret_file.parent.mkdir(parents=True, exist_ok=True)
    if secret_file.is_file():
        saved = secret_file.read_text(encoding="utf-8").strip()
        if len(saved) >= 32:
            return saved
    generated = secrets.token_urlsafe(48)
    secret_file.write_text(generated, encoding="utf-8")
    return generated


@dataclass(frozen=True)
class Settings:
    """Centralized runtime settings and hardware resource caps."""

    root_dir: Path = ROOT_DIR
    models_dir: Path = ROOT_DIR / "models"
    data_dir: Path = ROOT_DIR / "data"
    static_dir: Path = ROOT_DIR / "static"

    lan_mode: bool = os.getenv("AROGYA_LAN_MODE", "0") == "1"
    host: str = "0.0.0.0" if os.getenv("AROGYA_LAN_MODE", "0") == "1" else os.getenv("APP_HOST", "127.0.0.1")
    port: int = int(os.getenv("APP_PORT", "8010"))
    offline_only: bool = os.getenv("AROGYA_OFFLINE_ONLY", "1") == "1"
    session_secret: str = _resolve_session_secret()
    max_local_users: int = max(1, min(20, int(os.getenv("MAX_LOCAL_USERS", "7"))))
    database_url: str = os.getenv("DATABASE_URL", "")
    rate_limit_auth: str = os.getenv("AROGYA_RATE_LIMIT_AUTH", "25/minute")
    rate_limit_api: str = os.getenv("AROGYA_RATE_LIMIT_API", "90/minute")

    # LLM budget (GPU, n_ctx=2048 leaves >=850 MiB VRAM headroom alongside STT + TTS on 6 GB GPUs)
    llm_model_path: str = os.getenv("LLM_MODEL_PATH", str(ROOT_DIR / "models" / "qwen3-4b-q4_k_m.gguf"))
    llm_n_ctx: int = int(os.getenv("LLM_N_CTX", "2048"))
    llm_n_gpu_layers: int = int(os.getenv("LLM_N_GPU_LAYERS", "-1"))
    llm_thinking_mode: bool = os.getenv("LLM_THINKING_MODE", "0") == "1"

    # STT & VAD budget ("cpu" int8 leaves maximum VRAM free so Qwen3-4B + Svara-TTS run fast on GPU)
    whisper_model_size: str = os.getenv("WHISPER_MODEL_SIZE", "small")
    whisper_compute_type: str = os.getenv("WHISPER_COMPUTE_TYPE", "int8")
    whisper_device: str = os.getenv("WHISPER_DEVICE", "cpu")
    vad_silence_ms: int = int(os.getenv("VAD_SILENCE_MS", "600"))

    # TTS budget (Svara-TTS v1 Q3_K_M GGUF + SNAC 24kHz)
    tts_model_path: str = os.getenv("TTS_MODEL_PATH", str(ROOT_DIR / "models" / "svara-tts-v1.Q3_K_M.gguf"))
    snac_model_dir: str = os.getenv("SNAC_MODEL_DIR", str(ROOT_DIR / "models" / "snac_24khz"))
    tts_n_ctx: int = int(os.getenv("TTS_N_CTX", "1536"))
    tts_n_gpu_layers: int = int(os.getenv("TTS_N_GPU_LAYERS", "-99"))  # -99 => auto-fit to free VRAM
    snac_device: str = os.getenv("SNAC_DEVICE", "auto")
    tts_sample_rate: int = 24000

    # UI Performance cap
    visualizer_max_fps: int = int(os.getenv("VISUALIZER_MAX_FPS", "30"))

    # Guardian alert noise control, optional blind Firebase wakeup push & free-tier SMTP escalation
    guardian_alert_cooldown_minutes: int = max(1, int(os.getenv("GUARDIAN_ALERT_COOLDOWN_MINUTES", "30")))
    firebase_service_account_json: str = os.getenv(
        "FIREBASE_SERVICE_ACCOUNT_JSON",
        str(ROOT_DIR / "firebase-service-account.json"),
    )
    smtp_host: str = os.getenv("SMTP_HOST", "")
    smtp_port: int = int(os.getenv("SMTP_PORT", "587"))
    smtp_user: str = os.getenv("SMTP_USER", "")
    smtp_password: str = os.getenv("SMTP_PASS", "")
    smtp_from: str = os.getenv("SMTP_FROM", "")
    smtp_use_tls: bool = os.getenv("SMTP_USE_TLS", "1") == "1"
    google_client_id: str = os.getenv("GOOGLE_CLIENT_ID", "").strip()
    groq_api_key: str = os.getenv("GROQ_API_KEY", "").strip()
    groq_model: str = os.getenv("GROQ_MODEL", "qwen/qwen3.8-27b").strip()


settings = Settings()
