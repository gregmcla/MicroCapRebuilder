import type { CSSProperties } from "react";

/** A curve drawn as a soft glowing backdrop: an area fading out under a line,
 * optionally with a dashed benchmark. Values are normalized to their first. */
export function GlowCurve({
  values,
  bench,
  hue,
  id,
  className,
  style,
}: {
  values: number[];
  bench?: number[];
  hue: string;
  id: string;
  className?: string;
  style?: CSSProperties;
}) {
  if (values.length < 3) return null;
  const W = 300,
    H = 100;
  const norm = (vals: number[]) => vals.map((v) => (v / (vals[0] || 1) - 1) * 100);
  const a = norm(values);
  const b = bench && bench.length > 2 ? norm(bench) : [];
  const all = [...a, ...b];
  const lo = Math.min(...all),
    hi = Math.max(...all);
  const y = (v: number) => H - 8 - ((v - lo) / (hi - lo || 1)) * (H - 16);
  const line = (vals: number[]) => vals.map((v, i) => `${((i / (vals.length - 1)) * W).toFixed(1)},${y(v).toFixed(1)}`).join(" ");
  const top = line(a);
  const gid = `glow-${id.replace(/[^a-z0-9]/gi, "")}`;
  return (
    <svg className={className} style={style} viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" aria-hidden="true">
      <defs>
        <linearGradient id={gid} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor={hue} stopOpacity=".3" />
          <stop offset="1" stopColor={hue} stopOpacity="0" />
        </linearGradient>
      </defs>
      <path d={`M0,${H} L${top.split(" ").join(" L")} L${W},${H} Z`} fill={`url(#${gid})`} />
      {b.length > 0 && <polyline points={line(b)} className="glow-bench" />}
      <polyline points={top} className="glow-line" style={{ stroke: hue }} />
    </svg>
  );
}
