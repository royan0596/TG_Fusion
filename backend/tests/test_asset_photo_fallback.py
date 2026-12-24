"""Photo rejection recovery using the real asset worker, isolated SQLite and simulated clients."""
import asyncio
from contextlib import closing
import json
import sqlite3
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from telethon import errors, types
from test_asset_joined_only import case, rt


BODY = "本周三下午三点开会，地点为一楼会议室。"
GREETING = "大家好，下面是本周会议安排。"
SOURCE = "https://t.me/source/88"
PHOTO_ERROR = "RPCError 403: CHAT_SEND_PHOTOS_FORBIDDEN (caused by SendMediaRequest)"


def receipt(text=BODY):
    return SimpleNamespace(id=66, message=text, raw_text=text, media=None, empty=False)


@pytest.fixture(params=["goal", "one_pass"])
def photo(case, request, tmp_path, monkeypatch):
    del case.worker._send_delivery
    del case.worker._render_message
    path = tmp_path / "briefing.jpg"
    path.write_bytes(b"offline")
    case.mode = request.param
    case.content = {"delivery_mode": "direct", "templates": [BODY],
                    "attachment": {"path": str(path), "mime_type": "image/jpeg", "name": path.name}}
    case.client.send_file = AsyncMock(side_effect=RuntimeError(PHOTO_ERROR))
    case.client.send_message = AsyncMock(return_value=receipt())
    case.client.edit_message = AsyncMock()
    case.client.forward_messages = AsyncMock(side_effect=RuntimeError(
        "RPCError 403: CHAT_SEND_PHOTOS_FORBIDDEN (caused by ForwardMessagesRequest)"))
    case.client.get_messages.return_value = receipt()
    monkeypatch.setattr(rt, "connect_account", AsyncMock(return_value={"ok": False, "message": "offline"}))
    monkeypatch.setattr(rt.asyncio, "sleep", AsyncMock())
    # This fixture models one sender; failover has dedicated scheduling tests.
    with sqlite3.connect(case.path) as conn:
        conn.execute("UPDATE asset_group_message_targets SET candidate_account_ids='[1]' WHERE task_id=7")
        conn.execute("DELETE FROM asset_group_message_target_accounts WHERE task_id=7 AND account_id<>1")
    return case


def dispatch(photo):
    async def process():
        worker = photo.worker
        target, = await worker._fetch_all_targets()
        policy = {"execution_mode": photo.mode, "end_condition": "per_group_complete",
                  "per_group_send_limit": 1, "network_failure_strategy": "rotate_known_healthy",
                  "delivery_check_delay_seconds": 1}
        await worker._process_target({}, photo.content, policy, target, 0, 0, {}, {})
        target, = await worker._fetch_all_targets()
        return target

    target = asyncio.run(asyncio.wait_for(process(), timeout=5))
    with closing(sqlite3.connect(photo.path)) as db:
        db.row_factory = sqlite3.Row
        records = [dict(row) for row in db.execute("SELECT * FROM group_message_send_records WHERE task_id=7")]
        actions = dict(db.execute("SELECT kind,count(*) FROM action_counters GROUP BY kind"))
    assert len(records) == 1, [(row["account_id"], row["status"]) for row in records]
    row = records[0]
    assert row["account_id"] == 1 and actions["join"] == 15
    assert all(call.args[0] == 1 for call in rt._ensure_account_runtime_ready.await_args_list)
    rt.TaskWorker._join_group.assert_not_awaited()
    photo.worker._rotate_asset_account_network.assert_not_awaited()
    phases = [e.get("phase") for e in json.loads(row["network_trace"] or "[]")]
    return target, row, actions.get("gmsg", 0), phases.count("photo_text_fallback")


def assert_text_delivered(photo, result):
    target, row, actions, fallback_count = result
    assert (target["status"], target["send_count"], actions) == ("completed", 1, 1)
    assert (row["status"], row["delivery_status"], row["tg_message_id"]) == ("sent", "confirmed", "66")
    assert row["attempt_count"] == fallback_count == 1
    assert photo.client.get_messages.await_args.kwargs["ids"] == 66


def assert_plain_send(photo, body=BODY):
    photo.client.send_message.assert_awaited_once()
    call = photo.client.send_message.await_args
    assert call.args[:2] == (photo.entity, body)
    assert not call.kwargs.get("file") and not call.kwargs.get("reply_to")


@pytest.mark.parametrize("length", [1, 70], ids=["caption", "long-text"])
def test_direct_rejected_photo_falls_back_once(photo, length):
    text = BODY * length
    photo.content["templates"] = [text]
    photo.client.send_message.return_value = photo.client.get_messages.return_value = receipt(text)
    result = dispatch(photo)
    photo.client.send_file.assert_awaited_once()
    assert_plain_send(photo, text)
    assert_text_delivered(photo, result)


