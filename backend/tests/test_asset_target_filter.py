"""Offline checks for previewing exclusions and applying them to dispatch snapshots."""
import asyncio
from contextlib import closing
import re
import sqlite3
from unittest.mock import AsyncMock
import aiosqlite

import pytest

from test_asset_lists_integration import GROUPS, create_list, db, members, record, store


def task(*, enabled=True, selected=None, list_id=None, follow=False):
    config = {"execution_mode": "one_pass", "group_list_id": list_id}
    if enabled is not None:
        config["exclude_unsendable"] = enabled
    return {
        "name": "offline", "account_group_ids": [31],
        "selected_group_links": None if selected is None else [GROUPS[g] for g in selected],
        "asset_group_message_config": config, "follow_entire_list": follow,
        "group_message_config": {"templates": ["sample"]},
    }


def execute(path, sql, args=()):
    with closing(sqlite3.connect(path)) as conn:
        conn.execute(sql, args)
        conn.commit()


def set_availability(path, rid, availability, note=""):
    execute(path, "UPDATE tg_resources SET availability=?,can_send_messages=0,note=? WHERE id=?",
            (availability, note, rid))


def add_policy(path, rid, key, *, account=0, enabled=1, expires=None, origin="manual"):
    execute(path, """INSERT INTO tg_resource_manual_policies
        (resource_id,rule_key,account_id,enabled,expires_at,origin,updated_at)
        VALUES(?,?,?,?,?,?,'2025-01-02 01:00:00')""", (rid, key, account, enabled, expires, origin))


def targets(path, task_id):
    with closing(sqlite3.connect(path)) as conn:
        return {row[0] for row in conn.execute(
            "SELECT tg_resource_id FROM asset_group_message_targets WHERE task_id=?", (task_id,))}


def preview(path, enabled=True):
    data = asyncio.run(db.preview_asset_group_message_targets(task(enabled=enabled)))
    assert data["ok"] and data["total"] == 4
    result = {t["tg_resource_id"]: t["send_exclusion_reason"] for t in data["items"]}
    assert set(result) == {11, 12, 13, 14}
    return result


def assert_reasons(items, excluded):
    for key, reason in items.items():
        if key in excluded:
            assert re.search(r"[\u4e00-\u9fff]", reason), (key, reason)
        else:
            assert reason == "", (key, reason)


@pytest.mark.parametrize("enabled", [None, False, True])
def test_preview_always_includes_every_matching_target_and_reason(store, enabled):
    for rid, availability in [(11, "read_only"), (12, "paid_only"), (13, "invalid"), (14, "not_found")]:
        set_availability(store, rid, availability)
    assert_reasons(preview(store, enabled), {11, 12, 13, 14})


def test_muted_requires_clear_group_evidence_and_channels_are_excluded(store):
    set_availability(store, 11, "muted")
    set_availability(store, 12, "muted", "[自动标记: 当前账号在该群被禁言]")
    set_availability(store, 13, "muted", "[自动标记: 该群默认禁止成员发言]")
    execute(store, "UPDATE tg_resources SET kind='channel' WHERE id=14")
    assert_reasons(preview(store), {13, 14})


def test_unknown_single_account_and_limited_content_are_not_group_exclusions(store):
    set_availability(store, 11, "unknown")
    execute(store, "UPDATE tg_resources SET can_send_messages=0 WHERE id=12")
    add_policy(store, 11, "group.read_only", account=81)
    add_policy(store, 12, "group.paid", account=81)
    add_policy(store, 13, "content.photo")
    add_policy(store, 13, "content.external_link")
    add_policy(store, 14, "frequency.rate")
    with closing(sqlite3.connect(store)) as conn:
        record(conn, 14, status="failed", delivery="uncertain", error="网络连接异常")
        conn.commit()
    assert_reasons(preview(store), set())


def test_group_rules_must_be_active_and_unexpired(store):
    add_policy(store, 11, "group.paid")
    add_policy(store, 12, "group.read_only", expires="2099-01-01 00:00:00")
    add_policy(store, 13, "group.paid", expires="2000-01-01 00:00:00")
    add_policy(store, 14, "group.read_only", enabled=0)
    assert_reasons(preview(store), {11, 12})


