/**
 * ObservatoryCanvas — the sky behind the Analysis Theater.
 *
 * A polar score-space rendered from ONLY real pipeline state (the theater's
 * law: nothing shown during a wait may be fiction):
 *
 *   · every star IS a named ticker from this run's actual cast
 *   · angle   = its alphabetical position (the true scan order)
 *   · radius  = its real composite score — conviction pulls toward the core
 *   · the radar arm's angle = the live scored-X-of-Y counter (scoring IS
 *     alphabetical, so the sweep is literally where the scorer is right now)
 *   · culled stars are the actual pre-filter casualties (survivor list)
 *   · sector hue comes from real sector metadata (neutral when unknown)
 *   · the holdings orbit is the ring of tickers you actually own
 *   · ghost rings on the rim are last run's candidates that fell out —
 *     carried forward by the emitter, real churn made visible
 *   · gold flares are tickers the PM's live reasoning stream just named
 *   · decision streaks are the PM's actual buy/sell tickers falling into
 *     the core
 *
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

// Deterministic tiny jitter from the ticker string so the field reads organic
// while every ticker keeps a permanent home (same sky every run).
function hashJitter(ticker: string): number {
  let h = 0;
  for (let i = 0; i < ticker.length; i++) h = (h * 31 + ticker.charCodeAt(i)) | 0;
  return ((h % 1000) / 1000 - 0.5) * 0.03;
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
  returned: boolean; // was a candidate last run too
  held: boolean;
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
  thinkingSeen: number;
  mentions: { ticker: string; until: number }[];
  stagesSeen: number;
  lastGeiger: number;
  lastFlareSound: number;
  outputCharsPrev: number;
  outputPulse: number; // decays; drives core breath rate while PM writes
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
    thinkingSeen: 0,
    mentions: [],
    stagesSeen: 0,
    lastGeiger: 0,
    lastFlareSound: 0,
    outputCharsPrev: 0,
    outputPulse: 0,
  };
}

function strArr(v: unknown): string[] {
  return Array.isArray(v) ? v.filter((x): x is string => typeof x === "string" && !!x) : [];
}

// score → normalized radius. Conviction falls toward the core: 95 ≈ 0.42,
// 0 ≈ 0.92. Holdings orbit sits at 0.30, inside the whole field.
const HOLDINGS_R = 0.3;
function scoreRadius(s: number): number {
  const clamped = Math.max(0, Math.min(95, s));
  return 0.92 - (clamped / 95) * 0.5;
}

function ensureStar(sim: Sim, ticker: string): Star {
  let star = sim.stars.get(ticker);
  if (!star) {
    star = {
      ticker,
      angle: 0,
      r: 1.02, // arrive from just beyond the rim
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
      returned: false,
      held: false,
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
  if (Array.isArray(scores)) {
    for (const row of scores) {
      if (!Array.isArray(row)) continue;
      const [t, s] = row;
      const star = sim.stars.get(t as string);
      if (star && typeof s === "number" && star.score === null) {
        star.score = s;
        star.targetR = scoreRadius(s);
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
        star.targetR = scoreRadius(c.s);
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
      }
    }
  }
  if (newlyIgnited > 0 && now - sim.lastFlareSound > 350) {
    sim.lastFlareSound = now;
    play("flare");
  }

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
        sim.mentions.push({ ticker: tok, until: now + 4200 });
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
        star.targetR = 0.04;
        star.targetAlpha = 1;
      }
    }
    for (const t of strArr(decided.payload?.sell_tickers)) {
      const star = sim.stars.get(t);
      if (star && star.decision === null) {
        star.decision = "sell";
        star.targetR = 0.04;
        star.targetAlpha = 1;
      }
    }
  }

  // 9) Core breath tracks real writing activity.
  const oc = doc.output_chars ?? 0;
  if (oc > sim.outputCharsPrev) {
    sim.outputPulse = 1;
    sim.outputCharsPrev = oc;
  }
}

// ── drawing ───────────────────────────────────────────────────────────────────

function draw(
  ctx: CanvasRenderingContext2D,
  sim: Sim,
  w: number,
  h: number,
  now: number,
  reducedMotion: boolean,
): void {
  const cx = w / 2;
  const cy = h / 2;
  const R = Math.min(w, h) * 0.46;

  // Trails via translucent clear (full clear when reduced motion).
  ctx.fillStyle = reducedMotion ? "rgb(7,7,10)" : "rgba(7,7,10,0.4)";
  ctx.fillRect(0, 0, w, h);

  // Holdings orbit guide (only when holdings exist).
  if (sim.held.length > 0) {
    ctx.beginPath();
    ctx.arc(cx, cy, HOLDINGS_R * R, 0, 2 * Math.PI);
    ctx.strokeStyle = "rgba(160,150,220,0.10)";
    ctx.lineWidth = 1;
    ctx.stroke();
  }

  // The core — the PM. Breath quickens while it's actually writing.
  sim.outputPulse *= 0.985;
  const breathHz = 0.25 + sim.outputPulse * 0.9;
  const breath = reducedMotion ? 0 : Math.sin((now / 1000) * breathHz * 2 * Math.PI) * 3;
  const coreR = 14 + breath + sim.outputPulse * 4;
  const grad = ctx.createRadialGradient(cx, cy, 0, cx, cy, coreR * 3.2);
  grad.addColorStop(0, "rgba(150,120,255,0.55)");
  grad.addColorStop(0.35, "rgba(124,92,252,0.18)");
  grad.addColorStop(1, "rgba(124,92,252,0)");
  ctx.fillStyle = grad;
  ctx.beginPath();
  ctx.arc(cx, cy, coreR * 3.2, 0, 2 * Math.PI);
  ctx.fill();

  // Radar arm — angle IS the live counter.
  if (sim.sweeping && sim.scoredTotal) {
    const a = -Math.PI / 2 + (2 * Math.PI * sim.scoredCount) / sim.scoredTotal;
    const wake = ctx.createLinearGradient(cx, cy, cx + Math.cos(a) * R, cy + Math.sin(a) * R);
    wake.addColorStop(0, "rgba(124,92,252,0)");
    wake.addColorStop(1, "rgba(124,92,252,0.55)");
    ctx.strokeStyle = wake;
    ctx.lineWidth = 1.5;
    ctx.beginPath();
    ctx.moveTo(cx, cy);
    ctx.lineTo(cx + Math.cos(a) * R * 1.0, cy + Math.sin(a) * R * 1.0);
    ctx.stroke();
  }

  // Ghost rings on the rim — last run's fallen candidates.
  const ghostN = sim.ghosts.length;
  for (let i = 0; i < ghostN; i++) {
    const a = -Math.PI / 2 + (2 * Math.PI * i) / ghostN + hashJitter(sim.ghosts[i]);
    const gx = cx + Math.cos(a) * R * 0.99;
    const gy = cy + Math.sin(a) * R * 0.99;
    ctx.beginPath();
    ctx.arc(gx, gy, 2.6, 0, 2 * Math.PI);
    ctx.strokeStyle = "rgba(150,140,190,0.22)";
    ctx.lineWidth = 1;
    ctx.stroke();
  }

  // Mention hairlines — from the core to the stars the PM just named.
  ctx.font = "9px ui-monospace, monospace";
  sim.mentions = sim.mentions.filter((m) => m.until > now);
  for (const m of sim.mentions) {
    const star = sim.stars.get(m.ticker);
    if (!star) continue;
    const sx = cx + Math.cos(star.angle) * star.r * R;
    const sy = cy + Math.sin(star.angle) * star.r * R;
    const fade = Math.min(1, (m.until - now) / 4200);
    ctx.strokeStyle = `rgba(255,200,90,${0.35 * fade})`;
    ctx.lineWidth = 0.75;
    ctx.beginPath();
    ctx.moveTo(cx, cy);
    ctx.lineTo(sx, sy);
    ctx.stroke();
  }

  // Stars. Labels are collected and drawn AFTER the pass so higher-priority
  // labels win and colliding ones are skipped (alphabetical adjacency means
  // spatial adjacency here, so naive labels stack — the 2026-07-06 pile-up).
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

    const sat = star.candidate || star.decision ? (star.hueKnown ? 72 : 30) : star.hueKnown ? 45 : 12;
    const lit = star.decision === "sell" ? 62 : star.candidate ? 68 : 74;
    const hue = star.decision === "buy" ? 145 : star.decision === "sell" ? 5 : flaring ? 42 : star.hue;

    let size = star.candidate ? 2.4 : 1.3;
    if (star.held) size = 2.8;
    if (star.decision) size = 3.2;
    size += pulse;
    if (flaring) size += 1.2;

    ctx.beginPath();
    ctx.arc(x, y, size, 0, 2 * Math.PI);
    ctx.fillStyle = `hsla(${hue},${sat}%,${lit}%,${star.alpha})`;
    if (star.candidate || flaring || star.decision) {
      ctx.shadowColor = `hsla(${hue},80%,65%,0.8)`;
      ctx.shadowBlur = flaring ? 14 : 8;
    }
    ctx.fill();
    ctx.shadowBlur = 0;

    // Persistence ring: was a candidate last run AND made it back this run.
    if (star.returned && star.candidate) {
      ctx.beginPath();
      ctx.arc(x, y, size + 3, 0, 2 * Math.PI);
      ctx.strokeStyle = `hsla(${hue},60%,70%,${0.4 * star.alpha})`;
      ctx.lineWidth = 0.8;
      ctx.stroke();
    }

    // Labels: holdings, decisions, flares, and strong candidates stay named.
    const priority =
      star.decision !== null ? 0 : flaring ? 1 : star.held ? 2 : star.candidate && (star.score ?? 0) >= 55 ? 3 : -1;
    if (priority >= 0 && star.alpha > 0.35) {
      labels.push({
        x: x + size + 3,
        y: y + 3,
        text: star.ticker,
        color: `hsla(${hue},40%,80%,${Math.min(0.9, star.alpha)})`,
        priority,
      });
    }
  }

  // Label pass: highest priority first; skip anything that would overlap an
  // already-placed label. Width estimate: 9px mono ≈ 5.6px/char.
  labels.sort((a, b) => a.priority - b.priority);
  const placed: { x0: number; x1: number; y0: number; y1: number }[] = [];
  for (const l of labels) {
    const box = { x0: l.x - 2, x1: l.x + l.text.length * 5.6 + 2, y0: l.y - 9, y1: l.y + 3 };
    if (placed.some((p) => box.x0 < p.x1 && box.x1 > p.x0 && box.y0 < p.y1 && box.y1 > p.y0)) {
      continue;
    }
    placed.push(box);
    ctx.fillStyle = l.color;
    ctx.fillText(l.text, l.x, l.y);
  }
}

// ── the component ─────────────────────────────────────────────────────────────

export function ObservatoryCanvas({
  doc,
  reducedMotion,
}: {
  doc: AnalyzeProgressDoc | null;
  reducedMotion: boolean;
}) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const simRef = useRef<Sim>(freshSim());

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
    };
    resize();
    window.addEventListener("resize", resize);

    let raf = 0;
    const frame = () => {
      try {
        draw(ctx, simRef.current, canvas.clientWidth, canvas.clientHeight, performance.now(), reducedMotion);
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
  }, [reducedMotion, doc]);

  return (
    <canvas
      ref={canvasRef}
      className="absolute inset-0 w-full h-full"
      aria-hidden="true"
    />
  );
}
