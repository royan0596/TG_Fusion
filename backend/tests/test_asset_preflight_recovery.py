"""Only reads before delivery may be retried. All sends and client calls are simulated."""
import asyncio
import json
import sqlite3
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from test_asset_joined_only import case, rt


@pytest.fixture(params=["goal", "one_pass"])
def sender(case, request, monkeypatch):
    case.mode = request.param
    # Use the real delivery handler, including the forward source lookup.
    del case.worker._send_delivery
    case.client.send_message = AsyncMock(return_value=SimpleNamespace(id=66))
    case.client.forward_messages = AsyncMock(return_value=SimpleNamespace(id=66))
    case.worker._rotate_asset_account_network.return_value = True
    case.worker._reconnect_asset_account.return_value = True
    monkeypatch.setattr(rt, "connect_account", AsyncMock(return_value={"ok": False, "message": "offline"}))
    monkeypatch.setattr(rt.asyncio, "sleep", AsyncMock())
    # This fixture models one sender; failover has dedicated scheduling tests.
    with sqlite3.connect(case.path) as conn:
        conn.execute("UPDATE asset_group_message_targets SET candidate_account_ids='[1]' WHERE task_id=7")
        conn.execute("DELETE FROM asset_group_message_target_accounts WHERE task_id=7 AND account_id<>1")
    return case


def run(sender, *, strategy="cooldown", limit=None, forward=False, inline=False):
    config = {"execution_mode": sender.mode, "end_condition": "per_group_complete",
              "per_group_send_limit": 1, "network_failure_strategy": strategy,
              "delivery_check_delay_seconds": 1}
    if limit is not None:
        config["transient_retry_limit"] = limit
    content = {"delivery_mode": "forward", "forward_message_url": "https://t.me/source/88"} if forward else {}

    if inline:
        content = {"delivery_mode": "inline", "inline_bot_username": "catalog_bot", "inline_result_index": 1}

    async def process():
        target, = await sender.worker._fetch_all_targets()
        await sender.worker._process_target({}, content, config, target, 0, 0, {}, {})
        return (await sender.worker._fetch_all_targets())[0]

    target = asyncio.run(asyncio.wait_for(process(), timeout=5))
    with sqlite3.connect(sender.path) as conn:
        conn.row_factory = sqlite3.Row
        records = [dict(row) for row in conn.execute("SELECT * FROM group_message_send_records")]
        counters = dict(conn.execute("SELECT kind,count(*) FROM action_counters GROUP BY kind"))
    assert len(records) == 1, [(r["account_id"], r["status"]) for r in records]
    record = records[0]
    assert record["account_id"] == 1
    assert counters["join"] == 15
    assert all(call.args[0] == 1 for call in rt._ensure_account_runtime_ready.await_args_list)
    rt.TaskWorker._join_group.assert_not_awaited()
    rt.handle_group_verification.assert_not_awaited()
    if strategy == "cooldown":
        sender.worker._rotate_asset_account_network.assert_not_awaited()
    retries = [event for event in json.loads(record["network_trace"] or "[]")
               if event.get("phase") == "preflight_retry"]
    return target, record, retries


def assert_recovered(target, record, retries):
    assert (target["status"], target["send_count"], target["failed_count"]) == ("completed", 1, 0)
    assert (record["status"], record["delivery_status"]) == ("sent", "confirmed")
    assert retries


@pytest.mark.parametrize("strategy", ["cooldown", "rotate_known_healthy"])
def test_permission_timeout_retries_same_account_before_send(sender, strategy):
    method = sender.client.get_permissions
    method.side_effect = [TimeoutError(), method.return_value]
    result = run(sender, strategy=strategy)
    assert method.await_count == 2
    assert_recovered(*result)
    sender.worker._rotate_asset_account_network.assert_not_awaited()
    sender.client.send_message.assert_awaited_once_with(sender.entity, "test")
    rt.mark_account_joined_group_left_best_effort.assert_not_awaited()


