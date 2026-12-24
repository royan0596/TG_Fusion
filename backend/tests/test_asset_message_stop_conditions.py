"""Asset group dispatch policy tests. All target and send data stay in tmp_path."""
from __future__ import annotations

import asyncio
from pathlib import Path
import sqlite3
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest


BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app import db as app_db
from app import task_runtime as runtime
from app.asset_message_results import classify_asset_failure


@pytest.fixture
def worker(monkeypatch, tmp_path):
    path = tmp_path / "task.sqlite3"
    monkeypatch.setattr(runtime, "DB_PATH", path)
    monkeypatch.setattr(runtime, "ASSET_ACCOUNT_SEND_LOCKS", {})
    monkeypatch.setattr(app_db, "DB_PATH", path)
    monkeypatch.setattr(app_db, "DATA_DIR", tmp_path)
    with sqlite3.connect(path) as conn:
        conn.executescript(app_db.SCHEMA)
        conn.execute("INSERT INTO tasks(id, name, category, status) VALUES (7,'sample','asset_group_message','running')")
        conn.execute("""INSERT INTO asset_group_message_targets(id,task_id,group_link,candidate_account_ids)
                        VALUES (5,7,'example','[1,2]')""")
        conn.executemany("INSERT INTO asset_group_message_target_accounts(task_id,target_id,account_id) VALUES (7,5,?)", [(1,), (2,)])
    obj = runtime.AssetGroupMessageTaskWorker(7, SimpleNamespace(_workers={}))
    obj.status = "running"
    monkeypatch.setattr(obj, "_render_message", AsyncMock(return_value="demo"))
    monkeypatch.setattr(obj, "_rotate_asset_account_network", AsyncMock(return_value=False))
    monkeypatch.setattr(obj, "_reconnect_asset_account", AsyncMock(return_value=False))
    monkeypatch.setattr(obj, "_mark_resource_availability", AsyncMock())
    monkeypatch.setattr(runtime, "_update_binding", AsyncMock())
    monkeypatch.setattr(runtime, "_log_event", AsyncMock())
    return obj


async def process(worker, config):
    targets = await worker._fetch_due_targets(1)
    assert len(targets) == 1
    await worker._process_target({}, {}, config, targets[0], 0, 0, {}, {})
    return (await worker._fetch_all_targets())[0]


@pytest.mark.parametrize("error,reason", [
    ("未识别错误：已达 join 每日上限 15", "account.join_daily_limit"),
    ("已达 gmsg 每小时上限 6", "account.send_hourly_limit"),
    ("The chat the user tried to join has expired and is not valid anymore", "target.invite_expired"),
    ("RPCError 400: TOPIC_CLOSED", "target.topic_closed"),
    ("CHAT_SEND_PHOTOS_FORBIDDEN", "content.photo"),
    ("CHAT_SEND_MEDIA_FORBIDDEN", "content.media"),
    ("CHAT_SEND_PLAIN_FORBIDDEN", "content.text"),
    ("CHAT_SEND_LINKS_FORBIDDEN", "content.external_link"),
    ("CHAT_SEND_EMBED_LINKS_FORBIDDEN", "content.link_preview"),
])
def test_explicit_failure_ends_only_current_target(worker, monkeypatch, error, reason):
    async def run():
        ids = []
        async def fail(_task, config, record_id, group, account_id, _text):
            ids.append(record_id)
            await worker._handle_send_failure(config, record_id, account_id, error, group=group)

        monkeypatch.setattr(worker, "_send_record", fail)
        target = await process(worker, {})
        assert target["status"] == "blocked"
        assert len(ids) == 1
        assert target["failed_count"] + target["skipped_count"] == 1
        assert not await worker._fetch_due_targets(10)
        assert classify_asset_failure(await worker._fetch_record(ids[0]))["code"] == reason
        worker._mark_resource_availability.assert_not_awaited()
        worker._rotate_asset_account_network.assert_not_awaited()
        worker._reconnect_asset_account.assert_not_awaited()
    asyncio.run(run())


