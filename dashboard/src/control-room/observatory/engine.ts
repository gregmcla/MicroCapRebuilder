/* OBSERVATORY — THE FORMATION OF A DECISION (production engine)
   Faithful TypeScript port of the approved prototype observatory.js.
   The original's law is preserved: every named object is real pipeline state.
   Light, depth, and motion are presentation. Identity and relationships are data. */

import type { ObservatoryData, ObsBuy, ObsSell } from "./cast";
import type { LiveStageVisual } from "./progressStage";

export interface EngineOpts {
  fast?: boolean;
  deliberationS?: number | null;
  typicalBand?: string | null;
  onResolve?: () => void;
  onChapter?: (id: string) => void;
  onDecision?: (kind: "sell" | "buy", ticker: string) => void;
}

interface Star {
  t: string | null;
  kind: "hold" | "watch" | "far";
  sector?: string;
  hue: number;
  mass: number;
  nearStop?: boolean;
  pnl?: number;
  score?: number;
  menu?: boolean;
  orbitR?: number;
  orbitA?: number;
  orbitW?: number;
  baseA?: number;
  baseR?: number;
  x: number;
  y: number;
  tx: number;
  ty: number;
  depth: number;
  alpha: number;
  ta: number;
  lit: number;
  held?: boolean;
  persist?: number;
  formed: number;
  flare: number;
  wob: number;
  culled?: boolean;
  sellFrac?: number;
  ignite?: number;
  leaving?: boolean;
  joining?: boolean;
  trimmedDone?: boolean;
  funded?: boolean;
  loosened?: boolean;
  trail?: { x: number; y: number; until: number } | null;
  recede?: number;
  foreshadow?: boolean;
  riskPulse?: number;
  factorPulse?: number;
  alignTo?: string;
  _nfWarned?: boolean;
}

const SECTOR_HUE: Record<string, number> = {
  technology: 214, healthcare: 186, "financial services": 248, energy: 34,
  industrials: 262, "consumer cyclical": 322, "consumer defensive": 130,
  "basic materials": 24, utilities: 196, "real estate": 282, "communication services": 232,
};
const SIGNAL_RGB = "168,150,255";
const SIGNAL_HOT_RGB = "206,194,255";
const hueOf = (sec: string | undefined) => SECTOR_HUE[(sec || "").trim().toLowerCase()] ?? 226;
const hashN = (s: string) => {
  let h = 0;
  for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) | 0;
  return Math.abs(h);
};
const rnd = (seed: number) => {
  let x = seed || 1;
  return () => {
    x = (x * 1103515245 + 12345) & 0x7fffffff;
    return x / 0x7fffffff;
  };
};

interface Chapter {
  id: string;
  n: string;
  title: string;
  dur: number;
  sub: () => string;
  _w?: number;
  _doneAt?: number;
}

export class ObservatoryEngine {
  private data: ObservatoryData;
  private opts: EngineOpts;
  private root: HTMLElement;
  private container: HTMLElement;
  private canvas: HTMLCanvasElement;
  private ctx: CanvasRenderingContext2D;
  private REDUCED = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  private FAST: boolean;

  private stars: Star[] = [];
  private byT = new Map<string, Star>();
  private SELLS: ObsSell[];
  private BUYS: ObsBuy[];
  private SELL_SET: Set<string>;
  private BUY_SET: Set<string>;
  private STREAM: string;
  private GHOSTS: string[];
  private secW: Record<string, number> = {};
  private crowded = new Set<string>();
  private pairSeq: Array<[string, string | null]> = [];

  private cam = { x: 0, y: 0, z: 2.4, tx: 0, ty: 0, tz: 2.4, cx: 0.5, cxT: 0.5 };
  private CH: Chapter[];
  private chIdx = -1;
  private chT = 0;
  private playing: boolean;
  private finished = false;
  private lensIdx = -1;
  private beads: Array<{ from: string; to: string; t0: number; dur: number }> = [];
  private decidedFired = false;
  private stillUntil = 0;
  private propSlot = new Map<string, { r: number; a: number }>();
  private scrub = 1;
  private L0 = new Map<string, { x: number; y: number; a: number }>();
  private L1 = new Map<string, { x: number; y: number; a: number }>();
  private W = {
    pos: 0, follow: true, lastTick: 0, stall: 0, done: false,
    active: [] as Array<{ t: string; until: number; y: number | null }>,
    compare: null as { a: string; b: string; until: number } | null,
    ghostsUntil: 0,
  };
  private live = false;
  private liveDone = false;
  private waves: Array<{ t0: number }> = [];
  private vw = 0;
  private vh = 0;
  private bg: HTMLCanvasElement | null = null;
  private dead = false;
  private lastNow = performance.now();
  private rafQueued = false;
  private freezeShown = false;
  private intervals: number[] = [];
  private listeners: Array<[EventTarget, string, EventListener]> = [];
  private timeouts: number[] = [];

  constructor(container: HTMLElement, root: HTMLElement, data: ObservatoryData, opts: EngineOpts = {}) {
    this.container = container;
    this.root = root;
    this.data = data;
    this.opts = opts;
    this.FAST = !!opts.fast;
    this.canvas = this.$("obs-canvas") as HTMLCanvasElement;
    const ctx = this.canvas.getContext("2d");
    if (!ctx) throw new Error("Observatory canvas 2d context unavailable");
    this.ctx = ctx;
    this.playing = !this.REDUCED;
    this.SELLS = data.sells;
    this.BUYS = data.buys;
    this.SELL_SET = new Set(data.sells.map((s) => s.t));
    this.BUY_SET = new Set(data.buys.map((b) => b.t));
    this.STREAM = data.stream || "";
    this.GHOSTS = data.ghosts;
    this.buildStars();
    this.buildPairs();
    this.CH = this.buildChapters();
  }

  private $(id: string): HTMLElement {
    const el = this.container.querySelector<HTMLElement>(`#${id}`);
    if (!el) throw new Error(`Observatory element missing: #${id}`);
    return el;
  }
  private $opt(id: string): HTMLElement | null {
    return this.container.querySelector<HTMLElement>(`#${id}`);
  }

  /* ---------- cast → stars ---------- */
  private addStar(o: Star): Star {
    this.stars.push(o);
    if (o.t) this.byT.set(o.t, o);
    return o;
  }

  private buildStars() {
    const D = this.data;
    D.holdings.forEach((h, i) => {
      const ring = 46 + (i % 4) * 26 + Math.floor(i / 4) * 9;
      const ang = (i / Math.max(1, D.holdings.length)) * Math.PI * 2 + (hashN(h.t) % 100) / 100;
      this.addStar({
        t: h.t, kind: "hold", sector: h.sector, hue: hueOf(h.sector),
        mass: 2.2 + Math.sqrt(h.value) / 90, nearStop: h.nearStop, pnl: h.pnlPct,
        orbitR: ring, orbitA: ang, orbitW: (0.05 + (60 / ring) * 0.05) * (i % 2 ? 1 : -1),
        x: 0, y: 0, tx: 0, ty: 0, depth: 0, alpha: 1, ta: 1, lit: 1, held: true,
        sellFrac: 0, ignite: 0, formed: 1, flare: 0, wob: (hashN(h.t) % 628) / 100,
      });
    });
    D.watch.forEach((w) => {
      if (this.byT.has(w.t)) {
        const h = this.byT.get(w.t)!;
        h.score = h.score || w.s;
        return; // held names stay holdings — dedupe (the prototype's NaN fix)
      }
      const hue = hueOf(w.sec);
      const a = (hashN(w.t) % 6283) / 1000 + (SECTOR_HUE[(w.sec || "").toLowerCase()] ? hue / 57 : 0) * 0.35;
      const r = 320 + ((hashN(w.t + "r") % 1000) / 1000) * 900;
      this.addStar({
        t: w.t, kind: "watch", sector: w.sec, hue, score: w.s || 55,
        mass: 1.15 + Math.min(1.3, Math.sqrt(w.mc || 800) / 90),
        x: Math.cos(a) * r, y: Math.sin(a) * r, tx: Math.cos(a) * r, ty: Math.sin(a) * r,
        baseA: a, baseR: r, depth: 0.25 + (hashN(w.t + "d") % 100) / 250,
        alpha: 0, ta: 0, lit: 0, persist: 0, formed: 1, flare: 0, culled: false,
        wob: (hashN(w.t) % 628) / 100,
      });
    });
    // menu: the top-20 real scored names persist across lens views
    [...D.watch].sort((a, b) => (b.s || 0) - (a.s || 0)).slice(0, 20).forEach((m) => {
      const s = this.byT.get(m.t);
      if (s) { s.menu = true; s.score = m.s; }
    });
    // portfolio gravity: crowded sectors from real book weights
    D.holdings.forEach((h) => {
      this.secW[h.sector] = (this.secW[h.sector] || 0) + (D.bookValue ? h.value / D.bookValue : 0);
    });
    this.crowded = new Set(Object.entries(this.secW).filter(([, w]) => w > 0.18).map(([s]) => s));
    // proposed-book orbital slots for arriving buys
    this.BUYS.forEach((b, i) => {
      const ring = 60 + (i % 3) * 30;
      const ang = (i / Math.max(1, this.BUYS.length)) * Math.PI * 2 + 0.7;
      this.propSlot.set(b.t, { r: ring, a: ang });
    });
  }

