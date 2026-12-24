"""Exercise profile edits against a temporary database and a simulated Telegram client."""
import asyncio
from contextlib import closing
from pathlib import Path
import sqlite3
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from telethon.tl.functions.account import UpdateProfileRequest, UpdateUsernameRequest
from telethon.tl.functions.photos import UploadProfilePhotoRequest
from telethon.tl.functions.users import GetFullUserRequest

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app import api, db

AVATAR = "data:image/jpeg;base64,YWJj"


@pytest.fixture
def client(tmp_path, monkeypatch):
    path = tmp_path / "profile.sqlite3"
    monkeypatch.setattr(db, "DB_PATH", path)
    with closing(sqlite3.connect(path)) as conn:
        conn.executescript("""
            CREATE TABLE accounts(id INTEGER PRIMARY KEY, phone, status, display_name, updated_at);
            INSERT INTO accounts VALUES(1, 'fixture', 'online', 'Ada Lovelace', NULL);
            CREATE TABLE event_logs(level, event_type, message, details);
        """)

    me = SimpleNamespace(first_name="Ada", last_name="Lovelace", username="ada_old")
    full = SimpleNamespace(about="Old bio")

    def dispatch(request):
        if isinstance(request, GetFullUserRequest):
            return SimpleNamespace(full_user=full)
        if isinstance(request, UpdateProfileRequest):
            if request.first_name is not None:
                me.first_name = request.first_name
            if request.last_name is not None:
                me.last_name = request.last_name
            if request.about is not None:
                full.about = request.about
        elif isinstance(request, UpdateUsernameRequest):
            me.username = request.username
        elif not isinstance(request, UploadProfilePhotoRequest):
            raise AssertionError(f"Unexpected Telegram request: {request!r}")
        return me

    client = AsyncMock(side_effect=dispatch)
    client.is_connected = Mock(return_value=True)
    client.get_me.return_value = me
    client.download_profile_photo.return_value = None
    client.upload_file.return_value = object()
    monkeypatch.setattr(db, "TELEGRAM_CLIENTS", {1: client})
    return client


@pytest.mark.parametrize("fields", [
    {"bio": "新简介"},
    {"username": "new_user"},
    {"avatar_base64": AVATAR},
    {"bio": "新简介", "avatar_base64": AVATAR},
    {"bio": "新简介", "username": "new_user"},
    {"username": "new_user", "avatar_base64": AVATAR},
    {"bio": "新简介", "username": "new_user", "avatar_base64": AVATAR},
    {"bio": ""},
    {"username": ""},
    {"full_name": "Grace"},
    {"bio": "Old bio", "username": "ada_old"},
    {"full_name": "Ada Lovelace", "username": "ada_old", "bio": "New bio", "avatar_base64": ""},
    {"full_name": "Grace", "username": "grace_new", "bio": "New bio", "avatar_base64": AVATAR},
])
def test_edit_account_profile_only_writes_changed_fields(client, fields):
    result = asyncio.run(api.edit_account_profile(1, api.AccountProfilePayload(**fields)))
    assert result["ok"], result
    name = fields.get("full_name", "Ada Lovelace")
    username = fields.get("username", "ada_old")
    bio = fields.get("bio", "Old bio")
    assert result["profile"]["full_name"] == name
    assert result["profile"]["username"] == username
    assert result["profile"]["bio"] == bio
    with closing(sqlite3.connect(db.DB_PATH)) as conn:
        assert conn.execute("SELECT display_name FROM accounts WHERE id = 1").fetchone() == (name,)

    requests = [call.args[0] for call in client.await_args_list]
    profiles = [(r.first_name, r.last_name, r.about) for r in requests if isinstance(r, UpdateProfileRequest)]
    rename = name != "Ada Lovelace"
    expected = (name if rename else None, "" if rename else None, bio if bio != "Old bio" else None)
    assert profiles == ([expected] if rename or bio != "Old bio" else [])
    usernames = [r.username for r in requests if isinstance(r, UpdateUsernameRequest)]
    assert usernames == ([username] if username != "ada_old" else [])
    photos = [r.file for r in requests if isinstance(r, UploadProfilePhotoRequest)]
    if fields.get("avatar_base64"):
        client.upload_file.assert_awaited_once()
        assert client.upload_file.await_args.args[0] == b"abc"
        assert photos == [client.upload_file.return_value]
    else:
        client.upload_file.assert_not_awaited()
        assert not photos


@pytest.mark.parametrize("fields", [{}, {"full_name": "   ", "bio": "ignored"}])
def test_invalid_profile_edits_do_not_write(client, fields):
    result = asyncio.run(api.edit_account_profile(1, api.AccountProfilePayload(**fields)))
    assert not result["ok"]
    assert all(isinstance(call.args[0], GetFullUserRequest) for call in client.await_args_list)
    client.upload_file.assert_not_awaited()
