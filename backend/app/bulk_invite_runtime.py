"""
批量邀请建群任务运行时
"""
from __future__ import annotations

import asyncio
import random
import time
from datetime import datetime, timedelta, timezone

from app.db import (
    DB_PATH,
    TELEGRAM_CLIENTS,
    _append_event_log,
    fetch_bulk_invite_config,
    fetch_assignment_contacts,
    fetch_pending_bulk_invite_assignments,
    fetch_next_pending_contact,
    reset_interrupted_contacts,
    _ensure_account_runtime_ready,
    cleanup_bulk_invite_admin,
    cleanup_bulk_invite_admins,
    fetch_bulk_invite_assignment_target_success,
    fetch_bulk_invite_assignment_wait_state,
    prepare_bulk_invite_accounts,
    prepare_bulk_invite_assignments,
    restore_due_bulk_invite_assignments,
    update_bulk_invite_contact_status,
    update_bulk_invite_assignment_status,
    update_customer_library_feedback,
)


# 全局运行中的任务
RUNNING_BULK_INVITE_TASKS: dict[int, asyncio.Task] = {}
BULK_INVITE_ACCOUNT_PREPARE_TIMEOUT_SECONDS = 300


def is_invite_target_restricted_result(result: dict) -> bool:
    error_code = str(result.get("error_code") or "").strip().upper()
    target_error_codes = {
        "USER_PRIVACY_RESTRICTED",
        "USER_NOT_MUTUAL_CONTACT",
        "USER_CHANNELS_TOO_MUCH",
        "CHAT_MEMBER_ADD_FAILED",
        "MISSING_INVITEE",
        "INVITE_UNCONFIRMED",
    }
    return error_code in target_error_codes


async def log_bulk_invite_event(
    *,
    task_id: int,
    account_id: int | None,
    status: str,
    message: str,
    contact: dict | None = None,
    result: dict | None = None,
    level: str | None = None,
    extra: dict | None = None,
) -> None:
    import aiosqlite

    result = result or {}
    contact = contact or {}
    resolved_level = level or {
        "success": "info",
        "skipped": "warning",
        "failed": "error",
        "floodwait": "warning",
        "error": "error",
        "permission_denied": "error",
    }.get(status, "info")
    target_identity = str(contact.get("target_identity") or contact.get("username") or contact.get("telegram_user_id") or "").strip()
    details = {
        "task_id": task_id,
        "account_id": account_id,
        "contact_id": contact.get("id"),
        "target_identity": target_identity,
        "telegram_user_id": contact.get("telegram_user_id"),
        "username": contact.get("username"),
        "status": status,
        "error_code": result.get("error_code", ""),
        "error_message": result.get("error_message", ""),
        "telegram_response_type": result.get("telegram_response_type", ""),
        "telegram_response": result.get("telegram_response", ""),
        "floodwait_until": result.get("floodwait_until", ""),
    }
    for key in (
        "original_target_identity",
        "target_user_id",
        "target_username",
        "resolved_user_id",
        "resolved_username",
        "resolved_display_name",
        "target_entity_type",
        "group_entity_type",
        "group_kind",
        "missing_invitees_count",
        "missing_invitees",
        "confirmed_in_group",
        "confirm_source",
        "confirm_attempts",
        "confirm_wait_seconds",
        "confirm_error",
    ):
        if key in result:
            details[key] = result.get(key)
    if extra:
        details.update(extra)
    async with aiosqlite.connect(DB_PATH) as db:
        await _append_event_log(
            db,
            level=resolved_level,
            event_type=f"bulk_invite_contact_{status}",
            message=message,
            details=details,
        )
        await db.commit()


async def _set_task_status(task_id: int, status: str) -> None:
    from app.db import DB_PATH
    import aiosqlite

    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE tasks SET status = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?", (status, task_id))
        await db.commit()


async def is_task_stopped(task_id: int) -> bool:
    """检查任务是否已停止"""
    from app.db import DB_PATH
    import aiosqlite
    
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            "SELECT status FROM tasks WHERE id = ?",
            (task_id,),
        )
        row = await cursor.fetchone()
        await cursor.close()
    
    if not row:
        return True
    
    status = str(row[0] or "").strip()
    return status in ("stopped", "paused", "completed", "error")


async def has_unfinished_bulk_invite_contacts(task_id: int) -> bool:
    from app.db import DB_PATH
    import aiosqlite

    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            """
            SELECT COUNT(*)
            FROM bulk_invite_contacts
            WHERE task_id = ? AND status IN ('pending', 'assigned', 'running')
            """,
            (task_id,),
        )
        count = int((await cursor.fetchone())[0] or 0)
        await cursor.close()
    return count > 0


async def run_bulk_invite_task(task_id: int, dry_run: bool = False) -> None:
    """
    运行批量邀请建群任务（改进版：实时获取模式 + 错峰启动）
    
    改进：
    - 任务启动时重置中断的联系人状态
    - 账号错峰启动（每3秒启动一个）
    - 实时获取联系人模式，无需复杂的预分配和轮换逻辑
    
    Args:
        task_id: 任务ID
        dry_run: 是否为干跑模式（不实际调用Telegram API）
    """
    try:
        # 1. 重置中断的联系人状态（任务恢复机制）
        print(f"[批量邀请] 任务 {task_id} 启动，检查中断状态...")
        reset_count = await reset_interrupted_contacts(task_id)
        if reset_count > 0:
            print(f"[批量邀请] 任务 {task_id} 恢复：重置了 {reset_count} 个中断的联系人")
        
        # 2. 获取任务配置
        config = await fetch_bulk_invite_config(task_id)
        if not config:
            print(f"[批量邀请] 任务 {task_id} 配置不存在")
            await _set_task_status(task_id, "error")
            return
        
        print(f"[批量邀请] 任务 {task_id} 开始执行，干跑模式: {dry_run}")
        target_kind = str(config.get("target_kind") or "group").strip().lower()
        
        # 3. 初始化账号分配记录
        assignment_result = await prepare_bulk_invite_assignments(task_id)
        if not assignment_result.get("ok"):
            print(f"[批量邀请] 任务 {task_id} 初始化失败: {assignment_result.get('message')}")
            await _set_task_status(task_id, "error")
            return
        
        print(f"[批量邀请] 任务 {task_id} 初始化：{assignment_result.get('total_accounts')} 个账号，{assignment_result.get('pending_contacts')} 个待邀请联系人")
        
        # 4. 账号准备好后立即启动邀请 worker；冷却期间保持任务运行并按检查间隔真实探测恢复。
        max_concurrent = int(config.get("max_concurrent_accounts") or 30)
        rotation_check_interval = max(1800, int(config.get("rotation_check_interval_seconds") or 1800))
        normal_target_success = max(1, int(config.get("invites_per_account") or 15))

        while True:
            if await is_task_stopped(task_id):
                print(f"[批量邀请] 任务 {task_id} 已停止，退出运行循环")
                return
            if not await has_unfinished_bulk_invite_contacts(task_id):
                print(f"[批量邀请] 任务 {task_id} 执行完成")
                await _set_task_status(task_id, "completed")
                return

            restored = await restore_due_bulk_invite_assignments(task_id, normal_target_success)
            if int(restored.get("restored") or 0) > 0:
                print(f"[批量邀请] 任务 {task_id} 恢复 {restored.get('restored')} 个冷却到期账号进入队列")

            if target_kind == "channel":
                pipeline_result = await run_channel_direct_add_pipeline(task_id, config, max_concurrent, dry_run)
            else:
                pipeline_result = await run_ready_account_pipeline(task_id, config, max_concurrent, dry_run)
            started_accounts = int(pipeline_result.get("started_accounts") or 0)
            failed_accounts = int(pipeline_result.get("failed_accounts") or 0)
            print(f"[批量邀请] 任务 {task_id} 执行账号管线结束：启动 {started_accounts} 个，异常 {failed_accounts} 个")

            if not await has_unfinished_bulk_invite_contacts(task_id):
                print(f"[批量邀请] 任务 {task_id} 执行完成")
                await _set_task_status(task_id, "completed")
                return

            wait_state = await fetch_bulk_invite_assignment_wait_state(task_id)
            pending_accounts = int(wait_state.get("pending_accounts") or 0)
            cooling_accounts = int(wait_state.get("cooling_accounts") or 0)
            if pending_accounts > 0:
                await asyncio.sleep(1)
                continue
            if cooling_accounts > 0:
                print(f"[批量邀请] 任务 {task_id} 暂无可用账号，{cooling_accounts} 个账号冷却中，{rotation_check_interval} 秒后真实检查")
                await sleep_until_next_rotation_check(task_id, rotation_check_interval)
                continue
            if started_accounts == 0 and failed_accounts > 0:
                print(f"[批量邀请] 任务 {task_id} 没有成功准备的账号")
                await _set_task_status(task_id, "error")
                return
            print(f"[批量邀请] 任务 {task_id} 无可用或冷却账号，但仍有待邀请联系人，停止任务")
            await _set_task_status(task_id, "stopped")
            return
        
    except Exception as exc:
        print(f"[批量邀请] 任务 {task_id} 执行异常: {exc}")
        import traceback
        traceback.print_exc()
        await _set_task_status(task_id, "error")
    finally:
        # 清理运行中的任务记录
        if task_id in RUNNING_BULK_INVITE_TASKS:
            del RUNNING_BULK_INVITE_TASKS[task_id]


