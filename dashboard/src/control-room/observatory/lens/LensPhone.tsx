/** The Lens on a phone: the same truth as a reading view, with no canvas. */

import { useRef } from "react";
import { to } from "../../router";
import { isFallbackRun } from "./lensModel";
import { CaptionText, type LensViewProps } from "./LensView";
import AnalysisFallbackNotice from "../AnalysisFallbackNotice";
import { tradeStateAt } from "./drawBook";
import { useLensRun } from "./useLensRun";
import "./lens.css";

const WORD = { proposed: "Proposed", checking: "Checking", passed: "Passed", modified: "Modified", rejected: "Rejected" } as const;

export default function LensPhone(props: LensViewProps) {
  const { pid, name, mode, progress, trace, packet, scanUniverse, connectionError, running } = props;
  const timeRef = useRef(0);
  const pl = useLensRun({ progress, trace, packet, universe: scanUniverse, frozen: !!connectionError && running }, timeRef);
  const { run, clock: k, t, frame } = pl;
  const hasRun = (progress?.stages?.length ?? 0) > 0;
  const lost = !!connectionError && running;
  const shown = run.trades.map((tr, i) => ({ tr, i })).filter(({ i }) => t >= k.planAt(i));
  return (
    <section className="lens-phone" aria-label={`${name} Analyze`}>
      <a className="lens-back" href={to.desk(pid)}>
        ← {name}
      </a>
      <h2>{lost ? "Connection lost" : hasRun ? frame.title : props.waiting ? "Starting the run" : "No run to show yet"}</h2>
      {hasRun ? (
        <div className="lens-funnel">
          {frame.pipeline.map((c) => (
            <div key={c.name}>
              <span>{c.name}</span>
              <b className="mono">{c.value}</b>
              <small>{c.unit}</small>
            </div>
          ))}
        </div>
      ) : null}
      {complete(run.status) && isFallbackRun(trace, packet) ? <AnalysisFallbackNotice hasProposals={run.trades.length > 0} /> : null}
      <p className="lens-phone-cap">{lost ? `The screen stopped here because updates stopped arriving: ${connectionError}` : hasRun ? <CaptionText caption={{ ...frame.caption, text: frame.caption.text.replace(" Hover any name to read it.", "") }} /> : null}</p>
      {shown.length ? (
        <ul className="lens-trades">
          {shown.map(({ tr, i }) => (
            <li key={tr.ticker}>
              <span className="mono">
                <b>
                  {tr.side === "buy" ? "Buy" : "Sell"} {tr.ticker}
                </b>
                <i>{WORD[tradeStateAt(tr, i, t, k)]}</i>
              </span>
              <small className="mono">
                {tr.shares.toLocaleString("en-US")} @ ${tr.price.toFixed(2)}
              </small>
              {tr.reason ? <p>{tr.reason}</p> : null}
              {tr.rejection ? <p>Rejected: {tr.rejection}</p> : null}
            </li>
          ))}
        </ul>
      ) : null}
      {packet && frame.caption.review ? (
        <a className="lens-btn primary" href={to.review(pid, undefined, mode)}>
          Open Trade Review
        </a>
      ) : null}
    </section>
  );
}

const complete = (status: string) => status === "complete";
