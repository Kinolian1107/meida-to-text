import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api, messageOf, TagKind, VideoStatus } from "../api";
import CategorySelect from "../components/CategorySelect";
import KeywordEditor from "../components/KeywordEditor";
import TagChips from "../components/TagChips";
import { formatDateTime } from "../format";
import { useLibrary } from "../layout/LibraryContext";
import { ReaderTab, useView, viewHref } from "../layout/view";
import ProgressView from "./ProgressView";
import ReaderMenu from "./ReaderMenu";
import SummaryView from "./SummaryView";
import TranscriptView from "./TranscriptView";

const POLL_MS = 5_000;
const TABS: { value: ReaderTab; label: string }[] = [
  { value: "summary", label: "摘要" },
  { value: "transcript", label: "逐字稿與影片" },
];

function isFinished(video: VideoStatus): boolean {
  return video.status === "ready" || video.status === "failed";
}

/** Keep one video's status fresh: socket events while it runs, polling as backup. */
function useVideoStatus(id: string, onFinished: () => void) {
  const [video, setVideo] = useState<VideoStatus | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setVideo(await api.status(id));
      setError(null);
    } catch (e) {
      setError(messageOf(e));
    }
  }, [id]);

  useEffect(() => {
    void load();
  }, [load]);

  const isRunning = video !== null && !isFinished(video);
  useEffect(() => {
    if (!isRunning) return;
    const timer = window.setInterval(load, POLL_MS);
    const socket = new WebSocket(api.progressWsUrl(id));
    socket.onmessage = () => void load();
    return () => {
      window.clearInterval(timer);
      socket.close();
      onFinished();
    };
  }, [isRunning, id, load, onFinished]);

  return { video, error, reload: load };
}

function VideoReader({ id }: { id: string }) {
  const { refresh, notify, notifyError } = useLibrary();
  const view = useView();
  const navigate = useNavigate();
  const { video, error, reload } = useVideoStatus(id, refresh);
  const [subscribing, setSubscribing] = useState(false);
  const [offerChannel, setOfferChannel] = useState(false);

  if (!video) {
    return <p className={error ? "error" : "muted"}>{error ?? "讀取中…"}</p>;
  }

  async function run(action: () => Promise<string | void>) {
    try {
      const message = await action();
      if (message) notify(message);
    } catch (e) {
      notifyError(e);
    }
    await reload();
    refresh();
  }

  const setCategory = (category: string) =>
    run(async () => {
      await api.setVideoCategory(id, category || null);
      setOfferChannel(Boolean(video.channel_key));
    });

  const applyToChannel = () =>
    run(async () => {
      const { updated } = await api.setVideoCategory(id, video.category, true);
      setOfferChannel(false);
      return `已把「${video.channel_name}」的 ${updated} 支影片改成「${video.category ?? "未分類"}」`;
    });

  async function toggleSubscription() {
    if (!video) return;
    const { subscription_id, channel_name } = video;
    if (
      subscription_id &&
      !confirm(`取消訂閱「${channel_name}」？已轉好的影片與摘要會保留。`)
    ) {
      return;
    }
    setSubscribing(true);
    await run(async () => {
      if (subscription_id) {
        await api.deleteSubscription(subscription_id);
        return `已取消訂閱「${channel_name}」`;
      }
      const sub = await api.subscribeFromVideo(id);
      return `已訂閱「${sub.title}」，之後的新片會自動處理。多人頻道可在下面填關鍵字`;
    });
    setSubscribing(false);
  }

  const hasLink = video.source_url && /^https?:\/\//i.test(video.source_url);

  return (
    <article>
      <header className="reader-head">
        <h1>{video.filename}</h1>
        <div className="reader-meta muted">
          {video.channel_key && (
            <Link to={viewHref({ channel: video.channel_key, videoId: id })}>
              {video.channel_name}
            </Link>
          )}
          {hasLink && (
            <a href={video.source_url ?? undefined} target="_blank" rel="noreferrer">
              原片 ↗
            </a>
          )}
          <span>{formatDateTime(video.upload_time)} 加入</span>
        </div>
        <div className="reader-actions">
          <CategorySelect
            value={video.category ?? ""}
            emptyLabel="未分類"
            label="這支影片的分類"
            onChange={setCategory}
          />
          {video.source_type === "youtube" && (
            <button
              type="button"
              className="secondary"
              disabled={subscribing}
              onClick={toggleSubscription}
            >
              {subscribing ? "處理中…" : video.subscription_id ? "✓ 已訂閱頻道" : "＋ 訂閱頻道"}
            </button>
          )}
          <ReaderMenu
            video={video}
            onChanged={reload}
            onDeleted={() => {
              refresh();
              navigate(viewHref({ ...view, videoId: null }), { replace: true });
            }}
          />
        </div>
        {video.subscription_id && (
          <KeywordEditor
            keywords={video.subscription_keywords ?? []}
            disabled={subscribing}
            label={`${video.channel_name ?? "這個頻道"} 的關鍵字`}
            onSave={(keywords) =>
              run(async () => {
                await api.updateSubscription(video.subscription_id!, { keywords });
                api.checkSubscriptions().catch(notifyError);
                return keywords.length
                  ? `之後只處理標題含「${keywords.join("、")}」的新片`
                  : "已改回處理這個頻道的全部新片";
              })
            }
          />
        )}
        {offerChannel && (
          <p className="muted reader-offer">
            只改了這一支。
            <button type="button" className="plain-link" onClick={applyToChannel}>
              也套用到「{video.channel_name}」的全部影片
            </button>
          </p>
        )}
        <TagChips
          tags={video.tags}
          editable
          onAdd={(name, kind: TagKind) =>
            run(async () => void (await api.addVideoTag(id, name, kind)))
          }
          onRemove={(tagId) => run(async () => void (await api.removeVideoTag(id, tagId)))}
        />
      </header>

      {video.status === "ready" ? (
        <>
          <div className="reader-tabs" role="tablist">
            {TABS.map((tab) => (
              <button
                key={tab.value}
                type="button"
                role="tab"
                aria-selected={view.tab === tab.value}
                onClick={() =>
                  navigate(viewHref({ ...view, tab: tab.value }), { replace: true })
                }
              >
                {tab.label}
              </button>
            ))}
          </div>
          {view.tab === "summary" ? (
            <SummaryView
              id={id}
              onGenerated={() => {
                void reload();
                refresh();
              }}
            />
          ) : (
            <TranscriptView video={video} />
          )}
        </>
      ) : (
        <ProgressView video={video} onChanged={reload} />
      )}
    </article>
  );
}

export default function Reader() {
  const { videoId } = useView();
  return (
    <section className="reader" aria-label="閱讀區" key={videoId}>
      {videoId ? (
        <VideoReader id={videoId} />
      ) : (
        <div className="reader-empty muted">
          <p>從清單選一支影片來看摘要。</p>
          <p>
            <kbd>j</kbd> 下一支　<kbd>k</kbd> 上一支　<kbd>/</kbd> 搜尋
          </p>
        </div>
      )}
    </section>
  );
}
