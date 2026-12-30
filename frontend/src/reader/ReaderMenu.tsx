import { useEffect, useRef, useState } from "react";
import { api, DiffItem, VideoStatus } from "../api";
import Modal from "../components/Modal";
import { useLibrary } from "../layout/LibraryContext";
import { formatTimestamp } from "./SegmentList";
import { exportLang } from "./subtitlePrefs";

const DELETE_WARNING =
  "確定要永久刪除此項目？\n\n會硬刪除媒體檔、逐字稿、摘要與相關跨檔彙整，無法復原。";

export default function ReaderMenu({
  video,
  onChanged,
  onDeleted,
}: {
  video: VideoStatus;
  onChanged: () => Promise<void>;
  onDeleted: () => void;
}) {
  const { refresh, notify, notifyError } = useLibrary();
  const ref = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [diffs, setDiffs] = useState<DiffItem[] | null>(null);
  const { id } = video;
  const isReady = video.status === "ready";

  useEffect(() => {
    if (!open) return;
    const close = (e: Event) => {
      if (e instanceof KeyboardEvent ? e.key === "Escape" : !ref.current?.contains(e.target as Node))
        setOpen(false);
    };
    window.addEventListener("pointerdown", close);
    window.addEventListener("keydown", close);
    return () => {
      window.removeEventListener("pointerdown", close);
      window.removeEventListener("keydown", close);
    };
  }, [open]);

  async function run(action: () => Promise<unknown>, message?: string) {
    setOpen(false);
    setBusy(true);
    try {
      await action();
      await onChanged();
      refresh();
      if (message) notify(message);
    } catch (e) {
      notifyError(e);
    } finally {
      setBusy(false);
    }
  }

  async function showDiff() {
    setOpen(false);
    try {
      setDiffs((await api.diff(id)).items);
    } catch (e) {
      notifyError(e);
    }
  }

  async function onDelete() {
    setOpen(false);
    if (!confirm(DELETE_WARNING)) return;
    setBusy(true);
    try {
      await api.deleteVideo(id);
      onDeleted();
    } catch (e) {
      notifyError(e);
      setBusy(false);
    }
  }

  return (
    <div className="menu" ref={ref}>
      <button
        type="button"
        className="secondary"
        aria-expanded={open}
        disabled={busy}
        onClick={() => setOpen((v) => !v)}
      >
        {busy ? "處理中…" : "更多"}
      </button>
      {open && (
        <div className="menu-items">
          {isReady && (
            <div onClick={() => setOpen(false)}>
              <a href={api.exportUrl(id, "md")}>匯出 Markdown</a>
              <a href={api.exportUrl(id, "docx")}>匯出 Word</a>
              <a href={api.exportUrl(id, "pdf")}>匯出 PDF</a>
              <a
                href={api.subtitlesSrtUrl(id, exportLang(video.media_type))}
                download={`${id}.srt`}
              >
                匯出字幕 SRT
              </a>
            </div>
          )}
          {video.has_media && (
            <a href={api.mediaUrl(id)} download onClick={() => setOpen(false)}>
              下載來源檔
            </a>
          )}
          {isReady && (
            <>
              <hr />
              <button type="button" onClick={showDiff}>
                看校稿前後差異
              </button>
              <button
                type="button"
                onClick={() => run(() => api.regenerateVideoTags(id), "已重新產生標籤")}
              >
                重新產生標籤
              </button>
              <button type="button" onClick={() => run(() => api.rebuildTimeline(id))}>
                重新校稿與合併
              </button>
            </>
          )}
          {isReady && video.caption_source === "auto" && (
            <button
              type="button"
              onClick={() => {
                if (confirm("將丟棄 YouTube 字幕，改以本地 WhisperX 重新轉錄？")) {
                  void run(() => api.retranscribe(id));
                }
              }}
            >
              改用本地 WhisperX 轉錄
            </button>
          )}
          <hr />
          <button type="button" className="danger-item" onClick={onDelete}>
            刪除
          </button>
        </div>
      )}
      {diffs && (
        <Modal label="校稿前後差異" onClose={() => setDiffs(null)}>
          <h2>校稿前後差異（{diffs.length}）</h2>
          {diffs.length === 0 && <p className="muted">校稿沒有改動任何段落</p>}
          {diffs.map((d, i) => (
            <div key={i} className="segment">
              <div className="seg-meta">
                {formatTimestamp(d.start)} · {d.type}
              </div>
              <div className="muted">前：{d.before || "（空）"}</div>
              <div>後：{d.after || "（空）"}</div>
            </div>
          ))}
          <button type="button" className="secondary" onClick={() => setDiffs(null)}>
            關閉
          </button>
        </Modal>
      )}
    </div>
  );
}
