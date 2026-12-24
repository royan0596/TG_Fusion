"""Recognize a specific Telegram destination rejection without disabling the group globally."""
import asyncio
import sqlite3
from unittest.mock import AsyncMock

import pytest
from test_asset_joined_only import case, rt

from app.asset_message_results import classify_asset_failure


RESTRICTED = "The chat is restricted and cannot be used in that request (caused by ForwardMessagesRequest)"


class ChatRestrictedError(Exception):
    pass


@pytest.mark.parametrize("text", ["CHAT_RESTRICTED", "ChatRestrictedError", "未识别错误：" + RESTRICTED])
def test_legacy_error_identifies_restricted_target(text):
    reason = classify_asset_failure({"status": "failed", "delivery_status": "sending", "error_message": text})
    assert (reason["scope"], reason["code"]) == ("target", "target.chat_restricted")


@pytest.mark.parametrize("text,expected", [
    ("CHAT_FORWARDS_RESTRICTED", "target.source_protected"),
    ("CHAT_SEND_PHOTOS_FORBIDDEN", "content.photo"),
    ("CHAT_WRITE_FORBIDDEN", "membership.no_access"),
    ("USER_BANNED_IN_CHANNEL", "membership.banned"),
    ("FLOOD_WAIT_60", "account.rate"),
    ("SLOWMODE_WAIT_30", "frequency.rate"),
    ("Connection timed out", "network.connection"),
    ("REQUEST_CHAT_RESTRICTED_OTHER", "unknown"),
])
def test_other_errors_keep_their_own_meaning(text, expected):
    assert classify_asset_failure({"error_message": text})["code"] == expected


@pytest.mark.parametrize("mode", ["goal", "one_pass"])
@pytest.mark.parametrize("exc", [
    RuntimeError(RESTRICTED), RuntimeError("RPCError 400: CHAT_RESTRICTED"),
    ChatRestrictedError("request refused"),
])
def test_restriction_ends_current_target_on_first_rejection(case, monkeypatch, mode, exc):
    monkeypatch.setitem(rt.TELEGRAM_CLIENTS, 2, case.client)
    monkeypatch.setattr(rt, "connect_account", AsyncMock(side_effect=AssertionError("offline")))
    case.worker._send_delivery.side_effect = exc

    async def run():
        target, = await case.worker._fetch_all_targets()
        await case.worker._process_target({}, {"delivery_mode": "forward"}, {"execution_mode": mode}, target, 0, 0, {}, {})
        assert not await case.worker._fetch_due_targets(10)
        return (await case.worker._fetch_all_targets())[0]

    target = asyncio.run(asyncio.wait_for(run(), timeout=5))
    with sqlite3.connect(case.path) as conn:
        conn.row_factory = sqlite3.Row
        records = [dict(r) for r in conn.execute("SELECT * FROM group_message_send_records")]
        assert len(records) == 1
        assert not conn.execute("SELECT 1 FROM asset_group_message_target_accounts WHERE status <> 'ready'").fetchall()
    row, = records
    assert (row["status"], row["delivery_status"], row["account_id"]) == ("failed", "not_sent", 1)
    assert classify_asset_failure(row)["code"] == "target.chat_restricted"
    assert "未识别错误" not in row["error_message"]
    assert (target["status"], target["blocked_reason_code"]) == ("blocked", "TARGET_CHAT_RESTRICTED")
    assert target["failed_count"] == 1 and target["next_send_at"] is None
    rt.mark_tg_resource_availability.assert_not_awaited()
    rt.mark_account_joined_group_left_best_effort.assert_not_awaited()
    rt._ensure_account_runtime_ready.assert_awaited_once()
    case.worker._send_delivery.assert_awaited_once()
    case.worker._rotate_asset_account_network.assert_not_awaited()


def test_resume_does_not_repeat_legacy_failed_record_in_this_period(case, monkeypatch):
    monkeypatch.setattr(case.worker, "_confirm_delivery_after_delay", AsyncMock(return_value=True))
    with sqlite3.connect(case.path) as conn:
        conn.execute("UPDATE asset_group_message_targets SET status='cooling',failed_count=1")
        conn.execute("""INSERT INTO group_message_send_records(
                          task_id,group_link,account_id,round_index,status,delivery_status,error_message)
                        VALUES (7,'example',1,2,'failed','sending',?)""", ("未识别错误：" + RESTRICTED,))

    async def run():
        target, = await case.worker._fetch_due_targets(10)
        await case.worker._process_target({}, {}, {"execution_mode": "goal"}, target, 2, 0, {}, {})
        return (await case.worker._fetch_all_targets())[0]

    result = asyncio.run(asyncio.wait_for(run(), timeout=5))
    case.worker._send_delivery.assert_not_awaited()
    rt._ensure_account_runtime_ready.assert_not_awaited()
    assert result["blocked_reason_code"] == "TARGET_CHAT_RESTRICTED"
    assert result["failed_count"] == 1
    assert result["status"] == "blocked"


def test_old_period_restriction_does_not_disable_next_snapshot(case, monkeypatch):
    with sqlite3.connect(case.path) as conn:
        conn.execute("""INSERT INTO group_message_send_records(
                          task_id,group_link,account_id,round_index,status,delivery_status,error_message)
                        VALUES (7,'example',1,1,'failed','sending',?)""", (RESTRICTED,))
    monkeypatch.setattr(case.worker, "_confirm_delivery_after_delay", AsyncMock(return_value=True))

    async def run():
        target, = await case.worker._fetch_due_targets(10)
        await case.worker._process_target({}, {}, {"execution_mode": "one_pass"}, target, 2, 0, {}, {})
        return (await case.worker._fetch_all_targets())[0]

    result = asyncio.run(asyncio.wait_for(run(), timeout=5))
    assert result["status"] == "completed"
    case.worker._send_delivery.assert_awaited_once()


def test_restriction_during_permission_check_stops_before_delivery(case):
    case.client.get_permissions.side_effect = ChatRestrictedError("request refused")

    async def run():
        target, = await case.worker._fetch_due_targets(10)
        config = {"execution_mode": "goal", "transient_retry_limit": 3}
        await case.worker._process_target({}, {}, config, target, 0, 0, {}, {})
        return (await case.worker._fetch_all_targets())[0]

    result = asyncio.run(asyncio.wait_for(run(), timeout=5))
    assert result["blocked_reason_code"] == "TARGET_CHAT_RESTRICTED"
    assert result["status"] == "blocked" and result["skipped_count"] == 1
    case.worker._send_delivery.assert_not_awaited()
    case.client.get_permissions.assert_awaited_once()
    rt.mark_tg_resource_availability.assert_not_awaited()
    rt.mark_account_joined_group_left_best_effort.assert_not_awaited()
