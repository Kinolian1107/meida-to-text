from __future__ import annotations

import asyncio
import json
import subprocess
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import controls as controls_api
from app.config import Settings
from app.db.control_store import WAITING_ASR_STAGE, ControlStore
from app.db.lancedb_store import LanceDBStore
from app.db.sqlite_store import SQLiteStore
from app.db.subscription_store import SubscriptionStore
from app.pipeline import llama_manager
from app.pipeline import orchestrator as orch_module
from app.pipeline.orchestrator import PipelineOrchestrator
from app.pipeline.source_normalize import video_work_dir
from app.pipeline.subscriptions import SubscriptionPoller


class FakeWorker:
    def __init__(self) -> None:
        self.enqueued: list[str] = []

    async def enqueue(self, video_id: str) -> None:
        self.enqueued.append(video_id)


@pytest.fixture
def env(tmp_path: Path):
    settings = Settings(
        data_dir=tmp_path, sqlite_path=tmp_path / "t.db", lancedb_uri=tmp_path / "lance",
        subscription_poll_minutes=15, llama_server_url="http://127.0.0.1:9",
        qwen_vl_gguf="m.gguf", qwen_vl_mmproj="p.gguf",
    )
    store = SQLiteStore(settings.sqlite_path)
    worker = FakeWorker()
    fetched: list[str] = []

    def fetch(channel_id: str, _settings: Settings):
        fetched.append(channel_id)
        return []

    poller = SubscriptionPoller(
        settings=settings, store=store, sub_store=SubscriptionStore(store),
        worker=worker, fetch_entries=fetch,
    )
    for letter in "ab":
        poller.subs.create(channel_id="UC" + letter * 22, title=letter, category="")
    app = FastAPI()
    app.include_router(controls_api.router)
    app.state.settings = settings
    app.state.control_store = ControlStore(store)
    app.state.poller = poller
    app.state.worker = worker
    return SimpleNamespace(
        settings=settings, store=store, worker=worker, poller=poller, fetched=fetched,
        controls=app.state.control_store, app=app,
    )


@pytest.fixture
def video(env):
    """A downloaded video that has no transcript yet."""
    video_id = env.store.create_video(
        filename="v", source_type="upload", source_url=None, media_type="audio",
    )
    work_dir = video_work_dir(env.settings, video_id)
    work_dir.mkdir(parents=True, exist_ok=True)
    media = work_dir / "media.mp3"
    media.write_bytes(b"x")
    (work_dir / "meta.json").write_text(
        json.dumps({"local_media_path": str(media.resolve()), "media_type": "audio"})
    )
    return SimpleNamespace(id=video_id, work_dir=work_dir)


def _run(env, video_id: str) -> None:
    lance = LanceDBStore(env.settings.lancedb_uri, embed_dim=4)
    asyncio.run(PipelineOrchestrator(env.settings, env.store, lance).run(video_id))


def test_both_switches_default_on_and_survive_a_restart(env):
    assert (env.controls.schedule_enabled, env.controls.asr_enabled) == (True, True)
    env.controls.set_schedule_enabled(False)
    env.controls.set_asr_enabled(False)
    reopened = ControlStore(SQLiteStore(env.settings.sqlite_path))
    assert (reopened.schedule_enabled, reopened.asr_enabled) == (False, False)


def test_schedule_off_skips_timer_but_not_manual_check(env):
    env.controls.set_schedule_enabled(False)
    asyncio.run(env.poller.check_all(is_scheduled=True))
    assert env.fetched == []
    asyncio.run(env.poller.check_all())
    assert len(env.fetched) == 2


def test_schedule_switched_off_midway_stops_before_next_channel(env):
    original = env.poller.fetch_entries

    def fetch(channel_id, settings):
        env.controls.set_schedule_enabled(False)
        return original(channel_id, settings)

    env.poller.fetch_entries = fetch
    asyncio.run(env.poller.check_all(is_scheduled=True))
    assert len(env.fetched) == 1


def test_asr_off_parks_job_without_starting_the_model(env, video, monkeypatch):
    def fail(**_kwargs):
        raise AssertionError("must not run")

    monkeypatch.setattr(orch_module, "run_whisperx", fail)
    monkeypatch.setattr(orch_module, "run_extract", fail)
    env.controls.set_asr_enabled(False)
    _run(env, video.id)
    job = env.store.get_job(video.id)
    assert (job["status"], job["stage_label"], job["error_code"]) == (
        "pending", WAITING_ASR_STAGE, None,
    )
    assert env.controls.waiting_for_asr() == [video.id]


def test_asr_switched_off_during_extraction_still_parks(env, video, monkeypatch):
    def extract(**_kwargs):
        env.controls.set_asr_enabled(False)
        return {"audio_path": str(video.work_dir / "audio.wav"), "duration_sec": 1}

    monkeypatch.setattr(orch_module, "run_extract", extract)
    _run(env, video.id)
    assert env.controls.waiting_for_asr() == [video.id]


def test_asr_off_does_not_hold_back_a_video_with_transcript(env, video, monkeypatch):
    (video.work_dir / "transcript.raw.json").write_text(
        json.dumps({"source": "youtube", "segments": [{"start": 0, "end": 1, "text": "嗨"}]})
    )
    reached = []

    async def merge(**_kwargs):
        reached.append(True)
        raise RuntimeError("far enough")

    monkeypatch.setattr(orch_module, "run_extract", lambda **_: {"audio_path": "x"})
    monkeypatch.setattr(orch_module, "run_merge", merge)
    env.controls.set_asr_enabled(False)
    _run(env, video.id)
    assert reached


