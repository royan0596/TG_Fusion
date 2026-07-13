from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import aiosqlite


BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app import db as app_db


async def _seed_preview_targets(db_path: Path) -> tuple[int, int]:
    async with aiosqlite.connect(db_path) as db:
        group_cursor = await db.execute("INSERT INTO account_groups(name) VALUES ('Group A')")
        group_id = int(group_cursor.lastrowid or 0)
        await group_cursor.close()
        account_cursor = await db.execute(
            "INSERT INTO accounts(group_id, phone, display_name, status) VALUES (?, '+1001', 'Account 1', 'online')",
            (group_id,),
        )
        account_id = int(account_cursor.lastrowid or 0)
        await account_cursor.close()
        resource_cursor = await db.execute(
            """
            INSERT INTO tg_resources(kind, link, display_link, title, tg_chat_id, member_count, availability, can_send_messages)
            VALUES ('group', 'tagged_group', 'https://t.me/tagged_group', 'Tagged Group', '1001', 120, 'can_send', 1)
            """
        )
        resource_id = int(resource_cursor.lastrowid or 0)
        await resource_cursor.close()
        await db.execute(
            """
            INSERT INTO account_joined_groups(account_id, tg_resource_id, tg_chat_id, title, link, member_count, status)
            VALUES (?, ?, '1001', 'Tagged Group', 'https://t.me/tagged_group', 120, 'active')
            """,
            (account_id, resource_id),
        )
        untagged_cursor = await db.execute(
            """
            INSERT INTO tg_resources(kind, link, display_link, title, tg_chat_id, member_count, availability, can_send_messages)
            VALUES ('group', 'untagged_group', 'https://t.me/untagged_group', 'Untagged Group', '1002', 40, 'can_send', 1)
            """
        )
        untagged_resource_id = int(untagged_cursor.lastrowid or 0)
        await untagged_cursor.close()
        await db.execute(
            """
            INSERT INTO account_joined_groups(account_id, tg_resource_id, tg_chat_id, title, link, member_count, status)
            VALUES (?, ?, '1002', 'Untagged Group', 'https://t.me/untagged_group', 40, 'active')
            """,
            (account_id, untagged_resource_id),
        )
        await db.execute(
            """
            INSERT INTO account_joined_groups(account_id, tg_resource_id, tg_chat_id, title, link, member_count, status)
            VALUES (?, NULL, '9999', 'Unresolved', 'https://t.me/unresolved_group', 12, 'active')
            """,
            (account_id,),
        )
        await db.commit()
    return group_id, resource_id


def test_preview_targets_returns_stable_deduplicated_resource_tags(monkeypatch, tmp_path):
    async def run_test():
        db_path = tmp_path / "target-tags.sqlite3"
        monkeypatch.setattr(app_db, "DATA_DIR", tmp_path)
        monkeypatch.setattr(app_db, "DB_PATH", db_path)
        await app_db.initialize_database()
        group_id, resource_id = await _seed_preview_targets(db_path)

        async with aiosqlite.connect(db_path) as db:
            tag_ids: list[int] = []
            for name, sort_order, is_system in [
                ("行业交流", 20, 0),
                ("重点群", 10, 0),
                ("系统标签", 999, 1),
            ]:
                cursor = await db.execute(
                    "INSERT INTO tg_resource_categories(name, color, sort_order, is_system) VALUES (?, '#0F6CBD', ?, ?)",
                    (name, sort_order, is_system),
                )
                tag_ids.append(int(cursor.lastrowid or 0))
                await cursor.close()
            for tag_id in tag_ids:
                await db.execute(
                    "INSERT INTO tg_resource_tag_links(resource_id, tag_id) VALUES (?, ?)",
                    (resource_id, tag_id),
                )
            other_resource_cursor = await db.execute(
                """
                INSERT INTO tg_resources(kind, link, display_link, title, tg_chat_id, member_count, availability, can_send_messages)
                VALUES ('group', 'https://t.me/tagged_group', 'https://t.me/tagged_group', 'Conflicting Resource', '2001', 120, 'can_send', 1)
                """
            )
            other_resource_id = int(other_resource_cursor.lastrowid or 0)
            await other_resource_cursor.close()
            other_tag_cursor = await db.execute(
                "INSERT INTO tg_resource_categories(name, color, sort_order, is_system) VALUES ('不得泄露', '#D13438', 0, 0)"
            )
            other_tag_id = int(other_tag_cursor.lastrowid or 0)
            await other_tag_cursor.close()
            await db.execute(
                "INSERT INTO tg_resource_tag_links(resource_id, tag_id) VALUES (?, ?)",
                (other_resource_id, other_tag_id),
            )
            account_cursor = await db.execute(
                "INSERT INTO accounts(group_id, phone, display_name, status) VALUES (?, '+1002', 'Account 2', 'online')",
                (group_id,),
            )
            second_account_id = int(account_cursor.lastrowid or 0)
            await account_cursor.close()
            await db.execute(
                """
                INSERT INTO account_joined_groups(account_id, tg_resource_id, tg_chat_id, title, link, member_count, status)
                VALUES (?, ?, '1001', 'Tagged Group duplicate', 'https://t.me/tagged_group', 120, 'active')
                """,
                (second_account_id, resource_id),
            )
            await db.execute(
                """
                INSERT INTO account_joined_groups(account_id, tg_resource_id, tg_chat_id, title, link, member_count, status)
                VALUES (?, ?, '2001', 'Conflicting Resource', 'https://t.me/tagged_group', 120, 'active')
                """,
                (second_account_id, other_resource_id),
            )
            await db.commit()

        result = await app_db.preview_asset_group_message_targets(
            {"asset_group_message_config": {"account_group_ids": [group_id]}}
        )

        tagged = next(item for item in result["items"] if item["group_link"] == "tagged_group")
        assert tagged["tg_resource_id"] == resource_id
        assert [tag["name"] for tag in tagged["resource_tags"]] == ["系统标签", "重点群", "行业交流"]
        assert all(set(tag) == {"id", "name", "color", "is_system"} for tag in tagged["resource_tags"])
        assert len({tag["id"] for tag in tagged["resource_tags"]}) == 3
        assert len(tagged["candidate_account_ids"]) == 2

        filtered = await app_db.preview_asset_group_message_targets(
            {"asset_group_message_config": {"account_group_ids": [group_id], "tag_ids": [tag_ids[0]]}}
        )
        assert [item["group_link"] for item in filtered["items"]] == ["tagged_group"]

    asyncio.run(run_test())


def test_preview_targets_without_resolved_resource_returns_no_tags(monkeypatch, tmp_path):
    async def run_test():
        db_path = tmp_path / "target-tags-no-resource.sqlite3"
        monkeypatch.setattr(app_db, "DATA_DIR", tmp_path)
        monkeypatch.setattr(app_db, "DB_PATH", db_path)
        await app_db.initialize_database()
        group_id, _ = await _seed_preview_targets(db_path)

        result = await app_db.preview_asset_group_message_targets(
            {"asset_group_message_config": {"account_group_ids": [group_id]}}
        )

        unresolved = next(item for item in result["items"] if item["group_link"] == "unresolved_group")
        assert unresolved["tg_resource_id"] is None
        assert unresolved["resource_tags"] == []
        untagged = next(item for item in result["items"] if item["group_link"] == "untagged_group")
        assert untagged["tg_resource_id"] is not None
        assert untagged["resource_tags"] == []

    asyncio.run(run_test())
