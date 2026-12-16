"""Categories, and the category/channel columns on videos."""

from __future__ import annotations

import sqlite3
import uuid
from typing import Any

from app.db.sqlite_store import SQLiteStore

INITIAL_CATEGORIES = ("財經", "AI 科技", "其他")
UNCATEGORIZED_LABEL = "未分類"
FINISHED_STATUSES = ("ready", "failed")

# Older rows only know a channel's display name, so that is the fallback key.
CHANNEL_KEY_SQL = "COALESCE(channel_id, channel_name)"


class CategoryExistsError(ValueError):
    pass


class CategoryInUseError(ValueError):
    pass


class CategoryStore:
    def __init__(self, store: SQLiteStore) -> None:
        self.store = store
        with store.connect() as conn:
            exists = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'categories'"
            ).fetchone()
            if exists:
                return
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS categories (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL UNIQUE,
                    sort_order INTEGER NOT NULL
                )
                """
            )
            used = [
                r[0]
                for r in conn.execute(
                    "SELECT DISTINCT category FROM videos "
                    "WHERE category IS NOT NULL AND category != ''"
                )
            ]
            names = dict.fromkeys([*INITIAL_CATEGORIES, *used])
            conn.executemany(
                "INSERT OR IGNORE INTO categories (id, name, sort_order) VALUES (?, ?, ?)",
                [(str(uuid.uuid4()), name, i) for i, name in enumerate(names)],
            )

    def get(self, category_id: str) -> dict[str, Any] | None:
        return self._one("SELECT * FROM categories WHERE id = ?", category_id)

    def get_by_name(self, name: str) -> dict[str, Any] | None:
        return self._one("SELECT * FROM categories WHERE name = ?", name)

    def _one(self, sql: str, param: str) -> dict[str, Any] | None:
        with self.store.connect() as conn:
            row = conn.execute(sql, (param,)).fetchone()
        return dict(row) if row else None

    def create(self, name: str) -> dict[str, Any]:
        category_id = str(uuid.uuid4())
        try:
            with self.store.connect() as conn:
                conn.execute(
                    """
                    INSERT INTO categories (id, name, sort_order)
                    VALUES (?, ?, (SELECT COALESCE(MAX(sort_order), -1) + 1 FROM categories))
                    """,
                    (category_id, name),
                )
        except sqlite3.IntegrityError as exc:
            raise CategoryExistsError(name) from exc
        return self.get(category_id)  # type: ignore[return-value]

    def rename(self, category_id: str, name: str) -> dict[str, Any] | None:
        current = self.get(category_id)
        if current is None:
            return None
        try:
            with self.store.connect() as conn:
                conn.execute("UPDATE categories SET name = ? WHERE id = ?", (name, category_id))
                for table in ("videos", "subscriptions"):
                    conn.execute(
                        f"UPDATE {table} SET category = ? WHERE category = ?",
                        (name, current["name"]),
                    )
        except sqlite3.IntegrityError as exc:
            raise CategoryExistsError(name) from exc
        return self.get(category_id)

    def delete(self, category_id: str) -> bool:
        """Remove a category; its videos become uncategorized."""
        current = self.get(category_id)
        if current is None:
            return False
        name = current["name"]
        with self.store.connect() as conn:
            used = conn.execute(
                "SELECT COUNT(*) FROM subscriptions WHERE category = ?", (name,)
            ).fetchone()[0]
            if used:
                raise CategoryInUseError(str(used))
            conn.execute(
                "UPDATE videos SET category = NULL, category_source = NULL WHERE category = ?",
                (name,),
            )
            conn.execute("DELETE FROM categories WHERE id = ?", (category_id,))
        return True

    def reorder(self, category_ids: list[str]) -> None:
        if sorted(category_ids) != sorted(c["id"] for c in self.list()):
            raise ValueError("order must list every category exactly once")
        with self.store.connect() as conn:
            conn.executemany(
                "UPDATE categories SET sort_order = ? WHERE id = ?",
                [(i, cid) for i, cid in enumerate(category_ids)],
            )

    def assign(self, video_id: str, category: str | None, source: str) -> None:
        """Set one video's category. Only a manual call may replace a manual choice."""
        guard = "" if source == "manual" else " AND COALESCE(category_source, '') != 'manual'"
        with self.store.connect() as conn:
            conn.execute(
                f"UPDATE videos SET category = ?, category_source = ? WHERE id = ?{guard}",
                (category, source, video_id),
            )

    def assign_channel(self, channel_key: str, category: str | None) -> int:
        with self.store.connect() as conn:
            cur = conn.execute(
                f"""
                UPDATE videos SET category = ?, category_source = 'manual'
                WHERE {CHANNEL_KEY_SQL} = ?
                """,
                (category, channel_key),
            )
        return cur.rowcount

    def channel_category(self, channel_key: str) -> str | None:
        """The category this channel's videos already use, manual choices first."""
        with self.store.connect() as conn:
            row = conn.execute(
                f"""
                SELECT category FROM videos
                WHERE {CHANNEL_KEY_SQL} = ? AND category IS NOT NULL AND category != ''
                GROUP BY category
                ORDER BY SUM(COALESCE(category_source, '') = 'manual') DESC, COUNT(*) DESC
                LIMIT 1
                """,
                (channel_key,),
            ).fetchone()
        return row["category"] if row else None

    def set_channel(self, video_id: str, channel_id: str, channel_name: str) -> None:
        """Record a video's channel, and fill in siblings known only by that name."""
        with self.store.connect() as conn:
            previous = conn.execute(
                "SELECT channel_name FROM videos WHERE id = ?", (video_id,)
            ).fetchone()
            conn.execute(
                "UPDATE videos SET channel_id = ?, channel_name = ? WHERE id = ?",
                (channel_id, channel_name, video_id),
            )
            names = {channel_name, previous["channel_name"] if previous else None} - {None, ""}
            conn.executemany(
                """
                UPDATE videos SET channel_id = ?, channel_name = ?
                WHERE channel_id IS NULL AND channel_name = ?
                """,
                [(channel_id, channel_name, name) for name in names],
            )

    def navigation(
        self, *, category: str | None, uncategorized: bool, since: str
    ) -> dict[str, Any]:
        where, params = "", []
        if uncategorized:
            where = "AND COALESCE(category, '') = ''"
        elif category:
            where, params = "AND category = ?", [category]
        with self.store.connect() as conn:
            totals = conn.execute(
                """
                SELECT COUNT(*) AS total,
                       COALESCE(SUM(upload_time >= ?), 0) AS today,
                       COALESCE(SUM(status = 'failed'), 0) AS failed,
                       COALESCE(SUM(status NOT IN (?, ?)), 0) AS active,
                       COALESCE(SUM(COALESCE(category, '') = ''), 0) AS uncategorized
                FROM videos
                """,
                (since, *FINISHED_STATUSES),
            ).fetchone()
            categories = conn.execute(
                """
                SELECT c.id, c.name, COUNT(v.id) AS count
                FROM categories c LEFT JOIN videos v ON v.category = c.name
                GROUP BY c.id ORDER BY c.sort_order
                """
            ).fetchall()
            channels = conn.execute(
                f"""
                SELECT {CHANNEL_KEY_SQL} AS key, MAX(channel_name) AS name,
                       MAX(channel_id) AS channel_id, COUNT(*) AS count,
                       MAX(id) AS sample_video_id
                FROM videos
                WHERE {CHANNEL_KEY_SQL} IS NOT NULL {where}
                GROUP BY {CHANNEL_KEY_SQL} ORDER BY count DESC, name
                """,
                params,
            ).fetchall()
        return {
            **dict(totals),
            "categories": [dict(r) for r in categories],
            "channels": [dict(r) for r in channels],
        }

    # Defined last: the name shadows the builtin inside this class body.
    def list(self) -> "list[dict[str, Any]]":
        with self.store.connect() as conn:
            rows = conn.execute("SELECT * FROM categories ORDER BY sort_order, name").fetchall()
        return [dict(r) for r in rows]