async def sleep_until_next_rotation_check(task_id: int, seconds: int) -> None:
    deadline = time.monotonic() + max(1, int(seconds or 1))
    while time.monotonic() < deadline:
        if await is_task_stopped(task_id):
            return
        await asyncio.sleep(min(30, max(1, deadline - time.monotonic())))


async def run_ready_account_pipeline(task_id: int, config: dict, max_concurrent: int, dry_run: bool) -> dict:
    """Launch independent account chains with staggered starts and bounded concurrency."""
    assigned_ids = await fetch_pending_assignment_account_ids(task_id)
    if not assigned_ids:
        return {"ok": True, "started_accounts": 0, "failed_accounts": 0}

    active_workers: set[asyncio.Task] = set()
    started = 0
    failed = 0
    max_concurrent = max(1, int(max_concurrent or 50))
    launch_interval = max(0, int(config.get("join_interval_seconds") or 0))

    async def collect_finished(workers: set[asyncio.Task]) -> set[asyncio.Task]:
        nonlocal failed
        if not workers:
            return workers
        done, pending = await asyncio.wait(workers, return_when=asyncio.FIRST_COMPLETED)
        for worker in done:
            try:
                result = worker.result()
            except Exception as exc:
                failed += 1
                print(f"[批量邀请] 账号链条异常: {exc}")
                continue
            if isinstance(result, dict) and not result.get("ok", True):
                failed += 1
        return pending

    for account_id in assigned_ids:
        if await is_task_stopped(task_id):
            break
        while len(active_workers) >= max_concurrent:
            active_workers = await collect_finished(active_workers)

        print(f"[批量邀请] 账号 {account_id} 链条已投放，当前并发 {len(active_workers) + 1}/{max_concurrent}")
        active_workers.add(asyncio.create_task(run_account_chain(task_id, account_id, config, dry_run)))
        started += 1
        if launch_interval > 0 and account_id != assigned_ids[-1]:
            await asyncio.sleep(launch_interval)

    if active_workers:
        results = await asyncio.gather(*active_workers, return_exceptions=True)
        for result in results:
            if isinstance(result, Exception):
                failed += 1
                print(f"[批量邀请] 账号链条异常: {result}")
            elif isinstance(result, dict) and not result.get("ok", True):
                failed += 1
    return {"ok": True, "started_accounts": started, "failed_accounts": failed}


async def run_channel_direct_add_pipeline(task_id: int, config: dict, max_concurrent: int, dry_run: bool) -> dict:
    """Launch only active channel invite slots; keep the rest as a backup pool."""
    assigned_ids = await fetch_pending_assignment_account_ids(task_id)
    if not assigned_ids:
        return {"ok": True, "started_accounts": 0, "failed_accounts": 0}

    active_workers: set[asyncio.Task] = set()
    started = 0
    failed = 0
    max_concurrent = max(1, int(max_concurrent or 5))
    launch_interval = max(0, int(config.get("join_interval_seconds") or 0))

    async def collect_finished(workers: set[asyncio.Task]) -> set[asyncio.Task]:
        nonlocal failed
        if not workers:
            return workers
        done, pending = await asyncio.wait(workers, return_when=asyncio.FIRST_COMPLETED)
        for worker in done:
            try:
                result = worker.result()
            except Exception as exc:
                failed += 1
                print(f"[批量邀请] 频道邀请坑位异常: {exc}")
                continue
            if isinstance(result, dict) and not result.get("ok", True):
                failed += 1
        return pending

    for account_id in assigned_ids:
        if await is_task_stopped(task_id):
            break
        if not await has_unfinished_bulk_invite_contacts(task_id):
            break
        while len(active_workers) >= max_concurrent:
            active_workers = await collect_finished(active_workers)
            if await is_task_stopped(task_id) or not await has_unfinished_bulk_invite_contacts(task_id):
                break
        if await is_task_stopped(task_id) or not await has_unfinished_bulk_invite_contacts(task_id):
            break

        print(f"[批量邀请] 频道邀请坑位账号 {account_id} 已投放，当前坑位 {len(active_workers) + 1}/{max_concurrent}")
        active_workers.add(asyncio.create_task(run_account_chain(task_id, account_id, config, dry_run)))
        started += 1
        if launch_interval > 0 and account_id != assigned_ids[-1]:
            await asyncio.sleep(launch_interval)

    if active_workers:
        results = await asyncio.gather(*active_workers, return_exceptions=True)
        for result in results:
            if isinstance(result, Exception):
                failed += 1
                print(f"[批量邀请] 频道邀请坑位异常: {result}")
            elif isinstance(result, dict) and not result.get("ok", True):
                failed += 1
    return {"ok": True, "started_accounts": started, "failed_accounts": failed}


