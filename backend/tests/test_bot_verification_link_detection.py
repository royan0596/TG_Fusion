import json
from pathlib import Path
from types import SimpleNamespace

import aiosqlite
import pytest
import pytest_asyncio

from app import api as app_api
from app.api import _append_bot_messages
from app.group_verification_runtime import bot_start_metadata_from_button
from app.group_verification_runtime import extract_buttons
from app.group_verification_runtime import MAX_VERIFICATION_MEDIA_BYTES
from app.group_verification_runtime import normalize_bot_start_url


class UrlButton:
    def __init__(self, text: str, url: str):
        self.text = text
        self.url = url
        self.data = b""


def message_with_url(text: str, button_text: str, url: str):
    return SimpleNamespace(
        text=text,
        message=text,
        raw_text=text,
        reply_markup=SimpleNamespace(rows=[SimpleNamespace(buttons=[UrlButton(button_text, url)])]),
    )


def test_non_bot_suffix_start_url_is_bot_verification_entry():
    assert normalize_bot_start_url("https://t.me/xiaoku?start=join_123") == {
        "bot_username": "xiaoku",
        "start_payload": "join_123",
        "url": "https://t.me/xiaoku?start=join_123",
    }
    assert bot_start_metadata_from_button({"type": "url", "text": "点我验证", "url": "https://t.me/xiaoku?start=join_123"}) == {
        "bot_username": "xiaoku",
        "start_payload": "join_123",
        "url": "https://t.me/xiaoku?start=join_123",
    }


def test_bare_bot_link_in_verification_context_uses_empty_start_payload():
    context = "欢迎 @newuser，请点击下方按钮完成机器人验证后再回群发言"
    buttons = extract_buttons(message_with_url(context, "点我验证", "t.me/mbot"), context)

    assert buttons[0]["action_hint"] == "start_bot_verification"
    assert buttons[0]["bot_username"] == "mbot"
    assert buttons[0]["start_payload"] == ""
    assert bot_start_metadata_from_button(buttons[0]) == {
        "bot_username": "mbot",
        "start_payload": "",
        "url": "t.me/mbot",
    }


def test_bare_channel_link_without_strong_verification_context_is_not_bot_start():
    context = "欢迎 @newuser 加入，官方频道会发布公告"
    buttons = extract_buttons(message_with_url(context, "点我验证", "https://t.me/example_channel"), context)

    assert buttons[0].get("action_hint") != "start_bot_verification"
    assert bot_start_metadata_from_button(buttons[0], context) is None


class FakeBotMessage:
    def __init__(self, *, message_id=11, text="请选择图片中正确的验证码", media_bytes=b"fake-image", mime_type="image/png"):
        self.id = message_id
        self.out = False
        self.raw_text = text
        self.message = text
        self.text = text
        self.reply_markup = SimpleNamespace(
            rows=[
                SimpleNamespace(
                    buttons=[
                        SimpleNamespace(text="YZKL", data=b"yzkl", url=""),
                        SimpleNamespace(text="Y1KL", data=b"y1kl", url=""),
                    ]
                )
            ]
        )
        self.file = SimpleNamespace(mime_type=mime_type) if mime_type else None
        self.photo = object() if media_bytes is not None else None
        self._media_bytes = media_bytes

    async def download_media(self, file=bytes):
        return self._media_bytes


class FakeClient:
    def __init__(self, messages):
        self.messages = messages

    async def iter_messages(self, peer, limit=5):
        for message in self.messages:
            yield message


@pytest_asyncio.fixture
async def bot_media_db(tmp_path, monkeypatch):
    db_path = Path(tmp_path) / "bot-media.sqlite3"
    monkeypatch.setattr(app_api, "DB_PATH", db_path)
    async with aiosqlite.connect(db_path) as db:
        await db.executescript(
            """
            CREATE TABLE conversation_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                conversation_id INTEGER NOT NULL,
                role TEXT NOT NULL DEFAULT 'system',
                text TEXT NOT NULL DEFAULT '',
                tg_message_id TEXT NOT NULL DEFAULT '',
                verification_buttons TEXT NOT NULL DEFAULT '',
                verification_media TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            """
        )
        await db.commit()
    return db_path


async def _fetch_bot_message_row(db_path):
    async with aiosqlite.connect(db_path) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            "SELECT text, verification_buttons, verification_media FROM conversation_messages ORDER BY id LIMIT 1"
        )
        row = await cursor.fetchone()
        await cursor.close()
    return dict(row)