  private buildPairs() {
    this.pairSeq = [];
    const covered = new Set<string>();
    for (const b of this.BUYS) {
      const from = b.from[0] ?? null;
      if (from) covered.add(from);
      this.pairSeq.push([from ?? "", b.t]);
    }
    for (const s of this.SELLS) {
      if (!covered.has(s.t)) this.pairSeq.push([s.t, null]);
    }
  }

  /* ---------- chapters ---------- */
  private buildChapters(): Chapter[] {
    const D = this.data;
    const usdM = (n: number) => "$" + (n / 1e6).toFixed(2) + "M";
    return [
      {
        id: "book", n: "I", title: "THE BOOK AS IT IS", dur: 6,
        sub: () =>
          `${D.name} before this decision · ${D.holdings.length} holdings · ${usdM(D.bookValue + D.cashNow)} · cash $${Math.round(D.cashNow).toLocaleString("en-US")} (${D.cashPct.toFixed(1)}%) · ${D.holdings.filter((h) => h.nearStop).length} near stop`,
      },
      {
        id: "market", n: "II", title: "THE MARKET AROUND IT", dur: 7,
        sub: () =>
          D.universeTotal
            ? `${D.universeTotal.toLocaleString("en-US")} names — the universe being searched`
            : `${D.watch.length.toLocaleString("en-US")} scored names — the recorded board (full universe count not recorded)`,
      },
      {
        id: "filters", n: "III", title: "THE FILTERS PASS", dur: 8.5,
        sub: () => "liquidity · price · funds out · freshness — casualties fall into depth",
      },
      {
        id: "factors", n: "IV", title: D.lenses.length ? `${D.lenses.length} WAYS OF SEEING` : "THE FACTOR LENSES", dur: 12,
        sub: () => "one field, reorganized through each measured factor",
      },
      {
        id: "gravity", n: "V", title: "THE BOOK'S GRAVITY", dur: 7,
        sub: () => "candidates respond to the portfolio — overlap resists, replacements align",
      },
      {
        id: "writing", n: "VI", title: "THE PM WRITES", dur: Infinity,
        sub: () => (this.live ? "its actual words, as they stream — the field answers" : "its actual words, as they arrive — the field answers"),
      },
      {
        id: "decision", n: "VII", title: "THE DECISION", dur: 11,
        sub: () => "sells release funding · buys form only when funded",
      },
      {
        id: "freeze", n: "VIII", title: "PROPOSED FUTURE STATE", dur: Infinity,
        sub: () =>
          D.pendingReview
            ? "NOTHING HAS TRADED — scrub between current and proposed"
            : "AT THIS RECORDED FRAME, NOTHING HAD TRADED YET — scrub the decision",
      },
    ];
  }

  /* ---------- layout composers ---------- */
  private camTo(x: number, y: number, z: number, cx?: number) {
    this.cam.tx = x; this.cam.ty = y; this.cam.tz = z;
    if (cx !== undefined) this.cam.cxT = cx;
  }
  private layoutBook() {
    this.camTo(0, 0, 2.35, 0.5);
    for (const s of this.stars) {
      if (s.kind === "hold") { s.ta = 1; s.lit = 1; }
      else { s.ta = 0; s.lit = 0; }
    }
  }
  private layoutMarket() {
    this.camTo(0, 0, 0.3, 0.5);
    for (const s of this.stars) {
      if (s.kind === "hold") s.ta = 1;
      else {
        s.ta = s.kind === "watch" ? 0.66 : 0.34;
        s.tx = Math.cos(s.baseA!) * s.baseR!;
        s.ty = Math.sin(s.baseA!) * s.baseR!;
      }
    }
  }
  private FILTER_WAVES = [
    { name: "LIQUIDITY", kill: (s: Star) => s.kind === "far" && (s.baseR ?? 0) > 1750 },
    { name: "PRICE ELIGIBILITY", kill: (s: Star) => s.kind === "far" && (s.baseR ?? 0) > 1150 },
    { name: "FUNDS & VEHICLES OUT", kill: (s: Star) => s.kind === "far" && s.mass < 1.15 },
    { name: "FRESHNESS · MANDATE", kill: (s: Star) => s.kind === "far" && !s.culled && s.wob > 0.18 },
  ];
  private applyWave(w: { name: string; kill: (s: Star) => boolean }) {
    for (const s of this.stars) {
      if (!s.culled && s.kind !== "hold" && w.kill(s)) {
        s.culled = true; s.ta = 0; s.depth = Math.min(1, s.depth + 0.5);
        s.tx = s.x * 1.25; s.ty = s.y * 1.25;
      }
    }
  }
  private applyLens(li: number) {
    const L = this.data.lenses[li];
    if (!L) return;
    this.camTo(0, 0, 0.52, 0.5);
    for (const s of this.stars) {
      if (s.culled || s.kind === "far") continue;
      if (s.kind === "hold") { s.ta = 0.28; continue; }
      const rank = (hashN((s.t ?? "") + L.name) % 1000) / 1000;
      const boost = s.menu ? 0.72 : ((s.score || 50) / 100) * 0.5;
      const rr = L.disarmed ? (s.baseR ?? 300) * 0.62 : 180 + (1 - Math.min(0.96, rank * 0.55 + boost * 0.62)) * 620;
      const aa = (s.baseA ?? 0) + L.rot;
      s.tx = Math.cos(aa) * rr; s.ty = Math.sin(aa) * rr;
      s.ta = L.disarmed ? 0.4 : 0.78;
      if (s.menu) s.persist = Math.min(1, (s.persist || 0) + (L.disarmed ? 0 : 0.2));
    }
  }
  private layoutGravity() {
    this.camTo(0, 0, 0.62, 0.5);
    for (const s of this.stars) {
      if (s.kind === "hold") { s.ta = 1; s.lit = 1; continue; }
      if (s.culled || s.kind === "far") continue;
      const cr = this.crowded.has(s.sector ?? "") ? 1.35 : 1.0;
      const near = s.menu ? 0.55 : 1.0;
      const rr = (170 + (hashN((s.t ?? "") + "g") % 500)) * near * cr;
      const aa = s.baseA ?? 0;
      s.tx = Math.cos(aa) * rr; s.ty = Math.sin(aa) * rr;
      s.ta = s.menu ? 0.95 : 0.4;
      if (s.t && this.BUY_SET.has(s.t)) s.formed = 0.35;
    }
    for (const b of this.BUYS) {
      const cand = this.byT.get(b.t);
      const anchor = b.from[0] ? this.byT.get(b.from[0]) : undefined;
      if (cand && anchor) {
        cand.tx = anchor.x * 1.9 + 60; cand.ty = anchor.y * 1.9 + 30; cand.alignTo = b.from[0];
      }
    }
  }
  private layoutWriting() { this.camTo(40, 0, 0.82, 0.33); }
  private layoutFreeze() {
    this.camTo(0, 0, 1.55, 0.5);
    for (const s of this.stars) {
      if (!s.held && !(s.t && this.BUY_SET.has(s.t))) s.ta = Math.min(s.ta, 0.07);
    }
  }

  /* ---------- the decision event ---------- */
  private fireDecision(now: number) {
    this.decidedFired = true;
    this.stillUntil = now + 900;
    this.later(() => {
      let step = 0;
      const fire = () => {
        if (this.dead || step >= this.pairSeq.length) return;
        const [st, bt] = this.pairSeq[step++];
        const sSell = st ? this.byT.get(st) : undefined;
        const sBuy = bt ? this.byT.get(bt) : undefined;
        if (sSell) {
          const cfg = this.SELLS.find((x) => x.t === st);
          sSell.ignite = 1;
          sSell.sellFrac = cfg ? cfg.frac : 1;
          if ((sSell.sellFrac ?? 1) >= 1) {
            sSell.ta = 0; sSell.leaving = true;
            sSell.tx = sSell.x * 3 + 300; sSell.ty = sSell.y * 3 - 160;
          } else if (!sSell.trimmedDone) {
            sSell.trimmedDone = true; sSell.mass *= 0.72;
          }
          this.opts.onDecision?.("sell", st);
        }
        if (sBuy && bt) {
          sBuy.ignite = 1; sBuy.ta = 1;
          const cfg = this.BUYS.find((x) => x.t === bt);
          if (cfg) sBuy.mass = 2.2 + Math.sqrt(cfg.shares * cfg.px) / 90;
          if (st) this.beads.push({ from: st, to: bt, t0: performance.now(), dur: 1150 });
          else sBuy.funded = true;
          this.opts.onDecision?.("buy", bt);
        }
        this.later(fire, this.REDUCED ? 0 : 1150);
      };
      fire();
      this.later(() => {
        for (const b of this.BUYS) {
          const s = this.byT.get(b.t);
          const slot = this.propSlot.get(b.t);
          if (s && slot) {
            s.joining = true;
            s.tx = Math.cos(slot.a) * slot.r; s.ty = Math.sin(slot.a) * slot.r;
            s.lit = 1;
          }
        }
      }, this.REDUCED ? 0 : 7600);
    }, this.REDUCED ? 0 : 950);
  }

