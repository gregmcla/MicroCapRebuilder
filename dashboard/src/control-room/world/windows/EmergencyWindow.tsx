// Close Every Position: scope, then typed name plus acknowledgement, then receipts. Same call as Classic.
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { play } from "../../../lib/sounds";
import { crApi } from "../../lib/api";
import { usd } from "../../lib/format";
import { useDeskState } from "../../lib/hooks";

const money = (n: number) => usd(n, { cents: true });

export default function EmergencyWindow({ pid, name, onBack, onRecord }: { pid: string; name: string; onBack(): void; onRecord(): void }) {
  const qc = useQueryClient();
  const state = useDeskState(pid);
  const [step, setStep] = useState<"scope" | "confirm" | "result">("scope");
  const [typed, setTyped] = useState("");
  const [ack, setAck] = useState(false);
  const positions = state.data?.positions ?? [];
  const expected = name.trim();
  const confirmed = typed.trim() === expected && ack;
  const n = positions.length;
  const close = useMutation({
    mutationFn: () => crApi.closeAll(pid),
    onSuccess: async () => {
      play("success");
      setStep("result");
      await Promise.all(
        [["state", pid], ["overview"], ["status-vector"], ["obligations"], ["risk", pid], ["warnings", pid], ["trade-reviews", pid], ["operations"]].map((k) => qc.invalidateQueries({ queryKey: ["cr", ...k] })),
      );
    },
    onError: () => play("error"),
  });
  return (
    <div className="lm-win narrow" role="dialog" aria-label={`Close every position on ${name}`}>
      <header>
        <div>
          <h2>Close Every Position</h2>
          <p className="lm-lead" style={{ margin: "2px 0 0" }}>{name}</p>
        </div>
        <button type="button" className="lm-btn sm" onClick={onBack}>Close Window</button>
      </header>
      {step === "result" && close.data ? (
        <>
          <div className="pscroll" aria-live="polite">
            <p className="lm-saved"><b>{close.data.closed} Positions Closed</b> {close.data.message}</p>
            <div className="lm-ro"><span>Total Proceeds</span><b>{money(close.data.total_value)}</b></div>
            <div className="lm-ro"><span>Recorded P&amp;L</span><b className={close.data.total_pnl >= 0 ? "pos" : "neg"}>{usd(close.data.total_pnl, { sign: true, cents: true })}</b></div>
            <h3>Receipts</h3>
            {close.data.positions.map((p) => (
              <div key={p.transaction_id} className="lm-ro">
                <span>{p.ticker}, {p.shares.toLocaleString("en-US")} Shares At {money(p.price)}</span>
                <b>{p.transaction_id}</b>
              </div>
            ))}
          </div>
          <div className="lm-foot">
            <span />
            <button type="button" className="lm-btn" onClick={onRecord}>Open Operations</button>
          </div>
        </>
      ) : step === "scope" ? (
        <>
          <div className="pscroll">
            <p className="lm-lead">Sells every holding on this desk at the market price, writes one emergency close to the ledger for each, and removes them all together. The desk itself stays.</p>
            <div className="lm-ro"><span>Open Positions</span><b>{n}</b></div>
            <div className="lm-ro"><span>Current Equity</span><b>{money(state.data?.total_equity ?? 0)}</b></div>
            <div className="lm-ro"><span>Positions Value</span><b>{money(state.data?.positions_value ?? 0)}</b></div>
            {state.isLoading ? (
              <p className="lm-empty">Loading the positions…</p>
            ) : n ? (
              <table className="lm-tb" style={{ marginTop: 14 }}>
                <thead>
                  <tr><th>Position</th><th className="r">Shares</th><th className="r">Value</th></tr>
                </thead>
                <tbody>
                  {positions.map((p) => (
                    <tr key={`${p.ticker}:${pid}`}>
                      <td style={{ fontWeight: 600 }}>{p.ticker}</td>
                      <td className="r">{p.shares.toLocaleString("en-US")}</td>
                      <td className="r">{money(p.market_value)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : (
              <p className="lm-empty">No open positions, so there is nothing to close.</p>
            )}
          </div>
          <div className="lm-foot">
            <span>This can’t be undone from here.</span>
            <button
              type="button"
              className="lm-btn dq"
              disabled={!n || state.isLoading}
              onClick={() => {
                play("emergency");
                setStep("confirm");
              }}
            >
              Continue To Confirmation
            </button>
          </div>
        </>
      ) : (
        <>
          <div className="pscroll">
            <p className="lm-lead">This isn’t a preview. Confirming closes all {n} positions at the market price.</p>
            <label className="lm-fld">
              <span>Type {expected} To Confirm</span>
              <input className="lm-input" value={typed} onChange={(e) => setTyped(e.target.value)} autoComplete="off" spellCheck={false} />
            </label>
            <label className="lm-check">
              <input type="checkbox" checked={ack} onChange={(e) => setAck(e.target.checked)} />
              <span>I understand every listed position will be removed from {name} and recorded as an emergency close.</span>
            </label>
            {close.isError ? <p className="lm-warn" role="alert"><b>Close Every Position Failed, Nothing Is Assumed To Have Closed</b> {(close.error as Error).message}</p> : null}
          </div>
          <div className="lm-foot">
            <button type="button" className="lm-btn" onClick={() => setStep("scope")}>Back</button>
            <button
              type="button"
              className="lm-btn dan"
              disabled={!confirmed || close.isPending}
              onClick={() => {
                play("emergency");
                close.mutate();
              }}
            >
              {close.isPending ? "Closing Every Position…" : `Close All ${n} Positions`}
            </button>
          </div>
        </>
      )}
    </div>
  );
}