async def run_account_chain(task_id: int, account_id: int, config: dict, dry_run: bool) -> dict:
    """Prepare and run one account without blocking other accounts."""
    cleanup_admin_after_run = False
    try:
        if await is_task_stopped(task_id):
            return {"ok": False, "account_id": account_id, "message": "任务已停止"}
        await update_bulk_invite_assignment_status(task_id, account_id, "preparing")
        await log_bulk_invite_event(
            task_id=task_id,
            account_id=account_id,
            status="preparing",
            message=f"批量邀请执行账号 {account_id} 开始准备独立链条",
            result={"error_code": "", "error_message": ""},
        )

        prepare_result = await asyncio.wait_for(
            prepare_account_chain(task_id, account_id, config, dry_run),
            timeout=BULK_INVITE_ACCOUNT_PREPARE_TIMEOUT_SECONDS,
        )
        if not prepare_result.get("ok"):
            message = str(prepare_result.get("message") or "执行账号准备失败")
            if str(prepare_result.get("error_code") or "").upper() == "TARGET_RESOLVE_FLOODWAIT":
                floodwait_until = str(prepare_result.get("floodwait_until") or "")
                next_available_at = None
                try:
                    parsed_floodwait_until = datetime.fromisoformat(floodwait_until.replace("Z", "+00:00"))
                    next_available_at = parsed_floodwait_until.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
                except Exception:
                    next_available_at = None
                await update_bulk_invite_assignment_status(
                    task_id,
                    account_id,
                    "floodwait",
                    floodwait_until=floodwait_until,
                    next_available_at=next_available_at,
                    error_message=message,
                )
                await release_bulk_invite_assignment_contacts(task_id, account_id, message)
                await log_bulk_invite_event(
                    task_id=task_id,
                    account_id=account_id,
                    status="floodwait",
                    message=f"批量邀请执行账号 {account_id} 准备阶段解析目标限流：{message}",
                    result={
                        "error_code": "TARGET_RESOLVE_FLOODWAIT",
                        "error_message": message,
                        "floodwait_seconds": prepare_result.get("floodwait_seconds"),
                        "floodwait_until": floodwait_until,
                    },
                    extra={"prepare_result": prepare_result},
                )
                return {"ok": False, "account_id": account_id, "message": message, "error_code": "TARGET_RESOLVE_FLOODWAIT", "prepare_result": prepare_result}
            await update_bulk_invite_assignment_status(task_id, account_id, "error", error_message=message)
            await release_bulk_invite_assignment_contacts(task_id, account_id, message)
            await log_bulk_invite_event(
                task_id=task_id,
                account_id=account_id,
                status="error",
                message=f"批量邀请执行账号 {account_id} 准备失败：{message}",
                result={"error_code": str(prepare_result.get("error_code") or "ACCOUNT_PREPARE_FAILED"), "error_message": message},
                extra={"prepare_result": prepare_result},
            )
            return {"ok": False, "account_id": account_id, "message": message}
        cleanup_admin_after_run = bool(prepare_result.get("cleanup_admin_after_run"))

        print(f"[批量邀请] 账号 {account_id} 已准备完成，启动邀请 worker")
        await log_bulk_invite_event(
            task_id=task_id,
            account_id=account_id,
            status="running",
            message=f"批量邀请执行账号 {account_id} 准备完成，开始邀请",
            result={"error_code": "", "error_message": ""},
        )
        await run_account_assignment(task_id, account_id, config, dry_run, cleanup_admin_after_run=cleanup_admin_after_run)
        return {"ok": True, "account_id": account_id}
    except asyncio.TimeoutError:
        message = f"执行账号准备超时（超过 {BULK_INVITE_ACCOUNT_PREPARE_TIMEOUT_SECONDS} 秒）"
        await update_bulk_invite_assignment_status(task_id, account_id, "error", error_message=message)
        await release_bulk_invite_assignment_contacts(task_id, account_id, message)
        await log_bulk_invite_event(
            task_id=task_id,
            account_id=account_id,
            status="error",
            message=f"批量邀请执行账号 {account_id} 准备超时，已跳过该账号链条",
            result={"error_code": "ACCOUNT_PREPARE_TIMEOUT", "error_message": message},
        )
        return {"ok": False, "account_id": account_id, "message": message}
    except Exception as exc:
        message = str(exc).strip() or type(exc).__name__
        await update_bulk_invite_assignment_status(task_id, account_id, "error", error_message=message)
        await release_bulk_invite_assignment_contacts(task_id, account_id, message)
        await log_bulk_invite_event(
            task_id=task_id,
            account_id=account_id,
            status="error",
            message=f"批量邀请执行账号 {account_id} 链条异常：{message}",
            result={"error_code": "ACCOUNT_CHAIN_EXCEPTION", "error_message": message},
        )
        return {"ok": False, "account_id": account_id, "message": message}


async def prepare_account_chain(task_id: int, account_id: int, config: dict, dry_run: bool) -> dict:
    readiness = await prepare_single_bulk_invite_runtime_account(task_id, account_id)
    if not readiness.get("ok"):
        message = str(readiness.get("message") or "执行账号上线失败")
        return {"ok": False, "account_id": account_id, "message": message, "error_code": "ACCOUNT_NOT_READY"}

    target_kind = str(config.get("target_kind") or "group").strip().lower()
    if (target_kind == "channel" or config.get("enable_prepare_accounts", True)) and not dry_run:
        creator_account_id = int(config.get("creator_account_id") or 0)
        if creator_account_id > 0:
            creator_readiness = await _ensure_account_runtime_ready(creator_account_id, task_id=task_id, action="group_msg_active")
            if not creator_readiness.get("ok"):
                message = str(creator_readiness.get("message") or f"主控账号 {creator_account_id} 上线失败")
                return {"ok": False, "account_id": account_id, "message": f"主控账号 {creator_account_id} 未上线，{message}", "error_code": "CREATOR_ACCOUNT_NOT_READY"}
        prepare_result = await prepare_bulk_invite_accounts(task_id, account_ids=[account_id])
        if not prepare_result.get("ok"):
            message = str(prepare_result.get("message") or "执行账号准备失败")
            if str(prepare_result.get("error_code") or "").upper() == "TARGET_RESOLVE_FLOODWAIT":
                return {**prepare_result, "ok": False, "account_id": account_id, "message": message}
            return {"ok": False, "account_id": account_id, "message": message, "error_code": "ACCOUNT_PREPARE_FAILED", "prepare_result": prepare_result}
        return {"ok": True, "account_id": account_id, "cleanup_admin_after_run": should_cleanup_prepared_admin(config, account_id, prepare_result), "prepare_result": prepare_result}

    return {"ok": True, "account_id": account_id, "cleanup_admin_after_run": False}


def should_cleanup_prepared_admin(config: dict, account_id: int, prepare_result: dict) -> bool:
    if int(account_id or 0) <= 0:
        return False
    if int(config.get("creator_account_id") or 0) == int(account_id):
        return False
    admin_result = prepare_result.get("admin_result") or {}
    for item in admin_result.get("results", []) or []:
        if int(item.get("account_id") or 0) == int(account_id) and str(item.get("status") or "") == "success" and bool(item.get("temporary_admin")):
            return True
    return False


async def prepare_single_bulk_invite_runtime_account(task_id: int, account_id: int) -> dict:
    result = await _ensure_account_runtime_ready(account_id, task_id=task_id, action="group_msg_active")
    if result.get("ok"):
        return {"ok": True, "account_id": account_id}
    message = str(result.get("message") or "账号上线失败")
    await update_bulk_invite_assignment_status(task_id, account_id, "error", error_message=message)
    await release_bulk_invite_assignment_contacts(task_id, account_id, message)
    return {"ok": False, "account_id": account_id, "message": message}


async def prepare_bulk_invite_runtime_accounts(task_id: int, limit: int = 50) -> dict:
    """Bring only one concurrent batch online, replacing failed accounts with later candidates."""
    from app.db import DB_PATH
    import aiosqlite

    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute("SELECT 1 FROM tasks WHERE id = ?", (task_id,))
        row = await cursor.fetchone()
        await cursor.close()
    if not row:
        return {"ok": False, "message": "任务不存在"}

    assigned_ids = await fetch_pending_assignment_account_ids(task_id)
    if not assigned_ids:
        return {"ok": True, "ready_accounts": 0, "failed_accounts": 0, "ready_account_ids": [], "blocked_account_ids": []}

    target_count = max(1, int(limit or 50))
    ready_ids: list[int] = []
    failed = 0
    blocked_ids: set[int] = set()
    for account_id in assigned_ids:
        if len(ready_ids) >= target_count:
            break
        result = await _ensure_account_runtime_ready(account_id, task_id=task_id, action="group_msg_active")
        if result.get("ok"):
            ready_ids.append(account_id)
            continue
        failed += 1
        blocked_ids.add(account_id)
        message = str(result.get("message") or "账号上线失败")
        await update_bulk_invite_assignment_status(task_id, account_id, "error", error_message=message)
        await release_bulk_invite_assignment_contacts(task_id, account_id, message)

    print(f"[批量邀请] 任务 {task_id} 本批账号上线准备完成：可用 {len(ready_ids)}，异常 {failed}")
    if not ready_ids and failed > 0:
        return {"ok": False, "message": "本批候选账号均无法上线"}
    return {
        "ok": True,
        "ready_accounts": len(ready_ids),
        "failed_accounts": failed,
        "ready_account_ids": ready_ids,
        "blocked_account_ids": list(blocked_ids),
    }


async def fetch_pending_assignment_account_ids(task_id: int) -> list[int]:
    from app.db import DB_PATH
    import aiosqlite

    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            "SELECT account_id FROM bulk_invite_assignments WHERE task_id = ? AND status = 'pending' ORDER BY id ASC",
            (task_id,),
        )
        rows = await cursor.fetchall()
        await cursor.close()
    return [int(row[0] or 0) for row in rows if int(row[0] or 0) > 0]


