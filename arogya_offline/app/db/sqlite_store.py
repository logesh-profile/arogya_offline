"""Offline SQLite WAL database store with strict per-user isolation."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
import json
import re
import sqlite3
from typing import Any, Dict, List, Optional
import uuid

import numpy as np

from app.db.vector_memory import (
    VAULT_SCHEMA_VERSION,
    count_user_memories,
    delete_user_session_memories,
    export_user_vault_memories,
    get_user_vault_path,
    import_user_vault_memories,
    index_user_memory,
    open_user_vault_connection,
    search_user_memories,
)

from app.auth.security import (
    create_signed_token,
    decrypt_profile_backup,
    encrypt_profile_backup,
    hash_password,
    normalize_username,
    sanitize_display_text,
    verify_password,
    verify_signed_token,
)
from app.config import settings


def get_db_path() -> Path:
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    return settings.data_dir / "arogya_offline.db"


def get_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(str(get_db_path()), check_same_thread=False, timeout=10.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


def init_db() -> None:
    """Initialize all core offline tables idempotently."""
    conn = get_connection()
    cur = conn.cursor()

    cur.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id TEXT PRIMARY KEY,
            username TEXT UNIQUE NOT NULL,
            display_name TEXT NOT NULL,
            companion_name TEXT NOT NULL DEFAULT 'Arogya',
            voice_id TEXT NOT NULL DEFAULT 'en_female',
            companion_vibe TEXT NOT NULL DEFAULT 'auto',
            password_hash TEXT DEFAULT '',
            created_at TEXT NOT NULL,
            last_login TEXT NOT NULL
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS user_sessions (
            token TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            created_at TEXT NOT NULL,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS sessions (
            session_id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            title TEXT NOT NULL DEFAULT 'Emotional Wellness Reflection',
            overall_wellness REAL DEFAULT 75.0,
            dominant_emotion TEXT DEFAULT 'Calm',
            summary TEXT DEFAULT '',
            created_at TEXT NOT NULL,
            last_active TEXT NOT NULL
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            role TEXT NOT NULL,
            text TEXT NOT NULL,
            created_at TEXT NOT NULL,
            FOREIGN KEY (session_id) REFERENCES sessions(session_id) ON DELETE CASCADE
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS clinical_profiles (
            user_id TEXT PRIMARY KEY,
            key_context TEXT DEFAULT '',
            recurring_stressors TEXT DEFAULT '[]',
            effective_coping TEXT DEFAULT '[]',
            relational_lore TEXT DEFAULT '{}',
            baseline_wellness REAL DEFAULT 75.0,
            updated_at TEXT NOT NULL
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS mental_health_records (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            overall_wellness REAL NOT NULL,
            dominant_state TEXT NOT NULL DEFAULT 'Calm',
            evidence_json TEXT NOT NULL DEFAULT '{}',
            summary_snippet TEXT DEFAULT '',
            voice_semitone_std REAL,
            strengths_json TEXT DEFAULT '[]',
            created_at TEXT NOT NULL,
            FOREIGN KEY (session_id) REFERENCES sessions(session_id) ON DELETE CASCADE
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS session_registry (
            session_id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS guardians (
            id TEXT PRIMARY KEY,
            username TEXT UNIQUE NOT NULL,
            display_name TEXT NOT NULL,
            password_hash TEXT DEFAULT '',
            created_at TEXT NOT NULL,
            last_login TEXT NOT NULL
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS guardian_sessions (
            token TEXT PRIMARY KEY,
            guardian_id TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            created_at TEXT NOT NULL,
            FOREIGN KEY (guardian_id) REFERENCES guardians(id) ON DELETE CASCADE
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS guardian_pair_codes (
            code TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            used INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS guardian_links (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT NOT NULL,
            guardian_id TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'active',
            created_at TEXT NOT NULL,
            UNIQUE(user_id, guardian_id),
            FOREIGN KEY (guardian_id) REFERENCES guardians(id) ON DELETE CASCADE
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS guardian_alerts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT NOT NULL,
            severity TEXT NOT NULL,
            title TEXT NOT NULL,
            reason TEXT NOT NULL,
            quotes_json TEXT NOT NULL DEFAULT '[]',
            wellness_score REAL,
            acknowledged INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        )
    """)

    cur.execute("CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id, last_active DESC)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_messages_sess ON messages(session_id, id ASC)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_records_sess ON mental_health_records(session_id, id DESC)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_guardian_alerts_user ON guardian_alerts(user_id, id DESC)")

    # Safe additive column migration for existing DBs
    cols = {r[1] for r in cur.execute("PRAGMA table_info(users)").fetchall()}
    if "companion_vibe" not in cols:
        cur.execute("ALTER TABLE users ADD COLUMN companion_vibe TEXT NOT NULL DEFAULT 'auto'")

    rec_cols = {r[1] for r in cur.execute("PRAGMA table_info(mental_health_records)").fetchall()}
    if "voice_semitone_std" not in rec_cols:
        cur.execute("ALTER TABLE mental_health_records ADD COLUMN voice_semitone_std REAL")
    if "strengths_json" not in rec_cols:
        cur.execute("ALTER TABLE mental_health_records ADD COLUMN strengths_json TEXT DEFAULT '[]'")

    conn.commit()
    _migrate_legacy_rows_to_user_vaults(conn)
    for urow in conn.execute("SELECT id FROM users").fetchall():
        purge_stale_companion_name_memories(urow["id"])
    conn.close()


def _migrate_legacy_rows_to_user_vaults(root_conn: sqlite3.Connection) -> None:
    """One-time idempotent migration moving any shared-table rows into each user's own data/user_vaults/<uid>.db."""
    legacy_users: set[str] = set()
    for tbl in ("sessions", "messages", "clinical_profiles", "mental_health_records"):
        for r in root_conn.execute(f"SELECT DISTINCT user_id FROM {tbl}").fetchall():
            if r["user_id"]:
                legacy_users.add(r["user_id"])
    if not legacy_users:
        return

    now = datetime.now().isoformat()
    for uid in sorted(legacy_users):
        vconn = open_user_vault_connection(uid)
        try:
            cp = root_conn.execute("SELECT * FROM clinical_profiles WHERE user_id = ?", (uid,)).fetchone()
            if cp:
                vconn.execute(
                    """
                    INSERT OR IGNORE INTO clinical_profiles
                    (user_id, key_context, recurring_stressors, effective_coping, relational_lore, baseline_wellness, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        uid,
                        cp["key_context"] or "",
                        cp["recurring_stressors"] or "[]",
                        cp["effective_coping"] or "[]",
                        cp["relational_lore"] or "{}",
                        cp["baseline_wellness"] if cp["baseline_wellness"] is not None else 75.0,
                        cp["updated_at"] or now,
                    ),
                )

            sess_rows = root_conn.execute("SELECT * FROM sessions WHERE user_id = ? ORDER BY created_at ASC", (uid,)).fetchall()
            for s in sess_rows:
                vconn.execute(
                    """
                    INSERT OR IGNORE INTO sessions
                    (session_id, user_id, title, overall_wellness, dominant_emotion, summary, created_at, last_active)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        s["session_id"],
                        uid,
                        s["title"] or "Conversation",
                        s["overall_wellness"] if s["overall_wellness"] is not None else 75.0,
                        s["dominant_emotion"] or "Calm",
                        s["summary"] or "",
                        s["created_at"] or now,
                        s["last_active"] or now,
                    ),
                )
                root_conn.execute(
                    "INSERT OR IGNORE INTO session_registry (session_id, user_id, created_at) VALUES (?, ?, ?)",
                    (s["session_id"], uid, s["created_at"] or now),
                )

            existing_msgs = {
                (r["session_id"], r["role"], r["text"], r["created_at"])
                for r in vconn.execute("SELECT session_id, role, text, created_at FROM messages WHERE user_id = ?", (uid,)).fetchall()
            }
            for m in root_conn.execute("SELECT * FROM messages WHERE user_id = ? ORDER BY id ASC", (uid,)).fetchall():
                sig = (m["session_id"], m["role"], m["text"], m["created_at"])
                if sig not in existing_msgs:
                    vconn.execute(
                        "INSERT INTO messages (session_id, user_id, role, text, created_at) VALUES (?, ?, ?, ?, ?)",
                        (m["session_id"], uid, m["role"], m["text"], m["created_at"]),
                    )
                    existing_msgs.add(sig)

            existing_recs = {
                (r["session_id"], r["created_at"])
                for r in vconn.execute("SELECT session_id, created_at FROM mental_health_records WHERE user_id = ?", (uid,)).fetchall()
            }
            for rec in root_conn.execute("SELECT * FROM mental_health_records WHERE user_id = ? ORDER BY id ASC", (uid,)).fetchall():
                rsig = (rec["session_id"], rec["created_at"])
                if rsig not in existing_recs:
                    vconn.execute(
                        "INSERT INTO mental_health_records "
                        "(session_id, user_id, overall_wellness, dominant_state, evidence_json, summary_snippet, voice_semitone_std, strengths_json, created_at) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (
                            rec["session_id"],
                            uid,
                            rec["overall_wellness"],
                            rec["dominant_state"] or "Calm",
                            rec["evidence_json"] or "{}",
                            rec["summary_snippet"] or "",
                            rec["voice_semitone_std"] if "voice_semitone_std" in rec.keys() else None,
                            (rec["strengths_json"] if "strengths_json" in rec.keys() else "[]") or "[]",
                            rec["created_at"],
                        ),
                    )
                    existing_recs.add(rsig)

            vconn.commit()
        finally:
            vconn.close()

        root_conn.execute("DELETE FROM mental_health_records WHERE user_id = ?", (uid,))
        root_conn.execute("DELETE FROM messages WHERE user_id = ?", (uid,))
        root_conn.execute("DELETE FROM sessions WHERE user_id = ?", (uid,))
        root_conn.execute("DELETE FROM clinical_profiles WHERE user_id = ?", (uid,))
    root_conn.commit()


def _row_to_user(row: sqlite3.Row) -> Dict[str, Any]:
    d = dict(row)
    d.pop("password_hash", None)
    d["has_password"] = bool(row["password_hash"])
    return d


def get_user_by_id(user_id: str) -> Optional[Dict[str, Any]]:
    """Fetch the freshest profile row directly from SQLite so preference updates never lag."""
    if not user_id or not user_id.startswith("usr_"):
        return None
    conn = get_connection()
    row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    conn.close()
    return _row_to_user(row) if row else None


def list_local_profiles() -> List[Dict[str, Any]]:
    conn = get_connection()
    rows = conn.execute(
        "SELECT id, username, display_name, companion_name, voice_id, password_hash, last_login "
        "FROM users ORDER BY last_login DESC"
    ).fetchall()
    conn.close()
    return [_row_to_user(r) for r in rows]


