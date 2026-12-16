import { useState } from "react";
import { api, TimelineSegment } from "../api";

export function formatTimestamp(t: number): string {
  const m = Math.floor(t / 60);
  const s = (t % 60).toFixed(1);
  return `${m}:${s.padStart(4, "0")}`;
}

export default function SegmentList({
  videoId,
  segments,
  onSeek,
  onSave,
}: {
  videoId: string;
  segments: TimelineSegment[];
  onSeek: (seconds: number) => void;
  /** Resolves to false when saving failed, which keeps the editor open. */
  onSave: (segment: TimelineSegment, text: string) => Promise<boolean>;
}) {
  const [editing, setEditing] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);

  function edit(segment: TimelineSegment) {
    setEditing(segment.id);
    setDraft(segment.text);
  }

  async function save(segment: TimelineSegment) {
    setBusy(true);
    if (await onSave(segment, draft)) setEditing(null);
    setBusy(false);
  }

  return (
    <>
      {segments.map((seg) => (
        <div key={seg.id} className={`segment ${seg.type}`}>
          <div className="seg-meta">
            <button type="button" className="secondary" onClick={() => onSeek(seg.start)}>
              {seg.type === "speech"
                ? `${formatTimestamp(seg.start)} – ${formatTimestamp(seg.end)}`
                : formatTimestamp(seg.start)}
            </button>
            {seg.type === "frame" && <span>畫面</span>}
            {seg.speaker && <span>{seg.speaker}</span>}
            {seg.edited && <span>已編輯</span>}
            {editing !== seg.id && (
              <button type="button" className="plain-link seg-edit" onClick={() => edit(seg)}>
                編輯
              </button>
            )}
          </div>
          {editing === seg.id ? (
            <div className="segment-edit">
              <textarea
                autoFocus
                aria-label="段落文字"
                value={draft}
                onChange={(e) => setDraft(e.target.value)}
                rows={Math.max(5, Math.ceil(draft.length / 48))}
              />
              <div className="row">
                <button type="button" disabled={busy} onClick={() => save(seg)}>
                  儲存
                </button>
                <button type="button" className="secondary" onClick={() => setEditing(null)}>
                  取消
                </button>
              </div>
            </div>
          ) : (
            <>
              <div className="segment-text" onDoubleClick={() => edit(seg)}>
                {seg.text}
              </div>
              {seg.text_zh && <div className="segment-text zh">{seg.text_zh}</div>}
            </>
          )}
          {seg.type === "frame" && seg.frame_path && (
            <img
              className="frame-thumb"
              loading="lazy"
              src={api.frameUrl(videoId, seg.frame_path)}
              alt={seg.text.slice(0, 40)}
              onClick={() => onSeek(seg.start)}
            />
          )}
        </div>
      ))}
    </>
  );
}
