from __future__ import annotations

from fastapi import APIRouter
from fastapi import Request
from pydantic import BaseModel
import aiosqlite

from app.db import DB_PATH

from app.db import bulk_import_proxies
from app.db import bulk_import_tg_resources
from app.db import bulk_delete_tg_resources
from app.db import bulk_update_tg_resource_category
from app.db import bulk_delete_accounts
from app.db import bulk_assign_account_proxies
from app.db import bulk_move_accounts_to_group
from app.db import bulk_set_accounts_online
from app.db import clear_logs
from app.db import cancel_account_login
from app.db import confirm_account_login_code
from app.db import confirm_account_login_password
from app.db import copy_risk_template
from app.db import copy_knowledge_base
from app.db import create_account
from app.db import create_account_group
from app.db import create_api_profile
from app.db import create_knowledge_base
from app.db import create_proxy
from app.db import create_proxy_subscription
from app.db import create_risk_template
from app.db import create_task
from app.db import create_tg_resource
from app.db import create_tg_resource_category
from app.db import delete_account
from app.db import delete_account_group
from app.db import delete_api_profile
from app.db import delete_knowledge_base
from app.db import delete_risk_template
from app.db import delete_proxy
from app.db import delete_proxy_subscription
from app.db import delete_task
from app.db import delete_tg_resource
from app.db import delete_tg_resource_category
from app.db import fetch_accounts
from app.db import fetch_account_profile
from app.db import fetch_account_groups
from app.db import fetch_api_profiles
from app.db import fetch_logs
from app.db import fetch_knowledge_bases
from app.db import fetch_account_login_devices
from app.db import fetch_proxies
from app.db import fetch_proxy_subscriptions
from app.db import fetch_proxy_runtime_status
from app.db import fetch_risk_templates
from app.db import fetch_settings
from app.db import fetch_tasks
from app.db import fetch_tg_resources
from app.db import fetch_tg_resource_categories
from app.db import fetch_tg_resource_usage
from app.db import fetch_conversations
from app.db import fetch_conversation_messages
from app.db import fetch_forward_records
from app.db import fetch_group_message_records
from app.db import refresh_task_group_snapshot
from app.db import refresh_tg_resource
from app.db import import_session_files
from app.db import import_legacy_api_profiles
from app.db import import_legacy_accounts
from app.db import import_legacy_tasks
from app.db import save_settings
from app.db import save_logged_in_account
from app.db import refresh_proxy_subscription
from app.db import set_default_knowledge_base
from app.db import speed_test_proxy_subscription
from app.db import speed_test_proxy_subscription_node
from app.db import restart_proxy_runtime_service
from app.db import retry_group_message_failed_records
from app.db import retry_group_message_record
from app.db import stop_proxy_runtime_service
from app.db import set_proxy_subscription_enabled
from app.db import set_proxy_enabled
from app.db import test_proxy
from app.db import update_account
from app.db import update_account_profile
from app.db import update_account_group
from app.db import update_api_profile
from app.db import update_knowledge_base
from app.db import update_proxy
from app.db import update_proxy_subscription
from app.db import update_risk_template
from app.db import update_task
from app.db import update_tg_resource
from app.db import update_tg_resource_category
from app.db import validate_account
from app.db import set_account_online
from app.db import set_account_message_notifications_enabled
from app.db import send_conversation_message
from app.db import set_task_status
from app.db import set_conversation_status
from app.db import set_conversation_notifications_enabled
from app.db import delete_conversation
from app.db import start_account_login
from app.db import fetch_customers
from app.db import create_customer
from app.db import update_customer
from app.db import delete_customer
from app.db import batch_tag_customers
from app.db import batch_delete_customers
from app.db import fetch_customer_stats
from app.db import send_customer_message
from app.db import fetch_contacts
from app.db import get_contact
from app.db import promote_contact_to_customer
from app.db import update_contact_tags
from app.db import delete_contact
from app.db import batch_delete_contacts
from app.db import batch_promote_contacts
from app.db import fetch_contact_stats
from app.db import fetch_license_state
from app.db import _check_account_risk
from app.db import activate_license_key
from app.db import refresh_license_state
from app.db import deactivate_license_state
from app.db import save_group_profile
from app.db import fetch_group_profile
from app.db import clear_group_profiles
from app.ai_preview import AiQuotaError
from app.ai_preview import generate_first_reply_preview
from app.ai_preview import generate_group_message_preview
from app.ai_preview import test_ai_settings
from app.ai_preview import analyze_group_profile


router = APIRouter(prefix="/api")


async def _check_group_reply_risk(account_id: int, group_link: str) -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        return await _check_account_risk(db, account_id, "group_msg_passive", target_key=group_link)


async def _record_group_reply_action(account_id: int, group_link: str) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO action_counters(account_id, kind, target_key) VALUES (?, 'gmsg', ?)",
            (account_id, str(group_link or "").strip()),
        )
        await db.commit()


class SettingsPayload(BaseModel):
    session_dir: str | None = None
    tdata_dir: str | None = None
    log_dir: str | None = None
    socks5_port_start: int | None = None
    socks5_port_end: int | None = None
    debug_mode: bool | None = None
    ai_mode: str | None = None
    ai_provider: str | None = None
    ai_api_key: str | None = None
    ai_model_name: str | None = None
    ai_base_url: str | None = None


class AiSettingsTestPayload(BaseModel):
    ai_mode: str = "builtin"
    ai_provider: str = "openai"
    ai_api_key: str = ""
    ai_model_name: str = ""
    ai_base_url: str = ""


