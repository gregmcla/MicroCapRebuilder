/** A small market-state indicator: a dot and two words, the ET time on hover. */
import { useOverview } from "../lib/hooks";

function etShort(): string {
  return (
    new Intl.DateTimeFormat("en-US", { timeZone: "America/New_York", hour12: false, hour: "2-digit", minute: "2-digit" }).format(
      new Date(),
    ) + " ET"
  );
}

export default function MarketState({ className = "" }: { className?: string }) {
  const { data: overview } = useOverview();
  const open = overview?.session_status === "regular_hours";
  return (
    <span className={`mktstate ${open ? "open" : "closed"} ${className}`.trim()} title={`Market ${open ? "open" : "closed"} · ${etShort()}`}>
      <i aria-hidden="true" />
      {open ? "Market Open" : "Market Closed"}
    </span>
  );
}
