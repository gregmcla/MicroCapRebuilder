/**
 * Position Pulse — a 36px kinetic strip between the topbar and the matrix.
 *
 * Three zones, left to right:
 *   Zone 1 (180px): Portfolio health spine — weighted P&L, vol σ, beat ratio
 *   Zone 2 (flex):  Position glyph lane — one cell per position, sorted by perf,
 *                   each showing ticker + day% + real sparkline
 *   Zone 3 (130px): Session clock (ET) + ΔDAY total dollar change
 */

import { useState, useEffect, useMemo, useRef, useCallback } from "react";
import type { MatrixPosition } from "./types";
import { pc, MATRIX_FONT, operativeStop } from "./constants";

// ── Helpers ───────────────────────────────────────────────────────────────────

function getETTime(): Date {
  return new Date(new Date().toLocaleString("en-US", { timeZone: "America/New_York" }));
}

function marketState(): { label: string; color: string } {
  const et  = getETTime();
  const day  = et.getDay();
  const mins = et.getHours() * 60 + et.getMinutes();
  if (day === 0 || day === 6)                       return { label: "closed",    color: "#444" };
  if (mins >= 4 * 60 && mins < 9 * 60 + 30)        return { label: "pre-mkt",   color: "#fbbf24" };
  if (mins >= 9 * 60 + 30 && mins < 16 * 60)       return { label: "open",      color: "#4ade80" };
  if (mins >= 16 * 60 && mins < 20 * 60)            return { label: "after-hrs", color: "#fbbf24" };
  return { label: "closed", color: "#444" };
}

function countdownToClose(): string {
  const et = getETTime();
  const day = et.getDay();
  if (day === 0 || day === 6) return "";
  const close = new Date(et);
  close.setHours(16, 0, 0, 0);
  const msLeft = close.getTime() - et.getTime();
  if (msLeft <= 0) return "";
  const totalSec = Math.floor(msLeft / 1000);
  const h = Math.floor(totalSec / 3600);
  const m = Math.floor((totalSec % 3600) / 60);
  const s = totalSec % 60;
  return `${h}:${m.toString().padStart(2, "0")}:${s.toString().padStart(2, "0")}`;
}

// ── Mini sparkline (SVG, 1px line, no fill) ───────────────────────────────────

