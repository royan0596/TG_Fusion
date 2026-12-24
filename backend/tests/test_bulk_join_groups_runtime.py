from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from unittest.mock import AsyncMock

import aiosqlite


BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app import bulk_join_groups_runtime as runtime
from app import db as app_db
from app import task_runtime as group_task_runtime


def test_tg_resource_filter_excludes_groups_owned_by_selected_accounts(monkeypatch, tmp_path):
    async def run_test():
        db_path = tmp_path / "owned-group-filter.sqlite3"
        monkeypatch.setattr(app_db, "DATA_DIR", tmp_path)
        monkeypatch.setattr(app_db, "DB_PATH", db_path)
        await app_db.initialize_database()

        async with aiosqlite.connect(db_path) as db:
            group_cursor = await db.execute("INSERT INTO account_groups(name) VALUES ('Selected accounts')")
            group_id = int(group_cursor.lastrowid or 0)
            await group_cursor.close()
            selected_cursor = await db.execute(
                "INSERT INTO accounts(group_id, phone, display_name, status) VALUES (?, '+1001', 'Selected', 'online')",
                (group_id,),
            )
            selected_account_id = int(selected_cursor.lastrowid or 0)
            await selected_cursor.close()
            other_cursor = await db.execute(
                "INSERT INTO accounts(group_id, phone, display_name, status) VALUES (?, '+1002', 'Other', 'online')",
                (group_id,),
            )
            other_account_id = int(other_cursor.lastrowid or 0)
            await other_cursor.close()

            resource_ids: dict[str, int] = {}
            for link, chat_id in (
                ("joined_by_resource", "1001"),
                ("joined_by_chat", "1002"),
                ("joined_by_link", "1003"),
                ("joined_by_other", "1004"),
                ("left_by_selected", "1005"),
                ("available", "1006"),
            ):
                cursor = await db.execute(
                    """
                    INSERT INTO tg_resources(kind, link, display_link, title, tg_chat_id)
                    VALUES ('group', ?, ?, ?, ?)
                    """,
                    (link, f"https://t.me/{link}", link, chat_id),
                )
                resource_ids[link] = int(cursor.lastrowid or 0)
                await cursor.close()

            await db.execute(
                """
                INSERT INTO account_joined_groups(account_id, tg_resource_id, tg_chat_id, link, status)
                VALUES (?, ?, 'asset-1001', '', 'active')
                """,
                (selected_account_id, resource_ids["joined_by_resource"]),
            )
            await db.execute(
                """
                INSERT INTO account_joined_groups(account_id, tg_chat_id, link, status)
                VALUES (?, '1002', '', 'active')
                """,
                (selected_account_id,),
            )
            await db.execute(
                """
                INSERT INTO account_joined_groups(account_id, tg_chat_id, link, status)
                VALUES (?, 'asset-1003', 'https://t.me/joined_by_link', 'active')
                """,
                (selected_account_id,),
            )
            await db.execute(
                """
                INSERT INTO account_joined_groups(account_id, tg_resource_id, tg_chat_id, link, status)
                VALUES (?, ?, 'asset-1004', '', 'active')
                """,
                (other_account_id, resource_ids["joined_by_other"]),
            )
            await db.execute(
                """
                INSERT INTO account_joined_groups(account_id, tg_resource_id, tg_chat_id, link, status)
                VALUES (?, ?, 'asset-1005', '', 'left')
                """,
                (selected_account_id, resource_ids["left_by_selected"]),
            )
            await db.commit()

        resources = await app_db.fetch_tg_resources(
            kind="group",
            exclude_joined_by_account_ids=[selected_account_id],
        )
        remaining_links = {str(resource["link"]) for resource in resources}
        assert remaining_links == {"joined_by_other", "left_by_selected", "available"}
        assert await app_db.count_tg_resources(
            kind="group",
            exclude_joined_by_account_ids=[selected_account_id],
        ) == 3

    asyncio.run(run_test())


async def _seed_asset_message_candidate(db_path: Path) -> int:
    async with aiosqlite.connect(db_path) as db:
        cursor = await db.execute("INSERT INTO account_groups(name) VALUES ('Asset Group')")
        group_id = int(cursor.lastrowid or 0)
        await cursor.close()
        cursor = await db.execute("INSERT INTO accounts(group_id, phone, display_name, status) VALUES (?, '+1001', 'Account 1', 'online')", (group_id,))
        account_id = int(cursor.lastrowid or 0)
        await cursor.close()
        cursor = await db.execute(
            """
            INSERT INTO tg_resources(kind, link, display_link, title, tg_chat_id, member_count, availability, can_send_messages)
            VALUES ('group', 'selected_a', 'https://t.me/selected_a', 'Selected A', '1001', 120, 'can_send', 1)
            """
        )
        resource_id = int(cursor.lastrowid or 0)
        await cursor.close()
        await db.execute(
            """
            INSERT INTO account_joined_groups(account_id, tg_resource_id, tg_chat_id, title, link, member_count, status)
            VALUES (?, ?, '1001', 'Selected A', 'https://t.me/selected_a', 120, 'active')
            """,
            (account_id, resource_id),
        )
        await db.commit()
    return group_id


def test_asset_group_message_membership_loss_marks_joined_group_left(monkeypatch, tmp_path):
    async def run_test():
        db_path = tmp_path / "asset-membership-left.sqlite3"
        monkeypatch.setattr(app_db, "DATA_DIR", tmp_path)
        monkeypatch.setattr(app_db, "DB_PATH", db_path)
        await app_db.initialize_database()
        group_id = await _seed_asset_message_candidate(db_path)
        async with aiosqlite.connect(db_path) as db:
            db.row_factory = aiosqlite.Row
            row = await (await db.execute("SELECT account_id, tg_resource_id, tg_chat_id FROM account_joined_groups WHERE tg_chat_id = '1001'")).fetchone()
            cursor = await db.execute("INSERT INTO account_groups(name) VALUES ('Other Asset Group')")
            other_group_id = int(cursor.lastrowid or 0)
            await cursor.close()
            cursor = await db.execute("INSERT INTO accounts(group_id, phone, display_name, status) VALUES (?, '+1002', 'Account 2', 'online')", (other_group_id,))
            other_account_id = int(cursor.lastrowid or 0)
            await cursor.close()
            await db.execute(
                """
                INSERT INTO account_joined_groups(account_id, tg_chat_id, title, link, member_count, status)
                VALUES (?, '2002', 'Same Link Stale Asset', 'https://t.me/selected_a', 10, 'active')
                """,
                (other_account_id,),
            )
            await db.commit()

        result = await app_db.mark_account_joined_group_left_best_effort(
            int(row["account_id"]),
            tg_chat_id=str(row["tg_chat_id"]),
            tg_resource_id=int(row["tg_resource_id"]),
            group_link="https://t.me/selected_a",
            reason="USER_NOT_PARTICIPANT",
        )

        assert result["updated"] == 1
        async with aiosqlite.connect(db_path) as db:
            status = await (await db.execute("SELECT status FROM account_joined_groups WHERE tg_chat_id = '1001'")).fetchone()
            same_link_status = await (await db.execute("SELECT status FROM account_joined_groups WHERE tg_chat_id = '2002'")).fetchone()
        assert status[0] == "left"
        assert same_link_status[0] == "active"

        preview = await app_db.preview_asset_group_message_targets(
            {
                "account_group_ids": [group_id],
                "asset_group_message_config": {"account_group_ids": [group_id]},
            }
        )
        assert preview["items"] == []

    asyncio.run(run_test())


def test_asset_group_message_transient_error_does_not_mark_joined_group_left(monkeypatch):
    async def run_test():
        worker = group_task_runtime.AssetGroupMessageTaskWorker(25, type("Manager", (), {"_workers": {}})())
        marked: list[dict] = []

        async def mark_left(account_id: int, **kwargs):
            marked.append({"account_id": account_id, **kwargs})
            return {"ok": True, "updated": 1}

        monkeypatch.setattr(group_task_runtime, "mark_account_joined_group_left_best_effort", mark_left)
        group = {
            "asset_group_message_target": True,
            "group_link": "selected_a",
            "display_link": "https://t.me/selected_a",
            "group_name": "Selected A",
            "tg_chat_id": "1001",
            "tg_resource_id": 10,
        }

        result = await worker._mark_asset_group_membership_left_from_error(group, 1001, "FLOOD_WAIT_60")

        assert result is False
        assert marked == []

    asyncio.run(run_test())


def test_asset_group_message_private_error_does_not_mark_global_availability(monkeypatch):
    async def run_test():
        worker = group_task_runtime.AssetGroupMessageTaskWorker(26, type("Manager", (), {"_workers": {}})())
        resource_marks: list[dict] = []
        records: list[dict] = []
        bindings: list[dict] = []

        async def mark_left(account_id: int, **kwargs):
            return {"ok": False, "updated": 0}

        async def mark_resource(raw_link: str, availability: str, **kwargs):
            resource_marks.append({"raw_link": raw_link, "availability": availability, **kwargs})
            return True

        async def update_record(record_id: int, status: str, error_message: str, **kwargs):
            records.append({"record_id": record_id, "status": status, "error_message": error_message, **kwargs})

        async def update_binding(*args, **kwargs):
            bindings.append({"args": args, "kwargs": kwargs})

        async def log_event(*args, **kwargs):
            return None

        monkeypatch.setattr(group_task_runtime, "mark_account_joined_group_left_best_effort", mark_left)
        monkeypatch.setattr(group_task_runtime, "_update_binding", update_binding)
        monkeypatch.setattr(group_task_runtime, "_log_event", log_event)
        monkeypatch.setattr(worker, "_mark_resource_availability", mark_resource)
        monkeypatch.setattr(worker, "_update_record", update_record)
        group = {
            "asset_group_message_target": True,
            "group_link": "selected_a",
            "display_link": "https://t.me/selected_a",
            "group_name": "Selected A",
            "tg_chat_id": "1001",
            "tg_resource_id": 10,
        }

        await worker._handle_send_failure({}, 99, 1001, "CHANNEL_PRIVATE", group=group)

        assert worker._has_asset_membership_loss_signal(group, "CHANNEL_PRIVATE") is True
        assert resource_marks == []
        assert records[-1]["status"] == "failed"
        assert bindings[-1]["kwargs"]["status"] == "exception"

    asyncio.run(run_test())


def test_asset_group_message_chat_admin_required_is_not_membership_loss():
    worker = group_task_runtime.AssetGroupMessageTaskWorker(27, type("Manager", (), {"_workers": {}})())

    assert worker._is_asset_membership_loss_error("CHAT_ADMIN_REQUIRED") is False
    assert worker._is_asset_membership_loss_error("USER_NOT_PARTICIPANT") is True


def test_no_user_has_username_error_is_target_group_not_found():
    assert runtime._target_error_code(Exception('No user has "jfy9998" as username')) == "GROUP_NOT_FOUND"


def test_cannot_find_entity_error_is_target_invalid_group_link():
    assert runtime._target_error_code(Exception('Cannot find any entity corresponding to "tg://chat/3579410128"')) == "INVALID_GROUP_LINK"


def test_nobody_is_using_username_error_is_target_invalid_group_link():
    error = (
        'Nobody is using this username, or the username is unacceptable. If the latter, '
        'it must match r"[a-zA-Z][\\w\\d]{3,30}[a-zA-Z\\d]" (caused by ResolveUsernameRequest)'
    )
    assert runtime._target_error_code(Exception(error)) == "INVALID_GROUP_LINK"


