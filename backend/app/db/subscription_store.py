"""Persistence for YouTube channel subscriptions, on top of the shared SQLite file."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any, Iterable

from app.db.sqlite_store import SQLiteStore

_SCHEMA = """
CREATE TABLE IF NOT EXISTS subscriptions (
    id TEXT PRIMARY KEY,
    channel_id TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    category TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1,
    since TEXT NOT NULL,
    created_at TEXT NOT NULL,
    last_checked_at TEXT,
    last_error TEXT,
    keywords TEXT NOT NULL DEFAULT '[]'
);

CREATE TABLE IF NOT EXISTS subscription_items (
    yt_video_id TEXT PRIMARY KEY,
    subscription_id TEXT NOT NULL,
    state TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    video_id TEXT,
    title TEXT,
    published TEXT,
    updated_at TEXT NOT NULL
);
"""

_UPDATABLE = {
    "title", "category", "enabled", "since", "last_checked_at", "last_error", "keywords",
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _decode_keywords(raw: str | None) -> list[str]:
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return []
    if not isinstance(data, list):
        return []
    return [item for item in data if isinstance(item, str) and item.strip()]


def _public(row: Any) -> dict[str, Any]:
    data = dict(row)
    data["keywords"] = _decode_keywords(data.get("keywords"))
    data["enabled"] = bool(data["enabled"])
    return data


def _migrate(conn: Any) -> None:
    sub_cols = {r[1] for r in conn.execute("PRAGMA table_info(subscriptions)")}
    if "keywords" not in sub_cols:
        conn.execute(
            "ALTER TABLE subscriptions ADD COLUMN keywords TEXT NOT NULL DEFAULT '[]'"
        )
    item_cols = {r[1] for r in conn.execute("PRAGMA table_info(subscription_items)")}
    if "title" not in item_cols:
        conn.execute("ALTER TABLE subscription_items ADD COLUMN title TEXT")
    if "published" not in item_cols:
        conn.execute("ALTER TABLE subscription_items ADD COLUMN published TEXT")


class SubscriptionStore:
    def __init__(self, store: SQLiteStore) -> None:
        self.store = store
        with store.connect() as conn:
            conn.executescript(_SCHEMA)
            _migrate(conn)

    def create(
        self,
        *,
        channel_id: str,
        title: str,
        category: str,
        keywords: list[str] | None = None,
    ) -> dict[str, Any]:
        sub_id = str(uuid.uuid4())
        now = _now()
        encoded = json.dumps(keywords or [], ensure_ascii=False)
        with self.store.connect() as conn:
            conn.execute(
                """
                INSERT INTO subscriptions
                    (id, channel_id, title, category, since, created_at, keywords)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (sub_id, channel_id, title, category, now, now, encoded),
            )
        return self.get(sub_id)  # type: ignore[return-value]

    def get(self, sub_id: str) -> dict[str, Any] | None:
        with self.store.connect() as conn:
            row = conn.execute("SELECT * FROM subscriptions WHERE id = ?", (sub_id,)).fetchone()
        return _public(row) if row else None

    def get_by_channel(self, channel_id: str) -> dict[str, Any] | None:
        with self.store.connect() as conn:
            row = conn.execute(
                "SELECT * FROM subscriptions WHERE channel_id = ?", (channel_id,)
            ).fetchone()
        return _public(row) if row else None

    def update(self, sub_id: str, **fields: Any) -> dict[str, Any] | None:
        unknown = set(fields) - _UPDATABLE
        if unknown:
            raise ValueError(f"unsupported subscription fields: {sorted(unknown)}")
        current = self.get(sub_id)
        if current is None or not fields:
            return current
        values = dict(fields)
        if "keywords" in values:
            words = values["keywords"]
            if not isinstance(words, list) or not all(isinstance(word, str) for word in words):
                raise ValueError("keywords must be a list of strings")
            values["keywords"] = json.dumps(words, ensure_ascii=False)
        if values.get("enabled") and not current["enabled"]:
            # Re-enabling must not flood the queue with everything published meanwhile.
            values["since"] = _now()
        cols = ", ".join(f"{k} = ?" for k in values)
        with self.store.connect() as conn:
            conn.execute(
                f"UPDATE subscriptions SET {cols} WHERE id = ?", [*values.values(), sub_id]
            )
        return self.get(sub_id)

    def delete(self, sub_id: str) -> bool:
        with self.store.connect() as conn:
            conn.execute("DELETE FROM subscription_items WHERE subscription_id = ?", (sub_id,))
            cur = conn.execute("DELETE FROM subscriptions WHERE id = ?", (sub_id,))
        return cur.rowcount > 0

    def seed(
        self,
        sub_id: str,
        video_ids: Iterable[str],
        state: str = "seen",
        *,
        titles: dict[str, str] | None = None,
        published: dict[str, str] | None = None,
    ) -> None:
        """Record ids in `state`, leaving any already-known id untouched."""
        now = _now()
        titles = titles or {}
        published = published or {}
        with self.store.connect() as conn:
            conn.executemany(
                """
                INSERT OR IGNORE INTO subscription_items
                    (yt_video_id, subscription_id, state, title, published, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        vid,
                        sub_id,
                        state,
                        (titles.get(vid) or "").strip() or None,
                        published.get(vid),
                        now,
                    )
                    for vid in video_ids
                ],
            )

    def note_meta(
        self,
        titles: dict[str, str] | None = None,
        published: dict[str, str] | None = None,
        *,
        overwrite: bool = False,
    ) -> None:
        """Remember a title. Feed titles fill blanks; a probe title may replace them.

        Publish time is filled in once and then left alone.
        """
        titles = {vid: title.strip() for vid, title in (titles or {}).items() if title and title.strip()}
        published = {vid: stamp for vid, stamp in (published or {}).items() if stamp}
        if not titles and not published:
            return
        title_guard = "" if overwrite else " AND COALESCE(title, '') = ''"
        with self.store.connect() as conn:
            for vid, title in titles.items():
                conn.execute(
                    f"""
                    UPDATE subscription_items
                    SET title = ?
                    WHERE yt_video_id = ?{title_guard}
                    """,
                    (title, vid),
                )
            for vid, stamp in published.items():
                conn.execute(
                    """
                    UPDATE subscription_items
                    SET published = COALESCE(published, ?)
                    WHERE yt_video_id = ?
                    """,
                    (stamp, vid),
                )

    def get_item(self, yt_video_id: str) -> dict[str, Any] | None:
        with self.store.connect() as conn:
            row = conn.execute(
                "SELECT * FROM subscription_items WHERE yt_video_id = ?", (yt_video_id,)
            ).fetchone()
        return dict(row) if row else None

    def waiting_ids(self, sub_id: str) -> "list[str]":
        with self.store.connect() as conn:
            rows = conn.execute(
                """
                SELECT yt_video_id FROM subscription_items
                WHERE subscription_id = ? AND state IN ('waiting', 'unverified')
                """,
                (sub_id,),
            ).fetchall()
        return [r["yt_video_id"] for r in rows]

    def items_in_states(self, sub_id: str, states: Iterable[str]) -> "list[dict[str, Any]]":
        states = list(states)
        if not states:
            return []
        marks = ", ".join("?" * len(states))
        with self.store.connect() as conn:
            rows = conn.execute(
                f"""
                SELECT * FROM subscription_items
                WHERE subscription_id = ? AND state IN ({marks})
                """,
                [sub_id, *states],
            ).fetchall()
        return [dict(row) for row in rows]

    def set_item(
        self, yt_video_id: str, *, state: str, attempts: int = 0, video_id: str | None = None
    ) -> None:
        with self.store.connect() as conn:
            conn.execute(
                """
                UPDATE subscription_items
                SET state = ?, attempts = ?, video_id = ?, updated_at = ?
                WHERE yt_video_id = ?
                """,
                (state, attempts, video_id, _now(), yt_video_id),
            )

    # Defined last: the name shadows the builtin inside this class body.
    def list(self) -> "list[dict[str, Any]]":
        with self.store.connect() as conn:
            rows = conn.execute("SELECT * FROM subscriptions ORDER BY created_at").fetchall()
        return [_public(r) for r in rows]
