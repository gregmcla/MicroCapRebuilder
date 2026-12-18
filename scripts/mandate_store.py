#!/usr/bin/env python3
"""Mandate gate storage: per-desk verdicts, overrides, spend and pass status.

Every file lives in the desk's own directory (`data/portfolios/{id}/`) and is
covered by the existing `data/portfolios/*/*.jsonl` / `*.json` ignore rules.
Paths resolve per call from `MCR_DATA_DIR`, never from a module constant (the
ScoreStore isolation lesson).

Files:
  mandate_verdicts.jsonl   append-only; latest line per (dna_hash, ticker) wins
  mandate_overrides.jsonl  append-only Greg events (in | out | clear)
  mandate_spend.jsonl      one line per paid request batch
  mandate_pass.json        status of the last full pass
  mandate_shadow.json      what a shadow-mode scan would have built

Locks: `.mandate.lock` serialises appends and compaction; `.mandate-pass.lock`
is held for the whole of a full pass (separate, so a pass never blocks scan
appends between batches).

Reading never raises. A corrupt verdict file is moved aside and reads as "no
verdicts", which the gate turns into "keep the board" (the telemetry-can-500
lesson).
"""
import fcntl
import json
import logging
import os
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Iterator, Literal, Optional

from cache_layer import CacheLogger, cache_key

log = logging.getLogger(__name__)
_cache_log = CacheLogger("mandate_verdicts")

VERDICTS = ("in", "out", "borderline")
BASES = ("description", "name_only")
VERDICT_KEYS = ("dna_hash", "ticker", "verdict", "reason", "basis", "facts_hash",
                "prompt_version", "model", "judged_at")
OVERRIDE_ACTIONS = ("in", "out", "clear")
SPEND_KINDS = ("scan", "pass", "one")

COMPACT_MIN_LINES = 2000
COMPACT_RATIO = 4
KEEP_HASHES = 5


# ── paths ─────────────────────────────────────────────────────────────────────

def desk_dir(pid: str) -> Path:
    root = Path(os.environ.get("MCR_DATA_DIR") or (Path(__file__).resolve().parent.parent / "data"))
    return root / "portfolios" / pid


def verdicts_path(pid: str) -> Path:
    return desk_dir(pid) / "mandate_verdicts.jsonl"


def overrides_path(pid: str) -> Path:
    return desk_dir(pid) / "mandate_overrides.jsonl"


def spend_path(pid: str) -> Path:
    return desk_dir(pid) / "mandate_spend.jsonl"


def pass_status_path(pid: str) -> Path:
    return desk_dir(pid) / "mandate_pass.json"


def shadow_path(pid: str) -> Path:
    return desk_dir(pid) / "mandate_shadow.json"


def pass_lock_path(pid: str) -> Path:
    return desk_dir(pid) / ".mandate-pass.lock"


def _lock_path(pid: str) -> Path:
    return desk_dir(pid) / ".mandate.lock"


# ── hashes ────────────────────────────────────────────────────────────────────

def dna_hash(dna: str) -> str:
    """Hash of the DNA with whitespace normalised: a re-wrap is not an edit."""
    return cache_key(" ".join((dna or "").split()))


def facts_hash(facts: dict) -> str:
    return cache_key({"name": facts.get("name", ""), "industry": facts.get("industry", ""),
                      "summary": facts.get("summary", "")})


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


# ── locks ─────────────────────────────────────────────────────────────────────

@contextmanager
def store_lock(pid: str) -> Iterator[None]:
    path = _lock_path(pid)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as fh:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


def pass_running(pid: str) -> bool:
    """True while another holder has the pass lock (non-blocking probe)."""
    path = pass_lock_path(pid)
    if not path.exists():
        return False
    with path.open("a") as fh:
        try:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        return False


# ── json helpers ──────────────────────────────────────────────────────────────

def read_json(path: Path) -> Optional[dict]:
    """Parsed object, or None when absent/unreadable/not an object. Never raises."""
    try:
        doc = json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return None
    return doc if isinstance(doc, dict) else None


def write_json_atomic(path: Path, doc: dict) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as fh:
            fh.write(json.dumps(doc, default=str))
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


def _append_lines(path: Path, lines: list) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = "".join(json.dumps(line, default=str) + "\n" for line in lines)
    with path.open("a") as fh:
        fh.write(payload)
        fh.flush()
        os.fsync(fh.fileno())


