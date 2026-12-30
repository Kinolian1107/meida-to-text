import { useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { api, ChannelNav } from "../api";
import { useLibrary } from "./LibraryContext";
import { UNCATEGORIZED, useView, viewHref } from "./view";

function NavLink({
  to,
  label,
  count,
  active,
}: {
  to: string;
  label: string;
  count?: number;
  active: boolean;
}) {
  return (
    <Link to={to} className="side-link" aria-current={active ? "page" : undefined}>
      <span className="side-label">{label}</span>
      {count !== undefined && <span className="side-count">{count}</span>}
    </Link>
  );
}

export default function Sidebar() {
  const { nav, refresh, notify, notifyError } = useLibrary();
  const view = useView();
  const navigate = useNavigate();
  const { pathname } = useLocation();
  const [pendingKey, setPendingKey] = useState<string | null>(null);
  const inLibrary = pathname === "/";
  const noFilter = inLibrary && !view.category && !view.channel;

  async function subscribe(channel: ChannelNav) {
    if (!channel.sample_video_id) return;
    setPendingKey(channel.key);
    try {
      const sub = await api.subscribeFromVideo(channel.sample_video_id);
      notify(`已訂閱「${sub.title}」，之後的新影片會自動處理`);
      // The channel may only now have learned its id, which is also its key.
      if (view.channel === channel.key && sub.channel_id !== channel.key) {
        navigate(viewHref({ ...view, channel: sub.channel_id }), { replace: true });
      }
    } catch (e) {
      notifyError(e);
    } finally {
      setPendingKey(null);
      refresh();
    }
  }

  return (
    <nav className="sidebar" aria-label="項目庫">
      <NavLink
        to={viewHref({ list: "today" })}
        label="今日更新"
        count={nav?.today}
        active={noFilter && view.list === "today"}
      />
      <NavLink
        to={viewHref({})}
        label="全部"
        count={nav?.total}
        active={noFilter && view.list === "all"}
      />
      {(nav?.failed ?? 0) > 0 && (
        <NavLink
          to={viewHref({ list: "failed" })}
          label="失敗"
          count={nav?.failed}
          active={noFilter && view.list === "failed"}
        />
      )}

      <h2 className="side-heading">分類</h2>
      {nav?.categories.map((c) => (
        <NavLink
          key={c.id}
          to={viewHref({ category: c.name })}
          label={c.name}
          count={c.count}
          active={inLibrary && view.category === c.name && !view.channel}
        />
      ))}
      {(nav?.uncategorized ?? 0) > 0 && (
        <NavLink
          to={viewHref({ category: UNCATEGORIZED })}
          label={UNCATEGORIZED}
          count={nav?.uncategorized}
          active={inLibrary && view.category === UNCATEGORIZED && !view.channel}
        />
      )}

      {(nav?.channels.length ?? 0) > 0 && (
        <h2 className="side-heading">
          頻道{inLibrary && view.category ? `：${view.category}` : ""}
        </h2>
      )}
      {nav?.channels.map((c) => (
        <div key={c.key} className="side-channel">
          <NavLink
            to={viewHref({ category: view.category, channel: c.key })}
            label={c.name}
            count={c.count}
            active={inLibrary && view.channel === c.key}
          />
          {c.subscription_id ? (
            <span className="side-mark" title="已訂閱">
              ✓
            </span>
          ) : (
            <button
              type="button"
              className="side-mark"
              title={`訂閱 ${c.name}`}
              aria-label={`訂閱 ${c.name}`}
              disabled={pendingKey !== null}
              onClick={() => subscribe(c)}
            >
              {pendingKey === c.key ? "…" : "＋"}
            </button>
          )}
        </div>
      ))}

      <div className="side-tools">
        <NavLink to="/cross" label="跨檔彙整" active={pathname === "/cross"} />
        <NavLink to="/settings" label="設定" active={pathname === "/settings"} />
      </div>
    </nav>
  );
}
