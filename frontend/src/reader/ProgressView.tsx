import { useState } from "react";
import { api, VideoStatus } from "../api";
import { useLibrary } from "../layout/LibraryContext";

function waitingHint(stageLabel: string): string {
  if (stageLabel.startsWith("等直播轉檔"))
    return "直播剛結束，YouTube 還在轉完整檔。會自動再抓，長片有時要等約 2 小時。";
  if (stageLabel === "等音訊辨識開啟")
    return "音訊辨識目前是關的。在畫面上方的控制器打開後，這支會接著處理。";
  return "完成後會自動顯示摘要，可以先去看別支。";
}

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
          <p className="muted">
            {waitingHint(video.stage_label)}
          </p>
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
