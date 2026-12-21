// The Liquid Metal world: a WebGL scene with the PM at the center and what it works with around it.
// No React and no API access. The React shell gives it desks and tells it where to go; it reports
// clicks back. Ported from the approved prototype (docs/design/liquid-metal/prototype/app.js).
import { BF, BG, BLOB, BV, FSQ } from "./shaders";
import { byRealMove } from "../model";
import { signedPct } from "../sections/text";
import {
  V,
  clamp,
  damp,
  dampV,
  ease,
  easeOut,
  fib,
  hash,
  hexToLinear,
  lerp,
  lookM,
  mulM,
  persp,
  sstep,
  type Vec3,
} from "./math";

export interface ScenePosition {
  ticker: string;
  value: number;
  pnlPct: number;
  price: number;
  stop: number | null;
  sector: string;
}
export interface SceneCandidate {
  ticker: string;
  score: number;
  sector: string;
  held: boolean;
}
export interface SceneDesk {
  id: string;
  name: string;
  equity: number;
  day: number;
  dayLabel: string;
  note: string | null;
  signal: string | null;
  dim: boolean;
  hue: string;
  text: string;
  positions: ScenePosition[];
  candidates: SceneCandidate[];
}
export type SceneView = "fleet" | "desk";
export type SceneTab = "book" | "watch" | "review";
export interface ScenePick {
  ticker: string;
  sector: string;
  side: "buy" | "sell" | "stopped" | "cand";
  /** A candidate's real percent move over the last five daily closes. */
  move?: number | null;
  value: number;
  state: "none" | "accept" | "reject" | "need" | "pass";
}
export type SceneLens = "size" | "sector" | "gain" | "stop";
export type QuickJob = "scan" | "update" | "updateall";

export interface SceneCallbacks {
  onDesk(id: string): void;
  onHolding(ticker: string, kind: SceneTab): void;
  onEmpty(): void;
  onSettled(view: SceneView, deskId: string | null): void;
  onLost(reason: string): void;
  onPickHover?(ticker: string | null): void;
}
export interface WorldScene {
  setDesks(desks: SceneDesk[]): void;
  goFleet(): void;
  goDesk(id: string): void;
  setTab(tab: SceneTab): void;
  setLens(lens: SceneLens): void;
  setScroll(px: number, dockX: number, dockY: number): void;
  setHero(ticker: string | null): void;
  /** Trade Review: picks as orbs around the PM. Null returns to the book. */
  setPicks(picks: ScenePick[] | null, shift?: number): void;
  setScanning(on: boolean): void;
  pickScreen(ticker: string): { x: number; y: number; r: number } | null;
  hoverPick(ticker: string | null): void;
  setDimmed(on: boolean): void;
  quick(job: QuickJob, onTick?: (done: number, total: number) => void, onEnd?: () => void): void;
  fps(): number;
  destroy(): void;
}

const SEC_HUE: Record<string, string> = {
  Technology: "#3F86FF",
  "Communication Services": "#9163FF",
  "Consumer Cyclical": "#FF4F97",
  "Consumer Defensive": "#C574EA",
  "Financial Services": "#F0AE25",
  Healthcare: "#1FC8B4",
  Industrials: "#D7843F",
  Energy: "#FF6F24",
  "Basic Materials": "#A0C231",
  Utilities: "#33BDF0",
  "Real Estate": "#E661CC",
};
const SECT_TEXT: Record<string, [number, number, number]> = {
  Technology: [143, 178, 255],
  "Communication Services": [169, 155, 255],
  "Consumer Cyclical": [242, 143, 184],
  "Consumer Defensive": [200, 162, 245],
  "Financial Services": [232, 194, 122],
  Healthcare: [95, 216, 208],
  Industrials: [214, 186, 150],
  Energy: [255, 157, 92],
  "Basic Materials": [184, 201, 106],
  Utilities: [121, 210, 242],
  "Real Estate": [228, 139, 214],
};
export const sectorCss = (s: string) => {
  const c = SECT_TEXT[s] ?? [180, 186, 196];
  return `rgb(${c[0]},${c[1]},${c[2]})`;
};
const STEEL: Vec3 = [0.56, 0.57, 0.6];
const secCol = (s: string): Vec3 => {
  const h = SEC_HUE[s];
  if (!h) return STEEL;
  const c = hexToLinear(h);
  const g = (c[0] + c[1] + c[2]) / 3;
  return [lerp(g, c[0], 0.84), lerp(g, c[1], 0.84), lerp(g, c[2], 0.84)];
};
const shortSector = (s: string) =>
  s
    .replace("Consumer ", "")
    .replace("Communication Services", "Communication")
    .replace("Financial Services", "Financials")
    .replace("Basic Materials", "Materials");

interface Holding {
  key: string;
  kind: SceneTab;
  sector: string;
  pos: ScenePosition | null;
  cand: SceneCandidate | null;
  pick: ScenePick | null;
  f: Vec3;
  sz: number;
  w: Vec3;
  vs: number;
  hov: number;
  flash: number;
  dA: number;
  vis: number;
  lay: Vec3;
  col: Vec3;
  init: boolean;
}
interface Orb {
  m: SceneDesk;
  ang: number;
  r: number;
  w: Vec3;
  rw: number | null;
  base: Vec3;
  alpha: number;
  hov: number;
  flash: number;
  col: Vec3;
  hs: Holding[];
  wl: Holding[];
  pk: Holding[];
}
interface Arm {
  on: number;
  reach: number;
  rg: number;
  p: Vec3;
  tgt: Vec3 | null;
  gap: number;
  bend: number;
}
interface Program {
  p: WebGLProgram;
  u: Record<string, WebGLUniformLocation | null>;
}

const FOV = 0.6;
// Home keeps orbs below the top bar and their words on screen and clear of the PM. Words don't scale with the
// world, so these are screen pixels. The label allows for a name, equity, Today and a signal.
const HOME_TOP_PX = 66;
const HOME_LABEL_PX = 104;
const STR = 11;
const DUST = 1500;

function fail(msg: string): never {
  throw new Error(msg);
}

