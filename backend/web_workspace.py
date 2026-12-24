"""Opt-in, single-user draft storage. No desktop runtime or Telegram integration."""

import argparse
import base64
import json
import os
import re
import secrets
import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime
from pathlib import Path
from typing import Annotated, Literal

import uvicorn
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, ValidationError, field_validator
from starlette.concurrency import run_in_threadpool


BACKEND = Path(__file__).resolve().parent
STATIC_DIR = BACKEND.parent / "frontend" / "web" / "dist"
FILENAME = "starcore-workspace-v1.sqlite3"
APPLICATION_ID = 0x53435731  # SCW1
MAX_BYTES = 2 * 1024 * 1024


def _nonblank(value: str) -> str:
    if not value.strip():
        raise ValueError("Blank value")
    return value


def _utc(value: str) -> str:
    # Keep the client's exact timestamp, including fractional seconds, on round trips.
    match = re.fullmatch(
        r"(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2})?)(?:\.\d+)?(?:Z|\+00:00)", value
    )
    if not match:
        raise ValueError("Expected a UTC timestamp")
    datetime.fromisoformat(match[1])
    return value


Timestamp = Annotated[str, AfterValidator(_utc)]
Nonblank = Annotated[str, AfterValidator(_nonblank)]


class Payload(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")


class Record(Payload):
    id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")
    name: Nonblank = Field(max_length=80)
    updatedAt: Timestamp


class Draft(Record):
    kind: Literal["monitor", "group", "direct", "assistant", "join", "invite"]
    targets: list[Annotated[Nonblank, Field(max_length=200)]] = Field(min_length=1, max_length=200)
    content: str = Field(max_length=8000)
    destination: str = Field(max_length=200)
    startAt: Literal[""] | Timestamp
    hours: int = Field(default=24, ge=1, le=720)
    budget: int = Field(default=20, ge=1, le=1000)
    confirmed: bool


class Asset(Record):
    kind: Literal["groups", "people", "template"]
    content: Nonblank = Field(max_length=8000)


class Workspace(Payload):
    revision: int = Field(ge=0, le=2**53 - 1)
    drafts: list[Draft] = Field(max_length=100)
    assets: list[Asset] = Field(max_length=100)

    @field_validator("drafts", "assets")
    @classmethod
    def unique_ids(cls, items):
        if len({item.id for item in items}) != len(items):
            raise ValueError("Duplicate id")
        return items


@contextmanager
def _database(path: Path, *, writable=False):
    # Never silently recreate a deleted store or follow a replacement link.
    if path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1:
        raise sqlite3.DatabaseError("Invalid workspace file")
    mode = "rw" if writable else "ro"
    with closing(sqlite3.connect(f"{path.as_uri()}?mode={mode}", uri=True)) as db, db:
        db.execute("PRAGMA trusted_schema = OFF")
        if db.execute("PRAGMA application_id").fetchone()[0] != APPLICATION_ID:
            raise sqlite3.DatabaseError("Unknown workspace format")
        yield db


def _load(path: Path) -> Workspace:
    with _database(path) as db:
        row = db.execute("SELECT revision, document FROM workspace WHERE id = 1").fetchone()
    if not row:
        raise sqlite3.DatabaseError("Missing workspace")
    try:
        return Workspace(revision=row[0], **json.loads(row[1]))
    except (TypeError, ValueError):
        raise sqlite3.DatabaseError("Invalid workspace document") from None


def _save(path: Path, data: Workspace) -> Workspace:
    # One conditional write arbitrates simultaneous saves from different devices.
    document = data.model_dump_json(exclude={"revision"})
    with _database(path, writable=True) as db:
        changed = db.execute(
            "UPDATE workspace SET document = ?, revision = revision + 1 WHERE id = 1 AND revision = ?",
            (document, data.revision),
        ).rowcount
        if not changed:
            raise HTTPException(409, "Workspace has changed. Reload before saving.")
    return data.model_copy(update={"revision": data.revision + 1})


def _prepare(storage: Path, static_dir: Path) -> Path:
    directory = storage.resolve()
    if (
        storage.is_symlink()
        or directory.is_relative_to((BACKEND / "data").resolve())
        or directory.is_relative_to(static_dir)
        or static_dir.is_relative_to(directory)
    ):
        raise ValueError("Use a separate private workspace directory")
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = directory / FILENAME
    entries = set(directory.iterdir())
    if not entries:
        path.touch(mode=0o600, exist_ok=False)
        with closing(sqlite3.connect(f"{path.as_uri()}?mode=rw", uri=True)) as db, db:
            db.execute(f"PRAGMA application_id = {APPLICATION_ID}")
            db.execute(
                "CREATE TABLE workspace (id INTEGER PRIMARY KEY CHECK(id = 1), "
                "revision INTEGER NOT NULL, document TEXT NOT NULL)"
            )
            db.execute("INSERT INTO workspace VALUES (1, 0, ?)", ('{"drafts":[],"assets":[]}',))
    elif entries != {path}:
        raise ValueError("Storage must be empty or dedicated to this workspace")
    else:
        # On restart, validate ownership and schema read-only before enabling writes.
        try:
            _load(path)
        except sqlite3.Error as error:
            raise ValueError("Invalid workspace. Existing files have not been replaced.") from error
    return path


async def _require_workspace_header(request: Request) -> None:
    if request.headers.get("X-Starcore-Workspace") != "1":
        raise HTTPException(403, "Missing workspace header")


def create_app(storage: Path, password: str, static_dir: Path) -> FastAPI:
    if not password or len(password.strip()) < 16:
        raise ValueError("Set TG_WEB_PASSWORD to a random password of at least 16 characters")
    static_dir = Path(static_dir).resolve()
    if not (static_dir / "index.html").is_file():
        raise ValueError("Build frontend/web/dist before starting the workspace")
    path = _prepare(Path(storage), static_dir)
    expected = base64.b64encode(f"workspace:{password}".encode())
    app = FastAPI(
        docs_url=None, redoc_url=None, openapi_url=None,
        dependencies=[Depends(_require_workspace_header)],
    )

    @app.middleware("http")
    async def protect(request: Request, call_next):
        scheme, _, token = request.headers.get("authorization", "").partition(" ")
        if scheme.lower() != "basic" or not secrets.compare_digest(token.encode(), expected):
            response = Response(status_code=401, headers={
                "WWW-Authenticate": 'Basic realm="Starcore Workspace", charset="UTF-8"',
            })
        else:
            response = await call_next(request)
        response.headers.update({
            "Cache-Control": "no-store",
            "Content-Security-Policy": "frame-ancestors 'none'; object-src 'none'; base-uri 'none'",
            "X-Frame-Options": "DENY",
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
            "Cross-Origin-Resource-Policy": "same-origin",
        })
        return response

    @app.exception_handler(sqlite3.Error)
    async def store_error(request: Request, exc: sqlite3.Error):
        return JSONResponse({"detail": "Workspace unavailable"}, status_code=503)

    @app.get("/api/web/workspace")
    def read_workspace() -> Workspace:
        return _load(path)

    @app.put("/api/web/workspace")
    async def save_workspace(request: Request) -> Workspace:
        media_type = request.headers.get("content-type", "").partition(";")[0].strip().lower()
        if media_type != "application/json":
            raise HTTPException(415, "Expected JSON")
        raw = bytearray()
        async for chunk in request.stream():
            if len(raw) + len(chunk) > MAX_BYTES:
                raise HTTPException(413, "Workspace exceeds 2 MiB")
            raw.extend(chunk)
        try:
            data = Workspace.model_validate_json(raw)
        except ValidationError:
            raise HTTPException(422, "Invalid workspace data") from None
        return await run_in_threadpool(_save, path, data)

    app.mount("/", StaticFiles(directory=static_dir, html=True))
    return app


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--storage", type=Path, required=True, help="Private workspace directory")
    args = parser.parse_args()
    try:
        server = create_app(args.storage, os.environ.get("TG_WEB_PASSWORD", ""), STATIC_DIR)
    except (OSError, ValueError, sqlite3.Error) as exc:
        parser.error(str(exc))
    uvicorn.run(server, host="127.0.0.1", port=8790, access_log=False)
