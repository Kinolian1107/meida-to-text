"""Create a library item from a probed YouTube video and queue it for processing."""

from __future__ import annotations

from typing import Any, Protocol

from app.db.sqlite_store import SQLiteStore


class Enqueuer(Protocol):
    async def enqueue(self, video_id: str) -> None: ...


async def submit_youtube(
    *,
    store: SQLiteStore,
    worker: Enqueuer,
    url: str,
    probe: dict[str, Any],
    topic: str = "",
    hotwords: str = "",
    account_id: str | None = None,
    category: str | None = None,
    category_source: str | None = None,
) -> str:
    video_id = store.create_video(
        filename=probe.get("title") or url,
        media_type="video",
        source_type="youtube",
        source_url=url,
        topic=topic,
        hotwords=hotwords,
        caption_source=probe.get("caption_source") or "none",
        meta={**probe, "account_id": account_id},
        category=category or None,
        category_source=category_source if category else None,
        channel_id=probe.get("channel_id"),
        channel_name=probe.get("channel"),
    )
    if account_id:
        store.update_video(video_id, used_account=account_id)
    channel = probe.get("channel")
    if channel:
        store.add_video_tag(video_id, channel, kind="channel", source="channel")
    await worker.enqueue(video_id)
    return video_id