class FakeDisconnectedClient:
    def is_connected(self):
        return False


def test_run_account_sets_row_factory_for_risk_check(monkeypatch, tmp_path):
    calls: dict[str, object] = {}

    async def fake_update_account_state(*args, **kwargs):
        return None

    async def fake_runtime_ready(*args, **kwargs):
        return {"ok": True}

    targets = [{"id": 1, "display_link": "https://t.me/test_group"}]

    async def fake_claim_next_target(task_id: int, account_id: int):
        if targets:
            return targets.pop(0)
        return None

    async def fake_is_task_stopped(task_id: int):
        return False

    async def fake_check_account_risk(db, account_id: int, action: str, target_key: str = ""):
        calls["row_factory"] = db.row_factory
        calls["action"] = action
        calls["target_key"] = target_key
        return {"allow": False, "reason": "blocked by test", "cooldown_seconds": 0}

    async def fake_update_attempt_result(*args, **kwargs):
        calls["attempt_status"] = args[3]
        calls["attempt_error_code"] = kwargs.get("error_code")
        return None

    async def run_test():
        monkeypatch.setattr(runtime, "DB_PATH", tmp_path / "runtime.sqlite3")
        monkeypatch.setattr(runtime, "TELEGRAM_CLIENTS", {36: object()})
        monkeypatch.setattr(runtime, "update_bulk_join_account_state", fake_update_account_state)
        monkeypatch.setattr(runtime, "_ensure_account_runtime_ready", fake_runtime_ready)
        monkeypatch.setattr(runtime, "_is_task_stopped", fake_is_task_stopped)
        monkeypatch.setattr(runtime, "claim_next_bulk_join_target", fake_claim_next_target)
        monkeypatch.setattr(runtime, "_check_account_risk", fake_check_account_risk)
        monkeypatch.setattr(runtime, "update_bulk_join_attempt_result", fake_update_attempt_result)

        result = await runtime._run_account(100, 36, {"join_interval_seconds": 1, "account_cooldown_hours": 0})

        assert result == {"ok": True}
        assert calls["row_factory"] is aiosqlite.Row
        assert calls["action"] == "group_join"
        assert calls["target_key"] == "https://t.me/test_group"
        assert calls["attempt_status"] == "skipped"
        assert calls["attempt_error_code"] == "RISK_BLOCKED"

    asyncio.run(run_test())


def test_run_account_rejects_disconnected_client_before_claiming_target(monkeypatch, tmp_path):
    calls: dict[str, object] = {"claimed": False, "states": []}

    async def fake_update_account_state(*args, **kwargs):
        calls["states"].append((args, kwargs))
        return None

    async def fake_runtime_ready(*args, **kwargs):
        return {"ok": True}

    async def fake_claim_next_target(*args, **kwargs):
        calls["claimed"] = True
        return {"id": 1, "display_link": "https://t.me/test_group"}

    async def run_test():
        monkeypatch.setattr(runtime, "DB_PATH", tmp_path / "runtime.sqlite3")
        monkeypatch.setattr(runtime, "TELEGRAM_CLIENTS", {36: FakeDisconnectedClient()})
        monkeypatch.setattr(runtime, "update_bulk_join_account_state", fake_update_account_state)
        monkeypatch.setattr(runtime, "_ensure_account_runtime_ready", fake_runtime_ready)
        monkeypatch.setattr(runtime, "claim_next_bulk_join_target", fake_claim_next_target)

        result = await runtime._run_account(100, 36, {"join_interval_seconds": 1, "account_cooldown_hours": 0})

        assert result["ok"] is False
        assert result["message"] == "账号客户端未连接或已断开"
        assert calls["claimed"] is False
        assert calls["states"][-1][0][2] == "error"

    asyncio.run(run_test())


def test_run_account_treats_requested_join_as_success_without_failure(monkeypatch, tmp_path):
    calls: dict[str, object] = {"attempts": [], "events": [], "states": []}
    targets = [{"id": 7, "display_link": "https://t.me/approval_group"}]

    async def fake_update_account_state(*args, **kwargs):
        calls["states"].append((args, kwargs))
        return None

    async def fake_runtime_ready(*args, **kwargs):
        return {"ok": True}

    async def fake_is_task_stopped(task_id: int):
        return False

    async def fake_claim_next_target(task_id: int, account_id: int):
        if targets:
            return targets.pop(0)
        return None

    async def fake_check_account_risk(*args, **kwargs):
        return {"allow": True}

    async def fake_join_group(*args, **kwargs):
        raise Exception("You have successfully requested to join this chat or channel (caused by JoinChannelRequest)")

    async def fake_update_attempt_result(*args, **kwargs):
        calls["attempts"].append((args, kwargs))
        return None

    async def fake_log_event(*args, **kwargs):
        calls["events"].append((args, kwargs))
        return None

    async def fake_sleep(*args, **kwargs):
        return None

    async def run_test():
        monkeypatch.setattr(runtime, "DB_PATH", tmp_path / "runtime.sqlite3")
        monkeypatch.setattr(runtime, "TELEGRAM_CLIENTS", {36: object()})
        monkeypatch.setattr(runtime, "update_bulk_join_account_state", fake_update_account_state)
        monkeypatch.setattr(runtime, "_ensure_account_runtime_ready", fake_runtime_ready)
        monkeypatch.setattr(runtime, "_is_task_stopped", fake_is_task_stopped)
        monkeypatch.setattr(runtime, "claim_next_bulk_join_target", fake_claim_next_target)
        monkeypatch.setattr(runtime, "_check_account_risk", fake_check_account_risk)
        monkeypatch.setattr(runtime, "_join_group", fake_join_group)
        monkeypatch.setattr(runtime, "update_bulk_join_attempt_result", fake_update_attempt_result)
        monkeypatch.setattr(runtime, "_log_event", fake_log_event)
        monkeypatch.setattr(runtime.asyncio, "sleep", fake_sleep)

        result = await runtime._run_account(100, 36, {"join_interval_seconds": 1, "account_cooldown_hours": 0})

        assert result == {"ok": True}
        attempt_args, attempt_kwargs = calls["attempts"][0]
        assert attempt_args[3] == "success"
        assert attempt_kwargs["error_code"] == "REQUESTED_JOIN_PENDING"
        event_args, _ = calls["events"][0]
        assert event_args[0] == "info"
        assert event_args[1] == "bulk_join_group_requested"
        assert "批量加群失败" not in event_args[2]
        final_state_args, final_state_kwargs = calls["states"][-1]
        assert final_state_args[2] == "completed"
        assert final_state_kwargs["success_delta"] == 1
        assert final_state_kwargs["skipped_delta"] == 0
        assert final_state_kwargs["failed_delta"] == 0

    asyncio.run(run_test())


def test_run_account_stops_dispatch_when_account_hits_join_limit(monkeypatch, tmp_path):
    calls: dict[str, object] = {"attempts": [], "events": [], "states": [], "claimed": []}
    targets = [
        {"id": 7, "display_link": "https://t.me/limit_group"},
        {"id": 8, "display_link": "https://t.me/should_not_be_claimed"},
    ]

    async def fake_update_account_state(*args, **kwargs):
        calls["states"].append((args, kwargs))
        return None

    async def fake_runtime_ready(*args, **kwargs):
        return {"ok": True}

    async def fake_is_task_stopped(task_id: int):
        return False

    async def fake_claim_next_target(task_id: int, account_id: int):
        if targets:
            target = targets.pop(0)
            calls["claimed"].append(target["id"])
            return target
        return None

    async def fake_check_account_risk(*args, **kwargs):
        return {"allow": True}

    async def fake_join_group(*args, **kwargs):
        raise Exception("USER_CHANNELS_TOO_MUCH")

    async def fake_update_attempt_result(*args, **kwargs):
        calls["attempts"].append((args, kwargs))
        return None

    async def fake_log_event(*args, **kwargs):
        calls["events"].append((args, kwargs))
        return None

    async def fake_sleep(*args, **kwargs):
        raise AssertionError("account should stop before sleeping for another dispatch")

    async def run_test():
        monkeypatch.setattr(runtime, "DB_PATH", tmp_path / "runtime.sqlite3")
        monkeypatch.setattr(runtime, "TELEGRAM_CLIENTS", {36: object()})
        monkeypatch.setattr(runtime, "update_bulk_join_account_state", fake_update_account_state)
        monkeypatch.setattr(runtime, "_ensure_account_runtime_ready", fake_runtime_ready)
        monkeypatch.setattr(runtime, "_is_task_stopped", fake_is_task_stopped)
        monkeypatch.setattr(runtime, "claim_next_bulk_join_target", fake_claim_next_target)
        monkeypatch.setattr(runtime, "_check_account_risk", fake_check_account_risk)
        monkeypatch.setattr(runtime, "_join_group", fake_join_group)
        monkeypatch.setattr(runtime, "update_bulk_join_attempt_result", fake_update_attempt_result)
        monkeypatch.setattr(runtime, "_log_event", fake_log_event)
        monkeypatch.setattr(runtime.asyncio, "sleep", fake_sleep)

        result = await runtime._run_account(100, 36, {"join_interval_seconds": 1, "account_cooldown_hours": 0})

        assert result["ok"] is False
        assert result["error_code"] == "USER_CHANNELS_TOO_MUCH"
        assert calls["claimed"] == [7]

        attempt_args, attempt_kwargs = calls["attempts"][0]
        assert attempt_args[3] == "skipped"
        assert attempt_kwargs["error_code"] == "USER_CHANNELS_TOO_MUCH"
        assert "加群/频道数量上限" in attempt_kwargs["error_message"]

        final_state_args, final_state_kwargs = calls["states"][-1]
        assert final_state_args[2] == "error"
        assert final_state_kwargs["success_delta"] == 0
        assert final_state_kwargs["failed_delta"] == 0
        assert final_state_kwargs["skipped_delta"] == 1
        assert "加群/频道数量上限" in final_state_kwargs["error_message"]

        event_args, _ = calls["events"][0]
        assert event_args[0] == "warning"
        assert event_args[1] == "bulk_join_account_join_limit_reached"
        assert "停止派发" in event_args[2]
        assert "批量加群失败" not in event_args[2]

    asyncio.run(run_test())


def test_requested_join_success_result_increments_target_and_keeps_pending_message(monkeypatch, tmp_path):
    async def run_test():
        monkeypatch.setattr(app_db, "DB_PATH", tmp_path / "db.sqlite3")

        async with aiosqlite.connect(app_db.DB_PATH) as db:
            await db.executescript(app_db.SCHEMA)
            await db.execute(
                """
                INSERT INTO bulk_join_group_targets(id, task_id, target_count, status, group_link)
                VALUES (7, 100, 3, 'running', 'test_group')
                """
            )
            await db.execute(
                """
                INSERT INTO bulk_join_group_attempts(task_id, target_id, account_id, status)
                VALUES (100, 7, 36, 'running')
                """
            )
            await db.commit()

        message = "已提交加入申请，等待群管理员审核，暂无法确认入群"
        await app_db.update_bulk_join_attempt_result(
            100,
            7,
            36,
            "success",
            error_code="REQUESTED_JOIN_PENDING",
            error_message=message,
        )

        async with aiosqlite.connect(app_db.DB_PATH) as db:
            target_cursor = await db.execute(
                """
                SELECT success_count, failed_count, skipped_count, status, error_code, error_message
                FROM bulk_join_group_targets
                WHERE id = 7
                """
            )
            target = await target_cursor.fetchone()
            await target_cursor.close()
            attempt_cursor = await db.execute(
                """
                SELECT status, error_code, error_message
                FROM bulk_join_group_attempts
                WHERE task_id = 100 AND target_id = 7 AND account_id = 36
                """
            )
            attempt = await attempt_cursor.fetchone()
            await attempt_cursor.close()

        assert target == (1, 0, 0, "running", "REQUESTED_JOIN_PENDING", message)
        assert attempt == ("success", "REQUESTED_JOIN_PENDING", message)

    asyncio.run(run_test())


