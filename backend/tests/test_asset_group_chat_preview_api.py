import asyncio
import sys
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import aiosqlite

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app import api
from app import db as app_db
from app.db import TELEGRAM_CLIENTS


class FakeTelegramClient:
    def __init__(self, messages, avatar_bytes_by_sender=None):
        self.messages = messages
        self.avatar_bytes_by_sender = avatar_bytes_by_sender or {}
        self.avatar_downloads = []

    def is_connected(self):
        return True

    async def get_entity(self, group_link: str):
        return SimpleNamespace(title=f"群 {group_link}")

    def iter_messages(self, _entity, limit: int):
        messages = self.messages[:limit]

        class MessageIterator:
            def __init__(self, items):
                self.items = iter(items)

            def __aiter__(self):
                return self

            async def __anext__(self):
                try:
                    return next(self.items)
                except StopIteration as exc:
                    raise StopAsyncIteration from exc

        return MessageIterator(messages)

    async def download_profile_photo(self, entity, file=bytes):
        sender_id = getattr(entity, "id", None)
        username = getattr(entity, "username", None)
        key = str(sender_id if sender_id is not None else username or "")
        self.avatar_downloads.append(key)
        return self.avatar_bytes_by_sender.get(key)


def test_asset_group_chat_preview_uses_first_connected_candidate(monkeypatch):
    async def run_test():
        TELEGRAM_CLIENTS.clear()
        async def fake_connect_account(account_id: int):
            return {"ok": False, "message": f"账号 {account_id} 测试中不可连接"}

        monkeypatch.setattr(api, "connect_account", fake_connect_account)
        TELEGRAM_CLIENTS[2] = FakeTelegramClient([
            SimpleNamespace(
                id=101,
                text="最近群聊内容",
                sender_id=88,
                sender=SimpleNamespace(first_name="张", last_name="三"),
                date=datetime(2026, 7, 10, tzinfo=timezone.utc),
                out=False,
                media=None,
            )
        ])
        monkeypatch.setitem(TELEGRAM_CLIENTS, 3, FakeTelegramClient([]))

        result = await api.preview_asset_group_message_group_chat(
            api.GroupChatPreviewPayload(group_link="https://t.me/example_group", candidate_account_ids=[1, 2, 3], limit=10)
        )

        assert result["ok"] is True
        assert result["account_id"] == 2
        assert result["total"] == 1
        assert result["stage"] == "success"
        assert result["stages"][0]["key"] == "connect"
        assert result["items"][0]["text"] == "最近群聊内容"
        assert result["items"][0]["sender_name"] == "张 三"

    try:
        asyncio.run(run_test())
    finally:
        TELEGRAM_CLIENTS.clear()


def test_asset_group_chat_preview_returns_structured_error_without_candidates():
    async def run_test():
        TELEGRAM_CLIENTS.clear()
        result = await api.preview_asset_group_message_group_chat(
            api.GroupChatPreviewPayload(group_link="https://t.me/example_group", candidate_account_ids=[], limit=10)
        )
        assert result["ok"] is False
        assert result["items"] == []
        assert result["total"] == 0
        assert result["stage"] == "failed"
        assert result["stages"][0]["key"] == "connect"
        assert result["message"] == "没有可用于预览的候选账号"

    asyncio.run(run_test())