# ── verdicts ──────────────────────────────────────────────────────────────────

def _validate_verdict_row(row: dict) -> None:
    if not isinstance(row, dict):
        raise ValueError("verdict row must be an object")
    missing = [k for k in VERDICT_KEYS if k not in row]
    if missing:
        raise ValueError(f"verdict row missing {missing}")
    if row["verdict"] not in VERDICTS:
        raise ValueError(f"verdict {row['verdict']!r} not in {VERDICTS}")
    if row["basis"] not in BASES:
        raise ValueError(f"basis {row['basis']!r} not in {BASES}")
    t = row["ticker"]
    if not isinstance(t, str) or not t or t != t.strip().upper():
        raise ValueError(f"ticker {t!r} must be a non-empty upper-case string")
    if not isinstance(row["reason"], str) or not row["reason"].strip():
        raise ValueError("verdict reason must be a non-empty string")
    for key in ("dna_hash", "facts_hash", "judged_at"):
        if not isinstance(row[key], str) or not row[key]:
            raise ValueError(f"{key} must be a non-empty string")


def append_verdicts(pid: str, rows: list) -> int:
    """Validate every row, then append them under the lock in one write.

    Raises ValueError before writing anything if any row is invalid, so a bad
    row can never leave a half-written batch.
    """
    for row in rows:
        _validate_verdict_row(row)
    if not rows:
        return 0
    clean = [{k: row[k] for k in VERDICT_KEYS} for row in rows]
    with store_lock(pid):
        _append_lines(verdicts_path(pid), clean)
        _maybe_compact_locked(pid)
    return len(clean)


@dataclass
class Loaded:
    by_ticker: dict
    error: Optional[str] = None


def _read_verdict_lines(path: Path) -> list:
    """Every line as a dict; raises ValueError/OSError on anything unreadable."""
    rows = []
    with path.open() as fh:
        for raw in fh:
            raw = raw.strip()
            if not raw:
                continue
            row = json.loads(raw)
            if not isinstance(row, dict):
                raise ValueError("verdict line is not an object")
            rows.append(row)
    return rows


def _move_aside_locked(path: Path) -> None:
    stamp = datetime.now().strftime("%Y%m%dT%H%M%S")
    target = path.with_name(f"mandate_verdicts.corrupt-{stamp}.jsonl")
    n = 0
    while target.exists():
        n += 1
        target = path.with_name(f"mandate_verdicts.corrupt-{stamp}-{n}.jsonl")
    os.replace(path, target)


def load_verdicts(pid: str, dna: str) -> Loaded:
    """Latest line per ticker for DNA hash `dna`. Never raises.

    An unreadable file (or any line that is not a JSON object) is moved aside
    under the lock and reads as no verdicts with `error` set.
    """
    path = verdicts_path(pid)
    if not path.exists():
        _cache_log.miss(dna, reason="no_file")
        return Loaded({}, None)
    try:
        rows = _read_verdict_lines(path)
    except (OSError, ValueError) as exc:
        log.error("mandate verdict file for %s unreadable (%s); moving aside", pid, exc)
        try:
            with store_lock(pid):
                if path.exists():
                    _move_aside_locked(path)
        except OSError as move_exc:
            log.error("could not move aside mandate verdicts for %s: %s", pid, move_exc)
        return Loaded({}, "verdict file unreadable (moved aside)")
    latest: dict = {}
    for row in rows:
        if row.get("dna_hash") != dna or not isinstance(row.get("ticker"), str):
            continue
        latest[row["ticker"]] = row
    if latest:
        _cache_log.hit(dna, age_seconds=0, rows=len(latest))
    else:
        _cache_log.miss(dna, reason="no_rows_for_hash")
    return Loaded(latest, None)


def any_verdicts_for_other_hash(pid: str, dna: str) -> bool:
    """True when the file holds verdicts, none under `dna` (a DNA edit)."""
    path = verdicts_path(pid)
    try:
        rows = _read_verdict_lines(path) if path.exists() else []
    except (OSError, ValueError):
        return False
    hashes = {r.get("dna_hash") for r in rows}
    return bool(hashes) and dna not in hashes


