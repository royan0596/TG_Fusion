from __future__ import annotations

import asyncio
import json
import re
from contextlib import suppress
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlparse

import aiosqlite

from app.ai_preview import generate_ai_text
from app.db import DB_PATH, TELEGRAM_CLIENTS, _append_event_log, _ensure_account_runtime_ready
from app.db import _prune_group_engagement_opportunities, fetch_account_ai_persona, fetch_group_engagement_config, fetch_group_engagement_target_persona, fetch_group_profile, fetch_license_quota
from app.group_engagement_safety import is_ai_undeliverable_text
from app.prompt_templates import PERSONA_RUNTIME_KEYS
from app.send_error_analyzer import CATEGORY_FLOODWAIT, analyze_send_error
from app.telegram_feedback import typing_feedback


TARGET_RECOVERY_POLL_SECONDS = 5
TARGET_RECOVERY_BASE_SECONDS = 15
TARGET_RECOVERY_MAX_SECONDS = 300


async def _log_event(level: str, event_type: str, message: str, details: dict | None = None) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await _append_event_log(db, level=level, event_type=event_type, message=message, details=details or {})
        await db.commit()


async def _fetch_target_persona(target: dict) -> dict:
    if int(target.get("persona_preset_id") or 0) > 0:
        return await fetch_group_engagement_target_persona(int(target.get("id") or 0), int(target.get("account_id") or 0))
    return await fetch_account_ai_persona(int(target.get("account_id") or 0))


def _json_object(text: str) -> dict:
    raw = (text or "").strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.I | re.S).strip()
    try:
        value = json.loads(raw)
        return value if isinstance(value, dict) else {}
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", raw, flags=re.S)
        if not match:
            return {}
        try:
            value = json.loads(match.group(0))
            return value if isinstance(value, dict) else {}
        except json.JSONDecodeError:
            return {}


def _resolve_group_target(link: str) -> str:
    value = (link or "").strip()
    if value.startswith("tg://chat/"):
        raw = value.rsplit("/", 1)[-1]
        try:
            return int(raw)
        except ValueError:
            return raw
    parsed = urlparse(value if "://" in value else f"https://t.me/{value.lstrip('@')}")
    if parsed.hostname and parsed.hostname.lower() in {"t.me", "telegram.me"}:
        segment = parsed.path.strip("/").split("/")[0]
        if segment and not segment.startswith("+"):
            return segment
    return value


def _prompt_persona(persona: dict) -> dict:
    return {key: persona.get(key) for key in PERSONA_RUNTIME_KEYS}


def _persona_control_instruction(persona: dict) -> str:
    emoji_labels = {"rarely": "几乎不用", "occasionally": "偶尔", "normal": "正常", "often": "较多"}
    length_labels = {"short": "短句为主", "medium": "中等", "longer": "可以稍长"}
    lead_labels = {
        "never": "完全不主动提及，只正常聊天",
        "when_asked": "仅在被问到相关问题时才分享经验",
        "personal_experience": "仅在有背景或知识依据时，以自己用过的方式轻描淡写分享",
        "natural_recommendation": "只在相关话题下自然推荐",
    }
    product_rule = "禁止提及、暗示或推荐任何产品" if not bool(persona.get("allow_product_mention")) else lead_labels.get(str(persona.get("lead_style") or "never"), lead_labels["never"])
    return (
        "强制人设约束："
        f"表情频率为{emoji_labels.get(str(persona.get('emoji_frequency') or 'normal'), '正常')}；"
        f"回复长度为{length_labels.get(str(persona.get('reply_length') or 'medium'), '中等')}；"
        f"产品规则为“{product_rule}”。"
        "不得补充个人背景中没有的经历，并同时遵守互动原则、禁止行为和其他特殊限制。"
    )


