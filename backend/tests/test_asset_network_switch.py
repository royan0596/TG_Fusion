"""Offline regression tests for proxy binding rollback and verified switch counts."""
import asyncio
import json
from pathlib import Path
import sqlite3
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app import db, task_runtime as runtime


@pytest.fixture
def network(monkeypatch, tmp_path):
    path = tmp_path / "offline.sqlite3"
    for module in (db, runtime):
        monkeypatch.setattr(module, "DB_PATH", path)
    monkeypatch.setattr(runtime, "TELEGRAM_CLIENTS", {})
    monkeypatch.setattr(runtime, "ASSET_ACCOUNT_NETWORK_LOCKS", {})
    monkeypatch.setattr(runtime, "RUNTIME_DB_ACCESS_LOCK", asyncio.Lock())
    conn = sqlite3.connect(path)
    try:
        conn.executescript(db.SCHEMA)
        conn.execute("INSERT INTO accounts(id, phone) VALUES (1, 'offline')")
        conn.execute("INSERT INTO group_message_send_records(id, task_id) VALUES (2, 3)")
        conn.commit()
        yield conn, runtime.AssetGroupMessageTaskWorker(3, None)
    finally:
        conn.close()


def install_route(monkeypatch, conn, original, result):
    conn.execute("UPDATE accounts SET proxy_id=? WHERE id=1", (original,))
    conn.commit()

    async def rotate(account_id, *args, **kwargs):
        # The real rotation writes the new binding before it attempts to connect.
        conn.execute("UPDATE accounts SET proxy_id=22 WHERE id=?", (account_id,))
        conn.commit()
        return {"ok": True, "new_proxy_id": 22, "old_proxy_id": 11, "old_explicit_proxy_id": original}

    async def connect(account_id, *args, **kwargs):
        if isinstance(result, BaseException):
            raise result
        runtime.TELEGRAM_CLIENTS[account_id] = SimpleNamespace(
            is_connected=lambda: True, get_me=AsyncMock(return_value=result), disconnect=AsyncMock(),
        )
        return {"ok": True}

    probe = AsyncMock(return_value={"ok": False, "proxy_id": 11, "explicit_proxy_id": original})
    monkeypatch.setattr(runtime, "probe_account_effective_proxy", probe)
    monkeypatch.setattr(runtime, "rotate_account_proxy", rotate)
    connect_mock = AsyncMock(side_effect=connect)
    monkeypatch.setattr(runtime, "connect_account", connect_mock)
    return connect_mock


def snapshot(conn):
    return conn.execute("""SELECT a.proxy_id, r.network_switch_count
        FROM accounts a JOIN group_message_send_records r ON r.id=2 WHERE a.id=1""").fetchone()


@pytest.mark.parametrize("original", [11, None], ids=["explicit", "inherited"])
@pytest.mark.parametrize("failure", [ConnectionError, asyncio.CancelledError])
def test_interrupted_switch_restores_original_binding(monkeypatch, network, original, failure):
    conn, worker = network
    connect = install_route(monkeypatch, conn, original, failure("mock interruption"))
    operation = worker._rotate_asset_account_network(1, {"network_switch_limit": 1}, 2)
    if failure is asyncio.CancelledError:
        with pytest.raises(asyncio.CancelledError):
            asyncio.run(operation)
    else:
        try:
            assert asyncio.run(operation) is False
        except ConnectionError:
            pass
    connect.assert_awaited_once()
    assert snapshot(conn) == (original, 0)


@pytest.mark.parametrize("verified", [True, False])
def test_only_a_verified_replacement_counts(monkeypatch, network, verified):
    conn, worker = network
    install_route(monkeypatch, conn, 11, verified)
    assert asyncio.run(worker._rotate_asset_account_network(1, {"network_switch_limit": 1}, 2)) is verified
    assert snapshot(conn) == ((22, 1) if verified else (11, 0))


def test_probe_reconnect_retry_and_reconciliation_do_not_count_as_switches(network):
    conn, worker = network
    phases = ["current_network_health_check", "same_network_reconnect", "preflight_retry", "delivery_reconcile"]

    async def run():
        for phase in phases:
            await worker._append_network_trace(2, {"phase": phase, "ok": True})

    asyncio.run(run())
    raw, = conn.execute("SELECT network_trace FROM group_message_send_records WHERE id=2").fetchone()
    assert [entry["phase"] for entry in json.loads(raw)] == phases
    assert snapshot(conn) == (None, 0)