def signup_local_user(
    name: str,
    password: Optional[str] = None,
    handle: Optional[str] = None,
) -> Dict[str, Any]:
    """Create a new local user with an immutable usr_<uuid10> ID, Argon2id hash, and dedicated per-user vault (max 7)."""
    clean_display = sanitize_display_text(name, max_len=36)
    if not clean_display:
        raise ValueError("Please enter a valid name.")

    uid_hex = uuid.uuid4().hex[:10]
    user_id = f"usr_{uid_hex}"
    base_slug = normalize_username(handle or name)
    now = datetime.now().isoformat()

    conn = get_connection()
    cnt_row = conn.execute("SELECT COUNT(*) AS cnt FROM users").fetchone()
    if cnt_row and int(cnt_row["cnt"]) >= settings.max_local_users:
        conn.close()
        raise ValueError(
            f"Prototype limit reached: maximum {settings.max_local_users} separate user accounts allowed on this device."
        )

    existing_handle = conn.execute(
        "SELECT id FROM users WHERE LOWER(username) = LOWER(?)", (base_slug,)
    ).fetchone()
    if existing_handle:
        if handle:
            conn.close()
            raise ValueError(f"Username '{base_slug}' is already taken. Choose another handle.")
        # Auto-disambiguate so two people with the same first name never collide
        username = f"{base_slug}_{uid_hex[:4]}"
    else:
        username = base_slug

    pw_hash = hash_password(password) if password else ""
    conn.execute(
        "INSERT INTO users (id, username, display_name, companion_name, voice_id, password_hash, created_at, last_login) "
        "VALUES (?, ?, ?, 'Arogya', 'en_female', ?, ?, ?)",
        (user_id, username, clean_display, pw_hash, now, now),
    )
    conn.commit()
    user_row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    conn.close()

    vconn = open_user_vault_connection(user_id)
    try:
        vconn.execute(
            "INSERT OR IGNORE INTO clinical_profiles (user_id, updated_at) VALUES (?, ?)",
            (user_id, now),
        )
        vconn.commit()
    finally:
        vconn.close()

    return issue_auth_session(_row_to_user(user_row))


