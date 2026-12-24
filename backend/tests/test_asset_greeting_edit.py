"""Offline integration checks for editing a single direct greeting in place."""
import asyncio
from contextlib import closing
import sqlite3
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from telethon import types
from test_asset_joined_only import case, rt


GREETING = "大家好，稍后更新会议安排。"
BODY = "周五下午三点在会议室开会。"
CONFIG = {"delivery_mode": "direct", "greeting_enabled": True,
          "greeting_text": GREETING, "greeting_delay_seconds": 7}


@pytest.fixture
def sender(case, monkeypatch):
    del case.worker._send_delivery
    case.worker._render_message.return_value = BODY
    case.client.send_message = AsyncMock(return_value=SimpleNamespace(id=66, message=GREETING))
    case.client.edit_message = AsyncMock(return_value=SimpleNamespace(id=66, message=BODY))
    case.client.send_file = AsyncMock(return_value=SimpleNamespace(id=67))
    case.client.get_messages.return_value = SimpleNamespace(
        id=66, message=BODY, empty=False, out=True, peer_id=types.PeerChannel(case.entity.id))
    case.client.forward_messages = AsyncMock(return_value=SimpleNamespace(id=66))
    case.bot_result = SimpleNamespace(click=AsyncMock(return_value=SimpleNamespace(id=66)))
    case.client.inline_query = AsyncMock(return_value=[case.bot_result])
    monkeypatch.setattr(rt, "connect_account", AsyncMock(return_value={"ok": False, "message": "offline"}))
    monkeypatch.setattr(rt.asyncio, "sleep", AsyncMock())
    # This fixture models one sender; failover has dedicated scheduling tests.
    with sqlite3.connect(case.path) as conn:
        conn.execute("UPDATE asset_group_message_targets SET candidate_account_ids='[1]' WHERE task_id=7")
        conn.execute("DELETE FROM asset_group_message_target_accounts WHERE task_id=7 AND account_id<>1")
    return case


def read(sender):
    with closing(sqlite3.connect(sender.path)) as conn:
        conn.row_factory = sqlite3.Row
        record, = conn.execute("SELECT * FROM group_message_send_records WHERE task_id=7")
        target, = conn.execute("SELECT * FROM asset_group_message_targets WHERE task_id=7")
        count = conn.execute("SELECT COUNT(*) FROM action_counters WHERE kind='gmsg'").fetchone()[0]
        return dict(target), dict(record), count


async def dispatch(sender, content, mode):
    target, = await sender.worker._fetch_all_targets()
    policy = {"execution_mode": mode, "end_condition": "per_group_complete",
              "network_failure_strategy": "rotate_known_healthy", "per_group_send_limit": 1,
              "delivery_check_delay_seconds": 1}
    await sender.worker._process_target({"name": "例会"}, content, policy, target, 0, 0, {}, {})


def run(sender, content=None, mode="goal"):
    asyncio.run(asyncio.wait_for(dispatch(sender, dict(CONFIG if content is None else content), mode), timeout=5))
    rt.TaskWorker._join_group.assert_not_awaited()
    sender.worker._rotate_asset_account_network.assert_not_awaited()
    return read(sender)


@pytest.mark.parametrize("mode", ["goal", "one_pass"])
@pytest.mark.parametrize("template_mode", ["rotation", "ai"])
def test_edit_preserves_original_id_and_counts_greeting_at_send(sender, mode, template_mode):
    events = []

    async def delay(seconds):
        target, rec, actions = read(sender)
        events.append((seconds, rec["delivery_status"], rec["tg_message_id"], actions, target["send_count"]))

    async def edit(*args, **kwargs):
        target, rec, actions = read(sender)
        events.append(("edit", rec["delivery_status"], rec["tg_message_id"], actions, target["send_count"]))
        return SimpleNamespace(id=66, message=BODY)

    sender.client.edit_message.side_effect = edit
    rt.asyncio.sleep.side_effect = delay
    target, rec, count = run(sender, {**CONFIG, "template_mode": template_mode}, mode)
    sender.client.send_message.assert_awaited_once()
    assert sender.client.send_message.await_args.args[:2] == (sender.entity, GREETING)
    sender.client.edit_message.assert_awaited_once()
    assert sender.client.edit_message.await_args.args[:3] == (sender.entity, 66, BODY)
    assert events[:2] == [(7, "greeting_wait", "66", 1, 0), ("edit", "greeting_editing", "66", 1, 0)]
    assert sender.client.get_messages.await_args.kwargs["ids"] == 66
    assert (rec["status"], rec["delivery_status"], rec["tg_message_id"]) == ("sent", "confirmed", "66")
    assert (count, rec["attempt_count"], target["send_count"], target["status"]) == (1, 1, 1, "completed")
    sender.worker._render_message.assert_awaited_once()


