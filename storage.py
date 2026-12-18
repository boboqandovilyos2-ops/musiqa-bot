from __future__ import annotations

import sqlite3
from datetime import datetime

from config import DB_FILE


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_FILE, timeout=15)
    conn.row_factory = sqlite3.Row
    return conn


def init() -> None:
    with _connect() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                username TEXT,
                first_name TEXT,
                joined_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                username TEXT,
                first_name TEXT,
                category TEXT NOT NULL,
                query TEXT,
                status TEXT NOT NULL,
                file_size INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_history_created ON history(created_at)"
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS meta (
                key TEXT PRIMARY KEY,
                value TEXT
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS media_cache (
                cache_key TEXT PRIMARY KEY,
                kind TEXT NOT NULL,
                file_id TEXT NOT NULL,
                title TEXT,
                performer TEXT,
                duration INTEGER NOT NULL DEFAULT 0,
                file_size INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            )
            """
        )


def upsert_user(user_id: int, username: str | None, first_name: str | None) -> None:
    now = datetime.now().isoformat(timespec="seconds")
    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO users (user_id, username, first_name, joined_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                username = excluded.username,
                first_name = excluded.first_name
            """,
            (user_id, username, first_name, now),
        )


def count_users() -> int:
    with _connect() as conn:
        row = conn.execute("SELECT COUNT(*) AS c FROM users").fetchone()
    return int(row["c"]) if row else 0


def all_user_ids() -> list[int]:
    with _connect() as conn:
        rows = conn.execute("SELECT user_id FROM users").fetchall()
    return [int(row["user_id"]) for row in rows]


def add_history(
    user_id: int,
    username: str | None,
    first_name: str | None,
    category: str,
    query: str,
    status: str,
    file_size: int = 0,
) -> None:
    now = datetime.now().isoformat(timespec="seconds")
    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO history
                (user_id, username, first_name, category, query, status,
                 file_size, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                user_id,
                username,
                first_name,
                category,
                (query or "").strip()[:500],
                status,
                int(file_size or 0),
                now,
            ),
        )


def count_history() -> int:
    with _connect() as conn:
        row = conn.execute("SELECT COUNT(*) AS c FROM history").fetchone()
    return int(row["c"]) if row else 0


def history_page(page: int = 1, per_page: int = 10) -> tuple[list[dict], int, int, int]:
    total = count_history()
    pages = max(1, (total + per_page - 1) // per_page)
    page = max(1, min(page, pages))
    with _connect() as conn:
        rows = conn.execute(
            """
            SELECT * FROM history
            ORDER BY id DESC
            LIMIT ? OFFSET ?
            """,
            (per_page, (page - 1) * per_page),
        ).fetchall()
    return [dict(row) for row in rows], page, pages, total


def summary(day: str | None = None) -> dict:
    where = ""
    params: tuple = ()
    if day:
        where = " WHERE date(created_at) = ?"
        params = (day,)

    with _connect() as conn:
        rows = conn.execute(
            f"""
            SELECT category, COUNT(*) AS total
            FROM history{where}
            GROUP BY category
            """,
            params,
        ).fetchall()
        totals = conn.execute(
            f"""
            SELECT COUNT(*) AS total,
                   COALESCE(SUM(status = 'ok'), 0) AS ok,
                   COUNT(DISTINCT user_id) AS users
            FROM history{where}
            """,
            params,
        ).fetchone()

    total = int(totals["total"] or 0)
    ok = int(totals["ok"] or 0)
    return {
        "total": total,
        "ok": ok,
        "fail": total - ok,
        "users": int(totals["users"] or 0),
        "categories": {str(row["category"]): int(row["total"]) for row in rows},
    }


def _new_users(day: str) -> int:
    with _connect() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS c FROM users WHERE substr(joined_at, 1, 10) = ?",
            (day,),
        ).fetchone()
    return int(row["c"]) if row else 0


def _top_queries(day: str, limit: int = 5) -> list[dict]:
    with _connect() as conn:
        rows = conn.execute(
            """
            SELECT query, COUNT(*) AS c
            FROM history
            WHERE date(created_at) = ? AND TRIM(COALESCE(query, '')) != ''
            GROUP BY query
            ORDER BY c DESC
            LIMIT ?
            """,
            (day, limit),
        ).fetchall()
    return [dict(row) for row in rows]


def _top_users(day: str, limit: int = 5) -> list[dict]:
    with _connect() as conn:
        rows = conn.execute(
            """
            SELECT user_id, COALESCE(MAX(username), '') AS username,
                   COALESCE(MAX(first_name), '') AS first_name,
                   COUNT(*) AS c
            FROM history
            WHERE date(created_at) = ?
            GROUP BY user_id
            ORDER BY c DESC
            LIMIT ?
            """,
            (day, limit),
        ).fetchall()
    return [dict(row) for row in rows]


def daily_report(day: str) -> dict:
    data = summary(day)
    data["day"] = day
    data["new_users"] = _new_users(day)
    data["top_queries"] = _top_queries(day)
    data["top_users"] = _top_users(day)
    return data


def is_report_sent(day: str) -> bool:
    with _connect() as conn:
        row = conn.execute(
            "SELECT value FROM meta WHERE key = ?", (f"report:{day}",)
        ).fetchone()
    return row is not None


def mark_report_sent(day: str) -> None:
    with _connect() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
            (f"report:{day}", datetime.now().isoformat(timespec="seconds")),
        )


def get_cache(cache_key: str) -> dict | None:
    """Avval yuborilgan faylning Telegram file_id'sini qaytaradi."""
    with _connect() as conn:
        row = conn.execute(
            "SELECT * FROM media_cache WHERE cache_key = ?", (cache_key,)
        ).fetchone()
    return dict(row) if row else None


def put_cache(
    cache_key: str,
    kind: str,
    file_id: str,
    title: str = "",
    performer: str = "",
    duration: int = 0,
    file_size: int = 0,
) -> None:
    now = datetime.now().isoformat(timespec="seconds")
    with _connect() as conn:
        conn.execute(
            """
            INSERT OR REPLACE INTO media_cache
                (cache_key, kind, file_id, title, performer, duration,
                 file_size, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                cache_key,
                kind,
                file_id,
                title or "",
                performer or "",
                int(duration or 0),
                int(file_size or 0),
                now,
            ),
        )


def drop_cache(cache_key: str) -> None:
    with _connect() as conn:
        conn.execute("DELETE FROM media_cache WHERE cache_key = ?", (cache_key,))
