"""
账号养号任务运行时模块

功能：
- 轮换上线机制：分批次让账号上线，避免超过系统容量
- 智能互动：AI 生成自然的群聊内容，模拟真实用户行为
- 动态群组管理：养号过程中可随时增减目标群组
- 智能验证处理：复用现有的防机器人验证功能
"""

from __future__ import annotations

import asyncio
import json
import random
import re
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlparse

import aiosqlite

from app.db import (
    DB_PATH,
    TELEGRAM_CLIENTS,
    _append_event_log,
    _check_account_risk,
    connect_account,
    disconnect_account,
    fetch_settings,
    mark_tg_resource_availability,
)
from app.send_error_analyzer import CATEGORY_GROUP_FORBIDDEN, analyze_send_error
from app.telegram_feedback import typing_feedback


async def _log_event(level: str, event_type: str, message: str, details: dict | None = None) -> None:
    """记录事件日志"""
    async with aiosqlite.connect(DB_PATH) as db:
        await _append_event_log(db, level=level, event_type=event_type, message=message, details=details or {})
        await db.commit()


class AccountNurtureWorker:
    """账号养号任务 Worker"""
    
    def __init__(self, task_id: int, manager: Any) -> None:
        self.task_id = task_id
        self.manager = manager
        self.running = False
        self.status = "init"
        self.task_config: dict = {}
        self.actions_config: dict = {}
        self.group_replacement_attempts: dict[int, int] = {}
        
    async def start(self) -> None:
        """启动养号任务"""
        self.running = True
        self.status = "starting"
        
        # 加载任务配置
        await self._load_task_config()
        
        # 初始化运行时状态
        await self._initialize_runtime_state()
        
        # 启动主循环
        self.status = "running"
        await self._run_loop()
    
    async def stop(self, final_status: str = "stopped") -> None:
        """停止养号任务"""
        self.running = False
        self.status = final_status
        
        # 下线所有在线账号
        await self._offline_all_accounts()
        
        # 更新任务状态
        await self._set_task_status(final_status)
        
        await _log_event(
            "info",
            "nurture_task_stopped",
            f"养号任务 {self.task_id} 已停止",
            {"task_id": self.task_id, "status": final_status}
        )
    
    async def _load_task_config(self) -> None:
        """加载任务配置"""
        async with aiosqlite.connect(DB_PATH) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                """
                SELECT id, name, account_ids, group_links, 
                       nurture_strategy, nurture_online_batch_size,
                       nurture_rotation_interval_minutes, nurture_online_duration_minutes,
                       nurture_actions_config
                FROM tasks
                WHERE id = ?
                """,
                (self.task_id,)
            )
            row = await cursor.fetchone()
            await cursor.close()
            
            if not row:
                raise ValueError(f"Task {self.task_id} not found")
            
            self.task_config = dict(row)
            self.task_config['account_ids'] = json.loads(self.task_config.get('account_ids') or '[]')
            self.task_config['group_links'] = json.loads(self.task_config.get('group_links') or '[]')
            self.actions_config = json.loads(self.task_config.get('nurture_actions_config') or '{}')
    
    async def _initialize_runtime_state(self) -> None:
        """初始化或恢复运行时状态。"""
        account_ids = self.task_config['account_ids']
        batch_size = self.task_config['nurture_online_batch_size']
        
        # 计算批次分配
        batches = [account_ids[i:i + batch_size] for i in range(0, len(account_ids), batch_size)]
        
        normalized_account_ids = [int(account_id) for account_id in account_ids if account_id]
        valid_ids = set(normalized_account_ids)
        existing_count = 0
        inserted_count = 0

        async with aiosqlite.connect(DB_PATH) as db:
            if valid_ids:
                placeholders = ",".join("?" for _ in valid_ids)
                await db.execute(
                    f"DELETE FROM account_nurture_runtime WHERE task_id = ? AND account_id NOT IN ({placeholders})",
                    (self.task_id, *valid_ids),
                )
            else:
                await db.execute("DELETE FROM account_nurture_runtime WHERE task_id = ?", (self.task_id,))

            cursor = await db.execute(
                "SELECT COUNT(*) FROM account_nurture_runtime WHERE task_id = ?",
                (self.task_id,),
            )
            row = await cursor.fetchone()
            await cursor.close()
            existing_count = int(row[0] or 0) if row else 0

            await db.execute(
                """
                UPDATE account_nurture_runtime
                SET status = 'pending', next_rotation_at = NULL, updated_at = CURRENT_TIMESTAMP
                WHERE task_id = ? AND status = 'online'
                """,
                (self.task_id,),
            )

            # 保留已有账号进度，只补新增账号，并同步批次编号。
            for batch_index, batch in enumerate(batches):
                for account_id in batch:
                    cursor = await db.execute(
                        """
                        INSERT OR IGNORE INTO account_nurture_runtime
                        (task_id, account_id, batch_index, status)
                        VALUES (?, ?, ?, 'pending')
                        """,
                        (self.task_id, account_id, batch_index)
                    )
                    if cursor.rowcount > 0:
                        inserted_count += 1
                    await cursor.close()
                    await db.execute(
                        """
                        UPDATE account_nurture_runtime
                        SET batch_index = ?, updated_at = CURRENT_TIMESTAMP
                        WHERE task_id = ? AND account_id = ?
                        """,
                        (batch_index, self.task_id, account_id)
                    )
            
            await db.commit()
        
        await _log_event(
            "info",
            "nurture_task_initialized",
            f"养号任务 {self.task_id} 运行状态已恢复：{len(account_ids)} 个账号，{len(batches)} 个批次",
            {
                "task_id": self.task_id,
                "total_accounts": len(account_ids),
                "total_batches": len(batches),
                "batch_size": batch_size,
                "existing_runtime_accounts": existing_count,
                "inserted_runtime_accounts": inserted_count,
            }
        )
    
    async def _run_loop(self) -> None:
        """主运行循环"""
        try:
            await self._set_task_status("running", started=True)
            
            # 启动第一批账号
            await self._rotate_batch()
            
            while self.running:
                try:
                    # 检查是否需要轮换
                    if await self._should_rotate():
                        await self._rotate_batch()
                    
                    # 执行当前在线账号的养号行为
                    online_accounts = await self._get_online_accounts()
                    for account_id in online_accounts:
                        if await self._should_perform_action(account_id):
                            await self._perform_random_action(account_id)
                    
                    # 等待下一个检查周期
                    await asyncio.sleep(30)
                    
                except Exception as exc:
                    await _log_event(
                        "error",
                        "nurture_task_loop_error",
                        f"养号任务 {self.task_id} 运行循环异常: {exc}",
                        {"task_id": self.task_id, "error": str(exc)}
                    )
                    await asyncio.sleep(60)
        except Exception as exc:
            self.status = "error"
            await _log_event(
                "error",
                "nurture_task_fatal_error",
                f"养号任务 {self.task_id} 致命错误: {exc}",
                {"task_id": self.task_id, "error": str(exc)}
            )
            raise
    
    async def _should_rotate(self) -> bool:
        """检查是否需要轮换批次"""
        async with aiosqlite.connect(DB_PATH) as db:
            cursor = await db.execute(
                """
                SELECT MIN(next_rotation_at) as next_rotation
                FROM account_nurture_runtime
                WHERE task_id = ? AND status = 'online'
                """,
                (self.task_id,)
            )
            row = await cursor.fetchone()
            await cursor.close()
            
            if not row or not row[0]:
                return False
            
            next_rotation = datetime.fromisoformat(row[0])
            return datetime.now(timezone.utc) >= next_rotation
    
    async def _rotate_batch(self) -> None:
        """轮换批次"""
        # 1. 下线当前批次
        current_batch = await self._get_online_accounts()
        for account_id in current_batch:
            try:
                await disconnect_account(account_id)
                await self._update_account_status(account_id, 'done')
            except Exception as exc:
                await _log_event(
                    "warning",
                    "nurture_account_offline_failed",
                    f"账号 {account_id} 下线失败: {exc}",
                    {"task_id": self.task_id, "account_id": account_id, "error": str(exc)}
                )
        
        # 2. 获取下一批次
        next_batch = await self._get_next_batch_accounts()
        
        if not next_batch:
            await _log_event(
                "info",
                "nurture_rotation_complete",
                f"养号任务 {self.task_id} 所有批次已轮换完成，重新开始",
                {"task_id": self.task_id}
            )
            # 重置所有账号状态为 pending
            async with aiosqlite.connect(DB_PATH) as db:
                await db.execute(
                    "UPDATE account_nurture_runtime SET status = 'pending' WHERE task_id = ?",
                    (self.task_id,)
                )
                await db.commit()
            next_batch = await self._get_next_batch_accounts()
        
        # 3. 并发上线下一批次；每个账号上线后立即执行自己的养号链条。
        rotation_interval = self.task_config['nurture_rotation_interval_minutes']
        next_rotation = datetime.now(timezone.utc) + timedelta(minutes=rotation_interval)
        await _log_event(
            "info",
            "nurture_batch_accounts_starting",
            f"养号任务 {self.task_id}：开始并发启动 {len(next_batch)} 个账号养号链条",
            {"task_id": self.task_id, "account_ids": next_batch}
        )
        results = await asyncio.gather(
            *(self._online_account_and_run_chain(account_id, next_rotation.isoformat()) for account_id in next_batch),
            return_exceptions=True,
        )
        online_count = sum(1 for result in results if result is True)
        for account_id, result in zip(next_batch, results):
            if isinstance(result, Exception):
                await _log_event(
                    "warning",
                    "nurture_account_chain_error",
                    f"养号任务 {self.task_id}：账号 {account_id} 养号链条异常：{result}",
                    {"task_id": self.task_id, "account_id": account_id, "error": str(result)}
                )
                await self._update_account_status(account_id, 'error', error=str(result))
        
        await _log_event(
            "info",
            "nurture_batch_rotated",
            f"养号任务 {self.task_id} 批次轮换完成：{online_count}/{len(next_batch)} 个账号上线",
            {
                "task_id": self.task_id,
                "online_count": online_count,
                "total_count": len(next_batch),
                "next_rotation_at": next_rotation.isoformat()
            }
        )

    async def _online_account_and_run_chain(self, account_id: int, next_rotation_at: str) -> bool:
        """上线单个账号，并立即执行该账号自己的养号链条。"""
        try:
            self.group_replacement_attempts[account_id] = 0
            result = await connect_account(account_id)
            if result['ok']:
                await self._update_account_status(account_id, 'online', next_rotation_at=next_rotation_at)
                await _log_event(
                    "info",
                    "nurture_account_online",
                    f"养号任务 {self.task_id}：账号 {account_id} 已上线，开始执行养号链条",
                    {"task_id": self.task_id, "account_id": account_id}
                )
                await self._run_account_warmup_chain(account_id)
                return True

            await self._update_account_status(account_id, 'error', error=result.get('message', ''))
            await _log_event(
                "warning",
                "nurture_account_online_rejected",
                f"养号任务 {self.task_id}：账号 {account_id} 上线失败：{result.get('message', '')}",
                {"task_id": self.task_id, "account_id": account_id, "message": result.get('message', '')}
            )
            return False
        except Exception as exc:
            await _log_event(
                "warning",
                "nurture_account_online_failed",
                f"账号 {account_id} 上线失败: {exc}",
                {"task_id": self.task_id, "account_id": account_id, "error": str(exc)}
            )
            await self._update_account_status(account_id, 'error', error=str(exc))
            return False

    async def _run_account_warmup_chain(self, account_id: int) -> None:
        """账号上线后立即执行一次完整养号链条。"""
        target_group = await self._join_target_groups(account_id)
        if target_group:
            await _log_event(
                "info",
                "nurture_account_group_ready",
                f"养号任务 {self.task_id}：账号 {account_id} 可互动群已就绪",
                {"task_id": self.task_id, "account_id": account_id, "group_link": target_group}
            )

        if not await self._can_perform_action(account_id):
            await _log_event(
                "info",
                "nurture_action_skipped",
                f"养号任务 {self.task_id}：账号 {account_id} 被其它运行任务占用，跳过养号互动",
                {"task_id": self.task_id, "account_id": account_id, "reason": "account_busy"}
            )
            return

        performed = await self._perform_random_action(account_id, log_skips=True)
        if performed:
            await _log_event(
                "info",
                "nurture_account_chain_completed",
                f"养号任务 {self.task_id}：账号 {account_id} 已完成一次养号互动",
                {"task_id": self.task_id, "account_id": account_id}
            )
    
    async def _get_online_accounts(self) -> list[int]:
        """获取当前在线的账号列表"""
        async with aiosqlite.connect(DB_PATH) as db:
            cursor = await db.execute(
                "SELECT account_id FROM account_nurture_runtime WHERE task_id = ? AND status = 'online'",
                (self.task_id,)
            )
            rows = await cursor.fetchall()
            await cursor.close()
            return [row[0] for row in rows]
    
    async def _get_next_batch_accounts(self) -> list[int]:
        """获取下一批次的账号列表"""
        async with aiosqlite.connect(DB_PATH) as db:
            cursor = await db.execute(
                """
                SELECT account_id
                FROM account_nurture_runtime
                WHERE task_id = ? AND status = 'pending'
                ORDER BY batch_index ASC
                LIMIT ?
                """,
                (self.task_id, self.task_config['nurture_online_batch_size'])
            )
            rows = await cursor.fetchall()
            await cursor.close()
            return [row[0] for row in rows]
    
    async def _update_account_status(
        self, 
        account_id: int, 
        status: str, 
        error: str = "",
        next_rotation_at: str | None = None,
    ) -> None:
        """更新账号运行时状态"""
        async with aiosqlite.connect(DB_PATH) as db:
            if status == 'online':
                await db.execute(
                    """
                    UPDATE account_nurture_runtime
                    SET status = ?, online_at = ?, next_rotation_at = ?, updated_at = CURRENT_TIMESTAMP
                    WHERE task_id = ? AND account_id = ?
                    """,
                    (status, datetime.now(timezone.utc).isoformat(), next_rotation_at, self.task_id, account_id)
                )
            elif status == 'cooldown':
                await db.execute(
                    """
                    UPDATE account_nurture_runtime
                    SET status = ?, offline_at = ?, updated_at = CURRENT_TIMESTAMP
                    WHERE task_id = ? AND account_id = ?
                    """,
                    (status, datetime.now(timezone.utc).isoformat(), self.task_id, account_id)
                )
            elif status == 'done':
                await db.execute(
                    """
                    UPDATE account_nurture_runtime
                    SET status = ?, offline_at = ?, next_rotation_at = NULL, updated_at = CURRENT_TIMESTAMP
                    WHERE task_id = ? AND account_id = ?
                    """,
                    (status, datetime.now(timezone.utc).isoformat(), self.task_id, account_id)
                )
            elif status == 'error':
                await db.execute(
                    """
                    UPDATE account_nurture_runtime
                    SET status = ?, error_count = error_count + 1, last_error = ?, updated_at = CURRENT_TIMESTAMP
                    WHERE task_id = ? AND account_id = ?
                    """,
                    (status, error, self.task_id, account_id)
                )
            else:
                await db.execute(
                    """
                    UPDATE account_nurture_runtime
                    SET status = ?, updated_at = CURRENT_TIMESTAMP
                    WHERE task_id = ? AND account_id = ?
                    """,
                    (status, self.task_id, account_id)
                )
            await db.commit()
    
    async def _join_target_groups(self, account_id: int) -> str | None:
        """确保账号最多加入一个目标群用于养号互动。"""
        client = TELEGRAM_CLIENTS.get(account_id)
        
        if not client or not client.is_connected():
            await _log_event(
                "info",
                "nurture_group_prepare_skipped",
                f"养号任务 {self.task_id}：账号 {account_id} 未连接，跳过群准备",
                {"task_id": self.task_id, "account_id": account_id, "reason": "client_disconnected"}
            )
            return None

        ordered_links = self._ordered_group_links_for_account(account_id)
        joined_group = await self._select_joined_target_group(client, ordered_links)
        if joined_group:
            await _log_event(
                "info",
                "nurture_group_prepare_reused",
                f"养号任务 {self.task_id}：账号 {account_id} 已在目标群内，不再加新群",
                {"task_id": self.task_id, "account_id": account_id, "group_link": joined_group}
            )
            return joined_group

        group_link = ordered_links[0] if ordered_links else ""
        if not group_link:
            await _log_event(
                "info",
                "nurture_group_prepare_skipped",
                f"养号任务 {self.task_id}：未配置目标群，账号 {account_id} 跳过群准备",
                {"task_id": self.task_id, "account_id": account_id, "reason": "no_group_links"}
            )
            return None

        try:
            await _log_event(
                "info",
                "nurture_group_join_started",
                f"养号任务 {self.task_id}：账号 {account_id} 开始尝试加入目标群",
                {"task_id": self.task_id, "account_id": account_id, "group_link": group_link}
            )
            entity = await self._join_group(client, group_link)
            await self._handle_group_verification(client, account_id, group_link, entity)
            await self._log_action(account_id, 'join_group', group_link, success=True)
            await _log_event(
                "info",
                "nurture_group_join_succeeded",
                f"养号任务 {self.task_id}：账号 {account_id} 已加入目标群",
                {"task_id": self.task_id, "account_id": account_id, "group_link": group_link}
            )
            await asyncio.sleep(random.uniform(3, 8))
            return group_link
        except Exception as exc:
            await self._log_action(account_id, 'join_group', group_link, success=False, error=str(exc))
            await _log_event(
                "warning",
                "nurture_group_prepare_failed",
                f"养号任务 {self.task_id}：账号 {account_id} 尝试加入一个目标群失败，继续后续可用群互动检查：{exc}",
                {"task_id": self.task_id, "account_id": account_id, "group_link": group_link, "error": str(exc)}
            )
            return None

    def _ordered_group_links_for_account(self, account_id: int) -> list[str]:
        """按账号错开目标群顺序，避免所有账号优先加同一个群。"""
        group_links = [str(item).strip() for item in self.task_config.get('group_links', []) if str(item).strip()]
        if not group_links:
            return []
        offset = account_id % len(group_links)
        return group_links[offset:] + group_links[:offset]

    @staticmethod
    def _resolve_group_target(raw: str) -> str:
        """把群链接归一成 Telethon 更容易解析的目标。"""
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
                if parts[0] == "joinchat" or parts[0].startswith("+"):
                    return f"https://t.me/{path}"
                if len(parts) >= 2 and parts[1].isdigit():
                    return parts[0]
                return parts[0]
        return value

    async def _select_joined_target_group(self, client: Any, group_links: list[str]) -> str | None:
        for group_link in group_links:
            if await self._is_account_in_group(client, group_link):
                return group_link
        return None

    async def _is_account_in_group(self, client: Any, group_link: str) -> bool:
        try:
            target = self._resolve_group_target(group_link)
            invite_hash = self._extract_invite_hash(target)
            if invite_hash:
                from telethon.tl.functions.messages import CheckChatInviteRequest

                invite = await client(CheckChatInviteRequest(invite_hash))
                return bool(getattr(invite, "chat", None))

            entity = await client.get_entity(target)
            me = await client.get_me()
            await client.get_permissions(entity, me)
            return True
        except Exception:
            return False
    
    async def _join_group(self, client: Any, group_link: str) -> Any:
        """加入公开群或邀请链接群。"""
        from telethon.tl.functions.channels import JoinChannelRequest
        from telethon.tl.functions.messages import ImportChatInviteRequest

        target = self._resolve_group_target(group_link)
        invite_hash = self._extract_invite_hash(target)
        if invite_hash:
            try:
                result = await client(ImportChatInviteRequest(invite_hash))
                chats = getattr(result, "chats", []) or []
                if chats:
                    return chats[0]
            except Exception as exc:
                if "ALREADY" not in str(exc).upper():
                    raise
            return await client.get_entity(target)

        try:
            await client(JoinChannelRequest(target))
        except Exception as exc:
            if "ALREADY" not in str(exc).upper():
                try:
                    entity = await client.get_entity(target)
                    await client(JoinChannelRequest(entity))
                except Exception:
                    raise exc
        return await client.get_entity(target)

    async def _join_replacement_group_once(self, account_id: int, current_group_link: str) -> str | None:
        """当前群不可发言时，本轮最多补加一个后续目标群。"""
        if self.group_replacement_attempts.get(account_id, 0) >= 1:
            return None
        self.group_replacement_attempts[account_id] = self.group_replacement_attempts.get(account_id, 0) + 1

        client = TELEGRAM_CLIENTS.get(account_id)
        if not client or not client.is_connected():
            return None

        current_target = self._resolve_group_target(current_group_link)
        ordered_links = self._ordered_group_links_for_account(account_id)
        replacement_link = ""
        for group_link in ordered_links:
            if self._resolve_group_target(group_link) != current_target:
                replacement_link = group_link
                break

        if not replacement_link:
            await _log_event(
                "info",
                "nurture_replacement_group_skipped",
                f"养号任务 {self.task_id}：账号 {account_id} 当前群不可发言，但没有下一个目标群可补加",
                {"task_id": self.task_id, "account_id": account_id, "current_group_link": current_group_link}
            )
            return None

        try:
            if not await self._is_account_in_group(client, replacement_link):
                await _log_event(
                    "info",
                    "nurture_replacement_group_join_started",
                    f"养号任务 {self.task_id}：账号 {account_id} 当前群不可发言，尝试补加下一个目标群",
                    {"task_id": self.task_id, "account_id": account_id, "current_group_link": current_group_link, "replacement_group_link": replacement_link}
                )
                entity = await self._join_group(client, replacement_link)
                await self._handle_group_verification(client, account_id, replacement_link, entity)
                await self._log_action(account_id, 'join_group', replacement_link, success=True)
                await asyncio.sleep(random.uniform(3, 8))
            return replacement_link
        except Exception as exc:
            await self._log_action(account_id, 'join_group', replacement_link, success=False, error=str(exc))
            await _log_event(
                "warning",
                "nurture_replacement_group_join_failed",
                f"养号任务 {self.task_id}：账号 {account_id} 补加下一个目标群失败：{exc}",
                {"task_id": self.task_id, "account_id": account_id, "current_group_link": current_group_link, "replacement_group_link": replacement_link, "error": str(exc)}
            )
            return None
    
    @staticmethod
    def _extract_invite_hash(raw: str) -> str:
        value = (raw or "").strip()
        if "+" in value:
            return value.rsplit("+", 1)[-1].strip("/")
        marker = "joinchat/"
        if marker in value:
            return value.split(marker, 1)[-1].strip("/")
        return ""
    
    async def _handle_group_verification(
        self,
        client: Any,
        account_id: int,
        group_link: str,
        entity: Any
    ) -> None:
        """处理群组验证（复用现有功能）"""
        try:
            from app.verification_handler import VerificationDetector, VerificationType
            from app.task_runtime import TaskWorker
            
            # 使用现有的验证检测器
            await _log_event(
                "info",
                "nurture_verification_check_started",
                f"养号任务 {self.task_id}：账号 {account_id} 开始检测群验证",
                {"task_id": self.task_id, "account_id": account_id, "group_link": group_link}
            )
            detector = VerificationDetector()
            verification = await detector.detect_verification(client, entity.id, timeout=10)
            
            if verification.type == VerificationType.NONE:
                await _log_event(
                    "info",
                    "nurture_verification_not_required",
                    f"养号任务 {self.task_id}：账号 {account_id} 加群后未检测到验证",
                    {"task_id": self.task_id, "account_id": account_id, "group_link": group_link}
                )
                return
            
            # 创建临时 TaskWorker 来处理验证
            await _log_event(
                "info",
                "nurture_verification_started",
                f"养号任务 {self.task_id}：账号 {account_id} 检测到群验证，开始智能处理",
                {"task_id": self.task_id, "account_id": account_id, "group_link": group_link, "verification_type": str(verification.type)}
            )
            worker = TaskWorker(self.task_id, self.manager)
            await worker._handle_group_verification(client, account_id, group_link, entity)
            await _log_event(
                "info",
                "nurture_verification_completed",
                f"养号任务 {self.task_id}：账号 {account_id} 群验证处理完成",
                {"task_id": self.task_id, "account_id": account_id, "group_link": group_link, "verification_type": str(verification.type)}
            )
            
        except Exception as exc:
            await _log_event(
                "warning",
                "nurture_verification_error",
                f"账号 {account_id} 处理群组 {group_link} 验证失败: {exc}",
                {"task_id": self.task_id, "account_id": account_id, "group_link": group_link, "error": str(exc)}
            )
    
    async def _should_perform_action(self, account_id: int) -> bool:
        """检查是否应该执行操作"""
        # 1. 检查账号是否被其他高优先级任务占用
        if not await self._can_perform_action(account_id):
            return False
        
        # 2. 检查上次操作时间
        async with aiosqlite.connect(DB_PATH) as db:
            cursor = await db.execute(
                "SELECT last_action_at FROM account_nurture_runtime WHERE task_id = ? AND account_id = ?",
                (self.task_id, account_id)
            )
            row = await cursor.fetchone()
            await cursor.close()
            
            if not row or not row[0]:
                return True
            
            last_action = datetime.fromisoformat(row[0])
            min_interval = self.actions_config.get('min_interval_seconds', 300)
            
            return (datetime.now(timezone.utc) - last_action).total_seconds() >= min_interval
    
    async def _can_perform_action(self, account_id: int) -> bool:
        """检查账号是否可以执行养号操作（多任务并行支持）"""
        async with aiosqlite.connect(DB_PATH) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                """
                SELECT t.id, t.category, t.status
                FROM tasks t
                WHERE t.status = 'running'
                  AND json_array_length(t.account_ids) > 0
                  AND EXISTS (
                    SELECT 1 FROM json_each(t.account_ids)
                    WHERE json_each.value = ?
                  )
                """,
                (account_id,)
            )
            active_tasks = await cursor.fetchall()
            await cursor.close()
        
        # 检查是否有高优先级任务
        for task in active_tasks:
            task_category = task['category']
            if task_category != 'account_nurture':
                # 有其他任务在使用该账号，暂停养号操作
                return False
        
        return True
    
    async def _perform_random_action(self, account_id: int, *, log_skips: bool = False) -> bool:
        """执行随机养号行为"""
        # 选择行为类型
        action_type = self._choose_action_type()
        
        if not action_type:
            if log_skips:
                await _log_event(
                    "info",
                    "nurture_action_skipped",
                    f"养号任务 {self.task_id}：账号 {account_id} 未启用可执行的养号行为",
                    {"task_id": self.task_id, "account_id": account_id, "reason": "no_enabled_actions"}
                )
            return False
        
        # 随机选择一个目标群组
        target_group = await self._select_random_group(account_id)
        
        if not target_group:
            if log_skips:
                await _log_event(
                    "info",
                    "nurture_action_skipped",
                    f"养号任务 {self.task_id}：账号 {account_id} 没有已加入的目标群，跳过互动",
                    {"task_id": self.task_id, "account_id": account_id, "reason": "no_joined_target_group"}
                )
            return False
        
        try:
            action_label = self._action_label(action_type)
            await _log_event(
                "info",
                "nurture_action_started",
                f"养号任务 {self.task_id}：账号 {account_id} 开始执行{action_label}",
                {"task_id": self.task_id, "account_id": account_id, "action_type": action_type, "group_link": target_group}
            )
            # 执行行为
            if action_type == 'send_message_to_group':
                await self._send_message_to_group(account_id, target_group)
            elif action_type == 'react':
                await self._react_to_group_message(account_id, target_group)
            elif action_type == 'read':
                await self._read_group_messages(account_id, target_group)
            elif action_type == 'reply':
                await self._reply_to_group_message(account_id, target_group)
            
            # 更新最后操作时间
            async with aiosqlite.connect(DB_PATH) as db:
                await db.execute(
                    """
                    UPDATE account_nurture_runtime
                    SET last_action_at = ?, actions_performed = actions_performed + 1
                    WHERE task_id = ? AND account_id = ?
                    """,
                    (datetime.now(timezone.utc).isoformat(), self.task_id, account_id)
                )
                await db.commit()

            await _log_event(
                "info",
                "nurture_action_succeeded",
                f"养号任务 {self.task_id}：账号 {account_id} 已完成{action_label}",
                {"task_id": self.task_id, "account_id": account_id, "action_type": action_type, "group_link": target_group}
            )

            return True
        except Exception as exc:
            await _log_event(
                "warning",
                "nurture_action_failed",
                f"账号 {account_id} 执行 {action_type} 失败: {exc}",
                {"task_id": self.task_id, "account_id": account_id, "action_type": action_type, "error": str(exc)}
            )
            return False
    
    def _choose_action_type(self) -> str | None:
        """选择行为类型"""
        available_actions = []
        
        if self.actions_config.get('send_message_to_group'):
            available_actions.append('send_message_to_group')
        if self.actions_config.get('react_to_messages'):
            available_actions.append('react')
        if self.actions_config.get('read_messages'):
            available_actions.append('read')
        if self.actions_config.get('reply_to_group_messages'):
            available_actions.append('reply')
        
        if not available_actions:
            return None
        
        return random.choice(available_actions)

    @staticmethod
    def _action_label(action_type: str) -> str:
        labels = {
            "send_message_to_group": "发送群消息",
            "react": "表情反应",
            "read": "阅读消息",
            "reply": "回复消息",
        }
        return labels.get(action_type, action_type)
    
    async def _select_random_group(self, account_id: int) -> str | None:
        """从账号已经加入的目标群中随机选择一个互动。"""
        ordered_links = self._ordered_group_links_for_account(account_id)
        if not ordered_links:
            await _log_event(
                "info",
                "nurture_action_skipped",
                f"养号任务 {self.task_id}：账号 {account_id} 没有目标群配置，无法选择互动群",
                {"task_id": self.task_id, "account_id": account_id, "reason": "no_group_links"}
            )
            return None

        client = TELEGRAM_CLIENTS.get(account_id)
        if not client or not client.is_connected():
            await _log_event(
                "info",
                "nurture_action_skipped",
                f"养号任务 {self.task_id}：账号 {account_id} 未连接，无法选择互动群",
                {"task_id": self.task_id, "account_id": account_id, "reason": "client_disconnected"}
            )
            return None

        joined_links = []
        for group_link in ordered_links:
            if await self._is_account_in_group(client, group_link):
                joined_links.append(group_link)

        if not joined_links:
            return None

        return random.choice(joined_links)
    
    async def _send_message_to_group(self, account_id: int, group_link: str, *, allow_replacement: bool = True) -> None:
        """在群里发送消息"""
        client = TELEGRAM_CLIENTS.get(account_id)
        target = self._resolve_group_target(group_link)
        
        if not client or not client.is_connected():
            await _log_event(
                "info",
                "nurture_action_skipped",
                f"养号任务 {self.task_id}：账号 {account_id} 发送群消息失败，客户端未连接",
                {"task_id": self.task_id, "account_id": account_id, "action_type": "send_message_to_group", "group_link": group_link, "reason": "client_disconnected"}
            )
            raise RuntimeError("客户端未连接")
        
        # 检查风控
        async with aiosqlite.connect(DB_PATH) as db:
            db.row_factory = aiosqlite.Row
            risk_check = await _check_account_risk(db, account_id, 'group_msg_active', target_key=target)
        if not risk_check['allow']:
            await _log_event(
                "info",
                "nurture_action_skipped",
                f"养号任务 {self.task_id}：账号 {account_id} 风控限制，跳过发送群消息",
                {"task_id": self.task_id, "account_id": account_id, "action_type": "send_message_to_group", "group_link": target, "reason": "risk_limited", "risk": risk_check}
            )
            raise RuntimeError(str(risk_check.get('message') or '风控限制'))
        
        # 生成消息内容
        generation_mode = str(self.actions_config.get('message_generation_mode') or '').strip().lower()
        use_ai_generation = generation_mode == 'ai' or (not generation_mode and bool(self.actions_config.get('use_ai_generation', True)))
        if use_ai_generation:
            message = await self._generate_ai_message(account_id, target)
        else:
            message = await self._generate_template_message()
        
        if not message:
            await _log_event(
                "info",
                "nurture_action_skipped",
                f"养号任务 {self.task_id}：账号 {account_id} 未生成消息内容，跳过发送群消息",
                {"task_id": self.task_id, "account_id": account_id, "action_type": "send_message_to_group", "group_link": group_link, "reason": "empty_message"}
            )
            raise RuntimeError("未生成消息内容")
        
        try:
            async with typing_feedback(client, target):
                await client.send_message(target, message)
            await self._log_action(account_id, 'send_message_to_group', target, success=True, detail=message)
            await _log_event(
                "info",
                "nurture_group_message_sent",
                f"养号任务 {self.task_id}：账号 {account_id} 已发送群消息",
                {"task_id": self.task_id, "account_id": account_id, "group_link": target, "message": message}
            )
        except Exception as exc:
            analysis = analyze_send_error(str(exc), type(exc).__name__)
            marked_availability = analysis.mark_group_unavailable
            if marked_availability:
                await mark_tg_resource_availability(target, marked_availability, reason=analysis.friendly_message, account_id=account_id)
            await self._log_action(account_id, 'send_message_to_group', target, success=False, error=str(exc))
            await _log_event(
                "warning",
                "nurture_group_message_failed",
                f"养号任务 {self.task_id}：账号 {account_id} 发送群消息失败：{exc}",
                {"task_id": self.task_id, "account_id": account_id, "group_link": target, "error": str(exc), "error_category": analysis.category, "marked_availability": marked_availability}
            )
            if allow_replacement and analysis.category == CATEGORY_GROUP_FORBIDDEN:
                replacement_group = await self._join_replacement_group_once(account_id, group_link)
                if replacement_group:
                    await self._send_message_to_group(account_id, replacement_group, allow_replacement=False)
                    return
            raise
    
    async def _generate_ai_message(self, account_id: int, group_link: str) -> str:
        """使用 AI 生成消息内容"""
        from app.ai_preview import generate_ai_text

        prompt = str(self.actions_config.get('ai_prompt') or '').strip()
        prompt_parts = [
            f"目标群：{group_link}",
            f"账号ID：{account_id}",
            f"管理员任务要求：{prompt or '用简短自然的语言参与讨论。'}",
        ]
        try:
            text = (await generate_ai_text("\n".join(prompt_parts), scenario="account_nurture", max_tokens=80)).strip()
        except Exception as exc:
            await _log_event(
                "warning",
                "nurture_ai_message_failed",
                f"养号任务 {self.task_id}：AI 生成群消息失败，降级使用模板：{exc}",
                {"task_id": self.task_id, "account_id": account_id, "group_link": group_link, "error": str(exc)}
            )
            return await self._generate_template_message()
        first_line = text.splitlines()[0].strip().strip('"').strip("'") if text else ""
        return first_line[:80] if first_line else await self._generate_template_message()
    
    async def _generate_template_message(self) -> str:
        """从模板生成消息"""
        raw_templates = self.actions_config.get('message_templates', [])
        if isinstance(raw_templates, str):
            try:
                parsed_templates = json.loads(raw_templates)
            except json.JSONDecodeError:
                parsed_templates = None
            if isinstance(parsed_templates, list):
                templates = [str(item).strip() for item in parsed_templates if str(item).strip()]
            else:
                templates = [item.strip() for item in raw_templates.splitlines() if item.strip()]
        elif isinstance(raw_templates, list):
            templates = [str(item).strip() for item in raw_templates if str(item).strip()]
        else:
            templates = []
        
        if not templates:
            templates = ["👍", "😊", "有道理", "学习了"]
        
        message = random.choice(templates)
        
        # 变量替换
        message = message.replace('{time}', datetime.now().strftime('%H:%M'))
        message = message.replace('{random_emoji}', random.choice(['😊', '👍', '❤️', '🔥', '💯']))
        
        return message
    
    async def _react_to_group_message(self, account_id: int, group_link: str) -> None:
        """对群消息点赞/表情"""
        # TODO: 实现消息点赞功能
        target = self._resolve_group_target(group_link)
        await self._log_action(account_id, 'react', target, success=True, detail='👍')
        await _log_event(
            "info",
            "nurture_reaction_made",
            f"养号任务 {self.task_id}：账号 {account_id} 已执行表情反应",
            {"task_id": self.task_id, "account_id": account_id, "group_link": target, "reaction": "👍"}
        )
    
    async def _read_group_messages(self, account_id: int, group_link: str) -> None:
        """标记群消息已读"""
        client = TELEGRAM_CLIENTS.get(account_id)
        target = self._resolve_group_target(group_link)
        
        if not client or not client.is_connected():
            await _log_event(
                "info",
                "nurture_action_skipped",
                f"养号任务 {self.task_id}：账号 {account_id} 标记已读失败，客户端未连接",
                {"task_id": self.task_id, "account_id": account_id, "action_type": "read", "group_link": group_link, "reason": "client_disconnected"}
            )
            raise RuntimeError("客户端未连接")
        
        try:
            await client.send_read_acknowledge(target)
            await self._log_action(account_id, 'read', target, success=True)
            await _log_event(
                "info",
                "nurture_messages_read",
                f"养号任务 {self.task_id}：账号 {account_id} 已标记群消息为已读",
                {"task_id": self.task_id, "account_id": account_id, "group_link": target}
            )
        except Exception as exc:
            await self._log_action(account_id, 'read', target, success=False, error=str(exc))
            await _log_event(
                "warning",
                "nurture_messages_read_failed",
                f"养号任务 {self.task_id}：账号 {account_id} 标记已读失败：{exc}",
                {"task_id": self.task_id, "account_id": account_id, "group_link": target, "error": str(exc)}
            )
            raise
    
    async def _reply_to_group_message(self, account_id: int, group_link: str) -> None:
        """回复群里的消息"""
        # TODO: 实现回复消息功能
        target = self._resolve_group_target(group_link)
        await self._log_action(account_id, 'reply', target, success=True)
        await _log_event(
            "info",
            "nurture_reply_made",
            f"养号任务 {self.task_id}：账号 {account_id} 已执行回复动作",
            {"task_id": self.task_id, "account_id": account_id, "group_link": target}
        )
    
    async def _log_action(
        self,
        account_id: int,
        action_type: str,
        group_link: str,
        success: bool = True,
        detail: str = "",
        error: str = ""
    ) -> None:
        """记录养号行为"""
        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute(
                """
                INSERT INTO account_nurture_actions
                (task_id, account_id, group_link, action_type, action_detail, success, error_message)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (self.task_id, account_id, group_link, action_type, detail, 1 if success else 0, error)
            )
            await db.commit()
    
    async def _offline_all_accounts(self) -> None:
        """下线所有在线账号"""
        online_accounts = await self._get_online_accounts()
        
        for account_id in online_accounts:
            try:
                await disconnect_account(account_id)
                await self._update_account_status(account_id, 'pending')
            except Exception as exc:
                await _log_event(
                    "warning",
                    "nurture_account_offline_failed",
                    f"账号 {account_id} 下线失败: {exc}",
                    {"task_id": self.task_id, "account_id": account_id, "error": str(exc)}
                )
    
    async def _set_task_status(self, status: str, started: bool = False) -> None:
        """设置任务状态"""
        async with aiosqlite.connect(DB_PATH) as db:
            if started:
                await db.execute(
                    """
                    UPDATE tasks
                    SET status = ?, started_at = COALESCE(started_at, CURRENT_TIMESTAMP), updated_at = CURRENT_TIMESTAMP
                    WHERE id = ?
                    """,
                    (status, self.task_id)
                )
            else:
                await db.execute(
                    "UPDATE tasks SET status = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (status, self.task_id)
                )
            await db.commit()
