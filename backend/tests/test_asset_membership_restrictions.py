"""Offline checks for per-account, per-group send restrictions."""
import asyncio
from contextlib import closing
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock
import sqlite3
from types import SimpleNamespace

import pytest
from telethon import types
from telethon.tl.custom.participantpermissions import ParticipantPermissions

from test_asset_joined_only import case, classify_asset_failure, rt, run
from test_asset_lists_integration import GROUPS, api, create_list, db, record, store


@pytest.fixture
def joined(case):
    asyncio.run(db.initialize_database())
    with closing(sqlite3.connect(case.path)) as conn, conn:
        conn.execute("INSERT INTO accounts(id,group_id,phone) VALUES(2,3,'+10002')")
        conn.execute("INSERT INTO asset_group_message_task_configs(task_id,account_group_ids) VALUES(7,'[3]')")
        conn.execute("UPDATE asset_group_message_targets SET group_name='Example' WHERE id=9")
        conn.executemany("""INSERT INTO account_joined_groups(account_id,tg_chat_id,link,title)
            VALUES(?,?,?,?)""", [(1, "123", "example", "Example"), (2, "123", "example", "Example"),
                                  (1, "456", "second", "Second")])
    return case


def preview(payload):
    return asyncio.run(api.preview_asset_group_message_task_targets(payload))


def restrictions(data):
    return {g["group_link"]: (g["group_name"], g["restricted_account_count"], g["available_account_count"])
            for g in data["restricted_groups"]}


@pytest.mark.parametrize("source", ["participant", "entity"])
def test_preflight_mute_excludes_only_one_pair_even_after_reset(joined, source):
    rights = types.ChatBannedRights(None, send_messages=True)
    if source == "participant":
        participant = types.ChannelParticipantBanned(types.PeerUser(1), 9, None, rights, left=False)
        joined.client.get_permissions.return_value = ParticipantPermissions(participant, False)
    else:
        joined.entity.banned_rights = rights
    _, record, _ = run(joined)
    assert (record["status"], record["delivery_status"]) == ("skipped", "not_sent")
    assert classify_asset_failure(record)["code"] == "membership.muted"
    joined.worker._send_delivery.assert_not_awaited()
    rt.mark_account_joined_group_left_best_effort.assert_not_awaited()
    rt.mark_tg_resource_availability.assert_not_awaited()

    payload = api.AssetGroupMessageTaskPayload(name="offline", account_group_ids=[3])
    data = preview(payload)
    assert {t["group_link"]: t["candidate_account_ids"] for t in data["items"]} == {"example": [2], "second": [1]}
    assert restrictions(data) == {"example": ("Example", 1, 1)}
    detail = asyncio.run(api.get_asset_group_message_task_detail(7))
    assert restrictions(detail) == restrictions(data)
    target, = detail["targets"]
    assert (target["candidate_account_ids"], target["status"], target["skipped_count"]) == ([2], "blocked", 1)
    with closing(sqlite3.connect(joined.path)) as conn, conn:
        assert conn.execute("""SELECT status, send_restricted_until > CURRENT_TIMESTAMP
            FROM account_joined_groups WHERE account_id=1 AND tg_chat_id='123'""").fetchone() == ("active", 1)
        conn.execute("UPDATE tasks SET status='paused' WHERE id=7")
    assert asyncio.run(db.reset_asset_group_message_runtime(7))["ok"]
    assert restrictions(preview(payload)) == restrictions(data)


@pytest.mark.parametrize("code", ["membership.unverified", "group.read_only"])
def test_uncertain_or_group_wide_denial_is_not_an_individual_mute(joined, code):
    if code == "membership.unverified":
        joined.client.get_permissions.return_value = SimpleNamespace(participant=object())
    else:
        joined.entity.default_banned_rights = types.ChatBannedRights(None, send_plain=True)
    _, record, _ = run(joined)
    assert classify_asset_failure(record)["code"] == code
    assert not restrictions(preview(api.AssetGroupMessageTaskPayload(name="offline", account_group_ids=[3])))
    with closing(sqlite3.connect(joined.path)) as conn:
        assert not conn.execute("SELECT 1 FROM account_joined_groups WHERE send_restricted_until IS NOT NULL").fetchone()


