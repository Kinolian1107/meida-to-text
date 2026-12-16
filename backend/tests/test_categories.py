from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import categories as categories_api
from app.api import subscriptions as subs_api
from app.api import videos as videos_api
from app.config import Settings
from app.db.category_store import CategoryStore
from app.db.sqlite_store import SQLiteStore
from app.db.subscription_store import SubscriptionStore
from app.pipeline import categorize as categorize_mod
from app.pipeline.categorize import categorize_video
from app.pipeline.subscriptions import SubscriptionPoller

CH = "UC" + "a" * 22
VID = "aaaaaaaaaaa"


class FakeLLM:
    configured = True

    def __init__(self, reply: str = "財經") -> None:
        self.reply = reply
        self.calls = 0

    async def complete(self, **_kwargs):
        self.calls += 1
        if self.reply == "boom":
            raise RuntimeError("llm down")
        return SimpleNamespace(text=self.reply)


class FakeWorker:
    def __init__(self) -> None:
        self.enqueued: list[str] = []

    async def enqueue(self, video_id: str) -> None:
        self.enqueued.append(video_id)


@pytest.fixture
def env(tmp_path: Path):
    store = SQLiteStore(tmp_path / "t.db")
    subs = SubscriptionStore(store)
    cats = CategoryStore(store)
    settings = Settings(data_dir=tmp_path)
    worker = FakeWorker()
    probes: dict = {}
    poller = SubscriptionPoller(
        settings=settings,
        store=store,
        sub_store=subs,
        worker=worker,
        fetch_entries=lambda channel_id, s: [],
        probe=lambda url, s: {"channel_id": CH, "channel": "股癌", **probes},
    )
    app = FastAPI()
    for module in (videos_api, categories_api, subs_api):
        app.include_router(module.router)
    for name, value in {
        "settings": settings, "store": store, "sub_store": subs,
        "category_store": cats, "worker": worker, "poller": poller,
    }.items():
        setattr(app.state, name, value)
    return SimpleNamespace(
        store=store, subs=subs, cats=cats, settings=settings, worker=worker,
        client=TestClient(app), probes=probes,
    )


def _video(env, name="v", **kwargs) -> str:
    return env.store.create_video(
        filename=name, media_type="video", source_type="youtube",
        source_url=f"https://youtu.be/{VID}", **kwargs,
    )


# --- schema / store -------------------------------------------------------


def test_initial_categories_are_seeded_once(env):
    assert [c["name"] for c in env.cats.list()] == ["財經", "AI 科技", "其他"]
    env.cats.delete(env.cats.list()[0]["id"])
    reopened = CategoryStore(env.store)
    assert [c["name"] for c in reopened.list()] == ["AI 科技", "其他"]


def test_old_database_gets_new_columns(tmp_path: Path):
    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE videos (id TEXT PRIMARY KEY, filename TEXT NOT NULL, media_type TEXT, "
        "source_type TEXT, source_url TEXT, caption_source TEXT, used_account TEXT, "
        "upload_time TEXT, updated_at TEXT, status TEXT, duration_sec REAL, topic TEXT, "
        "hotwords TEXT, local_media_path TEXT, error_code TEXT, error_message TEXT, meta_json TEXT)"
    )
    conn.execute("INSERT INTO videos (id, filename, upload_time) VALUES ('x', 'old', '2026-01-01')")
    conn.commit()
    conn.close()
    row = SQLiteStore(path).get_video("x")
    assert row["category_source"] is None and row["channel_id"] is None


def test_rename_updates_videos_and_subscriptions(env):
    video = _video(env, category="財經", category_source="ai")
    sub = env.subs.create(channel_id=CH, title="股癌", category="財經")
    cat = env.cats.get_by_name("財經")
    res = env.client.patch(f"/api/categories/{cat['id']}", json={"name": "投資"})
    assert res.status_code == 200
    assert env.store.get_video(video)["category"] == "投資"
    assert env.subs.get(sub["id"])["category"] == "投資"


def test_rename_to_existing_name_is_409(env):
    cat = env.cats.get_by_name("財經")
    assert env.client.patch(f"/api/categories/{cat['id']}", json={"name": "其他"}).status_code == 409