async def release_bulk_invite_assignment_contacts(task_id: int, account_id: int, message: str) -> None:
    from app.db import DB_PATH
    import aiosqlite

    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            """
            UPDATE bulk_invite_contacts
            SET status = 'pending', assigned_account_id = NULL, error_code = 'ACCOUNT_NOT_READY', error_message = ?, updated_at = CURRENT_TIMESTAMP
            WHERE task_id = ? AND assigned_account_id = ? AND status IN ('assigned', 'running')
            """,
            (message, task_id, account_id),
        )
        released = cursor.rowcount
        await cursor.close()
        await db.commit()
    print(f"[批量邀请] 账号 {account_id} 上线失败，已释放 {released} 个联系人回待分配")


async def run_account_assignment(
    task_id: int,
    account_id: int,
    config: dict,
    dry_run: bool = False,
    *,
    cleanup_admin_after_run: bool = False,
) -> None:
    """
    执行单个账号的邀请任务（实时获取联系人模式）

    改进：
    - 实时从联系人池获取待邀请联系人
    - 以触发邀请次数作为每账号额度，成功/失败/跳过都会占用额度
    - 达到目标触发次数或触发风控时停止
    
    Args:
        task_id: 任务ID
        account_id: 账号ID
        config: 任务配置
        dry_run: 是否为干跑模式
    """
    try:
        # 1. 获取配置
        target_attempts = await fetch_bulk_invite_assignment_target_success(
            task_id,
            account_id,
            int(config.get("invites_per_account") or 15),
        )
        invite_interval = int(config.get("invite_interval_seconds") or 60)
        
        # 2. 更新分配状态为 running
        await update_bulk_invite_assignment_status(task_id, account_id, "running")
        
        print(f"[批量邀请] 账号 {account_id} 开始执行任务 {task_id}，目标触发邀请 {target_attempts} 次")
        
        # 3. 统计计数器
        success_count = 0
        failed_count = 0
        skipped_count = 0
        total_attempts = 0
        
        # 4. 循环：实时获取联系人并邀请，直到触发次数达标或触发异常
        while total_attempts < target_attempts:
            # 检查任务是否已停止
            if await is_task_stopped(task_id):
                print(f"[批量邀请] 任务 {task_id} 已停止，账号 {account_id} 退出")
                break
            
            # 5. 从联系人池实时获取一个待邀请联系人（原子操作）
            contact = await fetch_next_pending_contact(task_id, account_id)
            
            if not contact:
                # 联系人池空了
                print(f"[批量邀请] 账号 {account_id} 无更多联系人，实际触发 {total_attempts}/{target_attempts}，成功 {success_count}")
                break
            
            total_attempts += 1
            contact_id = contact["id"]
            target_identity = contact["target_identity"]
            
            # 6. 更新联系人状态为 running
            await update_bulk_invite_contact_status(contact_id, "running")
            
            try:
                if dry_run:
                    # 干跑模式：模拟邀请
                    print(f"[批量邀请] [干跑] 账号 {account_id} 邀请联系人 {target_identity}")
                    await asyncio.sleep(1)
                    
                    await update_bulk_invite_contact_status(
                        contact_id,
                        "success",
                        invited_by_account_id=account_id,
                    )
                    success_count += 1
                    await log_bulk_invite_event(
                        task_id=task_id,
                        account_id=account_id,
                        status="success",
                        message=f"批量邀请成功：账号 {account_id} 已邀请 {target_identity}",
                        contact=contact,
                        result={"error_code": "", "error_message": "干跑模式模拟成功"},
                        extra={"dry_run": True, "success_count": success_count, "target_success_count": target_attempts, "target_attempts": target_attempts},
                    )
                    print(f"[批量邀请] 账号 {account_id} 成功，触发 {total_attempts}/{target_attempts}，成功 {success_count}")
                else:
                    # 7. 真实邀请
                    result = await invite_user_to_group(
                        task_id,
                        account_id,
                        contact,
                        config,
                    )
                    
                    if result["status"] == "success":
                        # 成功：计入成功数
                        target_action = "订阅频道" if str(result.get("group_kind") or "") == "channel" else "入群"
                        await update_bulk_invite_contact_status(
                            contact_id,
                            "success",
                            invited_by_account_id=account_id,
                        )
                        await update_customer_library_feedback(
                            feedback_type="invite",
                            allowed=True,
                            reason=result.get("error_message", "") or "邀请成功",
                            telegram_user_id=str(contact.get("telegram_user_id") or ""),
                            username=str(contact.get("username") or ""),
                            customer_id=int(contact.get("source_id") or 0) if str(contact.get("source") or "") == "customers" else None,
                            contact_id=int(contact.get("source_id") or 0) if str(contact.get("source") or "") == "contacts" else None,
                        )
                        success_count += 1
                        await log_bulk_invite_event(
                            task_id=task_id,
                            account_id=account_id,
                            status="success",
                            message=f"批量邀请成功：账号 {account_id} 已邀请 {target_identity} {target_action}",
                            contact=contact,
                            result=result,
                            extra={"success_count": success_count, "target_success_count": target_attempts, "target_attempts": target_attempts, "attempt": total_attempts},
                        )
                        print(f"[批量邀请] 账号 {account_id} 成功邀请 {target_identity}，触发 {total_attempts}/{target_attempts}，成功 {success_count}")
                        
                    elif result["status"] == "skipped":
                        # 跳过仍占用本账号的一次触发额度。
                        target_action = "订阅频道" if str(result.get("group_kind") or "") == "channel" else "入群"
                        await update_bulk_invite_contact_status(
                            contact_id,
                            "skipped",
                            error_code=result.get("error_code", ""),
                            error_message=result.get("error_message", ""),
                        )
                        if is_invite_target_restricted_result(result):
                            await update_customer_library_feedback(
                                feedback_type="invite",
                                allowed=False,
                                reason=result.get("error_message", "") or result.get("error_code", ""),
                                telegram_user_id=str(contact.get("telegram_user_id") or ""),
                                username=str(contact.get("username") or ""),
                                customer_id=int(contact.get("source_id") or 0) if str(contact.get("source") or "") == "customers" else None,
                                contact_id=int(contact.get("source_id") or 0) if str(contact.get("source") or "") == "contacts" else None,
                            )
                        skipped_count += 1
                        await log_bulk_invite_event(
                            task_id=task_id,
                            account_id=account_id,
                            status="skipped",
                            message=f"批量邀请跳过：账号 {account_id} 跳过 {target_identity} {target_action}，原因：{result.get('error_message', '')}",
                            contact=contact,
                            result=result,
                            extra={"skipped_count": skipped_count, "target_success_count": target_attempts, "target_attempts": target_attempts, "attempt": total_attempts},
                        )
                        print(f"[批量邀请] 账号 {account_id} 跳过 {target_identity}: {result.get('error_message', '')}")
                        
                    elif result["status"] == "floodwait":
                        # 风控：立即停止账号
                        target_action = "订阅频道" if str(result.get("group_kind") or "") == "channel" else "入群"
                        is_channel_target = str(config.get("target_kind") or "").strip().lower() == "channel"
                        is_peer_flood = str(result.get("error_code") or "").upper() == "PEER_FLOOD"
                        await update_bulk_invite_contact_status(
                            contact_id,
                            "pending" if (is_channel_target or is_peer_flood) else "floodwait",
                            error_code="PEER_FLOOD" if is_peer_flood else "FLOOD_WAIT",
                            error_message=result.get("error_message", ""),
                        )
                        
                        floodwait_until = result.get("floodwait_until", "")
                        rotation_check_interval = max(1800, int(config.get("rotation_check_interval_seconds") or 1800))
                        next_available_at = None
                        if bool(config.get("enable_account_rotation", True)):
                            if is_peer_flood:
                                cooldown_hours = max(0, int(config.get("account_cooldown_hours") or 6))
                                if not is_channel_target and cooldown_hours > 0:
                                    next_available_at = (datetime.now(timezone.utc) + timedelta(hours=cooldown_hours)).strftime("%Y-%m-%d %H:%M:%S")
                            else:
                                try:
                                    parsed_floodwait_until = datetime.fromisoformat(str(floodwait_until).replace("Z", "+00:00"))
                                    next_available_at = parsed_floodwait_until.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
                                except Exception:
                                    next_available_at = (datetime.now(timezone.utc) + timedelta(seconds=rotation_check_interval)).strftime("%Y-%m-%d %H:%M:%S")
                        await log_bulk_invite_event(
                            task_id=task_id,
                            account_id=account_id,
                            status="floodwait",
                            message=f"批量邀请限流：账号 {account_id} 邀请 {target_identity} {target_action}时触发限制，返回：{result.get('error_message', '')}",
                            contact=contact,
                            result=result,
                            extra={"success_count": success_count, "skipped_count": skipped_count, "target_success_count": target_attempts, "target_attempts": target_attempts, "attempt": total_attempts},
                        )
                        await update_bulk_invite_assignment_status(
                            task_id,
                            account_id,
                            "floodwait",
                            success_count=success_count,
                            failed_count=failed_count,
                            skipped_count=skipped_count,
                            actual_attempts=total_attempts,
                            target_success_count=target_attempts,
                            floodwait_until=floodwait_until,
                            next_available_at=next_available_at,
                            error_message=result.get("error_message", ""),
                        )
                        
                        print(f"[批量邀请] 账号 {account_id} 触发风控，停止执行（触发 {total_attempts}/{target_attempts}，成功 {success_count}）")
                        return

                    elif result["status"] == "permission_denied":
                        target_action = "订阅频道" if str(result.get("group_kind") or "") == "channel" else "入群"
                        message = str(result.get("error_message") or "执行账号缺少目标邀请权限")
                        await update_bulk_invite_contact_status(
                            contact_id,
                            "pending",
                            error_code=result.get("error_code", "PERMISSION_DENIED"),
                            error_message=message,
                        )
                        await update_bulk_invite_assignment_status(
                            task_id,
                            account_id,
                            "error",
                            success_count=success_count,
                            failed_count=failed_count,
                            skipped_count=skipped_count,
                            actual_attempts=total_attempts,
                            target_success_count=target_attempts,
                            error_message=message,
                        )
                        await log_bulk_invite_event(
                            task_id=task_id,
                            account_id=account_id,
                            status="error",
                            message=f"批量邀请权限不足：账号 {account_id} 无法邀请 {target_identity} {target_action}，原因：{message}",
                            contact=contact,
                            result=result,
                            extra={"success_count": success_count, "skipped_count": skipped_count, "target_success_count": target_attempts, "target_attempts": target_attempts, "attempt": total_attempts},
                        )
                        print(f"[批量邀请] 账号 {account_id} 权限不足，停止执行：{message}")
                        return

                    elif result["status"] == "channel_limit_reached":
                        message = str(result.get("error_message") or "频道主动添加人数额度已达上限")
                        await update_bulk_invite_contact_status(
                            contact_id,
                            "pending",
                            error_code=result.get("error_code", "CHANNEL_DIRECT_ADD_LIMIT_REACHED"),
                            error_message=message,
                        )
                        await update_bulk_invite_assignment_status(
                            task_id,
                            account_id,
                            "completed",
                            success_count=success_count,
                            failed_count=failed_count,
                            skipped_count=skipped_count,
                            actual_attempts=total_attempts,
                            target_success_count=target_attempts,
                        )
                        await log_bulk_invite_event(
                            task_id=task_id,
                            account_id=account_id,
                            status="permission_denied",
                            message=f"批量邀请停止：频道主动添加额度到顶，账号 {account_id} 无法继续邀请 {target_identity}，原因：{message}",
                            contact=contact,
                            result=result,
                            extra={"success_count": success_count, "skipped_count": skipped_count, "target_success_count": target_attempts, "target_attempts": target_attempts, "attempt": total_attempts, "stop_reason": "channel_direct_add_limit_reached"},
                        )
                        await _set_task_status(task_id, "stopped")
                        print(f"[批量邀请] 频道主动添加额度到顶，任务 {task_id} 已停止：{message}")
                        return
                         
                    else:
                        # 失败仍占用本账号的一次触发额度。
                        target_action = "订阅频道" if str(result.get("group_kind") or "") == "channel" else "入群"
                        await update_bulk_invite_contact_status(
                            contact_id,
                            "failed",
                            error_code=result.get("error_code", ""),
                            error_message=result.get("error_message", ""),
                        )
                        if is_invite_target_restricted_result(result):
                            await update_customer_library_feedback(
                                feedback_type="invite",
                                allowed=False,
                                reason=result.get("error_message", "") or result.get("error_code", ""),
                                telegram_user_id=str(contact.get("telegram_user_id") or ""),
                                username=str(contact.get("username") or ""),
                                customer_id=int(contact.get("source_id") or 0) if str(contact.get("source") or "") == "customers" else None,
                                contact_id=int(contact.get("source_id") or 0) if str(contact.get("source") or "") == "contacts" else None,
                            )
                        failed_count += 1
                        await log_bulk_invite_event(
                            task_id=task_id,
                            account_id=account_id,
                            status="failed",
                            message=f"批量邀请失败：账号 {account_id} 邀请 {target_identity} {target_action}失败，返回：{result.get('error_message', '')}",
                            contact=contact,
                            result=result,
                            extra={"failed_count": failed_count, "target_success_count": target_attempts, "target_attempts": target_attempts, "attempt": total_attempts},
                        )
                        print(f"[批量邀请] 账号 {account_id} 失败 {target_identity}: {result.get('error_message', '')}")
                
                # 8. 检查是否达标（提前退出优化）
                if total_attempts >= target_attempts:
                    print(f"[批量邀请] 账号 {account_id} 触发次数达标！触发 {total_attempts}/{target_attempts}，成功 {success_count}")
                    break
                
                # 9. 邀请间隔（抖动）
                if total_attempts < target_attempts:
                    jitter = random.uniform(-20, 40)
                    sleep_time = max(1, invite_interval + jitter)
                    await asyncio.sleep(sleep_time)
                
            except Exception as exc:
                print(f"[批量邀请] 账号 {account_id} 邀请联系人 {target_identity} 异常: {exc}")
                await update_bulk_invite_contact_status(
                    contact_id,
                    "failed",
                    error_code="EXCEPTION",
                    error_message=str(exc),
                )
                failed_count += 1
                await log_bulk_invite_event(
                    task_id=task_id,
                    account_id=account_id,
                    status="failed",
                    message=f"批量邀请异常：账号 {account_id} 邀请 {target_identity} 异常，返回：{exc}",
                    contact=contact,
                    result={"error_code": "EXCEPTION", "error_message": str(exc)},
                    extra={"failed_count": failed_count, "target_success_count": target_attempts, "target_attempts": target_attempts, "attempt": total_attempts},
                )
        
        # 10. 计算冷却时间（账号轮换模式）
        cooldown_hours = max(0, int(config.get("account_cooldown_hours") or 6))
        next_available_at = None
        target_kind = str(config.get("target_kind") or "group").strip().lower()
        if target_kind != "channel" and bool(config.get("enable_account_rotation", True)) and cooldown_hours > 0:
            next_available_at = (datetime.now(timezone.utc) + timedelta(hours=cooldown_hours)).strftime("%Y-%m-%d %H:%M:%S")
        
        # 11. 更新账号分配状态为 completed
        await update_bulk_invite_assignment_status(
            task_id,
            account_id,
            "completed",
            success_count=success_count,
            failed_count=failed_count,
            skipped_count=skipped_count,
            actual_attempts=total_attempts,
            target_success_count=target_attempts,
            next_available_at=next_available_at,
        )
        
        # 12. 输出总结
        if total_attempts < target_attempts:
            print(f"[批量邀请] 账号 {account_id} 完成（未达标）：触发 {total_attempts}/{target_attempts}，成功 {success_count}，失败 {failed_count}，跳过 {skipped_count}")
        else:
            print(f"[批量邀请] 账号 {account_id} 完成（达标）：触发 {total_attempts}/{target_attempts}，成功 {success_count}，失败 {failed_count}，跳过 {skipped_count}")
        
    except Exception as exc:
        print(f"[批量邀请] 账号 {account_id} 执行任务 {task_id} 异常: {exc}")
        await update_bulk_invite_assignment_status(
            task_id,
            account_id,
            "error",
            error_message=str(exc),
        )
    finally:
        if cleanup_admin_after_run and not dry_run:
            cleanup_result = await cleanup_bulk_invite_admin(task_id, account_id)
            if cleanup_result.get("ok"):
                await log_bulk_invite_event(
                    task_id=task_id,
                    account_id=account_id,
                    status="admin_cleanup_success",
                    message=f"批量邀请执行账号 {account_id} 已清理临时管理员权限",
                    result={"error_code": "", "error_message": str(cleanup_result.get("message") or "")},
                    extra={"admin_cleanup": True},
                )
            else:
                message = str(cleanup_result.get("message") or "临时管理员权限清理失败")
                await log_bulk_invite_event(
                    task_id=task_id,
                    account_id=account_id,
                    status="error",
                    message=f"批量邀请执行账号 {account_id} 清理临时管理员权限失败：{message}",
                    result={"error_code": "ADMIN_CLEANUP_FAILED", "error_message": message},
                    extra={"admin_cleanup": True},
                )


