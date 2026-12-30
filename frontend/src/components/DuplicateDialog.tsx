import { ExistingMatch } from "../api";
import { formatDateTime } from "../format";
import Modal from "./Modal";

const STATUS_LABELS: Record<string, string> = {
  pending: "排隊中",
  fetching_source: "抓取來源",
  extracting: "擷取中",
  transcribing: "轉錄中",
  describing: "畫格描述",
  merging: "合併中",
  ready: "已完成",
  failed: "失敗",
};

const REASON_LABELS: Record<ExistingMatch["match_reason"], string> = {
  youtube_id: "相同 YouTube 影片",
  drive_id: "相同 Google Drive 檔案",
  url: "相同網址",
  filename: "相同檔名",
};

function describe(match: ExistingMatch): string {
  const sameFile = match.match_reason === "filename" && match.size_matched;
  const added = formatDateTime(match.upload_time);
  return [
    sameFile ? "相同檔名與大小" : REASON_LABELS[match.match_reason],
    added && `加入於 ${added}`,
    STATUS_LABELS[match.status] ?? match.status,
  ]
    .filter(Boolean)
    .join(" · ");
}

/** Only lists what is already in the library; new items were queued already. */
export default function DuplicateDialog({
  matches,
  onJump,
  onAddAgain,
  onCancel,
}: {
  matches: ExistingMatch[];
  onJump: (match: ExistingMatch) => void;
  onAddAgain: () => void;
  onCancel: () => void;
}) {
  return (
    <Modal label="已經在項目庫裡" onClose={onCancel}>
      <h2>這些已經在項目庫裡</h2>
      <ul className="list">
        {matches.map((m) => (
          <li key={`${m.item_index}-${m.id}`}>
            <div className="item-info">
              <div className="item-title">{m.filename || "未命名"}</div>
              <div className="muted">{describe(m)}</div>
            </div>
            <button type="button" onClick={() => onJump(m)}>
              打開
            </button>
          </li>
        ))}
      </ul>
      <div className="row dialog-actions">
        <button type="button" className="secondary" onClick={onCancel}>
          不用加入
        </button>
        <button type="button" className="secondary" onClick={onAddAgain}>
          再處理一次
        </button>
      </div>
    </Modal>
  );
}
