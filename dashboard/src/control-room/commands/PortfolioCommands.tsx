import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "../../lib/toast";
import ContextDrawer from "../shell/ContextDrawer";
import {
  useAnalyzeProgress,
  useDeskState,
  useScanStatus,
  useStatusVector,
} from "../lib/hooks";
import { crApi } from "../lib/api";
import { age } from "../lib/format";
import { to, type AnalysisMode } from "../router";
import { play } from "../../lib/sounds";

const MODE_LABEL: Record<AnalysisMode, string> = {
  full: "Full",
  buys_only: "Buys Only",
  sells_only: "Sells Only",
};

function sourceTime(value: string | null | undefined): string {
  if (!value) return "not recorded";
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return value;
  const seconds = Math.max(0, Math.floor((Date.now() - parsed.getTime()) / 1000));
  return `${age(seconds)} ago · ${parsed.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}`;
}

async function refreshPortfolioQueries(
  queryClient: ReturnType<typeof useQueryClient>,
  pid: string,
) {
  await Promise.all([
    queryClient.invalidateQueries({ queryKey: ["cr", "state", pid] }),
    queryClient.invalidateQueries({ queryKey: ["cr", "overview"] }),
    queryClient.invalidateQueries({ queryKey: ["cr", "status-vector"] }),
    queryClient.invalidateQueries({ queryKey: ["cr", "obligations"] }),
    queryClient.invalidateQueries({ queryKey: ["cr", "risk", pid] }),
    queryClient.invalidateQueries({ queryKey: ["cr", "warnings", pid] }),
    queryClient.invalidateQueries({ queryKey: ["cr", "operations"] }),
  ]);
}

export default function PortfolioCommands({
  pid,
  portfolioName,
}: {
  pid: string;
  portfolioName: string;
}) {
  const queryClient = useQueryClient();
  const state = useDeskState(pid);
  const scan = useScanStatus(pid);
  const vector = useStatusVector();
  const [analysisMode, setAnalysisMode] = useState<AnalysisMode>("full");
  const progress = useAnalyzeProgress(pid, true, analysisMode);
  const [modeMenuOpen, setModeMenuOpen] = useState(false);

  const deskStatus = vector.data?.desks.find((desk) => desk.portfolio_id === pid);
  const analyzing = deskStatus?.analyzing || progress.data?.status === "running";
  const scanning = scan.data?.status === "running";

  const updateMutation = useMutation({
    mutationFn: () => crApi.updatePrices(pid),
    onSuccess: async (result) => {
      await refreshPortfolioQueries(queryClient, pid);
      if (result.price_failures?.length) {
        toast.error(
          "Prices updated with exceptions",
          `No fresh quote for ${result.price_failures.join(", ")}.`,
        );
      } else {
        toast.success("Prices updated", `${portfolioName} now reflects the latest fetched book.`);
      }
    },
  });

  const scanMutation = useMutation({
    mutationFn: () => crApi.scan(pid),
    onSuccess: async () => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["cr", "scan-status", pid] }),
        queryClient.invalidateQueries({ queryKey: ["cr", "watchlist", pid] }),
        queryClient.invalidateQueries({ queryKey: ["cr", "fleet-health"] }),
      ]);
      toast.info("Scan started", `${portfolioName} is rebuilding its candidate board.`);
    },
  });

  const launchAnalysis = (mode: AnalysisMode) => {
    if (analyzing) return;
    play("analyzeIgnition");
    setAnalysisMode(mode);
    setModeMenuOpen(false);
    const launchMs = Date.now();
    const analysisRequest = crApi.analyze(pid, mode, true);
    window.location.hash = to.observatory(pid, "launching", mode, launchMs).slice(1);
    void analysisRequest
      .then(async () => {
        await Promise.all([
          queryClient.invalidateQueries({ queryKey: ["cr", "pending", pid, mode] }),
          queryClient.invalidateQueries({ queryKey: ["cr", "analyze-progress", pid, mode] }),
          queryClient.invalidateQueries({ queryKey: ["cr", "status-vector"] }),
          queryClient.invalidateQueries({ queryKey: ["cr", "obligations"] }),
        ]);
      })
      .catch((error) => {
        play("analyzeError");
        toast.error(
          `${MODE_LABEL[mode]} Analyze failed`,
          error instanceof Error ? error.message : String(error),
        );
        window.location.hash = to.commands(pid).slice(1);
      });
  };

  const updateFailures = updateMutation.data?.price_failures ?? [];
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
            disabled={!!analyzing}
            onClick={() => launchAnalysis("full")}
          >
            {analyzing ? "Analysis running…" : "Full Analyze"}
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
            {updateFailures.length ? (
              <div className="command-inline-error">
                Updated with exceptions: {updateFailures.join(", ")}
              </div>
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
          <span><b>Portfolio Lifecycle</b><small>Create, fork, pause, resume, promote, or retire at Fleet level.</small></span>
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
