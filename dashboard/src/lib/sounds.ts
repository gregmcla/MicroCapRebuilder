/**
 * Orbital Control sound system.
 *
 * The app deliberately ships no audio assets: every cue is synthesized with
 * Web Audio so it is fast, private, and consistent. Audio is only unlocked by
 * a real user gesture, and one persisted mode governs both dashboard shells.
 */

export type SoundMode = "off" | "controls" | "analyze" | "full";
export type SoundChannel = "controls" | "analyze";

export type SoundCue =
  | "modeChange"
  | "drawerOpen"
  | "drawerClose"
  | "controlClick"
  | "approve"
  | "reject"
  | "arm"
  | "disarm"
  | "commit"
  | "success"
  | "error"
  | "emergency"
  | "analyzeIgnition"
  | "book"
  | "market"
  | "filters"
  | "factors"
  | "gravity"
  | "pmBegin"
  | "pmBurst"
  | "ticker"
  | "sellDecision"
  | "buyDecision"
  | "decisionLock"
  | "analyzeError"
  | "analyzeComplete"
  // Classic-shell aliases kept on the same engine and preference.
  | "tick"
  | "geiger"
  | "flare"
  | "update"
  | "scan"
  | "analyze"
  | "execute"
  | "scanComplete"
  | "milestone";

const STORAGE_KEY = "gscott-sound-mode";
const MODE_ORDER: SoundMode[] = ["off", "controls", "analyze", "full"];
const VALID_MODES = new Set<SoundMode>(MODE_ORDER);

function storedMode(): SoundMode {
  if (typeof window === "undefined") return "full";
  try {
    const stored = window.localStorage.getItem(STORAGE_KEY) as SoundMode | null;
    return stored && VALID_MODES.has(stored) ? stored : "full";
  } catch {
    return "full";
  }
}

let soundMode = storedMode();
const modeListeners = new Set<() => void>();

export const SOUND_MODE_LABEL: Record<SoundMode, string> = {
  off: "OFF",
  controls: "CONTROLS",
  analyze: "ANALYZE",
  full: "FULL",
};

export const SOUND_MODE_DESCRIPTION: Record<SoundMode, string> = {
  off: "All interface sound is muted.",
  controls: "Consequential controls only; Analyze remains silent.",
  analyze: "Observatory and analysis stages only; controls remain silent.",
  full: "Consequential controls and the full Analyze soundscape.",
};

export function getSoundMode(): SoundMode {
  return soundMode;
}

export function subscribeSoundMode(listener: () => void): () => void {
  modeListeners.add(listener);
  return () => modeListeners.delete(listener);
}

export function setSoundMode(mode: SoundMode): SoundMode {
  if (mode === soundMode) return mode;
  soundMode = mode;
  try {
    window.localStorage.setItem(STORAGE_KEY, mode);
  } catch {
    // A private browsing policy may deny storage; the in-memory setting still works.
  }
  modeListeners.forEach((listener) => listener());
  return mode;
}

export function cycleSoundMode(): SoundMode {
  const index = MODE_ORDER.indexOf(soundMode);
  return setSoundMode(MODE_ORDER[(index + 1) % MODE_ORDER.length]);
}

function modeAllows(channel: SoundChannel): boolean {
  return soundMode === "full" || soundMode === channel;
}

let audioContext: AudioContext | null = null;
let master: GainNode | null = null;
const lastPlayed = new Map<SoundCue, number>();

function hasActiveGesture(): boolean {
  if (typeof navigator === "undefined" || !("userActivation" in navigator)) return true;
  return navigator.userActivation.isActive;
}

function context(): AudioContext | null {
  if (typeof window === "undefined" || typeof AudioContext === "undefined") return null;
  // Do not create a suspended context from a polling effect. The first click
  // (Analyze, a decision, or the sound control) intentionally unlocks audio.
  if (!audioContext && !hasActiveGesture()) return null;
  if (!audioContext) {
    audioContext = new AudioContext();
    master = audioContext.createGain();
    master.gain.value = 0.16;
    master.connect(audioContext.destination);
  }
  if (audioContext.state === "suspended" && hasActiveGesture()) void audioContext.resume();
  return audioContext;
}

