import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import ReactMarkdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";
import { api, DigestItem, DigestResponse } from "../api";

const DEFAULT_CATEGORY = "財經";
const DAY_OPTIONS = [1, 7, 30];
const REFRESH_MS = 30_000;
const FRAME_SRC_RE = /^\/api\/videos\/[\w-]+\/frames\/[\w.-]+$/;

// Summaries are generated unattended from third-party content, so only our own
// frame images may load; a remote image URL would fire a request on page open.
const markdownComponents: Components = {
  img: ({ src, alt }) =>
    typeof src === "string" && FRAME_SRC_RE.test(src) ? <img src={src} alt={alt ?? ""} /> : null,
};

function groupByDate(items: DigestItem[]): [string, DigestItem[]][] {
  const dates = Array.from(new Set(items.map((i) => i.date))).sort().reverse();
  return dates.map((date) => [date, items.filter((i) => i.date === date)]);
}

function DigestCard({ item }: { item: DigestItem }) {
  return (
    <details className="panel digest-item" open={item.status === "ready"}>
      <summary>
        <span className="item-title">{item.title}</span>
        {item.channel && <span className="muted"> · {item.channel}</span>}
        {item.status !== "ready" && (
          <span className={item.status === "failed" ? "error" : "muted"}>
            {" "}
            · {item.status === "failed" ? `失敗 ${item.error_code ?? ""}` : "處理中"}
          </span>
        )}
      </summary>
      <p className="muted digest-links">
        {item.status === "ready" ? (
          <>
            <Link to={`/timeline/${item.id}`}>逐字稿</Link>
            {" · "}
            <Link to={`/summary/${item.id}`}>摘要頁</Link>
          </>
        ) : (
          <Link to={`/progress/${item.id}`}>進度</Link>
        )}
        {item.source_url && (
          <>
            {" · "}
            <a href={item.source_url} target="_blank" rel="noreferrer">
              YouTube 原片 ↗
            </a>
          </>
        )}
      </p>
      {item.summary && (
        <div className="summary-body markdown-body">
          <ReactMarkdown remarkPlugins={[remarkGfm]} components={markdownComponents}>{item.summary}</ReactMarkdown>
        </div>
      )}
    </details>
  );
}

export default function DailyPage() {
  const [category, setCategory] = useState(DEFAULT_CATEGORY);
  const [days, setDays] = useState(7);
  const [data, setData] = useState<DigestResponse | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    const load = () =>
      api
        .digest(category, days)
        .then((res) => {
          if (cancelled) return;
          setData(res);
          setError(null);
        })
        .catch((e) => {
          if (!cancelled) setError(String(e));
        });
    load();
    const timer = setInterval(load, REFRESH_MS);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, [category, days]);

  const categories = Array.from(new Set([DEFAULT_CATEGORY, ...(data?.categories ?? [])]));
  const groups = groupByDate(data?.items ?? []);

  return (
    <div>
      <h1>每日更新</h1>
      <p className="muted">
        訂閱頻道的新影片會自動轉逐字稿與摘要。<Link to="/subscriptions">管理訂閱</Link>
      </p>
      <div className="tabs">
        {categories.map((c) => (
          <button
            key={c}
            type="button"
            className={c === category ? "active" : "secondary"}
            onClick={() => setCategory(c)}
          >
            {c}
          </button>
        ))}
        <select
          aria-label="顯示範圍"
          value={days}
          onChange={(e) => setDays(Number(e.target.value))}
        >
          {DAY_OPTIONS.map((d) => (
            <option key={d} value={d}>
              {d === 1 ? "最近 24 小時" : `最近 ${d} 天`}
            </option>
          ))}
        </select>
      </div>
      {error && <p className="error">{error}</p>}
      {data && groups.length === 0 && <p className="muted">這段期間沒有新影片</p>}
      {groups.map(([date, items]) => (
        <section key={date}>
          <h2>{date}</h2>
          {items.map((item) => (
            <DigestCard key={item.id} item={item} />
          ))}
        </section>
      ))}
    </div>
  );
}