class ProxyPayload(BaseModel):
    name: str
    proxy_type: str = "socks5"
    proxy_host: str
    proxy_port: int
    username: str = ""
    password: str = ""


class BulkProxyPayload(BaseModel):
    text: str


class ProxySubscriptionPayload(BaseModel):
    name: str = ""
    subscription_url: str


class AccountGroupPayload(BaseModel):
    name: str
    description: str = ""
    api_profile_id: int | None = None
    default_proxy_id: int | None = None
    risk_policy: str = ""


class AccountPayload(BaseModel):
    phone: str
    display_name: str = ""
    group_id: int | None = None
    api_profile_id: int | None = None
    api_source: str = ""
    proxy_id: int | None = None
    proxy_timeout_seconds: int | None = None
    session_path: str = ""


class AccountBatchDeletePayload(BaseModel):
    account_ids: list[int]


class AccountBatchMoveGroupPayload(BaseModel):
    account_ids: list[int]
    group_id: int | None = None


class AccountBatchOnlinePayload(BaseModel):
    account_ids: list[int]
    online: bool = True


class AccountBatchAssignProxyPayload(BaseModel):
    account_ids: list[int]
    source_type: str


class AccountOnlinePayload(BaseModel):
    online: bool


class AccountMessageNotificationsPayload(BaseModel):
    enabled: bool


class AccountProfilePayload(BaseModel):
    full_name: str = ""
    username: str = ""
    bio: str = ""
    avatar_base64: str = ""


class AccountLoginStartPayload(BaseModel):
    phone: str
    api_profile_id: int | None = None
    proxy_id: int | None = None


class AccountLoginCodePayload(BaseModel):
    code: str


class AccountLoginPasswordPayload(BaseModel):
    password: str


class ProxyEnabledPayload(BaseModel):
    enabled: bool


class ProxySubscriptionNodeSpeedTestPayload(BaseModel):
    node_key: str


class SessionImportPayload(BaseModel):
    directory: str
    group_id: int | None = None
    api_profile_id: int | None = None
    api_source: str = ""
    proxy_id: int | None = None


class RiskTemplatePayload(BaseModel):
    name: str
    hour: int = 0
    day: int = 0
    dm_interval_seconds: int = 0
    join_day: int = 0
    gmsg_hour: int = 0
    gmsg_day: int = 0
    cross_group_message_interval_seconds: int = 0
    passive_reply_unlimited: bool = False
    note: str = ""
    color: str = "#0F6CBD"


class KnowledgeBasePayload(BaseModel):
    name: str
    content: str = ""
    is_default: bool = False


class ApiProfilePayload(BaseModel):
    name: str
    api_id: str
    api_hash: str
    device_model: str = ""
    system_version: str = ""
    app_version: str = ""
    lang_code: str = ""
    system_lang_code: str = ""
    lang_pack: str = ""
    description: str = ""
    is_default: bool = False


class TaskPayload(BaseModel):
    name: str
    category: str = "monitor"
    behavior_mode: str = "dm"
    daily_user_trigger_limit: int = 0
    monitor_collect_group_links: bool = False
    skip_join_monitor: bool = False
    poll_interval_seconds: int = 5
    description: str = ""
    keywords: str = ""
    first_reply_templates: str = ""
    forward_as_original: bool = False
    ai_prompt_enabled: bool = False
    ai_followup_enabled: bool = True
    ai_knowledge_base_source: str = "default"
    ai_knowledge_base_id: int | None = None
    ai_knowledge_base: str = ""
    ai_followup_auto_handoff_keywords: str = ""
    ai_followup_safety_mode: str = "balanced"
    ai_intent_enabled: bool = False
    ai_intent_prompt: str = ""
    ai_intent_match_action: str = "skip"
    forward_append_context: bool = False
    task_groups: list[dict] = []
    group_links: list[str] = []
    account_ids: list[int] = []
    group_message_config: dict = {}
    active_user_collect_config: dict = {}
    status: str = "draft"


class TaskStatusPayload(BaseModel):
    status: str


class ConversationMessagePayload(BaseModel):
    text: str


class ConversationStatusPayload(BaseModel):
    status: str


class ConversationNotificationsPayload(BaseModel):
    enabled: bool


class FirstReplyPreviewPayload(BaseModel):
    keywords: str = ""
    prompt: str = ""
    count: int = 5


class GroupMessagePreviewPayload(BaseModel):
    prompt: str = ""
    sample_groups: list[dict] = []
    count: int = 3


class TaskGroupRefreshPayload(BaseModel):
    group_link: str
    account_ids: list[int] = []


class TgResourcePayload(BaseModel):
    link: str
    title: str = ""
    language: str = ""
    kind: str = ""
    category_id: int | None = None
    tags: list[str] = []
    note: str = ""


class TgResourceBulkImportPayload(BaseModel):
    format: str = "text"
    payload: str = ""
    items: list[dict] = []
    on_conflict: str = "skip"
    commit: bool = False
    source: str = "imported"
    default_category_id: int | None = None


class TgResourceBulkDeletePayload(BaseModel):
    resource_ids: list[int]


class TgResourceBulkCategoryPayload(BaseModel):
    resource_ids: list[int]
    category_id: int | None = None


class TgResourceRefreshPayload(BaseModel):
    account_ids: list[int] = []


class TgResourceCategoryPayload(BaseModel):
    name: str
    color: str = "#0F6CBD"
    sort_order: int = 0
    note: str = ""


