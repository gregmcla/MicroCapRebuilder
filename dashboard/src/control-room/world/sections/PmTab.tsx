// The PM tab: who it is and what it has learned. Strategy DNA is shown here and edited only in Settings.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { DNA_AXES, type DnaAxis, type DnaGenome } from "../../../lib/types";
import { crApi } from "../../lib/api";
import { pct, usd } from "../../lib/format";
import { useDeskState, useDnaProfile, useFactorEfficacy, useIntelligenceBrief, usePmModels, usePortfolioConfig } from "../../lib/hooks";
import { mergeFactorRows } from "../../intelligence/derive";
import { STATUS_LABEL, lessonAction, lessonFacts, mergeLessons, reachCount } from "../../intelligence/lessons";
import { SourceError, Stat } from "./common";
import { titleWords } from "./text";

const AXIS_SHORT: Record<string, string> = {
  regime_sensitivity: "Regime",
  drawdown_discipline: "Discipline",
  catalyst_hunting: "Catalysts",
  momentum_bias: "Momentum",
  quality_bias: "Quality",
};

function Radar({ stated, measured }: { stated: DnaGenome; measured: DnaGenome }) {
  const S = 360;
  const c = S / 2;
  const R = 128;
  const n = DNA_AXES.length;
  const pt = (v: number, i: number, r = R): [number, number] => {
    const a = -Math.PI / 2 + (i / n) * Math.PI * 2;
    const q = (Math.max(0, Math.min(100, v)) / 100) * r;
    return [c + Math.cos(a) * q, c + Math.sin(a) * q];
  };
  const poly = (o: DnaGenome) => DNA_AXES.map((k: DnaAxis, i) => pt(o[k], i).map((x) => x.toFixed(1)).join(",")).join(" ");
  return (
    <>
      <svg className="lm-radar" viewBox={`-74 0 ${S + 148} ${S}`} role="img" aria-label="Stated versus observed behavior">
        {[25, 50, 75, 100].map((g) => (
          <polygon key={g} points={DNA_AXES.map((_, i) => pt(g, i).map((x) => x.toFixed(1)).join(",")).join(" ")} fill="none" stroke="rgba(255,255,255,.08)" />
        ))}
        {DNA_AXES.map((k, i) => {
          const [x, y] = pt(100, i);
          return <line key={k} x1={c} y1={c} x2={x} y2={y} stroke="rgba(255,255,255,.06)" />;
        })}
        <polygon points={poly(stated)} fill="rgba(223,226,232,.12)" stroke="#dfe2e8" strokeWidth="1.5" />
        <polygon points={poly(measured)} fill="rgba(143,180,255,.16)" stroke="#8fb4ff" strokeWidth="1.5" />
        {DNA_AXES.map((k, i) => {
          const [x, y] = pt(100, i, R + 16);
          return (
            <text key={k} x={x} y={y} fill="#b4bac4" fontSize="13" style={{ fontFamily: "inherit" }} textAnchor={x < c - 20 ? "end" : x > c + 20 ? "start" : "middle"} dominantBaseline="middle">
              {AXIS_SHORT[k] ?? titleWords(k)}
            </text>
          );
        })}
      </svg>
      <div className="lm-lg">
        <span><i style={{ background: "#dfe2e8" }} />Stated</span>
        <span><i style={{ background: "#8fb4ff" }} />Observed</span>
      </div>
    </>
  );
}

function Lessons({ pid }: { pid: string }) {
  const qc = useQueryClient();
  const [all, setAll] = useState(false);
  const view = useQuery({ queryKey: ["cr", "lessons", pid], queryFn: () => crApi.lessons(pid), meta: { silentError: true } });
  const decide = useMutation({
    mutationFn: ({ id, decision }: { id: string; decision: "approve" | "demote" }) => crApi.decideLesson(pid, id, decision),
    onSettled: () => qc.invalidateQueries({ queryKey: ["cr", "lessons", pid] }),
  });
  const lessons = useMemo(() => mergeLessons(view.data?.lessons ?? []), [view.data]);
  const shown = all ? lessons : lessons.slice(0, 8);
  return (
    <>
      <h3>
        Lessons
        {view.data ? <small className="lm-h3n">{view.data.memory_enabled ? `${reachCount(lessons)} Of ${lessons.length} Reach The PM` : `${lessons.length} ${lessons.length === 1 ? "Lesson" : "Lessons"}`}</small> : null}
      </h3>
      {view.data && !view.data.memory_enabled ? <p className="lm-lead">Memory is off for this desk, so no lesson reaches the PM, approved or not.</p> : null}
      {decide.isError ? <p className="lm-warn"><b>That Didn’t Save</b> {(decide.error as Error).message}</p> : null}
      {view.isLoading ? <p className="lm-empty">Reading the lessons…</p> : null}
      {view.isError ? <p className="lm-empty">Lessons could not be loaded.</p> : null}
      {view.data && !lessons.length ? <p className="lm-empty">No lessons yet. The model writes them after trades on this desk.</p> : null}
      {shown.map((l) => {
        const a = lessonAction(l);
        return (
          <div key={l.id} className="lm-lesson">
            <div>
              <p>{l.claim}</p>
              <small>
                <span className={l.status === "approved" || l.status === "promoted" ? "pos" : undefined}>{STATUS_LABEL[l.status]}</span>
                {lessonFacts(l).map((f) => `, ${f}`).join("")}
              </small>
            </div>
            {a ? (
              <button type="button" className="lm-btn sm" disabled={decide.isPending} onClick={() => decide.mutate({ id: l.id, decision: a.decision })}>
                {a.label}
              </button>
            ) : null}
          </div>
        );
      })}
      {lessons.length > 8 ? (
        <button type="button" className="lm-btn sm" style={{ marginTop: 10 }} onClick={() => setAll(!all)}>
          {all ? "Show Fewer" : `Show All ${lessons.length}`}
        </button>
      ) : null}
    </>
  );
}

