"""Offline readback and scheduling tests. No client or data outside the temporary fixture."""
import asyncio
from contextlib import closing
import json
import sqlite3
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from telethon import errors, types
from test_asset_joined_only import case, rt


GREETING = "大家好，稍后更新安排。"
BODY = "本周三下午三点开会。"
CONFIG = {"delivery_mode": "direct", "greeting_enabled": True,
          "greeting_text": GREETING, "greeting_delay_seconds": 2}
POLICY = {"execution_mode": "goal", "end_condition": "per_group_complete",
          "network_failure_strategy": "rotate_known_healthy", "per_group_send_limit": 1,
          "delivery_check_delay_seconds": 1, "batch_interval_seconds": 214}


def message(text=BODY, *, message_id=66, peer=123, outgoing=True, media=None):
    return SimpleNamespace(id=message_id, out=outgoing, peer_id=types.PeerChannel(peer),
                           message=text, raw_text=text, media=media, empty=False)


@pytest.fixture
def sender(case, monkeypatch):
    del case.worker._send_delivery
    case.worker._render_message.return_value = BODY
    case.client.send_message = AsyncMock(return_value=message(GREETING))
    case.client.edit_message = AsyncMock(side_effect=TimeoutError())
    case.client.send_file = AsyncMock()
    case.client.get_messages.return_value = message()
    monkeypatch.setattr(rt, "RUNTIME_DB_ACCESS_LOCK", asyncio.Lock())
    monkeypatch.setattr(rt, "connect_account", AsyncMock(return_value={"ok": False, "message": "offline"}))
    monkeypatch.setattr(rt.asyncio, "sleep", AsyncMock())
    # This fixture models one sender; failover has dedicated scheduling tests.
    with sqlite3.connect(case.path) as conn:
        conn.execute("UPDATE asset_group_message_targets SET candidate_account_ids='[1]' WHERE task_id=7")
        conn.execute("DELETE FROM asset_group_message_target_accounts WHERE task_id=7 AND account_id<>1")
    return case


def snapshot(sender):
    with closing(sqlite3.connect(sender.path)) as db:
        db.row_factory = sqlite3.Row
        records = [dict(r) for r in db.execute("SELECT * FROM group_message_send_records ORDER BY id")]
        actions = db.execute("SELECT count(*) FROM action_counters WHERE kind='gmsg'").fetchone()[0]
        targets = [dict(t) for t in db.execute("SELECT * FROM asset_group_message_targets ORDER BY id")]
    return targets, records, actions


async def dispatch(sender, target, content=CONFIG, mode="goal"):
    policy = {**POLICY, "execution_mode": mode}
    await sender.worker._process_target({}, dict(content), policy, target, 0, 0, {}, {})


def run(sender, *, mode="goal", content=CONFIG):
    async def process():
        target, = await sender.worker._fetch_all_targets()
        await dispatch(sender, target, content, mode)

    asyncio.run(asyncio.wait_for(process(), timeout=5))
    targets, records, actions = snapshot(sender)
    target, = targets
    record, = records
    assert (actions, record["account_id"], record["tg_message_id"]) == (1, 1, "66")
    assert all(c.args[0] == 1 for c in rt._ensure_account_runtime_ready.await_args_list)
    sender.client.send_message.assert_awaited_once()
    assert sender.client.send_message.await_args.args[:2] == (sender.entity, GREETING)
    sender.client.send_file.assert_not_awaited()
    sender.worker._rotate_asset_account_network.assert_not_awaited()
    rt.TaskWorker._join_group.assert_not_awaited()
    assert not asyncio.run(sender.worker._fetch_due_targets(10))
    return target, record


def assert_only_readbacks(sender, *, edit_count=1):
    assert sender.client.edit_message.await_count == edit_count
    for call in sender.client.edit_message.await_args_list:
        assert call.args[:3] == (sender.entity, 66, BODY)
    reads = sender.client.get_messages.await_args_list
    assert 1 <= len(reads) <= 2
    for call in reads:
        assert call.args[0].id == sender.entity.id
        assert call.kwargs["ids"] == 66 and "limit" not in call.kwargs


def assert_verified(target, record):
    assert (target["status"], target["send_count"], target["failed_count"]) == ("completed", 1, 0)
    assert (record["status"], record["delivery_status"]) == ("sent", "confirmed")


@pytest.mark.parametrize("mode", ["goal", "one_pass"])
@pytest.mark.parametrize("first_read", ["match", "timeout", "stale"])
def test_edit_timeout_recovers_only_by_original_id(sender, mode, first_read):
    first = {"match": message(), "timeout": TimeoutError(), "stale": message(GREETING)}[first_read]
    sender.client.get_messages.side_effect = [first, message()]
    result = run(sender, mode=mode)
    assert_only_readbacks(sender)
    assert_verified(*result)


