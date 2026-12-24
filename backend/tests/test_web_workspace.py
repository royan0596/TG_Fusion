"""Exercise the private web service entirely in process, with empty temporary directories."""

import asyncio
import base64
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import secrets
import sqlite3
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from web_workspace import FILENAME, MAX_BYTES, create_app


API = "/api/web/workspace"
PASSWORD = secrets.token_urlsafe(24)
EMPTY = {"revision": 0, "drafts": [], "assets": []}
STAMP = "2026-12-22T08:05:00.000Z"
DRAFT = {
    "id": "draft_1", "name": "社群活动", "kind": "group", "targets": ["测试社区"],
    "content": "", "destination": "", "confirmed": False, "startAt": "",
    "hours": 24, "budget": 20, "updatedAt": STAMP,
}
ASSET = {"id": "a-2", "name": "素材", "kind": "template", "content": "活动说明", "updatedAt": STAMP}


def request(app, path=API, *, method="GET", body=b"", password=PASSWORD,
            user="workspace", header=True, content_type="application/json"):
    """Minimal ASGI client, so the service tests need neither sockets nor httpx."""
    if not isinstance(body, bytes):
        body = json.dumps(body, ensure_ascii=False).encode()
    headers = [(b"content-type", content_type.encode()), (b"origin", b"https://elsewhere.invalid")]
    if password is not None:
        headers.append((b"authorization", b"Basic " + base64.b64encode(f"{user}:{password}".encode())))
    if header:
        headers.append((b"x-starcore-workspace", b"1"))
    scope = {
        "type": "http", "http_version": "1.1", "method": method, "path": path,
        "scheme": "http", "query_string": b"", "headers": headers,
    }
    events = []
    chunks = iter([(body[:1024], True), (body[1024:], False)])

    async def receive():
        part = next(chunks, None)
        if part is None:
            await asyncio.Event().wait()
        return {"type": "http.request", "body": part[0], "more_body": part[1]}

    async def send(message):
        events.append(message)

    asyncio.run(app(scope, receive, send))
    response = b"".join(event["body"] for event in events[1:])
    return events[0]["status"], dict(events[0]["headers"]), response


@pytest.fixture
def static(tmp_path):
    root = tmp_path / "public"
    root.mkdir()
    (root / "index.html").write_text("Private workspace", encoding="utf-8")
    (root / "app.js").write_text("void 0;", encoding="utf-8")
    return root


@pytest.fixture
def store(tmp_path):
    return tmp_path / "private"


@pytest.fixture
def app(store, static):
    return create_app(store, PASSWORD, static)


@pytest.mark.parametrize("path", ["/", "/app.js", API, "/docs", "/missing"])
def test_protects_every_route(app, path):
    code, headers, body = request(app, path, password=None, header=False)
    assert code == 401 and not body and headers[b"www-authenticate"].startswith(b"Basic ")
    assert headers[b"cache-control"] == b"no-store"
    assert headers[b"x-frame-options"] == b"DENY"
    assert headers[b"x-content-type-options"] == b"nosniff"
    assert headers[b"referrer-policy"] == b"no-referrer"
    assert b"access-control-allow-origin" not in headers


def test_private_api_and_static(app):
    assert request(app, user="other")[0] == 401
    assert request(app, password="wrong")[0] == 401
    assert request(app, header=False)[0] == 403
    assert request(app, method="PUT", header=False, body=EMPTY)[0] == 403
    assert request(app, method="POST")[0] == 405
    assert request(app, "/", header=False)[2] == b"Private workspace"
    assert request(app, "/app.js", header=False)[0] == 200
    for path in ["/openapi.json", "/docs", "/redoc", f"/{FILENAME}", "/api/accounts"]:
        assert request(app, path)[0] == 404
    for method in ["GET", "OPTIONS"]:
        headers = request(app, method=method)[1]
        assert headers[b"cache-control"] == b"no-store"
        assert b"access-control-allow-origin" not in headers


