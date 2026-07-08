/**
 * ObservatoryCanvas — the sky behind the Analysis Theater.
 *
 * A polar score-space rendered from ONLY real pipeline state (the theater's
 * law: nothing shown during a wait may be fiction):
 *
 *   · every star IS a named ticker from this run's actual cast
 *   · angle   = its alphabetical position (the true scan order) — the rim
 *     letter markers sit at the real angle where each letter's tickers begin
 *   · radius  = its real composite score — conviction falls toward the core;
 *     the graduated rings mark score 90 / 70 / 50
 *   · the radar arm's angle = the live scored-X-of-Y counter (scoring IS
 *     alphabetical, so the sweep is literally where the scorer is right now)
 *   · culled stars are the actual pre-filter casualties (survivor list)
 *   · sector hue comes from real sector metadata (neutral when unknown)
 *   · the holdings orbit is the ring of tickers you actually own
 *   · ghost rings on the rim are last run's candidates that fell out
 *   · gold flares + energy pulses are tickers the PM's live reasoning
 *     stream just named
 *   · comets falling into the core are the PM's actual buy/sell decisions
 *
 * Everything else — glow, twinkle, nebula, shockwaves — is light, not data.
 * All mutable animation state lives in a ref-held sim (React Compiler rules:
 * no ref access during render). Draw loop is rAF; reduced motion renders a
 * static frame per poll.
 */
import { useEffect, useRef } from "react";
import type { AnalyzeProgressDoc, AnalyzeStage } from "../lib/api";
import { play } from "../lib/sounds";

// ── sector palette (hue per real sector; unknown = desaturated violet) ────────
const SECTOR_HUE: Record<string, number> = {
  technology: 215,
  "information technology": 215,
  healthcare: 158,
  "health care": 158,
  "financial services": 45,
  financials: 45,
  energy: 25,
  industrials: 275,
  "consumer cyclical": 335,
  "consumer discretionary": 335,
  "consumer defensive": 90,
  "consumer staples": 90,
  "basic materials": 0,
  materials: 0,
  utilities: 185,
  "real estate": 310,
  "communication services": 250,
};
function sectorHue(sector: string): { h: number; known: boolean } {
  const hue = SECTOR_HUE[sector.trim().toLowerCase()];
  return hue !== undefined ? { h: hue, known: true } : { h: 248, known: false };
}

function hashN(s: string): number {
  let h = 0;
  for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) | 0;
  return Math.abs(h);
}
// Deterministic tiny jitter so the field reads organic while every ticker
// keeps a permanent home (same sky every run).
function hashJitter(ticker: string): number {
  return ((hashN(ticker) % 1000) / 1000 - 0.5) * 0.03;
}

interface Star {
  ticker: string;
  angle: number;
  r: number; // animated, normalized 0..~1.1 (1 = rim)
  targetR: number;
  alpha: number;
  targetAlpha: number;
  hue: number;
  hueKnown: boolean;
  score: number | null;
  candidate: boolean;
  culled: boolean;
  scoredPulse: number; // ms timestamp of scoring pulse start (0 = none)
  flareUntil: number;
  decision: "buy" | "sell" | null;
  burstDone: boolean; // core-arrival shockwave fired (one-shot)
  returned: boolean; // was a candidate last run too
  held: boolean;
  phase: number; // twinkle phase, hash-seeded
  px: number; // previous frame position (comet trails)
  py: number;
}

interface Ripple {
  x: number;
  y: number;
  start: number;
  hue: number;
  max: number;
}

interface Sim {
  runStamp: string | null;
  stars: Map<string, Star>;
  order: string[]; // cast in alphabetical order (angle source)
  held: string[];
  ghosts: string[]; // last run's candidates NOT in this cast
  survivors: string[] | null;
  scoredCount: number;
  scoredTotal: number | null;
  sweeping: boolean;
  deliberating: boolean;
  thinkingSeen: number;
  mentions: { ticker: string; until: number; start: number }[];
  ripples: Ripple[];
  stagesSeen: number;
  lastGeiger: number;
  lastFlareSound: number;
  outputCharsPrev: number;
  outputPulse: number; // decays; drives core flicker while the PM writes
  scoreLo: number | null; // observed score domain — radius stretches across it
  scoreHi: number | null;
  cxCur: number | null; // smoothed field center (recenters when the rail hides)
}