@pytest.mark.parametrize("exclude_unsendable", [False, True])
def test_all_restricted_keeps_progress_but_not_candidates_or_out_of_scope_groups(store, exclude_unsendable):
    payload = api.AssetGroupMessageTaskPayload(
        name="offline", account_group_ids=[31, 32], follow_entire_list=True,
        asset_group_message_config={"group_list_id": asyncio.run(create_list()), "exclude_unsendable": exclude_unsendable},
        group_message_config={"templates": ["sample"]},
    )
    task_id = asyncio.run(api.create_asset_group_message_task_route(payload))["id"]
    with closing(sqlite3.connect(store)) as conn, conn:
        conn.execute("""UPDATE account_joined_groups SET send_restricted_until=datetime('now','+1 day')
            WHERE tg_resource_id IN (11,13)""")
        conn.execute("""UPDATE asset_group_message_targets SET status='blocked',skipped_count=2
            WHERE task_id=? AND tg_resource_id=11""", (task_id,))
    data = preview(payload)
    assert (data["total"], data["account_count"], data["unmatched"]) == (1, 1, 1)
    assert [t["group_link"] for t in data["items"]] == [GROUPS[12]]
    assert restrictions(data) == {GROUPS[11]: (GROUPS[11], 2, 0)}
    detail = asyncio.run(api.get_asset_group_message_task_detail(task_id))
    assert restrictions(detail) == restrictions(data)
    targets = {t["group_link"]: t for t in detail["targets"]}
    assert set(targets) == {GROUPS[11], GROUPS[12]}
    assert targets[GROUPS[11]]["candidate_account_ids"] == []
    assert targets[GROUPS[11]]["skipped_count"] == 2
    assert asyncio.run(db.refresh_asset_group_message_targets(task_id))["total"] == 1
    with closing(sqlite3.connect(store)) as conn, conn:
        assert conn.execute("SELECT group_link FROM asset_group_message_targets WHERE task_id=?",
                            (task_id,)).fetchall() == [(GROUPS[12],)]
        conn.execute("""UPDATE account_joined_groups SET send_restricted_until=datetime('now','+1 day')
            WHERE tg_resource_id=12""")
    empty = preview(payload)
    assert (empty["items"], empty["account_count"], empty["unmatched"]) == ([], 0, 2)
    assert not asyncio.run(db.enforce_asset_target_scope(task_id))["ok"]
    assert not asyncio.run(db.refresh_asset_group_message_targets(task_id))["ok"]


def test_exhausted_manual_selection_cannot_fall_back_to_whole_pool(store):
    payload = api.AssetGroupMessageTaskPayload(
        name="offline", account_group_ids=[31], selected_group_links=[GROUPS[11]],
        group_message_config={"templates": ["sample"]},
    )
    task_id = asyncio.run(api.create_asset_group_message_task_route(payload))["id"]
    with closing(sqlite3.connect(store)) as conn, conn:
        conn.execute("""UPDATE account_joined_groups SET send_restricted_until=datetime('now','+1 day')
            WHERE account_id=81 AND tg_resource_id=11""")
    assert not asyncio.run(db.enforce_asset_target_scope(task_id))["ok"]
    assert not asyncio.run(db.refresh_asset_group_message_targets(task_id))["ok"]
    detail = asyncio.run(api.get_asset_group_message_task_detail(task_id))
    assert {t["group_link"] for t in detail["targets"]} <= {GROUPS[11]}


