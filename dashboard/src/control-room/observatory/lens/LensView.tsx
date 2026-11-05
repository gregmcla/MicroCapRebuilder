/** The Lens: the Analyze view. A read-only projection of the run. It never launches,
 *  approves or executes anything; Trade Review stays the only place trades are approved. */

import { useEffect, useRef, useState, type KeyboardEvent, type MouseEvent, type PointerEvent } from "react";
import type { AnalyzeProgressDoc } from "../../../lib/api";
import type { DecisionTraceDoc, PendingSlot } from "../../lib/types";
import { to, type AnalysisMode } from "../../router";
import AnalysisFallbackNotice from "../AnalysisFallbackNotice";
import { drawLens, newMemory, type LensMemory } from "./lensDraw";
import { clock as fmtClock, isFallbackRun, type LensCaption, type LensTrade } from "./lensModel";
import { useLensRun } from "./useLensRun";
import "./lens.css";

export interface LensViewProps {
  pid: string;
  name: string;
  mode: AnalysisMode;
  progress?: AnalyzeProgressDoc;
  trace?: DecisionTraceDoc;
  packet?: PendingSlot;
  scanUniverse?: number | null;
  running: boolean;
  waiting: boolean;
  loading?: boolean;
  sealing: boolean;
  failed: boolean;
  connectionError?: string | null;
}

const MODE_LABEL: Record<AnalysisMode, string> = { full: "Full Analyze", buys_only: "Buys Only", sells_only: "Sells Only" };

export function CaptionText({ caption }: { caption: LensCaption }) {
  const parts = caption.names.length
    ? caption.text.split(new RegExp(`\\b(${caption.names.map((n) => n.replace(/[.-]/g, "\\$&")).join("|")})\\b`, "g"))
    : [caption.text];
  return (
    <>
      {caption.lead ? <b className="mono">{caption.lead}</b> : null} {parts.map((part, i) => (i % 2 ? <b key={i} className="mono">{part}</b> : part))}
      {caption.caret ? <span className="lens-caret" /> : null}
    </>
  );
}

function selectedCaption(trade: LensTrade) {
  const fallback = `${trade.side === "buy" ? "Buy" : "Sell"} ${trade.shares.toLocaleString("en-US")} at $${trade.price.toFixed(2)}${
    trade.stop != null && trade.target != null ? `, stop $${trade.stop.toFixed(2)}, target $${trade.target.toFixed(2)}` : ""
  }.`;
  return (
    <>
      <b className="mono">{trade.ticker}</b> {trade.reasonFull || fallback}
      {trade.rejection ? <span className="q"> Rejected: {trade.rejection}</span> : null}
      {trade.cite ? <span className="q"> Verified: {trade.cite}. Mandate fit: cited, not proven.</span> : null}
    </>
  );
}

function runStateWord(p: LensViewProps, complete: boolean): string {
  if (p.failed) return "Stopped";
  if (p.running) return "Live";
  if (p.waiting) return "Starting";
  if (p.loading) return "Loading";
  if (p.sealing) return "Finalizing";
  return complete ? "Recorded" : "Idle";
}

