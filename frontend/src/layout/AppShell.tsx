import { useEffect, useState } from "react";
import { Link, Outlet, useLocation } from "react-router-dom";
import { LibraryProvider, useLibrary } from "./LibraryContext";
import QuickAdd from "./QuickAdd";
import Sidebar from "./Sidebar";
import { viewHref } from "./view";

function Shell() {
  const { nav } = useLibrary();
  const location = useLocation();
  const [drawerOpen, setDrawerOpen] = useState(false);

  useEffect(() => setDrawerOpen(false), [location]);

  return (
    <div className="app">
      <header className="topbar">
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
