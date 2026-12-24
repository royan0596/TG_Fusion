from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import aiosqlite


BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app import license_state


async def _seed_cached_license(db_path: Path, plan: str, quota: dict) -> None:
    async with aiosqlite.connect(db_path) as db:
        await db.execute(
            """
            CREATE TABLE settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        values = {
            license_state.LICENSE_SETTING_KEYS["plan"]: plan,
            license_state.LICENSE_SETTING_KEYS["license_key"]: "TEST-LICENSE",
            license_state.LICENSE_SETTING_KEYS["license_status"]: "active",
            license_state.LICENSE_SETTING_KEYS["quota_json"]: json.dumps(quota),
        }
        await license_state._write_settings(db, values)
        await db.commit()


def _read_cached_license(tmp_path: Path, plan: str, quota: dict) -> tuple[dict, dict]:
    async def run() -> tuple[dict, dict]:
        db_path = tmp_path / f"{plan}.sqlite3"
        await _seed_cached_license(db_path, plan, quota)
        state = await license_state.get_license_state(db_path)
        async with aiosqlite.connect(db_path) as db:
            cursor = await db.execute(
                "SELECT value FROM settings WHERE key = ?",
                (license_state.LICENSE_SETTING_KEYS["quota_json"],),
            )
            row = await cursor.fetchone()
        return state, json.loads(row[0])

    return asyncio.run(run())


def test_old_pro_cache_inherits_new_pro_permissions(tmp_path: Path):
    state, persisted_quota = _read_cached_license(
        tmp_path,
        "pro",
        {"max_running_tasks": 10, "allow_export": True},
    )

    assert state["quota"]["allow_group_engagement_auto_send"] is True
    assert state["quota"]["allow_group_engagement_proactive"] is True
    assert state["quota"]["max_ai_requests_monthly"] == 5000
    assert persisted_quota == state["quota"]


def test_old_free_cache_keeps_paid_engagement_permissions_disabled(tmp_path: Path):
    state, persisted_quota = _read_cached_license(
        tmp_path,
        "free",
        {"max_running_tasks": 1, "allow_export": True},
    )

    assert state["quota"]["allow_group_engagement_auto_send"] is False
    assert state["quota"]["allow_group_engagement_proactive"] is False
    assert persisted_quota == state["quota"]


def test_explicit_pro_permission_override_is_preserved(tmp_path: Path):
    state, persisted_quota = _read_cached_license(
        tmp_path,
        "pro",
        {
            "allow_group_engagement_auto_send": False,
            "allow_group_engagement_proactive": False,
        },
    )

    assert state["quota"]["allow_group_engagement_auto_send"] is False
    assert state["quota"]["allow_group_engagement_proactive"] is False
    assert persisted_quota["allow_group_engagement_auto_send"] is False
    assert persisted_quota["allow_group_engagement_proactive"] is False


def test_remote_license_write_normalizes_missing_quota_fields(tmp_path: Path):
    async def run() -> dict:
        db_path = tmp_path / "remote.sqlite3"
        async with aiosqlite.connect(db_path) as db:
            await db.execute(
                """
                CREATE TABLE settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            await db.commit()
        await license_state._write_license_state(
            db_path,
            {
                "plan": "pro",
                "license_key": "TEST-LICENSE",
                "quota": {"allow_group_engagement_auto_send": False},
            },
        )
        async with aiosqlite.connect(db_path) as db:
            cursor = await db.execute(
                "SELECT value FROM settings WHERE key = ?",
                (license_state.LICENSE_SETTING_KEYS["quota_json"],),
            )
            row = await cursor.fetchone()
        return json.loads(row[0])

    persisted_quota = asyncio.run(run())

    assert persisted_quota["allow_group_engagement_auto_send"] is False
    assert persisted_quota["allow_group_engagement_proactive"] is True
    assert persisted_quota["max_ai_requests_monthly"] == 5000
