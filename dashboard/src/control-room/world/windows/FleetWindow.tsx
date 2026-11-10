// Run Every Desk and New Desk. Bulk runs go through the same provider as Classic; New Desk through the same interview and birth calls.
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import type { BirthResult, MandateInterview, PortfolioMeta } from "../../../lib/types";
import { crApi } from "../../lib/api";
import { useAllPortfolios, usePmModels } from "../../lib/hooks";
import { bulkCounts, bulkLabel, type BulkKind } from "../../fleet/management/state";
import { useBulkOperations } from "../../fleet/management/useBulkOperations";
import { to } from "../../router";
import { unmatchedSearchNames } from "../../portfolio/watchlist/derive";
import { titleWords } from "../sections/text";

const OPS: { kind: BulkKind; label: string; detail: string; warning: string }[] = [
  { kind: "update", label: "Update All", detail: "Refresh prices and record today’s snapshot on each desk.", warning: "This writes fresh books and daily snapshots." },
  { kind: "scan", label: "Scan All", detail: "Rebuild the candidate board on each desk.", warning: "This refreshes every active watchlist and can take several minutes per desk." },
  { kind: "analyze", label: "Analyze All", detail: "Start the PM on each desk, one at a time.", warning: "This spends model credits and writes proposal batches. It never executes trades." },
];

