/** The Lens stage: the market as lights, one sweep turning it into the board,
 *  sector columns of upright names, marks for what the PM has seen, the loupe,
 *  and the one trade in motion. One colour family; only one thing moves at a time. */

import { drawBookColumn, tradeStateAt } from "./drawBook";
import { drawPmBay } from "./drawPm";
import { bez, C, clamp01, dot, focusPick, line, noise, rounded, TAU, type G, type LensMemory, type LensScene, type PmPose, type Pt } from "./lensCanvas";
import { layout, sectorLabel, type LensLayout } from "./lensLayout";
import { ease, momentAt, stageAt, type LensMoment, type LensStage } from "./lensModel";

const POSE: Record<LensStage, PmPose> = {
  book: { tilt: 0.48, ap: 1.16, th: 0.11, wave: 0.01 },
  discovery: { tilt: -0.92, ap: 1.48, th: 0.19, wave: 0.1 },
  pm: { tilt: -0.32, ap: 1.3, th: 0.25, wave: 0.055 },
  validation: { tilt: 0.12, ap: 1.22, th: 0.17, wave: -0.04 },
  review: { tilt: -0.44, ap: 1.16, th: 0.13, wave: 0.02 },
};
const LIGHT: Record<LensStage, [number, number, number]> = { book: [0, 0.5, 0.6], discovery: [0, 0.22, 0.55], pm: [0.12, 0, 0], validation: [0.42, 0.3, 0], review: [0.08, 0, 0] };
const SWEEP = 5;
const SCRAMBLE = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789";

function scramble(text: string, age: number, dur: number, seed: number, wall: number) {
  if (age >= dur) return text;
  if (age <= 0) return "";
  const n = Math.floor((age / dur) * text.length);
  let out = text.slice(0, n);
  for (let i = n; i < text.length; i++) out += SCRAMBLE[Math.floor(noise(i + seed + Math.floor(wall * 24)) * SCRAMBLE.length)];
  return out;
}

function nameImage(m: LensMemory, text: string, mono: string) {
  let sp = m.sprites.get(text);
  if (sp) return sp;
  sp = document.createElement("canvas") as HTMLCanvasElement & { lw?: number; lh?: number };
  const k = 3,
    lw = Math.ceil(text.length * 8.4 + 6),
    lh = 20;
  sp.width = lw * k;
  sp.height = lh * k;
  sp.lw = lw;
  sp.lh = lh;
  const x = sp.getContext("2d");
  if (x) {
    x.scale(k, k);
    x.font = `500 13px ${mono}`;
    x.textAlign = "center";
    x.textBaseline = "middle";
    x.fillStyle = "#E4E8F2";
    x.fillText(text, lw / 2, lh / 2);
  }
  m.sprites.set(text, sp);
  return sp;
}

function lensTarget(s: LensScene, l: LensLayout, q: LensMoment): Pt | null {
  const { run, sel, t, clock, mx, my } = s;
  if (sel != null) {
    const cell = l.cellOf(run.trades[sel]?.ticker);
    return cell ? [cell.x, cell.y] : null;
  }
  if (t >= clock.end - 0.5 && mx != null && my != null && mx > l.left && mx < l.right && my > l.top && my < l.bottom) return [mx, my];
  if (q.thinking && q.thought) {
    const cell = l.cellOf(q.thought);
    if (cell) return [cell.x, cell.y];
  }
  if (q.pick >= 0 && run.trades[q.pick].side === "buy") {
    const cell = l.cellOf(run.trades[q.pick].ticker);
    if (cell) return [cell.x, cell.y];
  }
  return null;
}