def test_turning_asr_on_requeues_parked_videos_once(env, video):
    env.controls.set_asr_enabled(False)
    _run(env, video.id)
    with TestClient(env.app) as client:
        assert client.get("/api/controls").json()["asr_waiting"] == 1
        body = client.patch("/api/controls", json={"asr_enabled": True}).json()
        client.patch("/api/controls", json={"asr_enabled": True})
    assert (body["asr_enabled"], body["asr_waiting"]) == (True, 0)
    assert body["schedule_enabled"] is True
    assert env.worker.enqueued == [video.id]


def test_turning_schedule_on_checks_right_away_only_when_it_was_off(env, monkeypatch):
    calls = []
    monkeypatch.setattr(env.poller, "trigger", lambda **kw: calls.append(kw))
    with TestClient(env.app) as client:
        client.patch("/api/controls", json={"schedule_enabled": True})
        assert calls == []
        client.patch("/api/controls", json={"schedule_enabled": False})
        assert calls == []
        client.patch("/api/controls", json={"schedule_enabled": True})
    assert calls == [{"is_scheduled": True}]


@pytest.fixture
def described(env, video, monkeypatch):
    """A video with a transcript and frames; llama-server is a flag, merge ends the run."""
    env.store.update_video(video.id, media_type="video")
    meta_path = video.work_dir / "meta.json"
    meta_path.write_text(
        json.dumps({**json.loads(meta_path.read_text()), "media_type": "video"})
    )
    (video.work_dir / "transcript.raw.json").write_text(
        json.dumps({"source": "youtube", "segments": [{"start": 0, "end": 1, "text": "嗨"}]})
    )
    seen = SimpleNamespace(id=video.id, work_dir=video.work_dir, is_up=False, frames=None, described=0)

    async def is_up(_settings, **_kwargs):
        return seen.is_up

    async def start(_settings):
        seen.is_up = True
        return True

    async def stop(_settings):
        seen.is_up = False
        return True

    async def describe(**_kwargs):
        seen.described += 1
        return [{"text": "圖"}]

    async def merge(**kwargs):
        seen.frames = kwargs["frames"]
        raise RuntimeError("far enough")

    monkeypatch.setattr(
        orch_module, "run_extract", lambda **_: {"audio_path": "x", "frames_index": [{"path": "a"}]}
    )
    monkeypatch.setattr(orch_module, "llama_server_is_up", is_up)
    monkeypatch.setattr(orch_module, "ensure_llama_server_running", start)
    monkeypatch.setattr(orch_module, "describe_frames", describe)
    monkeypatch.setattr(orch_module, "run_merge", merge)
    monkeypatch.setattr(llama_manager, "llama_server_is_up", is_up)
    monkeypatch.setattr(llama_manager, "stop_llama_server", stop)
    monkeypatch.setattr(controls_api, "llama_server_is_up", is_up)
    seen.describe = describe
    return seen


def test_vision_off_continues_without_frames_or_model(env, described):
    env.controls.set_vision_enabled(False)
    _run(env, described.id)
    assert (described.frames, described.described, described.is_up) == ([], 0, False)
    assert not (described.work_dir / "frame_descriptions.json").exists()


def test_vision_on_describes_frames_and_keeps_model_loaded(env, described):
    _run(env, described.id)
    assert (described.frames, described.is_up) == ([{"text": "圖"}], True)


def test_vision_switched_off_midway_keeps_result_then_unloads(env, described, monkeypatch):
    async def describe(**kwargs):
        env.controls.set_vision_enabled(False)
        return await described.describe(**kwargs)

    monkeypatch.setattr(orch_module, "describe_frames", describe)
    _run(env, described.id)
    assert (described.frames, described.is_up) == ([{"text": "圖"}], False)


@pytest.mark.parametrize("holder, still_loaded", [(None, False), ("qwen3-vl", True)])
def test_turning_vision_off_unloads_unless_busy(env, described, monkeypatch, holder, still_loaded):
    described.is_up = True
    monkeypatch.setattr(controls_api.gpu_lock, "_holder", holder)
    with TestClient(env.app) as client:
        body = client.patch("/api/controls", json={"vision_enabled": False}).json()
    assert (body["vision_enabled"], body["vision_loaded"]) == (False, still_loaded)
    assert described.is_up is still_loaded


def test_vision_is_unavailable_without_model_files(env, described):
    env.app.state.settings = env.settings.model_copy(update={"qwen_vl_gguf": ""})
    with TestClient(env.app) as client:
        assert client.get("/api/controls").json()["vision_available"] is False
        described.is_up = True
        assert client.get("/api/controls").json()["vision_available"] is True


def test_stopping_our_own_model_process_does_not_wait_on_a_zombie(env, monkeypatch):
    async def is_down(_settings, **_kwargs):
        return False

    monkeypatch.setattr(llama_manager, "llama_server_is_up", is_down)
    process = subprocess.Popen(["sleep", "30"])
    llama_manager._pid_file(env.settings).parent.mkdir(parents=True, exist_ok=True)
    llama_manager._pid_file(env.settings).write_text(str(process.pid))
    started = time.monotonic()
    assert asyncio.run(llama_manager.stop_llama_server(env.settings)) is True
    assert time.monotonic() - started < 2