  /* ---------- freeze scrub ---------- */
  setScrub(v01: number) {
    this.scrub = Math.max(0, Math.min(1, v01));
    const inp = this.$opt("obs-scrub") as HTMLInputElement | null;
    if (inp) inp.value = String(Math.round(this.scrub * 100));
    const lb = this.$opt("obs-scrub-label");
    if (lb)
      lb.textContent =
        this.scrub > 0.99 ? "PROPOSED" : this.scrub < 0.01 ? "CURRENT" : Math.round(this.scrub * 100) + "%";
    this.applyScrub();
    if (this.dead) this.paintOnce();
  }
  private captureFreeze() {
    for (const h of this.data.holdings) {
      const s = this.byT.get(h.t);
      if (!s || s.orbitA == null || s.orbitR == null) continue;
      const a0 = s.orbitA, r0 = s.orbitR;
      this.L0.set(h.t, { x: Math.cos(a0) * r0, y: Math.sin(a0) * r0, a: 1 });
      const sold = this.SELLS.find((x) => x.t === h.t);
      this.L1.set(
        h.t,
        sold && sold.frac >= 1
          ? { x: Math.cos(a0) * r0 * 3.2, y: Math.sin(a0) * r0 * 3.2, a: 0 }
          : { x: Math.cos(a0) * r0, y: Math.sin(a0) * r0, a: 1 },
      );
    }
    for (const b of this.BUYS) {
      const slot = this.propSlot.get(b.t);
      const s = this.byT.get(b.t);
      if (!s || !slot) continue;
      this.L0.set(b.t, { x: s.x * 2.2 + 260, y: s.y * 2.2 - 120, a: 0 });
      this.L1.set(b.t, { x: Math.cos(slot.a) * slot.r, y: Math.sin(slot.a) * slot.r, a: 1 });
    }
  }
  private applyScrub() {
    this.L0.forEach((p0, t) => {
      const p1 = this.L1.get(t);
      const s = this.byT.get(t);
      if (!p1 || !s) return;
      s.tx = p0.x + (p1.x - p0.x) * this.scrub;
      s.ty = p0.y + (p1.y - p0.y) * this.scrub;
      s.ta = p0.a + (p1.a - p0.a) * this.scrub;
    });
  }

  /* ---------- the writing stream ---------- */
  private echo(msg: string) {
    const el = this.$opt("obs-echo");
    if (!el) return;
    el.textContent = "⟶ " + msg;
    el.style.opacity = "1";
  }
  private clearEcho() {
    const el = this.$opt("obs-echo");
    if (el) { el.textContent = ""; el.style.opacity = "0"; }
  }

  /** Live mode: the analyze/progress `thinking` stream replaces the recorded prose. */
  liveThinking(text: string, done: boolean) {
    if (!this.live) return;
    this.STREAM = text || "";
    this.liveDone = done;
    if (this.W.pos > this.STREAM.length) this.W.pos = this.STREAM.length;
    if (done && this.W.pos >= this.STREAM.length) this.W.done = true;
  }

  /** Bind the stage to the backend's latest literal progress event. Live mode
   * never advances through the recorded animation chapters on its own. */
  syncLiveProgress(
    stage: LiveStageVisual | null,
    thinking: string,
    done: boolean,
    pmStarted: boolean,
  ) {
    if (!this.live) return;
    this.liveThinking(thinking, done);

    if (stage) {
      this.$("obs-ch-n").textContent = "LIVE";
      this.$("obs-ch-title").textContent = stage.title;
      this.setSub(stage.detail);
      const chip = this.$opt("obs-statuschip");
      if (chip) chip.textContent = `LIVE · ${stage.title}`;
    }

    if (pmStarted) {
      this.chIdx = this.CH.findIndex((chapter) => chapter.id === "writing");
      this.layoutWriting();
      this.root.classList.add("obs-writing");
      this.root.classList.remove("obs-wmin", "obs-done");
      if (!thinking) {
        const stream = this.$opt("obs-stream");
        if (stream) stream.textContent = "— waiting for the PM’s first streamed words —";
        const meta = this.$opt("obs-wmeta");
        if (meta) meta.textContent = "LIVE · WAITING FOR OUTPUT";
        this.W.done = false;
      }
      return;
    }

    this.root.classList.remove("obs-writing", "obs-wmin");
    const visual = stage?.kind ?? "status";
    if (visual === "market") {
      this.chIdx = this.CH.findIndex((chapter) => chapter.id === "market");
      this.layoutMarket();
    } else {
      this.chIdx = this.CH.findIndex((chapter) => chapter.id === "book");
      this.layoutBook();
    }
  }

  /** Live mode: the validated batch lands (pm_decided/done) — wire the decision
   *  event's cast late; sells are holdings already on stage, buys are watch stars. */
  setBatch(sells: ObsSell[], buys: ObsBuy[]) {
    this.SELLS = sells;
    this.BUYS = buys;
    this.SELL_SET = new Set(sells.map((s) => s.t));
    this.BUY_SET = new Set(buys.map((b) => b.t));
    this.propSlot.clear();
    buys.forEach((b, i) => {
      const ring = 60 + (i % 3) * 30;
      const ang = (i / Math.max(1, buys.length)) * Math.PI * 2 + 0.7;
      this.propSlot.set(b.t, { r: ring, a: ang });
      if (!this.byT.has(b.t)) {
        const a = (hashN(b.t) % 6283) / 1000;
        this.addStar({
          t: b.t, kind: "watch", hue: 226, mass: 1.4,
          x: Math.cos(a) * 500, y: Math.sin(a) * 500, tx: Math.cos(a) * 500, ty: Math.sin(a) * 500,
          baseA: a, baseR: 500, depth: 0.3, alpha: 0, ta: 0.6, lit: 0,
          formed: 0.35, flare: 0, wob: (hashN(b.t) % 628) / 100,
        });
      }
    });
    this.buildPairs();
  }

  private streamTick(now: number): boolean {
    if (this.W.done || now < this.W.lastTick + this.W.stall) return false;
    if (this.live && this.W.pos >= this.STREAM.length) {
      if (this.liveDone) this.W.done = true;
      return false; // waiting for more live text — an honest stall
    }
    const burst = 2 + (hashN("b" + this.W.pos) % 5);
    let n = 0;
    let p = this.W.pos;
    while (n < burst && p < this.STREAM.length) {
      p = this.STREAM.indexOf(" ", p + 1);
      if (p < 0) p = this.STREAM.length;
      n++;
    }
    const fresh = this.STREAM.slice(Math.max(0, this.W.pos - 6), p);
    this.W.pos = p;
    this.W.lastTick = now;
    this.W.stall =
      (90 + (hashN("s" + p) % 100) * 3 + (hashN("p" + p) % 17 === 0 ? 1400 : 0)) * (this.FAST ? 0.22 : 1);
    if (this.W.pos >= this.STREAM.length && (!this.live || this.liveDone)) this.W.done = true;

    // the cue engine: only newly streamed text, known tickers only (the field OBEYS the prose)
    const toks = fresh.match(/\b[A-Z]{2,5}(?:-[A-Z])?\b/g) || [];
    const seen: string[] = [];
    const sellCue = /\b(sold|sell|trim(med)?|cut|dead money|exit|closed)\b/i.test(fresh);
    const buyCue = /\b(deploy(ed)?|bought|buy|add(ed)?|recycled|funded|rotat)/i.test(fresh);
    for (const tok of toks) {
      const s = this.byT.get(tok);
      if (s && !s.culled) {
        s.flare = now + 4200;
        seen.push(tok);
        this.W.active = this.W.active.filter((m) => m.t !== tok);
        this.W.active.push({ t: tok, until: now + 4200, y: null });
        if (!this.live && sellCue && s.held && (this.SELL_SET.has(tok) || /\b(sold|trim|closed|cut)\b/i.test(fresh))) {
          if (!s.loosened) {
            s.loosened = true;
            s.trail = { x: s.x, y: s.y, until: now + 2600 };
            s.orbitR = (s.orbitR ?? 60) + 16;
            s.recede = now + 2400;
            this.echo(tok + " loosens from the book — exit reasoning");
          }
        }
        if (!this.live && buyCue && this.BUY_SET.has(tok) && !s.held) {
          s.formed = Math.min(0.85, (s.formed < 1 ? s.formed : 0.35) + 0.25);
          s.tx *= 0.8;
          s.ty *= 0.8;
          const dep = this.BUYS.find((b) => b.t === tok);
          s.foreshadow = true;
          this.echo(tok + " accretes toward the book" + (dep && dep.from.length ? " — funded via " + dep.from.join("/") : ""));
        }
      }
    }
    if (!this.live && seen.length >= 2) this.W.compare = { a: seen[0], b: seen[1], until: now + 3600 };
    const fMatch = fresh.match(/\b(volume|calmness|calm|value|momentum|quality|earnings|volatility)\b/i);
    const fWord = fMatch ? fMatch[1] : null;
    if (!this.live && fWord) {
      const key = fWord.toLowerCase();
      for (const s of this.stars) if (s.menu) s.factorPulse = now + 400 + (hashN((s.t ?? "") + key) % 900);
      this.echo("factor invoked — " + key + " (IC " + (this.data.factorIC[key] || "measured") + ") · the menu ripples");
    }
    if (!this.live && /\b(stop|breach|cushion|risk|coin.?flip|drawdown|loss)\b/i.test(fresh)) {
      for (const s of this.stars) if (s.held && s.nearStop) s.riskPulse = now + 2600;
    }
    if (!this.live && /session \d|session-\d|my own ledger|last (session|cycle)|mistake|wrong|lesson/i.test(fresh)) {
      this.W.ghostsUntil = now + 5200;
      if (this.GHOSTS.length) this.echo("journal memory — prior-run ghosts surface");
    }
    if (this.W.active.length > 6) this.W.active = this.W.active.slice(-6);
    return true;
  }

