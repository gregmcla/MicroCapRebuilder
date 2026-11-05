/** The Portfolio Manager's bay: the eye, fixed in place, its elapsed-clock rim with
 *  a notch per reported event, and the panel below that says why. */

import { industryLabel } from "./drawBook";
import { C, clamp01, dot, hoveredName, line, noise, TAU, type G, type LensMemory, type LensScene, type PmPose, type Pt } from "./lensCanvas";
import type { LensLayout } from "./lensLayout";
import { clock, ease, planRisk, type LensMoment, type LensRun } from "./lensModel";

const FACTORS: [keyof LensRun["facts"][string], string][] = [
  ["pm", "Momentum"],
  ["eg", "Earnings"],
  ["q", "Quality"],
  ["vt", "Value Timing"],
  ["vol", "Volume"],
  ["calm", "Calm"],
];

function drawEngine(g: G, s: LensScene, l: LensLayout, P: PmPose, wall: number, pupil: number) {
  const { ex, ey, Rr } = l;
  const { run, t, clock: k } = s;
  const spin = wall * 0.075,
    tilt = P.tilt,
    yaw = -0.3;
  const ringPoint = (a: number, tube: number): Pt => {
    const r = Rr * (P.ap + P.th * Math.cos(tube) + P.wave * Math.cos(a * 6 + wall * 0.18));
    const x = Math.cos(a) * r,
      y = Math.sin(a) * r,
      z = Math.sin(tube) * Rr * (P.th + 0.04);
    const yy = y * Math.cos(tilt) - z * Math.sin(tilt),
      zz = y * Math.sin(tilt) + z * Math.cos(tilt);
    return [ex + x * Math.cos(yaw) + zz * Math.sin(yaw), ey + yy * 0.69];
  };
  const halo = g.createRadialGradient(ex, ey, Rr * 0.4, ex, ey, Rr * 3.2);
  halo.addColorStop(0, "rgba(168,150,255,.22)");
  halo.addColorStop(1, "rgba(168,150,255,0)");
  g.globalAlpha = 1;
  g.fillStyle = halo;
  g.fillRect(ex - Rr * 3.2, ey - Rr * 3.2, Rr * 6.4, Rr * 6.4);
  for (let j = 0; j < 22; j++) {
    const tube = (j / 22) * TAU;
    const pts: Pt[] = [];
    for (let i = 0; i <= 72; i++) pts.push(ringPoint((i / 72) * TAU + spin, tube));
    line(g, pts, j < 8 ? C.blue : C.signal, 0.14 + 0.4 * (j / 22), 0.65);
  }
  for (let j = 0; j < 72; j += 2) {
    const pts: Pt[] = [];
    for (let i = 0; i <= 12; i++) pts.push(ringPoint((j / 72) * TAU + spin, (i / 12) * TAU));
    line(g, pts, C.light, j % 6 === 0 ? 0.58 : 0.2, 0.65);
  }
  for (let o = 0; o < 4; o++) {
    const pts: Pt[] = [];
    const ang = -0.35 + o * 0.26,
      rx = Rr * (1.7 + o * 0.15),
      ry = Rr * (0.36 + o * 0.07);
    for (let i = 0; i <= 90; i++) {
      const a = (i / 90) * TAU;
      const x = Math.cos(a) * rx,
        y = Math.sin(a) * ry;
      pts.push([ex + x * Math.cos(ang) - y * Math.sin(ang), ey + x * Math.sin(ang) + y * Math.cos(ang)]);
    }
    line(g, pts, o % 2 ? C.blue : C.signal, 0.16 + o * 0.05, 0.7);
    const a = spin * (o % 2 ? -1 : 1) + o * 1.8;
    const x = Math.cos(a) * rx,
      y = Math.sin(a) * ry;
    dot(g, ex + x * Math.cos(ang) - y * Math.sin(ang), ey + x * Math.sin(ang) + y * Math.cos(ang), 2, C.light, 0.95);
  }
  for (let arm = 0; arm < 3; arm++) {
    const lead = wall * 0.2 + (arm * TAU) / 3;
    for (let tr = 0; tr < 20; tr++) {
      const p = ringPoint(lead - tr * 0.03, arm * 1.8);
      dot(g, p[0], p[1], tr === 0 ? 2 : 0.85, arm === 1 ? C.blue : C.light, (1 - tr / 20) * 0.75);
    }
  }
  const rim = Rr * 0.84 * pupil;
  const lens = g.createRadialGradient(ex, ey, 0, ex, ey, rim * 1.12);
  lens.addColorStop(0, "#03040a");
  lens.addColorStop(0.82, "#03040a");
  lens.addColorStop(1, "rgba(3,4,10,0)");
  g.globalAlpha = 1;
  g.fillStyle = lens;
  g.beginPath();
  g.arc(ex, ey, rim * 1.12, 0, TAU);
  g.fill();
  g.beginPath();
  for (let n = 0; n < 180; n++) {
    const a = (n / 180) * TAU + wall * 0.018;
    const r1 = rim * (0.93 + noise(n + 11) * 0.03),
      r2 = rim * (1.02 + noise(n + 31) * 0.11 + 0.015 * Math.sin(wall * 1.3 + n));
    g.moveTo(ex + Math.cos(a) * r1, ey + Math.sin(a) * r1);
    g.lineTo(ex + Math.cos(a) * r2, ey + Math.sin(a) * r2);
  }
  g.strokeStyle = C.light;
  g.globalAlpha = 0.38;
  g.lineWidth = 0.8;
  g.stroke();
  const rg = g.createLinearGradient(ex - Rr, ey - Rr, ex + Rr, ey + Rr);
  rg.addColorStop(0, C.blue);
  rg.addColorStop(0.3, "rgba(0,0,0,0)");
  rg.addColorStop(0.58, C.signal);
  rg.addColorStop(0.8, C.pearl);
  rg.addColorStop(1, "rgba(0,0,0,0)");
  g.strokeStyle = rg;
  g.globalAlpha = 0.98;
  g.lineWidth = 2;
  g.beginPath();
  g.arc(ex, ey, rim, 0, TAU);
  g.stroke();
  // The clock on the rim: a full turn is the run, or an hour-glass of the typical run while live.
  const dur = k.done === Infinity ? Math.max(t * 1.15, 600) : k.done;
  const rt = Math.min(t, dur);
  g.strokeStyle = C.light;
  g.lineWidth = 2;
  g.globalAlpha = 0.92;
  g.beginPath();
  g.arc(ex, ey, rim * 0.91, -Math.PI / 2, -Math.PI / 2 + (rt / dur) * TAU);
  g.stroke();
  g.strokeStyle = C.ink;
  g.lineWidth = 1;
  g.globalAlpha = 0.24;
  g.beginPath();
  g.arc(ex, ey, rim * 0.91, 0, TAU);
  g.stroke();
  for (const when of run.eventTimes) {
    if (when > t) continue;
    const a = -Math.PI / 2 + (when / dur) * TAU;
    line(g, [[ex + Math.cos(a) * rim * 0.86, ey + Math.sin(a) * rim * 0.86], [ex + Math.cos(a) * rim * 0.97, ey + Math.sin(a) * rim * 0.97]], C.pearl, 0.95, 1.5);
  }
  const gl = g.createRadialGradient(ex - rim * 0.48, ey - rim * 0.52, 0, ex - rim * 0.48, ey - rim * 0.52, rim * 0.26);
  gl.addColorStop(0, "rgba(236,239,247,.22)");
  gl.addColorStop(1, "rgba(236,239,247,0)");
  g.globalAlpha = 1;
  g.fillStyle = gl;
  g.beginPath();
  g.arc(ex - rim * 0.48, ey - rim * 0.52, rim * 0.26, 0, TAU);
  g.fill();
}

