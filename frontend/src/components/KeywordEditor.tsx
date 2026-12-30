import { useEffect, useState } from "react";

const SPLIT = /[,，、;\n]+/;

export function parseKeywords(text: string): string[] {
  const out: string[] = [];
  const seen = new Set<string>();
  for (const part of text.split(SPLIT)) {
    const word = part.trim().replace(/\s+/g, " ");
    if (!word) continue;
    const key = word.toLocaleLowerCase();
    if (seen.has(key)) continue;
    seen.add(key);
    out.push(word);
  }
  return out;
}

export function formatKeywords(words: string[]): string {
  return words.join("、");
}

export default function KeywordEditor({
  keywords,
  disabled,
  onSave,
  label = "只處理標題含這些關鍵字",
}: {
  keywords: string[];
  disabled?: boolean;
  onSave: (keywords: string[]) => Promise<void> | void;
  label?: string;
}) {
  const saved = formatKeywords(keywords ?? []);
  const [draft, setDraft] = useState(saved);

  useEffect(() => {
    setDraft(saved);
  }, [saved]);

  async function commit() {
    const next = parseKeywords(draft);
    const formatted = formatKeywords(next);
    if (formatted === saved) {
      setDraft(saved);
      return;
    }
    setDraft(formatted);
    await onSave(next);
  }

  return (
    <label className="keyword-line" title="只影響之後的新片。標題含其中一個詞才會自動轉逐字稿；空白表示這個頻道全部都收。">
      只收標題含
      <input
        value={draft}
        disabled={disabled}
        placeholder="空白＝全部，例：陳嘉偉"
        aria-label={label}
        onChange={(e) => setDraft(e.target.value)}
        onBlur={() => void commit()}
        onKeyDown={(e) => {
          if (e.key === "Enter") {
            e.preventDefault();
            (e.currentTarget as HTMLInputElement).blur();
          }
        }}
      />
    </label>
  );
}
