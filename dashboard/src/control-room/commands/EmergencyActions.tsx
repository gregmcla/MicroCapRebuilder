import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import ContextDrawer from "../shell/ContextDrawer";
import { crApi } from "../lib/api";
import { useDeskState, usePortfolios } from "../lib/hooks";
import { usd } from "../lib/format";
import { to } from "../router";
import { play } from "../../lib/sounds";

export default function EmergencyActions({
  pid,
  portfolioName,
}: {
  pid: string;
  portfolioName: string;
}) {
  const queryClient = useQueryClient();
  const state = useDeskState(pid);
  const portfolios = usePortfolios();
  const [step, setStep] = useState<"scope" | "confirm" | "result">("scope");
  const [typedName, setTypedName] = useState("");
  const [acknowledged, setAcknowledged] = useState(false);
  const meta = portfolios.data?.portfolios.find((item) => item.id === pid);
  const positions = state.data?.positions ?? [];
  const expectedName = portfolioName.trim();
  const confirmed = typedName.trim() === expectedName && acknowledged;

  const mutation = useMutation({
    mutationFn: () => crApi.closeAll(pid),
    onSuccess: async () => {
      play("success");
      setStep("result");
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["cr", "state", pid] }),
        queryClient.invalidateQueries({ queryKey: ["cr", "overview"] }),
        queryClient.invalidateQueries({ queryKey: ["cr", "status-vector"] }),
        queryClient.invalidateQueries({ queryKey: ["cr", "obligations"] }),
        queryClient.invalidateQueries({ queryKey: ["cr", "risk", pid] }),
        queryClient.invalidateQueries({ queryKey: ["cr", "warnings", pid] }),
        queryClient.invalidateQueries({ queryKey: ["cr", "trade-reviews", pid] }),
        queryClient.invalidateQueries({ queryKey: ["cr", "operations"] }),
      ]);
    },
    onError: () => play("error"),
  });

  const environmentLabel = meta
    ? `Internal MCR portfolio ledger · ${meta.status} · execution ${meta.can_execute ? "enabled" : "locked"}`
    : "Internal MCR portfolio ledger · registry state unavailable";

  return (
    <ContextDrawer
      eyebrow="Isolated Emergency Boundary"
      title="Emergency Actions"
      meta={portfolioName}
      backHref={to.commands(pid)}
      wide
      className="emergency-actions-drawer"
    >
      <div className="emergency-header">
        <span aria-hidden="true">!</span>
        <div>
          <span className="microlabel">Destructive Portfolio Action</span>
          <h3>Close Every Position</h3>
          <p>This command is intentionally separated from Update, Scan, Analyze, and Manual Trade.</p>
        </div>
      </div>

      {step === "result" && mutation.data ? (
        <section className="emergency-result" aria-live="polite">
          <span className="microlabel">Atomic Endpoint Response</span>
          <h3>{mutation.data.closed} positions closed</h3>
          <p>{mutation.data.message}</p>
          <dl>
            <div><dt>Total Proceeds</dt><dd>{usd(mutation.data.total_value, { cents: true })}</dd></div>
            <div><dt>Recorded P&amp;L</dt><dd>{usd(mutation.data.total_pnl, { sign: true, cents: true })}</dd></div>
          </dl>
          <div className="emergency-receipts">
            {mutation.data.positions.map((position) => (
              <article key={position.transaction_id}>
                <b>{position.ticker}</b>
                <span>{position.shares.toLocaleString()} shares @ {usd(position.price, { cents: true })}</span>
                <code>{position.transaction_id}</code>
                <em>RECORDED</em>
              </article>
            ))}
          </div>
          <a href={to.operations(pid)}>Open Operations Ledger →</a>
        </section>
      ) : step === "scope" ? (
        <>
          <section className="emergency-scope">
            <span className="microlabel">Step 1 of 2 · Understand scope</span>
            <h3>{portfolioName} · {positions.length} open position{positions.length === 1 ? "" : "s"}</h3>
            <p>
              The endpoint fetches market prices, writes one <code>EMERGENCY_CLOSE</code> transaction
              per holding, removes every position, and saves the portfolio under one lock.
            </p>
            <dl>
              <div><dt>Environment</dt><dd>{environmentLabel}</dd></div>
              <div><dt>Portfolio ID</dt><dd><code>{pid}</code></dd></div>
              <div><dt>Current Equity</dt><dd>{usd(state.data?.total_equity ?? 0, { cents: true })}</dd></div>
              <div><dt>Positions Value</dt><dd>{usd(state.data?.positions_value ?? 0, { cents: true })}</dd></div>
            </dl>
          </section>
          <section className="emergency-position-list">
            <header>
              <span>Position</span><span>Shares Submitted</span><span>Current Ledger Value</span>
            </header>
            {state.isLoading ? (
              <p>Loading the exact position scope…</p>
            ) : positions.length ? (
              positions.map((position) => (
                <div key={position.ticker}>
                  <b>{position.ticker}</b>
                  <span>{position.shares.toLocaleString()}</span>
                  <span>{usd(position.market_value, { cents: true })}</span>
                </div>
              ))
            ) : (
              <p>No open positions are present. Emergency Close cannot be submitted.</p>
            )}
          </section>
          <div className="emergency-advance">
            <span>This action cannot be undone from this interface.</span>
            <button
              type="button"
              disabled={!positions.length || state.isLoading}
              onClick={() => {
                play("emergency");
                setStep("confirm");
              }}
            >
              Continue to explicit confirmation →
            </button>
          </div>
        </>
      ) : (
        <section className="emergency-confirm">
          <span className="microlabel">Step 2 of 2 · Explicit confirmation</span>
          <h3>Confirm the full portfolio close</h3>
          <p>
            This is not a preview. Submitting will close all {positions.length} positions listed in
            the prior step using the endpoint’s fetched prices.
          </p>
          <label>
            <span>Type <b>{expectedName}</b> exactly</span>
            <input
              value={typedName}
              onChange={(event) => setTypedName(event.target.value)}
              autoComplete="off"
              spellCheck={false}
            />
          </label>
          <label className="emergency-check">
            <input
              type="checkbox"
              checked={acknowledged}
              onChange={(event) => setAcknowledged(event.target.checked)}
            />
            <span>
              I understand that every listed position will be removed from the {portfolioName}
              ledger and recorded as an emergency close.
            </span>
          </label>
          {mutation.isError ? (
            <div className="emergency-error" role="alert">
              <b>Emergency Close failed — no success is being inferred.</b>
              <p>{mutation.error instanceof Error ? mutation.error.message : String(mutation.error)}</p>
            </div>
          ) : null}
          <div className="emergency-confirm-actions">
            <button type="button" onClick={() => setStep("scope")}>Back to Scope</button>
            <button
              type="button"
              className="danger"
              disabled={!confirmed || mutation.isPending}
              onClick={() => {
                play("emergency");
                mutation.mutate();
              }}
            >
              {mutation.isPending ? "Closing every position…" : `Close all ${positions.length} positions`}
            </button>
          </div>
        </section>
      )}
    </ContextDrawer>
  );
}