function tone(
  ac: AudioContext,
  frequency: number,
  start: number,
  duration: number,
  volume: number,
  type: OscillatorType = "sine",
  endFrequency?: number,
) {
  if (!master) return;
  const osc = ac.createOscillator();
  const gain = ac.createGain();
  osc.type = type;
  osc.frequency.setValueAtTime(Math.max(20, frequency), start);
  if (endFrequency) {
    osc.frequency.exponentialRampToValueAtTime(Math.max(20, endFrequency), start + duration);
  }
  gain.gain.setValueAtTime(0.0001, start);
  gain.gain.exponentialRampToValueAtTime(Math.max(0.0002, volume), start + 0.012);
  gain.gain.exponentialRampToValueAtTime(0.0001, start + duration);
  osc.connect(gain);
  gain.connect(master);
  osc.start(start);
  osc.stop(start + duration + 0.04);
}

function noise(
  ac: AudioContext,
  start: number,
  duration: number,
  volume: number,
  frequency: number,
  endFrequency = frequency,
  type: BiquadFilterType = "bandpass",
) {
  if (!master) return;
  const length = Math.max(1, Math.floor(ac.sampleRate * duration));
  const buffer = ac.createBuffer(1, length, ac.sampleRate);
  const samples = buffer.getChannelData(0);
  for (let i = 0; i < samples.length; i++) samples[i] = Math.random() * 2 - 1;
  const source = ac.createBufferSource();
  const filter = ac.createBiquadFilter();
  const gain = ac.createGain();
  source.buffer = buffer;
  filter.type = type;
  filter.frequency.setValueAtTime(frequency, start);
  filter.frequency.exponentialRampToValueAtTime(Math.max(20, endFrequency), start + duration);
  filter.Q.value = 1.8;
  gain.gain.setValueAtTime(0.0001, start);
  gain.gain.exponentialRampToValueAtTime(Math.max(0.0002, volume), start + 0.008);
  gain.gain.exponentialRampToValueAtTime(0.0001, start + duration);
  source.connect(filter);
  filter.connect(gain);
  gain.connect(master);
  source.start(start);
  source.stop(start + duration + 0.03);
}

function relay(ac: AudioContext, start: number, weight = 1) {
  noise(ac, start, 0.028, 0.18 * weight, 1450, 720, "bandpass");
  tone(ac, 128, start, 0.055, 0.17 * weight, "triangle", 84);
}

type CueDefinition = {
  channel: SoundChannel;
  minGap?: number;
  render: (ac: AudioContext, now: number) => void;
};