def _maybe_compact_locked(pid: str) -> None:
    path = verdicts_path(pid)
    try:
        with path.open() as fh:
            n_lines = sum(1 for _ in fh)
    except OSError:
        return
    if n_lines <= COMPACT_MIN_LINES:
        return
    try:
        rows = _read_verdict_lines(path)
    except (OSError, ValueError):
        return  # the next load moves the file aside
    live = {(r.get("dna_hash"), r.get("ticker")) for r in rows}
    if n_lines > COMPACT_RATIO * len(live):
        _compact_rows_locked(pid, rows, KEEP_HASHES)


def _compact_rows_locked(pid: str, rows: list, keep_hashes: int) -> int:
    last_seen: dict = {}
    for i, r in enumerate(rows):
        last_seen[r.get("dna_hash")] = max(last_seen.get(r.get("dna_hash"), ""), r.get("judged_at") or "")
    newest = sorted(last_seen, key=lambda h: (last_seen[h], str(h)), reverse=True)[:keep_hashes]
    latest: dict = {}
    for r in rows:
        if r.get("dna_hash") in newest:
            latest[(r.get("dna_hash"), r.get("ticker"))] = r
    path = verdicts_path(pid)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as fh:
            for r in latest.values():
                fh.write(json.dumps(r, default=str) + "\n")
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)
    return len(rows) - len(latest)


def compact(pid: str, keep_hashes: int = KEEP_HASHES) -> int:
    """Keep the latest line per (hash, ticker) for the newest hashes. Returns lines dropped."""
    path = verdicts_path(pid)
    if not path.exists():
        return 0
    with store_lock(pid):
        try:
            rows = _read_verdict_lines(path)
        except (OSError, ValueError):
            return 0
        return _compact_rows_locked(pid, rows, keep_hashes)


# ── overrides ─────────────────────────────────────────────────────────────────

def append_override(pid: str, ticker: str, action: Literal["in", "out", "clear"], note: str = "") -> dict:
    if action not in OVERRIDE_ACTIONS:
        raise ValueError(f"override action {action!r} not in {OVERRIDE_ACTIONS}")
    t = str(ticker).strip().upper()
    if not t:
        raise ValueError("override needs a ticker")
    event = {"ticker": t, "action": action, "note": str(note or "")[:200], "at": _now()}
    with store_lock(pid):
        _append_lines(overrides_path(pid), [event])
    return event


def load_overrides(pid: str) -> dict:
    """Latest event per ticker; `clear` drops the ticker. Never raises."""
    path = overrides_path(pid)
    out: dict = {}
    try:
        lines = path.read_text().splitlines() if path.exists() else []
    except OSError as exc:
        log.error("mandate overrides for %s unreadable: %s", pid, exc)
        return {}
    for raw in lines:
        try:
            ev = json.loads(raw)
        except ValueError:
            continue
        if not isinstance(ev, dict) or ev.get("action") not in OVERRIDE_ACTIONS or not ev.get("ticker"):
            continue
        if ev["action"] == "clear":
            out.pop(ev["ticker"], None)
        else:
            out[ev["ticker"]] = ev
    return out


# ── spend ─────────────────────────────────────────────────────────────────────

def record_spend(pid: str, *, kind: Literal["scan", "pass", "one"], requests: int,
                 input_tokens: int, output_tokens: int, cost_usd: float) -> None:
    if kind not in SPEND_KINDS:
        raise ValueError(f"spend kind {kind!r} not in {SPEND_KINDS}")
    line = {"at": _now(), "date": date.today().isoformat(), "kind": kind, "requests": int(requests),
            "input_tokens": int(input_tokens), "output_tokens": int(output_tokens),
            "cost_usd": round(float(cost_usd), 6)}
    with store_lock(pid):
        _append_lines(spend_path(pid), [line])


def spent_today_usd(pid: str, today: Optional[date] = None) -> float:
    day = (today or date.today()).isoformat()
    path = spend_path(pid)
    total = 0.0
    try:
        lines = path.read_text().splitlines() if path.exists() else []
    except OSError as exc:
        log.error("mandate spend ledger for %s unreadable: %s", pid, exc)
        return 0.0
    for raw in lines:
        try:
            row = json.loads(raw)
        except ValueError:
            continue
        if isinstance(row, dict) and row.get("date") == day:
            try:
                total += float(row.get("cost_usd") or 0.0)
            except (TypeError, ValueError):
                continue
    return round(total, 6)
