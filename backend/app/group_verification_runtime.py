from __future__ import annotations

import asyncio
import base64
import json
import re
from dataclasses import dataclass
from datetime import datetime
from datetime import timedelta
from datetime import timezone
from typing import Any

import aiosqlite

from app.db import DB_PATH
from app.db import _append_event_log
from app.db import inspect_group_send_permission
from app.verification_handler import record_verification


DEFAULT_GROUP_VERIFICATION_POLICY = {
    "enabled": True,
    "mode": "auto_then_manual",
    "after_join_wait_seconds": 2,
    "observe_timeout_seconds": 12,
    "recent_message_limit": 15,
    "manual_fallback": True,
    "allow_auto_join_channel": True,
    "allow_auto_click_callback": True,
    "allow_auto_text_answer": True,
}

VERIFY_KEYWORDS = ("验证", "订阅", "关注", "频道", "加入", "verify", "verification", "subscribe", "follow", "channel")
STRONG_VERIFY_PHRASES = (
    "入群验证",
    "入群驗證",
    "新人验证",
    "新人驗證",
    "安全验证",
    "安全驗證",
    "群组验证",
    "群組驗證",
    "请完成验证",
    "請完成驗證",
    "完成验证",
    "完成驗證",
    "点击验证",
    "點擊驗證",
    "通过验证",
    "通過驗證",
    "验证通过",
    "驗證通過",
    "解除禁言",
    "验证后",
    "驗證後",
    "机器人验证",
    "機器人驗證",
    "防机器人",
    "防機器人",
    "防垃圾",
    "反垃圾",
    "请证明你不是机器人",
    "請證明你不是機器人",
    "不是机器人",
    "不是機器人",
    "captcha",
    "anti-spam",
    "anti spam",
    "complete verification",
    "click verify",
    "click to verify",
    "verification required",
    "verify before chatting",
    "verify to chat",
    "pass verification",
    "human verification",
    "spam protection",
    "prove you are human",
    "verify you are human",
    "not a bot",
)
VERIFY_CONSEQUENCE_PHRASES = (
    "否则踢出",
    "否则移除",
    "将被移除",
    "将被踢出",
    "否則踢出",
    "否則移除",
    "將被移除",
    "將被踢出",
    "限时",
    "限時",
    "分钟内",
    "分鐘內",
    "才能发言",
    "才能發言",
    "解除禁言",
    "unlock chat",
    "before chatting",
    "within",
    "minutes",
    "muted",
    "send messages",
    "will be kicked",
    "will be removed",
)
VERIFY_BUTTON_KEYWORDS = (
    "验证",
    "驗證",
    "开始验证",
    "開始驗證",
    "点击验证",
    "點擊驗證",
    "我不是机器人",
    "我不是機器人",
    "不是机器人",
    "不是機器人",
    "我已加入",
    "已加入",
    "同意",
    "接受",
    "完成验证",
    "完成驗證",
    "确认验证",
    "確認驗證",
    "agree",
    "accept",
    "i agree",
    "check",
    "verify",
    "captcha",
    "done",
    "joined",
    "i am human",
    "i'm human",
    "not a bot",
)
CONFIRM_BUTTON_KEYWORDS = ("我已加入", "已加入", "完成", "确认", "验证", "check", "joined", "done", "verify")
NON_VERIFY_CONTEXT_PHRASES = (
    "签到",
    "簽到",
    "积分",
    "積分",
    "抽奖",
    "抽獎",
    "广告招商",
    "廣告招商",
    "限时活动",
    "限時活動",
    "注册就送",
    "註冊就送",
    "大额秒提",
    "大額秒提",
    "多渠道充值",
    "世界杯",
    "频道导航",
    "頻道導航",
    "资源合集",
    "資源合集",
    "下一页",
    "下一頁",
    "搜索",
    "搜尋",
    "搜索引擎",
    "搜尋引擎",
    "超级索引",
    "超級索引",
    "官方频道",
    "官方頻道",
    "通知",
    "群规",
    "群規",
    "规则",
    "規則",
    "公告",
    "使用 /add",
    "使用 cx",
    "命令",
    "sign in",
    "check in",
    "points",
    "lottery",
    "advertising",
    "ads",
    "channel navigation",
    "resources",
    "resource collection",
    "next page",
    "search",
    "search engine",
    "official channel",
    "announcement",
    "rules",
    "command",
)
CHANNEL_PATTERNS = (
    r"https?://t\.me/([+a-zA-Z0-9_\-/]{3,80})",
    r"t\.me/([+a-zA-Z0-9_\-/]{3,80})",
    r"telegram\.me/([+a-zA-Z0-9_\-/]{3,80})",
    r"@([a-zA-Z0-9_]{5,32})",
)