def login_local_user(
    identifier: str,
    password: Optional[str] = None,
    user_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Strictly authenticate an existing user by exact selected ID, username, or display name (no silent typo creation)."""
    clean_id = (identifier or "").strip()
    clean_uid = (user_id or "").strip()
    if not clean_id and not clean_uid:
        raise ValueError("Please enter your Profile Name.")

    conn = get_connection()
    row = None
    if clean_uid:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (clean_uid,)).fetchone()

    if not row and clean_id:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (clean_id,)).fetchone()

    if not row and clean_id.startswith("@"):
        row = conn.execute("SELECT * FROM users WHERE LOWER(username) = LOWER(?)", (clean_id[1:],)).fetchone()

    if not row and clean_id:
        name_matches = conn.execute(
            "SELECT * FROM users WHERE LOWER(display_name) = LOWER(?)",
            (clean_id,),
        ).fetchall()
        if len(name_matches) > 1:
            conn.close()
            raise ValueError(
                f"Multiple profiles named '{clean_id}' exist. Tap your profile card above to choose yours."
            )
        if len(name_matches) == 1:
            row = name_matches[0]
        else:
            row = conn.execute("SELECT * FROM users WHERE LOWER(username) = LOWER(?)", (clean_id,)).fetchone()

    if not row:
        conn.close()
        raise LookupError("Profile not found. Check your name or click 'Create Profile'.")

    stored_hash = row["password_hash"] or ""
    if stored_hash and (not password or not verify_password(stored_hash, password)):
        conn.close()
        raise PermissionError("Incorrect password or PIN for this local profile.")

    now = datetime.now().isoformat()
    conn.execute("UPDATE users SET last_login = ? WHERE id = ?", (now, row["id"]))
    conn.commit()
    user_row = conn.execute("SELECT * FROM users WHERE id = ?", (row["id"],)).fetchone()
    conn.close()
    return issue_auth_session(_row_to_user(user_row))


def issue_auth_session(user: Dict[str, Any]) -> Dict[str, Any]:
    token, exp_ts = create_signed_token(user["id"])
    now = datetime.now().isoformat()
    expires_at = datetime.fromtimestamp(exp_ts).isoformat()

    conn = get_connection()
    conn.execute(
        "INSERT OR REPLACE INTO user_sessions (token, user_id, expires_at, created_at) VALUES (?, ?, ?, ?)",
        (token, user["id"], expires_at, now),
    )
    conn.commit()
    conn.close()
    return {"user": user, "session_token": token}


def get_user_by_token(token: Optional[str]) -> Optional[Dict[str, Any]]:
    if not token:
        return None
    if not verify_signed_token(token):
        return None
    conn = get_connection()
    now = datetime.now().isoformat()
    row = conn.execute(
        "SELECT u.* FROM users u JOIN user_sessions s ON u.id = s.user_id "
        "WHERE s.token = ? AND s.expires_at > ?",
        (token.strip(), now),
    ).fetchone()
    conn.close()
    return _row_to_user(row) if row else None


def revoke_session_token(token: Optional[str]) -> None:
    if not token:
        return
    conn = get_connection()
    conn.execute("DELETE FROM user_sessions WHERE token = ?", (token.strip(),))
    conn.commit()
    conn.close()


def delete_local_user(user_id: str, password: Optional[str] = None, force: bool = False) -> bool:
    """Permanently delete a local profile, its auth sessions/registry, and its dedicated user_vaults/<user_id>.db file."""
    conn = get_connection()
    try:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        if not row:
            raise LookupError("Local profile not found.")
        stored_hash = row["password_hash"] or ""
        if not force and stored_hash:
            if not password or not verify_password(stored_hash, password):
                raise PermissionError("Incorrect password or PIN to delete this profile.")
        conn.execute("DELETE FROM user_sessions WHERE user_id = ?", (user_id,))
        conn.execute("DELETE FROM session_registry WHERE user_id = ?", (user_id,))
        conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
        conn.commit()
    finally:
        conn.close()

    vault_path = get_user_vault_path(user_id)
    for candidate in (vault_path, Path(f"{vault_path}-wal"), Path(f"{vault_path}-shm")):
        try:
            if candidate.exists():
                candidate.unlink()
        except Exception:
            pass
    return True


def update_user_preferences(
    user_id: str,
    companion_name: Optional[str] = None,
    voice_id: Optional[str] = None,
    companion_vibe: Optional[str] = None,
) -> Dict[str, Any]:
    conn = get_connection()
    if companion_name:
        clean_comp = sanitize_display_text(companion_name, max_len=36) or "Arogya"
        conn.execute("UPDATE users SET companion_name = ? WHERE id = ?", (clean_comp, user_id))
    if voice_id:
        clean_voice = sanitize_display_text(voice_id, max_len=64) or "en_female"
        conn.execute("UPDATE users SET voice_id = ? WHERE id = ?", (clean_voice, user_id))
    if companion_vibe in {"auto", "peer_buddy", "warm_family"}:
        conn.execute("UPDATE users SET companion_vibe = ? WHERE id = ?", (companion_vibe, user_id))
    conn.commit()
    row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    conn.close()
    if companion_name:
        purge_stale_companion_name_memories(user_id)
    return _row_to_user(row) if row else {"id": user_id, "display_name": "Friend", "companion_name": "Arogya", "voice_id": "en_female", "companion_vibe": "auto"}


def list_user_sessions(user_id: str) -> List[Dict[str, Any]]:
    """Return ALL saved sessions for this user directly from their isolated personal vault DB."""
    if not get_user_vault_path(user_id).is_file():
        return []
    vconn = open_user_vault_connection(user_id)
    try:
        rows = vconn.execute(
            "SELECT session_id, title, overall_wellness, dominant_emotion, summary, created_at, last_active "
            "FROM sessions WHERE user_id = ? ORDER BY last_active DESC",
            (user_id,),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        vconn.close()


def _register_and_check_session_owner(user_id: str, session_id: str, now: str) -> None:
    """Enforce global cross-vault session ownership in root session_registry so no user can touch another's session_id."""
    rconn = get_connection()
    try:
        reg = rconn.execute("SELECT user_id FROM session_registry WHERE session_id = ?", (session_id,)).fetchone()
        if reg:
            if reg["user_id"] != user_id:
                raise PermissionError("Session belongs to a different user profile.")
            return
        rconn.execute(
            "INSERT INTO session_registry (session_id, user_id, created_at) VALUES (?, ?, ?)",
            (session_id, user_id, now),
        )
        rconn.commit()
    finally:
        rconn.close()


def _ensure_user_owns_session(vconn: sqlite3.Connection, user_id: str, session_id: str, title: str, now: str) -> None:
    """Ensure session_id belongs strictly to user_id and exists inside their private vault DB."""
    _register_and_check_session_owner(user_id, session_id, now)
    existing = vconn.execute("SELECT user_id FROM sessions WHERE session_id = ?", (session_id,)).fetchone()
    if existing:
        if existing["user_id"] != user_id:
            raise PermissionError("Session belongs to a different user profile.")
        return
    clean_title = sanitize_display_text(title, max_len=64) or "New Conversation"
    vconn.execute(
        "INSERT INTO sessions (session_id, user_id, title, created_at, last_active) VALUES (?, ?, ?, ?, ?)",
        (session_id, user_id, clean_title, now, now),
    )


def create_chat_session(user_id: str, title: str = "New Conversation", session_id: Optional[str] = None) -> Dict[str, Any]:
    sid = session_id or f"sess_{uuid.uuid4().hex[:10]}"
    now = datetime.now().isoformat()
    vconn = open_user_vault_connection(user_id)
    try:
        _ensure_user_owns_session(vconn, user_id, sid, title, now)
        row = vconn.execute("SELECT * FROM sessions WHERE session_id = ? AND user_id = ?", (sid, user_id)).fetchone()
        vconn.commit()
        return dict(row)
    finally:
        vconn.close()


def rename_chat_session(user_id: str, session_id: str, title: str) -> bool:
    clean_title = sanitize_display_text(title, max_len=64)
    if not clean_title or not get_user_vault_path(user_id).is_file():
        return False
    vconn = open_user_vault_connection(user_id)
    try:
        cur = vconn.execute(
            "UPDATE sessions SET title = ?, last_active = ? WHERE session_id = ? AND user_id = ?",
            (clean_title, datetime.now().isoformat(), session_id, user_id),
        )
        vconn.commit()
        return cur.rowcount > 0
    finally:
        vconn.close()


def delete_chat_session(user_id: str, session_id: str) -> bool:
    if not get_user_vault_path(user_id).is_file():
        return False
    vconn = open_user_vault_connection(user_id)
    try:
        cur = vconn.execute("DELETE FROM sessions WHERE session_id = ? AND user_id = ?", (session_id, user_id))
        vconn.commit()
        deleted = cur.rowcount > 0
    finally:
        vconn.close()

    if deleted:
        rconn = get_connection()
        try:
            rconn.execute("DELETE FROM session_registry WHERE session_id = ? AND user_id = ?", (session_id, user_id))
            rconn.commit()
        finally:
            rconn.close()
        try:
            delete_user_session_memories(user_id, session_id)
        except Exception:
            pass
    return deleted


def get_session_messages(user_id: str, session_id: str) -> List[Dict[str, Any]]:
    if not get_user_vault_path(user_id).is_file():
        return []
    vconn = open_user_vault_connection(user_id)
    try:
        rows = vconn.execute(
            "SELECT id, role, text, created_at FROM messages WHERE session_id = ? AND user_id = ? ORDER BY id ASC",
            (session_id, user_id),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        vconn.close()


def save_chat_message(user_id: str, session_id: str, role: str, text: str) -> int:
    """Persist a single chat turn message strictly inside this user's own vault DB & vector index."""
    now = datetime.now().isoformat()
    vconn = open_user_vault_connection(user_id)
    try:
        _ensure_user_owns_session(vconn, user_id, session_id, "New Conversation", now)
        cur = vconn.execute(
            "INSERT INTO messages (session_id, user_id, role, text, created_at) VALUES (?, ?, ?, ?, ?)",
            (session_id, user_id, role, text, now),
        )
        vconn.execute("UPDATE sessions SET last_active = ? WHERE session_id = ? AND user_id = ?", (now, session_id, user_id))
        msg_id = int(cur.lastrowid)
        vconn.commit()
    finally:
        vconn.close()

    if role == "user" and text and len(text.strip().split()) >= 4 and not _COMPANION_ALIAS_NOISE_RE.search(text):
        try:
            index_user_memory(user_id, session_id, "turn", text.strip())
        except Exception:
            pass
    return msg_id


_GENERIC_STRESSOR_BLACKLIST = {
    "daily reflection",
    "check-in",
    "emotional wellness reflection",
    "conversation underway",
    "null",
    "none",
}

_META_FACT_NOISE = {
    "starting a new conversation",
    "new conversation",
    "casual chat",
    "casual friendly hangout",
    "hi there",
    "check in",
    "daily reflection",
}


_COMPANION_ALIAS_NOISE_RE = re.compile(
    r"(?i)\b(?:"
    r"calls?\s+(?:the\s+)?(?:assistant|ai|bot|companion)|"
    r"(?:will|can|i'?ll|going\s+to)?\s*call\s+(?:you|u)\s+[a-z0-9'_-]{2,20}|"
    r"named\s+(?:you|u|the\s+(?:assistant|ai|bot|companion))|"
    r"just\s+named\s+(?:you|u)|"
    r"what\s+(?:i|to)\s+call\s+(?:you|u)|"
    r"how\s+(?:can|should|do)\s+i\s+call\s+(?:you|u)|"
    r"(?:assistant|ai|bot|companion)(?:'s)?\s+name\s+is|"
    r"your\s+name\s+is|"
    r"prefers\s+['\"][^'\"]{1,16}['\"]\s+or\s+['\"]"
    r")\b"
)


def _is_durable_fact(fact: str) -> bool:
    low = (fact or "").strip().lower()
    if len(low) <= 3 or low in {"null", "none"}:
        return False
    if _COMPANION_ALIAS_NOISE_RE.search(fact or ""):
        return False
    return not any(noise in low for noise in _META_FACT_NOISE)


def purge_stale_companion_name_memories(user_id: str) -> None:
    """Scrub stale assistant-naming facts/vector rows from a user's vault so companion_name stays authoritative."""
    if not get_user_vault_path(user_id).is_file():
        return
    vconn = open_user_vault_connection(user_id)
    try:
        cp = vconn.execute("SELECT relational_lore FROM clinical_profiles WHERE user_id = ?", (user_id,)).fetchone()
        if cp and cp["relational_lore"]:
            try:
                lore = json.loads(cp["relational_lore"] or "{}")
            except Exception:
                lore = {}
            if isinstance(lore, dict) and isinstance(lore.get("facts"), list):
                cleaned_facts = [str(f) for f in lore["facts"] if _is_durable_fact(str(f))]
                if cleaned_facts != lore["facts"]:
                    lore["facts"] = cleaned_facts
                    vconn.execute(
                        "UPDATE clinical_profiles SET relational_lore = ? WHERE user_id = ?",
                        (json.dumps(lore), user_id),
                    )
        stale_ids = [
            int(r["id"])
            for r in vconn.execute("SELECT id, text FROM memory_entries").fetchall()
            if _COMPANION_ALIAS_NOISE_RE.search(r["text"] or "")
        ]
        if stale_ids:
            ph = ",".join("?" for _ in stale_ids)
            vconn.execute(f"DELETE FROM vec_memories WHERE memory_id IN ({ph})", stale_ids)
            vconn.execute(f"DELETE FROM memory_entries WHERE id IN ({ph})", stale_ids)
        vconn.commit()
    except Exception:
        pass
    finally:
        vconn.close()


def save_turn_evaluation(
    user_id: str,
    session_id: str,
    conversation_title: Optional[str],
    overall_wellness: float,
    dominant_state: str,
    evidence: Dict[str, Any],
    summary_snippet: str = "",
    profile_updates: Optional[Dict[str, Any]] = None,
    user_text: Optional[str] = None,
    assistant_text: Optional[str] = None,
    voice_semitone_std: Optional[float] = None,
    strengths: Optional[List[str]] = None,
    acoustic_features: Optional[Dict[str, Any]] = None,
    tone_emotion: Optional[Dict[str, Any]] = None,
    vocal_adjustment: float = 0.0,
    is_meaningful_turn: bool = True,
    resolved_stressor: Optional[str] = None,
) -> None:
    """Persist messages, grounded words+voice evaluation, session wellness/title, and per-user vector memory."""
    now = datetime.now().isoformat()
    conn = open_user_vault_connection(user_id)
    clean_strengths = [str(s).strip()[:80] for s in (strengths or []) if str(s).strip()]
    indexed_facts: List[str] = []
    ac = acoustic_features or {}
    eff_semitone = voice_semitone_std if voice_semitone_std is not None else ac.get("pitch_semitone_std")
    eff_pause = float(ac["pause_ratio"]) if ac.get("pause_ratio") is not None and ac.get("is_valid_speech") else None
    eff_bpm = int(ac["bpm"]) if ac.get("bpm") is not None and ac.get("is_valid_speech") else None
    eff_tone_label = str((tone_emotion or {}).get("tone_label") or "").strip()[:48]
    try:
        _ensure_user_owns_session(conn, user_id, session_id, "New Conversation", now)
        if user_text is not None:
            conn.execute(
                "INSERT INTO messages (session_id, user_id, role, text, created_at) VALUES (?, ?, 'user', ?, ?)",
                (session_id, user_id, user_text, now),
            )
        if assistant_text is not None:
            conn.execute(
                "INSERT INTO messages (session_id, user_id, role, text, created_at) VALUES (?, ?, 'assistant', ?, ?)",
                (session_id, user_id, assistant_text, now),
            )
        conn.execute(
            "INSERT INTO mental_health_records "
            "(session_id, user_id, overall_wellness, dominant_state, evidence_json, summary_snippet, "
            "voice_semitone_std, strengths_json, voice_pause_ratio, voice_bpm, voice_tone_label, "
            "vocal_adjustment, is_meaningful_turn, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                session_id,
                user_id,
                overall_wellness,
                dominant_state or "Calm",
                json.dumps(evidence or {}, ensure_ascii=False),
                (summary_snippet or "")[:300],
                float(eff_semitone) if eff_semitone is not None else None,
                json.dumps(clean_strengths, ensure_ascii=False),
                eff_pause,
                eff_bpm,
                eff_tone_label,
                round(float(vocal_adjustment or 0.0), 2),
                1 if is_meaningful_turn else 0,
                now,
            ),
        )

        # Compute session average wellness weighted toward meaningful turns cleanly
        avg_row = conn.execute(
            "SELECT AVG(overall_wellness) AS avg_w FROM mental_health_records "
            "WHERE session_id = ? AND user_id = ? AND is_meaningful_turn = 1",
            (session_id, user_id),
        ).fetchone()
        if not avg_row or avg_row["avg_w"] is None:
            avg_row = conn.execute(
                "SELECT AVG(overall_wellness) AS avg_w FROM mental_health_records WHERE session_id = ? AND user_id = ?",
                (session_id, user_id),
            ).fetchone()
        avg_w = round(float(avg_row["avg_w"]), 1) if avg_row and avg_row["avg_w"] is not None else overall_wellness

        sess_row = conn.execute(
            "SELECT title FROM sessions WHERE session_id = ? AND user_id = ?",
            (session_id, user_id),
        ).fetchone()
        curr_title = sess_row["title"] if sess_row else "New Conversation"
        new_title = curr_title
        if conversation_title and curr_title in {"New Conversation", "Emotional Wellness Reflection", "Check-in"}:
            clean_t = sanitize_display_text(conversation_title, max_len=64)
            if clean_t:
                new_title = clean_t

        conn.execute(
            "UPDATE sessions SET title = ?, overall_wellness = ?, dominant_emotion = ?, summary = ?, last_active = ? "
            "WHERE session_id = ? AND user_id = ?",
            (new_title, avg_w, dominant_state or "Calm", (summary_snippet or "")[:300], now, session_id, user_id),
        )

        # Update persistent clinical profile safely
        cp = conn.execute("SELECT * FROM clinical_profiles WHERE user_id = ?", (user_id,)).fetchone()
        stressors = json.loads(cp["recurring_stressors"]) if (cp and cp["recurring_stressors"]) else []
        coping = json.loads(cp["effective_coping"]) if (cp and cp["effective_coping"]) else []
        key_context = (cp["key_context"] if cp else "") or ""
        try:
            lore_obj = json.loads(cp["relational_lore"]) if (cp and cp["relational_lore"]) else {}
            if not isinstance(lore_obj, dict):
                lore_obj = {}
        except Exception:
            lore_obj = {}
        facts: List[str] = list(lore_obj.get("facts") or [])

        pu = profile_updates or {}
        ns = str(pu.get("new_stressor") or "").strip()
        if ns and len(ns) > 3 and ns.lower() not in _GENERIC_STRESSOR_BLACKLIST:
            if not any(ns.lower() in s.lower() or s.lower() in ns.lower() for s in stressors):
                stressors.append(ns[:80])
                stressors = stressors[-12:]

        ec = str(pu.get("effective_coping") or "").strip()
        if ec and len(ec) > 3 and ec.lower() not in _GENERIC_STRESSOR_BLACKLIST:
            if not any(ec.lower() in c.lower() or c.lower() in ec.lower() for c in coping):
                coping.append(ec[:80])
                coping = coping[-12:]

        kc = str(pu.get("key_context") or "").strip()
        if kc and len(kc) > 4 and kc.lower() not in {"null", "none"}:
            key_context = kc[:240]

        res_str = str(resolved_stressor or pu.get("resolved_stressor") or "").strip().lower()
        if res_str and len(res_str) > 2:
            stressors = [s for s in stressors if res_str not in s.lower() and s.lower() not in res_str]

        for raw_fact in (pu.get("personal_facts") or []):
            f_clean = str(raw_fact or "").strip()
            if _is_durable_fact(f_clean):
                indexed_facts.append(f_clean[:120])
                if not any(f_clean.lower() in f.lower() or f.lower() in f_clean.lower() for f in facts):
                    facts.append(f_clean[:120])
        facts = [f for f in facts if _is_durable_fact(f)][-30:]
        lore_obj["facts"] = facts

        saved_strengths: List[str] = list(lore_obj.get("strengths") or [])
        for st in clean_strengths:
            if st and not any(st.lower() in ex.lower() or ex.lower() in st.lower() for ex in saved_strengths):
                saved_strengths.append(st[:80])
        lore_obj["strengths"] = saved_strengths[-12:]

        base_row = conn.execute(
            "SELECT AVG(overall_wellness) AS base_w FROM mental_health_records WHERE user_id = ? AND is_meaningful_turn = 1",
            (user_id,),
        ).fetchone()
        if not base_row or base_row["base_w"] is None:
            base_row = conn.execute(
                "SELECT AVG(overall_wellness) AS base_w FROM mental_health_records WHERE user_id = ?",
                (user_id,),
            ).fetchone()
        base_w = round(float(base_row["base_w"]), 1) if base_row and base_row["base_w"] is not None else avg_w

        conn.execute(
            """
            INSERT INTO clinical_profiles (user_id, key_context, recurring_stressors, effective_coping, relational_lore, baseline_wellness, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                key_context = excluded.key_context,
                recurring_stressors = excluded.recurring_stressors,
                effective_coping = excluded.effective_coping,
                relational_lore = excluded.relational_lore,
                baseline_wellness = excluded.baseline_wellness,
                updated_at = excluded.updated_at
            """,
            (user_id, key_context, json.dumps(stressors), json.dumps(coping), json.dumps(lore_obj), base_w, now),
        )
        conn.commit()
    finally:
        conn.close()

    # Index semantic memories exclusively inside this user's own sqlite-vec vault (Phase 5)
    try:
        for f_txt in indexed_facts:
            index_user_memory(user_id, session_id, "fact", f_txt)
        if user_text and len(user_text.strip().split()) >= 5 and not _COMPANION_ALIAS_NOISE_RE.search(user_text):
            index_user_memory(user_id, session_id, "turn", user_text.strip())
    except Exception:
        pass


_QUERY_STOPWORDS = {
    "about", "after", "again", "already", "also", "been", "being", "chat", "could",
    "doing", "every", "feel", "feeling", "from", "have", "hello", "here", "just",
    "know", "last", "like", "mean", "more", "much", "need", "nothing", "please",
    "remember", "right", "session", "some", "something", "speak", "talk", "tell",
    "that", "them", "then", "there", "these", "they", "thing", "think", "this",
    "time", "today", "want", "were", "what", "when", "where", "which", "with",
    "would", "yeah", "your", "youre",
}


def get_clinical_memory_summary(
    user_id: str,
    current_session_id: Optional[str] = None,
    query_text: str = "",
) -> str:
    """Build compact per-user memory context: persistent profile + last session's ending + entire-chats semantic/keyword recall."""
    if not get_user_vault_path(user_id).is_file():
        return ""
    conn = open_user_vault_connection(user_id)
    try:
        cp = conn.execute("SELECT * FROM clinical_profiles WHERE user_id = ?", (user_id,)).fetchone()
        last_sess = conn.execute(
            "SELECT session_id, title, overall_wellness, dominant_emotion, summary, last_active "
            "FROM sessions WHERE user_id = ? AND (? IS NULL OR session_id != ?) "
            "ORDER BY last_active DESC LIMIT 1",
            (user_id, current_session_id, current_session_id),
        ).fetchone()

        last_closing_msgs: List[sqlite3.Row] = []
        if last_sess:
            last_closing_msgs = list(
                reversed(
                    conn.execute(
                        "SELECT role, text FROM messages WHERE session_id = ? AND user_id = ? ORDER BY id DESC LIMIT 4",
                        (last_sess["session_id"], user_id),
                    ).fetchall()
                )
            )

        past_sessions = conn.execute(
            "SELECT session_id, title, overall_wellness, dominant_emotion, summary FROM sessions "
            "WHERE user_id = ? AND (? IS NULL OR session_id != ?) AND summary != '' "
            "ORDER BY last_active DESC LIMIT 3",
            (user_id, current_session_id, current_session_id),
        ).fetchall()

        # Keyword scan across ALL past user sessions inside this user's vault
        keyword_hits: List[str] = []
        q_tokens = [
            tok for tok in re.findall(r"[a-zA-Z0-9]{4,}", (query_text or "").lower())
            if tok not in _QUERY_STOPWORDS
        ][:5]
        if q_tokens:
            like_clauses = " OR ".join("LOWER(m.text) LIKE ?" for _ in q_tokens)
            params: List[Any] = [user_id, current_session_id, current_session_id] + [f"%{t}%" for t in q_tokens]
            sql_hits = conn.execute(
                f"SELECT s.title, m.text FROM messages m "
                f"JOIN sessions s ON m.session_id = s.session_id "
                f"WHERE m.user_id = ? AND m.role = 'user' "
                f"AND (? IS NULL OR m.session_id != ?) AND ({like_clauses}) "
                f"ORDER BY m.id DESC LIMIT 3",
                params,
            ).fetchall()
            for r in sql_hits:
                txt = re.sub(r"\s+", " ", (r["text"] or "").strip())
                if len(txt) >= 6 and not _COMPANION_ALIAS_NOISE_RE.search(txt):
                    keyword_hits.append(f"[{r['title']}] {txt[:130]}")
    finally:
        conn.close()

    lines: List[str] = []
    known_facts: List[str] = []
    if cp:
        try:
            lore_obj = json.loads(cp["relational_lore"] or "{}")
            known_facts = [f for f in (lore_obj.get("facts") or []) if _is_durable_fact(str(f))]
            if known_facts:
                lines.append(f"What you already know about them: {'; '.join(known_facts[-8:])}")
        except Exception:
            pass
        if cp["key_context"] and _is_durable_fact(cp["key_context"]) and not lines:
            lines.append(f"Context: {cp['key_context']}")
        stressors = json.loads(cp["recurring_stressors"] or "[]")
        if stressors:
            lines.append(f"Things that bothered them before: {', '.join(stressors[-4:])}")
        coping = json.loads(cp["effective_coping"] or "[]")
        if coping:
            lines.append(f"Things they enjoy / that cheer them up: {', '.join(coping[-4:])}")

    # Last session closing handoff so any new session can pick up naturally from where the previous session ended
    last_closing_low = ""
    if last_sess and last_closing_msgs:
        closing_lines = []
        skip_next_assistant = False
        for m in last_closing_msgs:
            snippet = re.sub(r"\s+", " ", (m["text"] or "").strip())[:140]
            if not snippet:
                continue
            if m["role"] == "user":
                if _COMPANION_ALIAS_NOISE_RE.search(snippet):
                    skip_next_assistant = True
                    continue
                skip_next_assistant = False
                closing_lines.append(f"  USER: {snippet}")
            else:
                if skip_next_assistant or _COMPANION_ALIAS_NOISE_RE.search(snippet):
                    skip_next_assistant = False
                    continue
                closing_lines.append(f"  COMPANION: {snippet}")
        if closing_lines:
            last_closing_low = " ".join(closing_lines).lower()
            lines.append(
                f"Where your last chat ('{last_sess['title']}') ended (continue naturally from here if relevant):\n"
                + "\n".join(closing_lines)
            )

    # Entire-chats semantic + keyword recall from ONLY this user's own sqlite-vec vault
    known_low = " ".join(known_facts[-8:]).lower() + " " + last_closing_low
    recalled_snippets: List[str] = []
    if query_text and len(query_text.strip()) >= 4:
        try:
            hits = search_user_memories(user_id, query_text, top_k=5, exclude_session_id=current_session_id)
            for h in hits:
                htxt = re.sub(r"\s+", " ", str(h.get("text") or "").strip())
                if len(htxt) >= 6 and htxt.lower() not in known_low and _is_durable_fact(htxt):
                    recalled_snippets.append(htxt[:140])
        except Exception:
            pass

    for kh in keyword_hits:
        if kh.lower() not in known_low and not any(kh.lower() in r.lower() for r in recalled_snippets):
            recalled_snippets.append(kh)

    if recalled_snippets:
        lines.append(f"Related moments from earlier chats: {' | '.join(recalled_snippets[:3])}")

    for s in past_sessions[:2]:
        if last_sess and s["session_id"] == last_sess["session_id"] and last_closing_msgs:
            continue
        lines.append(f"Earlier Chat '{s['title']}': {s['summary']}")

    combined = "\n".join(lines)
    return combined[:1200]


def record_grounding_completion(
    user_id: str,
    mode: str = "box",
    cycles_completed: int = 4,
    duration_seconds: int = 64,
    session_id: str = "",
) -> Dict[str, Any]:
    """Persist a completed Guided Grounding Breath session strictly inside this user's vault & coping profile."""
    clean_mode = "Vagus Breathing (4-7-8)" if str(mode).lower() in {"478", "vagus"} else "Box Breathing (4-4-4-4)"
    cycles = max(1, min(20, int(cycles_completed or 4)))
    dur = max(10, min(3600, int(duration_seconds or 64)))
    now = datetime.now().isoformat()

    vconn = open_user_vault_connection(user_id)
    try:
        vconn.execute(
            "INSERT INTO grounding_logs (session_id, mode, cycles_completed, duration_seconds, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (session_id or "", clean_mode, cycles, dur, now),
        )
        cp = vconn.execute("SELECT effective_coping FROM clinical_profiles WHERE user_id = ?", (user_id,)).fetchone()
        coping = json.loads(cp["effective_coping"]) if (cp and cp["effective_coping"]) else []
        if clean_mode not in coping:
            coping.append(clean_mode)
            coping = coping[-12:]
        vconn.execute(
            "INSERT INTO clinical_profiles (user_id, effective_coping, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT(user_id) DO UPDATE SET effective_coping = excluded.effective_coping, updated_at = excluded.updated_at",
            (user_id, json.dumps(coping), now),
        )
        cnt_row = vconn.execute("SELECT COUNT(*) AS cnt FROM grounding_logs").fetchone()
        total_cnt = int(cnt_row["cnt"]) if cnt_row else 1
        vconn.commit()
    finally:
        vconn.close()

    try:
        index_user_memory(
            user_id,
            session_id or "",
            "coping",
            f"Completed {cycles} cycles of {clean_mode} to calm down",
        )
    except Exception:
        pass
    return {"ok": True, "mode": clean_mode, "cycles_completed": cycles, "duration_seconds": dur, "grounding_count": total_cnt}


def save_quick_checkin(
    user_id: str,
    mood_score: int,
    stress_score: int,
    note: str = "",
) -> Dict[str, Any]:
    """Save an optional 2-question self-reported check-in strictly inside this user's vault to calibrate trends."""
    mood = max(1, min(5, int(mood_score)))
    stress = max(1, min(5, int(stress_score)))
    clean_note = sanitize_display_text(note or "", max_len=240)
    wellness_est = round(max(25.0, min(96.0, 45.0 + (mood - 1) * 10.5 - (stress - 1) * 4.5)), 1)
    now = datetime.now().isoformat()

    vconn = open_user_vault_connection(user_id)
    try:
        vconn.execute(
            "INSERT INTO checkin_logs (mood_score, stress_score, wellness_estimate, note, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (mood, stress, wellness_est, clean_note, now),
        )
        # If the user has few reflections, anchor baseline gently to their lived self-report too
        rec_cnt = vconn.execute(
            "SELECT COUNT(*) AS cnt FROM mental_health_records WHERE user_id = ? AND is_meaningful_turn = 1",
            (user_id,),
        ).fetchone()
        if rec_cnt and int(rec_cnt["cnt"]) == 0:
            vconn.execute(
                "INSERT INTO clinical_profiles (user_id, baseline_wellness, updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(user_id) DO UPDATE SET baseline_wellness = excluded.baseline_wellness, updated_at = excluded.updated_at",
                (user_id, wellness_est, now),
            )
        cnt_row = vconn.execute("SELECT COUNT(*) AS cnt FROM checkin_logs").fetchone()
        total_cnt = int(cnt_row["cnt"]) if cnt_row else 1
        vconn.commit()
    finally:
        vconn.close()

    if clean_note and len(clean_note.split()) >= 3:
        try:
            index_user_memory(
                user_id,
                "",
                "checkin",
                f"Self check-in (Mood {mood}/5, Stress {stress}/5): {clean_note}",
            )
        except Exception:
            pass
    return {
        "ok": True,
        "mood_score": mood,
        "stress_score": stress,
        "wellness_estimate": wellness_est,
        "note": clean_note,
        "created_at": now,
        "checkin_count": total_cnt,
    }


def manage_profile_memory(
    user_id: str,
    action: str,
    kind: str,
    value: str,
    new_value: Optional[str] = None,
) -> Dict[str, Any]:
    """Allow an authenticated user to edit or remove any stored fact, stressor, coping, or strength inside their own vault."""
    clean_val = (value or "").strip()
    if not clean_val:
        raise ValueError("Missing memory value.")
    if kind not in {"fact", "stressor", "coping", "strength"}:
        raise ValueError("Invalid memory kind.")
    if action not in {"delete", "update"}:
        raise ValueError("Invalid action.")

    vconn = open_user_vault_connection(user_id)
    now = datetime.now().isoformat()
    try:
        cp = vconn.execute("SELECT * FROM clinical_profiles WHERE user_id = ?", (user_id,)).fetchone()
        if not cp:
            return {"ok": False, "changed": False}
        stressors = json.loads(cp["recurring_stressors"] or "[]")
        coping = json.loads(cp["effective_coping"] or "[]")
        try:
            lore = json.loads(cp["relational_lore"] or "{}")
            if not isinstance(lore, dict):
                lore = {}
        except Exception:
            lore = {}
        facts = list(lore.get("facts") or [])
        strengths = list(lore.get("strengths") or [])

        def _apply_list(items: List[str]) -> tuple[List[str], bool]:
            changed = False
            out: List[str] = []
            for item in items:
                if str(item).strip().lower() == clean_val.lower():
                    changed = True
                    if action == "update" and new_value and new_value.strip():
                        out.append(new_value.strip()[:120])
                else:
                    out.append(item)
            return out, changed

        did_change = False
        if kind == "fact":
            facts, did_change = _apply_list(facts)
            lore["facts"] = facts
        elif kind == "strength":
            strengths, did_change = _apply_list(strengths)
            lore["strengths"] = strengths
        elif kind == "stressor":
            stressors, did_change = _apply_list(stressors)
        elif kind == "coping":
            coping, did_change = _apply_list(coping)

        vconn.execute(
            "UPDATE clinical_profiles SET recurring_stressors = ?, effective_coping = ?, relational_lore = ?, updated_at = ? "
            "WHERE user_id = ?",
            (json.dumps(stressors), json.dumps(coping), json.dumps(lore), now, user_id),
        )
        if kind == "fact":
            mem_ids = [
                int(r["id"])
                for r in vconn.execute("SELECT id, text FROM memory_entries").fetchall()
                if str(r["text"]).strip().lower() == clean_val.lower()
            ]
            if mem_ids:
                ph = ",".join("?" for _ in mem_ids)
                vconn.execute(f"DELETE FROM vec_memories WHERE memory_id IN ({ph})", mem_ids)
                vconn.execute(f"DELETE FROM memory_entries WHERE id IN ({ph})", mem_ids)
                did_change = True
        vconn.commit()
    finally:
        vconn.close()

    if action == "update" and kind == "fact" and new_value and new_value.strip():
        try:
            index_user_memory(user_id, "", "fact", new_value.strip()[:120])
        except Exception:
            pass
    return {"ok": True, "changed": did_change}


def get_session_insights(user_id: str, session_id: str) -> Dict[str, Any]:
    """Return latest wellness, all 7 dimensions, vocal biomarkers & strengths for the UI Insights drawer."""
    if not get_user_vault_path(user_id).is_file():
        return {
            "overall_wellness": 75.0,
            "dominant_state": "Calm",
            "evidence": {},
            "dimensions": [{"key": k, "label": lbl, "score": 0, "quote": ""} for k, lbl in _DIM_LABELS.items()],
            "summary_snippet": "",
            "reflection_count": 0,
            "voice_biomarkers": None,
            "strengths": [],
        }
    conn = open_user_vault_connection(user_id)
    try:
        sess = conn.execute(
            "SELECT title, overall_wellness, dominant_emotion FROM sessions WHERE session_id = ? AND user_id = ?",
            (session_id, user_id),
        ).fetchone()
        rec = conn.execute(
            "SELECT overall_wellness, dominant_state, evidence_json, summary_snippet, "
            "voice_semitone_std, strengths_json, voice_pause_ratio, voice_bpm, voice_tone_label, vocal_adjustment "
            "FROM mental_health_records WHERE session_id = ? AND user_id = ? ORDER BY id DESC LIMIT 1",
            (session_id, user_id),
        ).fetchone()
        voice_rec = conn.execute(
            "SELECT voice_semitone_std, voice_pause_ratio, voice_bpm, voice_tone_label, vocal_adjustment "
            "FROM mental_health_records WHERE session_id = ? AND user_id = ? "
            "AND (voice_semitone_std IS NOT NULL OR voice_bpm IS NOT NULL) ORDER BY id DESC LIMIT 1",
            (session_id, user_id),
        ).fetchone()
        count_row = conn.execute(
            "SELECT COUNT(*) AS cnt FROM mental_health_records WHERE session_id = ? AND user_id = ?",
            (session_id, user_id),
        ).fetchone()
    finally:
        conn.close()

    evidence = json.loads(rec["evidence_json"]) if (rec and rec["evidence_json"]) else {}
    dimensions = []
    for k, lbl in _DIM_LABELS.items():
        info = evidence.get(k) if isinstance(evidence, dict) else {}
        dimensions.append(
            {
                "key": k,
                "label": lbl,
                "score": int(info.get("score") or 0) if isinstance(info, dict) else 0,
                "quote": str(info.get("quote") or "") if isinstance(info, dict) else "",
            }
        )
    v_src = voice_rec or rec
    voice_bio = None
    if v_src and (v_src["voice_semitone_std"] is not None or v_src["voice_bpm"] is not None or v_src["voice_tone_label"]):
        voice_bio = {
            "semitone_std": v_src["voice_semitone_std"],
            "pause_ratio": v_src["voice_pause_ratio"],
            "bpm": v_src["voice_bpm"],
            "tone_label": v_src["voice_tone_label"] or "",
            "vocal_adjustment": v_src["vocal_adjustment"] or 0.0,
        }
    strengths_list: List[str] = []
    if rec and rec["strengths_json"]:
        try:
            strengths_list = [str(s) for s in json.loads(rec["strengths_json"]) if s]
        except Exception:
            strengths_list = []

    return {
        "session_title": sess["title"] if sess else "Conversation",
        "overall_wellness": round(float(sess["overall_wellness"]), 1) if sess else 75.0,
        "dominant_state": (rec["dominant_state"] if rec else (sess["dominant_emotion"] if sess else "Calm")),
        "evidence": evidence,
        "dimensions": dimensions,
        "summary_snippet": rec["summary_snippet"] if rec else "",
        "reflection_count": int(count_row["cnt"]) if count_row else 0,
        "voice_biomarkers": voice_bio,
        "strengths": strengths_list,
    }


_DIM_LABELS = {
    "stress_tension": "Stress & Pressure",
    "worry_apprehension": "Worry & Apprehension",
    "fatigue_exhaustion": "Fatigue & Low Energy",
    "emotional_heaviness": "Emotional Heaviness",
    "loneliness_isolation": "Loneliness & Isolation",
    "sleep_restlessness": "Sleep & Restlessness",
    "rumination_overwhelm": "Overthinking & Overwhelm",
}


def get_analytics_summary(user_id: str) -> Dict[str, Any]:
    """Compute per-user longitudinal KPIs, trajectory, dimension breakdowns, strengths & voice semitones strictly scoped to user_id."""
    rconn = get_connection()
    user_row = rconn.execute("SELECT display_name FROM users WHERE id = ?", (user_id,)).fetchone()
    rconn.close()

    if get_user_vault_path(user_id).is_file():
        vconn = open_user_vault_connection(user_id)
        try:
            cp = vconn.execute("SELECT * FROM clinical_profiles WHERE user_id = ?", (user_id,)).fetchone()
            session_rows = vconn.execute(
                "SELECT session_id, title, overall_wellness, dominant_emotion, summary, created_at, last_active "
                "FROM sessions WHERE user_id = ? ORDER BY created_at ASC",
                (user_id,),
            ).fetchall()
            record_rows = vconn.execute(
                "SELECT r.* FROM mental_health_records r "
                "JOIN sessions s ON r.session_id = s.session_id "
                "WHERE r.user_id = ? AND s.user_id = ? ORDER BY r.id ASC",
                (user_id, user_id),
            ).fetchall()
            grounding_rows = vconn.execute(
                "SELECT id, session_id, mode, cycles_completed, duration_seconds, created_at "
                "FROM grounding_logs ORDER BY id DESC LIMIT 25"
            ).fetchall()
            checkin_rows = vconn.execute(
                "SELECT id, mood_score, stress_score, wellness_estimate, note, created_at "
                "FROM checkin_logs ORDER BY id DESC LIMIT 30"
            ).fetchall()
        finally:
            vconn.close()
    else:
        cp = None
        session_rows = []
        record_rows = []
        grounding_rows = []
        checkin_rows = []

    records_by_sess: Dict[str, List[Dict[str, Any]]] = {}
    for rec in record_rows:
        rd = dict(rec)
        records_by_sess.setdefault(rd["session_id"], []).append(rd)

    dim_accum: Dict[str, Dict[str, Any]] = {
        k: {"label": lbl, "scores": [], "quotes": []} for k, lbl in _DIM_LABELS.items()
    }
    timeline_points: List[Dict[str, Any]] = []
    semitones_all: List[float] = []
    pauses_all: List[float] = []
    bpms_all: List[int] = []
    observed_strengths: List[str] = []

    for s_row in session_rows:
        s = dict(s_row)
        sid = s["session_id"]
        recs = records_by_sess.get(sid, [])
        meaningful_w = [
            float(r["overall_wellness"])
            for r in recs
            if r.get("overall_wellness") is not None and r.get("is_meaningful_turn", 1) == 1
        ]
        w_scores = meaningful_w or [float(r["overall_wellness"]) for r in recs if r.get("overall_wellness") is not None]
        s_semis = [float(r["voice_semitone_std"]) for r in recs if r.get("voice_semitone_std") is not None]
        s_pauses = [float(r["voice_pause_ratio"]) for r in recs if r.get("voice_pause_ratio") is not None]
        s_bpms = [int(r["voice_bpm"]) for r in recs if r.get("voice_bpm") is not None]
        semitones_all.extend(s_semis)
        pauses_all.extend(s_pauses)
        bpms_all.extend(s_bpms)

        sess_stress: List[int] = []
        sess_worry: List[int] = []
        sess_fatigue: List[int] = []
        sess_heaviness: List[int] = []
        sess_quotes: List[str] = []
        sess_reasons: Dict[str, Dict[str, Any]] = {}

        for r in recs:
            try:
                s_list = json.loads(r.get("strengths_json") or "[]")
                for item in s_list:
                    if item and item not in observed_strengths:
                        observed_strengths.append(str(item))
            except Exception:
                pass

            try:
                ev = json.loads(r.get("evidence_json") or "{}")
            except Exception:
                ev = {}
            if not isinstance(ev, dict):
                ev = {}

            for dim, info in ev.items():
                if dim not in dim_accum or not isinstance(info, dict):
                    continue
                score = int(info.get("score") or 0)
                quote = str(info.get("quote") or "").strip()
                dim_accum[dim]["scores"].append(score)
                if score > 0:
                    if quote and quote not in dim_accum[dim]["quotes"]:
                        dim_accum[dim]["quotes"].append(quote)
                    if quote and quote not in sess_quotes:
                        sess_quotes.append(quote)
                    prev = sess_reasons.get(dim)
                    if prev is None or score > prev["score"]:
                        sess_reasons[dim] = {
                            "key": dim,
                            "label": _DIM_LABELS[dim],
                            "score": score,
                            "quote": quote,
                        }
                if dim == "stress_tension":
                    sess_stress.append(score)
                elif dim == "worry_apprehension":
                    sess_worry.append(score)
                elif dim == "fatigue_exhaustion":
                    sess_fatigue.append(score)
                elif dim == "emotional_heaviness":
                    sess_heaviness.append(score)

        session_wellness = int(round(float(np.mean(w_scores)))) if w_scores else (
            int(round(float(s["overall_wellness"]))) if s.get("overall_wellness") is not None else None
        )
        avg_pitch = round(float(np.mean(s_semis)), 2) if s_semis else None
        reasons_list = sorted(sess_reasons.values(), key=lambda x: x["score"], reverse=True)
        because_items = [
            f'{item["label"]} (Level {item["score"]}/3)' + (f' - "{item["quote"]}"' if item.get("quote") else "")
            for item in reasons_list
        ]
        if because_items:
            because_summary = " • ".join(because_items[:3])
        elif session_wellness is not None and session_wellness >= 75:
            because_summary = "Balanced mood: no elevated tension, fatigue, or heavy signals detected."
        else:
            because_summary = "Normal check-in dialogue recorded."

        timeline_points.append(
            {
                "session_id": sid,
                "title": s.get("title") or "Conversation",
                "date": str(s.get("created_at") or "")[:10],
                "time": str(s.get("created_at") or "")[11:16] if len(str(s.get("created_at") or "")) >= 16 else "",
                "wellness": session_wellness,
                "dominant_emotion": s.get("dominant_emotion") or "Calm",
                "reflections_count": len(recs),
                "stress_avg": round(float(np.mean(sess_stress)), 1) if sess_stress else 0.0,
                "worry_avg": round(float(np.mean(sess_worry)), 1) if sess_worry else 0.0,
                "fatigue_avg": round(float(np.mean(sess_fatigue)), 1) if sess_fatigue else 0.0,
                "heaviness_avg": round(float(np.mean(sess_heaviness)), 1) if sess_heaviness else 0.0,
                "voice_semitone": avg_pitch,
                "summary": s.get("summary") or "",
                "quotes": sess_quotes[:4],
                "reasons": reasons_list[:4],
                "because_of_what": because_summary,
            }
        )

    total_sessions = len(session_rows)
    total_reflections = len(record_rows)
    valid_wellness = [p["wellness"] for p in timeline_points if p.get("wellness") is not None and p["reflections_count"] > 0]
    baseline = round(float(cp["baseline_wellness"]), 1) if cp and cp["baseline_wellness"] is not None else 75.0

    if valid_wellness:
        lifetime_avg = int(round(float(np.mean(valid_wellness))))
        recent_slice = valid_wellness[-3:] if len(valid_wellness) >= 3 else valid_wellness
        recent_avg = int(round(float(np.mean(recent_slice))))
        delta = round(recent_avg - baseline, 1)
        if delta >= 3.0:
            traj_status = "Improving"
            traj_desc = f"+{delta} pts vs baseline. Mood and energy are trending positively."
        elif delta <= -3.0:
            traj_status = "Carrying Strain"
            traj_desc = f"{delta} pts vs baseline. Recent chats showed heavier tiredness or tension."
        else:
            traj_status = "Steady & Balanced"
            traj_desc = f"{delta:+} pts vs baseline. Consistent equilibrium maintained across sessions."
    else:
        lifetime_avg = None
        recent_avg = None
        delta = 0.0
        traj_status = "New Profile"
        traj_desc = "Start a conversation to build your personal timeline and baseline."

    symptom_distributions = [
        {
            "key": k,
            "label": data["label"],
            "average_score": round(float(np.mean(data["scores"])), 2) if data["scores"] else 0.0,
            "max_score": 3.0,
            "quote_count": len(data["quotes"]),
            "quotes": data["quotes"][:3],
        }
        for k, data in dim_accum.items()
    ]

    personal_facts: List[str] = []
    stressors_list: List[str] = []
    coping_list: List[str] = []
    key_context = ""
    if cp:
        key_context = cp["key_context"] or ""
        try:
            lore_obj = json.loads(cp["relational_lore"] or "{}")
            personal_facts = [f for f in (lore_obj.get("facts") or []) if _is_durable_fact(str(f))]
            for st in (lore_obj.get("strengths") or []):
                if st and str(st) not in observed_strengths:
                    observed_strengths.append(str(st))
        except Exception:
            personal_facts = []
        stressors_list = json.loads(cp["recurring_stressors"] or "[]")
        coping_list = json.loads(cp["effective_coping"] or "[]")

    avg_semitone_lifetime = round(float(np.mean(semitones_all)), 2) if semitones_all else None
    avg_pause_lifetime = round(float(np.mean(pauses_all)), 3) if pauses_all else None
    avg_bpm_lifetime = int(round(float(np.mean(bpms_all)))) if bpms_all else None
    grounding_list = [dict(g) for g in grounding_rows]
    grounding_count = len(grounding_list)
    grounding_minutes = round(sum(int(g.get("duration_seconds") or 0) for g in grounding_list) / 60.0, 1)
    checkin_list = [dict(c) for c in checkin_rows]
    checkin_count = len(checkin_list)
    try:
        vec_count = count_user_memories(user_id)
    except Exception:
        vec_count = 0

    return {
        "kpis": {
            "lifetime_wellness": lifetime_avg,
            "recent_wellness": recent_avg,
            "baseline_wellness": baseline if valid_wellness else None,
            "trajectory_delta": delta,
            "trajectory_status": traj_status,
            "trajectory_desc": traj_desc,
            "total_sessions": total_sessions,
            "total_reflections": total_reflections,
            "average_voice_semitones": avg_semitone_lifetime,
            "average_voice_pause_ratio": avg_pause_lifetime,
            "average_voice_bpm": avg_bpm_lifetime,
            "semantic_memories_count": vec_count,
            "grounding_count": grounding_count,
            "grounding_minutes": grounding_minutes,
            "checkin_count": checkin_count,
        },
        "profile": {
            "user_name": user_row["display_name"] if user_row else "Guest Space",
            "key_context": key_context,
            "recurring_stressors": stressors_list,
            "effective_coping": coping_list,
            "personal_facts": personal_facts[-15:],
            "baseline_wellness": baseline,
        },
        "timeline": timeline_points,
        "symptoms": symptom_distributions,
        "observed_strengths": observed_strengths[:10],
        "grounding_logs": grounding_list[:10],
        "checkin_logs": checkin_list[:12],
        "schema_version": VAULT_SCHEMA_VERSION,
        "total_sessions": total_sessions,
        "baseline_wellness": baseline,
        "sessions": [dict(s) for s in reversed(session_rows)],
    }


def export_user_backup_bundle(user_id: str, passphrase: str) -> tuple[bytes, str]:
    """Serialize all user data (profile, memories, vector vault, sessions, records, messages) into an encrypted .arogya file."""
    rconn = get_connection()
    user_row = rconn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    rconn.close()
    if not user_row:
        raise LookupError("Authenticated local profile not found.")

    vconn = open_user_vault_connection(user_id)
    try:
        profile_row = vconn.execute("SELECT * FROM clinical_profiles WHERE user_id = ?", (user_id,)).fetchone()
        session_rows = vconn.execute("SELECT * FROM sessions WHERE user_id = ? ORDER BY created_at ASC", (user_id,)).fetchall()
        message_rows = vconn.execute("SELECT * FROM messages WHERE user_id = ? ORDER BY id ASC", (user_id,)).fetchall()
        record_rows = vconn.execute("SELECT * FROM mental_health_records WHERE user_id = ? ORDER BY id ASC", (user_id,)).fetchall()
        grounding_rows = vconn.execute("SELECT * FROM grounding_logs ORDER BY id ASC").fetchall()
        checkin_rows = vconn.execute("SELECT * FROM checkin_logs ORDER BY id ASC").fetchall()
    finally:
        vconn.close()

    try:
        vec_memories = export_user_vault_memories(user_id)
    except Exception:
        vec_memories = []

    bundle = {
        "exported_at": datetime.now().isoformat(),
        "schema_version": VAULT_SCHEMA_VERSION,
        "user": dict(user_row),
        "clinical_profile": dict(profile_row) if profile_row else None,
        "sessions": [dict(s) for s in session_rows],
        "messages": [dict(m) for m in message_rows],
        "mental_health_records": [dict(r) for r in record_rows],
        "grounding_logs": [dict(g) for g in grounding_rows],
        "checkin_logs": [dict(c) for c in checkin_rows],
        "vector_memories": vec_memories,
    }
    encrypted_bytes = encrypt_profile_backup(bundle, passphrase)
    filename = f"{user_row['username']}_{user_row['id']}.arogya"
    return encrypted_bytes, filename


def import_user_backup_bundle(raw_bytes: bytes, passphrase: str) -> Dict[str, Any]:
    """Decrypt and atomically restore a portable .arogya profile backup into local auth DB + dedicated user vault (max 7)."""
    bundle = decrypt_profile_backup(raw_bytes, passphrase)
    u = bundle["user"]
    user_id = u["id"]
    now = datetime.now().isoformat()

    rconn = get_connection()
    try:
        existing_self = rconn.execute("SELECT id FROM users WHERE id = ?", (user_id,)).fetchone()
        if not existing_self:
            cnt_row = rconn.execute("SELECT COUNT(*) AS cnt FROM users").fetchone()
            if cnt_row and int(cnt_row["cnt"]) >= settings.max_local_users:
                raise ValueError(
                    f"Prototype limit reached: maximum {settings.max_local_users} separate user accounts allowed on this device."
                )

        # Handle username collision if another distinct local user already holds that handle
        username = u["username"]
        collision = rconn.execute(
            "SELECT id FROM users WHERE LOWER(username) = LOWER(?) AND id != ?",
            (username, user_id),
        ).fetchone()
        if collision:
            username = f"{username}_{user_id.replace('usr_', '')[:4]}"

        rconn.execute(
            """
            INSERT INTO users (id, username, display_name, companion_name, voice_id, password_hash, created_at, last_login)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                username = excluded.username,
                display_name = excluded.display_name,
                companion_name = excluded.companion_name,
                voice_id = excluded.voice_id,
                password_hash = excluded.password_hash,
                last_login = excluded.last_login
            """,
            (
                user_id,
                username,
                u["display_name"],
                u.get("companion_name", "Arogya"),
                u.get("voice_id", "en_female"),
                u.get("password_hash", ""),
                u.get("created_at", now),
                now,
            ),
        )
        for s in bundle.get("sessions", []):
            rconn.execute(
                "INSERT OR IGNORE INTO session_registry (session_id, user_id, created_at) VALUES (?, ?, ?)",
                (s["session_id"], user_id, s.get("created_at", now)),
            )
        rconn.commit()
        user_row = rconn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    finally:
        rconn.close()

    vconn = open_user_vault_connection(user_id)
    try:
        cp = bundle.get("clinical_profile")
        if cp:
            vconn.execute(
                """
                INSERT INTO clinical_profiles (user_id, key_context, recurring_stressors, effective_coping, relational_lore, baseline_wellness, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET
                    key_context = excluded.key_context,
                    recurring_stressors = excluded.recurring_stressors,
                    effective_coping = excluded.effective_coping,
                    relational_lore = excluded.relational_lore,
                    baseline_wellness = excluded.baseline_wellness,
                    updated_at = excluded.updated_at
                """,
                (
                    user_id,
                    cp.get("key_context", ""),
                    cp.get("recurring_stressors", "[]"),
                    cp.get("effective_coping", "[]"),
                    cp.get("relational_lore", "{}"),
                    cp.get("baseline_wellness", 75.0),
                    cp.get("updated_at", now),
                ),
            )
        else:
            vconn.execute("INSERT OR IGNORE INTO clinical_profiles (user_id, updated_at) VALUES (?, ?)", (user_id, now))

        for s in bundle.get("sessions", []):
            vconn.execute(
                """
                INSERT INTO sessions (session_id, user_id, title, overall_wellness, dominant_emotion, summary, created_at, last_active)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(session_id) DO UPDATE SET
                    title = excluded.title,
                    overall_wellness = excluded.overall_wellness,
                    dominant_emotion = excluded.dominant_emotion,
                    summary = excluded.summary,
                    last_active = excluded.last_active
                """,
                (
                    s["session_id"],
                    user_id,
                    s.get("title", "Emotional Wellness Reflection"),
                    s.get("overall_wellness", 75.0),
                    s.get("dominant_emotion", "Calm"),
                    s.get("summary", ""),
                    s.get("created_at", now),
                    s.get("last_active", now),
                ),
            )

        existing_msgs = {
            (r["session_id"], r["role"], r["text"], r["created_at"])
            for r in vconn.execute("SELECT session_id, role, text, created_at FROM messages WHERE user_id = ?", (user_id,)).fetchall()
        }
        for m in bundle.get("messages", []):
            sig = (m["session_id"], m["role"], m["text"], m["created_at"])
            if sig not in existing_msgs:
                vconn.execute(
                    "INSERT INTO messages (session_id, user_id, role, text, created_at) VALUES (?, ?, ?, ?, ?)",
                    (m["session_id"], user_id, m["role"], m["text"], m["created_at"]),
                )
                existing_msgs.add(sig)

        existing_recs = {
            (r["session_id"], r["created_at"])
            for r in vconn.execute("SELECT session_id, created_at FROM mental_health_records WHERE user_id = ?", (user_id,)).fetchall()
        }
        for r in bundle.get("mental_health_records", []):
            rsig = (r["session_id"], r["created_at"])
            if rsig not in existing_recs:
                vconn.execute(
                    "INSERT INTO mental_health_records "
                    "(session_id, user_id, overall_wellness, dominant_state, evidence_json, summary_snippet, "
                    "voice_semitone_std, strengths_json, voice_pause_ratio, voice_bpm, voice_tone_label, "
                    "vocal_adjustment, is_meaningful_turn, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        r["session_id"],
                        user_id,
                        r.get("overall_wellness", 75.0),
                        r.get("dominant_state", "Calm"),
                        r.get("evidence_json", "{}"),
                        r.get("summary_snippet", ""),
                        r.get("voice_semitone_std"),
                        r.get("strengths_json", "[]"),
                        r.get("voice_pause_ratio"),
                        r.get("voice_bpm"),
                        r.get("voice_tone_label", ""),
                        r.get("vocal_adjustment", 0.0),
                        r.get("is_meaningful_turn", 1),
                        r.get("created_at", now),
                    ),
                )
                existing_recs.add(rsig)

        existing_gr = {
            (g["mode"], g["created_at"])
            for g in vconn.execute("SELECT mode, created_at FROM grounding_logs").fetchall()
        }
        for g in bundle.get("grounding_logs", []):
            gsig = (g.get("mode", "Box Breathing (4-4-4-4)"), g.get("created_at", now))
            if gsig not in existing_gr:
                vconn.execute(
                    "INSERT INTO grounding_logs (session_id, mode, cycles_completed, duration_seconds, created_at) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (
                        g.get("session_id", ""),
                        gsig[0],
                        g.get("cycles_completed", 4),
                        g.get("duration_seconds", 64),
                        gsig[1],
                    ),
                )
                existing_gr.add(gsig)

        existing_ck = {
            (c["mood_score"], c["stress_score"], c["created_at"])
            for c in vconn.execute("SELECT mood_score, stress_score, created_at FROM checkin_logs").fetchall()
        }
        for c in bundle.get("checkin_logs", []):
            csig = (int(c.get("mood_score", 3)), int(c.get("stress_score", 3)), c.get("created_at", now))
            if csig not in existing_ck:
                vconn.execute(
                    "INSERT INTO checkin_logs (mood_score, stress_score, wellness_estimate, note, created_at) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (
                        csig[0],
                        csig[1],
                        float(c.get("wellness_estimate", 70.0)),
                        c.get("note", ""),
                        csig[2],
                    ),
                )
                existing_ck.add(csig)

        vconn.commit()
    finally:
        vconn.close()

    try:
        if bundle.get("vector_memories"):
            import_user_vault_memories(user_id, bundle["vector_memories"])
    except Exception:
        pass

    return issue_auth_session(_row_to_user(user_row))