@pytest.mark.parametrize("mode", ["one_pass", "success_goal"])
def test_deleted_delivery_cannot_reenter_queue(worker, monkeypatch, mode):
    async def run():
        async def removed(record_id, *_args):
            await worker._update_record(record_id, "failed", "二次确认：消息已被删除", delivery_status="deleted")
            return False

        async def send(_task, _config, record_id, *_args):
            await worker._update_record(record_id, "sent", "", tg_message_id="41", sent=True)

        monkeypatch.setattr(worker, "_send_record", send)
        monkeypatch.setattr(worker, "_confirm_delivery_after_delay", removed)
        target = await process(worker, {"execution_mode": mode})
        assert target["status"] == "blocked"
        assert target["failed_count"] == 1 and not target["send_count"]
        assert target["blocked_reason_code"] == "DELIVERY_DELETED"
        assert not await worker._fetch_due_targets(10)
        worker._mark_resource_availability.assert_not_awaited()
    asyncio.run(run())


@pytest.mark.parametrize("status,error", [
    ("failed", "TIMEOUT"),
    ("skipped", "当前账号在该群被禁言"),
    ("failed", "未识别错误"),
    ("pending", "FLOOD_WAIT_30"),
    ("sent", ""),
])
def test_one_pass_is_terminal_even_with_more_candidates_or_higher_goal(worker, monkeypatch, status, error):
    async def run():
        ids = []
        async def send(_task, _config, record_id, _group, _account_id, _text):
            ids.append(record_id)
            await worker._update_record(record_id, status, error)

        monkeypatch.setattr(worker, "_send_record", send)
        monkeypatch.setattr(worker, "_confirm_delivery_after_delay", AsyncMock(return_value=True))
        cfg = {"execution_mode": "one_pass", "end_condition": "success_total", "total_success_target": 10}
        target = await process(worker, cfg)
        assert len(ids) == 1
        assert target["status"] == ("completed" if status == "sent" else "blocked")
        assert not await worker._fetch_due_targets(10)
        assert (await worker._fetch_record(ids[0]))["status"] not in {"pending", "sending"}
        assert worker._end_condition_met(await worker._target_progress(cfg), cfg)
        worker._rotate_asset_account_network.assert_not_awaited()
        worker._reconnect_asset_account.assert_not_awaited()
    asyncio.run(run())


def test_one_pass_does_not_stop_when_only_success_quota_was_reached(worker):
    assert not worker._end_condition_met(
        {"total": 2, "success": 1, "complete": 1, "blocked": 0, "actionable": 1},
        {"execution_mode": "one_pass", "total_success_target": 1},
    )


def test_asset_initial_write_waits_for_confirmation(worker, monkeypatch):
    async def run():
        group = {"group_link": "example", "group_name": "group", "asset_group_message_target": True}
        monkeypatch.setattr(runtime, "_ensure_account_runtime_ready", AsyncMock(return_value={"ok": True}))
        monkeypatch.setattr(runtime, "_check_group_message_risk", AsyncMock(return_value={"allow": True}))
        monkeypatch.setattr(runtime, "_record_action", AsyncMock())
        monkeypatch.setitem(runtime.TELEGRAM_CLIENTS, 1, object())
        legacy = runtime.GroupMessageTaskWorker(7, worker.manager)
        for obj, initial in [(worker, "unconfirmed"), (legacy, "confirmed")]:
            group["asset_group_message_target"] = obj is worker
            monkeypatch.setattr(obj, "_resolve_entity", AsyncMock(return_value=object()))
            monkeypatch.setattr(obj, "_send_delivery", AsyncMock(return_value=SimpleNamespace(id=77)))
            rid = await obj._insert_record({}, group, 1, "demo", 0, 0, "pending", "")
            await obj._send_record({}, {}, rid, group, 1, "demo")
            assert (await obj._fetch_record(rid))["delivery_status"] == initial
    asyncio.run(run())


