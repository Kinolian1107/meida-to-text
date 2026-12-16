import { FormEvent, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, Subscription } from "../api";

const DEFAULT_CATEGORY = "財經";
const REFRESH_MS = 10_000;

function formatTime(iso: string | null): string {
  if (!iso) return "尚未檢查";
  return new Date(iso).toLocaleString("zh-TW", { hour12: false });
}

export default function SubscriptionsPage() {
  const [items, setItems] = useState<Subscription[]>([]);
  const [url, setUrl] = useState("");
  const [category, setCategory] = useState(DEFAULT_CATEGORY);
  const [backfill, setBackfill] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  async function refresh() {
    setItems(await api.listSubscriptions());
  }

  useEffect(() => {
    refresh().catch((e) => setError(String(e)));
    const timer = setInterval(() => {
      refresh().catch((e) => setError(String(e)));
    }, REFRESH_MS);
    return () => clearInterval(timer);
  }, []);

  async function run(action: () => Promise<unknown>, message?: string) {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await action();
      await refresh();
      if (message) setNotice(message);
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    run(async () => {
      await api.createSubscription(url.trim(), category.trim(), backfill);
      setUrl("");
      if (backfill) await api.checkSubscriptions();
    }, "已訂閱");
  }

  function onDelete(sub: Subscription) {
    if (!confirm(`取消訂閱「${sub.title}」？已轉好的影片與摘要會保留。`)) return;
    run(() => api.deleteSubscription(sub.id));
  }

  return (
    <div>
      <h1>訂閱頻道</h1>
      <p className="muted">
        每 15 分鐘檢查一次，跳過 Shorts，直播等轉檔完成後才處理。結果在{" "}
        <Link to="/daily">每日更新</Link>。
      </p>
      <form className="panel" onSubmit={onSubmit}>
        <div className="row">
          <label>
            頻道網址或 @handle
            <input
              value={url}
              onChange={(e) => setUrl(e.target.value)}
              placeholder="https://www.youtube.com/@..."
              required
            />
          </label>
          <label>
            分類
            <input value={category} onChange={(e) => setCategory(e.target.value)} required />
          </label>
        </div>
        <label className="inline-check">
          <input
            type="checkbox"
            checked={backfill}
            onChange={(e) => setBackfill(e.target.checked)}
          />
          馬上處理這個頻道最新的 1 支影片
        </label>
        <div className="row">
          <button type="submit" disabled={busy}>
            {busy ? "處理中…" : "訂閱"}
          </button>
          <button
            type="button"
            className="secondary"
            disabled={busy || items.length === 0}
            onClick={() => run(api.checkSubscriptions, "已開始檢查")}
          >
            立即檢查
          </button>
        </div>
        {notice && <p className="muted">{notice}</p>}
        {error && <p className="error">{error}</p>}
      </form>
      <ul className="list panel">
        {items.map((sub) => (
          <li key={sub.id}>
            <div className="item-info">
              <div className="item-title">{sub.title}</div>
              <div className="muted">
                {sub.category} · {sub.enabled ? "啟用中" : "已停用"} ·{" "}
                {formatTime(sub.last_checked_at)}
              </div>
              {sub.last_error && <div className="error">{sub.last_error}</div>}
            </div>
            <div className="list-actions">
              <a
                href={`https://www.youtube.com/channel/${sub.channel_id}`}
                target="_blank"
                rel="noreferrer"
              >
                頻道 ↗
              </a>
              <button
                type="button"
                className="plain-link"
                disabled={busy}
                onClick={() => {
                  const next = prompt("新的分類名稱", sub.category)?.trim();
                  if (next && next !== sub.category) {
                    run(() => api.updateSubscription(sub.id, { category: next }));
                  }
                }}
              >
                改分類
              </button>
              <button
                type="button"
                className="plain-link"
                disabled={busy}
                onClick={() => run(() => api.updateSubscription(sub.id, { enabled: !sub.enabled }))}
              >
                {sub.enabled ? "停用" : "啟用"}
              </button>
              <button type="button" className="danger-link" disabled={busy} onClick={() => onDelete(sub)}>
                取消訂閱
              </button>
            </div>
          </li>
        ))}
        {items.length === 0 && <li className="muted">尚未訂閱任何頻道</li>}
      </ul>
    </div>
  );
}