# ---------------------------------------------------------------------------
# Guardian Accounts, One-Time Pairing, Full-Rationale Reports & Alerts
# ---------------------------------------------------------------------------

def _row_to_guardian(row: sqlite3.Row) -> Dict[str, Any]:
    return {
        "id": row["id"],
        "username": row["username"],
        "display_name": row["display_name"],
        "has_password": bool(row["password_hash"]),
        "role": "guardian",
        "created_at": row["created_at"],
        "last_login": row["last_login"],
    }


def list_guardians() -> List[Dict[str, Any]]:
    conn = get_connection()
    rows = conn.execute(
        "SELECT id, username, display_name, password_hash, created_at, last_login FROM guardians ORDER BY last_login DESC"
    ).fetchall()
    conn.close()
    return [_row_to_guardian(r) for r in rows]


def _issue_guardian_session(guardian: Dict[str, Any]) -> Dict[str, Any]:
    token, exp_ts = create_signed_token(guardian["id"])
    now = datetime.now().isoformat()
    expires_at = datetime.fromtimestamp(exp_ts).isoformat()
    conn = get_connection()
    conn.execute(
        "INSERT OR REPLACE INTO guardian_sessions (token, guardian_id, expires_at, created_at) VALUES (?, ?, ?, ?)",
        (token, guardian["id"], expires_at, now),
    )
    conn.commit()
    conn.close()
    return {"guardian": guardian, "session_token": token}