def test_new_positive_probe_supersedes_auto_policy_but_not_manual_rule(store):
    for rid in (11, 12, 13, 14):
        add_policy(store, rid, "group.read_only" if rid % 2 else "group.paid",
                   origin="manual" if rid == 13 else "auto")
    execute(store, """UPDATE tg_resources SET availability='can_send',can_send_messages=1,
        last_checked_at=CASE WHEN id=14 THEN '2025-01-01 01:00:00' ELSE '2025-01-03 01:00:00' END""")
    assert_reasons(preview(store), {13, 14})


@pytest.mark.parametrize("enabled", [False, None, True])
def test_create_roundtrip_and_refresh_explicit_selection(store, enabled):
    async def run():
        set_availability(store, 11, "read_only")
        add_policy(store, 12, "group.paid")
        created = await db.create_asset_group_message_task(task(enabled=enabled, selected=[11, 12, 13]))
        assert created["ok"], created
        key = created["id"]
        allowed = {13} if enabled else {11, 12, 13}
        assert targets(store, key) == allowed
        assert (await db.fetch_asset_group_message_config(key))["exclude_unsendable"] is bool(enabled)
        refreshed = await db.refresh_asset_group_message_targets(key, period_index=1)
        assert refreshed["ok"] and refreshed["total"] == len(allowed)
        assert targets(store, key) == allowed
    asyncio.run(run())


def test_edit_rechecks_selection_and_preserves_unselected_groups(store):
    async def run():
        base = task(enabled=False, selected=[11, 12, 13])
        created = await db.create_asset_group_message_task(base)
        key = created["id"]
        assert targets(store, key) == {11, 12, 13}
        set_availability(store, 11, "not_found")
        update = await db.update_asset_group_message_task(key, task(selected=[11, 12, 13]))
        assert update["ok"], update
        assert targets(store, key) == {12, 13}
        assert (await db.fetch_asset_group_message_config(key))["exclude_unsendable"] is True
        add_policy(store, 12, "group.paid")
        assert (await db.enforce_asset_target_scope(key))["total"] == 1
        assert targets(store, key) == {13}
        assert (await db.refresh_asset_group_message_targets(key))["total"] == 1
        assert targets(store, key) == {13}
        assert (await db.update_asset_group_message_task(key, base))["ok"]
        assert targets(store, key) == {11, 12, 13}
    asyncio.run(run())


def test_unscoped_task_filters_refresh_and_prestart_enforcement(store):
    async def run():
        set_availability(store, 11, "invalid")
        created = await db.create_asset_group_message_task(task())
        assert created["ok"], created
        key = created["id"]
        assert (await db.refresh_asset_group_message_targets(key))["total"] == 3
        assert targets(store, key) == {12, 13, 14}
        set_availability(store, 12, "paid_only")
        checked = await db.enforce_asset_target_scope(key)
        assert checked["ok"] and targets(store, key) == {13, 14}
    asyncio.run(run())


def test_follow_dynamic_list_keeps_current_membership_without_freezing(store):
    async def run():
        key = await create_list("dynamic")
        payload = task(list_id=key, follow=True)
        set_availability(store, 11, "read_only")
        preview_data = await db.preview_asset_group_message_targets(payload)
        assert (preview_data["list_count"], preview_data["total"], preview_data["unmatched"]) == (2, 2, 0)
        created = await db.create_asset_group_message_task(payload)
        assert created["ok"], created
        task_id = created["id"]
        assert targets(store, task_id) == {12}
        assert (await db.fetch_asset_group_message_config(task_id)).get("target_scope") is None
        assert await members(key) == {GROUPS[11], GROUPS[12]}
        await db.refresh_asset_group_message_targets(42, period_index=1)
        with closing(sqlite3.connect(store)) as conn:
            record(conn, 13, period=1)
            record(conn, 14, period=1)
            conn.commit()
        await db.sync_asset_dynamic_lists(42, 1)
        add_policy(store, 14, "group.paid")
        checked = await db.enforce_asset_target_scope(task_id)
        assert checked["ok"] and checked["total"] == 1
        assert targets(store, task_id) == {13}
        assert await members(key) == {GROUPS[13], GROUPS[14]}
        assert (await db.refresh_asset_group_message_targets(task_id, period_index=2))["total"] == 1
        assert targets(store, task_id) == {13}
    asyncio.run(run())


