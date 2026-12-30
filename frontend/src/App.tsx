import { Navigate, Route, Routes, useLocation, useParams } from "react-router-dom";
import AppShell from "./layout/AppShell";
import VideoList from "./layout/VideoList";
import { ReaderTab, useView, viewHref } from "./layout/view";
import CrossPage from "./pages/CrossPage";
import Reader from "./reader/Reader";
import SettingsPage from "./settings/SettingsPage";

function LibraryPage() {
  const { videoId } = useView();
  return (
    <main className={`library${videoId ? " has-video" : ""}`}>
      <VideoList />
      <Reader />
    </main>
  );
}

// Links from before the three-column layout are in bookmarks and exported docs.
function OldVideoLink({ tab }: { tab: ReaderTab }) {
  const { id = null } = useParams();
  return <Navigate to={viewHref({ videoId: id, tab })} replace />;
}

// Google's OAuth return still lands on /accounts?google=ok.
function OldSettingsLink({ section }: { section: string }) {
  const params = new URLSearchParams(useLocation().search);
  params.set("s", section);
  return <Navigate to={`/settings?${params}`} replace />;
}

export default function App() {
  return (
    <Routes>
      <Route element={<AppShell />}>
        <Route path="/" element={<LibraryPage />} />
        <Route path="/cross" element={<CrossPage />} />
        <Route path="/settings" element={<SettingsPage />} />
      </Route>
      <Route path="/summary/:id" element={<OldVideoLink tab="summary" />} />
      <Route path="/progress/:id" element={<OldVideoLink tab="summary" />} />
      <Route path="/timeline/:id" element={<OldVideoLink tab="transcript" />} />
      <Route path="/daily" element={<Navigate to={viewHref({ list: "today" })} replace />} />
      <Route path="/subscriptions" element={<OldSettingsLink section="subscriptions" />} />
      <Route path="/prompts" element={<OldSettingsLink section="prompts" />} />
      <Route path="/accounts" element={<OldSettingsLink section="accounts" />} />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
