#!/usr/bin/env python3
"""Re-date journal entries that were committed under a drain's clock.

Journal finalization is deferred: a cycle leaves a pending record, and a later
drain writes the entry. Until the 2026-12 fix the entry was stamped with the
DRAIN's clock and book while its prose described the original cycle (sprint-15's
12-05 cycle landed as a 12-18 entry). This repairs entries already committed that
way, from the cycle id that every execution record carries
(`trace=<desk>_<YYYYMMDD>_<HHMMSS>_<hex>`).

Per entry whose recorded date differs from its cycle's date it:
  * moves history `ts` to the cycle time (the field the dashboard, the PM's
    accountability lookback and the strategy-change check all read), keeping the
    old value as `written_at`;
  * rewrites the EXECUTION RECORD time to the cycle and notes ` · written <old>`;
  * fixes the ledger stamp only as far as it can be DERIVED. If the archived
    pending record (journal_pending/archive/<trace>.json) holds the book its cycle
    captured, the stamp is rebuilt from it. Otherwise the existing figures are left
    alone and relabelled as the write-time book that does not belong to the cycle.
    A ledger stamp is never invented.

Dry-run by default. `--apply` keeps the originals beside the new files
(`journal.md.pre-cycle-date-<timestamp>`, `journal_history.jsonl.pre-cycle-date-
<timestamp>`) and takes the journal writer's own lock while it works. Re-running
is a no-op for entries already repaired.

    python3 scripts/repair_journal_cycle_dates.py --data-dir /path/to/data
    python3 scripts/repair_journal_cycle_dates.py --data-dir /path/to/data --apply
"""
import argparse
import json
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path
from typing import Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))

import portfolio_journal as pj  # noqa: E402

REPAIRED_BY = "repair_journal_cycle_dates"

_RECORD_RE = re.compile(
    r"^(?P<head>> `\[EXECUTION RECORD )(?P<time>\S+)(?P<mid> · contract=\d+ · trace=(?P<trace>\S+) .*?)\]`$")
_TRACE_RE = re.compile(r"contract=\d+\s+·\s+trace=(\S+)")
_STAMP_LINE_RE = re.compile(r"^> `\[LEDGER AT WRITE TIME (?P<time>\S+): ")
_DESCRIBES = "this entry describes cycle"


def _record_time(text: str) -> Optional[datetime]:
    for line in (text or "").splitlines():
        m = _RECORD_RE.match(line.strip())
        if m:
            return pj._parse_naive(m.group("time"))
    return None


def _trace_of(text: str, entry: Optional[dict] = None) -> str:
    if entry and entry.get("trace_id"):
        return str(entry["trace_id"])
    m = _TRACE_RE.search(text or "")
    return m.group(1) if m else ""


def _archived_book(desk_dir: Path, trace_id: str) -> tuple:
    """(book, taken_at, incubating) from the archived pending record, if it has one."""
    path = desk_dir / "journal_pending" / "archive" / f"{trace_id}.json"
    try:
        rec = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return None, None, False
    book = pj._usable_book(rec.get("ledger"))
    if book is None:
        return None, None, False
    return book, pj._parse_naive(rec.get("ledger_at")), bool((rec.get("ledger") or {}).get("incubating"))


def repair_content(text: str, cycle_at: datetime, book=None, book_at=None,
                   incubating: bool = False) -> tuple:
    """Return (new_text, ledger_basis, changed). Pure; touches no files.

    ledger_basis is "cycle" when the stamp was rebuilt from a captured book and
    "write_time" when it could only be relabelled.
    """
    out, changed, basis = [], False, "write_time"
    written = None
    for raw in text.split("\n"):
        stripped = raw.strip()
        m = _RECORD_RE.match(stripped)
        if m:
            old = m.group("time")
            if old != pj._minute(cycle_at):
                written = old
                suffix = "" if " · written " in raw else f" · written {old}"
                raw = (f"{m.group('head')}{pj._minute(cycle_at)}{m.group('mid')}"
                       f"{suffix}]`")
                changed = True
        out.append(raw)
    text = "\n".join(out)
    out = []
    for raw in text.split("\n"):
        sm = _STAMP_LINE_RE.match(raw.strip())
        if sm and _DESCRIBES not in raw:
            old = sm.group("time")
            written = written or old
            if book is not None:
                raw = pj.render_cycle_stamp(book, book_at or cycle_at, written,
                                            incubating)
                basis = "cycle"
            else:
                note = (f"Ledger at write time {old[:10]}; {_DESCRIBES} "
                        f"{pj._minute(cycle_at)}, and the book above is not that "
                        f"cycle's. ")
                marker = "Proposals are NOT fills"
                if marker in raw:
                    raw = raw.replace(marker, note + marker, 1)
                else:
                    raw = raw.rstrip("`]").rstrip() + " " + note.rstrip() + "]`"
            changed = True
        out.append(raw)
    return "\n".join(out), basis, changed


