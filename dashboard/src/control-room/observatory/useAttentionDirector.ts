import { useEffect, useMemo, useRef, useState } from "react";
import {
  freshNarrative,
  narrativeBeats,
  type AttentionBeat,
} from "./attentionModel";

interface Capture {
  run: string;
  beats: AttentionBeat[];
}
function readCapture(key: string, run: string): AttentionBeat[] {
  try {
    const saved: Capture = JSON.parse(sessionStorage.getItem(key) ?? "null");
    return saved?.run === run && Array.isArray(saved.beats)
      ? saved.beats
          .filter(
            (b) =>
              typeof b.text === "string" &&
              Array.isArray(b.tickers) &&
              b.tickers.every((t) => typeof t === "string") &&
              Number.isFinite(b.at) &&
              Number.isFinite(b.id),
          )
          .slice(-160)
      : [];
  } catch {
    return [];
  }
}

export function useAttentionDirector({
  text,
  knownKey,
  run,
  storageKey,
  live,
  enabled,
  autoPlay,
}: {
  text: string;
  knownKey: string;
  run: string;
  storageKey: string;
  live: boolean;
  enabled: boolean;
  autoPlay: boolean;
}) {
  const known = useMemo(() => knownKey.split("|"), [knownKey]);
  const [captured, setCaptured] = useState<AttentionBeat[]>(() =>
    readCapture(storageKey, run),
  );
  const [liveBeat, setLiveBeat] = useState<AttentionBeat | null>(null);
  const [history, setHistory] = useState<AttentionBeat[]>([]);
  const [player, setPlayer] = useState({
    index: -1,
    playing: false,
    done: false,
  });
  const [clock, setClock] = useState(0);
  const prior = useRef("");
  const latest = useRef<AttentionBeat | null>(null);
  const serial = useRef(captured.at(-1)?.id ?? 0);
  const previousAuto = useRef(false);
  const script = useMemo(
    () => (captured.length > 1 ? captured : narrativeBeats(text, known)),
    [captured, text, known],
  );
  const timed = captured.length > 1;

  useEffect(() => {
    if (!live || !text || prior.current === text) return;
    const incoming = freshNarrative(prior.current, text, known);
    const at = Date.now();
    const frame = requestAnimationFrame(() => {
      prior.current = text;
      if (!incoming.length) return;
      const batch = incoming.map((sentence) => {
        const old = latest.current;
        const extension =
          old &&
          sentence.text.length > old.text.length &&
          sentence.text.startsWith(old.text) &&
          old.tickers.join() === sentence.tickers.join();
        const beat = {
          ...sentence,
          id: extension ? old.id : ++serial.current,
          at,
        };
        latest.current = beat;
        return beat;
      });
      setClock(at);
      setLiveBeat(batch.at(-1)!);
      setCaptured((old) => {
        const merged = [...old];
        for (const beat of batch) {
          const index = merged.findIndex((b) => b.id === beat.id);
          // Sentence extensions update the text, preserving its first receipt.
          if (index >= 0) merged[index] = { ...beat, at: merged[index].at };
          else merged.push(beat);
        }
        return merged.slice(-160);
      });
      setHistory((old) =>
        [
          ...old.filter((b) => !batch.some((n) => n.id === b.id)),
          ...batch,
        ].slice(-6),
      );
    });
    return () => cancelAnimationFrame(frame);
  }, [live, text, known]);

  useEffect(() => {
    if (!captured.length) return;
    try {
      sessionStorage.setItem(
        storageKey,
        JSON.stringify({ run, beats: captured }),
      );
    } catch {
      /* Optional per-tab replay storage. */
    }
  }, [captured, run, storageKey]);
  useEffect(() => {
    if (!live) return;
    const timer = setInterval(() => setClock(Date.now()), 500);
    return () => clearInterval(timer);
  }, [live]);
  useEffect(() => {
    const shouldStart = autoPlay && !previousAuto.current;
    previousAuto.current = autoPlay;
    if (!shouldStart) return;
    const frame = requestAnimationFrame(() =>
      setPlayer({
        index: 0,
        playing: script.length > 0,
        done: script.length === 0,
      }),
    );
    return () => cancelAnimationFrame(frame);
  }, [autoPlay, script.length]);
  useEffect(() => {
    if (!player.playing) return;
    const current = script[player.index];
    const next = script[player.index + 1];
    const duration =
      timed && next
        ? Math.max(300, next.at - (current?.at ?? 0))
        : Math.min(6500, Math.max(3000, (current?.text.length ?? 0) * 23));
    const timer = setTimeout(
      () =>
        setPlayer((old) =>
          old.index + 1 >= script.length
            ? { ...old, playing: false, done: true, index: -1 }
            : { ...old, index: old.index + 1 },
        ),
      duration,
    );
    return () => clearTimeout(timer);
  }, [player, script, timed]);

  const viewing = !live && player.index >= 0 && !player.done;
  const beat = enabled
    ? live
      ? liveBeat && clock - liveBeat.at < 9500
        ? liveBeat
        : null
      : viewing
        ? (script[player.index] ?? null)
        : null
    : null;
  const recent = live
    ? history.filter((b) => clock - b.at < 35000 && b.id !== beat?.id)
    : viewing
      ? script.slice(Math.max(0, player.index - 3), player.index)
      : [];
  return {
    beat,
    recent,
    playing: player.playing,
    viewing,
    done: player.done,
    available: script.length > 0,
    label: live
      ? "Live PM mention"
      : timed
        ? "Captured mentions · observed timing"
        : "Recorded text · paced playback",
    progress: viewing ? `${player.index + 1} / ${script.length}` : "",
    toggle: () =>
      setPlayer((old) =>
        old.playing
          ? { ...old, playing: false }
          : {
              index: old.index < 0 ? 0 : old.index,
              playing: true,
              done: false,
            },
      ),
    stop: () => setPlayer({ index: -1, playing: false, done: true }),
  };
}