@router.get("/accounts")
async def list_accounts() -> dict:
    accounts = await fetch_accounts()
    return {
        "items": accounts,
        "total": len(accounts),
    }


@router.get("/tasks")
async def list_tasks() -> dict:
    tasks = await fetch_tasks()
    return {"items": tasks, "total": len(tasks)}


@router.get("/tasks/conversations")
async def list_task_conversations() -> dict:
    items = await fetch_conversations()
    return {"items": items, "total": len(items)}


@router.get("/tasks/conversations/{conversation_id}/messages")
async def list_conversation_messages(conversation_id: int) -> dict:
    items = await fetch_conversation_messages(conversation_id)
    return {"items": items, "total": len(items)}


@router.post("/tasks/conversations/{conversation_id}/messages")
async def add_conversation_message(conversation_id: int, payload: ConversationMessagePayload) -> dict:
    return await send_conversation_message(conversation_id, payload.text)


@router.post("/tasks/conversations/{conversation_id}/status")
async def change_conversation_status(conversation_id: int, payload: ConversationStatusPayload) -> dict:
    return await set_conversation_status(conversation_id, payload.status)


@router.post("/tasks/conversations/{conversation_id}/notifications")
async def change_conversation_notifications(conversation_id: int, payload: ConversationNotificationsPayload) -> dict:
    return await set_conversation_notifications_enabled(conversation_id, payload.enabled)


@router.delete("/tasks/conversations/{conversation_id}")
async def remove_conversation(conversation_id: int) -> dict:
    return await delete_conversation(conversation_id)


@router.delete("/tasks/conversations")
async def clear_all_conversations() -> dict:
    """清空所有会话"""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM dm_queue")
        await db.execute("DELETE FROM conversation_messages")
        cursor = await db.execute("DELETE FROM conversations")
        deleted = cursor.rowcount
        await cursor.close()
        await db.commit()
    return {"ok": True, "message": f"已清空 {deleted} 个会话"}


@router.post("/verification/conversations/{conversation_id}/click-button")
async def click_verification_button(conversation_id: int, request: Request) -> dict:
    """用户在聊天界面点击验证按钮"""
    import json
    from app.db import TELEGRAM_CLIENTS
    
    data = await request.json()
    button_index = data.get("button_index")
    
    # 1. 获取验证会话信息
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            "SELECT * FROM conversations WHERE id = ?",
            (conversation_id,)
        )
        row = await cursor.fetchone()
        await cursor.close()
    
    if not row:
        return {"ok": False, "message": "验证会话不存在"}
    
    conversation = dict(row)
    
    if conversation["status"] != "pending_verification":
        return {"ok": False, "message": "会话不是待验证状态"}
    
    # 2. 解析验证数据
    try:
        verification_data = json.loads(conversation["verification_data"] or "{}")
    except:
        return {"ok": False, "message": "验证数据解析失败"}
    
    buttons = verification_data.get("buttons", [])
    
    if button_index >= len(buttons):
        return {"ok": False, "message": "按钮索引无效"}
    
    # 3. 获取 Telegram 客户端并点击按钮
    account_id = conversation["account_id"]
    group_link = str(conversation.get("group_link") or conversation.get("source_group_link") or "")
    risk = await _check_group_reply_risk(account_id, group_link)
    if not risk.get("allow"):
        return {"ok": False, "message": str(risk.get("reason") or "风控阻止"), "cooldown_seconds": int(risk.get("cooldown_seconds") or 0)}
    client = TELEGRAM_CLIENTS.get(account_id)
    
    if not client:
        return {"ok": False, "message": "账号客户端未连接"}
    
    try:
        from telethon.tl.functions.messages import GetBotCallbackAnswerRequest
        
        button = buttons[button_index]
        
        await client(GetBotCallbackAnswerRequest(
            peer=verification_data["chat_id"],
            msg_id=int(verification_data["message_id"]),
            data=button["data"]
        ))
        
        # 4. 更新会话状态
        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute(
                "UPDATE conversations SET status = 'completed', reason = '人工完成验证', updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                (conversation_id,)
            )
            
            # 5. 添加系统消息
            await db.execute(
                "INSERT INTO conversation_messages(conversation_id, role, text) VALUES (?, 'system', ?)",
                (conversation_id, f"✅ 已点击按钮：{button['text']}")
            )
            
            # 6. 恢复任务绑定
            await db.execute(
                """
                UPDATE task_runtime_bindings 
                SET status = 'assigned', in_group = 1, exception_reason = '', updated_at = CURRENT_TIMESTAMP
                WHERE task_id = ? AND group_link = ? AND account_id = ?
                """,
                (conversation["task_id"], conversation["group_link"], account_id)
            )
            
            # 7. 记录验证成功
            await db.execute(
                """
                UPDATE verification_records 
                SET handled_by = 'manual', success = 1, completed_at = CURRENT_TIMESTAMP
                WHERE task_id = ? AND account_id = ? AND group_link = ? AND success = 0
                ORDER BY id DESC LIMIT 1
                """,
                (conversation["task_id"], account_id, conversation["group_link"])
            )
            
            await db.commit()
        
        return {"ok": True, "message": "验证已完成"}
        
    except Exception as exc:
        return {"ok": False, "message": f"点击按钮失败：{str(exc)}"}