def signup_guardian(
    name: str,
    password: Optional[str] = None,
    handle: Optional[str] = None,
) -> Dict[str, Any]:
    clean_display = sanitize_display_text(name, max_len=36)
    if not clean_display:
        raise ValueError("Please enter your Guardian name.")

    gid_hex = uuid.uuid4().hex[:10]
    guardian_id = f"grd_{gid_hex}"
    base_slug = normalize_username(handle or name)
    now = datetime.now().isoformat()

    conn = get_connection()
    try:
        existing_handle = conn.execute(
            "SELECT id FROM guardians WHERE LOWER(username) = LOWER(?)", (base_slug,)
        ).fetchone()
        username = f"{base_slug}_{gid_hex[:4]}" if existing_handle and not handle else base_slug
        if existing_handle and handle:
            raise ValueError(f"Guardian handle '{base_slug}' is already taken.")

        pw_hash = hash_password(password) if password else ""
        conn.execute(
            "INSERT INTO guardians (id, username, display_name, password_hash, created_at, last_login) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (guardian_id, username, clean_display, pw_hash, now, now),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM guardians WHERE id = ?", (guardian_id,)).fetchone()
    finally:
        conn.close()

    return _issue_guardian_session(_row_to_guardian(row))


def login_guardian(
    identifier: str,
    password: Optional[str] = None,
    guardian_id: Optional[str] = None,
) -> Dict[str, Any]:
    clean_id = (identifier or "").strip()
    clean_gid = (guardian_id or "").strip()
    if not clean_id and not clean_gid:
        raise ValueError("Please enter your Guardian name.")

    conn = get_connection()
    try:
        row = None
        if clean_gid:
            row = conn.execute("SELECT * FROM guardians WHERE id = ?", (clean_gid,)).fetchone()
        if not row and clean_id:
            row = conn.execute("SELECT * FROM guardians WHERE id = ?", (clean_id,)).fetchone()
        if not row and clean_id:
            matches = conn.execute(
                "SELECT * FROM guardians WHERE LOWER(display_name) = LOWER(?)", (clean_id,)
            ).fetchall()
            if len(matches) > 1:
                raise ValueError("Multiple guardian profiles use that name. Tap your card to select yours.")
            if len(matches) == 1:
                row = matches[0]
            else:
                row = conn.execute("SELECT * FROM guardians WHERE LOWER(username) = LOWER(?)", (clean_id,)).fetchone()
        if not row:
            raise LookupError("Guardian account not found. Tap Create Account first.")

        stored_hash = row["password_hash"] or ""
        if stored_hash and (not password or not verify_password(stored_hash, password)):
            raise PermissionError("Incorrect password or PIN for this guardian profile.")

        now = datetime.now().isoformat()
        conn.execute("UPDATE guardians SET last_login = ? WHERE id = ?", (now, row["id"]))
        conn.commit()
        updated = conn.execute("SELECT * FROM guardians WHERE id = ?", (row["id"],)).fetchone()
    finally:
        conn.close()

    return _issue_guardian_session(_row_to_guardian(updated))


