"""Offline task-to-account risk signals from direct sends, edits and text fallback."""
import asyncio
from contextlib import closing
import sqlite3
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from telethon import errors, types

from test_asset_joined_only import case, db, rt


BODY = "三点例会"


@pytest.fixture
def sender(case, monkeypatch):
    del case.worker._send_delivery
    case.worker._render_message.return_value = BODY
    case.client.send_message = AsyncMock(return_value=SimpleNamespace(id=66, message=BODY))
    case.client.send_file = AsyncMock()
    case.client.edit_message = AsyncMock()
    case.client.get_messages.return_value = SimpleNamespace(
        id=66, message=BODY, out=True, empty=False, peer_id=types.PeerChannel(123), media=None,
    )
    monkeypatch.setattr(db, "TELEGRAM_CLIENTS", rt.TELEGRAM_CLIENTS)
    monkeypatch.setattr(rt, "RUNTIME_DB_ACCESS_LOCK", asyncio.Lock())
    monkeypatch.setattr(rt, "connect_account", AsyncMock(side_effect=AssertionError("offline test")))
    monkeypatch.setattr(rt.asyncio, "sleep", AsyncMock())
    with closing(sqlite3.connect(case.path)) as conn:
        conn.execute("UPDATE accounts SET status='online' WHERE id=1")
        # Risk badges are asserted for one sender; candidate failover is tested separately.
        conn.execute("UPDATE asset_group_message_targets SET candidate_account_ids='[1]' WHERE task_id=7")
        conn.execute("DELETE FROM asset_group_message_target_accounts WHERE task_id=7 AND account_id<>1")
        conn.commit()
    return case


async def execute(sender, **options):
    target, = await sender.worker._fetch_all_targets()
    content = {"delivery_mode": "direct", **options}
    policy = {"execution_mode": "one_pass", "end_condition": "per_group_complete",
              "per_group_send_limit": 1, "delivery_check_delay_seconds": 1}
    await sender.worker._process_target({}, content, policy, target, 0, 0, {}, {})
    sender.worker._rotate_asset_account_network.assert_not_awaited()
    rt.TaskWorker._join_group.assert_not_awaited()
    with closing(sqlite3.connect(sender.path)) as conn:
        conn.row_factory = sqlite3.Row
        record, = conn.execute("SELECT * FROM group_message_send_records WHERE task_id=7")
    account, = await db.fetch_accounts()
    assert record["account_id"] == account["id"] == 1
    return account, dict(record)


def run(sender, **content):
    return asyncio.run(asyncio.wait_for(execute(sender, **content), timeout=6))


def assert_badge(account, record, level, code=None):
    risk = account["account_risk"]
    assert risk["level"] == level
    assert risk["task_id"] == record["task_id"] == 7
    assert risk["record_id"] == record["id"]
    assert risk["reason"].strip() and risk["code"].strip()
    assert risk["detected_at"] and risk["version"]
    if code:
        assert risk["code"].upper() == code


@pytest.mark.parametrize("failure,code", [
    (errors.PeerFloodError(None), "PEER_FLOOD"),
    (RuntimeError("PEER_FLOOD"), "PEER_FLOOD"),
    (errors.UserRestrictedError(None), "USER_RESTRICTED"),
    (RuntimeError("RPCError 403: USER_RESTRICTED"), "USER_RESTRICTED"),
    (RuntimeError("FROZEN_METHOD_INVALID"), "FROZEN_METHOD_INVALID"),
], ids=["typed-peer-flood", "peer-flood", "typed-restricted", "restricted", "frozen"])
def test_platform_restriction_preserves_record_reference(sender, failure, code):
    sender.client.send_message.side_effect = failure
    account, row = run(sender)
    sender.client.send_message.assert_awaited_once()
    assert row["status"] != "sent"
    assert_badge(account, row, "restricted", code)


@pytest.mark.parametrize("message", [
    "You're banned from sending messages in supergroups/channels (caused by NoneType)",
    "账号被 Telegram 限制在超级群/频道发言，需要降低发送频率或等待限制解除",
], ids=["untyped-english", "untyped-chinese"])
def test_ambiguous_legacy_messages_are_only_for_review(sender, message):
    sender.client.send_message.side_effect = RuntimeError(message)
    account, row = run(sender)
    assert_badge(account, row, "review")


@pytest.mark.parametrize("failure", [
    None, RuntimeError("USER_BANNED_IN_CHANNEL"), errors.UserBannedInChannelError(None),
    RuntimeError("CHAT_WRITE_FORBIDDEN"), RuntimeError("CHAT_SEND_PHOTOS_FORBIDDEN"),
    RuntimeError("FLOOD_WAIT_60"), errors.FloodWaitError(None, capture=60),
    TimeoutError(), ConnectionError("connection lost"), RuntimeError("Too many requests"),
], ids=["success", "group-ban", "typed-group-ban", "no-write", "no-photos",
        "rate-limit", "typed-rate-limit", "timeout", "connection-error", "untyped-rate-limit"])
def test_transient_or_group_specific_issue_does_not_mark_the_account(sender, failure):
    sender.client.send_message.side_effect = failure
    account, row = run(sender)
    sender.client.send_message.assert_awaited_once()
    assert (row["status"] == "sent") == (failure is None)
    assert account["account_risk"] is None


@pytest.mark.parametrize("issue", ["quota", "group-mute"])
def test_preflight_denials_do_not_mark_the_account(sender, issue):
    if issue == "quota":
        with closing(sqlite3.connect(sender.path)) as conn:
            conn.execute("UPDATE risk_templates SET gmsg_day=1 WHERE key='demo'")
            conn.execute("INSERT INTO action_counters(account_id, kind) VALUES(1,'gmsg')")
            conn.commit()
    else:
        sender.entity.banned_rights = types.ChatBannedRights(None, send_messages=True)
    account, row = run(sender)
    sender.client.send_message.assert_not_awaited()
    assert row["delivery_status"] == "not_sent"
    assert account["account_risk"] is None


@pytest.mark.parametrize("phase", ["greeting-edit", "photo-text"])
def test_peer_flood_propagates_from_later_delivery_stage(sender, tmp_path, phase):
    if phase == "greeting-edit":
        sender.client.send_message.return_value = SimpleNamespace(id=66, message="各位好")
        sender.client.edit_message.side_effect = errors.PeerFloodError(None)
        account, row = run(sender, greeting_enabled=True, greeting_text="各位好", greeting_delay_seconds=3)
        sender.client.edit_message.assert_awaited_once()
        assert row["tg_message_id"] == "66"
    else:
        path = tmp_path / "meeting.jpg"
        path.write_bytes(b"isolated")
        sender.client.send_file.side_effect = errors.ForbiddenError(None, "CHAT_SEND_PHOTOS_FORBIDDEN")
        sender.client.send_message.side_effect = errors.PeerFloodError(None)
        account, row = run(sender, attachment={"path": str(path), "mime_type": "image/jpeg"})
        sender.client.send_file.assert_awaited_once()
    sender.client.send_message.assert_awaited_once()
    assert_badge(account, row, "restricted", "PEER_FLOOD")


def test_connection_lifecycle_does_not_remove_mark(sender):
    sender.client.send_message.side_effect = errors.PeerFloodError(None)
    account, record = run(sender)
    assert_badge(account, record, "restricted", "PEER_FLOOD")
    assert account["status"] == "online"
    for connected in (False, True):
        sender.client.is_connected = lambda: connected
        refreshed, = asyncio.run(db.fetch_accounts())
        assert refreshed["status"] == ("online" if connected else "offline")
        assert refreshed["account_risk"] == account["account_risk"]