function medians(m: LensMemory, run: LensRun) {
  if (m.medians) return m.medians;
  const out: Record<string, number | null> = {};
  const all = Object.values(run.facts);
  for (const [key] of FACTORS) {
    const vals = all.map((f) => f[key]).filter((v): v is number => typeof v === "number").sort((a, b) => a - b);
    out[key] = vals.length ? vals[Math.floor(vals.length / 2)] : null;
  }
  m.medians = out;
  return out;
}

function wrap(g: G, text: string, w: number, max: number): string[] {
  const lines: string[] = [];
  let cur = "";
  for (const word of text.split(" ")) {
    const next = cur ? `${cur} ${word}` : word;
    if (g.measureText(next).width > w && cur) {
      lines.push(cur);
      cur = word;
    } else cur = next;
  }
  if (cur) lines.push(cur);
  return lines.slice(0, max);
}

function drawPanel(g: G, s: LensScene, m: LensMemory, l: LensLayout, q: LensMoment, fp: number, hover: string | null) {
  const { run, clock: k, t, mono, sans } = s;
  const px = l.ex - l.bayW / 2 + 14,
    pw = l.bayW - 28;
  let y = l.ey + l.Rr * 1.42;
  g.textAlign = "left";
  g.textBaseline = "alphabetic";
  g.globalAlpha = 1;
  const head = (text: string) => {
    g.font = `600 13px ${sans}`;
    g.fillStyle = "#FFFFFF";
    g.fillText(text, px, y);
    y += 21;
  };
  const row = (a: string, b: string) => {
    g.font = `400 12.5px ${sans}`;
    g.fillStyle = C.ink;
    g.fillText(a, px, y);
    g.textAlign = "right";
    g.font = `500 12.5px ${mono}`;
    g.fillStyle = C.pearl;
    g.fillText(b, px + pw, y);
    g.textAlign = "left";
    y += 19;
  };
  const trade = fp >= 0 ? run.trades[fp] : null;
  const name = trade?.ticker ?? hover ?? (q.thought && run.facts[q.thought] ? q.thought : null);
  const facts = name ? run.facts[name] : null;
  if (name && facts) {
    const med = medians(m, run);
    g.font = `600 13px ${sans}`;
    g.fillStyle = "#FFFFFF";
    for (const tx of wrap(g, industryLabel(facts.ind), pw, 2)) {
      g.fillText(tx, px, y);
      y += 16;
    }
    y += 3;
    const ri = run.cast.findIndex((c) => c[0] === name);
    if (ri >= 0) row("Overall Score", String(run.cast[ri][1]));
    y += 1;
    for (const [key, label] of FACTORS) {
      const v = facts[key] as number | null;
      const mid = med[key];
      g.font = `400 12.5px ${sans}`;
      g.fillStyle = C.ink;
      g.fillText(label, px, y);
      g.textAlign = "right";
      g.font = `500 12.5px ${mono}`;
      g.fillStyle = C.pearl;
      g.fillText(v == null ? "—" : v.toFixed(0), px + pw, y);
      g.textAlign = "left";
      y += 5;
      g.fillStyle = "rgba(59,71,89,.8)";
      g.fillRect(px, y, pw, 3);
      if (v != null) {
        g.fillStyle = mid != null && v >= mid ? C.light : C.ink;
        g.fillRect(px, y, pw * Math.min(1, v / 100), 3);
      }
      if (mid != null) {
        g.fillStyle = "#FFFFFF";
        g.fillRect(px + (pw * mid) / 100 - 0.5, y - 2, 1, 7);
      }
      y += 16;
    }
    g.font = `400 12.5px ${sans}`;
    g.fillStyle = C.ink;
    y += 2;
    if (l.H >= 600) {
      g.fillText(`White Tick: Middle of Top ${run.depth}`, px, y);
      y += 18;
    }
  } else if (trade) {
    head(trade.side === "buy" ? "Proposed Buy" : "Proposed Sell");
    if (trade.sector) row("Sector", trade.sector);
    if (trade.rank) row("Board Rank", String(trade.rank));
    if (trade.score != null) row("Score", String(trade.score));
    const base = run.equity || run.cash0 || 1;
    row(trade.side === "buy" ? "Value" : "Proceeds", `$${Math.round(trade.shares * trade.price).toLocaleString("en-US")}`);
    row("Of Book", `${((trade.shares * trade.price * 100) / base).toFixed(1)}%`);
    y += 4;
  } else if (name) {
    g.font = `400 13px ${sans}`;
    g.fillStyle = C.ink;
    const i2 = run.cast.findIndex((c) => c[0] === name);
    const text = i2 >= 0 && i2 < run.depth ? "In the PM’s brief. Factor scores come from the saved run record." : `Not in the PM’s brief. It read only the top ${run.depth}.`;
    for (const tx of wrap(g, text, pw, 5)) {
      g.fillText(tx, px, y);
      y += 17;
    }
    return;
  }
  if (trade && trade.side === "buy" && trade.stop != null && trade.target != null) {
    const dn = ((trade.price - trade.stop) / trade.price) * 100,
      up = ((trade.target - trade.price) / trade.price) * 100;
    const a = px + (pw * dn) / (dn + up);
    y += 2;
    g.fillStyle = "rgba(59,71,89,.9)";
    g.fillRect(px, y, pw, 2);
    g.fillStyle = "#E97364";
    g.fillRect(px, y, a - px, 2);
    g.fillStyle = "#5FC093";
    g.fillRect(a, y, px + pw - a, 2);
    g.fillStyle = "#FFFFFF";
    g.fillRect(a - 1, y - 4, 2, 10);
    y += 20;
    g.font = `500 12.5px ${mono}`;
    g.fillStyle = "#E97364";
    g.fillText(`−${dn.toFixed(1)}%`, px, y);
    g.textAlign = "right";
    g.fillStyle = "#5FC093";
    g.fillText(`+${up.toFixed(1)}%`, px + pw, y);
    g.textAlign = "left";
    y += 16;
    g.font = `400 12.5px ${mono}`;
    g.fillStyle = C.ink;
    g.fillText(`$${trade.stop.toFixed(2)}`, px, y);
    g.textAlign = "right";
    g.fillText(`$${trade.target.toFixed(2)}`, px + pw, y);
    g.textAlign = "left";
    y += 15;
    g.font = `400 12.5px ${sans}`;
    g.fillText("Stop", px, y);
    g.textAlign = "right";
    g.fillText("Target", px + pw, y);
    g.textAlign = "left";
    return;
  }
  if (name || trade) return;
  if (q.thinking) {
    const named = k.thoughts.filter((x) => t >= x[1]).map((x) => x[0]);
    head(`Named So Far: ${named.length}`);
    g.font = `500 13px ${mono}`;
    g.fillStyle = C.pearl;
    named.slice(-14).forEach((tk, i) => g.fillText(tk, px + (i % 2) * (pw / 2), y + Math.floor(i / 2) * 19));
    return;
  }
  const arrived = run.trades.filter((_, i) => t >= k.arriveAt(i));
  const risk = planRisk(arrived);
  if (arrived.some((p) => p.side === "buy" && p.stop != null)) {
    const base = run.equity || run.cash0 || 1;
    const dn = -risk.down,
      up = risk.up;
    head("All New Trades");
    y += 1;
    g.font = `400 12.5px ${sans}`;
    g.fillStyle = C.ink;
    g.fillText("If Every Stop Hits", px, y);
    y += 21;
    g.font = `500 19px ${mono}`;
    g.fillStyle = "#E97364";
    g.fillText(`−$${dn.toLocaleString("en-US")}`, px, y);
    y += 17;
    g.font = `500 13px ${mono}`;
    g.fillText(`−${((dn / base) * 100).toFixed(1)}%`, px, y);
    y += 24;
    g.font = `400 12.5px ${sans}`;
    g.fillStyle = C.ink;
    g.fillText("If Every Target Hits", px, y);
    y += 21;
    g.font = `500 19px ${mono}`;
    g.fillStyle = "#5FC093";
    g.fillText(`+$${up.toLocaleString("en-US")}`, px, y);
    y += 17;
    g.font = `500 13px ${mono}`;
    g.fillText(`+${((up / base) * 100).toFixed(1)}%`, px, y);
    y += 24;
    g.font = `400 12.5px ${sans}`;
    g.fillStyle = C.ink;
    if (dn > 0) g.fillText(`Reward to Risk ${(up / dn).toFixed(1)} to 1`, px, y);
    return;
  }
  if (t >= k.scored + Math.min(7, (k.t0 - k.scored) * 0.3) && t < k.callEnd) {
    head("In the PM’s Brief");
    if (run.regime) row("Market", run.regime[0] + run.regime.slice(1).toLowerCase());
    for (const [a, b] of run.macro) row(a, b);
    row("Stocks", `Top ${run.depth}`);
    if (run.held.length) row("Holdings", String(run.held.length));
    if (run.prevNew != null) row("New Since Last Run", String(run.prevNew));
  }
}