function drawMatrix(g: G, s: LensScene, l: LensLayout, age: number, front: number, wall: number) {
  const u0 = s.run.universe ?? 3000;
  const nx = Math.ceil(Math.sqrt((u0 * (l.right - l.left)) / Math.max(1, l.bottom - l.headY)));
  const ny = Math.ceil(u0 / nx);
  const dx = (l.right - l.left) / nx,
    dy = (l.bottom - l.headY) / ny;
  const rem = u0 % nx;
  const offset = rem ? ((nx - rem) / 2) * dx : 0;
  const buckets: number[][] = [[], [], []];
  for (let i = 0; i < u0; i++) {
    const row = Math.floor(i / nx);
    const x = l.left + ((i % nx) + 0.5) * dx + (row === ny - 1 ? offset : 0),
      y = l.headY + (row + 0.5) * dy;
    if (age > 0 && x < front) continue;
    const w = 0.5 + 0.5 * Math.sin(x * 0.012 + y * 0.006 - wall * 0.9);
    buckets[w > 0.72 ? 2 : w > 0.36 ? 1 : 0].push(x, y);
  }
  const al = [0.3, 0.5, 0.85];
  buckets.forEach((b, k) => {
    g.globalAlpha = al[k];
    g.fillStyle = C.blue;
    for (let i = 0; i < b.length; i += 2) g.fillRect(b[i], b[i + 1], 1.5, 1.5);
  });
  g.globalAlpha = 1;
}

function drawBloom(g: G, c: HTMLCanvasElement, m: LensMemory, x: number, y: number, w: number, h: number, dpr: number) {
  if (!m.bloom) m.bloom = document.createElement("canvas");
  const o = m.bloom,
    a = 4,
    w1 = Math.ceil(w / a),
    h1 = Math.ceil(h / a);
  if (o.width !== w1 || o.height !== h1) {
    o.width = w1;
    o.height = h1;
  }
  const q = o.getContext("2d");
  if (!q) return;
  q.globalCompositeOperation = "copy";
  q.imageSmoothingQuality = "high";
  q.drawImage(c, x * dpr, y * dpr, w * dpr, h * dpr, 0, 0, w1, h1);
  q.globalCompositeOperation = "destination-in";
  const fall = q.createRadialGradient(w1 / 2, h1 / 2, Math.min(w1, h1) * 0.18, w1 / 2, h1 / 2, Math.min(w1, h1) * 0.5);
  fall.addColorStop(0, "rgba(0,0,0,1)");
  fall.addColorStop(1, "rgba(0,0,0,0)");
  q.fillStyle = fall;
  q.fillRect(0, 0, w1, h1);
  g.save();
  g.setTransform(dpr, 0, 0, dpr, 0, 0);
  g.globalCompositeOperation = "lighter";
  g.imageSmoothingEnabled = true;
  g.imageSmoothingQuality = "high";
  g.globalAlpha = 0.5;
  g.drawImage(o, x, y, w, h);
  g.restore();
}