def test_persists_only_to_dedicated_directory(app, store, static, tmp_path):
    assert json.loads(request(app)[2]) == EMPTY
    draft = dict(DRAFT, startAt="2026-12-23T12:00:00+00:00")
    data = {"revision": 0, "drafts": [draft], "assets": [ASSET]}
    saved = dict(data, revision=1)
    status, _, body = request(app, method="PUT", body=data)
    assert status == 200 and json.loads(body) == saved
    restarted = create_app(store, PASSWORD, static)
    assert json.loads(request(restarted)[2]) == saved
    assert request(restarted, method="PUT", body=EMPTY)[0] == 409
    assert json.loads(request(app)[2]) == saved
    assert json.loads(request(create_app(tmp_path / "other", PASSWORD, static))[2]) == EMPTY
    assert json.loads(request(app, method="PUT", body=dict(EMPTY, revision=1))[2]) == dict(EMPTY, revision=2)


def test_concurrent_updates_cannot_overwrite(app, store, static):
    second = create_app(store, PASSWORD, static)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = [pool.submit(request, instance, method="PUT", body=dict(EMPTY, assets=[dict(ASSET, name=name)]))
                   for instance, name in [(app, "A"), (second, "B")]]
    responses = [future.result() for future in results]
    assert sorted(response[0] for response in responses) == [200, 409]
    winner = next(body for code, _, body in responses if code == 200)
    assert json.loads(request(app)[2]) == json.loads(winner)


def test_rejects_foreign_storage_and_weak_passwords(store, static):
    for password in ["", " " * 16, "a" * 15]:
        with pytest.raises(ValueError):
            create_app(store, password, static)
    assert not store.exists()
    with pytest.raises(ValueError):
        create_app(static / "private", PASSWORD, static)
    for name in ["existing.txt", FILENAME]:
        directory = store / name
        directory.mkdir(parents=True)
        file = directory / name
        file.write_bytes(b"unrelated")
        with pytest.raises(ValueError):
            create_app(directory, PASSWORD, static)
        assert list(directory.iterdir()) == [file] and file.read_bytes() == b"unrelated"


def test_foreign_database_replacement_never_gets_written(app, store):
    # Simulate the private store being moved aside and an unrelated file taking its place.
    path = store / FILENAME
    path.rename(store / "original")
    db = sqlite3.connect(path)
    try:
        db.execute("CREATE TABLE unrelated (id INTEGER PRIMARY KEY)")
        db.commit()
    finally:
        db.close()
    original = path.read_bytes()
    for method in ("GET", "PUT"):
        code, headers, body = request(app, method=method, body=EMPTY)
        assert code == 503 and headers[b"cache-control"] == b"no-store"
        assert FILENAME.encode() not in body
    assert path.read_bytes() == original


def test_json_limits_and_defaults(app):
    assert request(app, method="PUT", body=EMPTY, content_type="text/plain")[0] == 415
    assert request(app, method="PUT", body=b"not json")[0] == 422
    assert request(app, method="PUT", body=b"x" * (MAX_BYTES + 1))[0] == 413
    draft = {key: value for key, value in DRAFT.items() if key not in ("hours", "budget")}
    code, _, body = request(app, method="PUT", body=dict(EMPTY, drafts=[draft]))
    assert code == 200 and json.loads(body)["drafts"] == [DRAFT]


@pytest.mark.parametrize("bad", [
    {"extra": "not allowed"}, {"revision": -1}, {"revision": "1"},
    {"assets": [ASSET, ASSET]}, {"drafts": [DRAFT, DRAFT]},
    {"assets": [dict(ASSET, id=str(i)) for i in range(101)]},
    {"assets": [dict(ASSET, kind="image")]}, {"assets": [dict(ASSET, content=" ")]},
] + [{"drafts": [dict(DRAFT, **fields)]} for fields in [
    {"id": "bad/id"}, {"kind": "unknown"}, {"extra": 1}, {"name": " "}, {"name": "x" * 81},
    {"targets": []}, {"targets": [" "]}, {"targets": ["x" * 201]}, {"targets": ["test"] * 201},
    {"content": "x" * 8001}, {"destination": "x" * 201}, {"confirmed": 1}, {"hours": 0},
    {"hours": 721}, {"budget": 1001}, {"budget": 1.5}, {"startAt": "2026-01-01T12:00:00"},
    {"updatedAt": "2026-02-31T00:00:00Z"}, {"updatedAt": "2026-01-01T12:00:00+08:00"},
]])
def test_invalid_payloads_do_not_change_storage(app, bad):
    assert request(app, method="PUT", body=dict(EMPTY, **bad))[0] == 422
    assert json.loads(request(app)[2]) == EMPTY
