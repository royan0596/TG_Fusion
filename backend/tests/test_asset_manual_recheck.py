"""Recheck originals using an isolated database and a simulated read-only client."""
import asyncio
import json
from pathlib import Path
import sqlite3
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import app
from app import db, api, asset_reconcile


@pytest.fixture
def case(tmp_path, monkeypatch):
    path = tmp_path / "recheck.sqlite3"
    monkeypatch.setattr(db, "DB_PATH", path)
    monkeypatch.setattr(db, "DATA_DIR", tmp_path)
    monkeypatch.setattr(db, "connect_account", AsyncMock(side_effect=AssertionError("offline only")))
    asyncio.run(db.initialize_database())
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    trace = [{"phase": "edit_expected", "chat_id": "123", "body_sha256": "private"},
             {"phase": "preflight_retry"}, {"phase": "account_hold", "message": "private"},
             {"phase": "edit_timings", "stage": "edit", "upload_ms": 11, "upload_percent": 100, "edit_ms": 43,
              "total_ms": 54, "error_type": "TimeoutError", "extra": "private"}]
    with conn:
        conn.execute("INSERT INTO accounts(id,phone,status) VALUES(1,'fixture','online')")
        conn.execute("INSERT INTO tasks(id,category,status,name) VALUES(7,'asset_group_message','partial','demo')")
        conn.execute("""INSERT INTO asset_group_message_task_configs(task_id,current_period,end_condition)
                     VALUES(7,2,'per_group_complete')""")
        conn.execute("""INSERT INTO group_message_task_configs(task_id,greeting_enabled,greeting_text)
                     VALUES(7,1,'hello')""")
        conn.execute("""INSERT INTO asset_group_message_targets(
                        task_id,id,group_link,tg_chat_id,status,failed_count,blocked_reason_code,candidate_account_ids)
                        VALUES(7,5,'sample','123','blocked',1,'DELIVERY_UNCERTAIN','[1]')""")
        conn.execute("""INSERT INTO group_message_send_records(id,task_id,account_id,group_link,message_text,status,
                     error_message,tg_message_id,delivery_status,round_index,network_trace)
                     VALUES (11,7,1,'sample','topic','failed','timeout','66','uncertain',2,?)""",
                     (json.dumps(trace),))
        conn.execute("""INSERT INTO group_message_delivery_checks(task_id,record_id,check_index,status,message)
                        VALUES(7,11,1,'unavailable','old check')""")
        conn.execute("INSERT INTO action_counters(account_id,kind) VALUES(1,'gmsg')")
        conn.execute("INSERT INTO asset_group_lists(id,name,mode,source_task_id) VALUES(1,'auto','dynamic',7)")
        conn.execute("INSERT INTO asset_group_lists(id,name,mode,source_task_id) VALUES(2,'fixed','fixed',7)")
    client = SimpleNamespace(is_connected=lambda: True)
    monkeypatch.setattr(db, "TELEGRAM_CLIENTS", {1: client})
    methods = SimpleNamespace(expected_from_record=Mock(return_value={"chat_id": "123"}),
                              read_original=AsyncMock(return_value=("confirmed", "正文已确认")))
    monkeypatch.setattr(app, "asset_reconcile", methods, raising=False)
    try:
        yield SimpleNamespace(conn=conn, client=client, methods=methods, trace=trace)
    finally:
        conn.close()
        db.connect_account.assert_not_awaited()


def dispatch(task_id=7, record_id=11):
    path = "/api/tasks/asset-group-message/{task_id}/records/{record_id}/recheck"
    route, = [r for r in api.router.routes if r.path == path and "POST" in r.methods]
    assert not route.body_field
    return route.endpoint(task_id, record_id)


def one(case, table):
    return dict(case.conn.execute("SELECT * FROM " + table).fetchone())


def test_edit_timing_projection_has_no_private_fields(case):
    row, = asyncio.run(db.fetch_group_message_records(7))
    assert row["network_trace"] == [{"phase": "preflight_retry"}]
    assert row["edit_timings"] == {k: case.trace[-1][k] for k in (
        "stage", "upload_ms", "edit_ms", "total_ms", "error_type", "upload_percent")}
    assert "暂停" in row["account_hold"] and "private" not in json.dumps(row)
    bad = [{"phase": "edit_timings", "stage": ["private"], "error_type": "private",
            "upload_percent": 101, "total_ms": True, "edit_ms": -1, "upload_ms": "1111"}]
    with case.conn:
        case.conn.execute("UPDATE group_message_send_records SET network_trace=?", (json.dumps(bad),))
    row, = asyncio.run(db.fetch_group_message_records(7))
    assert not row.get("edit_timings") and not row.get("account_hold")


