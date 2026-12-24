"""End-to-end API-handler and SQLite checks for reusable group lists. No send worker."""
from __future__ import annotations

import asyncio
from pathlib import Path
import sqlite3
import sys
from unittest.mock import AsyncMock

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app import api
from app import db


GROUPS = {11: "alpha_group", 12: "beta_group", 13: "gamma_group", 14: "delta_group", 15: "other_group"}


def record(conn, group, *, period=0, status="sent", delivery="confirmed", error="", checks=()):
    row_id = conn.execute(
        """INSERT INTO group_message_send_records(
               task_id,account_id,group_link,status,delivery_status,round_index,error_message,tg_message_id)
           VALUES (42,81,?,?,?,?,?,'123')""",
        (GROUPS[group], status, delivery, period, error),
    ).lastrowid
    for index, check in enumerate(checks, 1):
        conn.execute(
            "INSERT INTO group_message_delivery_checks(task_id,record_id,check_index,status) VALUES (42,?,?,?)",
            (row_id, index, check),
        )
    return row_id


@pytest.fixture
def store(monkeypatch, tmp_path):
    path = tmp_path / "asset_lists.sqlite3"
    monkeypatch.setattr(db, "DATA_DIR", tmp_path)
    monkeypatch.setattr(db, "DB_PATH", path)
    monkeypatch.setattr(db, "check_can_create_task", AsyncMock(return_value=None))
    monkeypatch.setattr(db, "check_task_category_quota", AsyncMock(return_value=None))
    asyncio.run(db.initialize_database())
    with sqlite3.connect(path) as conn:
        conn.executemany("INSERT INTO account_groups(id,name) VALUES (?,?)", [(31, "source"), (32, "new pool")])
        conn.executemany(
            "INSERT INTO accounts(id,group_id,phone,status) VALUES (?,?,?,'online')",
            [(81, 31, "+10001"), (82, 32, "+10002")],
        )
        conn.execute("INSERT INTO tasks(id,name,category,status) VALUES (42,'source','asset_group_message','partial')")
        conn.execute("INSERT INTO asset_group_message_task_configs(task_id,account_group_ids) VALUES (42,'[31]')")
        for rid, link in GROUPS.items():
            chat = str(1000 + rid)
            conn.execute(
                """INSERT INTO tg_resources(id,kind,link,title,tg_chat_id,display_link,member_count,availability,can_send_messages)
                   VALUES (?,'group',?,?,?,?,100,'can_send',1)""",
                (rid, link, link, chat, link),
            )
            if rid != 15:
                conn.execute(
                    """INSERT INTO asset_group_message_targets(task_id,group_link,group_name,tg_resource_id,tg_chat_id,candidate_account_ids)
                       VALUES (42,?,?,?,?,'[81]')""",
                    (link, link, rid, chat),
                )
            for account_id in (81, 82):
                if (account_id, rid) in {(81, 15), (82, 12)}:
                    continue
                conn.execute(
                    """INSERT INTO account_joined_groups(account_id,tg_resource_id,tg_chat_id,title,link,status)
                       VALUES (?,?,?,?,?,'active')""",
                    (account_id, rid, chat, link, link),
                )
        record(conn, 11, status="failed", delivery="sending", error="已达 join 每日上限 15")
        record(conn, 11, checks=("exists",))
        record(conn, 11, checks=("exists",))
        record(conn, 12)
        record(conn, 13, checks=("exists", "deleted"))
        record(conn, 14, delivery="uncertain", checks=("unavailable",))
    return path


def make_task(list_id, *, selection=None, follow=True):
    return api.AssetGroupMessageTaskPayload(
        name="recipient", account_group_ids=[32], follow_entire_list=follow,
        selected_group_links=selection,
        asset_group_message_config={"group_list_id": list_id, "execution_mode": "one_pass"},
        group_message_config={"templates": ["sample"]},
    )


async def create_list(mode="fixed", groups=(11, 12)):
    result = await api.create_asset_list(api.AssetListCreatePayload(
        source_task_id=42, name=mode, mode=mode, group_links=[GROUPS[i] for i in groups],
    ))
    assert result["ok"], result
    assert result["total"] == len(set(groups))
    return result["id"]


async def members(list_id):
    result = await api.get_asset_list(list_id)
    assert result["ok"], result
    return {item["group_link"] for item in result["item"]["members"]}


