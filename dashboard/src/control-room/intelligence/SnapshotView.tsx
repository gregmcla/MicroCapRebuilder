import { pct, sgn } from "../lib/format";
import { useIntelligenceBrief } from "../lib/hooks";
import { vsBenchmarkLabel } from "../lib/vsBenchmark";
import {
  actionableRecommendations,
  componentUnavailable,
  finiteScore,
  healthGradeLabel,
  healthUnavailable,
  pivotLabel,
  riskLevelLabel,
  riskUnavailable,
} from "../lib/healthScores";
import { to } from "../router";

function scoreTone(score: number | null | undefined): string {
  if (score == null) return "";
  if (score >= 70) return "good";
  if (score >= 40) return "warn";
  return "bad";
}

export default function SnapshotView({ pid }: { pid: string }) {
  const query = useIntelligenceBrief(pid);
  const brief = query.data;
  // A null score keeps the rest of the payload (diagnosis, components, recommendations) on screen.
  const health = brief?.health ?? null;
  const risk = brief?.risk ?? null;
  const healthScore = finiteScore(health?.score);
  const riskScore = finiteScore(risk?.overall_score);
  const healthWhy = healthUnavailable(health);
  const riskWhy = riskUnavailable(risk);
  const actions = actionableRecommendations(risk?.recommended_actions, health?.recommendations);
  const metrics = brief?.metrics;
  const sectors = Object.entries(brief?.sector_breakdown ?? {})
    .filter(([name, item]) => name !== "nan" && Number.isFinite(item.pct))
    .sort((a, b) => b[1].pct - a[1].pct);

  if (query.isLoading) {
    return <div className="intel-state">Reading the current performance and risk record…</div>;
  }
  if (query.isError || !brief) {
    return (
      <div className="intel-state error">
        <b>Portfolio intelligence unavailable</b>
        <span>{query.error instanceof Error ? query.error.message : "Unknown source error"}</span>
        <button type="button" onClick={() => query.refetch()}>Retry source</button>
      </div>
    );
  }
  if (brief.error) {
    return <div className="intel-state error"><b>Portfolio intelligence unavailable</b><span>{brief.error}</span></div>;
  }

  return (
    <div className="intel-view snapshot-view">
      <section className="intel-hero">
        <div>
          <span className="microlabel">Strategy health</span>
          <strong className={scoreTone(healthScore)}>
            {healthScore == null ? "—" : Math.round(healthScore)}
          </strong>
          <b>{healthGradeLabel(health)}</b>
          <small>{healthWhy ?? health?.grade_description ?? ""}</small>
        </div>
        <div>
          <span className="microlabel">Risk control</span>
          <strong className={scoreTone(riskScore)}>
            {riskScore == null ? "—" : Math.round(riskScore)}
          </strong>
          <b>{riskLevelLabel(risk)}</b>
          <small>{riskWhy ?? "Higher score means stronger control"}</small>
        </div>
        <div>
          <span className="microlabel">Total return</span>
          <strong className={sgn(brief.total_return_pct)}>{pct(brief.total_return_pct)}</strong>
          <b>{metrics?.days_tracked == null ? "Recorded history" : `${metrics.days_tracked} days tracked`}</b>
          <small>{metrics?.benchmark_return_pct == null ? "Benchmark unavailable" : `${pct(metrics.benchmark_return_pct)} benchmark`}</small>
        </div>
        <div>
          <span className="microlabel">{vsBenchmarkLabel(metrics)}</span>
          <strong className={metrics?.alpha_pct == null ? "" : sgn(metrics.alpha_pct)}>
            {metrics?.alpha_pct == null ? "—" : pct(metrics.alpha_pct)}
          </strong>
          <b>{brief.regime ?? "Regime unavailable"}</b>
          <small>{metrics?.sharpe_ratio == null ? "Sharpe unavailable" : `${metrics.sharpe_ratio.toFixed(2)} Sharpe`}</small>
        </div>
      </section>

      <section className="intel-snapshot-grid">
        <article className="intel-panel health-panel">
          <header>
            <span className="microlabel">Health assessment</span>
            <span>{pivotLabel(health)}</span>
          </header>
          <p className="intel-lede">{health?.diagnosis ?? "No health diagnosis supplied."}</p>
          <div className="health-components">
            {(health?.components ?? []).map((component) => {
              const why = componentUnavailable(component);
              const score = finiteScore(component.score);
              if (why || score == null) {
                return (
                  <div key={component.name} className="no-data">
                    <span>{component.name}</span>
                    <small className="reason">{why}</small>
                  </div>
                );
              }
              return (
                <div key={component.name}>
                  <span>{component.name}</span>
                  <i><b style={{ width: `${Math.max(0, Math.min(100, score))}%` }} /></i>
                  <strong>{Math.round(score)}</strong>
                  <small>{component.grade}</small>
                </div>
              );
            })}
          </div>
          <div className="health-evidence">
            <div>
              <span className="microlabel">Working</span>
              {(health?.what_working ?? []).slice(0, 4).map((item) => <p key={item}>+ {item}</p>)}
            </div>
            <div>
              <span className="microlabel">Struggling</span>
              {(health?.what_struggling ?? []).slice(0, 4).map((item) => <p key={item}>− {item}</p>)}
            </div>
          </div>
        </article>

        <article className="intel-panel posture-panel">
          <header><span className="microlabel">Current posture</span><span>LIVE AGGREGATE</span></header>
          <div className="posture-facts">
            <div><span>Deployed</span><b>{pct(brief.deployed_pct, { sign: false })}</b></div>
            <div><span>Cash</span><b>{pct(brief.cash_pct, { sign: false })}</b></div>
            <div><span>Top 3 of desk</span><b>{pct(brief.top3_concentration_pct, { sign: false })}</b></div>
            <div><span>Positions</span><b>{brief.num_positions}</b></div>
            <div><span>Drawdown</span><b className={metrics?.current_drawdown_pct == null ? undefined : "bad"}>{metrics?.current_drawdown_pct == null ? "—" : pct(metrics.current_drawdown_pct)}</b></div>
            <div><span>Volatility</span><b>{metrics?.volatility_annual == null ? "—" : pct(metrics.volatility_annual, { sign: false })}</b></div>
          </div>
          <div className="near-stop">
            <span className="microlabel">Positions near stop</span>
            <div>
              {brief.positions_near_stop?.length
                ? brief.positions_near_stop.map((ticker) => (
                    <a key={ticker} href={to.position(pid, ticker)}>{ticker}</a>
                  ))
                : <span>None identified by the current risk source</span>}
            </div>
          </div>
          <a className="intel-inline-link" href={to.history(pid)}>Open full performance history →</a>
        </article>

        <article className="intel-panel risk-panel">
          <header><span className="microlabel">Risk components</span><span>{riskLevelLabel(risk)}</span></header>
          <p className="intel-lede">{risk?.narrative ?? "No risk narrative supplied."}</p>
          <div className="risk-components">
            {(risk?.components ?? []).map((component) => {
              const why = componentUnavailable(component);
              const score = finiteScore(component.score);
              if (why || score == null) {
                return (
                  <div key={component.name} className="no-data">
                    <span>{component.name}</span>
                    <small>{why}</small>
                  </div>
                );
              }
              return (
                <div key={component.name} className={component.status.toLowerCase()}>
                  <span>{component.name}</span>
                  <b>{Math.round(score)}</b>
                  <small>{component.narrative}</small>
                </div>
              );
            })}
          </div>
        </article>

        <article className="intel-panel sector-panel">
          <header><span className="microlabel">Sector allocation, of invested</span><span>{sectors.length} CLASSIFIED</span></header>
          <div className="sector-bars">
            {sectors.map(([name, item]) => (
              <div key={name}>
                <span>{name}</span>
                <i><b style={{ width: `${Math.min(100, item.pct * 2.5)}%` }} /></i>
                <strong>{item.pct.toFixed(1)}%</strong>
                <small>{item.count}</small>
              </div>
            ))}
          </div>
        </article>
      </section>

      <section className="intel-bottom-grid">
        <article className="intel-panel">
          <header><span className="microlabel">Warnings</span><span>{brief.warnings?.length ?? 0} ACTIVE</span></header>
          <div className="warning-records">
            {brief.warnings?.length ? brief.warnings.map((warning) => (
              <div key={warning.id} className={warning.severity}>
                <b>{warning.title}</b>
                <span>{warning.description}</span>
                <small>{warning.action_suggestion}</small>
              </div>
            )) : <p className="intel-empty">No active warnings were returned.</p>}
          </div>
        </article>
        <article className="intel-panel">
          <header><span className="microlabel">Recommended actions</span><span>SOURCE-PRODUCED</span></header>
          {actions.length ? (
            <ol className="recommendation-list">{actions.map((item) => <li key={item}>{item}</li>)}</ol>
          ) : (
            <p className="intel-empty">The sources recommend no actions.</p>
          )}
        </article>
      </section>
    </div>
  );
}