@router.post("/verification/conversations/{conversation_id}/answer")
async def answer_verification_text(conversation_id: int, request: Request) -> dict:
    """用户在聊天界面输入文字回答验证"""
    import json
    from app.db import TELEGRAM_CLIENTS
    
    data = await request.json()
    answer_text = data.get("text", "").strip()
    
    if not answer_text:
        return {"ok": False, "message": "回答不能为空"}
    
    # 1. 获取验证会话信息
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            "SELECT * FROM conversations WHERE id = ?",
            (conversation_id,)
        )
        row = await cursor.fetchone()
        await cursor.close()
    
    if not row:
        return {"ok": False, "message": "验证会话不存在"}
    
    conversation = dict(row)
    
    if conversation["status"] != "pending_verification":
        return {"ok": False, "message": "会话不是待验证状态"}
    
    # 2. 解析验证数据
    try:
        verification_data = json.loads(conversation["verification_data"] or "{}")
    except:
        return {"ok": False, "message": "验证数据解析失败"}
    
    # 3. 获取 Telegram 客户端并发送消息
    account_id = conversation["account_id"]
    client = TELEGRAM_CLIENTS.get(account_id)
    
    if not client:
        return {"ok": False, "message": "账号客户端未连接"}
    
    try:
        # 发送回答到群组
        await client.send_message(
            verification_data["chat_id"],
            answer_text
        )
        await _record_group_reply_action(account_id, group_link)
        
        # 4. 添加到会话消息
        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute(
                "INSERT INTO conversation_messages(conversation_id, role, text) VALUES (?, 'operator', ?)",
                (conversation_id, answer_text)
            )
            
            # 5. 等待验证结果（简单延迟）
            import asyncio
            await asyncio.sleep(2)
            
            # 6. 更新会话状态
            await db.execute(
                "UPDATE conversations SET status = 'completed', reason = '人工完成验证', updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                (conversation_id,)
            )
            
            # 7. 恢复任务绑定
            await db.execute(
                """
                UPDATE task_runtime_bindings 
                SET status = 'assigned', in_group = 1, exception_reason = '', updated_at = CURRENT_TIMESTAMP
                WHERE task_id = ? AND group_link = ? AND account_id = ?
                """,
                (conversation["task_id"], conversation["group_link"], account_id)
            )
            
            # 8. 记录验证成功
            await db.execute(
                """
                UPDATE verification_records 
                SET handled_by = 'manual', success = 1, completed_at = CURRENT_TIMESTAMP
                WHERE task_id = ? AND account_id = ? AND group_link = ? AND success = 0
                ORDER BY id DESC LIMIT 1
                """,
                (conversation["task_id"], account_id, conversation["group_link"])
            )
            
            await db.commit()
        
        return {"ok": True, "message": "回答已发送"}
        
    except Exception as exc:
        return {"ok": False, "message": f"发送回答失败：{str(exc)}"}


@router.get("/tasks/forward-records")
async def list_task_forward_records() -> dict:
    items = await fetch_forward_records()
    return {"items": items, "total": len(items)}


@router.get("/tasks/group-message-records")
async def list_all_group_message_records(task_id: int | None = None) -> dict:
    items = await fetch_group_message_records(task_id)
    return {"items": items, "total": len(items)}


@router.get("/tasks/{task_id}/group-message-records")
async def list_group_message_records(task_id: int) -> dict:
    items = await fetch_group_message_records(task_id)
    return {"items": items, "total": len(items)}


@router.post("/tasks/group-message-records/{record_id}/retry")
async def retry_group_message_record_row(record_id: int) -> dict:
    return await retry_group_message_record(record_id)


@router.post("/tasks/{task_id}/group-message-records/retry-failed")
async def retry_group_message_failed_records_for_task(task_id: int) -> dict:
    return await retry_group_message_failed_records(task_id)


@router.post("/tasks")
async def add_task(payload: TaskPayload) -> dict:
    return await create_task(payload.model_dump())


@router.put("/tasks/{task_id}")
async def edit_task(task_id: int, payload: TaskPayload) -> dict:
    return await update_task(task_id, payload.model_dump())


@router.delete("/tasks/{task_id}")
async def remove_task(task_id: int) -> dict:
    return await delete_task(task_id)


@router.post("/tasks/{task_id}/status")
async def change_task_status(task_id: int, payload: TaskStatusPayload) -> dict:
    return await set_task_status(task_id, payload.status)


@router.post("/tasks/preview-first-replies")
async def preview_first_replies(payload: FirstReplyPreviewPayload) -> dict:
    keywords = [item.strip() for item in payload.keywords.replace("，", ",").split(",") if item.strip()]
    if not keywords and not payload.prompt.strip():
        return {"items": [], "message": "请先填写关键词或提示词"}
    try:
        items = await generate_first_reply_preview(keywords=keywords, prompt=payload.prompt, count=max(1, min(payload.count, 5)))
        return {"items": items, "total": len(items)}
    except AiQuotaError as exc:
        return {"items": [], "total": 0, "license_blocked": True, "message": str(exc), "ai_usage": exc.ai_usage}
    except Exception as exc:  # noqa: BLE001
        return {"items": [], "total": 0, "message": str(exc).strip() or "AI 首句生成失败"}


@router.post("/tasks/preview-group-messages")
async def preview_group_messages(payload: GroupMessagePreviewPayload) -> dict:
    if not payload.prompt.strip():
        return {"items": [], "total": 0, "message": "请先填写 AI 群发提示词"}
    try:
        items = await generate_group_message_preview(prompt=payload.prompt, sample_groups=payload.sample_groups, count=max(1, min(payload.count, 5)))
        return {"items": items, "total": len(items)}
    except AiQuotaError as exc:
        return {"items": [], "total": 0, "license_blocked": True, "message": str(exc), "ai_usage": exc.ai_usage}
    except Exception as exc:  # noqa: BLE001
        return {"items": [], "total": 0, "message": str(exc).strip() or "AI 群发预览生成失败"}