export default function LensView(props: LensViewProps) {
  const { pid, name, mode, progress, trace, packet, scanUniverse, waiting, connectionError } = props;
  const canvas = useRef<HTMLCanvasElement>(null);
  const memory = useRef<LensMemory | null>(null);
  const pointer = useRef<{ x: number | null; y: number | null }>({ x: null, y: null });
  const [sel, setSel] = useState<number | null>(null);
  const fonts = useRef<{ mono: string; sans: string } | null>(null);
  const reduced = typeof window !== "undefined" && !!window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
  const frozen = !!connectionError && props.running;
  const timeRef = useRef(0);
  const pl = useLensRun({ progress, trace, packet, universe: scanUniverse, frozen }, timeRef);
  const short = name.length > 8 ? name.split(" ")[0] : name;

  // The canvas draws every frame from the latest of everything.
  const latest = useRef({ run: pl.run, clock: pl.clock, sel, short, still: frozen });
  useEffect(() => {
    latest.current = { run: pl.run, clock: pl.clock, sel, short, still: frozen || pl.run.stopped };
  }, [pl.run, pl.clock, sel, short, frozen]);
  useEffect(() => {
    let frameId = 0;
    let last = performance.now();
    const step = (now: number) => {
      const dt = Math.max(0, Math.min(0.1, (now - last) / 1000));
      last = now;
      const c = canvas.current;
      if (c && !document.hidden) {
        if (!memory.current) memory.current = newMemory();
        if (!fonts.current) {
          const css = getComputedStyle(c);
          fonts.current = { mono: css.getPropertyValue("--font-mono").trim() || "monospace", sans: css.getPropertyValue("--font-sans").trim() || "sans-serif" };
        }
        const now2 = latest.current;
        drawLens(
          c,
          {
            run: now2.run,
            clock: now2.clock,
            t: timeRef.current,
            dt: now2.still ? 0 : dt,
            sel: now2.sel,
            mx: pointer.current.x,
            my: pointer.current.y,
            reduced,
            mono: fonts.current.mono,
            sans: fonts.current.sans,
            short: now2.short,
          },
          memory.current,
        );
      }
      frameId = requestAnimationFrame(step);
    };
    frameId = requestAnimationFrame(step);
    return () => cancelAnimationFrame(frameId);
  }, [reduced]);
  const { run, clock: k, t, frame } = pl;

  // Fonts change the sprites: redraw names once they arrive.
  useEffect(() => {
    void document.fonts?.ready.then(() => memory.current?.sprites.clear());
  }, []);

  const hitBox = (e: { clientX: number; clientY: number; currentTarget: HTMLCanvasElement }) => {
    const b = e.currentTarget.getBoundingClientRect();
    const x = e.clientX - b.left,
      y = e.clientY - b.top;
    return memory.current?.boxes.find((q) => x >= q.x && x <= q.x + q.w && y >= q.y && y <= q.y + q.h) ?? null;
  };
  const onMove = (e: PointerEvent<HTMLCanvasElement>) => {
    const b = e.currentTarget.getBoundingClientRect();
    pointer.current = { x: e.clientX - b.left, y: e.clientY - b.top };
    e.currentTarget.style.cursor = hitBox(e) ? "pointer" : "";
  };
  const onClick = (e: MouseEvent<HTMLCanvasElement>) => {
    const hit = hitBox(e);
    setSel(hit ? (sel === hit.i ? null : hit.i) : null);
  };
  const onKey = (e: KeyboardEvent<HTMLElement>) => {
    if (e.code === "Space" && pl.replayable && !(e.target as HTMLElement).closest("button,input,a")) {
      e.preventDefault();
      pl.togglePlay();
    }
    if (e.key === "Escape") setSel(null);
  };

  const hasRun = !!progress && (progress.stages?.length ?? 0) > 0;
  const title = connectionError && props.running ? "Connection lost" : waiting && !hasRun ? "Starting the run" : !hasRun && !props.loading ? "No run to show yet" : !hasRun ? "Loading" : frame.title;
  const complete = run.status === "complete";
  const fallback = complete && isFallbackRun(trace, packet);
  const review = !!packet && frame.caption.review;
  const started = progress?.started_at ?? trace?.started_at;
  const classic = `${to.observatory(pid, undefined, mode)}${mode === "full" ? "?" : "&"}view=field`;
  const end = k.end;
  return (
    <section className="lens" aria-label={`${name} Analyze`} tabIndex={-1} onKeyDown={onKey}>
      <header className="lens-head">
        <a className="lens-back" href={to.commands(pid)} aria-label={`Return to ${name} commands`}>
          ← {name}
        </a>
        <span className="lens-mode">{MODE_LABEL[mode]}</span>
        <span className={`lens-state${props.failed ? " fault" : props.running ? " live" : ""}`}>{runStateWord(props, complete)}</span>
        {started ? (
          <time>{new Date(started).toLocaleString("en-US", { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" })}</time>
        ) : null}
        <span className="lens-sp" />
        {pl.replayable ? (
          <div className="lens-play">
            <button type="button" className="lens-btn" onClick={pl.togglePlay}>
              {pl.playing ? "Pause" : pl.atEnd ? "Replay" : "Play"}
            </button>
            <input
              type="range"
              min={0}
              max={Math.round(end)}
              step={1}
              value={Math.round(Math.min(t, end))}
              aria-label="Move through the run"
              onChange={(e) => pl.seek(Number(e.target.value))}
            />
            <span className="lens-tm">
              {fmtClock(Math.min(t, k.done))} of {fmtClock(k.done)}
            </span>
          </div>
        ) : null}
        <a className="lens-link" href={classic}>
          Classic View
        </a>
      </header>
      {hasRun ? (
        <div className="bpipe">
          {frame.pipeline.map((c, i) => (
            <button
              key={c.name}
              type="button"
              className={`bseg ${i < frame.pipelineAt ? "done" : i === frame.pipelineAt ? "now" : ""}`}
              disabled={!pl.replayable}
              aria-label={`Jump to ${c.name}`}
              onClick={() => {
                const jumps = [0, k.scored - 0.5, k.scored + 6.5, k.t0 - 0.5, k.decided - 0.5, k.done - 0.5];
                pl.seek(Math.max(0, jumps[i]));
                setSel(null);
                if (!pl.playing) pl.togglePlay();
              }}
            >
              <i>
                <em style={{ width: `${c.width.toFixed(1)}%` }} />
              </i>
              <span className="bn">
                <span>{c.name}</span>
                <span className="bt">{c.time}</span>
              </span>
              <span className="bv">
                <b>{c.value}</b> <small>{c.unit}</small>
              </span>
            </button>
          ))}
        </div>
      ) : null}
      {fallback ? <AnalysisFallbackNotice hasProposals={run.trades.length > 0} /> : null}
      <div className="lens-stage">
        <canvas ref={canvas} role="img" aria-label="The board of scored stocks by sector, the Portfolio Manager, the limits and the book" onPointerMove={onMove} onPointerLeave={() => (pointer.current = { x: null, y: null })} onClick={onClick} />
        <div className="lens-title">
          <b aria-live="polite">{title}</b>
        </div>
        <div className="lens-cap">
          {connectionError && props.running ? (
            <span role="alert">The screen stopped here because updates stopped arriving: {connectionError}</span>
          ) : sel != null && run.trades[sel] ? (
            selectedCaption(run.trades[sel])
          ) : hasRun ? (
            <CaptionText caption={frame.caption} />
          ) : !props.loading && !waiting ? (
            "Run Analyze from this desk and it will play here."
          ) : null}
          {review ? (
            <a className="lens-btn primary" href={to.review(pid, undefined, mode)}>
              Open Trade Review
            </a>
          ) : null}
          {props.failed || frame.stopped ? (
            <>
              {" "}
              <a className="lens-btn" href={classic}>
                See What Was Retained
              </a>
            </>
          ) : null}
        </div>
      </div>
    </section>
  );
}
