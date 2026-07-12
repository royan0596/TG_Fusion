from __future__ import annotations

import asyncio
import base64
from collections import deque
import inspect
import json
import random
import re
import tempfile
import traceback
from contextlib import asynccontextmanager
from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime
from datetime import timedelta
from datetime import timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import aiosqlite

from app.db import DB_PATH
from app.db import TELEGRAM_CLIENTS
from app.db import _append_event_log
from app.db import _check_account_risk
from app.db import _ensure_account_runtime_ready
from app.db import auto_ingest_task_message_group_links
from app.db import check_can_start_task
from app.db import check_task_account_runtime_conflicts
from app.db import collect_customer
from app.db import connect_account
from app.db import extract_tg_group_links
from app.db import fetch_group_message_config
from app.db import fetch_asset_group_message_config
from app.db import refresh_asset_group_message_targets
from app.db import fetch_active_user_collect_config
from app.db import fetch_knowledge_bases
from app.db import fetch_license_quota
from app.db import inspect_group_send_permission
from app.db import mark_account_joined_group_left_best_effort
from app.db import mark_tg_resource_availability
from app.db import update_customer_library_feedback
from app.db import warmup_task_subscription_proxies
from app.send_error_analyzer import analyze_send_error
from app.send_error_analyzer import (
    CATEGORY_PENDING_APPROVAL,
    CATEGORY_ACCOUNT_FROZEN,
    CATEGORY_ACCOUNT_RESTRICTED,
    CATEGORY_FLOODWAIT,
    CATEGORY_NETWORK,
    CATEGORY_GROUP_FORBIDDEN,
    CATEGORY_GROUP_PAID,
    CATEGORY_GROUP_NOT_FOUND,
    CATEGORY_GROUP_INVALID_LINK,
)
from app.db import fetch_settings
from app import license_state as _license_module
from app.group_verification_runtime import GroupVerificationRequest
from app.group_verification_runtime import handle_group_verification
from app.presence_runtime import get_presence_runtime


async def _connect_runtime_db() -> aiosqlite.Connection:
    db = await aiosqlite.connect(DB_PATH, timeout=30.0)
    await db.execute("PRAGMA busy_timeout=30000")
    return db


@asynccontextmanager
async def _runtime_db() -> Any:
    db = await _connect_runtime_db()
    try:
        yield db
    finally:
        await db.close()


def _is_database_locked_error(exc: Exception) -> bool:
    text = str(exc).lower()
    return "database is locked" in text or "database table is locked" in text or "database is busy" in text or "sqlite_busy" in text


async def _sleep_for_db_retry(attempt: int) -> None:
    await asyncio.sleep(min(2.0, 0.15 * (attempt + 1)))


async def _retry_sqlite_locked(operation: Any, *, attempts: int = 5) -> Any:
    """Retry a small SQLite operation when another runtime writer holds the DB lock."""
    for attempt in range(max(1, attempts)):
        try:
            return await operation()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            if not _is_database_locked_error(exc) or attempt >= max(1, attempts) - 1:
                raise
            await _sleep_for_db_retry(attempt)


def _split_lines(text: str) -> list[str]:
    return [item.strip() for item in re.split(r"[,，\n]+", text or "") if item.strip()]


def _ai_reply_delay_seconds(text: str) -> float:
    cleaned = (text or "").strip()
    length = len(cleaned)
    base_delay = 2.4
    length_delay = min(length * 0.08, 4.2)
    jitter = random.uniform(0.35, 1.15)
    return max(2.2, min(8.0, base_delay + length_delay + jitter))


async def _message_text(message: Any) -> str:
    for field in ("text", "message", "raw_text"):
        value = getattr(message, field, "")
        if inspect.isawaitable(value):
            value = await value
        if value:
            return str(value)
    return ""


async def _awaitable_text(value: Any) -> str:
    if inspect.isawaitable(value):
        value = await value
    return str(value or "")


def _compact_text(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def _keyword_context(text: str, keyword: str, *, radius: int = 12) -> str:
    compacted = _compact_text(text)
    if not compacted:
        return "-"
    needle = (keyword or "").casefold()
    haystack = compacted.casefold()
    index = haystack.find(needle) if needle else -1
    if index < 0:
        snippet = compacted[: max(radius * 2, 24)]
        return f"{snippet}...." if len(compacted) > len(snippet) else snippet
    end_index = index + len(keyword)
    start = max(0, index - radius)
    end = min(len(compacted), end_index + radius)
    prefix = "...." if start > 0 else ""
    suffix = "...." if end < len(compacted) else ""
    return f"{prefix}{compacted[start:end]}{suffix}"


def _is_bot_sender(sender: Any) -> bool:
    return bool(getattr(sender, "bot", False))


def _is_private_user_sender(sender: Any) -> bool:
    try:
        from telethon.tl.types import User

        if not isinstance(sender, User):
            return False
    except Exception:
        if not hasattr(sender, "first_name") and not hasattr(sender, "last_name"):
            return False
    return not bool(getattr(sender, "bot", False)) and not bool(getattr(sender, "deleted", False))


def _sender_access_hash(sender: Any) -> str:
    value = getattr(sender, "access_hash", "")
    return str(value or "")


def _sender_language_code(sender: Any) -> str:
    value = getattr(sender, "lang_code", "")
    text = str(value or "").strip().lower()
    return "" if text in {"none", "null"} else text


def _parse_floodwait_seconds(error_text: str) -> int:
    match = re.search(r"(?:FLOOD_WAIT|FLOODWAIT)[_\s]*(\d+)", error_text.upper())
    if not match:
        return 0
    with suppress(ValueError):
        return int(match.group(1))
    return 0


def _is_non_retryable_peer_error(error_text: str) -> bool:
    normalized = (error_text or "").lower()
    return "invalid peer" in normalized or "bots cannot start conversations" in normalized or "you can't write in this chat" in normalized


def _is_dm_target_restricted_error(error_text: str) -> bool:
    normalized = (error_text or "").lower()
    upper = (error_text or "").upper()
    target_markers = (
        "you can't write in this chat",
        "USER_PRIVACY_RESTRICTED",
        "USER_IS_BLOCKED",
        "USER_NOT_MUTUAL_CONTACT",
    )
    return any(marker.lower() in normalized or marker in upper for marker in target_markers)


class PendingApprovalError(Exception):
    """加群申请已提交，等待管理员审批通过（不是失败）"""

    def __init__(self, target: str) -> None:
        self.target = target
        super().__init__(f"群 {target} 需要管理员审批，加群申请已提交")


def _is_channel_private_error(exc: Exception) -> bool:
    error_name = type(exc).__name__.lower()
    error_text = str(exc).lower()
    return "channelprivate" in error_name or "channel specified is private" in error_text or "lack permission" in error_text or "banned from it" in error_text


async def _resolve_dm_entity(client: Any, target_user_id: str, target_access_hash: str, target_username: str) -> Any:
    if target_username:
        return await client.get_input_entity(target_username)
    if target_access_hash and target_user_id.lstrip("-").isdigit():
        from telethon.tl.types import InputPeerUser

        return InputPeerUser(int(target_user_id), int(target_access_hash))
    if target_user_id.lstrip("-").isdigit():
        return await client.get_input_entity(int(target_user_id))
    return await client.get_input_entity(target_user_id)


class KeywordMatcher:
    def __init__(self, keywords: list[str]) -> None:
        self.keywords = [(item.strip(), item.strip().casefold()) for item in keywords if item.strip()]

    def match(self, text: str) -> str | None:
        haystack = (text or "").casefold()
        for raw_keyword, folded_keyword in self.keywords:
            if folded_keyword and folded_keyword in haystack:
                return raw_keyword
        return None


@dataclass(slots=True)
class TaskGroupBinding:
    group_link: str
    group_name: str
    account_ids: list[int]
    monitor_status: str = ""
    monitor_pause_reason: str = ""


@dataclass(slots=True)
class GroupMessageJob:
    group_index: int
    group: dict
    message_index: int
    attempted_accounts: set[int]

    @property
    def key(self) -> tuple[str, int]:
        return (str(self.group.get("group_link") or ""), self.message_index)


async def _load_task(task_id: int) -> dict | None:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            """
            SELECT id, name, category, behavior_mode, daily_user_trigger_limit, monitor_collect_group_links, skip_join_monitor, poll_interval_seconds, description, keywords,
                   first_reply_templates, forward_as_original, ai_prompt_enabled, ai_followup_enabled, ai_knowledge_base_source, ai_knowledge_base_id, ai_knowledge_base, ai_followup_auto_handoff_keywords, ai_followup_safety_mode, ai_intent_enabled, ai_intent_prompt, ai_intent_match_action, forward_append_context,
                   task_groups, group_links, account_ids, hit_count, status, started_at,
                   created_at, updated_at
            FROM tasks
            WHERE id = ?
            """,
            (task_id,),
        )
        row = await cursor.fetchone()
        await cursor.close()
    if not row:
        return None
    item = dict(row)
    item["forward_as_original"] = bool(item.get("forward_as_original", 0))
    item["daily_user_trigger_limit"] = max(0, int(item.get("daily_user_trigger_limit") or 0))
    item["monitor_collect_group_links"] = bool(item.get("monitor_collect_group_links", 0))
    item["skip_join_monitor"] = bool(item.get("skip_join_monitor", 0))
    item["poll_interval_seconds"] = max(3, min(60, int(item.get("poll_interval_seconds") or 5)))
    item["ai_prompt_enabled"] = bool(item.get("ai_prompt_enabled"))
    item["ai_followup_enabled"] = bool(item.get("ai_followup_enabled", 1))
    item["ai_knowledge_base_id"] = int(item.get("ai_knowledge_base_id") or 0) or None
    item["ai_intent_enabled"] = bool(item.get("ai_intent_enabled", 0))
    item["forward_append_context"] = bool(item.get("forward_append_context", 0))
    for key in ("task_groups", "group_links", "account_ids"):
        try:
            item[key] = json.loads(item.get(key) or "[]")
        except json.JSONDecodeError:
            item[key] = []
    return item


async def _load_conversation(conversation_id: int) -> dict | None:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            """
            SELECT c.*, t.name AS task_name
            FROM conversations c
            LEFT JOIN tasks t ON t.id = c.task_id
            WHERE c.id = ?
            """,
            (conversation_id,),
        )
        row = await cursor.fetchone()
        await cursor.close()
    return dict(row) if row else None


async def _find_active_conversation(account_id: int, target_user_id: str) -> dict | None:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            """
            SELECT c.*, t.name AS task_name
            FROM conversations c
            LEFT JOIN tasks t ON t.id = c.task_id
            WHERE c.account_id = ? AND c.target_user_id = ?
              AND c.status NOT IN ('completed', 'exception')
            ORDER BY c.id DESC
            LIMIT 1
            """,
            (account_id, target_user_id),
        )
        row = await cursor.fetchone()
        await cursor.close()
    return dict(row) if row else None


async def _list_conversation_messages(conversation_id: int, limit: int = 16) -> list[dict[str, Any]]:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            """
            SELECT id, conversation_id, role, text, tg_message_id, created_at
            FROM conversation_messages
            WHERE conversation_id = ?
            ORDER BY id DESC
            LIMIT ?
            """,
            (conversation_id, limit),
        )
        rows = await cursor.fetchall()
        await cursor.close()
    return [dict(row) for row in reversed(rows)]


async def _set_task_status_row(task_id: int, status: str, *, started: bool = False) -> None:
    async def op() -> None:
        async with _runtime_db() as db:
            if started:
                await db.execute(
                    "UPDATE tasks SET status = ?, started_at = COALESCE(started_at, CURRENT_TIMESTAMP), updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (status, task_id),
                )
            else:
                await db.execute(
                    "UPDATE tasks SET status = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (status, task_id),
                )
            await db.commit()

    await _retry_sqlite_locked(op)


async def _reset_running_tasks_to_paused() -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE tasks SET status = 'paused', updated_at = CURRENT_TIMESTAMP WHERE status IN ('running', 'stopping')")
        await db.execute(
            "UPDATE task_runtime_bindings SET status = 'assigned', in_group = 0, updated_at = CURRENT_TIMESTAMP WHERE status = 'monitoring'"
        )
        await db.commit()


async def _sync_runtime_bindings(task_id: int, groups: list[TaskGroupBinding]) -> None:
    async def op() -> None:
        async with _runtime_db() as db:
            await db.execute("DELETE FROM task_runtime_bindings WHERE task_id = ?", (task_id,))
            for group in groups:
                status = "paused" if group.monitor_status == "paused" else "assigned"
                reason = group.monitor_pause_reason if status == "paused" else ""
                for account_id in group.account_ids:
                    await db.execute(
                        """
                        INSERT INTO task_runtime_bindings(task_id, group_link, group_name, account_id, status, in_group, exception_reason, updated_at)
                        VALUES (?, ?, ?, ?, ?, 0, ?, CURRENT_TIMESTAMP)
                        """,
                        (task_id, group.group_link, group.group_name, account_id, status, reason[:500]),
                    )
            await db.commit()

    await _retry_sqlite_locked(op)


async def _update_binding(task_id: int, group_link: str, account_id: int, *, status: str, in_group: bool, reason: str = "") -> None:
    async def op() -> None:
        async with _runtime_db() as db:
            await db.execute(
                """
                UPDATE task_runtime_bindings
                SET status = ?, in_group = ?, exception_reason = ?, updated_at = CURRENT_TIMESTAMP
                WHERE task_id = ? AND group_link = ? AND account_id = ?
                """,
                (status, 1 if in_group else 0, reason[:500], task_id, group_link, account_id),
            )
            await db.commit()

    await _retry_sqlite_locked(op)


async def _update_group_bindings(task_id: int, group_link: str, *, status: str, in_group: bool, reason: str = "") -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            UPDATE task_runtime_bindings
            SET status = ?, in_group = ?, exception_reason = ?, updated_at = CURRENT_TIMESTAMP
            WHERE task_id = ? AND group_link = ?
            """,
            (status, 1 if in_group else 0, reason[:500], task_id, group_link),
        )
        await db.commit()


async def _update_task_bindings_status(task_id: int, status: str, *, in_group: bool | None = None) -> None:
    async def op() -> None:
        async with _runtime_db() as db:
            if in_group is None:
                await db.execute(
                    "UPDATE task_runtime_bindings SET status = ?, updated_at = CURRENT_TIMESTAMP WHERE task_id = ? AND status != 'paused'",
                    (status, task_id),
                )
            else:
                await db.execute(
                    "UPDATE task_runtime_bindings SET status = ?, in_group = ?, updated_at = CURRENT_TIMESTAMP WHERE task_id = ? AND status != 'paused'",
                    (status, 1 if in_group else 0, task_id),
                )
            await db.commit()

    await _retry_sqlite_locked(op)


async def _mark_account_status(account_id: int, status: str) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE accounts SET status = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?", (status, account_id))
        await db.commit()


async def _mark_account_frozen_from_error(account_id: int, error_text: str, *, source: str = "group_message_send") -> None:
    """
    在群发任务执行中检测到账号被冻结时，反馈到账号库：
    - 更新 accounts.status = 'frozen'
    - 记录冻结日志（来源 / 错误文本）
    """
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE accounts SET status = 'frozen', updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (account_id,),
        )
        await db.commit()
    await _log_event(
        "error",
        "account_frozen_detected",
        f"账号 {account_id} 在 {source} 过程中被检测为已冻结/封禁，已自动标记账号为 frozen 状态并停止派单",
        {"account_id": account_id, "source": source, "error": (error_text or "")[:500]},
    )


async def _increment_task_hit(task_id: int, count: int = 1) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE tasks SET hit_count = hit_count + ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?", (max(1, int(count or 1)), task_id))
        await db.commit()


async def _record_action(account_id: int, kind: str, target_key: str = "") -> None:
    async def op() -> None:
        async with _runtime_db() as db:
            await db.execute("INSERT INTO action_counters(account_id, kind, target_key) VALUES (?, ?, ?)", (account_id, kind, str(target_key or "").strip()))
            await db.commit()

    await _retry_sqlite_locked(op)


async def _check_group_message_risk(account_id: int, target_key: str, action: str = "group_msg_active") -> dict[str, Any]:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        return await _check_account_risk(db, account_id, action, target_key=target_key)


def _task_account_candidates(task: dict) -> list[int]:
    account_ids: list[int] = []

    def add_account(value: Any) -> None:
        with suppress(TypeError, ValueError):
            account_id = int(value)
            if account_id > 0 and account_id not in account_ids:
                account_ids.append(account_id)

    for account_id in task.get("account_ids") or []:
        add_account(account_id)
    for group in task.get("task_groups") or []:
        if not isinstance(group, dict):
            continue
        add_account(group.get("assigned_account_id"))
        for account_id in group.get("account_ids") or []:
            add_account(account_id)
    return account_ids


async def _select_task_replacement_account(task_id: int, excluded_account_ids: set[int]) -> int | None:
    task = await _load_task(task_id)
    if not task:
        return None
    candidates = [account_id for account_id in _task_account_candidates(task) if account_id not in excluded_account_ids]
    if not candidates:
        return None
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        placeholders = ",".join("?" for _ in candidates)
        cursor = await db.execute(
            f"""
            SELECT account_id, COUNT(*) AS usage_count
            FROM (
                SELECT account_id FROM conversations WHERE task_id = ? AND account_id IN ({placeholders})
                UNION ALL
                SELECT account_id FROM action_counters WHERE kind = 'dm' AND account_id IN ({placeholders})
                UNION ALL
                SELECT account_id FROM forwarded_group_messages WHERE task_id = ? AND status = 'forwarded' AND account_id IN ({placeholders})
            )
            GROUP BY account_id
            """,
            (task_id, *candidates, *candidates, task_id, *candidates),
        )
        rows = await cursor.fetchall()
        await cursor.close()
    usage = {int(row["account_id"]): int(row["usage_count"] or 0) for row in rows}
    return sorted(candidates, key=lambda account_id: (usage.get(account_id, 0), account_id))[0]


async def _update_conversation_account(conversation_id: int, account_id: int, *, queue_id: int | None = None) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE conversations SET account_id = ?, notifications_enabled = 1, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (account_id, conversation_id),
        )
        if queue_id is not None:
            await db.execute("UPDATE dm_queue SET account_id = ? WHERE id = ?", (account_id, queue_id))
        await db.commit()


async def _log_event(level: str, event_type: str, message: str, details: dict[str, Any] | None = None) -> None:
    for attempt in range(3):
        db = await _connect_runtime_db()
        try:
            await _append_event_log(db, level=level, event_type=event_type, message=message, details=details or {})
            await db.commit()
            return
        except Exception as exc:
            if not _is_database_locked_error(exc) or attempt >= 2:
                raise
            await _sleep_for_db_retry(attempt)
        finally:
            await db.close()


async def _create_conversation(
    *,
    task_id: int,
    account_id: int,
    source_group_link: str,
    target_user_id: str,
    target_access_hash: str,
    target_username: str,
    target_display_name: str,
    hit_keyword: str,
    hit_message_id: str,
    hit_message_text: str,
    reply_mode: str,
    status: str,
    reason: str,
    notifications_enabled: bool = False,
) -> int:
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            """
            INSERT INTO conversations(
                task_id, account_id, source_group_link, target_user_id, target_access_hash, target_username,
                target_display_name, hit_keyword, hit_message_id, hit_message_text,
                status, reply_mode, notifications_enabled, last_action, reason, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', ?, CURRENT_TIMESTAMP)
            """,
            (
                task_id,
                account_id,
                source_group_link,
                target_user_id,
                target_access_hash,
                target_username,
                target_display_name,
                hit_keyword,
                hit_message_id,
                hit_message_text[:1000],
                status,
                reply_mode,
                1 if notifications_enabled else 0,
                reason,
            ),
        )
        conversation_id = int(cursor.lastrowid)
        await cursor.close()
        await db.commit()
    return conversation_id


async def _update_conversation_target(conversation_id: int, *, target_access_hash: str = "", target_username: str = "", target_display_name: str = "") -> None:
    if not target_access_hash and not target_username and not target_display_name:
        return
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            UPDATE conversations
            SET target_access_hash = CASE WHEN ? != '' THEN ? ELSE target_access_hash END,
                target_username = CASE WHEN ? != '' THEN ? ELSE target_username END,
                target_display_name = CASE WHEN ? != '' THEN ? ELSE target_display_name END,
                updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (target_access_hash, target_access_hash, target_username, target_username, target_display_name, target_display_name, conversation_id),
        )
        await db.commit()


async def _add_conversation_message(conversation_id: int, role: str, text: str, tg_message_id: str = "") -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO conversation_messages(conversation_id, role, text, tg_message_id) VALUES (?, ?, ?, ?)",
            (conversation_id, role, text[:4000], tg_message_id),
        )
        await db.execute("UPDATE conversations SET updated_at = CURRENT_TIMESTAMP WHERE id = ?", (conversation_id,))
        await db.commit()


def _decode_image_data_url(data_url: str) -> bytes:
    value = data_url.strip()
    if not value:
        return b""
    if value.startswith("data:"):
        _, _, value = value.partition(",")
    return base64.b64decode(value, validate=True)


def _safe_image_suffix(image_name: str, image_mime: str) -> str:
    suffix = Path(image_name).suffix.lower()
    if suffix in {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp"}:
        return suffix
    mime_suffixes = {
        "image/jpeg": ".jpg",
        "image/png": ".png",
        "image/gif": ".gif",
        "image/webp": ".webp",
        "image/bmp": ".bmp",
    }
    return mime_suffixes.get(image_mime.lower(), ".jpg")


async def _update_conversation_status(conversation_id: int, *, status: str, reply_mode: str | None = None, reason: str | None = None, last_action: str | None = None) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        fields = ["status = ?", "updated_at = CURRENT_TIMESTAMP"]
        values: list[Any] = [status]
        if reply_mode is not None:
            fields.append("reply_mode = ?")
            values.append(reply_mode)
        if reason is not None:
            fields.append("reason = ?")
            values.append(reason[:500])
        if last_action is not None:
            fields.append("last_action = ?")
            values.append(last_action[:500])
        values.append(conversation_id)
        await db.execute(f"UPDATE conversations SET {', '.join(fields)} WHERE id = ?", tuple(values))
        await db.commit()


async def _delete_pending_first_reply_conversation(conversation_id: int, reason: str) -> bool:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT status FROM conversations WHERE id = ?", (conversation_id,))
        row = await cursor.fetchone()
        await cursor.close()
        if not row or str(row["status"] or "") != "pending_first_reply":
            return False
        await db.execute("DELETE FROM dm_queue WHERE conversation_id = ?", (conversation_id,))
        await db.execute("DELETE FROM conversation_messages WHERE conversation_id = ?", (conversation_id,))
        await db.execute("DELETE FROM conversations WHERE id = ?", (conversation_id,))
        await _append_event_log(
            db,
            level="warning",
            event_type="pending_first_reply_conversation_deleted",
            message=f"会话 {conversation_id} 首句发送失败，已从聊天列表移除",
            details={"conversation_id": conversation_id, "reason": reason[:500]},
        )
        await db.commit()
        return True


async def _enqueue_dm(conversation_id: int, account_id: int, text: str, kind: str) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO dm_queue(conversation_id, account_id, text, kind, status, scheduled_at) VALUES (?, ?, ?, ?, 'pending', CURRENT_TIMESTAMP)",
            (conversation_id, account_id, text[:4000], kind),
        )
        await db.commit()


async def _claim_pending_dms(limit: int = 20) -> list[dict[str, Any]]:
    for attempt in range(5):
        db = await _connect_runtime_db()
        db.row_factory = aiosqlite.Row
        try:
            await db.execute("BEGIN IMMEDIATE")
            cursor = await db.execute(
                "SELECT id FROM dm_queue WHERE status = 'pending' AND scheduled_at <= CURRENT_TIMESTAMP ORDER BY scheduled_at ASC LIMIT ?",
                (limit,),
            )
            ids = [int(row[0]) for row in await cursor.fetchall()]
            await cursor.close()
            if not ids:
                await db.commit()
                return []
            placeholders = ",".join("?" for _ in ids)
            await db.execute(
                f"UPDATE dm_queue SET status = 'sending' WHERE status = 'pending' AND id IN ({placeholders})",
                tuple(ids),
            )
            cursor = await db.execute(
                f"""
                SELECT q.id, q.conversation_id, q.account_id, q.text, q.kind, q.attempts,
                       c.target_user_id, c.target_access_hash, c.target_username, c.target_display_name, c.reply_mode, c.task_id
                FROM dm_queue q
                JOIN conversations c ON c.id = q.conversation_id
                WHERE q.id IN ({placeholders})
                ORDER BY q.id ASC
                """,
                tuple(ids),
            )
            rows = await cursor.fetchall()
            await cursor.close()
            await db.commit()
            return [dict(row) for row in rows]
        except Exception as exc:
            await db.rollback()
            if not _is_database_locked_error(exc) or attempt >= 4:
                raise
            await _sleep_for_db_retry(attempt)
        finally:
            await db.close()
    return []


async def _update_dm_status(dm_id: int, status: str, error_message: str = "") -> None:
    for attempt in range(3):
        db = await _connect_runtime_db()
        try:
            if status == "sent":
                await db.execute(
                    "UPDATE dm_queue SET status = ?, attempts = attempts + 1, error_message = ?, sent_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (status, error_message[:500], dm_id),
                )
            else:
                await db.execute(
                    "UPDATE dm_queue SET status = ?, attempts = attempts + 1, error_message = ? WHERE id = ?",
                    (status, error_message[:500], dm_id),
                )
            await db.commit()
            return
        except Exception as exc:
            if not _is_database_locked_error(exc) or attempt >= 2:
                raise
            await _sleep_for_db_retry(attempt)
        finally:
            await db.close()


async def _release_dm(dm_id: int, error_message: str, delay_seconds: int = 60) -> None:
    for attempt in range(3):
        db = await _connect_runtime_db()
        try:
            await db.execute(
                "UPDATE dm_queue SET status = 'pending', error_message = ?, scheduled_at = datetime('now', ?) WHERE id = ?",
                (error_message[:500], f"+{max(1, int(delay_seconds))} seconds", dm_id),
            )
            await db.commit()
            return
        except Exception as exc:
            if not _is_database_locked_error(exc) or attempt >= 2:
                raise
            await _sleep_for_db_retry(attempt)
        finally:
            await db.close()


async def _find_forward_record(task_id: int, target_name: str, message_id: str) -> int | None:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            "SELECT id FROM forward_records WHERE task_id = ? AND target_name = ? AND error_message = ? ORDER BY id DESC LIMIT 1",
            (task_id, target_name, message_id),
        )
        row = await cursor.fetchone()
        await cursor.close()
    return int(row["id"]) if row else None


async def _create_forward_record(task_id: int, task_name: str, group_name: str, group_link: str, keyword: str, target_name: str, status: str, error_message: str) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        normalized_error = "" if status == "forwarded" else error_message[:500]
        await db.execute(
            "INSERT INTO forward_records(task_id, group_name, group_link, keyword, target_name, status, error_message, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)",
            (task_id, group_name[:200], group_link[:200], keyword[:200], target_name[:200], status, normalized_error),
        )
        await _append_event_log(
            db,
            level="info" if status == "forwarded" else "warning",
            event_type="keyword_forwarded" if status == "forwarded" else "keyword_forward_failed",
            message=f"任务 {task_name} 转发{('成功' if status == 'forwarded' else '失败')}：{target_name}",
            details={"task_id": task_id, "group_name": group_name[:200], "group_link": group_link[:200], "keyword": keyword[:200], "target_name": target_name, "status": status, "error": normalized_error},
        )
        await db.commit()


async def _claim_forward_target(task_id: int, group_link: str, message_id: str, target: str, account_id: int) -> bool:
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            """
            INSERT OR IGNORE INTO forwarded_group_messages(task_id, group_link, tg_message_id, forward_target, account_id, status, error_msg, updated_at)
            VALUES (?, ?, ?, ?, ?, 'claimed', '', CURRENT_TIMESTAMP)
            """,
            (task_id, group_link, message_id, target, account_id),
        )
        inserted = cursor.rowcount > 0
        await cursor.close()
        await db.commit()
    return inserted


async def _update_forward_target_status(task_id: int, group_link: str, message_id: str, target: str, status: str, error_message: str = "") -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            UPDATE forwarded_group_messages
            SET status = ?, error_msg = ?, updated_at = CURRENT_TIMESTAMP
            WHERE task_id = ? AND group_link = ? AND tg_message_id = ? AND forward_target = ?
            """,
            (status, error_message[:500], task_id, group_link, message_id, target),
        )
        await db.commit()