def get_guardian_by_token(token: Optional[str]) -> Optional[Dict[str, Any]]:
    if not token:
        return None
    subject = verify_signed_token(token)
    if not subject or not subject.startswith("grd_"):
        return None
    conn = get_connection()
    now = datetime.now().isoformat()
    row = conn.execute(
        "SELECT g.* FROM guardians g JOIN guardian_sessions s ON g.id = s.guardian_id "
        "WHERE s.token = ? AND s.expires_at > ?",
        (token.strip(), now),
    ).fetchone()
    conn.close()
    return _row_to_guardian(row) if row else None


def revoke_guardian_token(token: Optional[str]) -> None:
    if not token:
        return
    conn = get_connection()
    conn.execute("DELETE FROM guardian_sessions WHERE token = ?", (token.strip(),))
    conn.commit()
    conn.close()


def generate_guardian_pair_code(user_id: str, ttl_minutes: int = 15) -> Dict[str, Any]:
    """Generate a single-use 6-digit pairing code to link one Guardian to this User ID."""
    import secrets

    if not user_id or user_id == "guest_user":
        raise PermissionError("Sign into a named user profile first before linking a Guardian.")

    code = f"{secrets.randbelow(900000) + 100000}"
    now_dt = datetime.now()
    exp_dt = now_dt + timedelta(minutes=max(1, ttl_minutes))
    conn = get_connection()
    try:
        conn.execute("DELETE FROM guardian_pair_codes WHERE user_id = ? AND used = 0", (user_id,))
        conn.execute(
            "INSERT OR REPLACE INTO guardian_pair_codes (code, user_id, expires_at, used, created_at) "
            "VALUES (?, ?, ?, 0, ?)",
            (code, user_id, exp_dt.isoformat(), now_dt.isoformat()),
        )
        conn.commit()
    finally:
        conn.close()
    return {"code": code, "expires_at": exp_dt.isoformat(), "user_id": user_id}


