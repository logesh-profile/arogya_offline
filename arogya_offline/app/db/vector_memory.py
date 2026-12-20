"""Per-User Isolated Offline Vector Memory Vault (sqlite-vec + MiniLM ONNX INT8 on CPU, 0 MB GPU VRAM)."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
import re
import sqlite3
import threading
import time
from typing import Any, Dict, List, Optional

import numpy as np

from app.config import settings

EMBED_DIM = 384
VAULT_SCHEMA_VERSION = 3


def _sanitize_vault_id(user_id: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_-]", "_", (user_id or "guest_user").strip())
    return cleaned or "guest_user"


def get_user_vault_path(user_id: str) -> Path:
    """Resolve an isolated per-user SQLite vector vault DB path (physical user separation)."""
    from app.db.sqlite_store import get_db_path

    vault_dir = get_db_path().parent / "user_vaults"
    vault_dir.mkdir(parents=True, exist_ok=True)
    safe_id = _sanitize_vault_id(user_id)
    target = (vault_dir / f"{safe_id}.db").resolve()
    if target.parent != vault_dir.resolve():
        raise PermissionError("Invalid user vault path.")
    return target


class OfflineMiniLMEmbedder:
    """CPU-only ONNX quantized sentence embedder (384-dim, 0 MB GPU VRAM)."""

    def __init__(self) -> None:
        self._session: Any = None
        self._tokenizer: Any = None
        self._lock = threading.Lock()
        self._load_seconds: Optional[float] = None
        self._error: Optional[str] = None

    @property
    def model_dir(self) -> Path:
        return settings.models_dir / "all-minilm-l6-v2"

    @property
    def onnx_path(self) -> Path:
        return self.model_dir / "onnx" / "model_quantized.onnx"

    @property
    def tokenizer_path(self) -> Path:
        return self.model_dir / "tokenizer.json"

    def is_model_present(self) -> bool:
        return self.onnx_path.is_file() and self.tokenizer_path.is_file()

    def is_loaded(self) -> bool:
        return self._session is not None and self._tokenizer is not None

    def status(self) -> Dict[str, Any]:
        return {
            "loaded": self.is_loaded(),
            "model_present": self.is_model_present(),
            "model_dir": str(self.model_dir),
            "embed_dim": EMBED_DIM,
            "device": "cpu",
            "load_seconds": self._load_seconds,
            "error": self._error,
        }

    def warmup(self) -> bool:
        if self.is_loaded():
            return True
        with self._lock:
            if self.is_loaded():
                return True
            if not self.is_model_present():
                self._error = f"Bundled MiniLM ONNX missing at {self.model_dir}"
                return False
            try:
                import onnxruntime as ort
                from tokenizers import Tokenizer

                t0 = time.perf_counter()
                tok = Tokenizer.from_file(str(self.tokenizer_path))
                tok.enable_truncation(max_length=128)
                tok.no_padding()

                opts = ort.SessionOptions()
                opts.inter_op_num_threads = 1
                opts.intra_op_num_threads = 2
                opts.enable_cpu_mem_arena = False
                opts.log_severity_level = 4

                sess = ort.InferenceSession(
                    str(self.onnx_path),
                    providers=["CPUExecutionProvider"],
                    sess_options=opts,
                )
                self._tokenizer = tok
                self._session = sess
                self._load_seconds = round(time.perf_counter() - t0, 2)
                self._error = None
                print(f"[+] Offline Vector Embedder loaded (MiniLM ONNX INT8, CPU) in {self._load_seconds}s")
                return True
            except Exception as exc:
                self._error = str(exc)
                print(f"[!] Offline Vector Embedder load error: {exc}")
                return False

    def embed_text(self, text: str) -> Optional[np.ndarray]:
        clean = (text or "").strip()
        if not clean or not self.warmup():
            return None
        enc = self._tokenizer.encode(clean)
        if not enc.ids:
            return None
        ids = np.array([enc.ids], dtype=np.int64)
        mask = np.array([enc.attention_mask], dtype=np.int64)
        type_ids = np.array([enc.type_ids], dtype=np.int64)

        hidden = self._session.run(
            None,
            {"input_ids": ids, "attention_mask": mask, "token_type_ids": type_ids},
        )[0]
        mask_f = mask.astype(np.float32)[..., None]
        pooled = (hidden * mask_f).sum(axis=1) / np.clip(mask_f.sum(axis=1), 1e-9, None)
        vec = pooled[0].astype(np.float32)
        norm = float(np.linalg.norm(vec))
        if norm > 0:
            vec /= norm
        return vec


local_embedder = OfflineMiniLMEmbedder()
_VAULT_SCHEMA_LOCK = threading.Lock()
_VAULT_SCHEMA_READY: set[str] = set()


def _open_user_vault(user_id: str, *, load_vec: bool = True) -> sqlite3.Connection:
    vault_path = get_user_vault_path(user_id)
    existed = vault_path.is_file()
    path_key = str(vault_path)
    schema_ready = existed and path_key in _VAULT_SCHEMA_READY
    conn = sqlite3.connect(path_key, check_same_thread=False, timeout=10.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=10000;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    if load_vec or not schema_ready:
        import sqlite_vec

        conn.enable_load_extension(True)
        sqlite_vec.load(conn)
        conn.enable_load_extension(False)

    if schema_ready:
        return conn

    conn.execute("PRAGMA journal_mode=WAL;")

    # Full per-user personal data schema inside this user's own physical vault DB
    conn.execute("""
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
    conn.execute("""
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
    conn.execute("""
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
    conn.execute("""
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
    conn.execute("CREATE INDEX IF NOT EXISTS idx_vault_sessions_last ON sessions(last_active DESC)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_vault_messages_sess ON messages(session_id, id ASC)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_vault_records_sess ON mental_health_records(session_id, id DESC)")

    rec_cols = {r[1] for r in conn.execute("PRAGMA table_info(mental_health_records)").fetchall()}
    if "voice_semitone_std" not in rec_cols:
        conn.execute("ALTER TABLE mental_health_records ADD COLUMN voice_semitone_std REAL")
    if "strengths_json" not in rec_cols:
        conn.execute("ALTER TABLE mental_health_records ADD COLUMN strengths_json TEXT DEFAULT '[]'")
    if "voice_pause_ratio" not in rec_cols:
        conn.execute("ALTER TABLE mental_health_records ADD COLUMN voice_pause_ratio REAL")
    if "voice_bpm" not in rec_cols:
        conn.execute("ALTER TABLE mental_health_records ADD COLUMN voice_bpm INTEGER")
    if "voice_tone_label" not in rec_cols:
        conn.execute("ALTER TABLE mental_health_records ADD COLUMN voice_tone_label TEXT DEFAULT ''")
    if "vocal_adjustment" not in rec_cols:
        conn.execute("ALTER TABLE mental_health_records ADD COLUMN vocal_adjustment REAL DEFAULT 0.0")
    if "is_meaningful_turn" not in rec_cols:
        conn.execute("ALTER TABLE mental_health_records ADD COLUMN is_meaningful_turn INTEGER NOT NULL DEFAULT 1")

    conn.execute("""
        CREATE TABLE IF NOT EXISTS grounding_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT DEFAULT '',
            mode TEXT NOT NULL,
            cycles_completed INTEGER NOT NULL DEFAULT 4,
            duration_seconds INTEGER NOT NULL DEFAULT 64,
            created_at TEXT NOT NULL
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_grounding_created ON grounding_logs(created_at DESC)")

    conn.execute("""
        CREATE TABLE IF NOT EXISTS checkin_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            mood_score INTEGER NOT NULL,
            stress_score INTEGER NOT NULL,
            wellness_estimate REAL NOT NULL,
            note TEXT DEFAULT '',
            created_at TEXT NOT NULL
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_checkin_created ON checkin_logs(created_at DESC)")

    conn.execute("""
        CREATE TABLE IF NOT EXISTS screening_assessments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT NOT NULL,
            risk_level TEXT NOT NULL DEFAULT 'low',
            risk_probability REAL NOT NULL DEFAULT 0.0,
            phq9_score INTEGER NOT NULL DEFAULT 0,
            phq9_severity TEXT NOT NULL DEFAULT 'Minimal',
            gad7_score INTEGER NOT NULL DEFAULT 0,
            gad7_severity TEXT NOT NULL DEFAULT 'Minimal',
            phq9_items_json TEXT NOT NULL DEFAULT '{}',
            gad7_items_json TEXT NOT NULL DEFAULT '{}',
            reasons_json TEXT NOT NULL DEFAULT '[]',
            speech_rate_sps REAL,
            created_at TEXT NOT NULL
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_screening_sess ON screening_assessments(session_id, id DESC)")

    cur_ver = conn.execute("PRAGMA user_version").fetchone()[0]
    if cur_ver < VAULT_SCHEMA_VERSION:
        conn.execute(f"PRAGMA user_version = {VAULT_SCHEMA_VERSION}")

    conn.execute("""
        CREATE TABLE IF NOT EXISTS memory_entries (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT NOT NULL,
            kind TEXT NOT NULL,
            text TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
    """)
    conn.execute(f"""
        CREATE VIRTUAL TABLE IF NOT EXISTS vec_memories USING vec0(
            memory_id INTEGER PRIMARY KEY,
            embedding float[{EMBED_DIM}] distance_metric=cosine
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_mem_sess ON memory_entries(session_id)")
    with _VAULT_SCHEMA_LOCK:
        _VAULT_SCHEMA_READY.add(path_key)
    return conn


def open_user_vault_connection(user_id: str, *, load_vec: bool = True) -> sqlite3.Connection:
    """Public helper returning an initialized per-user SQLite + sqlite-vec vault connection."""
    return _open_user_vault(user_id, load_vec=load_vec)


def index_user_memory(
    user_id: str,
    session_id: str,
    kind: str,
    text: str,
) -> Optional[int]:
    """Store and vector-index one memory exclusively inside this user's own sqlite-vec vault."""
    clean = re.sub(r"\s+", " ", (text or "").strip())
    if len(clean) < 4:
        return None

    vec = local_embedder.embed_text(clean)
    if vec is None:
        return None

    now = datetime.now().isoformat()
    conn = _open_user_vault(user_id)
    try:
        dup = conn.execute(
            "SELECT id FROM memory_entries WHERE LOWER(text) = LOWER(?) LIMIT 1",
            (clean,),
        ).fetchone()
        if dup:
            return int(dup["id"])

        cur = conn.execute(
            "INSERT INTO memory_entries (session_id, kind, text, created_at) VALUES (?, ?, ?, ?)",
            (session_id or "", kind or "fact", clean[:320], now),
        )
        mem_id = int(cur.lastrowid)
        conn.execute(
            "INSERT INTO vec_memories (memory_id, embedding) VALUES (?, ?)",
            (mem_id, vec.tobytes()),
        )
        conn.commit()
        return mem_id
    finally:
        conn.close()


def search_user_memories(
    user_id: str,
    query_text: str,
    top_k: int = 4,
    exclude_session_id: Optional[str] = None,
    max_cosine_distance: float = 0.72,
) -> List[Dict[str, Any]]:
    """Retrieve semantically related past memories strictly from this user's private sqlite-vec vault."""
    clean_q = (query_text or "").strip()
    if len(clean_q) < 3:
        return []
    vault_path = get_user_vault_path(user_id)
    if not vault_path.is_file():
        return []

    q_vec = local_embedder.embed_text(clean_q)
    if q_vec is None:
        return []

    conn = _open_user_vault(user_id)
    try:
        rows = conn.execute(
            """
            SELECT m.id, m.session_id, m.kind, m.text, m.created_at, v.distance
            FROM vec_memories v
            JOIN memory_entries m ON m.id = v.memory_id
            WHERE v.embedding MATCH ? AND k = ?
            ORDER BY v.distance ASC
            """,
            (q_vec.tobytes(), max(top_k * 2, 8)),
        ).fetchall()

        results: List[Dict[str, Any]] = []
        for r in rows:
            dist = float(r["distance"])
            if dist > max_cosine_distance:
                continue
            if exclude_session_id and r["session_id"] == exclude_session_id and r["kind"] == "turn":
                continue
            results.append(
                {
                    "id": int(r["id"]),
                    "session_id": r["session_id"],
                    "kind": r["kind"],
                    "text": r["text"],
                    "created_at": r["created_at"],
                    "similarity": round(max(0.0, 1.0 - dist), 3),
                }
            )
            if len(results) >= top_k:
                break
        return results
    finally:
        conn.close()


def count_user_memories(user_id: str) -> int:
    vault_path = get_user_vault_path(user_id)
    if not vault_path.is_file():
        return 0
    conn = _open_user_vault(user_id)
    try:
        row = conn.execute("SELECT COUNT(*) AS cnt FROM memory_entries").fetchone()
        return int(row["cnt"]) if row else 0
    finally:
        conn.close()


def delete_user_session_memories(user_id: str, session_id: str) -> None:
    vault_path = get_user_vault_path(user_id)
    if not vault_path.is_file():
        return
    conn = _open_user_vault(user_id)
    try:
        ids = [
            int(r["id"])
            for r in conn.execute("SELECT id FROM memory_entries WHERE session_id = ?", (session_id,)).fetchall()
        ]
        if ids:
            placeholders = ",".join("?" for _ in ids)
            conn.execute(f"DELETE FROM vec_memories WHERE memory_id IN ({placeholders})", ids)
            conn.execute(f"DELETE FROM memory_entries WHERE id IN ({placeholders})", ids)
            conn.commit()
    finally:
        conn.close()


def export_user_vault_memories(user_id: str) -> List[Dict[str, Any]]:
    vault_path = get_user_vault_path(user_id)
    if not vault_path.is_file():
        return []
    conn = _open_user_vault(user_id)
    try:
        rows = conn.execute(
            "SELECT session_id, kind, text, created_at FROM memory_entries ORDER BY id ASC"
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def import_user_vault_memories(user_id: str, items: List[Dict[str, Any]]) -> int:
    """Rebuild semantic embeddings strictly into this user's own vault during encrypted .arogya restore."""
    imported = 0
    for item in (items or []):
        txt = str(item.get("text") or "").strip()
        if not txt:
            continue
        mid = index_user_memory(
            user_id=user_id,
            session_id=str(item.get("session_id") or ""),
            kind=str(item.get("kind") or "fact"),
            text=txt,
        )
        if mid is not None:
            imported += 1
    return imported
