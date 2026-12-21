// Health tab: strategy health, risk, posture and what needs attention, from the intelligence brief.
import { pct } from "../../lib/format";
import { useIntelligenceBrief } from "../../lib/hooks";
import { actionableRecommendations, componentUnavailable, finiteScore, healthUnavailable, riskLevelLabel, riskUnavailable } from "../../lib/healthScores";
import { sectorCss } from "../engine/scene";
import { ScoreBar, SourceError, Stat } from "./common";
import { titleWords } from "./text";

export default function HealthTab({ pid }: { pid: string }) {
  const q = useIntelligenceBrief(pid);
  const brief = q.data;
  if (q.isLoading) return <section className="lm-sec"><h2>Health</h2><p className="lm-empty">Reading the current performance and risk record…</p></section>;
  if (q.isError || !brief || brief.error)
    return (
      <section className="lm-sec">
        <h2>Health</h2>
        <SourceError title="Health Source Unavailable" error={q.error ?? (brief?.error ? new Error(brief.error) : undefined)} onRetry={() => q.refetch()} />
      </section>
    );
  // A null score keeps the rest of the payload (diagnosis, components, recommendations) on screen.
  const health = brief.health ?? null;
  const risk = brief.risk ?? null;
  const healthScore = finiteScore(health?.score);
  const riskScore = finiteScore(risk?.overall_score);
  const healthWhy = healthUnavailable(health);
  const riskWhy = riskUnavailable(risk);
  const metrics = brief.metrics;
  const sectors = Object.entries(brief.sector_breakdown ?? {})
    .filter(([n, v]) => n !== "nan" && Number.isFinite(v.pct))
    .sort((a, b) => b[1].pct - a[1].pct);
  const recs = actionableRecommendations(risk?.recommended_actions, health?.recommendations);
  const warns = brief.warnings ?? [];
  return (
    <section className="lm-sec">
      <h2>Health</h2>
      <div className="lm-stats">
        <Stat value={healthScore == null ? "—" : <>{Math.round(healthScore)} {health?.grade ? <small>{health.grade}</small> : null}</>} label={healthScore == null ? "Strategy Health, Not Graded" : "Strategy Health"} />
        <Stat value={riskScore == null ? "—" : Math.round(riskScore)} label={`Risk Control, ${titleWords(riskLevelLabel(risk))}`} />
        <Stat value={pct(brief.deployed_pct, { sign: false, dp: 0 })} label="Deployed, Of Desk" />
        <Stat value={pct(brief.top3_concentration_pct, { sign: false, dp: 0 })} label="Top 3, Of Desk" />
        <Stat value={metrics?.current_drawdown_pct == null ? "—" : pct(metrics.current_drawdown_pct)} label="Drawdown" />
        <Stat value={metrics?.volatility_annual == null ? "—" : pct(metrics.volatility_annual, { sign: false, dp: 1 })} label="Volatility" />
        <Stat value={brief.positions_near_stop?.length ?? 0} label="Positions Near Stop" />
      </div>
      {health?.diagnosis ? <p className="lm-quote">{health.diagnosis}</p> : null}
      {healthWhy && !health?.diagnosis ? <p className="lm-empty">{healthWhy}</p> : null}
      <h3>Needs Attention</h3>
      {warns.length || recs.length ? (
        <>
          {warns.map((w) => (
            <p key={w.id} className="lm-warn">
              <b>{w.title}</b> {w.description}
            </p>
          ))}
          {recs.map((r) => (
            <p key={r} className="lm-warn">
              <b>Recommended</b> {r}
            </p>
          ))}
        </>
      ) : (
        <p className="lm-empty">Nothing needs attention on this desk.</p>
      )}
      <h3>Sector Allocation, Of Invested</h3>
      {sectors.length ? (
        <>
          <div className="lm-stack" role="img" aria-label="Sector allocation">
            {sectors.map(([k, v]) => (
              <i key={k} style={{ flex: Math.max(v.pct, 0.5), background: sectorCss(k) }} title={`${k} ${v.pct.toFixed(1)}%`} />
            ))}
          </div>
          <div className="lm-secs">
            {sectors.map(([k, v]) => (
              <span key={k} style={{ color: sectorCss(k) }}>
                {k} {v.pct.toFixed(0)}%, {v.count}
              </span>
            ))}
          </div>
        </>
      ) : (
        <p className="lm-empty">No positions to allocate.</p>
      )}
      <div className="lm-two">
        <div>
          <h3>Strategy Health</h3>
          {(health?.components ?? []).map((c) => <ScoreBar key={c.name} name={c.name} score={c.score} grade={c.grade} unavailable={componentUnavailable(c)} />)}
          {!health?.components?.length ? <p className="lm-empty">No components were returned.</p> : null}
          {health?.what_working?.length ? (
            <>
              <h3>Working</h3>
              <ul className="lm-ul">{health.what_working.map((s) => <li key={s}>{s}</li>)}</ul>
            </>
          ) : null}
          {health?.what_struggling?.length ? (
            <>
              <h3>Struggling</h3>
              <ul className="lm-ul">{health.what_struggling.map((s) => <li key={s}>{s}</li>)}</ul>
            </>
          ) : null}
        </div>
        <div>
          <h3>Risk</h3>
          {risk?.narrative ? <p className="lm-lead">{risk.narrative}</p> : null}
          {riskWhy && !risk?.narrative ? <p className="lm-empty">{riskWhy}</p> : null}
          {(risk?.components ?? []).map((c) => <ScoreBar key={c.name} name={c.name} score={c.score} note={c.narrative} unavailable={componentUnavailable(c)} />)}
          {!risk?.components?.length ? <p className="lm-empty">No components were returned.</p> : null}
        </div>
      </div>
    </section>
  );
}