@pytest.mark.parametrize("mode,expected", [("one_pass", 1), ("success_goal", 2)])
def test_content_generation_failures_respect_attempt_limit(worker, monkeypatch, mode, expected):
    async def run():
        monkeypatch.setattr(worker, "_render_message", AsyncMock(side_effect=RuntimeError("template error")))
        monkeypatch.setattr(worker, "_send_record", AsyncMock())
        cfg = {"execution_mode": mode, "transient_retry_limit": 2}
        for _ in range(expected):
            target = await process(worker, cfg)
        assert target["failed_count"] == expected
        assert target["status"] == "blocked"
        assert not await worker._fetch_due_targets(10)
        worker._send_record.assert_not_awaited()
    asyncio.run(run())


def test_one_pass_resume_skips_interrupted_attempt(worker, monkeypatch):
    async def run():
        await worker._set_target_status(5, "running")
        monkeypatch.setattr(worker, "_send_record", AsyncMock())
        target = await process(worker, {"execution_mode": "one_pass"})
        worker._send_record.assert_not_awaited()
        assert target["status"] == "blocked"
        assert not await worker._fetch_due_targets(10)
    asyncio.run(run())


def test_expired_scope_does_not_fall_back_to_full_list(worker, monkeypatch):
    async def run():
        monkeypatch.setattr(runtime, "_load_task", AsyncMock(return_value={"id": 7}))
        monkeypatch.setattr(runtime, "fetch_asset_group_message_config", AsyncMock(return_value={"current_period": 0}))
        monkeypatch.setattr(app_db, "enforce_asset_target_scope", AsyncMock(return_value={"ok": False, "restricted": True, "message": "没有符合条件的群"}), raising=False)
        monkeypatch.setattr(runtime, "refresh_asset_group_message_targets", AsyncMock())
        monkeypatch.setattr(runtime, "_set_task_status_row", AsyncMock())
        monkeypatch.setattr(worker, "_has_snapshot_targets", AsyncMock())
        assert not await worker.start()
        assert worker.status == "failed"
        runtime._set_task_status_row.assert_awaited_once_with(7, "failed")
        worker._has_snapshot_targets.assert_not_awaited()
        runtime.refresh_asset_group_message_targets.assert_not_awaited()
    asyncio.run(run())


def test_recurring_uses_saved_period_and_rechecks_scope_before_each_dispatch(worker, monkeypatch):
    async def run():
        events = []

        async def dispatch(_task, _config, _asset, period):
            events.append(("dispatch", period))

        async def sync(_id, period):
            events.append(("sync", period))

        async def refresh(_id, *, period_index):
            events.append(("refresh", period_index))
            return {"ok": True, "total": 1}

        async def restrict(_id):
            ok = not any(item == ("dispatch", 5) for item in events)
            events.append(("restrict", ok))
            return {"ok": ok, "restricted": True, "message": "没有目标"}

        monkeypatch.setattr(runtime, "_load_task", AsyncMock(return_value={"id": 7}))
        monkeypatch.setattr(runtime, "fetch_asset_group_message_config", AsyncMock(return_value={"current_period": 4}))
        monkeypatch.setattr(runtime, "fetch_group_message_config", AsyncMock(return_value={"schedule_mode": "recurring"}))
        monkeypatch.setattr(worker, "_wait_for_schedule", AsyncMock())
        monkeypatch.setattr(worker, "_within_active_window", lambda c: True)
        monkeypatch.setattr(worker, "_within_end_time", lambda c: len(events) < 16)
        monkeypatch.setattr(worker, "_dispatch_period", dispatch)
        monkeypatch.setattr(worker, "_snapshot_bindings", AsyncMock(return_value=[]))
        monkeypatch.setattr(runtime, "_sync_runtime_bindings", AsyncMock())
        monkeypatch.setattr(runtime, "_set_task_status_row", AsyncMock())
        monkeypatch.setattr(runtime.asyncio, "sleep", AsyncMock())
        monkeypatch.setattr(runtime, "refresh_asset_group_message_targets", refresh)
        monkeypatch.setattr(app_db, "enforce_asset_target_scope", restrict, raising=False)
        monkeypatch.setattr(app_db, "sync_asset_dynamic_lists", sync, raising=False)

        await worker._run()
        assert events == [
            ("dispatch", 4), ("sync", 4), ("refresh", 5), ("restrict", True),
            ("dispatch", 5), ("sync", 5), ("refresh", 6), ("restrict", False),
        ]
        runtime._set_task_status_row.assert_awaited_once_with(7, "failed")
        assert worker.status == "failed"
    asyncio.run(run())


