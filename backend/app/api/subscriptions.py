from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from app.api.categories import LOCAL_TZ, require_category
from app.pipeline.source_identity import extract_youtube_video_id
from app.pipeline.subscription_create import (
    AlreadySubscribedError,
    FeedUnavailableError,
    create_channel_subscription,
)
from app.pipeline.subscriptions import normalize_keywords
from app.pipeline.youtube_feed import (
    InvalidChannelError,
    normalize_channel_input,
    resolve_channel,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["subscriptions"])

DEFAULT_CATEGORY = "財經"


class SubscriptionCreate(BaseModel):
    url: str = Field(min_length=1, max_length=500)
    # Blank means "classify each new video on its own".
    category: str = Field(default="", max_length=40)
    backfill: bool = False
    # Empty = every new upload. Otherwise the title must contain one of these.
    keywords: list[str] = Field(default_factory=list)


class SubscriptionPatch(BaseModel):
    category: str | None = Field(default=None, max_length=40)
    enabled: bool | None = None
    keywords: list[str] | None = None


class SubscribeFromVideo(BaseModel):
    keywords: list[str] = Field(default_factory=list)


class SubscriptionItem(BaseModel):
    id: str
    channel_id: str
    title: str
    category: str
    enabled: bool
    keywords: list[str] = Field(default_factory=list)
    last_checked_at: str | None
    last_error: str | None


def _keywords_or_400(raw: list[str]) -> list[str]:
    try:
        return normalize_keywords(raw)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


class DigestItem(BaseModel):
    id: str
    youtube_id: str | None
    date: str
    title: str
    channel: str | None
    source_url: str | None
    status: str
    error_code: str | None
    added_at: str
    summary: str | None


class DigestResponse(BaseModel):
    categories: list[str]
    items: list[DigestItem]


@router.get("/subscriptions", response_model=list[SubscriptionItem])
async def list_subscriptions(request: Request):
    return request.app.state.sub_store.list()


async def _subscribe(
    request: Request,
    channel_id: str,
    title: str,
    category: str,
    backfill: bool,
    keywords: list[str],
):
    state = request.app.state
    try:
        return await create_channel_subscription(
            poller=state.poller,
            subs=state.sub_store,
            channel_id=channel_id,
            title=title,
            category=category,
            backfill=backfill,
            keywords=keywords,
        )
    except AlreadySubscribedError as exc:
        raise HTTPException(409, "這個頻道已經訂閱了") from exc
    except FeedUnavailableError as exc:
        logger.warning("Initial feed fetch failed for %s: %s", channel_id, exc)
        raise HTTPException(502, "讀不到這個頻道的影片清單，請稍後再試") from exc


@router.post("/subscriptions", response_model=SubscriptionItem, status_code=201)
async def create_subscription(request: Request, body: SubscriptionCreate):
    state = request.app.state
    category = require_category(state.category_store, body.category) or ""
    try:
        normalize_channel_input(body.url)
        channel_id, title = await asyncio.to_thread(resolve_channel, body.url, state.settings)
    except InvalidChannelError as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        logger.warning("Channel resolve failed: %s", exc)
        raise HTTPException(502, "向 YouTube 查詢頻道失敗，請稍後再試") from exc
    return await _subscribe(
        request, channel_id, title, category, body.backfill, _keywords_or_400(body.keywords)
    )


@router.post("/videos/{video_id}/subscribe", response_model=SubscriptionItem, status_code=201)
async def subscribe_from_video(
    request: Request, video_id: str, body: SubscribeFromVideo | None = None
):
    """Subscribe to the channel a library video came from."""
    state = request.app.state
    video = state.store.get_video(video_id)
    if not video:
        raise HTTPException(404, "Video not found")
    if video["source_type"] != "youtube":
        raise HTTPException(400, "只有 YouTube 影片可以訂閱頻道")

    channel_id, title = video.get("channel_id"), video.get("channel_name")
    if not channel_id:
        try:
            probe = await asyncio.to_thread(
                state.poller.probe, video.get("source_url") or "", state.settings
            )
        except Exception as exc:
            logger.warning("Channel lookup failed for %s: %s", video_id, exc)
            raise HTTPException(
                502, "查不到這支影片的頻道（可能已下架），請改貼頻道網址"
            ) from exc
        channel_id = probe.get("channel_id")
        if not channel_id:
            raise HTTPException(502, "YouTube 沒有回傳這支影片的頻道，請改貼頻道網址")
        title = probe.get("channel") or title or channel_id
        state.category_store.set_channel(video_id, channel_id, title)
    return await _subscribe(
        request,
        channel_id,
        title or channel_id,
        video.get("category") or "",
        backfill=False,
        keywords=_keywords_or_400(body.keywords if body else []),
    )


@router.patch("/subscriptions/{sub_id}", response_model=SubscriptionItem)
async def patch_subscription(request: Request, sub_id: str, body: SubscriptionPatch):
    fields = body.model_dump(exclude_none=True)
    if "keywords" in fields:
        fields["keywords"] = _keywords_or_400(fields["keywords"])
    if "category" in fields:
        category = require_category(request.app.state.category_store, fields["category"])
        fields = {**fields, "category": category or ""}
    sub = request.app.state.sub_store.update(sub_id, **fields)
    if sub is None:
        raise HTTPException(404, "Subscription not found")
    return sub


@router.delete("/subscriptions/{sub_id}")
async def delete_subscription(request: Request, sub_id: str):
    if not request.app.state.sub_store.delete(sub_id):
        raise HTTPException(404, "Subscription not found")
    return {"ok": True}


@router.post("/subscriptions/check-now", status_code=202)
async def check_now(request: Request):
    request.app.state.poller.trigger()
    return {"ok": True}


@router.get("/digest", response_model=DigestResponse)
async def digest(
    request: Request,
    category: str = DEFAULT_CATEGORY,
    days: int = Query(default=7, ge=1, le=90),
):
    store = request.app.state.store
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    rows = [
        r
        for r in store.list_videos(category=category)
        if datetime.fromisoformat(r["upload_time"]) >= cutoff
    ]
    tags = store.get_tags_for_videos([r["id"] for r in rows])
    items = []
    for r in rows:
        summaries = store.list_summaries(r["id"])
        channel = next((t["name"] for t in tags.get(r["id"], []) if t["kind"] == "channel"), None)
        added = datetime.fromisoformat(r["upload_time"])
        items.append(
            DigestItem(
                id=r["id"],
                youtube_id=extract_youtube_video_id(r.get("source_url") or ""),
                date=added.astimezone(LOCAL_TZ).date().isoformat(),
                title=r["filename"],
                channel=r.get("channel_name") or channel,
                source_url=r.get("source_url"),
                status=r["status"],
                error_code=r.get("error_code"),
                added_at=r["upload_time"],
                summary=summaries[0]["content"] if summaries else None,
            )
        )
    return DigestResponse(categories=store.list_categories(), items=items)
