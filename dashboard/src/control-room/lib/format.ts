/** Formatting — exact port of the prototype's PROTO helpers (shared/proto.js).
 *  The minus sign is U+2212 to match the approved visual contract. */

export interface UsdOpts {
  compact?: boolean;
  cents?: boolean;
  sign?: boolean;
}

export function usd(n: number, opts: UsdOpts = {}): string {
  const abs = Math.abs(n);
  let s: string;
  if (opts.compact) {
    // Pick the unit on the rounded value: $999,825 reads $1.00M, not $1000K.
    if (abs >= 999_500) s = "$" + (abs / 1e6).toFixed(abs >= 1e7 ? 1 : 2) + "M";
    else if (abs >= 999.5) s = "$" + (abs / 1e3).toFixed(abs >= 1e5 ? 0 : 1) + "K";
    else s = "$" + abs.toFixed(0);
  } else {
    s = "$" + abs.toLocaleString("en-US", {
      maximumFractionDigits: opts.cents ? 2 : 0,
      minimumFractionDigits: opts.cents ? 2 : 0,
    });
  }
  return (n < 0 ? "−" : opts.sign ? "+" : "") + s;
}

export function pct(n: number, opts: { dp?: number; sign?: boolean } = {}): string {
  const s = Math.abs(n).toFixed(opts.dp != null ? opts.dp : 2) + "%";
  return (n < 0 ? "−" : opts.sign === false ? "" : "+") + s;
}

export function num(n: number): string {
  return Number(n).toLocaleString("en-US", { maximumFractionDigits: 0 });
}

/** Sign class helper: 'pos' | 'neg' | 'flat'. */
export function sgn(n: number): "pos" | "neg" | "flat" {
  return n > 0.0001 ? "pos" : n < -0.0001 ? "neg" : "flat";
}

/** Age like "3h 12m" / "0:48" for dock items. */
export function age(seconds: number): string {
  if (!Number.isFinite(seconds) || seconds < 0) return "—";
  if (seconds < 3600) {
    const m = Math.floor(seconds / 60);
    const s = Math.floor(seconds % 60);
    return `${m}:${String(s).padStart(2, "0")}`;
  }
  const h = Math.floor(seconds / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  return `${h}h ${String(m).padStart(2, "0")}m`;
}

/** m:ss for deliberation clocks. */
export function mss(seconds: number): string {
  const s = Math.max(0, Math.round(seconds));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}
