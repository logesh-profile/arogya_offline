"""Offline Argon2id password hashing and HMAC-SHA256 session token utilities."""

from __future__ import annotations

import base64
import hashlib
import hmac
import html
import json
import re
import secrets
import time
from typing import Any, Dict, Optional

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from argon2.low_level import Type, hash_secret_raw
from cryptography.fernet import Fernet, InvalidToken
import jwt

from app.config import settings

_ph = PasswordHasher(
    time_cost=2,
    memory_cost=65536,  # 64 MiB — secure & fast on local desktop
    parallelism=2,
)


def hash_password(password: str) -> str:
    """Hash a user password or PIN using Argon2id."""
    return _ph.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    """Verify a plaintext password against a stored Argon2id hash."""
    if not password_hash or not password:
        return False
    try:
        return _ph.verify(password_hash, password)
    except (VerifyMismatchError, InvalidHashError):
        return False


def needs_rehash(password_hash: str) -> bool:
    """Return True if stored Argon2id parameters should be upgraded."""
    try:
        return _ph.check_needs_rehash(password_hash)
    except InvalidHashError:
        return True


def _secret_bytes() -> bytes:
    return settings.session_secret.encode("utf-8")


def create_signed_token(user_id: str, ttl_seconds: int = 30 * 24 * 3600) -> tuple[str, int]:
    """Create a tamper-evident HMAC-SHA256 session token."""
    exp_ts = int(time.time()) + ttl_seconds
    nonce = secrets.token_hex(8)
    payload = f"{user_id}:{exp_ts}:{nonce}"
    sig = hmac.new(_secret_bytes(), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{payload}:{sig}", exp_ts


def verify_signed_token(token: str) -> Optional[str]:
    """Validate HMAC signature and expiration; return user_id if valid."""
    if not token or not isinstance(token, str):
        return None
    parts = token.strip().split(":")
    if len(parts) != 4:
        return None
    user_id, exp_str, nonce, sig = parts
    try:
        exp_ts = int(exp_str)
    except ValueError:
        return None
    if exp_ts < int(time.time()):
        return None
    payload = f"{user_id}:{exp_str}:{nonce}"
    expected_sig = hmac.new(_secret_bytes(), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    if hmac.compare_digest(sig, expected_sig):
        return user_id
    return None


def normalize_username(raw_name: str) -> str:
    """Normalize a local display name into a clean URL/DB-safe identifier slug."""
    cleaned = re.sub(r"[^a-zA-Z0-9_ -]", "", (raw_name or "").strip())
    cleaned = re.sub(r"\s+", "_", cleaned).lower()
    return cleaned[:32] or "friend"


def sanitize_display_text(value: str, max_len: int = 120) -> str:
    """Escape HTML and strip control characters to prevent stored XSS."""
    stripped = re.sub(r"[\x00-\x1f\x7f]", "", (value or "").strip())
    return html.escape(stripped[:max_len], quote=True)


def create_jwt_token(subject_id: str, role: str = "user", ttl_seconds: int = 30 * 24 * 3600) -> tuple[str, int]:
    """Issue a signed HS256 JWT carrying user/staff role claims cleanly offline."""
    now = int(time.time())
    exp = now + ttl_seconds
    payload = {
        "sub": subject_id,
        "role": role,
        "iat": now,
        "exp": exp,
        "jti": secrets.token_hex(8),
    }
    tok = jwt.encode(payload, settings.session_secret, algorithm="HS256")
    return tok, exp


def verify_jwt_token(token: str) -> Optional[Dict[str, Any]]:
    """Decode and validate HS256 JWT claims safely without trusting tampered payloads."""
    if not token or token.count(".") != 2:
        return None
    try:
        decoded = jwt.decode(token.strip(), settings.session_secret, algorithms=["HS256"])
        if not isinstance(decoded, dict) or not decoded.get("sub"):
            return None
        return decoded
    except jwt.PyJWTError:
        return None


def mask_email(email: str) -> str:
    clean = (email or "").strip()
    if "@" not in clean:
        return ""
    local, dom = clean.split("@", 1)
    prefix = local[:2] if len(local) >= 2 else local[:1]
    return f"{prefix}***@{dom}"


def mask_phone(phone: str) -> str:
    digits = re.sub(r"\D", "", phone or "")
    if len(digits) < 4:
        return ""
    return f"***{digits[-4:]}"


def _derive_fernet_key(passphrase: str, salt: bytes) -> bytes:
    """Derive a 32-byte URL-safe Fernet key from passphrase + salt using Argon2id."""
    raw_key = hash_secret_raw(
        secret=passphrase.encode("utf-8"),
        salt=salt,
        time_cost=2,
        memory_cost=65536,
        parallelism=2,
        hash_len=32,
        type=Type.ID,
    )
    return base64.urlsafe_b64encode(raw_key)


def encrypt_profile_backup(payload: Dict[str, Any], passphrase: str) -> bytes:
    """Encrypt a portable .arogya profile backup JSON bundle with Argon2id + Fernet."""
    if not passphrase or len(passphrase) < 4:
        raise ValueError("Backup passphrase must be at least 4 characters.")
    salt = secrets.token_bytes(16)
    key = _derive_fernet_key(passphrase, salt)
    token = Fernet(key).encrypt(json.dumps(payload, ensure_ascii=False).encode("utf-8"))
    envelope = {
        "format": "arogya_offline_backup_v1",
        "kdf": "argon2id",
        "salt_b64": base64.b64encode(salt).decode("ascii"),
        "payload_token": token.decode("ascii"),
    }
    return json.dumps(envelope, indent=2).encode("utf-8")


def decrypt_profile_backup(raw_bytes: bytes, passphrase: str) -> Dict[str, Any]:
    """Decrypt and integrity-verify a portable .arogya profile backup bundle."""
    if not passphrase:
        raise PermissionError("Passphrase is required to decrypt this backup.")
    try:
        envelope = json.loads(raw_bytes.decode("utf-8"))
        if envelope.get("format") != "arogya_offline_backup_v1":
            raise ValueError("Unsupported .arogya backup format.")
        salt = base64.b64decode(envelope["salt_b64"])
        token = envelope["payload_token"].encode("ascii")
    except Exception as exc:
        raise ValueError("Corrupted or invalid .arogya backup file.") from exc

    key = _derive_fernet_key(passphrase, salt)
    try:
        plaintext = Fernet(key).decrypt(token)
        data = json.loads(plaintext.decode("utf-8"))
        if not isinstance(data, dict) or "user" not in data:
            raise ValueError("Backup payload missing user record.")
        return data
    except InvalidToken as exc:
        raise PermissionError("Incorrect backup passphrase or tampered file.") from exc


def _derive_app_fernet_key(salt: bytes) -> bytes:
    """Derive a Fernet key from the active server secret for opt-in encrypted audio storage."""
    return _derive_fernet_key(settings.session_secret, salt)


def encrypt_audio_bytes(raw_pcm: bytes) -> bytes:
    """Encrypt optional voice bytes at rest (used ONLY when explicit audio storage consent is enabled)."""
    salt = secrets.token_bytes(16)
    token = Fernet(_derive_app_fernet_key(salt)).encrypt(raw_pcm)
    return base64.b64encode(salt) + b"." + token


def verify_google_id_token_str(credential: str) -> Dict[str, Any]:
    """Verify a Google Identity Services / Android GoogleSignIn ID token cleanly."""
    token = (credential or "").strip()
    if not token:
        raise ValueError("Missing Google credential token.")
    try:
        from google.auth.transport import requests as google_requests
        from google.oauth2 import id_token as google_id_token
    except ImportError as exc:
        raise RuntimeError("google-auth library is not installed on the server.") from exc

    aud = (settings.google_client_id or "").strip() or None
    try:
        info = google_id_token.verify_oauth2_token(token, google_requests.Request(), aud)
    except Exception as exc:
        raise PermissionError(f"Invalid or expired Google Sign-In token: {exc}") from exc

    sub = str(info.get("sub") or "").strip()
    email = str(info.get("email") or "").strip().lower()
    if not sub or not email:
        raise PermissionError("Google token did not return a verified email address.")
    if info.get("email_verified") is False:
        raise PermissionError("Google email address must be verified.")
    return {
        "sub": sub,
        "email": email,
        "name": str(info.get("name") or email.split("@")[0]).strip()[:36],
    }


def create_pending_google_token(
    *,
    sub: str,
    email: str,
    name: str,
    kind: str = "user",
    ttl_seconds: int = 900,
) -> str:
    """Issue a short-lived HMAC-signed Google profile token for confirming signup after unknown-account prompt."""
    payload = {
        "sub": str(sub or "").strip(),
        "email": str(email or "").strip().lower(),
        "name": str(name or "").strip()[:36],
        "kind": str(kind or "user"),
        "exp": int(time.time()) + max(60, ttl_seconds),
    }
    raw = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    b64 = base64.urlsafe_b64encode(raw).decode("ascii")
    sig = hmac.new(settings.session_secret.encode("utf-8"), b64.encode("ascii"), hashlib.sha256).hexdigest()
    return f"gpend_{b64}.{sig}"


def verify_pending_google_token(token: str, expected_kind: str = "user") -> Optional[Dict[str, str]]:
    """Verify a pending Google signup token cleanly."""
    clean = (token or "").strip()
    if not clean.startswith("gpend_") or "." not in clean:
        return None
    try:
        body, sig = clean[len("gpend_") :].split(".", 1)
        expected = hmac.new(
            settings.session_secret.encode("utf-8"), body.encode("ascii"), hashlib.sha256
        ).hexdigest()
        if not hmac.compare_digest(sig, expected):
            return None
        data = json.loads(base64.urlsafe_b64decode(body.encode("ascii")).decode("utf-8"))
        if int(data.get("exp") or 0) < int(time.time()):
            return None
        if str(data.get("kind") or "") != expected_kind:
            return None
        sub = str(data.get("sub") or "").strip()
        email = str(data.get("email") or "").strip().lower()
        name = str(data.get("name") or email.split("@")[0]).strip()[:36]
        if not sub or not email:
            return None
        return {"sub": sub, "email": email, "name": name}
    except Exception:
        return None