@pytest.mark.parametrize("scope", ["fixed", "selection"])
def test_all_targets_excluded_after_save_cannot_expand_to_other_groups(store, scope):
    async def run():
        payload = task(list_id=await create_list(), follow=True) if scope == "fixed" else task(selected=[11, 12])
        created = await db.create_asset_group_message_task(payload)
        assert created["ok"], created
        key = created["id"]
        set_availability(store, 11, "read_only")
        set_availability(store, 12, "paid_only")
        for outcome in (await db.enforce_asset_target_scope(key), await db.refresh_asset_group_message_targets(key, period_index=3)):
            assert not outcome["ok"] and not outcome.get("total")
        assert not targets(store, key).intersection({13, 14})
    asyncio.run(run())


def test_all_excluded_selection_does_not_become_unscoped(store):
    async def run():
        set_availability(store, 11, "invalid")
        created = await db.create_asset_group_message_task(task(selected=[11]))
        if created["ok"]:
            key = created["id"]
            assert not targets(store, key)
            assert not (await db.enforce_asset_target_scope(key))["ok"]
            assert not (await db.refresh_asset_group_message_targets(key))["ok"]
    asyncio.run(run())


def test_probe_distinguishes_group_and_account_mutes_and_clears_on_success(store):
    async def probe(scope, state):
        async with aiosqlite.connect(store) as conn:
            await db._update_tg_resource_probe_status(conn, GROUPS[11], {
                "kind": "group", "send_permission_scope": scope, "send_permission_status": state,
                "can_send_messages": state == "can_send",
            }, 81)
            await conn.commit()

    asyncio.run(probe("account", "muted"))
    assert_reasons(preview(store), set())
    asyncio.run(probe("group", "muted"))
    assert_reasons(preview(store), {11})
    asyncio.run(probe("account", "muted"))
    assert_reasons(preview(store), {11})
    asyncio.run(probe("none", "can_send"))
    assert_reasons(preview(store), set())


def test_chat_metadata_preview_and_existing_task_agree_without_exposing_notes(store, monkeypatch):
    monkeypatch.setattr(db, "_telegram_group_snapshot_from_entity", AsyncMock(return_value={
        "tg_group_id": "1011", "kind": "group", "send_permission_status": "muted",
        "send_permission_scope": "group", "can_send_messages": False,
    }))
    execute(store, "UPDATE tg_resources SET note='private note' WHERE id=11")
    result = asyncio.run(db.refresh_tg_resource_from_telegram_entity(11, GROUPS[11], 81, object(), object()))
    reason = result["item"]["send_exclusion_reason"]
    assert reason and reason == preview(store)[11]
    details = asyncio.run(db.fetch_asset_group_message_task_detail(42))
    item = next(row for row in details["targets"] if row["tg_resource_id"] == 11)
    assert item["send_exclusion_reason"] == reason and "private note" not in str(item)


def test_upgrade_old_schema_does_not_filter_existing_task(store):
    execute(store, "ALTER TABLE tg_resources DROP COLUMN group_mute_confirmed")
    execute(store, "ALTER TABLE asset_group_message_task_configs DROP COLUMN exclude_unsendable")
    set_availability(store, 11, "muted")
    set_availability(store, 12, "paid_only")
    for _ in range(2):
        asyncio.run(db.initialize_database())
        assert asyncio.run(db.fetch_asset_group_message_config(42))["exclude_unsendable"] is False
        assert targets(store, 42) == {11, 12, 13, 14}
        assert_reasons(preview(store), {12})


def test_group_id_mismatch_does_not_inherit_foreign_resource_restriction(store):
    set_availability(store, 11, "read_only")
    execute(store, "UPDATE tg_resources SET tg_chat_id='9999' WHERE id=11")
    assert_reasons(preview(store), set())