  private renderStream() {
    const el = this.$opt("obs-stream");
    if (!el) return;
    if (!this.STREAM) {
      el.innerHTML =
        '<span style="color:var(--ink-3);font-style:italic">' +
        "No deliberation transcript was stored for this legacy cycle. " +
        "Its validated decisions and per-trade rationale remain available in the ledger." +
        "</span>";
      const meta = this.$opt("obs-wmeta");
      if (meta) meta.textContent = "TRANSCRIPT NOT RECORDED";
      this.W.done = true;
      return;
    }
    const txt = this.STREAM.slice(0, this.W.pos);
    let cut = 0;
    const m = txt.match(/[.!?][)"'”]?\s+(?=[A-Z§-])/g);
    if (m) {
      let idx = -1;
      let from = 0;
      for (const t of m) {
        const i = txt.indexOf(t, from);
        if (i < 0) break;
        idx = i + t.length;
        from = idx;
      }
      if (idx > 0) cut = idx;
    }
    const fmt = (s: string) =>
      s
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/\n§ (.*)/g, '\n<span class="obs-h">$1</span>')
        .replace(/\n/g, "<br>");
    el.innerHTML =
      '<span class="obs-past">' + fmt(txt.slice(0, cut)) + '</span><span class="obs-now">' + fmt(txt.slice(cut)) + "</span>" +
      (this.W.done ? "" : ' <span class="obs-caret"></span>');
    const meta = this.$opt("obs-wmeta");
    if (meta)
      meta.textContent = this.STREAM.length
        ? Math.round((this.W.pos / this.STREAM.length) * 100) + "% · " + this.W.pos.toLocaleString() + " chars"
        : "";
    const bx = this.$opt("obs-wbody");
    if (this.W.follow && bx) bx.scrollTop = bx.scrollHeight;
    if (bx) {
      const rect = bx.getBoundingClientRect();
      for (const mm of this.W.active) {
        const idx = this.STREAM.lastIndexOf(mm.t, this.W.pos);
        if (idx < 0) continue;
        const frac = Math.max(0, Math.min(1, (idx - (this.W.pos - 1600)) / 1600));
        mm.y = rect.top + rect.height * (0.15 + frac * 0.75);
      }
    }
  }

  /* ---------- canvas ---------- */
  private resize = () => {
    const dpr = window.devicePixelRatio || 1;
    this.vw = this.canvas.clientWidth;
    this.vh = this.canvas.clientHeight;
    this.canvas.width = this.vw * dpr;
    this.canvas.height = this.vh * dpr;
    this.ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    const bg = document.createElement("canvas");
    bg.width = Math.max(1, this.vw);
    bg.height = Math.max(1, this.vh);
    const b = bg.getContext("2d")!;
    b.fillStyle = "#0A0C11";
    b.fillRect(0, 0, this.vw, this.vh);
    const RR = rnd(77);
    for (let i = 0; i < 18; i++) {
      const x = RR() * this.vw, y = RR() * this.vh, r = (0.1 + RR() * 0.2) * Math.max(this.vw, this.vh);
      const g = b.createRadialGradient(x, y, 0, x, y, Math.max(1, r));
      g.addColorStop(0, `hsla(${220 + RR() * 40},34%,${9 + RR() * 6}%,0.16)`);
      g.addColorStop(1, "rgba(8,10,16,0)");
      b.fillStyle = g;
      b.beginPath();
      b.arc(x, y, Math.max(1, r), 0, 7);
      b.fill();
    }
    for (let i = 0; i < 130; i++) {
      b.fillStyle = `rgba(170,180,205,${0.02 + RR() * 0.045})`;
      b.fillRect(RR() * this.vw, RR() * this.vh, 1, 1);
    }
    const v = b.createRadialGradient(
      this.vw / 2, this.vh / 2, Math.max(1, Math.min(this.vw, this.vh) * 0.36),
      this.vw / 2, this.vh / 2, Math.max(1, Math.max(this.vw, this.vh) * 0.75),
    );
    v.addColorStop(0, "rgba(0,0,0,0)");
    v.addColorStop(1, "rgba(4,5,9,0.6)");
    b.fillStyle = v;
    b.fillRect(0, 0, this.vw, this.vh);
    this.bg = bg;
    if (this.dead) this.paintOnce();
  };

  private paintOnce() {
    const was = this.dead;
    this.dead = false;
    this.rafQueued = true;
    try {
      this.tick(performance.now());
    } catch (e) {
      console.error("[observatory] paintOnce failed:", e);
    }
    this.rafQueued = false;
    this.dead = was;
  }

  private scr(s: { x: number; y: number; depth: number }): [number, number] {
    const par = 1 / (1 + s.depth * 1.15);
    return [
      (s.x - this.cam.x) * this.cam.z * par + this.vw * this.cam.cx,
      (s.y - this.cam.y) * this.cam.z * par + this.vh / 2,
    ];
  }
  private glow(x: number, y: number, r: number, color: string) {
    if (!isFinite(x) || !isFinite(y) || !isFinite(r) || r <= 0) return;
    const g = this.ctx.createRadialGradient(x, y, 0, x, y, r);
    g.addColorStop(0, color);
    g.addColorStop(1, "rgba(0,0,0,0)");
    this.ctx.fillStyle = g;
    this.ctx.beginPath();
    this.ctx.arc(x, y, r, 0, 7);
    this.ctx.fill();
  }

  /* ---------- per-frame ---------- */
  private tick = (now: number) => {
    if (this.dead) return;
    const dt = Math.min(50, now - this.lastNow) / 1000;
    this.lastNow = now;
    const still = now < this.stillUntil;
    const damp = still ? 0.06 : 1;

    this.cam.x += (this.cam.tx - this.cam.x) * 0.045;
    this.cam.y += (this.cam.ty - this.cam.y) * 0.045;
    this.cam.z += (this.cam.tz - this.cam.z) * 0.045;
    this.cam.cx += ((this.cam.cxT ?? 0.5) - this.cam.cx) * 0.06;

    if (this.playing && this.chIdx >= 0 && this.chIdx < this.CH.length) {
      this.chT += dt * (this.FAST ? 4 : 1);
      const c = this.CH[this.chIdx];
      try {
        this.chapterTick(c, now);
        if (this.chT >= c.dur && isFinite(c.dur)) this.nextChapter(now);
      } catch (e) {
        console.error("[observatory] chapter error", c.id, e);
      }
    }

    /* Live writing is clocked independently from the recorded chapter player.
       The player stays paused so it cannot advance to decisions on its own. */
    if (
      this.live &&
      !this.playing &&
      this.chIdx >= 0 &&
      this.CH[this.chIdx]?.id === "writing" &&
      this.streamTick(now)
    ) {
      this.renderStream();
    }

    for (const s of this.stars) {
      if (s.kind === "hold" && !s.leaving && this.chIdx <= 6) {
        s.orbitA = (s.orbitA ?? 0) + (s.orbitW ?? 0) * dt * damp * (this.chIdx === 5 ? 0.4 : 1);
        const jit = s.nearStop ? Math.sin(now / 90 + s.wob) * 2.6 : 0;
        s.tx = Math.cos(s.orbitA) * ((s.orbitR ?? 60) + jit);
        s.ty = Math.sin(s.orbitA) * ((s.orbitR ?? 60) + jit);
      }
      const k = s.leaving || s.joining ? 0.03 : 0.055;
      s.x += (s.tx - s.x) * k * damp + (s.kind !== "hold" && !still ? Math.sin(now / 1400 + s.wob) * 0.08 : 0);
      s.y += (s.ty - s.y) * k * damp + (s.kind !== "hold" && !still ? Math.cos(now / 1600 + s.wob) * 0.08 : 0);
      s.alpha += (s.ta - s.alpha) * 0.05;
      if (s.recede && now < s.recede) s.alpha *= 0.985;
      if (s.t && this.BUY_SET.has(s.t) && s.formed < 1 && s.funded) s.formed = Math.min(1, s.formed + dt * 0.55);
    }
    try {
      this.draw(now, still);
    } catch (e) {
      console.error("[observatory] draw error", e);
    }
    if (!this.rafQueued) {
      this.rafQueued = true;
      requestAnimationFrame((t) => {
        this.rafQueued = false;
        this.tick(t);
      });
    }
  };

