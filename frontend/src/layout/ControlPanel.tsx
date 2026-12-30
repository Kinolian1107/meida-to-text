import { ReactNode, useEffect, useRef, useState } from "react";
import type { Controls, ControlsPatch } from "../api";
import { useLibrary } from "./LibraryContext";

const ALL_ON = "自動執行中";

/** Switches that have something to control, with what the button says when only that one is off. */
function summaryOf(controls: Controls): string {
  const switches = [
    { isOn: controls.schedule_enabled, isUsable: controls.poll_minutes > 0, off: "排程已關" },
    { isOn: controls.asr_enabled, isUsable: true, off: "辨識已關" },
    { isOn: controls.vision_enabled, isUsable: controls.vision_available, off: "畫面已關" },
  ].filter((s) => s.isUsable);
  const off = switches.filter((s) => !s.isOn);
  if (off.length === 0) return ALL_ON;
  if (off.length === 1) return off[0].off;
  return off.length === switches.length ? "自動已全關" : `已關 ${off.length} 項`;
}

function visionStatus(controls: Controls): string {
  const { vision_available, vision_enabled, vision_busy, vision_loaded } = controls;
  if (!vision_available) return "還沒設定模型檔（.env 的 QWEN_VL_GGUF），目前不會執行。";
  if (vision_busy) {
    return vision_enabled
      ? "正在分析一支影片的畫面。"
      : "正在分析的這支會做完，之後模型就關掉。";
  }
  if (vision_enabled) {
    return vision_loaded
      ? "模型還留在顯示卡上，關掉開關會馬上釋放。"
      : "有影片要分析畫面時會自動啟動。";
  }
  return vision_loaded
    ? "不再分析畫面，但模型不是由這裡啟動的，仍在執行。"
    : "模型已關閉。新影片只用聲音做摘要。";
}

function asrStatus({ asr_enabled, asr_running, asr_waiting }: Controls): string {
  if (asr_running) {
    return asr_enabled ? "正在辨識一支影片。" : "正在辨識的這支會做完，之後不再啟動。";
  }
  if (asr_enabled) return "有影片要轉逐字稿時會自動啟動，做完就釋放顯示卡。";
  return asr_waiting > 0
    ? `${asr_waiting} 支影片在等，打開後會接著處理。`
    : "模型已關閉。需要辨識的影片會先排著等。";
}

function Switch({
  label,
  checked,
  disabled,
  onChange,
  children,
}: {
  label: string;
  checked: boolean;
  disabled: boolean;
  onChange: (next: boolean) => void;
  children: ReactNode;
}) {
  return (
    <label className="switch-row">
      <span className="switch-text">
        <span className="switch-label">{label}</span>
        <span className="muted">{children}</span>
      </span>
      <input
        type="checkbox"
        role="switch"
        className="switch"
        aria-label={label}
        checked={checked}
        disabled={disabled}
        onChange={(e) => onChange(e.target.checked)}
      />
    </label>
  );
}

export default function ControlPanel() {
  const { controls, updateControls } = useLibrary();
  const ref = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);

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

  if (!controls) return null;

  async function change(patch: ControlsPatch) {
    setBusy(true);
    await updateControls(patch);
    setBusy(false);
  }

  const isTimerAvailable = controls.poll_minutes > 0;
  const summary = summaryOf(controls);
  return (
    <div className="control-panel" ref={ref}>
      <button
        type="button"
        className={`secondary${summary === ALL_ON ? "" : " paused"}`}
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
      >
        {summary}
      </button>
      {open && (
        <div className="control-items panel">
          <Switch
            label="訂閱排程"
            checked={controls.schedule_enabled && isTimerAvailable}
            disabled={busy || !isTimerAvailable}
            onChange={(schedule_enabled) => void change({ schedule_enabled })}
          >
            {!isTimerAvailable
              ? "已在 .env 停用（SUBSCRIPTION_POLL_MINUTES=0）。"
              : controls.schedule_enabled
                ? `每 ${controls.poll_minutes} 分鐘檢查訂閱頻道，有新片就處理。`
                : "不會自動檢查新片。打開後會馬上補查一次。"}
          </Switch>
          <Switch
            label="音訊辨識自動啟動"
            checked={controls.asr_enabled}
            disabled={busy}
            onChange={(asr_enabled) => void change({ asr_enabled })}
          >
            {asrStatus(controls)}
          </Switch>
          <Switch
            label="畫面分析自動啟動"
            checked={controls.vision_enabled && controls.vision_available}
            disabled={busy || !controls.vision_available}
            onChange={(vision_enabled) => void change({ vision_enabled })}
          >
            {visionStatus(controls)}
          </Switch>
        </div>
      )}
    </div>
  );
}
