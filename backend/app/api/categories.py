from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from app.db.category_store import (
    UNCATEGORIZED_LABEL,
    CategoryExistsError,
    CategoryInUseError,
    CategoryStore,
)

router = APIRouter(prefix="/api", tags=["categories"])

LOCAL_TZ = ZoneInfo("Asia/Taipei")


class CategoryName(BaseModel):
    name: str = Field(max_length=40)


class CategoryItem(BaseModel):
    id: str
    name: str


class CategoryOrder(BaseModel):
    ids: list[str]


class CategoryCount(CategoryItem):
    count: int


class ChannelItem(BaseModel):
    key: str
    name: str
    count: int
    subscription_id: str | None = None
    # Any video of this channel, so the UI can subscribe without a channel id.
    sample_video_id: str | None = None


class NavigationResponse(BaseModel):
    total: int
    today: int
    failed: int
    active: int
    uncategorized: int
    categories: list[CategoryCount]
    channels: list[ChannelItem]


class VideoCategoryPatch(BaseModel):
    category: str | None
    apply_to_channel: bool = False


def start_of_today_utc() -> str:
    """Taipei midnight as a UTC ISO string, comparable with videos.upload_time."""
    midnight = datetime.now(LOCAL_TZ).replace(hour=0, minute=0, second=0, microsecond=0)
    return midnight.astimezone(timezone.utc).isoformat()


def require_category(cats: CategoryStore, name: str | None) -> str | None:
    """Validate an optional category name coming from a request."""
    cleaned = (name or "").strip()
    if not cleaned:
        return None
    if cats.get_by_name(cleaned) is None:
        raise HTTPException(400, f"沒有「{cleaned}」這個分類")
    return cleaned


def _clean_name(raw: str) -> str:
    name = raw.strip()
    if not name:
        raise HTTPException(400, "分類名稱不可為空白")
    if name == UNCATEGORIZED_LABEL:
        raise HTTPException(400, f"「{UNCATEGORIZED_LABEL}」是保留名稱")
    return name


@router.get("/categories", response_model=list[CategoryItem])
async def list_categories(request: Request):
    return request.app.state.category_store.list()


@router.post("/categories", response_model=CategoryItem, status_code=201)
async def create_category(request: Request, body: CategoryName):
    try:
        return request.app.state.category_store.create(_clean_name(body.name))
    except CategoryExistsError as exc:
        raise HTTPException(409, "已經有這個分類") from exc


@router.put("/categories/order", response_model=list[CategoryItem])
async def reorder_categories(request: Request, body: CategoryOrder):
    cats = request.app.state.category_store
    try:
        cats.reorder(body.ids)
    except ValueError as exc:
        raise HTTPException(400, "分類清單已變動，請重新整理") from exc
    return cats.list()


@router.patch("/categories/{category_id}", response_model=CategoryItem)
async def rename_category(request: Request, category_id: str, body: CategoryName):
    try:
        row = request.app.state.category_store.rename(category_id, _clean_name(body.name))
    except CategoryExistsError as exc:
        raise HTTPException(409, "已經有這個分類") from exc
    if row is None:
        raise HTTPException(404, "Category not found")
    return row


@router.delete("/categories/{category_id}")
async def delete_category(request: Request, category_id: str):
    try:
        deleted = request.app.state.category_store.delete(category_id)
    except CategoryInUseError as exc:
        raise HTTPException(409, f"還有 {exc} 個訂閱使用這個分類，請先改掉") from exc
    if not deleted:
        raise HTTPException(404, "Category not found")
    return {"ok": True}


@router.patch("/videos/{video_id}/category")
async def set_video_category(request: Request, video_id: str, body: VideoCategoryPatch):
    state = request.app.state
    video = state.store.get_video(video_id)
    if not video:
        raise HTTPException(404, "Video not found")
    category = require_category(state.category_store, body.category)
    channel_key = video.get("channel_id") or video.get("channel_name")
    if not (body.apply_to_channel and channel_key):
        state.category_store.assign(video_id, category, "manual")
        return {"category": category, "updated": 1}

    updated = state.category_store.assign_channel(channel_key, category)
    # Keep the subscription in step, or its next upload lands in the old category.
    sub = state.sub_store.get_by_channel(channel_key)
    if sub:
        state.sub_store.update(sub["id"], category=category or "")
    return {"category": category, "updated": updated}


@router.get("/navigation", response_model=NavigationResponse)
async def navigation(request: Request, category: str | None = None, uncategorized: bool = False):
    state = request.app.state
    nav = state.category_store.navigation(
        category=category, uncategorized=uncategorized, since=start_of_today_utc()
    )
    subs = state.sub_store.list()
    by_channel = {s["channel_id"]: s["id"] for s in subs}
    channels = [
        {
            "key": c["key"],
            "name": c["name"] or c["key"],
            "count": c["count"],
            "subscription_id": by_channel.get(c["channel_id"]),
            "sample_video_id": c["sample_video_id"],
        }
        for c in nav["channels"]
    ]
    listed = {c["key"] for c in channels}
    for sub in subs:
        in_view = not sub["category"] if uncategorized else category in (None, "", sub["category"])
        if sub["channel_id"] not in listed and in_view:
            channels.append(
                {
                    "key": sub["channel_id"],
                    "name": sub["title"],
                    "count": 0,
                    "subscription_id": sub["id"],
                }
            )
    # Subscribed channels first; the sort is stable so counts stay in order.
    channels.sort(key=lambda c: c["subscription_id"] is None)
    return {**nav, "channels": channels}