@pytest.mark.asyncio
async def test_bot_private_image_message_stores_verification_media_data_url(bot_media_db):
    await _append_bot_messages(1, FakeClient([FakeBotMessage(media_bytes=b"fake-image")]), object(), "xiaoku")

    row = await _fetch_bot_message_row(bot_media_db)
    media = json.loads(row["verification_media"])
    buttons = json.loads(row["verification_buttons"])

    assert media[0]["type"] == "image"
    assert media[0]["mime"] == "image/png"
    assert media[0]["size"] == len(b"fake-image")
    assert media[0]["data_url"].startswith("data:image/png;base64,")
    assert [button["text"] for button in buttons] == ["YZKL", "Y1KL"]
    assert [button["action_hint"] for button in buttons] == ["bot_callback", "bot_callback"]


@pytest.mark.asyncio
async def test_bot_private_gif_message_stores_verification_media_data_url(bot_media_db):
    await _append_bot_messages(1, FakeClient([FakeBotMessage(media_bytes=b"GIF89a-fake", mime_type="image/gif")]), object(), "xiaoku")

    row = await _fetch_bot_message_row(bot_media_db)
    media = json.loads(row["verification_media"])
    buttons = json.loads(row["verification_buttons"])

    assert media[0]["type"] == "image"
    assert media[0]["mime"] == "image/gif"
    assert media[0]["size"] == len(b"GIF89a-fake")
    assert media[0]["data_url"].startswith("data:image/gif;base64,")
    assert [button["text"] for button in buttons] == ["YZKL", "Y1KL"]


@pytest.mark.asyncio
async def test_bot_private_gif_message_infers_mime_from_document_filename(bot_media_db):
    message = FakeBotMessage(media_bytes=b"GIF89a-fake", mime_type="application/octet-stream")
    message.media = SimpleNamespace(document=SimpleNamespace(mime_type="", attributes=[SimpleNamespace(file_name="captcha.gif")]))

    await _append_bot_messages(1, FakeClient([message]), object(), "xiaoku")

    row = await _fetch_bot_message_row(bot_media_db)
    media = json.loads(row["verification_media"])

    assert media[0]["type"] == "image"
    assert media[0]["mime"] == "image/gif"
    assert media[0]["data_url"].startswith("data:image/gif;base64,")


@pytest.mark.asyncio
async def test_bot_private_oversized_media_is_bounded_and_keeps_buttons(bot_media_db):
    oversized = b"x" * (MAX_VERIFICATION_MEDIA_BYTES + 1)

    await _append_bot_messages(1, FakeClient([FakeBotMessage(media_bytes=oversized)]), object(), "xiaoku")

    row = await _fetch_bot_message_row(bot_media_db)
    media = json.loads(row["verification_media"])
    buttons = json.loads(row["verification_buttons"])

    assert media == [
        {
            "type": "image",
            "mime": "image/png",
            "size": len(oversized),
            "skipped": True,
            "reason": "media_too_large",
        }
    ]
    assert [button["text"] for button in buttons] == ["YZKL", "Y1KL"]


@pytest.mark.asyncio
async def test_bot_private_unavailable_media_does_not_crash_or_store_payload(bot_media_db):
    class UnavailableMediaMessage(FakeBotMessage):
        async def download_media(self, file=bytes):
            raise RuntimeError("download failed")

    await _append_bot_messages(1, FakeClient([UnavailableMediaMessage()]), object(), "xiaoku")

    row = await _fetch_bot_message_row(bot_media_db)
    media = json.loads(row["verification_media"])
    buttons = json.loads(row["verification_buttons"])

    assert media == [{"type": "image", "mime": "image/png", "skipped": True, "reason": "media_unavailable"}]
    assert [button["text"] for button in buttons] == ["YZKL", "Y1KL"]


@pytest.mark.asyncio
async def test_bot_private_refetched_message_updates_media_when_changed(bot_media_db):
    await _append_bot_messages(1, FakeClient([FakeBotMessage(media_bytes=b"first")]), object(), "xiaoku")

    await _append_bot_messages(1, FakeClient([FakeBotMessage(media_bytes=b"second")]), object(), "xiaoku")

    row = await _fetch_bot_message_row(bot_media_db)
    media = json.loads(row["verification_media"])

    assert media[0]["size"] == len(b"second")
    assert media[0]["data_url"].endswith("c2Vjb25k")
