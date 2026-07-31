#!/usr/bin/env python3
"""
Analysis progress channel — the honest event stream behind the loading screen.

Design law (Analysis Theater, 2026-07-05): nothing shown during an analyze
wait may be fiction. This module gives the pipeline a place to report what is
ACTUALLY happening — each stage with its real payload (position counts,
candidate counts, prompt size, live thinking summaries) — and gives any
renderer (dashboard overlay, `mcr analyze` terminal feed) one file to read.

Mechanics:
- One JSON file per (portfolio, mode): data/portfolios/{pid}/.analyze_progress{suffix}.json
- Atomic tmp+replace on every emit; pollers never see a torn file.
- A contextvar carries the active emitter so deep pipeline code
  (ai_allocator) can emit without any parameter threading. All emit calls
  are no-ops when no emitter is active (CLI paths, tests) and NEVER raise —
  a progress bug must not break an analyze.
- Typical-duration percentiles are computed from the portfolio's own recent
  decision traces at run start, so the "elapsed vs typical" track is
  self-calibrating truth, not a made-up estimate.
"""
import contextvars
import json
import time
from datetime import datetime
from pathlib import Path
from typing import Optional

DATA_DIR = Path(__file__).resolve().parent.parent / "data"

# Bound the live thinking transcript kept in the file — pollers re-read the
# whole file every ~500ms, so keep it cheap.
MAX_THINKING_CHARS = 6000

_MODE_SUFFIX = {"full": "", "buys_only": ".buys", "sells_only": ".sells"}

_current: contextvars.ContextVar = contextvars.ContextVar("analysis_progress", default=None)


def progress_path(portfolio_id: str, mode: str = "full") -> Path:
    suffix = _MODE_SUFFIX.get(mode, "")
    return DATA_DIR / "portfolios" / portfolio_id / f".analyze_progress{suffix}.json"


def _typical_call_ms(portfolio_id: str, limit: int = 15) -> Optional[dict]:
    """p25/p50/p75/p90 of recent allocator-call durations from this
    portfolio's own decision traces. None when there's no history yet."""
    try:
        ddir = DATA_DIR / "portfolios" / portfolio_id / "decisions"
        if not ddir.is_dir():
            return None
        files = sorted(
            (f for f in ddir.glob(f"{portfolio_id}_*.json")),
            key=lambda f: f.stat().st_mtime,
            reverse=True,
        )[:limit]
        durations = []
        for f in files:
            try:
                trace = json.loads(f.read_text())
            except Exception:
                continue
            stack = [trace]
            while stack:
                node = stack.pop()
                if isinstance(node, dict):
                    if node.get("step_name") == "ai_allocator_call" and node.get("duration_ms"):
                        durations.append(int(node["duration_ms"]))
                    stack.extend(node.values())
                elif isinstance(node, list):
                    stack.extend(node)
        if len(durations) < 3:
            return None
        durations.sort()

        def pct(p):
            return durations[min(len(durations) - 1, int(p * len(durations)))]

        return {"p25": pct(0.25), "p50": pct(0.50), "p75": pct(0.75), "p90": pct(0.90),
                "n": len(durations)}
    except Exception:
        return None