function MiniSparkline({
  data,
  color,
  w = 52,
  h = 7,
}: {
  data: number[];
  color: string;
  w?: number;
  h?: number;
}) {
  const pts = data.slice(-30);
  if (pts.length < 2) return <div style={{ width: w, height: h }} />;
  const min   = Math.min(...pts);
  const max   = Math.max(...pts);
  const range = max - min || 1;
  const points = pts
    .map((v, i) => {
      const x = (i / (pts.length - 1)) * w;
      const y = (h - 1) - ((v - min) / range) * (h - 2);
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(" ");
  return (
    <svg
      width={w}
      height={h}
      style={{ display: "block", overflow: "visible", flexShrink: 0 }}
    >
      <polyline
        points={points}
        fill="none"
        stroke={color}
        strokeWidth="1"
        strokeLinejoin="round"
        strokeLinecap="round"
        opacity="0.85"
      />
    </svg>
  );
}

// ── Tooltip rendered at fixed screen position ─────────────────────────────────

function GlyphTooltip({
  pos,
  anchorRect,
  now,
}: {
  pos: MatrixPosition;
  anchorRect: DOMRect;
  now: number;
}) {
  const col   = pos.portfolioColor;
  const days  = pos.entryDate
    ? Math.floor((now - new Date(pos.entryDate).getTime()) / 864e5)
    : null;
  // Distance to the operative stop (audit 0.7 / Phase 2.3) — the stop that
  // actually fires (max of fixed/trailing/volatility/regime), not just the
  // fixed stop_loss. Falls back to stopLoss when effectiveStop is unset.
  const opStop = operativeStop(pos).stop;
  const slDist =
    opStop != null && pos.currentPrice != null && pos.currentPrice > 0
      ? ((pos.currentPrice - opStop) / pos.currentPrice) * 100
      : null;
  const tpDist =
    pos.takeProfit != null && pos.currentPrice != null && pos.currentPrice > 0
      ? ((pos.takeProfit - pos.currentPrice) / pos.currentPrice) * 100
      : null;

  const TW = 200;
  let left = anchorRect.left + anchorRect.width / 2 - TW / 2;
  left = Math.max(8, Math.min(left, window.innerWidth - TW - 8));

  // Flip-to-fit: if there's not enough room above the anchor, pop down instead.
  // PositionPulse renders in the top region of the portfolio view (right below
  // TopBar), so anchorRect.top is often <200px — the previous "always above"
  // logic was overflowing above the viewport (which is what Greg screenshotted
  // 2026-06-23). Choose whichever side has more space.
  const TOOLTIP_H_ESTIMATE = 220;
  const spaceAbove = anchorRect.top;
  const spaceBelow = window.innerHeight - anchorRect.bottom;
  const popBelow = spaceAbove < TOOLTIP_H_ESTIMATE && spaceBelow > spaceAbove;
  const positioning = popBelow
    ? { top: anchorRect.bottom + 6 }
    : { bottom: window.innerHeight - anchorRect.top + 6 };

  const sparkH = 40;
  const sparkPts = pos.sparkline.slice(-60);
  const sMin   = Math.min(...sparkPts);
  const sMax   = Math.max(...sparkPts);
  const sRange = sMax - sMin || 1;
  const sparkPoints = sparkPts
    .map((v, i) => {
      const x = (i / (sparkPts.length - 1)) * (TW - 24);
      const y = (sparkH - 2) - ((v - sMin) / sRange) * (sparkH - 4);
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(" ");

  return (
    <div
      style={{
        position:   "fixed",
        ...positioning,
        left,
        width:      TW,
        background: "rgba(4,6,9,0.97)",
        border:     `1px solid ${col}55`,
        padding:    "10px 12px",
        zIndex:     9999,
        fontFamily: MATRIX_FONT,
        pointerEvents: "none",
        boxShadow:  popBelow
          ? `0 8px 32px rgba(0,0,0,0.6), 0 0 0 1px ${col}22`
          : `0 -8px 32px rgba(0,0,0,0.6), 0 0 0 1px ${col}22`,
      }}
    >
      {/* Header */}
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", marginBottom: 6 }}>
        <span style={{ fontSize: 15, fontWeight: 700, color: "#fff", letterSpacing: "0.05em" }}>
          {pos.ticker}
        </span>
        <span style={{ fontSize: 9, color: col, letterSpacing: "0.06em" }}>
          {pos.portfolioName}
        </span>
      </div>

      {/* Sparkline */}
      {sparkPts.length >= 2 && (
        <svg
          width={TW - 24}
          height={sparkH}
          style={{ display: "block", marginBottom: 8, overflow: "visible" }}
        >
          <polyline
            points={sparkPoints}
            fill="none"
            stroke={pos.perf >= 0 ? "#4ade80" : "#f87171"}
            strokeWidth="1.5"
            strokeLinejoin="round"
            strokeLinecap="round"
            opacity="0.9"
          />
        </svg>
      )}

      {/* Stats */}
      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "4px 8px" }}>
        {[
          pos.currentPrice != null
            ? { l: "PRICE", v: `$${pos.currentPrice.toFixed(2)}`, c: "#ccc" }
            : null,
          { l: "TODAY", v: `${pos.day >= 0 ? "+" : ""}${pos.day.toFixed(2)}%`, c: pc(pos.day) },
          { l: "ALL-TIME", v: `${pos.perf >= 0 ? "+" : ""}${pos.perf.toFixed(1)}%`, c: pc(pos.perf) },
          days !== null
            ? { l: "HELD", v: `${days}d`, c: days >= 35 ? "#fbbf24" : "#888" }
            : null,
          slDist !== null
            ? { l: "SL DIST", v: `-${slDist.toFixed(1)}%`, c: slDist < 8 ? "#f87171" : slDist < 15 ? "#fbbf24" : "#666" }
            : null,
          tpDist !== null
            ? { l: "TP DIST", v: `+${tpDist.toFixed(1)}%`, c: "#4ade80" }
            : null,
        ]
          .filter(Boolean)
          .map((s) => (
            <div key={s!.l}>
              <div style={{ fontSize: 7, color: "#555", letterSpacing: "0.1em", marginBottom: 1 }}>{s!.l}</div>
              <div style={{ fontSize: 11, fontWeight: 600, color: s!.c }}>{s!.v}</div>
            </div>
          ))}
      </div>
    </div>
  );
}

// ── Main component ────────────────────────────────────────────────────────────

export default function PositionPulse({
  positions,
}: {
  positions: MatrixPosition[];
}) {
  const [clock,  setClock]  = useState("");
  const [now, setNow] = useState(() => Date.now());
  const [mkt,    setMkt]    = useState(marketState);
  const [hovKey, setHovKey] = useState<string | null>(null);
  const [tipRect,setTipRect]= useState<DOMRect | null>(null);
  const cellRefs = useRef<Map<string, HTMLDivElement>>(new Map());

  // Clock — 1s interval, ET timezone
  useEffect(() => {
    const tick = () => {
      setNow(Date.now());
      setClock(countdownToClose());
      setMkt(marketState());
    };
    tick();
    const id = setInterval(tick, 1000);
    return () => clearInterval(id);
  }, []);

  // Zone 1: weighted P&L, vol sigma, beat ratio
  const totalV    = positions.reduce((s, p) => s + Math.max(p.value, 0), 0);
  const wPnl      = totalV > 0
    ? positions.reduce((s, p) => s + p.perf * (p.value / totalV), 0)
    : 0;
  const betas     = positions.filter(p => p.beta != null).map(p => p.beta!);
  const avgBeta   = betas.length > 0 ? betas.reduce((a, b) => a + b, 0) / betas.length : null;
  const beats     = positions.filter(p => p.perf > 0).length;

  // ΔDAY total dollar change
  const deltaDay  = positions.reduce((s, p) => {
    if (p.dayChangeDollar != null) return s + p.dayChangeDollar;
    return s + (p.value * p.day / 100);
  }, 0);

  // Glyph lane: sorted by perf desc
  const glyphs    = useMemo(() => [...positions].sort((a, b) => b.perf - a.perf), [positions]);
  const cellW     = glyphs.length > 15 ? 40 : 52;
  const hovPos    = hovKey ? glyphs.find(p => `${p.ticker}:${p.portfolioId}` === hovKey) ?? null : null;

  const handleEnter = useCallback((key: string, el: HTMLDivElement) => {
    setHovKey(key);
    setTipRect(el.getBoundingClientRect());
  }, []);

  const handleLeave = useCallback(() => {
    setHovKey(null);
    setTipRect(null);
  }, []);

  // Beta color
  const betaColor = avgBeta == null ? "#444"
    : avgBeta > 2.0 ? "#f87171"
    : avgBeta > 1.5 ? "#fbbf24"
    : "#4ade80";

  const beatColor = beats / Math.max(positions.length, 1) > 0.6 ? "#4ade80"
    : beats / Math.max(positions.length, 1) > 0.4 ? "#fbbf24"
    : "#f87171";

  return (
    <>
      <div
        style={{
          height:       36,
          flexShrink:   0,
          background:   "#040608",
          borderBottom: "1px solid rgba(74,222,128,0.07)",
          display:      "flex",
          alignItems:   "stretch",
          fontFamily:   MATRIX_FONT,
          overflow:     "hidden",
          userSelect:   "none",
        }}
      >
        {/* ── Zone 1: Portfolio Health Spine ─────────────────────────────── */}
        <div
          style={{
            width:        180,
            flexShrink:   0,
            borderRight:  "1px solid rgba(74,222,128,0.07)",
            display:      "flex",
            alignItems:   "center",
            gap:          0,
            paddingLeft:  16,
            paddingRight: 8,
          }}
        >
          {/* P&L */}
          <div style={{ flex: 1, minWidth: 0 }}>
            <div style={{ fontSize: 7, color: "#444", letterSpacing: "0.1em", marginBottom: 1 }}>P&L</div>
            <div style={{ fontSize: 11, fontWeight: 700, color: pc(wPnl), letterSpacing: "0.02em" }}>
              {wPnl >= 0 ? "▲" : "▼"} {wPnl >= 0 ? "+" : ""}{wPnl.toFixed(1)}%
            </div>
          </div>

          <div style={{ width: 1, height: 18, background: "rgba(255,255,255,0.07)", flexShrink: 0, margin: "0 8px" }} />

          {/* VOL σ */}
          <div style={{ flex: 1, minWidth: 0 }}>
            <div style={{ fontSize: 7, color: "#444", letterSpacing: "0.1em", marginBottom: 1 }}>VOL</div>
            <div style={{ fontSize: 11, fontWeight: 600, color: betaColor }}>
              {avgBeta != null ? `${avgBeta.toFixed(1)}β` : "—"}
            </div>
          </div>

          <div style={{ width: 1, height: 18, background: "rgba(255,255,255,0.07)", flexShrink: 0, margin: "0 8px" }} />

          {/* BEAT */}
          <div style={{ flex: 1, minWidth: 0 }}>
            <div style={{ fontSize: 7, color: "#444", letterSpacing: "0.1em", marginBottom: 1 }}>BEAT</div>
            <div style={{ fontSize: 11, fontWeight: 600 }}>
              <span style={{ color: beatColor }}>{beats}</span>
              <span style={{ color: "#333" }}>/{positions.length}</span>
            </div>
          </div>
        </div>

        {/* ── Zone 2: Position Glyph Lane ────────────────────────────────── */}
        <div
          style={{
            flex:       1,
            minWidth:   0,
            display:    "flex",
            alignItems: "stretch",
            overflow:   "hidden",
            gap:        2,
            padding:    "0 8px",
          }}
        >
          {glyphs.map((pos) => {
            const key      = `${pos.ticker}:${pos.portfolioId}`;
            const isHov    = hovKey === key;
            const dayColor = pos.perf >= 0 ? "#4ade80" : "#f87171";
            const label    = pos.ticker.length > 4
              ? pos.ticker.slice(0, 4)
              : pos.ticker;

            return (
              <div
                key={key}
                ref={el => {
                  if (el) cellRefs.current.set(key, el);
                  else cellRefs.current.delete(key);
                }}
                onMouseEnter={() => {
                  const el = cellRefs.current.get(key);
                  if (el) handleEnter(key, el);
                }}
                onMouseLeave={handleLeave}
                style={{
                  width:        cellW,
                  flexShrink:   0,
                  display:      "flex",
                  flexDirection:"column",
                  justifyContent:"center",
                  gap:          1,
                  padding:      "0 4px",
                  cursor:       "default",
                  borderLeft:   `2px solid ${pos.portfolioColor}${isHov ? "cc" : "33"}`,
                  background:   isHov ? "rgba(255,255,255,0.03)" : "transparent",
                  transition:   "background 0.1s, border-color 0.1s",
                }}
              >
                {/* Ticker + day% */}
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline" }}>
                  <span style={{
                    fontSize:   8,
                    fontWeight: 700,
                    color:      isHov ? "#fff" : "#aaa",
                    letterSpacing: "0.04em",
                    transition: "color 0.1s",
                    overflow:   "hidden",
                    whiteSpace: "nowrap",
                  }}>
                    {label}
                  </span>
                  <span style={{ fontSize: 7, color: dayColor, flexShrink: 0, marginLeft: 1 }}>
                    {pos.perf >= 0 ? "+" : ""}{pos.perf.toFixed(1)}
                  </span>
                </div>

                {/* Sparkline */}
                <MiniSparkline
                  data={pos.sparkline}
                  color={pos.perf >= 0 ? "#4ade80" : "#f87171"}
                  w={cellW - 8}
                  h={7}
                />
              </div>
            );
          })}
        </div>

        {/* ── Zone 3: Close Countdown + ΔDAY ─────────────────────────────── */}
        <div
          style={{
            width:       170,
            flexShrink:  0,
            borderLeft:  "1px solid rgba(74,222,128,0.07)",
            display:     "flex",
            flexDirection:"column",
            justifyContent:"center",
            alignItems:  "flex-end",
            paddingRight: 16,
            gap:         3,
          }}
        >
          {/* Countdown to close (or market state label when closed) */}
          <div style={{ display: "flex", alignItems: "baseline", gap: 6 }}>
            {clock ? (
              <>
                <span className="tabular-nums" style={{ fontSize: 16, fontWeight: 600, color: "#cbd5e1", letterSpacing: "0.02em" }}>
                  {clock}
                </span>
                <span style={{ fontSize: 9, color: mkt.color, letterSpacing: "0.1em", textTransform: "uppercase" }}>
                  to close
                </span>
              </>
            ) : (
              <span style={{ fontSize: 14, fontWeight: 600, color: mkt.color, letterSpacing: "0.1em", textTransform: "uppercase" }}>
                {mkt.label}
              </span>
            )}
          </div>

          {/* ΔDAY */}
          <div style={{ display: "flex", alignItems: "baseline", gap: 5 }}>
            <span style={{ fontSize: 9, color: "#444", letterSpacing: "0.1em" }}>ΔDAY</span>
            <span className="tabular-nums" style={{
              fontSize:   14,
              fontWeight: 700,
              color:      deltaDay >= 0 ? "#4ade80" : "#f87171",
              letterSpacing: "0.02em",
            }}>
              {deltaDay >= 0 ? "▲" : "▼"} {deltaDay >= 0 ? "+" : ""}${Math.abs(deltaDay).toLocaleString(undefined, { maximumFractionDigits: 0 })}
            </span>
          </div>
        </div>
      </div>

      {/* Tooltip — rendered at fixed screen position, escapes overflow:hidden */}
      {hovPos && tipRect && (
        <GlyphTooltip pos={hovPos} anchorRect={tipRect} now={now} />
      )}
    </>
  );
}