async def invite_user_to_group(
    task_id: int,
    account_id: int,
    contact: dict,
    config: dict,
) -> dict:
    """
    邀请用户入群（真实 Telegram 邀请）
    
    Args:
        task_id: 任务ID
        account_id: 账号ID
        contact: 联系人信息
        config: 任务配置
    
    Returns:
        dict: {"status": "success|failed|skipped|floodwait", "error_code": "", "error_message": "", "floodwait_until": ""}
    """
    def target_action_text(group_kind: str, success: bool = False) -> str:
        if group_kind == "channel":
            return "订阅频道" if success else "订阅频道"
        return "入群" if success else "入群"

    def target_container_text(group_kind: str) -> str:
        return "频道" if group_kind == "channel" else "群"

    def base_result_details(group_entity=None, user_entity=None) -> dict:
        group_kind = "unknown"
        original_target_identity = str(contact.get("target_identity") or contact.get("username") or contact.get("telegram_user_id") or "").strip()
        resolved_user_id = getattr(user_entity, "user_id", None) or getattr(user_entity, "id", None) or ""
        resolved_username = str(getattr(user_entity, "username", "") or contact.get("resolved_username") or contact.get("username") or "").strip()
        resolved_name_parts = [
            str(getattr(user_entity, "first_name", "") or "").strip(),
            str(getattr(user_entity, "last_name", "") or "").strip(),
        ]
        resolved_display_name = " ".join(part for part in resolved_name_parts if part).strip() or str(contact.get("display_name") or "").strip()
        if group_entity is not None:
            if bool(getattr(group_entity, "broadcast", False)) and not bool(getattr(group_entity, "megagroup", False) or getattr(group_entity, "gigagroup", False)):
                group_kind = "channel"
            elif bool(getattr(group_entity, "gigagroup", False)):
                group_kind = "gigagroup"
            elif bool(getattr(group_entity, "megagroup", False)):
                group_kind = "megagroup"
            elif type(group_entity).__name__ == "Chat":
                group_kind = "chat"
            else:
                group_kind = "other"
        return {
            "original_target_identity": original_target_identity,
            "target_user_id": resolved_user_id,
            "target_username": resolved_username or original_target_identity,
            "resolved_user_id": resolved_user_id,
            "resolved_username": resolved_username,
            "resolved_display_name": resolved_display_name,
            "target_entity_type": type(user_entity).__name__ if user_entity is not None else "",
            "group_entity_type": type(group_entity).__name__ if group_entity is not None else "",
            "group_kind": group_kind,
        }

    def extract_missing_invitees(response) -> list[dict]:
        items = []
        for invitee in getattr(response, "missing_invitees", []) or []:
            items.append({
                "user_id": getattr(invitee, "user_id", None) or "",
                "premium_would_allow_invite": bool(getattr(invitee, "premium_would_allow_invite", False)),
                "premium_required_for_pm": bool(getattr(invitee, "premium_required_for_pm", False)),
            })
        return items

    def has_missing_invitees(missing_invitees: list[dict]) -> bool:
        return bool(missing_invitees)

    def response_confirms_added_user(response, user_entity) -> bool:
        target_user_id = getattr(user_entity, "user_id", None) or getattr(user_entity, "id", None)
        if not target_user_id:
            return False
        target_user_id = int(target_user_id)
        updates_obj = getattr(response, "updates", None)
        updates = getattr(updates_obj, "updates", []) or []
        for update in updates:
            message = getattr(update, "message", None)
            action = getattr(message, "action", None)
            action_name = type(action).__name__ if action is not None else ""
            if action_name in {"MessageActionChatAddUser", "MessageActionChatJoinedByRequest"}:
                user_ids = [int(item) for item in (getattr(action, "users", []) or []) if str(item).lstrip("-").isdigit()]
                if target_user_id in user_ids:
                    return True
        return False

    async def confirm_user_in_group(client, group_entity, user_entity) -> dict:
        from telethon.tl.functions.channels import GetParticipantRequest
        from telethon.tl.functions.messages import GetFullChatRequest
        from telethon.tl.types import Channel
        from telethon.tl.types import Chat

        target_user_id = getattr(user_entity, "user_id", None) or getattr(user_entity, "id", None)
        waits = (2, 3, 5)
        waited = 0
        last_error = ""
        for attempt, wait_seconds in enumerate(waits, start=1):
            await asyncio.sleep(wait_seconds)
            waited += wait_seconds
            try:
                if isinstance(group_entity, Channel):
                    await client(GetParticipantRequest(channel=group_entity, participant=user_entity))
                    return {"confirmed": True, "attempts": attempt, "waited": waited, "error": ""}
                if isinstance(group_entity, Chat):
                    full = await client(GetFullChatRequest(group_entity.id))
                    participants = getattr(getattr(full, "full_chat", None), "participants", None)
                    participant_rows = getattr(participants, "participants", []) or []
                    if target_user_id and any(str(getattr(row, "user_id", "")) == str(target_user_id) for row in participant_rows):
                        return {"confirmed": True, "attempts": attempt, "waited": waited, "error": ""}
                    last_error = "目标用户未出现在普通群成员列表"
            except Exception as exc:
                last_error = str(exc).strip() or type(exc).__name__
        return {"confirmed": False, "attempts": len(waits), "waited": waited, "error": last_error}

    try:
        # 1. 获取 Telegram 客户端
        client = TELEGRAM_CLIENTS.get(account_id)
        if not client:
            return {
                "status": "failed",
                "error_code": "CLIENT_NOT_FOUND",
                "error_message": f"账号 {account_id} 客户端未连接",
            }
        
        if not client.is_connected():
            return {
                "status": "failed",
                "error_code": "CLIENT_NOT_CONNECTED",
                "error_message": f"账号 {account_id} 未连接",
            }
        
        # 2. 解析目标群
        group_link = str(config.get("group_link") or "").strip()
        if not group_link:
            return {
                "status": "failed",
                "error_code": "INVALID_GROUP_LINK",
                "error_message": "目标群/频道链接为空",
            }
        
        try:
            group_entity = await client.get_entity(group_link)
        except Exception as exc:
            return {
                "status": "failed",
                "error_code": "GROUP_NOT_FOUND",
                "error_message": f"无法解析目标群: {exc}",
            }
        from telethon.tl.types import Channel
        from telethon.tl.types import Chat
        group_details = base_result_details(group_entity=group_entity)
        if not isinstance(group_entity, (Channel, Chat)):
            return {
                "status": "failed",
                "error_code": "UNSUPPORTED_GROUP_TYPE",
                "error_message": f"不支持的目标类型: {type(group_entity).__name__}",
                **group_details,
            }

        raw_username = str(contact.get("username") or "").strip()
        if raw_username.lower() in {"none", "null"}:
            raw_username = ""
        raw_target_identity = str(contact.get("target_identity") or contact.get("telegram_user_id") or "").strip().lstrip("@")
        if not raw_username and raw_target_identity.isdigit():
            action_text = target_action_text(str(group_details.get("group_kind") or ""))
            return {
                "status": "skipped",
                "error_code": "NO_USERNAME_CONTACT_SKIPPED",
                "error_message": f"联系人没有用户名，无法确认{action_text}，已按任务策略跳过",
                **group_details,
            }
        
        # 3. 解析用户实体
        user_entity_result = await resolve_user_entity(client, contact)
        if isinstance(user_entity_result, dict):
            return {
                "status": "skipped",
                "error_code": str(user_entity_result.get("error_code") or "USER_NOT_RESOLVED"),
                "error_message": str(user_entity_result.get("error_message") or "无法解析用户实体"),
                **group_details,
                **{key: value for key, value in user_entity_result.items() if key not in {"ok", "error_code", "error_message"}},
            }
        user_entity = user_entity_result
        if not user_entity:
            return {
                "status": "skipped",
                "error_code": "USER_NOT_RESOLVED",
                "error_message": "无法解析用户实体（缺少 username 或 access_hash）",
                **group_details,
            }
        result_details = base_result_details(group_entity=group_entity, user_entity=user_entity)
        group_kind = str(result_details.get("group_kind") or "")
        action_text = target_action_text(group_kind, success=True)
        container_text = target_container_text(group_kind)
        
        # 4. 调用 Telegram API 邀请用户
        from telethon.tl.functions.channels import InviteToChannelRequest
        from telethon.tl.functions.messages import AddChatUserRequest
        from telethon.errors import (
            FloodWaitError,
            UserPrivacyRestrictedError,
            UserNotMutualContactError,
            UserAlreadyParticipantError,
            ChatAdminRequiredError,
            UserChannelsTooMuchError,
            PeerFloodError,
            UserIdInvalidError,
        )
        
        async def send_invite_request(invitee):
            if isinstance(group_entity, Chat):
                return await client(AddChatUserRequest(
                    chat_id=group_entity.id,
                    user_id=invitee,
                    fwd_limit=10,
                ))
            return await client(InviteToChannelRequest(
                channel=group_entity,
                users=[invitee]
            ))

        try:
            try:
                response = await send_invite_request(user_entity)
            except UserIdInvalidError as exc:
                fallback_identity = str(contact.get("username") or contact.get("target_identity") or contact.get("telegram_user_id") or "").strip().lstrip("@")
                try:
                    fallback_user = await client.get_input_entity(int(fallback_identity) if fallback_identity.isdigit() else fallback_identity)
                except Exception as fallback_exc:
                    return {
                        "status": "skipped",
                        "error_code": "ACCESS_HASH_INVALID_FOR_ACCOUNT",
                        "error_message": f"当前账号无法使用该用户ID/access_hash解析目标用户: {fallback_exc}",
                        "confirm_error": str(exc),
                        **result_details,
                    }
                user_entity = fallback_user
                result_details = base_result_details(group_entity=group_entity, user_entity=user_entity)
                response = await send_invite_request(user_entity)

            missing_invitees = extract_missing_invitees(response)
            if has_missing_invitees(missing_invitees):
                return {
                    "status": "skipped",
                    "error_code": "MISSING_INVITEE",
                    "error_message": f"Telegram 返回 missing_invitees，本次未直接邀请{action_text}",
                    "telegram_response_type": type(response).__name__,
                    "telegram_response": str(response)[:1000],
                    "missing_invitees_count": len(missing_invitees),
                    "missing_invitees": missing_invitees,
                    "confirmed_in_group": False,
                    **result_details,
                }

            if response_confirms_added_user(response, user_entity):
                return {
                    "status": "success",
                    "error_code": "",
                    "error_message": f"Telegram 返回加人服务消息，已确认目标用户{action_text}",
                    "telegram_response_type": type(response).__name__,
                    "telegram_response": str(response)[:1000],
                    "missing_invitees_count": 0,
                    "missing_invitees": [],
                    "confirmed_in_group": True,
                    "confirm_source": "telegram_update_add_user",
                    "confirm_attempts": 0,
                    "confirm_wait_seconds": 0,
                    "confirm_error": "",
                    **result_details,
                }

            confirmation = await confirm_user_in_group(client, group_entity, user_entity)
            if not confirmation.get("confirmed"):
                return {
                    "status": "failed",
                    "error_code": "INVITE_UNCONFIRMED",
                    "error_message": f"Telegram API 返回邀请结果，但10秒内未确认目标用户{action_text}",
                    "telegram_response_type": type(response).__name__,
                    "telegram_response": str(response)[:1000],
                    "missing_invitees_count": len(missing_invitees),
                    "missing_invitees": missing_invitees,
                    "confirmed_in_group": False,
                    "confirm_attempts": confirmation.get("attempts", 0),
                    "confirm_wait_seconds": confirmation.get("waited", 0),
                    "confirm_error": confirmation.get("error", ""),
                    **result_details,
                }

            return {
                "status": "success",
                "error_code": "",
                "error_message": f"Telegram API 返回成功，且已确认目标用户{action_text}",
                "telegram_response_type": type(response).__name__,
                "telegram_response": str(response)[:1000],
                "missing_invitees_count": len(missing_invitees),
                "missing_invitees": missing_invitees,
                "confirmed_in_group": True,
                "confirm_source": "participant_check",
                "confirm_attempts": confirmation.get("attempts", 0),
                "confirm_wait_seconds": confirmation.get("waited", 0),
                "confirm_error": "",
                **result_details,
            }
            
        except FloodWaitError as exc:
            # FloodWait 错误：需要等待指定秒数
            wait_seconds = exc.seconds
            floodwait_until = datetime.now(timezone.utc).timestamp() + wait_seconds
            floodwait_until_str = datetime.fromtimestamp(floodwait_until, tz=timezone.utc).isoformat()
            
            return {
                "status": "floodwait",
                "error_code": "FLOOD_WAIT",
                "error_message": f"触发限流，需等待 {wait_seconds} 秒",
                "floodwait_until": floodwait_until_str,
                **result_details,
            }
        
        except UserPrivacyRestrictedError:
            return {
                "status": "skipped",
                "error_code": "USER_PRIVACY_RESTRICTED",
                "error_message": "用户隐私设置不允许被邀请",
                **result_details,
            }
        
        except UserNotMutualContactError:
            return {
                "status": "skipped",
                "error_code": "USER_NOT_MUTUAL_CONTACT",
                "error_message": "用户不是互联联系人",
                **result_details,
            }
        
        except UserAlreadyParticipantError:
            return {
                "status": "skipped",
                "error_code": "USER_ALREADY_PARTICIPANT",
                "error_message": f"用户已在{container_text}内",
                "confirmed_in_group": True,
                **result_details,
            }
        
        except ChatAdminRequiredError:
            return {
                "status": "permission_denied",
                "error_code": "CHAT_ADMIN_REQUIRED",
                "error_message": f"权限不足：执行账号不是{container_text}管理员或缺少添加订阅者权限",
                **result_details,
            }
        
        except UserChannelsTooMuchError:
            return {
                "status": "skipped",
                "error_code": "USER_CHANNELS_TOO_MUCH",
                "error_message": "用户加入的群组/频道数量已达上限",
                **result_details,
            }
        
        except PeerFloodError:
            # 风控：Peer Flood
            return {
                "status": "floodwait",
                "error_code": "PEER_FLOOD",
                "error_message": "账号触发 Peer Flood 限制",
                **result_details,
            }
        
        except Exception as exc:
            error_code = type(exc).__name__
            error_text = str(exc)
            upper_text = f"{error_code} {error_text}".upper()
            limited_markers = (
                "FLOOD",
                "PEER_FLOOD",
                "FLOOD_WAIT",
                "USER_RESTRICTED",
                "USER_BANNED",
            )
            if "CHAT_ADMIN_REQUIRED" in upper_text:
                return {
                    "status": "permission_denied",
                    "error_code": error_code,
                    "error_message": f"权限不足：执行账号不是{container_text}管理员或缺少添加订阅者权限 ({exc})",
                    **result_details,
                }
            if group_kind == "channel" and (
                "USERS_TOO_MUCH" in upper_text
                or "MAXIMUM NUMBER OF USERS HAS BEEN EXCEEDED" in upper_text
                or "TOO MANY USERS" in upper_text
            ):
                return {
                    "status": "channel_limit_reached",
                    "error_code": error_code,
                    "error_message": f"频道主动添加人数额度已达上限: {exc}",
                    **result_details,
                }
            if "CHAT_MEMBER_ADD_FAILED" in upper_text:
                return {
                    "status": "skipped",
                    "error_code": "CHAT_MEMBER_ADD_FAILED",
                    "error_message": f"Telegram 拒绝直接邀请该用户{action_text}，可能是对方隐私限制、账号状态限制或频道不允许主动添加: {exc}",
                    **result_details,
                }
            if any(marker in upper_text for marker in limited_markers):
                return {
                    "status": "floodwait",
                    "error_code": error_code,
                    "error_message": f"账号邀请受限: {exc}",
                    **result_details,
                }
            return {
                "status": "failed",
                "error_code": error_code,
                "error_message": f"邀请失败: {exc}",
                **result_details,
            }
    
    except Exception as exc:
        return {
            "status": "failed",
            "error_code": "EXCEPTION",
            "error_message": f"邀请异常: {exc}",
        }