def test_one_pass_dispatch_ends_partial_and_syncs_only_once(worker, monkeypatch):
    async def run():
        async def send(_task, _config, record_id, *_args):
            await worker._update_record(record_id, "failed", "TIMEOUT")

        mock_send = AsyncMock(side_effect=send)
        monkeypatch.setattr(worker, "_send_record", mock_send)
        monkeypatch.setattr(runtime, "_load_task", AsyncMock(return_value={"id": 7}))
        monkeypatch.setattr(runtime, "fetch_asset_group_message_config", AsyncMock(return_value={"execution_mode": "one_pass"}))
        monkeypatch.setattr(runtime, "fetch_group_message_config", AsyncMock(return_value={"schedule_mode": "immediate"}))
        monkeypatch.setattr(runtime, "_set_task_status_row", AsyncMock())
        monkeypatch.setattr(runtime, "_update_task_bindings_status", AsyncMock())
        monkeypatch.setattr(app_db, "sync_asset_dynamic_lists", AsyncMock(), raising=False)
        await asyncio.wait_for(worker._run(), timeout=5)
        assert worker.status == "partial"
        mock_send.assert_awaited_once()
        runtime._set_task_status_row.assert_awaited_once_with(7, "partial")
        app_db.sync_asset_dynamic_lists.assert_awaited_once_with(7, 0)
    asyncio.run(run())


@pytest.mark.parametrize("prior_round,prior_delivery,expected", [(0, "confirmed", "completed"), (0, "uncertain", "blocked"), (1, "uncertain", "completed")])
def test_one_pass_consults_sent_records_after_snapshot_rebuild(worker, monkeypatch, prior_round, prior_delivery, expected):
    async def run():
        row = {"group_link": "example", "group_name": "group"}
        record_id = await worker._insert_record({}, row, 1, "demo", prior_round, 0, "pending", "")
        await worker._update_record(record_id, "sent", "", sent=True, delivery_status=prior_delivery)

        async def send(_task, _config, rid, *_args):
            await worker._update_record(rid, "sent", "", tg_message_id="14", sent=True)

        mock_send = AsyncMock(side_effect=send)
        monkeypatch.setattr(worker, "_send_record", mock_send)
        monkeypatch.setattr(worker, "_confirm_delivery_after_delay", AsyncMock(return_value=True))
        target = await process(worker, {"execution_mode": "one_pass"})
        assert mock_send.await_count == (1 if prior_round != 0 else 0)
        assert target["status"] == expected
        assert not await worker._fetch_due_targets(10)
    asyncio.run(run())


@pytest.mark.parametrize("mode", ["one_pass", "success_goal"])
@pytest.mark.parametrize("error", ["当前账号在该群被禁言", "BANNED FROM SENDING MESSAGES IN SUPERGROUPS"])
def test_account_restriction_switches_to_next_candidate(worker, monkeypatch, mode, error):
    async def run():
        used = []
        async def send(_task, _config, record_id, _group, account_id, _text):
            used.append(account_id)
            if len(used) == 1:
                await worker._update_record(record_id, "skipped", error, delivery_status="not_sent")
            else:
                await worker._update_record(record_id, "sent", "", tg_message_id="42", sent=True)
        monkeypatch.setattr(worker, "_send_record", send)
        monkeypatch.setattr(worker, "_confirm_delivery_after_delay", AsyncMock(return_value=True))
        cfg = {"execution_mode": mode, "end_condition": "per_group_complete", "per_group_send_limit": 1}
        target = await process(worker, cfg)
        assert used == [1, 2]
        assert target["status"] == "completed" and target["send_count"] == 1
        with sqlite3.connect(runtime.DB_PATH) as conn:
            states = conn.execute("SELECT account_id,status FROM asset_group_message_target_accounts WHERE target_id=5 ORDER BY account_id").fetchall()
        assert states[0] == (1, "blocked")
    asyncio.run(run())