function freshSim(): Sim {
  return {
    runStamp: null,
    stars: new Map(),
    order: [],
    held: [],
    ghosts: [],
    survivors: null,
    scoredCount: 0,
    scoredTotal: null,
    sweeping: false,
    deliberating: false,
    thinkingSeen: 0,
    mentions: [],
    ripples: [],
    stagesSeen: 0,
    lastGeiger: 0,
    lastFlareSound: 0,
    outputCharsPrev: 0,
    outputPulse: 0,
    scoreLo: null,
    scoreHi: null,
    cxCur: null,
  };
}

function strArr(v: unknown): string[] {
  return Array.isArray(v) ? v.filter((x): x is string => typeof x === "string" && !!x) : [];
}

// score → normalized radius, stretched across the OBSERVED score domain of
// this run (raw scores cluster in a ~20-pt band, which read as a thick donut
// when mapped over a fixed 0–95 scale). The domain expands as scores land;
// the graduated rings are drawn through the same mapping so they remain
// literal score lines. Holdings orbit sits at 0.30, inside the whole field.
const HOLDINGS_R = 0.3;
const R_OUT = 0.92; // lowest score in domain
const R_IN = 0.42; // highest score in domain
const MIN_SPAN = 14; // never stretch a spread tighter than this (pts)
function observeScore(sim: Sim, s: number): boolean {
  let changed = false;
  if (sim.scoreLo === null || s < sim.scoreLo) {
    sim.scoreLo = s;
    changed = true;
  }
  if (sim.scoreHi === null || s > sim.scoreHi) {
    sim.scoreHi = s;
    changed = true;
  }
  return changed;
}
function scoreRadius(sim: Sim, s: number): number {
  const loRaw = sim.scoreLo ?? 0;
  const hiRaw = sim.scoreHi ?? 95;
  const mid = (loRaw + hiRaw) / 2;
  const span = Math.max(hiRaw - loRaw, MIN_SPAN) + 4; // +4: breathing room at both edges
  const lo = mid - span / 2;
  const n = Math.max(0, Math.min(1, (s - lo) / span));
  return R_OUT - n * (R_OUT - R_IN);
}
/** Re-aim every scored star after the domain stretches. */
function retargetScored(sim: Sim): void {
  for (const star of sim.stars.values()) {
    if (star.score !== null && !star.decision && !star.held && !star.culled) {
      star.targetR = scoreRadius(sim, star.score);
    }
  }
}

function ensureStar(sim: Sim, ticker: string): Star {
  let star = sim.stars.get(ticker);
  if (!star) {
    star = {
      ticker,
      angle: 0,
      r: 1.04, // arrive from just beyond the rim
      targetR: 0.97,
      alpha: 0,
      targetAlpha: 0.3,
      hue: 248,
      hueKnown: false,
      score: null,
      candidate: false,
      culled: false,
      scoredPulse: 0,
      flareUntil: 0,
      decision: null,
      burstDone: false,
      returned: false,
      held: false,
      phase: (hashN(ticker) % 628) / 100,
      px: 0,
      py: 0,
    };
    sim.stars.set(ticker, star);
  }
  return star;
}