  private chapterTick(c: Chapter, now: number) {
    if (c.id === "filters") {
      const w = Math.min(this.FILTER_WAVES.length - 1, Math.floor(this.chT / (c.dur / this.FILTER_WAVES.length)));
      if (w !== c._w) {
        c._w = w;
        this.applyWave(this.FILTER_WAVES[w]);
        this.setSub(this.FILTER_WAVES[w].name + " — casualties fall away");
        this.waves.push({ t0: now });
      }
      if (w === this.FILTER_WAVES.length - 1 && this.chT > c.dur - 1.2) {
        const u = this.data.universeTotal;
        const f = this.data.filteredTotal;
        this.setSub(
          u && f
            ? `${u.toLocaleString("en-US")} → ${f.toLocaleString("en-US")} — the survivors keep their names`
            : "the survivors keep their names",
        );
      }
    }
    if (c.id === "factors") {
      const L = this.data.lenses;
      if (!L.length) {
        this.nextChapter(now);
        return;
      }
      const li = Math.min(L.length - 1, Math.floor(this.chT / (c.dur / L.length)));
      if (li !== this.lensIdx) {
        this.lensIdx = li;
        this.applyLens(li);
        this.setSub(L[li].name + " · IC " + L[li].ic + (L[li].disarmed ? " — this lens is stood down" : ""));
      }
    }
    if (c.id === "writing") {
      if (this.streamTick(now)) this.renderStream();
      if (this.W.done && !c._doneAt) c._doneAt = now;
      if (c._doneAt && now - c._doneAt > 1400) {
        if (this.data.pendingReview || this.SELLS.length || this.BUYS.length) this.nextChapter(now);
      }
    }
    if (c.id === "decision" && !this.decidedFired) this.fireDecision(now);
  }

  private nextChapter(now: number) {
    void now;
    this.clearEcho();
    this.chIdx++;
    if (this.chIdx >= this.CH.length) return;
    this.chT = 0;
    const c = this.CH[this.chIdx];
    this.setChapter(c);
    this.opts.onChapter?.(c.id);
    if (c.id === "book") this.layoutBook();
    if (c.id === "market") this.layoutMarket();
    if (c.id === "filters") c._w = -1;
    if (c.id === "factors") this.lensIdx = -1;
    if (c.id === "gravity") this.layoutGravity();
    if (c.id === "writing") {
      this.layoutWriting();
      this.root.classList.add("obs-writing");
    } else this.root.classList.remove("obs-writing");
    if (c.id === "decision") {
      this.camTo(30, 0, 0.95, 0.5);
      this.$opt("obs-write")?.classList.add("obs-write-min");
      this.root.classList.add("obs-wmin");
      for (const s of this.stars) {
        if (!s.held && !(s.t && this.BUY_SET.has(s.t)) && !(s.t && this.SELL_SET.has(s.t)))
          s.ta = Math.min(s.ta, 0.12);
      }
    }
    if (c.id === "freeze") {
      this.captureFreeze();
      this.layoutFreeze();
      this.applyScrub();
      this.showFreeze();
    }
  }

