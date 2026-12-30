import { FormEvent, useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { api, CrossAnalysisItem, CrossPoint, messageOf, VideoListItem } from "../api";
import CategorySelect from "../components/CategorySelect";
import { formatDateTime } from "../format";
import { viewHref } from "../layout/view";

const PAGE_SIZE = 100;

async function loadSummarized(): Promise<VideoListItem[]> {
  const first = await api.listVideos({ status: "ready", page_size: PAGE_SIZE });
  const pages = Math.ceil(first.total / PAGE_SIZE);
  const rest = await Promise.all(
    Array.from({ length: Math.max(0, pages - 1) }, (_, i) =>
      api.listVideos({ status: "ready", page_size: PAGE_SIZE, page: i + 2 }),
    ),
  );
  return [first, ...rest].flatMap((r) => r.items).filter((v) => v.summary_id);
}

function Points({ title, points }: { title: string; points: CrossPoint[] }) {
  return (
    <>
      <h3>{title}</h3>
      <ul>
        {points.map((p, i) => (
          <li key={i}>
            {p.text}
            {p.sources?.length > 0 && <span className="muted"> — {p.sources.join("、")}</span>}
          </li>
        ))}
        {points.length === 0 && <li className="muted">沒有</li>}
      </ul>
    </>
  );
}

export default function CrossPage() {
  const [videos, setVideos] = useState<VideoListItem[] | null>(null);
  const [selected, setSelected] = useState<string[]>([]);
  const [category, setCategory] = useState("");
  const [query, setQuery] = useState("");
  const [prompt, setPrompt] = useState("找出共同重點與衝突");
  const [history, setHistory] = useState<CrossAnalysisItem[]>([]);
  const [current, setCurrent] = useState<CrossAnalysisItem | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    loadSummarized()
      .then(setVideos)
      .catch((e) => setError(messageOf(e)));
    api
      .listCross()
      .then(setHistory)
      .catch((e) => setError(messageOf(e)));
  }, []);

  // Anything already ticked stays visible, whatever the filter says.
  const shown = useMemo(() => {
    const needle = query.trim().toLowerCase();
    return (videos ?? []).filter(
      (v) =>
        selected.includes(v.summary_id!) ||
        ((!category || v.category === category) &&
          `${v.filename} ${v.channel_name ?? ""}`.toLowerCase().includes(needle)),
    );
  }, [videos, selected, category, query]);

  function toggle(summaryId: string) {
    setSelected((prev) =>
      prev.includes(summaryId) ? prev.filter((s) => s !== summaryId) : [...prev, summaryId],
    );
  }

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      setCurrent(await api.createCross(selected, prompt));
      setHistory(await api.listCross());
    } catch (err) {
      setError(messageOf(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="page">
      <h1>跨檔彙整</h1>
      <p className="muted">勾選 2 支以上，比較共同重點與衝突。</p>
      {error && <p className="error">{error}</p>}

      <form className="panel" onSubmit={onSubmit}>
        <div className="row">
          <input
            type="search"
            aria-label="搜尋標題或頻道"
            placeholder="搜尋標題或頻道"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
          <CategorySelect value={category} emptyLabel="全部分類" onChange={setCategory} />
        </div>
        <ul className="list cross-list">
          {shown.map((video) => (
            <li key={video.id}>
              <label className="inline-check">
                <input
                  type="checkbox"
                  checked={selected.includes(video.summary_id!)}
                  onChange={() => toggle(video.summary_id!)}
                />
                <span className="item-info">
                  <span className="item-title">{video.filename}</span>
                  <span className="muted item-excerpt">{video.excerpt}</span>
                </span>
              </label>
              <Link to={viewHref({ videoId: video.id })}>看摘要</Link>
            </li>
          ))}
          {videos && shown.length === 0 && <li className="muted">沒有符合的項目</li>}
          {!videos && !error && <li className="muted">讀取中…</li>}
        </ul>
        <label>
          想比較什麼
          <textarea value={prompt} onChange={(e) => setPrompt(e.target.value)} />
        </label>
        <button type="submit" disabled={busy || selected.length < 2}>
          {busy ? "分析中…" : `開始彙整（已選 ${selected.length}）`}
        </button>
      </form>

      {current && (
        <div className="panel">
          <h2>結果</h2>
          <Points title="共同重點" points={current.result.common_points} />
          <Points title="衝突與差異" points={current.result.conflicts} />
        </div>
      )}

      {history.length > 0 && (
        <div className="panel">
          <h2>歷史紀錄</h2>
          <ul className="list">
            {history.map((h) => (
              <li key={h.id}>
                <button type="button" className="plain-link" onClick={() => setCurrent(h)}>
                  {formatDateTime(h.created_at)} · {h.source_summary_ids.length} 份摘要
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </main>
  );
}
