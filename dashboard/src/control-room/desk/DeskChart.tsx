/** The desk header's equity chart: 1D to all-time, in the open space beside
 *  Closest to stop. Replaced the faint backdrop curve (2026-11-02). */

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { crApi } from "../lib/api";
import { pct, sgn, usd } from "../lib/format";
import { CHART_RANGES, intradaySeries, sessionSeries, type ChartRange } from "./deskChartModel";

const W = 400;
const H = 120;

export default function DeskChart({ pid, hue, priorClose }: { pid: string; hue: string; priorClose: number }) {
  const [range, setRange] = useState<ChartRange>("1M");
  const sessions = useQuery({
    queryKey: ["cr", "equity-curve", pid],
    queryFn: () => crApi.equityCurve(pid),
    staleTime: 300_000,
    refetchInterval: 300_000,
  });
  const intraday = useQuery({
    queryKey: ["cr", "equity-intraday", pid],
    queryFn: () => crApi.equityIntraday(pid),
    enabled: range === "1D",
    staleTime: 120_000,
    refetchInterval: range === "1D" ? 300_000 : false,
  });
  const series =
    range === "1D"
      ? intradaySeries(intraday.data?.points, priorClose)
      : sessionSeries(sessions.data?.points, range);
  const loading = range === "1D" ? intraday.isLoading : sessions.isLoading;

  let line = "";
  let area = "";
  let zero = 0;
  if (series) {
    const lo = Math.min(0, ...series.values);
    const hi = Math.max(0, ...series.values);
    const y = (v: number) => H - 6 - ((v - lo) / (hi - lo || 1)) * (H - 12);
    const x = (i: number) => (i / (series.values.length - 1)) * W;
    const pts = series.values.map((v, i) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`);
    line = pts.join(" ");
    area = `M0,${H} L${pts.join(" L")} L${W},${H} Z`;
    zero = y(0);
  }
  const fill = `deskchart-${pid.replace(/[^a-z0-9]/gi, "")}`;

  return (
    <div className="deskchart">
      <div className="deskchart-head">
        <div className="deskchart-ranges" role="group" aria-label="Chart Range">
          {CHART_RANGES.map((option) => (
            <button
              key={option.key}
              type="button"
              className={range === option.key ? "on" : ""}
              aria-pressed={range === option.key}
              onClick={() => setRange(option.key)}
            >
              {option.label}
            </button>
          ))}
        </div>
        {series ? (
          <span className={`deskchart-change ${sgn(series.changePct)}`}>
            {pct(series.changePct)} · {usd(series.changeUsd, { sign: true, compact: true })}
          </span>
        ) : null}
      </div>
      {series ? (
        <svg key={range} className="deskchart-plot" viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" role="img"
          aria-label={`Equity ${pct(series.changePct)} over ${range === "ALL" ? "all time" : range}`}>
          <defs>
            <linearGradient id={fill} x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor={hue} stopOpacity="0.28" />
              <stop offset="100%" stopColor={hue} stopOpacity="0" />
            </linearGradient>
          </defs>
          <line x1="0" x2={W} y1={zero} y2={zero} className="deskchart-zero" vectorEffect="non-scaling-stroke" />
          <path d={area} fill={`url(#${fill})`} />
          <polyline points={line} fill="none" stroke={hue} strokeWidth="2" strokeLinejoin="round"
            strokeLinecap="round" vectorEffect="non-scaling-stroke" />
        </svg>
      ) : (
        <div className="deskchart-empty">
          {loading
            ? "Loading…"
            : range === "1D"
              ? "No intraday prices for the latest session yet."
              : "Not enough history for this range yet."}
        </div>
      )}
      {range === "1D" && series ? (
        <p className="deskchart-note">Current holdings priced through the session.</p>
      ) : null}
    </div>
  );
}
