import { useMemo, useState } from "react";
import { useMutation } from "@tanstack/react-query";
import type { BirthResult, MandateInterview, PortfolioMeta } from "../../../lib/types";
import { crApi } from "../../lib/api";
import { usePmModels } from "../../lib/hooks";
import { to } from "../../router";
import { unmatchedSearchNames } from "../../portfolio/watchlist/derive";

type HireKind = "fresh" | "fork";
type HireStage = "compose" | "interviewing" | "review" | "creating" | "result";

const PARAM_LABELS: Record<string, string> = {
  stop_loss_pct: "Default stop loss",
  risk_per_trade_pct: "Target allocation per trade",
  max_loss_at_stop_pct: "Maximum loss at stop",
  max_position_pct: "Maximum position",
  max_positions: "Maximum positions",
};

function slug(value: string): string {
  return value
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 40);
}

function moneyValue(value: string): number {
  return Number(value.replace(/[^0-9.]/g, "")) || 0;
}

function validId(value: string): boolean {
  return /^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$/.test(value);
}

export default function HirePortfolio({
  portfolios,
  initialParentId,
  onCreated,
}: {
  portfolios: PortfolioMeta[];
  initialParentId?: string | null;
  onCreated: (result: BirthResult) => void;
}) {
  const [kind, setKind] = useState<HireKind>(initialParentId ? "fork" : "fresh");
  const [stage, setStage] = useState<HireStage>("compose");
  const [mandate, setMandate] = useState("");
  const [capital, setCapital] = useState("50000");
  const [incubate, setIncubate] = useState(true);
  // "" keeps the system default model.
  const [pmModel, setPmModel] = useState("");
  const pmModels = usePmModels();
  const [parentId, setParentId] = useState(initialParentId ?? "");
  const [portfolioId, setPortfolioId] = useState(
    initialParentId ? slug(`${initialParentId}-fork`) : "",
  );
  const [interview, setInterview] = useState<MandateInterview | null>(null);
  const [result, setResult] = useState<BirthResult | null>(null);

  const parent = portfolios.find((item) => item.id === parentId);
  const startingCapital = useMemo(() => moneyValue(capital), [capital]);
  const composeError =
    startingCapital <= 0
      ? "Starting capital must be positive."
      : kind === "fresh" && !mandate.trim()
        ? "Write the portfolio mandate before interview."
        : kind === "fork" && !parentId
          ? "Choose the parent portfolio."
        : (kind === "fork" || !!portfolioId) && !validId(portfolioId)
            ? "ID must be 1–64 characters using letters, numbers, dash, or underscore."
            : portfolios.some((item) => item.id === portfolioId)
              ? "That portfolio ID already exists."
              : null;

  const interviewMutation = useMutation({
    mutationFn: () => crApi.interviewMandate(mandate, startingCapital),
    onMutate: () => setStage("interviewing"),
    onSuccess: (next) => {
      setInterview(next);
      if (!portfolioId) setPortfolioId(slug(next.id_suggestion || next.name));
      setStage("review");
    },
    onError: () => setStage("compose"),
  });

  const birthMutation = useMutation({
    mutationFn: () => {
      if (kind === "fork") {
        return crApi.forkPortfolio(parentId, {
          new_id: portfolioId,
          starting_capital: startingCapital,
          mandate_tweak: mandate,
          incubate,
        });
      }
      if (!interview) throw new Error("The mandate interview is missing.");
      return crApi.birthPortfolio({
        id: portfolioId,
        starting_capital: startingCapital,
        mandate,
        interview,
        name: interview.name,
        incubate,
        ...(pmModel ? { ai_model: pmModel } : {}),
      });
    },
    onMutate: () => setStage("creating"),
    onSuccess: (created) => {
      setResult(created);
      setStage("result");
      onCreated(created);
    },
    onError: () => setStage("review"),
  });

  const setParam = (key: string, value: number) => {
    if (!interview) return;
    setInterview({
      ...interview,
      params: {
        ...interview.params,
        [key]: { ...(interview.params[key] ?? {}), value },
      },
    });
  };

  const switchKind = (next: HireKind) => {
    setKind(next);
    setStage("compose");
    setInterview(null);
    setResult(null);
    if (next === "fresh") {
      setParentId("");
      setPortfolioId("");
    } else if (!parentId && portfolios.length) {
      setParentId(portfolios[0].id);
      setPortfolioId(slug(`${portfolios[0].id}-fork`));
    }
  };

  if (stage === "interviewing" || stage === "creating") {
    return (
      <section className="hire-working" aria-live="polite">
        <span className="hire-working-mark"><i /></span>
        <span className="microlabel">
          {stage === "interviewing" ? "Mandate interview in progress" : "Atomic portfolio birth in progress"}
        </span>
        <h3>{stage === "interviewing" ? "The desk is reading the mandate" : "Opening the portfolio"}</h3>
        <p>
          {stage === "interviewing"
            ? "The configured interview model is deriving the mandate, universe, and every editable construction parameter with its reasoning."
            : "The server is writing the birth certificate and registry entry. A first scan begins in the background after creation succeeds. No Analyze runs until you start one."}
        </p>
      </section>
    );
  }

  if (stage === "result" && result) {
    const resultMisses = unmatchedSearchNames(result.screener_names);
    return (
      <section className="hire-result" aria-live="polite">
        <span className="hire-result-mark">✓</span>
        <span className="microlabel">Portfolio opened</span>
        <h3>{result.name}</h3>
        <p>
          The first scan is underway. No Analyze runs until you start one.
          {result.status === "incubating"
            ? " This portfolio is incubating and cannot execute until explicitly promoted."
            : " This portfolio is active and execution-eligible under the normal Trade Review guardrails."}
        </p>
        <dl>
          <div><dt>Portfolio ID</dt><dd><code>{result.id}</code></dd></div>
          <div><dt>Status</dt><dd>{result.status}</dd></div>
          <div><dt>Universe</dt><dd>{result.universe}</dd></div>
          <div><dt>Lineage</dt><dd>{result.lineage || "fresh mandate"}</dd></div>
          <div><dt>Day zero</dt><dd>{String(result.day_zero ?? "started")}</dd></div>
        </dl>
        {resultMisses ? <p className="hire-names-note">{resultMisses}</p> : null}
        <div className="hire-result-actions">
          <button
            type="button"
            onClick={() => {
              setStage("compose");
              setMandate("");
              setPortfolioId("");
              setInterview(null);
              setResult(null);
            }}
          >
            Open another portfolio
          </button>
          <a href={to.desk(result.id)}>Go to Portfolio →</a>
        </div>
      </section>
    );
  }

  const isReview = stage === "review";
  const reviewMisses = kind === "fresh" ? unmatchedSearchNames(interview?.screener_names) : null;

  return (
    <section className="hire-flow">
      <header className="hire-flow-head">
        <div>
          <span className="microlabel">Hiring desk</span>
          <h3>{isReview ? "Review before portfolio birth" : "Open a new portfolio"}</h3>
        </div>
        <p>
          {isReview
            ? "No portfolio exists yet. Review the exact mandate and construction contract before the server writes anything."
            : "Start from a fresh mandate, or fork a portfolio’s learned rails and journal wisdom."}
        </p>
      </header>

      {!isReview ? (
        <div className="hire-kind" role="tablist" aria-label="Portfolio creation mode">
          <button type="button" role="tab" aria-selected={kind === "fresh"} className={kind === "fresh" ? "on" : ""} onClick={() => switchKind("fresh")}>
            <b>Fresh mandate</b>
            <span>Interview a new investing objective.</span>
          </button>
          <button type="button" role="tab" aria-selected={kind === "fork"} className={kind === "fork" ? "on" : ""} onClick={() => switchKind("fork")}>
            <b>Fork a portfolio</b>
            <span>Inherit rails, learning, and journal wisdom.</span>
          </button>
        </div>
      ) : null}

      {!isReview ? (
        <>
          <div className="hire-compose">
            <label className="wide">
              <span>{kind === "fork" ? "Mandate amendment (optional)" : "Portfolio mandate"}</span>
              <textarea
                rows={6}
                value={mandate}
                onChange={(event) => setMandate(event.target.value)}
                placeholder={
                  kind === "fork"
                    ? "What should this fork do differently from its parent?"
                    : "Brief this PM the way you would brief a human: horizon, edge, temperament, and what it must never do."
                }
              />
              <small>
                {kind === "fork"
                  ? "The parent’s construction rails remain verbatim; this amendment changes the child PM’s mandate."
                  : "The mandate interview refines this language and explains each derived setting."}
              </small>
            </label>
            {kind === "fork" ? (
              <label>
                <span>Parent portfolio</span>
                <select
                  value={parentId}
                  onChange={(event) => {
                    setParentId(event.target.value);
                    setPortfolioId(slug(`${event.target.value}-fork`));
                  }}
                >
                  <option value="">Select parent</option>
                  {portfolios.filter((item) => item.status !== "retired").map((item) => (
                    <option key={item.id} value={item.id}>{item.name} · {item.status}</option>
                  ))}
                </select>
                <small>
                  {parent
                    ? `${parent.name} · ${parent.universe} · ${parent.status} · learned weights and journal lineage inherit`
                    : "Retired portfolios are excluded as new fork parents."}
                </small>
              </label>
            ) : null}
            <label>
              <span>Portfolio ID</span>
              <input value={portfolioId} onChange={(event) => setPortfolioId(slug(event.target.value))} placeholder={kind === "fork" && parentId ? `${parentId}-fork` : "portfolio-id"} />
              <small>Stable local identifier; cannot be changed after birth.</small>
            </label>
            <label>
              <span>Starting capital ($)</span>
              <input value={capital} inputMode="decimal" onChange={(event) => setCapital(event.target.value)} />
              <small>Initial cash ledger balance.</small>
            </label>
          </div>
          <label className="hire-incubate">
            <input type="checkbox" checked={incubate} onChange={(event) => setIncubate(event.target.checked)} />
            <span>
              <b>Incubate first — recommended</b>
              Analyze and journal in rotation, but execution remains canonically locked until promotion.
            </span>
          </label>
          {composeError ? <div className="hire-validation">{composeError}</div> : null}
          {interviewMutation.isError ? (
            <div className="hire-error" role="alert">
              <b>Mandate interview failed</b>
              <p>{interviewMutation.error instanceof Error ? interviewMutation.error.message : String(interviewMutation.error)}</p>
            </div>
          ) : null}
          <div className="hire-actions">
            <span>
              {kind === "fork"
                ? "Review comes before the fork endpoint is called."
                : "Interview uses the configured PM model; it does not create a portfolio."}
            </span>
            <button
              type="button"
              disabled={!!composeError}
              onClick={() => {
                if (kind === "fork") setStage("review");
                else interviewMutation.mutate();
              }}
            >
              {kind === "fork" ? "Review Fork →" : "Interview Mandate →"}
            </button>
          </div>
        </>
      ) : (
        <>
          <div className="hire-review-summary">
            <span className="microlabel">{kind === "fork" ? "Inherited contract" : "Interview contract"}</span>
            <h4>{kind === "fork" ? `${parent?.name ?? parentId} → ${portfolioId}` : interview?.name}</h4>
            <p>
              {kind === "fork"
                ? `Construction rails, learned factor weights, and journal wisdom inherit from ${parent?.name ?? parentId}.`
                : interview?.universe_why || "The interview returned no universe explanation."}
            </p>
            {reviewMisses ? <p className="hire-names-note">{reviewMisses}</p> : null}
          </div>
          {kind === "fresh" && interview ? (
            <div className="hire-review-fields">
              <label className="wide">
                <span>Refined Strategy DNA</span>
                <textarea rows={6} value={interview.refined_dna} onChange={(event) => setInterview({ ...interview, refined_dna: event.target.value })} />
              </label>
              <label>
                <span>Portfolio name</span>
                <input value={interview.name} onChange={(event) => setInterview({ ...interview, name: event.target.value })} />
              </label>
              <label>
                <span>Portfolio ID</span>
                <input value={portfolioId} onChange={(event) => setPortfolioId(slug(event.target.value))} />
              </label>
              <label>
                <span>Universe</span>
                <select value={interview.universe} onChange={(event) => setInterview({ ...interview, universe: event.target.value })}>
                  {["microcap", "smallcap", "midcap", "largecap", "allcap"].map((item) => <option key={item} value={item}>{item}</option>)}
                </select>
              </label>
              <label>
                <span>Starting capital</span>
                <input value={capital} onChange={(event) => setCapital(event.target.value)} />
              </label>
              <label>
                <span>PM model</span>
                <select value={pmModel} onChange={(event) => setPmModel(event.target.value)}>
                  <option value="">
                    Default{pmModels.data ? ` (${pmModels.data.models.find((m) => m.id === pmModels.data.default)?.label ?? pmModels.data.default})` : ""}
                  </option>
                  {(pmModels.data?.models ?? []).map((model) => (
                    <option key={model.id} value={model.id}>{model.label}</option>
                  ))}
                </select>
                <small>The model that runs this desk&rsquo;s Analyze. You can change it later in Settings.</small>
              </label>
              {Object.entries(interview.params).map(([key, param]) => (
                <label key={key}>
                  <span>{PARAM_LABELS[key] ?? key}</span>
                  <input type="number" value={param.value} onChange={(event) => setParam(key, Number(event.target.value))} />
                  <small>{param.why || "No interview reasoning returned."}</small>
                </label>
              ))}
            </div>
          ) : (
            <dl className="fork-review-contract">
              <div><dt>New ID</dt><dd><code>{portfolioId}</code></dd></div>
              <div><dt>Starting capital</dt><dd>${startingCapital.toLocaleString()}</dd></div>
              <div><dt>Initial status</dt><dd>{incubate ? "incubating · execution locked" : "active"}</dd></div>
              <div><dt>Mandate amendment</dt><dd>{mandate.trim() || "None — exact parent mandate"}</dd></div>
            </dl>
          )}
          <label className="hire-incubate">
            <input type="checkbox" checked={incubate} onChange={(event) => setIncubate(event.target.checked)} />
            <span>
              <b>{incubate ? "Incubating · execution locked" : "Active immediately"}</b>
              {incubate
                ? " The portfolio can analyze and journal, but no proposal can execute until promotion."
                : " Trade Review remains required, but this portfolio enters active rotation immediately."}
            </span>
          </label>
          {(!validId(portfolioId) || portfolios.some((item) => item.id === portfolioId)) ? (
            <div className="hire-validation">Choose a valid, unused portfolio ID before creation.</div>
          ) : null}
          {birthMutation.isError ? (
            <div className="hire-error" role="alert">
              <b>Portfolio creation failed — no success is being inferred.</b>
              <p>{birthMutation.error instanceof Error ? birthMutation.error.message : String(birthMutation.error)}</p>
            </div>
          ) : null}
          <div className="hire-actions">
            <button type="button" className="back" onClick={() => setStage("compose")}>← Back</button>
            <button
              type="button"
              className="create"
              disabled={!validId(portfolioId) || portfolios.some((item) => item.id === portfolioId) || birthMutation.isPending}
              onClick={() => birthMutation.mutate()}
            >
              {kind === "fork" ? "Confirm & Fork Portfolio" : "Confirm & Open Portfolio"}
            </button>
          </div>
        </>
      )}
    </section>
  );
}
