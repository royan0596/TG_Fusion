import tempfile
import unittest
from pathlib import Path

import aiosqlite

from app import db as app_db


class ApplyAiSuggestedTagsTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.original_db_path = app_db.DB_PATH
        self.temp_dir = tempfile.TemporaryDirectory()
        app_db.DB_PATH = Path(self.temp_dir.name) / "tags.sqlite3"
        async with aiosqlite.connect(app_db.DB_PATH) as connection:
            await connection.executescript(
                """
                CREATE TABLE tg_resources (id INTEGER PRIMARY KEY);
                CREATE TABLE tg_resource_categories (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL UNIQUE,
                    color TEXT NOT NULL DEFAULT '#0F6CBD',
                    sort_order INTEGER NOT NULL DEFAULT 0,
                    note TEXT NOT NULL DEFAULT '',
                    is_system INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE tg_resource_tag_links (
                    resource_id INTEGER NOT NULL,
                    tag_id INTEGER NOT NULL,
                    PRIMARY KEY (resource_id, tag_id)
                );
                INSERT INTO tg_resources(id) VALUES (1);
                INSERT INTO tg_resource_categories(id, name, is_system) VALUES
                    (1, 'Current', 0),
                    (2, 'Existing suggestion', 0),
                    (3, 'System managed', 1);
                INSERT INTO tg_resource_tag_links(resource_id, tag_id) VALUES (1, 1), (1, 3);
                """
            )
            await connection.commit()

    async def asyncTearDown(self):
        app_db.DB_PATH = self.original_db_path
        self.temp_dir.cleanup()

    async def test_appends_existing_and_new_tags_without_removing_current_or_system_tags(self):
        result = await app_db.apply_ai_suggested_tg_resource_tags(1, [2], ["New topic"])

        self.assertTrue(result["ok"])
        self.assertEqual({tag["name"] for tag in result["resource_tags"]}, {
            "Current", "Existing suggestion", "New topic", "System managed",
        })
        self.assertEqual([tag["name"] for tag in result["created_tags"]], ["New topic"])

    async def test_invalid_existing_tag_rolls_back_all_new_vocabulary_and_links(self):
        result = await app_db.apply_ai_suggested_tg_resource_tags(1, [999], ["Must not be created"])

        self.assertFalse(result["ok"])
        async with aiosqlite.connect(app_db.DB_PATH) as connection:
            name_cursor = await connection.execute(
                "SELECT COUNT(*) FROM tg_resource_categories WHERE name = 'Must not be created'"
            )
            self.assertEqual((await name_cursor.fetchone())[0], 0)
            link_cursor = await connection.execute("SELECT tag_id FROM tg_resource_tag_links WHERE resource_id = 1")
            self.assertEqual({row[0] for row in await link_cursor.fetchall()}, {1, 3})

    async def test_rejects_manual_system_tag_assignment(self):
        result = await app_db.apply_ai_suggested_tg_resource_tags(1, [3], [])

        self.assertFalse(result["ok"])
        self.assertEqual(result["error_code"], "SYSTEM_TAG_FORBIDDEN")


if __name__ == "__main__":
    unittest.main()