@pytest.mark.parametrize("limit", [1, 2, None])
def test_timeout_exhaustion_stops_at_limit_including_first_call(sender, limit):
    sender.client.get_permissions.side_effect = TimeoutError()
    target, record, retries = run(sender, limit=limit)
    assert sender.client.get_permissions.await_count == (limit or 3)
    assert target["status"] == "blocked"
    assert record["delivery_status"] == "not_sent"
    if limit != 1:
        assert retries
    sender.client.send_message.assert_not_awaited()
    rt.mark_account_joined_group_left_best_effort.assert_not_awaited()
    rt.mark_tg_resource_availability.assert_not_awaited()


def test_rotation_can_only_happen_after_same_node_retry(sender):
    method = sender.client.get_permissions
    method.side_effect = [TimeoutError(), TimeoutError(), method.return_value]
    attempts_at_rotation = []

    async def rotate(*_args, **_kwargs):
        attempts_at_rotation.append(method.await_count)
        return True

    sender.worker._rotate_asset_account_network.side_effect = rotate
    assert_recovered(*run(sender, strategy="rotate_known_healthy"))
    assert attempts_at_rotation == [2]
    sender.client.send_message.assert_awaited_once()


def test_restricted_account_is_not_a_preflight_network_error(sender):
    from telethon import types
    sender.entity.banned_rights = types.ChatBannedRights(None, send_messages=True)
    target, record, retries = run(sender, strategy="rotate_known_healthy")
    assert (target["status"], record["status"], record["delivery_status"]) == ("blocked", "skipped", "not_sent")
    assert not retries
    sender.client.get_permissions.assert_awaited_once()
    sender.client.send_message.assert_not_awaited()
    sender.worker._rotate_asset_account_network.assert_not_awaited()
    sender.worker._reconnect_asset_account.assert_not_awaited()


def test_connect_network_failure_can_recover_before_any_delivery(sender):
    rt.TELEGRAM_CLIENTS.clear()
    connections = []

    async def connect(account_id, *_args, **_kwargs):
        connections.append(account_id)
        if len(connections) == 1:
            return {"ok": False, "message": "Connection timed out"}
        rt.TELEGRAM_CLIENTS[account_id] = sender.client
        return {"ok": True}

    rt.connect_account.side_effect = connect
    sender.worker._reconnect_asset_account.side_effect = connect
    assert_recovered(*run(sender))
    assert connections == [1, 1]
    sender.client.send_message.assert_awaited_once()


def test_forward_source_read_can_retry_but_only_forward_once(sender):
    source = SimpleNamespace(id=88)
    sender.client.get_messages.side_effect = [TimeoutError(), source, SimpleNamespace(empty=False)]
    assert_recovered(*run(sender, forward=True))
    sender.client.forward_messages.assert_awaited_once_with(sender.entity, source)
    sender.client.send_message.assert_not_awaited()
    assert [call.kwargs["ids"] for call in sender.client.get_messages.await_args_list] == [88, 88, 66]


@pytest.mark.parametrize("forward", [False, True])
def test_network_timeout_after_delivery_started_never_resends(sender, forward):
    operation = sender.client.forward_messages if forward else sender.client.send_message
    operation.side_effect = TimeoutError("request timed out")
    target, record, retries = run(sender, strategy="rotate_known_healthy", forward=forward)
    operation.assert_awaited_once()
    assert not retries
    assert record["delivery_status"] == "uncertain"
    assert target["status"] == "blocked"
    assert not target["send_count"]


def test_timeout_then_permission_denial_ends_recovery(sender):
    from telethon import errors
    sender.client.get_permissions.side_effect = [TimeoutError(), errors.UserNotParticipantError(None)]
    target, record, retries = run(sender, strategy="rotate_known_healthy")
    assert sender.client.get_permissions.await_count == 2
    assert retries and record["delivery_status"] == "not_sent"
    assert target["status"] == "blocked"
    sender.client.send_message.assert_not_awaited()
    sender.worker._rotate_asset_account_network.assert_not_awaited()


