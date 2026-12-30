import { useSearchParams } from "react-router-dom";

// Reserved by the backend, so it can never clash with a real category.
export const UNCATEGORIZED = "未分類";

export type ListKind = "all" | "today" | "active" | "failed";
export type ReaderTab = "summary" | "transcript";

export type View = {
  list: ListKind;
  category: string | null;
  channel: string | null;
  videoId: string | null;
  tab: ReaderTab;
};

const EMPTY_VIEW: View = {
  list: "all",
  category: null,
  channel: null,
  videoId: null,
  tab: "summary",
};
const LIST_KINDS: ListKind[] = ["all", "today", "active", "failed"];

/** The library's whole state lives in the URL, so reload and back just work. */
export function viewHref(view: Partial<View>): string {
  const { list, category, channel, videoId, tab } = { ...EMPTY_VIEW, ...view };
  const qs = new URLSearchParams();
  if (list !== "all") qs.set("view", list);
  if (category) qs.set("c", category);
  if (channel) qs.set("ch", channel);
  if (videoId) qs.set("v", videoId);
  if (tab !== "summary") qs.set("tab", tab);
  const suffix = qs.toString();
  return suffix ? `/?${suffix}` : "/";
}

export function useView(): View {
  const [params] = useSearchParams();
  const list = params.get("view") as ListKind;
  return {
    list: LIST_KINDS.includes(list) ? list : "all",
    category: params.get("c"),
    channel: params.get("ch"),
    videoId: params.get("v"),
    tab: params.get("tab") === "transcript" ? "transcript" : "summary",
  };
}

export function categoryFilter(category: string | null): {
  category?: string;
  uncategorized?: boolean;
} {
  if (!category) return {};
  return category === UNCATEGORIZED ? { uncategorized: true } : { category };
}