@pytest.mark.parametrize("previously_counted", [False, True])
def test_bulk_join_counts_only_usable_members_without_rejoining_them(store, monkeypatch, previously_counted):
    from app import bulk_join_groups_runtime as bulk

    monkeypatch.setattr(bulk, "DB_PATH", store)
    monkeypatch.setattr(db, "check_bulk_join_groups_quota", AsyncMock(return_value=None))
    with closing(sqlite3.connect(store)) as conn, conn:
        conn.execute("INSERT INTO accounts(id,group_id,phone,status) VALUES(83,32,'+10003','online')")
    task_id = asyncio.run(db.create_bulk_join_groups_task({
        "name": "offline", "account_group_ids": [31, 32], "target_accounts_per_group": 2,
        "targets": [{"tg_resource_id": 11, "group_link": GROUPS[11]}],
    }))["id"]
    if previously_counted:
        assert asyncio.run(bulk._record_preexisting_memberships(task_id))["recorded"] == 2
        assert asyncio.run(db.fetch_bulk_join_groups_progress(task_id))["success"] == 1
    with closing(sqlite3.connect(store)) as conn, conn:
        conn.execute("""UPDATE account_joined_groups SET send_restricted_until=datetime('now','+1 day')
            WHERE account_id=81 AND tg_resource_id=11""")
    # Both new and completed tasks must expose the real shortfall before launch.
    before = asyncio.run(db.fetch_bulk_join_groups_progress(task_id))
    assert (before["joined_accounts"], before["targets"][0]["restricted_account_count"]) == (1, 1)
    for expected in (0 if previously_counted else 1, 0):
        assert asyncio.run(bulk._record_preexisting_memberships(task_id))["recorded"] == expected
        progress = asyncio.run(db.fetch_bulk_join_groups_progress(task_id))
        target, = progress["targets"]
        assert (target["restricted_account_count"], target["success_count"]) == (1, 1)
        assert (progress["joined_accounts"], progress["success"]) == (1, 0)
    assert asyncio.run(db.claim_next_bulk_join_target(task_id, 81)) is None
    assert asyncio.run(db.claim_next_bulk_join_target(task_id, 82)) is None
    assert asyncio.run(db.claim_next_bulk_join_target(task_id, 83))["tg_resource_id"] == 11


def test_resource_list_and_count_filter_by_usable_coverage(store):
    with closing(sqlite3.connect(store)) as conn, conn:
        conn.execute("""UPDATE account_joined_groups SET send_restricted_until=datetime('now','+1 day')
            WHERE tg_resource_id=11 OR (tg_resource_id=13 AND account_id=81)""")
    # 11 has no usable members, 12/13/15 have one, and 14 has two.
    for options, expected in [({}, {11}), ({"joined_coverage_target": 2}, {11, 12, 13, 15})]:
        params = {"exclude_joined_by_account_ids": [81, 82], **options}
        rows = asyncio.run(db.fetch_tg_resources(**params))
        assert {row["id"] for row in rows} == expected
        assert asyncio.run(db.count_tg_resources(**params)) == len(expected)


def test_resume_preserves_counts_for_restricted_groups_without_dispatch(store, monkeypatch):
    monkeypatch.setattr(rt, "DB_PATH", store)
    with closing(sqlite3.connect(store)) as conn, conn:
        conn.execute("UPDATE tasks SET status='paused' WHERE id=42")
        conn.execute("""UPDATE asset_group_message_targets SET send_count=2,status='completed'
                        WHERE task_id=42 AND tg_resource_id=11""")
        conn.execute("""UPDATE asset_group_message_targets SET skipped_count=1,status='blocked'
                        WHERE task_id=42 AND tg_resource_id=13""")
        conn.execute("""UPDATE account_joined_groups SET send_restricted_until=datetime('now','+1 day')
                        WHERE account_id=81 AND tg_resource_id IN (11,13)""")
    assert asyncio.run(db.enforce_asset_target_scope(42))["ok"]
    progress = asyncio.run(db.fetch_asset_group_message_progress(42))
    assert (progress["success"], progress["skipped"]) == (2, 1)
    worker = rt.AssetGroupMessageTaskWorker(42, SimpleNamespace(_workers={}))
    due = asyncio.run(worker._fetch_due_targets(10))
    assert {t["tg_resource_id"] for t in due} == {12, 14}