def test_reset_bulk_join_groups_runtime_preserves_success_and_reports_counts(monkeypatch, tmp_path):
    async def run_test():
        monkeypatch.setattr(app_db, "DB_PATH", tmp_path / "db.sqlite3")

        async with aiosqlite.connect(app_db.DB_PATH) as db:
            await db.execute(
                """
                CREATE TABLE tasks (
                    id INTEGER PRIMARY KEY,
                    category TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'draft'
                )
                """
            )
            await db.execute(
                """
                CREATE TABLE bulk_join_group_targets (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_id INTEGER NOT NULL,
                    success_count INTEGER NOT NULL DEFAULT 0,
                    target_count INTEGER NOT NULL DEFAULT 3,
                    status TEXT NOT NULL DEFAULT 'pending',
                    error_code TEXT NOT NULL DEFAULT '',
                    error_message TEXT NOT NULL DEFAULT '',
                    updated_at TEXT
                )
                """
            )
            await db.execute(
                """
                CREATE TABLE bulk_join_group_attempts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_id INTEGER NOT NULL,
                    target_id INTEGER NOT NULL,
                    account_id INTEGER NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending'
                )
                """
            )
            await db.execute(
                """
                CREATE TABLE bulk_join_group_account_states (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_id INTEGER NOT NULL,
                    account_id INTEGER NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    next_available_at TEXT,
                    floodwait_until TEXT,
                    error_message TEXT NOT NULL DEFAULT '',
                    updated_at TEXT
                )
                """
            )
            await db.execute("INSERT INTO tasks(id, category, status) VALUES (100, 'bulk_join_groups', 'stopped')")
            await db.executemany(
                "INSERT INTO bulk_join_group_targets(id, task_id, success_count, target_count, status, error_code, error_message) VALUES (?, 100, ?, ?, ?, ?, ?)",
                [
                    (1, 3, 3, "success", "", ""),
                    (2, 1, 3, "partial", "NO_AVAILABLE_ACCOUNTS", "没有可用候选账号完成该群覆盖"),
                    (3, 0, 3, "failed", "NO_AVAILABLE_ACCOUNTS", "没有可用候选账号完成该群覆盖"),
                ],
            )
            await db.executemany(
                "INSERT INTO bulk_join_group_attempts(task_id, target_id, account_id, status) VALUES (100, ?, ?, ?)",
                [(1, 10, "success"), (2, 11, "failed"), (3, 12, "skipped")],
            )
            await db.executemany(
                "INSERT INTO bulk_join_group_account_states(task_id, account_id, status, next_available_at, floodwait_until, error_message) VALUES (100, ?, ?, ?, ?, ?)",
                [(10, "completed", None, None, ""), (11, "error", None, None, "proxy error"), (12, "cooldown", "2030-01-01", "2030-01-01", "flood")],
            )
            await db.commit()

        result = await app_db.reset_bulk_join_groups_runtime(100)

        async with aiosqlite.connect(app_db.DB_PATH) as db:
            targets = await (await db.execute("SELECT id, success_count, status, error_code, error_message FROM bulk_join_group_targets ORDER BY id")).fetchall()
            attempts = await (await db.execute("SELECT target_id, account_id, status FROM bulk_join_group_attempts ORDER BY id")).fetchall()
            accounts = await (await db.execute("SELECT account_id, status, next_available_at, floodwait_until, error_message FROM bulk_join_group_account_states ORDER BY account_id")).fetchall()

        assert result == {"ok": True, "reset_targets": 2, "deleted_attempts": 2, "reset_accounts": 3}
        assert targets == [
            (1, 3, "success", "", ""),
            (2, 1, "pending", "", ""),
            (3, 0, "pending", "", ""),
        ]
        assert attempts == [(1, 10, "success")]
        assert accounts == [(10, "pending", None, None, ""), (11, "pending", None, None, ""), (12, "pending", None, None, "")]

    asyncio.run(run_test())


def test_reset_bulk_join_groups_runtime_preserves_non_retryable_target_failures(monkeypatch, tmp_path):
    async def run_test():
        monkeypatch.setattr(app_db, "DB_PATH", tmp_path / "db.sqlite3")

        async with aiosqlite.connect(app_db.DB_PATH) as db:
            await db.execute(
                """
                CREATE TABLE tasks (
                    id INTEGER PRIMARY KEY,
                    category TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'draft'
                )
                """
            )
            await db.execute(
                """
                CREATE TABLE bulk_join_group_targets (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_id INTEGER NOT NULL,
                    success_count INTEGER NOT NULL DEFAULT 0,
                    target_count INTEGER NOT NULL DEFAULT 3,
                    status TEXT NOT NULL DEFAULT 'pending',
                    error_code TEXT NOT NULL DEFAULT '',
                    error_message TEXT NOT NULL DEFAULT '',
                    updated_at TEXT
                )
                """
            )
            await db.execute(
                """
                CREATE TABLE bulk_join_group_attempts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_id INTEGER NOT NULL,
                    target_id INTEGER NOT NULL,
                    account_id INTEGER NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    error_code TEXT NOT NULL DEFAULT '',
                    error_message TEXT NOT NULL DEFAULT ''
                )
                """
            )
            await db.execute(
                """
                CREATE TABLE bulk_join_group_account_states (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_id INTEGER NOT NULL,
                    account_id INTEGER NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    next_available_at TEXT,
                    floodwait_until TEXT,
                    error_message TEXT NOT NULL DEFAULT '',
                    updated_at TEXT
                )
                """
            )
            await db.execute("INSERT INTO tasks(id, category, status) VALUES (100, 'bulk_join_groups', 'stopped')")
            await db.executemany(
                "INSERT INTO bulk_join_group_targets(id, task_id, success_count, target_count, status, error_code, error_message) VALUES (?, 100, ?, ?, ?, ?, ?)",
                [
                    (1, 0, 3, "failed", "INVALID_GROUP_LINK", "链接格式无效"),
                    (2, 1, 3, "partial", "GROUP_NOT_FOUND", "群不存在"),
                    (3, 1, 3, "partial", "NO_AVAILABLE_ACCOUNTS", "没有可用账号"),
                    (4, 0, 3, "running", "", ""),
                ],
            )
            await db.executemany(
                "INSERT INTO bulk_join_group_attempts(task_id, target_id, account_id, status, error_code, error_message) VALUES (100, ?, ?, ?, ?, ?)",
                [
                    (1, 10, "failed", "INVALID_GROUP_LINK", "链接格式无效"),
                    (2, 11, "success", "", ""),
                    (2, 12, "failed", "GROUP_NOT_FOUND", "群不存在"),
                    (3, 13, "failed", "NO_AVAILABLE_ACCOUNTS", "没有可用账号"),
                    (4, 14, "running", "", ""),
                ],
            )
            await db.execute("INSERT INTO bulk_join_group_account_states(task_id, account_id, status, error_message) VALUES (100, 10, 'error', 'proxy error')")
            await db.commit()

        result = await app_db.reset_bulk_join_groups_runtime(100)

        async with aiosqlite.connect(app_db.DB_PATH) as db:
            targets = await (await db.execute("SELECT id, success_count, status, error_code, error_message FROM bulk_join_group_targets ORDER BY id")).fetchall()
            attempts = await (await db.execute("SELECT target_id, account_id, status, error_code, error_message FROM bulk_join_group_attempts ORDER BY target_id, account_id")).fetchall()

        assert result == {"ok": True, "reset_targets": 2, "deleted_attempts": 2, "reset_accounts": 1}
        assert targets == [
            (1, 0, "failed", "INVALID_GROUP_LINK", "链接格式无效"),
            (2, 1, "partial", "GROUP_NOT_FOUND", "群不存在"),
            (3, 1, "pending", "", ""),
            (4, 0, "pending", "", ""),
        ]
        assert attempts == [
            (1, 10, "failed", "INVALID_GROUP_LINK", "链接格式无效"),
            (2, 11, "success", "", ""),
            (2, 12, "failed", "GROUP_NOT_FOUND", "群不存在"),
        ]

    asyncio.run(run_test())


def test_reset_bulk_join_groups_runtime_rejects_running_task(monkeypatch, tmp_path):
    async def run_test():
        monkeypatch.setattr(app_db, "DB_PATH", tmp_path / "db.sqlite3")

        async with aiosqlite.connect(app_db.DB_PATH) as db:
            await db.execute(
                """
                CREATE TABLE tasks (
                    id INTEGER PRIMARY KEY,
                    category TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'draft'
                )
                """
            )
            await db.execute(
                """
                CREATE TABLE bulk_join_group_targets (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_id INTEGER NOT NULL,
                    success_count INTEGER NOT NULL DEFAULT 0,
                    target_count INTEGER NOT NULL DEFAULT 3,
                    status TEXT NOT NULL DEFAULT 'pending',
                    error_code TEXT NOT NULL DEFAULT '',
                    error_message TEXT NOT NULL DEFAULT '',
                    updated_at TEXT
                )
                """
            )
            await db.execute(
                """
                CREATE TABLE bulk_join_group_attempts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_id INTEGER NOT NULL,
                    target_id INTEGER NOT NULL,
                    account_id INTEGER NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending'
                )
                """
            )
            await db.execute(
                """
                CREATE TABLE bulk_join_group_account_states (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_id INTEGER NOT NULL,
                    account_id INTEGER NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    next_available_at TEXT,
                    floodwait_until TEXT,
                    error_message TEXT NOT NULL DEFAULT '',
                    updated_at TEXT
                )
                """
            )
            await db.execute("INSERT INTO tasks(id, category, status) VALUES (100, 'bulk_join_groups', 'running')")
            await db.execute("INSERT INTO bulk_join_group_targets(task_id, success_count, target_count, status, error_code, error_message) VALUES (100, 0, 3, 'failed', 'NO_AVAILABLE_ACCOUNTS', '没有可用候选账号完成该群覆盖')")
            await db.execute("INSERT INTO bulk_join_group_attempts(task_id, target_id, account_id, status) VALUES (100, 1, 11, 'failed')")
            await db.execute("INSERT INTO bulk_join_group_account_states(task_id, account_id, status, error_message) VALUES (100, 11, 'error', 'proxy error')")
            await db.commit()

        result = await app_db.reset_bulk_join_groups_runtime(100)

        async with aiosqlite.connect(app_db.DB_PATH) as db:
            target_status = await (await db.execute("SELECT status, error_code FROM bulk_join_group_targets WHERE task_id = 100")).fetchone()
            attempts = await (await db.execute("SELECT COUNT(*) FROM bulk_join_group_attempts WHERE task_id = 100")).fetchone()
            account_status = await (await db.execute("SELECT status, error_message FROM bulk_join_group_account_states WHERE task_id = 100")).fetchone()

        assert result == {"ok": False, "message": "任务运行中不能重置运行时状态，请先停止任务"}
        assert target_status == ("failed", "NO_AVAILABLE_ACCOUNTS")
        assert attempts == (1,)
        assert account_status == ("error", "proxy error")

    asyncio.run(run_test())