def test_asset_group_chat_preview_auto_connects_disconnected_candidate(monkeypatch):
    async def run_test():
        TELEGRAM_CLIENTS.clear()

        async def fake_connect_account(account_id: int):
            TELEGRAM_CLIENTS[account_id] = FakeTelegramClient([
                SimpleNamespace(
                    id=201,
                    text="自动连接后读取到的消息",
                    sender_id=99,
                    sender=SimpleNamespace(username="preview_user"),
                    date=datetime(2026, 7, 10, tzinfo=timezone.utc),
                    out=False,
                    media=None,
                )
            ])
            return {"ok": True, "status": "online", "message": "账号已真实连接上线"}

        monkeypatch.setattr(api, "connect_account", fake_connect_account)

        result = await api.preview_asset_group_message_group_chat(
            api.GroupChatPreviewPayload(group_link="https://t.me/example_group", candidate_account_ids=[5], limit=10)
        )

        assert result["ok"] is True
        assert result["account_id"] == 5
        assert result["items"][0]["text"] == "自动连接后读取到的消息"
        assert result["stages"][0] == {
            "key": "connect",
            "status": "done",
            "message": "账号 5 已连接，准备读取群聊",
            "account_id": 5,
        }
        assert result["stages"][1]["key"] == "read"
        assert result["stages"][1]["status"] == "done"

    try:
        asyncio.run(run_test())
    finally:
        TELEGRAM_CLIENTS.clear()


def test_asset_group_chat_preview_deduplicates_and_caps_sender_avatars(monkeypatch):
    async def run_test():
        TELEGRAM_CLIENTS.clear()

        async def fake_connect_account(account_id: int):
            return {"ok": False, "message": "should not connect"}

        monkeypatch.setattr(api, "connect_account", fake_connect_account)
        messages = []
        for sender_id in range(1, 23):
            sender = SimpleNamespace(id=sender_id, first_name=f"用户{sender_id}")
            messages.append(
                SimpleNamespace(
                    id=sender_id,
                    text=f"消息 {sender_id}",
                    sender_id=sender_id,
                    sender=sender,
                    date=datetime(2026, 7, 10, tzinfo=timezone.utc),
                    out=False,
                    media=None,
                )
            )
        messages.append(
            SimpleNamespace(
                id=100,
                text="同一发送者的另一条消息",
                sender_id=1,
                sender=messages[0].sender,
                date=datetime(2026, 7, 10, tzinfo=timezone.utc),
                out=False,
                media=None,
            )
        )
        avatar_bytes = {str(sender_id): f"avatar-{sender_id}".encode() for sender_id in range(1, 23)}
        client = FakeTelegramClient(messages, avatar_bytes)
        TELEGRAM_CLIENTS[7] = client

        result = await api.preview_asset_group_message_group_chat(
            api.GroupChatPreviewPayload(group_link="https://t.me/example_group", candidate_account_ids=[7], limit=50)
        )

        assert result["ok"] is True
        assert len(client.avatar_downloads) == 20
        assert client.avatar_downloads == [str(sender_id) for sender_id in range(1, 21)]
        assert result["items"][0]["avatar_url"].startswith("data:image/jpeg;base64,")
        assert result["items"][20]["avatar_url"] == ""
        assert result["items"][22]["avatar_url"] == result["items"][0]["avatar_url"]

    try:
        asyncio.run(run_test())
    finally:
        TELEGRAM_CLIENTS.clear()