/** `between` draws what sits over the eye and under its labels: the glow, the loupe, the trade in flight. */
export function drawPmBay(g: G, s: LensScene, m: LensMemory, l: LensLayout, q: LensMoment, P: PmPose, fp: number, between: () => void) {
  const { run, clock: k, t, dt, reduced, mono, sans } = s;
  const wall = m.wall;
  const locked = (q.pick >= 0 || s.sel != null || !!q.thought) && m.la > 0.8;
  const writing = t >= k.t0 && t < k.callEnd;
  m.pupil += ((locked ? 0.93 : writing ? 1 + 0.02 * Math.sin(wall * 4) : 1) - m.pupil) * (reduced ? 1 : clamp01(dt * 7));
  drawEngine(g, s, l, P, wall, m.pupil);
  // Ignition when the PM starts; a seal when every trade has passed.
  const ign = (t - k.t0) / (2.4 * k.fl);
  if (ign >= 0 && ign < 1 && !l.compact) {
    g.strokeStyle = C.pearl;
    g.globalAlpha = (1 - ign) * 0.8;
    g.lineWidth = 2;
    g.beginPath();
    g.arc(l.ex, l.ey, l.Rr * (1 + ign * 2.4), 0, TAU);
    g.stroke();
    g.globalAlpha = 1;
  }
  const lastPass = run.trades.length ? k.passAt(run.trades.length - 1) + 1 : k.done;
  const seal = (t - lastPass) / 3;
  if (seal >= 0 && seal < 1 && !l.compact) {
    g.strokeStyle = "#8FF0BE";
    g.globalAlpha = (1 - seal) * 0.95;
    g.lineWidth = 2.4;
    g.beginPath();
    g.arc(l.ex, l.ey, l.Rr * (0.9 + ease(seal) * 2.2), 0, TAU);
    g.stroke();
    g.globalAlpha = 1;
    const sy = ease(seal) * l.H;
    const gr = g.createLinearGradient(0, sy - 60, 0, sy);
    gr.addColorStop(0, "rgba(143,240,190,0)");
    gr.addColorStop(1, "rgba(143,240,190,.22)");
    g.fillStyle = gr;
    g.globalAlpha = 1 - seal;
    g.fillRect(l.gx, sy - 60, l.W - l.gx, 60);
    g.globalAlpha = 1;
  }
  between();
  // Inside the pupil.
  g.textAlign = "center";
  g.textBaseline = "alphabetic";
  const hover = hoveredName(s, l);
  let main: string;
  let sub: string | null = null;
  let isMono = false;
  const rankOf = (name: string) => run.cast.findIndex((c) => c[0] === name);
  if (fp >= 0) {
    const p = run.trades[fp];
    main = p.ticker;
    sub = p.rank ? `Rank ${p.rank}` : p.side === "buy" ? "Buy" : "Sell";
    isMono = true;
  } else if (q.thought && m.la > 0.5) {
    main = q.thought;
    const ri = rankOf(q.thought);
    sub = ri >= 0 ? `Rank ${ri + 1}` : null;
    isMono = true;
  } else if (hover) {
    main = hover;
    sub = `Rank ${rankOf(hover) + 1}`;
    isMono = true;
  } else if (t >= k.done && run.trades.length && run.trades.every((_, i) => t >= k.passAt(i) + 1)) {
    const landed = run.trades.filter((p) => p.state !== "rejected").length;
    main = `${landed} of ${run.trades.length}`;
  } else {
    main = s.short;
  }
  const sz = Math.round(l.Rr * (main.length > 5 ? 0.3 : 0.4));
  g.fillStyle = C.pearl;
  g.globalAlpha = 1;
  g.font = `600 ${sz}px ${isMono ? mono : sans}`;
  g.fillText(main, l.ex, l.ey + sz * 0.26);
  g.font = `400 12px ${mono}`;
  g.fillStyle = C.ink;
  g.fillText(sub ?? clock(Math.min(t, k.done === Infinity ? t : k.done)), l.ex, l.ey + sz * 0.26 + 16);
  if (!l.compact) {
    g.font = `600 13px ${sans}`;
    g.fillStyle = "#FFFFFF";
    g.fillText("Portfolio Manager", l.ex, l.ey - l.Rr * 1.72);
    g.font = `400 12.5px ${sans}`;
    g.fillStyle = C.ink;
    g.fillText(t >= k.t0 ? run.model : "Waiting for the Brief", l.ex, l.ey - l.Rr * 1.72 + 17);
    drawPanel(g, s, m, l, q, fp, hover);
  }
}
