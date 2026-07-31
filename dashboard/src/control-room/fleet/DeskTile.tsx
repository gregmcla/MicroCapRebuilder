/** Desk instrument tile — port of b-common.js tile() (non-focus branch).
 *  Quiet when nominal, unmistakable when not; one pulse fleet-wide. */

import type { PortfolioState, PortfolioSummary } from "../../lib/types";
import type { DeskException, DeskStatus } from "../lib/types";
import { pct, sgn, usd, mss } from "../lib/format";
import { deskCalc, isHot, mandateHint, posLabel, seriesReturn } from "../lib/derive";
import { Spark } from "../lib/spark";
import { to } from "../router";

function compactException(exception: DeskException): string {
  if (exception.code === "FROZEN_QUOTES") {
    const count = exception.text.match(/^(\d+)/)?.[1];
    return count ? `STALE PRICES · ${count}` : "STALE PRICES";
  }
  if (exception.code === "OVER_CAP") {
    const cap = exception.text.match(/OVER CAP\s+(\d+)>(\d+)/i);
    return cap ? `OVER CAP · ${cap[1]}/${cap[2]}` : "OVER CAP";
  }
  return exception.text;
}

export function Statusline({
  status,
  compact = false,
}: {
  status: DeskStatus | undefined;
  compact?: boolean;
}) {
  const exceptions = status?.exceptions ?? [];
  if (!exceptions.length) {
    return (
      <span className="allok">
        <span className="led" aria-hidden="true"></span>ALL NOMINAL ✓
      </span>
    );
  }
  return (
    <>
      {exceptions.map((e) => (
        <span
          key={e.code + e.text}
          className={"exc" + (e.info ? " info" : "")}
          title={compact ? e.text : undefined}
        >
          {compact ? compactException(e) : e.text}
        </span>
      ))}
    </>
  );
}

export default function DeskTile({
  summary,
  status,
  state,
  code,
  deliberating,
  deliberateElapsedS,
  typicalBand,
}: {
  summary: PortfolioSummary;
  status: DeskStatus | undefined;
  state: PortfolioState | undefined;
  code: string;
  deliberating?: boolean;
  deliberateElapsedS?: number | null;
  typicalBand?: string | null;
}) {
  const id = summary.id;
  const equity = summary.equity;
  const dayPnl = summary.day_pnl;
  const dayPct = equity - dayPnl !== 0 ? (dayPnl / (equity - dayPnl)) * 100 : 0;

  const calc = state ? deskCalc(state) : null;
  const s30 = calc?.s30 ?? (summary.equity_curve ?? []).slice(-22);
  const trend30 = calc?.trend30 ?? (s30.length > 2 ? seriesReturn(s30) : 0);
  const nearStop = state ? state.positions.filter(isHot).length : 0;
  const deployPct = summary.deployed_pct ?? (calc ? calc.deployPct : 0);
  const nPos = summary.num_positions;
  const maxPositions =
    state && typeof state.config?.max_positions === "number"
      ? (state.config.max_positions as number)
      : null;
  const hint = mandateHint(state?.config);

  const showPending = !!status?.pending && !deliberating;
  const cls = [
    "tile",
    trend30 > 0.4 ? "up" : trend30 < -0.4 ? "down" : "",
    status?.led === "warn" ? "attn" : "",
    summary.status === "incubating" ? "incub" : "",
  ]
    .filter(Boolean)
    .join(" ");

  return (
    <a className={cls} href={deliberating ? to.observatory(id) : to.desk(id)} aria-label={`Focus ${summary.name}`}>
      {showPending ? (
        <span className={"pendbadge" + (status?.pulse ? " pulse" : "")}>
          {status!.pending} TO REVIEW
        </span>
      ) : null}
      <div className="thead">
        <span className="code">{code}</span>
        <span className="tname">{summary.name.toUpperCase()}</span>
        {showPending ? null : (
          <span
            className={"led " + (deliberating ? "info" : status?.led ?? "off")}
            aria-hidden="true"
          ></span>
        )}
      </div>
      <div className="eq">{usd(equity)}</div>
      <div className={"day " + sgn(dayPnl)}>
        {usd(dayPnl, { sign: true })} · {pct(dayPct)} today
      </div>
      {deliberating ? (
        <div className="analyzing">
          ANALYZING — PM DELIBERATING{deliberateElapsedS != null ? ` · ${mss(deliberateElapsedS)}` : ""}{" "}
          {typicalBand ? <small>typical {typicalBand}</small> : null}
        </div>
      ) : (
        <div className="mandate-hint">{hint}</div>
      )}
      <div className="trendrow">
        {s30.length > 2 ? (
          <Spark values={s30} w={200} h={26} />
        ) : (
          <span
            style={{
              fontFamily: "var(--mono)",
              fontSize: 10,
              color: "var(--ink-3)",
              letterSpacing: "0.1em",
            }}
          >
            AWAITING FIRST SESSION
          </span>
        )}
        <span className="trendlabel">
          30D <b className={sgn(trend30)}>{s30.length > 2 ? pct(trend30, { dp: 1 }) : "—"}</b>
        </span>
      </div>
      <div className="factline">
        <span>
          <span className="fl-k">Deployed</span>
          {deployPct.toFixed(0)}%
        </span>
        <span>
          <span className="fl-k">Cash</span>
          {usd(summary.cash, { compact: true })}
        </span>
        <span>
          <span className="fl-k">Pos</span>
          {posLabel(nPos, maxPositions)}
          {nearStop ? (
            <>
              {" · "}
              <span className="warntxt">{nearStop} near stop ⚠</span>
            </>
          ) : null}
        </span>
      </div>
      <div className="statusline">
        <Statusline status={status} compact />
      </div>
    </a>
  );
}
