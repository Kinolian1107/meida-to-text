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
from app.pipeline.livestream_retry import stream_not_ready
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
# yt-dlp raises (rather than returning is_upcoming) for scheduled streams/premieres.
NOT_STARTED_RE = re.compile(r"will begin in|premieres in|premiere will begin", re.IGNORECASE)
# Open items can move between these as the keyword list changes. `skipped` (Shorts)
# and `seen` (already in the baseline) stay put; `queued` is not recalled.
_RECONCILABLE = ("waiting", "unverified", "filtered")
MAX_KEYWORDS = 20
MAX_KEYWORD_LEN = 40
_KEYWORD_SPLIT = re.compile(r"[,，、;\n]+")


def watch_url(yt_video_id: str) -> str:
    return f"https://www.youtube.com/watch?v={yt_video_id}"


def normalize_keywords(raw: list[str]) -> list[str]:
    """Trim, split, and dedupe. Empty means the whole channel is processed."""
    seen: list[str] = []
    folded: set[str] = set()
    for item in raw:
        for part in _KEYWORD_SPLIT.split(str(item)):
            word = " ".join(part.split())
            if not word:
                continue
            if len(word) > MAX_KEYWORD_LEN:
                raise ValueError(f"關鍵字最多 {MAX_KEYWORD_LEN} 個字")
            key = word.casefold()
            if key in folded:
                continue
            folded.add(key)
            seen.append(word)
    if len(seen) > MAX_KEYWORDS:
        raise ValueError(f"關鍵字最多 {MAX_KEYWORDS} 個")
    return seen


def title_matches(title: str, keywords: list[str]) -> bool:
    """True when no keywords are set, or the title contains any of them."""
    if not keywords:
        return True
    folded = title.casefold()
    return any(word.casefold() in folded for word in keywords)


def initial_state(entry: FeedEntry, *, since: datetime, keywords: list[str]) -> str:
    """State for a video id this subscription has never seen.

    Keyword misses are `filtered`, distinct from Shorts (`skipped`), so a later
    edit of the keyword list can bring them back.
    """
    if entry.published is not None and entry.published < since:
        return "seen"
    if entry.is_short:
        return "skipped"
    if keywords and entry.title.strip() and not title_matches(entry.title, keywords):
        return "filtered"
    if entry.published is None:
        return "unverified"
    return "waiting"


def _resume_state(item: dict[str, Any], since: datetime) -> str:
    raw = item.get("published")
    if not raw:
        return "unverified"
    published = datetime.fromisoformat(raw)
    if published.tzinfo is None:
        published = published.replace(tzinfo=timezone.utc)
    if published < since:
        return "seen"
    return "waiting"


