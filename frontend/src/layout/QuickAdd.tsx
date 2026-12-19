import { ClipboardEvent, FormEvent, useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { AccountItem, api, ExistingMatch, messageOf, SubmitOptions } from "../api";
import CategorySelect from "../components/CategorySelect";
import DuplicateDialog from "../components/DuplicateDialog";
import { useLibrary } from "./LibraryContext";
import { isMediaFile, lookupItem, MediaSource, parseInput, sourceLabel } from "./sources";
import SubscribeDialog from "./SubscribeDialog";
import { TOUCH_QUERY, useMediaQuery } from "./useMediaQuery";
import { UNCATEGORIZED, useView, viewHref } from "./view";

type Failure = { source: MediaSource; options: SubmitOptions; message: string };
type Duplicates = { sources: MediaSource[]; options: SubmitOptions; matches: ExistingMatch[] };

const ACCOUNT_TYPE_FOR = { youtube: "youtube_cookie", google_drive: "google_drive_oauth" };

async function createVideo(
  source: MediaSource,
  options: SubmitOptions,
  account: AccountItem | undefined,
) {
  if (source.kind === "upload") return api.upload(source.file, options);
  if (source.kind === "direct_url") return api.fromUrl(source.url, options);
  const account_id = account?.account_type === ACCOUNT_TYPE_FOR[source.kind] ? account.id : null;
  const withAccount = { ...options, account_id };
  return source.kind === "youtube"
    ? api.fromYoutube(source.url, withAccount)
    : api.fromDrive(source.url, withAccount);
}

export default function QuickAdd() {
  const { nav, refresh, notify, notifyError } = useLibrary();
  const view = useView();
  const navigate = useNavigate();
  const isTouch = useMediaQuery(TOUCH_QUERY);
  const inputRef = useRef<HTMLInputElement>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const [text, setText] = useState("");
  const [showOptions, setShowOptions] = useState(false);
  const [topic, setTopic] = useState("");
  const [hotwords, setHotwords] = useState("");
  const [accounts, setAccounts] = useState<AccountItem[]>([]);
  const [accountId, setAccountId] = useState("");
  const [chosenCategory, setChosenCategory] = useState<string | null>(null);
  const [sending, setSending] = useState(0);
  const [failures, setFailures] = useState<Failure[]>([]);
  const [duplicates, setDuplicates] = useState<Duplicates[]>([]);
  const [channels, setChannels] = useState<string[]>([]);
  const [isDragging, setIsDragging] = useState(false);

  const viewed = view.category === UNCATEGORIZED ? "" : (view.category ?? "");
  const wanted = chosenCategory ?? viewed;
  // A renamed or deleted category would be rejected, so fall back to automatic.
  const category = nav?.categories.some((c) => c.name === wanted) ? wanted : "";

  // A hand-picked category only lasts while the same category is on screen.
  useEffect(() => setChosenCategory(null), [viewed]);

  useEffect(() => {
    if (showOptions) api.listAccounts().then(setAccounts).catch(notifyError);
  }, [showOptions, notifyError]);

  async function send(sources: MediaSource[], options: SubmitOptions) {
    const account = accounts.find((a) => a.id === accountId);
    let added = 0;
    setSending((n) => n + sources.length);
    for (const source of sources) {
      try {
        await createVideo(source, options, account);
        added += 1;
        refresh();
      } catch (e) {
        setFailures((prev) => [...prev, { source, options, message: messageOf(e) }]);
      } finally {
        setSending((n) => n - 1);
      }
    }
    if (added > 0) notify(`已加入 ${added} 支，開始處理`);
  }

  /** Start everything new right away; only ask about what is already here. */
  async function submit(sources: MediaSource[]) {
    if (sources.length === 0) return;
    const options = { topic, hotwords, category: category || null };
    setSending((n) => n + sources.length);
    let matches: ExistingMatch[];
    try {
      matches = (await api.lookupExisting(sources.map(lookupItem))).matches;
    } catch (e) {
      const message = messageOf(e);
      setFailures((prev) => [
        ...prev,
        ...sources.map((source) => ({ source, options, message })),
      ]);
      return;
    } finally {
      setSending((n) => n - sources.length);
    }
    const matched = new Set(matches.map((m) => m.item_index));
    if (matched.size > 0) {
      const known = sources.filter((_, i) => matched.has(i));
      setDuplicates((prev) => [...prev, { sources: known, options, matches }]);
    }
    await send(
      sources.filter((_, i) => !matched.has(i)),
      options,
    );
  }

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    const parsed = parseInput(text);
    setText(parsed.invalid.join(" "));
    if (parsed.invalid.length > 0) {
      notifyError(`看不懂的網址：${parsed.invalid.join("、")}`);
    }
    setChannels((prev) => [...prev, ...parsed.channels]);
    void submit(parsed.sources);
    // Refocusing would pop the on-screen keyboard back over the list.
    if (isTouch) inputRef.current?.blur();
    else inputRef.current?.focus();
  }

  // A single-line input silently glues pasted lines together.
  function onPaste(e: ClipboardEvent<HTMLInputElement>) {
    const pasted = e.clipboardData.getData("text");
    if (!/[\r\n]/.test(pasted.trim())) return;
    e.preventDefault();
    const { selectionStart, selectionEnd } = e.currentTarget;
    const before = text.slice(0, selectionStart ?? text.length);
    const after = text.slice(selectionEnd ?? text.length);
    setText(`${before}${pasted.trim().split(/\s+/).join(" ")}${after}`);
  }

  function addFiles(files: File[]) {
    const media = files.filter(isMediaFile);
    if (media.length < files.length) {
      notifyError(`略過 ${files.length - media.length} 個不是影音的檔案`);
    }
    void submit(media.map((file) => ({ kind: "upload", file })));
  }

  const addFilesRef = useRef(addFiles);
  addFilesRef.current = addFiles;
  useEffect(() => {
    const hasFiles = (e: DragEvent) => Boolean(e.dataTransfer?.types.includes("Files"));
    const onDragOver = (e: DragEvent) => {
      if (!hasFiles(e)) return;
      e.preventDefault();
      setIsDragging(true);
    };
    const onDragLeave = (e: DragEvent) => {
      if (!e.relatedTarget) setIsDragging(false);
    };
    const onDrop = (e: DragEvent) => {
      if (!hasFiles(e)) return;
      e.preventDefault();
      setIsDragging(false);
      addFilesRef.current(Array.from(e.dataTransfer?.files ?? []));
    };
    window.addEventListener("dragover", onDragOver);
    window.addEventListener("dragleave", onDragLeave);
    window.addEventListener("drop", onDrop);
    return () => {
      window.removeEventListener("dragover", onDragOver);
      window.removeEventListener("dragleave", onDragLeave);
      window.removeEventListener("drop", onDrop);
    };
  }, []);

  function retry(failure: Failure) {
    setFailures((prev) => prev.filter((f) => f !== failure));
    void send([failure.source], failure.options);
  }

  const duplicate = duplicates[0];
  const closeDuplicate = () => setDuplicates((prev) => prev.slice(1));

  return (
    <div className="quick-add">
      <form onSubmit={onSubmit} className={showOptions ? "expanded" : undefined}>
        <input
          ref={inputRef}
          value={text}
          aria-label="貼上網址"
          placeholder={isTouch ? "貼上影片或頻道網址" : "貼上網址或拖入檔案，按 Enter 開始"}
          inputMode="url"
          enterKeyHint="go"
          autoCapitalize="none"
          autoComplete="off"
          onChange={(e) => setText(e.target.value)}
          onPaste={onPaste}
        />
        <CategorySelect
          value={category}
          emptyLabel="自動分類"
          label="新項目的分類"
          onChange={setChosenCategory}
        />
        <button type="submit" disabled={!text.trim()}>
          開始
        </button>
        <button
          type="button"
          className="secondary quick-file"
          onClick={() => fileRef.current?.click()}
        >
          選檔案
        </button>
        <button
          type="button"
          className="secondary"
          aria-expanded={showOptions}
          onClick={() => setShowOptions((open) => !open)}
        >
          選項
        </button>
        <input
          ref={fileRef}
          type="file"
          accept="video/*,audio/*"
          multiple
          hidden
          onChange={(e) => {
            addFiles(Array.from(e.target.files ?? []));
            e.target.value = "";
          }}
        />
      </form>

      {showOptions && (
        <div className="quick-options panel">
          <label>
            主題（幫助辨識內容）
            <input value={topic} onChange={(e) => setTopic(e.target.value)} />
          </label>
          <label>
            專有名詞（用逗號分隔）
            <input value={hotwords} onChange={(e) => setHotwords(e.target.value)} />
          </label>
          <label>
            使用帳號
            <select value={accountId} onChange={(e) => setAccountId(e.target.value)}>
              <option value="">不使用</option>
              {accounts.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.account_label}（{a.account_type === "youtube_cookie" ? "YouTube" : "Drive"}）
                </option>
              ))}
            </select>
          </label>
          <p className="muted">會套用到之後送出的每一支，直到你清掉。</p>
        </div>
      )}

      {sending > 0 && <p className="quick-status muted">送出中：{sending} 支…</p>}
      {failures.map((failure, i) => (
        <p key={i} className="quick-status error">
          <span>
            {sourceLabel(failure.source)}：{failure.message}
          </span>
          <button type="button" className="plain-link" onClick={() => retry(failure)}>
            重試
          </button>
          <button
            type="button"
            className="plain-link"
            onClick={() => setFailures((prev) => prev.filter((f) => f !== failure))}
          >
            略過
          </button>
        </p>
      ))}

      {isDragging && <div className="drop-overlay">放開就開始處理</div>}
      {duplicate && (
        <DuplicateDialog
          matches={duplicate.matches}
          onJump={(match) => {
            closeDuplicate();
            navigate(viewHref({ videoId: match.id }));
          }}
          onAddAgain={() => {
            closeDuplicate();
            void send(duplicate.sources, duplicate.options);
          }}
          onCancel={closeDuplicate}
        />
      )}
      {!duplicate && channels[0] && (
        <SubscribeDialog
          key={channels[0]}
          channel={channels[0]}
          initialCategory={category}
          onClose={() => setChannels((prev) => prev.slice(1))}
        />
      )}
    </div>
  );
}
