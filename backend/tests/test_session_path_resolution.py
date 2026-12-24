from __future__ import annotations

import asyncio
import sys
import types
from pathlib import Path

import pytest
import aiosqlite


BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app import db


async def _create_account_event_schema(db_path: Path) -> None:
    async with aiosqlite.connect(db_path) as conn:
        await conn.execute("CREATE TABLE accounts (id INTEGER PRIMARY KEY, phone TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'offline')")
        await conn.execute("CREATE TABLE event_logs (id INTEGER PRIMARY KEY AUTOINCREMENT, level TEXT NOT NULL DEFAULT 'info', event_type TEXT NOT NULL DEFAULT 'event', message TEXT NOT NULL DEFAULT '', details TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)")
        await conn.commit()


def test_resolve_runtime_session_file_uses_settings_session_dir_for_relative_path(monkeypatch, tmp_path):
    session_dir = tmp_path / "sessions"

    async def fake_fetch_settings():
        return {"session_dir": str(session_dir)}

    monkeypatch.setattr(db, "fetch_settings", fake_fetch_settings)

    resolved = asyncio.run(db._resolve_runtime_session_file("phone.session"))

    assert resolved == session_dir / "phone.session"


def test_resolve_runtime_session_file_preserves_absolute_path(monkeypatch, tmp_path):
    session_file = tmp_path / "absolute.session"

    async def fail_fetch_settings():
        raise AssertionError("absolute session paths must not read settings.session_dir")

    monkeypatch.setattr(db, "fetch_settings", fail_fetch_settings)

    resolved = asyncio.run(db._resolve_runtime_session_file(str(session_file)))

    assert resolved == session_file


def test_create_telegram_client_uses_resolved_relative_session_for_ensure_and_client(monkeypatch, tmp_path):
    session_dir = tmp_path / "sessions"
    session_dir.mkdir()
    session_file = session_dir / "phone.session"
    session_file.write_bytes(b"")
    calls: dict[str, object] = {}

    async def fake_fetch_settings():
        return {"session_dir": str(session_dir)}

    async def fake_ensure_compatible(path: Path) -> bool:
        calls["ensure_path"] = path
        return False

    class FakeTelegramClient:
        def __init__(self, *, session: str, **kwargs):
            calls["client_session"] = session
            calls["client_kwargs"] = kwargs

    monkeypatch.setattr(db, "fetch_settings", fake_fetch_settings)
    monkeypatch.setattr(db, "_ensure_telethon_session_compatible", fake_ensure_compatible)
    monkeypatch.setattr(db, "_telethon_connection_candidates", lambda proxy=None: [object])
    monkeypatch.setattr(
        db,
        "_build_telethon_client_kwargs",
        lambda *, api_id, api_hash, environment, proxy, connection_type: {"api_id": api_id, "api_hash": api_hash},
    )
    monkeypatch.setitem(sys.modules, "telethon", types.SimpleNamespace(TelegramClient=FakeTelegramClient))

    client = asyncio.run(
        db._create_telegram_client(
            {
                "session_path": "phone.session",
                "profile": {"api_id": "2040", "api_hash": "hash"},
            }
        )
    )

    assert isinstance(client, FakeTelegramClient)
    assert calls["ensure_path"] == session_file
    assert calls["client_session"] == str(session_file.with_suffix(""))


def test_create_telegram_client_reports_missing_resolved_relative_session(monkeypatch, tmp_path):
    session_dir = tmp_path / "sessions"

    async def fake_fetch_settings():
        return {"session_dir": str(session_dir)}

    monkeypatch.setattr(db, "fetch_settings", fake_fetch_settings)
    monkeypatch.setitem(sys.modules, "telethon", types.SimpleNamespace(TelegramClient=object))

    with pytest.raises(RuntimeError, match="Session 文件不存在"):
        asyncio.run(
            db._create_telegram_client(
                {
                    "session_path": "missing.session",
                    "profile": {"api_id": "2040", "api_hash": "hash"},
                }
            )
        )


def test_harden_account_session_resets_only_other_authorizations(monkeypatch, tmp_path):
    db_path = tmp_path / "db.sqlite3"
    asyncio.run(_create_account_event_schema(db_path))

    class GetAuthorizationsRequest:
        pass

    class ResetAuthorizationRequest:
        def __init__(self, hash):
            self.hash = hash

    class FakeClient:
        def __init__(self):
            self.reset_hashes: list[int] = []

        def is_connected(self):
            return True

        async def __call__(self, request):
            if isinstance(request, GetAuthorizationsRequest):
                return types.SimpleNamespace(
                    authorizations=[
                        types.SimpleNamespace(current=True, hash=111),
                        types.SimpleNamespace(current=False, hash=222),
                        types.SimpleNamespace(current=False, hash=333),
                    ]
                )
            if isinstance(request, ResetAuthorizationRequest):
                self.reset_hashes.append(request.hash)
                return True
            raise AssertionError(f"unexpected request {request!r}")

    fake_client = FakeClient()
    monkeypatch.setattr(db, "DB_PATH", db_path)
    monkeypatch.setattr(db, "TELEGRAM_CLIENTS", {1: fake_client})
    monkeypatch.setitem(sys.modules, "telethon", types.ModuleType("telethon"))
    monkeypatch.setitem(sys.modules, "telethon.tl", types.ModuleType("telethon.tl"))
    monkeypatch.setitem(sys.modules, "telethon.tl.functions", types.ModuleType("telethon.tl.functions"))
    monkeypatch.setitem(
        sys.modules,
        "telethon.tl.functions.account",
        types.SimpleNamespace(GetAuthorizationsRequest=GetAuthorizationsRequest, ResetAuthorizationRequest=ResetAuthorizationRequest),
    )

    async def run_test():
        async with aiosqlite.connect(db_path) as conn:
            await conn.execute("INSERT INTO accounts(id, phone, status) VALUES (1, '+100', 'online')")
            await conn.commit()
        return await db.harden_account_session(1)

    result = asyncio.run(run_test())

    assert result["ok"] is True
    assert result["terminated"] == 2
    assert fake_client.reset_hashes == [222, 333]


def test_harden_account_session_logs_missing_account(monkeypatch, tmp_path):
    db_path = tmp_path / "db.sqlite3"
    asyncio.run(_create_account_event_schema(db_path))
    monkeypatch.setattr(db, "DB_PATH", db_path)
    monkeypatch.setattr(db, "TELEGRAM_CLIENTS", {})

    result = asyncio.run(db.harden_account_session(404))

    assert result == {"ok": False, "account_id": 404, "terminated": 0, "message": "账号不存在"}

    async def read_event_type():
        async with aiosqlite.connect(db_path) as conn:
            cursor = await conn.execute("SELECT level, event_type, details FROM event_logs")
            row = await cursor.fetchone()
            await cursor.close()
            return row

    row = asyncio.run(read_event_type())
    assert row is not None
    assert row[0] == "error"
    assert row[1] == "account_session_harden_failed"
    assert '"reason": "not_found"' in row[2]
