"""Background poller that queues new uploads from subscribed YouTube channels."""

from __future__ import annotations

import asyncio
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from app.config import Settings
from app.db.category_store import CategoryStore
from app.db.control_store import ControlStore
from app.db.sqlite_store import SQLiteStore
from app.db.subscription_store import SubscriptionStore
from app.pipeline.source_identity import LookupQuery, collect_matches
from app.pipeline.youtube import probe_youtube
from app.pipeline.youtube_feed import FeedEntry, fetch_entries
from app.pipeline.youtube_submit import Enqueuer, submit_youtube

logger = logging.getLogger(__name__)

# After this many failed probes a video drops to the slow retry cadence. It is
# never given up on: a broken yt-dlp can last days and the upload must survive it.
MAX_PROBE_ATTEMPTS = 96
SLOW_RETRY_AFTER = timedelta(hours=6)
# How many of a new subscription's newest uploads are probed for pending livestreams.
SEED_PROBE_LIMIT = 5
NOT_READY_LIVE_STATUSES = {"is_upcoming", "is_live", "post_live"}
# yt-dlp raises (rather than returning is_upcoming) for scheduled streams/premieres.
NOT_STARTED_RE = re.compile(r"will begin in|premieres in|premiere will begin", re.IGNORECASE)


def watch_url(yt_video_id: str) -> str:
    return f"https://www.youtube.com/watch?v={yt_video_id}"


def _is_backing_off(item: dict[str, Any]) -> bool:
    if item["attempts"] < MAX_PROBE_ATTEMPTS:
        return False
    last_try = datetime.fromisoformat(item["updated_at"])
    return datetime.now(timezone.utc) - last_try < SLOW_RETRY_AFTER


def _is_newer_than_baseline(probe: dict[str, Any], sub: dict[str, Any]) -> bool:
    timestamp = probe.get("timestamp")
    if timestamp is None:
        return False
    return timestamp >= datetime.fromisoformat(sub["since"]).timestamp()