export function createWorldScene(
  canvas: HTMLCanvasElement,
  ov: HTMLCanvasElement,
  hitsEl: HTMLElement,
  cb: SceneCallbacks,
): WorldScene {
  const gl = canvas.getContext("webgl2", { antialias: false, alpha: false, powerPreference: "high-performance" }) ?? fail("WebGL2 is not available in this browser.");
  const ctx = ov.getContext("2d") ?? fail("Canvas 2D is not available in this browser.");

  const shader = (t: number, src: string) => {
    const s = gl.createShader(t) ?? fail("Could not create a shader.");
    gl.shaderSource(s, "#version 300 es\nprecision highp float;precision highp int;\n" + src);
    gl.compileShader(s);
    if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) fail(gl.getShaderInfoLog(s) ?? "Shader compile failed.");
    return s;
  };
  const prog = (vs: string, fs: string): Program => {
    const p = gl.createProgram() ?? fail("Could not create a program.");
    gl.attachShader(p, shader(gl.VERTEX_SHADER, vs));
    gl.attachShader(p, shader(gl.FRAGMENT_SHADER, fs));
    gl.linkProgram(p);
    if (!gl.getProgramParameter(p, gl.LINK_STATUS)) fail(gl.getProgramInfoLog(p) ?? "Program link failed.");
    const u: Program["u"] = {};
    const n = gl.getProgramParameter(p, gl.ACTIVE_UNIFORMS) as number;
    for (let i = 0; i < n; i++) {
      const a = gl.getActiveUniform(p, i);
      if (a) u[a.name.replace("[0]", "")] = gl.getUniformLocation(p, a.name);
    }
    return { p, u };
  };
  const pBG = prog(FSQ, BG);
  const pB = prog(BV, BF);
  const pBlob = prog(FSQ, BLOB);
  const emptyV = gl.createVertexArray();
  const fsq = () => {
    gl.bindVertexArray(emptyV);
    gl.drawArrays(gl.TRIANGLES, 0, 3);
  };

  // ---------- Dust: quiet market behind the desks
  const dustPos = new Float32Array(DUST * 3);
  for (let i = 0; i < DUST; i++) {
    const g1 = (hash(i * 3 + 1) + hash(i * 7 + 2) + hash(i * 11 + 3)) / 3 - 0.5;
    const g2 = (hash(i * 5 + 4) + hash(i * 13 + 5) + hash(i * 17 + 6)) / 3 - 0.5;
    dustPos[i * 3] = g1 * 42;
    dustPos[i * 3 + 1] = g2 * 26;
    dustPos[i * 3 + 2] = -12 - hash(i * 19 + 7) * 14;
  }

  // ---------- State
  let orbs: Orb[] = [];
  let view: SceneView = "fleet";
  let desk: Orb | null = null;
  let tr: { k: "enter" | "exit"; t: number; d: Orb } | null = null;
  let tab: SceneTab = "book";
  let lens: SceneLens = "size";
  let hover: string | null = null;
  let hero: string | null = null;
  let dimmed = false;
  let quickJob: {
    k: QuickJob;
    t: number;
    i: number;
    onTick?: (done: number, total: number) => void;
    onEnd?: () => void;
  } | null = null;
  let scanR = -1;
  let scanning = false;
  let scanT = 0;
  let pickShift: number | null = null;
  let secLabels: { k: string; p: Vec3; pct: number; L: Holding[] }[] = [];
  const S = { z: 0, pz: 0, intro: 0, dust: 0.2, tint: [0, 0, 0] as Vec3, sc: 0, sy: 0, sb: 0, deep: 0, dockX: 60, dockY: 100, sxG: 0 };
  const pm = {
    c: [0, 0.1, 0] as Vec3,
    goal: [0, 0.1, 0] as Vec3,
    R: 0.01,
    Rg: 1.2,
    vel: [0, 0, 1] as Vec3,
    str: 1,
    arms: [0, 1, 2].map((i): Arm => ({ on: 0, reach: 0, rg: 0, p: [0, 0, 0], tgt: null, gap: 0.02, bend: i ? (i === 1 ? -1 : 0.6) : 1 })),
    rip: [
      { d: [0, 0, 1] as Vec3, t: 9 },
      { d: [0, 1, 0] as Vec3, t: 9 },
    ],
    ripI: 0,
  };
  const reduced = matchMedia("(prefers-reduced-motion: reduce)");
  const ripple = (d: Vec3 = [0, 0.15, 1]) => {
    if (reduced.matches) return;
    const r = pm.rip[pm.ripI++ % 2];
    r.d = V.norm(d);
    r.t = 0;
  };
  let tNow = 0;
  let mx = 0;
  let my = 0;
  let cmx = 0;
  let cmy = 0;
  let ringA = 0;
  let ringV = 0;
  let camZNow = 0;
  let fpsV = 60;
  let W = 0;
  let H = 0;
  const cam = { E: [0, 0.3, 13] as Vec3, C: [0, 0, 0] as Vec3, sx: 0, sy: 0 };
  let VW = new Float32Array(16);
  let VP = new Float32Array(16);
  let R_: Vec3 = [1, 0, 0];
  let U_: Vec3 = [0, 1, 0];
  let F_: Vec3 = [0, 0, -1];

  const proj = (p: Vec3) => {
    const x = VP[0] * p[0] + VP[4] * p[1] + VP[8] * p[2] + VP[12];
    const y = VP[1] * p[0] + VP[5] * p[1] + VP[9] * p[2] + VP[13];
    const w = VP[3] * p[0] + VP[7] * p[1] + VP[11] * p[2] + VP[15];
    if (w <= 0.01) return null;
    return { x: ((x / w) * 0.5 + 0.5) * W, y: (0.5 - (y / w) * 0.5) * H, w, s: H / (2 * Math.tan(FOV / 2) * w) };
  };
  const resize = () => {
    const dpr = Math.min(devicePixelRatio || 1, 2);
    W = innerWidth;
    H = innerHeight;
    canvas.width = Math.round(W * dpr * 0.82);
    canvas.height = Math.round(H * dpr * 0.82);
    ov.width = W * dpr;
    ov.height = H * dpr;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    if (lens !== "size" && desk) applyLens(desk);
  };
  // How far back Home stands so an orb directly above the PM fits: top bar, orb, its words, then the PM.
  const homeRoomZ = () => {
    const top = orbs.reduce<Orb | null>((best, d) => (!best || Math.sin(d.ang + ringA) < Math.sin(best.ang + ringA) ? d : best), null);
    if (!top || Math.abs(Math.cos(top.ang + ringA)) > 0.45) return 0;
    const unit = Math.max(40, (H / 2 - HOME_TOP_PX - HOME_LABEL_PX - 6) / (2 * top.r + 1.32));
    return H / (2 * unit * Math.tan(FOV / 2));
  };
  const camZ = () => {
    const short = 13 * Math.max(1, 720 / H);
    if (view === "fleet") return Math.max(short, ((5.6 * H) / (0.309 * (W - 40))) * 0.82, homeRoomZ());
    return Math.max(short, (5.6 * H) / (0.309 * Math.max(W - 340, 200)));
  };

  // ---------- Layouts
  function layoutRing(hs: Holding[]) {
    const n = hs.length;
    const inner = n <= 12 ? n : Math.max(8, Math.min(9, Math.round(n * 0.36)));
    hs.forEach((h, i) => {
      const ring = i < inner ? 0 : 1;
      const m = ring ? n - inner : inner;
      const j = ring ? i - inner : i;
      const a = -Math.PI / 2 + ((j + (ring ? 0.5 : 0)) / m) * Math.PI * 2;
      const rx = ring ? 4.95 : n <= 12 ? 3.55 : 2.85;
      const ry = ring ? 2.98 : n <= 12 ? 2.5 : 1.78;
      h.lay = [Math.cos(a) * rx, Math.sin(a) * ry + 0.08, -Math.sin(a) * 0.5];
    });
  }
  function relax(hs: Holding[]) {
    const hz = cam.E[2] * Math.tan(FOV / 2) * (W / H);
    const sv = 340 / W;
    const xL = ((392 / W) * 2 - 1 - sv) * hz;
    const xR = (0.96 - sv) * hz;
    const yT = 3.02;
    const yB = -2.42;
    const P = hs.map((h) => ({ h, x: h.lay[0], y: h.lay[1], r: h.sz }));
    for (let it = 0; it < 90; it++) {
      for (let i = 0; i < P.length; i++) {
        const a = P[i];
        for (let j = i + 1; j < P.length; j++) {
          const b = P[j];
          const dx = b.x - a.x;
          const dy = (b.y - a.y) / 1.32;
          const d = Math.hypot(dx, dy) || 0.001;
          const m = a.r + b.r + 0.42;
          if (d < m) {
            const k = ((m - d) / d) * 0.5;
            a.x -= dx * k;
            a.y -= dy * k * 1.32;
            b.x += dx * k;
            b.y += dy * k * 1.32;
          }
        }
        const dc = Math.hypot(a.x, a.y - 0.08) || 0.001;
        const mc = 1.28 + a.r + 0.12;
        if (dc < mc) {
          const k = (mc - dc) / dc;
          a.x += a.x * k;
          a.y += (a.y - 0.08) * k;
        }
        a.x = clamp(a.x, xL + a.r, xR - a.r);
        a.y = clamp(a.y, yB + a.r, yT - a.r);
      }
    }
    P.forEach((q) => {
      q.h.lay = [q.x, q.y, 0];
    });
  }
  // % of the current price down to the stop: the same definition as derive.ts stopDistance.
  const stopDist = (p: ScenePosition) => (p.stop && p.price ? ((p.price - p.stop) / p.price) * 100 : 99);
  function applyLens(d: Orb) {
    const hs = d.hs;
    secLabels = [];
    if (lens === "size") {
      layoutRing(hs);
      return;
    }
    if (lens === "sector") {
      const g = new Map<string, Holding[]>();
      hs.forEach((h) => {
        const k = h.sector || "Other";
        g.set(k, [...(g.get(k) ?? []), h]);
      });
      const val = (L: Holding[]) => L.reduce((q, h) => q + (h.pos?.value ?? 0), 0);
      const tot = hs.reduce((a, h) => a + (h.pos?.value ?? 0), 0) || 1;
      const G = [...g.entries()].sort((a, c) => val(c[1]) - val(a[1]));
      G.forEach(([k, L], i) => {
        const a = Math.PI / 2 - ((i + 0.5) / G.length) * Math.PI * 2;
        const cx = Math.cos(a) * (G.length < 3 ? 3 : 3.75);
        const cy = Math.sin(a) * 2.32;
        L.forEach((h, j) => {
          const r = 0.56 * Math.sqrt(j);
          const t = j * 2.4;
          h.lay = [cx + Math.cos(t) * r * 1.15, cy + Math.sin(t) * r * 0.86, 0];
        });
        secLabels.push({ k, L, p: [0, 0, 0], pct: (val(L) / tot) * 100 });
      });
      relax(hs);
      secLabels.forEach((q) => {
        let cx = 0;
        let top = -9;
        q.L.forEach((h) => {
          cx += h.lay[0];
          top = Math.max(top, h.lay[1] + h.sz);
        });
        q.p = [cx / q.L.length, Math.min(top + 0.16, 3.3), 0];
      });
      return;
    }
    if (lens === "gain") {
      const pp = (h: Holding) => h.pos?.pnlPct ?? 0;
      const mx_ = Math.max(...hs.map((h) => Math.abs(pp(h))), 1);
      const up = hs.filter((h) => pp(h) >= 0).sort((a, c) => pp(c) - pp(a));
      const dn = hs.filter((h) => pp(h) < 0).sort((a, c) => pp(a) - pp(c));
      const lay = (L: Holding[], s_: number) =>
        L.forEach((h, i) => {
          const u = (i + 0.5) / L.length;
          const a = ((12 + u * 156) * Math.PI) / 180;
          const t = Math.sqrt(Math.abs(pp(h)) / mx_);
          const off = i % 2 ? 0.42 : 0;
          h.lay = [Math.cos(a) * (1.85 + off + t * 3), s_ * Math.sin(a) * (1.42 + off * 0.6 + t * 1.25) + 0.06, 0];
        });
      lay(up, 1);
      lay(dn, -1);
      relax(hs);
      hs.forEach((h) => {
        if (pp(h) >= 0 && h.lay[1] < 0.5) h.lay[1] = 0.5;
        if (pp(h) < 0 && h.lay[1] > -0.35) h.lay[1] = -0.35;
      });
      return;
    }
    const D_ = hs.map((h) => Math.max(h.pos ? stopDist(h.pos) : 99, 0));
    const mx_ = Math.max(...D_.filter((v) => v < 99), 1);
    hs.map((h, i) => [h, Math.min(D_[i], mx_)] as const)
      .sort((a, c) => a[1] - c[1])
      .forEach(([h, v], i) => {
        const t = Math.sqrt(v / mx_);
        const a = -Math.PI / 2 + i * 2.399963;
        h.lay = [Math.cos(a) * (1.72 + t * 3.6 + (i % 2) * 0.18), Math.sin(a) * (1.36 + t * 1.5 + (i % 2) * 0.1) + 0.06, 0];
      });
    relax(hs);
  }

  const mkHolding = (key: string, kind: SceneTab, sector: string): Holding => ({
    key,
    kind,
    sector,
    pos: null,
    cand: null,
    pick: null,
    f: [0, 0, 1],
    sz: 0.2,
    w: [0, 0, 0],
    vs: 0.01,
    hov: 0,
    flash: 0,
    dA: 0,
    vis: kind === "book" ? 1 : 0,
    lay: [0, 0, 0],
    col: secCol(sector),
    init: false,
  });
  function syncHoldings(o: Orb, m: SceneDesk) {
    const prev = new Map(o.hs.map((h) => [h.key, h]));
    const sorted = [...m.positions].sort((a, b) => b.value - a.value);
    const maxV = Math.max(...sorted.map((p) => p.value), 1);
    o.hs = sorted.map((p, i) => {
      const h = prev.get(p.ticker) ?? mkHolding(p.ticker, "book", p.sector);
      h.pos = p;
      h.sector = p.sector;
      h.col = secCol(p.sector);
      h.f = fib(i, sorted.length);
      h.sz = 0.13 + 0.34 * Math.sqrt(p.value / maxV);
      return h;
    });
    const prevW = new Map(o.wl.map((h) => [h.key, h]));
    const lo = Math.min(...m.candidates.map((c) => c.score), 99);
    const hi = Math.max(...m.candidates.map((c) => c.score), 1);
    o.wl = m.candidates.map((c, i) => {
      const h = prevW.get(c.ticker) ?? mkHolding(c.ticker, "watch", c.sector);
      h.cand = c;
      h.col = secCol(c.sector);
      h.f = fib(i, m.candidates.length);
      h.sz = 0.14 + 0.26 * clamp((c.score - lo) / Math.max(hi - lo, 1));
      return h;
    });
    layoutRing(o.wl);
    if (o === desk) applyLens(o);
    else layoutRing(o.hs);
  }
  function syncPicks(o: Orb, list: ScenePick[]) {
    const prev = new Map(o.pk.map((h) => [h.key, h]));
    const live = list.filter((x) => x.side !== "stopped");
    const stopped = list.filter((x) => x.side === "stopped");
    const maxV = Math.max(...live.map((x) => x.value), 1);
    const n = live.length;
    const outer = n > 12;
    // Candidates with real moves stand by them: the biggest gain at the top, the biggest loss at the
    // bottom, down both sides of the PM. Without any (a run before moves were recorded) they keep score order.
    const moved = n > 0 && live.every((x) => x.side === "cand") && live.some((x) => x.move != null) ? byRealMove(live) : null;
    o.pk = list.map((x) => {
      const h = prev.get(x.ticker) ?? mkHolding(x.ticker, "review", x.sector);
      h.pick = x;
      h.col = x.sector ? secCol(x.sector) : o.col;
      if (x.side === "stopped") {
        const j = stopped.indexOf(x);
        h.lay = [-3.4 + j * 1.25, -3.02, 0];
        h.sz = 0.2;
      } else {
        const j = live.indexOf(x);
        const ring = outer && (moved ? Math.floor(moved.indexOf(x) / 2) : j) % 2 === 1 ? 1 : 0;
        let a = ((70 + (j / Math.max(n, 1)) * 360) * Math.PI) / 180;
        if (moved) {
          const rank = moved.indexOf(x);
          const fall = n > 1 ? rank / (n - 1) : 0.5;
          const onSide = lerp(1.36, -1.36, fall);
          a = rank % 2 === 0 ? onSide : Math.PI - onSide;
        }
        const rx = ring ? 4.2 : 3.15;
        const ry = ring ? 2.86 : 2.3;
        h.lay = [Math.cos(a) * rx, Math.sin(a) * ry + 0.05, -Math.sin(a) * 0.4];
        h.sz = x.side === "cand" ? (n > 12 ? 0.15 : 0.2) + 0.14 * clamp((x.value - Math.min(...live.map((y) => y.value))) / Math.max(maxV - Math.min(...live.map((y) => y.value)), 1)) : 0.2 + 0.2 * Math.sqrt(x.value / maxV);
      }
      h.f = fib(list.indexOf(x), list.length);
      return h;
    });
  }
  function setDesks(list: SceneDesk[]) {
    const prev = new Map(orbs.map((o) => [o.m.id, o]));
    const maxEq = Math.max(...list.map((d) => d.equity), 1);
    orbs = list.map((m, k) => {
      const o: Orb =
        prev.get(m.id) ??
        ({
          m,
          ang: (90 + (k * 360) / list.length) * (Math.PI / 180),
          r: 0.5,
          w: [0, 0, 0],
          rw: null,
          base: [0, 0, 0],
          alpha: 0,
          hov: 0,
          flash: 0,
          col: hexToLinear(m.hue),
          hs: [],
          wl: [],
          pk: [],
        } as Orb);
      o.m = m;
      o.col = hexToLinear(m.hue);
      o.r = 0.48 + 0.38 * Math.sqrt(m.equity / maxEq);
      syncHoldings(o, m);
      return o;
    });
    if (desk) desk = orbs.find((o) => o.m.id === desk?.m.id) ?? null;
  }
  const orbById = (id: string) => orbs.find((o) => o.m.id === id) ?? null;

  // ---------- Director
  function direct(dt: number) {
    const arms = pm.arms;
    arms.forEach((a) => {
      a.tgt = null;
      a.rg = 0;
    });
    const reach = (i: number, p: Vec3, gap = 0.02, r = 1) => {
      arms[i].tgt = p;
      arms[i].gap = gap;
      arms[i].rg = r;
    };
    let sx = view === "fleet" ? 0 : 340 / W;
    let rG = view === "fleet" ? 1.22 : 1.08;
    let goal: Vec3 = [0, 0.1, 0];
    if (view === "fleet" && !tr) ringA += ringV * dt;
    ringV *= Math.exp(-dt * 2.4);
    const hy = cam.E[2] * Math.tan(FOV / 2);
    const hx = (hy * W) / H;
    const unit = H / (2 * hy);
    orbs.forEach((d, ki) => {
      const tgA = ((90 + (ki * 360) / orbs.length) * Math.PI) / 180;
      d.ang = damp(d.ang, tgA, 2.2, dt);
      const a = d.ang + ringA;
      const up = -Math.sin(a);
      const room = up > 0 ? hy - HOME_TOP_PX / unit - d.r - 0.42 : hy - (HOME_LABEL_PX + 10) / unit - d.r + 0.42;
      const ry = Math.min(clamp(hy - 1.42, 2.1, 3.5), Math.max(1.8, room / Math.max(Math.abs(up), 0.01)));
      d.base = [
        Math.cos(a) * clamp(hx - 1.5, 3.6, 9),
        up * ry + 0.42 + Math.sin(tNow * 0.5 + d.ang * 3) * 0.035,
        Math.sin(a) * 0.5,
      ];
    });
    if (view === "fleet") {
      const hd = hover && hover.startsWith("d:") ? orbById(hover.slice(2)) : null;
      if (hd && !tr && S.intro > 0.9 && hd.rw != null) reach(0, hd.w, hd.rw * 0.98, 1);
      if (tr && tr.k === "enter") {
        const d = tr.d;
        const t = tr.t;
        reach(0, d.w, (d.rw ?? d.r) * 0.98, 1);
        if (t > 0.32) {
          goal = d.w;
          rG = d.r * 0.56;
          arms[0].rg = 1 - sstep(0.75, 1, t);
        }
        if (t > 1.05) {
          S.z = clamp((t - 1.05) / 0.95);
          goal = d.w;
          rG = lerp(d.r * 0.56, 0.92, ease(S.z));
        }
        if (t >= 2.05) {
          S.z = 1;
          view = "desk";
          tr = null;
          ripple();
          cb.onSettled("desk", d.m.id);
        }
      }
    }
    if (view === "desk" && tr && tr.k === "exit") view = "fleet";
    if (view === "fleet" && tr && tr.k === "exit") {
      const d = tr.d;
      const t = tr.t;
      S.z = 1 - clamp(t / 0.85);
      goal = d.w;
      rG = lerp(0.92, d.r * 0.56, ease(1 - S.z));
      if (t > 0.8) {
        goal = [0, 0.1, 0];
        rG = 1.22;
      }
      if (t >= 1.5) {
        S.z = 0;
        tr = null;
        desk = null;
        cb.onSettled("fleet", null);
      }
    }
    if (view === "desk" && !tr && desk) {
      S.z = damp(S.z, 1, 3.2, dt);
      goal = [0, 0.08, 0];
      rG = 0.92;
      const list = tab === "watch" ? desk.wl : desk.hs;
      if (hero) {
        sx = -0.56;
        rG = 0.82;
        goal = [0, 0.05, 0];
        const h = list.find((x) => x.key === hero) ?? desk.hs.find((x) => x.key === hero) ?? desk.wl.find((x) => x.key === hero);
        if (h) reach(0, h.w, h.vs * 0.9, 1);
      } else if (tab === "review") {
        sx = pickShift ?? -460 / W;
        const hk = hover && hover.startsWith("h:") ? hover.slice(2) : null;
        const h = hk ? desk.pk.find((x) => x.key === hk) : null;
        if (h) reach(0, h.w, h.vs * 0.9, 1);
      } else {
        const hk = hover && hover.startsWith("h:") ? hover.slice(2) : null;
        const h = hk ? list.find((x) => x.key === hk) : null;
        if (h) reach(0, h.w, h.vs * 0.9, 1);
      }
    }
    if (scanning) {
      scanT += dt;
      scanR = (scanT % 2.8) * 9;
    }
    const q = quickJob;
    if (q) {
      q.t += dt;
      if (q.k === "update" && desk && desk.hs.length) {
        const hs = desk.hs;
        const i = Math.min(hs.length - 1, Math.floor(q.t / (2.6 / hs.length)));
        if (i !== q.i) {
          q.i = i;
          hs[i].flash = 1;
          q.onTick?.(i + 1, hs.length);
        }
        reach(0, hs[i].w, hs[i].vs * 0.9, 1);
      }
      if (q.k === "updateall") {
        const ds = orbs.filter((d) => !d.m.dim);
        if (ds.length) {
          const i = Math.min(ds.length - 1, Math.floor(q.t / (2.4 / ds.length)));
          if (i !== q.i) {
            q.i = i;
            ds[i].flash = 1;
            q.onTick?.(i + 1, ds.length);
          }
          reach(0, ds[i].w, (ds[i].rw ?? ds[i].r) * 0.98, 1);
        }
      }
      if (q.k === "scan") {
        scanR = q.t < 2.8 ? q.t * 9 : -1;
        if (q.t % 1.3 < dt) ripple([Math.sin(q.t), 0.2, 1]);
        q.onTick?.(clamp(q.t / 2.9), 1);
      }
      if (q.t > 3.1) {
        quickJob = null;
        scanR = -1;
        q.onEnd?.();
      }
    }
    S.pz = damp(S.pz, 0, 4.5, dt);
    {
      const on = !tr;
      const sc = on ? S.sc : 0;
      S.sy = (sc / H) * 2;
      S.sb = S.sy;
      const dp = ease(clamp(sc / (H * 0.62)));
      S.deep = dp;
      if (dp > 0.001) {
        const sb = S.sy * (1 - dp);
        S.sb = sb;
        const nx = (S.dockX / W) * 2 - 1;
        const ny = 1 - (S.dockY / H) * 2;
        const hz = cam.E[2] * Math.tan(FOV / 2);
        const dock: Vec3 = [(nx - cam.sx) * hz * (W / H), (ny - sb) * hz, 0];
        const Vb = mulM(persp(FOV, W / H, 0.1, 300, cam.sx, sb), VW);
        const px_ = Vb[0] * dock[0] + Vb[4] * dock[1] + Vb[8] * dock[2] + Vb[12];
        const py_ = Vb[1] * dock[0] + Vb[5] * dock[1] + Vb[9] * dock[2] + Vb[13];
        const pw_ = Vb[3] * dock[0] + Vb[7] * dock[1] + Vb[11] * dock[2] + Vb[15];
        if (pw_ > 0.01) {
          const sx_ = ((px_ / pw_) * 0.5 + 0.5) * W;
          const sy_ = (0.5 - (py_ / pw_) * 0.5) * H;
          const ps = H / (2 * Math.tan(FOV / 2) * pw_);
          dock[0] += (S.dockX - sx_) / ps;
          dock[1] += (sy_ - S.dockY) / ps;
        }
        goal = V.mix(goal, dock, dp);
        rG = lerp(rG, 0.2, dp);
        arms.forEach((a) => {
          a.tgt = null;
          a.rg = 0;
        });
      }
    }
    pm.goal = goal;
    pm.Rg = rG;
    S.sxG = sx;
    S.dust = damp(S.dust, 0.2, 1.2, dt);
  }

  // ---------- Update
  function update(dt: number) {
    S.intro = clamp(S.intro + dt / 1.6);
    if (tr) tr.t += dt;
    direct(dt);
    cmx = damp(cmx, mx, 2, dt);
    cmy = damp(cmy, my, 2, dt);
    // Eased, so the step back for Home's room doesn't jump on the way in and out of a desk or while the ring turns.
    camZNow = camZNow ? damp(camZNow, camZ(), 2.6, dt) : camZ();
    cam.E = [cmx * 0.28, 0.32 + cmy * 0.14, camZNow];
    cam.sx = damp(cam.sx, S.sxG, 3.2, dt);
    F_ = V.norm(V.sub(cam.C, cam.E));
    R_ = V.norm(V.cross(F_, [0, 1, 0]));
    U_ = V.cross(R_, F_);
    VW = lookM(cam.E, cam.C);
    cam.sy = S.sy;
    VP = mulM(persp(FOV, W / H, 0.1, 300, cam.sx, cam.sy), VW);
    {
      const tg: Vec3 = desk && (view !== "fleet" || (tr && tr.k === "enter")) ? desk.col : [0, 0, 0];
      dampV(S.tint, V.s(tg, S.z), 2.2, dt);
    }
    const before: Vec3 = [...pm.c];
    dampV(pm.c, pm.goal, tr ? 5.2 : S.deep > 0.01 ? 11 : 3.2, dt);
    const vl = V.s(V.sub(pm.c, before), 1 / Math.max(dt, 0.001));
    const sp = V.len(vl);
    if (sp > 0.05) pm.vel = V.norm(V.mix(pm.vel, V.norm(vl), 0.25));
    pm.str = damp(pm.str, 1 + Math.min(sp * 0.075, 0.6), 6, dt);
    const introR = easeOut(S.intro) * (1 + 0.06 * Math.sin(S.intro * 9) * (1 - S.intro));
    pm.R = damp(pm.R, pm.Rg * (S.intro < 1 ? introR : 1), 3.6, dt);
    pm.rip.forEach((r) => {
      r.t += dt;
    });
    pm.arms.forEach((a) => {
      if (a.tgt) {
        if (a.on < 0.01) a.p = [...a.tgt];
        dampV(a.p, a.tgt, a.on < 0.01 ? 60 : 9, dt);
        a.on = 1;
      }
      a.reach = damp(a.reach, a.rg, a.rg > a.reach ? 5.6 : 7, dt);
      if (a.reach < 0.01 && !a.tgt) a.on = 0;
    });
    const fz = ease(S.z);
    orbs.forEach((d) => {
      const isD = d === desk;
      let g = d.base;
      let a = sstep(0.05 + d.ang * 0.04, 0.6 + d.ang * 0.04, S.intro);
      let rr = d.r;
      if (view === "desk" || tr) {
        if (isD) {
          g = V.mix(d.base, [0, 0.08, 0], fz);
          rr = lerp(d.r, 17, Math.pow(fz, 2.4));
          a *= 1 - sstep(0.5, 0.92, fz);
        } else {
          g = V.mix(d.base, V.s(d.base, 2.4), fz);
          a *= 1 - sstep(0, 0.55, fz);
        }
      }
      dampV(d.w, g, tr ? 30 : 12, dt);
      d.rw = d.rw == null ? rr : damp(d.rw, rr, 30, dt);
      d.alpha = damp(d.alpha, a, 9, dt);
      d.hov = damp(d.hov, hover === "d:" + d.m.id ? 1 : 0, 9, dt);
      d.flash = d.flash ? Math.max(0, d.flash - dt * 1.7) : 0;
      const orbR = isD && fz > 0.05 ? d.r : Math.min(d.r, d.rw);
      ([[d.hs, "book"], [d.wl, "watch"], [d.pk, "review"]] as const).forEach(([lst, tb]) =>
        lst.forEach((h, i) => {
          const vT = tb === "book" ? (isD && fz > 0.5 && tab !== "book" ? 0 : 1) : isD && fz > 0.9 && tab === tb ? 1 : 0;
          h.vis = damp(h.vis, vT, 6, dt);
          if (tb !== "book" && h.vis < 0.01 && vT === 0) {
            h.dA = 0;
            return;
          }
          const R = orbR * 0.74;
          const yaw = tNow * 0.05;
          const c = Math.cos(yaw);
          const s = Math.sin(yaw);
          const loc: Vec3 = [(h.f[0] * c - h.f[2] * s) * R, h.f[1] * R, (h.f[0] * s + h.f[2] * c) * R];
          const inO = V.add(d.w, loc);
          const sml = h.sz * orbR * 0.34;
          let pos: Vec3;
          let sz: number;
          const ly: Vec3 = [h.lay[0], h.lay[1] + Math.sin(tNow * 0.6 + i * 1.7) * 0.022, h.lay[2]];
          const veV = easeOut(h.vis);
          if (isD && fz > 0) {
            pos = V.mix(inO, V.mix(pm.c, ly, veV), fz);
            sz = lerp(sml, h.sz, fz) * (fz > 0.5 ? clamp(h.vis * 1.3) : 1);
          } else {
            pos = inO;
            sz = tb === "book" ? sml : 0;
          }
          const ha = d.alpha < 0.01 && !(isD && fz > 0.02) ? 0 : (isD && fz > 0.02 ? Math.max(d.alpha, fz) : d.alpha) * (fz > 0.5 ? clamp(h.vis * 3) : 1);
          let al = tb !== "book" && !isD ? 0 : ha;
          if (h.pick && (h.pick.state === "reject" || h.pick.state === "pass" || h.pick.side === "stopped")) al *= 0.5;
          if (hero && isD) {
            if (h.key === hero) {
              pos = [1.62, 0.02, 0.7];
              sz = 0.54;
              al = 1;
            } else al = 0;
          }
          if (!h.init) {
            h.w = [...pos];
            h.init = true;
          }
          dampV(h.w, pos, tr || fz < 0.99 ? 60 : 7, dt);
          h.vs = damp(h.vs, sz, 8, dt);
          h.dA = damp(h.dA, al, 8, dt);
          h.hov = damp(h.hov, hover === "h:" + h.key && isD ? 1 : 0, 10, dt);
          h.flash = h.flash ? Math.max(0, h.flash - dt * 1.6) : 0;
        }),
      );
    });
  }

  // ---------- Instances
  const MAXI = 2600;
  const INST = new Float32Array(MAXI * STR);
  const SORT = new Float32Array(MAXI * STR);
  const KEYS = new Float32Array(MAXI);
  let nI = 0;
  const vao = gl.createVertexArray();
  const ibuf = gl.createBuffer();
  const setP = (o: number) => {
    gl.vertexAttribPointer(1, 3, gl.FLOAT, false, 44, o);
    gl.vertexAttribPointer(2, 2, gl.FLOAT, false, 44, o + 12);
    gl.vertexAttribPointer(3, 2, gl.FLOAT, false, 44, o + 20);
    gl.vertexAttribPointer(4, 3, gl.FLOAT, false, 44, o + 28);
  };
  gl.bindVertexArray(vao);
  {
    const q = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, q);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-0.5, -0.5, 0.5, -0.5, -0.5, 0.5, 0.5, 0.5]), gl.STATIC_DRAW);
    gl.enableVertexAttribArray(0);
    gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0);
    gl.bindBuffer(gl.ARRAY_BUFFER, ibuf);
    gl.bufferData(gl.ARRAY_BUFFER, SORT, gl.DYNAMIC_DRAW);
    [1, 2, 3, 4].forEach((l) => {
      gl.enableVertexAttribArray(l);
      gl.vertexAttribDivisor(l, 1);
    });
    setP(0);
  }
  gl.bindVertexArray(null);
  const put = (p: Vec3, size: number, glow: number, kind: number, col: Vec3, alpha: number, bias = 0) => {
    if (alpha <= 0.003 || nI >= MAXI) return;
    const o = nI * STR;
    INST[o] = p[0];
    INST[o + 1] = p[1];
    INST[o + 2] = p[2];
    INST[o + 3] = size;
    INST[o + 4] = glow;
    INST[o + 5] = kind;
    INST[o + 6] = alpha;
    INST[o + 7] = col[0];
    INST[o + 8] = col[1];
    INST[o + 9] = col[2];
    KEYS[nI] = (p[0] - cam.E[0]) * F_[0] + (p[1] - cam.E[1]) * F_[1] + (p[2] - cam.E[2]) * F_[2] - bias;
    nI++;
  };

  // ---------- Draw
  function drawGL() {
    nI = 0;
    for (let i = 0; i < DUST; i++) {
      const p: Vec3 = [dustPos[i * 3], dustPos[i * 3 + 1], dustPos[i * 3 + 2]];
      let g = 0;
      if (scanR > 0) {
        const dx = p[0] - pm.c[0];
        const dy = p[1] - pm.c[1];
        const dz = p[2] - pm.c[2];
        g = Math.exp(-Math.pow((Math.sqrt(dx * dx + dy * dy + dz * dz) - scanR * 2.4) / 1.4, 2));
      }
      put(p, 0.05, g, 0, STEEL, S.dust + g * 0.5);
    }
    orbs.forEach((d) => {
      d.hs.concat(d.wl, d.pk).forEach((h) => {
        if (h.dA < 0.004) return;
        const steel = h.pick && (h.pick.state === "reject" || h.pick.state === "pass" || h.pick.side === "stopped");
        put(h.w, h.vs, Math.max(h.hov, h.flash, h.pick?.state === "accept" ? 0.5 : 0) * 0.35, 0, steel ? STEEL : h.col, h.dA);
      });
      if (d.alpha > 0.003) put(d.w, d.rw ?? d.r, Math.max(d.hov, d.flash), 1, d.col, d.alpha * (d.m.dim ? 0.6 : 1), d.rw ?? d.r);
    });
    const idx = Array.from({ length: nI }, (_, i) => i).sort((a, b) => KEYS[b] - KEYS[a]);
    for (let j = 0; j < nI; j++) {
      const i = idx[j] * STR;
      for (let k = 0; k < STR; k++) SORT[j * STR + k] = INST[i + k];
    }
    const bz = V.dot(V.sub(pm.c, cam.E), F_);
    let split = 0;
    while (split < nI && KEYS[idx[split]] > bz) split++;
    gl.viewport(0, 0, canvas.width, canvas.height);
    gl.disable(gl.DEPTH_TEST);
    gl.disable(gl.BLEND);
    gl.useProgram(pBG.p);
    gl.uniform1f(pBG.u.t, tNow);
    gl.uniform1f(pBG.u.a, W / H);
    gl.uniform1f(pBG.u.sx, cam.sx);
    gl.uniform3fv(pBG.u.tint, S.tint);
    fsq();
    gl.enable(gl.BLEND);
    gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
    gl.useProgram(pB.p);
    const u = pB.u;
    const PR = persp(FOV, W / H, 0.1, 300, cam.sx, cam.sy);
    gl.uniform1f(u.t, tNow);
    gl.uniformMatrix4fv(u.VW, false, VW);
    gl.uniformMatrix4fv(u.PR, false, PR);
    gl.uniform1f(u.focus, bz);
    gl.uniform1f(u.aper, 0.06);
    gl.uniform3fv(u.E, cam.E);
    gl.uniform3fv(u.R, R_);
    gl.uniform3fv(u.U, U_);
    gl.uniform3fv(u.F, F_);
    gl.uniform4f(u.PMS, pm.c[0], pm.c[1], pm.c[2], pm.R);
    gl.bindVertexArray(vao);
    gl.bindBuffer(gl.ARRAY_BUFFER, ibuf);
    gl.bufferSubData(gl.ARRAY_BUFFER, 0, SORT.subarray(0, nI * STR));
    setP(0);
    if (split > 0) gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, split);
    const b = pBlob.u;
    gl.useProgram(pBlob.p);
    gl.uniform3fv(b.E, cam.E);
    gl.uniform3fv(b.R, R_);
    gl.uniform3fv(b.U, U_);
    gl.uniform3fv(b.F, F_);
    gl.uniform3fv(b.uC, pm.c);
    gl.uniform3fv(b.uVel, pm.vel);
    gl.uniform1f(b.tanF, Math.tan(FOV / 2));
    gl.uniform1f(b.asp, W / H);
    gl.uniform1f(b.sx, cam.sx);
    gl.uniform1f(b.sy, S.sb);
    gl.uniform1f(b.t, tNow);
    gl.uniform1f(b.uRad, pm.R);
    gl.uniform1f(b.uStr, pm.str);
    gl.uniform1f(b.pxs, (2 * Math.tan(FOV / 2)) / canvas.height);
    let bound = pm.R * 1.9 * pm.str;
    const A = new Float32Array(36);
    const on = [0, 0, 0];
    pm.arms.forEach((a, k) => {
      if (a.on && a.reach > 0.012) {
        on[k] = 1;
        const c = pm.c;
        const dv = V.sub(a.p, c);
        const dist = Math.max(V.len(dv), 0.01);
        const dir = V.s(dv, 1 / dist);
        const base = V.add(c, V.s(dir, pm.R * 0.8));
        const tip = V.sub(a.p, V.s(dir, a.gap));
        const perp = V.norm(V.cross(dir, [0.1, 0.2, 1]));
        const mid = V.mix(base, tip, 0.5);
        const ctrl = V.add(mid, V.s(perp, dist * 0.09 * a.bend + Math.sin(tNow * 0.9 + k * 2) * 0.012 * dist + 0.012));
        const r = clamp(a.reach);
        const Q1 = V.mix(base, ctrl, r);
        const Q2 = V.add(V.add(V.s(base, (1 - r) * (1 - r)), V.s(ctrl, 2 * r * (1 - r))), V.s(tip, r * r));
        const rB = pm.R * 0.16 * sstep(0, 0.2, r) + 0.02;
        const rM = 0.026 + 0.014 * sstep(0, 0.3, r);
        const rT = lerp(0.055, Math.min(0.15, Math.max(0.085, a.gap * 0.2)), sstep(0.8, 1, r));
        A.set([base[0], base[1], base[2], rB, Q1[0], Q1[1], Q1[2], rM, Q2[0], Q2[1], Q2[2], rT], k * 12);
        bound = Math.max(bound, V.len(V.sub(Q2, c)) + 0.6);
      }
    });
    gl.uniform1f(b.uBound, bound);
    gl.uniform1f(b.uK, 0.16);
    gl.uniform4fv(b.uA, A);
    gl.uniform3f(b.uOn, on[0], on[1], on[2]);
    gl.uniform4fv(b.uRip, new Float32Array([...pm.rip[0].d, pm.rip[0].t, ...pm.rip[1].d, pm.rip[1].t]));
    const SP: number[] = [];
    const SC: number[] = [];
    orbs.forEach((d) => {
      const rw = d.rw ?? d.r;
      if (d.alpha > 0.05 && SP.length < 32 && rw < 6) {
        SP.push(d.w[0], d.w[1], d.w[2], rw);
        SC.push(...d.col);
      }
    });
    const nS = SP.length / 4;
    while (SP.length < 32) {
      SP.push(0, 0, -99, 0);
      SC.push(0, 0, 0);
    }
    gl.uniform4fv(b.uS, new Float32Array(SP));
    gl.uniform3fv(b.uSC, new Float32Array(SC));
    gl.uniform1i(b.uSN, nS);
    fsq();
    gl.useProgram(pB.p);
    gl.bindVertexArray(vao);
    if (split < nI) {
      gl.bindBuffer(gl.ARRAY_BUFFER, ibuf);
      setP(split * 44);
      gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, nI - split);
    }
    gl.bindVertexArray(null);
    gl.disable(gl.BLEND);
  }

  // ---------- Overlay
  const lab = (s: string, x: number, y: number, o: { s?: number; w?: number; c?: string; al?: number; mono?: boolean; a?: CanvasTextAlign } = {}) => {
    ctx.save();
    ctx.font = o.mono ? `500 ${(o.s ?? 15) - 1}px "Monaspace Neon"` : `${o.w ?? 550} ${o.s ?? 15}px "Geist Variable", Geist`;
    ctx.textAlign = o.a ?? "center";
    ctx.textBaseline = "alphabetic";
    ctx.globalAlpha = o.al ?? 1;
    ctx.shadowColor = "rgba(0,0,0,.85)";
    ctx.shadowBlur = 10;
    ctx.fillStyle = o.c ?? "#f1f3f6";
    ctx.fillText(s, x, y);
    ctx.restore();
  };
  const hitPool: (HTMLButtonElement & { _k?: string; _c?: () => void; _l?: string })[] = [];
  const hit = (i: number, key: string, x: number, y: number, r: number, label: string, onClick: () => void, h?: number) => {
    let b = hitPool[i];
    if (!b) {
      b = document.createElement("button");
      b.type = "button";
      hitsEl.appendChild(b);
      hitPool[i] = b;
      const el = b;
      el.onmouseenter = () => {
        hover = el._k ?? null;
      };
      el.onmouseleave = () => {
        if (hover === el._k) hover = null;
      };
      el.onfocus = () => {
        hover = el._k ?? null;
      };
      el.onblur = () => {
        if (hover === el._k) hover = null;
      };
      el.onclick = () => el._c?.();
    }
    b._k = key;
    b._c = onClick;
    if (b._l !== label) {
      b.setAttribute("aria-label", label);
      b._l = label;
    }
    b.style.display = "block";
    const s = Math.max(r * 2, 44);
    const hh = h ?? s;
    b.style.width = s + "px";
    b.style.height = hh + "px";
    b.style.borderRadius = h ? "22px" : "50%";
    b.style.transform = `translate(${x - s / 2}px,${y - (h ? r : s / 2)}px)`;
  };
  const money = (n: number) => "$" + Math.round(n).toLocaleString("en-US");
  const pct = (n: number) => (n >= 0 ? "+" : "−") + Math.abs(n).toFixed(1) + "%";
  function drawOverlay() {
    ctx.clearRect(0, 0, W, H);
    let hi = 0;
    const fz = ease(S.z);
    orbs.forEach((d) => {
      const rw = d.rw ?? d.r;
      if (d.alpha < 0.04 || rw > 4) return;
      const p = proj(d.w);
      if (!p) return;
      const r = rw * p.s;
      const al = d.alpha * (1 - sstep(0, 0.3, fz));
      const y = p.y + r + 24;
      const words = d.m.name.split(" ");
      const nk = words.length > 2 ? 2 : 1;
      const nm = d.m.name.length > 20 && words.length > 1 ? [words.slice(0, nk).join(" "), words.slice(nk).join(" ")] : [d.m.name];
      nm.forEach((t, i) => lab(t, p.x, y + i * 20, { s: 17, w: 620, al: al * (d.m.dim ? 0.8 : 1), c: d.m.text }));
      const yo = y + (nm.length - 1) * 20;
      lab(money(d.m.equity), p.x, yo + 21, { s: 15.5, w: 520, al: al * (d.m.dim ? 0.7 : 1), c: "#dfe3e9" });
      lab(d.m.note ?? d.m.dayLabel, p.x, yo + 41, {
        s: 14.5,
        w: 500,
        al: al * (0.86 + 0.14 * d.hov),
        c: d.m.note ? "#868d98" : d.m.day >= 0 ? "#7fe3b4" : "#ff9a92",
      });
      if (d.m.signal) lab(d.m.signal, p.x, yo + 60, { s: 14, w: 550, al, c: "#f2c078" });
      if (view === "fleet" && !tr && al > 0.5 && !dimmed)
        hit(hi++, "d:" + d.m.id, p.x, p.y, Math.max(r, 70), `${d.m.name}, ${money(d.m.equity)}, ${d.m.dayLabel}`, () => cb.onDesk(d.m.id), Math.max(r, 70) + r + (d.m.name.length > 20 ? 86 : 66));
    });
    if (desk && view === "desk") {
      const list = tab === "review" ? desk.pk : tab === "watch" ? desk.wl : desk.hs;
      list.forEach((h) => {
        if (h.dA < 0.03) return;
        const p = proj(h.w);
        if (!p) return;
        const r = h.vs * p.s;
        const al = h.dA * sstep(0.75, 1, fz);
        if (al < 0.02) return;
        if (hero === h.key) {
          lab(h.key, p.x, p.y + r + 28, { s: 22, w: 640, al, mono: true });
          return;
        }
        const y = p.y + r + 18;
        lab(h.key, p.x, y, { s: 16 + h.hov * 1.5, al, mono: true });
        if (h.pick) {
          const q = h.pick;
          if (q.side === "stopped") {
            lab("Stopped", p.x, y + 18, { s: 14, w: 520, al, c: "#ff9a92" });
            return;
          }
          if (q.side === "cand" && q.move != null) lab(signedPct(q.move), p.x, y + 18, { s: 14, w: 520, al, c: q.move >= 0 ? "#7fe3b4" : "#ff9a92" });
          else lab(q.side === "cand" ? `Score ${q.value.toFixed(1)}` : `${q.side === "sell" ? "Sell" : "Buy"} ${money(q.value)}`, p.x, y + 18, { s: 14, w: 520, al, c: "#dfe3e9" });
          const tag = q.state === "accept" ? ["Approved", "#7fe3b4"] : q.state === "reject" ? ["Rejected", "#ff9a92"] : q.state === "need" ? ["Needs Reason", "#f2c078"] : q.state === "pass" ? ["Passed", "#a9b0bb"] : null;
          if (tag) lab(tag[0], p.x, y + 36, { s: 13.5, w: 550, al, c: tag[1] });
          if (!tr && !dimmed && !hero) hit(hi++, "h:" + h.key, p.x, p.y, Math.max(r + 6, 34), q.side === "cand" ? `${h.key}, score ${q.value.toFixed(1)}${q.move != null ? `, ${signedPct(q.move)} over 5 days` : ""}` : `${h.key}, ${q.side === "sell" ? "sell" : "buy"} ${money(q.value)}`, () => cb.onHolding(h.key, "review"), Math.max(r + 6, 34) + r + 50);
          return;
        }
        if (h.cand) {
          lab(`Score ${h.cand.score.toFixed(1)}`, p.x, y + 18, { s: 14, w: 520, al, c: "#dfe3e9" });
          if (h.cand.held) lab("Held", p.x, y + 36, { s: 13.5, w: 520, al, c: "#7fe3b4" });
        } else if (h.pos) {
          const dist = stopDist(h.pos);
          const near = dist < 3;
          lab(pct(h.pos.pnlPct), p.x, y + 18, { s: 14, w: 520, al, c: h.pos.pnlPct >= 0 ? "#7fe3b4" : "#ff9a92" });
          if (near) lab(dist < 0 ? `${Math.abs(dist).toFixed(1)}% Below Stop` : `${dist.toFixed(1)}% To Stop`, p.x, y + 36, { s: 13.5, w: 520, al, c: "#f2c078" });
          if (h.hov > 0.02) {
            lab(money(h.pos.value), p.x, y + (near ? 54 : 36), { s: 14, w: 500, al: al * h.hov, c: "#dfe3e9" });
            lab(h.sector, p.x, y + (near ? 72 : 54), { s: 14, w: 500, al: al * h.hov, c: sectorCss(h.sector) });
          }
        }
        if (!tr && !dimmed && !hero)
          hit(hi++, "h:" + h.key, p.x, p.y, Math.max(r + 6, 34), h.pos ? `${h.key}, ${money(h.pos.value)}, ${pct(h.pos.pnlPct)}` : `${h.key}, score ${h.cand?.score.toFixed(1) ?? ""}`, () => cb.onHolding(h.key, h.kind), Math.max(r + 6, 34) + r + 50);
      });
      if (lens === "sector" && tab === "book" && !hero)
        secLabels.forEach((q) => {
          const pp = proj(q.p);
          if (pp) lab(`${shortSector(q.k)} ${Math.round(q.pct)}%`, pp.x, pp.y, { s: 15, w: 600, c: q.k === "Other" ? "#b4bac4" : sectorCss(q.k) });
        });
    }
    for (let i = hi; i < hitPool.length; i++) hitPool[i].style.display = "none";
  }

  // ---------- Input
  let drag: { x: number } | null = null;
  let downAt: { x: number; y: number } | null = null;
  const isEmpty = (e: PointerEvent) => e.target === canvas || e.target === hitsEl;
  const onMove = (e: PointerEvent) => {
    mx = (e.clientX / W - 0.5) * 2;
    my = -(e.clientY / H - 0.5) * 2;
    if (drag && view === "fleet") {
      const dx = e.clientX - drag.x;
      drag.x = e.clientX;
      ringA -= dx * 0.0042;
      ringV = -dx * 0.25;
    }
  };
  const onDown = (e: PointerEvent) => {
    if (isEmpty(e)) {
      drag = { x: e.clientX };
      downAt = { x: e.clientX, y: e.clientY };
    } else downAt = null;
  };
  const onUp = (e: PointerEvent) => {
    drag = null;
    const dn = downAt;
    downAt = null;
    if (!dn || !isEmpty(e) || Math.hypot(e.clientX - dn.x, e.clientY - dn.y) > 6 || tr) return;
    cb.onEmpty();
  };
  addEventListener("pointermove", onMove);
  addEventListener("pointerdown", onDown);
  addEventListener("pointerup", onUp);
  addEventListener("resize", resize);
  const onLost = (e: Event) => {
    e.preventDefault();
    cb.onLost("The graphics context was lost.");
  };
  canvas.addEventListener("webglcontextlost", onLost);
  resize();

  // ---------- Loop
  let raf = 0;
  let lastHover: string | null = null;
  let last = performance.now();
  let lastFrame = last;
  const frame = (ms: number) => {
    raf = requestAnimationFrame(frame);
    const dt = clamp((ms - last) / 1000, 0, 0.05);
    last = ms;
    tNow = ms / 1000;
    fpsV = lerp(fpsV, 1 / Math.max((ms - lastFrame) / 1000, 0.001), 0.05);
    lastFrame = ms;
    update(dt);
    drawGL();
    drawOverlay();
    if (hover !== lastHover) {
      lastHover = hover;
      if (tab === "review") cb.onPickHover?.(hover && hover.startsWith("h:") ? hover.slice(2) : null);
    }
  };
  raf = requestAnimationFrame(frame);

  return {
    setDesks,
    goFleet() {
      if (tr || view === "fleet" || !desk) return;
      tab = "book";
      hero = null;
      if (lens !== "size") {
        lens = "size";
        applyLens(desk);
      }
      tr = { k: "exit", t: 0, d: desk };
    },
    goDesk(id) {
      const d = orbById(id);
      if (!d) return;
      if (view === "desk" && desk !== d && !tr) {
        desk = d;
        applyLens(d);
        ripple();
        cb.onSettled("desk", id);
        return;
      }
      if (tr || view !== "fleet") return;
      desk = d;
      applyLens(d);
      tr = { k: "enter", t: 0, d };
      ripple(V.sub(d.w, pm.c));
    },
    setTab(t) {
      if (tab !== t) {
        tab = t;
        ripple();
      }
    },
    setLens(l) {
      lens = l;
      if (desk) applyLens(desk);
      ripple();
    },
    setScroll(px, dockX, dockY) {
      S.sc = px;
      S.dockX = dockX;
      S.dockY = dockY;
    },
    setHero(t) {
      hero = t;
      if (t) ripple([0.5, 0.1, 0.8]);
    },
    setDimmed(on) {
      dimmed = on;
    },
    setScanning(on) {
      scanning = on;
      if (!on && !quickJob) scanR = -1;
    },
    setPicks(list, shift) {
      if (!desk) return;
      pickShift = shift ?? null;
      if (list) {
        syncPicks(desk, list);
        if (tab !== "review") {
          tab = "review";
          ripple();
        }
      } else {
        desk.pk = [];
        if (tab === "review") {
          tab = "book";
          ripple();
        }
      }
    },
    pickScreen(key) {
      const h = desk?.pk.find((x) => x.key === key);
      if (!h) return null;
      const p = proj(h.w);
      return p ? { x: p.x, y: p.y, r: h.vs * p.s } : null;
    },
    hoverPick(key) {
      hover = key ? "h:" + key : null;
      lastHover = hover;
    },
    quick(k, onTick, onEnd) {
      if (quickJob) return;
      quickJob = { k, t: 0, i: -1, onTick, onEnd };
      ripple();
    },
    fps: () => fpsV,
    destroy() {
      cancelAnimationFrame(raf);
      removeEventListener("pointermove", onMove);
      removeEventListener("pointerdown", onDown);
      removeEventListener("pointerup", onUp);
      removeEventListener("resize", resize);
      canvas.removeEventListener("webglcontextlost", onLost);
      hitPool.forEach((b) => b.remove());
    },
  };
}
