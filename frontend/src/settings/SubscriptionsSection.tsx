import { FormEvent, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, messageOf, Subscription } from "../api";
import CategorySelect from "../components/CategorySelect";
import KeywordEditor, { parseKeywords } from "../components/KeywordEditor";
import { formatDateTime } from "../format";
import { useLibrary } from "../layout/LibraryContext";
import { viewHref } from "../layout/view";

const AUTO_LABEL = "每支自動分類";

export default function SubscriptionsSection() {
  const { controls, version, refresh, notify, notifyError } = useLibrary();
  const [items, setItems] = useState<Subscription[] | null>(null);
  const [url, setUrl] = useState("");
  const [category, setCategory] = useState("");
  const [backfill, setBackfill] = useState(true);
  const [keywords, setKeywords] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    api
      .listSubscriptions()
      .then((next) => {
        if (!cancelled) setItems(next);
      })
      .catch((e) => {
        if (!cancelled) setError(messageOf(e));
      });
    return () => {
      cancelled = true;
    };
  }, [version]);

  async function run(action: () => Promise<unknown>, message?: string) {
    setBusy(true);
    setError(null);
    try {
      await action();
      if (message) notify(message);
    } catch (e) {
      setError(messageOf(e));
    } finally {
      setBusy(false);
      refresh();
    }
  }

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    void run(async () => {
      await api.createSubscription(url.trim(), category, backfill, parseKeywords(keywords));
      setUrl("");
      setKeywords("");
      if (backfill) api.checkSubscriptions().catch(notifyError);
    }, "已訂閱");
  }

  function onDelete(sub: Subscription) {
    if (!confirm(`取消訂閱「${sub.title}」？已轉好的影片與摘要會保留。`)) return;
    void run(() => api.deleteSubscription(sub.id));
  }

  return (
    <div>
      <h2>訂閱頻道</h2>
      <p className="muted">
        每 15 分鐘檢查一次，跳過 Shorts，直播等轉檔完成後才處理。多人的頻道可填關鍵字（例如人名），標題含其中一個才會自動處理；留白表示全部。只影響之後的新片。
      </p>
      {controls && !controls.schedule_enabled && (
        <p className="error">訂閱排程目前是關的，不會自動檢查。可在畫面上方的控制器打開。</p>
      )}
      {error && <p className="error">{error}</p>}
      <ul className="list panel">
        {items?.map((sub) => (
          <li key={sub.id}>
            <div className="item-info">
              <Link to={viewHref({ channel: sub.channel_id })} className="item-title">
                {sub.title}
              </Link>
              <KeywordEditor
                keywords={sub.keywords ?? []}
                disabled={busy}
                label={`${sub.title} 的關鍵字`}
                onSave={async (next) => {
                  const message = next.length
                    ? `之後只處理標題含「${next.join("、")}」的新片`
                    : "已改回處理這個頻道的全部新片";
                  await run(async () => {
                    await api.updateSubscription(sub.id, { keywords: next });
                    api.checkSubscriptions().catch(notifyError);
                  }, message);
                }}
              />
              <div className="muted">
                {sub.enabled ? "" : "已停用 · "}
                {formatDateTime(sub.last_checked_at) ?? "尚未檢查"}
              </div>
              {sub.last_error && <div className="error">{sub.last_error}</div>}
            </div>
            <div className="list-actions">
              <CategorySelect
                value={sub.category}
                emptyLabel={AUTO_LABEL}
                label={`${sub.title} 的分類`}
                disabled={busy}
                onChange={(next) =>
                  run(() => api.updateSubscription(sub.id, { category: next }))
                }
              />
              <button
                type="button"
                className="plain-link"
                disabled={busy}
                onClick={() => run(() => api.updateSubscription(sub.id, { enabled: !sub.enabled }))}
              >
                {sub.enabled ? "停用" : "啟用"}
              </button>
              <button
                type="button"
                className="danger-link"
                disabled={busy}
                onClick={() => onDelete(sub)}
              >
                取消訂閱
              </button>
            </div>
          </li>
        ))}
        {items?.length === 0 && <li className="muted">尚未訂閱任何頻道</li>}
      </ul>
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
            <CategorySelect value={category} emptyLabel={AUTO_LABEL} onChange={setCategory} />
          </label>
          <label>
            只收標題含（可空白）
            <input
              value={keywords}
              onChange={(e) => setKeywords(e.target.value)}
              placeholder="空白＝全部。例：陳嘉偉、徐紹軒"
            />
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
            disabled={busy || !items?.length}
            onClick={() => run(api.checkSubscriptions, "已開始檢查")}
          >
            立即檢查全部
          </button>
        </div>
      </form>
    </div>
  );
}
