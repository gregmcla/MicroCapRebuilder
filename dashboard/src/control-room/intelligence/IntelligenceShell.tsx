import type { IntelligenceSection } from "../router";
import { to } from "../router";
import ContextDrawer from "../shell/ContextDrawer";
import LearningView from "./LearningView";
import RecordView from "./RecordView";
import SnapshotView from "./SnapshotView";

const LABELS: Record<IntelligenceSection, { title: string; note: string }> = {
  snapshot: {
    title: "Snapshot",
    note: "Current performance, health, risk, warnings, and concentration.",
  },
  learning: {
    title: "Learning",
    note: "Measured factors, behavioral DNA, governed observations, and lineage.",
  },
  record: {
    title: "Record",
    note: "Completed-trade reviews and proposal-level decision evidence.",
  },
};

export default function IntelligenceShell({
  pid,
  portfolioName,
  section,
  ticker,
  trace,
  backHref,
  phone = false,
}: {
  pid: string;
  portfolioName: string;
  section: IntelligenceSection;
  ticker?: string | null;
  trace?: string | null;
  backHref: string;
  phone?: boolean;
}) {
  if (phone) {
    // One page on a phone: the three sections stacked, no tab row.
    return (
      <ContextDrawer eyebrow="Portfolio intelligence" title={portfolioName} backHref={backHref} wide className="intelligence-drawer phone-intel">
        <h3 className="phone-intel-head">Snapshot</h3>
        <SnapshotView pid={pid} />
        <h3 className="phone-intel-head">Learning</h3>
        <LearningView pid={pid} ticker={ticker} />
        <h3 className="phone-intel-head">Record</h3>
        <RecordView pid={pid} ticker={ticker} traceId={trace} />
      </ContextDrawer>
    );
  }
  return (
    <ContextDrawer
      eyebrow="Portfolio intelligence"
      title={`${portfolioName} — ${LABELS[section].title}`}
      meta={section === "learning" ? "Evidence And Lessons" : "Read-only evidence"}
      backHref={backHref}
      wide
      className="intelligence-drawer"
    >
      <nav className="drawer-tabs intelligence-tabs" aria-label="Intelligence section">
        {(["snapshot", "learning", "record"] as IntelligenceSection[]).map((item) => (
          <a
            key={item}
            className={item === section ? "on" : ""}
            href={to.intelligence(pid, item, {
              ticker: item === "learning" || item === "record" ? ticker : null,
              trace: item === "record" ? trace : null,
            })}
            aria-current={item === section ? "page" : undefined}
          >
            <b>{LABELS[item].title}</b>
            <span>{LABELS[item].note}</span>
          </a>
        ))}
      </nav>
      <div className="intelligence-source-note">
        <span>Claims remain separated by source; unavailable evidence stays unavailable.</span>
        <span>No generated advice or chat surface.</span>
      </div>
      {section === "snapshot" ? (
        <SnapshotView pid={pid} />
      ) : section === "learning" ? (
        <LearningView pid={pid} ticker={ticker} />
      ) : (
        <RecordView pid={pid} ticker={ticker} traceId={trace} />
      )}
    </ContextDrawer>
  );
}