def test_confirmed_excludes_removed_and_unknown_and_deduplicates(store):
    async def run():
        details = await api.get_asset_group_message_task_detail(42)
        results = {row["group_link"]: row for row in details["group_results"]}
        assert results[GROUPS[11]]["confirmed_count"] == 2
        assert results[GROUPS[11]]["reasons"][0]["scope"] == "account"
        assert results[GROUPS[13]]["outcome"] == "failed"
        assert results[GROUPS[13]]["reasons"][0]["code"] == "delivery.deleted"
        assert results[GROUPS[14]]["outcome"] == "unconfirmed"
        for mode in ("fixed", "dynamic"):
            list_id = await create_list(mode, (11, 11, 12))
            saved = (await api.get_asset_list(list_id))["item"]["members"]
            assert {g["group_link"] for g in saved} == {GROUPS[11], GROUPS[12]}
            assert all(set(g) == {"group_link", "group_name", "tg_chat_id"} for g in saved)
        invalid = await api.create_asset_list(api.AssetListCreatePayload(
            source_task_id=42, name="stale", mode="dynamic", group_links=[GROUPS[11], GROUPS[12], GROUPS[13]],
        ))
        assert not invalid["ok"]
        assert len((await api.list_asset_groups())["items"]) == 2
        with sqlite3.connect(store) as conn:
            columns = {r[1] for r in conn.execute("PRAGMA table_info(asset_group_list_members)")}
            assert columns == {"list_id", "group_link", "group_name", "tg_chat_id"}
    asyncio.run(run())


def test_target_intersection_uses_new_pool_and_does_not_expand_after_edit_or_refresh(store):
    async def run():
        list_id = await create_list()
        preview = await api.preview_asset_group_message_task_targets(make_task(list_id))
        assert (preview["list_count"], preview["total"], preview["unmatched"]) == (2, 1, 1)
        assert [t["group_link"] for t in preview["items"]] == [GROUPS[11]]
        assert preview["items"][0]["candidate_account_ids"] == [82]
        result = await api.create_asset_group_message_task_route(make_task(list_id, selection=[GROUPS[11]], follow=False))
        assert result["ok"], result
        task_id = result["id"]
        assert not (await api.remove_asset_list(list_id))["ok"]
        assert (await api.edit_asset_list(list_id, api.AssetListUpdatePayload(name="added", resource_ids=[13])))["ok"]
        assert (await db.enforce_asset_target_scope(task_id))["total"] == 1
        assert (await db.refresh_asset_group_message_targets(task_id, period_index=2))["total"] == 1
        detail = await api.get_asset_group_message_task_detail(task_id)
        assert detail["current_period"] == 2
        assert detail["execution_mode"] == "one_pass"
        assert [t["group_link"] for t in detail["targets"]] == [GROUPS[11]]
        assert detail["targets"][0]["candidate_account_ids"] == [82]
        assert (await api.reset_asset_group_message_task_runtime(task_id))["ok"]
        assert (await db.fetch_asset_group_message_config(task_id))["current_period"] == 0
    asyncio.run(run())


def test_empty_or_missing_list_refuses_to_launch_and_cannot_expand_to_full_pool(store):
    async def run():
        list_id = await create_list()
        result = await api.create_asset_group_message_task_route(make_task(list_id))
        assert result["ok"], result
        task_id = result["id"]
        assert (await api.edit_asset_list(list_id, api.AssetListUpdatePayload(name="empty", group_links=[])))["ok"]
        assert not await members(list_id)
        preview = await api.preview_asset_group_message_task_targets(make_task(list_id))
        assert not preview["items"]
        for invalid_id in (list_id, 999):
            assert not (await api.create_asset_group_message_task_route(make_task(invalid_id)))["ok"]
        assert not (await db.enforce_asset_target_scope(task_id))["ok"]
        assert not (await db.refresh_asset_group_message_targets(task_id, period_index=1))["ok"]
        assert (await db.fetch_asset_group_message_config(task_id))["current_period"] == 0
        with sqlite3.connect(store) as conn:
            assert conn.execute("SELECT count(*) FROM tasks").fetchone()[0] == 2
    asyncio.run(run())


