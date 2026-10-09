import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
import pytest
import analysis_service as service
import telegram_bot as bot
import telegram_notifier as notifier


def prepare(p="synthetic"):
    service._write_slot(p, "full", {"trace_id": "new", "approved": [], "modified": []})
    notifier._write_pending(p, 20, datetime.now(timezone.utc) + timedelta(hours=1), "new")
    return p


def query(mid=20, chat="100"):
    return SimpleNamespace(message=SimpleNamespace(message_id=mid, chat=SimpleNamespace(id=int(chat))))


@pytest.mark.parametrize("action", ["approve", "reject"])
def test_old_message_cannot_consume_new_pending(monkeypatch, action):
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "100")
    p = prepare()
    before = bot._load_pending(p)
    assert bot._claim_callback(query(10), action, p)[0] == "stale"
    assert bot._load_pending(p) == before


@pytest.mark.parametrize("action", ["approve", "reject"])
def test_wrong_slot_or_chat_and_legacy_pending_fail_closed(monkeypatch, action):
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "100")
    p = prepare()
    assert bot._claim_callback(query(chat="101"), action, p)[0] == "stale"
    service._write_slot(p, "full", {"trace_id": "newer"})
    assert bot._claim_callback(query(), action, p)[0] == "stale"
    notifier._write_pending(p, 20, datetime.now(timezone.utc) + timedelta(hours=1))
    assert bot._claim_callback(query(), action, p)[0] == "stale"
    assert bot._load_pending(p)


@pytest.mark.parametrize("action", ["approve", "reject"])
def test_valid_generation_consumed_once(monkeypatch, action):
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "100")
    p = prepare()
    status, pending = bot._claim_callback(query(), action, p)
    assert status == action and pending["trace_id"] == "new"
    assert not bot._load_pending(p)
    assert bot._claim_callback(query(), action, p)[0] == "stale"


def test_expiry_cannot_delete_replacement(monkeypatch):
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "100")
    p = prepare()
    old = bot._load_pending(p)
    notifier._write_pending(p, 30, datetime.now(timezone.utc) + timedelta(hours=2), "replacement")
    assert not bot._delete_pending(p, expected=old)
    assert bot._load_pending(p)["message_id"] == 30