async def resolve_user_entity(client, contact: dict):
    """
    解析用户实体
    
    优先级：
    1. username
    2. telegram_user_id + access_hash
    3. 纯数字 ID
    4. target_identity 字符串
    
    Returns:
        用户实体或 None
    """
    from telethon.tl.functions.contacts import ResolveUsernameRequest
    from telethon.tl.types import InputUser

    async def resolve_current_username(raw_username: str):
        username = str(raw_username or "").strip().lstrip("@")
        if not username:
            return None
        try:
            resolved = await client(ResolveUsernameRequest(username))
        except Exception as exc:
            return {
                "ok": False,
                "error_code": type(exc).__name__,
                "error_message": f"当前用户名无法解析: @{username} ({exc})",
                "original_target_identity": username,
                "resolved_username": "",
                "resolved_user_id": "",
            }
        users = getattr(resolved, "users", []) or []
        user = users[0] if users else None
        if not user:
            return {
                "ok": False,
                "error_code": "USERNAME_NOT_OCCUPIED",
                "error_message": f"当前用户名不存在: @{username}",
                "original_target_identity": username,
                "resolved_username": "",
                "resolved_user_id": "",
            }
        resolved_username = str(getattr(user, "username", "") or "").strip()
        if resolved_username.lower() != username.lower():
            return {
                "ok": False,
                "error_code": "USERNAME_MISMATCH_OR_STALE_CACHE",
                "error_message": f"当前用户名解析不一致: 输入 @{username}，解析为 @{resolved_username or '-'}",
                "original_target_identity": username,
                "resolved_username": resolved_username,
                "resolved_user_id": getattr(user, "id", None) or "",
            }
        return user

    # 1. 优先使用当前 username 解析，避免 session 旧缓存。
    username = str(contact.get("username") or "").strip().lstrip("@")
    if username:
        return await resolve_current_username(username)
    
    # 2. 使用 telegram_user_id + access_hash
    telegram_user_id = str(contact.get("telegram_user_id") or "").strip()
    access_hash = str(contact.get("access_hash") or "").strip()
    
    if telegram_user_id and access_hash:
        try:
            return InputUser(int(telegram_user_id), int(access_hash))
        except Exception:
            pass
    
    # 3. 只有 telegram_user_id（可能无法解析）
    if telegram_user_id:
        try:
            return await client.get_input_entity(int(telegram_user_id))
        except Exception:
            pass
    
    # 4. 尝试 target_identity
    target_identity = str(contact.get("target_identity") or "").strip()
    if target_identity:
        try:
            # 如果是纯数字，尝试作为 user_id
            if target_identity.isdigit():
                return await client.get_input_entity(int(target_identity))
            else:
                # 否则作为当前 username 解析，避免 session 旧缓存。
                return await resolve_current_username(target_identity)
        except Exception:
            pass
    
    return None


