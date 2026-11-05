import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { pct } from "../../lib/format";
import { useAllPortfolios } from "../../lib/hooks";
import { to } from "../../router";
import ContextDrawer from "../../shell/ContextDrawer";
import HirePortfolio from "./HirePortfolio";
import LifecycleRegistry from "./LifecycleRegistry";
import { useBulkOperations } from "./useBulkOperations";
import { bulkCounts, bulkLabel, type BulkKind } from "./state";

type ManagementSection = "bulk" | "hire" | "registry";

const OPERATIONS: Array<{
  kind: BulkKind;
  label: string;
  detail: string;
  warning: string;
}> = [
  {
    kind: "update",
    label: "Update All",
    detail: "Refresh prices and persist each portfolio book snapshot in registry order.",
    warning: "This writes fresh portfolio books and daily snapshots.",
  },
  {
    kind: "scan",
    label: "Scan All",
    detail: "Run discovery sequentially and retain the final candidate count for every portfolio.",
    warning: "This refreshes every active watchlist and may take several minutes per portfolio.",
  },
  {
    kind: "analyze",
    label: "Analyze All",
    detail: "Run each PM sequentially. Proposals flow only to Decision Dock and Trade Review.",
    warning: "This uses the configured PM model and writes proposal batches. It never executes trades.",
  },
];

