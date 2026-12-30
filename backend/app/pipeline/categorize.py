"""Pick a category for a video without ever overriding the user's own choice."""

from __future__ import annotations

import logging

from app.config import Settings
from app.db.category_store import CategoryStore
from app.db.sqlite_store import SQLiteStore
from app.db.subscription_store import SubscriptionStore
from app.pipeline.cloud_llm import CloudLLMClient, load_prompt_file

logger = logging.getLogger(__name__)

PROMPT_FILE = "category_classification.txt"
MAX_SUBJECT_CHARS = 3000


async def classify(
    client: CloudLLMClient,
    settings: Settings,
    *,
    subject: str,
    categories: list[str],
    video_id: str | None = None,
) -> str | None:
    """Ask the cloud LLM to choose one of `categories`; None if it cannot."""
    if not client.configured or not categories:
        return None
    listing = "\n".join(f"- {name}" for name in categories)
    system = load_prompt_file(settings, PROMPT_FILE).replace("{categories}", listing)
    try:
        result = await client.complete(
            system=system,
            user=subject[:MAX_SUBJECT_CHARS],
            purpose="categorize",
            video_id=video_id,
            max_tokens=64,
        )
    except Exception:
        logger.exception("Category classification failed video=%s", video_id)
        return None
    answer = result.text.strip("「」\"'`-。 \n")
    return answer if answer in categories else None


async def categorize_video(
    *,
    client: CloudLLMClient,
    settings: Settings,
    store: SQLiteStore,
    video_id: str,
    title: str,
    summary_text: str,
) -> None:
    """Fill in a missing category: subscription, then channel history, then LLM."""
    video = store.get_video(video_id)
    if not video or video.get("category") or video.get("category_source") == "manual":
        return
    cats = CategoryStore(store)
    known = [c["name"] for c in cats.list()]
    channel_id = video.get("channel_id")
    channel_key = channel_id or video.get("channel_name")

    if channel_id:
        sub = SubscriptionStore(store).get_by_channel(channel_id)
        if sub and sub["category"] in known:
            cats.assign(video_id, sub["category"], "subscription")
            return
    if channel_key:
        inherited = cats.channel_category(channel_key)
        if inherited in known:
            cats.assign(video_id, inherited, "channel")
            return
    subject = (
        f"標題：{title}\n頻道：{video.get('channel_name') or '（無）'}\n\n摘要：\n{summary_text}"
    )
    chosen = await classify(
        client, settings, subject=subject, categories=known, video_id=video_id
    )
    if chosen:
        cats.assign(video_id, chosen, "ai")