/** Fold the latest progress doc into the sim. Pure data → animation targets. */
function applyDoc(sim: Sim, doc: AnalyzeProgressDoc, now: number): void {
  const stages: AnalyzeStage[] = doc.stages ?? [];
  const byName = new Map(stages.map((s) => [s.name, s]));

  // 1) Cast: scan universe when a scan ran, else the scored watchlist cast.
  const universe = strArr(byName.get("scan_universe")?.payload?.symbols);
  const cast = byName.get("scored")?.payload?.cast as
    | { t?: string; s?: number; sec?: string }[]
    | undefined;
  let base = universe;
  if (base.length === 0 && Array.isArray(cast)) {
    base = cast.map((c) => c.t ?? "").filter(Boolean);
  }
  if (base.length > 0 && base.length !== sim.order.length) {
    sim.order = [...base].sort();
    sim.order.forEach((t, i) => {
      const star = ensureStar(sim, t);
      star.angle = -Math.PI / 2 + (2 * Math.PI * i) / sim.order.length + hashJitter(t);
      if (star.alpha === 0) star.targetAlpha = 0.35;
    });
  }

  // 2) Pre-filter cull — the named casualties drift out and dim.
  const survivorSyms = strArr(byName.get("scan_prefiltered")?.payload?.survivor_symbols);
  if (survivorSyms.length > 0 && sim.survivors === null) {
    sim.survivors = [...survivorSyms].sort();
    const keep = new Set(sim.survivors);
    for (const star of sim.stars.values()) {
      if (!keep.has(star.ticker) && sim.order.includes(star.ticker)) {
        star.culled = true;
        star.targetR = 1.08;
        star.targetAlpha = 0.05;
      }
    }
  }

  // 3) Live sweep: counter drives the radar arm; scoring is alphabetical over
  // the survivor list, so "first N are scored" is literally true.
  const scoring = doc.counters?.scoring;
  const scanScored = byName.get("scan_scored");
  sim.sweeping = !!scoring && !scanScored && doc.status === "running";
  if (scoring) {
    const prev = sim.scoredCount;
    sim.scoredCount = scoring.current;
    sim.scoredTotal = scoring.total;
    const list = sim.survivors ?? sim.order;
    for (let i = prev; i < Math.min(scoring.current, list.length); i++) {
      const star = sim.stars.get(list[i]);
      if (star && !star.culled) {
        star.scoredPulse = now;
        star.targetAlpha = 0.55;
      }
    }
    if (scoring.current > prev && now - sim.lastGeiger > 130) {
      sim.lastGeiger = now;
      play("geiger");
    }
  }

  // 4) Real radii + ignitions once scores exist (scan path, then refined by
  // the watchlist cast on both paths).
  const scores = scanScored?.payload?.scores as [string, number][] | undefined;
  let domainChanged = false;
  if (Array.isArray(scores)) {
    for (const row of scores) {
      if (!Array.isArray(row)) continue;
      const [t, s] = row;
      const star = sim.stars.get(t as string);
      if (star && typeof s === "number" && star.score === null) {
        star.score = s;
        domainChanged = observeScore(sim, s) || domainChanged;
        star.targetR = scoreRadius(sim, s);
        star.targetAlpha = 0.5;
      }
    }
  }
  const igniteSets = [
    scanScored?.payload?.candidate_symbols as { t?: string; s?: number; sec?: string }[] | undefined,
    cast,
  ];
  let newlyIgnited = 0;
  for (const set of igniteSets) {
    if (!Array.isArray(set)) continue;
    for (const c of set) {
      if (!c?.t) continue;
      const star = ensureStar(sim, c.t);
      if (star.angle === 0 && !sim.order.includes(c.t)) {
        // cast member that wasn't in the base sky (fresh-run path)
        sim.order.push(c.t);
        sim.order.sort();
        sim.order.forEach((t, i) => {
          const st = sim.stars.get(t);
          if (st) st.angle = -Math.PI / 2 + (2 * Math.PI * i) / sim.order.length + hashJitter(t);
        });
      }
      if (typeof c.s === "number") {
        star.score = c.s;
        domainChanged = observeScore(sim, c.s) || domainChanged;
        star.targetR = scoreRadius(sim, c.s);
      }
      if (c.sec) {
        const { h, known } = sectorHue(c.sec);
        star.hue = h;
        star.hueKnown = known;
      }
      if (!star.candidate) {
        star.candidate = true;
        star.targetAlpha = 1;
        star.flareUntil = Math.max(star.flareUntil, now + 1200);
        newlyIgnited++;
        if (star.px || star.py) {
          sim.ripples.push({ x: star.px, y: star.py, start: now, hue: star.hue, max: 26 });
        }
      }
    }
  }
  if (newlyIgnited > 0 && now - sim.lastFlareSound > 350) {
    sim.lastFlareSound = now;
    play("flare");
  }
  if (domainChanged) retargetScored(sim);

  // 5) Holdings orbit — the tickers you actually own.
  const held = strArr(byName.get("books_loaded")?.payload?.held);
  if (held.length > 0 && sim.held.length === 0) {
    sim.held = [...held].sort();
    sim.held.forEach((t, i) => {
      const star = ensureStar(sim, t);
      star.held = true;
      star.angle = -Math.PI / 2 + (2 * Math.PI * i) / sim.held.length + hashJitter(t);
      star.targetR = HOLDINGS_R;
      star.targetAlpha = 0.95;
    });
  }

  // 6) Ghosts — last run's candidates. Returned ones get a persistence ring;
  // fallen ones haunt the rim.
  const prevCandidates = strArr(doc.previous?.candidates);
  if (prevCandidates.length > 0 && sim.ghosts.length === 0 && sim.order.length > 0) {
    const inCast = new Set(sim.order.concat(sim.held));
    sim.ghosts = prevCandidates.filter((t) => !inCast.has(t)).sort();
    for (const t of prevCandidates) {
      const star = sim.stars.get(t);
      if (star) star.returned = true;
    }
  }

  // 7) PM mentions — only scan the newly streamed thinking text.
  sim.deliberating = byName.has("pm_reading") && !byName.has("pm_decided") && doc.status === "running";
  const thinking = doc.thinking ?? "";
  if (thinking.length > sim.thinkingSeen) {
    const fresh = thinking.slice(Math.max(0, sim.thinkingSeen - 6)); // overlap: token may straddle
    sim.thinkingSeen = thinking.length;
    const tokens = fresh.match(/\b[A-Z]{2,5}\b/g) ?? [];
    for (const tok of tokens) {
      const star = sim.stars.get(tok);
      if (star && !star.culled) {
        star.flareUntil = now + 4200;
        sim.mentions = sim.mentions.filter((m) => m.ticker !== tok);
        sim.mentions.push({ ticker: tok, until: now + 4200, start: now });
        if (now - sim.lastFlareSound > 600) {
          sim.lastFlareSound = now;
          play("flare");
        }
      }
    }
    if (sim.mentions.length > 6) sim.mentions = sim.mentions.slice(-6);
  }

  // 8) Decisions — the PM's actual picks fall into the core.
  const decided = byName.get("pm_decided");
  if (decided) {
    for (const t of strArr(decided.payload?.buy_tickers)) {
      const star = sim.stars.get(t) ?? ensureStar(sim, t);
      if (star.decision === null) {
        star.decision = "buy";
        star.targetR = 0.05;
        star.targetAlpha = 1;
      }
    }
    for (const t of strArr(decided.payload?.sell_tickers)) {
      const star = sim.stars.get(t);
      if (star && star.decision === null) {
        star.decision = "sell";
        star.targetR = 0.05;
        star.targetAlpha = 1;
      }
    }
  }

  // 9) Core flicker tracks real writing activity.
  const oc = doc.output_chars ?? 0;
  if (oc > sim.outputCharsPrev) {
    sim.outputPulse = 1;
    sim.outputCharsPrev = oc;
  }
}