  /* ---------- draw ---------- */
  private draw(now: number, still: boolean) {
    const ctx = this.ctx;
    const chId = this.chIdx >= 0 && this.chIdx < this.CH.length ? this.CH[this.chIdx].id : "debrief";
    const trail = this.REDUCED || chId === "decision" || chId === "freeze" ? 1 : 0.5;
    if (this.bg) {
      ctx.globalAlpha = trail;
      ctx.drawImage(this.bg, 0, 0, this.vw, this.vh);
      ctx.globalAlpha = 1;
    }

    this.waves = this.waves.filter((w) => now - w.t0 < 1600);
    for (const w of this.waves) {
      const p = (now - w.t0) / 1600;
      const ox = (0 - this.cam.x) * this.cam.z + this.vw * this.cam.cx;
      const oy = (0 - this.cam.y) * this.cam.z + this.vh / 2;
      ctx.beginPath();
      ctx.arc(ox, oy, p * Math.max(this.vw, this.vh) * 0.85, 0, 7);
      ctx.strokeStyle = `rgba(${SIGNAL_RGB},${0.22 * (1 - p)})`;
      ctx.lineWidth = 1.5;
      ctx.stroke();
    }

    // cash capacity: the book's unused arc — an honest sliver at real %
    if (chId === "book" || chId === "freeze") {
      const ox = (0 - this.cam.x) * this.cam.z + this.vw * this.cam.cx;
      const oy = (0 - this.cam.y) * this.cam.z + this.vh / 2;
      const cashArc = Math.max(0.004, (this.data.cashPct / 100) * Math.PI * 2);
      ctx.beginPath();
      ctx.arc(ox, oy, 150 * this.cam.z, -0.5, -0.5 + cashArc + 0.02);
      ctx.strokeStyle = "rgba(130,172,219,0.55)";
      ctx.lineWidth = 3;
      ctx.stroke();
      ctx.font = "10px IBM Plex Mono, monospace";
      ctx.fillStyle = "rgba(131,141,152,0.8)";
      ctx.fillText(
        `CASH $${Math.round(this.data.cashNow).toLocaleString("en-US")} · ${this.data.cashPct.toFixed(1)}%`,
        ox + 150 * this.cam.z * Math.cos(-0.45),
        oy + 150 * this.cam.z * Math.sin(-0.45) - 6,
      );
    }

    // concentration distortion
    if (chId === "book" || chId === "gravity" || chId === "freeze") {
      for (const [sec, w] of Object.entries(this.secW)) {
        if (w < 0.18) continue;
        const hs = this.stars.filter((s) => s.held && s.sector === sec && s.alpha > 0.3);
        if (!hs.length) continue;
        let mx = 0, my = 0;
        for (const s of hs) {
          const [x, y] = this.scr(s);
          mx += x;
          my += y;
        }
        mx /= hs.length;
        my /= hs.length;
        ctx.beginPath();
        ctx.arc(mx, my, 34 + w * 190 * this.cam.z, 0, 7);
        ctx.strokeStyle = `rgba(${SIGNAL_RGB},${0.1 + w * 0.12})`;
        ctx.setLineDash([1, 5]);
        ctx.lineWidth = 1;
        ctx.stroke();
        ctx.setLineDash([]);
      }
    }

    // prior-run ghosts (real fallen cast)
    const ghostOn = (now < this.W.ghostsUntil || chId === "gravity") && this.GHOSTS.length > 0;
    if (ghostOn) {
      ctx.font = "9px IBM Plex Mono, monospace";
      this.GHOSTS.forEach((t, i) => {
        void t;
        const a = (i / this.GHOSTS.length) * Math.PI * 2;
        const r = 0.47 * Math.min(this.vw, this.vh);
        const x = this.vw * this.cam.cx + Math.cos(a) * r;
        const y = this.vh / 2 + Math.sin(a) * r;
        ctx.beginPath();
        ctx.arc(x, y, 2.1, 0, 7);
        ctx.strokeStyle = "rgba(150,158,178,0.20)";
        ctx.lineWidth = 1;
        ctx.stroke();
      });
      ctx.fillStyle = "rgba(150,158,178,0.4)";
      ctx.fillText(
        "PRIOR-RUN GHOSTS — " + this.GHOSTS.length + " names that fell out of the cast",
        this.vw * this.cam.cx - 120,
        this.vh - 26,
      );
    }

    // replacement alignments + funding dependency tethers
    if (chId === "gravity" || chId === "decision") {
      for (const b of this.BUYS) {
        const cand = this.byT.get(b.t);
        const anchor = b.from[0] ? this.byT.get(b.from[0]) : undefined;
        if (!cand || !anchor || cand.alpha < 0.1) continue;
        const [x1, y1] = this.scr(cand);
        const [x2, y2] = this.scr(anchor);
        ctx.setLineDash([2, 4]);
        ctx.beginPath();
        ctx.moveTo(x1, y1);
        ctx.lineTo(x2, y2);
        ctx.strokeStyle = "rgba(130,172,219,0.28)";
        ctx.lineWidth = 1;
        ctx.stroke();
        ctx.setLineDash([]);
      }
    }

    // stars
    ctx.save();
    for (const s of this.stars) {
      if (s.alpha < 0.02) continue;
      const [x, y] = this.scr(s);
      if (!isFinite(x) || !isFinite(y)) {
        if (!s._nfWarned) {
          s._nfWarned = true;
          console.warn("[observatory] non-finite star", s.t, s.kind);
        }
        continue;
      }
      if (x < -40 || x > this.vw + 40 || y < -40 || y > this.vh + 40) continue;
      const flaring = s.flare > now;
      const tw = this.REDUCED ? 1 : 0.86 + 0.14 * Math.sin(now / 900 + s.wob);
      const a = s.alpha * tw * (still ? 0.75 : 1);
      const size =
        (s.mass || 1) * (s.held ? 1.5 : 1) * Math.max(0.7, Math.min(1.6, this.cam.z * 0.9 + 0.55)) +
        (flaring ? 1.6 : 0) +
        (s.persist ? s.persist * 0.9 : 0);
      const isBuy = !!(s.t && this.BUY_SET.has(s.t));
      const isSell = !!(s.t && this.SELL_SET.has(s.t));
      const hue = s.ignite && isBuy ? 152 : s.ignite && isSell ? 8 : flaring ? 40 : s.hue;
      const sat = flaring || s.ignite ? 72 : s.held || s.menu ? 34 : 20;
      const lit = s.held || s.menu || flaring || s.ignite ? 72 : 58;
      if (s.held || s.menu || flaring || s.ignite || (s.persist ?? 0) > 0.4) {
        ctx.globalCompositeOperation = "lighter";
        this.glow(x, y, size * (flaring ? 8 : 4.6), `hsla(${hue},${sat + 12}%,60%,${0.26 * a})`);
        ctx.globalCompositeOperation = "source-over";
      }
      if (isBuy && s.formed < 1 && a > 0.15) {
        ctx.beginPath();
        ctx.arc(x, y, size + 4, -Math.PI / 2, -Math.PI / 2 + s.formed * Math.PI * 2);
        ctx.strokeStyle = `hsla(152,60%,64%,${0.8 * a})`;
        ctx.lineWidth = 1.4;
        ctx.stroke();
        ctx.beginPath();
        ctx.arc(x, y, size + 4, 0, 7);
        ctx.strokeStyle = `rgba(130,172,219,${0.18 * a})`;
        ctx.setLineDash([2, 4]);
        ctx.stroke();
        ctx.setLineDash([]);
      }
      ctx.beginPath();
      ctx.arc(x, y, size, 0, 7);
      ctx.fillStyle = `hsla(${hue},${sat}%,${lit}%,${a})`;
      ctx.fill();
      if (s.nearStop && s.held && a > 0.4) {
        const rp = s.riskPulse && s.riskPulse > now ? 1 + 0.7 * Math.sin(now / 110) : 1;
        ctx.beginPath();
        ctx.arc(x, y, size + 3.5 * rp, 0, 7);
        ctx.strokeStyle = `rgba(${SIGNAL_RGB},${((s.riskPulse ?? 0) > now ? 0.7 : 0.4) * a})`;
        ctx.lineWidth = (s.riskPulse ?? 0) > now ? 1.4 : 0.9;
        ctx.stroke();
      }
      if (s.factorPulse && s.factorPulse > now && s.factorPulse < now + 1300) {
        const fp = 1 - Math.abs(s.factorPulse - now) / 1300;
        ctx.beginPath();
        ctx.arc(x, y, size + 5 + fp * 4, 0, 7);
        ctx.strokeStyle = `rgba(130,172,219,${0.5 * fp})`;
        ctx.lineWidth = 1;
        ctx.stroke();
      }
      if (s.trail && s.trail.until > now) {
        const tf = (s.trail.until - now) / 2600;
        const [ox2, oy2] = this.scr({ x: s.trail.x, y: s.trail.y, depth: s.depth });
        ctx.strokeStyle = `rgba(233,115,100,${0.4 * tf})`;
        ctx.lineWidth = 1;
        ctx.setLineDash([2, 4]);
        ctx.beginPath();
        ctx.moveTo(ox2, oy2);
        ctx.lineTo(x, y);
        ctx.stroke();
        ctx.setLineDash([]);
      }
      if (s.foreshadow && chId === "writing") {
        const dep = this.BUYS.find((b) => b.t === s.t);
        const anchor = dep && dep.from[0] ? this.byT.get(dep.from[0]) : undefined;
        if (anchor && anchor.alpha > 0.1) {
          const [ax, ay] = this.scr(anchor);
          ctx.strokeStyle = `rgba(${SIGNAL_RGB},0.22)`;
          ctx.lineWidth = 0.9;
          ctx.setLineDash([2, 5]);
          ctx.beginPath();
          ctx.moveTo(ax, ay);
          ctx.lineTo(x, y);
          ctx.stroke();
          ctx.setLineDash([]);
        }
      }
    }
    ctx.restore();

    // the validator boundary + the proposals that failed outside it
    if ((chId === "decision" || chId === "freeze") && this.data.rejected.length) {
      const bx0 = this.vw * this.cam.cx;
      const by0 = this.vh / 2;
      const br = Math.min(bx0 * 0.94, this.vh * 0.42);
      if (isFinite(br) && br > 60) {
        ctx.beginPath();
        ctx.arc(bx0, by0, br, 0, 7);
        ctx.setLineDash([3, 7]);
        ctx.strokeStyle = "rgba(233,115,100,0.16)";
        ctx.lineWidth = 1;
        ctx.stroke();
        ctx.setLineDash([]);
        ctx.font = "9.5px IBM Plex Mono, monospace";
        ctx.fillStyle = "rgba(233,115,100,0.5)";
        ctx.fillText("VALIDATOR BOUNDARY — REJECTED NEVER REACH YOU", bx0 - 120, by0 - br - 7);
        this.data.rejected.forEach((r, i) => {
          const ang = 3.85 - i * 1.4;
          const x = bx0 + Math.cos(ang) * (br + 26);
          const y = by0 + Math.sin(ang) * (br + 26) * 0.86;
          if (!isFinite(x) || !isFinite(y)) return;
          ctx.beginPath();
          ctx.arc(x, y, 4.5, 0, 7);
          ctx.strokeStyle = "rgba(233,115,100,0.6)";
          ctx.lineWidth = 1.2;
          ctx.stroke();
          ctx.beginPath();
          ctx.moveTo(x - 3, y - 3);
          ctx.lineTo(x + 3, y + 3);
          ctx.moveTo(x + 3, y - 3);
          ctx.lineTo(x - 3, y + 3);
          ctx.strokeStyle = "rgba(233,115,100,0.75)";
          ctx.stroke();
          ctx.fillStyle = "rgba(233,140,125,0.85)";
          ctx.fillText(r.t, x + 8, y + 1);
          ctx.fillStyle = "rgba(150,158,178,0.55)";
          ctx.fillText(r.why, x + 8, y + 12);
        });
      }
    }

    // funding beads: released notional traveling sell → buy
    for (let i = this.beads.length - 1; i >= 0; i--) {
      const bd = this.beads[i];
      const p = Math.min(1, (now - bd.t0) / bd.dur);
      const A = this.byT.get(bd.from);
      const B = this.byT.get(bd.to);
      if (!A || !B) {
        this.beads.splice(i, 1);
        continue;
      }
      const [x1, y1] = this.scr(A);
      const [x2, y2] = this.scr(B);
      const mx = (x1 + x2) / 2 - (y2 - y1) * 0.18;
      const my = (y1 + y2) / 2 + (x2 - x1) * 0.18;
      ctx.strokeStyle = `rgba(${SIGNAL_RGB},0.35)`;
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(x1, y1);
      ctx.quadraticCurveTo(mx, my, x2, y2);
      ctx.stroke();
      const q = 1 - p;
      const bx = q * q * x1 + 2 * q * p * mx + p * p * x2;
      const by = q * q * y1 + 2 * q * p * my + p * p * y2;
      ctx.globalCompositeOperation = "lighter";
      this.glow(bx, by, 7, `rgba(${SIGNAL_HOT_RGB},0.9)`);
      ctx.globalCompositeOperation = "source-over";
      if (p >= 1) {
        const t = this.byT.get(bd.to);
        if (t) t.funded = true;
        this.beads.splice(i, 1);
      }
    }

    // Mention light-paths: the central PM node ↔ securities named in the real
    // writing stream. The writing pane stays readable, but is no longer the
    // visual source of the deliberation field.
    this.W.active = this.W.active.filter((m) => m.until > now);
    const pmX = this.vw * this.cam.cx;
    const pmY = this.vh / 2;
    const pmRadius = 23;
    for (const m of this.W.active) {
      const s = this.byT.get(m.t);
      if (!s || s.alpha < 0.05) continue;
      const [x, y] = this.scr(s);
      const fade = Math.min(1, (m.until - now) / 4200);
      const dx = x - pmX;
      const dy = y - pmY;
      const distance = Math.max(1, Math.hypot(dx, dy));
      const px = pmX + (dx / distance) * pmRadius;
      const py = pmY + (dy / distance) * pmRadius;
      const mx = (px + x) / 2 - dy * 0.06;
      const my = (py + y) / 2 + dx * 0.06;
      ctx.strokeStyle = `rgba(${SIGNAL_RGB},${0.3 * fade})`;
      ctx.lineWidth = 0.9;
      ctx.beginPath();
      ctx.moveTo(px, py);
      ctx.quadraticCurveTo(mx, my, x, y);
      ctx.stroke();
      if (!this.REDUCED) {
        const p = ((now - (m.until - 4200)) % 800) / 800;
        const q = 1 - p;
        const bx = q * q * px + 2 * q * p * mx + p * p * x;
        const by = q * q * py + 2 * q * p * my + p * p * y;
        ctx.globalCompositeOperation = "lighter";
        this.glow(bx, by, 4.5, `rgba(${SIGNAL_HOT_RGB},${0.7 * fade})`);
        ctx.globalCompositeOperation = "source-over";
      }
    }
    if (chId === "writing") {
      const pulse = this.REDUCED ? 0 : 2 + Math.sin(now / 520) * 1.5;
      ctx.globalCompositeOperation = "lighter";
      this.glow(pmX, pmY, 48 + pulse * 2, "rgba(130,172,219,0.18)");
      ctx.globalCompositeOperation = "source-over";
      ctx.beginPath();
      ctx.arc(pmX, pmY, pmRadius + pulse, 0, Math.PI * 2);
      ctx.fillStyle = "rgba(16,22,30,0.96)";
      ctx.fill();
      ctx.strokeStyle = "rgba(130,172,219,0.82)";
      ctx.lineWidth = 1.4;
      ctx.stroke();
      ctx.beginPath();
      ctx.arc(pmX, pmY, pmRadius + 8 + pulse * 0.5, 0, Math.PI * 2);
      ctx.strokeStyle = "rgba(130,172,219,0.18)";
      ctx.lineWidth = 1;
      ctx.stroke();
      ctx.font = "600 11px 'Monaspace Neon', 'SF Mono', monospace";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillStyle = "rgba(231,236,241,0.96)";
      ctx.fillText("PM", pmX, pmY + 0.5);
      ctx.textAlign = "start";
      ctx.textBaseline = "alphabetic";
    }
    if (this.W.compare && this.W.compare.until > now) {
      const A = this.byT.get(this.W.compare.a);
      const B = this.byT.get(this.W.compare.b);
      if (A && B) {
        const [x1, y1] = this.scr(A);
        const [x2, y2] = this.scr(B);
        ctx.strokeStyle = "rgba(130,172,219,0.35)";
        ctx.lineWidth = 1;
        ctx.setLineDash([3, 4]);
        ctx.beginPath();
        ctx.moveTo(x1, y1);
        ctx.lineTo(x2, y2);
        ctx.stroke();
        ctx.setLineDash([]);
      }
    }

    // labels: named, lit stars only — identity is data, so labels never lie
    ctx.font = "10px IBM Plex Mono, monospace";
    const placed: Array<{ x0: number; x1: number; y0: number; y1: number }> = [];
    const want: Array<{ x: number; y: number; t: string; pr: number; flaring: boolean; a: number; hue: number }> = [];
    for (const s of this.stars) {
      if (!s.t || s.alpha < 0.3) continue;
      const flaring = s.flare > now;
      const pr = s.ignite
        ? 0
        : flaring
          ? 1
          : s.held
            ? 2
            : s.menu
              ? 3
              : (chId === "market" || chId === "filters") && s.kind === "watch" && (s.score || 0) > 74
                ? 4
                : -1;
      if (pr < 0) continue;
      const [x, y] = this.scr(s);
      if (x < 8 || x > this.vw - 50 || y < 14 || y > this.vh - 8) continue;
      want.push({ x: x + 7, y: y + 3, t: s.t, pr, flaring, a: Math.min(1, s.alpha + 0.2), hue: s.hue });
    }
    want.sort((a, b) => a.pr - b.pr);
    for (const l of want) {
      const box = { x0: l.x - 2, x1: l.x + l.t.length * 6.2 + 2, y0: l.y - 10, y1: l.y + 3 };
      if (placed.some((p) => box.x0 < p.x1 && box.x1 > p.x0 && box.y0 < p.y1 && box.y1 > p.y0)) continue;
      placed.push(box);
      ctx.fillStyle = "rgba(8,10,15,0.72)";
      ctx.fillRect(box.x0, box.y0, box.x1 - box.x0, box.y1 - box.y0);
      ctx.fillStyle = l.flaring ? `rgba(${SIGNAL_HOT_RGB},${l.a})` : `hsla(${l.hue},26%,80%,${l.a})`;
      ctx.fillText(l.t, l.x, l.y);
    }
  }

