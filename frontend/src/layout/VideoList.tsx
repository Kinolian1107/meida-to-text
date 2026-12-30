import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api, messageOf, VideoListItem, VideoListResponse } from "../api";
import Pagination from "../components/Pagination";
import TagFilter from "../components/TagFilter";
import { dayLabel, formatDuration, formatTime } from "../format";
import { useLibrary } from "./LibraryContext";
import { categoryFilter, ListKind, useView, View, viewHref } from "./view";

const PAGE_SIZE = 50;
const SEARCH_DEBOUNCE_MS = 300;

const LIST_TITLES: Record<ListKind, string> = {
  all: "全部",
  today: "今日更新",
  active: "處理中",
  failed: "失敗",
};
const EMPTY_MESSAGES: Record<ListKind, string> = {
  all: "這裡還沒有項目",
  today: "今天還沒有新項目",
  active: "沒有正在處理的項目",
  failed: "沒有失敗的項目",
};

type SearchMode = "keyword" | "semantic";

function isTyping(target: EventTarget | null): boolean {
  return (
    target instanceof HTMLElement &&
    (target.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName))
  );
}

function ItemStatus({ video }: { video: VideoListItem }) {
  if (video.status === "ready") return null;
  if (video.status === "failed") {
    return <div className="error item-status">失敗 {video.error_code}</div>;
  }
  return (
    <div className="item-status">
      <span className="muted">
        {video.stage_label} {video.progress}%
      </span>
      <div className="progress-bar">
        <span style={{ width: `${video.progress}%` }} />
      </div>
    </div>
  );
}

function ListItem({ video, view }: { video: VideoListItem; view: View }) {
  const details = [
    video.channel_name,
    formatTime(video.upload_time),
    formatDuration(video.duration_sec),
  ].filter(Boolean);
  return (
    <Link
      to={viewHref({ ...view, videoId: video.id })}
      className="video-item"
      data-video={video.id}
      aria-current={view.videoId === video.id ? "true" : undefined}
    >
      <div className="item-title">{video.filename}</div>
      <div className="muted item-details">{details.join(" · ")}</div>
      <ItemStatus video={video} />
      {video.excerpt && <div className="item-excerpt">{video.excerpt}</div>}
    </Link>
  );
}

