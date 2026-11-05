/** Where everything sits on The Lens: market, board, PM, limits, book, left to
 *  right. Pure, so it is the same every frame and can be tested. */

import type { LensRun } from "./lensModel";

export const SHORT_SECTOR: Record<string, string> = {
  "Financial Services": "Financials",
  Healthcare: "Health",
  Technology: "Tech",
  "Consumer Cyclical": "Cyclical",
  Energy: "Energy",
  Industrials: "Industrials",
  Utilities: "Utilities",
  "Real Estate": "REITs",
  "Consumer Defensive": "Staples",
  "Basic Materials": "Materials",
  "Communication Services": "Comms",
};

export const sectorLabel = (name: string) => SHORT_SECTOR[name] ?? name;
/** Measured widths of the heading at its smallest size, 12.5px semibold. */
const HEADING_WIDTH: Record<string, number> = { Financials: 60, Health: 41, Tech: 29, Energy: 42, Industrials: 63, Cyclical: 48, Utilities: 50, REITs: 35, Staples: 46, Materials: 56, Comms: 46 };
export const headingWidth = (name: string) => HEADING_WIDTH[sectorLabel(name)] ?? sectorLabel(name).length * 6.8;

export interface LensSector {
  name: string;
  ids: number[];
  cols: number;
  x: number;
  w: number;
}

export interface LensCell {
  x: number;
  y: number;
  si: number;
}

export interface LensLayout {
  W: number;
  H: number;
  compact: boolean;
  bookW: number;
  bayW: number;
  left: number;
  right: number;
  headY: number;
  top: number;
  bottom: number;
  rowH: number;
  textScale: number;
  count: number;
  secs: LensSector[];
  map: (LensCell | undefined)[];
  ex: number;
  ey: number;
  Rr: number;
  gx: number;
  bx: number;
  bw: number;
  RL: number;
  rh: number;
  heldTop: number;
  rowY(i: number): number;
  heldY(i: number): number;
  cellOf(ticker: string): LensCell | null;
}

const CELL = 45;
const GAP = 6;

export function layout(run: LensRun, W: number, H: number): LensLayout {
  const compact = W < 900;
  const bookW = compact ? 0 : Math.max(226, Math.min(290, W * 0.21));
  const bayW = compact ? 0 : Math.max(186, Math.min(236, W * 0.165));
  const left = 20;
  const right = W - bookW - bayW - (compact ? 20 : 0);
  const headY = 58;
  const top = headY + 40;
  const bottom = H - 88;
  const sized = new Map<string, number>();
  for (const c of run.cast) if (c[2]) sized.set(c[2], (sized.get(c[2]) ?? 0) + 1);
  const most = Math.max(1, ...sized.values());
  const rowH = Math.min(34, Math.max(20, (bottom - top) / most));
  const textScale = Math.min(1.35, rowH / 20);
  const rows = Math.max(4, Math.floor((bottom - top) / rowH));
  const avail = right - left;
  const floor = Math.max(run.depth, 120);

  const sectorsFor = (count: number): LensSector[] => {
    const m = new Map<string, number[]>();
    for (let i = 0; i < count; i++) {
      const k = run.cast[i][2];
      if (!k) continue;
      m.set(k, [...(m.get(k) ?? []), i]);
    }
    return [...m.entries()]
      .map(([name, ids]) => ({ name, ids, cols: Math.ceil(ids.length / rows), x: 0, w: 0 }))
      .sort((a, b) => b.ids.length - a.ids.length);
  };

  let count = run.cast.length;
  let secs = sectorsFor(count);
  const needs = (list: LensSector[]) => list.reduce((a, s) => a + Math.max(s.cols * CELL, headingWidth(s.name)), 0) + Math.max(0, list.length - 1) * GAP;
  while (needs(secs) > avail && count > floor) {
    count = Math.max(floor, count - 4);
    secs = sectorsFor(count);
  }

  // Every heading gets its width first. Columns share what is left, up to a limit.
  const gaps = Math.max(0, secs.length - 1) * GAP;
  const labels = secs.map((s) => headingWidth(s.name));
  const labelTotal = labels.reduce((a, b) => a + b, 0);
  const spare = Math.max(0, avail - gaps - labelTotal);
  const deficits = secs.map((s, i) => Math.max(0, s.cols * CELL - labels[i]));
  const deficitTotal = deficits.reduce((a, b) => a + b, 0);
  const fill = deficitTotal > 0 ? Math.min(1, spare / deficitTotal) : 1;
  const widths = secs.map((_, i) => labels[i] + deficits[i] * fill);
  const widthTotal = widths.reduce((a, b) => a + b, 0);
  const stretch = widthTotal > 0 ? Math.min(3, Math.max(1, (avail - gaps) / widthTotal)) : 1;

  const map: (LensCell | undefined)[] = [];
  const index = new Map<string, number>();
  let x = left;
  secs.forEach((s, si) => {
    s.x = x;
    s.w = widths[si] * stretch;
    const cellW = s.w / s.cols;
    s.ids.forEach((id, k) => {
      const c = Math.floor(k / rows),
        r = k % rows;
      map[id] = { x: x + (c + 0.5) * cellW, y: top + (r + 0.5) * rowH, si };
      index.set(run.cast[id][0], id);
    });
    x += s.w + GAP;
  });

  const n = run.trades.length,
    hN = run.held.length;
  const y0 = 112;
  const heldH = hN ? 34 + hN * 21 : 0;
  const rh = Math.max(46, Math.min(58, (H - y0 - 20 - heldH) / Math.max(1, n)));
  const heldTop = y0 + n * rh + (n ? 8 : 0);
  return {
    W,
    H,
    compact,
    bookW,
    bayW,
    left,
    right,
    headY,
    top,
    bottom,
    rowH,
    textScale,
    count,
    secs,
    map,
    ex: compact ? W - 70 : right + bayW / 2,
    ey: compact ? H - 120 : Math.max(150, H * 0.3),
    Rr: compact ? 44 : Math.min(bayW * 0.31, 74),
    gx: W - bookW - 2,
    bx: W - bookW + 16,
    bw: bookW - 32,
    RL: 58,
    rh,
    heldTop,
    rowY: (i) => y0 + i * rh,
    heldY: (i) => heldTop + 32 + i * 21,
    cellOf: (ticker) => {
      const id = index.get(ticker);
      return id == null ? null : (map[id] ?? null);
    },
  };
}