def test_cannot_find_entity_terminal_error_marks_zero_success_target_failed_and_unclaimable(monkeypatch, tmp_path):
    async def run_test():
        monkeypatch.setattr(app_db, "DB_PATH", tmp_path / "db.sqlite3")

        async with aiosqlite.connect(app_db.DB_PATH) as db:
            await db.execute(
                """
                CREATE TABLE bulk_join_group_targets (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_id INTEGER NOT NULL,
                    tg_resource_id INTEGER,
                    tg_chat_id TEXT NOT NULL DEFAULT '',
                    group_link TEXT NOT NULL DEFAULT '',
                    display_link TEXT NOT NULL DEFAULT '',
                    success_count INTEGER NOT NULL DEFAULT 0,
                    failed_count INTEGER NOT NULL DEFAULT 0,
                    skipped_count INTEGER NOT NULL DEFAULT 0,
                    target_count INTEGER NOT NULL DEFAULT 3,
                    status TEXT NOT NULL DEFAULT 'pending',
                    error_code TEXT NOT NULL DEFAULT '',
                    error_message TEXT NOT NULL DEFAULT '',
                    group_name TEXT NOT NULL DEFAULT '',
                    updated_at TEXT
                )
                """
            )
            await db.execute(
                """
                CREATE TABLE bulk_join_group_attempts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_id INTEGER NOT NULL,
                    target_id INTEGER NOT NULL,
                    account_id INTEGER NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    error_code TEXT NOT NULL DEFAULT '',
                    error_message TEXT NOT NULL DEFAULT '',
                    floodwait_until TEXT NOT NULL DEFAULT '',
                    started_at TEXT,
                    completed_at TEXT,
                    updated_at TEXT
                )
                """
            )
            await db.execute(
                """
                CREATE TABLE account_joined_groups (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    account_id INTEGER NOT NULL,
                    tg_resource_id INTEGER,
                    tg_chat_id TEXT NOT NULL DEFAULT '',
                    link TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'active'
                )
                """
            )
            await db.execute(
                """
                INSERT INTO bulk_join_group_targets(id, task_id, group_link, display_link, target_count, success_count, status)
                VALUES (17, 100, 'tg://chat/3579410128', 'tg://chat/3579410128', 3, 0, 'running')
                """
            )
            await db.execute(
                """
                INSERT INTO bulk_join_group_attempts(task_id, target_id, account_id, status)
                VALUES (100, 17, 36, 'running')
                """
            )
            await db.commit()

        error_message = 'Cannot find any entity corresponding to "tg://chat/3579410128"'
        await app_db.update_bulk_join_attempt_result(
            100,
            17,
            36,
            "failed",
            error_code=runtime._target_error_code(Exception(error_message)),
            error_message=error_message,
        )

        async with aiosqlite.connect(app_db.DB_PATH) as db:
            target = await (await db.execute(
                "SELECT success_count, failed_count, status, error_code, error_message FROM bulk_join_group_targets WHERE id = 17"
            )).fetchone()

        assert target == (0, 1, "failed", "INVALID_GROUP_LINK", error_message)
        assert await app_db.claim_next_bulk_join_target(100, 37) is None

    asyncio.run(run_test())


def test_missing_username_terminal_error_marks_successful_target_partial_and_unclaimable(monkeypatch, tmp_path):
    async def run_test():
        monkeypatch.setattr(app_db, "DB_PATH", tmp_path / "db.sqlite3")

        async with aiosqlite.connect(app_db.DB_PATH) as db:
            await db.execute(
                """
                CREATE TABLE bulk_join_group_targets (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_id INTEGER NOT NULL,
                    tg_resource_id INTEGER,
                    tg_chat_id TEXT NOT NULL DEFAULT '',
                    group_link TEXT NOT NULL DEFAULT '',
                    display_link TEXT NOT NULL DEFAULT '',
                    success_count INTEGER NOT NULL DEFAULT 0,
                    failed_count INTEGER NOT NULL DEFAULT 0,
                    skipped_count INTEGER NOT NULL DEFAULT 0,
                    target_count INTEGER NOT NULL DEFAULT 3,
                    status TEXT NOT NULL DEFAULT 'pending',
                    error_code TEXT NOT NULL DEFAULT '',
                    error_message TEXT NOT NULL DEFAULT '',
                    group_name TEXT NOT NULL DEFAULT '',
                    updated_at TEXT
                )
                """
            )
            await db.execute(
                """
                CREATE TABLE bulk_join_group_attempts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_id INTEGER NOT NULL,
                    target_id INTEGER NOT NULL,
                    account_id INTEGER NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    error_code TEXT NOT NULL DEFAULT '',
                    error_message TEXT NOT NULL DEFAULT '',
                    floodwait_until TEXT NOT NULL DEFAULT '',
                    started_at TEXT,
                    completed_at TEXT,
                    updated_at TEXT
                )
                """
            )
            await db.execute(
                """
                CREATE TABLE account_joined_groups (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    account_id INTEGER NOT NULL,
                    tg_resource_id INTEGER,
                    tg_chat_id TEXT NOT NULL DEFAULT '',
                    link TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'active'
                )
                """
            )
            await db.execute(
                """
                INSERT INTO bulk_join_group_targets(id, task_id, group_link, display_link, target_count, success_count, status)
                VALUES (18, 100, 'https://t.me/jfy9998', 'https://t.me/jfy9998', 3, 1, 'running')
                """
            )
            await db.execute(
                """
                INSERT INTO bulk_join_group_attempts(task_id, target_id, account_id, status)
                VALUES (100, 18, 36, 'success'), (100, 18, 37, 'running')
                """
            )
            await db.commit()

        error_message = 'No user has "jfy9998" as username'
        await app_db.update_bulk_join_attempt_result(
            100,
            18,
            37,
            "failed",
            error_code=runtime._target_error_code(Exception(error_message)),
            error_message=error_message,
        )

        async with aiosqlite.connect(app_db.DB_PATH) as db:
            target = await (await db.execute(
                "SELECT success_count, failed_count, status, error_code, error_message FROM bulk_join_group_targets WHERE id = 18"
            )).fetchone()

        assert target == (1, 1, "partial", "GROUP_NOT_FOUND", error_message)
        assert await app_db.claim_next_bulk_join_target(100, 38) is None

    asyncio.run(run_test())


def test_nobody_using_username_terminal_error_marks_target_failed_and_unclaimable(monkeypatch, tmp_path):
    async def run_test():
        monkeypatch.setattr(app_db, "DB_PATH", tmp_path / "db.sqlite3")

        async with aiosqlite.connect(app_db.DB_PATH) as db:
            await db.execute(
                """
                CREATE TABLE bulk_join_group_targets (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_id INTEGER NOT NULL,
                    tg_resource_id INTEGER,
                    tg_chat_id TEXT NOT NULL DEFAULT '',
                    group_link TEXT NOT NULL DEFAULT '',
                    display_link TEXT NOT NULL DEFAULT '',
                    success_count INTEGER NOT NULL DEFAULT 0,
                    failed_count INTEGER NOT NULL DEFAULT 0,
                    skipped_count INTEGER NOT NULL DEFAULT 0,
                    target_count INTEGER NOT NULL DEFAULT 3,
                    status TEXT NOT NULL DEFAULT 'pending',
                    error_code TEXT NOT NULL DEFAULT '',
                    error_message TEXT NOT NULL DEFAULT '',
                    group_name TEXT NOT NULL DEFAULT '',
                    updated_at TEXT
                )
                """
            )
            await db.execute(
                """
                CREATE TABLE bulk_join_group_attempts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_id INTEGER NOT NULL,
                    target_id INTEGER NOT NULL,
                    account_id INTEGER NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    error_code TEXT NOT NULL DEFAULT '',
                    error_message TEXT NOT NULL DEFAULT '',
                    floodwait_until TEXT NOT NULL DEFAULT '',
                    started_at TEXT,
                    completed_at TEXT,
                    updated_at TEXT
                )
                """
            )
            await db.execute(
                """
                CREATE TABLE account_joined_groups (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    account_id INTEGER NOT NULL,
                    tg_resource_id INTEGER,
                    tg_chat_id TEXT NOT NULL DEFAULT '',
                    link TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'active'
                )
                """
            )
            await db.execute(
                """
                INSERT INTO bulk_join_group_targets(id, task_id, group_link, display_link, target_count, success_count, status)
                VALUES (19, 100, 'https://t.me/example1', 'https://t.me/example1', 3, 0, 'running')
                """
            )
            await db.execute(
                """
                INSERT INTO bulk_join_group_attempts(task_id, target_id, account_id, status)
                VALUES (100, 19, 266, 'running')
                """
            )
            await db.commit()

        error_message = (
            'Nobody is using this username, or the username is unacceptable. If the latter, '
            'it must match r"[a-zA-Z][\\w\\d]{3,30}[a-zA-Z\\d]" (caused by ResolveUsernameRequest)'
        )
        await app_db.update_bulk_join_attempt_result(
            100,
            19,
            266,
            "failed",
            error_code=runtime._target_error_code(Exception(error_message)),
            error_message=error_message,
        )

        async with aiosqlite.connect(app_db.DB_PATH) as db:
            target = await (await db.execute(
                "SELECT success_count, failed_count, status, error_code, error_message FROM bulk_join_group_targets WHERE id = 19"
            )).fetchone()

        assert target == (0, 1, "failed", "INVALID_GROUP_LINK", error_message)
        assert await app_db.claim_next_bulk_join_target(100, 267) is None

    asyncio.run(run_test())


def test_bulk_join_task_replaces_failed_account_while_targets_remain(monkeypatch):
    calls: dict[str, object] = {"accounts": [], "completed": False, "finalized": False}
    pending_batches = [[1], [2]]
    unfinished = [True, True, False]

    async def fake_release_stale(task_id: int):
        return None

    async def fake_config(task_id: int):
        return {"max_concurrent_accounts": 1, "join_interval_seconds": 1, "account_cooldown_hours": 0}

    async def fake_is_task_stopped(task_id: int):
        return False

    async def fake_has_unfinished(task_id: int):
        return unfinished.pop(0) if unfinished else False

    async def fake_restore_due(task_id: int):
        return 0

    async def fake_record_preexisting(task_id: int):
        return {"ok": True, "recorded": 0}

    async def fake_fetch_pending(task_id: int, limit: int):
        return pending_batches.pop(0) if pending_batches else []

    async def fake_run_account(task_id: int, account_id: int, config: dict):
        calls["accounts"].append(account_id)
        if account_id == 1:
            return {"ok": False, "message": "账号上线失败"}
        return {"ok": True}

    async def fake_set_task_status(task_id: int, status: str):
        if status == "completed":
            calls["completed"] = True

    async def fake_finalize_unmet(task_id: int):
        calls["finalized"] = True
        return {"ok": True}

    async def run_test():
        monkeypatch.setattr(runtime, "_release_stale_running_records", fake_release_stale)
        monkeypatch.setattr(runtime, "fetch_bulk_join_groups_config", fake_config)
        monkeypatch.setattr(runtime, "_record_preexisting_memberships", fake_record_preexisting)
        monkeypatch.setattr(runtime, "_is_task_stopped", fake_is_task_stopped)
        monkeypatch.setattr(runtime, "_has_unfinished_targets", fake_has_unfinished)
        monkeypatch.setattr(runtime, "restore_due_bulk_join_accounts", fake_restore_due)
        monkeypatch.setattr(runtime, "fetch_pending_bulk_join_account_ids", fake_fetch_pending)
        monkeypatch.setattr(runtime, "_run_account", fake_run_account)
        monkeypatch.setattr(runtime, "_set_task_status", fake_set_task_status)
        monkeypatch.setattr(runtime, "finalize_unmet_bulk_join_targets", fake_finalize_unmet)

        await runtime.run_bulk_join_groups_task(100)

        assert calls["accounts"] == [1, 2]
        assert calls["completed"] is True
        assert calls["finalized"] is False

    asyncio.run(run_test())