@router.post("/tasks/refresh-group-snapshot")
async def refresh_group_snapshot(payload: TaskGroupRefreshPayload) -> dict:
    return await refresh_task_group_snapshot(payload.group_link, payload.account_ids)


@router.get("/tg-resources")
async def list_tg_resources(search: str = "", kind: str = "", category_id: int | None = None, availability: str = "", exclude_unavailable: int = 0) -> dict:
    items = await fetch_tg_resources(
        search=search,
        kind=kind,
        category_id=category_id,
        availability=availability,
        exclude_unavailable=bool(exclude_unavailable),
    )
    return {"items": items, "total": len(items)}


@router.get("/tg-resources/for-sending")
async def list_tg_resources_for_sending(search: str = "", kind: str = "group", category_id: int | None = None) -> dict:
    """
    任务选群专用接口：永远过滤掉已知不可用群（被禁言/只读/付费群/不存在/链接错误），
    避免前端忘记传 exclude_unavailable 时仍能正确过滤。
    """
    items = await fetch_tg_resources(
        search=search,
        kind=kind,
        category_id=category_id,
        availability="",
        exclude_unavailable=True,
    )
    return {"items": items, "total": len(items)}


@router.post("/tg-resources")
async def add_tg_resource(payload: TgResourcePayload) -> dict:
    return await create_tg_resource(payload.model_dump())


@router.put("/tg-resources/{resource_id}")
async def edit_tg_resource(resource_id: int, payload: TgResourcePayload) -> dict:
    return await update_tg_resource(resource_id, payload.model_dump())


@router.delete("/tg-resources/{resource_id}")
async def remove_tg_resource(resource_id: int) -> dict:
    return await delete_tg_resource(resource_id)


@router.post("/tg-resources/bulk-delete")
async def remove_tg_resources(payload: TgResourceBulkDeletePayload) -> dict:
    return await bulk_delete_tg_resources(payload.resource_ids)


@router.post("/tg-resources/bulk-update-category")
async def update_tg_resources_category(payload: TgResourceBulkCategoryPayload) -> dict:
    return await bulk_update_tg_resource_category(payload.resource_ids, payload.category_id)


@router.post("/tg-resources/bulk-import")
async def import_tg_resources(payload: TgResourceBulkImportPayload) -> dict:
    return await bulk_import_tg_resources(payload.model_dump())


@router.post("/tg-resources/{resource_id}/refresh")
async def refresh_tg_resource_row(resource_id: int, payload: TgResourceRefreshPayload) -> dict:
    return await refresh_tg_resource(resource_id, payload.account_ids)


@router.get("/tg-resources/{resource_id}/usage")
async def list_tg_resource_usage(resource_id: int) -> dict:
    return await fetch_tg_resource_usage(resource_id)


@router.get("/tg-resource-categories")
async def list_tg_resource_categories() -> dict:
    items = await fetch_tg_resource_categories()
    return {"items": items, "total": len(items)}


@router.post("/tg-resource-categories")
async def add_tg_resource_category(payload: TgResourceCategoryPayload) -> dict:
    return await create_tg_resource_category(payload.model_dump())


@router.put("/tg-resource-categories/{category_id}")
async def edit_tg_resource_category(category_id: int, payload: TgResourceCategoryPayload) -> dict:
    return await update_tg_resource_category(category_id, payload.model_dump())


@router.delete("/tg-resource-categories/{category_id}")
async def remove_tg_resource_category(category_id: int) -> dict:
    return await delete_tg_resource_category(category_id)


class GroupProfileAnalyzePayload(BaseModel):
    group_link: str
    account_id: int


class GroupProfileClearPayload(BaseModel):
    group_links: list[str]


@router.post("/tg-resources/analyze-profile")
async def analyze_tg_resource_profile(payload: GroupProfileAnalyzePayload) -> dict:
    """分析群画像并保存到数据库"""
    from app.db import TELEGRAM_CLIENTS
    
    group_link = payload.group_link.strip()
    account_id = payload.account_id
    
    if not group_link:
        return {"ok": False, "message": "群链接不能为空"}
    
    # 获取Telegram客户端
    client = TELEGRAM_CLIENTS.get(account_id)
    if not client:
        return {"ok": False, "message": f"账号 {account_id} 未连接"}
    
    try:
        # 获取群实体
        entity = await client.get_entity(group_link)
        group_name = getattr(entity, "title", "") or ""
        
        # 获取最近50条消息
        messages = []
        async for message in client.iter_messages(entity, limit=50):
            if message.text and len(message.text.strip()) > 10:
                messages.append(message.text.strip())
        
        if len(messages) < 10:
            return {"ok": False, "message": "群聊天记录不足（至少需要10条有效消息）"}
        
        # 分析群画像
        profile = await analyze_group_profile(messages, group_name)
        
        if not profile.get("style") and not profile.get("summary"):
            return {"ok": False, "message": "AI分析失败，请稍后重试"}
        
        # 保存到数据库
        result = await save_group_profile(group_link, profile)
        
        if result.get("ok"):
            return {"ok": True, "profile": profile}
        else:
            return result
            
    except Exception as exc:
        return {"ok": False, "message": f"分析失败：{str(exc)}"}


