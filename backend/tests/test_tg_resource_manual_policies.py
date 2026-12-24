from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import aiosqlite


BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app import db as app_db


async def _seed_policy_context(db_path: Path) -> dict[str, int]:
    async with aiosqlite.connect(db_path) as db:
        group_cursor = await db.execute("INSERT INTO account_groups(name) VALUES ('Policy Accounts')")
        group_id = int(group_cursor.lastrowid or 0)
        await group_cursor.close()

        account_ids: list[int] = []
        for phone in ("+86001", "+86002"):
            cursor = await db.execute(
                "INSERT INTO accounts(group_id, phone, status) VALUES (?, ?, 'online')",
                (group_id, phone),
            )
            account_ids.append(int(cursor.lastrowid or 0))
            await cursor.close()

        resource_cursor = await db.execute(
            """
            INSERT INTO tg_resources(kind, link, display_link, title, tg_chat_id, member_count, availability, can_send_messages)
            VALUES ('group', 'policy_group', 'https://t.me/policy_group', 'Policy Group', '81001', 300, 'can_send', 1)
            """
        )
        resource_id = int(resource_cursor.lastrowid or 0)
        await resource_cursor.close()

        await db.execute(
            """
            INSERT INTO tg_resources(kind, link, display_link, title, tg_chat_id)
            VALUES ('group', 'policy_group_alias', 'policy_group', 'Conflicting Display Link', '81002')
            """
        )
        for account_id in account_ids:
            await db.execute(
                """
                INSERT INTO account_joined_groups(account_id, tg_resource_id, tg_chat_id, title, link, member_count, status)
                VALUES (?, ?, '81001', 'Policy Group', 'https://t.me/policy_group', 300, 'active')
                """,
                (account_id, resource_id),
            )

        task_cursor = await db.execute("INSERT INTO tasks(name, category, behavior_mode) VALUES ('Policy Task', 'group_message', 'group_message')")
        task_id = int(task_cursor.lastrowid or 0)
        await task_cursor.close()
        for account_id in account_ids:
            await db.execute(
                """
                INSERT INTO group_message_send_records(task_id, account_id, group_link, group_name, message_text, status, error_message)
                VALUES (?, ?, 'policy_group', 'Policy Group', 'test', 'failed', 'deleted by admin bot')
                """,
                (task_id, account_id),
            )
        await db.commit()

    return {
        "group_id": group_id,
        "account_1": account_ids[0],
        "account_2": account_ids[1],
        "resource_id": resource_id,
        "task_id": task_id,
    }


def test_manual_policies_upsert_scope_expiry_delete_and_preview(monkeypatch, tmp_path):
    async def run_test():
        db_path = tmp_path / "manual-policies.sqlite3"
        monkeypatch.setattr(app_db, "DATA_DIR", tmp_path)
        monkeypatch.setattr(app_db, "DB_PATH", db_path)
        await app_db.initialize_database()
        seeded = await _seed_policy_context(db_path)

        group_policy = await app_db.upsert_tg_resource_manual_policy(
            {
                "resource_id": seeded["resource_id"],
                "rule_key": "content.text_length",
                "params": {"max_chars": 100},
                "action": "warn",
                "note": "admin bot enforces a text limit",
            }
        )
        assert group_policy["ok"] is True
        assert group_policy["policy"]["account_id"] == 0

        updated_group_policy = await app_db.upsert_tg_resource_manual_policy(
            {
                "resource_id": seeded["resource_id"],
                "rule_key": "content.text_length",
                "params": {"max_chars": 200},
                "action": "exclude",
                "note": "confirmed manually",
            }
        )
        assert updated_group_policy["id"] == group_policy["id"]

        account_policy = await app_db.upsert_tg_resource_manual_policy(
            {
                "resource_id": seeded["resource_id"],
                "account_id": seeded["account_1"],
                "rule_key": "frequency.rate",
                "params": {"max_per_hour": 2},
                "action": "cooldown",
            }
        )
        expired_policy = await app_db.upsert_tg_resource_manual_policy(
            {
                "resource_id": seeded["resource_id"],
                "rule_key": "content.forward",
                "expires_at": "2000-01-01 00:00:00",
            }
        )
        assert account_policy["ok"] is True
        assert expired_policy["ok"] is True

        active = await app_db.fetch_tg_resource_manual_policies(seeded["resource_id"])
        assert {item["id"] for item in active} == {group_policy["id"], account_policy["id"]}
        updated_group = next(item for item in active if item["id"] == group_policy["id"])
        assert updated_group["note"] == "confirmed manually"
        assert updated_group["params"] == {"max_chars": 200}
        assert next(item for item in active if item["id"] == account_policy["id"])["params"] == {"max_per_hour": 2}

        including_expired = await app_db.fetch_tg_resource_manual_policies(seeded["resource_id"], include_expired=True)
        assert {item["id"] for item in including_expired} == {group_policy["id"], account_policy["id"], expired_policy["id"]}

        preview = await app_db.preview_asset_group_message_targets(
            {"asset_group_message_config": {"account_group_ids": [seeded["group_id"]]}}
        )
        target = next(item for item in preview["items"] if item["group_link"] == "policy_group")
        assert {item["id"] for item in target["manual_policies"]} == {group_policy["id"], account_policy["id"]}

        deleted = await app_db.delete_tg_resource_manual_policy(account_policy["id"])
        assert deleted == {"ok": True, "deleted": 1}
        remaining = await app_db.fetch_tg_resource_manual_policies(seeded["resource_id"])
        assert [item["id"] for item in remaining] == [group_policy["id"]]

    asyncio.run(run_test())


def test_group_message_records_include_only_relevant_manual_policies(monkeypatch, tmp_path):
    async def run_test():
        db_path = tmp_path / "manual-policy-records.sqlite3"
        monkeypatch.setattr(app_db, "DATA_DIR", tmp_path)
        monkeypatch.setattr(app_db, "DB_PATH", db_path)
        await app_db.initialize_database()
        seeded = await _seed_policy_context(db_path)

        group_policy = await app_db.upsert_tg_resource_manual_policy(
            {"resource_id": seeded["resource_id"], "rule_key": "content.external_link", "action": "warn"}
        )
        account_policy = await app_db.upsert_tg_resource_manual_policy(
            {
                "resource_id": seeded["resource_id"],
                "account_id": seeded["account_1"],
                "rule_key": "account.new_member",
                "params": {"min_join_hours": 24},
                "action": "cooldown",
            }
        )

        records = await app_db.fetch_group_message_records(seeded["task_id"])
        assert len(records) == 2
        assert {record["tg_resource_id"] for record in records} == {seeded["resource_id"]}
        policies_by_account = {
            int(record["account_id"]): {policy["id"] for policy in record["manual_policies"]}
            for record in records
        }
        assert policies_by_account[seeded["account_1"]] == {group_policy["id"], account_policy["id"]}
        assert policies_by_account[seeded["account_2"]] == {group_policy["id"]}

    asyncio.run(run_test())