def test_bulk_join_task_refills_finished_worker_without_waiting_for_other_workers(monkeypatch):
    calls: dict[str, object] = {"accounts": [], "completed": False, "finalized": False}
    pending_batches = [[1, 2], [3]]
    targets_done = False
    worker_two_running = asyncio.Event()
    third_started = asyncio.Event()

    async def fake_release_stale(task_id: int):
        return None

    async def fake_config(task_id: int):
        return {"max_concurrent_accounts": 2, "join_interval_seconds": 1, "account_cooldown_hours": 0}

    async def fake_is_task_stopped(task_id: int):
        return False

    async def fake_has_unfinished(task_id: int):
        return not targets_done

    async def fake_restore_due(task_id: int):
        return 0

    async def fake_record_preexisting(task_id: int):
        return {"ok": True, "recorded": 0}

    async def fake_fetch_pending(task_id: int, limit: int):
        assert limit <= 2
        return pending_batches.pop(0)[:limit] if pending_batches else []

    async def fake_run_account(task_id: int, account_id: int, config: dict):
        nonlocal targets_done
        calls["accounts"].append(account_id)
        if account_id == 1:
            return {"ok": False, "message": "账号上线失败"}
        if account_id == 2:
            worker_two_running.set()
            await third_started.wait()
            return {"ok": True}
        assert account_id == 3
        assert worker_two_running.is_set()
        third_started.set()
        targets_done = True
        return {"ok": True}

    async def fake_set_task_status(task_id: int, status: str):
        if status == "completed":
            calls["completed"] = True

    async def fake_finalize_unmet(task_id: int):
        calls["finalized"] = True
        return {"ok": True}

    async def run_test():
        monkeypatch.setattr(runtime, "_release_stale_running_records", fake_release_stale)
        monkeypatch.setattr(runtime, "fetch_bulk_join_groups_config", fake_config)
        # This scenario requires two slots regardless of the local test database's plan.
        monkeypatch.setattr(runtime, "fetch_license_quota", AsyncMock(return_value={"max_bulk_join_concurrent_accounts": 2}))
        monkeypatch.setattr(runtime, "_record_preexisting_memberships", fake_record_preexisting)
        monkeypatch.setattr(runtime, "_is_task_stopped", fake_is_task_stopped)
        monkeypatch.setattr(runtime, "_has_unfinished_targets", fake_has_unfinished)
        monkeypatch.setattr(runtime, "restore_due_bulk_join_accounts", fake_restore_due)
        monkeypatch.setattr(runtime, "fetch_pending_bulk_join_account_ids", fake_fetch_pending)
        monkeypatch.setattr(runtime, "_run_account", fake_run_account)
        monkeypatch.setattr(runtime, "_set_task_status", fake_set_task_status)
        monkeypatch.setattr(runtime, "finalize_unmet_bulk_join_targets", fake_finalize_unmet)

        await runtime.run_bulk_join_groups_task(100)

        assert calls["accounts"] == [1, 2, 3]
        assert calls["completed"] is True
        assert calls["finalized"] is False

    asyncio.run(run_test())


def test_bulk_join_task_does_not_exceed_max_concurrent_accounts(monkeypatch):
    calls: dict[str, object] = {"accounts": [], "completed": False, "max_running": 0}
    pending_batches = [[1, 2], [3], [4]]
    running_accounts: set[int] = set()
    started_count = 0
    targets_done = False

    async def fake_release_stale(task_id: int):
        return None

    async def fake_config(task_id: int):
        return {"max_concurrent_accounts": 2, "join_interval_seconds": 1, "account_cooldown_hours": 0}

    async def fake_is_task_stopped(task_id: int):
        return False

    async def fake_has_unfinished(task_id: int):
        return not targets_done

    async def fake_restore_due(task_id: int):
        return 0

    async def fake_record_preexisting(task_id: int):
        return {"ok": True, "recorded": 0}

    async def fake_fetch_pending(task_id: int, limit: int):
        assert limit <= 2
        return pending_batches.pop(0)[:limit] if pending_batches else []

    async def fake_run_account(task_id: int, account_id: int, config: dict):
        nonlocal started_count, targets_done
        calls["accounts"].append(account_id)
        running_accounts.add(account_id)
        calls["max_running"] = max(int(calls["max_running"]), len(running_accounts))
        assert len(running_accounts) <= 2
        started_count += 1
        await asyncio.sleep(0)
        if started_count >= 4:
            targets_done = True
        running_accounts.remove(account_id)
        return {"ok": True}

    async def fake_set_task_status(task_id: int, status: str):
        if status == "completed":
            calls["completed"] = True

    async def fake_finalize_unmet(task_id: int):
        raise AssertionError("targets should complete before accounts are exhausted")

    async def run_test():
        monkeypatch.setattr(runtime, "_release_stale_running_records", fake_release_stale)
        monkeypatch.setattr(runtime, "fetch_bulk_join_groups_config", fake_config)
        # This scenario requires two slots regardless of the local test database's plan.
        monkeypatch.setattr(runtime, "fetch_license_quota", AsyncMock(return_value={"max_bulk_join_concurrent_accounts": 2}))
        monkeypatch.setattr(runtime, "_record_preexisting_memberships", fake_record_preexisting)
        monkeypatch.setattr(runtime, "_is_task_stopped", fake_is_task_stopped)
        monkeypatch.setattr(runtime, "_has_unfinished_targets", fake_has_unfinished)
        monkeypatch.setattr(runtime, "restore_due_bulk_join_accounts", fake_restore_due)
        monkeypatch.setattr(runtime, "fetch_pending_bulk_join_account_ids", fake_fetch_pending)
        monkeypatch.setattr(runtime, "_run_account", fake_run_account)
        monkeypatch.setattr(runtime, "_set_task_status", fake_set_task_status)
        monkeypatch.setattr(runtime, "finalize_unmet_bulk_join_targets", fake_finalize_unmet)

        await runtime.run_bulk_join_groups_task(100)

        assert calls["accounts"] == [1, 2, 3, 4]
        assert calls["max_running"] == 2
        assert calls["completed"] is True

    asyncio.run(run_test())


def test_bulk_join_task_logs_when_unfinished_targets_have_no_pending_accounts(monkeypatch):
    calls: dict[str, object] = {"completed": False, "finalized": False, "events": []}

    async def fake_release_stale(task_id: int):
        return None

    async def fake_config(task_id: int):
        return {"max_concurrent_accounts": 1, "join_interval_seconds": 1, "account_cooldown_hours": 0}

    async def fake_is_task_stopped(task_id: int):
        return False

    async def fake_has_unfinished(task_id: int):
        return True

    async def fake_restore_due(task_id: int):
        return 0

    async def fake_fetch_pending(task_id: int, limit: int):
        return []

    async def fake_run_account(*args, **kwargs):
        raise AssertionError("no account should run when pending account list is empty")

    async def fake_set_task_status(task_id: int, status: str):
        if status == "completed":
            calls["completed"] = True

    async def fake_finalize_unmet(task_id: int):
        calls["finalized"] = True
        return {"ok": True, "updated": 1}

    async def fake_log_event(*args, **kwargs):
        calls["events"].append((args, kwargs))
        return None

    async def run_test():
        monkeypatch.setattr(runtime, "_release_stale_running_records", fake_release_stale)
        monkeypatch.setattr(runtime, "fetch_bulk_join_groups_config", fake_config)
        monkeypatch.setattr(runtime, "_is_task_stopped", fake_is_task_stopped)
        monkeypatch.setattr(runtime, "_has_unfinished_targets", fake_has_unfinished)
        monkeypatch.setattr(runtime, "restore_due_bulk_join_accounts", fake_restore_due)
        monkeypatch.setattr(runtime, "fetch_pending_bulk_join_account_ids", fake_fetch_pending)
        monkeypatch.setattr(runtime, "_run_account", fake_run_account)
        monkeypatch.setattr(runtime, "_set_task_status", fake_set_task_status)
        monkeypatch.setattr(runtime, "finalize_unmet_bulk_join_targets", fake_finalize_unmet)
        monkeypatch.setattr(runtime, "_log_event", fake_log_event)

        await runtime.run_bulk_join_groups_task(100)

        assert calls["finalized"] is True
        assert calls["completed"] is True
        assert len(calls["events"]) == 1
        event_args, _ = calls["events"][0]
        assert event_args[0] == "warning"
        assert event_args[1] == "bulk_join_no_available_accounts"
        assert "没有可用账号继续派发" in event_args[2]

    asyncio.run(run_test())


def test_join_limit_error_account_state_is_not_restored_by_due_cooldown(monkeypatch, tmp_path):
    async def run_test():
        monkeypatch.setattr(app_db, "DB_PATH", tmp_path / "db.sqlite3")

        async with aiosqlite.connect(app_db.DB_PATH) as db:
            await db.execute(
                """
                CREATE TABLE bulk_join_group_account_states (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_id INTEGER NOT NULL,
                    account_id INTEGER NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    next_available_at TEXT,
                    floodwait_until TEXT,
                    error_message TEXT NOT NULL DEFAULT '',
                    updated_at TEXT
                )
                """
            )
            await db.execute(
                """
                INSERT INTO bulk_join_group_account_states(task_id, account_id, status, next_available_at, floodwait_until, error_message)
                VALUES
                    (100, 36, 'error', '2000-01-01 00:00:00', '2000-01-01T00:00:00+00:00', '账号已达到 Telegram 加群/频道数量上限'),
                    (100, 37, 'cooldown', '2000-01-01 00:00:00', '2000-01-01T00:00:00+00:00', '触发限流')
                """
            )
            await db.commit()

        restored = await app_db.restore_due_bulk_join_accounts(100)

        async with aiosqlite.connect(app_db.DB_PATH) as db:
            cursor = await db.execute(
                """
                SELECT account_id, status, next_available_at, floodwait_until, error_message
                FROM bulk_join_group_account_states
                WHERE task_id = 100
                ORDER BY account_id
                """
            )
            rows = await cursor.fetchall()
            await cursor.close()

        assert restored == 1
        assert rows[0] == (36, "error", "2000-01-01 00:00:00", "2000-01-01T00:00:00+00:00", "账号已达到 Telegram 加群/频道数量上限")
        assert rows[1] == (37, "pending", None, None, "")

    asyncio.run(run_test())