@router.post("/tg-resources/clear-profiles")
async def clear_tg_resource_profiles(payload: GroupProfileClearPayload) -> dict:
    """清空群画像"""
    return await clear_group_profiles(payload.group_links)


@router.get("/tg-resources/profile")
async def get_tg_resource_profile(group_link: str) -> dict:
    """获取群画像"""
    profile = await fetch_group_profile(group_link)
    if profile:
        return {"ok": True, "profile": profile}
    else:
        return {"ok": False, "message": "未找到群画像"}


@router.post("/accounts")
async def add_account(payload: AccountPayload) -> dict:
    return await create_account(payload.model_dump())


@router.post("/accounts/login/start")
async def start_login_account(payload: AccountLoginStartPayload) -> dict:
    return await start_account_login(payload.model_dump())


@router.post("/accounts/login/{login_id}/code")
async def confirm_login_account_code(login_id: str, payload: AccountLoginCodePayload) -> dict:
    return await confirm_account_login_code(login_id, payload.code)


@router.post("/accounts/login/{login_id}/password")
async def confirm_login_account_password(login_id: str, payload: AccountLoginPasswordPayload) -> dict:
    return await confirm_account_login_password(login_id, payload.password)


@router.post("/accounts/login/{login_id}/save")
async def save_login_account(login_id: str, payload: AccountPayload) -> dict:
    return await save_logged_in_account(login_id, payload.model_dump())


@router.delete("/accounts/login/{login_id}")
async def cancel_login_account(login_id: str) -> dict:
    return await cancel_account_login(login_id)


@router.put("/accounts/{account_id}")
async def edit_account(account_id: int, payload: AccountPayload) -> dict:
    return await update_account(account_id, payload.model_dump())


@router.delete("/accounts/{account_id}")
async def remove_account(account_id: int) -> dict:
    return await delete_account(account_id)


@router.post("/accounts/bulk-delete")
async def remove_accounts(payload: AccountBatchDeletePayload) -> dict:
    return await bulk_delete_accounts(payload.account_ids)


@router.post("/accounts/bulk-move-group")
async def move_accounts_to_group(payload: AccountBatchMoveGroupPayload) -> dict:
    return await bulk_move_accounts_to_group(payload.account_ids, payload.group_id)


@router.post("/accounts/bulk-online")
async def toggle_accounts_online(payload: AccountBatchOnlinePayload) -> dict:
    return await bulk_set_accounts_online(payload.account_ids, payload.online)


@router.post("/accounts/bulk-assign-proxy")
async def assign_accounts_proxy(payload: AccountBatchAssignProxyPayload) -> dict:
    return await bulk_assign_account_proxies(payload.account_ids, payload.source_type)


@router.post("/accounts/{account_id}/online")
async def toggle_account_online(account_id: int, payload: AccountOnlinePayload) -> dict:
    return await set_account_online(account_id, payload.online)


@router.post("/accounts/{account_id}/message-notifications")
async def toggle_account_message_notifications(account_id: int, payload: AccountMessageNotificationsPayload) -> dict:
    return await set_account_message_notifications_enabled(account_id, payload.enabled)


@router.get("/accounts/{account_id}/login-devices")
async def list_account_login_devices(account_id: int) -> dict:
    return await fetch_account_login_devices(account_id)


@router.get("/accounts/{account_id}/profile")
async def get_account_profile(account_id: int) -> dict:
    return await fetch_account_profile(account_id)


@router.put("/accounts/{account_id}/profile")
async def edit_account_profile(account_id: int, payload: AccountProfilePayload) -> dict:
    return await update_account_profile(account_id, payload.model_dump())


@router.post("/accounts/{account_id}/validate")
async def check_account(account_id: int) -> dict:
    return await validate_account(account_id)


@router.post("/accounts/import-sessions")
async def import_sessions(payload: SessionImportPayload) -> dict:
    return await import_session_files(payload.model_dump())


@router.get("/account-groups")
async def list_account_groups() -> dict:
    groups = await fetch_account_groups()
    return {"items": groups, "total": len(groups)}


@router.post("/account-groups")
async def add_account_group(payload: AccountGroupPayload) -> dict:
    return await create_account_group(payload.model_dump())


@router.put("/account-groups/{group_id}")
async def edit_account_group(group_id: int, payload: AccountGroupPayload) -> dict:
    return await update_account_group(group_id, payload.model_dump())


@router.delete("/account-groups/{group_id}")
async def remove_account_group(group_id: int) -> dict:
    return await delete_account_group(group_id)


@router.post("/accounts/import-legacy")
async def import_accounts_from_legacy() -> dict:
    return await import_legacy_accounts()


@router.post("/tasks/import-legacy")
async def import_tasks_from_legacy() -> dict:
    return await import_legacy_tasks()


@router.get("/proxies")
async def list_proxies() -> dict:
    proxies = await fetch_proxies()
    return {
        "items": proxies,
        "total": len(proxies),
    }


@router.post("/proxies")
async def add_proxy(payload: ProxyPayload) -> dict:
    return await create_proxy(payload.model_dump())


@router.put("/proxies/{proxy_id}")
async def edit_proxy(proxy_id: int, payload: ProxyPayload) -> dict:
    return await update_proxy(proxy_id, payload.model_dump())


@router.post("/proxies/bulk-import")
async def import_proxies(payload: BulkProxyPayload) -> dict:
    return await bulk_import_proxies(payload.text)


