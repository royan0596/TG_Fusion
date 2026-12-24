"""Offline checks for saved group warnings after photo-to-text fallback."""
import asyncio
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app import db


PHASE = "photo_text_fallback"
TRACE = json.dumps([{"phase": PHASE, "message": "private", "proxy_id": 9}])


@pytest.fixture
def store(tmp_path, monkeypatch):
    path = tmp_path / "fallback.sqlite3"
    monkeypatch.setattr(db, "DB_PATH", path)
    monkeypatch.setattr(db, "DATA_DIR", tmp_path)
    asyncio.run(db.initialize_database())
    with closing(sqlite3.connect(path)) as conn:
        with conn:
            conn.execute("INSERT INTO tasks(id,name,category,status) VALUES(42,'local','asset_group_message','partial')")
            conn.execute("INSERT INTO asset_group_message_task_configs(task_id) VALUES(42)")
            conn.execute("INSERT INTO tg_resources(id,kind,link) VALUES(1,'group','offline')")
            conn.execute("""INSERT INTO asset_group_message_targets(task_id,group_link,tg_resource_id,status,send_count)
                            VALUES(42,'offline',1,'completed',1)""")
        yield conn


def record(conn, *, status="sent", delivery="confirmed", error="", trace=TRACE, period=0):
    with conn:
        return conn.execute("""INSERT INTO group_message_send_records(
             task_id,group_link,round_index,status,delivery_status,error_message,network_trace)
             VALUES(42,'offline',?,?,?,?,?)""", (period, status, delivery, error, trace)).lastrowid


def sync():
    asyncio.run(db.sync_asset_dynamic_lists(42, 0))


def result():
    item, = asyncio.run(db.fetch_asset_group_message_task_detail(42))["group_results"]
    return item


def policies():
    return asyncio.run(db.fetch_tg_resource_manual_policies(1))


def test_phase_exposed_without_internal_fields(store):
    record(store)
    item, = asyncio.run(db.fetch_group_message_records(42))
    assert item["network_trace"] == [{"phase": PHASE}]
    assert (item["status"], item["delivery_status"], item["network_switch_count"]) == ("sent", "confirmed", 0)


def test_confirmed_fallback_keeps_success_and_one_photo_warning(store):
    rid = record(store)
    raw = store.execute("SELECT * FROM group_message_send_records").fetchall()
    before = result()
    sync()
    sync()
    assert result() == before
    assert before["outcome"] == "confirmed" and not before["reasons"]
    assert (before["attempts"], before["confirmed_count"], before["fail_count"]) == (1, 1, 0)
    assert store.execute("SELECT * FROM group_message_send_records").fetchall() == raw
    warning, = policies()
    assert (warning["rule_key"], warning["origin"], warning["action"]) == ("content.photo", "auto", "warn")
    assert warning["source_record_id"] == rid and warning["expires_at"]


@pytest.mark.parametrize("error,code,keys", [
    ("CHAT_SEND_LINKS_FORBIDDEN", "content.external_link", {"content.photo", "content.external_link"}),
    ("PEER_FLOOD", "account.restricted", {"content.photo"}),
    ("CHAT_SEND_PHOTOS_FORBIDDEN", "content.photo", {"content.photo"}),
])
def test_text_failure_keeps_real_cause_without_double_count(store, error, code, keys):
    record(store, status="failed", delivery="not_sent", error=error)
    sync()
    summary = result()
    assert summary["outcome"] == "failed" and summary["attempts"] == summary["fail_count"] == 1
    reason, = summary["reasons"]
    assert reason["code"] == code
    assert {item["rule_key"] for item in policies()} == keys


@pytest.mark.parametrize("origin,enabled", [("manual", 1), ("auto", 0)])
def test_manual_and_dismissed_warnings_unchanged(store, origin, enabled):
    with store:
        store.execute("""INSERT INTO tg_resource_manual_policies(
            resource_id,account_id,rule_key,action,note,source_record_id,origin,enabled)
            VALUES(1,0,'content.photo','exclude','reviewed',0,?,?)""", (origin, enabled))
    before = store.execute("SELECT * FROM tg_resource_manual_policies").fetchall()
    record(store)
    sync()
    assert store.execute("SELECT * FROM tg_resource_manual_policies").fetchall() == before


def test_other_periods_bad_traces_and_unrelated_events_are_ignored(store):
    record(store, period=1)
    for trace in ("broken", "[" * 1500 + "]" * 1500, '{"phase":"photo_text_fallback"}',
                  '[null,1,{"message":"photo_text_fallback"},{"phase":"network_switch"}]', "[]"):
        record(store, trace=trace)
    sync()
    assert not policies()