def test_queued_block_switches_to_next_candidate(worker, monkeypatch):
    async def run():
        used = []
        await worker._set_target_account_state(5, 1, "blocked", error_code="MEMBERSHIP_MUTED")
        async def send(_task, _config, record_id, _group, account_id, _text):
            used.append(account_id)
            await worker._update_record(record_id, "sent", "", tg_message_id="42", sent=True)
        monkeypatch.setattr(worker, "_send_record", send)
        monkeypatch.setattr(worker, "_confirm_delivery_after_delay", AsyncMock(return_value=True))
        target = await process(worker, {"execution_mode": "one_pass"})
        assert used == [2] and target["status"] == "completed"
    asyncio.run(run())


@pytest.mark.parametrize("error", [
    "当前账号在该群被禁言或受限，已跳过",
    "BANNED FROM SENDING MESSAGES IN SUPERGROUPS",
])
def test_one_pass_account_restriction_tries_other_joined_candidate(worker, monkeypatch, error):
    async def run():
        accounts = []
        async def send(_task, _config, record_id, _group, account_id, _text):
            accounts.append(account_id)
            if account_id == 1:
                await worker._update_record(record_id, "skipped", error, delivery_status="not_sent")
            else:
                await worker._update_record(record_id, "sent", "", tg_message_id="41", sent=True)
        monkeypatch.setattr(worker, "_send_record", send)
        monkeypatch.setattr(worker, "_confirm_delivery_after_delay", AsyncMock(return_value=True))
        target = await process(worker, {"execution_mode": "one_pass"})
        assert accounts == [1, 2]
        assert target["status"] == "completed"
        assert target["send_count"] == 1
    asyncio.run(run())


def test_platform_rejection_records_non_delivery_and_switches_candidate(worker, monkeypatch):
    async def run():
        accounts = []
        async def send(_task, config, record_id, group, account_id, _text):
            accounts.append(account_id)
            if account_id == 1:
                await worker._handle_send_failure(
                    config, record_id, account_id, "BANNED FROM SENDING MESSAGES IN SUPERGROUPS", group=group,
                )
            else:
                await worker._update_record(record_id, "sent", "", tg_message_id="41", sent=True)
        monkeypatch.setattr(worker, "_send_record", send)
        monkeypatch.setattr(worker, "_confirm_delivery_after_delay", AsyncMock(return_value=True))
        target = await process(worker, {"execution_mode": "goal"})
        assert accounts == [1, 2]
        assert target["status"] in {"completed", "cooling", "pending"}
        assert target["send_count"] == 1
        async with runtime._runtime_db() as conn:
            rows = await (await conn.execute("SELECT account_id, status, delivery_status FROM group_message_send_records WHERE task_id=7 ORDER BY id")).fetchall()
            assert tuple(rows[0]) == (1, "failed", "not_sent")
    asyncio.run(run())



@pytest.mark.parametrize("error", [
    "BANNED FROM SENDING MESSAGES IN SUPERGROUPS/CHANNELS",
    "PHONE_NUMBER_BANNED",
])
def test_explicit_platform_account_denial_switches_candidate(worker, monkeypatch, error):
    async def run():
        accounts = []
        async def send(_task, config, record_id, group, account_id, _text):
            accounts.append(account_id)
            if account_id == 1:
                await worker._handle_send_failure(config, record_id, account_id, error, group=group)
            else:
                await worker._update_record(record_id, "sent", "", tg_message_id="41", sent=True)
        monkeypatch.setattr(worker, "_send_record", send)
        monkeypatch.setattr(worker, "_confirm_delivery_after_delay", AsyncMock(return_value=True))
        target = await process(worker, {"execution_mode": "one_pass"})
        assert accounts == [1, 2]
        assert target["status"] == "completed"
        assert target["send_count"] == 1
    asyncio.run(run())