def test_bulk_join_new_pool_reopens_target_exhausted_by_mute(store, monkeypatch):
    from app import bulk_join_groups_runtime as bulk

    monkeypatch.setattr(bulk, "DB_PATH", store)
    monkeypatch.setattr(db, "check_bulk_join_groups_quota", AsyncMock(return_value=None))
    # 81 is a restricted member of 12; 82 is not a member.
    with closing(sqlite3.connect(store)) as conn, conn:
        conn.execute("""UPDATE account_joined_groups SET send_restricted_until=datetime('now','+1 day')
                        WHERE account_id=81 AND tg_resource_id=12""")
    payload = {"name": "refill", "account_group_ids": [31], "target_accounts_per_group": 1,
               "targets": [{"tg_resource_id": 12, "group_link": GROUPS[12]}]}
    key = asyncio.run(db.create_bulk_join_groups_task(payload))["id"]
    assert asyncio.run(bulk._record_preexisting_memberships(key))["recorded"] == 0
    asyncio.run(db.finalize_unmet_bulk_join_targets(key))
    assert asyncio.run(db.fetch_bulk_join_groups_progress(key))["targets"][0]["error_code"] == "NO_ELIGIBLE_ACCOUNT"
    payload["account_group_ids"] = [31, 32]
    assert asyncio.run(db.update_bulk_join_groups_task(key, payload))["ok"]
    asyncio.run(bulk._record_preexisting_memberships(key))
    assert asyncio.run(db.claim_next_bulk_join_target(key, 81)) is None
    assert asyncio.run(db.claim_next_bulk_join_target(key, 82))["tg_resource_id"] == 12


def test_bulk_join_marked_channel_id_matches_bare_membership_id(store, monkeypatch):
    from app import bulk_join_groups_runtime as bulk

    monkeypatch.setattr(bulk, "DB_PATH", store)
    monkeypatch.setattr(db, "check_bulk_join_groups_quota", AsyncMock(return_value=None))
    with closing(sqlite3.connect(store)) as conn, conn:
        conn.execute("UPDATE tg_resources SET tg_chat_id='-1001234567890' WHERE id=11")
        conn.execute("""UPDATE account_joined_groups SET tg_chat_id='1234567890',
                        send_restricted_until=CASE WHEN account_id=81 THEN datetime('now','+1 day') END
                        WHERE tg_resource_id=11""")
    for ids, uncovered in [([81], True), ([82], False)]:
        rows = asyncio.run(db.fetch_tg_resources(exclude_joined_by_account_ids=ids))
        assert any(t["id"] == 11 for t in rows) == uncovered
    key = asyncio.run(db.create_bulk_join_groups_task({
        "name": "marked", "account_group_ids": [31, 32], "target_accounts_per_group": 2,
        "targets": [{"tg_resource_id": 11, "group_link": GROUPS[11]}],
    }))["id"]
    assert asyncio.run(bulk._record_preexisting_memberships(key))["recorded"] == 1
    target, = asyncio.run(db.fetch_bulk_join_groups_progress(key))["targets"]
    assert (target["restricted_account_count"], target["success_count"]) == (1, 1)
    assert asyncio.run(db.claim_next_bulk_join_target(key, 81)) is None
    assert asyncio.run(db.claim_next_bulk_join_target(key, 82)) is None


