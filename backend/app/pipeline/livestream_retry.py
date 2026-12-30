"""Wait out YouTube's post-live transcode instead of failing the job.

A stream that just ended often advertises a video before the full file exists.
Long ones can take around two hours. Probes that still look incomplete stay
queued; a download that dies with the incomplete-file signature is retried on
a schedule. The first three failures stay quiet. Later ones surface a warning
and keep retrying until the file is actually there, or until the cap.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

NOT_READY_LIVE_STATUSES = {"is_upcoming", "is_live", "post_live"}
# Was-live downloads that 404 or come back empty are the same "still processing" case.
_UNFINISHED_DOWNLOAD = re.compile(
    r"fragment not found|downloaded file is empty|unable to download (?:video )?fragments",
    re.IGNORECASE,
)
_INCOMPLETE_NOTES = ("last 2 hours", "(incomplete)")
# Gaps after attempt 1, 2 and 3. A fourth try lands about two hours later.
_EARLY_DELAY_SEC = 40 * 60
_LATER_DELAY_SEC = 60 * 60
WARN_AFTER_ATTEMPTS = 3
GIVE_UP_AFTER_ATTEMPTS = 8
WAITING_STAGE = "等直播轉檔"


class DeferJob(Exception):
    """The worker should run this video again after `delay_sec`, not mark it failed."""

    def __init__(self, video_id: str, delay_sec: float) -> None:
        self.video_id = video_id
        self.delay_sec = delay_sec
        super().__init__(video_id)


def vod_is_ready(info: dict[str, Any]) -> bool:
    """False while YouTube is still serving a partial live manifest."""
    if info.get("live_status") in NOT_READY_LIVE_STATUSES:
        return False
    formats = info.get("formats")
    if not formats:
        return True
    for fmt in formats:
        note = (fmt.get("format_note") or "").lower()
        if "storyboard" in note:
            continue
        if any(flag in note for flag in _INCOMPLETE_NOTES):
            continue
        vcodec = fmt.get("vcodec")
        acodec = fmt.get("acodec")
        if vcodec in (None, "none") and acodec in (None, "none"):
            continue
        return True
    return False


def stream_not_ready(probe: dict[str, Any]) -> bool:
    if probe.get("vod_ready") is False:
        return True
    return probe.get("live_status") in NOT_READY_LIVE_STATUSES


def unfinished_livestream_download(exc: BaseException, probe: dict[str, Any]) -> bool:
    """A was-live download that died the way an unfinished VOD dies."""
    if probe.get("live_status") not in {"is_live", "post_live", "was_live"}:
        return False
    return _UNFINISHED_DOWNLOAD.search(str(exc)) is not None


def delay_after_failure(attempts: int) -> int:
    if attempts <= WARN_AFTER_ATTEMPTS:
        return _EARLY_DELAY_SEC
    return _LATER_DELAY_SEC


def warning_message(attempts: int, *, gave_up: bool) -> str:
    if gave_up:
        return (
            f"直播轉檔已自動重試 {attempts} 次，完整檔仍抓不到，先停止。"
            "可稍後按重試。"
        )
    return (
        f"直播剛結束，YouTube 還在轉完整檔，已自動重試 {attempts} 次。"
        "長片常常要再等，系統會繼續抓，不用手動重按。"
    )


def plan_retry(attempts_so_far: int) -> tuple[str, int | None, str | None]:
    """Return (action, delay_sec, warning) for a failure that just happened.

    `action` is `retry` or `fail`. `warning` is empty until the quiet attempts
    are used up.
    """
    attempts = attempts_so_far + 1
    if attempts >= GIVE_UP_AFTER_ATTEMPTS:
        return "fail", None, warning_message(attempts, gave_up=True)
    warning = warning_message(attempts, gave_up=False) if attempts > WARN_AFTER_ATTEMPTS else None
    return "retry", delay_after_failure(attempts), warning


def video_meta(video: dict[str, Any]) -> dict[str, Any]:
    raw = video.get("meta_json") or "{}"
    if isinstance(raw, dict):
        return dict(raw)
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def seconds_until_retry(video: dict[str, Any] | None, now: datetime | None = None) -> float:
    """How long a pending job should wait. 0 means it can run now."""
    if not video:
        return 0
    raw = (video_meta(video).get("livestream_retry") or {}).get("not_before")
    if not raw:
        return 0
    not_before = datetime.fromisoformat(raw)
    if not_before.tzinfo is None:
        not_before = not_before.replace(tzinfo=timezone.utc)
    current = now or datetime.now(timezone.utc)
    return max(0.0, (not_before - current).total_seconds())


def next_retry_at(attempts: int, now: datetime | None = None) -> str:
    current = now or datetime.now(timezone.utc)
    return (current + timedelta(seconds=delay_after_failure(attempts))).isoformat()


def discard_partial_download(work_dir: Path) -> None:
    """Drop a half-written media file so the next attempt does not treat it as done."""
    if not work_dir.exists():
        return
    for path in work_dir.iterdir():
        if path.is_file():
            path.unlink(missing_ok=True)
