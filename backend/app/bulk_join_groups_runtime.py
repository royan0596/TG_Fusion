from __future__ import annotations

import asyncio
import json
import random
from datetime import datetime, timedelta, timezone
from typing import Any

import aiosqlite

from app import group_memberships as memberships
from app.db import DB_PATH
from app.db import BULK_JOIN_NON_RETRYABLE_TARGET_ERROR_CODES
from app.db import TELEGRAM_CLIENTS
from app.db import _append_event_log
from app.db import _check_account_risk
from app.db import _ensure_account_runtime_ready
from app.db import _record_account_joined_group
from app.db import claim_next_bulk_join_target
from app.db import fetch_bulk_join_groups_config
from app.db import fetch_license_quota
from app.db import fetch_pending_bulk_join_account_ids
from app.db import finalize_unmet_bulk_join_targets
from app.db import restore_due_bulk_join_accounts
from app.db import restore_relaxed_bulk_join_risk_blocks
from app.db import update_bulk_join_account_state
from app.db import update_bulk_join_attempt_result
from app.group_verification_runtime import GroupVerificationRequest
from app.group_verification_runtime import handle_group_verification


RUNNING_BULK_JOIN_TASKS: dict[int, asyncio.Task] = {}
REQUESTED_JOIN_SUCCESS_TEXT = "you have successfully requested to join this chat or channel"


class RequestedJoinPendingError(Exception):
    """Raised when Telegram accepted a join request that still needs approval."""


async def _set_task_status(task_id: int, status: str) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE tasks SET status = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?", (status, task_id))
        await db.commit()


async def _log_event(level: str, event_type: str, message: str, details: dict[str, Any]) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await _append_event_log(db, level=level, event_type=event_type, message=message, details=details)
        await db.commit()


async def _is_task_stopped(task_id: int) -> bool:
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute("SELECT status FROM tasks WHERE id = ?", (task_id,))
        row = await cursor.fetchone()
        await cursor.close()
    return not row or str(row[0] or "") in {"stopped", "paused", "completed", "error"}


async def _has_unfinished_targets(task_id: int) -> bool:
    terminal_placeholders = ",".join("?" for _ in BULK_JOIN_NON_RETRYABLE_TARGET_ERROR_CODES)
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            f"""
            SELECT COUNT(*)
            FROM bulk_join_group_targets
            WHERE task_id = ?
              AND success_count < target_count
              AND status IN ('pending', 'running', 'partial')
              AND COALESCE(error_code, '') NOT IN ({terminal_placeholders})
            """,
            (task_id, *BULK_JOIN_NON_RETRYABLE_TARGET_ERROR_CODES),
        )
        count = int((await cursor.fetchone())[0] or 0)
        await cursor.close()
    return count > 0