const cues: Record<SoundCue, CueDefinition> = {
  modeChange: {
    channel: "controls",
    render: (ac, t) => {
      relay(ac, t, 0.48);
      tone(ac, 330, t + 0.025, 0.16, 0.1, "sine", 440);
    },
  },
  drawerOpen: {
    channel: "controls",
    minGap: 90,
    render: (ac, t) => {
      relay(ac, t, 0.34);
      tone(ac, 220, t + 0.015, 0.1, 0.06, "sine", 294);
    },
  },
  drawerClose: {
    channel: "controls",
    minGap: 90,
    render: (ac, t) => {
      relay(ac, t, 0.3);
      tone(ac, 260, t + 0.012, 0.09, 0.05, "sine", 180);
    },
  },
  controlClick: {
    channel: "controls",
    minGap: 70,
    render: (ac, t) => relay(ac, t, 0.42),
  },
  approve: {
    channel: "controls",
    minGap: 70,
    render: (ac, t) => {
      relay(ac, t, 0.32);
      tone(ac, 294, t + 0.018, 0.2, 0.13, "sine", 440);
      tone(ac, 587, t + 0.07, 0.14, 0.045, "sine");
    },
  },
  reject: {
    channel: "controls",
    minGap: 70,
    render: (ac, t) => {
      relay(ac, t, 0.38);
      tone(ac, 246, t + 0.015, 0.18, 0.11, "triangle", 132);
    },
  },
  arm: {
    channel: "controls",
    render: (ac, t) => {
      relay(ac, t, 0.72);
      relay(ac, t + 0.07, 0.42);
      tone(ac, 88, t, 0.28, 0.2, "sine", 110);
    },
  },
  disarm: {
    channel: "controls",
    render: (ac, t) => {
      relay(ac, t, 0.45);
      tone(ac, 128, t, 0.18, 0.1, "sine", 72);
    },
  },
  commit: {
    channel: "controls",
    render: (ac, t) => {
      relay(ac, t, 1);
      tone(ac, 55, t, 0.48, 0.36, "sine", 82);
      tone(ac, 165, t + 0.11, 0.34, 0.12, "triangle", 220);
    },
  },
  success: {
    channel: "controls",
    render: (ac, t) => {
      tone(ac, 330, t, 0.38, 0.12, "sine");
      tone(ac, 494, t + 0.16, 0.5, 0.14, "sine");
      tone(ac, 165, t + 0.16, 0.55, 0.07, "sine");
    },
  },
  error: {
    channel: "controls",
    minGap: 400,
    render: (ac, t) => {
      tone(ac, 196, t, 0.18, 0.16, "sawtooth", 92);
      noise(ac, t + 0.16, 0.045, 0.16, 620, 260);
    },
  },
  emergency: {
    channel: "controls",
    minGap: 500,
    render: (ac, t) => {
      tone(ac, 82, t, 0.26, 0.24, "triangle");
      tone(ac, 82, t + 0.34, 0.32, 0.24, "triangle");
      relay(ac, t + 0.34, 0.48);
    },
  },
  analyzeIgnition: {
    channel: "analyze",
    render: (ac, t) => {
      relay(ac, t, 0.7);
      tone(ac, 48, t, 0.9, 0.3, "sine", 82);
      noise(ac, t + 0.04, 0.7, 0.1, 180, 1100, "bandpass");
      [147, 220, 330].forEach((frequency, i) =>
        tone(ac, frequency, t + 0.1 + i * 0.12, 0.36, 0.11 - i * 0.018, "sine"),
      );
    },
  },
  book: {
    channel: "analyze",
    render: (ac, t) => {
      tone(ac, 73, t, 0.48, 0.2, "sine");
      tone(ac, 110, t + 0.04, 0.42, 0.1, "triangle");
    },
  },
  market: {
    channel: "analyze",
    render: (ac, t) => {
      noise(ac, t, 0.85, 0.09, 160, 1280, "bandpass");
      tone(ac, 98, t + 0.04, 0.75, 0.12, "sine", 196);
    },
  },
  filters: {
    channel: "analyze",
    render: (ac, t) => {
      [659, 523, 392, 294].forEach((frequency, i) => {
        tone(ac, frequency, t + i * 0.085, 0.17, 0.075 - i * 0.008, "triangle");
        noise(ac, t + i * 0.085, 0.035, 0.045, frequency * 1.7, frequency);
      });
    },
  },
  factors: {
    channel: "analyze",
    render: (ac, t) => {
      tone(ac, 196, t, 0.44, 0.11, "sine", 294);
      tone(ac, 294, t + 0.12, 0.42, 0.1, "sine", 440);
      noise(ac, t, 0.4, 0.05, 420, 2100);
    },
  },
  gravity: {
    channel: "analyze",
    render: (ac, t) => {
      tone(ac, 64, t, 0.65, 0.18, "sine", 52);
      tone(ac, 128, t + 0.08, 0.45, 0.08, "triangle", 104);
    },
  },
  pmBegin: {
    channel: "analyze",
    render: (ac, t) => {
      relay(ac, t, 0.26);
      relay(ac, t + 0.08, 0.2);
      noise(ac, t + 0.03, 0.42, 0.035, 540, 1160);
      tone(ac, 185, t + 0.05, 0.4, 0.07, "sine");
    },
  },
  pmBurst: {
    channel: "analyze",
    minGap: 1150,
    render: (ac, t) => {
      noise(ac, t, 0.075, 0.05, 720, 1260);
      relay(ac, t + 0.018, 0.14);
    },
  },
  ticker: {
    channel: "analyze",
    minGap: 800,
    render: (ac, t) => {
      tone(ac, 880, t, 0.16, 0.07, "sine");
      tone(ac, 1320, t + 0.035, 0.13, 0.035, "sine");
    },
  },
  sellDecision: {
    channel: "analyze",
    minGap: 220,
    render: (ac, t) => tone(ac, 246, t, 0.26, 0.1, "triangle", 110),
  },
  buyDecision: {
    channel: "analyze",
    minGap: 220,
    render: (ac, t) => tone(ac, 196, t, 0.28, 0.1, "sine", 392),
  },
  decisionLock: {
    channel: "analyze",
    render: (ac, t) => {
      relay(ac, t, 0.84);
      tone(ac, 58, t, 0.55, 0.28, "sine", 82);
      tone(ac, 174, t + 0.08, 0.4, 0.09, "triangle");
    },
  },
  analyzeError: {
    channel: "analyze",
    minGap: 400,
    render: (ac, t) => cues.error.render(ac, t),
  },
  analyzeComplete: {
    channel: "analyze",
    minGap: 800,
    render: (ac, t) => {
      [110, 165, 220, 330].forEach((frequency, i) =>
        tone(ac, frequency, t + i * 0.11, 0.58, 0.12 - i * 0.012, "sine"),
      );
      tone(ac, 55, t + 0.34, 0.82, 0.16, "sine");
      noise(ac, t + 0.31, 0.42, 0.04, 420, 1800);
    },
  },
  tick: {
    channel: "analyze",
    minGap: 180,
    render: (ac, t) => tone(ac, 740, t, 0.075, 0.05, "sine", 620),
  },
  geiger: {
    channel: "analyze",
    minGap: 130,
    render: (ac, t) => relay(ac, t, 0.1),
  },
  flare: {
    channel: "analyze",
    minGap: 380,
    render: (ac, t) => {
      tone(ac, 784, t, 0.15, 0.065, "sine");
      tone(ac, 1175, t + 0.03, 0.11, 0.028, "sine");
    },
  },
  update: {
    channel: "controls",
    render: (ac, t) => {
      relay(ac, t, 0.42);
      noise(ac, t + 0.025, 0.24, 0.075, 360, 1800);
      tone(ac, 330, t + 0.1, 0.2, 0.07, "sine", 440);
    },
  },
  scan: {
    channel: "controls",
    render: (ac, t) => {
      tone(ac, 58, t, 0.38, 0.22, "sine");
      tone(ac, 147, t + 0.04, 0.44, 0.1, "sine", 330);
      noise(ac, t + 0.04, 0.34, 0.055, 260, 980);
    },
  },
  analyze: {
    channel: "analyze",
    render: (ac, t) => cues.analyzeIgnition.render(ac, t),
  },
  execute: {
    channel: "controls",
    render: (ac, t) => cues.commit.render(ac, t),
  },
  scanComplete: {
    channel: "controls",
    minGap: 800,
    render: (ac, t) => {
      tone(ac, 220, t, 0.3, 0.1, "sine");
      tone(ac, 330, t + 0.14, 0.4, 0.1, "sine");
      relay(ac, t + 0.12, 0.25);
    },
  },
  milestone: {
    channel: "controls",
    minGap: 1200,
    render: (ac, t) => cues.success.render(ac, t),
  },
};

function renderCue(cue: SoundCue, force = false): boolean {
  const definition = cues[cue];
  if (!force && !modeAllows(definition.channel)) return false;
  const nowMs = performance.now();
  const previous = lastPlayed.get(cue) ?? -Infinity;
  if (nowMs - previous < (definition.minGap ?? 0)) return false;
  const ac = context();
  if (!ac) return false;
  lastPlayed.set(cue, nowMs);
  definition.render(ac, ac.currentTime + 0.006);
  return true;
}

export function play(cue: SoundCue): boolean {
  try {
    return renderCue(cue);
  } catch (error) {
    console.debug("[sounds] playback skipped:", error);
    return false;
  }
}

/** A short preview when the operator selects a non-muted mode. */
export function previewSoundMode(mode: SoundMode): void {
  if (mode === "off") return;
  try {
    renderCue("modeChange", true);
  } catch (error) {
    console.debug("[sounds] mode preview skipped:", error);
  }
}
