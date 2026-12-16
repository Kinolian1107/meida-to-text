from __future__ import annotations

import asyncio
import logging
import sqlite3
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from app.pipeline.source_identity import extract_youtube_video_id
from app.pipeline.youtube_feed import (
    InvalidChannelError,
    normalize_channel_input,
    resolve_channel,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["subscriptions"])

DEFAULT_CATEGORY = "財經"
LOCAL_TZ = ZoneInfo("Asia/Taipei")


class SubscriptionCreate(BaseModel):
    url: str = Field(min_length=1, max_length=500)
    category: str = Field(default=DEFAULT_CATEGORY, min_length=1, max_length=40)
    backfill: bool = False


class SubscriptionPatch(BaseModel):
    category: str | None = Field(default=None, min_length=1, max_length=40)
    enabled: bool | None = None


class SubscriptionItem(BaseModel):
    id: str
    channel_id: str
    title: str
    category: str
    enabled: bool
    last_checked_at: str | None
    last_error: str | None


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


@router.post("/subscriptions", response_model=SubscriptionItem, status_code=201)
async def create_subscription(request: Request, body: SubscriptionCreate):
    state = request.app.state
    category = body.category.strip()
    if not category:
        raise HTTPException(400, "分類不可為空白")
    try:
        normalize_channel_input(body.url)
        channel_id, title = await asyncio.to_thread(resolve_channel, body.url, state.settings)
    except InvalidChannelError as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        logger.warning("Channel resolve failed: %s", exc)
        raise HTTPException(502, "向 YouTube 查詢頻道失敗，請稍後再試") from exc

    subs = state.sub_store
    if subs.get_by_channel(channel_id):
        raise HTTPException(409, "這個頻道已經訂閱了")

    # Read the current uploads before creating anything: without this baseline
    # the first poll could treat the channel's back catalogue as new.
    try:
        entries = await asyncio.to_thread(state.poller.fetch_entries, channel_id, state.settings)
    except Exception as exc:
        logger.warning("Initial feed fetch failed for %s: %s", channel_id, exc)
        raise HTTPException(502, "讀不到這個頻道的影片清單，請稍後再試") from exc

    waiting = await state.poller.pick_initial_waiting(entries, backfill=body.backfill)
    # No await between create and seeding: the poller must not see a half-seeded row.
    try:
        sub = subs.create(channel_id=channel_id, title=title, category=category)
    except sqlite3.IntegrityError as exc:
        raise HTTPException(409, "這個頻道已經訂閱了") from exc

    subs.seed(sub["id"], waiting, state="waiting")
    subs.seed(sub["id"], [e.video_id for e in entries])
    return sub


@router.patch("/subscriptions/{sub_id}", response_model=SubscriptionItem)
async def patch_subscription(request: Request, sub_id: str, body: SubscriptionPatch):
    fields = body.model_dump(exclude_none=True)
    if "category" in fields:
        category = fields["category"].strip()
        if not category:
            raise HTTPException(400, "分類不可為空白")
        fields = {**fields, "category": category}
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
                channel=channel,
                source_url=r.get("source_url"),
                status=r["status"],
                error_code=r.get("error_code"),
                added_at=r["upload_time"],
                summary=summaries[0]["content"] if summaries else None,
            )
        )
    return DigestResponse(categories=store.list_categories(), items=items)