def test_asset_group_chat_preview_persists_metadata_and_returns_tags(monkeypatch, tmp_path):
    class MetadataClient(FakeTelegramClient):
        def __init__(self, messages):
            super().__init__(messages)
            self.entity = SimpleNamespace(
                id=4321,
                title="实时群名称",
                username="example_group",
                participants_count=100,
                broadcast=False,
                megagroup=True,
                gigagroup=False,
                default_banned_rights=None,
                banned_rights=None,
            )

        async def get_entity(self, _group_link: str):
            return self.entity

        async def __call__(self, request):
            request_name = type(request).__name__
            if request_name == "GetFullChannelRequest":
                return SimpleNamespace(full_chat=SimpleNamespace(participants_count=321, slowmode_seconds=17))
            if request_name == "GetParticipantRequest":
                return SimpleNamespace(participant=SimpleNamespace(banned_rights=None))
            raise AssertionError(f"unexpected request: {request_name}")

    async def run_test():
        TELEGRAM_CLIENTS.clear()
        db_path = tmp_path / "chat-metadata.sqlite3"
        monkeypatch.setattr(app_db, "DATA_DIR", tmp_path)
        monkeypatch.setattr(app_db, "DB_PATH", db_path)
        await app_db.initialize_database()
        async with aiosqlite.connect(db_path) as db:
            cursor = await db.execute(
                "INSERT INTO tg_resources(kind, link, display_link, title, member_count, availability, can_send_messages) VALUES ('group', 'example_group', 'https://t.me/example_group', '旧群名', 1, 'unknown', 0)"
            )
            resource_id = int(cursor.lastrowid or 0)
            await cursor.close()
            cursor = await db.execute("INSERT INTO tg_resource_categories(name, color) VALUES ('Drawer Test Tag', '#123456')")
            tag_id = int(cursor.lastrowid or 0)
            await cursor.close()
            await db.execute("INSERT INTO tg_resource_tag_links(resource_id, tag_id) VALUES (?, ?)", (resource_id, tag_id))
            await db.commit()

        TELEGRAM_CLIENTS[12] = MetadataClient([
            SimpleNamespace(
                id=501,
                text="metadata still returns chat",
                sender_id=9,
                sender=SimpleNamespace(id=9, first_name="Tester"),
                date=datetime(2026, 7, 10, tzinfo=timezone.utc),
                out=False,
                media=None,
            )
        ])
        result = await api.preview_asset_group_message_group_chat(
            api.GroupChatPreviewPayload(
                group_link="https://t.me/example_group",
                candidate_account_ids=[12],
                limit=10,
                tg_resource_id=resource_id,
            )
        )

        assert result["ok"] is True
        assert result["group_metadata"]["group_name"] == "实时群名称"
        assert result["group_metadata"]["member_count"] == 321
        assert result["group_metadata"]["availability"] == "can_send"
        assert result["group_metadata"]["slow_mode_seconds"] == 17
        assert result["resource_tags"] == [{"id": tag_id, "name": "Drawer Test Tag", "color": "#123456", "is_system": 0}]
        assert any(stage["key"] == "metadata" and stage["status"] == "done" for stage in result["stages"])
        async with aiosqlite.connect(db_path) as db:
            cursor = await db.execute(
                "SELECT title, member_count, availability, can_send_messages, slow_mode_seconds, last_checked_by_account_id FROM tg_resources WHERE id = ?",
                (resource_id,),
            )
            row = await cursor.fetchone()
            await cursor.close()
        assert row == ("实时群名称", 321, "can_send", 1, 17, 12)

    try:
        asyncio.run(run_test())
    finally:
        TELEGRAM_CLIENTS.clear()


def test_asset_group_chat_preview_preserves_messages_when_metadata_refresh_fails(monkeypatch):
    async def fail_metadata(*_args, **_kwargs):
        raise RuntimeError("metadata persistence unavailable")

    async def run_test():
        TELEGRAM_CLIENTS.clear()
        monkeypatch.setattr(api, "refresh_tg_resource_from_telegram_entity", fail_metadata)
        TELEGRAM_CLIENTS[13] = FakeTelegramClient([
            SimpleNamespace(
                id=601,
                text="chat remains visible",
                sender_id=10,
                sender=SimpleNamespace(id=10, first_name="Reader"),
                date=datetime(2026, 7, 10, tzinfo=timezone.utc),
                out=False,
                media=None,
            )
        ])
        result = await api.preview_asset_group_message_group_chat(
            api.GroupChatPreviewPayload(group_link="https://t.me/example_group", candidate_account_ids=[13], tg_resource_id=None)
        )
        assert result["ok"] is True
        assert result["items"][0]["text"] == "chat remains visible"
        assert result["metadata_warning_code"] == "metadata_refresh_failed"
        assert "metadata persistence unavailable" in result["metadata_warning"]
        assert any(stage["key"] == "metadata" and stage["status"] == "failed" for stage in result["stages"])

    try:
        asyncio.run(run_test())
    finally:
        TELEGRAM_CLIENTS.clear()