@dataclass
class GroupVerificationRequest:
    task_id: int
    account_id: int
    group_link: str
    entity: Any
    client: Any
    source: str
    mode: str = "auto_then_manual"
    after_join_wait_seconds: int = 2
    observe_timeout_seconds: int = 12
    recent_message_limit: int = 15
    manual_fallback: bool = True
    allow_auto_join_channel: bool = True
    allow_auto_click_callback: bool = True
    allow_auto_text_answer: bool = True
    context: dict[str, Any] | None = None


@dataclass
class GroupVerificationOutcome:
    status: str
    can_continue: bool
    verified: bool
    needs_manual: bool
    verification_type: str = ""
    handler_name: str = ""
    reason: str = ""
    conversation_id: int | None = None
    message_id: str = ""
    chat_id: str = ""
    details: dict[str, Any] | None = None


@dataclass
class VerificationMatch:
    matched: bool
    confidence: float
    verification_type: str
    handler_name: str
    message: Any
    message_id: str
    chat_id: Any
    text: str
    buttons: list[dict[str, Any]]
    channel_links: list[str]
    reason: str = ""
    metadata: dict[str, Any] | None = None


def _policy_from_request(request: GroupVerificationRequest) -> GroupVerificationRequest:
    policy = {**DEFAULT_GROUP_VERIFICATION_POLICY, **(request.context or {}).get("verification_policy", {})}
    request.mode = str(policy.get("mode") or request.mode or "auto_then_manual")
    request.after_join_wait_seconds = int(policy.get("after_join_wait_seconds") or request.after_join_wait_seconds)
    request.observe_timeout_seconds = int(policy.get("observe_timeout_seconds") or request.observe_timeout_seconds)
    request.recent_message_limit = int(policy.get("recent_message_limit") or request.recent_message_limit)
    request.manual_fallback = bool(policy.get("manual_fallback", request.manual_fallback))
    request.allow_auto_join_channel = bool(policy.get("allow_auto_join_channel", request.allow_auto_join_channel))
    request.allow_auto_click_callback = bool(policy.get("allow_auto_click_callback", request.allow_auto_click_callback))
    request.allow_auto_text_answer = bool(policy.get("allow_auto_text_answer", request.allow_auto_text_answer))
    return request


def _message_text(message: Any) -> str:
    for field in ("text", "message", "raw_text"):
        value = getattr(message, field, "")
        if value:
            return str(value)
    return ""


def _encode_button_data(value: Any) -> tuple[str, str]:
    if value is None or value == "":
        return "", ""
    if isinstance(value, bytes):
        return base64.b64encode(value).decode("ascii"), "base64"
    return str(value), "text"


def decode_button_data(button: dict[str, Any]) -> bytes:
    value = button.get("data") or ""
    if not value:
        return b""
    if button.get("data_encoding") == "base64":
        return base64.b64decode(str(value).encode("ascii"))
    return str(value).encode("utf-8")


