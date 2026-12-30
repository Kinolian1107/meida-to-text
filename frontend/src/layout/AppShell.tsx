import { useEffect, useState } from "react";
import { Link, Outlet, useLocation } from "react-router-dom";
import ControlPanel from "./ControlPanel";
import { LibraryProvider, useLibrary } from "./LibraryContext";
import QuickAdd from "./QuickAdd";
import Sidebar from "./Sidebar";
import { useView, viewHref } from "./view";

function Shell() {
  const { nav } = useLibrary();
  const view = useView();
  const location = useLocation();
  const isReading = location.pathname === "/" && view.videoId !== null;
  const [drawerOpen, setDrawerOpen] = useState(false);

  useEffect(() => {
    setDrawerOpen(false);
  }, [location]);

  return (
    <div className={`app${isReading ? " reading" : ""}`}>
      <header className="topbar">
        {isReading && (
          <Link to={viewHref({ ...view, videoId: null })} className="reader-back">
            ‹ 清單
          </Link>
        )}
        <button
          type="button"
          className="secondary drawer-toggle"
          aria-expanded={drawerOpen}
          aria-label="分類與頻道"
          onClick={() => setDrawerOpen((open) => !open)}
        >
          ☰
        </button>
        <Link to="/" className="brand">
          media2text
        </Link>
        <QuickAdd />
        <ControlPanel />
        <Link to={viewHref({ list: "active" })} className="active-count">
          處理中 {nav?.active ?? 0}
        </Link>
      </header>
      <div className={`columns${drawerOpen ? " drawer-open" : ""}`}>
        <Sidebar />
        {drawerOpen && <div className="drawer-backdrop" onClick={() => setDrawerOpen(false)} />}
        <Outlet />
      </div>
    </div>
  );
}

export default function AppShell() {
  return (
    <LibraryProvider>
      <Shell />
    </LibraryProvider>
  );
}
