#!/usr/bin/env python3
"""Integrity edges of the evaluation ledger's hash chain and verified-prefix memo.

Complements test_evaluation_ledger.py (end-of-file tamper, same-length tamper
inside a verified prefix, memo reuse). Covers: a tampered middle line, a torn
or truncated tail, a prefix that changes under the memo, and an append onto a
broken chain, which must refuse without writing a byte. Every ledger lives in
tmp_path.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest

import evaluation_ledger
from evaluation_ledger import LedgerError, append_event, read_events, verify_ledger
from test_evaluation_ledger import _draft, _open


@pytest.fixture(autouse=True)
def _fresh_memo():
    evaluation_ledger._VERIFIED_PREFIX.clear()
    yield
    evaluation_ledger._VERIFIED_PREFIX.clear()


def _ledger(tmp_path, count=4):
    path = tmp_path / "ledger.jsonl"
    append_event(_open(), path)
    for index in range(1, count):
        append_event(_draft(index, event_id=f"event-{index}"), path)
    return path


def _rewrite_line(path, index, mutate):
    lines = path.read_text().splitlines()
    raw = json.loads(lines[index])
    mutate(raw)
    lines[index] = json.dumps(raw, sort_keys=True, separators=(",", ":"))
    path.write_text("\n".join(lines) + "\n")


@pytest.fixture
def prefix_spy(monkeypatch):
    """Record the verified_prefix each verification trusted."""
    seen: list[int] = []
    real = evaluation_ledger.verify_events

    def spy(events, **kwargs):
        seen.append(kwargs.get("verified_prefix", 0))
        return real(events, **kwargs)

    monkeypatch.setattr(evaluation_ledger, "verify_events", spy)
    return seen


# ─── Tampering in the middle ─────────────────────────────────────────────────

def test_tampered_middle_line_is_named_by_sequence(tmp_path):
    path = _ledger(tmp_path)
    _rewrite_line(path, 1, lambda raw: raw["payload"].update(status="TAMPERED"))
    result = verify_ledger(path)
    assert not result.ok
    assert "sequence 2: event_hash mismatch" in result.errors


def test_rehashed_middle_line_still_breaks_the_next_link(tmp_path):
    """Fixing the edited event's own hash cannot hide it: the next event's
    previous_hash still points at the original."""
    path = _ledger(tmp_path)

    def forge(raw):
        raw["payload"]["status"] = "TAMPERED"
        raw.pop("event_hash")
        raw["event_hash"] = evaluation_ledger._hash_event(raw)

    _rewrite_line(path, 1, forge)
    result = verify_ledger(path)
    assert not result.ok
    assert "sequence 3: previous_hash mismatch" in result.errors
    assert not any("sequence 2" in error for error in result.errors)


def test_removed_middle_line_is_a_sequence_gap(tmp_path):
    path = _ledger(tmp_path)
    lines = path.read_text().splitlines()
    path.write_text("\n".join(lines[:1] + lines[2:]) + "\n")
    result = verify_ledger(path)
    assert not result.ok
    assert "sequence gap: found 3, expected 2" in result.errors


def test_duplicated_line_is_caught(tmp_path):
    path = _ledger(tmp_path, count=2)
    lines = path.read_text().splitlines()
    path.write_text("\n".join(lines + lines[-1:]) + "\n")
    result = verify_ledger(path)
    assert not result.ok
    assert any(error.startswith("duplicate event_id") for error in result.errors)


# ─── Torn and truncated tails ────────────────────────────────────────────────

def test_torn_last_line_fails_closed_for_verify_read_and_append(tmp_path):
    path = _ledger(tmp_path)
    data = path.read_bytes()
    torn = data[: len(data) - 40]  # a crash mid-write of the final line
    path.write_bytes(torn)

    result = verify_ledger(path)
    assert not result.ok and result.errors[0].startswith("invalid ledger line 4")
    with pytest.raises(LedgerError, match="invalid ledger line 4"):
        read_events(path)
    with pytest.raises(LedgerError, match="invalid ledger line 4"):
        append_event(_draft(9, event_id="event-9"), path)
    assert path.read_bytes() == torn


def test_whole_line_truncation_is_not_detectable_by_the_chain(tmp_path):
    """Known limit, pinned so it is not mistaken for coverage: dropping whole
    events from the END leaves a valid chain. The memo must still re-check
    rather than trust a remembered longer prefix."""
    path = _ledger(tmp_path)
    assert verify_ledger(path).event_count == 4
    lines = path.read_text().splitlines()
    path.write_text("\n".join(lines[:3]) + "\n")
    result = verify_ledger(path)
    assert result.ok and result.event_count == 3


def test_ledger_without_a_final_newline_is_never_memoised(tmp_path):
    path = _ledger(tmp_path, count=2)
    path.write_bytes(path.read_bytes().rstrip(b"\n"))
    assert verify_ledger(path).ok
    assert str(path.resolve()) not in evaluation_ledger._VERIFIED_PREFIX


def test_append_after_a_missing_final_newline_keeps_the_ledger_readable(tmp_path, capsys):
    """Found in phase 2: the append glued the new event onto the last line and
    the ledger became unreadable. The separator is now restored in the same
    locked write; no recorded event changes."""
    path = _ledger(tmp_path, count=2)
    original = path.read_bytes()
    path.write_bytes(original.rstrip(b"\n"))
    append_event(_draft(2, event_id="event-2"), path)
    assert "restored a missing final newline" in capsys.readouterr().err

    data = path.read_bytes()
    assert data.startswith(original) and data.endswith(b"\n")
    evaluation_ledger._VERIFIED_PREFIX.clear()
    result = verify_ledger(path)
    assert result.ok and result.event_count == 3


def test_idempotent_retry_on_a_missing_newline_writes_nothing(tmp_path):
    path = _ledger(tmp_path, count=2)
    path.write_bytes(path.read_bytes().rstrip(b"\n"))
    before = path.read_bytes()
    append_event(_draft(1, event_id="event-1"), path)  # already recorded
    assert path.read_bytes() == before


# ─── The verified-prefix memo ────────────────────────────────────────────────

def test_memo_trusts_only_an_unchanged_prefix(tmp_path, prefix_spy):
    path = _ledger(tmp_path)
    assert verify_ledger(path).ok
    prefix_spy.clear()
    assert verify_ledger(path).ok
    assert prefix_spy == [4]  # unchanged file: every event trusted


def test_longer_rewritten_history_gets_a_full_check(tmp_path, prefix_spy):
    """A prefix that changes under the memo must not be trusted, even when the
    file grows and the new content is itself a valid chain."""
    path = _ledger(tmp_path, count=2)
    assert verify_ledger(path).ok
    other = tmp_path / "other"
    other.mkdir()
    rewritten = _ledger(other, count=3)  # its own recorded_at times differ
    assert rewritten.read_bytes()[:len(path.read_bytes())] != path.read_bytes()
    path.write_bytes(rewritten.read_bytes())  # same path, different history
    prefix_spy.clear()
    result = verify_ledger(path)
    assert result.ok and result.event_count == 3
    assert prefix_spy == [0]


def test_middle_tamper_after_memo_is_caught_on_the_next_read(tmp_path, prefix_spy):
    path = _ledger(tmp_path)
    assert verify_ledger(path).ok
    _rewrite_line(path, 1, lambda raw: raw["payload"].update(status="TAMPERED!"))
    prefix_spy.clear()
    result = verify_ledger(path)
    assert not result.ok and prefix_spy == [0]
    # A failed check forgets the memo, so the next read is also a full check.
    assert str(path.resolve()) not in evaluation_ledger._VERIFIED_PREFIX


def test_append_extends_the_memo_without_rechecking_the_prefix(tmp_path, prefix_spy):
    path = _ledger(tmp_path)
    assert verify_ledger(path).ok
    prefix_spy.clear()
    append_event(_draft(7, event_id="event-7"), path)
    assert prefix_spy[0] == 4
    length, _, count = evaluation_ledger._VERIFIED_PREFIX[str(path.resolve())]
    assert (length, count) == (len(path.read_bytes()), 5)


# ─── Appending onto a broken chain ───────────────────────────────────────────

def test_append_onto_a_broken_middle_refuses_and_writes_nothing(tmp_path):
    path = _ledger(tmp_path)
    assert verify_ledger(path).ok  # memoised before the damage
    _rewrite_line(path, 2, lambda raw: raw.update(previous_hash="0" * 64))
    before = path.read_bytes()
    with pytest.raises(LedgerError, match="refusing to append to an invalid ledger"):
        append_event(_draft(8, event_id="event-8"), path)
    assert path.read_bytes() == before


def test_idempotent_retry_on_a_broken_chain_also_refuses(tmp_path):
    path = _ledger(tmp_path)
    _rewrite_line(path, 1, lambda raw: raw["payload"].update(status="TAMPERED"))
    with pytest.raises(LedgerError, match="refusing to append to an invalid ledger"):
        append_event(_draft(3, event_id="event-3"), path)
