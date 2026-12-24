"""Offline checks for the public subset of network history in group message records."""
import asyncio
import json
from pathlib import Path
import sqlite3
import sys

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app import db


@pytest.fixture
def records(monkeypatch, tmp_path):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "records.sqlite3")
    conn = sqlite3.connect(db.DB_PATH)
    try:
        conn.executescript(db.SCHEMA)
        yield conn
    finally:
        conn.close()


def test_trace_only_returns_known_phases_and_preserves_retries(records):
    phases = [
        "current_network_health_check", "same_network_reconnect", "preflight_retry",
        "network_switch", "preflight_retry", "network_switch_exhausted",
        "post_send_bookkeeping", "delivery_reconcile",
    ]
    trace = [
        {"phase": phase, "message": "internal-only", "proxy_id": 12, "ok": True,
         "details": {"endpoint": "internal-only"}}
        for phase in phases
    ]
    trace.extend([None, 42, [], "network_switch", {}, {"phase": []},
                  {"phase": {}}, {"phase": "internal-only"}, {"phase": "preflight_retry extra"}])
    records.execute(
        "INSERT INTO group_message_send_records(task_id,network_switch_count,network_trace) VALUES (1,1,?)",
        (json.dumps(trace),),
    )
    records.execute("INSERT INTO group_message_send_records(task_id) VALUES (2)")
    records.commit()

    item, = asyncio.run(db.fetch_group_message_records(1))
    assert item["network_trace"] == [{"phase": phase} for phase in phases]
    assert item["network_switch_count"] == 1
    empty, same = asyncio.run(db.fetch_group_message_records())
    assert empty["network_trace"] == []
    assert same == item
    assert "internal-only" not in json.dumps(same)
    stored = records.execute("SELECT network_trace FROM group_message_send_records WHERE task_id=1").fetchone()[0]
    assert json.loads(stored) == trace


@pytest.mark.parametrize(
    "raw", ["", "null", "{}", "42", "[broken", "[null,{},false]", "[" * 1500 + "]" * 1500],
    ids=["empty", "null", "object", "number", "malformed", "invalid_entries", "excess_depth"],
)
def test_invalid_trace_yields_empty_array(records, raw):
    records.execute("INSERT INTO group_message_send_records(task_id,network_trace) VALUES (1,?)", (raw,))
    records.commit()
    item, = asyncio.run(db.fetch_group_message_records())
    assert item["network_trace"] == []