// ── background (pre-composed once per resize: nebula + vignette) ─────────────

function buildBackground(w: number, h: number): HTMLCanvasElement {
  const bg = document.createElement("canvas");
  bg.width = Math.max(1, w);
  bg.height = Math.max(1, h);
  const b = bg.getContext("2d");
  if (!b) return bg;
  b.fillStyle = "#06060c";
  b.fillRect(0, 0, w, h);
  // Nebula: seeded faint violet/indigo blobs — atmosphere, not data.
  let seed = 987654321;
  const rand = () => {
    seed = (seed * 1103515245 + 12345) & 0x7fffffff;
    return seed / 0x7fffffff;
  };
  for (let i = 0; i < 26; i++) {
    const x = rand() * w;
    const y = rand() * h;
    const r = (0.08 + rand() * 0.22) * Math.max(w, h);
    const hue = 235 + rand() * 60;
    const g = b.createRadialGradient(x, y, 0, x, y, r);
    g.addColorStop(0, `hsla(${hue},60%,${8 + rand() * 8}%,${0.05 + rand() * 0.05})`);
    g.addColorStop(1, "hsla(250,60%,6%,0)");
    b.fillStyle = g;
    b.beginPath();
    b.arc(x, y, r, 0, 2 * Math.PI);
    b.fill();
  }
  // Dust: pinprick static stars.
  for (let i = 0; i < 140; i++) {
    b.fillStyle = `rgba(190,190,230,${0.02 + rand() * 0.05})`;
    b.fillRect(rand() * w, rand() * h, 1, 1);
  }
  // Vignette.
  const v = b.createRadialGradient(w / 2, h / 2, Math.min(w, h) * 0.35, w / 2, h / 2, Math.max(w, h) * 0.72);
  v.addColorStop(0, "rgba(0,0,0,0)");
  v.addColorStop(1, "rgba(0,0,5,0.55)");
  b.fillStyle = v;
  b.fillRect(0, 0, w, h);
  return bg;
}

// ── drawing ───────────────────────────────────────────────────────────────────

