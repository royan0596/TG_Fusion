import asyncio
import sys
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app import api
from app.db import TELEGRAM_CLIENTS


class FakeTelegramClient:
    def __init__(self, messages):
        self.messages = messages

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