@router.post("/proxies/{proxy_id}/test")
async def check_proxy(proxy_id: int) -> dict:
    return await test_proxy(proxy_id)


@router.post("/proxies/{proxy_id}/enabled")
async def toggle_proxy_enabled(proxy_id: int, payload: ProxyEnabledPayload) -> dict:
    return await set_proxy_enabled(proxy_id, payload.enabled)


@router.delete("/proxies/{proxy_id}")
async def remove_proxy(proxy_id: int) -> dict:
    return await delete_proxy(proxy_id)


@router.get("/proxy-subscriptions")
async def list_proxy_subscriptions() -> dict:
    items = await fetch_proxy_subscriptions()
    return {"items": items, "total": len(items)}


@router.get("/proxy-runtime/status")
async def get_proxy_runtime() -> dict:
    return await fetch_proxy_runtime_status()


@router.post("/proxy-runtime/restart")
async def restart_proxy_runtime_now() -> dict:
    return await restart_proxy_runtime_service()


@router.post("/proxy-runtime/stop")
async def stop_proxy_runtime_now() -> dict:
    return await stop_proxy_runtime_service()


@router.post("/proxy-subscriptions")
async def add_proxy_subscription(payload: ProxySubscriptionPayload) -> dict:
    return await create_proxy_subscription(payload.model_dump())


@router.put("/proxy-subscriptions/{subscription_id}")
async def edit_proxy_subscription(subscription_id: int, payload: ProxySubscriptionPayload) -> dict:
    return await update_proxy_subscription(subscription_id, payload.model_dump())


@router.delete("/proxy-subscriptions/{subscription_id}")
async def remove_proxy_subscription(subscription_id: int) -> dict:
    return await delete_proxy_subscription(subscription_id)


@router.post("/proxy-subscriptions/{subscription_id}/refresh")
async def update_proxy_subscription_nodes(subscription_id: int) -> dict:
    return await refresh_proxy_subscription(subscription_id)


@router.post("/proxy-subscriptions/{subscription_id}/speed-test")
async def test_proxy_subscription_nodes(subscription_id: int) -> dict:
    return await speed_test_proxy_subscription(subscription_id)


@router.post("/proxy-subscriptions/{subscription_id}/speed-test-node")
async def test_proxy_subscription_node(subscription_id: int, payload: ProxySubscriptionNodeSpeedTestPayload) -> dict:
    return await speed_test_proxy_subscription_node(subscription_id, payload.node_key)


@router.post("/proxy-subscriptions/{subscription_id}/enabled")
async def toggle_proxy_subscription_enabled(subscription_id: int, payload: ProxyEnabledPayload) -> dict:
    return await set_proxy_subscription_enabled(subscription_id, payload.enabled)


@router.get("/logs")
async def list_logs(limit: int = 150) -> dict:
    logs = await fetch_logs(limit=limit)
    return {
        "items": logs,
        "total": len(logs),
    }


@router.delete("/logs")
async def delete_logs() -> dict:
    return await clear_logs()


@router.get("/risk/templates")
async def list_risk_templates() -> dict:
    templates = await fetch_risk_templates()
    return {
        "items": templates,
        "total": len(templates),
    }


@router.post("/risk/templates")
async def add_risk_template(payload: RiskTemplatePayload) -> dict:
    return await create_risk_template(payload.model_dump())


@router.put("/risk/templates/{template_key}")
async def edit_risk_template(template_key: str, payload: RiskTemplatePayload) -> dict:
    return await update_risk_template(template_key, payload.model_dump())


@router.post("/risk/templates/{template_key}/copy")
async def copy_template(template_key: str) -> dict:
    return await copy_risk_template(template_key)


@router.delete("/risk/templates/{template_key}")
async def remove_template(template_key: str) -> dict:
    return await delete_risk_template(template_key)


@router.get("/knowledge-bases")
async def list_knowledge_bases() -> dict:
    items = await fetch_knowledge_bases()
    return {"items": items, "total": len(items)}


@router.post("/knowledge-bases")
async def add_knowledge_base(payload: KnowledgeBasePayload) -> dict:
    return await create_knowledge_base(payload.model_dump())


@router.put("/knowledge-bases/{knowledge_base_id}")
async def edit_knowledge_base(knowledge_base_id: int, payload: KnowledgeBasePayload) -> dict:
    return await update_knowledge_base(knowledge_base_id, payload.model_dump())


@router.post("/knowledge-bases/{knowledge_base_id}/copy")
async def duplicate_knowledge_base(knowledge_base_id: int) -> dict:
    return await copy_knowledge_base(knowledge_base_id)


@router.post("/knowledge-bases/{knowledge_base_id}/set-default")
async def make_default_knowledge_base(knowledge_base_id: int) -> dict:
    return await set_default_knowledge_base(knowledge_base_id)


@router.delete("/knowledge-bases/{knowledge_base_id}")
async def remove_knowledge_base(knowledge_base_id: int) -> dict:
    return await delete_knowledge_base(knowledge_base_id)


@router.get("/settings")
async def get_settings() -> dict:
    return await fetch_settings()


@router.put("/settings")
async def put_settings(payload: SettingsPayload) -> dict:
    return await save_settings(payload.model_dump(exclude_none=True))


@router.post("/settings/test-ai")
async def test_ai_config(payload: AiSettingsTestPayload) -> dict:
    return await test_ai_settings(payload.model_dump())