export default function PortfolioManagement() {
  const queryClient = useQueryClient();
  const all = useAllPortfolios();
  const [chosenSection, setSection] = useState<ManagementSection>("bulk");
  const [forkParentId, setForkParentId] = useState<string | null>(null);
  const {
    job,
    confirmation,
    portfolios,
    request,
    cancelConfirmation,
    confirm,
    clearCompleted,
  } = useBulkOperations();
  const counts = bulkCounts(job);
  const busy = job?.status === "running";
  const current = job?.results.find((result) => result.id === job.currentId);
  const confirmOperation = OPERATIONS.find((operation) => operation.kind === confirmation);
  // A pending confirmation (from the top bar's Update all too) always shows;
  // leaving for another section cancels it.
  const section = confirmation ? "bulk" : chosenSection;

  const refreshManagement = async () => {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ["cr", "portfolios"] }),
      queryClient.invalidateQueries({ queryKey: ["cr", "portfolios", "all"] }),
      queryClient.invalidateQueries({ queryKey: ["cr", "overview"] }),
      queryClient.invalidateQueries({ queryKey: ["cr", "status-vector"] }),
      queryClient.invalidateQueries({ queryKey: ["cr", "obligations"] }),
      queryClient.invalidateQueries({ queryKey: ["cr", "fleet-health"] }),
    ]);
  };

  const openFreshHire = () => {
    cancelConfirmation();
    setForkParentId(null);
    setSection("hire");
  };

  const openRegistry = () => {
    cancelConfirmation();
    setSection("registry");
  };

  const openFork = (parentId: string) => {
    cancelConfirmation();
    setForkParentId(parentId);
    setSection("hire");
  };

  const meta =
    section === "bulk"
      ? busy
        ? `Live job · ${counts.done}/${counts.total}`
        : "Protected command surface"
      : section === "hire"
        ? "Mandate → review → birth"
        : "Full registry · protected mutations";

  return (
    <ContextDrawer
      eyebrow="Fleet control"
      title="Portfolio Management"
      meta={meta}
      backHref={to.fleet}
      wide
      className="portfolio-management-drawer"
    >
      <nav className="management-local-nav" aria-label="Portfolio management sections">
        <button type="button" className={section === "bulk" ? "on" : ""} onClick={() => setSection("bulk")}>
          Bulk Operations
        </button>
        <button type="button" className={section === "hire" ? "on" : ""} onClick={openFreshHire}>
          New Portfolio
        </button>
        <button type="button" className={section === "registry" ? "on" : ""} onClick={openRegistry}>
          Registry &amp; Lifecycle
        </button>
      </nav>

      {section === "bulk" ? (
        <div className="management-surface">
          <section className="management-command-list" aria-label="Bulk portfolio operations">
            <header>
              <span className="microlabel">Bulk operations</span>
              <h3>{portfolios.length} portfolios in registry order</h3>
              <p>One failure remains visible and never erases successful portfolio results.</p>
            </header>
            {OPERATIONS.map((operation, index) => (
              <div className="management-command" key={operation.kind}>
                <span className="command-index">0{index + 1}</span>
                <div>
                  <b>{operation.label}</b>
                  <p>{operation.detail}</p>
                </div>
                <button disabled={busy || !portfolios.length} onClick={() => request(operation.kind)}>
                  Prepare
                </button>
              </div>
            ))}
          </section>

          {confirmOperation ? (
            <section className="management-confirm" role="alert">
              <span className="led warn pulse" />
              <div>
                <span className="microlabel">Operator confirmation required</span>
                <b>{confirmOperation.label}</b>
                <p>{confirmOperation.warning}</p>
              </div>
              <button className="quiet" onClick={cancelConfirmation}>Cancel</button>
              <button className="armed" onClick={confirm}>Confirm {confirmOperation.label}</button>
            </section>
          ) : null}

          {job ? (
            <section className="bulk-job" aria-live="polite">
              <header>
                <div>
                  <span className="microlabel">{job.status === "running" ? "Job in progress" : "Final result"}</span>
                  <h3>{bulkLabel(job.kind)}</h3>
                </div>
                <div className="bulk-job-progress">
                  <b>{counts.done}/{counts.total}</b>
                  <span>{current ? current.name : job.status === "complete" ? "complete" : "waiting"}</span>
                </div>
                {job.status === "complete" ? <button onClick={clearCompleted}>Dismiss</button> : null}
              </header>
              <div
                className="bulk-progress-track"
                aria-label={`${counts.done} of ${counts.total} portfolios complete`}
              >
                <i style={{ width: `${counts.total ? (counts.done / counts.total) * 100 : 0}%` }} />
              </div>
              <div className="bulk-result-head">
                <span>Portfolio</span><span>Status</span><span>Result</span>
              </div>
              <div className="bulk-results">
                {job.results.map((result) => (
                  <div className={`bulk-result ${result.status}`} key={result.id}>
                    <a href={to.desk(result.id)}>{result.name}</a>
                    <span className="mono">{result.status}</span>
                    <span>{result.error || result.detail || (result.status === "queued" ? "Awaiting registry turn" : "Server operation running")}</span>
                  </div>
                ))}
              </div>
              <footer>
                <span>{counts.succeeded} succeeded</span>
                <span className={counts.failed ? "neg" : ""}>{counts.failed} failed</span>
                <span>{pct(counts.total ? (counts.done / counts.total) * 100 : 0, { sign: false })} complete</span>
              </footer>
            </section>
          ) : (
            <div className="management-idle">
              <span className="led ok" />
              No bulk operation has been started in this Control Room session.
            </div>
          )}

          <section className="management-next-actions">
            <span className="microlabel">Portfolio lifecycle</span>
            <h3>Open, fork, or govern a portfolio</h3>
            <p>Creation and lifecycle changes live in their own reviewed workflows, separate from fleet-wide jobs.</p>
            <div>
              <button type="button" onClick={openFreshHire}>Open New Portfolio →</button>
              <button type="button" onClick={openRegistry}>Open Registry &amp; Lifecycle →</button>
            </div>
          </section>
        </div>
      ) : section === "hire" ? (
        <HirePortfolio
          key={forkParentId ?? "fresh"}
          portfolios={all.data?.portfolios ?? []}
          initialParentId={forkParentId}
          onCreated={() => void refreshManagement()}
        />
      ) : (
        <LifecycleRegistry onFork={openFork} />
      )}
    </ContextDrawer>
  );
}