def test_first_entity_lookup_timeout_repeats_permission_check_before_delivery(sender):
    sender.client.get_entity.side_effect = [TimeoutError(), sender.entity, sender.entity]
    assert_recovered(*run(sender))
    sender.client.get_permissions.assert_awaited_once_with(sender.entity, "me")
    sender.client.send_message.assert_awaited_once()


def test_delivery_readback_timeout_does_not_restart_preflight(sender):
    sender.client.get_messages.side_effect = TimeoutError()
    target, record, retries = run(sender, strategy="rotate_known_healthy")
    assert record["delivery_status"] == "uncertain"
    assert target["status"] == "completed"
    assert not retries
    sender.client.get_permissions.assert_awaited_once()
    sender.client.send_message.assert_awaited_once()
    sender.worker._rotate_asset_account_network.assert_not_awaited()


def test_incomplete_member_response_does_not_trigger_proxy_switch(sender):
    method = sender.client.get_permissions
    method.side_effect = [None, SimpleNamespace(participant=None), method.return_value]
    result = run(sender, strategy="rotate_known_healthy")
    assert_recovered(*result)
    assert method.await_count == 3
    sender.client.send_message.assert_awaited_once()
    sender.worker._rotate_asset_account_network.assert_not_awaited()


def test_inline_query_can_recover_before_click(sender):
    click = AsyncMock(return_value=SimpleNamespace(id=66))
    sender.client.inline_query = AsyncMock(side_effect=[TimeoutError(), [SimpleNamespace(click=click)]])
    assert_recovered(*run(sender, inline=True))
    assert sender.client.inline_query.await_count == 2
    click.assert_awaited_once_with(sender.entity)
    sender.client.send_message.assert_not_awaited()


def test_trace_retains_nine_retries_after_ten_attempts(sender):
    sender.client.get_permissions.side_effect = TimeoutError()

    async def rotate(account_id, _policy, record_id):
        for _ in range(3):
            await sender.worker._append_network_trace(record_id, {"phase": "network_switch", "ok": False})
        return False

    sender.worker._rotate_asset_account_network.side_effect = rotate
    target, record, retries = run(sender, strategy="rotate_known_healthy", limit=10)
    assert sender.client.get_permissions.await_count == 10
    assert [entry["attempt"] for entry in retries] == list(range(2, 11))
    assert not record["network_switch_count"]
    assert (target["status"], record["delivery_status"]) == ("blocked", "not_sent")
    sender.worker._rotate_asset_account_network.assert_awaited_once()
    sender.client.send_message.assert_not_awaited()


@pytest.mark.parametrize("denial", ["已达 gmsg 每日上限 15", "账号处于隔离/冷启动模板，禁止写操作"])
def test_account_risk_denial_prevents_send_and_recovery(sender, denial):
    rt._ensure_account_runtime_ready.return_value = {
        "ok": False, "status": "risk_blocked", "message": denial,
    }
    target, record, retries = run(sender, strategy="rotate_known_healthy")
    assert (target["status"], record["status"]) == ("blocked", "failed")
    assert not retries
    rt._ensure_account_runtime_ready.assert_awaited_once()
    rt.connect_account.assert_not_awaited()
    sender.client.get_permissions.assert_not_awaited()
    sender.client.send_message.assert_not_awaited()
    sender.worker._rotate_asset_account_network.assert_not_awaited()


def test_risk_denial_after_timeout_halts_preflight(sender):
    sender.client.get_permissions.side_effect = TimeoutError()
    rt._ensure_account_runtime_ready.side_effect = [
        {"ok": True, "status": "ready"},
        {"ok": False, "status": "risk_blocked", "message": "账号处于隔离/冷启动模板，禁止写操作"},
    ]
    target, record, retries = run(sender, strategy="rotate_known_healthy")
    assert (target["status"], record["status"], record["delivery_status"]) == ("blocked", "failed", "not_sent")
    assert [event["attempt"] for event in retries] == [2]
    assert rt._ensure_account_runtime_ready.await_count == 2
    sender.client.get_permissions.assert_awaited_once_with(sender.entity, "me")
    sender.client.send_message.assert_not_awaited()
    sender.worker._rotate_asset_account_network.assert_not_awaited()