function glow(ctx: CanvasRenderingContext2D, x: number, y: number, r: number, color: string) {
  const g = ctx.createRadialGradient(x, y, 0, x, y, r);
  g.addColorStop(0, color);
  g.addColorStop(1, "rgba(0,0,0,0)");
  ctx.fillStyle = g;
  ctx.beginPath();
  ctx.arc(x, y, r, 0, 2 * Math.PI);
  ctx.fill();
}

function sparkle(ctx: CanvasRenderingContext2D, x: number, y: number, len: number, color: string) {
  ctx.strokeStyle = color;
  ctx.lineWidth = 0.8;
  ctx.beginPath();
  ctx.moveTo(x - len, y);
  ctx.lineTo(x + len, y);
  ctx.moveTo(x, y - len);
  ctx.lineTo(x, y + len);
  ctx.stroke();
}

function draw(
  ctx: CanvasRenderingContext2D,
  sim: Sim,
  bg: HTMLCanvasElement | null,
  w: number,
  h: number,
  now: number,
  reducedMotion: boolean,
  insetLeft: number,
  insetRight: number,
): void {
  // The field centers itself in the space the UI rails leave free, and eases
  // there when the rails appear/disappear (a hard recenter snaps every star).
  const il = Math.min(insetLeft, w * 0.2);
  const ir = Math.min(insetRight, w * 0.45);
  const cxTarget = il + (w - il - ir) / 2;
  sim.cxCur =
    sim.cxCur === null ? cxTarget : sim.cxCur + (cxTarget - sim.cxCur) * (reducedMotion ? 1 : 0.08);
  const cx = sim.cxCur;
  const cy = h / 2;
  const R = Math.min(w - il - ir, h) * 0.46;
  const t = now / 1000;

  // Trails: repaint the pre-composed background at partial alpha so motion
  // fades into nebula rather than flat black. Full repaint when reduced.
  if (bg) {
    ctx.globalAlpha = reducedMotion ? 1 : 0.42;
    ctx.drawImage(bg, 0, 0, w, h);
    ctx.globalAlpha = 1;
  } else {
    ctx.fillStyle = "rgb(6,6,12)";
    ctx.fillRect(0, 0, w, h);
  }

  // ── the instrument: graduated score rings + rim alphabet ──────────────────
  // Rings pass through the same dynamic score→radius mapping as the stars, so
  // they stay literal score lines even as the field stretches. Only rings that
  // land inside the visible band are drawn (usually 3–5, every 5 pts).
  ctx.font = "9px ui-monospace, monospace";
  for (let s = 20; s <= 95; s += 5) {
    const rn = scoreRadius(sim, s);
    if (rn < HOLDINGS_R + 0.09 || rn > R_OUT - 0.015) continue;
    const rr = rn * R;
    const major = s % 10 === 0;
    ctx.beginPath();
    ctx.arc(cx, cy, rr, 0, 2 * Math.PI);
    ctx.strokeStyle = major ? "rgba(150,140,220,0.08)" : "rgba(150,140,220,0.04)";
    ctx.lineWidth = 1;
    ctx.stroke();
    if (major) {
      ctx.fillStyle = "rgba(150,140,220,0.24)";
      ctx.fillText(String(s), cx + rr * 0.7071 + 4, cy - rr * 0.7071 - 4);
    }
  }
  if (sim.held.length > 0) {
    ctx.beginPath();
    ctx.arc(cx, cy, HOLDINGS_R * R, 0, 2 * Math.PI);
    ctx.setLineDash([2, 5]);
    ctx.strokeStyle = "rgba(200,195,240,0.13)";
    ctx.lineWidth = 1;
    ctx.stroke();
    ctx.setLineDash([]);
  }
  // Rim letters at the REAL angle where each letter's tickers begin.
  if (sim.order.length > 12) {
    ctx.fillStyle = "rgba(160,150,220,0.28)";
    let lastLetter = "";
    for (let i = 0; i < sim.order.length; i++) {
      const L = sim.order[i][0];
      if (L !== lastLetter) {
        lastLetter = L;
        const a = -Math.PI / 2 + (2 * Math.PI * i) / sim.order.length;
        ctx.fillText(L, cx + Math.cos(a) * R * 1.045 - 3, cy + Math.sin(a) * R * 1.045 + 3);
      }
    }
  }

  // ── the core: the PM ───────────────────────────────────────────────────────
  sim.outputPulse *= 0.985;
  const breath = reducedMotion ? 0 : Math.sin(t * (0.5 + sim.outputPulse * 2.2) * 2 * Math.PI) * 2.5;
  const flick = sim.outputPulse > 0.05 && !reducedMotion ? Math.sin(t * 21) * sim.outputPulse * 2 : 0;
  const coreR = 12 + breath + flick + sim.outputPulse * 5;
  ctx.globalCompositeOperation = "lighter";
  glow(ctx, cx, cy, coreR * 5.2, "rgba(96,72,220,0.20)");
  glow(ctx, cx, cy, coreR * 2.6, "rgba(140,110,255,0.34)");
  glow(ctx, cx, cy, coreR, "rgba(238,232,255,0.95)");
  // Accretion rings: two counter-rotating ellipses.
  if (!reducedMotion) {
    for (const [rad, speed, alpha] of [
      [coreR * 2.2, 0.35, 0.30],
      [coreR * 3.1, -0.22, 0.20],
    ] as const) {
      ctx.save();
      ctx.translate(cx, cy);
      ctx.rotate(t * speed);
      ctx.scale(1, 0.32);
      ctx.beginPath();
      ctx.arc(0, 0, rad, 0, 2 * Math.PI);
      ctx.strokeStyle = `rgba(160,130,255,${alpha})`;
      ctx.lineWidth = 1;
      ctx.stroke();
      ctx.restore();
    }
  }
  // Thought-sparks while the PM is actually deliberating.
  if (sim.deliberating && !reducedMotion) {
    for (let i = 0; i < 5; i++) {
      const a = t * (0.9 + i * 0.13) + (i * Math.PI * 2) / 5;
      const rr = coreR * (2.0 + Math.sin(t * 1.7 + i) * 0.5);
      glow(ctx, cx + Math.cos(a) * rr, cy + Math.sin(a) * rr * 0.5, 3.5, "rgba(200,180,255,0.7)");
    }
  }
  ctx.globalCompositeOperation = "source-over";

  // ── radar sweep: arm + gradient wedge wake ─────────────────────────────────
  if (sim.sweeping && sim.scoredTotal) {
    const a = -Math.PI / 2 + (2 * Math.PI * sim.scoredCount) / sim.scoredTotal;
    ctx.globalCompositeOperation = "lighter";
    const WAKE = 0.55; // radians of trailing wake
    const SLICES = 13;
    for (let i = 0; i < SLICES; i++) {
      const a0 = a - (WAKE * (i + 1)) / SLICES;
      const a1 = a - (WAKE * i) / SLICES;
      ctx.beginPath();
      ctx.moveTo(cx, cy);
      ctx.arc(cx, cy, R, a0, a1);
      ctx.closePath();
      ctx.fillStyle = `rgba(124,92,252,${0.085 * (1 - i / SLICES)})`;
      ctx.fill();
    }
    ctx.strokeStyle = "rgba(190,170,255,0.85)";
    ctx.lineWidth = 1.4;
    ctx.beginPath();
    ctx.moveTo(cx, cy);
    ctx.lineTo(cx + Math.cos(a) * R, cy + Math.sin(a) * R);
    ctx.stroke();
    glow(ctx, cx + Math.cos(a) * R, cy + Math.sin(a) * R, 8, "rgba(200,180,255,0.8)");
    ctx.globalCompositeOperation = "source-over";
  }

  // ── ghost rings on the rim — last run's fallen candidates ─────────────────
  const ghostN = sim.ghosts.length;
  for (let i = 0; i < ghostN; i++) {
    const a = -Math.PI / 2 + (2 * Math.PI * i) / ghostN + hashJitter(sim.ghosts[i]);
    ctx.beginPath();
    ctx.arc(cx + Math.cos(a) * R * 0.99, cy + Math.sin(a) * R * 0.99, 2.6, 0, 2 * Math.PI);
    ctx.strokeStyle = "rgba(150,140,190,0.22)";
    ctx.lineWidth = 1;
    ctx.stroke();
  }

  // ── mention hairlines: curved, with an energy pulse traveling outward ─────
  sim.mentions = sim.mentions.filter((m) => m.until > now);
  for (const m of sim.mentions) {
    const star = sim.stars.get(m.ticker);
    if (!star) continue;
    const sx = cx + Math.cos(star.angle) * star.r * R;
    const sy = cy + Math.sin(star.angle) * star.r * R;
    const fade = Math.min(1, (m.until - now) / 4200);
    // control point: perpendicular offset for a gentle arc
    const mx = (cx + sx) / 2 - (sy - cy) * 0.12;
    const my = (cy + sy) / 2 + (sx - cx) * 0.12;
    ctx.strokeStyle = `rgba(255,200,90,${0.32 * fade})`;
    ctx.lineWidth = 0.8;
    ctx.beginPath();
    ctx.moveTo(cx, cy);
    ctx.quadraticCurveTo(mx, my, sx, sy);
    ctx.stroke();
    if (!reducedMotion) {
      // energy pulse: a bright bead moving core → star over 700ms, repeating
      const p = ((now - m.start) % 700) / 700;
      const bx = (1 - p) * (1 - p) * cx + 2 * (1 - p) * p * mx + p * p * sx;
      const by = (1 - p) * (1 - p) * cy + 2 * (1 - p) * p * my + p * p * sy;
      ctx.globalCompositeOperation = "lighter";
      glow(ctx, bx, by, 5, `rgba(255,214,120,${0.75 * fade})`);
      ctx.globalCompositeOperation = "source-over";
    }
  }

  // ── shockwave ripples (candidate ignitions, decision bursts) ──────────────
  sim.ripples = sim.ripples.filter((rp) => now - rp.start < 900);
  for (const rp of sim.ripples) {
    const p = (now - rp.start) / 900;
    ctx.beginPath();
    ctx.arc(rp.x, rp.y, 3 + p * rp.max, 0, 2 * Math.PI);
    ctx.strokeStyle = `hsla(${rp.hue},80%,70%,${0.5 * (1 - p)})`;
    ctx.lineWidth = 1.2 * (1 - p) + 0.3;
    ctx.stroke();
  }

  // ── stars ──────────────────────────────────────────────────────────────────
  // Labels are collected and drawn AFTER the pass so higher-priority labels
  // win and colliding ones are skipped (alphabetical adjacency = spatial
  // adjacency here — naive labels stack).
  const labels: { x: number; y: number; text: string; color: string; priority: number }[] = [];
  const lerp = reducedMotion ? 1 : 0.07;
  for (const star of sim.stars.values()) {
    star.r += (star.targetR - star.r) * lerp;
    star.alpha += (star.targetAlpha - star.alpha) * lerp;
    if (star.alpha < 0.015) continue;
    const x = cx + Math.cos(star.angle) * star.r * R;
    const y = cy + Math.sin(star.angle) * star.r * R;

    const flaring = star.flareUntil > now;
    const pulseAge = star.scoredPulse ? now - star.scoredPulse : Infinity;
    const pulse = pulseAge < 700 ? (1 - pulseAge / 700) * 2.2 : 0;
    const bright = star.candidate || star.held || star.decision !== null || flaring;

    // Comet trail while a decided star is still traveling to the core.
    if (star.decision && !reducedMotion && (star.px || star.py) && Math.abs(star.r - star.targetR) > 0.01) {
      ctx.strokeStyle = star.decision === "buy" ? "rgba(60,220,140,0.55)" : "rgba(255,90,90,0.55)";
      ctx.lineWidth = 2;
      ctx.beginPath();
      ctx.moveTo(star.px, star.py);
      ctx.lineTo(x, y);
      ctx.stroke();
      if (Math.abs(star.r - star.targetR) < 0.03 && !star.burstDone) {
        star.burstDone = true;
        sim.ripples.push({ x: cx, y: cy, start: now, hue: star.decision === "buy" ? 145 : 5, max: 46 });
      }
    }
    star.px = x;
    star.py = y;

    const sat = bright ? (star.hueKnown ? 74 : 32) : star.hueKnown ? 48 : 14;
    const lit = star.decision === "sell" ? 62 : star.candidate ? 68 : 76;
    const hue = star.decision === "buy" ? 145 : star.decision === "sell" ? 5 : flaring ? 42 : star.hue;

    // Twinkle: subtle per-star shimmer for the quiet field.
    const twinkle = reducedMotion || bright ? 1 : 0.82 + 0.18 * Math.sin(t * 2.1 + star.phase);
    const a = star.alpha * twinkle;

    let size = star.candidate ? 2.5 : 1.4;
    if (star.held) size = 2.9;
    if (star.decision) size = 3.4;
    size += pulse;
    if (flaring) size += 1.3;

    if (bright) {
      ctx.globalCompositeOperation = "lighter";
      glow(ctx, x, y, size * (flaring ? 7 : 4.5), `hsla(${hue},85%,64%,${0.30 * a})`);
      ctx.globalCompositeOperation = "source-over";
      sparkle(ctx, x, y, size * (flaring ? 3.2 : 2.2), `hsla(${hue},70%,80%,${0.5 * a})`);
    }
    ctx.beginPath();
    ctx.arc(x, y, size, 0, 2 * Math.PI);
    ctx.fillStyle = `hsla(${hue},${sat}%,${lit}%,${a})`;
    ctx.fill();

    // Persistence ring: was a candidate last run AND made it back this run.
    if (star.returned && star.candidate) {
      ctx.beginPath();
      ctx.arc(x, y, size + 3.5, 0, 2 * Math.PI);
      ctx.strokeStyle = `hsla(${hue},60%,72%,${0.42 * a})`;
      ctx.lineWidth = 0.8;
      ctx.stroke();
    }

    const priority =
      star.decision !== null ? 0 : flaring ? 1 : star.held ? 2 : star.candidate && (star.score ?? 0) >= 55 ? 3 : -1;
    if (priority >= 0 && star.alpha > 0.35) {
      labels.push({
        x: x + size + 4,
        y: y + 3,
        text: star.ticker,
        color: flaring
          ? `hsla(42,90%,75%,${Math.min(0.95, a)})`
          : `hsla(${hue},45%,82%,${Math.min(0.9, a)})`,
        priority,
      });
    }
  }

  // Label pass: highest priority first; skip anything that would overlap an
  // already-placed label. Width estimate: 9px mono ≈ 5.6px/char.
  ctx.font = "9px ui-monospace, monospace";
  labels.sort((a, b) => a.priority - b.priority);
  const placed: { x0: number; x1: number; y0: number; y1: number }[] = [];
  for (const l of labels) {
    const box = { x0: l.x - 2, x1: l.x + l.text.length * 5.6 + 2, y0: l.y - 9, y1: l.y + 3 };
    if (placed.some((p) => box.x0 < p.x1 && box.x1 > p.x0 && box.y0 < p.y1 && box.y1 > p.y0)) {
      continue;
    }
    placed.push(box);
    ctx.fillStyle = "rgba(4,4,10,0.65)"; // legibility plate against glow
    ctx.fillRect(box.x0, box.y0, box.x1 - box.x0, box.y1 - box.y0);
    ctx.fillStyle = l.color;
    ctx.fillText(l.text, l.x, l.y);
  }
}