def test_migration_backfills_recent_skips_without_reapplying_stale_evidence(store):
    with closing(sqlite3.connect(store)) as conn, conn:
        conn.execute("DROP INDEX idx_joined_group_send_restrictions")
        conn.execute("ALTER TABLE account_joined_groups DROP COLUMN send_restricted_until")
        for rid in (11, 12, 13, 14):
            key = record(conn, rid, status="skipped", delivery="not_sent", error="当前账号在该群被禁言或受限，已跳过")
        conn.execute("UPDATE group_message_send_records SET updated_at=datetime('now','-31 days') WHERE id=?", (key,))
        record(conn, 12)  # later positive evidence, same account and chat
        conn.execute("UPDATE asset_group_message_targets SET tg_chat_id='999' WHERE tg_resource_id=13")
        conn.execute("UPDATE asset_group_message_targets SET tg_chat_id='-1001011' WHERE tg_resource_id=11")
    asyncio.run(db.initialize_database())
    payload = api.AssetGroupMessageTaskPayload(name="old", account_group_ids=[31, 32])
    assert restrictions(preview(payload)) == {GROUPS[11]: (GROUPS[11], 1, 1)}
    with closing(sqlite3.connect(store)) as conn, conn:
        conn.execute("UPDATE account_joined_groups SET send_restricted_until=CURRENT_TIMESTAMP WHERE account_id=81")
    asyncio.run(db.initialize_database())
    assert not restrictions(preview(payload))


def test_deadline_and_verified_restoration_only_apply_to_same_member(joined, monkeypatch):
    deadline = datetime.now(timezone.utc).replace(microsecond=0) + timedelta(hours=6)
    joined.entity.banned_rights = types.ChatBannedRights(deadline, send_plain=True)
    run(joined)
    with closing(sqlite3.connect(joined.path)) as conn, conn:
        value, = conn.execute("SELECT send_restricted_until FROM account_joined_groups WHERE account_id=1 AND tg_chat_id='123'").fetchone()
        assert value == deadline.strftime("%Y-%m-%d %H:%M:%S")
        conn.execute("INSERT INTO tg_resources(id,kind,link,tg_chat_id) VALUES (91,'group','example','123')")
    payload = api.AssetGroupMessageTaskPayload(name="offline", account_group_ids=[3])

    def probe(account, verified):
        monkeypatch.setattr(db, "_telegram_group_snapshot_from_entity", AsyncMock(return_value={
            "tg_group_id": "123", "kind": "group", "can_send_messages": True, "member_verified": verified,
            "send_permission_scope": "none", "send_permission_status": "can_send",
        }))
        assert asyncio.run(db.refresh_tg_resource_from_telegram_entity(91, "example", account, None, None))["ok"]
    probe(2, True)
    probe(1, False)
    assert restrictions(preview(payload))["example"][1:] == (1, 1)
    probe(1, True)
    assert not restrictions(preview(payload))


def test_membership_sync_keeps_personal_restrictions_and_does_not_copy_group_defaults(joined):
    async def dialogs():
        first = types.Channel(123, "Example", types.ChatPhotoEmpty(), None, megagroup=True, username="example")
        second = types.Channel(456, "Second", types.ChatPhotoEmpty(), None, megagroup=True, username="second",
                               default_banned_rights=types.ChatBannedRights(None, send_messages=True))
        for entity in (first, second):
            yield SimpleNamespace(entity=entity)

    joined.entity.banned_rights = types.ChatBannedRights(None, send_plain=True)
    run(joined)
    joined.client.iter_dialogs = dialogs
    assert asyncio.run(db._refresh_account_joined_group_count(1, joined.client, source="manual_sync"))["ok"]
    data = preview(api.AssetGroupMessageTaskPayload(name="offline", account_group_ids=[3]))
    assert restrictions(data) == {"example": ("Example", 1, 1)}
    assert {t["group_link"]: t["candidate_account_ids"] for t in data["items"]} == {"example": [2], "second": [1]}