@pytest.mark.parametrize("counted", [True, False])
def test_confirmation_does_not_double_count_or_duplicate_actions(case, counted):
    if counted:
        with case.conn:
            case.conn.execute("UPDATE group_message_send_records SET status='sent',error_message=''")
            case.conn.execute("""UPDATE asset_group_message_targets SET status='completed',
                                send_count=1,failed_count=0,blocked_reason_code=''""")
    actions = one(case, "action_counters")
    result = asyncio.run(dispatch())
    assert result["ok"] and result["status"] == "confirmed"
    row = one(case, "group_message_send_records")
    assert (row["status"], row["delivery_status"], row["tg_message_id"]) == ("sent","confirmed","66")
    assert json.loads(row["network_trace"])[:len(case.trace)] == case.trace
    target = one(case, "asset_group_message_targets")
    assert (target["status"],target["send_count"],target["failed_count"]) == ("completed",1,0)
    assert target["next_send_at"] is None and not target["blocked_reason_code"]
    original, config, chat_id = case.methods.expected_from_record.call_args.args
    assert config["greeting_text"] == "hello" and chat_id == "123" and original["network_trace"]
    case.methods.read_original.assert_awaited_once_with(case.client, "123", "66", {"chat_id":"123"})
    assert [tuple(r) for r in case.conn.execute("SELECT list_id,group_link FROM asset_group_list_members")] == [(1,"sample")]
    asyncio.run(dispatch())
    assert case.methods.read_original.await_count == 1
    assert one(case, "asset_group_message_targets") == target
    assert one(case, "action_counters") == actions
    checks = case.conn.execute("SELECT * FROM group_message_delivery_checks ORDER BY check_index").fetchall()
    assert len(checks)==2 and checks[0]["message"]=="old check" and checks[1]["status"]=="exists"


@pytest.mark.parametrize("outcome", ["deleted","edit_failed","uncertain"])
def test_nonconfirmation_never_requeues(case, outcome):
    with case.conn:
        case.conn.execute("UPDATE group_message_send_records SET status='sent',error_message=''")
        case.conn.execute("UPDATE asset_group_message_targets SET status='completed',send_count=1,failed_count=0")
    case.methods.read_original.return_value = (outcome, "复查结果")
    assert asyncio.run(dispatch())["status"] == outcome
    target = one(case, "asset_group_message_targets")
    assert target["next_send_at"] is None
    assert one(case, "group_message_send_records")["delivery_status"] == outcome
    if outcome == "uncertain":
        assert (target["status"],target["send_count"],target["failed_count"]) == ("completed",1,0)
    else:
        assert (target["status"],target["send_count"],target["failed_count"]) == ("blocked",0,1)
    assert not case.conn.execute("SELECT * FROM asset_group_list_members").fetchall()


@pytest.mark.parametrize("sql", [
    "UPDATE tasks SET status='running'",
    "UPDATE tasks SET category='group_message'",
    "UPDATE group_message_send_records SET round_index=1, network_trace='[]'",
    "UPDATE group_message_send_records SET tg_message_id='bad'",
    "UPDATE group_message_send_records SET status='sending'",
    "UPDATE group_message_send_records SET delivery_status='not_sent'",
    "UPDATE asset_group_message_targets SET tg_chat_id='999'",
    "DELETE FROM asset_group_message_targets",
])
def test_invalid_or_historical_context_does_not_query(case, sql):
    with case.conn:
        case.conn.execute(sql)
    before = one(case, "group_message_send_records")
    assert not asyncio.run(dispatch())["ok"]
    case.methods.read_original.assert_not_awaited()
    assert one(case, "group_message_send_records") == before


def test_offline_and_unknown_expectation(case):
    db.TELEGRAM_CLIENTS.clear()
    assert not asyncio.run(dispatch())["ok"]
    db.TELEGRAM_CLIENTS[1] = case.client
    case.methods.expected_from_record.return_value = {}
    assert not asyncio.run(dispatch())["ok"]
    case.methods.read_original.assert_not_awaited()


def test_only_one_read_while_busy_and_never_overwrite_task_restarted_mid_read(case):
    async def run():
        started = asyncio.Event()
        release = asyncio.Event()

        async def read(*_):
            started.set()
            await release.wait()
            return "confirmed", "确认"

        case.methods.read_original.side_effect = read
        task = asyncio.create_task(dispatch())
        await asyncio.wait_for(started.wait(), 2)
        try:
            assert not (await asyncio.wait_for(dispatch(),1))["ok"]
            with case.conn:
                case.conn.execute("UPDATE tasks SET status='running'")
        finally:
            release.set()
        assert not (await task)["ok"]
        case.methods.read_original.assert_awaited_once()
    asyncio.run(run())
    assert one(case, "group_message_send_records")["delivery_status"] == "uncertain"
    assert one(case, "asset_group_message_targets")["send_count"] == 0


