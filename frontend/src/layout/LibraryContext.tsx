import {
  createContext,
  ReactNode,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
} from "react";
import { api, Controls, ControlsPatch, messageOf, Navigation } from "../api";
import { categoryFilter, useView } from "./view";

const BUSY_REFRESH_MS = 5_000;
const IDLE_REFRESH_MS = 30_000;
const NOTICE_MS = 6_000;

type Notice = { text: string; isError: boolean };

type Library = {
  nav: Navigation | null;
  /** null until loaded, or when the backend cannot be reached. */
  controls: Controls | null;
  updateControls: (patch: ControlsPatch) => Promise<void>;
  /** Bumped whenever lists should be read again. */
  version: number;
  refresh: () => void;
  notify: (text: string) => void;
  notifyError: (error: unknown) => void;
};

const LibraryContext = createContext<Library | null>(null);

export function useLibrary(): Library {
  const library = useContext(LibraryContext);
  if (!library) throw new Error("useLibrary must be used inside LibraryProvider");
  return library;
}

export function LibraryProvider({ children }: { children: ReactNode }) {
  const { category } = useView();
  const [nav, setNav] = useState<Navigation | null>(null);
  const [controls, setControls] = useState<Controls | null>(null);
  const [version, setVersion] = useState(0);
  const [notice, setNotice] = useState<Notice | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);

  const refresh = useCallback(() => setVersion((v) => v + 1), []);
  const notify = useCallback((text: string) => setNotice({ text, isError: false }), []);
  const notifyError = useCallback(
    (error: unknown) => setNotice({ text: messageOf(error), isError: true }),
    [],
  );

  useEffect(() => {
    let cancelled = false;
    api
      .navigation(categoryFilter(category))
      .then((next) => {
        if (cancelled) return;
        setNav(next);
        setLoadError(null);
      })
      .catch((e) => {
        if (!cancelled) setLoadError(messageOf(e));
      });
    return () => {
      cancelled = true;
    };
  }, [category, version]);

  useEffect(() => {
    let cancelled = false;
    api
      .controls()
      .then((next) => {
        if (!cancelled) setControls(next);
      })
      // An unreachable backend is already reported by the navigation request.
      .catch(() => {
        if (!cancelled) setControls(null);
      });
    return () => {
      cancelled = true;
    };
  }, [version]);

  const updateControls = useCallback(
    async (patch: ControlsPatch) => {
      try {
        setControls(await api.updateControls(patch));
      } catch (e) {
        notifyError(e);
      }
      refresh();
    },
    [notifyError, refresh],
  );

  const isBusy = (nav?.active ?? 0) > 0;
  useEffect(() => {
    const timer = window.setInterval(
      () => {
        if (!document.hidden) refresh();
      },
      isBusy ? BUSY_REFRESH_MS : IDLE_REFRESH_MS,
    );
    return () => window.clearInterval(timer);
  }, [isBusy, refresh]);

  useEffect(() => {
    if (!notice) return;
    const timer = window.setTimeout(() => setNotice(null), NOTICE_MS);
    return () => window.clearTimeout(timer);
  }, [notice]);

  const value = useMemo(
    () => ({ nav, controls, updateControls, version, refresh, notify, notifyError }),
    [nav, controls, updateControls, version, refresh, notify, notifyError],
  );

  return (
    <LibraryContext.Provider value={value}>
      {loadError && <div className="load-error">讀不到項目庫：{loadError}</div>}
      {children}
      <div className="notice-area" role="status">
        {notice && (
          <div className={`notice${notice.isError ? " error" : ""}`}>
            <span>{notice.text}</span>
            <button
              type="button"
              className="plain-link"
              aria-label="關閉訊息"
              onClick={() => setNotice(null)}
            >
              ×
            </button>
          </div>
        )}
      </div>
    </LibraryContext.Provider>
  );
}