def test_asset_group_chat_preview_without_resource_id_returns_readable_metadata_warning(monkeypatch):
    async def run_test():
        TELEGRAM_CLIENTS.clear()
        TELEGRAM_CLIENTS[14] = FakeTelegramClient([])
        result = await api.preview_asset_group_message_group_chat(
            api.GroupChatPreviewPayload(group_link="https://t.me/example_group", candidate_account_ids=[14])
        )
        assert result["ok"] is True
        assert result["resource_tags"] == []
        assert result["metadata_warning_code"] == "RESOURCE_ID_MISSING"
        assert result["group_metadata"]["group_name"] == "群 https://t.me/example_group"

    try:
        asyncio.run(run_test())
    finally:
        TELEGRAM_CLIENTS.clear()


def test_resource_tag_exact_set_preserves_system_tags_and_quick_create_binds(monkeypatch, tmp_path):
    async def run_test():
        db_path = tmp_path / "drawer-tags.sqlite3"
        monkeypatch.setattr(app_db, "DATA_DIR", tmp_path)
        monkeypatch.setattr(app_db, "DB_PATH", db_path)
        await app_db.initialize_database()
        async with aiosqlite.connect(db_path) as db:
            cursor = await db.execute(
                "INSERT INTO tg_resources(kind, link, display_link, title) VALUES ('group', 'tag_test_group', 'https://t.me/tag_test_group', 'Tag Test')"
            )
            resource_id = int(cursor.lastrowid or 0)
            await cursor.close()
            cursor = await db.execute("INSERT INTO tg_resource_categories(name, color, is_system) VALUES ('Drawer System Tag', '#111111', 1)")
            system_tag_id = int(cursor.lastrowid or 0)
            await cursor.close()
            cursor = await db.execute("INSERT INTO tg_resource_categories(name, color, is_system) VALUES ('Unbound System Tag', '#101010', 1)")
            unbound_system_tag_id = int(cursor.lastrowid or 0)
            await cursor.close()
            cursor = await db.execute("INSERT INTO tg_resource_categories(name, color) VALUES ('Drawer Old Tag', '#222222')")
            old_tag_id = int(cursor.lastrowid or 0)
            await cursor.close()
            cursor = await db.execute("INSERT INTO tg_resource_categories(name, color) VALUES ('Drawer New Tag', '#333333')")
            new_tag_id = int(cursor.lastrowid or 0)
            await cursor.close()
            await db.executemany(
                "INSERT INTO tg_resource_tag_links(resource_id, tag_id) VALUES (?, ?)",
                [(resource_id, system_tag_id), (resource_id, old_tag_id)],
            )
            await db.commit()

        replace_result = await api.replace_tg_resource_tags(
            resource_id,
            api.TgResourceTagsPayload(tag_ids=[new_tag_id, unbound_system_tag_id]),
        )
        assert replace_result["ok"] is True
        assert set(replace_result["tag_ids"]) == {system_tag_id, new_tag_id}
        assert old_tag_id not in replace_result["tag_ids"]
        assert unbound_system_tag_id not in replace_result["tag_ids"]

        quick_result = await api.quick_create_tg_resource_tag(
            resource_id,
            api.TgResourceQuickTagPayload(name="Drawer Quick Tag", color="#abcdef"),
        )
        assert quick_result["ok"] is True
        assert quick_result["tag"]["name"] == "Drawer Quick Tag"
        assert quick_result["tag"]["is_system"] == 0
        assert int(quick_result["tag"]["id"]) in quick_result["tag_ids"]
        assert system_tag_id in quick_result["tag_ids"]

    asyncio.run(run_test())