// ── the component ─────────────────────────────────────────────────────────────

export function ObservatoryCanvas({
  doc,
  reducedMotion,
  insetLeft = 0,
  insetRight = 0,
}: {
  doc: AnalyzeProgressDoc | null;
  reducedMotion: boolean;
  /** px reserved by UI rails — the field centers itself in what's left */
  insetLeft?: number;
  insetRight?: number;
}) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const simRef = useRef<Sim>(freshSim());
  const bgRef = useRef<HTMLCanvasElement | null>(null);

  // Fold each polled doc into the sim (new run stamp → fresh sky).
  useEffect(() => {
    if (!doc) return;
    const stamp = doc.started_at ?? null;
    if (simRef.current.runStamp !== stamp) {
      simRef.current = freshSim();
      simRef.current.runStamp = stamp;
    }
    try {
      applyDoc(simRef.current, doc, performance.now());
    } catch {
      /* the sky must never break the theater */
    }
  }, [doc]);

  // Draw loop — rAF normally, one frame per doc when reduced motion.
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const resize = () => {
      const dpr = window.devicePixelRatio || 1;
      canvas.width = canvas.clientWidth * dpr;
      canvas.height = canvas.clientHeight * dpr;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      bgRef.current = buildBackground(canvas.clientWidth, canvas.clientHeight);
    };
    resize();
    window.addEventListener("resize", resize);

    let raf = 0;
    const frame = () => {
      try {
        draw(
          ctx,
          simRef.current,
          bgRef.current,
          canvas.clientWidth,
          canvas.clientHeight,
          performance.now(),
          reducedMotion,
          insetLeft,
          insetRight,
        );
      } catch {
        /* never crash the overlay for a draw bug */
      }
      if (!reducedMotion) raf = requestAnimationFrame(frame);
    };
    frame();

    return () => {
      window.removeEventListener("resize", resize);
      if (raf) cancelAnimationFrame(raf);
    };
  }, [reducedMotion, doc, insetLeft, insetRight]);

  return <canvas ref={canvasRef} className="absolute inset-0 w-full h-full" aria-hidden="true" />;
}
