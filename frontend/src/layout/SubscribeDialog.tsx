import { FormEvent, useState } from "react";
import { api, messageOf } from "../api";
import CategorySelect from "../components/CategorySelect";
import { parseKeywords } from "../components/KeywordEditor";
import Modal from "../components/Modal";
import { useLibrary } from "./LibraryContext";

export default function SubscribeDialog({
  channel,
  initialCategory,
  onClose,
}: {
  channel: string;
  initialCategory: string;
  onClose: () => void;
}) {
  const { refresh, notify, notifyError } = useLibrary();
  const [category, setCategory] = useState(initialCategory);
  const [backfill, setBackfill] = useState(false);
  const [keywords, setKeywords] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const words = parseKeywords(keywords);
      const sub = await api.createSubscription(channel, category, backfill, words);
      notify(
        words.length
          ? `已訂閱「${sub.title}」，之後只處理標題含「${words.join("、")}」的新片`
          : `已訂閱「${sub.title}」`,
      );
      refresh();
      onClose();
      // Already subscribed by now, so a failed check is only worth a notice.
      if (backfill) api.checkSubscriptions().catch(notifyError);
    } catch (err) {
      setError(messageOf(err));
      setBusy(false);
    }
  }

  return (
    <Modal label="訂閱頻道" onClose={onClose}>
      <form onSubmit={onSubmit}>
        <h2>這是頻道網址，要訂閱嗎？</h2>
        <p className="break-anywhere">{channel}</p>
        <p className="muted">之後有新影片就會自動轉逐字稿與摘要。多人的頻道可只收標題含特定字的影片。</p>
        <label>
          分類
          <CategorySelect value={category} emptyLabel="每支自動分類" onChange={setCategory} />
        </label>
        <label>
          只收標題含（可空白）
          <input
            value={keywords}
            onChange={(e) => setKeywords(e.target.value)}
            placeholder="空白＝全部。例：陳嘉偉"
          />
        </label>
        <label className="inline-check">
          <input
            type="checkbox"
            checked={backfill}
            onChange={(e) => setBackfill(e.target.checked)}
          />
          馬上處理最新的 1 支影片
        </label>
        {error && <p className="error">{error}</p>}
        <div className="row">
          <button type="submit" disabled={busy}>
            {busy ? "訂閱中…" : "訂閱"}
          </button>
          <button type="button" className="secondary" onClick={onClose}>
            取消
          </button>
        </div>
      </form>
    </Modal>
  );
}
