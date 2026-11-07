#!/usr/bin/env python3
"""Clear Memory: an operator action that resets what a desk's PM remembers.

Greg, 2026-11-06: "we should add a 'clear memory' thing on each desk", with the
choice of what to clear left to whoever clicks. The desk Memory switch withholds
memory; this actually resets it. Nothing changes on a desk until someone runs it.

Three independent options:

  notes    The PM's own writing: journal.md, journal_history.jsonl (it quotes old
           theses back and feeds the Journal view), journal_pending/*.json (owed
           write-ups, each holding the old draft) and the draft on any proposals
           waiting for approval, which would otherwise be written back into the
           fresh journal when they execute.
  lessons  observations.json: every lesson on this desk, approved or not (Greg,
           2026-11-06, to reset MAX). Records move verbatim. Nothing reads the
           archive, and the evaluation ledger never recreates a record, so a
           promoted lesson comes back only if a person moves the file back. Even
           then it passes the same ledger checks as any promoted record, on every read.
  history  Hide what the books say about the time before today from the PM:
           closed trades, rejections, re-entry notes, performance and learned
           weights. The books are not touched. A small cutoff file does this, so
           a desk that was never cleared behaves exactly as before.

Never touched: transactions, positions, daily snapshots, post-mortems,
evaluation/ledger.jsonl, learning/, decisions/, config.json, shared observations.

Nothing is deleted. Cleared files move to memory_archive/<stamp>/ inside the desk
and every clear appends a line to memory_clears.jsonl. To undo by hand, with the API
stopped: move the files back to the paths in the archive's manifest.json. To
unhide the history, move memory_cutoff.json aside.
"""
import fcntl
import json
import logging
import os
import shutil
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterator, Optional

import portfolio_journal as pj

CUTOFF_FILE = "memory_cutoff.json"
RECORD_FILE = "memory_clears.jsonl"
ARCHIVE_DIR = "memory_archive"
MARKER_SOURCE = "memory_cleared"


class MemoryClearRefused(Exception):
    """The desk is busy. The message is written for the operator."""


def _desk_dir(portfolio_id: str) -> Path:
    # The same per-call rule as portfolio_lock and reflection, so the cutoff is
    # found by readers that resolve their own root.
    root = os.environ.get("MCR_DATA_DIR") or (Path(__file__).parent.parent / "data")
    return Path(root) / "portfolios" / portfolio_id


def history_hidden_before(portfolio_id: Optional[str]) -> Optional[str]:
    """The day (YYYY-MM-DD) before which the books are hidden from the PM, or None.

    An unreadable file logs an error and hides nothing: a bad sidecar must not
    take the desk down, and showing history is the state the desk started in.
    """
    if not portfolio_id:
        return None
    path = _desk_dir(portfolio_id) / CUTOFF_FILE
    try:
        raw = json.loads(path.read_text()).get("history_hidden_before")
        return datetime.fromisoformat(str(raw)).date().isoformat()
    except FileNotFoundError:
        return None
    except (OSError, ValueError, AttributeError, TypeError) as e:
        logging.error("memory_clear: %s unreadable, history stays visible: %s", path, e)
        return None


def _is_approved_lesson(observation: dict) -> bool:
    from learning_state import OPERATOR_APPROVAL_KEY, LearningState, observation_state
    return observation_state(observation) is LearningState.PROMOTED or OPERATOR_APPROVAL_KEY in observation


def _read_lessons(portfolio_id: str) -> tuple[Optional[dict], list]:
    """The payload of observations.json, or (None, []) when absent or corrupt."""
    from reflection import _obs_file
    path = _obs_file(portfolio_id)
    try:
        payload = json.loads(path.read_text())
    except FileNotFoundError:
        return None, []
    except (OSError, json.JSONDecodeError) as e:
        logging.error("memory_clear: %s unreadable: %s", path, e)
        return {}, []
    return payload, list(payload.get("observations") or [])


def _count_lines(path: Path) -> int:
    try:
        with path.open() as handle:
            return sum(1 for line in handle if line.strip())
    except FileNotFoundError:
        return 0


def _waiting_slots(portfolio_id: str) -> list[tuple[str, Path, dict]]:
    """(mode, path, slot) for every readable pending slot. Corrupt slots are logged."""
    from analysis_service import VALID_MODES, slot_path
    out = []
    for mode in VALID_MODES:
        path = slot_path(portfolio_id, mode)
        try:
            slot = json.loads(path.read_text())
        except FileNotFoundError:
            continue
        except (OSError, json.JSONDecodeError) as e:
            logging.error("memory_clear: slot %s unreadable, left alone: %s", path, e)
            continue
        if isinstance(slot, dict):
            out.append((mode, path, slot))
    return out