async def _update_forward_target_account(task_id: int, group_link: str, message_id: str, target: str, account_id: int) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            UPDATE forwarded_group_messages
            SET account_id = ?, updated_at = CURRENT_TIMESTAMP
            WHERE task_id = ? AND group_link = ? AND tg_message_id = ? AND forward_target = ?
            """,
            (account_id, task_id, group_link, message_id, target),
        )
        await db.commit()


async def _is_message_processed(task_id: int, account_id: int, group_link: str, message_id: str) -> bool:
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            "SELECT 1 FROM processed_group_messages WHERE task_id = ? AND account_id = ? AND group_link = ? AND tg_message_id = ? LIMIT 1",
            (task_id, account_id, group_link, message_id),
        )
        row = await cursor.fetchone()
        await cursor.close()
    return bool(row)


async def _mark_message_processed(task_id: int, account_id: int, group_link: str, message_id: str, action: str) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT OR IGNORE INTO processed_group_messages(task_id, account_id, group_link, tg_message_id, action) VALUES (?, ?, ?, ?, ?)",
            (task_id, account_id, group_link, message_id, action),
        )
        await db.commit()


async def _claim_daily_user_trigger(task_id: int, target_user_id: str, group_link: str, message_id: str, limit: int) -> bool:
    if limit <= 0 or not target_user_id:
        return True
    db = await aiosqlite.connect(DB_PATH)
    try:
        await db.execute("BEGIN IMMEDIATE")
        today = datetime.now().strftime("%Y-%m-%d")
        cursor = await db.execute(
            "SELECT trigger_count FROM task_user_daily_triggers WHERE task_id = ? AND target_user_id = ? AND trigger_date = ?",
            (task_id, target_user_id, today),
        )
        row = await cursor.fetchone()
        await cursor.close()
        current_count = int(row[0] or 0) if row else 0
        if current_count >= limit:
            await db.commit()
            return False
        event_cursor = await db.execute(
            "INSERT OR IGNORE INTO task_user_daily_trigger_events(task_id, target_user_id, group_link, tg_message_id, trigger_date) VALUES (?, ?, ?, ?, ?)",
            (task_id, target_user_id, group_link, message_id, today),
        )
        event_inserted = event_cursor.rowcount
        await event_cursor.close()
        if not event_inserted:
            await db.commit()
            return False
        if row:
            await db.execute(
                "UPDATE task_user_daily_triggers SET trigger_count = trigger_count + 1, updated_at = CURRENT_TIMESTAMP WHERE task_id = ? AND target_user_id = ? AND trigger_date = ?",
                (task_id, target_user_id, today),
            )
        else:
            await db.execute(
                "INSERT INTO task_user_daily_triggers(task_id, target_user_id, trigger_date, trigger_count) VALUES (?, ?, ?, 1)",
                (task_id, target_user_id, today),
            )
        await db.commit()
        return True
    except Exception:
        await db.rollback()
        raise
    finally:
        await db.close()


async def _generate_ai_text(prompt: str) -> str:
    from app.ai_preview import generate_ai_text

    try:
        return (await generate_ai_text(prompt, scenario="task_runtime", max_tokens=500)).strip()
    except Exception:
        return ""


async def _generate_first_reply(task: dict, keyword: str, original_text: str, group_link: str = "", account_id: int = 0) -> str:
    prompt_text = str(task.get("first_reply_templates") or "").strip()
    if task.get("ai_prompt_enabled"):
        # 如果启用了群画像识别，尝试获取或生成群画像
        group_profile = None
        if task.get("enable_group_profile") and group_link:
            from app.db import fetch_group_profile
            from app.db import save_group_profile
            from app.ai_preview import analyze_group_profile
            
            # 先尝试从数据库读取
            group_profile = await fetch_group_profile(group_link)
            
            # 如果没有画像，尝试分析并保存
            if not group_profile and account_id:
                try:
                    client = TELEGRAM_CLIENTS.get(account_id)
                    if client:
                        entity = await client.get_entity(group_link)
                        group_name = getattr(entity, "title", "") or ""
                        
                        # Any non-empty text is useful profile context. Keep the
                        # same 30-message/500-character boundary as the preview.
                        messages = []
                        async for message in client.iter_messages(entity, limit=30):
                            text = str(message.text or "").strip()
                            if text:
                                messages.append(text[:500])
                        
                        if messages:
                            group_profile = await analyze_group_profile(messages, group_name)
                            # 保存到数据库
                            if group_profile and group_profile.get("style"):
                                await save_group_profile(group_link, group_profile)
                except Exception:
                    # 分析失败不影响首句生成，继续使用空画像
                    pass
        
        # 构建提示词
        prompt_parts = ["你是一个 Telegram 私聊开场助手。"]
        
        if group_profile and group_profile.get("style"):
            prompt_parts.append(f"群画像：{group_profile.get('style')} - {group_profile.get('summary', '')}")
        
        prompt_parts.extend([
            f"命中关键词：{keyword}",
            f"群消息内容：{original_text[:500]}",
            f"用户生成要求：{prompt_text or '未提供'}",
            "要求：自然、简短、像真人，不要吹牛，不要浮夸。"
        ])
        
        if group_profile and group_profile.get("style"):
            prompt_parts.append(f"注意：根据群风格（{group_profile.get('style')}）调整语气和内容。")
        
        ai_text = await _generate_ai_text("\n".join(prompt_parts))
        if ai_text:
            return ai_text.splitlines()[0].strip()
    templates = [line for line in prompt_text.splitlines() if line.strip()]
    return random.choice(templates).strip() if templates else ""


async def _resolve_ai_knowledge_base(config: dict) -> str:
    source = str(config.get("ai_knowledge_base_source") or "default").strip()
    if source == "custom":
        return str(config.get("ai_knowledge_base") or "").strip()
    knowledge_bases = await fetch_knowledge_bases()
    if source == "select":
        selected_id = int(config.get("ai_knowledge_base_id") or 0)
        for item in knowledge_bases:
            if int(item.get("id") or 0) == selected_id:
                return str(item.get("content") or "").strip()
    for item in knowledge_bases:
        if item.get("is_default"):
            return str(item.get("content") or "").strip()
    return ""


def _followup_handoff_keywords(config: dict) -> list[str]:
    return [item.strip() for item in re.split(r"[,，\n]+", str(config.get("ai_followup_auto_handoff_keywords") or "")) if item.strip()]


def _followup_safety_instruction(config: dict) -> str:
    mode = str(config.get("ai_followup_safety_mode") or "balanced").strip()
    if mode == "strict":
        return "如果业务资料不足以准确回答，必须礼貌引导对方联系人工或客服，不要猜测。"
    if mode == "creative":
        return "基于业务资料自然回复，可以适当延伸，但不要编造具体价格、合同条款、官方承诺或案例。"
    return "只能基于业务资料回答，不要编造价格、功能、承诺、案例。如果资料不足，礼貌引导对方联系人工。"


async def _generate_followup_reply(conversation: dict, incoming_text: str) -> str:
    history = await _list_conversation_messages(int(conversation["id"]), limit=8)
    history_text = "\n".join(f"{item['role']}: {item['text']}" for item in history)
    task_name = str(conversation.get("task_name") or "")
    task_id = int(conversation.get("task_id") or 0)
    task = await _load_task(task_id) if task_id else None
    config: dict = task or {}
    if task and str(task.get("category") or "") == "group_message":
        group_config = await fetch_group_message_config(task_id)
        config = {**task, **group_config}
    for keyword in _followup_handoff_keywords(config):
        if keyword and keyword in incoming_text:
            return ""
    knowledge_base = await _resolve_ai_knowledge_base(config)
    parts = ["你是 Telegram 私聊运营助手，请根据业务资料继续当前对话。"]
    if knowledge_base:
        parts.append(f"业务资料：\n{knowledge_base[:4000]}")
    parts.extend([
        f"任务：{task_name or '未关联任务'}",
        f"最近对话：\n{history_text}",
        f"对方最新消息：{incoming_text[:500]}",
        "回复要求：",
        "1. 只输出一条可直接发送的 Telegram 私聊回复。",
        "2. 简短、自然、像真人。",
        f"3. {_followup_safety_instruction(config)}",
        "4. 不要解释你的推理过程。",
    ])
    prompt = "\n\n".join(parts)
    text = await _generate_ai_text(prompt)
    return text.splitlines()[0].strip() if text else ""


async def _judge_ai_intent(task: dict, matched_keyword: str, original_text: str) -> tuple[bool, str]:
    prompt_text = str(task.get("ai_intent_prompt") or "").strip()
    match_action = str(task.get("ai_intent_match_action") or "skip").strip()
    answer_text = await _generate_ai_text(
        "\n".join(
            [
                "你是任务执行前的消息过滤器。请根据用户规则判断这条群消息是否符合规则。",
                f"任务模式：{'转发' if str(task.get('behavior_mode') or '') == 'forward' else '私聊'}",
                f"命中关键词：{matched_keyword}",
                f"群消息内容：{original_text[:1000]}",
                f"用户过滤规则：{prompt_text or '判断是否存在明确业务意向'}",
                "如果消息符合上述规则，输出 yes；不符合输出 no。只输出 yes 或 no。",
            ]
        )
    )
    answer = str(answer_text or "").strip().lower()
    if not answer:
        return False, ""
    matched_rule = answer.startswith(("yes", "y", "是", "可以", "符合"))
    if match_action == "skip":
        return not matched_rule, answer[:500]
    return matched_rule, answer[:500]


async def _simulate_ai_typing(client: Any, entity: Any, delay_seconds: float) -> None:
    duration = max(0.0, delay_seconds)
    if duration <= 0:
        return
    try:
        async with client.action(entity, "typing"):
            await asyncio.sleep(duration)
        return
    except Exception:
        pass
    await asyncio.sleep(duration)


async def _format_forward_context(*, group_link: str, sender: Any, matched_keyword: str) -> str:
    sender_username = (await _awaitable_text(getattr(sender, "username", ""))).strip()
    sender_first_name = (await _awaitable_text(getattr(sender, "first_name", ""))).strip()
    sender_last_name = (await _awaitable_text(getattr(sender, "last_name", ""))).strip()
    sender_name = " ".join(part for part in (sender_first_name, sender_last_name) if part).strip()
    sender_label = sender_name or (f"@{sender_username}" if sender_username else str(getattr(sender, "id", "未知用户")))
    sender_line = f"发信用户：{sender_label}"
    if sender_username and not sender_label.startswith("@"):
        sender_line = f"{sender_line} (@{sender_username})"
    lines = [
        f"群链接：{group_link or '-'}",
        sender_line,
        f"触发关键词：{matched_keyword or '-'}",
    ]
    return "\n".join(lines)


class PmListener:
    def __init__(self, manager: "TaskRuntimeManager") -> None:
        self.manager = manager
        self._registered_accounts: dict[int, tuple[Any, Any]] = {}
        self._register_locks: dict[int, asyncio.Lock] = {}

    async def register_account(self, account_id: int) -> bool:
        lock = self._register_locks.setdefault(account_id, asyncio.Lock())
        async with lock:
            if account_id in self._registered_accounts:
                return True
            client = TELEGRAM_CLIENTS.get(account_id)
            if client is None:
                result = await connect_account(account_id)
                if not result.get("ok"):
                    return False
                client = TELEGRAM_CLIENTS.get(account_id)
            if client is None:
                return False
            from telethon import events

            async def on_private_message(event, bound_account_id: int = account_id) -> None:
                await self._handle_incoming(event, bound_account_id)

            event_builder = events.NewMessage(incoming=True, func=lambda event: event.is_private)
            client.add_event_handler(on_private_message, event_builder)
            with suppress(Exception):
                await client.catch_up()
            self._registered_accounts[account_id] = (client, on_private_message)
            return True

    async def unregister_account(self, account_id: int) -> None:
        registered = self._registered_accounts.pop(account_id, None)
        if not registered:
            return
        client, handler = registered
        with suppress(Exception):
            client.remove_event_handler(handler)

    async def _find_group_message_reply_context(self, account_id: int) -> dict | None:
        async with aiosqlite.connect(DB_PATH) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                """
                SELECT t.id AS task_id, t.name AS task_name, g.enable_dm_reply, g.dm_reply_mode
                FROM tasks t
                JOIN group_message_task_configs g ON g.task_id = t.id
                JOIN group_message_send_records r ON r.task_id = t.id
                WHERE t.category IN ('group_message', 'asset_group_message')
                  AND t.status IN ('running', 'paused', 'stopped')
                  AND g.enable_dm_reply = 1
                  AND r.account_id = ?
                  AND r.status = 'sent'
                ORDER BY r.sent_at DESC, r.id DESC
                LIMIT 1
                """,
                (account_id,),
            )
            row = await cursor.fetchone()
            await cursor.close()
        return dict(row) if row else None

    async def _handle_incoming(self, event: Any, account_id: int) -> None:
        message = event.message
        text = await _message_text(message) if message else ""
        if not message or not text:
            return
        sender = await event.get_sender()
        if not sender:
            return
        target_user_id = str(sender.id)
        target_access_hash = _sender_access_hash(sender)
        target_username = getattr(sender, "username", "") or ""
        target_display_name = getattr(sender, "first_name", "") or target_username or target_user_id
        with suppress(Exception):
            await event.client.send_read_acknowledge(event.chat_id, message)
        async with aiosqlite.connect(DB_PATH) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute("SELECT message_notifications_enabled FROM accounts WHERE id = ?", (account_id,))
            account_row = await cursor.fetchone()
            await cursor.close()
        if not account_row:
            return
        conversation = await _find_active_conversation(account_id, target_user_id)
        account_notifications_enabled = bool(account_row["message_notifications_enabled"])
        conversation_notifications_enabled = bool(conversation.get("notifications_enabled", 0)) if conversation else False
        group_message_context = None if conversation else await self._find_group_message_reply_context(account_id)
        if not account_notifications_enabled and not conversation_notifications_enabled and not group_message_context:
            return
        if not conversation:
            source_task_id = int(group_message_context.get("task_id") or 0) if group_message_context else 0
            source_reply_mode = "ai" if group_message_context and str(group_message_context.get("dm_reply_mode") or "manual") == "ai" else "manual"
            conversation_id = await _create_conversation(
                task_id=source_task_id,
                account_id=account_id,
                source_group_link="",
                target_user_id=target_user_id,
                target_access_hash=target_access_hash,
                target_username=target_username,
                target_display_name=target_display_name,
                hit_keyword="",
                hit_message_id=str(getattr(message, "id", "")),
                hit_message_text=text,
                reply_mode=source_reply_mode,
                status="ai" if source_reply_mode == "ai" else "waiting",
                reason="发群任务收到私聊回复" if group_message_context else "收到私聊消息",
                notifications_enabled=True,
            )
            conversation = await _load_conversation(conversation_id)
        if not conversation:
            return
        await _update_conversation_target(int(conversation["id"]), target_access_hash=target_access_hash, target_username=target_username, target_display_name=target_display_name)
        if not bool(conversation.get("notifications_enabled", 1)) and not account_notifications_enabled:
            return
        if account_notifications_enabled and not bool(conversation.get("notifications_enabled", 1)):
            async with aiosqlite.connect(DB_PATH) as db:
                await db.execute("UPDATE conversations SET notifications_enabled = 1, updated_at = CURRENT_TIMESTAMP WHERE id = ?", (int(conversation["id"]),))
                await db.commit()
            conversation = {**dict(conversation), "notifications_enabled": 1}
        await _add_conversation_message(int(conversation["id"]), "user", text, str(getattr(message, "id", "")))
        await _log_event(
            "info",
            "dm_incoming",
            f"账号 {account_id} 收到来自 {target_display_name} 的私聊消息",
            {"conversation_id": int(conversation["id"]), "account_id": account_id, "target_user_id": target_user_id},
        )
        if str(conversation.get("reply_mode") or "manual") != "ai":
            await _update_conversation_status(int(conversation["id"]), status="waiting", reason="等待人工回复", last_action="收到私聊")
            return
        reply = await _generate_followup_reply(conversation, text)
        if not reply:
            await _update_conversation_status(int(conversation["id"]), status="waiting", reason="AI 未生成回复", last_action="收到私聊")
            return
        await _enqueue_dm(int(conversation["id"]), account_id, reply, "ai_reply")
        await _update_conversation_status(int(conversation["id"]), status="ai", reply_mode="ai", reason="AI 续聊排队中", last_action="AI 已入队")


class TaskWorker:
    def __init__(self, task_id: int, manager: "TaskRuntimeManager") -> None:
        self.task_id = task_id
        self.manager = manager
        self.status = "init"
        self._handlers: list[tuple[Any, Any, Any, int, str]] = []
        self._pollers: list[tuple[asyncio.Task[None], int, str]] = []
        self._account_ready_tasks: dict[int, asyncio.Task[dict[str, Any]]] = {}
        self.behavior_mode = "dm"
        self.monitor_collect_group_links = False
        self.skip_join_monitor = False
        self.poll_interval_seconds = 5
        self.forward_targets: list[str] = []
        self.ai_followup_enabled = True
        self.matcher = KeywordMatcher([])
        self._collected_link_message_ids: set[tuple[int, str, str]] = set()
        self._group_account_ids: dict[str, set[int]] = {}
        self._group_permission_failures: dict[str, set[int]] = {}
        self._paused_group_links: set[str] = set()

    async def start(self) -> bool:
        self.status = "starting"
        task = await _load_task(self.task_id)
        if not task:
            self.status = "error"
            return False
        groups = self._parse_groups(task)
        await _sync_runtime_bindings(self.task_id, groups)
        self._group_account_ids = {group.group_link: set(group.account_ids) for group in groups}
        self._group_permission_failures.clear()
        self._paused_group_links = {group.group_link for group in groups if group.monitor_status == "paused"}
        self.behavior_mode = str(task.get("behavior_mode") or "dm")
        self.monitor_collect_group_links = bool(task.get("monitor_collect_group_links"))
        self.skip_join_monitor = bool(task.get("skip_join_monitor"))
        self.poll_interval_seconds = max(3, min(60, int(task.get("poll_interval_seconds") or 5)))
        self.forward_targets = [item for item in str(task.get("first_reply_templates") or "").splitlines() if item.strip()] if self.behavior_mode == "forward" else []
        self.ai_followup_enabled = bool(task.get("ai_followup_enabled", True))
        self.matcher = KeywordMatcher(_split_lines(str(task.get("keywords") or "")))
        await _log_event("info", "task_worker_boot", f"任务 {task['name']} 开始启动", {"task_id": self.task_id})
        await _log_event("info", "task_worker_starting", f"任务 {task['name']} 开始加载群和账号", {"task_id": self.task_id, "group_count": len(groups), "account_bindings": sum(len(group.account_ids) for group in groups)})

        for group in groups:
            if group.monitor_status == "paused":
                await _log_event(
                    "warning",
                    "task_group_monitor_paused_skip",
                    f"任务 {task['name']} 跳过已暂停群链接：{group.group_name}",
                    {"task_id": self.task_id, "group_link": group.group_link, "group_name": group.group_name, "reason": group.monitor_pause_reason},
                )
                continue
            await _log_event("info", "task_group_setup_start", f"开始处理监控群 {group.group_name}", {"task_id": self.task_id, "group_link": group.group_link, "group_name": group.group_name, "account_ids": group.account_ids})

        semaphore = asyncio.Semaphore(6)

        async def setup_binding(group: TaskGroupBinding, account_id: int) -> bool:
            async with semaphore:
                try:
                    if await self._setup_listener(task, group, account_id):
                        return True
                    await _log_event("warning", "task_listener_setup_failed", f"账号 {account_id} 在群 {group.group_name} 设置监听失败", {"task_id": self.task_id, "account_id": account_id, "group_link": group.group_link})
                except Exception as exc:
                    await _update_binding(self.task_id, group.group_link, account_id, status="exception", in_group=False, reason=str(exc))
                    await _log_event("error", "task_listener_setup_failed", f"账号 {account_id} 在群 {group.group_name} 设置监听失败: {exc}", {"task_id": self.task_id, "account_id": account_id, "group_link": group.group_link, "error": str(exc)})
                return False

        active_groups = [group for group in groups if group.monitor_status != "paused"]
        if not active_groups:
            self.status = "paused"
            await _set_task_status_row(self.task_id, "paused")
            await _log_event(
                "warning",
                "task_worker_no_active_groups",
                f"任务 {task['name']} 没有可运行的群链接，已暂停",
                {"task_id": self.task_id, "paused_groups": [group.group_link for group in groups]},
            )
            return False
        setup_tasks = [setup_binding(group, account_id) for group in active_groups for account_id in group.account_ids]
        results = await asyncio.gather(*setup_tasks) if setup_tasks else []
        success = sum(1 for item in results if item)
        failures = len(results) - success

        if success == 0:
            self.status = "stopped"
            await _set_task_status_row(self.task_id, "stopped")
            await _update_task_bindings_status(self.task_id, "exception", in_group=False)
            await _log_event(
                "error",
                "task_auto_stopped_all_accounts_exception",
                f"任务 {task['name']} 所有账号均不可用，已自动停止",
                {"task_id": self.task_id, "success_accounts": 0, "failed_accounts": failures},
            )
            return False

        self.status = "running"
        await _set_task_status_row(self.task_id, "running", started=True)
        await _log_event(
            "info",
            "task_worker_started",
            f"任务 {task['name']} 已启动，成功监听 {success} 个账号",
            {"task_id": self.task_id, "listener_success": success, "listener_failed": failures},
        )
        return True

    async def stop(self, *, final_status: str = "stopped") -> None:
        self.status = final_status
        for client, handler, event_builder, account_id, group_link in list(self._handlers):
            with suppress(Exception):
                client.remove_event_handler(handler, event_builder)
            get_presence_runtime().unregister(account_id)
            await _update_binding(self.task_id, group_link, account_id, status="assigned" if final_status == "paused" else "stopped", in_group=False)
        self._handlers.clear()
        for poller, account_id, group_link in list(self._pollers):
            poller.cancel()
            with suppress(asyncio.CancelledError):
                await poller
            get_presence_runtime().unregister(account_id)
            await _update_binding(self.task_id, group_link, account_id, status="assigned" if final_status == "paused" else "stopped", in_group=False)
        self._pollers.clear()
        await _set_task_status_row(self.task_id, final_status)
        stop_status = "assigned" if final_status == "paused" else "stopped"
        for group_link in self._paused_group_links:
            await _update_group_bindings(self.task_id, group_link, status="paused", in_group=False, reason="免加入轮询权限不足，群链接已暂停")
        await _update_task_bindings_status(self.task_id, stop_status, in_group=False)
        for group_link in self._paused_group_links:
            await _update_group_bindings(self.task_id, group_link, status="paused", in_group=False, reason="免加入轮询权限不足，群链接已暂停")
        await _log_event("warning" if final_status != "running" else "info", "task_worker_stopped", f"任务 {self.task_id} 已停止监听", {"task_id": self.task_id, "status": final_status})

    def _parse_groups(self, task: dict) -> list[TaskGroupBinding]:
        groups: list[TaskGroupBinding] = []
        for item in task.get("task_groups") or []:
            if not isinstance(item, dict):
                continue
            group_link = str(item.get("group_link") or "").strip()
            if not group_link:
                continue
            account_ids: list[int] = []
            for account_id in item.get("account_ids") or []:
                try:
                    account_ids.append(int(account_id))
                except (TypeError, ValueError):
                    continue
            if not account_ids:
                continue
            groups.append(
                TaskGroupBinding(
                    group_link=group_link,
                    group_name=str(item.get("group_name") or "").strip() or self._infer_group_name(group_link),
                    account_ids=account_ids,
                    monitor_status=str(item.get("monitor_status") or "").strip(),
                    monitor_pause_reason=str(item.get("monitor_pause_reason") or "").strip(),
                )
            )
        return groups

    async def _ensure_task_account_ready(self, account_id: int) -> dict[str, Any]:
        task = self._account_ready_tasks.get(account_id)
        if task is None:
            action = "dm_active" if self.behavior_mode == "dm" else "group_msg_active"
            task = asyncio.create_task(_ensure_account_runtime_ready(account_id, task_id=self.task_id, action=action))
            self._account_ready_tasks[account_id] = task
        return await task

    async def _setup_listener(self, task: dict, group: TaskGroupBinding, account_id: int) -> bool:
        result = await self._ensure_task_account_ready(account_id)
        if not result.get("ok"):
            await _update_binding(self.task_id, group.group_link, account_id, status="exception", in_group=False, reason=str(result.get("message") or "账号不可用"))
            return False
        client = TELEGRAM_CLIENTS.get(account_id)
        if client is None:
            await _update_binding(self.task_id, group.group_link, account_id, status="exception", in_group=False, reason="未获取到客户端")
            return False
        await self.manager.pm_listener.register_account(account_id)
        if self.skip_join_monitor:
            entity = await self._ensure_account_preview_group(client, account_id, group.group_link)
            if entity is None:
                return False
            poller = asyncio.create_task(self._poll_preview_messages(task, client, entity, account_id, group.group_link, group.group_name))
            self._pollers.append((poller, account_id, group.group_link))
            get_presence_runtime().register(account_id)
            await _update_binding(self.task_id, group.group_link, account_id, status="monitoring", in_group=False)
            await _log_event(
                "info",
                "task_preview_listener_started",
                f"任务 {task['name']}：账号 {account_id} 开始免加入监听 {group.group_name}",
                {"task_id": self.task_id, "account_id": account_id, "group_link": group.group_link, "poll_interval_seconds": self.poll_interval_seconds},
            )
            return True
        entity = await self._ensure_account_in_group(client, account_id, group.group_link)
        if entity is None:
            return False

        from telethon import events

        async def handler(event: Any, bound_account_id: int = account_id, bound_group_link: str = group.group_link) -> None:
            await self._on_group_message(event, bound_account_id, bound_group_link)

        event_builder = events.NewMessage(chats=entity)
        client.add_event_handler(handler, event_builder)
        self._handlers.append((client, handler, event_builder, account_id, group.group_link))
        get_presence_runtime().register(account_id)
        await _update_binding(self.task_id, group.group_link, account_id, status="monitoring", in_group=True)
        await _log_event(
            "info",
            "task_listener_started",
            f"任务 {task['name']}：账号 {account_id} 开始监听 {group.group_name}",
            {"task_id": self.task_id, "account_id": account_id, "group_link": group.group_link},
        )
        asyncio.create_task(self._catch_up_recent_messages(client, entity, account_id, group.group_link))
        return True

    async def _ensure_account_preview_group(self, client: Any, account_id: int, group_link: str) -> Any | None:
        target = self._resolve_group_target(group_link)
        if self._extract_invite_hash(target):
            reason = "免加入群监听仅支持公开群链接"
            await _update_binding(self.task_id, group_link, account_id, status="exception", in_group=False, reason=reason)
            await _log_event(
                "error",
                "account_preview_group_failed",
                f"账号 {account_id} 免加入监听失败：{reason}",
                {"task_id": self.task_id, "account_id": account_id, "group_link": group_link, "error": reason},
            )
            return None
        try:
            return await client.get_entity(target)
        except Exception as exc:
            reason = str(exc).strip() or type(exc).__name__
            await _update_binding(self.task_id, group_link, account_id, status="exception", in_group=False, reason=reason)
            await _log_event(
                "error",
                "account_preview_group_failed",
                f"账号 {account_id} 免加入监听失败：{reason}",
                {"task_id": self.task_id, "account_id": account_id, "group_link": group_link, "error": reason},
            )
            return None

    async def _ensure_account_in_group(self, client: Any, account_id: int, group_link: str) -> Any | None:
        target = self._resolve_group_target(group_link)
        try:
            entity = await self._join_group(client, target)
            
            # 检测并处理验证
            entity = await self._handle_group_verification(client, account_id, group_link, entity)
            
            return entity
        except Exception as exc:
            reason = str(exc).strip() or type(exc).__name__
            await _update_binding(self.task_id, group_link, account_id, status="exception", in_group=False, reason=reason)
            await _log_event(
                "error",
                "account_join_group_failed",
                f"账号 {account_id} 加入群失败：{reason}",
                {"task_id": self.task_id, "account_id": account_id, "group_link": group_link, "error": reason},
            )
            return None

    async def _join_group(self, client: Any, target: str) -> Any:
        from telethon.tl.functions.channels import JoinChannelRequest
        from telethon.tl.functions.messages import ImportChatInviteRequest

        invite_hash = self._extract_invite_hash(target)
        if invite_hash:
            try:
                result = await client(ImportChatInviteRequest(invite_hash))
                chats = getattr(result, "chats", []) or []
                if chats:
                    return chats[0]
            except Exception as exc:
                exc_text = str(exc).upper()
                # 已经在群里 → 继续往下用 get_entity 拿到 entity
                if "ALREADY" in exc_text:
                    pass
                # 申请已提交，等管理员审批 → 抛出审批异常
                elif "SUCCESSFULLY REQUESTED" in exc_text or "INVITE_REQUEST_SENT" in exc_text:
                    raise PendingApprovalError(target) from exc
                else:
                    raise
            return await client.get_entity(target)
        try:
            await client(JoinChannelRequest(target))
        except Exception as exc:
            exc_text = str(exc).upper()
            if "ALREADY" in exc_text:
                pass
            elif "SUCCESSFULLY REQUESTED" in exc_text or "INVITE_REQUEST_SENT" in exc_text:
                raise PendingApprovalError(target) from exc
            else:
                raise
        return await client.get_entity(target)

    async def _on_group_message(self, event: Any, account_id: int, group_link: str) -> None:
        message = event.message
        sender = await event.get_sender()
        if not sender:
            return
        await self._process_group_message(event.client, account_id, group_link, message, sender, acknowledge_target=event.chat_id)

    async def _process_group_message(self, client: Any, account_id: int, group_link: str, message: Any, sender: Any, *, acknowledge_target: Any | None = None, log_suffix: str = "") -> None:
        text = await _message_text(message)
        if not text:
            return
        if _is_bot_sender(sender):
            return
        me = await client.get_me()
        if sender.id == me.id:
            return
        message_id = str(getattr(message, "id", ""))
        if self.monitor_collect_group_links:
            await self._collect_group_links_from_message(text, account_id, group_link, message_id)
        matched_keyword = self.matcher.match(text)
        if not matched_keyword:
            return
        if await _is_message_processed(self.task_id, account_id, group_link, message_id):
            return
        if acknowledge_target is not None:
            with suppress(Exception):
                await client.send_read_acknowledge(acknowledge_target, message)
        task = await _load_task(self.task_id)
        if not task:
            return
        suffix = log_suffix or ""
        if bool(task.get("ai_intent_enabled")):
            group_name = next((str(item.get("group_name") or "").strip() for item in (task.get("task_groups") or []) if str(item.get("group_link") or "").strip() == group_link), "") or self._infer_group_name(group_link)
            hit_context = _keyword_context(text, matched_keyword)
            await _log_event(
                "info",
                "ai_intent_started",
                f"任务 {task['name']}：开始AI意向判断{suffix}｜群：{group_name}｜关键词：{matched_keyword}｜片段：{hit_context}",
                {"task_id": self.task_id, "account_id": account_id, "keyword": matched_keyword, "group_link": group_link, "group_name": group_name, "message_id": message_id, "message_text": text[:500], "hit_context": hit_context},
            )
            intent_passed, intent_answer = await _judge_ai_intent(task, matched_keyword, text)
            await _log_event(
                "info",
                "ai_intent_result",
                f"任务 {task['name']}：AI意向判断{'通过' if intent_passed else '未通过'}{suffix}｜群：{group_name}｜关键词：{matched_keyword}｜片段：{hit_context}",
                {"task_id": self.task_id, "account_id": account_id, "keyword": matched_keyword, "group_link": group_link, "group_name": group_name, "message_id": message_id, "ai_answer": intent_answer, "passed": intent_passed, "hit_context": hit_context},
            )
            if not intent_passed:
                await _mark_message_processed(self.task_id, account_id, group_link, message_id, "ai_intent_skip")
                return
        daily_limit = max(0, int(task.get("daily_user_trigger_limit") or 0))
        target_user_id = str(getattr(sender, "id", "") or "")
        if daily_limit > 0 and not await _claim_daily_user_trigger(self.task_id, target_user_id, group_link, message_id, daily_limit):
            await _mark_message_processed(self.task_id, account_id, group_link, message_id, "daily_user_limit_skip")
            await _log_event(
                "info",
                "daily_user_trigger_limit_skip",
                f"任务 {task['name']}：用户 {target_user_id} 今日触发次数已达上限 {daily_limit}，跳过命中",
                {"task_id": self.task_id, "account_id": account_id, "group_link": group_link, "message_id": message_id, "target_user_id": target_user_id, "daily_user_trigger_limit": daily_limit, "keyword": matched_keyword},
            )
            return
        # ── Auto-collect customer ──
        if task.get("auto_collect_customers", 1):
            try:
                await collect_customer(
                    telegram_user_id=str(getattr(sender, "id", "") or ""),
                    access_hash=str(_sender_access_hash(sender)),
                    username=getattr(sender, "username", "") or "",
                    display_name=getattr(sender, "first_name", "") or "",
                    language_code=str(getattr(sender, "lang_code", "") or ""),
                    source="monitor",
                    hit_record={
                        "task_id": self.task_id,
                        "account_id": account_id,
                        "group_link": group_link,
                        "keyword": matched_keyword,
                        "message": text[:500],
                        "time": datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
                    },
                )
            except Exception:
                pass
        if self.behavior_mode == "forward":
            await self._handle_forward_message(client, account_id, group_link, message, sender, matched_keyword, text)
            await _mark_message_processed(self.task_id, account_id, group_link, message_id, "forward")
            return
        if not _is_private_user_sender(sender):
            await _mark_message_processed(self.task_id, account_id, group_link, message_id, "non_private_user_skip")
            await _log_event(
                "info",
                "non_private_user_skip",
                f"任务 {task['name']}：命中对象不是可私聊用户，跳过私聊建单",
                {"task_id": self.task_id, "account_id": account_id, "group_link": group_link, "message_id": message_id, "sender_id": str(getattr(sender, "id", "")), "sender_type": type(sender).__name__, "keyword": matched_keyword},
            )
            return
        await self._handle_dm_message(account_id, group_link, message, sender, matched_keyword, text)
        await _mark_message_processed(self.task_id, account_id, group_link, message_id, "dm")

    async def _collect_group_links_from_message(self, text: str, account_id: int, group_link: str, message_id: str) -> None:
        cache_key = (account_id, group_link, message_id)
        if cache_key in self._collected_link_message_ids:
            return
        self._collected_link_message_ids.add(cache_key)
        if len(self._collected_link_message_ids) > 5000:
            self._collected_link_message_ids.clear()
        links = extract_tg_group_links(text)
        if not links:
            return
        inserted = await auto_ingest_task_message_group_links(links)
        if inserted > 0:
            await _log_event(
                "info",
                "monitor_collected_group_links",
                f"任务 {self.task_id} 从监控消息收集到 {inserted} 个新群链接",
                {"task_id": self.task_id, "account_id": account_id, "group_link": group_link, "message_id": message_id, "inserted": inserted, "links": links[:20]},
            )

    async def _persist_group_monitor_pause(self, group_link: str, reason: str) -> None:
        async with aiosqlite.connect(DB_PATH) as db:
            cursor = await db.execute("SELECT task_groups FROM tasks WHERE id = ?", (self.task_id,))
            row = await cursor.fetchone()
            await cursor.close()
            if not row:
                return
            try:
                groups = json.loads(row[0] or "[]")
            except json.JSONDecodeError:
                groups = []
            changed = False
            for item in groups:
                if not isinstance(item, dict) or str(item.get("group_link") or "").strip() != group_link:
                    continue
                item["monitor_status"] = "paused"
                item["monitor_pause_reason"] = reason[:500]
                item["monitor_paused_at"] = datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
                changed = True
            if not changed:
                return
            await db.execute("UPDATE tasks SET task_groups = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?", (json.dumps(groups, ensure_ascii=True), self.task_id))
            await db.commit()

    async def _pause_skip_join_group_link(self, task: dict, group_link: str, group_name: str, reason: str) -> None:
        if group_link in self._paused_group_links:
            return
        self._paused_group_links.add(group_link)
        await self._persist_group_monitor_pause(group_link, reason)
        await _update_group_bindings(self.task_id, group_link, status="paused", in_group=False, reason=reason)
        current_task = asyncio.current_task()
        remaining_pollers: list[tuple[asyncio.Task[None], int, str]] = []
        cancelled_accounts: list[int] = []
        for poller, poller_account_id, poller_group_link in self._pollers:
            if poller_group_link != group_link:
                remaining_pollers.append((poller, poller_account_id, poller_group_link))
                continue
            get_presence_runtime().unregister(poller_account_id)
            cancelled_accounts.append(poller_account_id)
            if poller is not current_task:
                poller.cancel()
        self._pollers = remaining_pollers
        await _log_event(
            "warning",
            "task_group_monitor_auto_paused",
            f"任务 {task['name']} 群链接已暂停：{group_name}",
            {"task_id": self.task_id, "group_link": group_link, "group_name": group_name, "reason": reason, "account_ids": sorted(cancelled_accounts)},
        )

    async def _record_preview_permission_failure(self, task: dict, account_id: int, group_link: str, group_name: str, exc: Exception) -> bool:
        reason = str(exc).strip() or type(exc).__name__
        failures = self._group_permission_failures.setdefault(group_link, set())
        failures.add(account_id)
        expected_accounts = self._group_account_ids.get(group_link) or {account_id}
        if not expected_accounts.issubset(failures):
            await _update_binding(self.task_id, group_link, account_id, status="exception", in_group=False, reason=reason)
            return False
        pause_reason = "免加入轮询读取历史失败：所有分配账号都没有该群链接读取权限，可能未加入、被封禁或目标限制非成员读取"
        await self._pause_skip_join_group_link(task, group_link, group_name, pause_reason)
        return True

    async def _catch_up_recent_messages(self, client: Any, entity: Any, account_id: int, group_link: str) -> None:
        await asyncio.sleep(1)
        try:
            async for message in client.iter_messages(entity, limit=10):
                sender = await message.get_sender()
                if not sender:
                    continue
                await self._process_group_message(client, account_id, group_link, message, sender, acknowledge_target=entity, log_suffix="（回捞消息）")
        except Exception as exc:
            await _log_event("warning", "catch_up_recent_messages_failed", f"任务 {self.task_id} 回捞最近消息失败：{exc}", {"task_id": self.task_id, "account_id": account_id, "group_link": group_link})

    async def _poll_preview_messages(self, task: dict, client: Any, entity: Any, account_id: int, group_link: str, group_name: str) -> None:
        while self.status in {"starting", "running"}:
            try:
                messages: list[Any] = []
                async for message in client.iter_messages(entity, limit=10):
                    messages.append(message)
                for message in reversed(messages):
                    sender = await message.get_sender()
                    if not sender:
                        continue
                    await self._process_group_message(client, account_id, group_link, message, sender, log_suffix="（免加入轮询）")
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                if _is_channel_private_error(exc):
                    paused = await self._record_preview_permission_failure(task, account_id, group_link, group_name, exc)
                    if paused:
                        return
                await _log_event(
                    "warning",
                    "preview_poll_failed",
                    f"任务 {task['name']} 免加入轮询失败：{exc}",
                    {"task_id": self.task_id, "account_id": account_id, "group_link": group_link, "group_name": group_name, "traceback": traceback.format_exc()},
                )
            await asyncio.sleep(self.poll_interval_seconds)

    async def _handle_dm_message(self, account_id: int, group_link: str, message: Any, sender: Any, matched_keyword: str, message_text: str) -> None:
        target_user_id = str(sender.id)
        target_access_hash = _sender_access_hash(sender)
        target_username = getattr(sender, "username", "") or ""
        target_display_name = getattr(sender, "first_name", "") or target_username or target_user_id
        existing = await _find_active_conversation(account_id, target_user_id)
        if existing:
            await _update_conversation_target(int(existing["id"]), target_access_hash=target_access_hash, target_username=target_username, target_display_name=target_display_name)
            await _log_event(
                "info",
                "keyword_hit_existing_conversation",
                f"用户 {target_display_name} 已存在进行中的会话，跳过重复建单",
                {"task_id": self.task_id, "account_id": account_id, "conversation_id": int(existing['id']), "target_user_id": target_user_id},
            )
            return
        task = await _load_task(self.task_id)
        if not task:
            return
        reply_mode = "ai" if self.ai_followup_enabled else "manual"
        first_reply = await _generate_first_reply(task, matched_keyword, message_text, group_link, account_id)
        initial_status = "pending_first_reply" if first_reply else ("ai" if self.ai_followup_enabled else "waiting")
        conversation_id = await _create_conversation(
            task_id=self.task_id,
            account_id=account_id,
            source_group_link=group_link,
            target_user_id=target_user_id,
            target_access_hash=target_access_hash,
            target_username=target_username,
            target_display_name=target_display_name,
            hit_keyword=matched_keyword,
            hit_message_id=str(getattr(message, "id", "")),
            hit_message_text=message_text,
            reply_mode=reply_mode,
            status=initial_status,
            reason="关键词命中",
            notifications_enabled=True,
        )
        await _add_conversation_message(conversation_id, "target", message_text, str(getattr(message, "id", "")))
        await _increment_task_hit(self.task_id)
        await _log_event(
            "info",
            "keyword_hit",
            f"任务 {task['name']} 命中关键词，创建新会话：{target_display_name}",
            {"task_id": self.task_id, "account_id": account_id, "conversation_id": conversation_id, "keyword": matched_keyword, "target_user_id": target_user_id},
        )
        if first_reply:
            await _enqueue_dm(conversation_id, account_id, first_reply, "first_reply")
            await _update_conversation_status(conversation_id, status="pending_first_reply", reply_mode=reply_mode, reason="首句已入队", last_action="首句排队中")
            await _log_event(
                "info",
                "first_reply_queued",
                f"会话 {conversation_id} 首句已入队",
                {"task_id": self.task_id, "account_id": account_id, "conversation_id": conversation_id},
            )

    async def _handle_forward_message(self, client: Any, account_id: int, group_link: str, message: Any, sender: Any, matched_keyword: str, message_text: str) -> None:
        task = await _load_task(self.task_id)
        if not task:
            return
        if not self.forward_targets:
            await _log_event("warning", "forward_targets_missing", f"任务 {task['name']} 未配置转发目标", {"task_id": self.task_id})
            return
        message_id = str(getattr(message, "id", ""))
        await _increment_task_hit(self.task_id)
        append_context = bool(task.get("forward_append_context"))
        forward_as_original = bool(task.get("forward_as_original"))
        group_name = next((str(item.get("group_name") or "").strip() for item in (task.get("task_groups") or []) if str(item.get("group_link") or "").strip() == group_link), "") or self._infer_group_name(group_link)
        context_text = await _format_forward_context(group_link=group_link, sender=sender, matched_keyword=matched_keyword) if append_context else ""
        message_text = (message_text or "").strip()

        async def send_to_target(send_client: Any, target: str, send_account_id: int) -> None:
            resolved_target = self._resolve_group_target(target) or target
            risk = await _check_group_message_risk(send_account_id, resolved_target)
            if not risk.get("allow"):
                raise RuntimeError(str(risk.get("reason") or "风控阻止"))
            if forward_as_original:
                forwarded = await send_client.forward_messages(target, message)
                if append_context:
                    forwarded_message = forwarded[0] if isinstance(forwarded, list) else forwarded
                    await send_client.send_message(target, context_text, reply_to=forwarded_message)
                await _record_action(send_account_id, "gmsg", resolved_target)
                return
            composed_parts = [part for part in [message_text, context_text] if part]
            if not composed_parts:
                raise RuntimeError("命中的群消息没有可复制的文本内容")
            await send_client.send_message(target, "\n\n".join(composed_parts))
            await _record_action(send_account_id, "gmsg", resolved_target)

        for target in self.forward_targets:
            if not await _claim_forward_target(self.task_id, group_link, message_id, target, account_id):
                continue
            try:
                await send_to_target(client, target, account_id)
                await _update_forward_target_status(self.task_id, group_link, message_id, target, "forwarded")
                await _create_forward_record(self.task_id, str(task["name"]), group_name, group_link, matched_keyword, target, "forwarded", message_id)
            except Exception as exc:
                error_text = str(exc).strip() or type(exc).__name__
                replacement_account_id = await _select_task_replacement_account(self.task_id, {account_id})
                if replacement_account_id:
                    replacement_ready = await self._ensure_task_account_ready(replacement_account_id)
                    replacement_client = TELEGRAM_CLIENTS.get(replacement_account_id)
                    if replacement_ready.get("ok") and replacement_client is not None:
                        try:
                            await _update_forward_target_account(self.task_id, group_link, message_id, target, replacement_account_id)
                            await send_to_target(replacement_client, target, replacement_account_id)
                            await _update_forward_target_status(self.task_id, group_link, message_id, target, "forwarded")
                            await _create_forward_record(self.task_id, str(task["name"]), group_name, group_link, matched_keyword, target, "forwarded", message_id)
                            await _log_event(
                                "warning",
                                "forward_replacement_account_used",
                                f"任务 {task['name']} 转发目标 {target} 原账号 {account_id} 失败，已用账号 {replacement_account_id} 顶替转发一次",
                                {"task_id": self.task_id, "group_link": group_link, "message_id": message_id, "target": target, "failed_account_id": account_id, "replacement_account_id": replacement_account_id, "error": error_text[:500]},
                            )
                            continue
                        except Exception as retry_exc:
                            retry_error = str(retry_exc).strip() or type(retry_exc).__name__
                            error_text = f"原账号失败：{error_text}；顶替账号 {replacement_account_id} 失败：{retry_error}"
                    else:
                        error_text = f"原账号失败：{error_text}；顶替账号 {replacement_account_id} 不可用：{replacement_ready.get('message') or '客户端不可用'}"
                await _update_forward_target_status(self.task_id, group_link, message_id, target, "failed", error_text)
                await _create_forward_record(self.task_id, str(task["name"]), group_name, group_link, matched_keyword, target, "failed", error_text)
        await _log_event(
            "info",
            "keyword_forwarded",
            f"任务 {task['name']} 已处理转发命中：{getattr(sender, 'username', '') or sender.id}",
            {"task_id": self.task_id, "account_id": account_id, "keyword": matched_keyword, "target_user_id": str(sender.id)},
        )

    @staticmethod
    def _resolve_group_target(raw: str) -> str:
        value = (raw or "").strip()
        if not value:
            return ""
        if value.startswith("@"):
            return value
        parsed = urlparse(value)
        if parsed.netloc.lower().endswith("t.me"):
            path = parsed.path.strip("/")
            if path:
                parts = path.split("/")
                # 邀请链接 t.me/joinchat/HASH 或 t.me/+HASH 保持不变
                if parts[0] == "joinchat" or parts[0].startswith("+"):
                    return f"https://t.me/{path}"
                # 含消息 ID 的深链接 t.me/username/123456 → t.me/username
                if len(parts) >= 2 and parts[1].isdigit():
                    return f"https://t.me/{parts[0]}"
                return f"https://t.me/{path}"
        return value

    @staticmethod
    def _extract_invite_hash(raw: str) -> str:
        value = (raw or "").strip()
        if "+" in value:
            return value.rsplit("+", 1)[-1].strip("/")
        marker = "joinchat/"
        if marker in value:
            return value.split(marker, 1)[-1].strip("/")
        return ""

    @staticmethod
    def _infer_group_name(group_link: str) -> str:
        cleaned = group_link.strip().replace("https://t.me/", "").replace("http://t.me/", "").replace("@", "").strip("/")
        return cleaned or "未命名群"

    async def _handle_group_verification(
        self, 
        client: Any, 
        account_id: int, 
        group_link: str, 
        entity: Any
    ) -> Any | None:
        """
        处理加群后的验证
        
        Args:
            client: Telegram 客户端
            account_id: 账号 ID
            group_link: 群组链接
            entity: 群组实体
            
        Returns:
            群组实体（如果验证成功）或 None（如果需要人工处理）
        """
        from app.verification_handler import (
            VerificationDetector,
            VerificationType,
            ChannelFollowHandler,
            ButtonQuizHandler,
            TextAnswerHandler,
            push_verification_to_chat,
            record_verification
        )
        
        try:
            # 1. 检测验证
            detector = VerificationDetector()
            verification = await detector.detect_verification(
                client,
                entity.id,
                timeout=10
            )
            
            # 2. 无验证，直接返回
            if verification.type == VerificationType.NONE:
                await _log_event(
                    "info",
                    "verification_not_detected",
                    f"账号 {account_id} 加入群 {group_link} 未检测到验证，可正常使用",
                    {"task_id": self.task_id, "account_id": account_id, "group_link": group_link}
                )
                return entity
            
            # 截取问题文本预览（用于日志显示）
            question_preview = verification.question[:100].replace("\n", " ") if verification.question else ""
            
            # 记录检测到验证
            type_label_map = {
                "channel_follow": "频道关注",
                "button_quiz": "按钮问答",
                "text_answer": "文字回答",
                "captcha": "图片验证码",
                "complex": "复杂验证",
            }
            type_label = type_label_map.get(verification.type.value, verification.type.value)
            
            await _log_event(
                "info",
                "verification_detected",
                f"账号 {account_id} 在群 {group_link} 检测到【{type_label}】验证 | 问题：{question_preview}",
                {
                    "task_id": self.task_id,
                    "account_id": account_id,
                    "group_link": group_link,
                    "verification_type": verification.type.value,
                    "verification_type_label": type_label,
                    "question": verification.question[:500],
                    "buttons_count": len(verification.buttons) if verification.buttons else 0,
                    "channel_links": verification.channel_links if verification.channel_links else []
                }
            )
            
            # 3. 频道关注验证 - 自动处理
            if verification.type == VerificationType.CHANNEL_FOLLOW:
                handler = ChannelFollowHandler()
                success = await handler.handle(client, verification)
                
                if success:
                    channels_text = ", ".join(verification.channel_links) if verification.channel_links else "未知"
                    await _log_event(
                        "info",
                        "verification_channel_follow_success",
                        f"✅ 账号 {account_id} 自动完成频道关注验证 | 已关注：{channels_text} | 群：{group_link}",
                        {
                            "task_id": self.task_id,
                            "account_id": account_id,
                            "group_link": group_link,
                            "followed_channels": verification.channel_links,
                        }
                    )
                    await record_verification(
                        self.task_id, account_id, group_link,
                        verification.type.value, verification.question,
                        "", 1.0, "auto", True
                    )
                    return entity
                else:
                    # 频道关注失败，推送到聊天界面
                    await _log_event(
                        "warning",
                        "verification_channel_follow_failed",
                        f"⚠️ 账号 {account_id} 频道关注验证自动处理失败，已推送到聊天界面 | 群：{group_link}",
                        {"task_id": self.task_id, "account_id": account_id, "group_link": group_link}
                    )
                    await self._push_verification_to_chat_interface(
                        account_id, group_link, verification
                    )
                    return None
            
            # 4. 按钮问答验证 - AI 驱动
            elif verification.type == VerificationType.BUTTON_QUIZ:
                handler = ButtonQuizHandler()
                result = await handler.handle(client, verification, ai_confidence_threshold=0.7)
                
                ai_answer = result.get("answer", "")
                ai_confidence = result.get("confidence", 0)
                
                if result.get("success") and ai_confidence >= 0.7:
                    # AI 高置信度，自动处理成功
                    await _log_event(
                        "info",
                        "verification_button_quiz_auto",
                        f"🤖 账号 {account_id} AI 自动回答按钮验证 | 问题：{question_preview} | AI答案：{ai_answer} | 置信度：{ai_confidence:.2f}",
                        {
                            "task_id": self.task_id,
                            "account_id": account_id,
                            "group_link": group_link,
                            "question": verification.question[:500],
                            "ai_answer": ai_answer,
                            "confidence": ai_confidence,
                            "all_options": [b.get("text", "") for b in verification.buttons] if verification.buttons else []
                        }
                    )
                    await record_verification(
                        self.task_id, account_id, group_link,
                        verification.type.value, verification.question,
                        ai_answer, ai_confidence,
                        "ai", True
                    )
                    return entity
                else:
                    # 置信度低或失败，推送到聊天界面
                    await _log_event(
                        "info",
                        "verification_needs_manual",
                        f"👤 账号 {account_id} 按钮验证需要人工处理 | 问题：{question_preview} | AI 置信度：{ai_confidence:.2f}（低于阈值 0.7）| 已推送到聊天界面",
                        {
                            "task_id": self.task_id,
                            "account_id": account_id,
                            "group_link": group_link,
                            "question": verification.question[:500],
                            "ai_answer": ai_answer,
                            "confidence": ai_confidence,
                            "all_options": [b.get("text", "") for b in verification.buttons] if verification.buttons else []
                        }
                    )
                    await self._push_verification_to_chat_interface(
                        account_id, group_link, verification
                    )
                    return None
            
            # 5. 文字回答验证 - AI 驱动
            elif verification.type == VerificationType.TEXT_ANSWER:
                handler = TextAnswerHandler()
                result = await handler.handle(
                    client, entity.id, verification.question,
                    ai_confidence_threshold=0.7,
                    account_id=account_id,
                    group_link=group_link,
                )
                
                ai_answer = result.get("answer", "")
                ai_confidence = result.get("confidence", 0)
                
                if result.get("success") and ai_confidence >= 0.7:
                    # AI 高置信度，自动处理成功
                    await _log_event(
                        "info",
                        "verification_text_answer_auto",
                        f"🤖 账号 {account_id} AI 自动回答文字验证 | 问题：{question_preview} | AI答案：{ai_answer} | 置信度：{ai_confidence:.2f}",
                        {
                            "task_id": self.task_id,
                            "account_id": account_id,
                            "group_link": group_link,
                            "question": verification.question[:500],
                            "ai_answer": ai_answer,
                            "confidence": ai_confidence,
                        }
                    )
                    await record_verification(
                        self.task_id, account_id, group_link,
                        verification.type.value, verification.question,
                        ai_answer, ai_confidence,
                        "ai", True
                    )
                    return entity
                else:
                    # 置信度低或失败，推送到聊天界面
                    await _log_event(
                        "info",
                        "verification_needs_manual",
                        f"👤 账号 {account_id} 文字验证需要人工处理 | 问题：{question_preview} | AI 置信度：{ai_confidence:.2f}（低于阈值 0.7）| 已推送到聊天界面",
                        {
                            "task_id": self.task_id,
                            "account_id": account_id,
                            "group_link": group_link,
                            "question": verification.question[:500],
                            "ai_answer": ai_answer,
                            "confidence": ai_confidence,
                        }
                    )
                    await self._push_verification_to_chat_interface(
                        account_id, group_link, verification
                    )
                    return None
            
            # 6. 复杂验证 - 直接推送到聊天界面
            else:
                await _log_event(
                    "warning",
                    "verification_complex",
                    f"⚠️ 账号 {account_id} 遇到复杂验证，需要人工处理 | 问题：{question_preview} | 群：{group_link}",
                    {
                        "task_id": self.task_id,
                        "account_id": account_id,
                        "group_link": group_link,
                        "question": verification.question[:500]
                    }
                )
                await self._push_verification_to_chat_interface(
                    account_id, group_link, verification
                )
                return None
                
        except Exception as exc:
            await _log_event(
                "error",
                "verification_handler_error",
                f"账号 {account_id} 验证处理异常：{str(exc)}",
                {
                    "task_id": self.task_id,
                    "account_id": account_id,
                    "group_link": group_link,
                    "error": str(exc)
                }
            )
            # 验证处理异常，返回 entity 继续任务
            return entity
    
    async def _push_verification_to_chat_interface(
        self,
        account_id: int,
        group_link: str,
        verification
    ):
        """将验证推送到聊天界面"""
        from app.verification_handler import push_verification_to_chat, record_verification
        
        conversation_id = await push_verification_to_chat(
            task_id=self.task_id,
            account_id=account_id,
            group_link=group_link,
            verification_type=verification.type.value,
            verification_data={
                "question": verification.question,
                "buttons": verification.buttons,
                "message_id": verification.message_id,
                "chat_id": verification.chat_id,
                "channel_links": verification.channel_links
            }
        )
        
        # 暂停该群的任务，等待人工处理
        await _update_binding(
            self.task_id,
            group_link,
            account_id,
            status="paused",
            in_group=False,
            reason="等待人工完成验证"
        )
        
        # 记录验证推送
        await record_verification(
            self.task_id, account_id, group_link,
            verification.type.value, verification.question,
            "", 0.0, "pending_manual", False
        )


class GroupMessageTaskWorker:
    def __init__(self, task_id: int, manager: "TaskRuntimeManager") -> None:
        self.task_id = task_id
        self.manager = manager
        self.status = "init"
        self._task: asyncio.Task[None] | None = None
        self._consecutive_failures: dict[int, int] = {}

    async def _retry_runtime_db(self, operation: Any, *, attempts: int = 5) -> Any:
        return await _retry_sqlite_locked(operation, attempts=attempts)

    async def _mark_resource_availability(self, raw_link: str, availability: str, *, reason: str = "", account_id: int | None = None) -> bool:
        return bool(await self._retry_runtime_db(lambda: mark_tg_resource_availability(raw_link, availability, reason=reason, account_id=account_id)))

    def _is_account_level_send_error(self, error_message: str) -> bool:
        upper = (error_message or "").upper()
        if "USER_BANNED_IN_CHANNEL" in upper:
            return True
        return "当前账号" in (error_message or "") or "该账号" in (error_message or "")

    async def _mark_resource_availability_from_record_error(self, group_link: str, error_message: str, account_id: int | None) -> str | None:
        if not group_link or not error_message or self._is_account_level_send_error(error_message):
            return None
        analysis = analyze_send_error(error_message)
        if not analysis.mark_group_unavailable:
            return None
        await self._mark_resource_availability(group_link, analysis.mark_group_unavailable, reason=analysis.friendly_message, account_id=account_id)
        return analysis.mark_group_unavailable

    def _is_asset_membership_loss_error(self, error_message: str, error_name: str = "") -> bool:
        upper_text = (error_message or "").upper()
        upper_name = (error_name or "").upper()
        if not upper_text and not upper_name:
            return False
        excluded_tokens = (
            "USER_BANNED_IN_CHANNEL",
            "CHAT_WRITE_FORBIDDEN",
            "CAN'T WRITE IN THIS CHAT",
            "SLOWMODE_WAIT",
            "SLOW_MODE_WAIT",
            "FLOOD_WAIT",
            "FLOODWAIT",
            "TIMEOUT",
            "TIMED OUT",
            "CONNECTION",
            "NETWORK",
        )
        if any(token in upper_text for token in excluded_tokens):
            return False
        membership_tokens = (
            "USER_NOT_PARTICIPANT",
            "USERNOTPARTICIPANT",
            "NOT PARTICIPANT",
            "NOT A PARTICIPANT",
            "NO LONGER A PARTICIPANT",
            "不是群成员",
            "不在该群",
            "已不在群",
            "被踢出",
            "无权访问",
        )
        if any(token in upper_text for token in membership_tokens) or any(token in upper_name for token in membership_tokens):
            return True
        private_tokens = (
            "CHANNEL_PRIVATE",
            "CHANNELPRIVATE",
            "CHANNEL SPECIFIED IS PRIVATE",
            "PRIVATE CHANNEL",
            "PRIVATE GROUP",
            "私密群",
        )
        return any(token in upper_text for token in private_tokens) or any(token in upper_name for token in private_tokens)

    def _has_asset_membership_loss_signal(self, group: dict | None, error_message: str, error_name: str = "") -> bool:
        if not group or not bool(group.get("asset_group_message_target")):
            return False
        return self._is_asset_membership_loss_error(error_message, error_name)

    async def _mark_asset_group_membership_left_from_error(self, group: dict, account_id: int | None, error_message: str, error_name: str = "") -> bool:
        if not account_id or not self._has_asset_membership_loss_signal(group, error_message, error_name):
            return False
        result = await self._retry_runtime_db(
            lambda: mark_account_joined_group_left_best_effort(
                int(account_id),
                tg_chat_id=str(group.get("tg_chat_id") or ""),
                tg_resource_id=group.get("tg_resource_id"),
                group_link=str(group.get("group_link") or ""),
                display_link=str(group.get("display_link") or ""),
                reason=error_message,
            )
        )
        if int(result.get("updated") or 0) > 0:
            await _log_event(
                "warning",
                "asset_group_message_membership_marked_left",
                f"账号 {account_id} 无法访问群资产 {group.get('group_name') or group.get('group_link') or ''}，已标记该账号群资产为 left",
                {
                    "task_id": self.task_id,
                    "account_id": account_id,
                    "group_link": group.get("group_link"),
                    "tg_chat_id": group.get("tg_chat_id"),
                    "tg_resource_id": group.get("tg_resource_id"),
                    "error": (error_message or "")[:500],
                    "updated": int(result.get("updated") or 0),
                },
            )
            return True
        return False

    async def start(self) -> bool:
        task = await _load_task(self.task_id)
        if not task:
            self.status = "error"
            return False
        groups = self._parse_groups(task)
        account_ids = self._parse_account_ids(task)
        if not groups or not account_ids:
            self.status = "stopped"
            await _set_task_status_row(self.task_id, "stopped")
            await _log_event("error", "group_message_task_missing_resources", f"群发任务 {task.get('name') or self.task_id} 缺少目标群或账号", {"task_id": self.task_id, "group_count": len(groups), "account_count": len(account_ids)})
            return False
        await _sync_runtime_bindings(self.task_id, [TaskGroupBinding(group_link=group["group_link"], group_name=group["group_name"], account_ids=[int(group.get("assigned_account_id") or group.get("account_ids", [account_ids[0]])[0] if group.get("account_ids") else account_ids[0])]) for group in groups])
        self.status = "running"
        await _set_task_status_row(self.task_id, "running", started=True)
        self._task = asyncio.create_task(self._run())
        await _log_event("info", "group_message_task_started", f"群发任务 {task.get('name') or self.task_id} 已启动", {"task_id": self.task_id, "group_count": len(groups), "account_count": len(account_ids)})
        return True

    async def stop(self, *, final_status: str = "stopped") -> None:
        self.status = final_status
        if self._task:
            self._task.cancel()
            with suppress(asyncio.CancelledError):
                await self._task
            self._task = None
        await _set_task_status_row(self.task_id, final_status)
        await _update_task_bindings_status(self.task_id, "assigned" if final_status == "paused" else final_status, in_group=False)
        await _log_event("warning" if final_status != "stopped" else "info", "group_message_task_stopped", f"群发任务 {self.task_id} 已切换为 {final_status}", {"task_id": self.task_id, "status": final_status})

    async def _run(self) -> None:
        try:
            task = await _load_task(self.task_id)
            config = await fetch_group_message_config(self.task_id)
            if not task:
                return
            await self._wait_for_schedule(config)
            round_index = 0
            max_rounds = int(config.get("end_rounds") or 1) if config.get("end_condition") == "rounds" else 1
            if config.get("schedule_mode") == "recurring" and config.get("end_condition") == "never":
                max_rounds = 10**9
            while self.status == "running" and round_index < max_rounds:
                if not self._within_end_time(config):
                    break
                if config.get("schedule_mode") == "recurring" and not self._within_active_window(config):
                    await asyncio.sleep(30)
                    continue
                await self._execute_round(task, config, round_index)
                round_index += 1
                if config.get("schedule_mode") != "recurring":
                    break
                await asyncio.sleep(max(60, int(config.get("recurring_minutes") or 60) * 60))
            if self.status == "running":
                self.status = "stopped"
                await _set_task_status_row(self.task_id, "stopped")
                await _update_task_bindings_status(self.task_id, "stopped", in_group=False)
                await _log_event("info", "group_message_task_finished", f"群发任务 {task.get('name') or self.task_id} 执行完成", {"task_id": self.task_id})
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self.status = "exception"
            await _set_task_status_row(self.task_id, "stopped")
            await _log_event("error", "group_message_task_runtime_error", f"群发任务 {self.task_id} 运行异常：{exc}", {"task_id": self.task_id, "error": str(exc), "traceback": traceback.format_exc()})
        finally:
            self.manager._workers.pop(self.task_id, None)

    async def _wait_for_schedule(self, config: dict) -> None:
        if config.get("schedule_mode") not in {"scheduled", "recurring"}:
            return
        target = str(config.get("scheduled_at") or "").strip()
        if not target:
            return
        try:
            scheduled_at = datetime.fromisoformat(target)
        except ValueError:
            return
        delay = (scheduled_at - datetime.now()).total_seconds()
        if delay <= 0:
            return
        await _log_event("info", "group_message_task_scheduled_wait", f"群发任务 {self.task_id} 等待定时发送", {"task_id": self.task_id, "scheduled_at": target, "delay_seconds": int(delay)})
        await asyncio.sleep(delay)

    def _within_end_time(self, config: dict) -> bool:
        if config.get("schedule_mode") != "recurring" or config.get("end_condition") != "until":
            return True
        end_until = str(config.get("end_until") or "").strip()
        if not end_until:
            return True
        try:
            return datetime.now() <= datetime.fromisoformat(end_until)
        except ValueError:
            return True

    def _within_active_window(self, config: dict) -> bool:
        start = str(config.get("active_window_start") or "00:00")[:5]
        end = str(config.get("active_window_end") or "23:59")[:5]
        now = datetime.now().strftime("%H:%M")
        if start <= end:
            return start <= now <= end
        return now >= start or now <= end

    async def _execute_round(self, task: dict, config: dict, round_index: int) -> None:
        groups = self._parse_groups(task)
        account_ids = self._parse_account_ids(task)
        messages_per_group = max(1, min(5, int(config.get("messages_per_group") or 1)))
        jobs = deque(
            GroupMessageJob(group_index=group_index, group=group, message_index=message_index, attempted_accounts=set())
            for group_index, group in enumerate(groups)
            for message_index in range(messages_per_group)
        )
        if not jobs:
            return
        worker_account_ids = account_ids
        max_concurrent_accounts = max(1, min(int(config.get("max_concurrent_accounts") or 3), len(account_ids)))
        account_semaphore = asyncio.Semaphore(max_concurrent_accounts)
        queue_lock = asyncio.Lock()
        group_locks: dict[str, asyncio.Lock] = {}
        account_cooldowns: dict[int, float] = {}
        account_group_blocks: set[tuple[int, str]] = set()
        terminal_groups: set[str] = set()

        async def get_next_job(account_id: int) -> GroupMessageJob | None:
            async with queue_lock:
                now = datetime.now(timezone.utc).timestamp()
                if account_cooldowns.get(account_id, 0.0) > now:
                    return None
                for _ in range(len(jobs)):
                    job = jobs.popleft()
                    group_link = str(job.group.get("group_link") or "")
                    if group_link in terminal_groups:
                        continue
                    if account_id in job.attempted_accounts or (account_id, group_link) in account_group_blocks:
                        jobs.append(job)
                        continue
                    candidates = self._candidate_accounts(job.group, account_ids, config, job.group_index, job.message_index)
                    candidates = [item for item in candidates if item not in job.attempted_accounts and (item, group_link) not in account_group_blocks]
                    if not candidates:
                        await self._insert_record(task, job.group, None, "", round_index, job.message_index, "skipped", "所有可用账号均无法处理该群消息")
                        continue
                    if account_id not in candidates:
                        jobs.append(job)
                        continue
                    job.attempted_accounts.add(account_id)
                    return job
                return None

        async def requeue_job(job: GroupMessageJob) -> None:
            async with queue_lock:
                group_link = str(job.group.get("group_link") or "")
                candidates = self._candidate_accounts(job.group, account_ids, config, job.group_index, job.message_index)
                remaining = [item for item in candidates if item not in job.attempted_accounts and (item, group_link) not in account_group_blocks]
                if remaining and group_link not in terminal_groups:
                    jobs.append(job)
                    return
                await self._insert_record(task, job.group, None, "", round_index, job.message_index, "failed", "所有候选账号均已尝试，消息未发送成功")

        async def account_worker(account_id: int) -> None:
            while self.status == "running":
                async with account_semaphore:
                    job = await get_next_job(account_id)
                    if job is not None:
                        await process_job(account_id, job)
                        continue
                if job is None:
                    async with queue_lock:
                        has_jobs = bool(jobs)
                        next_ready_at = min((cooldown for cooldown in account_cooldowns.values() if cooldown > datetime.now(timezone.utc).timestamp()), default=0.0)
                    if not has_jobs:
                        return
                    sleep_seconds = 1.0
                    if next_ready_at:
                        sleep_seconds = max(1.0, min(30.0, next_ready_at - datetime.now(timezone.utc).timestamp()))
                    await asyncio.sleep(sleep_seconds)
                    continue

        async def process_job(account_id: int, job: GroupMessageJob) -> None:
            group_link = str(job.group.get("group_link") or "")
            group_lock = group_locks.setdefault(group_link, asyncio.Lock())
            async with group_lock:
                if self.status != "running":
                    return
                if int(config.get("dedupe_per_group") or 0) and await self._has_sent_group(group_link):
                    terminal_groups.add(group_link)
                    await self._insert_record(task, job.group, account_id, "", round_index, job.message_index, "skipped", "同任务内该群已发送，按去重策略跳过")
                    return
                try:
                    text = await self._render_message(task, config, job.group, account_id, job.group_index, job.message_index)
                except Exception as exc:
                    await self._insert_record(task, job.group, account_id, "", round_index, job.message_index, "failed", f"AI 生成失败：{str(exc).strip() or type(exc).__name__}")
                    await _log_event("error", "group_message_ai_generate_failed", f"群发任务 {task.get('name') or self.task_id} AI 生成失败：{exc}", {"task_id": self.task_id, "account_id": account_id, "group_link": group_link, "error": str(exc)})
                    return
                if not text:
                    await self._insert_record(task, job.group, account_id, "", round_index, job.message_index, "failed", "AI 未生成可发送内容" if str(config.get("template_mode") or "") == "ai" else "消息内容为空")
                    return
                record_id = await self._insert_record(task, job.group, account_id, text, round_index, job.message_index, "pending", "")
                await self._send_record(task, config, record_id, job.group, account_id, text)
                record = await self._fetch_record(record_id)
                status = str(record.get("status") or "")
                error_message = str(record.get("error_message") or "")
                action = self._classify_job_result(status, error_message, config, account_id)
                if action == "terminal_group":
                    terminal_groups.add(group_link)
                elif action == "block_account_group":
                    account_group_blocks.add((account_id, group_link))
                    await requeue_job(job)
                elif action == "cooldown_account":
                    delay_seconds = self._record_retry_delay_seconds(record, config)
                    account_cooldowns[account_id] = datetime.now(timezone.utc).timestamp() + delay_seconds
                    await requeue_job(job)
                elif action == "retry_other_account":
                    await requeue_job(job)
                if job.message_index + 1 < messages_per_group:
                    await asyncio.sleep(max(10, int(config.get("intra_group_interval") or 60)))

        workers = [asyncio.create_task(account_worker(account_id)) for account_id in worker_account_ids]
        try:
            await asyncio.gather(*workers)
        finally:
            for worker in workers:
                if not worker.done():
                    worker.cancel()
            for worker in workers:
                with suppress(asyncio.CancelledError):
                    await worker

    async def _has_sent_group(self, group_link: str) -> bool:
        async with aiosqlite.connect(DB_PATH) as db:
            cursor = await db.execute("SELECT 1 FROM group_message_send_records WHERE task_id = ? AND group_link = ? AND status = 'sent' LIMIT 1", (self.task_id, group_link))
            row = await cursor.fetchone()
            await cursor.close()
        return bool(row)

    async def _fetch_record(self, record_id: int) -> dict:
        async def op() -> dict:
            async with _runtime_db() as db:
                db.row_factory = aiosqlite.Row
                cursor = await db.execute(
                    "SELECT id, status, error_message, scheduled_at FROM group_message_send_records WHERE id = ?",
                    (record_id,),
                )
                row = await cursor.fetchone()
                await cursor.close()
            return dict(row) if row else {"id": record_id, "status": "failed", "error_message": "发送记录不存在", "scheduled_at": ""}

        return await self._retry_runtime_db(op)

    def _classify_job_result(self, status: str, error_message: str, config: dict, account_id: int) -> str:
        if status == "sent":
            return "done"
        normalized = (error_message or "").lower()
        if status == "pending":
            return "cooldown_account"
        if "仅跳过当前账号" in error_message or "当前账号" in error_message or "该账号" in error_message:
            return "block_account_group"
        if any(token in error_message for token in ("账号已被", "账号被冻结", "账号被 Telegram 限制", "账号触发 Telegram", "代理异常", "登录异常")):
            return "cooldown_account"
        if "加群申请" in error_message or "等待管理员审批" in error_message:
            return "retry_other_account"
        analysis = analyze_send_error(error_message)
        if analysis.mark_group_unavailable:
            return "terminal_group"
        if analysis.category in {CATEGORY_FLOODWAIT, CATEGORY_NETWORK}:
            return "cooldown_account"
        if analysis.category in {CATEGORY_ACCOUNT_FROZEN, CATEGORY_ACCOUNT_RESTRICTED}:
            return "cooldown_account"
        if self._consecutive_failures.get(account_id, 0) >= int(config.get("consecutive_fail_threshold") or 3):
            return "cooldown_account"
        if status == "failed" and (analysis.is_retryable or "账号" in error_message or "client" in normalized or "proxy" in normalized or "代理" in error_message):
            return "retry_other_account"
        if status == "skipped" and analysis.category == CATEGORY_PENDING_APPROVAL:
            return "retry_other_account"
        return "done" if status in {"skipped", "failed"} else "retry_other_account"

    def _record_retry_delay_seconds(self, record: dict, config: dict) -> int:
        error_message = str(record.get("error_message") or "")
        delay = self._parse_floodwait_seconds(error_message) or int(config.get("retry_interval") or 60)
        scheduled_at = str(record.get("scheduled_at") or "").strip()
        if scheduled_at:
            with suppress(ValueError):
                target = datetime.fromisoformat(scheduled_at.replace("Z", "+00:00"))
                if target.tzinfo is None:
                    target = target.replace(tzinfo=timezone.utc)
                delay = max(delay, int((target - datetime.now(timezone.utc)).total_seconds()))
        return max(10, min(delay, 3600))

    async def _insert_record(self, task: dict, group: dict, account_id: int | None, text: str, round_index: int, message_index: int, status: str, error_message: str) -> int:
        async def op() -> int:
            async with _runtime_db() as db:
                cursor = await db.execute(
                    """
                    INSERT INTO group_message_send_records(task_id, account_id, group_link, group_name, message_text, status, error_message, round_index, message_index, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                    """,
                    (self.task_id, account_id, group["group_link"], group["group_name"], text[:4000], status, error_message[:500], round_index, message_index),
                )
                record_id = int(cursor.lastrowid)
                await cursor.close()
                await db.commit()
            return record_id

        return int(await self._retry_runtime_db(op))

    async def _send_record(self, task: dict, config: dict, record_id: int, group: dict, account_id: int, text: str) -> None:
        await self._update_record(record_id, "sending", "")
        ready = await _ensure_account_runtime_ready(account_id, task_id=self.task_id, action="group_msg_active")
        if not ready.get("ok"):
            await self._handle_send_failure(config, record_id, account_id, str(ready.get("message") or "账号不可用"))
            return
        client = TELEGRAM_CLIENTS.get(account_id)
        if client is None:
            result = await connect_account(account_id)
            if not result.get("ok"):
                await self._handle_send_failure(config, record_id, account_id, str(result.get("message") or "账号连接失败"))
                return
            client = TELEGRAM_CLIENTS.get(account_id)
        if client is None:
            await self._handle_send_failure(config, record_id, account_id, "客户端不可用")
            return
        entity = await self._resolve_entity(client, account_id, group, config)
        if entity is None:
            return
        risk = await _check_group_message_risk(account_id, group["group_link"])
        if not risk.get("allow"):
            await self._handle_send_failure(config, record_id, account_id, str(risk.get("reason") or "风控阻止"), cooldown_seconds=int(risk.get("cooldown_seconds") or 0))
            return
        try:
            sent_message = await asyncio.wait_for(client.send_message(entity, text), timeout=30.0)
            await _record_action(account_id, "gmsg", group["group_link"])
            self._consecutive_failures[account_id] = 0
            await self._update_record(record_id, "sent", "", tg_message_id=str(getattr(sent_message, "id", "")), sent=True)
            await _update_binding(self.task_id, group["group_link"], account_id, status="sent", in_group=True)
            if int(config.get("enable_dm_reply") or 0):
                await self.manager.pm_listener.register_account(account_id)
            await _log_event(
                "info",
                "group_message_send_success",
                f"群发任务 {task.get('name') or self.task_id} 发送成功：{group['group_name']}，内容：{text[:120]}",
                {"task_id": self.task_id, "record_id": record_id, "account_id": account_id, "group_link": group["group_link"], "message_text": text[:1000]},
            )
        except Exception as exc:
            await self._handle_send_failure(config, record_id, account_id, str(exc).strip() or type(exc).__name__, group=group)

    async def _resolve_entity(self, client: Any, account_id: int, group: dict, config: dict) -> Any | None:
        target = TaskWorker._resolve_group_target(group["group_link"])
        strategy = str(config.get("not_in_group_strategy") or "auto_join")
        try:
            if strategy == "auto_join":
                async with aiosqlite.connect(DB_PATH) as db:
                    db.row_factory = aiosqlite.Row
                    risk = await _check_account_risk(db, account_id, "group_join")
                if not risk.get("allow"):
                    raise RuntimeError(str(risk.get("reason") or "加群风控阻止"))
                permission = await inspect_group_send_permission(client, target)
                if permission.get("known") and permission.get("can_send_messages") is False:
                    reason = str(permission.get("reason") or "该群当前不可发言")
                    perm_status = permission.get("send_permission_status")
                    perm_scope = str(permission.get("send_permission_scope") or "").strip()
                    status = "muted" if perm_status == "muted" else "read_only"
                    await self._update_latest_record_for_group(group["group_link"], account_id, "skipped", f"群不可发言：{reason}（已自动跳过该群后续发送）")
                    await _update_binding(self.task_id, group["group_link"], account_id, status=status, in_group=False, reason=reason)
                    availability = None
                    if perm_status == "channel":
                        availability = "read_only"
                    elif perm_status == "muted" and perm_scope != "account":
                        availability = "muted"
                    if availability:
                        await self._mark_resource_availability(group["group_link"], availability, reason=reason, account_id=account_id)
                    await _log_event(
                        "warning",
                        "group_message_send_permission_blocked",
                        f"⏭️ 账号 {account_id} 加群前检测到 {group['group_name']} 不可发言：{reason}" + ("（群已自动标记为不可用）" if availability else "（仅跳过当前账号/任务记录）"),
                        {"task_id": self.task_id, "account_id": account_id, "group_link": group["group_link"], "permission": permission, "marked_availability": availability},
                    )
                    return None
                entity = await TaskWorker(self.task_id, self.manager)._join_group(client, target)
                await _record_action(account_id, "join")
                await _update_binding(self.task_id, group["group_link"], account_id, status="in_group", in_group=True)
                verification = await handle_group_verification(
                    GroupVerificationRequest(
                        task_id=self.task_id,
                        account_id=account_id,
                        group_link=group["group_link"],
                        entity=entity,
                        client=client,
                        source="group_message",
                    )
                )
                if not verification.can_continue:
                    reason = verification.reason or "群验证需要人工处理"
                    await self._update_latest_record_for_group(group["group_link"], account_id, "skipped", reason)
                    await _update_binding(self.task_id, group["group_link"], account_id, status="paused" if verification.needs_manual else "exception", in_group=True, reason=reason)
                    await _log_event(
                        "warning" if verification.needs_manual else "error",
                        "group_message_verification_blocked",
                        f"群发任务 {self.task_id} 在 {group['group_name']} 验证未完成：{reason}",
                        {"task_id": self.task_id, "account_id": account_id, "group_link": group["group_link"], "verification_status": verification.status, "conversation_id": verification.conversation_id},
                    )
                    return None
                return entity
            entity = await client.get_entity(target)
            await _update_binding(self.task_id, group["group_link"], account_id, status="in_group", in_group=True)
            return entity
        except PendingApprovalError as exc:
            # 加群申请已提交，等待审批通过 → 标为 skipped 而非 failed
            friendly = "加群申请已提交，等待管理员审批通过后将自动重试"
            await self._update_latest_record_for_group(group["group_link"], account_id, "skipped", friendly)
            await _update_binding(self.task_id, group["group_link"], account_id, status="pending_approval", in_group=False, reason=friendly)
            await _log_event(
                "info",
                "group_message_join_pending_approval",
                f"⏳ 账号 {account_id} 加入群 {group['group_name']} 需要管理员审批，申请已提交（不计为失败）",
                {"task_id": self.task_id, "account_id": account_id, "group_link": group["group_link"]},
            )
            return None
        except Exception as exc:
            reason_raw = str(exc).strip() or type(exc).__name__
            analysis = analyze_send_error(reason_raw, type(exc).__name__)
            friendly = analysis.friendly_message
            # 群级问题：标记到资源库，避免下次再选
            membership_loss_signal = self._has_asset_membership_loss_signal(group, reason_raw, type(exc).__name__)
            membership_marked_left = await self._mark_asset_group_membership_left_from_error(group, account_id, reason_raw, type(exc).__name__)
            if analysis.mark_group_unavailable and not membership_loss_signal:
                await self._mark_resource_availability(
                    group["group_link"], analysis.mark_group_unavailable,
                    reason=friendly, account_id=account_id,
                )
            # 账号冻结：反馈到账号库
            if analysis.mark_account_frozen:
                await _mark_account_frozen_from_error(account_id, reason_raw, source="group_message_resolve")
            record_status = analysis.record_status if strategy == "auto_join" else ("skipped" if strategy == "skip" else "failed")
            await self._update_latest_record_for_group(group["group_link"], account_id, record_status, friendly)
            binding_status = "muted" if analysis.category == CATEGORY_GROUP_FORBIDDEN else ("not_found" if analysis.category in (CATEGORY_GROUP_NOT_FOUND, CATEGORY_GROUP_INVALID_LINK) else "exception")
            await _update_binding(self.task_id, group["group_link"], account_id, status=binding_status, in_group=False, reason=friendly)
            log_level = "warning" if record_status == "skipped" else "error"
            await _log_event(
                log_level,
                "group_message_resolve_group_failed",
                f"❌ 账号 {account_id} 准备群 {group['group_name']} 失败：{friendly}（原始：{reason_raw[:120]}）",
                {
                    "task_id": self.task_id,
                    "account_id": account_id,
                    "group_link": group["group_link"],
                    "strategy": strategy,
                    "error_category": analysis.category,
                    "raw_error": reason_raw[:500],
                    "marked_group_unavailable": None if membership_loss_signal else analysis.mark_group_unavailable,
                    "asset_membership_loss_signal": membership_loss_signal,
                    "marked_asset_membership_left": membership_marked_left,
                    "marked_account_frozen": analysis.mark_account_frozen,
                },
            )
            return None

    async def _handle_send_failure(self, config: dict, record_id: int, account_id: int, error_text: str, *, group: dict | None = None, cooldown_seconds: int = 0) -> None:
        self._consecutive_failures[account_id] = self._consecutive_failures.get(account_id, 0) + 1
        analysis = analyze_send_error(error_text)

        # ─── FloodWait：保留原速率限制策略 ───
        if analysis.category == CATEGORY_FLOODWAIT:
            strategy = str(config.get("floodwait_strategy") or "respect")
            if strategy == "pause_task":
                await self._update_record(record_id, "failed", analysis.friendly_message)
                await self.stop(final_status="paused")
                return
            if strategy == "skip":
                await self._update_record(record_id, "skipped", analysis.friendly_message)
                return
            await self._release_record(record_id, error_text, cooldown_seconds or self._parse_floodwait_seconds(error_text) or int(config.get("retry_interval") or 60))
            return

        # ─── 群级错误：标记群为不可用，避免重试 ───
        if analysis.category == CATEGORY_GROUP_FORBIDDEN and "USER_BANNED_IN_CHANNEL" in (error_text or "").upper():
            await self._update_record(record_id, "failed", analysis.friendly_message)
            if group:
                await _update_binding(self.task_id, group["group_link"], account_id, status="muted", in_group=False, reason=analysis.friendly_message[:500])
                await _log_event(
                    "warning",
                    "group_message_send_account_group_blocked",
                    f"⏭️ 账号 {account_id} 在 {group['group_name']} 被限制，已跳过当前账号与群组合：{analysis.friendly_message}",
                    {
                        "task_id": self.task_id,
                        "account_id": account_id,
                        "group_link": group["group_link"],
                        "error_category": analysis.category,
                        "raw_error": (error_text or "")[:500],
                        "marked_availability": None,
                    },
                )
            return

        membership_loss_signal = self._has_asset_membership_loss_signal(group, error_text)
        if group:
            await self._mark_asset_group_membership_left_from_error(group, account_id, error_text)

        if analysis.mark_group_unavailable and group and not membership_loss_signal:
            await self._mark_resource_availability(
                group["group_link"], analysis.mark_group_unavailable,
                reason=analysis.friendly_message, account_id=account_id,
            )
            await _update_binding(
                self.task_id, group["group_link"], account_id,
                status=("muted" if analysis.category == CATEGORY_GROUP_FORBIDDEN else
                       "paid_only" if analysis.category == CATEGORY_GROUP_PAID else
                       "not_found" if analysis.category in (CATEGORY_GROUP_NOT_FOUND, CATEGORY_GROUP_INVALID_LINK) else "exception"),
                in_group=True if analysis.category == CATEGORY_GROUP_FORBIDDEN else False,
                reason=analysis.friendly_message[:500],
            )
            await self._update_record(record_id, analysis.record_status, analysis.friendly_message)
            await _log_event(
                "warning",
                f"group_message_send_{analysis.category}",
                f"⏭️ 账号 {account_id} 在 {group['group_name']} 发送失败并跳过：{analysis.friendly_message}",
                {
                    "task_id": self.task_id,
                    "account_id": account_id,
                    "group_link": group["group_link"],
                    "error_category": analysis.category,
                    "raw_error": (error_text or "")[:500],
                    "marked_availability": analysis.mark_group_unavailable,
                },
            )
            return

        # ─── 账号冻结：反馈账号库并停止派单 ───
        if analysis.mark_account_frozen:
            await _mark_account_frozen_from_error(account_id, error_text, source="group_message_send")
            await self._update_record(record_id, "failed", analysis.friendly_message)
            if group:
                await _update_binding(self.task_id, group["group_link"], account_id, status="exception", in_group=False, reason=analysis.friendly_message[:500])
            return

        # ─── 其他失败：保留原逻辑 ───
        if self._consecutive_failures[account_id] >= int(config.get("consecutive_fail_threshold") or 3):
            await _log_event("warning", "group_message_account_consecutive_failures", f"账号 {account_id} 连续失败达到阈值", {"task_id": self.task_id, "account_id": account_id, "threshold": int(config.get("consecutive_fail_threshold") or 3)})
        await self._update_record(record_id, "failed", analysis.friendly_message)
        if group:
            await _update_binding(self.task_id, group["group_link"], account_id, status="exception", in_group=False, reason=analysis.friendly_message[:500])

    async def _update_record(self, record_id: int, status: str, error_message: str, *, tg_message_id: str = "", sent: bool = False) -> None:
        async def op() -> None:
            async with _runtime_db() as db:
                await db.execute(
                    """
                    UPDATE group_message_send_records
                    SET status = ?, error_message = ?, tg_message_id = CASE WHEN ? != '' THEN ? ELSE tg_message_id END,
                        sent_at = CASE WHEN ? THEN CURRENT_TIMESTAMP ELSE sent_at END,
                        attempt_count = CASE WHEN ? = 'sending' THEN attempt_count + 1 ELSE attempt_count END,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE id = ?
                    """,
                    (status, error_message[:500], tg_message_id, tg_message_id, 1 if sent else 0, status, record_id),
                )
                await db.commit()

        await self._retry_runtime_db(op)

    async def _release_record(self, record_id: int, error_message: str, delay_seconds: int) -> None:
        async def op() -> None:
            async with _runtime_db() as db:
                await db.execute(
                    """
                    UPDATE group_message_send_records
                    SET status = 'pending', error_message = ?, scheduled_at = datetime('now', ?), updated_at = CURRENT_TIMESTAMP
                    WHERE id = ?
                    """,
                    (error_message[:500], f"+{max(10, delay_seconds)} seconds", record_id),
                )
                await db.commit()

        await self._retry_runtime_db(op)

    async def _update_latest_record_for_group(self, group_link: str, account_id: int, status: str, error_message: str) -> None:
        async def op() -> None:
            async with _runtime_db() as db:
                await db.execute(
                    """
                    UPDATE group_message_send_records
                    SET status = ?, error_message = ?, updated_at = CURRENT_TIMESTAMP
                    WHERE id = (
                        SELECT id FROM group_message_send_records
                        WHERE task_id = ? AND group_link = ? AND account_id = ?
                        ORDER BY id DESC LIMIT 1
                    )
                    """,
                    (status, error_message[:500], self.task_id, group_link, account_id),
                )
                await db.commit()

        await self._retry_runtime_db(op)

    def _parse_groups(self, task: dict) -> list[dict]:
        groups: list[dict] = []
        for item in task.get("task_groups") or []:
            if not isinstance(item, dict):
                continue
            group_link = str(item.get("group_link") or "").strip()
            if not group_link:
                continue
            account_ids: list[int] = []
            for account_id in item.get("account_ids") or []:
                with suppress(TypeError, ValueError):
                    account_ids.append(int(account_id))
            assigned_account_id = None
            with suppress(TypeError, ValueError):
                assigned_account_id = int(item.get("assigned_account_id") or 0) or None
            groups.append({"group_link": group_link, "group_name": str(item.get("group_name") or "").strip() or TaskWorker._infer_group_name(group_link), "member_count": int(item.get("member_count") or 0), "account_ids": account_ids, "assigned_account_id": assigned_account_id})
        return groups

    def _parse_account_ids(self, task: dict) -> list[int]:
        ids: list[int] = []
        for account_id in task.get("account_ids") or []:
            with suppress(TypeError, ValueError):
                value = int(account_id)
                if value > 0 and value not in ids:
                    ids.append(value)
        for group in task.get("task_groups") or []:
            if not isinstance(group, dict):
                continue
            for account_id in group.get("account_ids") or []:
                with suppress(TypeError, ValueError):
                    value = int(account_id)
                    if value > 0 and value not in ids:
                        ids.append(value)
            with suppress(TypeError, ValueError):
                assigned = int(group.get("assigned_account_id") or 0)
                if assigned > 0 and assigned not in ids:
                    ids.append(assigned)
        return ids

    def _select_account(self, group: dict, account_ids: list[int], config: dict, group_index: int, message_index: int) -> int | None:
        candidates = self._candidate_accounts(group, account_ids, config, group_index, message_index)
        return candidates[0] if candidates else None

    def _candidate_accounts(self, group: dict, account_ids: list[int], config: dict, group_index: int, message_index: int) -> list[int]:
        strategy = str(config.get("assign_strategy") or "even")
        if strategy == "manual" and group.get("assigned_account_id"):
            return [int(group["assigned_account_id"])]
        candidates = [int(item) for item in (group.get("account_ids") or []) if int(item) > 0] or account_ids
        if not candidates:
            return []
        if strategy == "random":
            shuffled = candidates[:]
            random.shuffle(shuffled)
            return shuffled
        offset = (group_index + message_index) % len(candidates)
        return candidates[offset:] + candidates[:offset]

    async def _render_message(self, task: dict, config: dict, group: dict, account_id: int, group_index: int, message_index: int) -> str:
        if str(config.get("template_mode") or "rotation") == "ai":
            from app.ai_preview import generate_group_message_text
            from app.ai_preview import analyze_group_profile
            from app.db import fetch_group_profile
            from app.db import save_group_profile

            account_name = str(account_id)
            async with aiosqlite.connect(DB_PATH) as db:
                cursor = await db.execute("SELECT phone, display_name FROM accounts WHERE id = ?", (account_id,))
                row = await cursor.fetchone()
                await cursor.close()
            if row:
                account_name = str(row[0] or row[1] or account_id)
            
            # 获取群画像（如果启用了群画像识别）
            group_profile = None
            group_link = str(group.get("group_link") or "")
            enable_group_profile = bool(config.get("enable_group_profile"))
            
            if group_link and enable_group_profile:
                # 先尝试从数据库读取
                group_profile = await fetch_group_profile(group_link)
                
                # 如果没有画像，则分析并保存
                if not group_profile:
                    try:
                        client = TELEGRAM_CLIENTS.get(account_id)
                        if client:
                            entity = await client.get_entity(group_link)
                            group_name = str(group.get("group_name") or "")
                            
                            # Any non-empty text is useful profile context. Keep the
                            # same 30-message/500-character boundary as the preview.
                            messages = []
                            async for message in client.iter_messages(entity, limit=30):
                                text = str(message.text or "").strip()
                                if text:
                                    messages.append(text[:500])
                            
                            if messages:
                                group_profile = await analyze_group_profile(messages, group_name)
                                # 保存到数据库
                                if group_profile and group_profile.get("style"):
                                    await save_group_profile(group_link, group_profile)
                    except Exception:
                        # 分析失败不影响消息生成，继续使用空画像
                        pass
            
            return await generate_group_message_text(
                prompt=str(config.get("ai_prompt") or "").strip(),
                task_name=str(task.get("name") or ""),
                group_name=str(group.get("group_name") or ""),
                group_link=group_link,
                account_name=account_name,
                group_profile=group_profile,
            )
        else:
            templates = config.get("templates") or []
            if not templates:
                return ""
            template = str(templates[(group_index + message_index) % len(templates)] or "").strip()
        replacements = {
            "{group_name}": group.get("group_name") or "",
            "{account_name}": str(account_id),
            "{date}": datetime.now().strftime("%Y-%m-%d"),
            "{time}": datetime.now().strftime("%H:%M"),
            "{task_name}": str(task.get("name") or ""),
        }
        for key, value in replacements.items():
            template = template.replace(key, value)
        return template.strip()

    def _parse_floodwait_seconds(self, error_text: str) -> int:
        match = re.search(r"(?:FLOOD_WAIT|FLOODWAIT)[_\s]*(\d+)", error_text.upper())
        if not match:
            return 0
        with suppress(ValueError):
            return int(match.group(1))
        return 0


class ActiveUserCollectWorker:
    """Worker for collecting active users from groups without keyword filtering."""
    
    def __init__(self, task_id: int, manager: "TaskRuntimeManager") -> None:
        self.task_id = task_id
        self.manager = manager
        self.status = "init"
        self._task: asyncio.Task[None] | None = None
        self._activity_window: dict[tuple[str, str], dict] = {}  # (group_link, user_id) -> {count, last_seen, samples}
    
    async def start(self) -> bool:
        task = await _load_task(self.task_id)
        if not task:
            self.status = "error"
            return False
        
        config = await fetch_active_user_collect_config(self.task_id)
        if not config:
            self.status = "error"
            await _log_event("error", "active_user_collect_missing_config", f"联系人采集任务 {self.task_id} 缺少配置", {"task_id": self.task_id})
            return False
        
        groups = self._parse_groups(task)
        account_ids = self._parse_account_ids(task)
        
        if not groups or not account_ids:
            self.status = "stopped"
            await _set_task_status_row(self.task_id, "stopped")
            await _log_event("error", "active_user_collect_missing_resources", f"联系人采集任务 {task.get('name') or self.task_id} 缺少目标群或账号", {"task_id": self.task_id})
            return False
        
        await _sync_runtime_bindings(self.task_id, [TaskGroupBinding(group_link=g["group_link"], group_name=g["group_name"], account_ids=g.get("account_ids") or account_ids[:1]) for g in groups])
        self.status = "running"
        await _set_task_status_row(self.task_id, "running", started=True)
        self._task = asyncio.create_task(self._run())
        await _log_event("info", "active_user_collect_started", f"联系人采集任务 {task.get('name') or self.task_id} 已启动", {"task_id": self.task_id, "group_count": len(groups), "account_count": len(account_ids)})
        return True
    
    async def stop(self, *, final_status: str = "stopped") -> None:
        self.status = final_status
        if self._task:
            self._task.cancel()
            with suppress(asyncio.CancelledError):
                await self._task
            self._task = None
        await _set_task_status_row(self.task_id, final_status)
        await _update_task_bindings_status(self.task_id, "assigned" if final_status == "paused" else final_status, in_group=False)
        await _log_event("info", "active_user_collect_stopped", f"联系人采集任务 {self.task_id} 已停止", {"task_id": self.task_id, "status": final_status})
    
    def _parse_groups(self, task: dict) -> list[dict]:
        groups = []
        raw_groups = task.get("task_groups") or []
        if isinstance(raw_groups, str):
            try:
                raw_groups = json.loads(raw_groups or "[]")
            except json.JSONDecodeError:
                raw_groups = []
        for g in raw_groups:
            if g.get("group_link"):
                groups.append(g)
        return groups
    
    def _parse_account_ids(self, task: dict) -> list[int]:
        raw_account_ids = task.get("account_ids") or []
        if isinstance(raw_account_ids, str):
            try:
                raw_account_ids = json.loads(raw_account_ids or "[]")
            except json.JSONDecodeError:
                raw_account_ids = []
        return [int(aid) for aid in raw_account_ids if aid]

    def _parse_language_whitelist(self, config: dict) -> set[str]:
        return {item.strip().lower() for item in str(config.get("language_whitelist", "")).split(",") if item.strip()}

    def _parse_time_minutes(self, value: object) -> int | None:
        raw = str(value or "").strip()
        if not raw:
            return None
        parts = raw.split(":")
        if len(parts) < 2:
            return None
        with suppress(ValueError):
            hour = int(parts[0])
            minute = int(parts[1])
            if 0 <= hour <= 23 and 0 <= minute <= 59:
                return hour * 60 + minute
        return None

    def _is_inside_active_window(self, config: dict) -> bool:
        start = self._parse_time_minutes(config.get("active_window_start"))
        end = self._parse_time_minutes(config.get("active_window_end"))
        if start is None and end is None:
            return True
        now = datetime.now().hour * 60 + datetime.now().minute
        if start is not None and end is not None:
            if start <= end:
                return start <= now <= end
            return now >= start or now <= end
        if start is not None:
            return now >= start
        return now <= int(end or 0)

    def _prune_activity_window(self, cutoff_time: datetime, group_link: str | None = None) -> None:
        for key in list(self._activity_window.keys()):
            if group_link is not None and key[0] != group_link:
                continue
            activity = self._activity_window[key]
            messages = [item for item in activity.get("messages", []) if item.get("time") and item["time"] >= cutoff_time]
            if messages:
                activity["messages"] = messages
                activity["samples"] = messages[: int(activity.get("sample_limit") or 3)]
            else:
                self._activity_window.pop(key, None)

    async def _count_contacts_for_task(self) -> int:
        async with aiosqlite.connect(DB_PATH) as db:
            cursor = await db.execute(
                """
                SELECT COUNT(*)
                FROM contacts
                WHERE EXISTS (
                    SELECT 1 FROM json_each(contacts.source_task_ids)
                    WHERE CAST(json_each.value AS INTEGER) = ?
                )
                """,
                (self.task_id,),
            )
            row = await cursor.fetchone()
            await cursor.close()
        return int(row[0] or 0) if row else 0

    async def _contact_has_source_task(self, telegram_user_id: str) -> bool:
        async with aiosqlite.connect(DB_PATH) as db:
            cursor = await db.execute(
                """
                SELECT 1
                FROM contacts
                WHERE telegram_user_id = ?
                  AND EXISTS (
                      SELECT 1 FROM json_each(contacts.source_task_ids)
                      WHERE CAST(json_each.value AS INTEGER) = ?
                  )
                LIMIT 1
                """,
                (telegram_user_id, self.task_id),
            )
            row = await cursor.fetchone()
            await cursor.close()
        return bool(row)

    async def _contact_in_pool(self, telegram_user_id: str, pool_tag: str) -> bool:
        async with aiosqlite.connect(DB_PATH) as db:
            if pool_tag:
                cursor = await db.execute(
                    """
                    SELECT 1
                    FROM contacts
                    WHERE telegram_user_id = ?
                      AND EXISTS (
                          SELECT 1 FROM json_each(contacts.tags)
                          WHERE json_each.value = ?
                      )
                    LIMIT 1
                    """,
                    (telegram_user_id, pool_tag),
                )
            else:
                cursor = await db.execute("SELECT 1 FROM contacts WHERE telegram_user_id = ? LIMIT 1", (telegram_user_id,))
            row = await cursor.fetchone()
            await cursor.close()
        return bool(row)

    async def _has_reached_total_limit(self, config: dict) -> bool:
        max_users_total = int(config.get("max_users_total") or 0)
        return max_users_total > 0 and await self._count_contacts_for_task() >= max_users_total
    
    async def _run(self) -> None:
        try:
            task = await _load_task(self.task_id)
            config = await fetch_active_user_collect_config(self.task_id)
            if not task or not config:
                return
            
            schedule_mode = config.get("schedule_mode", "continuous")
             
            if schedule_mode == "once":
                if not await self._has_reached_total_limit(config):
                    await self._collect_once(task, config)
                await self.stop(final_status="completed")
            elif schedule_mode == "recurring":
                while self.status == "running":
                    if await self._has_reached_total_limit(config):
                        await self.stop(final_status="completed")
                        break
                    await self._collect_once(task, config)
                    if await self._check_end_condition(config):
                        await self.stop(final_status="completed")
                        break
                    await asyncio.sleep(int(config.get("recurring_minutes", 360)) * 60)
            else:  # continuous
                while self.status == "running":
                    if await self._has_reached_total_limit(config):
                        await self.stop(final_status="completed")
                        break
                    await self._collect_once(task, config)
                    if await self._check_end_condition(config):
                        await self.stop(final_status="completed")
                        break
                    await asyncio.sleep(int(task.get("poll_interval_seconds", 60)))
        except asyncio.CancelledError:
            pass
        except Exception as exc:
            await _log_event("error", "active_user_collect_error", f"联系人采集任务 {self.task_id} 运行异常: {exc}", {"task_id": self.task_id, "error": str(exc)})
            self.status = "error"
    
    async def _collect_once(self, task: dict, config: dict) -> None:
        """Scan all groups once and collect active users."""
        if not self._is_inside_active_window(config):
            return

        groups = self._parse_groups(task)
        account_ids = self._parse_account_ids(task)
        
        collection_mode = str(config.get("collection_mode", "activity"))
        
        if collection_mode == "last_seen":
            # 按最近上线时间采集
            await self._collect_by_last_seen(task, config, groups, account_ids)
        else:
            # 按活跃度采集（原有逻辑）
            await self._collect_by_activity(task, config, groups, account_ids)
    
    async def _collect_by_activity(self, task: dict, config: dict, groups: list, account_ids: list) -> None:
        """按活跃度采集（原有逻辑）"""
        lookback_hours = int(config.get("lookback_hours", 24))
        min_messages = int(config.get("min_messages", 3))
        max_users_per_group = int(config.get("max_users_per_group_per_run", 200))
        max_users_total = int(config.get("max_users_total") or 0)
        
        cutoff_time = datetime.now(timezone.utc) - timedelta(hours=lookback_hours)
        self._prune_activity_window(cutoff_time)
        
        for group in groups:
            if self.status != "running":
                break
            if max_users_total > 0 and await self._count_contacts_for_task() >= max_users_total:
                break
            
            group_link = group["group_link"]
            account_id = group.get("account_ids", [account_ids[0]])[0] if group.get("account_ids") else account_ids[0]
            remaining_total = max(0, max_users_total - await self._count_contacts_for_task()) if max_users_total > 0 else 0
            
            try:
                await self._scan_group(task, config, group_link, account_id, cutoff_time, min_messages, max_users_per_group, remaining_total)
            except Exception as exc:
                await _log_event("warning", "active_user_collect_group_error", f"任务 {self.task_id} 扫描群 {group_link} 失败: {exc}", {"task_id": self.task_id, "group_link": group_link, "error": str(exc)})
    
    async def _collect_by_last_seen(self, task: dict, config: dict, groups: list, account_ids: list) -> None:
        """按最近上线时间采集"""
        last_seen_hours = int(config.get("last_seen_within_hours", 24))
        max_users_per_group = int(config.get("max_users_per_group_per_run", 200))
        max_users_total = int(config.get("max_users_total") or 0)
        
        cutoff_time = datetime.now(timezone.utc) - timedelta(hours=last_seen_hours)
        
        for group in groups:
            if self.status != "running":
                break
            if max_users_total > 0 and await self._count_contacts_for_task() >= max_users_total:
                break
            
            group_link = group["group_link"]
            account_id = group.get("account_ids", [account_ids[0]])[0] if group.get("account_ids") else account_ids[0]
            remaining_total = max(0, max_users_total - await self._count_contacts_for_task()) if max_users_total > 0 else 0
            
            try:
                await self._scan_group_by_last_seen(task, config, group_link, account_id, cutoff_time, max_users_per_group, remaining_total)
            except Exception as exc:
                await _log_event("warning", "active_user_collect_group_error", f"任务 {self.task_id} 扫描群 {group_link} 失败: {exc}", {"task_id": self.task_id, "group_link": group_link, "error": str(exc)})
    
    async def _scan_group(self, task: dict, config: dict, group_link: str, account_id: int, cutoff_time: datetime, min_messages: int, max_users_per_group: int, remaining_total: int = 0) -> None:
        """Scan a single group for active users."""
        result = await _ensure_account_runtime_ready(account_id, task_id=self.task_id, action="group_msg_active")
        if not result.get("ok"):
            await _update_binding(self.task_id, group_link, account_id, status="exception", in_group=False, reason=str(result.get("message") or "账号不可用"))
            return
        client = TELEGRAM_CLIENTS.get(account_id)
        if client is None:
            await _update_binding(self.task_id, group_link, account_id, status="exception", in_group=False, reason="未获取到客户端")
            return
        
        try:
            entity = await client.get_entity(group_link)
        except Exception as exc:
            await _log_event("warning", "active_user_collect_get_entity_failed", f"任务 {self.task_id} 获取群实体失败 {group_link}: {exc}", {"task_id": self.task_id, "group_link": group_link, "error": str(exc)})
            return
        
        # Skip channels
        if hasattr(entity, "broadcast") and entity.broadcast:
            return
        
        sample_limit = int(config.get("sampled_messages_per_user", 3))
        language_whitelist = self._parse_language_whitelist(config)
        self._prune_activity_window(cutoff_time, group_link)
        
        try:
            async for message in client.iter_messages(entity, limit=200):
                if self.status != "running":
                    break
                
                if message.date.replace(tzinfo=timezone.utc) < cutoff_time:
                    break
                
                sender = message.sender
                if not sender or not hasattr(sender, "id") or not _sender_language_code(sender):
                    with suppress(Exception):
                        sender = await message.get_sender()
                if not sender or not hasattr(sender, "id"):
                    continue
                message_id = str(message.id)
                if await _is_message_processed(self.task_id, account_id, group_link, message_id):
                    continue
                
                user_id = str(sender.id)
                
                # Filter bots
                if config.get("exclude_bots", 1) and getattr(sender, "bot", False):
                    continue
                
                # Filter username requirement
                if config.get("require_username", 0) and not getattr(sender, "username", ""):
                    continue
                
                # Filter premium
                if config.get("only_premium", 0) and not getattr(sender, "premium", False):
                    continue
                if config.get("exclude_premium", 0) and getattr(sender, "premium", False):
                    continue
                
                # Filter language
                if language_whitelist:
                    user_lang = _sender_language_code(sender)
                    if not user_lang or user_lang not in language_whitelist:
                        continue
                
                # Check if already a customer
                if config.get("exclude_existing_customers", 1):
                    async with aiosqlite.connect(DB_PATH) as db:
                        cursor = await db.execute("SELECT id FROM customers WHERE telegram_user_id = ?", (user_id,))
                        if await cursor.fetchone():
                            await cursor.close()
                            continue
                        await cursor.close()
                
                # Track activity
                key = (group_link, user_id)
                activity = self._activity_window.setdefault(key, {"messages": [], "samples": [], "user_obj": sender, "sample_limit": sample_limit})
                activity["user_obj"] = sender
                activity["sample_limit"] = sample_limit
                text = await _message_text(message)
                activity["messages"].append({"text": text, "msg_id": message_id, "time": message.date.replace(tzinfo=timezone.utc)})
                activity["messages"] = [item for item in activity["messages"] if item.get("time") and item["time"] >= cutoff_time]
                activity["samples"] = activity["messages"][:sample_limit]
                await _mark_message_processed(self.task_id, account_id, group_link, message_id, "contact_seen")
         
        except Exception as exc:
            await _log_event("warning", "active_user_collect_iter_messages_failed", f"任务 {self.task_id} 遍历消息失败 {group_link}: {exc}", {"task_id": self.task_id, "group_link": group_link, "error": str(exc)})
            return
        
        # Collect users who meet the threshold
        collected_count = 0
        pool_tag = str(config.get("pool_tag", "")).strip()
        for (activity_group_link, user_id), activity in list(self._activity_window.items()):
            if activity_group_link != group_link:
                continue
            if collected_count >= max_users_per_group:
                break
            if remaining_total > 0 and collected_count >= remaining_total:
                break
            if len(activity.get("messages", [])) < min_messages:
                continue
            already_in_source_task = await self._contact_has_source_task(user_id)
            already_in_pool = bool(config.get("dedupe_pool", 1)) and await self._contact_in_pool(user_id, pool_tag)
            if already_in_source_task or already_in_pool:
                await self._collect_user(task, config, group_link, activity["user_obj"], activity.get("samples", []), 0)
                continue
            await self._collect_user(task, config, group_link, activity["user_obj"], activity.get("samples", []), len(activity.get("messages", [])))
            collected_count += 1
        
        if collected_count > 0:
            await _increment_task_hit(self.task_id, collected_count)
            await _log_event("info", "active_user_collect_group_done", f"任务 {self.task_id} 从群 {group_link} 采集到 {collected_count} 个活跃联系人", {"task_id": self.task_id, "group_link": group_link, "count": collected_count})
    
    async def _scan_group_by_last_seen(self, task: dict, config: dict, group_link: str, account_id: int, cutoff_time: datetime, max_users_per_group: int, remaining_total: int = 0) -> None:
        """按最近上线时间扫描群组"""
        result = await _ensure_account_runtime_ready(account_id, task_id=self.task_id, action="group_msg_active")
        if not result.get("ok"):
            await _update_binding(self.task_id, group_link, account_id, status="exception", in_group=False, reason=str(result.get("message") or "账号不可用"))
            return
        client = TELEGRAM_CLIENTS.get(account_id)
        if client is None:
            await _update_binding(self.task_id, group_link, account_id, status="exception", in_group=False, reason="未获取到客户端")
            return
        
        try:
            entity = await client.get_entity(group_link)
        except Exception as exc:
            await _log_event("warning", "active_user_collect_get_entity_failed", f"任务 {self.task_id} 获取群实体失败 {group_link}: {exc}", {"task_id": self.task_id, "group_link": group_link, "error": str(exc)})
            return
        
        # Skip channels
        if hasattr(entity, "broadcast") and entity.broadcast:
            return
        
        language_whitelist = self._parse_language_whitelist(config)
        pool_tag = str(config.get("pool_tag", "")).strip()
        
        try:
            # 获取群成员列表
            participants = await client.get_participants(entity, limit=1000)
            collected_count = 0
            
            for user in participants:
                if self.status != "running":
                    break
                if collected_count >= max_users_per_group:
                    break
                if remaining_total > 0 and collected_count >= remaining_total:
                    break
                
                # 检查用户在线状态
                if not hasattr(user, "status"):
                    continue
                
                # 判断最近上线时间
                was_online = None
                if hasattr(user.status, "was_online"):
                    was_online = user.status.was_online
                elif type(user.status).__name__ == "UserStatusOnline":
                    was_online = datetime.now(timezone.utc)
                elif type(user.status).__name__ == "UserStatusRecently":
                    # 最近在线（1-3天内），视为符合条件
                    was_online = datetime.now(timezone.utc) - timedelta(hours=24)
                
                if was_online is None:
                    continue
                
                # 确保 was_online 有时区信息
                if was_online.tzinfo is None:
                    was_online = was_online.replace(tzinfo=timezone.utc)
                
                if was_online < cutoff_time:
                    continue
                
                user_id = str(user.id)
                
                # Filter bots
                if config.get("exclude_bots", 1) and getattr(user, "bot", False):
                    continue
                
                # Filter username requirement
                if config.get("require_username", 0) and not getattr(user, "username", ""):
                    continue
                
                # Filter premium
                if config.get("only_premium", 0) and not getattr(user, "premium", False):
                    continue
                if config.get("exclude_premium", 0) and getattr(user, "premium", False):
                    continue
                
                # Filter language
                if language_whitelist:
                    user_lang = _sender_language_code(user)
                    if not user_lang or user_lang not in language_whitelist:
                        continue
                
                # Check if already a customer
                if config.get("exclude_existing_customers", 1):
                    async with aiosqlite.connect(DB_PATH) as db:
                        cursor = await db.execute("SELECT id FROM customers WHERE telegram_user_id = ?", (user_id,))
                        if await cursor.fetchone():
                            await cursor.close()
                            continue
                        await cursor.close()
                
                # Check dedupe, but still refresh tags/profile fields for existing contacts.
                already_in_source_task = await self._contact_has_source_task(user_id)
                already_in_pool = bool(config.get("dedupe_pool", 1)) and await self._contact_in_pool(user_id, pool_tag)
                if already_in_source_task or already_in_pool:
                    await self._collect_user(task, config, group_link, user, [], 0)
                    continue
                
                # 采集用户
                await self._collect_user(task, config, group_link, user, [], 0)
                collected_count += 1
            
            if collected_count > 0:
                await _increment_task_hit(self.task_id, collected_count)
                await _log_event("info", "active_user_collect_group_done", f"任务 {self.task_id} 从群 {group_link} 采集到 {collected_count} 个最近上线的联系人", {"task_id": self.task_id, "group_link": group_link, "count": collected_count})
        
        except Exception as exc:
            await _log_event(
                "warning",
                "active_user_collect_get_participants_failed",
                f"任务 {self.task_id} 获取群成员失败 {group_link}: {exc}；已自动改用活跃度采集",
                {"task_id": self.task_id, "group_link": group_link, "error": str(exc), "fallback": "activity"},
            )
            activity_cutoff_time = datetime.now(timezone.utc) - timedelta(hours=int(config.get("lookback_hours", 24)))
            await self._scan_group(
                task,
                config,
                group_link,
                account_id,
                activity_cutoff_time,
                int(config.get("min_messages", 3)),
                max_users_per_group,
                remaining_total,
            )
            return
    
    async def _collect_user(self, task: dict, config: dict, group_link: str, user_obj, samples: list, message_count: int) -> None:
        """Collect a single active user into contacts table."""
        from .db import upsert_contact
        
        pool_tag = str(config.get("pool_tag", "")).strip()
        
        # Get group name
        group_name = ""
        for g in self._parse_groups(task):
            if g["group_link"] == group_link:
                group_name = g.get("group_name", "")
                break
        
        # Prepare sample message
        sample_text = samples[0].get("text", "") if samples else ""
        sample_msg_id = samples[0].get("msg_id", "") if samples else ""
        
        await upsert_contact(
            telegram_user_id=str(user_obj.id),
            access_hash=str(getattr(user_obj, "access_hash", "")),
            username=str(getattr(user_obj, "username", "")),
            display_name=str(getattr(user_obj, "first_name", "") or getattr(user_obj, "last_name", "") or ""),
            bio="",
            language_code=_sender_language_code(user_obj),
            is_bot=getattr(user_obj, "bot", False),
            is_premium=getattr(user_obj, "premium", False),
            is_verified=getattr(user_obj, "verified", False),
            group_link=group_link,
            group_name=group_name,
            message_text=sample_text,
            message_id=sample_msg_id,
            message_count_delta=message_count,
            source_task_id=self.task_id,
            pool_tag=pool_tag,
        )
    
    async def _check_end_condition(self, config: dict) -> bool:
        """Check if task should end based on end_condition."""
        end_condition = config.get("end_condition", "never")
        max_users_total = int(config.get("max_users_total") or 0)
        if max_users_total > 0 and await self._count_contacts_for_task() >= max_users_total:
            return True
        
        if end_condition == "never":
            return False
        
        if end_condition == "until_count":
            target_count = int(config.get("end_target_count", 0))
            return target_count > 0 and await self._count_contacts_for_task() >= target_count
        
        if end_condition == "until_time":
            end_until = config.get("end_until", "")
            if end_until:
                try:
                    end_time = datetime.fromisoformat(end_until)
                    if end_time.tzinfo is None:
                        end_time = end_time.replace(tzinfo=timezone.utc)
                    if datetime.now(timezone.utc) >= end_time:
                        return True
                except Exception:
                    pass
        
        return False


class AssetGroupMessageTaskWorker(GroupMessageTaskWorker):
    """Asset-pool based bulk group message runtime.

    Reuses the legacy group-message rendering, send record and send/error
    handling path, but drives dispatch from the frozen
    asset_group_message_targets snapshot instead of task_groups.
    """

    async def start(self) -> bool:
        task = await _load_task(self.task_id)
        config = await fetch_asset_group_message_config(self.task_id)
        if not task or not config:
            self.status = "error"
            return False
        refreshed = await refresh_asset_group_message_targets(self.task_id)
        if not refreshed.get("ok") or int(refreshed.get("total") or 0) <= 0:
            self.status = "stopped"
            await _set_task_status_row(self.task_id, "stopped")
            await _log_event("error", "asset_group_message_task_missing_targets", f"批量群组信息任务 {task.get('name') or self.task_id} 没有匹配的群资产目标", {"task_id": self.task_id, "refresh": refreshed})
            return False
        groups = await self._snapshot_bindings()
        await _sync_runtime_bindings(self.task_id, groups)
        self.status = "running"
        await _set_task_status_row(self.task_id, "running", started=True)
        self._task = asyncio.create_task(self._run())
        await _log_event("info", "asset_group_message_task_started", f"批量群组信息任务 {task.get('name') or self.task_id} 已启动", {"task_id": self.task_id, "target_count": refreshed.get("total"), "account_count": refreshed.get("account_count")})
        return True

    async def stop(self, *, final_status: str = "stopped") -> None:
        self.status = final_status
        if self._task:
            self._task.cancel()
            with suppress(asyncio.CancelledError):
                await self._task
            self._task = None
        await _set_task_status_row(self.task_id, final_status)
        await _update_task_bindings_status(self.task_id, "assigned" if final_status == "paused" else final_status, in_group=False)
        await _log_event("warning" if final_status != "stopped" else "info", "asset_group_message_task_stopped", f"批量群组信息任务 {self.task_id} 已切换为 {final_status}", {"task_id": self.task_id, "status": final_status})

    async def _run(self) -> None:
        try:
            task = await _load_task(self.task_id)
            content_config = await fetch_group_message_config(self.task_id)
            asset_config = await fetch_asset_group_message_config(self.task_id)
            if not task or not asset_config:
                return
            content_config = content_config or {}
            await self._wait_for_schedule(content_config)
            period_index = 0
            while self.status == "running":
                if not self._within_end_time(content_config):
                    break
                if str(content_config.get("schedule_mode") or "immediate") == "recurring" and not self._within_active_window(content_config):
                    await asyncio.sleep(30)
                    continue
                try:
                    if period_index > 0 or not await self._has_snapshot_targets():
                        refreshed = await self._retry_runtime_db(lambda: refresh_asset_group_message_targets(self.task_id))
                        groups = await self._snapshot_bindings()
                        await self._retry_runtime_db(lambda: _sync_runtime_bindings(self.task_id, groups))
                        await self._log_runtime_event("info", "asset_group_message_targets_refreshed", f"批量群组信息任务 {self.task_id} 已刷新本周期目标快照", {"task_id": self.task_id, "period_index": period_index, "refresh": refreshed})
                    await self._dispatch_period(task, content_config, asset_config, period_index)
                except Exception as exc:
                    if not _is_database_locked_error(exc):
                        raise
                    await self._log_runtime_event("warning", "asset_group_message_sqlite_lock_retry", f"批量群组信息任务 {self.task_id} 遇到 SQLite 写入锁，已等待后重试：{exc}", {"task_id": self.task_id, "period_index": period_index, "error": str(exc)})
                    await asyncio.sleep(2.0)
                    continue
                period_index += 1
                if str(content_config.get("schedule_mode") or "immediate") != "recurring":
                    break
                await asyncio.sleep(max(60, int(content_config.get("recurring_minutes") or 60) * 60))
            if self.status == "running":
                self.status = "stopped"
                await _set_task_status_row(self.task_id, "stopped")
                await _update_task_bindings_status(self.task_id, "stopped", in_group=False)
                await _log_event("info", "asset_group_message_task_finished", f"批量群组信息任务 {task.get('name') or self.task_id} 执行完成", {"task_id": self.task_id})
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self.status = "exception"
            await _set_task_status_row(self.task_id, "stopped")
            await self._log_runtime_event("error", "asset_group_message_task_runtime_error", f"批量群组信息任务 {self.task_id} 运行异常，任务已停止。原因：{exc}", {"task_id": self.task_id, "error": str(exc), "traceback": traceback.format_exc(), "status": "stopped"})
        finally:
            self.manager._workers.pop(self.task_id, None)

    async def _retry_runtime_db(self, operation: Any, *, attempts: int = 6) -> Any:
        return await _retry_sqlite_locked(operation, attempts=attempts)

    async def _log_runtime_event(self, level: str, event_type: str, message: str, details: dict[str, Any] | None = None) -> None:
        await self._retry_runtime_db(lambda: _log_event(level, event_type, message, details or {}))

    def _batch_target_stagger_seconds(self, target_index: int) -> float:
        return min(0.5, max(0, target_index) * 0.05)

    async def _process_target_staggered(self, task: dict, content_config: dict, asset_config: dict, target: dict, period_index: int, target_index: int, account_next_at: dict[int, float], account_success_count: dict[int, int]) -> None:
        delay_seconds = self._batch_target_stagger_seconds(target_index)
        if delay_seconds > 0:
            await asyncio.sleep(delay_seconds)
        await self._process_target(task, content_config, asset_config, target, period_index, target_index, account_next_at, account_success_count)

    async def _dispatch_period(self, task: dict, content_config: dict, asset_config: dict, period_index: int) -> None:
        account_next_at: dict[int, float] = {}
        account_success_count: dict[int, int] = {}
        batch_interval = max(1, int(asset_config.get("batch_interval_seconds") or 60))
        while self.status == "running":
            if not self._within_end_time(content_config):
                return
            if str(content_config.get("schedule_mode") or "immediate") == "recurring" and not self._within_active_window(content_config):
                await asyncio.sleep(30)
                continue
            progress = await self._target_progress(asset_config)
            if self._end_condition_met(progress, asset_config):
                return
            due_targets = await self._fetch_due_targets(max(1, int(asset_config.get("batch_size") or 10)))
            if not due_targets:
                if await self._no_actionable_targets(asset_config):
                    return
                await asyncio.sleep(min(30, batch_interval))
                continue
            results = await asyncio.gather(
                *(self._process_target_staggered(task, content_config, asset_config, target, period_index, index, account_next_at, account_success_count) for index, target in enumerate(due_targets)),
                return_exceptions=True,
            )
            for target, result in zip(due_targets, results):
                if result is None:
                    continue
                if isinstance(result, asyncio.CancelledError):
                    raise result
                if isinstance(result, Exception):
                    target_id = int(target.get("id") or 0)
                    group_link = str(target.get("group_link") or target.get("display_link") or "")
                    if _is_database_locked_error(result):
                        await self._log_runtime_event("warning", "asset_group_message_target_sqlite_lock_retry", f"批量群组信息任务 {self.task_id} 目标 {target_id} 遇到 SQLite 写入锁，已保留任务继续运行：{result}", {"task_id": self.task_id, "target_id": target_id, "group_link": group_link, "error": str(result), "period_index": period_index})
                        await self._set_target_status(target_id, "pending", f"SQLite 写入繁忙，稍后自动重试：{result}")
                        continue
                    await self._log_runtime_event("error", "asset_group_message_target_runtime_error", f"批量群组信息任务 {self.task_id} 目标 {target_id} 执行异常，已跳过该目标本轮并继续任务：{result}", {"task_id": self.task_id, "target_id": target_id, "group_link": group_link, "error": str(result), "traceback": "".join(traceback.format_exception(type(result), result, result.__traceback__)), "period_index": period_index})
                    await self._mark_target_attempt(target_id, "failed", str(result).strip() or type(result).__name__, complete=False)
            await asyncio.sleep(batch_interval)

    async def _process_target(self, task: dict, content_config: dict, asset_config: dict, target: dict, period_index: int, message_index: int, account_next_at: dict[int, float], account_success_count: dict[int, int]) -> None:
        target_id = int(target["id"])
        group = {
            "asset_group_message_target": True,
            "group_link": str(target.get("group_link") or ""),
            "display_link": str(target.get("display_link") or ""),
            "group_name": str(target.get("group_name") or target.get("display_link") or target.get("group_link") or ""),
            "tg_chat_id": str(target.get("tg_chat_id") or ""),
            "tg_resource_id": int(target.get("tg_resource_id") or 0) or None,
            "member_count": int(target.get("member_count") or 0),
            "account_ids": self._json_ids(target.get("candidate_account_ids")),
            "assigned_account_id": int(target.get("current_account_id") or target.get("primary_account_id") or 0) or None,
        }
        attempted: set[int] = set()
        await self._set_target_status(target_id, "running")
        while self.status == "running":
            account_id = self._choose_account(target, attempted)
            if not account_id:
                await self._mark_target_attempt(target_id, "skipped", "没有可用候选账号", complete=True)
                return
            attempted.add(account_id)
            now_ts = datetime.now(timezone.utc).timestamp()
            wait_seconds = account_next_at.get(account_id, 0.0) - now_ts
            if wait_seconds > 0:
                await asyncio.sleep(min(wait_seconds, 300.0))
            per_account_limit = int(asset_config.get("per_account_send_limit") or 0)
            if per_account_limit > 0 and account_success_count.get(account_id, 0) >= per_account_limit:
                continue
            try:
                text = await self._render_message(task, content_config, group, account_id, target_id, int(target.get("send_count") or 0))
            except Exception as exc:
                await self._insert_record(task, group, account_id, "", period_index, message_index, "failed", f"AI 生成失败：{str(exc).strip() or type(exc).__name__}")
                await self._mark_target_attempt(target_id, "failed", f"AI 生成失败：{str(exc).strip() or type(exc).__name__}", complete=False)
                return
            if not text:
                await self._insert_record(task, group, account_id, "", period_index, message_index, "failed", "AI 未生成可发送内容" if str(content_config.get("template_mode") or "") == "ai" else "消息内容为空")
                await self._mark_target_attempt(target_id, "failed", "消息内容为空", complete=False)
                return
            record_id = await self._insert_record(task, group, account_id, text, period_index, message_index, "pending", "")
            await self._send_record(task, content_config, record_id, group, account_id, text)
            record = await self._fetch_record(record_id)
            status = str(record.get("status") or "")
            error_message = str(record.get("error_message") or "")
            if status == "sent":
                account_success_count[account_id] = account_success_count.get(account_id, 0) + 1
                account_next_at[account_id] = datetime.now(timezone.utc).timestamp() + max(1, int(asset_config.get("account_interval_seconds") or 60))
                await self._mark_target_success(target_id, account_id, asset_config)
                return
            membership_loss_signal = self._has_asset_membership_loss_signal(group, error_message)
            await self._mark_asset_group_membership_left_from_error(group, account_id, error_message)
            if not membership_loss_signal:
                await self._mark_resource_availability_from_record_error(group["group_link"], error_message, account_id)
            await self._mark_target_attempt(target_id, "skipped" if status == "skipped" else "failed", error_message or "发送失败", complete=False)
            action = self._classify_job_result(status, error_message, content_config, account_id)
            if action in {"cooldown_account", "retry_other_account", "block_account_group"}:
                account_next_at[account_id] = datetime.now(timezone.utc).timestamp() + self._record_retry_delay_seconds(record, content_config)
                continue
            await self._set_target_status(target_id, "failed" if status == "failed" else "skipped", error_message)
            return

    def _choose_account(self, target: dict, attempted: set[int]) -> int | None:
        candidates = self._json_ids(target.get("candidate_account_ids"))
        preferred = int(target.get("current_account_id") or target.get("primary_account_id") or 0)
        ordered = ([preferred] if preferred > 0 else []) + [item for item in candidates if item != preferred]
        for account_id in ordered:
            if account_id > 0 and account_id not in attempted:
                return account_id
        return None

    async def _snapshot_bindings(self) -> list[TaskGroupBinding]:
        targets = await self._fetch_all_targets()
        groups: list[TaskGroupBinding] = []
        for target in targets:
            account_ids = self._json_ids(target.get("candidate_account_ids"))
            if not account_ids:
                continue
            groups.append(TaskGroupBinding(group_link=str(target.get("group_link") or ""), group_name=str(target.get("group_name") or target.get("display_link") or ""), account_ids=account_ids))
        return groups

    async def _has_snapshot_targets(self) -> bool:
        async def op() -> bool:
            async with _runtime_db() as db:
                cursor = await db.execute("SELECT 1 FROM asset_group_message_targets WHERE task_id = ? LIMIT 1", (self.task_id,))
                row = await cursor.fetchone()
                await cursor.close()
            return bool(row)

        return bool(await self._retry_runtime_db(op))

    async def _fetch_all_targets(self) -> list[dict]:
        async def op() -> list[dict]:
            async with _runtime_db() as db:
                db.row_factory = aiosqlite.Row
                cursor = await db.execute("SELECT * FROM asset_group_message_targets WHERE task_id = ? ORDER BY id ASC", (self.task_id,))
                rows = await cursor.fetchall()
                await cursor.close()
            return [dict(row) for row in rows]

        return await self._retry_runtime_db(op)

    async def _fetch_due_targets(self, limit: int) -> list[dict]:
        async def op() -> list[dict]:
            async with _runtime_db() as db:
                db.row_factory = aiosqlite.Row
                cursor = await db.execute(
                    """
                    SELECT * FROM asset_group_message_targets
                    WHERE task_id = ?
                      AND status IN ('pending', 'running')
                      AND (next_send_at IS NULL OR next_send_at = '' OR next_send_at <= CURRENT_TIMESTAMP)
                    ORDER BY COALESCE(next_send_at, created_at), id ASC
                    LIMIT ?
                    """,
                    (self.task_id, max(1, limit)),
                )
                rows = await cursor.fetchall()
                await cursor.close()
            return [dict(row) for row in rows]

        return await self._retry_runtime_db(op)

    async def _target_progress(self, asset_config: dict) -> dict:
        targets = await self._fetch_all_targets()
        return {
            "total": len(targets),
            "success": sum(int(item.get("send_count") or 0) for item in targets),
            "complete": sum(1 for item in targets if self._target_complete(item, asset_config)),
            "actionable": sum(1 for item in targets if str(item.get("status") or "") in {"pending", "running"}),
        }

    async def _no_actionable_targets(self, asset_config: dict) -> bool:
        progress = await self._target_progress(asset_config)
        return int(progress.get("actionable") or 0) <= 0 or int(progress.get("complete") or 0) >= int(progress.get("total") or 0)

    def _end_condition_met(self, progress: dict, asset_config: dict) -> bool:
        if str(asset_config.get("end_condition") or "success_total") == "per_group_complete":
            return int(progress.get("total") or 0) > 0 and int(progress.get("complete") or 0) >= int(progress.get("total") or 0)
        return int(progress.get("success") or 0) >= int(asset_config.get("total_success_target") or 1)

    def _target_complete(self, target: dict, asset_config: dict) -> bool:
        if bool(asset_config.get("unlimited_per_group")):
            return False
        return int(target.get("send_count") or 0) >= max(1, int(asset_config.get("per_group_send_limit") or 1))

    async def _set_target_status(self, target_id: int, status: str, error_message: str = "") -> None:
        async def op() -> None:
            async with _runtime_db() as db:
                await db.execute("UPDATE asset_group_message_targets SET status = ?, error_message = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?", (status, error_message[:500], target_id))
                await db.commit()

        await self._retry_runtime_db(op)

    async def _mark_target_attempt(self, target_id: int, status: str, error_message: str, *, complete: bool) -> None:
        field = "skipped_count" if status == "skipped" else "failed_count"
        next_status = "completed" if complete else "pending"
        async def op() -> None:
            async with _runtime_db() as db:
                await db.execute(f"UPDATE asset_group_message_targets SET {field} = {field} + 1, status = ?, error_message = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?", (next_status, error_message[:500], target_id))
                await db.commit()

        await self._retry_runtime_db(op)

    async def _mark_target_success(self, target_id: int, account_id: int, asset_config: dict) -> None:
        async def op() -> None:
            async with _runtime_db() as db:
                db.row_factory = aiosqlite.Row
                cursor = await db.execute("SELECT send_count FROM asset_group_message_targets WHERE id = ?", (target_id,))
                row = await cursor.fetchone()
                await cursor.close()
                next_count = int(row["send_count"] if row else 0) + 1
                complete_after = (not bool(asset_config.get("unlimited_per_group"))) and next_count >= max(1, int(asset_config.get("per_group_send_limit") or 1))
                await db.execute(
                    """
                    UPDATE asset_group_message_targets
                    SET send_count = send_count + 1,
                        primary_account_id = ?,
                        current_account_id = ?,
                        status = ?,
                        last_sent_at = CURRENT_TIMESTAMP,
                        next_send_at = CASE WHEN ? THEN NULL ELSE datetime('now', ?) END,
                        error_message = '',
                        updated_at = CURRENT_TIMESTAMP
                    WHERE id = ?
                    """,
                    (account_id, account_id, "completed" if complete_after else "pending", 1 if complete_after else 0, f"+{max(1, int(asset_config.get('repeat_interval_seconds') or 3600))} seconds", target_id),
                )
                await db.commit()

        await self._retry_runtime_db(op)

    def _json_ids(self, value: object) -> list[int]:
        if isinstance(value, list):
            raw = value
        else:
            try:
                raw = json.loads(str(value or "[]"))
            except (TypeError, ValueError, json.JSONDecodeError):
                raw = []
        ids: list[int] = []
        for item in raw:
            with suppress(TypeError, ValueError):
                account_id = int(item)
                if account_id > 0 and account_id not in ids:
                    ids.append(account_id)
        return ids


class TaskRuntimeManager:
    _instance: "TaskRuntimeManager | None" = None

    def __new__(cls) -> "TaskRuntimeManager":
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialized = False
        return cls._instance

    def __init__(self) -> None:
        if self._initialized:
            return
        self._initialized = True
        self._workers: dict[int, TaskWorker | GroupMessageTaskWorker | AssetGroupMessageTaskWorker] = {}
        self.pm_listener = PmListener(self)
        self._sender_task: asyncio.Task[None] | None = None
        self._license_watchdog_task: asyncio.Task[None] | None = None
        self._shutdown = False
        # 启动锁：防止双开前端同时点启动时穿透免费版并发限制
        self._start_lock: asyncio.Lock = asyncio.Lock()

    async def startup(self) -> None:
        self._shutdown = False
        await _reset_running_tasks_to_paused()
        if self._sender_task is None or self._sender_task.done():
            self._sender_task = asyncio.create_task(self._dm_sender_loop())
        if self._license_watchdog_task is None or self._license_watchdog_task.done():
            self._license_watchdog_task = asyncio.create_task(self._license_watchdog_loop())

    async def shutdown(self) -> None:
        self._shutdown = True
        for task_id in list(self._workers):
            await self.stop_task(task_id, final_status="paused")
        if self._sender_task:
            self._sender_task.cancel()
            with suppress(asyncio.CancelledError):
                await self._sender_task
            self._sender_task = None
        if self._license_watchdog_task:
            self._license_watchdog_task.cancel()
            with suppress(asyncio.CancelledError):
                await self._license_watchdog_task
            self._license_watchdog_task = None
        for account_id in list(self.pm_listener._registered_accounts):
            await self.pm_listener.unregister_account(account_id)

    async def _license_watchdog_loop(self) -> None:
        """周期检查授权降级，超额运行任务自动暂停。

        - 每 60 秒检查一次。
        - 仅按 ``max_running_tasks`` 限额执行；其它配额由各创建/运行入口自身把关。
        - 超额时按 ``id`` 顺序保留最早的 N 个任务，其余暂停。
        """
        while not self._shutdown:
            try:
                await asyncio.sleep(60)
                if self._shutdown:
                    return
                quota = await fetch_license_quota()
                limit = _license_module.quota_value(quota, "max_running_tasks", 0)
                if limit <= 0:
                    continue
                running_ids = sorted(
                    [
                        task_id
                        for task_id, worker in self._workers.items()
                        if worker.status in {"running", "starting"}
                    ]
                )
                if len(running_ids) <= limit:
                    continue
                surplus = running_ids[limit:]
                for task_id in surplus:
                    try:
                        await self.stop_task(task_id, final_status="paused")
                        await _log_event(
                            "warning",
                            "license_watchdog_paused_task",
                            f"任务 {task_id} 已被 license watchdog 暂停（免费版只允许 {limit} 个并发任务）",
                            {"task_id": task_id, "max_running_tasks": limit},
                        )
                    except Exception as exc:  # noqa: BLE001
                        # 兜底循环不能因单个任务失败而中断
                        await _log_event(
                            "error",
                            "license_watchdog_pause_failed",
                            f"license watchdog 暂停任务 {task_id} 失败：{exc}",
                            {"task_id": task_id, "error": str(exc)},
                        )
            except asyncio.CancelledError:
                return
            except Exception as exc:  # noqa: BLE001
                await _log_event(
                    "error",
                    "license_watchdog_loop_error",
                    f"license watchdog 循环异常：{exc}",
                    {"error": str(exc)},
                )

    async def start_task(self, task_id: int) -> dict[str, Any]:
        # 全局启动锁：哪怕用户双开两个客户端同时点启动，这里也是串行处理，
        # 配额检查不会被穿透。
        async with self._start_lock:
            worker = self._workers.get(task_id)
            if worker and worker.status == "running":
                return {"ok": True, "status": "running"}
            license_block = await check_can_start_task(task_id)
            if license_block:
                # 把任务恢复为暂停状态，避免被前端误以为已启动
                await _set_task_status_row(task_id, "paused")
                return {
                    "ok": False,
                    "status": "paused",
                    "license_blocked": True,
                    "message": license_block.get("message")
                    or "当前套餐运行任务已达上限，升级 PRO 版可并行运行更多任务。",
                }
            account_conflict = await check_task_account_runtime_conflicts(task_id)
            if account_conflict:
                await _set_task_status_row(task_id, "paused")
                return {
                    "ok": False,
                    "status": account_conflict.get("status") or "account_task_conflict",
                    "message": account_conflict.get("message") or "任务账号已被其它运行中任务使用",
                    "conflicts": account_conflict.get("conflicts") or [],
                }
            task = await _load_task(task_id)
            if not task:
                return {"ok": False, "status": "stopped", "message": "任务不存在"}

            category = str(task.get("category") or "")
            if category in {"group_message", "asset_group_message", "account_nurture", "bulk_join_groups"}:
                try:
                    asyncio.create_task(warmup_task_subscription_proxies(task_id))
                except Exception as exc:  # noqa: BLE001
                    await _log_event(
                        "warning",
                        "task_proxy_warmup_error",
                        f"任务 {task_id} 启动前代理预热失败，继续启动任务：{exc}",
                        {"task_id": task_id, "category": category, "error": str(exc)},
                    )
            if category == "group_message":
                worker = GroupMessageTaskWorker(task_id, self)
            elif category == "asset_group_message":
                worker = AssetGroupMessageTaskWorker(task_id, self)
            elif category == "active_user_collect":
                worker = ActiveUserCollectWorker(task_id, self)
            elif category == "bulk_invite":
                # 批量邀请任务使用独立的运行时
                from app.bulk_invite_runtime import start_bulk_invite_task
                await _set_task_status_row(task_id, "running", started=True)
                result = await start_bulk_invite_task(task_id, dry_run=False)
                if result.get("ok"):
                    return {"ok": True, "status": "running"}
                else:
                    await _set_task_status_row(task_id, "stopped")
                    return {"ok": False, "status": "stopped", "message": result.get("message", "启动失败")}
            elif category == "bulk_join_groups":
                from app.bulk_join_groups_runtime import start_bulk_join_groups_task
                await _set_task_status_row(task_id, "running", started=True)
                result = await start_bulk_join_groups_task(task_id)
                if result.get("ok"):
                    return {"ok": True, "status": "running"}
                await _set_task_status_row(task_id, "stopped")
                return {"ok": False, "status": "stopped", "message": result.get("message", "启动失败")}
            elif category == "account_nurture":
                # 养号任务使用独立的运行时
                from app.nurture_runtime import AccountNurtureWorker
                worker = AccountNurtureWorker(task_id, self)
                self._workers[task_id] = worker
                asyncio.create_task(worker.start())
                return {"ok": True, "status": "running"}
            else:
                worker = TaskWorker(task_id, self)

            self._workers[task_id] = worker
            try:
                started = await worker.start()
            except Exception as exc:
                self._workers.pop(task_id, None)
                await _set_task_status_row(task_id, "paused")
                await _log_event(
                    "error",
                    "task_worker_start_error",
                    f"任务 {task_id} 启动异常：{exc}",
                    {"task_id": task_id, "category": category, "error": str(exc), "traceback": traceback.format_exc()},
                )
                return {"ok": False, "status": "paused", "message": f"任务启动异常：{str(exc).strip() or type(exc).__name__}"}
            if not started:
                self._workers.pop(task_id, None)
                await _set_task_status_row(task_id, "paused")
                message = "任务启动失败，请查看事件日志。"
                if worker.status == "stopped":
                    message = "任务缺少目标群或账号，无法启动。"
                elif worker.status == "error":
                    message = "任务配置异常，无法启动。"
                return {"ok": False, "status": "paused", "message": message}
            return {"ok": True, "status": "running"}

    async def stop_task(self, task_id: int, *, final_status: str = "stopped") -> dict[str, Any]:
        worker = self._workers.pop(task_id, None)
        if worker is not None:
            await worker.stop(final_status=final_status)
        else:
            # 检查是否是批量邀请任务或养号任务
            task = await _load_task(task_id)
            if task:
                category = str(task.get("category") or "")
                if category == "bulk_invite":
                    from app.bulk_invite_runtime import stop_bulk_invite_task
                    try:
                        result = await stop_bulk_invite_task(task_id)
                    except Exception as exc:  # noqa: BLE001
                        await _log_event(
                            "warning",
                            "bulk_invite_runtime_stop_error",
                            f"批量邀请任务 {task_id} 运行时停止清理异常，继续更新任务状态：{exc}",
                            {"task_id": task_id, "error": str(exc)},
                        )
                        result = {"ok": False, "message": str(exc)}
                elif category == "bulk_join_groups":
                    from app.bulk_join_groups_runtime import stop_bulk_join_groups_task
                    try:
                        result = await stop_bulk_join_groups_task(task_id)
                    except Exception as exc:  # noqa: BLE001
                        await _log_event(
                            "warning",
                            "bulk_join_groups_runtime_stop_error",
                            f"批量加群任务 {task_id} 运行时停止清理异常，继续更新任务状态：{exc}",
                            {"task_id": task_id, "error": str(exc)},
                        )
                        result = {"ok": False, "message": str(exc)}
                elif category == "account_nurture":
                    # 养号任务已经从 workers 中移除，只需更新状态
                    result = {"ok": True}
                else:
                    result = {"ok": True}
            else:
                result = {"ok": True}
             
            await _set_task_status_row(task_id, final_status)
            await _update_task_bindings_status(task_id, "assigned" if final_status == "paused" else final_status, in_group=False)
        response = {"ok": True, "status": final_status}
        if isinstance(locals().get("result"), dict) and result.get("message"):
            response["message"] = result.get("message")
        return response

    async def send_manual_message(
        self,
        conversation_id: int,
        text: str,
        *,
        image_data_url: str = "",
        image_name: str = "",
        image_mime: str = "",
    ) -> dict[str, Any]:
        conversation = await _load_conversation(conversation_id)
        if not conversation:
            return {"ok": False, "message": "会话不存在"}
        payload = {
            "id": 0,
            "conversation_id": conversation_id,
            "account_id": int(conversation.get("account_id") or 0),
            "text": text,
            "kind": "manual_reply",
            "target_user_id": str(conversation.get("target_user_id") or ""),
            "target_access_hash": str(conversation.get("target_access_hash") or ""),
            "target_username": str(conversation.get("target_username") or ""),
            "target_display_name": str(conversation.get("target_display_name") or ""),
            "reply_mode": "manual",
            "task_id": int(conversation.get("task_id") or 0),
            "image_data_url": image_data_url,
            "image_name": image_name,
            "image_mime": image_mime,
        }
        result = await self._deliver_dm(payload, queue_id=None)
        if result.get("ok"):
            await _update_conversation_status(conversation_id, status="manual", reply_mode="manual", reason="人工回复已发送", last_action="人工发送")
        return result

    async def ensure_conversation_notifications(self, conversation_id: int) -> dict[str, Any]:
        conversation = await _load_conversation(conversation_id)
        if not conversation:
            return {"ok": False, "message": "会话不存在"}
        account_id = int(conversation.get("account_id") or 0)
        if not account_id:
            return {"ok": False, "message": "会话未绑定账号，无法开启接收"}
        result = await connect_account(account_id)
        if not result.get("ok"):
            await _log_event(
                "error",
                "conversation_notifications_enable_failed",
                f"会话 {conversation_id} 开启接收失败：{result.get('message') or '账号上线失败'}",
                {"conversation_id": conversation_id, "account_id": account_id, "message": result.get("message") or "账号上线失败"},
            )
            return {"ok": False, "message": str(result.get("message") or "账号上线失败")}
        registered = await self.pm_listener.register_account(account_id)
        if not registered:
            message = "账号已上线，但私聊接收监听注册失败"
            await _log_event(
                "error",
                "conversation_notifications_enable_failed",
                f"会话 {conversation_id} 开启接收失败：{message}",
                {"conversation_id": conversation_id, "account_id": account_id, "message": message},
            )
            return {"ok": False, "message": message}
        await _log_event(
            "info",
            "conversation_notifications_listener_ready",
            f"会话 {conversation_id} 已开启接收，账号 {account_id} 已上线并注册私聊监听",
            {"conversation_id": conversation_id, "account_id": account_id},
        )
        return {"ok": True, "message": "账号已上线并开始接收私聊消息", "account_id": account_id}

    async def release_conversation_notifications(self, conversation_id: int) -> dict[str, Any]:
        conversation = await _load_conversation(conversation_id)
        if not conversation:
            return {"ok": False, "message": "会话不存在"}
        account_id = int(conversation.get("account_id") or 0)
        if not account_id:
            return {"ok": True, "message": "会话未绑定账号"}
        async with aiosqlite.connect(DB_PATH) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                "SELECT COUNT(*) AS cnt FROM conversations WHERE account_id = ? AND notifications_enabled = 1 AND id != ?",
                (account_id, conversation_id),
            )
            row = await cursor.fetchone()
            await cursor.close()
            active_conversation_count = int(row["cnt"] or 0) if row else 0
            cursor = await db.execute(
                "SELECT COUNT(*) AS cnt FROM task_runtime_bindings WHERE account_id = ? AND status IN ('monitoring', 'in_group')",
                (account_id,),
            )
            row = await cursor.fetchone()
            await cursor.close()
            active_task_count = int(row["cnt"] or 0) if row else 0
        if active_conversation_count > 0 or active_task_count > 0:
            await _log_event(
                "info",
                "conversation_notifications_listener_retained",
                f"会话 {conversation_id} 已关闭接收，但账号 {account_id} 仍被其他会话/任务占用，保持在线",
                {"conversation_id": conversation_id, "account_id": account_id, "active_conversation_count": active_conversation_count, "active_task_count": active_task_count},
            )
            return {"ok": True, "message": "接收已关闭，账号仍被其他会话或任务占用，保持在线", "account_id": account_id, "kept_online": True}
        await self.pm_listener.unregister_account(account_id)
        result = await disconnect_account(account_id)
        await _log_event(
            "info" if result.get("ok") else "warning",
            "conversation_notifications_listener_released",
            f"会话 {conversation_id} 已关闭接收，账号 {account_id}{'已下线' if result.get('ok') else '下线失败'}",
            {"conversation_id": conversation_id, "account_id": account_id, "ok": bool(result.get("ok")), "message": result.get("message") or ""},
        )
        return {"ok": bool(result.get("ok")), "message": str(result.get("message") or "账号已下线"), "account_id": account_id}

    async def enable_account_message_notifications(self, account_id: int) -> dict[str, Any]:
        result = await connect_account(account_id)
        if not result.get("ok"):
            await _log_event("error", "account_message_notifications_enable_failed", f"账号 {account_id} 开启接收消息失败：{result.get('message') or '账号上线失败'}", {"account_id": account_id, "message": result.get("message") or "账号上线失败"})
            return {"ok": False, "message": str(result.get("message") or "账号上线失败")}
        registered = await self.pm_listener.register_account(account_id)
        if not registered:
            message = "账号已上线，但私聊接收监听注册失败"
            await _log_event("error", "account_message_notifications_enable_failed", f"账号 {account_id} 开启接收消息失败：{message}", {"account_id": account_id, "message": message})
            return {"ok": False, "message": message}
        await _log_event("info", "account_message_notifications_enabled", f"账号 {account_id} 已开启接收消息", {"account_id": account_id})
        return {"ok": True, "message": "账号已开启接收消息", "account_id": account_id}

    async def disable_account_message_notifications(self, account_id: int) -> dict[str, Any]:
        await self.pm_listener.unregister_account(account_id)
        await _log_event("info", "account_message_notifications_disabled", f"账号 {account_id} 已关闭接收消息，账号保持上线", {"account_id": account_id, "kept_online": True})
        return {"ok": True, "message": "账号接收消息已关闭，账号保持上线", "account_id": account_id, "kept_online": True}

    async def _dm_sender_loop(self) -> None:
        while not self._shutdown:
            try:
                items = await _claim_pending_dms(limit=20)
                for item in items:
                    await self._deliver_dm(item, queue_id=int(item["id"]))
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                await _log_event("error", "dm_sender_loop_error", f"私聊发送循环异常：{exc}", {"error": str(exc)})
            await asyncio.sleep(2.0)

    async def _retry_dm_with_replacement(self, item: dict[str, Any], *, queue_id: int | None, failed_account_id: int, error_message: str) -> dict[str, Any] | None:
        task_id = int(item.get("task_id") or 0)
        kind = str(item.get("kind") or "").strip().lower()
        if queue_id is None or task_id <= 0 or kind != "first_reply" or item.get("_replacement_attempted") or _is_non_retryable_peer_error(error_message):
            return None
        replacement_account_id = await _select_task_replacement_account(task_id, {failed_account_id})
        if not replacement_account_id:
            return None
        conversation_id = int(item.get("conversation_id") or 0)
        await _update_conversation_account(conversation_id, replacement_account_id, queue_id=queue_id)
        await _log_event(
            "warning",
            "dm_replacement_account_selected",
            f"会话 {conversation_id} 原账号 {failed_account_id} 私聊失败，改用任务内最少使用账号 {replacement_account_id} 顶替发送一次",
            {"task_id": task_id, "conversation_id": conversation_id, "failed_account_id": failed_account_id, "replacement_account_id": replacement_account_id, "error": error_message[:500]},
        )
        replacement_item = {**item, "account_id": replacement_account_id, "_replacement_attempted": True}
        return await self._deliver_dm(replacement_item, queue_id=queue_id)

    async def _deliver_dm(self, item: dict[str, Any], *, queue_id: int | None) -> dict[str, Any]:
        account_id = int(item.get("account_id") or 0)
        conversation_id = int(item.get("conversation_id") or 0)
        task_id = int(item.get("task_id") or 0)
        target_user_id = str(item.get("target_user_id") or "")
        target_access_hash = str(item.get("target_access_hash") or "")
        target_username = str(item.get("target_username") or "")
        text = str(item.get("text") or "").strip()
        image_data_url = str(item.get("image_data_url") or "").strip()
        image_name = str(item.get("image_name") or "").strip()
        image_mime = str(item.get("image_mime") or "").strip()
        has_image = bool(image_data_url)
        kind = str(item.get("kind") or "manual_reply").strip().lower()
        if not account_id or not conversation_id or (not text and not has_image) or not target_user_id:
            if queue_id is not None:
                await _update_dm_status(queue_id, "failed", "缺少发送所需字段")
            return {"ok": False, "message": "缺少发送所需字段"}
        action = "dm_active" if kind == "first_reply" else "dm_passive"
        async with aiosqlite.connect(DB_PATH) as db:
            db.row_factory = aiosqlite.Row
            risk = await _check_account_risk(db, account_id, action)
        if not risk.get("allow"):
            message = str(risk.get("reason") or "风控阻止")
            await _log_event(
                "warning",
                "task_account_risk_hard_blocked",
                f"任务 {task_id} 账号 {account_id} 受风控硬约束拦截，未执行发送",
                {
                    "task_id": task_id,
                    "conversation_id": conversation_id,
                    "account_id": account_id,
                    "target_user_id": target_user_id,
                    "target_username": target_username,
                    "target_access_hash": target_access_hash,
                    "kind": kind,
                    "action": action,
                    "risk_reason": message,
                    "cooldown_seconds": int(risk.get("cooldown_seconds") or 0),
                },
            )
            replacement_result = await self._retry_dm_with_replacement(item, queue_id=queue_id, failed_account_id=account_id, error_message=message)
            if replacement_result is not None:
                return replacement_result
            if queue_id is not None:
                if int(risk.get("cooldown_seconds") or 0) > 0:
                    await _release_dm(queue_id, message, int(risk.get("cooldown_seconds") or 0))
                else:
                    await _update_dm_status(queue_id, "blocked", message)
                    if kind == "first_reply":
                        await _delete_pending_first_reply_conversation(conversation_id, message)
            return {"ok": False, "message": message}
        client = TELEGRAM_CLIENTS.get(account_id)
        if client is None:
            result = await connect_account(account_id)
            if not result.get("ok"):
                replacement_result = await self._retry_dm_with_replacement(item, queue_id=queue_id, failed_account_id=account_id, error_message=str(result.get("message") or "账号未连接"))
                if replacement_result is not None:
                    return replacement_result
                if queue_id is not None:
                    await _update_dm_status(queue_id, "failed", str(result.get("message") or "账号未连接"))
                    if kind == "first_reply":
                        await _delete_pending_first_reply_conversation(conversation_id, str(result.get("message") or "账号未连接"))
                return {"ok": False, "message": str(result.get("message") or "账号未连接")}
            client = TELEGRAM_CLIENTS.get(account_id)
        if client is None:
            replacement_result = await self._retry_dm_with_replacement(item, queue_id=queue_id, failed_account_id=account_id, error_message="客户端不可用")
            if replacement_result is not None:
                return replacement_result
            if queue_id is not None:
                await _update_dm_status(queue_id, "failed", "客户端不可用")
                if kind == "first_reply":
                    await _delete_pending_first_reply_conversation(conversation_id, "客户端不可用")
            return {"ok": False, "message": "客户端不可用"}
        try:
            entity = await _resolve_dm_entity(client, target_user_id, target_access_hash, target_username)
        except Exception as exc:
            error_text = str(exc).strip() or type(exc).__name__
            replacement_result = await self._retry_dm_with_replacement(item, queue_id=queue_id, failed_account_id=account_id, error_message=error_text)
            if replacement_result is not None:
                return replacement_result
            if queue_id is not None:
                await _update_dm_status(queue_id, "failed", error_text)
                if kind == "first_reply":
                    await _delete_pending_first_reply_conversation(conversation_id, error_text)
            await _update_conversation_status(conversation_id, status="exception", reason=error_text[:500], last_action="发送失败")
            await _log_event(
                "error",
                "dm_entity_resolve_failed",
                f"会话 {conversation_id} 解析私聊目标失败：{error_text}",
                {"conversation_id": conversation_id, "account_id": account_id, "target_user_id": target_user_id, "target_username": target_username, "has_access_hash": bool(target_access_hash), "error": error_text},
            )
            if _is_dm_target_restricted_error(error_text):
                await update_customer_library_feedback(
                    feedback_type="message",
                    allowed=False,
                    reason=error_text,
                    telegram_user_id=target_user_id,
                    username=target_username,
                )
            return {"ok": False, "message": error_text}
        if kind == "ai_reply":
            latest_conversation = await _load_conversation(conversation_id)
            if not latest_conversation:
                if queue_id is not None:
                    await _update_dm_status(queue_id, "failed", "会话不存在")
                return {"ok": False, "message": "会话不存在"}
            if str(latest_conversation.get("reply_mode") or "manual") != "ai":
                if queue_id is not None:
                    await _update_dm_status(queue_id, "failed", "已切换为人工接管，取消 AI 回复")
                await _log_event(
                    "info",
                    "ai_reply_cancelled",
                    f"会话 {conversation_id} 已切换人工接管，取消 AI 回复",
                    {"conversation_id": conversation_id, "account_id": account_id, "target_user_id": target_user_id},
                )
                return {"ok": False, "message": "已切换为人工接管，取消 AI 回复"}
            await _update_conversation_status(conversation_id, status="ai", reply_mode="ai", reason="AI 正在输入...", last_action="AI 输入中")
            await _simulate_ai_typing(client, entity, _ai_reply_delay_seconds(text))
            latest_conversation = await _load_conversation(conversation_id)
            if not latest_conversation or str(latest_conversation.get("reply_mode") or "manual") != "ai":
                if queue_id is not None:
                    await _update_dm_status(queue_id, "failed", "AI 输入期间已切换为人工接管")
                await _log_event(
                    "info",
                    "ai_reply_cancelled",
                    f"会话 {conversation_id} 在 AI 输入期间切换人工接管，取消回复",
                    {"conversation_id": conversation_id, "account_id": account_id, "target_user_id": target_user_id},
                )
                return {"ok": False, "message": "AI 输入期间已切换为人工接管"}
        try:
            await _record_action(account_id, "dm")
            if has_image:
                image_bytes = _decode_image_data_url(image_data_url)
                suffix = _safe_image_suffix(image_name, image_mime)
                with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp_file:
                    tmp_file.write(image_bytes)
                    tmp_path = tmp_file.name
                try:
                    sent_message = await asyncio.wait_for(
                        client.send_file(entity, tmp_path, caption=text or None),
                        timeout=60.0,
                    )
                finally:
                    with suppress(FileNotFoundError):
                        Path(tmp_path).unlink()
            else:
                sent_message = await asyncio.wait_for(client.send_message(entity, text), timeout=30.0)
            if queue_id is not None:
                await _update_dm_status(queue_id, "sent")
            message_text = text
            if has_image:
                image_label = image_name or "image"
                message_text = f"{text}\n[图片: {image_label}]".strip()
            await _add_conversation_message(conversation_id, "operator", message_text, str(getattr(sent_message, "id", "")))
            current_status = "manual" if kind == "manual_reply" else "ai"
            current_reason = "人工回复已发送" if kind == "manual_reply" else "AI 回复已发送"
            await _update_conversation_status(conversation_id, status=current_status, reason=current_reason, last_action=current_reason)
            await _log_event(
                "info",
                "dm_send_success",
                f"会话 {conversation_id} 消息发送成功",
                {"conversation_id": conversation_id, "account_id": account_id, "target_user_id": target_user_id, "kind": kind},
            )
            await update_customer_library_feedback(
                feedback_type="message",
                allowed=True,
                reason="私信发送成功",
                telegram_user_id=target_user_id,
                username=target_username,
            )
            return {"ok": True}
        except Exception as exc:
            error_text = str(exc).strip() or type(exc).__name__
            upper = error_text.upper()
            replacement_result = await self._retry_dm_with_replacement(item, queue_id=queue_id, failed_account_id=account_id, error_message=error_text)
            if replacement_result is not None:
                return replacement_result
            if queue_id is not None and ("FLOOD_WAIT" in upper or "FLOODWAIT" in upper):
                await _release_dm(queue_id, error_text, _parse_floodwait_seconds(error_text) or 60)
            elif queue_id is not None:
                await _update_dm_status(queue_id, "failed", error_text)
                if kind == "first_reply":
                    await _delete_pending_first_reply_conversation(conversation_id, error_text)
            await _update_conversation_status(conversation_id, status="exception", reason=error_text[:500], last_action="发送失败")
            await _log_event(
                "error",
                "dm_send_failed",
                f"会话 {conversation_id} 消息发送失败：{error_text}",
                {"conversation_id": conversation_id, "account_id": account_id, "target_user_id": target_user_id, "kind": kind, "error": error_text},
            )
            if _is_dm_target_restricted_error(error_text):
                await update_customer_library_feedback(
                    feedback_type="message",
                    allowed=False,
                    reason=error_text,
                    telegram_user_id=target_user_id,
                    username=target_username,
                )
            return {"ok": False, "message": error_text}


_runtime_manager = TaskRuntimeManager()


def get_task_runtime_manager() -> TaskRuntimeManager:
    return _runtime_manager