class DeskPlan:
    def __init__(self, desk: str):
        self.desk = desk
        self.history_lines: list = []     # new raw lines, or None to leave as-is
        self.history_changes: list = []   # (trace, old_ts, new_ts, basis)
        self.journal_text: Optional[str] = None
        self.journal_change: Optional[tuple] = None  # (trace, old, new, basis)
        self.skipped: list = []
        self.out_of_order = 0

    @property
    def changed(self) -> bool:
        return bool(self.history_changes or self.journal_change)


def plan_desk(desk_dir: Path) -> DeskPlan:
    desk = desk_dir.name
    plan = DeskPlan(desk)
    hist = desk_dir / "journal_history.jsonl"
    new_lines, last_ts = [], None
    if hist.exists():
        for raw in hist.read_text().splitlines():
            line = raw
            try:
                entry = json.loads(raw)
            except json.JSONDecodeError:
                new_lines.append(line)
                continue
            content = str(entry.get("content") or "")
            # Only an entry that records its OWN cycle (`trace_id`, written by the
            # PM's journal commit) is re-dated. Factory notes (DNA and settings
            # edits) carry a copy of the desk's last EXECUTION RECORD in their
            # text; that trace is the last trade, not the note's cycle, so a note
            # written in November must not be re-dated to an August trade.
            if not entry.get("trace_id"):
                new_lines.append(line)
                if (ts := pj._parse_naive(entry.get("ts"))) is not None:
                    if last_ts is not None and ts < last_ts:
                        plan.out_of_order += 1
                    last_ts = ts
                continue
            trace = _trace_of(content, entry)
            cycle = pj.cycle_time_from_trace_id(trace)
            ts = pj._parse_naive(entry.get("ts"))
            if (trace and cycle is None) and not entry.get("cycle_at"):
                plan.skipped.append(f"{trace}: cycle id carries no timestamp")
            if (cycle is not None and ts is not None and content
                    and not entry.get("cycle_at") and cycle.date() != ts.date()):
                book, book_at, inc = _archived_book(desk_dir, trace)
                new_content, basis, _ = repair_content(content, cycle, book, book_at, inc)
                entry["content"] = new_content
                entry["chars"] = len(new_content)
                entry["written_at"] = entry["ts"]
                entry["ts"] = cycle.isoformat(timespec="seconds")
                entry["cycle_at"] = entry["ts"]
                entry["ledger_basis"] = basis
                entry["redated_by"] = REPAIRED_BY
                plan.history_changes.append(
                    (trace, entry["written_at"], entry["ts"], basis))
                line = json.dumps(entry)
                ts = cycle
            if ts is not None:
                if last_ts is not None and ts < last_ts:
                    plan.out_of_order += 1
                last_ts = ts
            new_lines.append(line)
    plan.history_lines = new_lines

    jpath = desk_dir / "journal.md"
    if jpath.exists():
        text = jpath.read_text()
        trace = _trace_of(text)
        cycle = pj.cycle_time_from_trace_id(trace)
        rtime = _record_time(text)
        own_cycles = {c[0] for c in plan.history_changes}
        if (cycle is not None and rtime is not None and " · written " not in text
                and trace in own_cycles and cycle.date() != rtime.date()):
            book, book_at, inc = _archived_book(desk_dir, trace)
            new_text, basis, changed = repair_content(text, cycle, book, book_at, inc)
            if changed:
                plan.journal_text = new_text
                plan.journal_change = (trace, pj._minute(rtime), pj._minute(cycle), basis)
    return plan


