from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import subscriptions as subs_api
from app.config import Settings
from app.db.category_store import CategoryStore
from app.db.sqlite_store import SQLiteStore
from app.db.subscription_store import SubscriptionStore
from app.pipeline import subscriptions as subs
from app.pipeline.errors import YtdlpExtractFailedError
from app.pipeline.youtube_feed import (
    FeedEntry,
    InvalidChannelError,
    normalize_channel_input,
    parse_feed,
)

CHANNEL_ID = "UC" + "a" * 22
VID_A = "aaaaaaaaaaa"
VID_B = "bbbbbbbbbbb"


def _entry(video_id: str, *, short: bool = False, hours_ago: float = -1) -> FeedEntry:
    return FeedEntry(
        video_id=video_id,
        is_short=short,
        published=datetime.now(timezone.utc) - timedelta(hours=hours_ago),
    )


class FakeWorker:
    def __init__(self) -> None:
        self.enqueued: list[str] = []

    async def enqueue(self, video_id: str) -> None:
        self.enqueued.append(video_id)


@pytest.fixture
def env(tmp_path: Path):
    store = SQLiteStore(tmp_path / "t.db")
    sub_store = SubscriptionStore(store)
    worker = FakeWorker()
    feed: list[FeedEntry] = []
    probes: dict[str, object] = {}

    def probe(url: str, settings: Settings):
        value = probes.get(url[-11:], {})
        if isinstance(value, Exception):
            raise value
        return {"title": f"title-{url[-11:]}", "channel": "財經台", "id": url[-11:], **value}

    poller = subs.SubscriptionPoller(
        settings=Settings(),
        store=store,
        sub_store=sub_store,
        worker=worker,
        fetch_entries=lambda channel_id, settings: list(feed),
        probe=probe,
    )
    sub = sub_store.create(channel_id=CHANNEL_ID, title="財經台", category="財經")
    return SimpleNamespace(
        store=store, subs=sub_store, worker=worker, feed=feed,
        probes=probes, poller=poller, sub=sub,
    )


def test_parse_feed_marks_shorts():
    xml = f"""<?xml version="1.0"?>
    <feed xmlns="http://www.w3.org/2005/Atom" xmlns:yt="http://www.youtube.com/xml/schemas/2015">
      <entry><yt:videoId>{VID_A}</yt:videoId>
        <link rel="alternate" href="https://www.youtube.com/watch?v={VID_A}"/>
        <published>2026-12-17T01:00:00+00:00</published></entry>
      <entry><yt:videoId>{VID_B}</yt:videoId>
        <link rel="alternate" href="https://www.youtube.com/shorts/{VID_B}"/>
        <published>2026-12-17T02:00:00+00:00</published></entry>
    </feed>"""
    entries = parse_feed(xml)
    assert [(e.video_id, e.is_short) for e in entries] == [(VID_A, False), (VID_B, True)]
    assert entries[0].published == datetime(2026, 12, 17, 1, tzinfo=timezone.utc)


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("@Gooaye", "https://www.youtube.com/@Gooaye"),
        ("https://youtube.com/@Gooaye/videos", "https://www.youtube.com/@Gooaye"),
        (
            f"https://www.youtube.com/channel/{CHANNEL_ID}",
            f"https://www.youtube.com/channel/{CHANNEL_ID}",
        ),
        (CHANNEL_ID, f"https://www.youtube.com/channel/{CHANNEL_ID}"),
    ],
)
def test_normalize_channel_input(raw, expected):
    assert normalize_channel_input(raw) == expected


@pytest.mark.parametrize(
    "raw",
    ["", "http://127.0.0.1/@x", "https://evil.com/@x", "file:///etc/passwd",
     "https://youtube.com.evil.com/@x", "https://youtube.com/watch?v=aaaaaaaaaaa"],
)
def test_normalize_channel_input_rejects(raw):
    with pytest.raises(InvalidChannelError):
        normalize_channel_input(raw)


async def test_seeded_items_are_not_processed(env):
    env.subs.seed(env.sub["id"], [VID_A])
    env.feed.append(_entry(VID_A))
    await env.poller.check_all()
    assert env.worker.enqueued == []


async def test_new_video_is_queued_once_with_category(env):
    env.feed.append(_entry(VID_A))
    await env.poller.check_all()
    await env.poller.check_all()
    assert len(env.worker.enqueued) == 1
    video = env.store.get_video(env.worker.enqueued[0])
    assert video["category"] == "財經"
    assert env.subs.get_item(VID_A)["state"] == "queued"


