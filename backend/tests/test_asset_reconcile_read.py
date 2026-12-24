"""Local-only verification with Telethon's message builder and an in-memory transport."""
import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from telethon import functions, types, utils
from telethon.client.messages import MessageMethods
from telethon.client.uploads import UploadMethods
from telethon.extensions import markdown

from app import asset_reconcile as rec, db


class LocalEditor(UploadMethods, MessageMethods):
    """Use the installed library's real conversion and request code. No session is opened."""
    def __init__(self):
        self.requests = []
        self.upload_file = AsyncMock(side_effect=self.upload)
        self.build_reply_markup = Mock(return_value=None)
        self._parse_message_text = AsyncMock(side_effect=lambda s, mode: markdown.parse(s))
        self.get_input_entity = AsyncMock(return_value=types.InputPeerChannel(123, 1))

    async def upload(self, file, **kwargs):
        kwargs["progress_callback"](12, 40)
        return types.InputFile(888, 1, "offline", "")

    async def __call__(self, request):
        self.requests.append(request)
        return SimpleNamespace(id=request.id)

    def _get_response_message(self, request, result, entity):
        return result


def run_edit(client, file, timing, active=True):
    return asyncio.run(rec.timed_edit(client, 123, "9", "**通知**", str(file), timing,
                                      still_active=lambda: active))


@pytest.mark.parametrize("suffix,kind", [
    (".jpg", types.InputMediaUploadedPhoto), (".txt", types.InputMediaUploadedDocument),
])
def test_media_is_prepared_once_and_only_one_edit_is_built(tmp_path, suffix, kind):
    path = tmp_path / ("example" + suffix)
    path.write_bytes(b"offline")
    client, timing = LocalEditor(), {}
    assert run_edit(client, path, timing).id == 9
    client.upload_file.assert_awaited_once()
    request, = client.requests
    assert isinstance(request, functions.messages.EditMessageRequest)
    assert isinstance(request.media, kind) and request.media.file.id == 888
    assert (request.id, request.message) == (9, "通知")
    assert timing["stage"] == "complete" and timing["upload_percent"] == 100
    assert all(0 <= timing[k] <= timing["total_ms"] for k in ("upload_ms", "edit_ms"))


def test_progress_persists_on_upload_timeout_without_an_edit():
    async def timeout(*args, **kwargs):
        kwargs["progress_callback"](5, 20)
        raise asyncio.TimeoutError("private")
    client = SimpleNamespace(_file_to_media=timeout, edit_message=AsyncMock())
    timing = {}
    with pytest.raises(asyncio.TimeoutError):
        run_edit(client, "photo.jpg", timing)
    client.edit_message.assert_not_awaited()
    assert (timing["stage"], timing["error_type"], timing["upload_percent"]) == ("upload", "TimeoutError", 25)
    assert timing["edit_started"] is False
    assert "private" not in str(timing) and "edit_ms" not in timing


def test_no_edit_after_stop_during_upload(tmp_path):
    path = tmp_path / "stopped.txt"
    path.write_bytes(b"offline")
    client, timing = LocalEditor(), {}
    with pytest.raises(RuntimeError):
        run_edit(client, path, timing, active=False)
    assert client.upload_file.await_count == 1 and not client.requests
    assert timing["edit_started"] is False


def test_upload_and_edit_share_one_timeout_budget(monkeypatch):
    clock = Mock(side_effect=[100.0, 100.01, 160.01, 160.02, 160.03])
    monkeypatch.setattr(rec, "time", SimpleNamespace(monotonic=clock))
    client = SimpleNamespace(_file_to_media=AsyncMock(return_value=(None, object(), None)), edit_message=AsyncMock())
    timing = {}
    with pytest.raises(asyncio.TimeoutError):
        run_edit(client, "photo.jpg", timing)
    client.edit_message.assert_not_awaited()
    assert timing["error_type"] == "TimeoutError" and timing["total_ms"] >= 60000


