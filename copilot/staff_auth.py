from __future__ import annotations

import hashlib
import hmac
import secrets
import sqlite3
import time
from pathlib import Path

PBKDF2_ITERATIONS = 200_000


def _hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    derived = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt.hex()}${derived.hex()}"


def _verify_password(password: str, encoded: str) -> bool:
    try:
        algorithm, iterations_raw, salt_hex, digest_hex = encoded.split("$", 3)
        if algorithm != "pbkdf2_sha256":
            return False
        iterations = int(iterations_raw)
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(digest_hex)
    except (ValueError, TypeError):
        return False
    actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return hmac.compare_digest(actual, expected)


class StaffAuth:
    def __init__(self, db_path: str) -> None:
        self.db_path = ":memory:" if db_path == ":memory:" else str(db_path)
        if self.db_path != ":memory:":
            parent = Path(self.db_path).parent
            if str(parent) not in {"", "."}:
                parent.mkdir(parents=True, exist_ok=True)
        self._connection: sqlite3.Connection | None = None
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        if self.db_path == ":memory:":
            if self._connection is None:
                self._connection = sqlite3.connect(":memory:", check_same_thread=False)
                self._connection.row_factory = sqlite3.Row
            return self._connection
        connection = sqlite3.connect(self.db_path)
        connection.row_factory = sqlite3.Row
        return connection

    def _init_db(self) -> None:
        conn = self._connect()
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS staff_users (
                staff_id TEXT PRIMARY KEY,
                username TEXT NOT NULL UNIQUE COLLATE NOCASE,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL CHECK(role IN ('staff', 'admin')),
                active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS staff_sessions (
                token_hash TEXT PRIMARY KEY,
                staff_id TEXT NOT NULL,
                role TEXT NOT NULL,
                expires_at REAL NOT NULL,
                revoked_at REAL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS staff_audit_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                staff_id TEXT,
                action TEXT NOT NULL,
                detail TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            """
        )
        conn.commit()
        if self.db_path != ":memory:":
            conn.close()
        self._bootstrap_demo_users()

    def _bootstrap_demo_users(self) -> None:
        import os

        users = (
            (
                "ST-001",
                os.getenv("STAFF_DEMO_USERNAME", "staff").strip() or "staff",
                os.getenv("STAFF_DEMO_PASSWORD", "staff123").strip() or "staff123",
                "staff",
            ),
            (
                "AD-001",
                os.getenv("ADMIN_DEMO_USERNAME", "admin").strip() or "admin",
                os.getenv("ADMIN_DEMO_PASSWORD", "admin123").strip() or "admin123",
                "admin",
            ),
        )
        conn = self._connect()
        now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        for staff_id, username, password, role in users:
            row = conn.execute("SELECT 1 FROM staff_users WHERE staff_id = ?", (staff_id,)).fetchone()
            if row is None:
                conn.execute(
                    "INSERT INTO staff_users(staff_id, username, password_hash, role, active, created_at) "
                    "VALUES (?, ?, ?, ?, 1, ?)",
                    (staff_id, username, _hash_password(password), role, now),
                )
        conn.commit()
        if self.db_path != ":memory:":
            conn.close()

    def login(self, username: str, password: str) -> dict | None:
        conn = self._connect()
        row = conn.execute(
            "SELECT * FROM staff_users WHERE username = ? COLLATE NOCASE AND active = 1",
            (username.strip(),),
        ).fetchone()
        if row is None or not _verify_password(password, row["password_hash"]):
            if self.db_path != ":memory:":
                conn.close()
            return None
        token = secrets.token_urlsafe(32)
        token_hash = hashlib.sha256(token.encode()).hexdigest()
        ttl = 8 * 60 * 60
        now = time.time()
        conn.execute(
            "INSERT INTO staff_sessions(token_hash, staff_id, role, expires_at, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (token_hash, row["staff_id"], row["role"], now + ttl, time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())),
        )
        conn.execute(
            "INSERT INTO staff_audit_log(staff_id, action, detail, created_at) VALUES (?, 'login', 'staff login', ?)",
            (row["staff_id"], time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())),
        )
        conn.commit()
        if self.db_path != ":memory:":
            conn.close()
        return {"token": token, "staff_id": row["staff_id"], "username": row["username"], "role": row["role"]}

    def authenticate(self, token: str) -> dict | None:
        token_hash = hashlib.sha256(token.encode()).hexdigest()
        conn = self._connect()
        row = conn.execute(
            """
            SELECT s.staff_id, s.role, s.expires_at, u.username, u.active
            FROM staff_sessions s
            JOIN staff_users u ON u.staff_id = s.staff_id
            WHERE s.token_hash = ? AND s.revoked_at IS NULL
            """,
            (token_hash,),
        ).fetchone()
        if self.db_path != ":memory:":
            conn.close()
        if row is None or not row["active"] or row["expires_at"] <= time.time():
            return None
        return {"staff_id": row["staff_id"], "username": row["username"], "role": row["role"]}

    def logout(self, token: str) -> None:
        token_hash = hashlib.sha256(token.encode()).hexdigest()
        conn = self._connect()
        conn.execute("UPDATE staff_sessions SET revoked_at = ? WHERE token_hash = ?", (time.time(), token_hash))
        conn.commit()
        if self.db_path != ":memory:":
            conn.close()
