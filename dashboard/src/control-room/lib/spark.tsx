/** Tiny SVG charts — exact port of the prototype's spark/dualLine
 *  (shared/proto.js). Path math preserved to the decimal (lib/sparkmath). */

import { sparkPath } from "./sparkmath";

export function Spark({ values, w, h, cls }: { values: number[]; w: number; h: number; cls?: string }) {
  return (
    <svg
      className={"spark " + (cls || "")}
      width={w}
      height={h}
      viewBox={`0 0 ${w} ${h}`}
      preserveAspectRatio="none"
      aria-hidden="true"
    >
      <path pathLength={1} d={sparkPath(values, w, h)} fill="none" vectorEffect="non-scaling-stroke" />
    </svg>
  );
}

/** Dual-line equity vs benchmark, normalized to % return from first point. */
export function DualLine({
  a, b, w, h, clsA, clsB,
}: { a: number[]; b: number[]; w: number; h: number; clsA?: string; clsB?: string }) {
  const norm = (vals: number[]) => {
    const base = vals[0] || 1;
    return vals.map((v) => (v / base - 1) * 100);
  };
  const na = norm(a);
  const nb = norm(b);
  const all = na.concat(nb);
  const min = Math.min(...all);
  const max = Math.max(...all);
  const span = max - min || 1;
  const pad = 3;
  const path = (vals: number[]) => {
    const n = vals.length;
    return vals
      .map((v, i) => {
        const x = pad + (i / (n - 1)) * (w - 2 * pad);
        const y = h - pad - ((v - min) / span) * (h - 2 * pad);
        return (i ? "L" : "M") + x.toFixed(1) + " " + y.toFixed(1);
      })
      .join(" ");
  };
  const zy = h - pad - ((0 - min) / span) * (h - 2 * pad);
  return (
    <svg width={w} height={h} viewBox={`0 0 ${w} ${h}`} aria-hidden="true">
      <line className="zeroline" x1={0} y1={Number(zy.toFixed(1))} x2={w} y2={Number(zy.toFixed(1))} />
      <path className={clsB || "bench"} d={path(nb)} fill="none" />
      <path className={clsA || "you"} d={path(na)} fill="none" />
    </svg>
  );
}