async def test_shorts_are_skipped(env):
    env.feed.append(_entry(VID_A, short=True))
    await env.poller.check_all()
    assert env.worker.enqueued == []
    assert env.subs.get_item(VID_A)["state"] == "skipped"


async def test_entry_published_before_subscription_is_seen(env):
    env.feed.append(_entry(VID_A, hours_ago=48))
    await env.poller.check_all()
    assert env.worker.enqueued == []
    assert env.subs.get_item(VID_A)["state"] == "seen"


@pytest.mark.parametrize("live_status", ["is_upcoming", "is_live", "post_live"])
async def test_livestream_waits_until_vod_is_ready(env, live_status):
    env.feed.append(_entry(VID_A))
    env.probes[VID_A] = {"live_status": live_status}
    await env.poller.check_all()
    assert env.worker.enqueued == []
    assert env.subs.get_item(VID_A)["state"] == "waiting"

    env.feed.clear()  # waiting items are retried even after leaving the feed
    env.probes[VID_A] = {"live_status": "was_live"}
    await env.poller.check_all()
    assert len(env.worker.enqueued) == 1


async def test_probe_failures_back_off_after_cap_and_recover(env, monkeypatch):
    monkeypatch.setattr(subs, "MAX_PROBE_ATTEMPTS", 2)
    env.feed.append(_entry(VID_A))
    env.probes[VID_A] = YtdlpExtractFailedError("boom")
    await env.poller.check_all()
    await env.poller.check_all()
    assert env.subs.get_item(VID_A)["attempts"] == 2

    # Inside the backoff window: no new probe, but the error stays visible.
    await env.poller.check_all()
    assert env.subs.get_item(VID_A)["attempts"] == 2
    assert VID_A in env.subs.get(env.sub["id"])["last_error"]

    # After the window (e.g. yt-dlp was upgraded) the video is picked up.
    monkeypatch.setattr(subs, "SLOW_RETRY_AFTER", timedelta(0))
    env.probes[VID_A] = {}
    await env.poller.check_all()
    assert env.subs.get_item(VID_A)["state"] == "queued"


async def test_scheduled_premiere_does_not_consume_attempts(env):
    env.feed.append(_entry(VID_A))
    env.probes[VID_A] = YtdlpExtractFailedError("This live event will begin in 3 days.")
    await env.poller.check_all()
    assert env.subs.get_item(VID_A)["attempts"] == 0


async def test_existing_library_video_is_reused_and_categorized(env):
    existing = env.store.create_video(
        filename="old", media_type="video", source_type="youtube",
        source_url=f"https://youtu.be/{VID_A}",
    )
    env.feed.append(_entry(VID_A))
    await env.poller.check_all()
    assert env.worker.enqueued == []
    assert env.store.get_video(existing)["category"] == "財經"


async def test_disabled_subscription_is_not_checked(env):
    env.subs.update(env.sub["id"], enabled=False)
    env.feed.append(_entry(VID_A))
    await env.poller.check_all()
    assert env.worker.enqueued == []


def test_reenabling_moves_the_baseline(env):
    before = env.subs.get(env.sub["id"])["since"]
    env.subs.update(env.sub["id"], enabled=False)
    env.subs.update(env.sub["id"], enabled=True)
    assert env.subs.get(env.sub["id"])["since"] > before


async def test_one_failing_channel_does_not_block_others(env):
    other = env.subs.create(channel_id="UC" + "b" * 22, title="b", category="財經")

    def fetch(channel_id, settings):
        if channel_id == CHANNEL_ID:
            raise RuntimeError("feed down")
        return [_entry(VID_B)]

    env.poller.fetch_entries = fetch
    await env.poller.check_all()
    assert len(env.worker.enqueued) == 1
    assert "feed down" in env.subs.get(env.sub["id"])["last_error"]
    assert env.subs.get(other["id"])["last_error"] is None


def _client(env) -> TestClient:
    app = FastAPI()
    app.include_router(subs_api.router)
    app.state.settings = Settings()
    app.state.store = env.store
    app.state.sub_store = env.subs
    app.state.poller = env.poller
    app.state.category_store = CategoryStore(env.store)
    return TestClient(app)


