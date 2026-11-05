/** Turns the documents into a run and keeps its time. A live run keeps the run's own
 *  time; a run seen finishing stays on that clock; a recorded run opens at its end and
 *  replays only when asked. */

import { useEffect, useMemo, useRef, useState, type RefObject } from "react";
import type { AnalyzeProgressDoc } from "../../../lib/api";
import type { DecisionTraceDoc, PendingSlot } from "../../lib/types";
import { buildRun, frameAt, LiveClock, replayClock, speedAt, type LensClock, type LensFrame, type LensRun } from "./lensModel";
import { lensSoundStep } from "./lensSound";

const EMPTY: AnalyzeProgressDoc = { status: "idle", stages: [] };

export interface LensRunInput {
  progress?: AnalyzeProgressDoc;
  trace?: DecisionTraceDoc;
  packet?: PendingSlot;
  universe?: number | null;
  /** The connection is lost: time and motion stop, nothing pretends to continue. */
  frozen: boolean;
}

export interface LensPlayer {
  run: LensRun;
  clock: LensClock;
  t: number;
  frame: LensFrame;
  replayable: boolean;
  playing: boolean;
  atEnd: boolean;
  togglePlay(): void;
  seek(t: number): void;
}

/** A replay starts shortly before scoring ends: the wait before it is not worth watching. */
const replayStart = (c: LensClock) => Math.max(0, c.scored - Math.min(25, c.scored * 0.6));

/** `timeRef` always holds the exact time, for anything drawing every frame. */
export function useLensRun(input: LensRunInput, timeRef: RefObject<number>): LensPlayer {
  const { progress, trace, packet, universe, frozen } = input;
  const doc = progress ?? EMPTY;
  const run = useMemo(() => buildRun(doc, trace, packet, { universe }), [doc, trace, packet, universe]);
  const elapsed = (doc.elapsed_ms ?? 0) / 1000;

  // Once a run has been seen live it stays on the live clock through its finish.
  const [seenLive, setSeenLive] = useState(run.live);
  if (run.live && !seenLive) setSeenLive(true);
  const useLive = seenLive || run.live;
  const [live, setLive] = useState(() => {
    const c = new LiveClock();
    c.observe(run, elapsed);
    return { run, clock: c };
  });
  if (useLive && live.run !== run) {
    const c = live.clock.clone();
    c.observe(run, elapsed);
    setLive({ run, clock: c });
  }
  const clock: LensClock = useLive ? live.clock : replayClock(run);

  const replayable = !useLive && !run.stopped && run.status === "complete";
  const [t, setT] = useState(() => (useLive || run.stopped ? elapsed : Number.isFinite(clock.end) ? clock.end : 0));
  const [playing, setPlaying] = useState(false);
  const [seekTo, setSeekTo] = useState<{ t: number } | null>(null);
  const anchor = useRef({ t: elapsed, wall: 0 });

  useEffect(() => {
    if (useLive) anchor.current = { t: Math.max(elapsed, timeRef.current), wall: performance.now() };
  }, [doc, useLive, elapsed, timeRef]);

  useEffect(() => {
    if (seekTo) timeRef.current = seekTo.t;
  }, [seekTo, timeRef]);

  // A tab that was hidden jumps to the true state when it returns.
  useEffect(() => {
    const onVisible = () => {
      if (!document.hidden) return;
      setLive((s) => {
        const c = s.clock.clone();
        c.skipQueue();
        return { run: s.run, clock: c };
      });
    };
    document.addEventListener("visibilitychange", onVisible);
    return () => document.removeEventListener("visibilitychange", onVisible);
  }, []);

  useEffect(() => {
    if (!timeRef.current) timeRef.current = t;
    // The first frame only reads the time; `t` keeps following from here.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    let frameId = 0;
    let last = performance.now();
    let lastPaint = 0;
    let before = timeRef.current;
    const step = (now: number) => {
      const dt = Math.max(0, Math.min(0.1, (now - last) / 1000));
      last = now;
      if (!frozen && !run.stopped) {
        if (useLive) {
          if (anchor.current.wall) timeRef.current = Math.max(timeRef.current, anchor.current.t + (now - anchor.current.wall) / 1000);
        } else if (playing) {
          timeRef.current += dt * speedAt(run, timeRef.current, clock);
          if (timeRef.current >= clock.end) {
            timeRef.current = clock.end;
            setPlaying(false);
          }
        }
      }
      lensSoundStep(run, clock, before, timeRef.current, useLive || playing);
      before = timeRef.current;
      if (now - lastPaint > 110) {
        lastPaint = now;
        setT(timeRef.current);
      }
      frameId = requestAnimationFrame(step);
    };
    frameId = requestAnimationFrame(step);
    return () => cancelAnimationFrame(frameId);
  }, [run, clock, useLive, playing, frozen, timeRef]);

  const seek = (next: number) => {
    setSeekTo({ t: next });
    setT(next);
  };
  const atEnd = t >= clock.end - 0.01;
  const togglePlay = () => {
    if (!replayable) return;
    if (!playing && atEnd) seek(replayStart(clock));
    setPlaying((p) => !p);
  };
  const frame = useMemo(() => frameAt(run, t, clock), [run, t, clock]);
  return { run, clock, t, frame, replayable, playing, atEnd, togglePlay, seek };
}