def extract_buttons(message: Any) -> list[dict[str, Any]]:
    markup = getattr(message, "reply_markup", None)
    rows = getattr(markup, "rows", None)
    if not rows:
        return []
    buttons: list[dict[str, Any]] = []
    for row in rows:
        for button in getattr(row, "buttons", []) or []:
            data, encoding = _encode_button_data(getattr(button, "data", b""))
            url = str(getattr(button, "url", "") or "")
            text = str(getattr(button, "text", "") or "")
            button_type = "callback" if data else "url" if url else "text"
            action_hint = "confirm_joined" if _is_confirm_button(text) else "join_channel" if _extract_channel_links(url) else ""
            buttons.append({
                "index": len(buttons),
                "text": text,
                "type": button_type,
                "url": url,
                "data": data,
                "data_encoding": encoding,
                "action_hint": action_hint,
            })
    return buttons


def _is_confirm_button(text: str) -> bool:
    value = (text or "").strip().lower()
    return any(keyword.lower() in value for keyword in CONFIRM_BUTTON_KEYWORDS)


def _extract_channel_links(text: str) -> list[str]:
    links: list[str] = []
    for pattern in CHANNEL_PATTERNS:
        for match in re.findall(pattern, text or "", re.IGNORECASE):
            value = str(match or "").strip().rstrip("/)]}")
            if not value:
                continue
            if value.startswith("http") or value.startswith("@"):
                link = value
            elif value.startswith("+") or "/" in value:
                link = f"https://t.me/{value}"
            else:
                link = value
            if link not in links:
                links.append(link)
    return links


def _button_channel_links(buttons: list[dict[str, Any]]) -> list[str]:
    links: list[str] = []
    for button in buttons:
        for link in _extract_channel_links(str(button.get("url") or "")):
            if link not in links:
                links.append(link)
    return links


async def _collect_verification_messages(request: GroupVerificationRequest) -> list[Any]:
    messages: list[Any] = []
    seen: set[str] = set()
    observed_after = datetime.now(timezone.utc) - timedelta(seconds=3)

    def is_recent(message: Any) -> bool:
        message_date = getattr(message, "date", None)
        if not isinstance(message_date, datetime):
            return True
        if message_date.tzinfo is None:
            message_date = message_date.replace(tzinfo=timezone.utc)
        return message_date >= observed_after

    def add_message(message: Any) -> None:
        message_id = str(getattr(message, "id", "") or id(message))
        if message_id in seen:
            return
        if not is_recent(message):
            return
        seen.add(message_id)
        messages.append(message)

    if request.after_join_wait_seconds > 0:
        await asyncio.sleep(request.after_join_wait_seconds)

    try:
        async for message in request.client.iter_messages(request.entity, limit=max(1, request.recent_message_limit)):
            add_message(message)
    except Exception as exc:
        await _log_verification_event(
            request,
            "warning",
            "group_verification_recent_messages_failed",
            f"读取最近群验证消息失败：{exc}",
            {"error": str(exc)},
        )

    from telethon import events

    async def message_handler(event: Any) -> None:
        add_message(event.message)

    request.client.add_event_handler(message_handler, events.NewMessage(chats=request.entity))
    try:
        await asyncio.sleep(max(1, request.observe_timeout_seconds))
    finally:
        try:
            request.client.remove_event_handler(message_handler)
        except Exception:
            pass
    return messages


def _participant_has_admin_or_creator_rights(participant_result: Any) -> bool:
    participant = getattr(participant_result, "participant", participant_result)
    participant_type = type(participant).__name__
    if participant_type in {"ChannelParticipantCreator", "ChatParticipantCreator"}:
        return True
    if participant_type in {"ChannelParticipantAdmin", "ChatParticipantAdmin"}:
        return True
    return bool(getattr(participant, "creator", False) or getattr(participant, "admin", False))


async def _sender_has_admin_or_creator_rights(client: Any, chat: Any, sender: Any) -> bool:
    if client is None or chat is None or sender is None:
        return False
    sender_id = getattr(sender, "id", None)
    if sender_id is None:
        return False
    try:
        from telethon.tl.functions.channels import GetParticipantRequest

        participant_result = await client(GetParticipantRequest(channel=chat, participant=int(sender_id)))
        return _participant_has_admin_or_creator_rights(participant_result)
    except Exception:
        pass
    try:
        from telethon.tl.functions.messages import GetFullChatRequest

        full_chat = await client(GetFullChatRequest(chat_id=int(getattr(chat, "id", chat))))
        participants = getattr(getattr(full_chat, "full_chat", None), "participants", None)
        for participant in getattr(participants, "participants", []) or []:
            if str(getattr(participant, "user_id", "")) == str(sender_id):
                return _participant_has_admin_or_creator_rights(participant)
    except Exception:
        pass
    return False