def test_has_unfinished_targets_ignores_non_retryable_partial_targets(monkeypatch, tmp_path):
    async def run_test():
        monkeypatch.setattr(runtime, "DB_PATH", tmp_path / "runtime.sqlite3")

        async with aiosqlite.connect(runtime.DB_PATH) as db:
            await db.execute(
                """
                CREATE TABLE bulk_join_group_targets (
                    id INTEGER PRIMARY KEY,
                    task_id INTEGER NOT NULL,
                    success_count INTEGER NOT NULL DEFAULT 0,
                    target_count INTEGER NOT NULL DEFAULT 3,
                    status TEXT NOT NULL DEFAULT 'pending',
                    error_code TEXT NOT NULL DEFAULT ''
                )
                """
            )
            await db.execute(
                """
                INSERT INTO bulk_join_group_targets(id, task_id, success_count, target_count, status, error_code)
                VALUES (1, 100, 1, 3, 'partial', 'GROUP_NOT_FOUND')
                """
            )
            await db.commit()

        assert await runtime._has_unfinished_targets(100) is False

        async with aiosqlite.connect(runtime.DB_PATH) as db:
            await db.execute(
                """
                INSERT INTO bulk_join_group_targets(id, task_id, success_count, target_count, status, error_code)
                VALUES (2, 100, 1, 3, 'partial', 'NO_AVAILABLE_ACCOUNTS')
                """
            )
            await db.commit()

        assert await runtime._has_unfinished_targets(100) is True

    asyncio.run(run_test())


def test_release_stale_running_records_frees_attempts_and_accounts(monkeypatch, tmp_path):
    async def run_test():
        monkeypatch.setattr(runtime, "DB_PATH", tmp_path / "runtime.sqlite3")

        async with aiosqlite.connect(runtime.DB_PATH) as db:
            await db.execute(
                """
                CREATE TABLE bulk_join_group_attempts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_id INTEGER NOT NULL,
                    target_id INTEGER NOT NULL,
                    account_id INTEGER NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    error_code TEXT NOT NULL DEFAULT '',
                    error_message TEXT NOT NULL DEFAULT '',
                    completed_at TEXT,
                    updated_at TEXT
                )
                """
            )
            await db.execute(
                """
                CREATE TABLE bulk_join_group_account_states (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_id INTEGER NOT NULL,
                    account_id INTEGER NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    error_message TEXT NOT NULL DEFAULT '',
                    updated_at TEXT
                )
                """
            )
            await db.execute(
                """
                INSERT INTO bulk_join_group_attempts(task_id, target_id, account_id, status)
                VALUES (100, 7, 36, 'running'), (101, 8, 37, 'running')
                """
            )
            await db.execute(
                """
                INSERT INTO bulk_join_group_account_states(task_id, account_id, status, error_message)
                VALUES (100, 36, 'running', 'in progress'), (101, 37, 'running', 'other task')
                """
            )
            await db.commit()

        await runtime._release_stale_running_records(100)

        async with aiosqlite.connect(runtime.DB_PATH) as db:
            attempt_cursor = await db.execute(
                """
                SELECT status, error_code, error_message, completed_at
                FROM bulk_join_group_attempts
                WHERE task_id = 100 AND target_id = 7 AND account_id = 36
                """
            )
            attempt = await attempt_cursor.fetchone()
            await attempt_cursor.close()
            other_attempt_cursor = await db.execute(
                "SELECT status FROM bulk_join_group_attempts WHERE task_id = 101"
            )
            other_attempt = await other_attempt_cursor.fetchone()
            await other_attempt_cursor.close()
            state_cursor = await db.execute(
                """
                SELECT status, error_message
                FROM bulk_join_group_account_states
                WHERE task_id = 100 AND account_id = 36
                """
            )
            state = await state_cursor.fetchone()
            await state_cursor.close()
            other_state_cursor = await db.execute(
                "SELECT status, error_message FROM bulk_join_group_account_states WHERE task_id = 101"
            )
            other_state = await other_state_cursor.fetchone()
            await other_state_cursor.close()

        assert attempt is not None
        assert attempt[0] == "failed"
        assert attempt[1] == "STALE_RUNTIME"
        assert "释放目标给其它账号" in attempt[2]
        assert attempt[3]
        assert other_attempt == ("running",)
        assert state == ("pending", "")
        assert other_state == ("running", "other task")

    asyncio.run(run_test())


def test_record_preexisting_memberships_counts_already_joined_accounts(monkeypatch, tmp_path):
    async def run_test():
        monkeypatch.setattr(runtime, "DB_PATH", tmp_path / "runtime.sqlite3")

        async with aiosqlite.connect(runtime.DB_PATH) as db:
            await db.execute(
                """
                CREATE TABLE bulk_join_group_targets (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_id INTEGER NOT NULL,
                    tg_resource_id INTEGER,
                    tg_chat_id TEXT NOT NULL DEFAULT '',
                    group_link TEXT NOT NULL DEFAULT '',
                    display_link TEXT NOT NULL DEFAULT '',
                    target_count INTEGER NOT NULL DEFAULT 3,
                    success_count INTEGER NOT NULL DEFAULT 0,
                    status TEXT NOT NULL DEFAULT 'pending',
                    updated_at TEXT
                )
                """
            )
            await db.execute(
                """
                CREATE TABLE bulk_join_group_attempts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_id INTEGER NOT NULL,
                    target_id INTEGER NOT NULL,
                    account_id INTEGER NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    error_code TEXT NOT NULL DEFAULT '',
                    error_message TEXT NOT NULL DEFAULT '',
                    started_at TEXT,
                    completed_at TEXT
                )
                """
            )
            await db.execute(
                """
                CREATE TABLE bulk_join_group_account_states (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_id INTEGER NOT NULL,
                    account_id INTEGER NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending'
                )
                """
            )
            await db.execute(
                """
                CREATE TABLE account_joined_groups (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    account_id INTEGER NOT NULL,
                    tg_resource_id INTEGER,
                    tg_chat_id TEXT NOT NULL,
                    link TEXT NOT NULL DEFAULT '',
                    send_restricted_until TEXT,
                    status TEXT NOT NULL DEFAULT 'active'
                )
                """
            )
            # Insert target group
            await db.execute(
                """
                INSERT INTO bulk_join_group_targets(id, task_id, tg_resource_id, tg_chat_id, group_link, display_link, target_count, success_count, status)
                VALUES (10, 200, 5, '1001', 'https://t.me/test_group', 'https://t.me/test_group', 3, 0, 'pending')
                """
            )
            # Insert account states (3 accounts in pool)
            await db.execute(
                """
                INSERT INTO bulk_join_group_account_states(task_id, account_id, status)
                VALUES (200, 1, 'pending'), (200, 2, 'pending'), (200, 3, 'pending')
                """
            )
            # Two accounts already in the group
            await db.execute(
                """
                INSERT INTO account_joined_groups(account_id, tg_resource_id, tg_chat_id, link, status)
                VALUES (1, 5, '1001', 'https://t.me/test_group', 'active'),
                       (2, 5, '1001', 'https://t.me/test_group', 'active')
                """
            )
            await db.commit()

        logged_events = []

        async def fake_log_event(level: str, event_type: str, message: str, details: dict):
            logged_events.append((level, event_type, message, details))

        monkeypatch.setattr(runtime, "_log_event", fake_log_event)

        result = await runtime._record_preexisting_memberships(200)

        assert result["ok"] is True
        assert result["recorded"] == 2

        async with aiosqlite.connect(runtime.DB_PATH) as db:
            # Check attempts were created
            attempt_cursor = await db.execute(
                "SELECT account_id, status, error_code, error_message FROM bulk_join_group_attempts WHERE task_id = 200 ORDER BY account_id"
            )
            attempts = await attempt_cursor.fetchall()
            await attempt_cursor.close()

            # Check target success_count was updated
            target_cursor = await db.execute(
                "SELECT success_count, status FROM bulk_join_group_targets WHERE id = 10"
            )
            target = await target_cursor.fetchone()
            await target_cursor.close()

        assert len(attempts) == 2
        assert attempts[0] == (1, "success", "ALREADY_JOINED", "已在群内，计入覆盖数")
        assert attempts[1] == (2, "success", "ALREADY_JOINED", "已在群内，计入覆盖数")
        assert target == (2, "pending")  # success_count=2, still pending (need 3 total)

        assert len(logged_events) == 1
        assert logged_events[0][0] == "info"
        assert logged_events[0][1] == "bulk_join_preexisting_recorded"
        assert "2 个预存在的群成员关系" in logged_events[0][2]

    asyncio.run(run_test())


def test_record_preexisting_memberships_marks_target_success_when_quota_met(monkeypatch, tmp_path):
    async def run_test():
        monkeypatch.setattr(runtime, "DB_PATH", tmp_path / "runtime.sqlite3")

        async with aiosqlite.connect(runtime.DB_PATH) as db:
            await db.execute(
                """
                CREATE TABLE bulk_join_group_targets (
                    id INTEGER PRIMARY KEY,
                    task_id INTEGER NOT NULL,
                    tg_resource_id INTEGER,
                    tg_chat_id TEXT NOT NULL DEFAULT '',
                    group_link TEXT NOT NULL DEFAULT '',
                    display_link TEXT NOT NULL DEFAULT '',
                    target_count INTEGER NOT NULL DEFAULT 2,
                    success_count INTEGER NOT NULL DEFAULT 0,
                    status TEXT NOT NULL DEFAULT 'pending',
                    updated_at TEXT
                )
                """
            )
            await db.execute(
                """
                CREATE TABLE bulk_join_group_attempts (
                    id INTEGER PRIMARY KEY,
                    task_id INTEGER NOT NULL,
                    target_id INTEGER NOT NULL,
                    account_id INTEGER NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    error_code TEXT NOT NULL DEFAULT '',
                    error_message TEXT NOT NULL DEFAULT '',
                    started_at TEXT,
                    completed_at TEXT
                )
                """
            )
            await db.execute(
                """
                CREATE TABLE bulk_join_group_account_states (
                    id INTEGER PRIMARY KEY,
                    task_id INTEGER NOT NULL,
                    account_id INTEGER NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending'
                )
                """
            )
            await db.execute(
                """
                CREATE TABLE account_joined_groups (
                    id INTEGER PRIMARY KEY,
                    account_id INTEGER NOT NULL,
                    tg_resource_id INTEGER,
                    tg_chat_id TEXT NOT NULL,
                    link TEXT NOT NULL DEFAULT '',
                    send_restricted_until TEXT,
                    status TEXT NOT NULL DEFAULT 'active'
                )
                """
            )
            # Target needs 2 accounts
            await db.execute(
                """
                INSERT INTO bulk_join_group_targets(id, task_id, tg_chat_id, group_link, display_link, target_count, success_count, status)
                VALUES (11, 201, '2002', 'https://t.me/full_group', 'https://t.me/full_group', 2, 0, 'pending')
                """
            )
            await db.execute(
                """
                INSERT INTO bulk_join_group_account_states(task_id, account_id, status)
                VALUES (201, 10, 'pending'), (201, 11, 'pending')
                """
            )
            # Both accounts already in group
            await db.execute(
                """
                INSERT INTO account_joined_groups(account_id, tg_chat_id, link, status)
                VALUES (10, '2002', 'https://t.me/full_group', 'active'),
                       (11, '2002', 'https://t.me/full_group', 'active')
                """
            )
            await db.commit()

        async def fake_log_event(*args, **kwargs):
            pass

        monkeypatch.setattr(runtime, "_log_event", fake_log_event)

        result = await runtime._record_preexisting_memberships(201)

        assert result["ok"] is True
        assert result["recorded"] == 2

        async with aiosqlite.connect(runtime.DB_PATH) as db:
            target_cursor = await db.execute(
                "SELECT success_count, status FROM bulk_join_group_targets WHERE id = 11"
            )
            target = await target_cursor.fetchone()
            await target_cursor.close()

        assert target == (2, "success")  # Reached target_count, marked as success

    asyncio.run(run_test())