def memory_summary(portfolio_id: str) -> dict:
    """What Clear Memory would act on right now. Reads only."""
    import journal_finalizer as jf
    desk = _desk_dir(portfolio_id)
    _, lessons = _read_lessons(portfolio_id)
    versions = sum(
        1 for e in pj._history_entries(portfolio_id) if e.get("source") != MARKER_SOURCE
    )
    last_cleared_at = None
    record = desk / RECORD_FILE
    if record.exists():
        try:
            lines = [line for line in record.read_text().splitlines() if line.strip()]
            if lines:
                last_cleared_at = json.loads(lines[-1]).get("cleared_at")
        except (OSError, json.JSONDecodeError) as e:
            logging.error("memory_clear: %s unreadable: %s", record, e)
    return {
        "has_journal": pj.read_journal(portfolio_id) is not None,
        "journal_versions": versions,
        "write_ups_owed": len(jf.list_pending(portfolio_id)),
        "proposal_notes": sum(
            1 for _, _, slot in _waiting_slots(portfolio_id)
            if (slot.get("pending_journal") or {}).get("draft")
        ),
        "lessons": len(lessons),
        "lessons_approved": sum(1 for o in lessons if _is_approved_lesson(o)),
        "history_hidden_before": history_hidden_before(portfolio_id),
        "last_cleared_at": last_cleared_at,
    }


@contextmanager
def _analyze_blocked(portfolio_id: str) -> Iterator[None]:
    """Hold every mode's analyze lock, so none can start or be running during a clear."""
    from analysis_service import AnalyzeInProgress, VALID_MODES, _claim_analyze_lock
    claimed: list[Path] = []
    try:
        for mode in VALID_MODES:
            try:
                claimed.append(_claim_analyze_lock(portfolio_id, mode))
            except AnalyzeInProgress as e:
                raise MemoryClearRefused(
                    "Analyze is running on this desk. Clear Memory when it finishes."
                ) from e
        yield
    finally:
        for lock in claimed:
            lock.unlink(missing_ok=True)


@contextmanager
def _slots_guarded(portfolio_id: str) -> Iterator[None]:
    """No slot can be claimed for execute or republished while these are held."""
    from analysis_service import VALID_MODES, slot_guard
    guards = [slot_guard(portfolio_id, mode) for mode in VALID_MODES]
    for guard in guards:
        guard.__enter__()
    try:
        yield
    finally:
        for guard in reversed(guards):
            guard.__exit__(None, None, None)


@contextmanager
def _journal_quiet(portfolio_id: str) -> Iterator[None]:
    """Stop a background write-up from landing during, or just after, a clear."""
    import journal_finalizer as jf
    directory = jf.pending_dir(portfolio_id)
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / ".worker.lock").open("a") as worker:
        try:
            fcntl.flock(worker, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as e:
            raise MemoryClearRefused(
                "The PM's journal is being written up. Try again in a minute or two."
            ) from e
        try:
            with pj.journal_lock(portfolio_id):
                yield
        except pj.JournalConflict as e:
            raise MemoryClearRefused(
                "The PM's journal is being written up. Try again in a minute or two."
            ) from e


class _Changes:
    """Every change a clear makes, so a failure part way can put them all back."""

    def __init__(self, archive: Path, desk: Path):
        self.archive = archive
        self.desk = desk
        self.moved: list[dict] = []
        self._undo: list[Callable[[], None]] = []

    def move(self, source: Path, relative: str) -> None:
        target = self.archive / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        source.rename(target)
        self._undo.append(lambda: target.rename(source))
        # Resolved, because a module may reach the desk through a link to the data root.
        desk = self.desk.resolve()
        self.moved.append({"from": str(source.resolve().relative_to(desk)),
                           "to": str(target.resolve().relative_to(desk))})

    def remember(self, path: Path) -> None:
        """Before rewriting or creating a file, note how to put it back."""
        before = path.read_bytes() if path.exists() else None

        def restore() -> None:
            if before is None:
                path.unlink(missing_ok=True)
            else:
                path.write_bytes(before)
        self._undo.append(restore)

    def roll_back(self) -> None:
        for undo in reversed(self._undo):
            try:
                undo()
            except OSError as e:
                logging.error("memory_clear: roll back step failed: %s", e)
        if self.archive.exists():
            shutil.rmtree(self.archive, ignore_errors=True)


def _write_line(path: Path, record: dict) -> None:
    with path.open("a") as handle:
        handle.write(json.dumps(record, default=str) + "\n")
        handle.flush()
        os.fsync(handle.fileno())


def _clear_notes(portfolio_id: str, changes: _Changes, cleared_at: str) -> dict:
    import journal_finalizer as jf
    from analysis_service import _write_slot

    slots = _waiting_slots(portfolio_id)
    # Idempotency lives in the history being moved: a waiting slot whose cycle
    # was already written up must not be written up a second time.
    committed = sorted({
        str(slot.get("trace_id")) for _, _, slot in slots
        if slot.get("trace_id") and pj.already_committed(portfolio_id, str(slot["trace_id"]))
    })

    journal, history = pj._journal_path(portfolio_id), pj._history_path(portfolio_id)
    versions = sum(1 for e in pj._history_entries(portfolio_id))
    had_notes = journal.exists() or history.exists()
    if journal.exists():
        changes.move(journal, journal.name)
    if history.exists():
        changes.move(history, history.name)

    write_ups = 0
    for owed in sorted(jf.pending_dir(portfolio_id).glob("*.json")):
        changes.move(owed, f"journal_pending/{owed.name}")
        write_ups += 1

    if had_notes:
        # One line saying the old versions were moved. Without it, an empty
        # history makes the STRATEGY CHANGED note tell the PM about journal
        # entries it no longer has.
        changes.remember(history)
        marker = {"ts": cleared_at, "source": MARKER_SOURCE, "content": "",
                  "journal_contract": pj.JOURNAL_CONTRACT}
        _write_line(history, marker)
        for trace_id in committed:
            _write_line(history, {**marker, "trace_id": trace_id})

    proposal_notes = 0
    for mode, path, slot in slots:
        pending = slot.get("pending_journal")
        if not isinstance(pending, dict) or not pending.get("draft"):
            continue
        target = changes.archive / "waiting_proposals" / path.name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)
        changes.remember(path)
        # Claims stay, so a later execute still records what filled. With no
        # draft and no contract it takes the machine-composed path: facts only,
        # no model call, none of the old notes.
        _write_slot(portfolio_id, mode, {
            **slot, "pending_journal": {**pending, "draft": "", "contract": None},
        })
        proposal_notes += 1

    return {"journal_versions": versions, "write_ups": write_ups,
            "proposal_notes": proposal_notes}