def use_source(photo, caption=BODY, protected=False, *, has_photo=True, entities=None):
    photo.content = {"delivery_mode": "forward", "forward_message_url": SOURCE}
    source_photo = types.PhotoEmpty(id=12)
    post = SimpleNamespace(id=88, message=caption, raw_text=caption, text=caption, photo=source_photo, entities=entities,
                           media=types.MessageMediaPhoto(photo=source_photo), noforwards=protected)
    if not has_photo:
        post.media = types.MessageMediaDocument(document=types.DocumentEmpty(id=30))
        post.photo = None
    source = types.Channel(777, "Offline source", types.ChatPhotoEmpty(), None, broadcast=True,
                           noforwards=protected)

    async def resolve(key):
        return source if key == "source" else photo.entity

    async def get_message(entity, *, ids):
        return post if ids == 88 else receipt(caption)

    photo.client.get_entity.side_effect = resolve
    photo.client.get_messages.side_effect = get_message


def test_forward_rejection_uses_actual_caption_not_link(photo):
    use_source(photo)
    result = dispatch(photo)
    photo.client.forward_messages.assert_awaited_once()
    assert_plain_send(photo)
    assert result[1]["message_text"] == BODY
    assert photo.client.send_message.await_args.kwargs.get("link_preview") is False
    assert_text_delivered(photo, result)


@pytest.mark.parametrize("why", ["empty", "protected"])
def test_no_text_copy_from_missing_caption_or_protected_post(photo, why):
    use_source(photo, caption="" if why == "empty" else BODY, protected=why == "protected")
    target, _, actions, fallback_count = dispatch(photo)
    assert not target["send_count"] and not actions and not fallback_count
    photo.client.send_message.assert_not_awaited()


def use_greeting(photo):
    photo.content.update(greeting_enabled=True, greeting_text=GREETING, greeting_delay_seconds=3)
    photo.client.send_message.return_value = receipt(GREETING)


def test_rejected_greeting_edit_reuses_id_and_removes_file(photo):
    use_greeting(photo)
    photo.client.get_messages.return_value.out = True
    photo.client.get_messages.return_value.peer_id = types.PeerChannel(photo.entity.id)
    photo.client.edit_message.side_effect = [RuntimeError(PHOTO_ERROR), receipt()]
    result = dispatch(photo)
    assert_plain_send(photo, GREETING)
    photo.client.send_file.assert_not_awaited()
    media, plain = photo.client.edit_message.await_args_list
    assert media.args[:3] == plain.args[:3] == (photo.entity, 66, BODY)
    assert media.kwargs["file"] and not plain.kwargs.get("file")
    assert plain.kwargs.get("link_preview") is False
    assert_text_delivered(photo, result)


@pytest.mark.parametrize("reason", ["no-text", "muted", "timeout", "all-media"])
def test_only_an_explicit_photo_rejection_can_send_text(photo, reason):
    if reason == "no-text":
        photo.content["templates"] = []
    elif reason == "muted":
        photo.entity.banned_rights = types.ChatBannedRights(None, send_messages=True)
    elif reason == "timeout":
        photo.client.send_file.side_effect = TimeoutError()
    else:
        photo.client.send_file.side_effect = RuntimeError("CHAT_SEND_MEDIA_FORBIDDEN")
    target, _, actions, fallback_count = dispatch(photo)
    assert target["status"] == "blocked" and not actions and not fallback_count
    photo.client.send_message.assert_not_awaited()
    if reason == "muted":
        photo.client.send_file.assert_not_awaited()


def test_delivered_attachment_then_body_error_is_never_replayed(photo):
    photo.content["templates"] = [BODY * 70]
    photo.client.send_file.side_effect = None
    photo.client.send_file.return_value = SimpleNamespace(id=67)
    photo.client.send_message.side_effect = RuntimeError(PHOTO_ERROR)
    target, row, _, fallback_count = dispatch(photo)
    assert target["status"] == "blocked" and not fallback_count
    assert row["tg_message_id"] == "67"
    photo.client.send_file.assert_awaited_once()
    photo.client.send_message.assert_awaited_once()


@pytest.mark.parametrize("reason", ["timeout", "denied", "unknown"])
def test_failed_text_fallback_is_terminal(photo, reason):
    photo.client.send_message.side_effect = {
        "timeout": TimeoutError(), "denied": RuntimeError("CHAT_SEND_PLAIN_FORBIDDEN"),
        "unknown": RuntimeError("unrecognized delivery error"),
    }[reason]
    target, row, _, fallback_count = dispatch(photo)
    assert_plain_send(photo)
    assert target["status"] == "blocked" and not target["send_count"]
    assert fallback_count == 1 and row["status"] in ("failed", "skipped")
    if reason == "timeout":
        assert row["delivery_status"] == "uncertain"
    if reason == "denied":
        assert "禁止发送文字" in row["error_message"]
        assert rt.classify_asset_failure(row)["code"] == "content.text"
    assert not asyncio.run(photo.worker._fetch_due_targets(10))