def test_record_preexisting_memberships_does_not_overcount_past_target_quota(monkeypatch, tmp_path):
    async def run_test():
        monkeypatch.setattr(runtime, "DB_PATH", tmp_path / "runtime.sqlite3")

        async with aiosqlite.connect(runtime.DB_PATH) as db:
            await db.execute(
                """
                CREATE TABLE bulk_join_group_targets (
                    id INTEGER PRIMARY KEY,
                    task_id INTEGER NOT NULL,
                    tg_resource_id INTEGER,
                    tg_chat_id TEXT NOT NULL DEFAULT '',
                    group_link TEXT NOT NULL DEFAULT '',
                    display_link TEXT NOT NULL DEFAULT '',
                    target_count INTEGER NOT NULL DEFAULT 2,
                    success_count INTEGER NOT NULL DEFAULT 0,
                    status TEXT NOT NULL DEFAULT 'pending',
                    updated_at TEXT
                )
                """
            )
            await db.execute(
                """
                CREATE TABLE bulk_join_group_attempts (
                    id INTEGER PRIMARY KEY,
                    task_id INTEGER NOT NULL,
                    target_id INTEGER NOT NULL,
                    account_id INTEGER NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    error_code TEXT NOT NULL DEFAULT '',
                    error_message TEXT NOT NULL DEFAULT '',
                    started_at TEXT,
                    completed_at TEXT
                )
                """
            )
            await db.execute(
                """
                CREATE TABLE bulk_join_group_account_states (
                    id INTEGER PRIMARY KEY,
                    task_id INTEGER NOT NULL,
                    account_id INTEGER NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending'
                )
                """
            )
            await db.execute(
                """
                CREATE TABLE account_joined_groups (
                    id INTEGER PRIMARY KEY,
                    account_id INTEGER NOT NULL,
                    tg_resource_id INTEGER,
                    tg_chat_id TEXT NOT NULL,
                    link TEXT NOT NULL DEFAULT '',
                    send_restricted_until TEXT,
                    status TEXT NOT NULL DEFAULT 'active'
                )
                """
            )
            await db.execute(
                """
                INSERT INTO bulk_join_group_targets(id, task_id, tg_chat_id, group_link, display_link, target_count, success_count, status)
                VALUES (12, 202, '3003', 'https://t.me/quota_group', 'https://t.me/quota_group', 2, 0, 'pending')
                """
            )
            await db.execute(
                """
                INSERT INTO bulk_join_group_account_states(task_id, account_id, status)
                VALUES (202, 20, 'pending'), (202, 21, 'pending'), (202, 22, 'pending')
                """
            )
            await db.execute(
                """
                INSERT INTO account_joined_groups(account_id, tg_chat_id, link, status)
                VALUES (20, '3003', 'https://t.me/quota_group', 'active'),
                       (21, '3003', 'https://t.me/quota_group', 'active'),
                       (22, '3003', 'https://t.me/quota_group', 'active')
                """
            )
            await db.commit()

        async def fake_log_event(*args, **kwargs):
            pass

        monkeypatch.setattr(runtime, "_log_event", fake_log_event)

        result = await runtime._record_preexisting_memberships(202)

        async with aiosqlite.connect(runtime.DB_PATH) as db:
            target = await (await db.execute("SELECT success_count, status FROM bulk_join_group_targets WHERE id = 12")).fetchone()
            attempt_count = await (await db.execute("SELECT COUNT(*) FROM bulk_join_group_attempts WHERE task_id = 202 AND target_id = 12")).fetchone()

        assert result["recorded"] == 2
        assert target == (2, "success")
        assert attempt_count == (2,)

    asyncio.run(run_test())


def test_run_account_treats_already_joined_error_as_success(monkeypatch, tmp_path):
    calls: dict[str, object] = {"attempts": [], "events": [], "states": [], "record_joined": []}
    targets = [{"id": 9, "display_link": "https://t.me/already_member_group"}]

    async def fake_update_account_state(*args, **kwargs):
        calls["states"].append((args, kwargs))
        return None

    async def fake_runtime_ready(*args, **kwargs):
        return {"ok": True}

    async def fake_is_task_stopped(task_id: int):
        return False

    async def fake_claim_next_target(task_id: int, account_id: int):
        if targets:
            return targets.pop(0)
        return None

    async def fake_check_account_risk(*args, **kwargs):
        return {"allow": True}

    async def fake_join_group(*args, **kwargs):
        raise Exception("USER_ALREADY_PARTICIPANT")

    async def fake_update_attempt_result(*args, **kwargs):
        calls["attempts"].append((args, kwargs))
        return None

    async def fake_log_event(*args, **kwargs):
        calls["events"].append((args, kwargs))
        return None

    async def fake_record_account_joined_group(account_id: int, group_link: str, entity: object):
        calls["record_joined"].append((account_id, group_link, entity))
        return None

    async def fake_sleep(*args, **kwargs):
        return None

    async def run_test():
        monkeypatch.setattr(runtime, "DB_PATH", tmp_path / "runtime.sqlite3")
        monkeypatch.setattr(runtime, "TELEGRAM_CLIENTS", {40: object()})
        monkeypatch.setattr(runtime, "update_bulk_join_account_state", fake_update_account_state)
        monkeypatch.setattr(runtime, "_ensure_account_runtime_ready", fake_runtime_ready)
        monkeypatch.setattr(runtime, "_is_task_stopped", fake_is_task_stopped)
        monkeypatch.setattr(runtime, "claim_next_bulk_join_target", fake_claim_next_target)
        monkeypatch.setattr(runtime, "_check_account_risk", fake_check_account_risk)
        monkeypatch.setattr(runtime, "_join_group", fake_join_group)
        monkeypatch.setattr(runtime, "update_bulk_join_attempt_result", fake_update_attempt_result)
        monkeypatch.setattr(runtime, "_log_event", fake_log_event)
        monkeypatch.setattr(runtime, "_record_account_joined_group", fake_record_account_joined_group)
        monkeypatch.setattr(runtime.asyncio, "sleep", fake_sleep)

        result = await runtime._run_account(100, 40, {"join_interval_seconds": 1, "account_cooldown_hours": 0})

        assert result == {"ok": True}
        attempt_args, attempt_kwargs = calls["attempts"][0]
        assert attempt_args[3] == "success"
        assert attempt_kwargs["error_code"] == "ALREADY_JOINED"
        assert "已在群内，计入覆盖数" in attempt_kwargs["error_message"]

        event_args, _ = calls["events"][0]
        assert event_args[0] == "info"
        assert event_args[1] == "bulk_join_group_already_joined"
        assert "已在群内" in event_args[2]

        final_state_args, final_state_kwargs = calls["states"][-1]
        assert final_state_args[2] == "completed"
        assert final_state_kwargs["success_delta"] == 1
        assert final_state_kwargs["failed_delta"] == 0
        assert final_state_kwargs["skipped_delta"] == 0

        assert len(calls["record_joined"]) == 1
        assert calls["record_joined"][0][0] == 40
        assert calls["record_joined"][0][1] == "https://t.me/already_member_group"

    asyncio.run(run_test())


def test_bulk_join_task_detail_keeps_account_group_ids(monkeypatch, tmp_path):
    async def run_test():
        monkeypatch.setattr(app_db, "DATA_DIR", tmp_path)
        monkeypatch.setattr(app_db, "DB_PATH", tmp_path / "db.sqlite3")
        await app_db.initialize_database()

        async with aiosqlite.connect(app_db.DB_PATH) as db:
            group_cursor = await db.execute("INSERT INTO account_groups(name) VALUES ('Ops')")
            account_group_id = int(group_cursor.lastrowid or 0)
            await group_cursor.close()
            account_cursor = await db.execute(
                "INSERT INTO accounts(group_id, phone, display_name, group_name) VALUES (?, '+10001', 'Account 1', 'Ops')",
                (account_group_id,),
            )
            await account_cursor.close()
            await db.commit()

        created = await app_db.create_bulk_join_groups_task(
            {
                "name": "Bulk join persistence test",
                "targets": [{"group_link": "https://t.me/example_group"}],
                "account_group_ids": [account_group_id],
                "account_ids": [],
            },
            "draft",
        )

        assert created["ok"] is True
        detail = await app_db.fetch_bulk_join_groups_task_detail(int(created["id"]))
        assert detail["ok"] is True
        assert detail["account_group_ids"] == [account_group_id]

    asyncio.run(run_test())


def test_update_bulk_join_groups_task_deletes_removed_target_attempts(monkeypatch, tmp_path):
    async def run_test():
        monkeypatch.setattr(app_db, "DATA_DIR", tmp_path)
        monkeypatch.setattr(app_db, "DB_PATH", tmp_path / "db.sqlite3")
        await app_db.initialize_database()

        async with aiosqlite.connect(app_db.DB_PATH) as db:
            group_cursor = await db.execute("INSERT INTO account_groups(name) VALUES ('Ops')")
            account_group_id = int(group_cursor.lastrowid or 0)
            await group_cursor.close()
            await db.execute(
                "INSERT INTO accounts(group_id, phone, display_name, group_name) VALUES (?, '+10001', 'Account 1', 'Ops')",
                (account_group_id,),
            )
            await db.commit()

        created = await app_db.create_bulk_join_groups_task(
            {
                "name": "Bulk join update remove target",
                "targets": [
                    {"group_link": "https://t.me/keep_group"},
                    {"group_link": "https://t.me/remove_group"},
                ],
                "account_group_ids": [account_group_id],
                "account_ids": [],
            },
            "draft",
        )
        task_id = int(created["id"])

        async with aiosqlite.connect(app_db.DB_PATH) as db:
            removed_target = await (
                await db.execute("SELECT id FROM bulk_join_group_targets WHERE task_id = ? AND group_link = 'remove_group'", (task_id,))
            ).fetchone()
            assert removed_target is not None
            await db.execute(
                "INSERT INTO bulk_join_group_attempts(task_id, target_id, account_id, status, error_code) VALUES (?, ?, 1, 'failed', 'NO_AVAILABLE_ACCOUNTS')",
                (task_id, int(removed_target[0])),
            )
            await db.commit()

        result = await app_db.update_bulk_join_groups_task(
            task_id,
            {
                "name": "Bulk join update remove target",
                "targets": [{"group_link": "https://t.me/keep_group"}],
                "account_group_ids": [account_group_id],
                "account_ids": [],
            },
            "draft",
        )

        async with aiosqlite.connect(app_db.DB_PATH) as db:
            targets = await (await db.execute("SELECT group_link FROM bulk_join_group_targets WHERE task_id = ? ORDER BY group_link", (task_id,))).fetchall()
            attempts = await (await db.execute("SELECT COUNT(*) FROM bulk_join_group_attempts WHERE task_id = ?", (task_id,))).fetchone()

        assert result == {"ok": True, "updated": 1}
        assert targets == [("keep_group",)]
        assert attempts == (0,)

    asyncio.run(run_test())


