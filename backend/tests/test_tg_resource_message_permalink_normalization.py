import asyncio
import tempfile
from pathlib import Path

import aiosqlite

from app import db as app_db


def test_normalize_group_link_strips_public_message_id_only():
    assert app_db._normalize_group_link("https://t.me/OtryadKovpaka/69038") == "otryadkovpaka"
    assert app_db._normalize_group_link("https://t.me/OtryadKovpaka/53918?single") == "otryadkovpaka"
    assert app_db._normalize_group_link("https://t.me/RBCCrypto_forum/1/378154") == "rbccrypto_forum"
    assert app_db._normalize_group_link("https://t.me/c/12345/67890") == "c/12345/67890"
    assert app_db._normalize_group_link("https://t.me/JiuGuanAIbot/dzmm?startapp=123") == "jiuguanaibot/dzmm?startapp=123"
    assert app_db._normalize_group_link("https://t.me/setlanguage/zh-hans") == "setlanguage/zh-hans"
    assert app_db._normalize_group_link("tg://chat/12345") == "tg://chat/12345"


def test_existing_message_permalink_resources_are_merged():
    async def run_test():
        original_db_path = app_db.DB_PATH
        with tempfile.TemporaryDirectory() as temp_dir:
            app_db.DB_PATH = Path(temp_dir) / "db.sqlite3"
            try:
                await app_db.initialize_database()
                async with aiosqlite.connect(app_db.DB_PATH) as db:
                    canonical_cursor = await db.execute(
                        "INSERT INTO tg_resources(link, display_link, title, source) VALUES (?, ?, ?, ?)",
                        ("otryadkovpaka", "https://t.me/otryadkovpaka", "Real group title", "imported"),
                    )
                    canonical_id = canonical_cursor.lastrowid
                    duplicate_cursor = await db.execute(
                        "INSERT INTO tg_resources(link, display_link, title, member_count, tags, source) VALUES (?, ?, ?, ?, ?, ?)",
                        ("otryadkovpaka/69038", "https://t.me/otryadkovpaka/69038", "otryadkovpaka/69038", 580, '["legacy"]', "auto_from_task"),
                    )
                    duplicate_id = duplicate_cursor.lastrowid
                    tag_cursor = await db.execute("INSERT INTO tg_resource_categories(name) VALUES ('monitor-tag')")
                    tag_id = tag_cursor.lastrowid
                    await db.execute("INSERT INTO tg_resource_tag_links(resource_id, tag_id) VALUES (?, ?)", (duplicate_id, tag_id))
                    await db.execute(
                        "INSERT INTO asset_group_message_targets(task_id, tg_resource_id, group_link) VALUES (1, ?, ?)",
                        (duplicate_id, "otryadkovpaka/69038"),
                    )
                    await db.commit()

                await app_db.initialize_database()

                async with aiosqlite.connect(app_db.DB_PATH) as db:
                    db.row_factory = aiosqlite.Row
                    rows = await (await db.execute("SELECT * FROM tg_resources WHERE link LIKE 'otryadkovpaka%' ORDER BY id")).fetchall()
                    assert len(rows) == 1
                    assert rows[0]["id"] == canonical_id
                    assert rows[0]["link"] == "otryadkovpaka"
                    assert rows[0]["display_link"] == "https://t.me/otryadkovpaka"
                    assert rows[0]["title"] == "Real group title"
                    assert rows[0]["member_count"] == 580
                    tag_count = await (await db.execute(
                        "SELECT COUNT(*) FROM tg_resource_tag_links WHERE resource_id = ? AND tag_id = ?",
                        (canonical_id, tag_id),
                    )).fetchone()
                    assert tag_count[0] == 1
                    target = await (await db.execute("SELECT tg_resource_id FROM asset_group_message_targets")).fetchone()
                    assert target[0] == canonical_id
            finally:
                app_db.DB_PATH = original_db_path

    asyncio.run(run_test())


def test_monitor_auto_ingest_saves_canonical_group_link():
    async def run_test():
        original_db_path = app_db.DB_PATH
        with tempfile.TemporaryDirectory() as temp_dir:
            app_db.DB_PATH = Path(temp_dir) / "db.sqlite3"
            try:
                await app_db.initialize_database()
                inserted = await app_db.auto_ingest_task_message_group_links([
                    "https://t.me/otryadkovpaka/69038",
                    "https://t.me/otryadkovpaka/68995?single",
                ])
                assert inserted == 1
                async with aiosqlite.connect(app_db.DB_PATH) as db:
                    row = await (await db.execute("SELECT link, display_link, title FROM tg_resources")).fetchone()
                    assert row == ("otryadkovpaka", "https://t.me/otryadkovpaka", "otryadkovpaka")
            finally:
                app_db.DB_PATH = original_db_path

    asyncio.run(run_test())