class ProgressEmitter:
    """Writes the per-run progress file. Every public method is exception-proof."""

    def __init__(self, portfolio_id: str, mode: str = "full"):
        self.portfolio_id = portfolio_id
        self.mode = mode
        self.path = progress_path(portfolio_id, mode)
        self.started = time.time()
        # Ghost rings: carry the PREVIOUS run's candidate set forward before
        # this run overwrites the file — real memory of who was in the sky
        # last time, so churn (fell out / persisted) is visible, not implied.
        previous = None
        try:
            old = json.loads(self.path.read_text())
            for s in reversed(old.get("stages") or []):
                p = s.get("payload") or {}
                cast = p.get("cast") if s.get("name") == "scored" else None
                if cast is not None:
                    previous = {
                        "started_at": old.get("started_at"),
                        "candidates": [c.get("t") for c in cast if c.get("t")][:300],
                    }
                    break
        except Exception:
            previous = None
        self.doc = {
            "portfolio_id": portfolio_id,
            "mode": mode,
            "status": "running",
            # Milliseconds let the UI distinguish a just-launched run from the
            # previous completed progress document during the navigation race.
            "started_at": datetime.now().isoformat(timespec="milliseconds"),
            "typical_call_ms": _typical_call_ms(portfolio_id),
            "stages": [],
            "thinking": "",
            "output_chars": 0,
            "counters": {},
            "previous": previous,
        }
        self._flush()

    # ── internals ────────────────────────────────────────────────────────────

    _FLUSH_MIN_INTERVAL = 0.4  # streaming deltas arrive fast; pollers read at ~500ms

    def _flush(self, force: bool = True) -> None:
        try:
            now = time.time()
            if not force and (now - getattr(self, "_last_flush", 0.0)) < self._FLUSH_MIN_INTERVAL:
                return  # doc is updated in memory; next flush carries it
            self._last_flush = now
            self.doc["elapsed_ms"] = int((now - self.started) * 1000)
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_name(self.path.name + ".tmp")
            tmp.write_text(json.dumps(self.doc))
            tmp.replace(self.path)
        except Exception:
            pass  # progress must never break the pipeline

    # ── stage API ────────────────────────────────────────────────────────────

    def stage(self, name: str, **payload) -> None:
        """Mark a stage complete (or, by convention, started for long stages)."""
        try:
            self.doc["stages"].append({
                "name": name,
                "at_ms": int((time.time() - self.started) * 1000),
                "payload": payload or {},
            })
            self._flush()
        except Exception:
            pass

    def thinking_chunk(self, text: str) -> None:
        """Append live reasoning-summary text (bounded, tail kept)."""
        try:
            if not text:
                return
            combined = (self.doc.get("thinking") or "") + text
            if len(combined) > MAX_THINKING_CHARS:
                combined = combined[-MAX_THINKING_CHARS:]
            self.doc["thinking"] = combined
            self._flush(force=False)
        except Exception:
            pass

    def counter(self, name: str, current: int, total: Optional[int] = None) -> None:
        """Live X-of-Y progress within a long stage (e.g. scan scoring).

        Unlike stage(), repeated updates overwrite in place — the doc carries
        only the latest value, and flushes ride the same throttle as the
        thinking stream so a hot loop stays cheap.
        """
        try:
            counters = self.doc.setdefault("counters", {})
            counters[name] = {
                "current": int(current),
                "total": None if total is None else int(total),
            }
            self._flush(force=False)
        except Exception:
            pass

    def output_progress(self, chars: int) -> None:
        """Running count of response characters generated so far."""
        try:
            self.doc["output_chars"] = int(chars)
            self._flush(force=False)
        except Exception:
            pass

    def done(self, **payload) -> None:
        try:
            self.doc["status"] = "complete"
            self.stage("done", **payload)
        except Exception:
            pass

    def failed(self, error: str) -> None:
        try:
            self.doc["status"] = "failed"
            self.stage("failed", error=str(error)[:300])
        except Exception:
            pass


# ── contextvar plumbing (deep code emits without parameter threading) ────────


def activate(portfolio_id: str, mode: str = "full") -> tuple:
    """Create + register an emitter. Returns (emitter, token) for deactivate."""
    emitter = ProgressEmitter(portfolio_id, mode)
    token = _current.set(emitter)
    return emitter, token


def deactivate(token) -> None:
    try:
        _current.reset(token)
    except Exception:
        pass


def emit_stage(name: str, **payload) -> None:
    """Stage emit from anywhere in the pipeline. No-op without an active run."""
    em = _current.get()
    if em is not None:
        em.stage(name, **payload)


def emit_thinking(text: str) -> None:
    em = _current.get()
    if em is not None:
        em.thinking_chunk(text)


def emit_counter(name: str, current: int, total: Optional[int] = None) -> None:
    em = _current.get()
    if em is not None:
        em.counter(name, current, total)


def emit_output_progress(chars: int) -> None:
    em = _current.get()
    if em is not None:
        em.output_progress(chars)


def read_progress(portfolio_id: str, mode: str = "full") -> Optional[dict]:
    """Current progress doc, or None when no run has ever been recorded."""
    p = progress_path(portfolio_id, mode)
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text())
    except Exception:
        return None
