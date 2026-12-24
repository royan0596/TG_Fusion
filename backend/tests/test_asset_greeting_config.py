"""Offline configuration and migration checks for greeting-then-edit asset messages."""
import asyncio
import sqlite3
from contextlib import closing

import aiosqlite
import pytest

from test_asset_join_config import db, store


def draft(**changes):
    config = {
        "delivery_mode": "direct",
        "greeting_enabled": True,
        "greeting_text": "早上好 👋\n欢迎大家",
        "templates": ["正文"],
        **changes,
    }
    return {"name": "问候测试", "account_group_ids": [9], "group_message_config": config}


def test_direct_config_survives_reopen_and_edit(store):
    from app.api import (
        AssetGroupMessageTaskPayload, create_asset_group_message_task_route,
        get_asset_group_message_task_detail, update_asset_group_message_task_route,
    )

    async def run():
        created = await create_asset_group_message_task_route(AssetGroupMessageTaskPayload(**draft()))
        assert created["ok"], created
        task_id = created["id"]
        config = (await get_asset_group_message_task_detail(task_id))["group_message_config"]
        assert config["greeting_enabled"] is True
        assert config["greeting_text"] == "早上好 👋\n欢迎大家"
        assert config["greeting_delay_seconds"] == 5
        assert config["templates"] == ["正文"]
        assert config["not_in_group_strategy"] == "skip"

        updated = draft(greeting_text="新问候", greeting_delay_seconds=3600,
                        template_mode="ai", ai_prompt="写一份通知", attachment={"path": "offline.jpg"})
        assert (await update_asset_group_message_task_route(task_id, AssetGroupMessageTaskPayload(**updated)))["ok"]
        await db.initialize_database()
        saved = await db.fetch_group_message_config(task_id)
        assert saved["greeting_text"] == "新问候" and saved["greeting_delay_seconds"] == 3600
        assert saved["template_mode"] == "ai" and saved["attachment"]["path"] == "offline.jpg"

        assert (await db.update_asset_group_message_task(task_id, draft(greeting_enabled=False)))["ok"]
        assert (await db.fetch_group_message_config(task_id))["greeting_enabled"] is False

    asyncio.run(run())


def test_enabled_invalid_config_not_saved(store):
    async def run():
        initial = await db.create_asset_group_message_task(draft(greeting_delay_seconds=1))
        assert initial["ok"]
        task_id = initial["id"]
        first = await db.fetch_group_message_config(task_id)
        invalid = [
            *[dict(greeting_text=value) for value in ("  \n", None, [], "\ud800", "好" * 4097, "👋" * 2049)],
            *[dict(greeting_delay_seconds=value) for value in (0, -3, 3601, 1.5, "abc", None, True, "1.3")],
        ]
        for bad in invalid:
            new = await db.create_asset_group_message_task(draft(**bad))
            assert not new["ok"] and new["message"], repr(bad)[:40]
            changed = await db.update_asset_group_message_task(task_id, draft(**bad))
            assert not changed["ok"] and changed["message"]
        assert (await db.fetch_group_message_config(task_id)) == first
        assert first["greeting_delay_seconds"] == 1
        assert (await db.update_asset_group_message_task(task_id, draft(greeting_text="👋" * 2048)))["ok"]

    asyncio.run(run())


@pytest.mark.parametrize("mode", ["forward", "inline"])
def test_mode_switch_turns_greeting_off(store, mode):
    async def run():
        task_id = (await db.create_asset_group_message_task(draft()))["id"]
        config = draft(delivery_mode=mode, forward_message_url="https://t.me/offline/1",
                       inline_bot_username="example_bot", greeting_text=" ", greeting_delay_seconds=0)
        assert (await db.update_asset_group_message_task(task_id, config))["ok"]
        saved = await db.fetch_group_message_config(task_id)
        assert saved["delivery_mode"] == mode
        assert saved["greeting_enabled"] is False
        assert (await db.update_asset_group_message_task(task_id, draft(greeting_delay_seconds=7)))["ok"]
        direct = await db.fetch_group_message_config(task_id)
        assert direct["greeting_enabled"] is True and direct["greeting_delay_seconds"] == 7

    asyncio.run(run())


def test_legacy_task_cannot_enable_asset_greeting(store):
    async def run():
        async with aiosqlite.connect(store) as conn:
            await db._upsert_group_message_config(conn, 2, draft())
            await conn.commit()
        legacy = await db.fetch_group_message_config(2)
        assert legacy["greeting_enabled"] is False
        assert legacy["not_in_group_strategy"] == "auto_join"
        assert legacy["templates"] == ["正文"]

    asyncio.run(run())


def test_old_database_adds_disabled_defaults_once(store):
    with closing(sqlite3.connect(store)) as conn, conn:
        columns = {item[1] for item in conn.execute("PRAGMA table_info(group_message_task_configs)")}
        for key in ("greeting_enabled", "greeting_text", "greeting_delay_seconds"):
            if key in columns:
                conn.execute(f"ALTER TABLE group_message_task_configs DROP COLUMN {key}")
        conn.execute("INSERT INTO group_message_send_records(task_id, status, message_text) VALUES(1, 'sent', 'history')")
        history = conn.execute("SELECT * FROM group_message_send_records").fetchall()

    async def run():
        for _ in range(2):
            await db.initialize_database()
            for task_id in (1, 2, 3):
                cfg = await db.fetch_group_message_config(task_id)
                assert cfg["greeting_enabled"] is False
                assert cfg["greeting_text"] == ""
                assert cfg["greeting_delay_seconds"] == 5
        assert (await db.fetch_group_message_config(1))["note"] == "preserve"

    asyncio.run(run())
    with closing(sqlite3.connect(store)) as conn:
        assert conn.execute("SELECT * FROM group_message_send_records").fetchall() == history