def test_update_bulk_join_groups_task_reconciles_status_when_quota_changes(monkeypatch, tmp_path):
    async def allow_feature_quota(*_args, **_kwargs):
        return None

    async def run_test():
        monkeypatch.setattr(app_db, "check_bulk_join_groups_quota", allow_feature_quota)
        monkeypatch.setattr(app_db, "DATA_DIR", tmp_path)
        monkeypatch.setattr(app_db, "DB_PATH", tmp_path / "db.sqlite3")
        await app_db.initialize_database()

        async with aiosqlite.connect(app_db.DB_PATH) as db:
            group_cursor = await db.execute("INSERT INTO account_groups(name) VALUES ('Ops')")
            account_group_id = int(group_cursor.lastrowid or 0)
            await group_cursor.close()
            await db.execute(
                "INSERT INTO accounts(group_id, phone, display_name, group_name) VALUES (?, '+10001', 'Account 1', 'Ops')",
                (account_group_id,),
            )
            await db.commit()

        payload = {
            "name": "Bulk join quota update",
            "target_accounts_per_group": 15,
            "targets": [{"group_link": "https://t.me/quota_group"}],
            "account_group_ids": [account_group_id],
            "account_ids": [],
        }
        created = await app_db.create_bulk_join_groups_task(payload, "draft")
        task_id = int(created["id"])

        async with aiosqlite.connect(app_db.DB_PATH) as db:
            await db.execute(
                """
                UPDATE bulk_join_group_targets
                SET success_count = 9, status = 'partial', error_code = 'TARGET_UNMET', error_message = '未达到目标覆盖数'
                WHERE task_id = ?
                """,
                (task_id,),
            )
            await db.commit()

        payload["target_accounts_per_group"] = 5
        lowered = await app_db.update_bulk_join_groups_task(task_id, payload, "draft")
        async with aiosqlite.connect(app_db.DB_PATH) as db:
            target = await (
                await db.execute(
                    "SELECT target_count, success_count, status, error_code, error_message FROM bulk_join_group_targets WHERE task_id = ?",
                    (task_id,),
                )
            ).fetchone()

        assert lowered == {"ok": True, "updated": 1}
        assert target == (5, 9, "success", "", "")

        payload["target_accounts_per_group"] = 12
        raised = await app_db.update_bulk_join_groups_task(task_id, payload, "draft")
        async with aiosqlite.connect(app_db.DB_PATH) as db:
            target = await (
                await db.execute(
                    "SELECT target_count, success_count, status, error_code, error_message FROM bulk_join_group_targets WHERE task_id = ?",
                    (task_id,),
                )
            ).fetchone()

        assert raised == {"ok": True, "updated": 1}
        assert target == (12, 9, "partial", "", "")

    asyncio.run(run_test())


def test_free_bulk_join_license_quota_rejects_oversized_task(monkeypatch):
    async def free_quota():
        return dict(app_db.license_state.DEFAULT_QUOTAS["free"])

    async def run_test():
        monkeypatch.setattr(app_db, "fetch_license_quota", free_quota)
        result = await app_db.check_bulk_join_groups_quota({
            "targets": [{"group_link": f"https://t.me/group_{index}"} for index in range(11)],
            "target_accounts_per_group": 1,
            "max_concurrent_accounts": 1,
        })
        assert result is not None
        assert result["license_blocked"] is True
        assert "10 个目标群" in result["message"]

    asyncio.run(run_test())


def test_pro_bulk_join_license_quota_accepts_plan_boundaries(monkeypatch):
    async def pro_quota():
        return dict(app_db.license_state.DEFAULT_QUOTAS["pro"])

    async def run_test():
        monkeypatch.setattr(app_db, "fetch_license_quota", pro_quota)
        result = await app_db.check_bulk_join_groups_quota({
            "targets": [{"group_link": f"https://t.me/group_{index}"} for index in range(500)],
            "target_accounts_per_group": 10,
            "max_concurrent_accounts": 10,
        })
        assert result is None

    asyncio.run(run_test())


def test_free_group_engagement_license_quota_requires_review_mode(monkeypatch):
    async def free_quota():
        return dict(app_db.license_state.DEFAULT_QUOTAS["free"])

    async def run_test():
        monkeypatch.setattr(app_db, "fetch_license_quota", free_quota)
        result = await app_db.check_group_engagement_quota(
            {"auto_send_enabled": True, "proactive_enabled": False},
            2,
        )
        assert result is not None
        assert result["license_blocked"] is True
        assert "不支持 AI 群互动自动发送" in result["message"]

    asyncio.run(run_test())


def test_group_engagement_license_per_task_limit_is_enforced(monkeypatch):
    async def free_quota():
        return dict(app_db.license_state.DEFAULT_QUOTAS["free"])

    async def run_test():
        monkeypatch.setattr(app_db, "fetch_license_quota", free_quota)
        result = await app_db.check_group_engagement_quota(
            {"auto_send_enabled": False, "proactive_enabled": False},
            3,
        )
        assert result is not None
        assert result["license_blocked"] is True
        assert "最多监听 2 个群" in result["message"]

    asyncio.run(run_test())


def test_each_task_category_can_be_disabled_independently():
    async def run_test():
        rules = {
            "monitor": "allow_group_monitor",
            "active_user_collect": "allow_active_user_collect",
            "asset_group_message": "allow_asset_group_message",
            "bulk_invite": "allow_bulk_invite",
            "bulk_join_groups": "allow_bulk_join_groups",
            "group_engagement": "allow_group_engagement",
            "account_nurture": "allow_account_nurture",
        }
        base_quota = dict(app_db.license_state.DEFAULT_QUOTAS["free"])
        for category, quota_key in rules.items():
            quota = {**base_quota, quota_key: False}
            result = await app_db.check_task_category_quota(category, quota)
            assert result is not None, category
            assert result["license_blocked"] is True
            assert "未开放" in result["message"]

            allowed = await app_db.check_task_category_quota(category, {**quota, quota_key: True})
            assert allowed is None, category

    asyncio.run(run_test())


def test_initialize_database_repairs_stale_bulk_join_target_status(monkeypatch, tmp_path):
    async def run_test():
        monkeypatch.setattr(app_db, "DATA_DIR", tmp_path)
        monkeypatch.setattr(app_db, "DB_PATH", tmp_path / "db.sqlite3")
        await app_db.initialize_database()

        async with aiosqlite.connect(app_db.DB_PATH) as db:
            await db.execute(
                """
                INSERT INTO bulk_join_group_targets(
                    task_id, group_link, target_count, success_count, status, error_code, error_message
                ) VALUES (77, 'stale_group', 5, 9, 'partial', 'TARGET_UNMET', '未达到目标覆盖数')
                """
            )
            await db.commit()

        await app_db.initialize_database()

        async with aiosqlite.connect(app_db.DB_PATH) as db:
            target = await (
                await db.execute(
                    "SELECT status, error_code, error_message FROM bulk_join_group_targets WHERE task_id = 77"
                )
            ).fetchone()

        assert target == ("success", "", "")

    asyncio.run(run_test())


def test_restore_relaxed_bulk_join_risk_blocks_uses_current_join_limit(monkeypatch, tmp_path):
    async def run_test():
        monkeypatch.setattr(app_db, "DATA_DIR", tmp_path)
        monkeypatch.setattr(app_db, "DB_PATH", tmp_path / "db.sqlite3")
        await app_db.initialize_database()

        async with aiosqlite.connect(app_db.DB_PATH) as db:
            group_cursor = await db.execute("INSERT INTO account_groups(name, risk_policy) VALUES ('Ops', 'trusted')")
            account_group_id = int(group_cursor.lastrowid or 0)
            await group_cursor.close()
            account_cursor = await db.execute(
                "INSERT INTO accounts(group_id, phone, display_name, group_name) VALUES (?, '+10001', 'Account 1', 'Ops')",
                (account_group_id,),
            )
            account_id = int(account_cursor.lastrowid or 0)
            await account_cursor.close()
            await db.execute("UPDATE risk_templates SET join_day = 10 WHERE key = 'trusted'")
            task_cursor = await db.execute(
                "INSERT INTO tasks(name, category, behavior_mode, status) VALUES ('Risk retry', 'bulk_join_groups', 'bulk_join_groups', 'stopped')"
            )
            task_id = int(task_cursor.lastrowid or 0)
            await task_cursor.close()
            target_cursor = await db.execute(
                """
                INSERT INTO bulk_join_group_targets(
                    task_id, group_link, target_count, success_count, status, error_code, error_message
                ) VALUES (?, 'risk_group', 5, 2, 'partial', 'NO_ELIGIBLE_ACCOUNT', '没有可用候选账号完成该群覆盖')
                """,
                (task_id,),
            )
            target_id = int(target_cursor.lastrowid or 0)
            await target_cursor.close()
            await db.execute(
                """
                INSERT INTO bulk_join_group_attempts(task_id, target_id, account_id, status, error_code, error_message)
                VALUES (?, ?, ?, 'skipped', 'RISK_BLOCKED', '已达 join 每日上限 10')
                """,
                (task_id, target_id, account_id),
            )
            await db.execute(
                """
                INSERT INTO bulk_join_group_account_states(task_id, account_id, status, error_message)
                VALUES (?, ?, 'completed', '')
                """,
                (task_id, account_id),
            )
            await db.executemany(
                "INSERT INTO action_counters(account_id, kind, target_key) VALUES (?, 'join', ?)",
                [(account_id, f"group_{index}") for index in range(10)],
            )
            await db.commit()

        still_blocked = await app_db.restore_relaxed_bulk_join_risk_blocks(task_id)
        assert still_blocked == {"ok": True, "restored_accounts": 0, "deleted_attempts": 0, "reset_targets": 0}

        async with aiosqlite.connect(app_db.DB_PATH) as db:
            await db.execute("UPDATE risk_templates SET join_day = 15 WHERE key = 'trusted'")
            await db.commit()

        restored = await app_db.restore_relaxed_bulk_join_risk_blocks(task_id)
        async with aiosqlite.connect(app_db.DB_PATH) as db:
            account_state = await (
                await db.execute(
                    "SELECT status, error_message FROM bulk_join_group_account_states WHERE task_id = ? AND account_id = ?",
                    (task_id, account_id),
                )
            ).fetchone()
            target = await (
                await db.execute(
                    "SELECT status, error_code, error_message FROM bulk_join_group_targets WHERE id = ?",
                    (target_id,),
                )
            ).fetchone()
            attempts = await (
                await db.execute(
                    "SELECT COUNT(*) FROM bulk_join_group_attempts WHERE task_id = ? AND account_id = ?",
                    (task_id, account_id),
                )
            ).fetchone()

        assert restored == {"ok": True, "restored_accounts": 1, "deleted_attempts": 1, "reset_targets": 1}
        assert account_state == ("pending", "")
        assert target == ("pending", "", "")
        assert attempts == (0,)

    asyncio.run(run_test())