  /* ---------- DOM wiring ---------- */
  private setChapter(c: Chapter) {
    this.$("obs-ch-n").textContent = c.n;
    this.$("obs-ch-title").textContent = c.title;
    this.setSub(c.sub());
    this.$("obs-elapsed").textContent = "";
  }
  private setSub(s: string) {
    this.$("obs-ch-sub").textContent = s;
  }

  private pauseFollow() {
    if (this.W.follow) {
      this.W.follow = false;
      const live = this.$opt("obs-live");
      if (live) live.hidden = false;
    }
  }

  private showFreeze() {
    const fz = this.$opt("obs-freeze");
    if (fz) fz.hidden = false;
    this.$opt("obs-write")?.classList.add("obs-write-min");
    this.root.classList.add("obs-wmin");
    if (!this.freezeShown) {
      this.freezeShown = true;
      this.setScrub(1);
    }
  }

  private resolve = () => {
    if (this.finished) return;
    this.finished = true;
    this.playing = false;
    this.root.classList.add("obs-done");
    this.root.classList.remove("obs-writing");
    const fz = this.$opt("obs-freeze");
    if (fz) fz.hidden = false;
    this.clearEcho();
    this.camTo(-150, 0, 1.12, 0.33);
    this.chIdx = this.CH.length - 1;
    this.chT = 0;
    const chip = this.$opt("obs-statuschip");
    if (chip) {
      chip.textContent = "DECISIONS IN · RECORDED REPLAY";
      chip.classList.add("done");
    }
    this.opts.onResolve?.();
  };

  skipAll = () => {
    if (this.live) {
      /* Skip is visual-only. It may catch the writing pane up to text already
         received, but it cannot mark the run done or expose a result packet. */
      this.FAST = true;
      this.W.pos = this.STREAM.length;
      this.W.done = this.liveDone;
      if (this.STREAM) this.renderStream();
      const chip = this.$opt("obs-statuschip");
      if (chip) chip.textContent = "ANIMATION SKIPPED · BACKEND STILL RUNNING";
      return;
    }
    this.stillUntil = 0;
    this.beads.length = 0;
    for (const s of this.stars) {
      if (s.t && this.SELL_SET.has(s.t) && s.held) {
        const cfg = this.SELLS.find((x) => x.t === s.t);
        if (cfg && cfg.frac >= 1) {
          s.ta = 0;
          s.alpha = 0;
        } else if (!s.trimmedDone) {
          s.trimmedDone = true;
          s.mass *= 0.72;
        }
      }
      if (s.t && this.BUY_SET.has(s.t)) {
        s.formed = 1;
        s.funded = true;
        s.ta = 1;
        const cfg = this.BUYS.find((x) => x.t === s.t);
        if (cfg) s.mass = 2.2 + Math.sqrt(cfg.shares * cfg.px) / 90;
      }
    }
    this.W.pos = this.STREAM.length;
    this.W.done = true;
    this.renderStream();
    if (!this.L0.size) {
      this.captureFreeze();
      this.applyScrub();
    }
    for (const s of this.stars) {
      if (!s.held && !(s.t && this.BUY_SET.has(s.t))) s.ta = Math.min(s.ta, 0.07);
    }
    this.resolve();
  };