def test_asset_group_chat_preview_rejects_mismatched_resource_id_without_exposing_tags(monkeypatch, tmp_path):
    async def run_test():
        TELEGRAM_CLIENTS.clear()
        db_path = tmp_path / "chat-resource-mismatch.sqlite3"
        monkeypatch.setattr(app_db, "DATA_DIR", tmp_path)
        monkeypatch.setattr(app_db, "DB_PATH", db_path)
        await app_db.initialize_database()
        async with aiosqlite.connect(db_path) as db:
            cursor = await db.execute(
                "INSERT INTO tg_resources(kind, link, display_link, title, member_count) VALUES ('group', 'other_group', 'https://t.me/other_group', 'Other', 77)"
            )
            resource_id = int(cursor.lastrowid or 0)
            await cursor.close()
            cursor = await db.execute("INSERT INTO tg_resource_categories(name, color) VALUES ('Private Drawer Tag', '#123456')")
            tag_id = int(cursor.lastrowid or 0)
            await cursor.close()
            await db.execute("INSERT INTO tg_resource_tag_links(resource_id, tag_id) VALUES (?, ?)", (resource_id, tag_id))
            await db.commit()

        TELEGRAM_CLIENTS[15] = FakeTelegramClient([])
        result = await api.preview_asset_group_message_group_chat(
            api.GroupChatPreviewPayload(
                group_link="https://t.me/example_group",
                candidate_account_ids=[15],
                tg_resource_id=resource_id,
            )
        )
        assert result["ok"] is True
        assert result["metadata_warning_code"] == "RESOURCE_ID_MISMATCH"
        assert result["resource_tags"] == []
        async with aiosqlite.connect(db_path) as db:
            cursor = await db.execute("SELECT title, member_count FROM tg_resources WHERE id = ?", (resource_id,))
            row = await cursor.fetchone()
            await cursor.close()
        assert row == ("Other", 77)

    try:
        asyncio.run(run_test())
    finally:
        TELEGRAM_CLIENTS.clear()


def test_account_scoped_preview_permission_preserves_global_availability(monkeypatch, tmp_path):
    async def account_muted_snapshot(*_args, **_kwargs):
        return {
            "tg_group_id": "4321",
            "group_name": "Muted For This Account",
            "group_username": "example_group",
            "kind": "group",
            "member_count": 456,
            "known": True,
            "can_send_messages": False,
            "send_permission_status": "muted",
            "send_permission_scope": "account",
            "slow_mode_seconds": 9,
            "reason": "当前账号在该群被禁言",
        }

    async def run_test():
        db_path = tmp_path / "account-scoped-permission.sqlite3"
        monkeypatch.setattr(app_db, "DATA_DIR", tmp_path)
        monkeypatch.setattr(app_db, "DB_PATH", db_path)
        monkeypatch.setattr(app_db, "_telegram_group_snapshot_from_entity", account_muted_snapshot)
        await app_db.initialize_database()
        async with aiosqlite.connect(db_path) as db:
            cursor = await db.execute(
                "INSERT INTO tg_resources(kind, link, display_link, title, tg_chat_id, member_count, availability, can_send_messages) VALUES ('group', 'example_group', 'https://t.me/example_group', 'Old', '4321', 1, 'can_send', 1)"
            )
            resource_id = int(cursor.lastrowid or 0)
            await cursor.close()
            await db.commit()

        result = await app_db.refresh_tg_resource_from_telegram_entity(
            resource_id,
            "https://t.me/example_group",
            16,
            object(),
            object(),
        )
        assert result["ok"] is True
        assert result["item"]["send_permission_scope"] == "account"
        assert result["item"]["availability"] == "can_send"
        assert result["item"]["can_send_messages"] is True
        async with aiosqlite.connect(db_path) as db:
            cursor = await db.execute(
                "SELECT title, member_count, availability, can_send_messages, slow_mode_seconds FROM tg_resources WHERE id = ?",
                (resource_id,),
            )
            row = await cursor.fetchone()
            await cursor.close()
        assert row == ("Muted For This Account", 456, "can_send", 1, 9)

    asyncio.run(run_test())