async def _sender_info(message: Any, client: Any = None, chat: Any = None) -> dict[str, Any]:
    sender = None
    try:
        sender = await message.get_sender()
    except Exception:
        sender = getattr(message, "sender", None)
    if sender is None:
        return {"is_likely_verification_sender": False, "sender_trust_source": "unknown"}
    first_name = str(getattr(sender, "first_name", "") or "")
    last_name = str(getattr(sender, "last_name", "") or "")
    title = str(getattr(sender, "title", "") or "")
    username = str(getattr(sender, "username", "") or "")
    display = " ".join(item for item in (first_name, last_name, title, username) if item).strip()
    is_bot = bool(getattr(sender, "bot", False))
    has_admin_rights = False if is_bot else await _sender_has_admin_or_creator_rights(client, chat, sender)
    is_likely = is_bot or has_admin_rights
    return {
        "sender_id": str(getattr(sender, "id", "") or ""),
        "sender_username": username,
        "sender_display": display,
        "sender_is_bot": is_bot,
        "sender_is_admin_or_creator": has_admin_rights,
        "sender_trust_source": "bot" if is_bot else "admin_or_creator" if has_admin_rights else "untrusted",
        "is_likely_verification_sender": is_likely,
    }


def _has_any_phrase(text: str, phrases: tuple[str, ...]) -> bool:
    lower_text = (text or "").lower()
    return any(phrase.lower() in lower_text for phrase in phrases)


def _has_joined_user_reference(text: str) -> bool:
    value = text or ""
    lower_value = value.lower()
    if "tg://user?id=" in lower_value:
        return True
    if re.search(r"@[a-zA-Z0-9_]{5,32}", value):
        return True
    if any(keyword in value for keyword in ("欢迎", "歡迎")) and any(keyword in value for keyword in ("加入", "进群", "進群", "回来", "回來")):
        return True
    return any(phrase in lower_value for phrase in ("welcome", "welcome back", "joined the group", "new member"))


def _is_plain_welcome(text: str) -> bool:
    value = text or ""
    lower_value = value.lower()
    return (
        (any(keyword in value for keyword in ("欢迎", "歡迎")) and any(keyword in value for keyword in ("加入", "进群", "進群", "回来", "回來")))
        or "welcome" in lower_value
    )


def _has_non_verify_context(text: str) -> bool:
    value = text or ""
    lower_value = value.lower()
    if _has_any_phrase(value, NON_VERIFY_CONTEXT_PHRASES):
        return True
    if "搜索" in value and not _has_any_phrase(value, STRONG_VERIFY_PHRASES):
        return True
    return "advert" in lower_value or "navigation" in lower_value


def _is_verify_callback_button(button: dict[str, Any]) -> bool:
    if button.get("type") != "callback":
        return False
    text = str(button.get("text") or "").strip().lower()
    return any(keyword.lower() in text for keyword in VERIFY_BUTTON_KEYWORDS)


def _has_channel_follow_instruction(text: str) -> bool:
    lower_text = (text or "").lower()
    return (
        ("加入" in text or "关注" in text or "關注" in text or "訂閱" in text or "订阅" in text or "join" in lower_text or "follow" in lower_text or "subscribe" in lower_text)
        and ("频道" in text or "頻道" in text or "channel" in lower_text)
    )