def test_create_subscription_seeds_and_backfills_latest(env, monkeypatch):
    channel_id = "UC" + "c" * 22
    monkeypatch.setattr(
        subs_api, "resolve_channel", lambda raw, settings: (channel_id, "新頻道")
    )
    env.feed.extend([_entry(VID_A, hours_ago=5), _entry(VID_B, hours_ago=50)])
    res = _client(env).post(
        "/api/subscriptions", json={"url": "@new", "category": "財經", "backfill": True}
    )
    assert res.status_code == 201
    assert env.subs.get_item(VID_A)["state"] == "waiting"
    assert env.subs.get_item(VID_B)["state"] == "seen"


def test_create_duplicate_subscription_is_409(env, monkeypatch):
    monkeypatch.setattr(
        subs_api, "resolve_channel", lambda raw, settings: (CHANNEL_ID, "財經台")
    )
    res = _client(env).post("/api/subscriptions", json={"url": "@dup"})
    assert res.status_code == 409


def test_create_rejects_non_youtube_url(env):
    res = _client(env).post("/api/subscriptions", json={"url": "https://evil.com/@x"})
    assert res.status_code == 400


def test_digest_filters_category_and_groups_by_taipei_date(env):
    v1 = env.store.create_video(
        filename="財經一", media_type="video", source_type="youtube",
        source_url=f"https://youtu.be/{VID_A}", category="財經",
    )
    env.store.create_video(filename="無分類", media_type="video", source_type="youtube")
    env.store.add_summary(video_id=v1, prompt_template="bullet_points", content="重點")
    now = datetime.now(timezone.utc)
    late_utc = (now - timedelta(days=2)).replace(hour=17, minute=30)
    env.store.update_video(v1, upload_time=late_utc.isoformat(), status="ready")

    body = _client(env).get("/api/digest", params={"category": "財經"}).json()
    assert [i["id"] for i in body["items"]] == [v1]
    item = body["items"][0]
    assert item["date"] == (late_utc + timedelta(hours=8)).date().isoformat()
    assert item["summary"] == "重點"
    assert item["youtube_id"] == VID_A
    assert body["categories"] == ["財經"]


@pytest.mark.parametrize(
    "probe_extra,expected",
    [
        ({"timestamp": 1_000_000}, "seen"),
        ({}, "seen"),
        ({"timestamp": 4_102_444_800}, "queued"),
    ],
)
async def test_undated_fallback_entry_is_checked_against_baseline(env, probe_extra, expected):
    env.feed.append(FeedEntry(video_id=VID_A))
    env.probes[VID_A] = probe_extra
    await env.poller.check_all()
    assert env.subs.get_item(VID_A)["state"] == expected


async def test_was_live_but_incomplete_vod_stays_waiting(env):
    env.feed.append(_entry(VID_A))
    env.probes[VID_A] = {
        "live_status": "was_live",
        "vod_ready": False,
        "title": "盤中速解讀",
    }
    await env.poller.check_all()
    assert env.worker.enqueued == []
    assert env.subs.get_item(VID_A)["state"] == "waiting"
    assert env.subs.get_item(VID_A)["attempts"] == 0


async def test_trigger_coalesces_while_a_check_is_pending(env):
    env.poller.trigger()
    env.poller.trigger()
    assert len(env.poller._manual) == 1
    await env.poller.stop()


@pytest.mark.parametrize(
    "newest",
    [{"live_status": "is_upcoming"}, YtdlpExtractFailedError("This live event will begin in 2 days.")],
)
def test_upcoming_stream_at_subscribe_time_waits_and_backfill_skips_it(env, monkeypatch, newest):
    monkeypatch.setattr(
        subs_api, "resolve_channel", lambda raw, settings: ("UC" + "d" * 22, "直播台")
    )
    vod = "ccccccccccc"
    env.feed.extend([_entry(VID_A, hours_ago=5), _entry(VID_B, hours_ago=10), _entry(vod, hours_ago=20)])
    env.probes[VID_A] = newest
    res = _client(env).post("/api/subscriptions", json={"url": "@live"})
    assert res.status_code == 201
    assert env.subs.get_item(VID_A)["state"] == "waiting"
    assert env.subs.get_item(VID_B)["state"] == "seen"

    env.subs.delete(res.json()["id"])
    res = _client(env).post("/api/subscriptions", json={"url": "@live", "backfill": True})
    assert res.status_code == 201
    assert env.subs.get_item(VID_A)["state"] == "waiting"
    assert env.subs.get_item(VID_B)["state"] == "waiting"
    assert env.subs.get_item(vod)["state"] == "seen"
