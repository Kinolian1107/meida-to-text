import { useCallback, useEffect, useRef, useState } from "react";
import {
  api,
  CorrectionInfo,
  messageOf,
  TimelineSegment,
  TranslationState,
  VideoStatus,
} from "../api";
import VideoPlayer, { SubtitleMode } from "../components/VideoPlayer";
import SegmentList from "./SegmentList";
import {
  readStoredMode,
  readStoredSize,
  storeMode,
  storeSize,
  SUBTITLE_MODES,
  SUBTITLE_SIZES,
  subtitleScaleOf,
} from "./subtitlePrefs";

const TRANSLATION_POLL_MS = 2500;

function translationLabel(t: TranslationState | null): string {
  if (!t || t.total === 0) return "";
  if (t.status === "running") return `翻譯中… ${t.translated}/${t.total}`;
  if (t.status === "failed") return `翻譯失敗：${t.error ?? "未知錯誤"}`;
  if (t.status === "done") {
    const partial = t.error ? ` · ${t.error}` : "";
    return `已翻譯 ${t.translated}/${t.total}${t.model ? ` · ${t.model}` : ""}${partial}`;
  }
  return `尚未翻譯（${t.total} 句）`;
}

function correctionLabel(c: CorrectionInfo | null | undefined): string | null {
  if (!c) return null;
  if (!c.applied) return "雲端校稿：未套用";
  return `雲端校稿：${c.model ?? "已套用（模型未記錄）"}`;
}

export default function TranscriptView({ video }: { video: VideoStatus }) {
  const { id } = video;
  const mediaRef = useRef<HTMLMediaElement | null>(null);
  const [segments, setSegments] = useState<TimelineSegment[] | null>(null);
  const [translation, setTranslation] = useState<TranslationState | null>(null);
  const [mode, setMode] = useState<SubtitleMode>(readStoredMode);
  const [size, setSize] = useState<string>(readStoredSize);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const timeline = await api.timeline(id);
      setSegments(timeline.segments);
      setTranslation(timeline.translation ?? null);
    } catch (e) {
      setError(messageOf(e));
    }
  }, [id]);

  useEffect(() => {
    void load();
  }, [load]);

  const isTranslating = translation?.status === "running";
  useEffect(() => {
    if (!isTranslating) return;
    const timer = window.setInterval(async () => {
      try {
        const next = await api.translationStatus(id);
        setTranslation(next);
        if (next.status !== "running") await load();
      } catch {
        // Transient poll failure: the interval simply tries again.
      }
    }, TRANSLATION_POLL_MS);
    return () => window.clearInterval(timer);
  }, [isTranslating, id, load]);

  async function onTranslate() {
    setError(null);
    try {
      setTranslation(await api.translateSubtitles(id));
    } catch (e) {
      setError(messageOf(e));
    }
  }

  function seekTo(seconds: number) {
    const media = mediaRef.current;
    if (!media) return;
    media.currentTime = Math.max(0, seconds);
    void media.play();
  }

  async function saveSegment(segment: TimelineSegment, text: string): Promise<boolean> {
    setError(null);
    try {
      const updated = await api.patchSegment(id, segment.id, text);
      setSegments((prev) => prev?.map((s) => (s.id === segment.id ? updated : s)) ?? null);
      return true;
    } catch (e) {
      setError(messageOf(e));
      return false;
    }
  }

  const isAudio = video.media_type === "audio";
  const correction = correctionLabel(video.correction);

  return (
    <div>
      {isAudio ? (
        <audio
          className="media-player audio"
          ref={(el) => {
            mediaRef.current = el;
          }}
          controls
          src={api.mediaUrl(id)}
        />
      ) : (
        <>
          <VideoPlayer
            src={api.mediaUrl(id)}
            segments={segments ?? []}
            subtitleMode={mode}
            subtitleScale={subtitleScaleOf(size)}
            onMediaElement={(el) => {
              mediaRef.current = el;
            }}
          />
          <div className="row subtitle-bar">
            <select
              aria-label="字幕"
              value={mode}
              onChange={(e) => {
                const next = e.target.value as SubtitleMode;
                setMode(next);
                storeMode(next);
              }}
            >
              {SUBTITLE_MODES.map((m) => (
                <option key={m.value} value={m.value}>
                  字幕：{m.label}
                </option>
              ))}
            </select>
            <select
              aria-label="字級"
              value={size}
              disabled={mode === "off"}
              onChange={(e) => {
                setSize(e.target.value);
                storeSize(e.target.value);
              }}
            >
              {SUBTITLE_SIZES.map((s) => (
                <option key={s.value} value={s.value}>
                  字級：{s.label}
                </option>
              ))}
            </select>
            <button
              type="button"
              className="secondary"
              disabled={isTranslating || (translation?.total ?? 0) === 0}
              onClick={onTranslate}
            >
              {translation && translation.translated > 0 ? "重新翻譯字幕" : "翻譯字幕（繁中）"}
            </button>
            {mode !== "off" && (
              <a
                className="secondary"
                href={api.subtitlesUrl(id, mode)}
                download={`${id}.${mode}.vtt`}
              >
                下載 VTT
              </a>
            )}
            <span className="muted">{translationLabel(translation)}</span>
          </div>
          <p className="muted vp-hints">
            先點一下播放器：← / → 前後 1 秒（Shift 5 秒、Ctrl 30 秒） · Space 播放暫停 · F 全螢幕 ·
            M 靜音
          </p>
        </>
      )}
      {error && <p className="error">{error}</p>}
      {correction && <p className="muted">{correction}</p>}
      {!segments && !error && <p className="muted">讀取逐字稿…</p>}
      {segments?.length === 0 && <p className="muted">尚無段落</p>}
      {segments && (
        <SegmentList videoId={id} segments={segments} onSeek={seekTo} onSave={saveSegment} />
      )}
    </div>
  );
}
