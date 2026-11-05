/** The right column of The Lens: cash, the book filling up, each trade's state. */

import { C, clamp01, rounded, type G, type LensMemory, type LensScene } from "./lensCanvas";
import type { LensLayout } from "./lensLayout";
import { cashAt, ease, type LensClock, type LensMoment, type LensTrade, type TradeState } from "./lensModel";

/** `Software - Application` reads Application Software. */
export function industryLabel(raw: string): string {
  const m = /^(.+?) - (.+)$/.exec(raw || "");
  if (!m) return raw || "";
  return m[1] === "Beverages" && m[2] === "Brewers" ? "Brewers" : `${m[2]} ${m[1]}`;
}

/** Results arrive together; they are read down the book one at a time. */
export function tradeStateAt(trade: LensTrade, i: number, t: number, c: LensClock): TradeState {
  if (t >= c.passAt(i) + 1) return trade.state === "proposed" ? "passed" : trade.state;
  if (t >= c.decided) return "checking";
  return "proposed";
}

const STATE_WORD: Record<TradeState, string> = { proposed: "Proposed", checking: "Checking", passed: "Passed", modified: "Modified", rejected: "Rejected" };

function usd(v: number): string {
  return `$${Math.abs(Math.round(v)).toLocaleString("en-US")}`;
}

/** Cash on an odometer: the digits roll, nothing jumps. */
function odometer(g: G, m: LensMemory, v0: number, x: number, y: number) {
  const v = Math.round(v0);
  const moving = m.odo != null && Math.abs(v - m.odo) > 0;
  m.odo = v;
  const txt = usd(v);
  const cw = g.measureText("0").width;
  const h = 32;
  let place = txt.replace(/[^0-9]/g, "").length - 1;
  let px = x;
  g.save();
  g.beginPath();
  g.rect(x - 2, y - 25, cw * txt.length + 6, 31);
  g.clip();
  g.textAlign = "left";
  g.textBaseline = "alphabetic";
  g.fillStyle = C.pearl;
  for (const ch of txt) {
    if (ch < "0" || ch > "9") {
      g.fillText(ch, px, y);
      px += cw;
      continue;
    }
    const pw = Math.pow(10, place);
    const lower = (v % pw) / pw;
    const frac = moving && place > 0 ? Math.max(0, lower - 0.9) * 10 : 0;
    const d = Math.floor(v / pw) % 10;
    g.fillText(String(d), px, y - frac * h);
    if (frac > 0) g.fillText(String((d + 1) % 10), px, y + h - frac * h);
    px += cw;
    place--;
  }
  g.restore();
}