async def _match_message(message: Any, chat_id: Any, client: Any = None, chat: Any = None) -> VerificationMatch | None:
    text = _message_text(message)
    buttons = extract_buttons(message)
    channel_links = _extract_channel_links(text)
    for link in _button_channel_links(buttons):
        if link not in channel_links:
            channel_links.append(link)
    lower_text = text.lower()
    has_verify_keyword = any(keyword.lower() in lower_text for keyword in VERIFY_KEYWORDS)
    has_strong_verify = _has_any_phrase(text, STRONG_VERIFY_PHRASES)
    has_consequence = _has_any_phrase(text, VERIFY_CONSEQUENCE_PHRASES)
    has_joined_user = _has_joined_user_reference(text)
    has_plain_welcome = _is_plain_welcome(text)
    has_non_verify_context = _has_non_verify_context(text)
    has_verify_callback = any(_is_verify_callback_button(button) for button in buttons)
    has_callback = any(button.get("type") == "callback" for button in buttons)
    has_contextual_consequence = has_consequence and (has_verify_keyword or has_joined_user or has_verify_callback)
    message_id = str(getattr(message, "id", ""))
    sender = await _sender_info(message, client, chat)
    likely_sender = bool(sender.get("is_likely_verification_sender"))
    # 普通欢迎、广告、搜索、签到、导航类消息经常带用户和按钮，必须先排除。
    if has_non_verify_context and not ((has_strong_verify or has_consequence) and has_verify_callback):
        return None
    if has_plain_welcome and not (has_strong_verify or has_consequence or has_verify_callback):
        return None
    if not (has_strong_verify or has_consequence or has_verify_callback):
        return None
    if not likely_sender:
        return None
    if channel_links and has_verify_callback and _has_channel_follow_instruction(text):
        return VerificationMatch(True, 0.96 if likely_sender else 0.82, "channel_follow_confirm", "ChannelFollowConfirmHandler", message, message_id, chat_id, text, buttons, channel_links, "检测到频道关注验证", sender)
    if has_verify_callback and (has_strong_verify or has_consequence or has_joined_user):
        return VerificationMatch(True, 0.88 if likely_sender else 0.74, "simple_callback_confirm", "SimpleCallbackConfirmHandler", message, message_id, chat_id, text, buttons, channel_links, "检测到确认按钮验证", sender)
    if (has_strong_verify or has_contextual_consequence) and len([button for button in buttons if button.get("type") == "callback"]) > 1:
        return VerificationMatch(True, 0.8 if likely_sender else 0.66, "button_quiz", "ButtonQuizHandler", message, message_id, chat_id, text, buttons, channel_links, "检测到按钮问答验证", sender)
    if likely_sender and (has_strong_verify or has_verify_keyword) and ("?" in text or "？" in text or "回答" in text or "输入" in text):
        return VerificationMatch(True, 0.72, "text_answer", "TextAnswerHandler", message, message_id, chat_id, text, buttons, channel_links, "检测到文字回答验证", sender)
    if likely_sender and (has_strong_verify or has_contextual_consequence) and (has_callback or buttons or has_joined_user):
        return VerificationMatch(True, 0.45, "manual_unknown", "FallbackManualHandler", message, message_id, chat_id, text, buttons, channel_links, "疑似验证但无法自动识别", sender)
    return None


async def _join_channel(client: Any, link: str) -> None:
    from telethon.tl.functions.channels import JoinChannelRequest
    from telethon.tl.functions.messages import ImportChatInviteRequest

    target = (link or "").strip()
    if not target:
        return
    invite_hash = ""
    if "+" in target:
        invite_hash = target.rsplit("+", 1)[-1].strip("/")
    elif "joinchat/" in target:
        invite_hash = target.split("joinchat/", 1)[-1].strip("/")
    if invite_hash:
        try:
            await client(ImportChatInviteRequest(invite_hash))
        except Exception as exc:
            if "ALREADY" not in str(exc).upper():
                raise
        return
    target = target.replace("https://t.me/", "").replace("http://t.me/", "").replace("t.me/", "").lstrip("@/")
    try:
        await client(JoinChannelRequest(target))
    except Exception as exc:
        if "ALREADY" not in str(exc).upper():
            raise