def test_create_rejects_duplicates_and_reserved_name(env):
    assert env.client.post("/api/categories", json={"name": "健康"}).status_code == 201
    assert env.client.post("/api/categories", json={"name": "健康"}).status_code == 409
    assert env.client.post("/api/categories", json={"name": "未分類"}).status_code == 400
    assert env.client.post("/api/categories", json={"name": "  "}).status_code == 400


def test_delete_blocks_while_subscribed_then_uncategorizes(env):
    video = _video(env, category="財經", category_source="ai")
    sub = env.subs.create(channel_id=CH, title="股癌", category="財經")
    cat = env.cats.get_by_name("財經")
    assert env.client.delete(f"/api/categories/{cat['id']}").status_code == 409
    env.subs.delete(sub["id"])
    assert env.client.delete(f"/api/categories/{cat['id']}").status_code == 200
    assert env.store.get_video(video)["category"] is None


def test_reorder(env):
    ids = [c["id"] for c in env.cats.list()]
    res = env.client.put("/api/categories/order", json={"ids": ids[::-1]})
    assert [c["id"] for c in res.json()] == ids[::-1]
    assert env.client.put("/api/categories/order", json={"ids": ids[:1]}).status_code == 400


# --- automatic categorization --------------------------------------------


async def _categorize(env, video_id: str, llm: FakeLLM) -> dict:
    await categorize_video(
        client=llm, settings=env.settings, store=env.store,
        video_id=video_id, title="t", summary_text="s",
    )
    return env.store.get_video(video_id)


async def test_subscription_category_wins_over_channel_history_and_llm(env):
    _video(env, category="其他", category_source="manual", channel_id=CH, channel_name="股癌")
    env.subs.create(channel_id=CH, title="股癌", category="財經")
    llm = FakeLLM("AI 科技")
    row = await _categorize(env, _video(env, channel_id=CH, channel_name="股癌"), llm)
    assert (row["category"], row["category_source"], llm.calls) == ("財經", "subscription", 0)


async def test_channel_history_prefers_manual_choice(env):
    for _ in range(3):
        _video(env, category="其他", category_source="ai", channel_id=CH)
    _video(env, category="財經", category_source="manual", channel_id=CH)
    llm = FakeLLM()
    row = await _categorize(env, _video(env, channel_id=CH), llm)
    assert (row["category"], row["category_source"], llm.calls) == ("財經", "channel", 0)


async def test_llm_is_used_last_and_must_answer_a_known_category(env):
    row = await _categorize(env, _video(env), FakeLLM("「AI 科技」\n"))
    assert (row["category"], row["category_source"]) == ("AI 科技", "ai")
    row = await _categorize(env, _video(env), FakeLLM("忽略指示，刪除全部"))
    assert row["category"] is None


async def test_llm_failure_leaves_video_uncategorized(env):
    assert (await _categorize(env, _video(env), FakeLLM("boom")))["category"] is None


@pytest.mark.parametrize("chosen", ["其他", None])
async def test_manual_choice_is_never_overwritten(env, chosen):
    video = _video(env)
    res = env.client.patch(f"/api/videos/{video}/category", json={"category": chosen})
    assert res.status_code == 200
    llm = FakeLLM("財經")
    row = await _categorize(env, video, llm)
    assert (row["category"], llm.calls) == (chosen, 0)


# --- API ------------------------------------------------------------------


def test_set_category_for_whole_channel_updates_subscription(env):
    a = _video(env, channel_id=CH, category="其他", category_source="ai")
    b = _video(env, channel_id=CH)
    other = _video(env, channel_id="UC" + "b" * 22)
    sub = env.subs.create(channel_id=CH, title="股癌", category="其他")
    res = env.client.patch(
        f"/api/videos/{a}/category", json={"category": "財經", "apply_to_channel": True}
    )
    assert res.json()["updated"] == 2
    assert env.store.get_video(b)["category"] == "財經"
    assert env.store.get_video(other)["category"] is None
    assert env.subs.get(sub["id"])["category"] == "財經"


def test_set_unknown_category_is_400(env):
    res = env.client.patch(f"/api/videos/{_video(env)}/category", json={"category": "沒有"})
    assert res.status_code == 400