class GroupEngagementWorker:
    def __init__(self, task_id: int, manager: Any) -> None:
        self.task_id = task_id
        self.manager = manager
        self.status = "init"
        self.config: dict = {}
        self.targets: list[dict] = []
        self._handlers: list[tuple[Any, Any, Any, int, int]] = []
        self._analysis_tasks: dict[int, asyncio.Task[None]] = {}
        self._mandatory_analysis_tasks: set[asyncio.Task[None]] = set()
        self._sender_task: asyncio.Task[None] | None = None
        self._proactive_task: asyncio.Task[None] | None = None
        self._recovery_task: asyncio.Task[None] | None = None
        self._target_clients: dict[int, Any] = {}
        self._target_retry_attempts: dict[int, int] = {}
        self._target_retry_not_before: dict[int, float] = {}
        self._proactive_diagnostic_state: dict[int, str] = {}
        self._analysis_diagnostic_state: dict[int, str] = {}
        self._last_analysis_started_at: dict[int, float] = {}
        self._last_proactive_message_id: dict[int, str] = {}
        self._persona_refresh_lock = asyncio.Lock()

    async def start(self) -> bool:
        from app.task_runtime import TaskGroupBinding, _sync_runtime_bindings, _set_task_status_row

        self.status = "starting"
        config = await fetch_group_engagement_config(self.task_id)
        if not config:
            self.status = "error"
            return False
        self.config = config
        async with aiosqlite.connect(DB_PATH) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'group_engagement_opportunities'",
            )
            has_opportunities_table = await cursor.fetchone()
            await cursor.close()
            if has_opportunities_table:
                await db.execute(
                    """
                    UPDATE group_engagement_opportunities
                    SET status = 'pending_review', error_message = '上次发送过程意外中断，请确认后重新发送', updated_at = CURRENT_TIMESTAMP
                    WHERE task_id = ? AND status = 'sending'
                    """,
                    (self.task_id,),
                )
                await db.commit()
            cursor = await db.execute("SELECT * FROM group_engagement_targets WHERE task_id = ? ORDER BY id", (self.task_id,))
            self.targets = [dict(row) for row in await cursor.fetchall()]
            await cursor.close()
        if not self.targets:
            self.status = "stopped"
            await _set_task_status_row(self.task_id, "stopped")
            return False

        all_targets = self.targets
        runnable_targets: list[dict] = []
        skipped_targets: list[dict] = []
        for target in all_targets:
            persona = await _fetch_target_persona(target)
            if persona.get("ok") and (persona.get("item") or {}).get("complete"):
                runnable_targets.append(target)
            else:
                skipped_targets.append(target)
        self.targets = runnable_targets
        skipped_target_ids = [int(item["id"]) for item in skipped_targets]
        if skipped_targets:
            skipped_message = "当前目标群的人设未配置完整，已跳过监听"
            placeholders = ",".join("?" for _ in skipped_target_ids)
            async with aiosqlite.connect(DB_PATH) as db:
                await db.execute(
                    f"UPDATE group_engagement_targets SET status = 'persona_incomplete', error_message = ?, updated_at = CURRENT_TIMESTAMP WHERE id IN ({placeholders})",
                    (skipped_message, *skipped_target_ids),
                )
                await db.commit()
            for target in skipped_targets:
                target["status"] = "persona_incomplete"
                target["error_message"] = skipped_message

        missing_persona_accounts = sorted({int(item["account_id"]) for item in skipped_targets})
        if not self.targets:
            self.status = "error"
            await _set_task_status_row(self.task_id, "paused")
            await _log_event("error", "group_engagement_persona_missing", "所有目标群均未绑定完整人设，任务无法启动", {"task_id": self.task_id, "account_ids": missing_persona_accounts, "target_ids": skipped_target_ids})
            return False

        if skipped_targets:
            await _log_event(
                "warning",
                "group_engagement_persona_targets_skipped",
                f"{len(skipped_targets)} 个目标群因未绑定完整人设已跳过",
                {
                    "task_id": self.task_id,
                    "account_ids": missing_persona_accounts,
                    "target_ids": skipped_target_ids,
                    "target_count": len(all_targets),
                    "runnable_target_count": len(self.targets),
                },
            )

        bindings = [TaskGroupBinding(group_link=str(item["group_link"]), group_name=str(item["group_name"]), account_ids=[int(item["account_id"])]) for item in self.targets]
        await _sync_runtime_bindings(self.task_id, bindings)
        results = await asyncio.gather(*(self._setup_target(target) for target in self.targets), return_exceptions=True)
        success = sum(1 for result in results if result is True)
        self.status = "running"
        await _set_task_status_row(self.task_id, "running", started=True)
        self._sender_task = asyncio.create_task(self._sender_loop())
        self._proactive_task = asyncio.create_task(self._proactive_loop())
        self._recovery_task = asyncio.create_task(self._recovery_loop())
        await _log_event(
            "info" if success == len(self.targets) else "warning",
            "group_engagement_task_started",
            f"AI 群组互动任务 {self.task_id} 已启动，监听 {success}/{len(all_targets)}，{len(skipped_targets)} 个目标群因未绑定完整人设已跳过，异常目标将在后台自动恢复",
            {"task_id": self.task_id, "target_count": len(all_targets), "runnable_target_count": len(self.targets), "monitoring_count": success, "persona_skipped_count": len(skipped_targets), "recovering_count": len(self.targets) - success},
        )
        return True

    async def reload_config(self) -> bool:
        config = await fetch_group_engagement_config(self.task_id)
        if not config:
            return False
        self.config = config
        return True

    async def reload_targets(self) -> dict[str, int | bool]:
        from app.task_runtime import TaskGroupBinding, _upsert_runtime_binding

        async with self._persona_refresh_lock:
            async with aiosqlite.connect(DB_PATH) as db:
                db.row_factory = aiosqlite.Row
                cursor = await db.execute(
                    "SELECT * FROM group_engagement_targets WHERE task_id = ? ORDER BY id",
                    (self.task_id,),
                )
                desired_targets = [dict(row) for row in await cursor.fetchall()]
                await cursor.close()

            current_by_id = {int(item["id"]): item for item in self.targets}
            desired_by_id = {int(item["id"]): item for item in desired_targets}
            removed = [item for target_id, item in current_by_id.items() if target_id not in desired_by_id]
            changed = [
                desired
                for target_id, desired in desired_by_id.items()
                if target_id in current_by_id
                and (
                    int(current_by_id[target_id]["account_id"]) != int(desired["account_id"])
                    or str(current_by_id[target_id]["group_link"]) != str(desired["group_link"])
                    or int(current_by_id[target_id].get("persona_preset_id") or 0) != int(desired.get("persona_preset_id") or 0)
                )
            ]
            changed_ids = {int(item["id"]) for item in changed}
            added = [item for target_id, item in desired_by_id.items() if target_id not in current_by_id]
            replaced = changed + added

            if removed or changed:
                for task in list(self._mandatory_analysis_tasks):
                    task.cancel()
                self._mandatory_analysis_tasks.clear()
            for target in removed:
                self._clear_target_runtime_state(int(target["id"]))
            for target_id in changed_ids:
                self._clear_target_runtime_state(target_id)

            stale_links = {
                str(item["group_link"])
                for item in [*removed, *(current_by_id[int(item["id"])] for item in changed)]
            }
            if stale_links:
                placeholders = ",".join("?" for _ in stale_links)
                async with aiosqlite.connect(DB_PATH) as db:
                    await db.execute(
                        f"DELETE FROM task_runtime_bindings WHERE task_id = ? AND group_link IN ({placeholders})",
                        (self.task_id, *sorted(stale_links)),
                    )
                    await db.commit()

            retained = [
                item
                for item in self.targets
                if int(item["id"]) in desired_by_id and int(item["id"]) not in changed_ids
            ]
            activated: list[dict] = []
            incomplete: list[dict] = []
            for target in replaced:
                persona = await _fetch_target_persona(target)
                if not persona.get("ok") or not (persona.get("item") or {}).get("complete"):
                    incomplete.append(target)
                    continue
                await _upsert_runtime_binding(
                    self.task_id,
                    TaskGroupBinding(
                        group_link=str(target["group_link"]),
                        group_name=str(target["group_name"]),
                        account_ids=[int(target["account_id"])],
                    ),
                    int(target["account_id"]),
                )
                activated.append(target)

            if incomplete:
                target_ids = [int(item["id"]) for item in incomplete]
                placeholders = ",".join("?" for _ in target_ids)
                async with aiosqlite.connect(DB_PATH) as db:
                    await db.execute(
                        f"UPDATE group_engagement_targets SET status = 'persona_incomplete', error_message = '当前目标群的人设未配置完整，已跳过监听', updated_at = CURRENT_TIMESTAMP WHERE id IN ({placeholders})",
                        target_ids,
                    )
                    await db.commit()

            self.targets = sorted([*retained, *activated], key=lambda item: int(item["id"]))
            results = await asyncio.gather(*(self._setup_target(target) for target in activated), return_exceptions=True)
            monitoring_count = sum(result is True for result in results)
            await _log_event(
                "info" if monitoring_count == len(activated) else "warning",
                "group_engagement_targets_reloaded",
                f"运行中目标已刷新：换绑/新增 {len(replaced)} 个，移除 {len(removed)} 个，成功监听 {monitoring_count} 个",
                {
                    "task_id": self.task_id,
                    "changed_count": len(changed),
                    "added_count": len(added),
                    "removed_count": len(removed),
                    "monitoring_count": monitoring_count,
                    "persona_incomplete_count": len(incomplete),
                },
            )
            return {
                "ok": True,
                "changed_count": len(changed),
                "added_count": len(added),
                "removed_count": len(removed),
                "monitoring_count": monitoring_count,
            }

    async def refresh_account_persona(self, account_id: int) -> dict[str, int]:
        from app.task_runtime import TaskGroupBinding, _upsert_runtime_binding

        async with self._persona_refresh_lock:
            persona_result = await fetch_account_ai_persona(account_id)
            persona = persona_result.get("item") or {}
            async with aiosqlite.connect(DB_PATH) as db:
                db.row_factory = aiosqlite.Row
                cursor = await db.execute(
                    "SELECT * FROM group_engagement_targets WHERE task_id = ? AND account_id = ? ORDER BY id",
                    (self.task_id, account_id),
                )
                account_targets = [
                    dict(row) for row in await cursor.fetchall()
                    if int(dict(row).get("persona_preset_id") or 0) <= 0
                ]
                await cursor.close()

            if not account_targets:
                return {"target_count": 0, "activated_count": 0}

            existing_ids = {int(item["id"]) for item in self.targets}
            new_targets = [item for item in account_targets if int(item["id"]) not in existing_ids]
            activated_count = 0
            if persona_result.get("ok") and persona.get("complete") and new_targets:
                for target in new_targets:
                    await _upsert_runtime_binding(
                        self.task_id,
                        TaskGroupBinding(
                            group_link=str(target["group_link"]),
                            group_name=str(target["group_name"]),
                            account_ids=[account_id],
                        ),
                        account_id,
                    )
                self.targets.extend(new_targets)
                results = await asyncio.gather(*(self._setup_target(target) for target in new_targets), return_exceptions=True)
                activated_count = sum(result is True for result in results)

            await _log_event(
                "info",
                "group_engagement_persona_refreshed",
                f"账号 {account_id} 的新人设已应用到运行中的 AI 群组互动任务",
                {
                    "task_id": self.task_id,
                    "account_id": account_id,
                    "target_count": len(account_targets),
                    "new_target_count": len(new_targets),
                    "activated_count": activated_count,
                    "persona_complete": bool(persona.get("complete")),
                },
            )
            return {"target_count": len(account_targets), "activated_count": activated_count}

    async def stop(self, *, final_status: str = "stopped") -> None:
        from app.task_runtime import _set_task_status_row, _update_task_bindings_status

        self.status = final_status
        for client, handler, builder, _, _ in list(self._handlers):
            with suppress(Exception):
                client.remove_event_handler(handler, builder)
        self._handlers.clear()
        self._target_clients.clear()
        self._target_retry_attempts.clear()
        self._target_retry_not_before.clear()
        for task in list(self._analysis_tasks.values()):
            task.cancel()
        self._analysis_tasks.clear()
        for task in list(self._mandatory_analysis_tasks):
            task.cancel()
        self._mandatory_analysis_tasks.clear()
        for task in (self._sender_task, self._proactive_task, self._recovery_task):
            if task:
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task
        self._sender_task = None
        self._proactive_task = None
        self._recovery_task = None
        await _set_task_status_row(self.task_id, final_status)
        await _update_task_bindings_status(self.task_id, "assigned" if final_status == "paused" else final_status, in_group=False)
        await _log_event("info", "group_engagement_task_stopped", f"AI 群组互动任务 {self.task_id} 已停止", {"task_id": self.task_id, "status": final_status})

    async def _setup_target(self, target: dict) -> bool:
        from app.task_runtime import _update_binding

        target_id = int(target["id"])
        account_id = int(target["account_id"])
        current_client = TELEGRAM_CLIENTS.get(account_id)
        bound_client = self._target_clients.get(target_id)
        if bound_client is current_client and current_client and current_client.is_connected():
            return True
        if bound_client is not None:
            self._detach_target(target_id)
        ready = await _ensure_account_runtime_ready(account_id, task_id=self.task_id, action="group_msg_active")
        if not ready.get("ok"):
            await self._schedule_target_recovery(target, str(ready.get("message") or "账号不可用"))
            return False
        client = TELEGRAM_CLIENTS.get(account_id)
        if client is None:
            await self._schedule_target_recovery(target, "客户端不可用")
            return False
        try:
            entity = await asyncio.wait_for(client.get_entity(_resolve_group_target(str(target["group_link"]))), timeout=30)
        except Exception as exc:
            await self._schedule_target_recovery(target, str(exc))
            return False

        from telethon import events

        async def handler(event: Any, bound_target: dict = target) -> None:
            await self._on_message(event, bound_target)

        builder = events.NewMessage(chats=entity, incoming=True)
        client.add_event_handler(handler, builder)
        self._handlers.append((client, handler, builder, account_id, target_id))
        self._target_clients[target_id] = client
        await self.manager.pm_listener.register_account(account_id)
        try:
            await asyncio.wait_for(self._backfill_recent_messages(client, entity, target), timeout=30)
        except Exception as exc:
            await _log_event("warning", "group_engagement_backfill_failed", f"{target.get('group_name') or target.get('group_link')} 的近期消息回填失败：{exc}", {"task_id": self.task_id, "target_id": target_id, "account_id": account_id, "error": str(exc)})
        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute("UPDATE group_engagement_targets SET status = 'monitoring', error_message = '', updated_at = CURRENT_TIMESTAMP WHERE id = ?", (target_id,))
            await db.commit()
        await _update_binding(self.task_id, str(target["group_link"]), account_id, status="monitoring", in_group=True)
        retry_attempts = self._target_retry_attempts.pop(target_id, 0)
        self._target_retry_not_before.pop(target_id, None)
        target["status"] = "monitoring"
        target["error_message"] = ""
        if retry_attempts:
            await _log_event(
                "info",
                "group_engagement_target_recovered",
                f"{target.get('group_name') or target.get('group_link')} 已自动恢复监听",
                {"task_id": self.task_id, "target_id": target_id, "account_id": account_id, "retry_attempts": retry_attempts},
            )
        return True

    def _detach_target(self, target_id: int) -> None:
        retained: list[tuple[Any, Any, Any, int, int]] = []
        for client, handler, builder, account_id, bound_target_id in self._handlers:
            if bound_target_id == target_id:
                with suppress(Exception):
                    client.remove_event_handler(handler, builder)
                continue
            retained.append((client, handler, builder, account_id, bound_target_id))
        self._handlers = retained
        self._target_clients.pop(target_id, None)

    def _clear_target_runtime_state(self, target_id: int) -> None:
        self._detach_target(target_id)
        analysis_task = self._analysis_tasks.pop(target_id, None)
        if analysis_task:
            analysis_task.cancel()
        self._target_retry_attempts.pop(target_id, None)
        self._target_retry_not_before.pop(target_id, None)
        self._proactive_diagnostic_state.pop(target_id, None)
        self._analysis_diagnostic_state.pop(target_id, None)
        self._last_analysis_started_at.pop(target_id, None)
        self._last_proactive_message_id.pop(target_id, None)

    async def _schedule_target_recovery(self, target: dict, error: str) -> None:
        from app.task_runtime import _update_binding

        target_id = int(target["id"])
        account_id = int(target["account_id"])
        attempt = self._target_retry_attempts.get(target_id, 0) + 1
        delay = min(TARGET_RECOVERY_MAX_SECONDS, TARGET_RECOVERY_BASE_SECONDS * (2 ** min(attempt - 1, 5)))
        self._target_retry_attempts[target_id] = attempt
        self._target_retry_not_before[target_id] = asyncio.get_running_loop().time() + delay
        message = f"{error or '连接异常'}；将在 {delay} 秒后自动重试"
        target["status"] = "exception"
        target["error_message"] = message
        await self._set_target_error(target_id, message)
        await _update_binding(self.task_id, str(target["group_link"]), account_id, status="exception", in_group=False, reason=message)
        await _log_event(
            "warning",
            "group_engagement_target_recovery_scheduled",
            f"{target.get('group_name') or target.get('group_link')} 监听异常，将在 {delay} 秒后自动重试",
            {"task_id": self.task_id, "target_id": target_id, "account_id": account_id, "attempt": attempt, "retry_delay_seconds": delay, "error": error},
        )

    async def _recover_targets(self) -> None:
        now = asyncio.get_running_loop().time()
        for target in self.targets:
            target_id = int(target["id"])
            account_id = int(target["account_id"])
            bound_client = self._target_clients.get(target_id)
            current_client = TELEGRAM_CLIENTS.get(account_id)
            current_connected = bool(current_client and current_client.is_connected())
            if bound_client is not None:
                if bound_client is current_client and current_connected:
                    continue
                self._detach_target(target_id)
                await self._schedule_target_recovery(target, "账号连接已中断，等待自动恢复")
            if now < self._target_retry_not_before.get(target_id, 0.0) and not current_connected:
                continue
            await self._setup_target(target)

    async def _recovery_loop(self) -> None:
        while self.status == "running":
            try:
                await self._recover_targets()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                await _log_event(
                    "error",
                    "group_engagement_recovery_loop_error",
                    f"AI 群组互动自动恢复巡检异常：{exc}",
                    {"task_id": self.task_id, "error": str(exc)},
                )
            await asyncio.sleep(TARGET_RECOVERY_POLL_SECONDS)

    async def _backfill_recent_messages(self, client: Any, entity: Any, target: dict) -> int:
        from app.task_runtime import _is_bot_sender, _message_text

        limit = max(3, min(int(self.config.get("context_message_limit") or 20), 100))
        me = None
        with suppress(Exception):
            me = await client.get_me()
        own_sender_id = str(getattr(me, "id", "") or "")
        if own_sender_id:
            async with aiosqlite.connect(DB_PATH) as db:
                await db.execute(
                    """
                    UPDATE group_engagement_opportunities
                    SET status = 'rejected', error_message = '来源消息是当前账号自己的发言，已自动取消', updated_at = CURRENT_TIMESTAMP
                    WHERE target_id = ? AND status IN ('pending_review', 'approved')
                      AND source_message_id IN (
                          SELECT tg_message_id FROM group_engagement_messages
                          WHERE target_id = ? AND direction = 'incoming' AND sender_id = ?
                      )
                    """,
                    (int(target["id"]), int(target["id"]), own_sender_id),
                )
                await db.execute(
                    "DELETE FROM group_engagement_messages WHERE target_id = ? AND direction = 'incoming' AND sender_id = ?",
                    (int(target["id"]), own_sender_id),
                )
                await db.commit()
        messages: list[Any] = []
        async for message in client.iter_messages(entity, limit=limit):
            if bool(getattr(message, "out", False)):
                continue
            text = (await _message_text(message)).strip()
            if text:
                messages.append((message, text))
        inserted_count = 0
        latest_message_id = ""
        for message, text in reversed(messages):
            try:
                sender = await message.get_sender()
            except Exception:
                continue
            if not sender or _is_bot_sender(sender):
                continue
            sender_id = str(getattr(sender, "id", getattr(message, "sender_id", "")) or "")
            if own_sender_id and sender_id == own_sender_id:
                continue
            message_id = str(getattr(message, "id", "") or "")
            if not message_id:
                continue
            sender_username = str(getattr(sender, "username", "") or "")
            sender_name = str(getattr(sender, "first_name", "") or sender_username or getattr(sender, "id", ""))
            inserted = await self._store_message(
                int(target["id"]), int(target["account_id"]), message_id,
                sender_id, sender_username, sender_name,
                "incoming", text,
            )
            if inserted:
                inserted_count += 1
                latest_message_id = message_id
        if inserted_count:
            async with aiosqlite.connect(DB_PATH) as db:
                await db.execute("UPDATE group_engagement_targets SET last_inbound_at = CURRENT_TIMESTAMP, updated_at = CURRENT_TIMESTAMP WHERE id = ?", (int(target["id"]),))
                await db.commit()
            await _log_event("info", "group_engagement_messages_backfilled", f"{target.get('group_name') or target.get('group_link')} 已回填 {inserted_count} 条近期群消息", {"task_id": self.task_id, "target_id": int(target["id"]), "account_id": int(target["account_id"]), "message_count": inserted_count, "latest_message_id": latest_message_id})
        return inserted_count

    async def _on_message(self, event: Any, target: dict) -> None:
        from app.task_runtime import _is_bot_sender, _message_text

        message = event.message
        if bool(getattr(message, "out", False)) or bool(getattr(event, "out", False)):
            return
        text = (await _message_text(message)).strip()
        if not text:
            return
        sender = await event.get_sender()
        if not sender or _is_bot_sender(sender):
            return
        me = await event.client.get_me()
        sender_id = str(getattr(sender, "id", getattr(message, "sender_id", "")) or "")
        own_sender_id = str(getattr(me, "id", "") or "")
        if own_sender_id and sender_id == own_sender_id:
            return
        target_id = int(target["id"])
        message_id = str(getattr(message, "id", "") or "")
        if not message_id:
            return
        sender_username = str(getattr(sender, "username", "") or "")
        sender_name = str(getattr(sender, "first_name", "") or sender_username or getattr(sender, "id", ""))
        inserted = await self._store_message(target_id, int(target["account_id"]), message_id, sender_id, sender_username, sender_name, "incoming", text)
        if not inserted:
            return
        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute("UPDATE group_engagement_targets SET last_inbound_at = CURRENT_TIMESTAMP, updated_at = CURRENT_TIMESTAMP WHERE id = ?", (target_id,))
            await db.commit()

        trigger_kind = await self._message_trigger_kind(event, text, me)
        immediate = bool(trigger_kind)
        mandatory_reply = bool(self.config.get("mandatory_reply_on_mention_or_reply")) and trigger_kind in {"mention", "reply"}
        mode = str(self.config.get("detection_mode") or "hybrid")
        delay = 0 if mandatory_reply else self._analysis_delay(mode, immediate)
        if delay is None:
            return
        previous = self._analysis_tasks.pop(target_id, None)
        if previous:
            previous.cancel()
        task = asyncio.create_task(self._analyze_after(
            target,
            delay,
            bypass_interval=immediate,
            mandatory_reply=mandatory_reply,
            trigger_kind=trigger_kind,
        ))
        if mandatory_reply:
            self._mandatory_analysis_tasks.add(task)
            task.add_done_callback(self._mandatory_analysis_tasks.discard)
        else:
            self._analysis_tasks[target_id] = task

    async def _message_trigger_kind(self, event: Any, text: str, me: Any) -> str:
        lower = text.lower()
        username = str(getattr(me, "username", "") or "").lower()
        if username and f"@{username}" in lower:
            return "mention"
        if getattr(event.message, "is_reply", False):
            with suppress(Exception):
                replied = await event.message.get_reply_message()
                if int(getattr(replied, "sender_id", 0) or 0) == int(getattr(me, "id", 0) or 0):
                    return "reply"
        keywords = [item.strip().lower() for item in re.split(r"[,，\n]+", str(self.config.get("trigger_keywords") or "")) if item.strip()]
        return "keyword" if any(keyword in lower for keyword in keywords) else ""

    async def _is_immediate_trigger(self, event: Any, text: str, me: Any) -> bool:
        return bool(await self._message_trigger_kind(event, text, me))

    @staticmethod
    def _analysis_delay(mode: str, immediate: bool) -> int | None:
        if mode == "keywords":
            return 0 if immediate else None
        if mode == "semantic":
            return 20
        return 0 if immediate else 20

    @staticmethod
    def _analysis_scenario(mode: str, engagement_level: str = "") -> str:
        if engagement_level == "conservative":
            return "group_engagement"
        if engagement_level in {"balanced", "active"}:
            return "group_engagement_natural"
        return "group_engagement_natural" if mode == "semantic" else "group_engagement"

    @staticmethod
    def _engagement_guidance(level: str) -> str:
        if level == "conservative":
            return "介入倾向：克制。仅在被明确提问、需要纠正误解或能补充重要新信息时参与；普通闲聊通常保持沉默。"
        if level == "active":
            return (
                "介入倾向：活跃。重点参考最近 2 至 5 条消息；出现问题、征求意见、连续话题、情绪回应、"
                "玩笑、吐槽、赞同或可用一句短问句自然延续时，优先参与。话题不必与业务知识相关，"
                "也不要求每次提供新信息。仅在纯广告、明显争吵、最近消息完全无法形成语境或刚表达过相同内容时保持沉默。"
            )
        return (
            "介入倾向：平衡。明确问题、情绪回应、轻松接话点或最近几条形成同一话题时可以参与；"
            "允许简短附和或追问，但不要回复每条消息或连续刷屏。"
        )

    @staticmethod
    def _should_auto_send(
        mode: str,
        knowledge: str,
        result: dict,
        confidence: float,
        risk_level: str,
        threshold: float = 0.85,
        *,
        scenario: str = "",
    ) -> bool:
        # Natural-chat prompts explicitly allow non-factual replies without a knowledge base.
        # Fact-oriented prompts still require a configured source before auto-sending.
        natural_scenario = scenario in {"group_engagement_natural", "group_engagement_proactive"}
        source_available = natural_scenario or bool(knowledge.strip()) or (not scenario and mode == "semantic")
        return (
            source_available
            and confidence >= threshold
            and risk_level == "safe"
            and (natural_scenario or bool(result.get("knowledge_grounded")))
            and not bool(result.get("contains_commercial_cta"))
        )

    async def _analyze_after(
        self,
        target: dict,
        delay: int,
        *,
        bypass_interval: bool = False,
        mandatory_reply: bool = False,
        trigger_kind: str = "",
    ) -> None:
        target_id = int(target["id"])
        try:
            if delay:
                await asyncio.sleep(delay)
            if self.status != "running" or (not mandatory_reply and not self._within_active_window()):
                return
            blocked = await self._claim_analysis_slot(target_id, bypass_interval=bypass_interval, force=mandatory_reply)
            if blocked:
                await self._record_analysis_state(target, blocked[0], blocked[1], blocked[2])
                return
            self._analysis_diagnostic_state.pop(target_id, None)
            context = await self._load_context(target_id)
            if not context:
                return
            incoming_context = [item for item in context if str(item.get("direction") or "incoming") == "incoming"]
            if not incoming_context:
                return
            persona_result = await _fetch_target_persona(target)
            persona = persona_result.get("item") or {}
            group_profile = await fetch_group_profile(str(target["group_link"])) or {}
            knowledge = await self._knowledge_base()
            prompt = self._analysis_prompt(
                target,
                context,
                persona,
                group_profile,
                knowledge,
                mandatory_reply=mandatory_reply,
                trigger_kind=trigger_kind,
            )
            mode = str(self.config.get("detection_mode") or "hybrid")
            scenario = self._analysis_scenario(mode, str(self.config.get("engagement_level") or "balanced"))
            result = await self._generate_reply_decision(prompt, scenario=scenario, mandatory_reply=mandatory_reply, trigger_kind=trigger_kind)
            if not result:
                await _log_event("warning", "group_engagement_reply_decision_invalid", f"{target.get('group_name') or target.get('group_link')} 的回复判断未返回有效结果", {"task_id": self.task_id, "target_id": target_id, "context_count": len(context)})
                return
            if not mandatory_reply and not bool(result.get("should_engage")):
                await _log_event("info", "group_engagement_reply_skipped", f"{target.get('group_name') or target.get('group_link')} 本轮保持沉默：{str(result.get('reason') or '当前对话没有合适的接话机会')}", {"task_id": self.task_id, "target_id": target_id, "reason": str(result.get("reason") or ""), "confidence": float(result.get("confidence") or 0), "context_count": len(context)})
                return
            draft = str(result.get("draft_text") or "").strip()
            if not draft:
                await _log_event("warning", "group_engagement_reply_decision_invalid", f"{target.get('group_name') or target.get('group_link')} 的回复判断缺少草稿", {"task_id": self.task_id, "target_id": target_id, "reason": str(result.get("reason") or ""), "context_count": len(context)})
                return
            if is_ai_undeliverable_text(draft):
                await _log_event("warning", "group_engagement_undeliverable_draft", f"{target.get('group_name') or target.get('group_link')} 的 AI 草稿为拒绝或异常提示，已拦截且未发送", {"task_id": self.task_id, "target_id": target_id, "context_count": len(context)})
                return
            confidence = max(0.0, min(float(result.get("confidence") or 0), 1.0))
            risk_level = str(result.get("risk_level") or "review").lower()
            source_id = str(result.get("source_message_id") or incoming_context[-1]["tg_message_id"] or "")
            source = next((item for item in incoming_context if str(item["tg_message_id"]) == source_id), incoming_context[-1])
            source_id = str(source.get("tg_message_id") or "")
            use_reply = bool(result.get("suggest_reply_reference")) and bool(self.config.get("allow_reply_reference")) and bool(source_id)
            username = str(source.get("sender_username") or "")
            use_mention = bool(result.get("suggest_user_mention")) and bool(self.config.get("allow_user_mention")) and bool(username)
            auto_send_threshold = max(50, min(int(self.config.get("auto_send_confidence_threshold") or 85), 100)) / 100
            safe_to_auto_send = self._should_auto_send(
                mode, knowledge, result, confidence, risk_level, auto_send_threshold,
                scenario=scenario,
            )
            mandatory_safe_to_send = (
                mandatory_reply
                and risk_level == "safe"
                and bool(result.get("knowledge_grounded"))
                and not bool(result.get("contains_commercial_cta"))
            )
            auto_send = mandatory_safe_to_send or (bool(self.config.get("auto_send_enabled")) and safe_to_auto_send)
            inserted = await self._insert_opportunity(
                target, "reply", [str(item["tg_message_id"]) for item in context], source_id,
                str(source.get("sender_id") or ""), username, str(result.get("reason") or ""), confidence,
                "safe" if auto_send else "review", draft, use_reply, use_mention,
                "approved" if auto_send else "pending_review", mandatory_reply=mandatory_reply,
            )
            if inserted:
                delivery = "符合自动发送条件，已进入发送队列" if auto_send else "已生成草稿，等待审核"
                await _log_event("info", "group_engagement_reply_opportunity_created", f"{target.get('group_name') or target.get('group_link')}：{delivery}", {"task_id": self.task_id, "target_id": target_id, "reason": str(result.get("reason") or ""), "confidence": confidence, "auto_send": auto_send, "auto_send_threshold": auto_send_threshold})
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            await _log_event("warning", "group_engagement_analysis_failed", f"AI 群组互动分析失败：{exc}", {"task_id": self.task_id, "target_id": target_id, "error": str(exc)})
        finally:
            if self._analysis_tasks.get(target_id) is asyncio.current_task():
                self._analysis_tasks.pop(target_id, None)

    async def _generate_reply_decision(self, prompt: str, *, scenario: str, mandatory_reply: bool, trigger_kind: str) -> dict:
        try:
            response = await generate_ai_text(prompt, scenario=scenario, max_tokens=700)
            result = _json_object(response)
        except Exception:
            if not mandatory_reply:
                raise
            result = {}
        if not mandatory_reply:
            return result
        if result and str(result.get("draft_text") or "").strip() and not is_ai_undeliverable_text(result.get("draft_text")):
            result["should_engage"] = True
            return result
        retry_prompt = "\n".join([
            prompt,
            "程序级强制要求：这是用户直接 @ 当前账号或引用当前账号消息的事件，必须生成一条简短、自然且安全的回复。",
            "不得返回 should_engage=false，draft_text 不得为空；不确定事实时只确认已看到消息，不得编造信息。",
        ])
        try:
            retry_result = _json_object(await generate_ai_text(retry_prompt, scenario=scenario, max_tokens=700))
        except Exception:
            retry_result = {}
        if retry_result and str(retry_result.get("draft_text") or "").strip() and not is_ai_undeliverable_text(retry_result.get("draft_text")):
            retry_result["should_engage"] = True
            return retry_result
        return {}

    async def _claim_analysis_slot(self, target_id: int, *, bypass_interval: bool = False, force: bool = False) -> tuple[str, str, dict] | None:
        async with aiosqlite.connect(DB_PATH) as db:
            cursor = await db.execute(
                """
                SELECT cooldown_until,
                       EXISTS(
                           SELECT 1 FROM group_engagement_opportunities
                           WHERE target_id = ? AND status IN ('pending_review', 'approved')
                       ) AS has_open_opportunity
                FROM group_engagement_targets WHERE id = ?
                """,
                (target_id, target_id),
            )
            row = await cursor.fetchone()
            await cursor.close()
        if not force and row and bool(row[1]):
            return "open_opportunity", "已有待审核或待发送内容，本轮不再调用 AI", {}
        if not force and row and row[0]:
            try:
                cooldown_until = datetime.fromisoformat(str(row[0]).replace("Z", "+00:00"))
                if cooldown_until.tzinfo is None:
                    cooldown_until = cooldown_until.replace(tzinfo=timezone.utc)
                if cooldown_until > datetime.now(timezone.utc):
                    return "send_cooldown", "同群仍在发送冷却中，本轮不调用 AI", {"cooldown_until": str(row[0])}
            except ValueError:
                pass
        now = asyncio.get_running_loop().time()
        interval = max(30, int(self.config.get("analysis_interval_seconds") or 300))
        remaining = interval - (now - self._last_analysis_started_at.get(target_id, 0.0))
        if not bypass_interval and remaining > 0:
            return "analysis_interval", f"AI 判断间隔未到，还需约 {max(1, int(remaining))} 秒", {"remaining_seconds": max(1, int(remaining)), "interval_seconds": interval}
        self._last_analysis_started_at[target_id] = now
        return None

    async def _record_analysis_state(self, target: dict, state: str, message: str, details: dict | None = None) -> None:
        target_id = int(target["id"])
        if self._analysis_diagnostic_state.get(target_id) == state:
            return
        self._analysis_diagnostic_state[target_id] = state
        await _log_event("info", "group_engagement_analysis_throttled", f"{target.get('group_name') or target.get('group_link')}：{message}", {"task_id": self.task_id, "target_id": target_id, "state": state, **(details or {})})

    def _analysis_prompt(
        self,
        target: dict,
        context: list[dict],
        persona: dict,
        group_profile: dict,
        knowledge: str,
        *,
        mandatory_reply: bool = False,
        trigger_kind: str = "",
    ) -> str:
        lines: list[str] = []
        for item in context:
            speaker = "当前客服账号（自己发言）"
            if str(item.get("direction") or "incoming") != "outgoing":
                speaker = f"{item['sender_name']} (@{item['sender_username'] or '-'})"
            lines.append(f"[{item['tg_message_id']}] {speaker}: {item['text']}")
        trigger_instruction = ""
        if mandatory_reply:
            trigger_label = "直接 @ 了当前账号" if trigger_kind == "mention" else "引用或回复了当前账号发出的消息"
            trigger_instruction = f"程序级触发：最新用户消息{trigger_label}；必须回应，should_engage 必须为 true，draft_text 不得为空。"
        return "\n".join(filter(None, [
            f"群：{target.get('group_name') or target.get('group_link')}",
            f"客服人设：{json.dumps(_prompt_persona(persona), ensure_ascii=False)}",
            _persona_control_instruction(persona),
            f"群画像：{json.dumps(group_profile, ensure_ascii=False)}",
            f"业务知识：{knowledge[:5000] or '未配置；不得编造业务事实。'}",
            f"任务允许引用原消息：{'是' if self.config.get('allow_reply_reference') else '否'}",
            f"任务允许 @ 用户：{'是' if self.config.get('allow_user_mention') else '否'}",
            trigger_instruction,
            self._engagement_guidance(str(self.config.get("engagement_level") or "balanced")),
            "标记为“当前客服账号（自己发言）”的内容只能作为上下文，绝不能当成群成员的新发言或回复对象。",
            "近期对话：", *lines,
        ]))

    async def _knowledge_base(self) -> str:
        source = str(self.config.get("ai_knowledge_base_source") or "default")
        if source == "custom":
            return str(self.config.get("ai_knowledge_base") or "")
        from app.db import fetch_knowledge_bases

        bases = await fetch_knowledge_bases()
        selected_id = int(self.config.get("ai_knowledge_base_id") or 0)
        if source == "select" and selected_id:
            selected = next((item for item in bases if int(item.get("id") or 0) == selected_id), None)
            return str((selected or {}).get("content") or "")
        default = next((item for item in bases if bool(item.get("is_default"))), None)
        return str((default or {}).get("content") or "")

    async def _store_message(self, target_id: int, account_id: int, message_id: str, sender_id: str, username: str, sender_name: str, direction: str, text: str) -> bool:
        async with aiosqlite.connect(DB_PATH) as db:
            if direction == "outgoing":
                await db.execute(
                    """
                    UPDATE group_engagement_opportunities
                    SET status = 'rejected', error_message = '来源消息是当前账号自己的发言，已自动取消', updated_at = CURRENT_TIMESTAMP
                    WHERE task_id = ? AND target_id = ? AND source_message_id = ?
                      AND status IN ('pending_review', 'approved')
                    """,
                    (self.task_id, target_id, message_id),
                )
                await db.execute(
                    "DELETE FROM group_engagement_messages WHERE task_id = ? AND target_id = ? AND tg_message_id = ? AND direction = 'incoming'",
                    (self.task_id, target_id, message_id),
                )
            elif direction == "incoming":
                cursor = await db.execute(
                    "SELECT 1 FROM group_engagement_messages WHERE task_id = ? AND target_id = ? AND tg_message_id = ? AND direction = 'outgoing' LIMIT 1",
                    (self.task_id, target_id, message_id),
                )
                is_own_sent_message = await cursor.fetchone()
                await cursor.close()
                if is_own_sent_message:
                    return False
            cursor = await db.execute(
                """
                INSERT OR IGNORE INTO group_engagement_messages(task_id, target_id, account_id, tg_message_id, sender_id, sender_username, sender_name, direction, text)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (self.task_id, target_id, account_id, message_id, sender_id, username, sender_name, direction, text[:4000]),
            )
            inserted = cursor.rowcount > 0
            await cursor.close()
            await db.execute("DELETE FROM group_engagement_messages WHERE task_id = ? AND created_at < datetime('now', '-7 days')", (self.task_id,))
            await db.execute(
                "DELETE FROM group_engagement_messages WHERE target_id = ? AND id NOT IN (SELECT id FROM group_engagement_messages WHERE target_id = ? ORDER BY id DESC LIMIT 200)",
                (target_id, target_id),
            )
            await db.commit()
        return inserted

    async def _load_context(self, target_id: int) -> list[dict]:
        async with aiosqlite.connect(DB_PATH) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                "SELECT * FROM group_engagement_messages WHERE target_id = ? ORDER BY id DESC LIMIT ?",
                (target_id, int(self.config.get("context_message_limit") or 20)),
            )
            rows = [dict(row) for row in await cursor.fetchall()]
            await cursor.close()
        rows.reverse()
        return rows

    async def _insert_opportunity(
        self,
        target: dict,
        opportunity_type: str,
        source_ids: list[str],
        source_id: str,
        user_id: str,
        username: str,
        reason: str,
        confidence: float,
        risk: str,
        draft: str,
        use_reply: bool,
        use_mention: bool,
        status: str,
        *,
        mandatory_reply: bool = False,
    ) -> bool:
        async with aiosqlite.connect(DB_PATH) as db:
            cursor = await db.execute(
                "SELECT 1 FROM group_engagement_opportunities WHERE task_id = ? AND target_id = ? AND source_message_id = ? AND opportunity_type = ? LIMIT 1",
                (self.task_id, int(target["id"]), source_id, opportunity_type),
            )
            exists = await cursor.fetchone()
            await cursor.close()
            if exists:
                return False
            expiry = f"+{int(self.config.get('review_expiry_minutes') or 30)} minutes"
            await db.execute(
                """
                INSERT INTO group_engagement_opportunities(
                    task_id, target_id, account_id, opportunity_type, source_message_ids, source_message_id,
                    target_user_id, target_username, trigger_reason, confidence, risk_level, draft_text,
                    use_reply_reference, use_user_mention, status, mandatory_reply, expires_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now', ?))
                """,
                (self.task_id, int(target["id"]), int(target["account_id"]), opportunity_type, json.dumps(source_ids, ensure_ascii=True), source_id, user_id, username, reason[:500], confidence, risk, draft[:4000], 1 if use_reply else 0, 1 if use_mention else 0, status, 1 if mandatory_reply else 0, expiry),
            )
            await _prune_group_engagement_opportunities(
                db,
                self.task_id,
                int(self.config.get("opportunity_retention_limit") or 0),
            )
            await db.commit()
        return True

    async def _sender_loop(self) -> None:
        while self.status == "running":
            try:
                items = await self._approved_opportunities(mandatory_only=not self._within_active_window())
                for item in items:
                    await self._send_opportunity(item)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                await _log_event("error", "group_engagement_sender_loop_error", f"AI 群组互动发送循环异常：{exc}", {"task_id": self.task_id, "error": str(exc)})
            await asyncio.sleep(2)

    async def _approved_opportunities(self, *, mandatory_only: bool = False) -> list[dict]:
        async with aiosqlite.connect(DB_PATH) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                """
                SELECT o.*, t.group_link, t.group_name, t.cooldown_until, t.status AS target_status
                FROM group_engagement_opportunities o
                JOIN group_engagement_targets t ON t.id = o.target_id
                WHERE o.task_id = ? AND o.status = 'approved'
                  AND t.status = 'monitoring'
                  AND (? = 0 OR o.mandatory_reply = 1)
                  AND (t.cooldown_until IS NULL OR t.cooldown_until <= CURRENT_TIMESTAMP)
                ORDER BY o.id LIMIT 10
                """,
                (self.task_id, 1 if mandatory_only else 0),
            )
            items = [dict(row) for row in await cursor.fetchall()]
            await cursor.close()
        return items

    async def _send_opportunity(self, item: dict) -> None:
        from app.task_runtime import _check_group_message_risk, _record_action

        if not bool(item.get("mandatory_reply")) and str(item.get("opportunity_type") or "") == "reply" and str(item.get("risk_level") or "") == "safe" and await self._daily_limit_reached(item):
            return
        text = str(item.get("draft_text") or "").strip()
        if not text or is_ai_undeliverable_text(text):
            await self._fail_opportunity(int(item["id"]), "AI 拒绝生成或返回异常内容，已拦截且未发送")
            await _log_event("warning", "group_engagement_undeliverable_draft", "AI 群组互动草稿为拒绝或异常提示，已拦截且未发送", {"task_id": self.task_id, "opportunity_id": int(item["id"]), "target_id": int(item["target_id"])})
            return
        if not await self._claim_license_send_slot(item):
            return
        account_id = int(item["account_id"])
        client = TELEGRAM_CLIENTS.get(account_id)
        if not client or not client.is_connected():
            ready = await _ensure_account_runtime_ready(account_id, task_id=self.task_id, action="group_msg_passive")
            client = TELEGRAM_CLIENTS.get(account_id)
            if ready.get("ok") and client and client.is_connected():
                pass
            elif bool(item.get("mandatory_reply")):
                await self._defer_opportunity(int(item["id"]), int(item["target_id"]), str(ready.get("message") or "账号未连接，等待自动恢复后重试"), 30)
                return
            else:
                await self._fail_opportunity(int(item["id"]), str(ready.get("message") or "账号未连接"))
                return
        group_link = str(item["group_link"])
        risk = await _check_group_message_risk(account_id, _resolve_group_target(group_link), action="group_msg_passive")
        if not risk.get("allow"):
            await self._fail_opportunity(int(item["id"]), str(risk.get("reason") or risk.get("message") or "风控阻止"))
            return
        username = str(item.get("target_username") or "").strip().lstrip("@")
        if bool(item.get("use_user_mention")) and bool(self.config.get("allow_user_mention")) and username and f"@{username}" not in text:
            text = f"@{username} {text}"
        kwargs: dict[str, Any] = {}
        if bool(item.get("use_reply_reference")) and bool(self.config.get("allow_reply_reference")) and str(item.get("source_message_id") or "").isdigit():
            kwargs["reply_to"] = int(item["source_message_id"])
        try:
            group_target = _resolve_group_target(group_link)
            async with typing_feedback(client, group_target):
                sent = await client.send_message(group_target, text, **kwargs)
            sent_id = str(getattr(sent, "id", "") or "")
            await _record_action(account_id, "gmsg", _resolve_group_target(group_link))
            await self._store_message(int(item["target_id"]), account_id, sent_id, "", "", str(self.config.get("assistant_name") or "AI客服"), "outgoing", text)
            cooldown = max(0, int(self.config.get("group_cooldown_seconds") or 900))
            async with aiosqlite.connect(DB_PATH) as db:
                await db.execute(
                    "UPDATE group_engagement_opportunities SET status = 'sent', sent_message_id = ?, sent_at = CURRENT_TIMESTAMP, error_message = '', updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (sent_id, int(item["id"])),
                )
                await db.execute(
                    "UPDATE tasks SET engagement_sent_total = engagement_sent_total + 1, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (self.task_id,),
                )
                await db.execute("UPDATE group_engagement_targets SET last_action_at = CURRENT_TIMESTAMP, last_proactive_at = CASE WHEN ? = 'proactive' THEN CURRENT_TIMESTAMP ELSE last_proactive_at END, cooldown_until = datetime('now', ?), updated_at = CURRENT_TIMESTAMP WHERE id = ?", (str(item["opportunity_type"]), f"+{cooldown} seconds", int(item["target_id"])))
                await db.commit()
            await _log_event("info", "group_engagement_message_sent", f"AI 群组互动已发送到 {item.get('group_name') or group_link}", {"task_id": self.task_id, "opportunity_id": int(item["id"]), "account_id": account_id, "group_link": group_link, "reply_reference": bool(kwargs), "user_mention": bool(item.get("use_user_mention"))})
        except Exception as exc:
            analysis = analyze_send_error(str(exc))
            if analysis.category == CATEGORY_FLOODWAIT:
                seconds = int(getattr(exc, "seconds", 0) or 0)
                if seconds <= 0:
                    match = re.search(r"(?:FLOOD_WAIT|FLOODWAIT)[_\s]*(\d+)", str(exc), flags=re.I)
                    seconds = int(match.group(1)) if match else 60
                async with aiosqlite.connect(DB_PATH) as db:
                    await db.execute(
                        "UPDATE group_engagement_opportunities SET status = 'approved', error_message = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                        (analysis.friendly_message[:500], int(item["id"])),
                    )
                    await db.execute(
                        "UPDATE group_engagement_targets SET cooldown_until = datetime('now', ?), error_message = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                        (f"+{max(1, seconds)} seconds", analysis.friendly_message[:500], int(item["target_id"])),
                    )
                    await db.commit()
                return
            if analysis.is_retryable:
                if bool(item.get("mandatory_reply")):
                    await self._defer_opportunity(int(item["id"]), int(item["target_id"]), analysis.friendly_message or str(exc), 60)
                else:
                    await self._fail_opportunity(int(item["id"]), analysis.friendly_message or str(exc))
                    async with aiosqlite.connect(DB_PATH) as db:
                        await db.execute(
                            "UPDATE group_engagement_targets SET status = 'monitoring', cooldown_until = datetime('now', '+60 seconds'), error_message = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                            ((analysis.friendly_message or str(exc))[:500], int(item["target_id"])),
                        )
                        await db.commit()
            else:
                await self._fail_opportunity(int(item["id"]), analysis.friendly_message or str(exc))
                await self._set_target_error(int(item["target_id"]), analysis.friendly_message or str(exc))

    async def _claim_license_send_slot(self, item: dict) -> bool:
        quota = await fetch_license_quota()
        is_automatic = str(item.get("risk_level") or "") == "safe" and not bool(item.get("mandatory_reply"))
        if is_automatic and not bool(quota.get("allow_group_engagement_auto_send", False)):
            async with aiosqlite.connect(DB_PATH) as db:
                await db.execute(
                    "UPDATE group_engagement_opportunities SET status = 'pending_review', error_message = '当前套餐不支持自动发送，请人工审核后发送或升级套餐', updated_at = CURRENT_TIMESTAMP WHERE id = ? AND status = 'approved'",
                    (int(item["id"]),),
                )
                await db.commit()
            return False
        limit = int(quota.get("max_daily_group_engagement_sends") or 0)
        db = await aiosqlite.connect(DB_PATH, timeout=30.0)
        try:
            await db.execute("BEGIN IMMEDIATE")
            if limit > 0:
                cursor = await db.execute(
                    """
                    SELECT COUNT(*) FROM group_engagement_opportunities
                    WHERE status IN ('sending', 'sent')
                      AND date(COALESCE(sent_at, updated_at), 'localtime') = date('now', 'localtime')
                    """,
                )
                row = await cursor.fetchone()
                await cursor.close()
                used = int(row[0] or 0) if row else 0
                if used >= limit:
                    await db.execute(
                        "UPDATE group_engagement_opportunities SET status = 'pending_review', error_message = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ? AND status = 'approved'",
                        (f"当前套餐每日最多发送 {limit} 条 AI 群互动消息，额度将在次日重置", int(item["id"])),
                    )
                    await db.commit()
                    await _log_event(
                        "warning",
                        "group_engagement_daily_license_limit_reached",
                        f"AI 群互动已达到当前套餐每日 {limit} 条发送上限，待发送内容已退回审核",
                        {"task_id": self.task_id, "opportunity_id": int(item["id"]), "used": used, "limit": limit, "license_blocked": True},
                    )
                    return False
            cursor = await db.execute(
                "UPDATE group_engagement_opportunities SET status = 'sending', error_message = '', updated_at = CURRENT_TIMESTAMP WHERE id = ? AND status = 'approved'",
                (int(item["id"]),),
            )
            claimed = int(cursor.rowcount or 0) > 0
            await cursor.close()
            if not claimed:
                cursor = await db.execute("SELECT 1 FROM group_engagement_opportunities WHERE id = ?", (int(item["id"]),))
                exists = await cursor.fetchone()
                await cursor.close()
                if not exists:
                    claimed = True
            await db.commit()
            return claimed
        except Exception:
            await db.rollback()
            raise
        finally:
            await db.close()

    async def _daily_limit_reached(self, item: dict) -> bool:
        limit = int(self.config.get("daily_auto_reply_limit") or 0)
        if limit <= 0:
            return True
        async with aiosqlite.connect(DB_PATH) as db:
            cursor = await db.execute(
                "SELECT COUNT(*) FROM group_engagement_opportunities WHERE target_id = ? AND opportunity_type = 'reply' AND risk_level = 'safe' AND status = 'sent' AND date(updated_at, 'localtime') = date('now', 'localtime')",
                (int(item["target_id"]),),
            )
            row = await cursor.fetchone()
            await cursor.close()
        return int(row[0] or 0) >= limit if row else False

    async def _proactive_loop(self) -> None:
        while self.status == "running":
            try:
                quota = await fetch_license_quota()
                if bool(self.config.get("proactive_enabled")) and bool(quota.get("allow_group_engagement_proactive", False)) and self._within_active_window():
                    for target in self.targets:
                        if int(target["id"]) not in self._target_clients:
                            continue
                        await self._consider_proactive(target)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                await _log_event("warning", "group_engagement_proactive_loop_error", f"主动内容分析失败：{exc}", {"task_id": self.task_id, "error": str(exc)})
            await asyncio.sleep(300)

    async def _consider_proactive(self, target: dict) -> None:
        target_id = int(target["id"])
        limit = int(self.config.get("daily_proactive_limit") or 0)
        if limit > 0:
            async with aiosqlite.connect(DB_PATH) as db:
                cursor = await db.execute("SELECT COUNT(*) FROM group_engagement_opportunities WHERE target_id = ? AND opportunity_type = 'proactive' AND date(created_at, 'localtime') = date('now', 'localtime') AND status NOT IN ('rejected', 'expired', 'ignored')", (target_id,))
                row = await cursor.fetchone()
                await cursor.close()
            if row and int(row[0] or 0) >= limit:
                await self._record_proactive_state(target, "daily_limit", f"主动建议今日已达上限 {limit}", {"daily_limit": limit})
                return
        context = await self._load_context(target_id)
        incoming_context = [item for item in context if str(item.get("direction") or "incoming") == "incoming"]
        incoming_count = len(incoming_context)
        latest_message_id = str(incoming_context[-1].get("tg_message_id") or "") if incoming_context else ""
        if incoming_count < 3:
            await self._record_proactive_state(target, f"insufficient_context:{incoming_count}:{latest_message_id}", f"主动检查等待更多群消息：当前 {incoming_count}/3 条", {"incoming_count": incoming_count, "required_count": 3})
            return
        if latest_message_id and self._last_proactive_message_id.get(target_id) == latest_message_id:
            await self._record_proactive_state(target, f"no_new_messages:{latest_message_id}", "主动检查等待新消息，不重复消耗 Token", {"incoming_count": incoming_count})
            return
        blocked = await self._claim_analysis_slot(target_id)
        if blocked:
            await self._record_proactive_state(target, f"blocked:{blocked[0]}", blocked[1], blocked[2])
            return
        self._last_proactive_message_id[target_id] = latest_message_id
        knowledge = await self._knowledge_base()
        persona = (await _fetch_target_persona(target)).get("item") or {}
        group_profile = await fetch_group_profile(str(target["group_link"])) or {}
        prompt = self._proactive_prompt(target, context, persona, group_profile, knowledge)
        result = _json_object(await generate_ai_text(prompt, scenario="group_engagement_proactive", max_tokens=500))
        if not result:
            await self._record_proactive_state(target, f"invalid:{latest_message_id}", "主动检查未返回有效判断", {"incoming_count": incoming_count}, level="warning")
            return
        if not bool(result.get("should_engage")):
            reason = str(result.get("reason") or "当前话题暂时没有自然的参与点")
            await self._record_proactive_state(target, f"declined:{latest_message_id}", f"主动检查本轮保持沉默：{reason}", {"reason": reason, "confidence": float(result.get("confidence") or 0), "incoming_count": incoming_count})
            return
        draft = str(result.get("draft_text") or "").strip()
        if not draft:
            await self._record_proactive_state(target, f"draft_missing:{latest_message_id}", "主动检查判断可参与，但没有生成有效草稿", {"incoming_count": incoming_count}, level="warning")
            return
        if is_ai_undeliverable_text(draft):
            await self._record_proactive_state(target, f"undeliverable:{latest_message_id}", "AI 返回拒绝或异常提示，已拦截且未发送", {"incoming_count": incoming_count}, level="warning")
            return
        confidence = max(0.0, min(float(result.get("confidence") or 0), 1.0))
        risk_level = str(result.get("risk_level") or "review").lower()
        auto_send_threshold = max(50, min(int(self.config.get("auto_send_confidence_threshold") or 85), 100)) / 100
        auto_send = bool(self.config.get("auto_send_enabled")) and self._should_auto_send(
            "semantic", knowledge, result, confidence, risk_level, auto_send_threshold,
            scenario="group_engagement_proactive",
        )
        inserted = await self._insert_opportunity(target, "proactive", [str(item["tg_message_id"]) for item in context], f"proactive:{datetime.now(timezone.utc).date().isoformat()}", "", "", str(result.get("reason") or "当前话题存在自然参与机会"), confidence, "safe" if auto_send else "review", draft, False, False, "approved" if auto_send else "pending_review")
        if inserted:
            message = "主动内容符合自动发送条件，已进入发送队列" if auto_send else "主动内容草稿已生成，等待审核"
            await self._record_proactive_state(target, f"created:{latest_message_id}", message, {"confidence": confidence, "incoming_count": incoming_count, "auto_send": auto_send, "auto_send_threshold": auto_send_threshold})

    async def _record_proactive_state(self, target: dict, state: str, message: str, details: dict | None = None, *, level: str = "info") -> None:
        target_id = int(target["id"])
        if self._proactive_diagnostic_state.get(target_id) == state:
            return
        self._proactive_diagnostic_state[target_id] = state
        await _log_event(level, "group_engagement_proactive_status", f"{target.get('group_name') or target.get('group_link')}：{message}", {"task_id": self.task_id, "target_id": target_id, "state": state, **(details or {})})

    def _proactive_prompt(self, target: dict, context: list[dict], persona: dict, group_profile: dict, knowledge: str) -> str:
        return "\n".join([
            f"群：{target.get('group_name') or target.get('group_link')}",
            f"人设：{json.dumps(_prompt_persona(persona), ensure_ascii=False)}",
            _persona_control_instruction(persona),
            f"群画像：{json.dumps(group_profile, ensure_ascii=False)}",
            f"业务知识：{knowledge[:5000] or '未配置；可以参与无事实主张的日常聊天，但不得编造产品或外部事实。'}",
            self._engagement_guidance(str(self.config.get("engagement_level") or "balanced")),
            "标记为“当前客服账号（自己发言）”的内容只能作为上下文，绝不能当成群成员的新发言或新的主动互动触发。",
            "群聊：", *[
                f"{'当前客服账号（自己发言）' if str(item.get('direction') or 'incoming') == 'outgoing' else item['sender_name']}: {item['text']}"
                for item in context
            ],
        ])

    def _within_active_window(self) -> bool:
        start = str(self.config.get("active_window_start") or "09:00")[:5]
        end = str(self.config.get("active_window_end") or "22:00")[:5]
        now = datetime.now().strftime("%H:%M")
        return start <= now <= end if start <= end else now >= start or now <= end

    async def _fail_opportunity(self, opportunity_id: int, error: str) -> None:
        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute("UPDATE group_engagement_opportunities SET status = 'failed', error_message = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?", (error[:500], opportunity_id))
            await db.commit()

    async def _defer_opportunity(self, opportunity_id: int, target_id: int, error: str, delay_seconds: int) -> None:
        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute(
                "UPDATE group_engagement_opportunities SET status = 'approved', error_message = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                (error[:500], opportunity_id),
            )
            await db.execute(
                "UPDATE group_engagement_targets SET cooldown_until = datetime('now', ?), error_message = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                (f"+{max(1, delay_seconds)} seconds", error[:500], target_id),
            )
            await db.commit()

    async def _set_target_error(self, target_id: int, error: str) -> None:
        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute("UPDATE group_engagement_targets SET status = 'exception', error_message = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?", (error[:500], target_id))
            await db.commit()
