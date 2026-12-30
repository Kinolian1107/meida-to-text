import { FormEvent, useEffect, useState } from "react";
import { api, Category, messageOf } from "../api";
import { useLibrary } from "../layout/LibraryContext";

export default function CategoriesSection() {
  const { nav, refresh } = useLibrary();
  const [items, setItems] = useState<Category[]>([]);
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api
      .listCategories()
      .then(setItems)
      .catch((e) => setError(messageOf(e)));
  }, []);

  async function run(action: () => Promise<unknown>) {
    setBusy(true);
    setError(null);
    try {
      await action();
      setItems(await api.listCategories());
      refresh();
    } catch (e) {
      setError(messageOf(e));
    } finally {
      setBusy(false);
    }
  }

  function onCreate(e: FormEvent) {
    e.preventDefault();
    void run(async () => {
      await api.createCategory(name);
      setName("");
    });
  }

  function onRename(item: Category) {
    const next = prompt("新的分類名稱", item.name)?.trim();
    if (next && next !== item.name) void run(() => api.renameCategory(item.id, next));
  }

  function onDelete(item: Category) {
    const count = nav?.categories.find((c) => c.id === item.id)?.count ?? 0;
    if (!confirm(`刪除分類「${item.name}」？裡面的 ${count} 支影片會保留，變成未分類。`)) return;
    void run(() => api.deleteCategory(item.id));
  }

  function moveUp(index: number) {
    const ids = items.map((c) => c.id);
    void run(() =>
      api.orderCategories([
        ...ids.slice(0, index - 1),
        ids[index],
        ids[index - 1],
        ...ids.slice(index + 1),
      ]),
    );
  }

  return (
    <div>
      <h2>分類</h2>
      <p className="muted">
        新影片依序採用：你指定的、訂閱設定的、同頻道用過的，都沒有才由 AI 從這份清單挑。
      </p>
      {error && <p className="error">{error}</p>}
      <ul className="list panel">
        {items.map((item, index) => (
          <li key={item.id}>
            <div className="item-title">{item.name}</div>
            <div className="list-actions">
              <button
                type="button"
                className="plain-link"
                disabled={busy || index === 0}
                onClick={() => moveUp(index)}
              >
                上移
              </button>
              <button
                type="button"
                className="plain-link"
                disabled={busy}
                onClick={() => onRename(item)}
              >
                改名
              </button>
              <button
                type="button"
                className="danger-link"
                disabled={busy}
                onClick={() => onDelete(item)}
              >
                刪除
              </button>
            </div>
          </li>
        ))}
      </ul>
      <form className="row" onSubmit={onCreate}>
        <input
          aria-label="新分類名稱"
          placeholder="新分類名稱"
          maxLength={40}
          value={name}
          onChange={(e) => setName(e.target.value)}
          required
        />
        <button type="submit" disabled={busy}>
          新增分類
        </button>
      </form>
    </div>
  );
}
