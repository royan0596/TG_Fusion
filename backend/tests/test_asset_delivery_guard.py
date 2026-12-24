"""No repeated submissions after ambiguous transport errors or interruptions."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from test_asset_joined_only import case, rt


@pytest.fixture
def guarded(case, monkeypatch):
    del case.worker._send_delivery
    case.client.send_message = AsyncMock(return_value=SimpleNamespace(id=67))
    case.client.send_file = AsyncMock(return_value=SimpleNamespace(id=66))
    monkeypatch.setattr(rt.asyncio, "sleep", AsyncMock())
    monkeypatch.setattr(rt, "connect_account", AsyncMock(return_value={"ok": False}))
    return case


async def dispatch(worker, config=None, period=0):
    policy = {"execution_mode": "goal", "end_condition": "per_group_complete",
              "network_failure_strategy": "rotate_known_healthy", "per_group_send_limit": 1}
    target, = await worker._fetch_all_targets()
    await worker._process_target({}, config or {}, policy, target, period, 0, {}, {})
    target, = await worker._fetch_all_targets()
    return target


@pytest.mark.parametrize("status,delivery,expected", [
    ("failed", "uncertain", "blocked"), ("sending", "sending", "blocked"),
    ("sent", "unconfirmed", "blocked"), ("sent", "confirmed", "completed"),
    ("failed", "deleted", "blocked"),
])
def test_resume_does_not_repeat_a_possible_delivery(guarded, status, delivery, expected):
    async def run():
        worker = guarded.worker
        group = {"group_link": "example", "group_name": "isolated"}
        rid = await worker._insert_record({}, group, 1, "test", 0, 0, "pending", "")
        await worker._update_record(rid, status, "", delivery_status=delivery)
        target = await dispatch(worker)
        assert target["status"] == expected
        assert target["send_count"] == int(expected == "completed")
        guarded.client.send_message.assert_not_awaited()
        worker._rotate_asset_account_network.assert_not_awaited()
    asyncio.run(run())


def test_separate_period_is_independent(guarded):
    async def run():
        worker = guarded.worker
        rid = await worker._insert_record({}, {"group_link": "example", "group_name": "isolated"}, 1, "", 0, 0, "pending", "")
        await worker._update_record(rid, "failed", "", delivery_status="uncertain")
        target = await dispatch(worker, period=1)
        assert target["send_count"] == 1
        guarded.client.send_message.assert_awaited_once()
    asyncio.run(run())


def test_successful_media_then_body_timeout_keeps_media_id_and_does_not_repeat(guarded, tmp_path):
    photo = tmp_path / "photo.jpg"
    photo.write_bytes(b"offline")
    worker = guarded.worker
    worker._render_message.return_value = "x" * 1025
    guarded.client.send_message.side_effect = TimeoutError()
    target = asyncio.run(dispatch(worker, {"attachment": {"path": str(photo)}}))
    rec = asyncio.run(worker._fetch_record(1))
    assert target["status"] == "blocked" and not target["send_count"]
    assert rec["delivery_status"] == "uncertain" and rec["tg_message_id"] == "66"
    assert "附件" in rec["error_message"]
    guarded.client.send_file.assert_awaited_once()
    guarded.client.send_message.assert_awaited_once()


def test_local_risk_check_stops_target_without_fallback(guarded, monkeypatch):
    risk = AsyncMock(return_value={"allow": False, "reason": "账号风控拒绝"})
    monkeypatch.setattr(rt, "_check_group_message_risk", risk)
    assert asyncio.run(dispatch(guarded.worker))["status"] == "blocked"
    risk.assert_awaited_once()
    guarded.client.send_message.assert_not_awaited()
    guarded.worker._rotate_asset_account_network.assert_not_awaited()


def test_quota_after_recorded_send_is_not_lost_on_write_failure(guarded):
    worker = guarded.worker
    original_update = worker._update_record

    async def update(record_id, status, *args, **kwargs):
        if status == "sent":
            raise RuntimeError("database is locked")
        await original_update(record_id, status, *args, **kwargs)

    worker._update_record = update
    target = asyncio.run(dispatch(worker))
    assert target["status"] == "blocked"
    guarded.client.send_message.assert_awaited_once()
    assert asyncio.run(worker._fetch_record(1))["delivery_status"] == "uncertain"