def test_safe_snapshot_preferred_to_later_template_and_never_public():
    snapshot = rec.expected_edit("123", "**开会**", "招呼", "a.jpg", peer_id=-1000000000123)
    record = {"network_trace": json.dumps([snapshot, {"phase": "photo_text_fallback"}])}
    assert rec.expected_from_record(record, {}, "123") == {**snapshot, "media": "text"}
    assert not rec.expected_from_record(record, {}, "124")
    db._public_group_edit_diagnostics(record)
    assert record == {"network_trace": [{"phase": "photo_text_fallback"}]}


@pytest.mark.parametrize("issue", ["changed", "truncated", "invalid", "unsupported", "wrong-peer"])
def test_unsafe_history_cannot_supply_expected_content(issue):
    config = {"greeting_enabled": 1, "greeting_text": "招呼", "updated_at": "2026-10-10"}
    record = {"status": "failed", "error_message": "问候语", "created_at": "2026-10-11", "message_text": "正文"}
    if issue == "changed":
        config["updated_at"] = "2026-10-12"
    elif issue == "truncated":
        record["message_text"] = "a" * 4000
    elif issue == "invalid":
        record["network_trace"] = "{bad"
    elif issue == "unsupported":
        config["delivery_mode"] = "forward"
    else:
        record["network_trace"] = [rec.expected_edit("123", "正文", "招呼", "", peer_id=-1000000000999)]
    assert not rec.expected_from_record(record, config, "123")


def make_client(message, *, entity=None):
    if entity is None:
        entity = types.Channel(123, "Example", types.ChatPhotoEmpty(), None, megagroup=True)
    return SimpleNamespace(is_connected=lambda: True, get_entity=AsyncMock(return_value=entity),
                           get_messages=AsyncMock(return_value=message))


@pytest.mark.parametrize("mode,expected", [
    ("markdown", "confirmed"), ("webpage", "confirmed"), ("plain-greeting", "edit_failed"),
    ("same-content", "uncertain"), ("wrong-type", "uncertain"), ("different", "uncertain"),
    ("unknown", "uncertain"), ("missing-peer", "uncertain"), ("wrong-entity", "uncertain"),
    ("broadcast", "uncertain"), ("ambiguous-list", "uncertain"), ("empty", "deleted"),
    ("greeting-preview", "edit_failed"),
])
def test_read_validates_destination_text_and_type(mode, expected):
    text = "**通知** 👋"
    greeting = "通知 👋" if mode == "same-content" else "**招呼**"
    snapshot = rec.expected_edit("123", text, greeting, "", peer_id=utils.get_peer_id(types.PeerChannel(123)))
    message = SimpleNamespace(id=9, out=True, peer_id=types.PeerChannel(123), media=None, message="通知 👋")
    entity = None
    if mode == "greeting-preview":
        message.message = greeting
        message.media = types.MessageMediaWebPage(webpage=types.WebPageEmpty(id=1))
    elif mode == "webpage":
        message.media = types.MessageMediaWebPage(webpage=types.WebPageEmpty(id=1))
    elif mode == "plain-greeting":
        message.message = greeting
    elif mode == "wrong-type":
        message.media = types.MessageMediaPhoto(photo=types.PhotoEmpty(id=42))
    elif mode == "different":
        message.message = text
    elif mode == "unknown":
        message.media = object()
    elif mode == "wrong-entity":
        entity = types.Chat(123, "other", types.ChatPhotoEmpty(), 1, None, 1)
    elif mode == "missing-peer":
        message.peer_id = None
    elif mode == "broadcast":
        entity = types.Channel(123, "broadcast", types.ChatPhotoEmpty(), None, broadcast=True)
    elif mode == "ambiguous-list":
        message = [message, message]
    elif mode == "empty":
        message = types.MessageEmpty(9, types.PeerChannel(123))
    client = make_client(message, entity=entity)
    state, _ = asyncio.run(rec.read_original(client, "123", "9", snapshot))
    assert state == expected
    if mode in ("wrong-entity", "broadcast"):
        client.get_messages.assert_not_awaited()
    else:
        client.get_messages.assert_awaited_once()
        assert client.get_messages.await_args.kwargs == {"ids": 9}