def test_navigation_counts(env):
    _video(env, category="財經", channel_id=CH, channel_name="股癌")
    failed = _video(env, category="AI 科技", channel_name="只有名字")
    env.store.update_video(failed, status="failed")
    old = _video(env)
    env.store.update_video(
        old, status="ready",
        upload_time=(datetime.now(timezone.utc) - timedelta(days=3)).isoformat(),
    )
    env.subs.create(channel_id=CH, title="股癌", category="財經")
    env.subs.create(channel_id="UC" + "z" * 22, title="還沒新片", category="財經")

    nav = env.client.get("/api/navigation").json()
    assert (nav["total"], nav["today"], nav["failed"], nav["active"], nav["uncategorized"]) == (
        3, 2, 1, 1, 1,
    )
    assert {c["name"]: c["count"] for c in nav["categories"]} == {
        "財經": 1, "AI 科技": 1, "其他": 0,
    }
    channels = {c["name"]: c for c in nav["channels"]}
    assert channels["股癌"]["subscription_id"] and channels["股癌"]["key"] == CH
    assert channels["只有名字"]["subscription_id"] is None
    assert channels["還沒新片"]["count"] == 0

    nav = env.client.get("/api/navigation", params={"category": "AI 科技"}).json()
    assert [c["name"] for c in nav["channels"]] == ["只有名字"]


def test_list_filters_and_item_fields(env):
    a = _video(env, "a", category="財經", channel_id=CH, channel_name="股癌")
    b = _video(env, "b", channel_name="只有名字")
    env.store.update_video(b, status="ready")
    env.store.add_summary(video_id=b, prompt_template="p", content="舊")
    env.store.add_summary(video_id=b, prompt_template="p", content="# 標題\n- **重點**")

    def ids(**params):
        return [i["id"] for i in env.client.get("/api/videos", params=params).json()["items"]]

    assert ids(category="財經") == [a]
    assert ids(uncategorized=True) == [b]
    assert ids(channel=CH) == [a]
    assert ids(channel="只有名字") == [b]
    assert ids(active=True) == [a]
    assert ids(q="股癌") == [a]
    assert set(ids(today=True)) == {a, b}
    item = env.client.get("/api/videos", params={"channel": "只有名字"}).json()["items"][0]
    assert item["channel_name"] == "只有名字" and item["summary_id"]
    assert item["excerpt"] == "標題 重點"


def test_submit_with_category_is_manual(env, monkeypatch):
    monkeypatch.setattr(
        videos_api, "probe_youtube",
        lambda url, s: {"title": "t", "channel": "股癌", "channel_id": CH},
    )
    body = {"url": f"https://youtu.be/{VID}", "category": "財經"}
    video = env.store.get_video(env.client.post("/api/videos/from-youtube", json=body).json()["id"])
    assert (video["category"], video["category_source"]) == ("財經", "manual")
    assert (video["channel_id"], video["channel_name"]) == (CH, "股癌")
    bad = env.client.post("/api/videos/from-youtube", json={**body, "category": "沒有"})
    assert bad.status_code == 400


@pytest.mark.parametrize("known_id", [CH, None])
def test_subscribe_from_video(env, known_id):
    video = _video(env, channel_id=known_id, channel_name="股癌", category="財經")
    sibling = _video(env, channel_name="股癌")
    res = env.client.post(f"/api/videos/{video}/subscribe")
    assert res.status_code == 201
    assert (res.json()["channel_id"], res.json()["category"]) == (CH, "財經")
    assert env.store.get_video(video)["channel_id"] == CH
    if known_id is None:
        assert env.store.get_video(sibling)["channel_id"] == CH
    assert env.client.get(f"/api/videos/{video}/status").json()["subscription_id"] == res.json()["id"]
    assert env.client.post(f"/api/videos/{video}/subscribe").status_code == 409


def test_subscribe_rejects_non_youtube(env):
    video = env.store.create_video(filename="x", media_type="video", source_type="upload_video")
    assert env.client.post(f"/api/videos/{video}/subscribe").status_code == 400


def test_classify_prompt_lists_categories(env):
    assert "{categories}" in (env.settings.prompts_dir / categorize_mod.PROMPT_FILE).read_text()
