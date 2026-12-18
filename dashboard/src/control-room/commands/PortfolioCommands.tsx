import ContextDrawer from "../shell/ContextDrawer";
import { age } from "../lib/format";
import { to, type AnalysisMode } from "../router";
import { play } from "../../lib/sounds";
import { MODE_LABEL, usePortfolioCommandActions, watchAnalysis } from "./usePortfolioCommandActions";

function sourceTime(value: string | null | undefined): string {
  if (!value) return "not recorded";
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return value;
  const seconds = Math.max(0, Math.floor((Date.now() - parsed.getTime()) / 1000));
  return `${age(seconds)} ago · ${parsed.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}`;
}

export default function PortfolioCommands({
  pid,
  portfolioName,
}: {
  pid: string;
  portfolioName: string;
}) {
  const {
    state,
    scan,
    analysisMode,
    progress,
    modeMenuOpen,
    setModeMenuOpen,
    analyzing,
    scanning,
    updateMutation,
    scanMutation,
    launchAnalysis,
  } = usePortfolioCommandActions(pid, portfolioName);

  const lastUpdate = updateMutation.data?.price_update;
  const scanError =
    scan.data?.status === "error"
      ? scan.data.error || scan.data.message || "The scan did not complete."
      : null;

  return (
    <ContextDrawer
      eyebrow="Portfolio command surface"
      title={portfolioName}
      meta={pid}
      backHref={to.desk(pid)}
      wide
      className="portfolio-command-drawer"
    >
      <div className="command-intro">
        <span className="led ok" aria-hidden="true" />
        <div>
          <b>Operator controls</b>
          <p>
            Routine book maintenance and decision formation. Execute remains inside Trade Review,
            after proposal decisions and feasibility checks.
          </p>
        </div>
      </div>

      <section className="command-section" aria-labelledby="analysis-command-title">
        <div className="command-section-head">
          <div>
            <span className="microlabel">Decision formation</span>
            <h3 id="analysis-command-title">Analyze in the Observatory</h3>
          </div>
          <span className={`command-state ${analyzing ? "running" : ""}`}>
            {analyzing ? "RUNNING" : "READY"}
          </span>
        </div>
        <p className="command-copy">
          Starts a real PM analysis and routes immediately to its live deliberation stream. Nothing
          trades; proposals land in Trade Review.
        </p>
        <div className="analyze-launch">
          <button
            type="button"
            className="command-primary"
            onClick={() => (analyzing ? watchAnalysis(pid) : launchAnalysis("full"))}
          >
            {analyzing ? "Watch" : "Full Analyze"}
          </button>
          <button
            type="button"
            className="command-mode-trigger"
            aria-haspopup="menu"
            aria-expanded={modeMenuOpen}
            onClick={() => setModeMenuOpen((open) => !open)}
          >
            Mode ▾
          </button>
          {modeMenuOpen ? (
            <div className="command-mode-menu" role="menu" aria-label="Analyze mode">
              {(["full", "buys_only", "sells_only"] as AnalysisMode[]).map((mode) => (
                <button
                  key={mode}
                  type="button"
                  role="menuitem"
                  onClick={() => launchAnalysis(mode)}
                >
                  <b>{MODE_LABEL[mode]}</b>
                  <span>
                    {mode === "full"
                      ? "Evaluate the held book and new opportunities."
                      : mode === "buys_only"
                        ? "Propose buys with current cash; no sell decisions."
                        : "Evaluate held positions; no new buys."}
                  </span>
                </button>
              ))}
            </div>
          ) : null}
        </div>
        <div className="command-freshness">
          <span>Selected slot</span>
          <b>{MODE_LABEL[analysisMode]}</b>
          <span>Server status</span>
          <b>{progress.data?.status ?? "idle"}</b>
        </div>
      </section>

      <section className="command-section" aria-labelledby="maintenance-command-title">
        <div className="command-section-head">
          <div>
            <span className="microlabel">Book maintenance</span>
            <h3 id="maintenance-command-title">Refresh market state</h3>
          </div>
        </div>
        <div className="command-action-grid">
          <article>
            <div className="command-action-title">
              <h4>Update Prices</h4>
              <span className={updateMutation.isPending ? "running" : ""}>
                {updateMutation.isPending ? "FETCHING" : "BOOK"}
              </span>
            </div>
            <p>Fetch quotes, persist the guarded book update, and record today’s snapshot.</p>
            <dl>
              <div><dt>Current freshness</dt><dd>{sourceTime(state.data?.timestamp)}</dd></div>
              <div><dt>Quote exceptions</dt><dd>{state.data?.price_failures?.length ?? 0}</dd></div>
            </dl>
            {lastUpdate?.kept.length ? (
              <div className="command-inline-error">Updated With Exceptions: {lastUpdate.message}</div>
            ) : lastUpdate?.message ? (
              <p className="command-last-update">Last Update: {lastUpdate.message}</p>
            ) : null}
            <button
              type="button"
              disabled={updateMutation.isPending}
              onClick={() => {
                play("update");
                updateMutation.mutate();
              }}
            >
              {updateMutation.isPending ? "Updating…" : "Update Prices"}
            </button>
          </article>
          <article>
            <div className="command-action-title">
              <h4>Scan</h4>
              <span className={scanning ? "running" : scanError ? "fault" : ""}>
                {scanning ? "RUNNING" : scanError ? "ERROR" : "BOARD"}
              </span>
            </div>
            <p>Rebuild the candidate board from the portfolio’s configured universe and filters.</p>
            <dl>
              <div><dt>Last completed</dt><dd>{sourceTime(scan.data?.finished_at || scan.data?.last_scanned)}</dd></div>
              <div><dt>Status</dt><dd>{scan.data?.status ?? "unknown"}</dd></div>
            </dl>
            {scanError ? <div className="command-inline-error">{scanError}</div> : null}
            <button
              type="button"
              disabled={scanning || scanMutation.isPending}
              onClick={() => {
                play("scan");
                scanMutation.mutate();
              }}
            >
              {scanning || scanMutation.isPending ? "Scanning…" : "Start Scan"}
            </button>
          </article>
        </div>
      </section>

      <section className="command-section command-destinations" aria-labelledby="portfolio-tools-title">
        <div className="command-section-head">
          <div>
            <span className="microlabel">Protected workflows</span>
            <h3 id="portfolio-tools-title">Portfolio tools</h3>
          </div>
        </div>
        <a href={to.manualTrade(pid, "buy")}>
          <span><b>Manual Trade</b><small>Operator-initiated Buy or Sell with review and confirmation.</small></span>
          <i>Open →</i>
        </a>
        <a href={to.settings(pid)}>
          <span><b>Settings</b><small>Strategy DNA, construction, risk, model, and discovery controls.</small></span>
          <i>Open →</i>
        </a>
        <a href={to.fleetManage}>
          <span><b>Portfolio Lifecycle</b><small>Create, fork, pause, resume, promote, or delete at Fleet level.</small></span>
          <i>Fleet →</i>
        </a>
      </section>

      <div className="command-emergency-gate">
        <span className="microlabel">Separated emergency boundary</span>
        <p>Close Every Position is deliberately kept outside routine commands.</p>
        <a href={to.emergency(pid)}>Open Emergency Actions →</a>
      </div>
    </ContextDrawer>
  );
}
