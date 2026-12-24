"""Offline checks for membership and quotas on asset messages."""
import asyncio
from pathlib import Path
import sqlite3
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from telethon import types, errors
from telethon.tl.custom.participantpermissions import ParticipantPermissions

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import db, task_runtime as rt
from app.asset_message_results import classify_asset_failure


@pytest.fixture
def case(tmp_path, monkeypatch):
    path = tmp_path / "isolated.sqlite3"
    monkeypatch.setattr(rt, "DB_PATH", path)
    monkeypatch.setattr(db, "DB_PATH", path)
    monkeypatch.setattr(db, "DATA_DIR", tmp_path)
    with sqlite3.connect(path) as conn:
        conn.executescript(db.SCHEMA)
        conn.execute("INSERT INTO tasks(id,name,category,status) VALUES(7,'offline','asset_group_message','running')")
        conn.execute("INSERT INTO account_groups(id,name,risk_policy) VALUES(3,'test','demo')")
        conn.execute("INSERT INTO accounts(id,group_id,phone) VALUES(1,3,'+10001')")
        conn.execute("INSERT INTO risk_templates(key,name,join_day,gmsg_day) VALUES('demo','demo',15,100)")
        conn.execute("""INSERT INTO asset_group_message_targets(id,task_id,group_link,tg_chat_id,candidate_account_ids)
                           VALUES(9,7,'example','123','[1,2]')""")
        conn.executemany("INSERT INTO asset_group_message_target_accounts(task_id,target_id,account_id) VALUES(7,9,?)",[(1,),(2,)])
        conn.executemany("INSERT INTO action_counters(account_id,kind) VALUES(1,'join')",[()]*15)
    entity=types.Channel(123,"Example",types.ChatPhotoEmpty(),None,megagroup=True)
    p=types.ChannelParticipant(1,None)
    client=SimpleNamespace(get_entity=AsyncMock(return_value=entity),
                           get_permissions=AsyncMock(return_value=ParticipantPermissions(p,False)),
                           get_messages=AsyncMock(return_value=SimpleNamespace(empty=False)),
                           is_connected=lambda:True)
    monkeypatch.setattr(rt,"TELEGRAM_CLIENTS",{1:client})
    monkeypatch.setattr(rt,"ASSET_ACCOUNT_SEND_LOCKS",{})
    monkeypatch.setattr(rt,"_ensure_account_runtime_ready",AsyncMock(return_value={"ok":True}))
    monkeypatch.setattr(rt,"_update_binding",AsyncMock())
    monkeypatch.setattr(rt,"_log_event",AsyncMock())
    monkeypatch.setattr(rt,"handle_group_verification",AsyncMock())
    monkeypatch.setattr(rt,"inspect_group_send_permission",AsyncMock(return_value={"known":True,"can_send_messages":True}))
    monkeypatch.setattr(rt.TaskWorker,"_join_group",AsyncMock(return_value=entity))
    monkeypatch.setattr(rt,"mark_account_joined_group_left_best_effort",AsyncMock(return_value={"updated":0}))
    monkeypatch.setattr(rt,"mark_tg_resource_availability",AsyncMock())
    worker=rt.AssetGroupMessageTaskWorker(7,SimpleNamespace(_workers={}))
    worker.status="running"
    worker._send_delivery=AsyncMock(return_value=SimpleNamespace(id=66))
    worker._render_message=AsyncMock(return_value="test")
    worker._rotate_asset_account_network=AsyncMock()
    worker._reconnect_asset_account=AsyncMock()
    return SimpleNamespace(path=path,client=client,worker=worker,entity=entity)


def run(case, config=None, *, one_pass=True):
    async def process():
        target=(await case.worker._fetch_all_targets())[0]
        await case.worker._process_target({}, config or {}, {"execution_mode":"one_pass" if one_pass else "goal",
            "end_condition":"per_group_complete","per_group_send_limit":1,"delivery_check_delay_seconds":1},target,0,0,{}, {})
        return (await case.worker._fetch_all_targets())[0]
    target=asyncio.run(asyncio.wait_for(process(),timeout=6))
    with sqlite3.connect(case.path) as conn:
        conn.row_factory=sqlite3.Row
        records=[dict(r) for r in conn.execute("SELECT * FROM group_message_send_records")]
        counts=dict(conn.execute("SELECT kind,count(*) FROM action_counters GROUP BY kind"))
    # A confirmed per-account non-delivery now tries the next candidate.
    # This offline fixture wires only account 1, so account 2 may record a failed connection.
    assert 1 <= len(records) <= 2
    rt.TaskWorker._join_group.assert_not_awaited()
    rt.handle_group_verification.assert_not_awaited()
    case.worker._rotate_asset_account_network.assert_not_awaited()
    case.worker._reconnect_asset_account.assert_not_awaited()
    return target,records[0],counts


@pytest.mark.parametrize("strategy",["auto_join","skip",None])
def test_exhausted_join_budget_does_not_block_members(case,strategy):
    target,record,counts=run(case,{"not_in_group_strategy":strategy,"delivery_mode":"forward"})
    assert counts=={"join":15,"gmsg":1}
    assert (target["status"],record["status"],record["delivery_status"])==("completed","sent","confirmed")
    case.client.get_permissions.assert_awaited_once_with(case.entity,"me")
    case.worker._send_delivery.assert_awaited_once()


