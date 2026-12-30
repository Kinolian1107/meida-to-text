import { ExistingLookupItem } from "../api";

export type MediaSource =
  | { kind: "youtube" | "direct_url" | "google_drive"; url: string }
  | { kind: "upload"; file: File };

export type ParsedInput = {
  sources: MediaSource[];
  channels: string[];
  invalid: string[];
};

const YOUTUBE_HOSTS = ["youtube.com", "youtu.be", "youtube-nocookie.com"];
const DRIVE_HOSTS = ["drive.google.com", "docs.google.com"];
const KNOWN_HOST_RE = /^(?:[\w-]+\.)*(?:youtube\.com|youtu\.be|drive\.google\.com)\//i;
const CHANNEL_PATH_RE = /^\/(?:@|channel\/|c\/|user\/)/;
const VIDEO_PATH_RE = /^\/(?:watch$|live\/|shorts\/|embed\/|v\/)/;
const MEDIA_FILE_RE = /\.(?:mp4|mkv|mov|webm|avi|m4v|ts|flv|wmv|mp3|m4a|wav|flac|aac|ogg|opus|wma)$/i;

function isHost(hostname: string, hosts: string[]): boolean {
  return hosts.some((host) => hostname === host || hostname.endsWith(`.${host}`));
}

function toUrl(token: string): URL | null {
  try {
    const url = new URL(KNOWN_HOST_RE.test(token) ? `https://${token}` : token);
    return url.protocol === "http:" || url.protocol === "https:" ? url : null;
  } catch {
    return null;
  }
}

/** Sort pasted text into videos to process, channels to subscribe to, and junk. */
export function parseInput(text: string): ParsedInput {
  const result: ParsedInput = { sources: [], channels: [], invalid: [] };
  for (const token of new Set(text.split(/\s+/).filter(Boolean))) {
    const url = toUrl(token);
    if (/^@[^/]+$/.test(token)) {
      result.channels.push(token);
    } else if (!url) {
      result.invalid.push(token);
    } else if (isHost(url.hostname, DRIVE_HOSTS)) {
      result.sources.push({ kind: "google_drive", url: url.href });
    } else if (!isHost(url.hostname, YOUTUBE_HOSTS)) {
      result.sources.push({ kind: "direct_url", url: token });
    } else if (CHANNEL_PATH_RE.test(url.pathname)) {
      result.channels.push(url.href);
    } else if (url.hostname.endsWith("youtu.be") || VIDEO_PATH_RE.test(url.pathname)) {
      result.sources.push({ kind: "youtube", url: url.href });
    } else {
      result.invalid.push(token);
    }
  }
  return result;
}

export function isMediaFile(file: File): boolean {
  return /^(?:video|audio)\//.test(file.type) || MEDIA_FILE_RE.test(file.name);
}

export function lookupItem(source: MediaSource): ExistingLookupItem {
  return source.kind === "upload"
    ? { source_type: "upload", filename: source.file.name, size: source.file.size }
    : { source_type: source.kind, url: source.url };
}

export function sourceLabel(source: MediaSource): string {
  return source.kind === "upload" ? source.file.name : source.url;
}