@pytest.mark.parametrize("result", [
    message(GREETING), message("其他正文"), message(message_id=67),
    message(peer=456), message(outgoing=False), None, TimeoutError(), errors.ChannelPrivateError(None),
], ids=["greeting", "different-text", "other-id", "other-group", "incoming", "absent", "timeout", "permission"])
def test_unverified_message_never_counts_or_sends_again(sender, result):
    sender.client.get_messages.side_effect = [result, result]
    target, row = run(sender)
    assert_only_readbacks(sender)
    assert (target["status"], target["send_count"]) == ("blocked", 0)
    assert row["status"] != "sent" and row["delivery_status"] != "confirmed"


def with_photo(tmp_path):
    file = tmp_path / "meeting.jpg"
    file.write_bytes(b"isolated")
    return {**CONFIG, "attachment": {"path": str(file), "mime_type": "image/jpeg", "name": file.name}}


@pytest.mark.parametrize("present", [True, False])
def test_image_edit_requires_media_in_readback(sender, tmp_path, present):
    media = types.MessageMediaPhoto(photo=types.PhotoEmpty(id=42)) if present else None
    sender.client.get_messages.return_value = message(media=media)
    target, row = run(sender, content=with_photo(tmp_path))
    assert_only_readbacks(sender)
    if present:
        assert_verified(target, row)
    else:
        assert (target["status"], target["send_count"]) == ("blocked", 0)
        assert row["delivery_status"] != "confirmed"


def test_no_attachment_after_photo_rejection_and_text_edit_timeout(sender, tmp_path):
    sender.client.edit_message.side_effect = [RuntimeError("CHAT_SEND_PHOTOS_FORBIDDEN"), TimeoutError()]
    target, row = run(sender, content=with_photo(tmp_path))
    assert_only_readbacks(sender, edit_count=2)
    first, second = sender.client.edit_message.await_args_list
    assert first.kwargs["file"] and not second.kwargs.get("file")
    assert_verified(target, row)
    timings, = [e for e in json.loads(row["network_trace"]) if e.get("phase") == "edit_timings"]
    assert timings["error_type"] == "TimeoutError" and timings["stage"] == "edit"


def test_progress_replaces_previous_snapshot_without_losing_final_timing(sender, tmp_path):
    async def upload(file, *, progress_callback):
        await progress_callback(33, 100)
        _, records, _ = snapshot(sender)
        rt.app_db._public_group_edit_diagnostics(records[0])
        assert records[0]["edit_timings"] == {"upload_percent": 33, "stage": "upload", "edit_started": False}
        return None, object(), None

    sender.client._file_to_media = upload
    sender.client.edit_message.side_effect = [RuntimeError("CHAT_SEND_PHOTOS_FORBIDDEN"), message()]
    target, row = run(sender, content=with_photo(tmp_path))
    assert_verified(target, row)
    events = json.loads(row["network_trace"])
    progress, = [e for e in events if e["phase"] == "edit_timings"]
    assert progress["stage"] == "complete" and "error_type" not in progress
    assert {"upload_ms", "edit_ms", "total_ms"} <= set(progress)
    assert progress["upload_percent"] == 100 and progress["edit_started"] is True
    assert_only_readbacks(sender, edit_count=2)


@pytest.mark.parametrize("timeout", [True, False])
def test_timings_recorded_for_edit(sender, timeout):
    if not timeout:
        sender.client.edit_message.side_effect = None
        sender.client.edit_message.return_value = message()
    _, row = run(sender)
    traces = json.loads(row["network_trace"])
    assert len([e for e in traces if e.get("phase") == "edit_timings"]) == 1


def add_targets(sender, extra):
    with closing(sqlite3.connect(sender.path)) as db:
        db.execute("UPDATE asset_group_message_targets SET candidate_account_ids='[1]'")
        db.execute("DELETE FROM asset_group_message_target_accounts WHERE account_id=2")
        for i in range(10, 10 + extra):
            db.execute("""INSERT INTO asset_group_message_targets(id,task_id,group_link,tg_chat_id,candidate_account_ids)
                          VALUES(?,7,?,'123','[1]')""", (i, f"other{i}"))
            db.execute("INSERT INTO asset_group_message_target_accounts(task_id,target_id,account_id) VALUES(7,?,1)", (i,))
        db.commit()


def test_consecutive_unverified_edits_hold_account_for_remaining_targets(sender):
    add_targets(sender, 2)
    sender.client.get_messages.return_value = message(GREETING)

    async def process():
        first, second, third = await sender.worker._fetch_all_targets()
        await dispatch(sender, first)
        await dispatch(sender, second)
        await dispatch(sender, third)

    asyncio.run(asyncio.wait_for(process(), timeout=6))
    with closing(sqlite3.connect(sender.path)) as db:
        status = db.execute("""SELECT status,last_error_code FROM asset_group_message_target_accounts
                               WHERE task_id=7 AND account_id=1 AND target_id=11""").fetchone()
    assert status == ("blocked", "EDIT_UNCERTAIN_HOLD")
    targets, records, actions = snapshot(sender)
    assert (len(records), actions, sender.client.send_message.await_count, sender.client.edit_message.await_count) == (2, 2, 2, 2)
    assert all(t["status"] == "blocked" and not t["send_count"] for t in targets)
    assert all(c.args[0] == 1 for c in rt._ensure_account_runtime_ready.await_args_list)


