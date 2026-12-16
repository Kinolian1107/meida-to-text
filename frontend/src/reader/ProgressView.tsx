import { useState } from "react";
import { api, VideoStatus } from "../api";
import { useLibrary } from "../layout/LibraryContext";

export default function ProgressView({
  video,
  onChanged,
}: {
  video: VideoStatus;
  onChanged: () => Promise<void>;
}) {
  const { refresh, notifyError } = useLibrary();
  const [busy, setBusy] = useState(false);
  const isFailed = video.status === "failed";

  async function onResume() {
    setBusy(true);
    try {
      await api.resume(video.id);
      await onChanged();
      refresh();
    } catch (e) {
      notifyError(e);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="panel">
      <p>{isFailed ? "處理失敗" : `${video.stage_label} ${video.progress}%`}</p>
      {!isFailed && (
        <>
          <div className="progress-bar">
            <span style={{ width: `${video.progress}%` }} />
          </div>
          <p className="muted">完成後會自動顯示摘要，可以先去看別支。</p>
        </>
      )}
      {video.error_code && (
        <p className="error break-anywhere">
          {video.error_code}：{video.error_message}
        </p>
      )}
      {isFailed && (
        <button type="button" disabled={busy} onClick={onResume}>
          {busy ? "重試中…" : "重試"}
        </button>
      )}
    </div>
  );
}
