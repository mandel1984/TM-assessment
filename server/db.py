import hashlib
import hmac
import json
import os
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

ROOT_DIR = Path(__file__).resolve().parent.parent


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def hash_password(password: str, salt: Optional[str] = None) -> str:
    if salt is None:
        salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 120_000)
    return f"pbkdf2_sha256${salt}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        scheme, salt, hex_dk = stored_hash.split("$", 2)
        if scheme != "pbkdf2_sha256":
            return False
        calc = hash_password(password, salt)
        return hmac.compare_digest(calc, stored_hash)
    except Exception:
        return False


class Database:
    def __init__(self, db_path: str):
        p = Path(db_path)
        if not p.is_absolute():
            p = ROOT_DIR / p
        p.parent.mkdir(parents=True, exist_ok=True)
        self.db_path = p
        self._init_schema()

    @contextmanager
    def _connect(self):
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT UNIQUE NOT NULL,
                    display_name TEXT NOT NULL,
                    password_hash TEXT NOT NULL,
                    role TEXT NOT NULL DEFAULT 'staff',
                    is_active INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS lite_records (
                    id INTEGER PRIMARY KEY,
                    owner_id INTEGER NOT NULL,
                    payload_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (owner_id) REFERENCES users(id)
                );
                CREATE INDEX IF NOT EXISTS idx_lite_owner ON lite_records(owner_id);

                CREATE TABLE IF NOT EXISTS full_archives (
                    id TEXT PRIMARY KEY,
                    owner_id INTEGER NOT NULL,
                    payload_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY (owner_id) REFERENCES users(id)
                );
                CREATE INDEX IF NOT EXISTS idx_full_owner ON full_archives(owner_id);
                """
            )

    def ensure_default_admin(self, username: str, password: str, display_name: str) -> None:
        with self._connect() as conn:
            cur = conn.execute("SELECT COUNT(*) AS c FROM users WHERE role = 'admin'")
            if cur.fetchone()["c"] == 0:
                conn.execute(
                    "INSERT INTO users (username, display_name, password_hash, role, is_active, created_at) VALUES (?, ?, ?, 'admin', 1, ?)",
                    (username.strip(), display_name.strip() or "总部管理员", hash_password(password), now_iso()),
                )

    # ---- Users ----
    def get_user_by_username(self, username: str) -> Optional[dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM users WHERE username = ?", (username.strip(),)).fetchone()
            return dict(row) if row else None

    def get_user_by_id(self, uid: int) -> Optional[dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
            return dict(row) if row else None

    def list_users_with_counts(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT u.id, u.username, u.display_name, u.role, u.is_active, u.created_at,
                       (SELECT COUNT(*) FROM lite_records lr WHERE lr.owner_id = u.id) AS lite_count,
                       (SELECT COUNT(*) FROM full_archives fa WHERE fa.owner_id = u.id) AS full_count
                FROM users u
                ORDER BY CASE WHEN u.role = 'admin' THEN 0 ELSE 1 END, u.id ASC
                """
            ).fetchall()
            return [dict(r) for r in rows]

    def create_user(self, username: str, display_name: str, password: str, role: str = "staff") -> dict[str, Any]:
        uname = username.strip()
        dname = display_name.strip() or uname
        if role not in ("admin", "staff"):
            role = "staff"
        with self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO users (username, display_name, password_hash, role, is_active, created_at) VALUES (?, ?, ?, ?, 1, ?)",
                (uname, dname, hash_password(password), role, now_iso()),
            )
            uid = cur.lastrowid
            row = conn.execute(
                "SELECT id, username, display_name, role, is_active, created_at FROM users WHERE id = ?",
                (uid,),
            ).fetchone()
            return dict(row)

    def update_user(
        self,
        uid: int,
        display_name: Optional[str] = None,
        password: Optional[str] = None,
        is_active: Optional[bool] = None,
        role: Optional[str] = None,
    ) -> Optional[dict[str, Any]]:
        sets: list[str] = []
        vals: list[Any] = []
        if display_name is not None:
            sets.append("display_name = ?")
            vals.append(display_name.strip())
        if password is not None and password != "":
            sets.append("password_hash = ?")
            vals.append(hash_password(password))
        if is_active is not None:
            sets.append("is_active = ?")
            vals.append(1 if is_active else 0)
        if role in ("admin", "staff"):
            sets.append("role = ?")
            vals.append(role)
        if not sets:
            return self.get_user_by_id(uid)
        vals.append(uid)
        with self._connect() as conn:
            conn.execute(f"UPDATE users SET {', '.join(sets)} WHERE id = ?", vals)
            row = conn.execute(
                "SELECT id, username, display_name, role, is_active, created_at FROM users WHERE id = ?",
                (uid,),
            ).fetchone()
            return dict(row) if row else None

    def count_active_admins(self) -> int:
        with self._connect() as conn:
            return conn.execute("SELECT COUNT(*) AS c FROM users WHERE role = 'admin' AND is_active = 1").fetchone()["c"]

    def delete_user(self, uid: int) -> tuple[bool, str]:
        with self._connect() as conn:
            lc = conn.execute("SELECT COUNT(*) AS c FROM lite_records WHERE owner_id = ?", (uid,)).fetchone()["c"]
            fc = conn.execute("SELECT COUNT(*) AS c FROM full_archives WHERE owner_id = ?", (uid,)).fetchone()["c"]
            if lc + fc > 0:
                return False, f"该账号名下已有 {lc} 份快筛记录和 {fc} 份深度档案，请先禁用账号而非直接删除"
            conn.execute("DELETE FROM users WHERE id = ?", (uid,))
            return True, "已删除"

    # ---- Lite Records ----
    def list_lite_records(self, viewer: dict[str, Any], owner_id_filter: Optional[int] = None) -> list[dict[str, Any]]:
        with self._connect() as conn:
            if viewer["role"] == "admin":
                if owner_id_filter is not None:
                    rows = conn.execute(
                        """
                        SELECT lr.id, lr.owner_id, lr.payload_json, u.display_name AS owner_name, u.username AS owner_username
                        FROM lite_records lr JOIN users u ON lr.owner_id = u.id
                        WHERE lr.owner_id = ?
                        ORDER BY lr.id ASC
                        """,
                        (owner_id_filter,),
                    ).fetchall()
                else:
                    rows = conn.execute(
                        """
                        SELECT lr.id, lr.owner_id, lr.payload_json, u.display_name AS owner_name, u.username AS owner_username
                        FROM lite_records lr JOIN users u ON lr.owner_id = u.id
                        ORDER BY lr.id ASC
                        """
                    ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT lr.id, lr.owner_id, lr.payload_json, u.display_name AS owner_name, u.username AS owner_username
                    FROM lite_records lr JOIN users u ON lr.owner_id = u.id
                    WHERE lr.owner_id = ?
                    ORDER BY lr.id ASC
                    """,
                    (viewer["id"],),
                ).fetchall()
            result = []
            for r in rows:
                obj = json.loads(r["payload_json"])
                obj["id"] = r["id"]
                obj["_ownerId"] = r["owner_id"]
                obj["_ownerName"] = r["owner_name"]
                obj["_ownerUsername"] = r["owner_username"]
                result.append(obj)
            return result

    def upsert_lite_record(self, owner_id: int, record: dict[str, Any]) -> dict[str, Any]:
        clean = {k: v for k, v in record.items() if not k.startswith("_")}
        rid = int(clean.get("id") or int(datetime.now().timestamp() * 1000))
        clean["id"] = rid
        with self._connect() as conn:
            # Avoid cross-owner overwrite on ID collision
            existing = conn.execute("SELECT owner_id FROM lite_records WHERE id = ?", (rid,)).fetchone()
            if existing and existing["owner_id"] != owner_id:
                rid = int(datetime.now().timestamp() * 1000) + secrets.randbelow(900) + 100
                clean["id"] = rid
            conn.execute(
                """
                INSERT INTO lite_records (id, owner_id, payload_json, created_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET payload_json = excluded.payload_json
                """,
                (rid, owner_id, json.dumps(clean, ensure_ascii=False), now_iso()),
            )
        return clean

    def delete_lite_record(self, viewer: dict[str, Any], rid: int) -> bool:
        with self._connect() as conn:
            if viewer["role"] == "admin":
                cur = conn.execute("DELETE FROM lite_records WHERE id = ?", (rid,))
            else:
                cur = conn.execute("DELETE FROM lite_records WHERE id = ? AND owner_id = ?", (rid, viewer["id"]))
            return cur.rowcount > 0

    # ---- Full Archives ----
    def list_full_archives(self, viewer: dict[str, Any], owner_id_filter: Optional[int] = None) -> list[dict[str, Any]]:
        with self._connect() as conn:
            if viewer["role"] == "admin":
                if owner_id_filter is not None:
                    rows = conn.execute(
                        """
                        SELECT fa.id, fa.owner_id, fa.payload_json, u.display_name AS owner_name, u.username AS owner_username
                        FROM full_archives fa JOIN users u ON fa.owner_id = u.id
                        WHERE fa.owner_id = ?
                        ORDER BY fa.updated_at DESC
                        """,
                        (owner_id_filter,),
                    ).fetchall()
                else:
                    rows = conn.execute(
                        """
                        SELECT fa.id, fa.owner_id, fa.payload_json, u.display_name AS owner_name, u.username AS owner_username
                        FROM full_archives fa JOIN users u ON fa.owner_id = u.id
                        ORDER BY fa.updated_at DESC
                        """
                    ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT fa.id, fa.owner_id, fa.payload_json, u.display_name AS owner_name, u.username AS owner_username
                    FROM full_archives fa JOIN users u ON fa.owner_id = u.id
                    WHERE fa.owner_id = ?
                    ORDER BY fa.updated_at DESC
                    """,
                    (viewer["id"],),
                ).fetchall()
            result = []
            for r in rows:
                obj = json.loads(r["payload_json"])
                obj["id"] = r["id"]
                obj["_ownerId"] = r["owner_id"]
                obj["_ownerName"] = r["owner_name"]
                obj["_ownerUsername"] = r["owner_username"]
                result.append(obj)
            return result

    def upsert_full_archive(
        self,
        owner_id: int,
        archive: dict[str, Any],
        is_admin: bool = False,
    ) -> dict[str, Any]:
        clean = {k: v for k, v in archive.items() if not k.startswith("_")}
        aid = str(clean.get("id") or f"a{int(datetime.now().timestamp() * 1000)}")
        clean["id"] = aid
        with self._connect() as conn:
            existing = conn.execute("SELECT owner_id FROM full_archives WHERE id = ?", (aid,)).fetchone()
            if existing:
                if existing["owner_id"] != owner_id and not is_admin:
                    aid = f"a{int(datetime.now().timestamp() * 1000)}_{secrets.randbelow(900) + 100}"
                    clean["id"] = aid
                    target_owner = owner_id
                else:
                    target_owner = existing["owner_id"]
            else:
                target_owner = owner_id
            conn.execute(
                """
                INSERT INTO full_archives (id, owner_id, payload_json, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET payload_json = excluded.payload_json, updated_at = excluded.updated_at
                """,
                (aid, target_owner, json.dumps(clean, ensure_ascii=False), now_iso()),
            )
        return clean

    def delete_full_archive(self, viewer: dict[str, Any], aid: str) -> bool:
        with self._connect() as conn:
            if viewer["role"] == "admin":
                cur = conn.execute("DELETE FROM full_archives WHERE id = ?", (aid,))
            else:
                cur = conn.execute("DELETE FROM full_archives WHERE id = ? AND owner_id = ?", (aid, viewer["id"]))
            return cur.rowcount > 0
