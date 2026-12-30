import { useCallback, useEffect, useState } from "react";
import { api, messageOf, PromptTemplate, SummaryItem } from "../api";
import Modal from "../components/Modal";
import SafeMarkdown from "../components/SafeMarkdown";
import { formatDateTime } from "../format";

const DEFAULT_TEMPLATE = "bullet_points";
const HISTORY_SHOWN = 2;

function versionLabel(item: SummaryItem, prompts: PromptTemplate[]): string {
  const name = prompts.find((p) => p.id === item.prompt_template)?.name ?? item.prompt_template;
  return `${name} · ${formatDateTime(item.created_at) ?? item.created_at}`;
}

export default function SummaryView({
  id,
  onGenerated,
}: {
  id: string;
  onGenerated: () => void;
}) {
  const [items, setItems] = useState<SummaryItem[] | null>(null);
  const [prompts, setPrompts] = useState<PromptTemplate[]>([]);
  const [template, setTemplate] = useState<PromptTemplate | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [history, setHistory] = useState<SummaryItem | null>(null);

  const loadPrompts = useCallback(async (selectId: string) => {
    const loaded = await api.prompts();
    setPrompts(loaded);
    setTemplate(loaded.find((p) => p.id === selectId) ?? loaded[0] ?? null);
  }, []);

  useEffect(() => {
    api
      .summaries(id)
      .then(setItems)
      .catch((e) => setError(messageOf(e)));
    loadPrompts(DEFAULT_TEMPLATE).catch((e) => setError(messageOf(e)));
  }, [id, loadPrompts]);

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await action();
    } catch (e) {
      setError(messageOf(e));
    } finally {
      setBusy(false);
    }
  }

  function onGenerate() {
    if (!template) return;
    void run(async () => {
      await api.summarize(id, template.id, template.content);
      setItems(await api.summaries(id));
      onGenerated();
    });
  }

  function onSaveTemplate() {
    if (!template) return;
    void run(async () => {
      const templateId = template.id.trim();
      await api.savePrompt(templateId, template.name.trim() || templateId, template.content);
      await loadPrompts(templateId);
      setNotice("已儲存模板");
    });
  }

  const latest = items?.[0];

  return (
    <div>
      {error && <p className="error">{error}</p>}
      {!items && !error && <p className="muted">讀取摘要…</p>}
      {items?.length === 0 && <p className="muted">這支影片還沒有摘要。</p>}
      {latest && <SafeMarkdown>{latest.content}</SafeMarkdown>}

      <details className="reader-section">
        <summary>{latest ? "重新產生摘要" : "產生摘要"}</summary>
        {latest && <p className="muted">目前版本：{versionLabel(latest, prompts)}</p>}
        {template && (
          <>
            <label>
              Prompt 模板
              <select
                value={prompts.some((p) => p.id === template.id) ? template.id : ""}
                onChange={(e) =>
                  setTemplate(prompts.find((p) => p.id === e.target.value) ?? template)
                }
              >
                {!prompts.some((p) => p.id === template.id) && <option value="">新模板</option>}
                {prompts.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                    {p.builtin === false ? "（自訂）" : ""}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Prompt 內容
              <textarea
                rows={8}
                value={template.content}
                onChange={(e) => setTemplate({ ...template, content: e.target.value })}
              />
            </label>
            <div className="row">
              <label>
                儲存為模板 id
                <input
                  value={template.id}
                  onChange={(e) => setTemplate({ ...template, id: e.target.value })}
                />
              </label>
              <label>
                顯示名稱
                <input
                  value={template.name}
                  onChange={(e) => setTemplate({ ...template, name: e.target.value })}
                />
              </label>
            </div>
            <div className="row">
              <button type="button" onClick={onGenerate} disabled={busy}>
                {busy ? "處理中…" : "產生摘要"}
              </button>
              <button type="button" className="secondary" onClick={onSaveTemplate} disabled={busy}>
                儲存模板
              </button>
              {notice && <span className="muted">{notice}</span>}
            </div>
          </>
        )}
      </details>

      {items && items.length > 1 && (
        <details className="reader-section">
          <summary>歷史版本</summary>
          <ul className="list">
            {items.slice(1, 1 + HISTORY_SHOWN).map((item) => (
              <li key={item.id}>
                <button type="button" className="plain-link" onClick={() => setHistory(item)}>
                  {versionLabel(item, prompts)}
                </button>
              </li>
            ))}
          </ul>
        </details>
      )}

      {history && (
        <Modal label="歷史版本" onClose={() => setHistory(null)}>
          <p className="muted">{versionLabel(history, prompts)}</p>
          <SafeMarkdown>{history.content}</SafeMarkdown>
          <button type="button" className="secondary" onClick={() => setHistory(null)}>
            關閉
          </button>
        </Modal>
      )}
    </div>
  );
}
