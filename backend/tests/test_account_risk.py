"""Account warnings use only temporary databases, including migration and acknowledgements."""
import asyncio
from contextlib import closing
from pathlib import Path
import sqlite3
import sys

import aiosqlite
import pytest
from pydantic import ValidationError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import account_risk as risk, api, db


@pytest.fixture
def local(tmp_path, monkeypatch):
    path = tmp_path / "accounts.sqlite3"
    monkeypatch.setattr(db, "DB_PATH", path)
    monkeypatch.setattr(db, "DATA_DIR", tmp_path)
    monkeypatch.setattr(db, "TELEGRAM_CLIENTS", {})
    with closing(sqlite3.connect(path)) as conn:
        conn.executescript(db.SCHEMA)
        conn.executescript("""DROP TRIGGER account_risk_remove;
            DROP TABLE account_risk_events;
            INSERT INTO accounts(id,status,phone) VALUES(1,'offline','a'),(2,'frozen','b'),(3,'offline','c');
            INSERT INTO tasks(id,name,category,status) VALUES(44,'offline','asset_group_message','partial');""")
    return path


def record(path, rid, account, message, status="failed"):
    with closing(sqlite3.connect(path)) as conn:
        conn.execute("""INSERT INTO group_message_send_records
            (id,account_id,task_id,error_message,status,updated_at,group_link)
            VALUES (?,?,44,?,?,?,?)""", (rid, account, message, status, f"2026-12-18 03:29:{rid:02d}", f"group{rid}"))
        conn.commit()


def run(coro):
    return asyncio.run(coro)


def listing():
    return {row["id"]: row for row in run(api.list_accounts())["items"]}


def ack(account, version):
    endpoint, = [r.endpoint for r in api.router.routes
                 if r.path == "/api/accounts/{account_id}/risk/acknowledge" and "POST" in r.methods]
    return run(endpoint(account, api.AccountRiskAcknowledgement(version=version)))


def capture(path, rid, code):
    async def work():
        async with aiosqlite.connect(path) as conn:
            await risk.capture(conn, rid, 44, code)
            await conn.commit()
    run(work())


def test_legacy_warning_is_idempotent_and_persists_after_task_reset(local):
    record(local, 1, 1, "账号被 Telegram 限制在超级群/频道发言，需要降低发送频率或等待限制解除")
    record(local, 2, 1, "You're banned from sending messages in supergroups/channels")
    record(local, 3, 2, "PEER_FLOOD extra-data")
    record(local, 4, 3, "USER_BANNED_IN_CHANNEL")
    record(local, 5, 3, "FROZEN_METHOD_INVALID", status="sent")
    record(local, 6, 99, "PEER_FLOOD")
    run(db.initialize_database())
    first = listing()
    warning = first[1]["account_risk"]
    assert warning["level"] == "review" and warning["record_id"] == 2
    assert warning["detected_at"] == "2026-12-18 03:29:02"
    assert first[2]["account_risk"]["level"] == "restricted" and first[2]["status"] == "frozen"
    assert "extra-data" not in str(first[2]["account_risk"])
    assert first[3]["account_risk"] is None
    run(db.initialize_database())
    assert listing()[1]["account_risk"] == warning
    with closing(sqlite3.connect(local)) as conn:
        assert conn.execute("SELECT COUNT(*) FROM account_risk_events").fetchone()[0] == 3
        assert conn.execute("SELECT COUNT(*) FROM group_message_send_records").fetchone()[0] == 6
        conn.execute("DELETE FROM group_message_send_records")
        conn.commit()
    assert listing()[1]["account_risk"] == warning


def test_acknowledgement_guard_rearm_and_preserve_status(local):
    record(local, 1, 1, "PEER_FLOOD")
    run(db.initialize_database())
    original = listing()[1]["account_risk"]
    assert not ack(2, original["version"])["ok"]
    record(local, 2, 1, "限制在超级群/频道发言")
    capture(local, 2, "SUPERGROUP_SEND_REVIEW")
    newer = listing()[1]["account_risk"]
    assert newer["level"] == "restricted" and newer["version"] > original["version"]
    assert not ack(1, original["version"])["ok"]
    assert ack(1, newer["version"])["ok"]
    assert not ack(1, newer["version"])["ok"]
    run(db.initialize_database())
    capture(local, 2, "SUPERGROUP_SEND_REVIEW")
    assert listing()[1]["account_risk"] is None
    record(local, 3, 1, "USER_RESTRICTED")
    capture(local, 3, "USER_RESTRICTED")
    new = listing()[1]
    assert new["account_risk"]["version"] > newer["version"]
    assert new["account_risk"]["code"] == "USER_RESTRICTED" and new["status"] == "offline"
    with closing(sqlite3.connect(local)) as conn:
        assert conn.execute("SELECT status FROM tasks WHERE id=44").fetchone()[0] == "partial"
        assert conn.execute("SELECT COUNT(*) FROM action_counters").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM account_risk_events WHERE acknowledged_at IS NOT NULL").fetchone()[0] == 2


def test_account_deletion_cleans_up_only_its_warnings(local):
    for i in range(1, 4):
        record(local, i, i, "USER_RESTRICTED")
    run(db.initialize_database())
    run(db.delete_account(1))
    run(db.bulk_delete_accounts([2]))
    with closing(sqlite3.connect(local)) as conn:
        assert conn.execute("SELECT account_id FROM account_risk_events").fetchall() == [(3,)]


@pytest.mark.parametrize("message", [
    "AUTH_KEY_UNREGISTERED", "SESSION_REVOKED", "SESSION_PASSWORD_NEEDED", "账号未登录",
    "账号已被 Telegram 冻结/封禁/限制，已自动标记账号为冻结状态，停止派单",
    "CHAT_RESTRICTED", "CHAT_SEND_LINKS_FORBIDDEN", "CHANNEL_PRIVATE", "USER_BANNED_IN_CHANNEL",
    "账号在该群被禁言或受限", "SLOWMODE_WAIT_20", "FLOOD_WAIT_30", "PEER_FLOODING",
    "NETWORK_ERROR", "已达 join 每日上限 15", "已达 gmsg 每日上限 20", "EDIT_UNCERTAIN_HOLD",
    "账号连续两次编辑未确认", "USER_DEACTIVATED", "Too many requests", "账号被该群封禁",
])
def test_ambiguous_or_unrelated_errors_not_promoted(message):
    assert not risk.classify(message)


@pytest.mark.parametrize("bad", ["1", 1.1, None, True])
def test_no_coercion_of_revision(bad):
    with pytest.raises(ValidationError):
        api.AccountRiskAcknowledgement(version=bad)


def test_account_or_version_limits_are_handled_before_sql():
    for account, version in [(0, 1), (1, -1), (1, 2**63), (2**63, 1)]:
        assert not ack(account, version)["ok"]
