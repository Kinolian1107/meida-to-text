import { Link, useSearchParams } from "react-router-dom";
import AccountsSection from "./AccountsSection";
import CategoriesSection from "./CategoriesSection";
import PromptsSection from "./PromptsSection";
import SubscriptionsSection from "./SubscriptionsSection";

const SECTIONS = [
  { id: "categories", label: "分類", Section: CategoriesSection },
  { id: "subscriptions", label: "訂閱", Section: SubscriptionsSection },
  { id: "prompts", label: "Prompt", Section: PromptsSection },
  { id: "accounts", label: "帳號", Section: AccountsSection },
];

export default function SettingsPage() {
  const [params] = useSearchParams();
  const current = SECTIONS.find((s) => s.id === params.get("s")) ?? SECTIONS[0];
  return (
    <main className="page">
      <h1>設定</h1>
      <div className="reader-tabs">
        {SECTIONS.map(({ id, label }) => (
          <Link
            key={id}
            to={`/settings?s=${id}`}
            aria-current={id === current.id ? "page" : undefined}
          >
            {label}
          </Link>
        ))}
      </div>
      <current.Section />
    </main>
  );
}