def _published_from_probe(probe: dict[str, Any]) -> str | None:
    timestamp = probe.get("timestamp")
    if isinstance(timestamp, (int, float)) and timestamp > 0:
        return datetime.fromtimestamp(timestamp, timezone.utc).isoformat()
    return None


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
        self._reconcile_keywords(sub)
        for yt_video_id in self.subs.waiting_ids(sub["id"]):
            error = await self._process(sub, yt_video_id)
            if error:
                errors.append(f"{yt_video_id}：{error}")

        self.subs.update(
            sub["id"],
            last_checked_at=datetime.now(timezone.utc).isoformat(),
            last_error="\n".join(errors)[:2000] or None,
        )

    async def pick_initial_waiting(
        self,
        entries: list[FeedEntry],
        *,
        backfill: bool,
        keywords: list[str] | None = None,
    ) -> list[str]:
        """Which of a new subscription's existing uploads should still be processed.

        Streams that have not finished yet (they are new content once they do)
        and, with `backfill`, the newest finished video whose title matches.
        Run before the subscription row exists, so a concurrent poll cannot mark
        them seen.
        """
        keywords = keywords or []
        waiting: list[str] = []
        backfill_pending = backfill
        candidates = [e for e in entries if not e.is_short][:SEED_PROBE_LIMIT]
        for entry in candidates:
            if keywords and entry.title.strip() and not title_matches(entry.title, keywords):
                continue
            probed_title = entry.title.strip()
            try:
                probe = await asyncio.to_thread(
                    self.probe, watch_url(entry.video_id), self.settings
                )
                not_ready = stream_not_ready(probe)
                probed_title = probed_title or (probe.get("title") or "")
            except Exception as exc:
                not_ready = bool(NOT_STARTED_RE.search(str(exc)))
            if keywords and not title_matches(probed_title, keywords):
                continue
            if not_ready:
                waiting.append(entry.video_id)
            elif backfill_pending:
                waiting.append(entry.video_id)
                backfill_pending = False
        return waiting

    def _record_new(self, sub: dict[str, Any], entries: list[FeedEntry]) -> None:
        since = datetime.fromisoformat(sub["since"])
        keywords = list(sub.get("keywords") or [])
        titles: dict[str, str] = {}
        published: dict[str, str] = {}
        for entry in entries:
            title = entry.title.strip()
            if title:
                titles[entry.video_id] = title
            if entry.published is not None:
                published[entry.video_id] = entry.published.isoformat()
            self.subs.seed(
                sub["id"],
                [entry.video_id],
                state=initial_state(entry, since=since, keywords=keywords),
                titles={entry.video_id: title} if title else None,
                published={entry.video_id: published[entry.video_id]}
                if entry.video_id in published
                else None,
            )
        self.subs.note_meta(titles, published)

    def _reconcile_keywords(self, sub: dict[str, Any]) -> None:
        """Apply the current keyword list to items that are not finished yet."""
        keywords = list(sub.get("keywords") or [])
        since = datetime.fromisoformat(sub["since"])
        for item in self.subs.items_in_states(sub["id"], _RECONCILABLE):
            title = (item.get("title") or "").strip()
            if keywords and title and not title_matches(title, keywords):
                if item["state"] != "filtered":
                    self.subs.set_item(
                        item["yt_video_id"], state="filtered", attempts=item["attempts"]
                    )
                continue
            if item["state"] == "filtered" and title_matches(title, keywords):
                # No keywords, or the stored title now matches. An empty title
                # only matches when the filter was cleared (title_matches is
                # true for an empty keyword list).
                self.subs.set_item(
                    item["yt_video_id"],
                    state=_resume_state(item, since),
                    attempts=item["attempts"],
                )

    async def _process(self, sub: dict[str, Any], yt_video_id: str) -> str | None:
        """Try to queue one waiting video. Returns an error message, if any."""
        item = self.subs.get_item(yt_video_id)
        if item is None:  # subscription was deleted while this check was running
            return None
        if _is_backing_off(item):
            return f"已連續失敗 {item['attempts']} 次，改為每 6 小時重試"
        url = watch_url(yt_video_id)
        keywords = list(sub.get("keywords") or [])
        existing = collect_matches(
            self.store.list_videos(), [LookupQuery(source_type="youtube", url=url)]
        )
        if existing:
            video = existing[0].video
            filename = (video.get("filename") or "").strip()
            if keywords and not title_matches(filename, keywords):
                if filename:
                    self.subs.note_meta({yt_video_id: filename})
                self.subs.set_item(
                    yt_video_id, state="filtered", attempts=item["attempts"]
                )
                return None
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

        probe_title = (probe.get("title") or "").strip()
        published = _published_from_probe(probe)
        if probe_title or published:
            self.subs.note_meta(
                {yt_video_id: probe_title} if probe_title else None,
                {yt_video_id: published} if published else None,
                overwrite=True,
            )
        title = probe_title or (item.get("title") or "")
        if keywords and not title_matches(title, keywords):
            self.subs.set_item(yt_video_id, state="filtered", attempts=item["attempts"])
            logger.info("Subscription %s filtered %s (keyword)", sub["title"], yt_video_id)
            return None

        if stream_not_ready(probe):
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