def test_empty_explicit_selection_is_preserved_without_a_list(store):
    async def run():
        created = await api.create_asset_group_message_task_route(make_task(None, selection=[], follow=False))
        assert created["ok"], created
        task_id = created["id"]
        assert (await db.fetch_asset_group_message_config(task_id))["target_scope"] == []
        assert not (await db.enforce_asset_target_scope(task_id))["ok"]
        assert not (await db.refresh_asset_group_message_targets(task_id))["ok"]
        assert not (await api.get_asset_group_message_task_detail(task_id))["targets"]
    asyncio.run(run())


def test_stable_chat_id_matches_rename_and_rejects_reassigned_username(store):
    async def run():
        list_id = await create_list()
        with sqlite3.connect(store) as conn:
            conn.execute("UPDATE tg_resources SET link='new_alias' WHERE id=11")
        preview = await api.preview_asset_group_message_task_targets(make_task(list_id))
        assert [row["group_link"] for row in preview["items"]] == ["new_alias"]
        with sqlite3.connect(store) as conn:
            conn.execute("UPDATE tg_resources SET link='alpha_group',tg_chat_id='9999' WHERE id=11")
            conn.execute("UPDATE account_joined_groups SET tg_chat_id='9999' WHERE tg_resource_id=11")
        assert not (await api.preview_asset_group_message_task_targets(make_task(list_id)))["items"]
    asyncio.run(run())


def test_dynamic_tracks_only_this_period_fixed_and_deleted_sources_freeze(store):
    async def run():
        fixed = await create_list()
        dynamic = await create_list("dynamic")
        assert not (await api.edit_asset_list(dynamic, api.AssetListUpdatePayload(name="edit", group_links=[])))["ok"]
        consumer = await api.create_asset_group_message_task_route(make_task(dynamic))
        assert consumer["ok"], consumer
        assert (await db.refresh_asset_group_message_targets(42, period_index=1))["ok"]
        with sqlite3.connect(store) as conn:
            record(conn, 13, period=1, checks=("exists",))
            record(conn, 14, period=1, delivery="deleted", status="failed")
        await db.sync_asset_dynamic_lists(42, 1)
        assert await members(dynamic) == {GROUPS[13]}
        assert await members(fixed) == {GROUPS[11], GROUPS[12]}
        assert (await db.enforce_asset_target_scope(consumer["id"]))["total"] == 1
        targets = (await api.get_asset_group_message_task_detail(consumer["id"]))["targets"]
        assert [t["group_link"] for t in targets] == [GROUPS[13]]
        assert (await db.delete_task(42))["ok"]
        frozen = (await api.get_asset_list(dynamic))["item"]
        assert frozen["mode"] == "fixed" and frozen["source_task_id"] is None
        assert await members(dynamic) == {GROUPS[13]}
        assert await members(fixed) == {GROUPS[11], GROUPS[12]}
        assert (await db.delete_task(consumer["id"]))["ok"]
        assert (await api.remove_asset_list(dynamic))["ok"]
        assert not (await api.get_asset_list(dynamic))["ok"]
    asyncio.run(run())


def test_dynamic_empty_period_is_empty_even_if_previous_period_succeeded(store):
    async def run():
        list_id = await create_list("dynamic")
        task = await api.create_asset_group_message_task_route(make_task(list_id))
        assert task["ok"]
        assert (await db.refresh_asset_group_message_targets(42, period_index=1))["ok"]
        with sqlite3.connect(store) as conn:
            record(conn, 11, period=1, delivery="uncertain")
        await db.sync_asset_dynamic_lists(42, 1)
        assert await members(list_id) == set()
        assert not (await db.enforce_asset_target_scope(task["id"]))["ok"]
    asyncio.run(run())