def test_media_is_attached_on_edit_without_second_send(sender, tmp_path):
    path = tmp_path / "agenda.jpg"
    path.write_bytes(b"offline")
    sender.client.edit_message.return_value.media = SimpleNamespace(photo=True)
    sender.client.get_messages.return_value.media = types.MessageMediaPhoto(photo=types.PhotoEmpty(id=88))
    target, rec, count = run(sender, {**CONFIG, "attachment": {"path": str(path)}})
    sender.client.send_file.assert_not_awaited()
    sender.client.send_message.assert_awaited_once()
    assert sender.client.send_message.await_args.args[:2] == (sender.entity, GREETING)
    assert not sender.client.send_message.await_args.kwargs.get("file")
    sender.client.edit_message.assert_awaited_once()
    edit = sender.client.edit_message.await_args
    assert edit.args[:3] == (sender.entity, 66, BODY)
    assert str(edit.kwargs["file"]) == str(path)
    assert (target["send_count"], rec["delivery_status"], count) == (1, "confirmed", 1)


@pytest.mark.parametrize("content", [{}, {**CONFIG, "greeting_enabled": False},
                                     {**CONFIG, "delivery_mode": "forward", "forward_message_url": "https://t.me/source/10"},
                                     {**CONFIG, "delivery_mode": "inline", "inline_bot_username": "offline_bot"}],
                         ids=["unchanged-default", "explicit-off", "forward", "inline"])
def test_other_modes_and_disabled_keep_original_behavior(sender, content):
    target, rec, count = run(sender, content)
    assert (target["status"], rec["delivery_status"], count) == ("completed", "confirmed", 1)
    sender.client.edit_message.assert_not_awaited()
    if content.get("delivery_mode") == "forward":
        sender.client.forward_messages.assert_awaited_once()
        sender.client.send_message.assert_not_awaited()
    elif content.get("delivery_mode") == "inline":
        sender.bot_result.click.assert_awaited_once()
        sender.client.send_message.assert_not_awaited()
    else:
        sender.client.send_message.assert_awaited_once_with(sender.entity, BODY)


@pytest.mark.parametrize("issue", ["missing-file", "long-caption", "long-body", "empty-body", "empty-greeting"])
def test_invalid_final_message_rejected_before_greeting(sender, tmp_path, issue):
    content = dict(CONFIG)
    if issue in {"missing-file", "long-caption"}:
        path = tmp_path / "agenda.jpg"
        content["attachment"] = {"path": str(path)}
        if issue == "long-caption":
            path.write_bytes(b"offline")
            sender.worker._render_message.return_value = "x" * 1025
    elif issue == "long-body":
        sender.worker._render_message.return_value = "x" * 4097
    elif issue == "empty-body":
        sender.worker._render_message.return_value = ""
    else:
        content["greeting_text"] = "   "
    target, _, count = run(sender, content, mode="one_pass")
    assert (target["status"], count) == ("blocked", 0)
    sender.client.send_message.assert_not_awaited()
    sender.client.send_file.assert_not_awaited()
    sender.client.edit_message.assert_not_awaited()


@pytest.mark.parametrize("mode", ["goal", "one_pass"])
@pytest.mark.parametrize("exc,delivery", [(RuntimeError("MESSAGE_EDIT_TIME_EXPIRED"), "edit_failed"),
                                          (TimeoutError(), "uncertain")])
def test_failed_edit_never_replays_greeting_or_body(sender, mode, exc, delivery):
    sender.client.edit_message.side_effect = exc
    sender.client.get_messages.side_effect = TimeoutError()
    target, rec, count = run(sender, mode=mode)
    assert (target["status"], target["send_count"], count) == ("blocked", 0, 1)
    assert (rec["status"], rec["delivery_status"], rec["tg_message_id"]) == ("failed", delivery, "66")
    assert rec["error_message"]
    sender.client.send_message.assert_awaited_once()
    sender.client.edit_message.assert_awaited_once()
    sender.client.send_file.assert_not_awaited()
    assert not asyncio.run(sender.worker._fetch_due_targets(10))


def test_timeout_while_sending_greeting_does_not_attempt_edit_or_resend(sender):
    sender.client.send_message.side_effect = TimeoutError()
    target, rec, count = run(sender)
    assert (target["status"], rec["delivery_status"], count) == ("blocked", "uncertain", 0)
    sender.client.send_message.assert_awaited_once()
    assert sender.client.send_message.await_args.args[:2] == (sender.entity, GREETING)
    sender.client.edit_message.assert_not_awaited()


def test_quota_denied_before_greeting(sender, monkeypatch):
    monkeypatch.setattr(rt, "_check_group_message_risk", AsyncMock(return_value={"allow": False, "reason": "已达 gmsg 每日上限"}))
    target, rec, count = run(sender)
    assert (target["status"], rec["delivery_status"], count) == ("blocked", "not_sent", 0)
    sender.client.send_message.assert_not_awaited()
    sender.client.edit_message.assert_not_awaited()


