import { useLibrary } from "../layout/LibraryContext";

export default function CategorySelect({
  value,
  emptyLabel,
  label = "分類",
  disabled = false,
  onChange,
}: {
  value: string;
  emptyLabel: string;
  label?: string;
  disabled?: boolean;
  onChange: (category: string) => void;
}) {
  const { nav } = useLibrary();
  return (
    <select
      aria-label={label}
      value={value}
      disabled={disabled}
      onChange={(e) => onChange(e.target.value)}
    >
      <option value="">{emptyLabel}</option>
      {nav?.categories.map((c) => (
        <option key={c.id} value={c.name}>
          {c.name}
        </option>
      ))}
    </select>
  );
}