def _backup(path: Path, stamp: str) -> Path:
    dest = path.with_name(f"{path.name}.pre-cycle-date-{stamp}")
    shutil.copy2(path, dest)
    return dest


def _atomic_write(path: Path, text: str) -> None:
    tmp = path.with_name(path.name + ".repair.tmp")
    try:
        tmp.write_text(text)
        tmp.replace(path)
    except OSError:
        tmp.unlink(missing_ok=True)
        raise


def apply_desk(desk_dir: Path, stamp: str) -> DeskPlan:
    """Re-plan under the journal lock (state may have moved), then write."""
    desk = desk_dir.name
    with pj.journal_lock(desk):
        plan = plan_desk(desk_dir)
        if not plan.changed:
            return plan
        hist, jpath = desk_dir / "journal_history.jsonl", desk_dir / "journal.md"
        if plan.history_changes:
            _backup(hist, stamp)
            _atomic_write(hist, "\n".join(plan.history_lines) + "\n")
        if plan.journal_change:
            _backup(jpath, stamp)
            _atomic_write(jpath, plan.journal_text)
    return plan


def report(plan: DeskPlan, applied: bool) -> list:
    verb = "re-dated" if applied else "would re-date"
    lines = []
    basis_note = {"cycle": "ledger rebuilt from the archived pending record",
                  "write_time": "ledger relabelled as write-time book"}
    for trace, old, new, basis in plan.history_changes:
        lines.append(f"  {plan.desk}: history {verb} {trace}: {old} -> {new} "
                     f"({basis_note[basis]})")
    if plan.journal_change:
        trace, old, new, basis = plan.journal_change
        lines.append(f"  {plan.desk}: journal.md {verb} {trace}: {old} -> {new} "
                     f"({basis_note[basis]})")
    for s in plan.skipped:
        lines.append(f"  {plan.desk}: skipped {s}")
    if plan.out_of_order:
        lines.append(f"  {plan.desk}: note: {plan.out_of_order} history entr"
                     f"{'y' if plan.out_of_order == 1 else 'ies'} now sit out of "
                     f"date order (a note written between a cycle and its drain); "
                     f"file order left as written")
    return lines


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--data-dir", type=Path, default=pj.DATA_DIR,
                    help="data root containing portfolios/ (default: the repo's data/)")
    ap.add_argument("--desk", action="append", default=[],
                    help="limit to this desk id (repeatable)")
    ap.add_argument("--apply", action="store_true",
                    help="write the corrections (default is a dry run)")
    args = ap.parse_args(argv)

    root = args.data_dir.resolve()
    pj.DATA_DIR = root  # the journal lock resolves its path from this
    pdir = root / "portfolios"
    if not pdir.is_dir():
        print(f"no portfolios/ under {root}", file=sys.stderr)
        return 2
    desks = sorted(d for d in pdir.iterdir() if d.is_dir()
                   and (not args.desk or d.name in args.desk))
    stamp = datetime.now().strftime("%Y%m%dT%H%M%S")
    print(f"{'APPLY' if args.apply else 'DRY RUN'} · data dir {root}")
    total = 0
    for d in desks:
        if not ((d / "journal_history.jsonl").exists() or (d / "journal.md").exists()):
            continue
        try:
            plan = apply_desk(d, stamp) if args.apply else plan_desk(d)
        except pj.JournalConflict as e:
            print(f"  {d.name}: SKIPPED, could not take the journal lock: {e}")
            continue
        for line in report(plan, args.apply):
            print(line)
        total += len(plan.history_changes) + (1 if plan.journal_change else 0)
    verb = "re-dated" if args.apply else "would be re-dated"
    print(f"{total} entr{'y' if total == 1 else 'ies'} {verb}."
          + ("" if args.apply or not total else " Re-run with --apply to write them."))
    return 0


if __name__ == "__main__":
    sys.exit(main())