export default function PmTab({ pid, onSettings }: { pid: string; onSettings(): void }) {
  const cfg = usePortfolioConfig(pid);
  const models = usePmModels();
  const state = useDeskState(pid);
  const dna = useDnaProfile(pid);
  const brief = useIntelligenceBrief(pid);
  const eff = useFactorEfficacy(pid);
  const align = useQuery({ queryKey: ["cr", "dna-alignment", pid], queryFn: () => crApi.dnaAlignment(pid), meta: { silentError: true } });
  const conf = cfg.data as Record<string, unknown> | undefined;
  const modelId = state.data?.pm_model ?? (conf?.ai_model as string | undefined);
  const modelList = models.data?.models ?? [];
  // Until the desk's settings and state have answered, the model, memory and DNA are unknown, not "Not Set", "On" or "none written".
  const settingsLoading = cfg.isLoading || (state.isLoading && !modelId);
  const modelName = settingsLoading ? "Loading…" : (modelList.find((m) => m.id === modelId)?.label ?? modelId ?? "Not Set");
  const memory = cfg.isLoading ? "Loading…" : cfg.isError ? "—" : conf?.memory_enabled === false ? "Off" : "On";
  const text = (conf?.strategy_dna as string | undefined) ?? "";
  const rows = mergeFactorRows(eff.data, brief.data?.factor_summary?.factors ?? []);
  const warns = align.data?.warnings ?? [];
  return (
    <section className="lm-sec">
      <h2>The PM</h2>
      <div className="lm-two">
        <div>
          <div className="lm-stats">
            <Stat value={modelName} label="Model" />
            <Stat value={memory} label="Memory" />
            <Stat value={titleWords(state.data?.session_status ?? "") || "—"} label="Session" />
          </div>
          <h3>Strategy DNA</h3>
          {cfg.isLoading ? (
            <p className="lm-empty">Loading the Strategy DNA…</p>
          ) : cfg.isError ? (
            <SourceError title="Settings Unavailable" error={cfg.error} onRetry={() => cfg.refetch()} />
          ) : (
            <p className="lm-quote lm-dna">{text || "No Strategy DNA is written for this desk."}</p>
          )}
          <button type="button" className="lm-lnk" onClick={onSettings}>Edit In Settings</button>
          {warns.length ? (
            <p className="lm-warn" style={{ marginTop: 12 }}>
              <b>DNA And Settings Disagree</b>
              {warns.map((w) => w.message).join(" ")}
            </p>
          ) : null}
        </div>
        <div>
          <h3>Stated Vs Observed</h3>
          {dna.isError ? (
            <SourceError title="DNA Profile Unavailable" error={dna.error} onRetry={() => dna.refetch()} />
          ) : dna.data ? (
            <>
              <Radar stated={dna.data.stated} measured={dna.data.measured} />
              <p className="lm-lead">{dna.data.drift_summary || "Stated and observed behavior are closely aligned."}</p>
            </>
          ) : (
            <p className="lm-empty">Reading the DNA profile…</p>
          )}
        </div>
      </div>
      <h3>What Each Factor Has Done</h3>
      {rows.length ? (
        <>
          <p className="lm-lead">
            {brief.data?.factor_summary?.total_analyzed_trades ? `${brief.data.factor_summary.total_analyzed_trades} trades analyzed. ` : ""}
            {eff.data?.lookback_days ? `Efficacy measured over ${eff.data.lookback_days} days.` : ""}
          </p>
          <table className="lm-tb">
            <thead>
              <tr>
                <th>Factor</th>
                <th>Verdict</th>
                <th className="r">IC Mean</th>
                <th className="r">Trades</th>
                <th className="r">Win Rate</th>
                <th className="r">Contribution</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.key}>
                  <td>{r.label}</td>
                  <td className={r.verdict === "INVERTED" ? "neg" : r.verdict === "WORKING" ? "pos" : undefined}>{titleWords(r.verdict)}</td>
                  <td className="r">{r.ic == null ? "" : r.ic.toFixed(3)}</td>
                  <td className="r">{r.n || ""}</td>
                  <td className="r">{r.winRate == null ? "" : pct(r.winRate, { sign: false, dp: 1 })}</td>
                  <td className={`r ${r.contribution == null ? "" : r.contribution >= 0 ? "pos" : "neg"}`}>{r.contribution == null ? "" : usd(r.contribution, { sign: true })}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      ) : eff.isError ? (
        <SourceError title="Factor Efficacy Unavailable" error={eff.error} onRetry={() => eff.refetch()} />
      ) : eff.isLoading || brief.isLoading ? (
        <p className="lm-empty">Reading the factor record…</p>
      ) : (
        <p className="lm-empty">No factor learning yet.</p>
      )}
      <Lessons pid={pid} />
    </section>
  );
}
