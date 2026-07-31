export type CollectionView = "ledger" | "cards";

export function ViewSwitcher({
  value,
  onChange,
  label,
}: {
  value: CollectionView;
  onChange: (value: CollectionView) => void;
  label: string;
}) {
  return (
    <div className="view-switcher" role="group" aria-label={label}>
      {(["ledger", "cards"] as const).map((option) => (
        <button
          key={option}
          type="button"
          className={value === option ? "on" : ""}
          aria-pressed={value === option}
          onClick={() => onChange(option)}
        >
          {option[0].toUpperCase() + option.slice(1)}
        </button>
      ))}
    </div>
  );
}