@pytest.mark.parametrize("change,allowed", [
    (None,True),
    ("UPDATE group_message_task_configs SET updated_at='2099-01-01 00:00:00'",False),
    ("UPDATE group_message_send_records SET message_text=printf('%04000d',1)",False),
    ("UPDATE asset_group_message_targets SET created_at='2099-01-01 00:00:00'",False),
])
def test_legacy_direct_greeting_requires_unchanged_snapshot(case, change, allowed):
    case.methods.expected_from_record = asset_reconcile.expected_from_record
    with case.conn:
        case.conn.execute("""UPDATE group_message_send_records SET network_trace='[]',
                           error_message='问候语已发送，编辑结果待核实'""")
        if change:
            case.conn.execute(change)
    assert asyncio.run(dispatch())["ok"] is allowed
    assert case.methods.read_original.await_count == int(allowed)


def test_old_round_with_immutable_original_chat_changes_only_its_record(case):
    reconcile = asset_reconcile
    case.methods.expected_from_record = reconcile.expected_from_record
    evidence = reconcile.expected_edit("123", "topic","hello","",peer_id=-1000000000123)
    with case.conn:
        case.conn.execute("UPDATE group_message_send_records SET round_index=1,network_trace=?",
                          (json.dumps([evidence]),))
        case.conn.execute("UPDATE asset_group_message_targets SET tg_chat_id='987'")
        case.conn.execute("INSERT INTO asset_group_list_members VALUES(1,'old','old','987')")
    before = one(case, "asset_group_message_targets")
    assert asyncio.run(dispatch())["status"] == "confirmed"
    assert one(case,"group_message_send_records")["delivery_status"] == "confirmed"
    assert one(case,"asset_group_message_targets") == before
    assert one(case,"asset_group_list_members")["group_link"] == "old"
    case.methods.read_original.assert_awaited_once_with(case.client,"123","66",evidence)


def test_later_deliveries_not_reassigned_to_previous_account(case):
    with case.conn:
        case.conn.execute("""INSERT INTO group_message_send_records(
            task_id,account_id,group_link,message_text,status,tg_message_id,delivery_status,round_index)
            VALUES(7,2,'sample','followup','sent','66','confirmed',2)""")
        case.conn.execute("""UPDATE asset_group_message_targets SET status='completed',send_count=1,
                            current_account_id=2,blocked_reason_code=''""")
    result = asyncio.run(dispatch())
    assert result["ok"] and result["status"] == "confirmed"
    target = one(case, "asset_group_message_targets")
    assert target["status"] == "completed" and target["current_account_id"] == 2


def test_dynamic_list_failure_rolls_back_every_related_write(case,monkeypatch):
    from app import asset_group_lists
    initial = one(case,"group_message_send_records")
    target = one(case,"asset_group_message_targets")
    monkeypatch.setattr(asset_group_lists, "sync_dynamic", AsyncMock(side_effect=sqlite3.OperationalError("busy")))
    assert not asyncio.run(dispatch())["ok"]
    assert one(case,"group_message_send_records") == initial
    assert one(case,"asset_group_message_targets") == target
    assert case.conn.execute("SELECT count(*) FROM group_message_delivery_checks").fetchone()[0] == 1


def test_duplicate_evidence_with_same_account_and_message_id_is_not_counted_twice(case):
    with case.conn:
        case.conn.execute("""INSERT INTO group_message_send_records(
               task_id,account_id,group_link,status,tg_message_id,delivery_status,round_index)
               VALUES(7,1,'sample','sent','66','confirmed',2)""")
        case.conn.execute("UPDATE asset_group_message_targets SET status='completed',send_count=1")
    assert asyncio.run(dispatch())["status"] == "confirmed"
    assert one(case, "asset_group_message_targets")["send_count"] == 1


def test_real_legacy_read_verifies_original_outgoing_text(case,monkeypatch):
    from telethon import types
    monkeypatch.setattr(app, "asset_reconcile", asset_reconcile)
    with case.conn:
        case.conn.execute("""UPDATE group_message_send_records SET network_trace='[]',
                          error_message='问候语已发送，编辑结果待核实'""")
    entity = types.Channel(123, "local", types.ChatPhotoEmpty(), None, megagroup=True)
    case.client.get_entity = AsyncMock(return_value=entity)
    case.client.get_messages = AsyncMock(return_value=SimpleNamespace(
        id=66, out=True, peer_id=types.PeerChannel(123), message="topic", media=None))
    assert asyncio.run(dispatch())["status"] == "confirmed"
    case.client.get_messages.assert_awaited_once_with(entity, ids=66)


@pytest.mark.parametrize("mode", ["one_pass", "goal"])
def test_followup_confirmation_cannot_requeue_interrupted_target(case,mode):
    with case.conn:
        case.conn.execute("UPDATE asset_group_message_task_configs SET execution_mode=?,per_group_send_limit=2",(mode,))
        case.conn.execute("UPDATE asset_group_message_targets SET status='running',blocked_reason_code=''")
    assert asyncio.run(dispatch())["status"] == "confirmed"
    assert one(case, "asset_group_message_targets")["status"] == ("completed" if mode == "one_pass" else "blocked")