def _clear_lessons(portfolio_id: str, changes: _Changes) -> dict:
    from learning_state import _learning_lock
    from reflection import _obs_file

    path = _obs_file(portfolio_id)
    with _learning_lock(portfolio_id):
        payload, lessons = _read_lessons(portfolio_id)
        if payload is None:
            return {"lessons": 0, "lessons_approved": 0}
        changes.move(path, path.name)
    return {"lessons": len(lessons),
            "lessons_approved": sum(1 for o in lessons if _is_approved_lesson(o))}


def _hide_history(portfolio_id: str, changes: _Changes, cleared_at: str) -> None:
    from learning_state import _atomic_write_json
    path = changes.desk / CUTOFF_FILE
    changes.remember(path)
    _atomic_write_json(path, {"history_hidden_before": cleared_at})


def clear_memory(portfolio_id: str, *, notes: bool = False, lessons: bool = False,
                 history: bool = False, actor: str = "dashboard") -> dict:
    """Run one clear. Raises MemoryClearRefused when the desk is busy, ValueError
    when no option was chosen. On any failure every change is put back."""
    if not (notes or lessons or history):
        raise ValueError("Choose at least one thing to clear.")

    from analysis_service import VALID_MODES, executing_path
    from portfolio_lock import portfolio_lock

    now = datetime.now()
    cleared_at = now.isoformat(timespec="seconds")
    desk = _desk_dir(portfolio_id)

    with _analyze_blocked(portfolio_id), portfolio_lock(portfolio_id), _slots_guarded(portfolio_id):
        if any(executing_path(portfolio_id, mode).exists() for mode in VALID_MODES):
            raise MemoryClearRefused(
                "Trades are being executed on this desk. Clear Memory when they finish."
            )
        archive = desk / ARCHIVE_DIR / now.strftime("%Y%m%dT%H%M%S")
        suffix = 1
        while archive.exists():
            suffix += 1
            archive = desk / ARCHIVE_DIR / f"{now.strftime('%Y%m%dT%H%M%S')}-{suffix}"

        changes = _Changes(archive, desk)
        counts: dict = {}
        try:
            if notes:
                with _journal_quiet(portfolio_id):
                    counts.update(_clear_notes(portfolio_id, changes, cleared_at))
            if lessons:
                counts.update(_clear_lessons(portfolio_id, changes))
            if history:
                _hide_history(portfolio_id, changes, cleared_at)

            archived_any = archive.exists()
            record = {
                "cleared_at": cleared_at,
                "actor": actor,
                "options": {"notes": notes, "lessons": lessons, "history": history},
                "counts": counts,
                "history_hidden_before": history_hidden_before(portfolio_id),
                "archive": str(archive.relative_to(desk)) if archived_any else None,
                "moved": changes.moved,
            }
            if archived_any:
                (archive / "manifest.json").write_text(json.dumps(record, indent=2))
            _write_line(desk / RECORD_FILE, record)
        except BaseException:
            changes.roll_back()
            raise
    return record