async def start_bulk_invite_task(task_id: int, dry_run: bool = False) -> dict:
    """
    启动批量邀请任务
    
    Args:
        task_id: 任务ID
        dry_run: 是否为干跑模式
    
    Returns:
        dict: {"ok": bool, "message": str}
    """
    if task_id in RUNNING_BULK_INVITE_TASKS:
        return {"ok": False, "message": "任务已在运行中"}
    
    # 创建异步任务
    task = asyncio.create_task(run_bulk_invite_task(task_id, dry_run))
    RUNNING_BULK_INVITE_TASKS[task_id] = task
    
    return {"ok": True, "message": "批量邀请任务已启动"}


async def stop_bulk_invite_task(task_id: int) -> dict:
    """
    停止批量邀请任务
    
    Args:
        task_id: 任务ID
    
    Returns:
        dict: {"ok": bool, "message": str}
    """
    await log_bulk_invite_system_event(
        task_id,
        "bulk_invite_stop_started",
        "批量邀请任务正在停止，开始取消运行链条并清理临时管理员权限",
        level="warning",
    )
    task = RUNNING_BULK_INVITE_TASKS.get(task_id)
    if task is not None:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        finally:
            RUNNING_BULK_INVITE_TASKS.pop(task_id, None)

    await log_bulk_invite_system_event(
        task_id,
        "bulk_invite_admin_cleanup_started",
        "批量邀请任务停止中，开始清理临时管理员权限",
        level="warning",
    )
    cleanup_result = await cleanup_bulk_invite_admins(task_id)
    cleanup_message = str(cleanup_result.get("message") or "")
    cleanup_ok = bool(cleanup_result.get("ok"))
    for entry in cleanup_result.get("results", []) or []:
        account_id = int(entry.get("account_id") or 0) or None
        message = str(entry.get("message") or cleanup_message or "临时管理员权限清理完成")
        status = "success" if entry.get("ok") else "error"
        level = "info" if entry.get("ok") else "error"
        if entry.get("skipped"):
            status = "skipped"
            level = "warning"
        await log_bulk_invite_event(
            task_id=task_id,
            account_id=account_id,
            status=status,
            message=message,
            result={
                "error_code": "" if entry.get("ok") else "ADMIN_CLEANUP_FAILED",
                "error_message": "" if entry.get("ok") else message,
            },
            level=level,
            extra={"admin_cleanup": True, "stop_cleanup": True, "reason": entry.get("reason")},
        )

    if task is None:
        message = "批量邀请任务已停止"
    else:
        message = "批量邀请任务已停止并清理临时管理员权限"
    if cleanup_message:
        message = f"{message}；{cleanup_message}"
    await log_bulk_invite_system_event(
        task_id,
        "bulk_invite_stop_finished" if cleanup_ok else "bulk_invite_admin_cleanup_failed",
        message,
        level="info" if cleanup_ok else "error",
        details={"cleanup_ok": cleanup_ok, "cleanup_message": cleanup_message},
    )
    return {"ok": cleanup_ok, "message": message, "cleanup": cleanup_result}


async def log_bulk_invite_system_event(task_id: int, event_type: str, message: str, *, level: str = "info", details: dict | None = None) -> None:
    import aiosqlite

    async with aiosqlite.connect(DB_PATH) as db:
        await _append_event_log(db, level=level, event_type=event_type, message=message, details={"task_id": task_id, **(details or {})})
        await db.commit()
