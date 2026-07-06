/**
 * JournalTab — the PM's mind, on the record.
 *
 * The allocator rewrites its journal wholesale after each analyze, so the
 * append-only history is the PM's thinking evolving version by version.
 * This tab shows the current journal and a scrubber over every prior
 * version — read-only by design: humans read the journal, only the PM
 * writes it.
 */
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../lib/api";
import { usePortfolioStore } from "../lib/store";
import { usePortfolios } from "../hooks/usePortfolios";

const mono: React.CSSProperties = { fontFamily: "var(--font-mono)" };

export default function JournalTab({ portfolioId: pidProp }: { portfolioId?: string } = {}) {
  const storePortfolioId = usePortfolioStore((s) => s.activePortfolioId);
  const portfolioId = pidProp || storePortfolioId;
  const { data: portfolios } = usePortfolios();
  const status = portfolios?.portfolios.find((p) => p.id === portfolioId)?.status;

  const { data, isLoading, error } = useQuery({
    queryKey: ["journal", portfolioId],
    queryFn: () => api.getJournal(portfolioId),
    enabled: !!portfolioId && portfolioId !== "overview",
    refetchInterval: 60_000,
  });

  // Scrubber position: null = live (current journal), otherwise a history index.
  const [versionIdx, setVersionIdx] = useState<number | null>(null);

  if (portfolioId === "overview") {
    return (
      <div className="p-4" style={{ fontSize: 12, color: "var(--text-1)" }}>
        Select a portfolio to read its PM's journal.
      </div>
    );
  }
  if (isLoading) {
    return <div className="p-4" style={{ ...mono, fontSize: 11, color: "var(--text-1)" }}>reading the journal…</div>;
  }
  if (error || !data) {
    return <div className="p-4" style={{ ...mono, fontSize: 11, color: "var(--color-loss, #ff5c5c)" }}>journal unavailable</div>;
  }

  const versions = data.versions ?? [];
  const live = versionIdx === null;
  const shown = live ? data.content : versions[versionIdx!]?.content ?? null;
  const shownMeta = live
    ? versions.length > 0
      ? `current · last updated ${versions[versions.length - 1].ts.replace("T", " ")} by ${versions[versions.length - 1].source}`
      : "current"
    : `version ${versionIdx! + 1}/${versions.length} · ${versions[versionIdx!]?.ts.replace("T", " ")} · ${versions[versionIdx!]?.source}`;

  return (
    <div className="flex flex-col h-full" style={{ minHeight: 0 }}>
      {status === "incubating" && (
        <div
          className="mx-3 mt-3 px-3 py-2 rounded"
          style={{
            ...mono,
            fontSize: 10,
            letterSpacing: "0.08em",
            color: "var(--accent)",
            background: "rgba(124,92,252,0.10)",
            border: "1px solid var(--accent-border)",
          }}
        >
          INCUBATING — this journal is an audition. The desk analyzes and reflects daily;
          nothing executes until promoted.
        </div>
      )}

      {/* scrubber */}
      {versions.length > 0 && (
        <div className="flex items-center gap-3 px-3 pt-3">
          <input
            type="range"
            min={0}
            max={versions.length}
            value={live ? versions.length : versionIdx!}
            onChange={(e) => {
              const v = Number(e.target.value);
              setVersionIdx(v >= versions.length ? null : v);
            }}
            className="flex-1"
            style={{ accentColor: "var(--accent)" }}
            aria-label="Journal version"
          />
          <button
            onClick={() => setVersionIdx(null)}
            disabled={live}
            style={{
              ...mono,
              fontSize: 9,
              letterSpacing: "0.1em",
              color: live ? "var(--text-1)" : "var(--accent)",
              border: "1px solid var(--border-1)",
              borderRadius: 3,
              padding: "2px 8px",
              opacity: live ? 0.5 : 1,
            }}
          >
            LATEST
          </button>
        </div>
      )}
      <div className="px-3 pt-1" style={{ ...mono, fontSize: 9.5, color: "var(--text-1)" }}>
        {shownMeta}
        {data.total_versions > versions.length && (
          <span> · showing last {versions.length} of {data.total_versions} versions</span>
        )}
      </div>

      {/* the journal itself */}
      <div className="flex-1 overflow-y-auto px-4 py-3" style={{ minHeight: 0 }}>
        {shown ? (
          <div
            style={{
              ...mono,
              fontSize: 12,
              lineHeight: 1.75,
              color: "var(--text-3)",
              whiteSpace: "pre-wrap",
              opacity: live ? 1 : 0.85,
            }}
          >
            {shown}
          </div>
        ) : (
          <div style={{ fontSize: 12, color: "var(--text-1)", lineHeight: 1.7 }}>
            No journal yet. The PM writes entry #1 at birth ("MANDATE RECEIVED") and
            reflects after every analyze — run one and come back.
          </div>
        )}
      </div>
    </div>
  );
}
