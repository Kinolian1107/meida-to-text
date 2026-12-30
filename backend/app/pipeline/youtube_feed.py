"""Discover a YouTube channel's id and its most recent uploads."""

from __future__ import annotations

import logging
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime
from urllib.parse import quote, unquote, urlparse

import httpx

from app.config import Settings
from app.pipeline.youtube import ytdlp_base_opts

logger = logging.getLogger(__name__)

FEED_URL = "https://www.youtube.com/feeds/videos.xml"
FEED_TIMEOUT_SECONDS = 20
MAX_FEED_BYTES = 2 * 1024 * 1024
FALLBACK_ENTRIES_PER_TAB = 5
CHANNEL_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com"}
CHANNEL_ID_RE = re.compile(r"^UC[A-Za-z0-9_-]{22}$")
HANDLE_RE = re.compile(r"^@[\w.\-·]{1,100}$")
VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
NS = {"a": "http://www.w3.org/2005/Atom", "yt": "http://www.youtube.com/xml/schemas/2015"}


class InvalidChannelError(ValueError):
    pass


@dataclass(frozen=True)
class FeedEntry:
    video_id: str
    is_short: bool = False
    published: datetime | None = None
    title: str = ""


def normalize_channel_input(raw: str) -> str:
    """Turn a handle / channel id / channel URL into a canonical youtube.com URL.

    The result is rebuilt from validated parts, so yt-dlp is never pointed at a
    caller-chosen host or scheme.
    """
    text = (raw or "").strip()
    if CHANNEL_ID_RE.fullmatch(text):
        return f"https://www.youtube.com/channel/{text}"
    if text.startswith("@"):
        parts = [text]
    else:
        parsed = urlparse(text if "://" in text else f"https://{text}")
        host = (parsed.hostname or "").lower()
        if parsed.scheme not in {"http", "https"} or host not in CHANNEL_HOSTS:
            raise InvalidChannelError("請貼 YouTube 頻道網址或 @handle")
        parts = [unquote(p) for p in parsed.path.split("/") if p]
    if parts and HANDLE_RE.fullmatch(parts[0]):
        return f"https://www.youtube.com/{quote(parts[0], safe='@')}"
    if len(parts) >= 2:
        kind, name = parts[0], parts[1]
        if kind == "channel" and CHANNEL_ID_RE.fullmatch(name):
            return f"https://www.youtube.com/channel/{name}"
        if kind in {"c", "user"} and re.fullmatch(r"[\w.\-]{1,100}", name):
            return f"https://www.youtube.com/{kind}/{quote(name)}"
    raise InvalidChannelError("這不是頻道網址（需要 @handle 或 /channel/UC…）")


def resolve_channel(raw: str, settings: Settings) -> tuple[str, str]:
    """Return (channel_id, title). Blocking."""
    import yt_dlp

    url = normalize_channel_input(raw)
    opts = {
        **ytdlp_base_opts(settings),
        "noplaylist": False,
        "quiet": True,
        "extract_flat": True,
        "playlistend": 1,
    }
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=False) or {}
    channel_id = info.get("channel_id") or ""
    if not CHANNEL_ID_RE.fullmatch(channel_id):
        raise InvalidChannelError("解析不到這個頻道的 channel id")
    return channel_id, info.get("channel") or info.get("title") or channel_id


def parse_feed(xml_text: str) -> list[FeedEntry]:
    if "<!DOCTYPE" in xml_text or "<!ENTITY" in xml_text:
        raise ValueError("unexpected DTD in YouTube feed")
    entries: list[FeedEntry] = []
    for node in ET.fromstring(xml_text).findall("a:entry", NS):
        video_id = node.findtext("yt:videoId", default="", namespaces=NS)
        if not VIDEO_ID_RE.fullmatch(video_id):
            continue
        link = node.find("a:link[@rel='alternate']", NS)
        href = link.get("href", "") if link is not None else ""
        published_text = node.findtext("a:published", default="", namespaces=NS)
        title = (node.findtext("a:title", default="", namespaces=NS) or "").strip()
        entries.append(
            FeedEntry(
                video_id=video_id,
                is_short="/shorts/" in href,
                published=datetime.fromisoformat(published_text) if published_text else None,
                title=title,
            )
        )
    return entries


def _fetch_rss(channel_id: str) -> list[FeedEntry]:
    with httpx.stream(
        "GET", FEED_URL, params={"channel_id": channel_id}, timeout=FEED_TIMEOUT_SECONDS
    ) as res:
        res.raise_for_status()
        body = b""
        for chunk in res.iter_bytes():
            body += chunk
            if len(body) > MAX_FEED_BYTES:
                raise ValueError("YouTube feed exceeds size limit")
    return parse_feed(body.decode("utf-8"))


def _fetch_tabs(channel_id: str, settings: Settings) -> list[FeedEntry]:
    """yt-dlp fallback. Only /videos and /streams, so Shorts never appear."""
    import yt_dlp

    opts = {
        **ytdlp_base_opts(settings),
        "noplaylist": False,
        "quiet": True,
        "extract_flat": True,
        "playlistend": FALLBACK_ENTRIES_PER_TAB,
    }
    found: dict[str, FeedEntry] = {}
    errors: list[str] = []
    for tab in ("videos", "streams"):
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(
                    f"https://www.youtube.com/channel/{channel_id}/{tab}", download=False
                )
        except Exception as exc:  # a channel may simply not have this tab
            errors.append(f"{tab}: {exc}")
            continue
        for item in (info or {}).get("entries") or []:
            video_id = (item or {}).get("id") or ""
            if VIDEO_ID_RE.fullmatch(video_id):
                title = ((item or {}).get("title") or "").strip()
                found[video_id] = FeedEntry(video_id=video_id, title=title)
    if len(errors) == 2:
        raise RuntimeError("; ".join(errors))
    return list(found.values())


def fetch_entries(channel_id: str, settings: Settings) -> list[FeedEntry]:
    """Recent uploads. Blocking; RSS first, yt-dlp if RSS fails."""
    try:
        return _fetch_rss(channel_id)
    except Exception as exc:
        logger.warning("YouTube RSS failed for %s (%s); falling back to yt-dlp", channel_id, exc)
        return _fetch_tabs(channel_id, settings)