@router.get("/api-profiles")
async def list_api_profiles() -> dict:
    profiles = await fetch_api_profiles()
    return {"items": profiles, "total": len(profiles)}


@router.post("/api-profiles/import-legacy")
async def import_api_profiles_from_legacy() -> dict:
    return await import_legacy_api_profiles()


@router.post("/api-profiles")
async def add_api_profile(payload: ApiProfilePayload) -> dict:
    return await create_api_profile(payload.model_dump())


@router.put("/api-profiles/{profile_id}")
async def edit_api_profile(profile_id: int, payload: ApiProfilePayload) -> dict:
    return await update_api_profile(profile_id, payload.model_dump())


@router.delete("/api-profiles/{profile_id}")
async def remove_api_profile(profile_id: int) -> dict:
    return await delete_api_profile(profile_id)


# ─── Customer Library ────────────────────────────────────────────────────────


class CustomerPayload(BaseModel):
    telegram_user_id: str = ""
    username: str = ""
    display_name: str = ""
    phone: str = ""
    bio: str = ""
    tags: list[str] = []
    notes: str = ""
    status: str = "new"


class CustomerBatchTagPayload(BaseModel):
    customer_ids: list[int]
    tags: list[str]


class CustomerBatchDeletePayload(BaseModel):
    customer_ids: list[int]


class CustomerSendMessagePayload(BaseModel):
    text: str
    account_id: int | None = None


@router.get("/customers")
async def list_customers(
    page: int = 1,
    page_size: int = 50,
    search: str = "",
    status: str = "",
    tag: str = "",
    source: str = "",
    source_task_id: int | None = None,
    date_from: str = "",
    date_to: str = "",
) -> dict:
    return await fetch_customers(page=page, page_size=page_size, search=search, status=status, tag=tag, source=source, source_task_id=source_task_id, date_from=date_from, date_to=date_to)


@router.get("/customers/stats")
async def get_customer_stats() -> dict:
    return await fetch_customer_stats()


@router.post("/customers")
async def add_customer(payload: CustomerPayload) -> dict:
    return await create_customer(payload.model_dump())


@router.put("/customers/{customer_id}")
async def edit_customer(customer_id: int, payload: CustomerPayload) -> dict:
    return await update_customer(customer_id, payload.model_dump())


@router.delete("/customers/{customer_id}")
async def remove_customer(customer_id: int) -> dict:
    return await delete_customer(customer_id)


@router.post("/customers/{customer_id}/send-message")
async def send_message_to_customer(customer_id: int, payload: CustomerSendMessagePayload) -> dict:
    return await send_customer_message(customer_id, payload.text, payload.account_id)


@router.post("/customers/batch-tag")
async def batch_tag(payload: CustomerBatchTagPayload) -> dict:
    return await batch_tag_customers(payload.customer_ids, payload.tags)


@router.post("/customers/batch-delete")
async def batch_delete(payload: CustomerBatchDeletePayload) -> dict:
    return await batch_delete_customers(payload.customer_ids)


# ============================================================================
# Contacts (Active User Pool) Routes
# ============================================================================

@router.get("/contacts")
async def list_contacts(
    page: int = 1,
    page_size: int = 50,
    search: str = "",
    status: str = "",
    tag: str = "",
    source_task_id: int | None = None,
    language_code: str = "",
    min_message_count: int = 0,
    has_username: bool | None = None,
) -> dict:
    return await fetch_contacts(
        page=page,
        page_size=page_size,
        search=search,
        status=status,
        tag=tag,
        source_task_id=source_task_id,
        language_code=language_code,
        min_message_count=min_message_count,
        has_username=has_username,
    )


@router.get("/contacts/stats")
async def get_contact_stats() -> dict:
    return await fetch_contact_stats()


@router.get("/contacts/{contact_id}")
async def get_contact_detail(contact_id: int) -> dict:
    contact = await get_contact(contact_id)
    if not contact:
        return {"ok": False, "message": "联系人不存在"}
    return {"ok": True, "item": contact}


@router.post("/contacts/{contact_id}/promote")
async def promote_contact(contact_id: int) -> dict:
    return await promote_contact_to_customer(contact_id)


@router.post("/contacts/{contact_id}/tags")
async def update_contact_tags_route(contact_id: int, payload: dict) -> dict:
    tags = payload.get("tags", [])
    return await update_contact_tags(contact_id, tags)


@router.delete("/contacts/{contact_id}")
async def remove_contact(contact_id: int) -> dict:
    return await delete_contact(contact_id)


@router.post("/contacts/batch-delete")
async def batch_delete_contacts_route(payload: dict) -> dict:
    contact_ids = payload.get("contact_ids", [])
    return await batch_delete_contacts(contact_ids)


@router.post("/contacts/batch-promote")
async def batch_promote_contacts_route(payload: dict) -> dict:
    contact_ids = payload.get("contact_ids", [])
    return await batch_promote_contacts(contact_ids)


# ============================================================================
# License & Subscription Routes
# ============================================================================


class LicenseActivatePayload(BaseModel):
    license_key: str


@router.get("/license/status")
async def license_status() -> dict:
    state = await fetch_license_state()
    return {"ok": True, "state": state}


@router.post("/license/activate")
async def license_activate(payload: LicenseActivatePayload) -> dict:
    return await activate_license_key(payload.license_key)


@router.post("/license/refresh")
async def license_refresh() -> dict:
    return await refresh_license_state()


@router.post("/license/deactivate")
async def license_deactivate() -> dict:
    return await deactivate_license_state()