def test_only_explicit_group_restrictions_create_warnings_and_manual_rules_win(store):
    async def run():
        with sqlite3.connect(store) as conn:
            record(conn, 11, status="skipped", delivery="sending", error="当前账号在该群被禁言")
            record(conn, 12, status="failed", delivery="sending", error="CHAT_SEND_LINKS_FORBIDDEN")
            record(conn, 13, status="failed", delivery="deleted", error="二次确认：消息已被删除")
            record(conn, 14, status="failed", delivery="sending", error="CHAT_SEND_PHOTOS_FORBIDDEN")
        manual = await api.add_tg_resource_manual_policy(12, api.TgResourceManualPolicyPayload(
            rule_key="content.external_link", action="exclude", note="checked"))
        assert manual["ok"]
        await db.sync_asset_dynamic_lists(42, 0)
        assert not await db.fetch_tg_resource_manual_policies(11)
        assert not await db.fetch_tg_resource_manual_policies(13)
        saved, = await db.fetch_tg_resource_manual_policies(12)
        assert (saved["origin"], saved["action"], saved["note"]) == ("manual", "exclude", "checked")
        auto, = await db.fetch_tg_resource_manual_policies(14)
        assert (auto["origin"], auto["action"], auto["rule_key"]) == ("auto", "warn", "content.photo")
        assert auto["expires_at"]
        promoted = await api.add_tg_resource_manual_policy(14, api.TgResourceManualPolicyPayload(
            rule_key="content.photo", action="exclude", note="verified"))
        assert promoted["id"] == auto["id"]
        await db.sync_asset_dynamic_lists(42, 0)
        saved, = await db.fetch_tg_resource_manual_policies(14)
        assert (saved["origin"], saved["note"]) == ("manual", "verified")
    asyncio.run(run())


def test_dismissing_auto_policy_is_not_undone_by_replaying_history(store):
    async def run():
        with sqlite3.connect(store) as conn:
            record(conn, 12, status="failed", delivery="sending", error="CHAT_SEND_MEDIA_FORBIDDEN")
        await db.sync_asset_dynamic_lists(42, 0)
        rule, = await db.fetch_tg_resource_manual_policies(12)
        assert (await api.remove_tg_resource_manual_policy(rule["id"]))["ok"]
        await db.sync_asset_dynamic_lists(42, 0)
        assert not await db.fetch_tg_resource_manual_policies(12)
    asyncio.run(run())


def test_reuse_preview_and_create_are_limited_to_confirmed_source_intersection(store):
    async def run():
        mixed = make_task(None, selection=[GROUPS[i] for i in (11, 12, 13, 14, 15)], follow=False)
        mixed.source_result_task_id = 42
        preview = await api.preview_asset_group_message_task_targets(mixed)
        assert [x["group_link"] for x in preview["items"]] == [GROUPS[11]]
        assert preview["unmatched"] == 1
        assert not (await api.create_asset_group_message_task_route(mixed))["ok"]
        mixed.selected_group_links = [GROUPS[11]]
        created = await api.create_asset_group_message_task_route(mixed)
        assert created["ok"], created
        task_id = created["id"]
        assert (await db.refresh_asset_group_message_targets(task_id, period_index=2))["total"] == 1
        task = await api.get_asset_group_message_task_detail(task_id)
        assert [g["group_link"] for g in task["targets"]] == [GROUPS[11]]
        assert task["targets"][0]["candidate_account_ids"] == [82]
        assert [g["group_link"] for g in task["target_scope"]] == [GROUPS[11]]
        mixed.selected_group_links = [GROUPS[13]]
        assert not (await api.update_asset_group_message_task_route(task_id, mixed))["ok"]
        assert (await db.enforce_asset_target_scope(task_id))["total"] == 1
        mixed.selected_group_links = []
        assert not (await api.preview_asset_group_message_task_targets(mixed))["items"]
        assert not (await api.create_asset_group_message_task_route(mixed))["ok"]
    asyncio.run(run())


def test_reuse_rechecks_latest_confirmation_on_save(store):
    async def run():
        payload = make_task(None, selection=[GROUPS[11]], follow=False)
        payload.source_result_task_id = 42
        assert (await api.preview_asset_group_message_task_targets(payload))["total"] == 1
        with sqlite3.connect(store) as conn:
            conn.execute("""INSERT INTO group_message_delivery_checks(task_id,record_id,check_index,status)
                            SELECT task_id,id,2,'deleted' FROM group_message_send_records
                            WHERE task_id=42 AND group_link=? AND status='sent'""", (GROUPS[11],))
        assert not (await api.create_asset_group_message_task_route(payload))["ok"]
        assert not (await api.preview_asset_group_message_task_targets(payload))["items"]
        with sqlite3.connect(store) as conn:
            assert conn.execute("SELECT count(*) FROM tasks").fetchone()[0] == 1
    asyncio.run(run())
