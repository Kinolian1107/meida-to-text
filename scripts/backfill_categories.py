#!/usr/bin/env python3
"""Fill in the channel and category of videos added before those columns existed.

Two steps, so what gets written is exactly what was reviewed:

    .venv/bin/python scripts/backfill_categories.py            # look up + classify → JSON
    .venv/bin/python scripts/backfill_categories.py --apply    # write that JSON to the DB

Step 1 changes nothing in the database except the usual llm_usage log. Videos of
one channel are classified together. A category the user set by hand is never touched.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.config import Settings, get_settings  # noqa: E402
from app.db.category_store import CategoryStore  # noqa: E402
from app.db.sqlite_store import SQLiteStore  # noqa: E402
from app.db.subscription_store import SubscriptionStore  # noqa: E402
from app.pipeline.categorize import classify  # noqa: E402
from app.pipeline.cloud_llm import CloudLLMClient  # noqa: E402
from app.pipeline.source_identity import extract_youtube_video_id  # noqa: E402
from app.pipeline.youtube_feed import resolve_channel  # noqa: E402

OEMBED_URL = "https://www.youtube.com/oembed"
LOOKUP_CONCURRENCY = 4
LLM_CONCURRENCY = 3
TITLES_PER_CHANNEL = 10
SUMMARY_CHARS = 600


async def _oembed(client: httpx.AsyncClient, yt_id: str) -> tuple[str, str] | None:
    """(channel name, channel URL), or None when the video is private or gone."""
    watch = f"https://www.youtube.com/watch?v={yt_id}"
    try:
        res = await client.get(OEMBED_URL, params={"url": watch, "format": "json"})
        res.raise_for_status()
        data = res.json()
        return data["author_name"], data["author_url"]
    except (httpx.HTTPError, KeyError, ValueError):
        return None


async def look_up_channels(
    videos: list[dict[str, Any]], settings: Settings
) -> dict[str, dict[str, str | None]]:
    """video id → {channel_id, channel_name} for every video that can be resolved."""
    limit = asyncio.Semaphore(LOOKUP_CONCURRENCY)
    found: dict[str, dict[str, str | None]] = {
        v["id"]: {"channel_id": v["channel_id"], "channel_name": v["channel_name"]}
        for v in videos
        if v["channel_id"]
    }
    missing = [v for v in videos if v["source_type"] == "youtube" and not v["channel_id"]]

    async with httpx.AsyncClient(timeout=20) as client:

        async def one(video: dict[str, Any]):
            yt_id = extract_youtube_video_id(video["source_url"] or "")
            async with limit:
                return video["id"], await _oembed(client, yt_id) if yt_id else None

        embeds = dict(await asyncio.gather(*(one(v) for v in missing)))

    async def resolve(url: str):
        async with limit:
            try:
                channel_id, _ = await asyncio.to_thread(resolve_channel, url, settings)
                return url, channel_id
            except Exception as exc:
                print(f"  ! 查不到 channel id：{url}（{exc}）")
                return url, None

    urls = {embed[1] for embed in embeds.values() if embed}
    ids = dict(await asyncio.gather(*(resolve(url) for url in urls)))
    for video_id, embed in embeds.items():
        if embed:
            found[video_id] = {"channel_id": ids[embed[1]], "channel_name": embed[0]}
    return found


def _subject(store: SQLiteStore, videos: list[dict[str, Any]], channel: str | None) -> str:
    titles = "\n".join(f"- {v['filename']}" for v in videos[:TITLES_PER_CHANNEL])
    latest = store.get_latest_summaries([videos[0]["id"]]).get(videos[0]["id"])
    summary = latest["content"][:SUMMARY_CHARS] if latest else "（無）"
    return f"頻道：{channel or '（無）'}\n影片標題：\n{titles}\n\n其中一支的摘要：\n{summary}"


def _group_category(members: list[dict[str, Any]]) -> str | None:
    """What this channel's videos already use, manual choices first.

    Read from the group itself: before --apply the rows have no channel id yet,
    so the database cannot tell they belong together.
    """
    manual = [v["category"] for v in members if v["category_source"] == "manual"]
    for pool in (manual, [v["category"] for v in members]):
        used = Counter(c for c in pool if c)
        if used:
            return used.most_common(1)[0][0]
    return None


async def build_plan(settings: Settings, store: SQLiteStore) -> list[dict[str, Any]]:
    videos = store.list_videos()
    cats, subs = CategoryStore(store), SubscriptionStore(store)
    known = [c["name"] for c in cats.list()]
    llm = CloudLLMClient(settings, store)
    print(f"查詢 {len(videos)} 支影片的頻道…")
    channels = await look_up_channels(videos, settings)

    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for video in videos:
        channel = channels.get(video["id"], {})
        groups[channel.get("channel_id") or channel.get("channel_name") or video["id"]].append(video)

    print(f"分類 {len(groups)} 組（同頻道一組）…")
    limit = asyncio.Semaphore(LLM_CONCURRENCY)

    async def decide(key: str, members: list[dict[str, Any]]) -> tuple[str, str | None]:
        if all(v["category"] or v["category_source"] == "manual" for v in members):
            return key, None
        sub = subs.get_by_channel(key)
        settled = (sub and sub["category"]) or _group_category(members)
        if settled in known:
            return key, settled
        name = channels.get(members[0]["id"], {}).get("channel_name")
        async with limit:
            return key, await classify(
                llm, settings, subject=_subject(store, members, name), categories=known
            )

    decisions = dict(await asyncio.gather(*(decide(k, m) for k, m in groups.items())))
    return [
        {
            "id": video["id"],
            "title": video["filename"],
            "channel_id": channels.get(video["id"], {}).get("channel_id"),
            "channel_name": channels.get(video["id"], {}).get("channel_name"),
            "category": decisions[key],
        }
        for key, members in groups.items()
        for video in members
    ]


def print_plan(plan: list[dict[str, Any]]) -> None:
    by_category: dict[str, dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
    for row in plan:
        channel = row["channel_name"] or "（無頻道）"
        by_category[row["category"] or "未分類"][channel].append(row["title"])
    for category, channels in by_category.items():
        print(f"\n## {category}：{sum(map(len, channels.values()))} 支")
        for channel, titles in sorted(channels.items(), key=lambda kv: -len(kv[1])):
            print(f"  {len(titles):>3}  {channel}  例：{titles[0][:40]}")


def apply_plan(store: SQLiteStore, plan: list[dict[str, Any]]) -> None:
    cats = CategoryStore(store)
    known = {c["name"] for c in cats.list()}
    channels = categories = 0
    for row in plan:
        video = store.get_video(row["id"])
        if video is None:
            continue
        if row["channel_name"] and not video["channel_id"]:
            store.update_video(
                row["id"], channel_id=row["channel_id"], channel_name=row["channel_name"]
            )
            channels += 1
        if row["category"] in known and not video["category"]:
            cats.assign(row["id"], row["category"], "ai")
            categories += 1
    print(f"已寫入：頻道 {channels} 支、分類 {categories} 支")


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="write the reviewed plan to the DB")
    parser.add_argument("--plan", type=Path, help="plan file (default: DATA_DIR/category_backfill.json)")
    args = parser.parse_args()

    settings = get_settings()
    store = SQLiteStore(settings.sqlite_path)
    path = args.plan or settings.data_dir / "category_backfill.json"
    if args.apply:
        if not path.exists():
            sys.exit(f"找不到 {path}，請先不加 --apply 跑一次")
        apply_plan(store, json.loads(path.read_text(encoding="utf-8")))
        return
    plan = await build_plan(settings, store)
    path.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
    print_plan(plan)
    print(f"\n尚未寫入 DB。結果在 {path}，確認後加 --apply 寫入。")


if __name__ == "__main__":
    asyncio.run(main())
