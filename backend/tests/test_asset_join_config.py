"""Only asset message tasks skip missing memberships. No live account access."""
from __future__ import annotations

import asyncio
from pathlib import Path
import sqlite3
import sys
from unittest.mock import AsyncMock

import aiosqlite
import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app import db


@pytest.fixture
def store(monkeypatch, tmp_path):
    path = tmp_path / "joined-only.sqlite3"
    monkeypatch.setattr(db, "DB_PATH", path)
    monkeypatch.setattr(db, "DATA_DIR", tmp_path)
    monkeypatch.setattr(db, "check_can_create_task", AsyncMock(return_value=None))
    monkeypatch.setattr(db, "check_task_category_quota", AsyncMock(return_value=None))
    asyncio.run(db.initialize_database())
    with sqlite3.connect(path) as conn:
        conn.execute("INSERT INTO account_groups(id,name) VALUES (9,'Pool')")
        conn.execute("INSERT INTO accounts(id,phone,group_id) VALUES (71,'+10001',9)")
        conn.executemany(
            "INSERT INTO tasks(id,name,category) VALUES (?,?,?)",
            [(1, "bulk", "asset_group_message"), (2, "regular", "group_message"),
             (3, "missing config", "asset_group_message"), (4, "other", "bulk_join_groups")],
        )
        conn.executemany(
            "INSERT INTO group_message_task_configs(task_id,not_in_group_strategy,note) VALUES (?,?,'preserve')",
            [(1, "auto_join"), (2, "auto_join"), (4, "fail")],
        )
    return path


def strategies(path):
    with sqlite3.connect(path) as conn:
        return dict(conn.execute("SELECT task_id,not_in_group_strategy FROM group_message_task_configs"))


@pytest.mark.parametrize("strategy", [None, "auto_join", "fail"])
def test_asset_creation_and_edit_persist_skip_even_for_stale_clients(store, strategy):
    async def run():
        config = {"templates": ["sample"]}
        if strategy:
            config["not_in_group_strategy"] = strategy
        payload = {"name": "draft", "account_group_ids": [9], "group_message_config": config}
        created = await db.create_asset_group_message_task(payload)
        assert created["ok"], created
        task_id = created["id"]
        assert strategies(store)[task_id] == "skip"
        revised = {**payload, "group_message_config": {**config, "not_in_group_strategy": "auto_join", "note": "edited"}}
        assert (await db.update_asset_group_message_task(task_id, revised))["ok"]
        assert strategies(store)[task_id] == "skip"
        detail = await db.fetch_asset_group_message_task_detail(task_id)
        assert detail["group_message_config"]["not_in_group_strategy"] == "skip"
        assert detail["group_message_config"]["note"] == "edited"
        assert detail["group_message_config"]["templates"] == ["sample"]
    asyncio.run(run())


def test_asset_legacy_and_absent_config_are_safe_before_migration(store):
    async def run():
        before = strategies(store)
        assert before[1] == "auto_join" and 3 not in before
        for task_id in (1, 3):
            config = await db.fetch_group_message_config(task_id)
            assert config["not_in_group_strategy"] == "skip"
            assert config["delivery_mode"] == "direct"
        async with aiosqlite.connect(store) as conn:
            conn.row_factory = aiosqlite.Row
            rows = await db._fetch_group_message_configs(conn, [1, 2, 3, 4])
        assert rows[1]["not_in_group_strategy"] == "skip"
        assert rows[2]["not_in_group_strategy"] == "auto_join"
        assert rows[4]["not_in_group_strategy"] == "fail"
        assert strategies(store) == before
    asyncio.run(run())


def test_startup_migrates_asset_strategy_only_and_preserves_history(store):
    with sqlite3.connect(store) as conn:
        conn.execute("INSERT INTO action_counters(account_id,kind) VALUES (71,'join')")
        conn.execute("INSERT INTO group_message_send_records(task_id,account_id,group_link,status,error_message) VALUES (1,71,'sample','failed','quota')")
        counters = conn.execute("SELECT * FROM action_counters").fetchall()
        history = conn.execute("SELECT * FROM group_message_send_records").fetchall()
    for _ in range(2):
        asyncio.run(db.initialize_database())
        assert strategies(store) == {1: "skip", 2: "auto_join", 4: "fail"}
    with sqlite3.connect(store) as conn:
        assert conn.execute("SELECT * FROM action_counters").fetchall() == counters
        assert conn.execute("SELECT * FROM group_message_send_records").fetchall() == history
        assert conn.execute("SELECT note FROM group_message_task_configs WHERE task_id=1").fetchone()[0] == "preserve"


def test_ordinary_group_message_strategy_is_unchanged(store):
    async def run():
        for strategy in ("auto_join", "fail", "skip", None):
            config = {"not_in_group_strategy": strategy} if strategy else {}
            async with aiosqlite.connect(store) as conn:
                await db._upsert_group_message_config(conn, 2, {"group_message_config": config})
                await conn.commit()
            expected = strategy or "auto_join"
            assert strategies(store)[2] == expected
            assert (await db.fetch_group_message_config(2))["not_in_group_strategy"] == expected
    asyncio.run(run())
