import { SubtitleLang } from "../api";
import { SubtitleMode } from "../components/VideoPlayer";

export const SUBTITLE_MODES: { value: SubtitleMode; label: string }[] = [
  { value: "zh", label: "繁體中文" },
  { value: "both", label: "中英對照" },
  { value: "en", label: "原文" },
  { value: "off", label: "關閉" },
];

export const SUBTITLE_SIZES: { value: string; label: string; scale: number }[] = [
  { value: "xs", label: "極小", scale: 0.7 },
  { value: "s", label: "小", scale: 0.85 },
  { value: "m", label: "中", scale: 1 },
  { value: "l", label: "大", scale: 1.2 },
  { value: "xl", label: "特大", scale: 1.45 },
];

const MODE_KEY = "media2text.subtitleMode";
const SIZE_KEY = "media2text.subtitleSize";

export function readStoredMode(): SubtitleMode {
  const stored = localStorage.getItem(MODE_KEY);
  return SUBTITLE_MODES.find((m) => m.value === stored)?.value ?? "zh";
}

export function readStoredSize(): string {
  const stored = localStorage.getItem(SIZE_KEY);
  return SUBTITLE_SIZES.find((s) => s.value === stored)?.value ?? "m";
}

export function storeMode(mode: SubtitleMode): void {
  localStorage.setItem(MODE_KEY, mode);
}

export function storeSize(size: string): void {
  localStorage.setItem(SIZE_KEY, size);
}

export function subtitleScaleOf(size: string): number {
  return SUBTITLE_SIZES.find((s) => s.value === size)?.scale ?? 1;
}

/** Subtitle language for an SRT export: what the player shows, else Chinese. */
export function exportLang(mediaType: string): SubtitleLang {
  const mode = readStoredMode();
  return mediaType === "audio" || mode === "off" ? "zh" : mode;
}