def test_second_edit_timeout_does_not_create_another_greeting(photo):
    use_greeting(photo)
    photo.client.edit_message.side_effect = [RuntimeError(PHOTO_ERROR), TimeoutError()]
    target, row, actions, fallback_count = dispatch(photo)
    assert_plain_send(photo, GREETING)
    assert photo.client.edit_message.await_count == 2
    assert target["status"] == "blocked" and not target["send_count"]
    assert (actions, fallback_count) == (1, 1)
    assert (row["tg_message_id"], row["delivery_status"]) == ("66", "uncertain")
    assert not asyncio.run(photo.worker._fetch_due_targets(10))


@pytest.mark.parametrize("mode", ["direct", "forward"])
def test_non_photo_documents_do_not_fallback(photo, mode, tmp_path):
    if mode == "direct":
        path = tmp_path / "agenda.pdf"
        path.write_bytes(b"offline")
        photo.content["attachment"] = {"path": str(path), "mime_type": "application/pdf", "name": path.name}
    else:
        use_source(photo, has_photo=False)
    target, _, actions, fallback_count = dispatch(photo)
    assert target["status"] == "blocked" and not actions and not fallback_count
    photo.client.send_message.assert_not_awaited()


def test_telegram_forbidden_error_preserves_text_and_disables_preview(photo):
    text = BODY + " https://example.invalid/agenda"
    photo.content["templates"] = [text]
    photo.client.send_file.side_effect = errors.ForbiddenError(None, "CHAT_SEND_PHOTOS_FORBIDDEN")
    photo.client.send_message.return_value = photo.client.get_messages.return_value = receipt(text)
    result = dispatch(photo)
    assert_plain_send(photo, text)
    assert photo.client.send_message.await_args.kwargs.get("link_preview") is False
    assert_text_delivered(photo, result)


def test_fallback_with_no_receipt_is_uncertain_and_terminal(photo):
    photo.client.send_message.return_value = None
    target, row, _, fallback_count = dispatch(photo)
    assert_plain_send(photo)
    assert target["status"] == "blocked" and not target["send_count"]
    assert (fallback_count, row["delivery_status"]) == (1, "uncertain")
    assert not asyncio.run(photo.worker._fetch_due_targets(10))


def test_resuming_same_round_after_text_denial_does_not_resubmit(photo):
    photo.client.send_message.side_effect = RuntimeError("CHAT_SEND_PLAIN_FORBIDDEN")
    target, row, _, fallback_count = dispatch(photo)
    assert (target["status"], fallback_count) == ("blocked", 1)
    assert_plain_send(photo)
    with closing(sqlite3.connect(photo.path)) as conn:
        conn.execute("UPDATE asset_group_message_targets SET status='pending' WHERE id=9")
        conn.commit()
    resumed, previous, _, count = dispatch(photo)
    assert resumed["status"] == "blocked" and count == 1
    assert previous["id"] == row["id"]
    photo.client.send_file.assert_awaited_once()
    assert_plain_send(photo)


@pytest.mark.parametrize("denial", ["FLOOD_WAIT_120", "PEER_FLOOD"])
def test_fallback_account_denial_stops_further_attempts(photo, denial):
    photo.client.send_message.side_effect = RuntimeError(denial)
    target, row, _, fallback_count = dispatch(photo)
    assert_plain_send(photo)
    assert target["status"] == "blocked" and not target["send_count"]
    assert fallback_count == 1 and row["status"] == "failed"
    with closing(sqlite3.connect(photo.path)) as conn:
        assert conn.execute("SELECT status FROM asset_group_message_target_accounts WHERE account_id=1").fetchone()[0] == "blocked"
    assert not asyncio.run(photo.worker._fetch_due_targets(10))


@pytest.mark.parametrize("message,expected", [
    ("该群禁止发送图片", True),
    ("RPCError 403: CHAT_SEND_PHOTOS_FORBIDDEN (caused by EditMessageRequest)", True),
    ("该群禁止发送图片/媒体，已自动跳过该群", False),
    ("CHAT_SEND_PHOTOS_FORBIDDEN_OTHER", False),
    ("CHAT_WRITE_FORBIDDEN, CHAT_SEND_PHOTOS_FORBIDDEN", False),
    ("CHAT_FORWARDS_RESTRICTED", False),
])
def test_photo_signal_must_be_specific(message, expected):
    assert rt._photo_rejected(RuntimeError(message)) is expected


def test_forwarded_caption_preserves_entities_and_literal_markdown(photo):
    caption = "**字面内容** 会议"
    entities = [types.MessageEntityBold(offset=2, length=4)]
    use_source(photo, caption=caption, entities=entities)
    photo.client.send_message.return_value = receipt(caption)
    assert_text_delivered(photo, dispatch(photo))
    assert_plain_send(photo, caption)
    options = photo.client.send_message.await_args.kwargs
    assert options["parse_mode"] is None and options["formatting_entities"] == entities

