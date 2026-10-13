from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime
from typing import Optional


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _connect(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(db_path: str) -> None:
    with _connect(db_path) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id TEXT NOT NULL UNIQUE,
                name TEXT NOT NULL,
                device_id TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                last_active TEXT
            );

            CREATE TABLE IF NOT EXISTS history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_pk INTEGER NOT NULL,
                question TEXT NOT NULL,
                answer TEXT NOT NULL,
                sources_json TEXT NOT NULL DEFAULT '[]',
                created_at TEXT NOT NULL,
                FOREIGN KEY(user_pk) REFERENCES users(id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_history_user_pk
            ON history(user_pk);

            CREATE INDEX IF NOT EXISTS idx_history_created_at
            ON history(created_at);
            """
        )


def _row_to_user(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "user_id": row["user_id"],
        "name": row["name"],
        "device_id": row["device_id"],
        "created_at": row["created_at"],
        "last_active": row["last_active"],
    }


def create_user(db_path: str, name: str, device_id: str = "") -> dict:
    user_id = uuid.uuid4().hex[:12]
    now = _now()

    with _connect(db_path) as conn:
        cur = conn.execute(
            """
            INSERT INTO users(user_id, name, device_id, created_at, last_active)
            VALUES (?, ?, ?, ?, ?)
            """,
            (user_id, name, device_id, now, None),
        )
        row = conn.execute("SELECT * FROM users WHERE id = ?", (cur.lastrowid,)).fetchone()

    return _row_to_user(row)


def list_users(db_path: str) -> list[dict]:
    with _connect(db_path) as conn:
        rows = conn.execute(
            """
            SELECT * FROM users
            ORDER BY COALESCE(last_active, created_at) DESC, id DESC
            """
        ).fetchall()
    return [_row_to_user(r) for r in rows]


def get_user(db_path: str, user_pk: int) -> Optional[dict]:
    with _connect(db_path) as conn:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_pk,)).fetchone()
    return _row_to_user(row) if row else None


def delete_user(db_path: str, user_pk: int) -> None:
    with _connect(db_path) as conn:
        conn.execute("DELETE FROM users WHERE id = ?", (user_pk,))


def touch_user(db_path: str, user_pk: int) -> None:
    with _connect(db_path) as conn:
        conn.execute(
            "UPDATE users SET last_active = ? WHERE id = ?",
            (_now(), user_pk),
        )


def _row_to_history(row: sqlite3.Row) -> dict:
    try:
        sources = json.loads(row["sources_json"] or "[]")
    except json.JSONDecodeError:
        sources = []

    return {
        "id": row["id"],
        "user_pk": row["user_pk"],
        "user_id": row["user_id"],
        "user_name": row["user_name"],
        "device_id": row["device_id"],
        "question": row["question"],
        "answer": row["answer"],
        "sources": sources,
        "created_at": row["created_at"],
    }


def add_history(
    db_path: str,
    user_pk: int,
    question: str,
    answer: str,
    sources: list[dict] | None = None,
) -> dict:
    sources_json = json.dumps(sources or [], ensure_ascii=False)
    now = _now()

    with _connect(db_path) as conn:
        cur = conn.execute(
            """
            INSERT INTO history(user_pk, question, answer, sources_json, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (user_pk, question, answer, sources_json, now),
        )
        row = conn.execute(
            """
            SELECT
                h.*,
                u.user_id,
                u.name AS user_name,
                u.device_id
            FROM history h
            JOIN users u ON u.id = h.user_pk
            WHERE h.id = ?
            """,
            (cur.lastrowid,),
        ).fetchone()

    return _row_to_history(row)


def list_history(db_path: str, user_pk: int | None = None) -> list[dict]:
    sql = """
        SELECT
            h.*,
            u.user_id,
            u.name AS user_name,
            u.device_id
        FROM history h
        JOIN users u ON u.id = h.user_pk
    """
    params: tuple = ()

    if user_pk is not None:
        sql += " WHERE h.user_pk = ? "
        params = (user_pk,)

    sql += " ORDER BY h.id DESC "

    with _connect(db_path) as conn:
        rows = conn.execute(sql, params).fetchall()

    return [_row_to_history(r) for r in rows]


def clear_history(db_path: str, user_pk: int | None = None) -> None:
    with _connect(db_path) as conn:
        if user_pk is None:
            conn.execute("DELETE FROM history")
        else:
            conn.execute("DELETE FROM history WHERE user_pk = ?", (user_pk,))