async def resolve_verification_peer(client: Any, peer_hint: Any, group_link: str = "") -> Any:
    if group_link:
        try:
            return await client.get_entity(group_link)
        except Exception:
            pass
    if peer_hint is not None and peer_hint != "":
        try:
            return await client.get_entity(peer_hint)
        except Exception:
            pass
        try:
            peer_id = int(peer_hint)
            if peer_id > 0:
                return await client.get_entity(int(f"-100{peer_id}"))
            return await client.get_entity(peer_id)
        except Exception:
            pass
    return peer_hint


async def click_verification_callback(client: Any, chat_id: Any, message_id: str, button: dict[str, Any], *, group_link: str = "") -> None:
    from telethon.tl.functions.messages import GetBotCallbackAnswerRequest

    data = decode_button_data(button)
    if not data:
        raise RuntimeError("按钮没有 callback data，无法点击")
    peer = await resolve_verification_peer(client, chat_id, group_link)
    await client(GetBotCallbackAnswerRequest(peer=peer, msg_id=int(message_id), data=data))


async def _handle_auto(request: GroupVerificationRequest, match: VerificationMatch) -> GroupVerificationOutcome:
    if request.mode == "manual_only":
        return await _create_manual_conversation(request, match, "配置为人工处理验证")
    if match.verification_type == "channel_follow_confirm" and request.allow_auto_join_channel:
        for link in match.channel_links:
            await _join_channel(request.client, link)
            await asyncio.sleep(1.5)
        confirm_button = next((button for button in match.buttons if button.get("type") == "callback" and _is_confirm_button(str(button.get("text") or ""))), None)
        if not confirm_button:
            if request.manual_fallback:
                return await _create_manual_conversation(request, match, "未找到可点击的我已加入按钮")
            return GroupVerificationOutcome("failed", False, False, False, match.verification_type, match.handler_name, "未找到可点击的我已加入按钮", message_id=match.message_id, chat_id=str(match.chat_id))
        await click_verification_callback(request.client, request.entity, match.message_id, confirm_button, group_link=request.group_link)
        await asyncio.sleep(3)
        permission = await inspect_group_send_permission(request.client, request.group_link)
        if permission.get("known") and permission.get("can_send_messages") is False:
            reason = str(permission.get("reason") or "验证后仍不可发言")
            return GroupVerificationOutcome("permission_blocked_after_verification", False, True, False, match.verification_type, match.handler_name, reason, message_id=match.message_id, chat_id=str(match.chat_id), details={"permission": permission})
        await record_verification(request.task_id, request.account_id, request.group_link, match.verification_type, match.text, ", ".join(match.channel_links), 1.0, "auto", True)
        return GroupVerificationOutcome("auto_completed", True, True, False, match.verification_type, match.handler_name, "自动完成频道关注验证", message_id=match.message_id, chat_id=str(match.chat_id), details={"channel_links": match.channel_links})
    if match.verification_type == "simple_callback_confirm" and request.allow_auto_click_callback:
        confirm_button = next((button for button in match.buttons if button.get("type") == "callback" and _is_confirm_button(str(button.get("text") or ""))), None)
        if confirm_button:
            await click_verification_callback(request.client, request.entity, match.message_id, confirm_button, group_link=request.group_link)
            await asyncio.sleep(3)
            await record_verification(request.task_id, request.account_id, request.group_link, match.verification_type, match.text, str(confirm_button.get("text") or ""), 1.0, "auto", True)
            return GroupVerificationOutcome("auto_completed", True, True, False, match.verification_type, match.handler_name, "自动点击确认验证按钮", message_id=match.message_id, chat_id=str(match.chat_id))
    if request.manual_fallback:
        return await _create_manual_conversation(request, match, "当前验证类型需人工处理")
    return GroupVerificationOutcome("not_supported", False, False, False, match.verification_type, match.handler_name, "当前验证类型不支持自动处理", message_id=match.message_id, chat_id=str(match.chat_id))