async def _release_stale_running_records(task_id: int) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            UPDATE bulk_join_group_attempts
            SET status = 'failed', error_code = 'STALE_RUNTIME', error_message = '运行时已重启或账号执行中断，释放目标给其它账号', completed_at = CURRENT_TIMESTAMP, updated_at = CURRENT_TIMESTAMP
            WHERE task_id = ? AND status = 'running'
            """,
            (task_id,),
        )
        await db.execute(
            """
            UPDATE bulk_join_group_account_states
            SET status = 'pending', error_message = '', updated_at = CURRENT_TIMESTAMP
            WHERE task_id = ? AND status = 'running'
            """,
            (task_id,),
        )
        await db.commit()


def _client_is_connected(client: Any) -> bool:
    if client is None:
        return False
    is_connected = getattr(client, "is_connected", None)
    if callable(is_connected):
        try:
            return bool(is_connected())
        except Exception:
            return False
    return True


def _is_disconnected_error(exc: Exception) -> bool:
    text = f"{type(exc).__name__} {exc}".lower()
    return "disconnected" in text or "connection to telegram failed" in text or "not connected" in text


def _is_requested_join_success_error(exc: Exception) -> bool:
    return REQUESTED_JOIN_SUCCESS_TEXT in str(exc).lower()


async def _join_group(client: Any, group_link: str) -> Any:
    from telethon.tl.functions.channels import JoinChannelRequest
    from telethon.tl.functions.messages import ImportChatInviteRequest

    target = (group_link or "").strip()
    if target.startswith("https://t.me/") or target.startswith("http://t.me/"):
        target = target.split("t.me/", 1)[-1]
    elif target.startswith("t.me/"):
        target = target.split("t.me/", 1)[-1]
    target = target.strip().lstrip("@/")
    invite_hash = ""
    if "+" in target:
        invite_hash = target.rsplit("+", 1)[-1].strip("/")
    elif "joinchat/" in target:
        invite_hash = target.split("joinchat/", 1)[-1].strip("/")
    if invite_hash:
        try:
            result = await client(ImportChatInviteRequest(invite_hash))
            chats = getattr(result, "chats", []) or []
            if chats:
                return chats[0]
        except Exception as exc:
            if "ALREADY" not in str(exc).upper():
                raise
        return await client.get_entity(group_link)
    try:
        await client(JoinChannelRequest(target))
    except Exception as exc:
        if _is_requested_join_success_error(exc):
            raise RequestedJoinPendingError(str(exc)) from exc
        if "ALREADY" not in str(exc).upper():
            entity = await client.get_entity(target)
            try:
                await client(JoinChannelRequest(entity))
            except Exception as retry_exc:
                if _is_requested_join_success_error(retry_exc):
                    raise RequestedJoinPendingError(str(retry_exc)) from retry_exc
                raise
            return entity
    return await client.get_entity(target)


def _floodwait_result(exc: Exception) -> dict | None:
    error_name = type(exc).__name__.upper()
    error_text = str(exc).upper()
    seconds = int(getattr(exc, "seconds", 0) or 0)
    if seconds <= 0:
        import re
        match = re.search(r"FLOOD_WAIT[_\s]*(\d+)", error_text)
        if match:
            seconds = int(match.group(1))
    if seconds > 0 or "FLOOD_WAIT" in error_text or "FLOODWAIT" in error_text:
        until = datetime.now(timezone.utc) + timedelta(seconds=max(60, seconds or 1800))
        return {"status": "floodwait", "error_code": "FLOOD_WAIT", "error_message": f"触发限流，需等待 {max(60, seconds or 1800)} 秒", "floodwait_until": until.isoformat(), "next_available_at": until.strftime("%Y-%m-%d %H:%M:%S")}
    if "PEER_FLOOD" in error_name or "PEER_FLOOD" in error_text:
        return {"status": "floodwait", "error_code": "PEER_FLOOD", "error_message": "账号触发 Peer Flood 限制", "floodwait_until": "", "next_available_at": ""}
    return None


def _target_error_code(exc: Exception) -> str:
    text = f"{type(exc).__name__} {exc}".upper()
    if (
        "USERNAME_INVALID" in text
        or "INVITE_HASH_INVALID" in text
        or "CANNOT FIND ANY ENTITY" in text
        or "NOBODY IS USING THIS USERNAME" in text
    ):
        return "INVALID_GROUP_LINK"
    if (
        "USERNAME_NOT_OCCUPIED" in text
        or "CHANNEL_PRIVATE" in text
        or "INVITE_HASH_EXPIRED" in text
        or ("NO USER HAS" in text and "AS USERNAME" in text)
    ):
        return "GROUP_NOT_FOUND"
    if "USER_ALREADY_PARTICIPANT" in text or "ALREADY" in text:
        return "ALREADY_JOINED"
    if "USER_CHANNELS_TOO_MUCH" in text:
        return "USER_CHANNELS_TOO_MUCH"
    return type(exc).__name__


async def _run_account(task_id: int, account_id: int, config: dict) -> dict:
    await update_bulk_join_account_state(task_id, account_id, "running")
    ready = await _ensure_account_runtime_ready(account_id, task_id=task_id, action="group_join")
    if not ready.get("ok"):
        message = str(ready.get("message") or "账号上线失败")
        await update_bulk_join_account_state(task_id, account_id, "error", error_message=message)
        return {"ok": False, "message": message}
    client = TELEGRAM_CLIENTS.get(account_id)
    if not _client_is_connected(client):
        message = "账号客户端未连接或已断开"
        await update_bulk_join_account_state(task_id, account_id, "error", error_message=message)
        return {"ok": False, "message": message}

    success = failed = skipped = 0
    interval = max(1, int(config.get("join_interval_seconds") or 60))
    cooldown_hours = max(0, int(config.get("account_cooldown_hours") or 6))
    while not await _is_task_stopped(task_id):
        if not _client_is_connected(client):
            message = "账号客户端已断开，切换其它账号继续加群"
            await update_bulk_join_account_state(task_id, account_id, "error", success_delta=success, failed_delta=failed, skipped_delta=skipped, error_message=message)
            return {"ok": False, "message": message, "error_code": "CLIENT_DISCONNECTED"}
        daily_limit = int(config.get("_license_daily_attempt_limit") or 0)
        target = (
            await claim_next_bulk_join_target(task_id, account_id, daily_limit)
            if daily_limit > 0
            else await claim_next_bulk_join_target(task_id, account_id)
        )
        if not target:
            break
        if target.get("license_blocked"):
            message = f"当前套餐每日最多尝试加群 {int(target.get('daily_limit') or 0)} 次，额度将在次日重置"
            await update_bulk_join_account_state(task_id, account_id, "pending", success_delta=success, failed_delta=failed, skipped_delta=skipped, error_message=message)
            return {"ok": False, "license_blocked": True, "message": message}
        target_id = int(target["id"])
        group_link = str(target.get("display_link") or target.get("group_link") or "")
        try:
            async with aiosqlite.connect(DB_PATH) as db:
                db.row_factory = aiosqlite.Row
                risk = await _check_account_risk(db, account_id, "group_join", target_key=group_link)
            if not risk.get("allow"):
                skipped += 1
                await update_bulk_join_attempt_result(task_id, target_id, account_id, "skipped", error_code="RISK_BLOCKED", error_message=str(risk.get("reason") or "风控阻止"))
                continue
            entity = await _join_group(client, group_link)
            verification = await handle_group_verification(GroupVerificationRequest(task_id=task_id, account_id=account_id, group_link=group_link, entity=entity, client=client, source="bulk_join_groups", context={"target_id": target_id, "group_link": group_link}))
            if verification.needs_manual:
                skipped += 1
                await update_bulk_join_attempt_result(task_id, target_id, account_id, "skipped", error_code="PENDING_VERIFICATION", error_message=verification.reason or "等待人工验证", group_entity=entity)
                await _record_account_joined_group(account_id, group_link, entity)
                continue
            if not verification.can_continue:
                failed += 1
                await update_bulk_join_attempt_result(task_id, target_id, account_id, "failed", error_code="VERIFICATION_FAILED", error_message=verification.reason or "验证未通过", group_entity=entity)
                continue
            await _record_account_joined_group(account_id, group_link, entity)
            async with aiosqlite.connect(DB_PATH) as db:
                await db.execute("INSERT INTO action_counters(account_id, kind, target_key) VALUES (?, 'join', ?)", (account_id, group_link))
                await db.commit()
            success += 1
            await update_bulk_join_attempt_result(task_id, target_id, account_id, "success", group_entity=entity)
            await _log_event("info", "bulk_join_group_success", f"批量加群成功：账号 {account_id} 已加入 {group_link}", {"task_id": task_id, "account_id": account_id, "target_id": target_id, "group_link": group_link})
        except Exception as exc:
            if isinstance(exc, RequestedJoinPendingError) or _is_requested_join_success_error(exc):
                success += 1
                message = "已提交加入申请，等待群管理员审核，暂无法确认入群"
                await update_bulk_join_attempt_result(task_id, target_id, account_id, "success", error_code="REQUESTED_JOIN_PENDING", error_message=message)
                await _log_event("info", "bulk_join_group_requested", f"批量加群已提交申请：账号 {account_id} 已向 {group_link} 提交加入申请，等待管理员审核", {"task_id": task_id, "account_id": account_id, "target_id": target_id, "group_link": group_link, "error_code": "REQUESTED_JOIN_PENDING", "message": str(exc)})
                continue
            floodwait = _floodwait_result(exc)
            if floodwait:
                await update_bulk_join_attempt_result(task_id, target_id, account_id, "failed", error_code=floodwait["error_code"], error_message=floodwait["error_message"], floodwait_until=floodwait.get("floodwait_until") or "")
                next_available_at = floodwait.get("next_available_at") or ((datetime.now(timezone.utc) + timedelta(hours=cooldown_hours)).strftime("%Y-%m-%d %H:%M:%S") if cooldown_hours else None)
                await update_bulk_join_account_state(task_id, account_id, "cooldown", success_delta=success, failed_delta=failed, skipped_delta=skipped, next_available_at=next_available_at, floodwait_until=floodwait.get("floodwait_until") or None, error_message=floodwait["error_message"])
                return {"ok": False, "message": floodwait["error_message"], "error_code": floodwait["error_code"]}
            code = _target_error_code(exc)
            if code == "ALREADY_JOINED":
                success += 1
                await _record_account_joined_group(account_id, group_link, None)
                credited = await update_bulk_join_attempt_result(task_id, target_id, account_id, "success", error_code=code, error_message="已在群内，计入覆盖数")
                message = "受限，不计入有效覆盖" if credited is False else "计入覆盖数"
                await _log_event("info", "bulk_join_group_already_joined", f"批量加群已在群内：账号 {account_id} 已在 {group_link}，{message}", {"task_id": task_id, "account_id": account_id, "target_id": target_id, "group_link": group_link})
                continue
            if code == "USER_CHANNELS_TOO_MUCH":
                skipped += 1
                message = "账号已达到 Telegram 加群/频道数量上限，停止继续给该账号派发加群目标"
                await update_bulk_join_attempt_result(task_id, target_id, account_id, "skipped", error_code=code, error_message=message)
                await update_bulk_join_account_state(task_id, account_id, "error", success_delta=success, failed_delta=failed, skipped_delta=skipped, error_message=message)
                await _log_event(
                    "warning",
                    "bulk_join_account_join_limit_reached",
                    f"批量加群账号达到加群/频道数量上限：任务 {task_id} 账号 {account_id} 目标 {target_id}（{group_link}）停止派发：{message}",
                    {"task_id": task_id, "account_id": account_id, "target_id": target_id, "group_link": group_link, "error_code": code, "reason": message, "error": str(exc)},
                )
                return {"ok": False, "message": message, "error_code": code}
            status = "failed"
            failed += 1
            await update_bulk_join_attempt_result(task_id, target_id, account_id, status, error_code=code, error_message=str(exc))
            await _log_event("warning", "bulk_join_group_failed", f"批量加群失败：账号 {account_id} 加入 {group_link} 失败：{exc}", {"task_id": task_id, "account_id": account_id, "target_id": target_id, "group_link": group_link, "error_code": code, "error": str(exc)})
            if _is_disconnected_error(exc):
                message = str(exc) or "账号客户端已断开"
                await update_bulk_join_account_state(task_id, account_id, "error", success_delta=success, failed_delta=failed, skipped_delta=skipped, error_message=message)
                return {"ok": False, "message": message, "error_code": "CLIENT_DISCONNECTED"}
        await asyncio.sleep(max(1.0, interval + random.uniform(-interval * 0.25, interval * 0.5)))
    next_available_at = None
    if config.get("enable_account_rotation", True) and cooldown_hours > 0:
        next_available_at = (datetime.now(timezone.utc) + timedelta(hours=cooldown_hours)).strftime("%Y-%m-%d %H:%M:%S")
    await update_bulk_join_account_state(task_id, account_id, "completed", success_delta=success, failed_delta=failed, skipped_delta=skipped, next_available_at=next_available_at)
    return {"ok": True}


async def _record_preexisting_memberships(task_id: int) -> dict:
    """Reconcile effective coverage without forgetting who actually joined."""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        await db.execute("BEGIN IMMEDIATE")
        await db.execute(memberships.RECONCILE_COVERAGE + """
            UPDATE bulk_join_group_targets AS t
            SET success_count=c.effective_count, status=c.effective_status, updated_at=CURRENT_TIMESTAMP
            FROM coverage c WHERE t.id=c.id AND t.success_count<>c.effective_count
        """, (json.dumps([task_id]),))
        cursor = await db.execute(memberships.PREEXISTING, (task_id,))
        pairs = await cursor.fetchall()
        await cursor.close()
        recorded = 0
        for pair in pairs:
            target_id = int(pair["target_id"])
            account_id = int(pair["account_id"])
            insert_cursor = await db.execute(
                """
                INSERT OR IGNORE INTO bulk_join_group_attempts(task_id, target_id, account_id, status, error_code, error_message, started_at, completed_at)
                VALUES (?, ?, ?, 'success', 'ALREADY_JOINED', '已在群内，计入覆盖数', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
                """,
                (task_id, target_id, account_id),
            )
            inserted = int(insert_cursor.rowcount or 0) > 0
            await insert_cursor.close()
            if inserted:
                update_cursor = await db.execute(
                    """
                    UPDATE bulk_join_group_targets
                    SET success_count = success_count + 1,
                        status = CASE WHEN success_count + 1 >= target_count THEN 'success' ELSE status END,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE id = ? AND success_count < target_count
                    """,
                    (target_id,),
                )
                counted = int(update_cursor.rowcount or 0) > 0
                await update_cursor.close()
                if counted:
                    recorded += 1
                else:
                    await db.execute(
                        """
                        DELETE FROM bulk_join_group_attempts
                        WHERE task_id = ? AND target_id = ? AND account_id = ?
                          AND status = 'success' AND error_code = 'ALREADY_JOINED'
                        """,
                        (task_id, target_id, account_id),
                    )
        await db.commit()
    if recorded > 0:
        await _log_event("info", "bulk_join_preexisting_recorded", f"批量加群任务 {task_id} 已记录 {recorded} 个预存在的群成员关系", {"task_id": task_id, "recorded": recorded})
    return {"ok": True, "recorded": recorded}


async def run_bulk_join_groups_task(task_id: int) -> None:
    active_workers: dict[asyncio.Task, int] = {}
    try:
        await _release_stale_running_records(task_id)
        config = await fetch_bulk_join_groups_config(task_id)
        if not config:
            await _set_task_status(task_id, "error")
            return
        quota = await fetch_license_quota()
        concurrent_limit = int(quota.get("max_bulk_join_concurrent_accounts") or 0)
        daily_limit = int(quota.get("max_daily_bulk_join_attempts") or 0)
        config["_license_daily_attempt_limit"] = daily_limit
        restored_risk_blocks = await restore_relaxed_bulk_join_risk_blocks(task_id)
        if int(restored_risk_blocks.get("restored_accounts") or 0) > 0:
            await _log_event(
                "info",
                "bulk_join_risk_blocks_restored",
                f"批量加群任务 {task_id} 已按当前风控规则恢复可用账号",
                {"task_id": task_id, **restored_risk_blocks},
            )
        await _record_preexisting_memberships(task_id)
        max_concurrent = max(1, int(config.get("max_concurrent_accounts") or 5))
        if concurrent_limit > 0:
            max_concurrent = min(max_concurrent, concurrent_limit)
        while not await _is_task_stopped(task_id):
            if daily_limit > 0:
                async with aiosqlite.connect(DB_PATH) as db:
                    cursor = await db.execute(
                        "SELECT COUNT(*) FROM bulk_join_group_attempts WHERE date(created_at, 'localtime') = date('now', 'localtime')",
                    )
                    usage_row = await cursor.fetchone()
                    await cursor.close()
                used = int(usage_row[0] or 0) if usage_row else 0
                if used >= daily_limit:
                    await _log_event(
                        "warning",
                        "bulk_join_daily_license_limit_reached",
                        f"批量加群已达到当前套餐每日 {daily_limit} 次尝试上限，任务已暂停",
                        {"task_id": task_id, "used": used, "limit": daily_limit, "license_blocked": True},
                    )
                    await _set_task_status(task_id, "paused")
                    return
            if not await _has_unfinished_targets(task_id):
                if active_workers:
                    await asyncio.gather(*active_workers.keys(), return_exceptions=True)
                    active_workers.clear()
                await _set_task_status(task_id, "completed")
                return
            await restore_due_bulk_join_accounts(task_id)
            available_slots = max(0, max_concurrent - len(active_workers))
            account_ids = []
            if available_slots > 0:
                account_ids = await fetch_pending_bulk_join_account_ids(task_id, available_slots)
                for account_id in account_ids:
                    worker = asyncio.create_task(_run_account(task_id, account_id, config))
                    active_workers[worker] = account_id
            if not active_workers and not account_ids:
                await _log_event("warning", "bulk_join_no_available_accounts", f"批量加群任务 {task_id} 仍有未完成目标，但没有可用账号继续派发，停止任务派发", {"task_id": task_id, "reason": "NO_AVAILABLE_ACCOUNTS"})
                await finalize_unmet_bulk_join_targets(task_id)
                await _set_task_status(task_id, "completed")
                return
            if active_workers:
                done, _ = await asyncio.wait(active_workers.keys(), return_when=asyncio.FIRST_COMPLETED)
                for worker in done:
                    active_workers.pop(worker, None)
                    try:
                        worker.result()
                    except Exception:
                        pass
    except Exception as exc:
        await _log_event("error", "bulk_join_groups_task_error", f"批量加群任务 {task_id} 异常：{exc}", {"task_id": task_id, "error": str(exc)})
        await _set_task_status(task_id, "error")
    finally:
        if active_workers:
            for worker in active_workers:
                worker.cancel()
            await asyncio.gather(*active_workers.keys(), return_exceptions=True)
        RUNNING_BULK_JOIN_TASKS.pop(task_id, None)


async def start_bulk_join_groups_task(task_id: int) -> dict:
    if task_id in RUNNING_BULK_JOIN_TASKS:
        return {"ok": False, "message": "任务已在运行中"}
    RUNNING_BULK_JOIN_TASKS[task_id] = asyncio.create_task(run_bulk_join_groups_task(task_id))
    return {"ok": True, "message": "批量加群任务已启动"}


async def stop_bulk_join_groups_task(task_id: int) -> dict:
    task = RUNNING_BULK_JOIN_TASKS.pop(task_id, None)
    if task:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
    return {"ok": True, "message": "批量加群任务已停止"}
