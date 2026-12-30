const BASE = "";

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${BASE}${path}`, init);
  if (!res.ok) throw new Error(errorText(await res.text()) || res.statusText);
  return res.json() as Promise<T>;
}

// FastAPI wraps errors as {"detail": "..."}, or a list of issues for a 422.
function errorText(body: string): string {
  try {
    const { detail } = JSON.parse(body);
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail)) return detail.map((d) => d.msg).join("；");
    return detail?.message ?? body;
  } catch {
    return body;
  }
}

export function messageOf(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

function jsonBody(method: string, body: unknown): RequestInit {
  return {
    method,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  };
}

export type CorrectionInfo = {
  applied: boolean;
  model: string | null;
  models: { c1?: string | null; c2?: string | null; c3?: string | null };
  corrected_at?: string | null;
};

export type VideoStatus = {
  id: string;
  status: string;
  stage_label: string;
  progress: number;
  error_code: string | null;
  error_message: string | null;
  caption_source: string;
  source_type: string;
  filename: string;
  source_url: string | null;
  upload_time: string | null;
  media_type: string;
  has_media: boolean;
  category: string | null;
  channel_name: string | null;
  channel_key: string | null;
  subscription_id: string | null;
  subscription_keywords: string[];
  tags: TagItem[];
  can_retranscribe_locally: boolean;
  correction?: CorrectionInfo | null;
};

export type TagKind = "speaker" | "show" | "channel" | "topic";
export type TagSource = "ai" | "manual" | "channel";

export type TagItem = {
  id: string;
  name: string;
  kind: TagKind;
  source: TagSource;
  count?: number | null;
};

export type VideoListItem = {
  id: string;
  filename: string;
  media_type: string;
  source_type: string;
  status: string;
  duration_sec: number | null;
  upload_time: string | null;
  caption_source: string;
  progress: number;
  error_code: string | null;
  source_url: string | null;
  has_media: boolean;
  stage_label: string;
  category: string | null;
  channel_name: string | null;
  channel_key: string | null;
  subscription_id: string | null;
  summary_id: string | null;
  excerpt: string;
  tags: TagItem[];
};

export type Category = { id: string; name: string };

export type ChannelNav = {
  key: string;
  name: string;
  count: number;
  subscription_id: string | null;
  sample_video_id: string | null;
};

export type Navigation = {
  total: number;
  today: number;
  failed: number;
  active: number;
  uncategorized: number;
  categories: (Category & { count: number })[];
  channels: ChannelNav[];
};

export type SubmitOptions = {
  topic: string;
  hotwords: string;
  category: string | null;
  account_id?: string | null;
};

export type VideoListResponse = {
  items: VideoListItem[];
  total: number;
  page: number;
  page_size: number;
};

export type VideoListParams = {
  status?: string;
  q?: string;
  search_mode?: "keyword" | "semantic";
  tagIds?: string[];
  category?: string;
  uncategorized?: boolean;
  channel?: string;
  active?: boolean;
  today?: boolean;
  page?: number;
  page_size?: number;
};

export type TimelineSegment = {
  id: string;
  video_id: string;
  start: number;
  end: number;
  type: "speech" | "frame";
  text: string;
  text_zh: string | null;
  frame_path: string | null;
  edited: boolean;
  speaker?: string | null;
};

export type SubtitleLang = "zh" | "en" | "both";

export type TranslationState = {
  status: "idle" | "running" | "done" | "failed";
  translated: number;
  total: number;
  model: string | null;
  error: string | null;
  updated_at: string | null;
};

export type DiffItem = {
  start: number;
  end: number;
  type: string;
  before: string;
  after: string;
};

export type SummaryItem = {
  id: string;
  video_id: string;
  prompt_template: string;
  content: string;
  created_at: string;
};

export type PromptTemplate = {
  id: string;
  name: string;
  content: string;
  builtin?: boolean;
};

export type AccountItem = {
  id: string;
  account_type: string;
  account_label: string;
  last_verified_at: string | null;
  status: string;
};

export type ExistingLookupItem = {
  source_type: "youtube" | "direct_url" | "google_drive" | "upload";
  url?: string;
  filename?: string;
  size?: number;
};

export type ExistingMatch = {
  item_index: number;
  id: string;
  filename: string;
  source_type: string;
  source_url: string | null;
  status: string;
  progress: number;
  upload_time: string | null;
  match_reason: "youtube_id" | "drive_id" | "url" | "filename";
  size_matched: boolean | null;
};

export type CrossPoint = { text: string; sources: string[] };
export type CrossAnalysisItem = {
  id: string;
  source_summary_ids: string[];
  user_prompt: string;
  result: { common_points: CrossPoint[]; conflicts: CrossPoint[] };
  created_at: string;
};

export type Subscription = {
  id: string;
  channel_id: string;
  title: string;
  category: string;
  enabled: boolean;
  keywords: string[];
  last_checked_at: string | null;
  last_error: string | null;
};

export type Controls = {
  schedule_enabled: boolean;
  /** 0: the timer is disabled in .env. */
  poll_minutes: number;
  asr_enabled: boolean;
  asr_running: boolean;
  asr_waiting: number;
  vision_enabled: boolean;
  /** false: no model files configured, so frames are never described. */
  vision_available: boolean;
  vision_busy: boolean;
  vision_loaded: boolean;
};
export type ControlsPatch = Partial<
  Pick<Controls, "schedule_enabled" | "asr_enabled" | "vision_enabled">
>;

export const api = {
  health: () => req<{ status: string; ytdlp_version: string | null }>("/health"),
  navigation: (filter: { category?: string; uncategorized?: boolean }) => {
    const qs = new URLSearchParams();
    if (filter.category) qs.set("category", filter.category);
    if (filter.uncategorized) qs.set("uncategorized", "true");
    return req<Navigation>(`/api/navigation?${qs.toString()}`);
  },
  controls: () => req<Controls>("/api/controls"),
  updateControls: (patch: ControlsPatch) =>
    req<Controls>("/api/controls", jsonBody("PATCH", patch)),
  listCategories: () => req<Category[]>("/api/categories"),
  createCategory: (name: string) => req<Category>("/api/categories", jsonBody("POST", { name })),
  renameCategory: (id: string, name: string) =>
    req<Category>(`/api/categories/${id}`, jsonBody("PATCH", { name })),
  orderCategories: (ids: string[]) =>
    req<Category[]>("/api/categories/order", jsonBody("PUT", { ids })),
  deleteCategory: (id: string) =>
    req<{ ok: boolean }>(`/api/categories/${id}`, { method: "DELETE" }),
  setVideoCategory: (videoId: string, category: string | null, applyToChannel = false) =>
    req<{ category: string | null; updated: number }>(
      `/api/videos/${videoId}/category`,
      jsonBody("PATCH", { category, apply_to_channel: applyToChannel }),
    ),
  subscribeFromVideo: (videoId: string) =>
    req<Subscription>(`/api/videos/${videoId}/subscribe`, { method: "POST" }),
  listSubscriptions: () => req<Subscription[]>("/api/subscriptions"),
  createSubscription: (
    url: string,
    category: string,
    backfill: boolean,
    keywords: string[] = [],
  ) =>
    req<Subscription>("/api/subscriptions", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url, category, backfill, keywords }),
    }),
  updateSubscription: (
    id: string,
    patch: { category?: string; enabled?: boolean; keywords?: string[] },
  ) =>
    req<Subscription>(`/api/subscriptions/${id}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(patch),
    }),
  deleteSubscription: (id: string) =>
    req<{ ok: boolean }>(`/api/subscriptions/${id}`, { method: "DELETE" }),
  checkSubscriptions: () =>
    req<{ ok: boolean }>("/api/subscriptions/check-now", { method: "POST" }),
  listVideos: (params: VideoListParams = {}) => {
    const qs = new URLSearchParams();
    if (params.status) qs.set("status", params.status);
    if (params.q) qs.set("q", params.q);
    if (params.search_mode) qs.set("search_mode", params.search_mode);
    if (params.tagIds?.length) qs.set("tags", params.tagIds.join(","));
    if (params.category) qs.set("category", params.category);
    if (params.uncategorized) qs.set("uncategorized", "true");
    if (params.channel) qs.set("channel", params.channel);
    if (params.active) qs.set("active", "true");
    if (params.today) qs.set("today", "true");
    if (params.page) qs.set("page", String(params.page));
    if (params.page_size) qs.set("page_size", String(params.page_size));
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return req<VideoListResponse>(`/api/videos${suffix}`);
  },
  listTags: () => req<TagItem[]>("/api/tags"),
  addVideoTag: (videoId: string, name: string, kind: TagKind) =>
    req<TagItem>(`/api/videos/${videoId}/tags`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name, kind }),
    }),
  removeVideoTag: (videoId: string, tagId: string) =>
    req<{ ok: boolean }>(`/api/videos/${videoId}/tags/${tagId}`, { method: "DELETE" }),
  regenerateVideoTags: (videoId: string) =>
    req<TagItem[]>(`/api/videos/${videoId}/generate-tags`, { method: "POST" }),
  deleteVideo: (id: string) =>
    req<{ ok: boolean; id: string }>(`/api/videos/${id}`, { method: "DELETE" }),
  status: (id: string) => req<VideoStatus>(`/api/videos/${id}/status`),
  timeline: (id: string) =>
    req<{
      video_id: string;
      caption_source: string;
      can_retranscribe_locally: boolean;
      segments: TimelineSegment[];
      correction?: CorrectionInfo | null;
      translation?: TranslationState | null;
    }>(`/api/videos/${id}/timeline`),
  translationStatus: (id: string) =>
    req<TranslationState>(`/api/videos/${id}/translation`),
  translateSubtitles: (id: string) =>
    req<TranslationState>(`/api/videos/${id}/translate`, { method: "POST" }),
  subtitlesUrl: (id: string, lang: SubtitleLang, version = 0) =>
    `/api/videos/${id}/subtitles.vtt?lang=${lang}&v=${version}`,
  subtitlesSrtUrl: (id: string, lang: SubtitleLang, version = 0) =>
    `/api/videos/${id}/subtitles.srt?lang=${lang}&v=${version}`,
  diff: (id: string) =>
    req<{ video_id: string; items: DiffItem[] }>(`/api/videos/${id}/diff`),
  patchSegment: (videoId: string, segmentId: string, text: string) =>
    req<TimelineSegment>(`/api/videos/${videoId}/timeline/${segmentId}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text }),
    }),
  rebuildTimeline: (id: string) =>
    req<{ id: string }>(`/api/videos/${id}/timeline/rebuild`, { method: "POST" }),
  retranscribe: (id: string) =>
    req<{ id: string }>(`/api/videos/${id}/retranscribe`, { method: "POST" }),
  resume: (id: string) =>
    req<{ id: string }>(`/api/videos/${id}/resume`, { method: "POST" }),
  exportUrl: (id: string, format: "md" | "docx" | "pdf") =>
    `/api/videos/${id}/export?format=${format}`,
  summaries: (id: string) => req<SummaryItem[]>(`/api/videos/${id}/summaries`),
  summarize: (id: string, prompt_template: string, custom_prompt?: string) =>
    req<SummaryItem>(`/api/videos/${id}/summarize`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ prompt_template, custom_prompt }),
    }),
  prompts: () => req<PromptTemplate[]>("/api/prompts/summary"),
  savePrompt: (id: string, name: string, content: string) =>
    req<PromptTemplate>("/api/prompts/summary", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ id, name, content }),
    }),
  deletePrompt: (id: string) =>
    req<{ ok: boolean }>(`/api/prompts/summary/${id}`, { method: "DELETE" }),
  lookupExisting: (items: ExistingLookupItem[]) =>
    req<{ matches: ExistingMatch[] }>("/api/videos/lookup-existing", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ items }),
    }),
  fromYoutube: (url: string, options: SubmitOptions) =>
    req<{ id: string }>("/api/videos/from-youtube", jsonBody("POST", { url, ...options })),
  fromUrl: (url: string, options: SubmitOptions) =>
    req<{ id: string }>("/api/videos/from-url", jsonBody("POST", { url, ...options })),
  fromDrive: (url: string, options: SubmitOptions) =>
    req<{ id: string }>("/api/videos/from-google-drive", jsonBody("POST", { url, ...options })),
  upload: (file: File, options: SubmitOptions) => {
    const fd = new FormData();
    fd.append("file", file);
    fd.append("topic", options.topic);
    fd.append("hotwords", options.hotwords);
    fd.append("category", options.category ?? "");
    return req<{ id: string }>("/api/videos/upload", { method: "POST", body: fd });
  },
  frameUrl: (videoId: string, framePath: string) => {
    const name = framePath.split("/").pop() || framePath;
    return `/api/videos/${videoId}/frames/${name}`;
  },
  mediaUrl: (videoId: string) => `/api/videos/${videoId}/media`,
  listAccounts: (account_type?: string) =>
    req<AccountItem[]>(
      `/api/accounts${account_type ? `?account_type=${account_type}` : ""}`,
    ),
  createYoutubeAccount: (account_label: string, cookies_text: string) =>
    req<AccountItem>("/api/accounts/youtube", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ account_label, cookies_text }),
    }),
  verifyAccount: (id: string) =>
    req<AccountItem>(`/api/accounts/${id}/verify`, { method: "POST" }),
  deleteAccount: (id: string) =>
    req<{ ok: boolean }>(`/api/accounts/${id}`, { method: "DELETE" }),
  googleAuthUrl: (label: string) =>
    req<{ url: string }>(`/api/accounts/google/auth-url?label=${encodeURIComponent(label)}`),
  listCross: () => req<CrossAnalysisItem[]>("/api/cross-analysis"),
  createCross: (summary_ids: string[], user_prompt: string) =>
    req<CrossAnalysisItem>("/api/cross-analysis", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ summary_ids, user_prompt }),
    }),
  getCross: (id: string) => req<CrossAnalysisItem>(`/api/cross-analysis/${id}`),
  progressWsUrl: (videoId: string) => {
    const proto = location.protocol === "https:" ? "wss" : "ws";
    return `${proto}://${location.host}/ws/videos/${videoId}/progress`;
  },
};
