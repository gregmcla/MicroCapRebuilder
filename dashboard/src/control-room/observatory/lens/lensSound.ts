/** Sound for The Lens. No hum or background of any kind: silence, then one short
 *  note for one thing that just became visible. Behind the existing Sound control. */

import { getSoundMode } from "../../../lib/sounds";
import type { LensClock, LensRun } from "./lensModel";

const SCALE = [392, 440, 523.25, 587.33, 659.25, 783.99, 880, 1046.5];

/** [Hz, seconds, volume, delay] */
export type LensNote = [number, number, number, number];

/** Every sound, when it plays, and what it is. Pitch climbs as the book fills. */
export function lensCues(run: LensRun, c: LensClock): { at: number; notes: LensNote[] }[] {
  const cues: { at: number; notes: LensNote[] }[] = [];
  cues.push({ at: c.scored, notes: [[392, 0.22, 0.1, 0], [587.33, 0.28, 0.1, 0.09]] });
  cues.push({ at: c.t0, notes: [[293.66, 0.3, 0.1, 0]] });
  for (const x of c.thoughts) cues.push({ at: x[1], notes: [[1174.66, 0.06, 0.025, 0]] });
  run.trades.forEach((tr, i) => {
    cues.push({ at: c.arriveAt(i), notes: [[SCALE[Math.min(i, SCALE.length - 1)], 0.34, 0.14, 0]] });
    if (tr.state !== "rejected") cues.push({ at: c.passAt(i) + 1, notes: [[987.77, 0.12, 0.05, 0], [1318.51, 0.2, 0.06, 0.05]] });
  });
  if (run.trades.length) {
    cues.push({
      at: c.passAt(run.trades.length - 1) + 2,
      notes: [[523.25, 0.7, 0.09, 0], [659.25, 0.7, 0.08, 0.07], [783.99, 0.8, 0.08, 0.14]],
    });
  }
  return cues.filter((x) => Number.isFinite(x.at));
}

let audio: AudioContext | null = null;
let out: GainNode | null = null;

function ensure(): AudioContext | null {
  if (audio) return audio;
  const AC = window.AudioContext as typeof AudioContext | undefined;
  if (!AC) return null;
  audio = new AC();
  const comp = audio.createDynamicsCompressor();
  out = audio.createGain();
  out.gain.value = 0.6;
  out.connect(comp);
  comp.connect(audio.destination);
  return audio;
}

function note([freq, dur, vol, delay]: LensNote) {
  const a = ensure();
  if (!a || !out) return;
  if (a.state === "suspended") void a.resume();
  const start = a.currentTime + delay;
  const o = a.createOscillator();
  const g = a.createGain();
  o.type = "sine";
  o.frequency.value = freq;
  g.gain.setValueAtTime(0, start);
  g.gain.linearRampToValueAtTime(vol, start + 0.006);
  g.gain.exponentialRampToValueAtTime(0.0001, start + dur);
  o.connect(g);
  g.connect(out);
  o.start(start);
  o.stop(start + dur + 0.02);
}

/** Plays what moved past between two frames, only while time runs forward normally. */
export function lensSoundStep(run: LensRun, c: LensClock, prev: number, t: number, running: boolean) {
  if (!running || t <= prev || t - prev > 6) return;
  const mode = getSoundMode();
  if (mode !== "analyze" && mode !== "full") return;
  for (const cue of lensCues(run, c)) {
    if (cue.at > prev && cue.at <= t) cue.notes.forEach(note);
  }
}