async def _create_manual_conversation(request: GroupVerificationRequest, match: VerificationMatch, reason: str) -> GroupVerificationOutcome:
    verification_data = {
        "source": request.source,
        "verification_type": match.verification_type,
        "handler_name": match.handler_name,
        "question": match.text,
        "buttons": match.buttons,
        "message_id": match.message_id,
        "chat_id": str(match.chat_id),
        "channel_links": match.channel_links,
        "reason": reason,
    }
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            """
            INSERT INTO conversations(
                task_id, account_id, source_group_link, group_link,
                target_user_id, target_display_name,
                status, reply_mode, verification_type, verification_data,
                reason, notifications_enabled, updated_at
            ) VALUES (?, ?, ?, ?, '', ?, 'pending_verification', 'manual', ?, ?, ?, 1, CURRENT_TIMESTAMP)
            """,
            (request.task_id, request.account_id, request.group_link, request.group_link, f"群组验证 - {request.group_link}", match.verification_type, json.dumps(verification_data, ensure_ascii=False), reason),
        )
        conversation_id = int(cursor.lastrowid)
        await cursor.close()
        await db.execute(
            "INSERT INTO conversation_messages(conversation_id, role, text, verification_buttons) VALUES (?, 'system', ?, ?)",
            (conversation_id, _format_manual_message(match, reason), json.dumps(match.buttons, ensure_ascii=False)),
        )
        await db.execute(
            """
            UPDATE task_runtime_bindings
            SET status = 'paused', in_group = 1, exception_reason = ?, updated_at = CURRENT_TIMESTAMP
            WHERE task_id = ? AND group_link = ? AND account_id = ?
            """,
            (reason[:500], request.task_id, request.group_link, request.account_id),
        )
        await _append_event_log(db, level="info", event_type="group_verification_manual_created", message=f"群验证已推送人工处理：{request.group_link}", details={"task_id": request.task_id, "account_id": request.account_id, "group_link": request.group_link, "conversation_id": conversation_id, "verification_type": match.verification_type})
        await db.commit()
    await record_verification(request.task_id, request.account_id, request.group_link, match.verification_type, match.text, "", 0.0, "pending_manual", False, reason)
    return GroupVerificationOutcome("manual_created", False, False, True, match.verification_type, match.handler_name, reason, conversation_id=conversation_id, message_id=match.message_id, chat_id=str(match.chat_id), details={"buttons": match.buttons, "channel_links": match.channel_links})


def _format_manual_message(match: VerificationMatch, reason: str) -> str:
    channels = ", ".join(match.channel_links) if match.channel_links else "无"
    join_buttons = [button for button in match.buttons if button.get("action_hint") == "join_channel"]
    confirm_buttons = [button for button in match.buttons if button.get("action_hint") == "confirm_joined"]
    callback_choices = [
        str(button.get("text") or "").strip()
        for button in match.buttons
        if button.get("type") == "callback" and button.get("action_hint") != "confirm_joined" and str(button.get("text") or "").strip()
    ]
    has_join_flow = match.verification_type == "channel_follow_confirm" and (match.channel_links or join_buttons) and confirm_buttons
    is_button_quiz = match.verification_type == "button_quiz" or len(callback_choices) > 1
    if has_join_flow:
        instructions = (
            "先点击加入频道按钮，再点击我已加入确认完成。 / "
            "Click the join-channel button first, then click I’ve joined to confirm completion."
        )
    elif is_button_quiz:
        instructions = (
            "请根据验证内容选择下方正确的验证码/答案按钮；无法判断时请打开群内原验证消息核对。 / "
            "Choose the correct captcha/answer button below based on the verification content; "
            "if unsure, check the original verification message in the group."
        )
    elif match.verification_type == "text_answer":
        instructions = (
            "请根据验证内容在输入框发送验证答案。 / "
            "Send the verification answer in the input box based on the verification content."
        )
    else:
        instructions = (
            "请根据验证内容点击下方匹配的按钮或手动完成验证。 / "
            "Click the matching button below or manually complete the verification based on the content."
        )
    button_summary = ""
    if callback_choices:
        button_summary = "\n\n候选按钮 / Candidate buttons：" + ", ".join(callback_choices)
    return (
        "群组验证需要人工处理 / Group verification needs manual handling\n\n"
        f"原因 / Reason：{reason}\n\n"
        f"操作说明 / Instructions：{instructions}\n\n"
        f"验证内容 / Verification content：{match.text or '-'}\n\n"
        f"频道/链接 / Channel links：{channels}"
        f"{button_summary}"
    )


