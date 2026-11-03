"""backup_books outside the plain local path: hosted mode, the managed broker
client, partial copy failures, and per-desk freshness from broker receipts.

Complements test_backup_books.py and test_backup_per_desk.py. Everything runs
in tmp_path; the broker socket is a stub, so no process or network is touched.
"""
import json
import os
import shutil
import socket
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parent.parent))

import pytest

import backup_books
import managed_backups
from test_backup_books import _seed_portfolio_dir


@pytest.fixture
def books(tmp_path, monkeypatch):
    data = tmp_path / "data"
    data.mkdir()
    monkeypatch.setattr(backup_books, "DATA_DIR", data)
    monkeypatch.delenv("MCR_PRIVATE_HOSTED", raising=False)
    monkeypatch.delenv("MCR_ROTATION_ENABLED", raising=False)
    _seed_portfolio_dir(data, "p1")
    return data


def _tree(root: Path) -> dict[str, bytes]:
    return {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


# ─── Faithful capture of every registered desk ───────────────────────────────

def test_fleet_backup_is_a_byte_identical_copy_of_every_registered_desk(books):
    second = _seed_portfolio_dir(books / "second-root", "p2")
    shutil.move(str(second), books / "portfolios" / "p2")
    (books / "portfolios.json").write_text(json.dumps({"portfolios": {"p1": {}, "p2": {}}}))
    (books / "portfolios" / "unregistered").mkdir()
    (books / "portfolios" / "unregistered" / "positions.csv").write_text("ticker\n")

    dest = backup_books.backup_books()
    for pid in ("p1", "p2"):
        assert _tree(dest / pid) == _tree(books / "portfolios" / pid)
    assert (dest / "_shared" / "portfolios.json").read_bytes() == (books / "portfolios.json").read_bytes()
    assert not (dest / "unregistered").exists()  # only registered desks are books


def test_registered_desk_without_a_directory_is_skipped(books):
    (books / "portfolios.json").write_text(json.dumps({"portfolios": {"p1": {}, "ghost": {}}}))
    dest = backup_books.backup_books()
    assert (dest / "p1").is_dir() and not (dest / "ghost").exists()


def test_empty_registry_backs_up_nothing(books):
    (books / "portfolios.json").write_text(json.dumps({"portfolios": {}}))
    assert backup_books.backup_books() is None


def test_one_unreadable_file_does_not_stop_the_rest(books, monkeypatch, capsys):
    real = shutil.copy2

    def flaky(source, target, *args, **kwargs):
        if Path(source).name == "positions.csv":
            raise OSError("disk hiccup")
        return real(source, target, *args, **kwargs)

    monkeypatch.setattr(backup_books.shutil, "copy2", flaky)
    dest = backup_books.backup_books()
    assert (dest / "p1" / "transactions.csv").exists()
    assert not (dest / "p1" / "positions.csv").exists()
    assert "could not copy" in capsys.readouterr().out


def test_nothing_copied_leaves_no_empty_snapshot(books, monkeypatch):
    def broken(*_a, **_k):
        raise OSError("read-only")
    monkeypatch.setattr(backup_books.shutil, "copy2", broken)
    monkeypatch.setattr(backup_books.shutil, "copytree", broken)
    assert backup_books.backup_books() is None
    assert not any((books / "backups").iterdir())


# ─── Hosted mode ─────────────────────────────────────────────────────────────

@pytest.fixture
def hosted(books, tmp_path, monkeypatch):
    target = tmp_path / "hosted-books"
    monkeypatch.setenv("MCR_PRIVATE_HOSTED", "1")
    monkeypatch.setenv("MCR_BOOK_BACKUP_DIR", str(target))
    return target


def test_hosted_backup_requires_an_explicit_directory(hosted, monkeypatch):
    monkeypatch.delenv("MCR_BOOK_BACKUP_DIR")
    with pytest.raises(ValueError, match="must be explicit"):
        backup_books.backup_books()


@pytest.mark.parametrize("bad", ["relative/books", "DATA_BACKUPS"])
def test_hosted_backup_refuses_relative_or_runtime_directories(hosted, books, monkeypatch, bad):
    monkeypatch.setenv("MCR_BOOK_BACKUP_DIR",
                       str(books / "backups") if bad == "DATA_BACKUPS" else bad)
    with pytest.raises(ValueError, match="separate absolute"):
        backup_books.backup_books()


def test_hosted_snapshots_are_uniquely_named_and_never_pruned(hosted, monkeypatch):
    first = backup_books.backup_books()
    assert first.parent == hosted and len(first.name.rsplit("_", 1)[1]) == 8
    old = time.time() - 400 * 86400
    os.utime(first, (old, old))
    backup_books._prune_old()
    assert first.exists()


def test_hosted_snapshot_limit_stops_without_pruning(hosted, monkeypatch, capsys):
    monkeypatch.setenv("MCR_BOOK_BACKUP_MAX_SNAPSHOTS", "2")
    for index in range(2):
        (hosted / f"existing-{index}").mkdir(parents=True)
    assert backup_books.backup_books() is None
    assert sorted(p.name for p in hosted.iterdir()) == ["existing-0", "existing-1"]
    assert "snapshot limit reached" in capsys.readouterr().out


# ─── Managed mode: the root broker owns the copy ─────────────────────────────

class _FakeBroker:
    """Stands in for the UNIX socket; records the request, replays a reply."""

    def __init__(self, reply: bytes | Exception):
        self.reply, self.sent, self.address = reply, b"", None

    def __call__(self, family, kind):
        assert family == socket.AF_UNIX and kind == socket.SOCK_STREAM
        return self

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def settimeout(self, _seconds):
        pass

    def connect(self, address):
        self.address = address
        if isinstance(self.reply, Exception):
            raise self.reply

    def sendall(self, blob):
        self.sent += blob

    def recv(self, _size):
        blob, self.reply = self.reply, b""
        return blob


@pytest.fixture
def managed(books, monkeypatch):
    monkeypatch.setattr(managed_backups, "enabled", lambda: True)
    monkeypatch.setenv("MCR_BOOK_BROKER_SOCKET", "/run/test/book.sock")

    def use(reply):
        broker = _FakeBroker(reply)
        monkeypatch.setattr(socket, "socket", broker)
        return broker

    return use


def test_managed_backup_asks_the_broker_and_returns_its_path(managed, books):
    broker = managed(b'{"path": "/srv/books/book-abc"}\n')
    assert backup_books.backup_books("p1") == Path("/srv/books/book-abc")
    assert broker.address == "/run/test/book.sock"
    assert json.loads(broker.sent) == {"portfolio_id": "p1"}
    assert not (books / "backups").exists()  # no local copy in managed mode


@pytest.mark.parametrize("reply", [
    b'{"error": "book count ceiling"}\n',
    b"",                        # broker closed without answering
    b"x" * 70000,               # oversized response
    ConnectionRefusedError("no broker"),
], ids=["broker-error", "closed", "oversized", "unreachable"])
def test_managed_backup_failure_never_raises_into_the_trade(managed, reply, capsys):
    managed(reply)
    assert backup_books.backup_books("p1") is None
    assert "managed book backup failed" in capsys.readouterr().out


def test_managed_reply_without_a_path_is_nothing_backed_up(managed):
    managed(b'{"path": null}\n')
    assert backup_books.backup_books() is None


def test_managed_freshness_comes_from_sealed_broker_receipts(books, tmp_path, monkeypatch):
    root = tmp_path / "managed"
    for name, desks, created in (
        ("book-old", ["p1", "p2"], "2026-10-01T00:00:00+00:00"),
        ("book-new", ["p1"], "2026-10-05T00:00:00+00:00"),
    ):
        (root / "books" / name).mkdir(parents=True)
        (root / "books" / name / "receipt.json").write_text(
            json.dumps({"payload": {"desks": desks, "created_at": created}}))
    (root / "books" / ".incomplete-stranded").mkdir()  # no receipt: ignored
    monkeypatch.setattr(managed_backups, "enabled", lambda: True)
    monkeypatch.setattr(managed_backups, "public_policy", lambda: {"root": str(root)})

    from datetime import datetime
    assert backup_books._newest_backup_mtime("p1") == datetime.fromisoformat(
        "2026-10-05T00:00:00+00:00").timestamp()
    assert backup_books._newest_backup_mtime("p2") == datetime.fromisoformat(
        "2026-10-01T00:00:00+00:00").timestamp()
    assert backup_books._newest_backup_mtime("never-backed-up") == 0.0