export function drawLens(c: HTMLCanvasElement, s: LensScene, m: LensMemory) {
  const { run, clock: k, t, dt, reduced, mono, sans } = s;
  m.frameCost += dt;
  m.frames += 1;
  if (m.frames >= 45) {
    if (m.frameCost / m.frames > 0.03 && !document.hidden && m.cap > 1) m.cap -= 0.5;
    m.frameCost = 0;
    m.frames = 0;
  }
  const dpr = Math.min(window.devicePixelRatio || 1, m.cap);
  const W = c.clientWidth,
    H = c.clientHeight;
  if (!W || !H) return;
  if (c.width !== Math.round(W * dpr) || c.height !== Math.round(H * dpr)) {
    c.width = Math.round(W * dpr);
    c.height = Math.round(H * dpr);
  }
  const g = c.getContext("2d");
  if (!g) return;
  g.setTransform(dpr, 0, 0, dpr, 0, 0);
  g.globalCompositeOperation = "source-over";
  g.globalAlpha = 1;
  g.fillStyle = "#05060C";
  g.fillRect(0, 0, W, H);
  if (!reduced) m.wall += dt;
  const wall = m.wall;
  const stage = stageAt(k, t);
  const target = POSE[stage],
    lr = reduced ? 1 : clamp01(dt * 1.8);
  (Object.keys(target) as (keyof PmPose)[]).forEach((key) => {
    m.pose[key] += (target[key] - m.pose[key]) * lr;
  });
  const P: PmPose = { tilt: m.pose.tilt, ap: Math.min(m.pose.ap, 1.28), th: m.pose.th, wave: m.pose.wave * 0.25 };
  const key = `${W}x${H}`;
  if (!m.layout || m.layout.key !== key || m.layout.run !== run) m.layout = { key, run, l: layout(run, W, H) };
  const l = m.layout.l;
  const q = momentAt(run, t, k);
  const age = t - k.scored;
  const front = l.left + (age / SWEEP) * (l.right - l.left + 40);

  if (!l.compact) {
    const glow = g.createRadialGradient(l.ex, l.ey, l.Rr * 0.4, l.ex, l.ey, l.bayW * 0.9);
    glow.addColorStop(0, "rgba(120,104,214,.12)");
    glow.addColorStop(1, "rgba(120,104,214,0)");
    g.fillStyle = glow;
    g.fillRect(l.ex - l.bayW, l.ey - l.bayW, l.bayW * 2, l.bayW * 2);
    g.fillStyle = "#0A0C15";
    g.fillRect(l.gx, 0, W - l.gx, H);
  }
  // Before scoring: one light per stock in the universe.
  if (!(age >= SWEEP + 1)) drawMatrix(g, s, l, age, front, wall);
  if (age > 0 && age < SWEEP) {
    const gr = g.createLinearGradient(front - 90, 0, front, 0);
    gr.addColorStop(0, "rgba(193,182,255,0)");
    gr.addColorStop(1, "rgba(193,182,255,.07)");
    g.globalAlpha = 1;
    g.fillStyle = gr;
    g.fillRect(front - 90, l.headY - 8, 90, l.bottom - l.headY + 8);
    line(g, [[front, l.headY - 8], [front, l.bottom]], C.pearl, 0.95, 1.4);
  }
  // Sector headings: the count, and beside it where the money is going.
  const secWeight = new Map<string, number>();
  const base = run.equity || run.cash0 || 1;
  run.trades.forEach((p, i) => {
    if (p.side !== "buy" || p.state === "rejected") return;
    const w = ((p.shares * p.price) / base) * ease((t - k.arriveAt(i)) / 1.1);
    secWeight.set(p.sector, (secWeight.get(p.sector) ?? 0) + w);
  });
  if (age > 0) {
    l.secs.forEach((sec) => {
      const a = clamp01((front - sec.x) / 40);
      if (a <= 0) return;
      const wgt = secWeight.get(sec.name) ?? 0;
      g.globalAlpha = a;
      g.textAlign = "left";
      g.textBaseline = "alphabetic";
      g.font = `600 ${W < 1200 ? 12.5 : 13}px ${sans}`;
      g.fillStyle = wgt > 0.001 ? "#FFFFFF" : C.ink;
      g.fillText(sectorLabel(sec.name), sec.x + 2, l.headY + 13);
      g.font = `500 12.5px ${mono}`;
      g.fillStyle = "#6E788C";
      g.fillText(String(Math.round(sec.ids.length * clamp01((front - sec.x) / 240))), sec.x + 2, l.headY + 29);
      if (wgt > 0.001) {
        g.textAlign = "right";
        g.fillStyle = t >= k.done ? "#8FF0BE" : C.light;
        g.fillText(`${Math.round(wgt * 100)}%`, sec.x + sec.w - 2, l.headY + 29);
        g.textAlign = "left";
      }
      g.globalAlpha = a * 0.9;
      g.fillStyle = "rgba(59,71,89,.8)";
      g.fillRect(sec.x + 2, l.headY + 35, sec.w - 4, 1);
      if (wgt > 0) {
        g.fillStyle = t >= k.done ? "#7FE8B4" : C.light;
        g.fillRect(sec.x + 2, l.headY + 34, Math.max(2, (sec.w - 4) * Math.min(1, wgt / 0.5)), 2);
      }
      g.globalAlpha = 1;
    });
  }
  // The loupe follows what the PM really names, or the mouse at the end.
  const tgt = lensTarget(s, l, q);
  const k0 = reduced ? 1 : 1 - Math.exp(-dt * 7.5);
  if (tgt) {
    if (m.lx == null || m.ly == null || reduced) {
      m.lx = tgt[0];
      m.ly = tgt[1];
    } else {
      m.lx += (tgt[0] - m.lx) * k0;
      m.ly += (tgt[1] - m.ly) * k0;
    }
  }
  m.la += ((tgt ? 1 : 0) - m.la) * (reduced ? 1 : clamp01(dt * 6));
  if (!Number.isFinite(m.lx ?? 0) || !Number.isFinite(m.ly ?? 0)) {
    m.lx = null;
    m.ly = null;
    m.la = 0;
  }

  // The names.
  const litN = k.litFrac(t) * run.depth;
  const scores = run.cast.map((x) => x[1]);
  const lo = Math.min(...scores),
    hi = Math.max(...scores);
  const briefStart = k.t0 === Infinity ? Infinity : k.scored + Math.min(7, (k.t0 - k.scored) * 0.3);
  const backOff = ease((t - briefStart) / Math.max(0.001, (k.t0 - briefStart) * 0.6));
  const dim = q.note ? 0.34 : 1;
  const chips = new Map<string, { x: number; y: number; i: number }>();
  run.trades.forEach((p, i) => {
    if (p.side === "buy" && t >= k.planAt(i) + 0.7 * k.fl) {
      const cell = l.cellOf(p.ticker);
      if (cell) chips.set(p.ticker, { x: cell.x, y: cell.y, i });
    }
  });
  const held = new Set(run.held);
  const named = new Set(k.thoughts.filter((x) => t >= x[1]).map((x) => x[0]));
  g.textAlign = "center";
  g.textBaseline = "middle";
  g.font = `500 13px ${mono}`;
  if (age > 0) {
    for (let i = 0; i < l.count; i++) {
      const cell = l.map[i];
      if (!cell) continue;
      const cz = run.cast[i];
      const row = (cell.y - l.top) / l.rowH;
      const a0 = ((front - cell.x) / (l.right - l.left + 40)) * SWEEP - row * 0.028;
      if (a0 <= 0 || chips.has(cz[0])) continue;
      const band = 1 - (cz[1] - lo) / (hi - lo || 1);
      const isLit = i < litN;
      let al = 0.36 + 0.64 * Math.pow(1 - band, 1.25);
      al = isLit ? Math.min(1, al + 0.45) : al * (1 - backOff * (i < run.depth ? 0.1 : 0.5));
      if (named.has(cz[0]) || held.has(cz[0])) al = 1;
      al *= dim;
      m.alpha[i] = al;
      const sc = l.textScale;
      g.globalAlpha = al;
      g.setTransform(dpr * sc, 0, 0, dpr * sc, dpr * cell.x, dpr * cell.y);
      if (a0 < 0.55) {
        g.fillStyle = "#E4E8F2";
        g.fillText(scramble(cz[0], a0, 0.55, i, wall), 0, 0);
      } else {
        const sp = nameImage(m, cz[0], mono);
        g.drawImage(sp, -(sp.lw ?? 0) / 2, -(sp.lh ?? 0) / 2, sp.lw ?? 0, sp.lh ?? 0);
        const seen = named.has(cz[0]) || held.has(cz[0]);
        if (isLit && !seen) {
          g.globalAlpha = al * 0.6;
          g.fillStyle = C.light;
          g.fillRect(-cz[0].length * 3.7, 8, cz[0].length * 7.4, 1);
        }
        if (seen) {
          g.globalAlpha = Math.min(1, al);
          g.strokeStyle = held.has(cz[0]) ? C.ink : C.light;
          g.lineWidth = 1;
          rounded(g, -cz[0].length * 4.1 - 5, -9.5, cz[0].length * 8.2 + 10, 19, 4);
          g.stroke();
        }
      }
    }
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    g.globalAlpha = 1;
  }
  // The PM's groups: right-angled lines between its picks.
  run.notes.forEach((n, ni) => {
    const when = k.noteAt(ni);
    if (t < when) return;
    const live = q.note === n;
    const pts = n.tickers.map((x) => l.cellOf(x)).filter((x): x is NonNullable<typeof x> => !!x).sort((a, b) => a.x - b.x);
    if (pts.length < 2) return;
    const al = live ? 1 : Math.max(0, 0.34 - (t - when - 6) / 40);
    if (al <= 0.02) return;
    const rev = clamp01(t - when);
    g.strokeStyle = live ? C.light : C.ink;
    g.globalAlpha = al;
    g.lineWidth = live ? 1.5 : 1;
    g.beginPath();
    g.moveTo(pts[0].x, pts[0].y);
    const segs = Math.ceil(rev * (pts.length - 1));
    for (let e = 0; e < segs; e++) {
      const a = pts[e],
        b = pts[e + 1];
      const mid = (a.x + b.x) / 2;
      const r = Math.min(8, Math.abs(b.y - a.y) / 2, Math.abs(b.x - a.x) / 2);
      if (Math.abs(b.y - a.y) < 2) {
        g.lineTo(b.x, b.y);
        continue;
      }
      const dir = b.y > a.y ? 1 : -1;
      g.lineTo(mid - r, a.y);
      g.quadraticCurveTo(mid, a.y, mid, a.y + dir * r);
      g.lineTo(mid, b.y - dir * r);
      g.quadraticCurveTo(mid, b.y, mid + r, b.y);
      g.lineTo(b.x, b.y);
    }
    g.stroke();
    g.globalAlpha = 1;
    if (live) {
      const lead = pts[0];
      g.font = `600 15px ${sans}`;
      g.textAlign = "left";
      g.textBaseline = "middle";
      const w = g.measureText(n.subject).width + 18;
      const ly = Math.max(l.top + 6, lead.y - 26);
      const lx = Math.max(l.left, Math.min(l.right - w, lead.x - 14));
      g.fillStyle = "#E9E4FF";
      rounded(g, lx, ly - 12, w, 24, 6);
      g.fill();
      g.fillStyle = "#100C1E";
      g.fillText(n.subject, lx + 9, ly + 0.5);
    }
  });
  // Picks: chips on the grid.
  chips.forEach((cell, ticker) => {
    const i = cell.i;
    const state = tradeStateAt(run.trades[i], i, t, k);
    const passed = state === "passed" || state === "modified";
    const rejected = state === "rejected";
    const zoom = 1 + 0.3 * (1 - ease((t - (k.planAt(i) + 0.7 * k.fl)) / (0.45 * k.fl)));
    g.font = `600 ${Math.round(13.5 * zoom)}px ${mono}`;
    const tw = g.measureText(ticker).width + 12 * zoom;
    const th = 20 * zoom;
    g.globalAlpha = 1;
    g.fillStyle = passed ? "#143526" : rejected ? "#3A1E1C" : "#2A2452";
    rounded(g, cell.x - tw / 2, cell.y - th / 2, tw, th, 5 * zoom);
    g.fill();
    g.textAlign = "center";
    g.textBaseline = "middle";
    g.fillStyle = passed ? "#9CF5C7" : rejected ? "#F2A79D" : "#FFFFFF";
    g.fillText(ticker, cell.x, cell.y + 0.5);
  });
  // The top score the PM skipped gets a ring; the key says what it means.
  const n = run.trades.length;
  const showTop = n > 0 && t >= k.passAt(n - 1) + 2 && !!l.map[0] && !chips.has(run.cast[0]?.[0]) && !held.has(run.cast[0]?.[0]);
  if (showTop) {
    const cell = l.map[0] as NonNullable<(typeof l.map)[0]>;
    g.globalAlpha = 1;
    g.strokeStyle = C.pearl;
    g.lineWidth = 1;
    rounded(g, cell.x - 22, cell.y - 10, 44, 20, 5);
    g.stroke();
  }
  // Flow rail and the limits line.
  if (!l.compact) {
    line(g, [[l.right + 2, l.ey], [l.ex - l.Rr * 1.5, l.ey]], C.ink, 0.2, 1);
    line(g, [[l.ex + l.Rr * 1.5, l.ey], [l.gx, l.ey]], C.ink, 0.2, 1);
    if (t >= k.t0 && t < k.callEnd) {
      const x0 = l.ex + l.Rr * 1.5,
        x1 = l.gx;
      for (let i = 0; i < 7; i++) {
        const u = (wall * 0.55 + i / 7) % 1;
        dot(g, x0 + (x1 - x0) * u, l.ey, 1.8, C.pearl, Math.sin(u * Math.PI) * 0.95);
      }
    }
    const live = t >= k.decided && t < k.done;
    line(g, [[l.gx, 0], [l.gx, H]], t >= k.done ? "#5FC093" : live ? C.light : C.ink, t >= k.done ? 0.75 : live ? 0.75 : 0.22, live || t >= k.done ? 1.4 : 1);
    if (live) {
      const u = (wall * 0.42) % 1;
      const y = H * u;
      const gr = g.createLinearGradient(0, y - 46, 0, y + 46);
      gr.addColorStop(0, "rgba(233,228,255,0)");
      gr.addColorStop(0.5, "rgba(233,228,255,.95)");
      gr.addColorStop(1, "rgba(233,228,255,0)");
      g.globalAlpha = 1;
      g.fillStyle = gr;
      g.fillRect(l.gx - 1.5, y - 46, 3, 92);
    }
  }
  // A quiet key for the marks on the board.
  if (!(t < briefStart) && s.sel == null && !l.compact) {
    let kx = l.left + 2;
    const ky = l.bottom + 10;
    g.textBaseline = "middle";
    g.textAlign = "left";
    const item = (draw: (x: number) => number, txt: string) => {
      g.font = `400 13px ${sans}`;
      if (kx + g.measureText(txt).width + 44 > l.right) return;
      const w = draw(kx);
      kx += w + 6;
      g.globalAlpha = 0.95;
      g.font = `400 13px ${sans}`;
      g.fillStyle = C.ink;
      g.fillText(txt, kx, ky);
      kx += g.measureText(txt).width + 18;
    };
    const abc = (x: number) => {
      g.globalAlpha = 1;
      g.fillStyle = "#E4E8F2";
      g.font = `500 12.5px ${mono}`;
      g.fillText("ABC", x + 5, ky);
    };
    item((x) => {
      g.globalAlpha = 1;
      g.fillStyle = "#E4E8F2";
      g.font = `500 12.5px ${mono}`;
      g.fillText("ABC", x, ky);
      g.fillStyle = C.light;
      g.fillRect(x, ky + 8, 23, 1);
      return 24;
    }, "In the Brief");
    const ringed = (col: string) => (x: number) => {
      abc(x);
      g.strokeStyle = col;
      g.lineWidth = 1;
      rounded(g, x, ky - 9, 33, 18, 4);
      g.stroke();
      return 34;
    };
    if (run.thoughts.length) item(ringed(C.light), "Named by the PM");
    if (run.held.length) item(ringed(C.ink), "Already Held");
    item((x) => {
      g.globalAlpha = 1;
      g.fillStyle = "#2A2452";
      rounded(g, x, ky - 9, 33, 18, 4);
      g.fill();
      g.fillStyle = "#FFFFFF";
      g.font = `600 12.5px ${mono}`;
      g.fillText("ABC", x + 5, ky);
      return 34;
    }, "Proposed");
    if (run.trades.some((p, i) => p.side === "buy" && t >= k.arriveAt(i))) {
      item((x) => {
        g.globalAlpha = 1;
        g.fillStyle = C.light;
        g.font = `500 12.5px ${mono}`;
        g.fillText("19%", x, ky);
        return 24;
      }, "Share of Book");
    }
    if (showTop) item(ringed(C.pearl), "Top Score, Not Picked");
    g.globalAlpha = 1;
  }
  // The PM's bay, its panel, and the glow around it.
  const fp = focusPick(s);
  drawPmBay(g, s, m, l, q, P, fp, () => {
    if (!l.compact) {
      const bs = l.Rr * 3;
      drawBloom(g, c, m, l.ex - bs, l.ey - bs, bs * 2, bs * 2, dpr);
    }
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    g.globalAlpha = 1;
    g.globalCompositeOperation = "source-over";
    // The loupe: real glass. Tied to the PM by one line, with light running along it when it locks on.
    if (m.la > 0.01 && m.lx != null && m.ly != null) {
      const RL = l.RL,
        M = 1.8;
      const maxX = l.compact ? l.right + RL * 0.2 : Math.max(RL + 12, l.ex - l.Rr * 1.62 - RL - 10);
      const lx = Math.max(RL + 12, Math.min(maxX, m.lx)),
        ly = Math.max(RL + 8, Math.min(H - RL - 8, m.ly));
      const locked = (q.pick >= 0 || s.sel != null || !!q.thought) && m.la > 0.8;
      const near: Pt = [l.ex - l.Rr * 1.28, l.ey];
      const pts: Pt[] = [];
      for (let u = 0; u <= 30; u++) {
        const sx = lx + RL;
        pts.push(bez([sx, ly], [sx + (near[0] - sx) * 0.5, ly], [near[0] - (near[0] - sx) * 0.5, near[1]], near, u / 30));
      }
      line(g, pts, C.light, m.la * 0.5, 1.1);
      if (locked) {
        for (let d = 0; d < 3; d++) {
          const u = (wall * 0.7 + d / 3) % 1;
          const pp = pts[Math.floor(u * 30)];
          dot(g, pp[0], pp[1], 1.6, C.pearl, Math.sin(u * Math.PI) * m.la);
        }
      }
      if (s.sel != null && !l.compact) {
        const y1 = l.rowY(s.sel) + 18;
        const ps: Pt[] = [];
        for (let u = 0; u <= 24; u++) ps.push(bez([l.ex + l.Rr * 1.28, l.ey], [l.ex + (l.bx - l.ex) * 0.5, l.ey], [l.bx - (l.bx - l.ex) * 0.5, y1], [l.bx - 10, y1], u / 24));
        line(g, ps, C.light, m.la * 0.55, 1.1);
      }
      g.save();
      g.globalAlpha = m.la;
      g.beginPath();
      g.arc(lx, ly, RL, 0, TAU);
      g.clip();
      g.fillStyle = "#090B16";
      g.fill();
      const gl = g.createRadialGradient(lx, ly, RL * 0.25, lx, ly, RL);
      gl.addColorStop(0, "rgba(168,150,255,.03)");
      gl.addColorStop(0.82, "rgba(168,150,255,.08)");
      gl.addColorStop(1, "rgba(168,150,255,.3)");
      g.fillStyle = gl;
      g.fillRect(lx - RL, ly - RL, RL * 2, RL * 2);
      const focusName = s.sel != null ? run.trades[s.sel].ticker : (q.thought ?? (q.pick >= 0 ? run.trades[q.pick].ticker : null));
      let bd = 1e9;
      const reach = (RL + 24) / M;
      g.textAlign = "center";
      g.textBaseline = "middle";
      for (let i = 0; i < l.count; i++) {
        const cell = l.map[i];
        if (!cell) continue;
        const dx = cell.x - lx,
          dy = cell.y - ly;
        if (Math.abs(dx) > reach || Math.abs(dy) > reach) continue;
        const cz = run.cast[i];
        if (!focusName) {
          const d = Math.hypot(dx, dy);
          if (d < bd) {
            bd = d;
            m.near = cz[0];
          }
        }
        const px = lx + dx * M,
          py = ly + dy * M;
        const isF = cz[0] === (focusName ?? m.near);
        const chip = chips.get(cz[0]);
        const sc = l.textScale * M * (isF ? 1.06 : 1);
        if (chip || isF) {
          g.font = `600 ${Math.round(13.5 * M * (isF ? 1.06 : 1))}px ${mono}`;
          const w1 = g.measureText(cz[0]).width + 16;
          const st = chip ? tradeStateAt(run.trades[chip.i], chip.i, t, k) : null;
          const passed = st === "passed" || st === "modified";
          g.globalAlpha = m.la;
          g.fillStyle = passed ? "#143526" : chip ? "#2A2452" : "#E9E4FF";
          rounded(g, px - w1 / 2, py - 15, w1, 30, 7);
          g.fill();
          g.fillStyle = passed ? "#9CF5C7" : chip ? "#FFFFFF" : "#100C1E";
          g.fillText(cz[0], px, py + 0.5);
        } else {
          g.globalAlpha = m.la * Math.min(1, (m.alpha[i] ?? 0.5) + 0.3);
          const sp = nameImage(m, cz[0], mono);
          g.setTransform(dpr * sc, 0, 0, dpr * sc, dpr * px, dpr * py);
          g.drawImage(sp, -(sp.lw ?? 0) / 2, -(sp.lh ?? 0) / 2, sp.lw ?? 0, sp.lh ?? 0);
          g.setTransform(dpr, 0, 0, dpr, 0, 0);
        }
      }
      g.restore();
      g.strokeStyle = "#E9E4FF";
      g.lineWidth = 1.4;
      g.globalAlpha = m.la * 0.95;
      g.beginPath();
      g.arc(lx, ly, RL, 0, TAU);
      g.stroke();
      g.strokeStyle = C.light;
      g.lineWidth = 1;
      g.globalAlpha = m.la * 0.35;
      g.beginPath();
      g.arc(lx, ly, RL + 4, 0, TAU);
      g.stroke();
      for (let m2 = 0; m2 < 4; m2++) {
        const a = (m2 * Math.PI) / 2;
        line(g, [[lx + Math.cos(a) * (RL + 4), ly + Math.sin(a) * (RL + 4)], [lx + Math.cos(a) * (RL + 10), ly + Math.sin(a) * (RL + 10)]], "#E9E4FF", m.la * 0.8, 1.3);
      }
      g.globalAlpha = 1;
    }
    // One trade in motion. A buy: board, PM, book. A sell: holding, PM, book.
    if (!l.compact) {
      run.trades.forEach((p, i) => {
        const fl = k.fl;
        const hi2 = run.held.indexOf(p.ticker);
        const from = p.side === "buy" ? l.cellOf(p.ticker) : hi2 >= 0 ? { x: l.bx + 18, y: l.heldY(hi2) - 4 } : null;
        const a1 = (t - (k.planAt(i) + 0.4 * fl)) / (0.45 * fl),
          a2 = (t - (k.planAt(i) + 1 * fl)) / (0.6 * fl);
        const y1 = l.rowY(i) + 18;
        g.textAlign = "center";
        g.textBaseline = "middle";
        if (from && a1 >= 0 && a1 < 1) {
          const u = ease(a1);
          const pt = bez([from.x, from.y], [from.x + (l.ex - from.x) * 0.5, from.y], [l.ex - (l.ex - from.x) * 0.5, l.ey], [l.ex, l.ey], u);
          g.font = `600 ${Math.round(15 + 7 * u)}px ${mono}`;
          g.globalAlpha = 1 - clamp01((u - 0.7) / 0.25);
          g.fillStyle = "#FFFFFF";
          g.fillText(p.ticker, pt[0], pt[1]);
          g.globalAlpha = 1;
        }
        if (a2 >= 0 && a2 < 1) {
          const u = ease(a2);
          const curve = (v: number) => bez([l.ex, l.ey], [l.ex + (l.bx - l.ex) * 0.5, l.ey], [l.bx - (l.bx - l.ex) * 0.5, y1], [l.bx + 18, y1], v);
          const pt = curve(u);
          line(g, [curve(Math.max(0, u - 0.16)), pt], C.light, 0.8, 1.4);
          g.font = `600 ${Math.round(22 - 6 * u)}px ${mono}`;
          g.globalAlpha = clamp01((u - 0.08) / 0.2);
          g.fillStyle = "#FFFFFF";
          g.fillText(p.ticker, pt[0], pt[1]);
          g.globalAlpha = 1;
        }
      });
    }
  });
  drawBookColumn(g, s, m, l, q);
  // Stage lighting: what the eye should be on is brightest.
  if (!l.compact) {
    const Z = LIGHT[stage];
    if (!m.light) m.light = [...LIGHT.book];
    for (let i = 0; i < 3; i++) m.light[i] += (Z[i] - m.light[i]) * (reduced ? 1 : clamp01(dt * 2.4));
    g.globalAlpha = m.light[0];
    g.fillStyle = "#05060C";
    g.fillRect(0, 0, l.right, H);
    g.globalAlpha = m.light[1];
    g.fillRect(l.right, 0, l.gx - l.right, H);
    g.globalAlpha = m.light[2];
    g.fillStyle = "#0A0C15";
    g.fillRect(l.gx, 0, W - l.gx, H);
    g.globalAlpha = 1;
  }
}