async def _log_verification_event(request: GroupVerificationRequest, level: str, event_type: str, message: str, details: dict[str, Any] | None = None) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await _append_event_log(db, level=level, event_type=event_type, message=message, details={"task_id": request.task_id, "account_id": request.account_id, "group_link": request.group_link, **(details or {})})
        await db.commit()


async def handle_group_verification(request: GroupVerificationRequest) -> GroupVerificationOutcome:
    request = _policy_from_request(request)
    if request.mode == "off":
        return GroupVerificationOutcome("disabled", True, False, False, reason="群验证处理未启用")
    await _log_verification_event(request, "info", "group_verification_check_started", f"开始检测群验证：{request.group_link}", {"source": request.source, "mode": request.mode})
    messages = await _collect_verification_messages(request)
    matches: list[VerificationMatch] = []
    for message in messages:
        match = await _match_message(message, getattr(request.entity, "id", request.group_link), request.client, request.entity)
        if match:
            matches.append(match)
    matches.sort(key=lambda item: item.confidence, reverse=True)
    if not matches:
        await _log_verification_event(request, "info", "group_verification_not_detected", f"未检测到群验证：{request.group_link}", {"message_count": len(messages)})
        return GroupVerificationOutcome("no_verification", True, False, False, reason="未检测到验证")
    match = matches[0]
    await _log_verification_event(request, "info", "group_verification_detected", f"检测到群验证：{match.verification_type} - {request.group_link}", {"verification_type": match.verification_type, "handler_name": match.handler_name, "question": match.text[:500], "buttons": match.buttons, "channel_links": match.channel_links, "sender": match.metadata or {}})
    try:
        return await _handle_auto(request, match)
    except Exception as exc:
        await _log_verification_event(request, "warning", "group_verification_auto_failed", f"自动处理群验证失败：{exc}", {"verification_type": match.verification_type, "error": str(exc)})
        if request.manual_fallback:
            return await _create_manual_conversation(request, match, f"自动处理失败：{str(exc) or type(exc).__name__}")
        return GroupVerificationOutcome("failed", False, False, False, match.verification_type, match.handler_name, str(exc) or type(exc).__name__, message_id=match.message_id, chat_id=str(match.chat_id))


async def finalize_manual_verification(conversation_id: int, *, action_text: str = "人工处理完成") -> dict[str, Any]:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT * FROM conversations WHERE id = ?", (conversation_id,))
        row = await cursor.fetchone()
        await cursor.close()
        if not row:
            return {"ok": False, "message": "验证会话不存在"}
        conversation = dict(row)
        await db.execute("UPDATE conversations SET status = 'completed', reason = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?", (action_text, conversation_id))
        await db.execute("INSERT INTO conversation_messages(conversation_id, role, text) VALUES (?, 'system', ?)", (conversation_id, action_text))
        await db.execute(
            """
            UPDATE task_runtime_bindings
            SET status = 'assigned', in_group = 1, exception_reason = '', updated_at = CURRENT_TIMESTAMP
            WHERE task_id = ? AND group_link = ? AND account_id = ?
            """,
            (conversation["task_id"], conversation["group_link"], conversation["account_id"]),
        )
        await _append_event_log(db, level="info", event_type="group_verification_manual_completed", message=action_text, details={"conversation_id": conversation_id, "task_id": conversation["task_id"], "account_id": conversation["account_id"], "group_link": conversation["group_link"]})
        await db.commit()
    return {"ok": True, "message": action_text}