def test_expiry_and_already_joined_do_not_double_count_existing_coverage(store, monkeypatch):
    from app import bulk_join_groups_runtime as bulk
    monkeypatch.setattr(bulk, "DB_PATH", store)
    monkeypatch.setattr(db, "check_bulk_join_groups_quota", AsyncMock(return_value=None))
    key = asyncio.run(db.create_bulk_join_groups_task({
        "name": "mute", "account_group_ids": [31], "target_accounts_per_group": 1,
        "targets": [{"tg_resource_id": 11, "group_link": GROUPS[11]}],
    }))["id"]
    with closing(sqlite3.connect(store)) as conn, conn:
        tid, = conn.execute("SELECT id FROM bulk_join_group_targets WHERE task_id=?", (key,)).fetchone()
        conn.execute("INSERT INTO bulk_join_group_attempts(task_id,target_id,account_id,status) VALUES(?,?,81,'running')",
                     (key, tid))
        conn.execute("UPDATE account_joined_groups SET send_restricted_until=datetime('now','+1 hour') WHERE account_id=81 AND tg_resource_id=11")
    assert not asyncio.run(db.update_bulk_join_attempt_result(key, tid, 81, "success", error_code="ALREADY_JOINED"))
    assert asyncio.run(db.fetch_bulk_join_groups_progress(key))["joined_accounts"] == 0
    with closing(sqlite3.connect(store)) as conn, conn:
        conn.execute("UPDATE account_joined_groups SET send_restricted_until=datetime('now','-1 second') WHERE account_id=81 AND tg_resource_id=11")
    assert asyncio.run(db.fetch_bulk_join_groups_progress(key))["joined_accounts"] == 1
    assert asyncio.run(bulk._record_preexisting_memberships(key))["recorded"] == 0
    assert asyncio.run(db.fetch_bulk_join_groups_progress(key))["joined_accounts"] == 1


def test_queued_pair_is_rechecked_without_starting_a_second_attempt(joined):
    with closing(sqlite3.connect(joined.path)) as conn, conn:
        conn.execute("UPDATE account_joined_groups SET send_restricted_until=datetime('now','+1 hour') WHERE account_id=1 AND tg_chat_id='123'")
    assert asyncio.run(joined.worker._queued_account_block(9, 1))[0] == "MEMBERSHIP_MUTED"
    assert not asyncio.run(joined.worker._queued_account_block(9, 2))
    assert asyncio.run(joined.worker._choose_account({"id": 9, "current_account_id": 1, "candidate_account_ids": [2]}, set())) == 2
    joined.worker._send_delivery.assert_not_awaited()


def test_newly_joined_but_restricted_is_not_credited_or_rejoined(store, monkeypatch):
    monkeypatch.setattr(db, "check_bulk_join_groups_quota", AsyncMock(return_value=None))
    task_id = asyncio.run(db.create_bulk_join_groups_task({
        "name": "new member", "account_group_ids": [32], "target_accounts_per_group": 1,
        "targets": [{"tg_resource_id": 12, "group_link": GROUPS[12]}],
    }))["id"]
    target_id = asyncio.run(db.claim_next_bulk_join_target(task_id, 82))["id"]
    entity = types.Channel(1012, "Beta", types.ChatPhotoEmpty(), None, megagroup=True, username=GROUPS[12],
                           banned_rights=types.ChatBannedRights(None, send_messages=True))
    asyncio.run(db._record_account_joined_group(82, GROUPS[12], entity))
    assert not asyncio.run(db.update_bulk_join_attempt_result(task_id, target_id, 82, "success", group_entity=entity))
    assert asyncio.run(db.claim_next_bulk_join_target(task_id, 82)) is None
    row, = asyncio.run(db.fetch_bulk_join_groups_progress(task_id))["targets"]
    assert (row["success_count"], row["restricted_account_count"]) == (0, 1)
    result = asyncio.run(api.list_tg_resources(kind="group", exclude_joined_by_account_ids="82", limit=1))
    assert result["total"] == 1 and result["items"][0]["id"] == 12
