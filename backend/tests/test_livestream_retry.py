from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app.config import Settings
from app.db.lancedb_store import LanceDBStore
from app.db.sqlite_store import SQLiteStore
from app.pipeline.livestream_retry import (
    GIVE_UP_AFTER_ATTEMPTS,
    WARN_AFTER_ATTEMPTS,
    plan_retry,
    seconds_until_retry,
    vod_is_ready,
)
from app.pipeline.orchestrator import PipelineOrchestrator
from app.workers.job_worker import JobWorker


def test_vod_is_ready_rejects_post_live_and_partial_formats():
    assert vod_is_ready({"live_status": "post_live", "formats": [{"vcodec": "avc1"}]}) is False
    assert vod_is_ready({
        "live_status": "was_live",
        "formats": [{"vcodec": "avc1", "format_note": "720p (Last 2 hours)"}],
    }) is False
    assert vod_is_ready({
        "live_status": "was_live",
        "formats": [
            {"vcodec": "none", "acodec": "none", "format_note": "storyboard"},
            {"vcodec": "avc1", "acodec": "mp4a", "format_note": "720p"},
        ],
    }) is True
    assert vod_is_ready({"live_status": "not_live"}) is True


def test_warning_starts_after_three_quiet_failures_and_then_gives_up():
    for so_far in range(WARN_AFTER_ATTEMPTS):
        action, delay, warning = plan_retry(so_far)
        assert (action, warning) == ("retry", None)
        assert delay == 40 * 60
    action, delay, warning = plan_retry(WARN_AFTER_ATTEMPTS)
    assert action == "retry"
    assert delay == 60 * 60
    assert warning and "已自動重試 4 次" in warning
    action, _, warning = plan_retry(GIVE_UP_AFTER_ATTEMPTS - 1)
    assert action == "fail"
    assert warning and "先停止" in warning


def test_seconds_until_retry_uses_the_stored_deadline():
    later = datetime.now(timezone.utc) + timedelta(minutes=30)
    video = {"meta_json": '{"livestream_retry": {"not_before": "%s"}}' % later.isoformat()}
    assert 29 * 60 < seconds_until_retry(video) <= 30 * 60
    assert seconds_until_retry({"meta_json": "{}"}) == 0


def test_defer_keeps_the_job_pending_and_warns_on_the_fourth_failure(tmp_path: Path):
    store = SQLiteStore(tmp_path / "t.db")
    orch = PipelineOrchestrator(
        Settings(), store, LanceDBStore(tmp_path / "lance")
    )
    video_id = store.create_video(
        filename="直播", media_type="video", source_type="youtube",
        source_url="https://youtu.be/NMmC-0rBqBU",
        meta={"live_status": "was_live"},
    )
    work = tmp_path / "work"
    work.mkdir()
    (work / "media.mp4").write_bytes(b"partial")

    deferred = orch._defer_livestream(video_id, work)
    assert deferred is not None and deferred.delay_sec == 40 * 60
    assert not (work / "media.mp4").exists()
    assert store.get_video(video_id)["status"] == "pending"
    assert store.get_video(video_id)["error_code"] is None

    for _ in range(2):
        assert orch._defer_livestream(video_id, work) is not None
    assert store.get_video(video_id)["error_code"] is None

    warned = orch._defer_livestream(video_id, work)
    assert warned is not None
    video = store.get_video(video_id)
    assert video["status"] == "pending"
    assert video["error_code"] == "LIVESTREAM_PROCESSING"
    assert "已自動重試 4 次" in video["error_message"]

    for _ in range(3):
        assert orch._defer_livestream(video_id, work) is not None
    assert orch._defer_livestream(video_id, work) is None
    assert store.get_video(video_id)["status"] == "failed"


def test_worker_promotes_a_due_livestream():
    worker = JobWorker.__new__(JobWorker)
    worker.queue = __import__("asyncio").Queue()
    worker._deferred = {"vid": time.monotonic() - 1}
    worker._promote_deferred()
    assert worker.queue.get_nowait() == "vid"
    assert worker._deferred == {}
