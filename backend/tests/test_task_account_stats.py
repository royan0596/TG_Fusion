import tempfile
import unittest
from pathlib import Path

import aiosqlite

from app import db as app_db


class TaskAccountStatsTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._original_db_path = app_db.DB_PATH
        self.db_path = Path(self._tmp.name) / "db.sqlite3"
        app_db.DB_PATH = self.db_path
        await app_db.initialize_database()

    async def asyncTearDown(self):
        app_db.DB_PATH = self._original_db_path
        self._tmp.cleanup()

    async def test_stopped_monitor_accounts_remain_in_task_summary(self):
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                """
                INSERT INTO tasks(id, name, category, account_ids, status)
                VALUES (29, 'Monitor task', 'monitor', '[537, 538, 539, 540]', 'stopped')
                """
            )
            for account_id in (537, 538, 539, 540):
                await db.execute(
                    """
                    INSERT INTO task_runtime_bindings(task_id, group_link, account_id, status, in_group)
                    VALUES (29, ?, ?, 'stopped', 0)
                    """,
                    (f"https://t.me/group_{account_id}", account_id),
                )
            await db.commit()

        task = next(item for item in await app_db.fetch_tasks() if item["id"] == 29)

        self.assertEqual(task["account_total"], 4)
        self.assertEqual(task["account_normal_count"], 4)
        self.assertEqual(task["account_exception_count"], 0)

