"""Create a subscription with a baseline, shared by every way of subscribing."""

from __future__ import annotations

import asyncio
import sqlite3
from typing import Any

from app.db.subscription_store import SubscriptionStore
from app.pipeline.subscriptions import SubscriptionPoller


class AlreadySubscribedError(ValueError):
    pass


class FeedUnavailableError(RuntimeError):
    pass


async def create_channel_subscription(
    *,
    poller: SubscriptionPoller,
    subs: SubscriptionStore,
    channel_id: str,
    title: str,
    category: str,
    backfill: bool = False,
    keywords: list[str] | None = None,
) -> dict[str, Any]:
    if subs.get_by_channel(channel_id):
        raise AlreadySubscribedError(channel_id)

    # Read the current uploads before creating anything: without this baseline
    # the first poll could treat the channel's back catalogue as new.
    try:
        entries = await asyncio.to_thread(poller.fetch_entries, channel_id, poller.settings)
    except Exception as exc:
        raise FeedUnavailableError(str(exc)) from exc

    keywords = keywords or []
    waiting = await poller.pick_initial_waiting(entries, backfill=backfill, keywords=keywords)
    # No await between create and seeding: the poller must not see a half-seeded row.
    try:
        sub = subs.create(
            channel_id=channel_id, title=title, category=category, keywords=keywords
        )
    except sqlite3.IntegrityError as exc:
        raise AlreadySubscribedError(channel_id) from exc
    titles = {e.video_id: e.title.strip() for e in entries if e.title.strip()}
    published = {
        e.video_id: e.published.isoformat() for e in entries if e.published is not None
    }
    subs.seed(sub["id"], waiting, state="waiting", titles=titles, published=published)
    subs.seed(sub["id"], [e.video_id for e in entries], titles=titles, published=published)
    return sub