def test_unused_join_budget_stays_unused(case):
    with sqlite3.connect(case.path) as conn:
        conn.execute("DELETE FROM action_counters")
    _,record,counts=run(case,{"not_in_group_strategy":"auto_join"})
    assert record["status"]=="sent" and counts=={"gmsg":1}


@pytest.mark.parametrize("issue,code",[
    ("left","membership.not_joined"),("not_participant","membership.not_joined"),
    ("empty","membership.unverified"),("network","membership.unverified"),
    ("muted","membership.muted"),("readonly","group.read_only"),
    ("changed","target.identity_changed"),("user","target.not_group"),
    ("no_rights","membership.unverified"),("channel","group.read_only"),
])
def test_no_send_without_positive_membership_and_permission(case,issue,code):
    if issue=="left":
        case.client.get_permissions.return_value=ParticipantPermissions(types.ChannelParticipantLeft(types.PeerUser(1)),False)
    elif issue=="empty": case.client.get_permissions.return_value=None
    elif issue=="not_participant": case.client.get_permissions.side_effect=errors.UserNotParticipantError(None)
    elif issue=="network": case.client.get_permissions.side_effect=TimeoutError()
    elif issue=="muted": case.entity.banned_rights=types.ChatBannedRights(None,send_messages=True)
    elif issue=="readonly": case.entity.default_banned_rights=types.ChatBannedRights(None,send_plain=True)
    elif issue=="changed": case.entity.id=456
    elif issue=="user": case.client.get_entity.return_value=types.User(123)
    elif issue=="no_rights": case.client.get_permissions.return_value=SimpleNamespace(participant=object())
    elif issue=="channel": case.entity.broadcast=True;case.entity.megagroup=False
    target,record,counts=run(case,{"not_in_group_strategy":"skip"},one_pass=False)
    if code=="membership.muted":
        # Muting is account-specific: retry another candidate before stopping this group.
        assert target["status"] in {"cooling","blocked"} and target["skipped_count"]==1
    else:
        assert target["status"]=="blocked" and target["skipped_count"]==1
    assert record["status"]=="skipped" and record["delivery_status"]=="not_sent"
    assert classify_asset_failure(record)["code"]==code
    assert counts=={"join":15}
    case.worker._send_delivery.assert_not_awaited()
    rt.mark_tg_resource_availability.assert_not_awaited()
    if code!="membership.not_joined":rt.mark_account_joined_group_left_best_effort.assert_not_awaited()


def test_message_quota_is_independent(case):
    with sqlite3.connect(case.path) as conn:
        conn.execute("UPDATE risk_templates SET gmsg_day=1")
        conn.execute("INSERT INTO action_counters(account_id,kind) VALUES(1,'gmsg')")
    _,record,counts=run(case,{"not_in_group_strategy":"auto_join"})
    assert "gmsg" in record["error_message"] and record["status"]=="failed"
    assert counts=={"join":15,"gmsg":1}
    case.worker._send_delivery.assert_not_awaited()


def test_basic_group_membership_checked(case):
    case.client.get_entity.return_value=types.Chat(123,"Example",types.ChatPhotoEmpty(),5,None,1)
    case.client.get_permissions.return_value=ParticipantPermissions(types.ChatParticipant(1,2,None),True)
    _,record,counts=run(case)
    assert record["delivery_status"]=="confirmed" and counts=={"join":15,"gmsg":1}
    case.client.get_permissions.assert_awaited_once()


@pytest.mark.parametrize("target", ["+private_invite", "joinchat/private_invite", "tg://chat/123"])
def test_private_group_uses_id_without_importing_invite(case, target):
    async def check():
        result = await case.worker._resolve_entity(
            case.client, 1, {"group_link": target, "tg_chat_id": "123"}, {"not_in_group_strategy": "auto_join"}
        )
        assert result is case.entity
        assert isinstance(case.client.get_entity.await_args.args[0], types.PeerChannel)
        case.client.get_permissions.assert_awaited_once_with(case.entity, "me")
        rt.TaskWorker._join_group.assert_not_awaited()
        rt.handle_group_verification.assert_not_awaited()
    asyncio.run(check())


def test_delivery_readback_does_not_join_or_replace_result_if_lookup_fails(case):
    case.client.get_entity.side_effect = [case.entity, TimeoutError()]
    target, record, counts = run(case, {"not_in_group_strategy": "auto_join"})
    assert target["status"] == "completed"
    assert record["status"] == "sent" and record["delivery_status"] == "uncertain"
    case.client.get_permissions.assert_awaited_once()
    assert counts == {"join": 15, "gmsg": 1}


def test_inaccessible_forward_source_does_not_mark_target_as_left(case):
    assert not case.worker._has_asset_membership_loss_signal(
        {"asset_group_message_target": True}, "找不到频道消息，可能已删除或账号无权访问"
    )
