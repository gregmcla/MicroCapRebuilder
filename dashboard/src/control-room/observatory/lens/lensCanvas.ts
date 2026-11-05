/** Shared canvas helpers and types for The Lens. */

import type { LensLayout } from "./lensLayout";
import type { LensClock, LensRun } from "./lensModel";

export interface PmPose {
  tilt: number;
  ap: number;
  th: number;
  wave: number;
}

export const C = { signal: "#A896FF", blue: "#82ACDB", light: "#C1B6FF", pearl: "#ECEFF7", ink: "#8C97AB", green: "#5FC093" };
export const TAU = Math.PI * 2;
export const clamp01 = (x: number) => Math.max(0, Math.min(1, x));
export const noise = (i: number) => {
  const x = Math.sin(i * 127.1) * 43758.5453;
  return x - Math.floor(x);
};
export type G = CanvasRenderingContext2D;
export type Pt = [number, number];

export function line(g: G, pts: Pt[], col: string, al: number, lw: number) {
  g.beginPath();
  pts.forEach(([x, y], i) => (i ? g.lineTo(x, y) : g.moveTo(x, y)));
  g.strokeStyle = col;
  g.globalAlpha = al;
  g.lineWidth = lw;
  g.stroke();
}
export function dot(g: G, x: number, y: number, r: number, col: string, al: number) {
  g.globalAlpha = al;
  g.fillStyle = col;
  g.beginPath();
  g.arc(x, y, r, 0, TAU);
  g.fill();
}
export function bez(p0: Pt, p1: Pt, p2: Pt, p3: Pt, u: number): Pt {
  const v = 1 - u;
  return [
    v * v * v * p0[0] + 3 * v * v * u * p1[0] + 3 * v * u * u * p2[0] + u * u * u * p3[0],
    v * v * v * p0[1] + 3 * v * v * u * p1[1] + 3 * v * u * u * p2[1] + u * u * u * p3[1],
  ];
}
export function rounded(g: G, x: number, y: number, w: number, h: number, r: number) {
  g.beginPath();
  g.roundRect(x, y, w, h, r);
}

export interface Box {
  i: number;
  x: number;
  y: number;
  w: number;
  h: number;
}

/** Everything that survives from frame to frame but is not the run's truth. */
export interface LensMemory {
  wall: number;
  lx: number | null;
  ly: number | null;
  la: number;
  pupil: number;
  pose: PmPose;
  light: [number, number, number] | null;
  odo: number | null;
  sprites: Map<string, HTMLCanvasElement & { lw?: number; lh?: number }>;
  bloom: HTMLCanvasElement | null;
  alpha: number[];
  medians: Record<string, number | null> | null;
  boxes: Box[];
  near: string | null;
  frameCost: number;
  frames: number;
  cap: number;
  layout: { key: string; run: LensRun; l: LensLayout } | null;
}

export const newMemory = (): LensMemory => ({
  wall: 0,
  lx: null,
  ly: null,
  la: 0,
  pupil: 1,
  pose: { tilt: 0.48, ap: 1.16, th: 0.11, wave: 0.01 },
  light: null,
  odo: null,
  sprites: new Map(),
  bloom: null,
  alpha: [],
  medians: null,
  boxes: [],
  near: null,
  frameCost: 0,
  frames: 0,
  cap: 2,
  layout: null,
});

export interface LensScene {
  run: LensRun;
  clock: LensClock;
  t: number;
  dt: number;
  /** The trade the operator clicked in the book, if any. */
  sel: number | null;
  mx: number | null;
  my: number | null;
  reduced: boolean;
  mono: string;
  sans: string;
  /** What the eye reads when nothing is in focus: the desk's name. */
  short: string;
}

/** Which trade the eye and panel describe. They change with the caption, not after it. */
export function focusPick(s: LensScene): number {
  const { run, clock: c, t, sel } = s;
  if (sel != null) return sel;
  let fp = -1;
  run.trades.forEach((_, i) => {
    const lead = 0.2 * c.fl;
    if (t >= c.planAt(i) + lead && t < c.thesisAt && (i + 1 >= run.trades.length || t < c.planAt(i + 1) + lead)) fp = i;
  });
  return fp;
}

export function hoveredName(s: LensScene, l: LensLayout): string | null {
  const { run, clock, t, sel, mx, my } = s;
  if (t < clock.end - 0.5 || sel != null || mx == null || my == null || mx <= l.left || mx >= l.right || my <= l.top || my >= l.bottom) return null;
  let best = -1,
    bd = 1e9;
  for (let i = 0; i < l.count; i++) {
    const cell = l.map[i];
    if (!cell) continue;
    const d = Math.hypot(cell.x - mx, cell.y - my);
    if (d < bd) {
      bd = d;
      best = i;
    }
  }
  return best >= 0 ? run.cast[best][0] : null;
}