def test_already_queued_target_respects_new_platform_restriction(sender):
    class QueueGate:
        async def __aenter__(self):
            # A previous item on this account became restricted before releasing the send lock.
            await sender.worker._block_account_for_asset_task(1, "account.restricted", "PEER_FLOOD")

        async def __aexit__(self, *args):
            pass

    rt.ASSET_ACCOUNT_SEND_LOCKS[1] = QueueGate()

    async def process():
        target, = await sender.worker._fetch_all_targets()
        await dispatch(sender, target)

    asyncio.run(asyncio.wait_for(process(), timeout=5))
    targets, _, actions = snapshot(sender)
    assert targets[0]["status"] == "blocked" and not actions
    sender.client.send_message.assert_not_awaited()
    sender.client.edit_message.assert_not_awaited()
    rt._ensure_account_runtime_ready.assert_not_awaited()


@pytest.mark.parametrize("problem", ["timeout", "incoming", "wrong_group", "wrong_body", "client_replaced"])
def test_successful_receipt_does_not_substitute_for_readback(sender, problem):
    reply = message("other") if problem == "wrong_body" else message()
    sender.client.edit_message.side_effect = None
    sender.client.edit_message.return_value = reply
    if problem == "timeout":
        sender.client.get_messages.side_effect = TimeoutError()
    elif problem == "incoming":
        sender.client.get_messages.return_value = message(outgoing=False)
    elif problem == "wrong_group":
        sender.client.get_messages.return_value = message(peer=321)
    elif problem == "wrong_body":
        sender.client.get_messages.return_value = reply
    else:
        async def replace(*args, **kwargs):
            rt.TELEGRAM_CLIENTS[1] = object()
            return message()
        sender.client.get_messages.side_effect = replace
    target, record = run(sender)
    assert_only_readbacks(sender)
    assert target["send_count"] == 0
    assert (record["status"], record["delivery_status"]) == ("failed", "uncertain")


def test_success_between_uncertain_edits_breaks_hold_streak(sender):
    add_targets(sender, 2)
    sender.client.get_messages.side_effect = [TimeoutError(), TimeoutError(), message(), TimeoutError(), TimeoutError()]

    async def process():
        for target in await sender.worker._fetch_all_targets():
            await dispatch(sender, target)

    asyncio.run(asyncio.wait_for(process(), timeout=8))
    _, records, _ = snapshot(sender)
    assert [r["delivery_status"] for r in records] == ["uncertain", "confirmed", "uncertain"]
    assert all("account_hold" not in r["network_trace"] for r in records)


def test_account_hold_finishes_only_exhausted_pending_or_cooling_targets(sender):
    add_targets(sender, 3)
    with closing(sqlite3.connect(sender.path)) as db:
        db.execute("UPDATE asset_group_message_targets SET status='cooling', next_send_at='2099-01-01' WHERE id=10")
        db.execute("UPDATE asset_group_message_targets SET candidate_account_ids='[1,2]' WHERE id=11")
        db.execute("INSERT INTO asset_group_message_target_accounts(task_id,target_id,account_id) VALUES(7,11,2)")
        db.commit()
    asyncio.run(sender.worker._block_account_for_asset_task(1, "EDIT_UNCERTAIN_HOLD", "已停派"))
    targets, records, _ = snapshot(sender)
    assert [r["status"] for r in targets] == ["blocked", "blocked", "pending", "blocked"]
    assert targets[1]["next_send_at"] is None and "已停派" in targets[1]["blocked_reason"]
    assert not records


def test_timeout_after_receipt_does_not_reactivate_held_account(sender):
    add_targets(sender, 2)
    sender.client.edit_message.side_effect = None
    sender.client.edit_message.return_value = message()
    sender.client.get_messages.side_effect = TimeoutError()

    async def process():
        for target in (await sender.worker._fetch_all_targets())[:2]:
            await dispatch(sender, target)
        assert await sender.worker._no_actionable_targets(POLICY)
    asyncio.run(asyncio.wait_for(process(), timeout=8))
    targets, records, _ = snapshot(sender)
    assert all(t["status"] == "blocked" and not t["send_count"] for t in targets)
    assert len(records) == 2
    with closing(sqlite3.connect(sender.path)) as db:
        assert db.execute("SELECT COUNT(*) FROM asset_group_message_target_accounts WHERE status='blocked'").fetchone()[0] == 3


@pytest.mark.parametrize("mode", ["goal", "one_pass"])
def test_last_batch_with_no_dispatchable_group_exits_before_sleep(sender, mode):
    add_targets(sender, 0)

    async def process():
        await sender.worker._block_account_for_asset_task(1, "account.restricted", "PEER_FLOOD")
        await sender.worker._dispatch_period({}, dict(CONFIG), {**POLICY, "execution_mode": mode}, 0)

    asyncio.run(asyncio.wait_for(process(), timeout=5))
    targets, records, actions = snapshot(sender)
    assert targets[0]["status"] == "blocked" and not records and not actions
    assert all(call.args[0] != POLICY["batch_interval_seconds"] for call in rt.asyncio.sleep.await_args_list)
    sender.client.send_message.assert_not_awaited()