def test_cancel_during_delay_stops_edit_and_prevents_replay(sender):
    async def cancel(seconds):
        if seconds == 7:
            sender.worker.status = "paused"
            raise asyncio.CancelledError()

    rt.asyncio.sleep.side_effect = cancel
    with pytest.raises(asyncio.CancelledError):
        run(sender)
    _, rec, count = read(sender)
    assert (rec["delivery_status"], rec["tg_message_id"], count) == ("edit_interrupted", "66", 1)
    sender.worker.status = "running"
    rt.asyncio.sleep.side_effect = None
    target, _, count = run(sender)
    assert count == 1 and not target["send_count"] and target["status"] == "blocked"
    sender.client.send_message.assert_awaited_once()
    sender.client.edit_message.assert_not_awaited()


@pytest.mark.parametrize("status,stage", [
    ("sending", "greeting_wait"), ("sending", "greeting_editing"),
    ("failed", "edit_failed"), ("failed", "edit_interrupted"),
])
def test_resume_after_interruption_never_creates_a_new_message(sender, status, stage):
    with sqlite3.connect(sender.path) as conn:
        conn.execute("""INSERT INTO group_message_send_records(task_id,account_id,group_link,status,
                         delivery_status,tg_message_id,round_index) VALUES(7,1,'example',?,?,'66',0)""",
                     (status, stage))
    target, rec, _ = run(sender)
    assert (target["status"], target["send_count"], rec["tg_message_id"]) == ("blocked", 0, "66")
    sender.client.send_message.assert_not_awaited()
    sender.client.edit_message.assert_not_awaited()


def test_deleted_after_edit_is_not_counted_or_reposted(sender):
    sender.client.get_messages.return_value = None
    target, rec, count = run(sender)
    assert (target["status"], target["send_count"], rec["delivery_status"], count) == ("blocked", 0, "deleted", 1)
    sender.client.send_message.assert_awaited_once()
    sender.client.edit_message.assert_awaited_once()


@pytest.mark.parametrize("problem", ["missing-receipt", "wrong-id", "original-still-visible", "both-still-greeting"])
def test_unverified_or_mismatched_edit_never_confirms(sender, problem):
    sender.client.get_messages.return_value = SimpleNamespace(id=66, message=BODY, empty=False)
    if problem == "missing-receipt":
        sender.client.edit_message.return_value = None
    elif problem == "wrong-id":
        sender.client.edit_message.return_value = SimpleNamespace(id=67, message=BODY)
    else:
        sender.client.get_messages.return_value = SimpleNamespace(id=66, message=GREETING, empty=False)
        if problem == "both-still-greeting":
            sender.client.edit_message.return_value = SimpleNamespace(id=66, message=GREETING)
    target, rec, count = run(sender)
    assert (target["status"], target["send_count"], count) == ("blocked", 0, 1)
    assert (rec["status"], rec["delivery_status"], rec["tg_message_id"]) == ("failed", "uncertain", "66")
    sender.client.send_message.assert_awaited_once()
    sender.client.edit_message.assert_awaited_once()
    assert not asyncio.run(sender.worker._fetch_due_targets(10))


def test_lost_membership_during_delay_prevents_edit(sender):
    from telethon import errors

    async def lose_membership(seconds):
        if seconds == 7:
            sender.client.get_permissions.side_effect = errors.UserNotParticipantError(None)

    rt.asyncio.sleep.side_effect = lose_membership
    target, rec, count = run(sender)
    assert sender.client.get_permissions.await_count == 2
    assert (target["status"], target["send_count"], count) == ("blocked", 0, 1)
    assert (rec["status"], rec["delivery_status"], rec["tg_message_id"]) == ("failed", "edit_failed", "66")
    sender.client.send_message.assert_awaited_once()
    sender.client.edit_message.assert_not_awaited()
    assert not asyncio.run(sender.worker._fetch_due_targets(10))


def test_greeting_variables_are_replaced_for_original_group(sender):
    content = {**CONFIG, "greeting_text": "{group_name}，大家好！{task_name}（{account_name}）"}
    target, rec, count = run(sender, content)
    sender.client.send_message.assert_awaited_once()
    assert sender.client.send_message.await_args.args[:2] == (sender.entity, "example，大家好！例会（1）")
    assert sender.client.edit_message.await_args.args[:3] == (sender.entity, 66, BODY)
    assert (target["send_count"], rec["delivery_status"], count) == (1, "confirmed", 1)


@pytest.mark.parametrize("missing", ["receipt", "readback"])
def test_edit_without_requested_media_is_not_confirmed(sender, tmp_path, missing):
    path = tmp_path / "agenda.jpg"
    path.write_bytes(b"offline")
    receipt = sender.client.edit_message.return_value
    checked = sender.client.get_messages.return_value
    receipt.media = None if missing == "receipt" else SimpleNamespace(photo=True)
    checked.media = None if missing == "readback" else types.MessageMediaDocument(document=types.DocumentEmpty(id=12))
    target, rec, count = run(sender, {**CONFIG, "attachment": {"path": str(path)}})
    assert (target["status"], target["send_count"], count) == ("blocked", 0, 1)
    assert (rec["status"], rec["delivery_status"], rec["tg_message_id"]) == ("failed", "uncertain", "66")
    sender.client.send_message.assert_awaited_once()
    sender.client.edit_message.assert_awaited_once()
    sender.client.send_file.assert_not_awaited()

