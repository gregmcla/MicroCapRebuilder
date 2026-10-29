/** Stop-to-target bar on one shared scale (−15% to +30% of the current price),
 *  so every holding and proposal reads the same: the stop marks line up down
 *  the page and the nearest one is obvious without reading numbers. */

import { isNear, rangeGeometry } from "./rangeMath";

const signed = (n: number) => (n > 0 ? "+" : n < 0 ? "−" : "") + Math.abs(n).toFixed(1);

export default function RangeBar({
  stopPct,
  targetPct,
  entryPct = null,
  trailing,
}: {
  stopPct: number;
  targetPct: number;
  entryPct?: number | null;
  trailing?: string;
}) {
  const g = rangeGeometry(stopPct, targetPct, entryPct);
  const near = isNear(stopPct);
  const W = 240;
  return (
    <span className="phone-rb mono">
      <span className={near ? "phone-near" : ""}>{signed(stopPct)}</span>
      <svg viewBox={`0 0 ${W} 14`} preserveAspectRatio="none" aria-label={`Stop ${signed(stopPct)}%, target ${signed(targetPct)}%`}>
        <line x1={g.stopX * W} x2={g.targetX * W} y1="7" y2="7" stroke="var(--line-2)" strokeWidth="2" />
        <line x1={g.stopX * W} x2={g.nowX * W} y1="7" y2="7" stroke={near ? "var(--signal)" : "var(--ink-3)"} strokeWidth="2" />
        <rect x={g.stopX * W - 1} y="1" width="2" height="12" fill={near ? "var(--signal)" : "var(--ink-2)"} />
        <rect x={g.targetX * W - 0.75} y="2" width="1.5" height="10" fill="var(--ink-3)" />
        {g.entryX !== null ? <rect x={g.entryX * W - 0.5} y="4" width="1" height="6" fill="var(--ink-3)" /> : null}
        <rect x={g.nowX * W - 1.5} y="0" width="3" height="14" rx="1" fill="var(--ink)" />
      </svg>
      <span>{signed(targetPct)}</span>
      <span>{trailing ?? ""}</span>
    </span>
  );
}