class SubscriptionPoller:
    def __init__(
        self,
        *,
        settings: Settings,
        store: SQLiteStore,
        sub_store: SubscriptionStore,
        worker: Enqueuer,
        fetch_entries: Callable[[str, Settings], list[FeedEntry]] = fetch_entries,
        probe: Callable[[str, Settings], dict[str, Any]] = probe_youtube,
    ) -> None:
        self.settings = settings
        self.store = store
        self.subs = sub_store
        self.controls = ControlStore(store)
        self.worker = worker
        self.fetch_entries = fetch_entries
        self.probe = probe
        self._lock = asyncio.Lock()
        self._task: asyncio.Task | None = None
        self._manual: set[asyncio.Task] = set()

    def start(self) -> None:
        if self._task is None and self.settings.subscription_poll_minutes > 0:
            self._task = asyncio.create_task(self._loop(), name="subscription-poller")

    async def stop(self) -> None:
        tasks = [t for t in (self._task, *self._manual) if t is not None]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self._task = None

    def trigger(self, *, is_scheduled: bool = False) -> None:
        """Start a check in the background (used by the API); repeated calls coalesce."""
        if self._manual:
            return
        task = asyncio.create_task(
            self.check_all(is_scheduled=is_scheduled), name="subscription-check"
        )
        self._manual.add(task)
        task.add_done_callback(self._manual.discard)

    async def _loop(self) -> None:
        while True:
            try:
                await self.check_all(is_scheduled=True)
            except Exception:
                logger.exception("Subscription check failed")
            await asyncio.sleep(self.settings.subscription_poll_minutes * 60)

    async def check_all(self, *, is_scheduled: bool = False) -> None:
        """Check every channel. Scheduled runs obey the switch; manual ones do not."""
        async with self._lock:
            for sub in self.subs.list():
                if is_scheduled and not self.controls.schedule_enabled:
                    return
                if not sub["enabled"]:
                    continue
                try:
                    await self._check_one(sub)
                except Exception:
                    logger.exception("Subscription %s check crashed", sub["channel_id"])

    async def _check_one(self, sub: dict[str, Any]) -> None:
        errors: list[str] = []
        entries: list[FeedEntry] = []
        try:
            entries = await asyncio.to_thread(
                self.fetch_entries, sub["channel_id"], self.settings
            )
        except Exception as exc:
            logger.warning("Feed fetch failed for %s: %s", sub["channel_id"], exc)
            errors.append(f"讀取頻道失敗：{exc}")

        self._record_new(sub, entries)
        for yt_video_id in self.subs.waiting_ids(sub["id"]):
            error = await self._process(sub, yt_video_id)
            if error:
                errors.append(f"{yt_video_id}：{error}")

        self.subs.update(
            sub["id"],
            last_checked_at=datetime.now(timezone.utc).isoformat(),
            last_error="\n".join(errors)[:2000] or None,
        )

    async def pick_initial_waiting(self, entries: list[FeedEntry], *, backfill: bool) -> list[str]:
        """Which of a new subscription's existing uploads should still be processed.

        Streams that have not finished yet (they are new content once they do)
        and, with `backfill`, the newest finished video. Run before the
        subscription row exists, so a concurrent poll cannot mark them seen.
        """
        waiting: list[str] = []
        backfill_pending = backfill
        candidates = [e for e in entries if not e.is_short][:SEED_PROBE_LIMIT]
        for entry in candidates:
            try:
                probe = await asyncio.to_thread(
                    self.probe, watch_url(entry.video_id), self.settings
                )
                not_ready = probe.get("live_status") in NOT_READY_LIVE_STATUSES
            except Exception as exc:
                not_ready = bool(NOT_STARTED_RE.search(str(exc)))
            if not_ready:
                waiting.append(entry.video_id)
            elif backfill_pending:
                waiting.append(entry.video_id)
                backfill_pending = False
        return waiting

    def _record_new(self, sub: dict[str, Any], entries: list[FeedEntry]) -> None:
        since = datetime.fromisoformat(sub["since"])
        for entry in entries:
            if entry.published is not None and entry.published < since:
                state = "seen"
            elif entry.is_short:
                state = "skipped"
            elif entry.published is None:
                # yt-dlp fallback entries carry no date; checked after probing.
                state = "unverified"
            else:
                state = "waiting"
            self.subs.seed(sub["id"], [entry.video_id], state=state)

    async def _process(self, sub: dict[str, Any], yt_video_id: str) -> str | None:
        """Try to queue one waiting video. Returns an error message, if any."""
        item = self.subs.get_item(yt_video_id)
        if item is None:  # subscription was deleted while this check was running
            return None
        if _is_backing_off(item):
            return f"已連續失敗 {item['attempts']} 次，改為每 6 小時重試"
        url = watch_url(yt_video_id)
        existing = collect_matches(
            self.store.list_videos(), [LookupQuery(source_type="youtube", url=url)]
        )
        if existing:
            video = existing[0].video
            if sub["category"] and not video.get("category"):
                CategoryStore(self.store).assign(
                    video["id"], sub["category"], "subscription"
                )
            self.subs.set_item(yt_video_id, state="queued", video_id=video["id"])
            return None

        try:
            probe = await asyncio.to_thread(self.probe, url, self.settings)
        except Exception as exc:
            if NOT_STARTED_RE.search(str(exc)):
                return None
            attempts = item["attempts"] + 1
            self.subs.set_item(yt_video_id, state=item["state"], attempts=attempts)
            return str(exc)

        if probe.get("live_status") in NOT_READY_LIVE_STATUSES:
            return None

        if item["state"] == "unverified" and not _is_newer_than_baseline(probe, sub):
            self.subs.set_item(yt_video_id, state="seen")
            return None

        video_id = await submit_youtube(
            store=self.store,
            worker=self.worker,
            url=url,
            probe=probe,
            category=sub["category"],
            category_source="subscription",
        )
        self.subs.set_item(yt_video_id, state="queued", video_id=video_id)
        logger.info("Subscription %s queued %s as %s", sub["title"], yt_video_id, video_id)
        return None