export function drawBookColumn(g: G, s: LensScene, m: LensMemory, l: LensLayout, q: LensMoment) {
  m.boxes = [];
  if (l.compact) return;
  const { run, clock: k, t, sel, mono, sans } = s;
  const bx = l.bx,
    bw = l.bw;
  const base = run.equity || run.cash0 || 1;
  const cash = cashAt(run, t, k);
  const changed = Math.abs(cash - run.cash0) > 1;
  g.textAlign = "left";
  g.textBaseline = "alphabetic";
  g.fillStyle = C.ink;
  g.font = `500 13px ${sans}`;
  g.fillText(changed ? "Cash If Approved" : "Cash", bx, 28);
  g.font = `500 28px ${mono}`;
  odometer(g, m, cash, bx, 60);
  g.textAlign = "left";
  g.textBaseline = "alphabetic";
  g.fillStyle = "rgba(59,71,89,.7)";
  g.fillRect(bx, 74, bw, 6);
  let sx = bx;
  const held = Math.max(0, 1 - run.cash0 / base);
  if (held > 0) {
    g.fillStyle = "#4A5266";
    g.fillRect(sx, 74, held * bw - 1, 6);
    sx += held * bw;
  }
  const shades = ["#A896FF", "#8F86E8", "#C1B6FF", "#7D74D6", "#B4A6FF", "#9B8FF0", "#CFC7FF"];
  run.trades.forEach((p, i) => {
    if (p.side !== "buy" || p.state === "rejected") return;
    const v = ((p.shares * p.price) / base) * ease((t - k.arriveAt(i)) / 1.1);
    if (v <= 0) return;
    const wd = v * bw;
    g.fillStyle = t >= k.passAt(i) + 1 ? "#7FE8B4" : shades[i % 7];
    g.fillRect(sx, 74, Math.max(0, Math.min(wd - 1, bx + bw - sx)), 6);
    sx += wd;
  });
  g.fillStyle = C.ink;
  g.font = `400 13px ${sans}`;
  g.fillText(`${Math.round((1 - cash / base) * 100)}% invested`, bx, 98);

  const scan = t >= k.decided && t < k.done ? Math.floor(m.wall * 2.2) % Math.max(1, run.trades.length) : -1;
  run.trades.forEach((p, i) => {
    const y = l.rowY(i),
      rh = l.rh;
    const a0 = t - k.arriveAt(i);
    if (a0 < 0) {
      g.fillStyle = "rgba(59,71,89,.28)";
      g.fillRect(bx, y + rh - 9, bw, 1);
      return;
    }
    const state = tradeStateAt(p, i, t, k);
    const passed = state === "passed" || state === "modified";
    const rejected = state === "rejected";
    const w = (p.shares * p.price) / base;
    const selected = sel === i || q.pick === i || scan === i;
    m.boxes.push({ i, x: bx - 8, y: y - 2, w: bw + 16, h: rh });
    if (selected) {
      g.fillStyle = "rgba(168,150,255,.13)";
      rounded(g, bx - 8, y - 2, bw + 16, rh - 3, 6);
      g.fill();
    }
    if (a0 < 0.8) {
      g.fillStyle = `rgba(236,239,247,${(1 - a0 / 0.8) * 0.18})`;
      rounded(g, bx - 8, y - 2, bw + 16, rh - 3, 6);
      g.fill();
    }
    const pa = k.passAt(i);
    if (t >= pa && t < pa + 1.2) {
      const a3 = (t - pa) / 1.2;
      g.fillStyle = rejected ? "#E97364" : "#8FF0BE";
      g.globalAlpha = 1 - a3;
      g.fillRect(l.gx - 6 - a3 * 10, y + 10, 12 + a3 * 20, 2);
      g.globalAlpha = 1;
    }
    if (t >= pa && t < pa + 2.2) {
      const sw = clamp01(t - pa);
      const wash = (1 - clamp01((t - pa - 1) / 1.2)) * 0.34;
      g.fillStyle = rejected ? `rgba(233,115,100,${wash})` : `rgba(95,192,147,${wash})`;
      rounded(g, bx - 8, y - 2, (bw + 16) * sw, rh - 3, 6);
      g.fill();
    }
    const settle = (1 - ease(a0 / 0.5)) * 7;
    g.save();
    g.translate(0, settle);
    g.textBaseline = "alphabetic";
    g.textAlign = "left";
    g.fillStyle = C.pearl;
    g.font = `600 16px ${mono}`;
    g.fillText(p.ticker, bx, y + 18);
    g.textAlign = "right";
    g.font = `500 15px ${mono}`;
    g.fillText(`${p.side === "buy" ? "" : "−"}${(w * 100).toFixed(1)}%`, bx + bw, y + 18);
    g.textAlign = "left";
    g.font = `400 12.5px ${mono}`;
    g.fillStyle = C.ink;
    g.globalAlpha = clamp01(a0 / 0.4);
    g.fillText(`${p.side === "buy" ? "" : "Sell "}${p.shares.toLocaleString("en-US")} @ $${p.price.toFixed(2)}`, bx, y + 35);
    g.globalAlpha = 1;
    g.textAlign = "right";
    g.font = `500 12.5px ${sans}`;
    g.fillStyle = passed ? C.green : rejected ? "#E97364" : t >= k.decided ? C.light : C.ink;
    g.fillText(STATE_WORD[state], bx + bw, y + 35);
    g.fillStyle = "rgba(59,71,89,.65)";
    g.fillRect(bx, y + rh - 13, bw, 3);
    g.fillStyle = rejected ? "#E97364" : passed ? C.green : p.side === "buy" ? C.signal : C.ink;
    g.fillRect(bx, y + rh - 13, rejected ? 0 : bw * Math.min(1, w / 0.22) * ease(a0 / 0.8), 3);
    g.restore();
  });
  if (run.held.length) {
    const hy = l.heldTop;
    g.textAlign = "left";
    g.textBaseline = "alphabetic";
    g.font = `500 13px ${sans}`;
    g.fillStyle = C.ink;
    g.fillText("Already Held", bx, hy + 12);
    run.held.forEach((name, i) => {
      const y = l.heldY(i);
      const flagged = run.flagged.includes(name) && t >= k.stopsChecked;
      const si = run.trades.findIndex((p) => p.ticker === name && p.side === "sell");
      const leaving = si >= 0 && t >= k.arriveAt(si);
      g.globalAlpha = leaving ? 0.4 : 1;
      g.font = `500 13.5px ${mono}`;
      g.fillStyle = C.pearl;
      g.textAlign = "left";
      g.fillText(name, bx, y);
      g.textAlign = "right";
      g.font = `500 12.5px ${sans}`;
      g.fillStyle = flagged ? "#E8B86B" : C.ink;
      g.fillText(leaving ? "Selling" : flagged ? "Stop Flagged" : "Held", bx + bw, y);
      g.globalAlpha = 1;
    });
  }
}