def redeem_guardian_pair_code(guardian_id: str, code: str) -> Dict[str, Any]:
    """Verify and consume a single-use 6-digit code, permanently linking Guardian <-> User."""
    clean_code = re.sub(r"\D", "", code or "")
    if len(clean_code) != 6:
        raise ValueError("Please enter the valid 6-digit linking code.")

    now_iso = datetime.now().isoformat()
    conn = get_connection()
    try:
        pc = conn.execute("SELECT * FROM guardian_pair_codes WHERE code = ?", (clean_code,)).fetchone()
        if not pc:
            raise LookupError("Pairing code not found. Ask the user to generate a fresh code.")
        if int(pc["used"]) != 0:
            raise ValueError("This one-time pairing code has already been used.")
        if pc["expires_at"] <= now_iso:
            raise ValueError("This pairing code expired. Generate a new 6-digit code.")

        user_id = pc["user_id"]
        conn.execute("UPDATE guardian_pair_codes SET used = 1 WHERE code = ?", (clean_code,))
        conn.execute(
            "INSERT INTO guardian_links (user_id, guardian_id, status, created_at) VALUES (?, ?, 'active', ?) "
            "ON CONFLICT(user_id, guardian_id) DO UPDATE SET status = 'active'",
            (user_id, guardian_id, now_iso),
        )
        u_row = conn.execute("SELECT id, display_name FROM users WHERE id = ?", (user_id,)).fetchone()
        conn.commit()
    finally:
        conn.close()

    return {
        "linked": True,
        "user": {"id": user_id, "display_name": u_row["display_name"] if u_row else "Linked User"},
    }