  /* ---------- reduced motion: truthful progressive walkthrough ---------- */
  private composeUpTo(id: string) {
    const order = ["book", "market", "filters", "factors", "gravity", "writing", "decision", "freeze"];
    const upto = order.indexOf(id);
    this.layoutBook();
    this.snap();
    if (upto >= 1) {
      this.layoutMarket();
      this.snap();
    }
    if (upto >= 2) {
      this.FILTER_WAVES.forEach((w) => this.applyWave(w));
      this.snap();
    }
    if (upto >= 3) {
      this.applyLens(Math.min(2, Math.max(0, this.data.lenses.length - 1)));
      this.snap();
    }
    if (upto >= 4) {
      this.layoutGravity();
      this.snap();
    }
    if (upto >= 5) {
      this.layoutWriting();
      this.W.pos = this.STREAM.length;
      this.W.done = true;
      this.renderStream();
      this.root.classList.add("obs-writing");
    }
    if (upto >= 6) {
      for (const s of this.stars) {
        if (s.t && this.BUY_SET.has(s.t)) {
          s.formed = 1;
          s.funded = true;
          s.ta = 1;
          const cfg = this.BUYS.find((x) => x.t === s.t);
          if (cfg) s.mass = 2.2 + Math.sqrt(cfg.shares * cfg.px) / 90;
        }
        if (s.t && this.SELL_SET.has(s.t) && s.held) {
          const c = this.SELLS.find((x) => x.t === s.t);
          if (c && c.frac >= 1) s.ta = 0;
        }
      }
      this.snap();
    }
    if (upto >= 7) {
      this.captureFreeze();
      this.layoutFreeze();
      this.applyScrub();
      this.snap();
      this.showFreeze();
    }
    this.chIdx = order.indexOf(id);
    this.chT = 0;
    if (this.CH[this.chIdx]) this.setChapter(this.CH[this.chIdx]);
    this.snapCam();
  }
  private snap() {
    for (const s of this.stars) {
      if (s.kind === "hold" && !s.leaving) {
        s.tx = Math.cos(s.orbitA ?? 0) * (s.orbitR ?? 60);
        s.ty = Math.sin(s.orbitA ?? 0) * (s.orbitR ?? 60);
      }
      s.x = s.tx;
      s.y = s.ty;
      s.alpha = s.ta;
    }
  }
  private snapCam() {
    this.cam.x = this.cam.tx;
    this.cam.y = this.cam.ty;
    this.cam.z = this.cam.tz;
    this.cam.cx = this.cam.cxT ?? 0.5;
  }

  /* ---------- helpers ---------- */
  private later(fn: () => void, ms = 0) {
    const id = window.setTimeout(() => {
      if (!this.dead) fn();
    }, ms);
    this.timeouts.push(id);
  }
  private listen(target: EventTarget, ev: string, fn: EventListener, opts?: AddEventListenerOptions) {
    target.addEventListener(ev, fn, opts);
    this.listeners.push([target, ev, fn]);
  }

  /* ---------- boot ---------- */
  start(phase: string | null, live = false) {
    this.live = live;
    this.resize();
    this.listen(window, "resize", this.resize as EventListener);

    const wbody = this.$opt("obs-wbody");
    if (wbody) {
      this.listen(wbody, "wheel", ((e: WheelEvent) => {
        if (e.deltaY < 0) this.pauseFollow();
      }) as EventListener, { passive: true });
      this.listen(wbody, "keydown", ((e: KeyboardEvent) => {
        if (["ArrowUp", "PageUp", "Home"].includes(e.key)) this.pauseFollow();
      }) as EventListener);
      this.listen(wbody, "scroll", (() => {
        if (!this.W.follow && wbody.scrollHeight - wbody.clientHeight - wbody.scrollTop < 4) {
          this.W.follow = true;
          const liveBtn = this.$opt("obs-live");
          if (liveBtn) liveBtn.hidden = true;
        }
      }) as EventListener);
    }
    const liveBtn = this.$opt("obs-live");
    if (liveBtn)
      this.listen(liveBtn, "click", (() => {
        this.W.follow = true;
        liveBtn.hidden = true;
        this.renderStream();
      }) as EventListener);

    const inp = this.$opt("obs-scrub") as HTMLInputElement | null;
    if (inp) {
      this.listen(inp, "input", ((e: Event) => {
        this.setScrub(Number((e.target as HTMLInputElement).value) / 100);
      }) as EventListener);
      let dragging = false;
      const fromEvent = (e: PointerEvent) => {
        const r = inp.getBoundingClientRect();
        const pad = 8;
        this.setScrub((e.clientX - r.left - pad) / Math.max(1, r.width - pad * 2));
      };
      this.listen(inp, "pointerdown", ((e: PointerEvent) => {
        dragging = true;
        inp.setPointerCapture(e.pointerId);
        fromEvent(e);
        e.preventDefault();
        inp.focus();
      }) as EventListener);
      this.listen(inp, "pointermove", ((e: PointerEvent) => {
        if (dragging) fromEvent(e);
      }) as EventListener);
      this.listen(inp, "pointerup", ((e: PointerEvent) => {
        dragging = false;
        try {
          inp.releasePointerCapture(e.pointerId);
        } catch (err) {
          void err;
        }
      }) as EventListener);
      this.listen(inp, "pointercancel", (() => {
        dragging = false;
      }) as EventListener);
      this.listen(inp, "keydown", ((e: KeyboardEvent) => {
        const step = 0.05;
        if (e.key === "ArrowLeft" || e.key === "ArrowDown") {
          this.setScrub(this.scrub - step);
          e.preventDefault();
        } else if (e.key === "ArrowRight" || e.key === "ArrowUp") {
          this.setScrub(this.scrub + step);
          e.preventDefault();
        } else if (e.key === "Home") {
          this.setScrub(0);
          e.preventDefault();
        } else if (e.key === "End") {
          this.setScrub(1);
          e.preventDefault();
        }
      }) as EventListener);
    }
    const resolveBtn = this.$opt("obs-resolve");
    if (resolveBtn) this.listen(resolveBtn, "click", this.resolve as EventListener);
    const skipBtn = this.$opt("obs-skip");
    if (skipBtn) this.listen(skipBtn, "click", this.skipAll as EventListener);
    this.listen(document, "keydown", ((e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      if (target && (target.tagName === "INPUT" || target.tagName === "TEXTAREA")) return;
      if (e.key === "s" || e.key === "S") this.skipAll();
    }) as EventListener);

    // elapsed — honest clock over the recorded deliberation
    const delib = this.opts.deliberationS;
    this.intervals.push(
      window.setInterval(() => {
        if (this.chIdx >= 0 && this.CH[this.chIdx] && this.CH[this.chIdx].id === "writing") {
          const el = this.$opt("obs-elapsed");
          if (!el) return;
          if (this.live) {
            el.textContent = this.opts.typicalBand ? `typical ${this.opts.typicalBand}` : "";
            return;
          }
          if (delib && this.STREAM.length) {
            const p = this.W.pos / this.STREAM.length;
            const s = Math.round(p * delib);
            const total = `${Math.floor(delib / 60)}:${String(Math.round(delib % 60)).padStart(2, "0")}`;
            el.textContent =
              `recorded deliberation ${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")} of ${total}` +
              (this.opts.typicalBand ? ` · typical ${this.opts.typicalBand}` : "");
          }
        }
      }, 500),
    );

    if (live) {
      this.playing = false;
      this.chIdx = this.CH.findIndex((chapter) => chapter.id === "book");
      this.layoutBook();
      this.snap();
      this.snapCam();
      this.$("obs-ch-n").textContent = "LIVE";
      this.$("obs-ch-title").textContent = "ANALYSIS STARTED";
      this.setSub("Waiting for the backend's next progress event.");
      this.root.classList.remove("obs-writing", "obs-wmin", "obs-done");
    } else if (this.REDUCED && !phase) {
      this.playing = false;
      this.composeUpTo("book");
      const next = this.$opt("obs-next");
      if (next) {
        next.hidden = false;
        const order = ["book", "market", "filters", "factors", "gravity", "writing", "decision", "freeze"];
        let i = 0;
        this.listen(next, "click", (() => {
          i = Math.min(order.length - 1, i + 1);
          this.composeUpTo(order[i]);
          if (order[i] === "freeze") next.hidden = true;
        }) as EventListener);
      }
    } else if (phase === "running") {
      this.playing = false;
      this.composeUpTo("writing");
      this.W.pos = Math.floor(this.STREAM.length * 0.42);
      this.W.done = false;
      this.renderStream();
      const first = this.data.sells[0]?.t ?? this.data.holdings[0]?.t;
      if (first) {
        const s = this.byT.get(first);
        if (s) {
          s.flare = performance.now() + 60000;
          this.W.active = [{ t: first, until: performance.now() + 60000, y: null }];
        }
      }
      this.setSub(this.CH[5].sub());
    } else if (phase === "debrief") {
      this.playing = false;
      this.composeUpTo("freeze");
      this.resolve();
    } else if (phase && phase !== "full") {
      this.playing = false;
      this.composeUpTo(phase);
    } else {
      this.nextChapter(performance.now());
    }

    requestAnimationFrame(this.tick);
    /* throttle watchdog: rAF stops when occluded — keep STATE advancing so a
       return shows honest progress, never a frozen lie */
    this.intervals.push(
      window.setInterval(() => {
        if (this.dead) return;
        const now = performance.now();
        if (now - this.lastNow > 400) this.tick(now);
      }, 320),
    );
  }

  destroy() {
    this.dead = true;
    for (const id of this.intervals) window.clearInterval(id);
    for (const id of this.timeouts) window.clearTimeout(id);
    for (const [t, ev, fn] of this.listeners) t.removeEventListener(ev, fn);
    this.root.classList.remove("obs-writing", "obs-wmin", "obs-done");
  }
}