function RunAll() {
  const { job, confirmation, portfolios, request, cancelConfirmation, confirm, clearCompleted } = useBulkOperations();
  const counts = bulkCounts(job);
  const busy = job?.status === "running";
  const op = OPS.find((o) => o.kind === confirmation);
  return (
    <div className="pscroll">
      {OPS.map((o) => (
        <div key={o.kind} className="lm-opt">
          <div>
            <b>{o.label}</b>
            <p>{o.detail}</p>
          </div>
          <button type="button" className="lm-btn" disabled={busy || !portfolios.length} onClick={() => request(o.kind)}>Prepare</button>
        </div>
      ))}
      <p className="lm-lead">{portfolios.length} desks in rotation. Paused desks are skipped. One desk failing doesn’t stop the rest.</p>
      {op ? (
        <div className="lm-rev" role="alert">
          <h3>Run {op.label}?</h3>
          <p className="lm-lead">{op.warning}</p>
          <div className="lm-acts">
            <button type="button" className="lm-btn" onClick={cancelConfirmation}>Cancel</button>
            <button type="button" className="lm-btn pri" onClick={confirm}>Confirm {op.label}</button>
          </div>
        </div>
      ) : null}
      {job ? (
        <section className="lm-group" aria-live="polite">
          <h3>
            {bulkLabel(job.kind)}
            <small className="lm-h3n">{job.status === "running" ? `${counts.done} Of ${counts.total}` : `Finished, ${counts.succeeded} Succeeded, ${counts.failed} Failed`}</small>
          </h3>
          <table className="lm-tb">
            <thead>
              <tr><th>Desk</th><th>Status</th><th>Result</th></tr>
            </thead>
            <tbody>
              {job.results.map((r) => (
                <tr key={r.id}>
                  <td><a href={to.desk(r.id)} style={{ color: "inherit" }}>{r.name}</a></td>
                  <td className={r.status === "failed" ? "neg" : r.status === "succeeded" ? "pos" : undefined}>{titleWords(r.status === "queued" ? "waiting" : r.status)}</td>
                  <td>{r.error || r.detail || ""}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {job.status === "complete" ? (
            <div className="lm-acts">
              <button type="button" className="lm-btn" onClick={clearCompleted}>Dismiss</button>
            </div>
          ) : null}
        </section>
      ) : null}
    </div>
  );
}

type Kind = "fresh" | "fork";
type Stage = "compose" | "interviewing" | "review" | "creating" | "result";
const PARAM_LABELS: Record<string, string> = {
  stop_loss_pct: "Default Stop Loss",
  risk_per_trade_pct: "Target Allocation Per Trade",
  max_loss_at_stop_pct: "Maximum Loss At Stop",
  max_position_pct: "Maximum Position",
  max_positions: "Maximum Positions",
};
const slug = (v: string) => v.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 40);
const validId = (v: string) => /^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$/.test(v);

function NewDesk({ portfolios, initialParent, onCreated }: { portfolios: PortfolioMeta[]; initialParent: string | null; onCreated(): void }) {
  const [kind, setKind] = useState<Kind>(initialParent ? "fork" : "fresh");
  const [stage, setStage] = useState<Stage>("compose");
  const [mandate, setMandate] = useState("");
  const [capital, setCapital] = useState("50000");
  const [incubate, setIncubate] = useState(true);
  const [pmModel, setPmModel] = useState("");
  const pmModels = usePmModels();
  const [parentId, setParentId] = useState(initialParent ?? "");
  const [id, setId] = useState(initialParent ? slug(`${initialParent}-fork`) : "");
  const [interview, setInterview] = useState<MandateInterview | null>(null);
  const [result, setResult] = useState<BirthResult | null>(null);
  const parent = portfolios.find((p) => p.id === parentId);
  const start = useMemo(() => Number(capital.replace(/[^0-9.]/g, "")) || 0, [capital]);
  const taken = portfolios.some((p) => p.id === id);
  const composeError =
    start <= 0
      ? "Starting capital must be positive."
      : kind === "fresh" && !mandate.trim()
        ? "Write the mandate first."
        : kind === "fork" && !parentId
          ? "Choose the parent desk."
          : (kind === "fork" || !!id) && !validId(id)
            ? "The ID can use letters, numbers, dashes and underscores, up to 64 characters."
            : taken
              ? "That ID is already in use."
              : null;
  const ask = useMutation({
    mutationFn: () => crApi.interviewMandate(mandate, start),
    onMutate: () => setStage("interviewing"),
    onSuccess: (next) => {
      setInterview(next);
      if (!id) setId(slug(next.id_suggestion || next.name));
      setStage("review");
    },
    onError: () => setStage("compose"),
  });
  const birth = useMutation({
    mutationFn: () => {
      if (kind === "fork") return crApi.forkPortfolio(parentId, { new_id: id, starting_capital: start, mandate_tweak: mandate, incubate });
      if (!interview) throw new Error("The mandate interview is missing.");
      return crApi.birthPortfolio({ id, starting_capital: start, mandate, interview, name: interview.name, incubate, ...(pmModel ? { ai_model: pmModel } : {}) });
    },
    onMutate: () => setStage("creating"),
    onSuccess: (r) => {
      setResult(r);
      setStage("result");
      onCreated();
    },
    onError: () => setStage("review"),
  });
  const switchKind = (next: Kind) => {
    setKind(next);
    setStage("compose");
    setInterview(null);
    setResult(null);
    if (next === "fresh") {
      setParentId("");
      setId("");
    } else if (!parentId && portfolios.length) {
      setParentId(portfolios[0].id);
      setId(slug(`${portfolios[0].id}-fork`));
    }
  };
  if (stage === "interviewing" || stage === "creating")
    return (
      <div className="pscroll" aria-live="polite">
        <h3 style={{ marginTop: 6 }}>{stage === "interviewing" ? "The Desk Is Reading The Mandate" : "Opening The Desk"}</h3>
        <p className="lm-lead">{stage === "interviewing" ? "The interview model is working out the mandate, universe and every setting, with its reasoning." : "The server is writing the registry entry. A first scan starts once it succeeds."}</p>
      </div>
    );
  if (stage === "result" && result)
    return (
      <>
        <div className="pscroll" aria-live="polite">
          <p className="lm-saved"><b>{result.name} Is Open</b> {result.status === "incubating" ? "It’s incubating and can’t execute until you promote it." : "It’s active and can execute through Trade Review."} Its first scan is underway. No Analyze runs until you start one.</p>
          <div className="lm-ro"><span>ID</span><b>{result.id}</b></div>
          <div className="lm-ro"><span>Status</span><b>{titleWords(result.status)}</b></div>
          <div className="lm-ro"><span>Universe</span><b>{titleWords(result.universe)}</b></div>
          <div className="lm-ro"><span>Lineage</span><b>{result.lineage || "Fresh Mandate"}</b></div>
          {unmatchedSearchNames(result.screener_names) ? <p className="lm-warn" style={{ marginTop: 10 }}>{unmatchedSearchNames(result.screener_names)}</p> : null}
        </div>
        <div className="lm-foot">
          <button
            type="button"
            className="lm-btn"
            onClick={() => {
              setStage("compose");
              setMandate("");
              setId("");
              setInterview(null);
              setResult(null);
            }}
          >
            Open Another Desk
          </button>
          <a className="lm-btn pri" href={to.desk(result.id)} style={{ textDecoration: "none" }}>Go To Desk</a>
        </div>
      </>
    );
  const incubateBox = (
    <label className="lm-check">
      <input type="checkbox" checked={incubate} onChange={(e) => setIncubate(e.target.checked)} />
      <span><b>Incubate First, Recommended</b> It analyzes and journals in rotation, but can’t execute until you promote it.</span>
    </label>
  );
  if (stage === "review")
    return (
      <>
        <div className="pscroll">
          <h3 style={{ marginTop: 6 }}>{kind === "fork" ? `Fork ${parent?.name ?? parentId}` : "Review Before Opening"}</h3>
          <p className="lm-lead">{kind === "fork" ? `Inherits settings, learned weights and journal lessons from ${parent?.name ?? parentId}. Nothing exists until you confirm.` : interview?.universe_why || "Nothing exists until you confirm."}</p>
          {kind === "fresh" && unmatchedSearchNames(interview?.screener_names) ? <p className="lm-warn">{unmatchedSearchNames(interview?.screener_names)}</p> : null}
          {kind === "fresh" && interview ? (
            <>
              <label className="lm-fld">
                <span>Refined Strategy DNA</span>
                <textarea className="lm-input" rows={7} value={interview.refined_dna} onChange={(e) => setInterview({ ...interview, refined_dna: e.target.value })} />
              </label>
              <div className="lm-two">
                <label className="lm-fld">
                  <span>Display Name</span>
                  <input className="lm-input" value={interview.name} onChange={(e) => setInterview({ ...interview, name: e.target.value })} />
                </label>
                <label className="lm-fld">
                  <span>ID</span>
                  <input className="lm-input" value={id} onChange={(e) => setId(slug(e.target.value))} />
                </label>
                <label className="lm-fld">
                  <span>Universe</span>
                  <select className="lm-input" value={interview.universe} onChange={(e) => setInterview({ ...interview, universe: e.target.value })}>
                    {["microcap", "smallcap", "midcap", "largecap", "allcap"].map((u) => <option key={u} value={u}>{titleWords(u)}</option>)}
                  </select>
                </label>
                <label className="lm-fld">
                  <span>Starting Capital</span>
                  <input className="lm-input" value={capital} onChange={(e) => setCapital(e.target.value)} />
                </label>
                <label className="lm-fld">
                  <span>PM Model</span>
                  <select className="lm-input" value={pmModel} onChange={(e) => setPmModel(e.target.value)}>
                    <option value="">Default{pmModels.data ? ` (${pmModels.data.models.find((m) => m.id === pmModels.data.default)?.label ?? pmModels.data.default})` : ""}</option>
                    {(pmModels.data?.models ?? []).map((m) => <option key={m.id} value={m.id}>{m.label}</option>)}
                  </select>
                </label>
                {Object.entries(interview.params).map(([k, p]) => (
                  <label key={k} className="lm-fld">
                    <span>{PARAM_LABELS[k] ?? titleWords(k)}</span>
                    <input className="lm-input" type="number" value={p.value} onChange={(e) => setInterview({ ...interview, params: { ...interview.params, [k]: { ...(interview.params[k] ?? {}), value: Number(e.target.value) } } })} />
                    <small>{p.why || "The interview gave no reason."}</small>
                  </label>
                ))}
              </div>
            </>
          ) : (
            <>
              <div className="lm-ro"><span>New ID</span><b>{id}</b></div>
              <div className="lm-ro"><span>Starting Capital</span><b>${start.toLocaleString("en-US")}</b></div>
              <div className="lm-ro"><span>Initial Status</span><b>{incubate ? "Incubating, Execution Locked" : "Active Immediately"}</b></div>
              <div className="lm-ro"><span>Mandate Tweak</span><b>{mandate.trim() || "None"}</b></div>
            </>
          )}
          {incubateBox}
          {!validId(id) || taken ? <p className="lm-warn">Choose a valid, unused ID before opening.</p> : null}
          {birth.isError ? <p className="lm-warn" role="alert"><b>The Desk Was Not Created</b> {(birth.error as Error).message}</p> : null}
        </div>
        <div className="lm-foot">
          <button type="button" className="lm-btn" onClick={() => setStage("compose")}>Back</button>
          <button type="button" className="lm-btn pri" disabled={!validId(id) || taken || birth.isPending} onClick={() => birth.mutate()}>{kind === "fork" ? "Confirm And Fork" : "Confirm And Open"}</button>
        </div>
      </>
    );
  return (
    <>
      <div className="pscroll">
        <div className="lm-seg" style={{ marginBottom: 10 }}>
          <button type="button" aria-current={kind === "fresh"} onClick={() => switchKind("fresh")}>Fresh Mandate</button>
          <button type="button" aria-current={kind === "fork"} onClick={() => switchKind("fork")}>Fork A Desk</button>
        </div>
        <label className="lm-fld">
          <span>{kind === "fork" ? "Mandate Tweak (Optional)" : "Investing Mandate"}</span>
          <textarea
            className="lm-input"
            rows={6}
            value={mandate}
            onChange={(e) => setMandate(e.target.value)}
            placeholder={kind === "fork" ? "What should this fork do differently from its parent?" : "Brief this PM the way you’d brief a person: horizon, edge, temperament and what it must never do."}
          />
          <small>{kind === "fork" ? "The parent’s settings stay as they are. This changes the new PM’s mandate." : "The interview refines this and explains each setting it derives."}</small>
        </label>
        <div className="lm-two">
          {kind === "fork" ? (
            <label className="lm-fld">
              <span>Parent Desk</span>
              <select
                className="lm-input"
                value={parentId}
                onChange={(e) => {
                  setParentId(e.target.value);
                  setId(slug(`${e.target.value}-fork`));
                }}
              >
                <option value="">Select Parent</option>
                {portfolios.filter((p) => p.status !== "retired").map((p) => <option key={p.id} value={p.id}>{p.name}, {titleWords(p.status)}</option>)}
              </select>
            </label>
          ) : null}
          <label className="lm-fld">
            <span>ID</span>
            <input className="lm-input" value={id} onChange={(e) => setId(slug(e.target.value))} placeholder={kind === "fork" && parentId ? `${parentId}-fork` : "desk-id"} />
            <small>Can’t be changed after opening.</small>
          </label>
          <label className="lm-fld">
            <span>Starting Capital ($)</span>
            <input className="lm-input" value={capital} inputMode="decimal" onChange={(e) => setCapital(e.target.value)} />
          </label>
        </div>
        {incubateBox}
        {composeError ? <p className="lm-note">{composeError}</p> : null}
        {ask.isError ? <p className="lm-warn" role="alert"><b>The Mandate Interview Failed</b> {(ask.error as Error).message}</p> : null}
      </div>
      <div className="lm-foot">
        <span>{kind === "fork" ? "You review before anything is created." : "The interview uses the PM model. It doesn’t create a desk."}</span>
        <button
          type="button"
          className="lm-btn pri"
          disabled={!!composeError}
          onClick={() => {
            if (kind === "fork") setStage("review");
            else ask.mutate();
          }}
        >
          {kind === "fork" ? "Review Fork" : "Interview The Mandate"}
        </button>
      </div>
    </>
  );
}

export type FleetTab = "run" | "new";

export default function FleetWindow({ tab, forkParent, onTab, onClose }: { tab: FleetTab; forkParent: string | null; onTab(t: FleetTab): void; onClose(): void }) {
  const qc = useQueryClient();
  const all = useAllPortfolios();
  const refresh = () => {
    void Promise.all([["portfolios"], ["portfolios", "all"], ["overview"], ["status-vector"], ["obligations"], ["fleet-health"]].map((k) => qc.invalidateQueries({ queryKey: ["cr", ...k] })));
  };
  return (
    <div className="lm-win narrow" style={{ width: "min(780px, calc(100vw - 48px))" }} role="dialog" aria-label={tab === "new" ? "New desk" : "Run every desk"}>
      <header>
        <h2>{tab === "new" ? "New Desk" : "Run Every Desk"}</h2>
        <button type="button" className="lm-btn sm" onClick={onClose}>Close</button>
      </header>
      <div className="psub">
        <div className="lm-seg">
          <button type="button" aria-current={tab === "run"} onClick={() => onTab("run")}>Run Every Desk</button>
          <button type="button" aria-current={tab === "new"} onClick={() => onTab("new")}>New Desk</button>
        </div>
      </div>
      {tab === "run" ? <RunAll /> : <NewDesk key={forkParent ?? "fresh"} portfolios={all.data?.portfolios ?? []} initialParent={forkParent} onCreated={refresh} />}
    </div>
  );
}