def list_guardian_linked_users(guardian_id: str) -> List[Dict[str, Any]]:
    conn = get_connection()
    rows = conn.execute(
        "SELECT l.user_id, l.created_at AS linked_at, u.display_name "
        "FROM guardian_links l JOIN users u ON l.user_id = u.id "
        "WHERE l.guardian_id = ? AND l.status = 'active' ORDER BY l.id ASC",
        (guardian_id,),
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_linked_guardian_ids(user_id: str) -> List[str]:
    conn = get_connection()
    rows = conn.execute(
        "SELECT guardian_id FROM guardian_links WHERE user_id = ? AND status = 'active'",
        (user_id,),
    ).fetchall()
    conn.close()
    return [str(r["guardian_id"]) for r in rows]


def evaluate_and_record_guardian_alert(
    *,
    user_id: str,
    wellness_score: float,
    dominant_state: str,
    evidence: Optional[Dict[str, Any]] = None,
    user_text: str = "",
    is_crisis: bool = False,
    tone_label: str = "",
) -> Optional[Dict[str, Any]]:
    """Persist an alert with verbatim quotes ('Why') when crisis or high emotional strain occurs."""
    quotes: List[str] = []
    reason_parts: List[str] = []
    max_dim_score = 0
    if isinstance(evidence, dict):
        for dim, val in evidence.items():
            if not isinstance(val, dict):
                continue
            sc = int(val.get("score") or 0)
            q = str(val.get("quote") or "").strip()
            if sc > max_dim_score:
                max_dim_score = sc
            if sc >= 1 and q:
                lbl = _DIM_LABELS.get(dim, dim.replace("_", " ").title())
                reason_parts.append(f"{lbl} ({sc}/3)")
                if q not in quotes:
                    quotes.append(q[:180])

    if not quotes and user_text.strip():
        quotes.append(user_text.strip()[:180])

    severity = None
    title = ""
    if is_crisis:
        severity = "critical"
        title = "Immediate Safety Support Triggered"
    elif wellness_score < 58.0 or max_dim_score >= 2:
        severity = "attention"
        title = f"Elevated {dominant_state or 'Strain'} Detected"
    else:
        return None

    tone_txt = f" · Vocal tone: {tone_label}" if tone_label else ""
    reason = "; ".join(reason_parts[:3]) if reason_parts else f"Wellness dipped to {int(round(wellness_score))}/100 ({dominant_state})."
    reason = f"{reason}{tone_txt}".strip()
    now = datetime.now().isoformat()

    conn = get_connection()
    try:
        cur = conn.execute(
            "INSERT INTO guardian_alerts (user_id, severity, title, reason, quotes_json, wellness_score, acknowledged, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, 0, ?)",
            (user_id, severity, title, reason, json.dumps(quotes[:4]), round(float(wellness_score), 1), now),
        )
        alert_id = int(cur.lastrowid)
        conn.commit()
    finally:
        conn.close()

    return {
        "id": alert_id,
        "user_id": user_id,
        "severity": severity,
        "title": title,
        "reason": reason,
        "quotes": quotes[:4],
        "wellness_score": round(float(wellness_score), 1),
        "acknowledged": False,
        "created_at": now,
    }


def get_guardian_alerts(user_id: str, limit: int = 25) -> List[Dict[str, Any]]:
    conn = get_connection()
    rows = conn.execute(
        "SELECT * FROM guardian_alerts WHERE user_id = ? ORDER BY id DESC LIMIT ?",
        (user_id, limit),
    ).fetchall()
    conn.close()
    out: List[Dict[str, Any]] = []
    for r in rows:
        try:
            qs = json.loads(r["quotes_json"] or "[]")
        except Exception:
            qs = []
        out.append(
            {
                "id": int(r["id"]),
                "user_id": r["user_id"],
                "severity": r["severity"],
                "title": r["title"],
                "reason": r["reason"],
                "quotes": [str(q) for q in qs if q],
                "wellness_score": r["wellness_score"],
                "acknowledged": bool(r["acknowledged"]),
                "created_at": r["created_at"],
            }
        )
    return out


def acknowledge_guardian_alert(guardian_id: str, alert_id: int) -> bool:
    conn = get_connection()
    try:
        row = conn.execute("SELECT user_id FROM guardian_alerts WHERE id = ?", (alert_id,)).fetchone()
        if not row:
            return False
        link = conn.execute(
            "SELECT id FROM guardian_links WHERE guardian_id = ? AND user_id = ? AND status = 'active'",
            (guardian_id, row["user_id"]),
        ).fetchone()
        if not link:
            raise PermissionError("Not linked to this user.")
        conn.execute("UPDATE guardian_alerts SET acknowledged = 1 WHERE id = ?", (alert_id,))
        conn.commit()
        return True
    finally:
        conn.close()


def get_guardian_report_for_user(guardian_id: str, target_user_id: Optional[str] = None) -> Dict[str, Any]:
    """Return full wellness analysis WITH verbatim 'Why' quotes & alerts exclusively for an authorized linked Guardian."""
    linked = list_guardian_linked_users(guardian_id)
    if not linked:
        raise PermissionError("No user profile is linked to this Guardian account yet. Enter a 1-time 6-digit code.")

    chosen_uid = (target_user_id or "").strip() or linked[0]["user_id"]
    if not any(item["user_id"] == chosen_uid for item in linked):
        raise PermissionError("This Guardian account is not linked to the requested user.")

    summary = get_analytics_summary(chosen_uid)
    alerts = get_guardian_alerts(chosen_uid, limit=25)
    return {
        **summary,
        "linked_user": {"id": chosen_uid, "display_name": (summary.get("profile") or {}).get("user_name", "Linked User")},
        "linked_users": linked,
        "alerts": alerts,
        "unacknowledged_alerts": sum(1 for a in alerts if not a["acknowledged"]),
    }


def build_guardian_markdown_report(guardian_id: str, target_user_id: Optional[str] = None) -> tuple[str, str]:
    """Render full-rationale Markdown report including verbatim user quotes & 'Because of What' analysis."""
    report = get_guardian_report_for_user(guardian_id, target_user_id=target_user_id)
    kpis = report.get("kpis") or {}
    profile = report.get("profile") or {}
    symptoms = report.get("symptoms") or []
    timeline = report.get("timeline") or []
    alerts = report.get("alerts") or []
    u_name = profile.get("user_name") or "User"

    lines = [
        f"# Arogya Guardian Wellness Report — {u_name}",
        f"- **Generated:** {datetime.now().strftime('%Y-%m-%d %H:%M')}",
        f"- **Baseline / Recent Score:** {kpis.get('baseline_wellness', 'N/A')} / {kpis.get('recent_wellness', 'N/A')} / 100",
        f"- **Trend:** {kpis.get('trajectory_status', 'Steady')} ({kpis.get('trajectory_delta', 0):+g} pts)",
        f"- **Total Sessions / Check-Ins:** {kpis.get('total_sessions', 0)} / {kpis.get('checkin_count', 0)}",
        "",
        "## Active & Recent Alerts (With Words Used)",
    ]
    if alerts:
        for a in alerts[:10]:
            lines.append(f"- **[{a['severity'].upper()}] {a['title']}** ({a['created_at'][:16]}) — {a['reason']}")
            for q in a.get("quotes") or []:
                lines.append(f"  - *Words used:* \"{q}\"")
    else:
        lines.append("- No elevated distress or safety alerts.")

    lines.extend(["", "## Grounded Indicators & Exact Quotes ('Why')"])
    for sym in symptoms:
        lines.append(f"- **{sym.get('label', sym.get('key'))}** — Avg {sym.get('average_score', 0)}/3 ({sym.get('quote_count', 0)} quotes)")
        for q in sym.get("quotes") or []:
            lines.append(f"  - \"{q}\"")

    lines.extend(["", "## Session Analysis ('Because of What')"])
    if timeline:
        for t in reversed(timeline):
            lines.append(f"- **{t.get('title', 'Conversation')}** ({t.get('date', '')} {t.get('time', '')}) — Score: {t.get('wellness', 'N/A')}/100 ({t.get('dominant_emotion', 'Calm')})")
            lines.append(f"  - *Why:* {t.get('because_of_what', '')}")
            for q in t.get("quotes") or []:
                lines.append(f"  - *Words used:* \"{q}\"")
    else:
        lines.append("- No analyzed sessions yet.")

    safe_name = re.sub(r"[^a-zA-Z0-9_-]", "_", u_name)[:24] or "user"
    return "\n".join(lines) + "\n", f"arogya_guardian_report_{safe_name}.md"