export default function VideoList() {
  const { version, nav } = useLibrary();
  const view = useView();
  const navigate = useNavigate();
  const searchRef = useRef<HTMLInputElement>(null);
  const listRef = useRef<HTMLDivElement>(null);
  const [query, setQuery] = useState("");
  const [search, setSearch] = useState("");
  const [searchMode, setSearchMode] = useState<SearchMode>("keyword");
  const [tagIds, setTagIds] = useState<string[]>([]);
  const [showTags, setShowTags] = useState(false);
  // The page belongs to one filter; changing any filter starts over at page 1.
  const filterKey = JSON.stringify([
    view.list, view.category, view.channel, search, searchMode, tagIds,
  ]);
  const [paging, setPaging] = useState({ key: filterKey, page: 1 });
  const page = paging.key === filterKey ? paging.page : 1;
  const [result, setResult] = useState<{ key: string; data: VideoListResponse } | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const timer = window.setTimeout(() => setSearch(query.trim()), SEARCH_DEBOUNCE_MS);
    return () => window.clearTimeout(timer);
  }, [query]);

  useEffect(() => {
    let cancelled = false;
    api
      .listVideos({
        ...categoryFilter(view.category),
        channel: view.channel ?? undefined,
        today: view.list === "today",
        active: view.list === "active",
        status: view.list === "failed" ? "failed" : undefined,
        q: search || undefined,
        search_mode: searchMode,
        tagIds,
        page,
        page_size: PAGE_SIZE,
      })
      .then((data) => {
        if (cancelled) return;
        setResult({ key: filterKey, data });
        setError(null);
      })
      .catch((e) => {
        if (!cancelled) setError(messageOf(e));
      });
    return () => {
      cancelled = true;
    };
    // filterKey stands for every filter value used above.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [filterKey, page, version]);

  // Braces matter: newer browsers return a Promise from scrollTo, and React
  // would then call it as this effect's cleanup and crash the page.
  useEffect(() => {
    listRef.current?.scrollTo(0, 0);
  }, [filterKey, page]);

  const data = result?.key === filterKey ? result.data : null;
  const items = data?.items ?? [];
  // Semantic search is ordered by relevance, so day headings would be noise.
  const groupByDay = !(search && searchMode === "semantic");
  const groups = useMemo(() => {
    const built: { label: string; videos: VideoListItem[] }[] = [];
    for (const video of items) {
      const label = groupByDay ? dayLabel(video.upload_time) : "最相關";
      const last = built[built.length - 1];
      if (last?.label === label) last.videos.push(video);
      else built.push({ label, videos: [video] });
    }
    return built;
  }, [items, groupByDay]);

  const keyHandler = useRef<(e: KeyboardEvent) => void>(() => undefined);
  keyHandler.current = (e) => {
    if (e.ctrlKey || e.metaKey || e.altKey || isTyping(e.target)) return;
    if (document.querySelector(".modal-overlay")) return;
    if (e.key === "/") {
      e.preventDefault();
      searchRef.current?.focus();
      return;
    }
    if (e.key !== "j" && e.key !== "k") return;
    const current = items.findIndex((v) => v.id === view.videoId);
    const next = items[current === -1 ? 0 : current + (e.key === "j" ? 1 : -1)];
    if (!next) return;
    navigate(viewHref({ ...view, videoId: next.id }), { replace: current !== -1 });
    listRef.current
      ?.querySelector(`[data-video="${CSS.escape(next.id)}"]`)
      ?.scrollIntoView({ block: "nearest" });
  };
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => keyHandler.current(e);
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const channelName =
    view.channel && (nav?.channels.find((c) => c.key === view.channel)?.name ?? view.channel);
  const title = channelName || view.category || LIST_TITLES[view.list];

  return (
    <section className="video-list" aria-label={title}>
      <div className="list-head">
        <h1>
          {title} {data && <span className="muted">{data.total}</span>}
        </h1>
        <div className="list-search">
          <input
            ref={searchRef}
            type="search"
            aria-label="搜尋"
            placeholder={searchMode === "semantic" ? "描述想找的內容…" : "搜尋標題、頻道或摘要"}
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Escape") e.currentTarget.blur();
            }}
          />
          <select
            aria-label="搜尋方式"
            value={searchMode}
            onChange={(e) => setSearchMode(e.target.value as SearchMode)}
          >
            <option value="keyword">關鍵字</option>
            <option value="semantic">語意</option>
          </select>
          <button
            type="button"
            className="secondary"
            aria-expanded={showTags}
            onClick={() => setShowTags((open) => !open)}
          >
            標籤{tagIds.length > 0 ? ` ${tagIds.length}` : ""}
          </button>
        </div>
        {showTags && <TagFilter selected={tagIds} onChange={setTagIds} />}
        {error && <p className="error">{error}</p>}
      </div>
      <div className="list-scroll" ref={listRef}>
        {groups.map((group, i) => (
          <div key={`${group.label}-${i}`}>
            <h2 className="day-heading">{group.label}</h2>
            {group.videos.map((video) => (
              <ListItem key={video.id} video={video} view={view} />
            ))}
          </div>
        ))}
        {!data && !error && <p className="muted list-empty">讀取中…</p>}
        {data && items.length === 0 && (
          <p className="muted list-empty">
            {search || tagIds.length > 0 ? "找不到符合的項目" : EMPTY_MESSAGES[view.list]}
          </p>
        )}
        <Pagination
          page={page}
          pageSize={PAGE_SIZE}
          total={data?.total ?? 0}
          onChange={(next) => setPaging({ key: filterKey, page: next })}
        />
      </div>
    </section>
  );
}
