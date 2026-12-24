from __future__ import annotations

import ast
import asyncio
import base64
import json
import mimetypes
import re
from dataclasses import dataclass
from datetime import datetime
from datetime import timedelta
from datetime import timezone
from typing import Any
from urllib.parse import parse_qs
from urllib.parse import urlparse

import aiosqlite

from app import group_memberships as memberships
from app.db import DB_PATH
from app.db import _append_event_log
from app.db import inspect_group_membership
from app.db import inspect_group_send_permission
from app.db import _normalize_group_link
from app.ai_preview import solve_verification_captcha
from app.verification_handler import record_verification
from app.telegram_feedback import typing_feedback

from telethon.tl.types import KeyboardButtonUrlAuth


DEFAULT_GROUP_VERIFICATION_POLICY = {
    "enabled": True,
    "mode": "auto_then_manual",
    "after_join_wait_seconds": 2,
    "observe_timeout_seconds": 12,
    "recent_message_limit": 15,
    "manual_fallback": True,
    "allow_auto_join_channel": True,
    "allow_auto_click_callback": True,
    "allow_auto_bot_confirm": True,
    "allow_auto_arithmetic_quiz": True,
    "allow_auto_text_answer": True,
    "bot_reply_timeout_seconds": 8,
}
MAX_VERIFICATION_MEDIA_BYTES = 768 * 1024
AI_CAPTCHA_AUTO_CLICK_MIN_CONFIDENCE = 0.85
BOT_AUTO_REPLY_POLL_INTERVAL_SECONDS = 0.5
BOT_AUTO_CONFIRM_SETTLE_SECONDS = 2.0
ARITHMETIC_AUTO_CONFIRM_SETTLE_SECONDS = 2.0
SIMPLE_CALLBACK_CONFIRM_SETTLE_SECONDS = 2.0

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
    "解禁",
    "解除禁言",
    "发言",
    "發言",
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
STALE_CALLBACK_ERROR_HINTS = (
    "message id is invalid",
    "can't do that operation on such message",
    "msg_id_invalid",
    "messageidinvalid",
    "getbotcallbackanswerrequest",
)
STALE_CALLBACK_USER_MESSAGE = "原验证消息已失效或不可点击，请在 Telegram 群内重新打开验证/重新入群后处理；完成 Telegram 侧验证后，请点击“检查是否已入群”。 / The original verification message is no longer actionable. Reopen the verification in Telegram or rejoin if needed; after handling it in Telegram, click \"Check group membership\"."
STALE_CALLBACK_REFRESHED_USER_MESSAGE = "原验证按钮已失效，当前会话已刷新为群内最新验证状态，请改用新的按钮继续处理；如果你已在 Telegram 完成验证，请点击“检查是否已入群”。 / The original verification button expired. This session was refreshed with the latest verification state from the group. Please use the new buttons, or click \"Check group membership\" if you already completed verification in Telegram."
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
TELEGRAM_USERNAME_RE = re.compile(r"[A-Za-z0-9_]{4,32}")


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
    allow_auto_bot_confirm: bool = True
    allow_auto_arithmetic_quiz: bool = True
    allow_auto_text_answer: bool = True
    bot_reply_timeout_seconds: int = 8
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


@dataclass(frozen=True)
class AccountIdentity:
    user_id: str = ""
    username: str = ""
    display_name: str = ""
    first_name: str = ""
    last_name: str = ""
    phone: str = ""


def _policy_from_request(request: GroupVerificationRequest) -> GroupVerificationRequest:
    policy = {**DEFAULT_GROUP_VERIFICATION_POLICY, **(request.context or {}).get("verification_policy", {})}
    request.mode = str(policy.get("mode") or request.mode or "auto_then_manual")
    request.after_join_wait_seconds = int(policy.get("after_join_wait_seconds") or request.after_join_wait_seconds)
    request.observe_timeout_seconds = int(policy.get("observe_timeout_seconds") or request.observe_timeout_seconds)
    request.recent_message_limit = int(policy.get("recent_message_limit") or request.recent_message_limit)
    request.manual_fallback = bool(policy.get("manual_fallback", request.manual_fallback))
    request.allow_auto_join_channel = bool(policy.get("allow_auto_join_channel", request.allow_auto_join_channel))
    request.allow_auto_click_callback = bool(policy.get("allow_auto_click_callback", request.allow_auto_click_callback))
    request.allow_auto_bot_confirm = bool(policy.get("allow_auto_bot_confirm", request.allow_auto_bot_confirm))
    request.allow_auto_arithmetic_quiz = bool(policy.get("allow_auto_arithmetic_quiz", request.allow_auto_arithmetic_quiz))
    request.allow_auto_text_answer = bool(policy.get("allow_auto_text_answer", request.allow_auto_text_answer))
    request.bot_reply_timeout_seconds = max(1, int(policy.get("bot_reply_timeout_seconds") or request.bot_reply_timeout_seconds))
    return request


def _message_text(message: Any) -> str:
    for field in ("text", "message", "raw_text"):
        value = getattr(message, field, "")
        if value:
            return str(value)
    return ""


def _truncate_debug_value(value: Any, limit: int = 2000) -> str:
    text = str(value or "")
    return text if len(text) <= limit else f"{text[:limit]}..."


def _account_identity_to_debug(identity: AccountIdentity | None) -> dict[str, Any]:
    if identity is None:
        return {}
    return {
        "user_id": identity.user_id,
        "username": identity.username,
        "display_name": identity.display_name,
        "first_name": identity.first_name,
        "last_name": identity.last_name,
        "has_phone": bool(identity.phone),
    }


async def _resolve_account_identity(client: Any) -> AccountIdentity | None:
    get_me = getattr(client, "get_me", None)
    if not callable(get_me):
        return None
    try:
        me = await get_me()
    except Exception:
        return None
    if me is None:
        return None
    first_name = str(getattr(me, "first_name", "") or "").strip()
    last_name = str(getattr(me, "last_name", "") or "").strip()
    display_name = " ".join(item for item in (first_name, last_name) if item).strip()
    return AccountIdentity(
        user_id=str(getattr(me, "id", "") or "").strip(),
        username=str(getattr(me, "username", "") or "").strip().lstrip("@"),
        display_name=display_name,
        first_name=first_name,
        last_name=last_name,
        phone=str(getattr(me, "phone", "") or "").strip(),
    )


def _message_debug_summary(message: Any, chat_id: Any) -> dict[str, Any]:
    message_date = getattr(message, "date", None)
    sender = getattr(message, "sender", None)
    return {
        "message_id": str(getattr(message, "id", "") or ""),
        "chat_id": str(chat_id or ""),
        "date": message_date.isoformat() if isinstance(message_date, datetime) else str(message_date or ""),
        "text": _truncate_debug_value(_message_text(message)),
        "buttons": extract_buttons(message),
        "sender": {
            "id": str(getattr(sender, "id", "") or ""),
            "username": str(getattr(sender, "username", "") or ""),
            "bot": bool(getattr(sender, "bot", False)),
        } if sender is not None else {},
    }


def build_verification_debug_snapshot(request: GroupVerificationRequest, match: VerificationMatch, messages: list[Any], matches: list[VerificationMatch], account_identity: AccountIdentity | None = None) -> dict[str, Any]:
    candidate_summaries = [_message_debug_summary(message, getattr(request.entity, "id", request.group_link)) for message in messages[: max(1, request.recent_message_limit)]]
    matched_ids = {item.message_id for item in matches}
    for item in candidate_summaries:
        item["matched"] = item.get("message_id") in matched_ids
        item["ownership"] = _classify_message_ownership(str(item.get("text") or ""), account_identity)
    return {
        "source": request.source,
        "task_id": request.task_id,
        "account_id": request.account_id,
        "group_link": request.group_link,
        "mode": request.mode,
        "observe_timeout_seconds": request.observe_timeout_seconds,
        "recent_message_limit": request.recent_message_limit,
        "account_identity": _account_identity_to_debug(account_identity),
        "matched_message": _message_debug_summary(match.message, match.chat_id),
        "match": {
            "verification_type": match.verification_type,
            "handler_name": match.handler_name,
            "confidence": match.confidence,
            "reason": match.reason,
            "channel_links": match.channel_links,
            "sender": match.metadata or {},
            "ownership": (match.metadata or {}).get("ownership", {}),
        },
        "candidate_messages": candidate_summaries,
    }


def _verification_media_mime(message: Any) -> str:
    file_info = getattr(message, "file", None)
    mime = str(getattr(file_info, "mime_type", "") or "")
    if mime and mime.lower() not in {"application/octet-stream", "binary/octet-stream"}:
        return mime
    media = getattr(message, "media", None)
    document = getattr(media, "document", None)
    document_mime = str(getattr(document, "mime_type", "") or "")
    if document_mime and document_mime.lower() not in {"application/octet-stream", "binary/octet-stream"}:
        return document_mime
    filename = str(getattr(file_info, "name", "") or getattr(file_info, "file_name", "") or "")
    if not filename:
        for attribute in list(getattr(document, "attributes", None) or []):
            filename = str(getattr(attribute, "file_name", "") or "")
            if filename:
                break
    if filename:
        guessed_mime = mimetypes.guess_type(filename)[0]
        if guessed_mime:
            return guessed_mime
    if getattr(message, "photo", None) is not None:
        return "image/jpeg"
    return mime or document_mime


def _is_telegram_animation_media(message: Any) -> bool:
    media = getattr(message, "media", None)
    document = getattr(media, "document", None)
    attributes = list(getattr(document, "attributes", None) or [])
    attributes.extend(list(getattr(getattr(message, "file", None), "attributes", None) or []))
    for attribute in attributes:
        name = type(attribute).__name__.lower()
        if "animated" in name:
            return True
    return bool(getattr(message, "gif", None))


def _verification_media_type(message: Any, mime: str) -> str:
    normalized = mime.lower()
    if normalized.startswith("image/"):
        return "image"
    if normalized.startswith("video/") and _is_telegram_animation_media(message):
        return "video"
    return ""


async def _download_verification_media_bytes(client: Any, message: Any) -> bytes | None:
    download_media = getattr(message, "download_media", None)
    if callable(download_media):
        return await download_media(file=bytes)
    if client is not None:
        return await client.download_media(message, file=bytes)
    return None


async def _build_verification_media_payload_for_message(client: Any, message: Any) -> list[dict[str, Any]]:
    mime = _verification_media_mime(message)
    media_type = _verification_media_type(message, mime)
    if not media_type:
        return []
    try:
        media_bytes = await _download_verification_media_bytes(client, message)
    except Exception:
        return [{"type": media_type, "mime": mime, "skipped": True, "reason": "media_unavailable"}]
    if not media_bytes:
        return [{"type": media_type, "mime": mime, "skipped": True, "reason": "media_unavailable"}]
    size = len(media_bytes)
    if size > MAX_VERIFICATION_MEDIA_BYTES:
        return [{"type": media_type, "mime": mime, "size": size, "skipped": True, "reason": "media_too_large"}]
    data_url = f"data:{mime};base64,{base64.b64encode(media_bytes).decode('ascii')}"
    return [{"type": media_type, "mime": mime, "size": size, "data_url": data_url}]


async def _build_verification_media_payload(request: GroupVerificationRequest, match: VerificationMatch) -> list[dict[str, Any]]:
    return await _build_verification_media_payload_for_message(request.client, match.message)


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


def is_stale_callback_error(exc: BaseException) -> bool:
    message = f"{type(exc).__name__}: {exc}".lower()
    return any(hint in message for hint in STALE_CALLBACK_ERROR_HINTS)


def normalize_bot_start_url(url: str) -> dict[str, str] | None:
    """Return lightweight bot-start metadata for Telegram bot private-chat verification URLs."""
    value = str(url or "").strip()
    if not value:
        return None
    parsed = urlparse(value if re.match(r"^[a-z][a-z0-9+.-]*://", value, re.IGNORECASE) else f"https://{value.lstrip('/')}")
    scheme = parsed.scheme.lower()
    host = parsed.netloc.lower()
    query = parse_qs(parsed.query, keep_blank_values=True)
    if scheme in {"http", "https"} and host in {"t.me", "www.t.me", "telegram.me", "www.telegram.me"}:
        username = parsed.path.strip("/").split("/", 1)[0]
        payload = (query.get("start") or [""])[0]
    elif scheme == "tg" and parsed.netloc.lower() == "resolve":
        username = (query.get("domain") or [""])[0]
        payload = (query.get("start") or [""])[0]
    else:
        return None
    if "start" not in query:
        return None
    username = str(username or "").lstrip("@").strip()
    if not TELEGRAM_USERNAME_RE.fullmatch(username):
        return None
    return {"bot_username": username, "start_payload": str(payload or ""), "url": value}


def normalize_bare_telegram_username_url(url: str) -> dict[str, str] | None:
    """Return username metadata for a bare Telegram username/profile URL.

    This intentionally does not mean every bare ``t.me/<name>`` URL is a bot. Callers
    must only use this in a verification-button context, because a Telegram username
    can also point to a normal channel or group.
    """
    value = str(url or "").strip()
    if not value:
        return None
    if TELEGRAM_USERNAME_RE.fullmatch(value.lstrip("@")):
        username = value.lstrip("@")
        return {"bot_username": username, "start_payload": "", "url": value}
    parsed = urlparse(value if re.match(r"^[a-z][a-z0-9+.-]*://", value, re.IGNORECASE) else f"https://{value.lstrip('/')}")
    scheme = parsed.scheme.lower()
    host = parsed.netloc.lower()
    query = parse_qs(parsed.query, keep_blank_values=True)
    if query:
        return None
    if scheme in {"http", "https"} and host in {"t.me", "www.t.me", "telegram.me", "www.telegram.me"}:
        path_parts = [part for part in parsed.path.strip("/").split("/") if part]
        if len(path_parts) != 1:
            return None
        username = path_parts[0].lstrip("@").strip()
    elif scheme == "tg" and parsed.netloc.lower() == "resolve":
        username = (query.get("domain") or [""])[0].lstrip("@").strip()
    else:
        return None
    if not TELEGRAM_USERNAME_RE.fullmatch(username):
        return None
    return {"bot_username": username, "start_payload": "", "url": value}


def _has_bare_bot_verification_context(context_text: str, button_text: str) -> bool:
    """Whether surrounding text is strong enough to treat a bare username as a bot start."""
    if not any(keyword.lower() in (button_text or "").lower() for keyword in VERIFY_BUTTON_KEYWORDS):
        return False
    lower_text = (context_text or "").lower()
    has_bot_or_verify_keyword = any(
        keyword in lower_text
        for keyword in (
            "验证",
            "驗證",
            "机器人",
            "機器人",
            "禁言",
            "发言",
            "發言",
            "verify",
            "verification",
            "captcha",
            "bot",
            "human",
            "spam",
            "muted",
        )
    )
    has_consequence = _has_any_phrase(context_text, VERIFY_CONSEQUENCE_PHRASES)
    has_joined_user = _has_joined_user_reference(context_text)
    return (
        has_bot_or_verify_keyword
        or _has_any_phrase(context_text, STRONG_VERIFY_PHRASES)
        or (has_consequence and has_joined_user)
    )


def _bare_bot_start_metadata_from_context(button: dict[str, Any], context_text: str = "") -> dict[str, str] | None:
    metadata = normalize_bare_telegram_username_url(str(button.get("url") or ""))
    if not metadata:
        return None
    action_hint = str(button.get("action_hint") or "").strip()
    if action_hint == "start_bot_verification":
        return metadata
    if _has_bare_bot_verification_context(context_text, str(button.get("text") or "")):
        return metadata
    return None


def bot_start_metadata_from_button(button: dict[str, Any], context_text: str = "") -> dict[str, str] | None:
    """Return bot-start metadata from current or legacy verification button payloads.

    New records store ``action_hint=start_bot_verification`` plus normalized metadata.
    Older pending verification records may only have a URL button with a Telegram bot
    ``start`` link, or may have stored the derived ``bot_username`` / ``start_payload``
    fields before the action hint existed. Keep this intentionally conservative: never
    infer a bot from display text alone. Bare username/profile URLs are accepted only
    when the stored action hint already says this is a bot verification button, or
    when callers provide verification-message context strong enough to disambiguate.
    """
    if not isinstance(button, dict):
        return None
    button_type = str(button.get("type") or "").strip().lower()
    if button_type and button_type != "url":
        return None
    url_metadata = normalize_bot_start_url(str(button.get("url") or ""))
    if url_metadata:
        return url_metadata

    bare_metadata = _bare_bot_start_metadata_from_context(button, context_text)
    if bare_metadata:
        return bare_metadata

    bot_username = str(button.get("bot_username") or "").lstrip("@").strip()
    if not TELEGRAM_USERNAME_RE.fullmatch(bot_username):
        return None
    metadata = {
        "bot_username": bot_username,
        "start_payload": str(button.get("start_payload") or ""),
    }
    url = str(button.get("url") or "").strip()
    if url:
        metadata["url"] = url
    return metadata


def extract_buttons(message: Any, context_text: str = "") -> list[dict[str, Any]]:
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

            # Detect KeyboardButtonUrlAuth (browser OAuth buttons)
            is_url_auth = isinstance(button, KeyboardButtonUrlAuth)
            button_id = getattr(button, "button_id", None) if is_url_auth else None

            # Determine button type
            if data:
                button_type = "callback"
            elif is_url_auth:
                button_type = "url_auth"
            elif url:
                button_type = "url"
            else:
                button_type = "text"

            # Determine action hint
            if is_url_auth:
                action_hint = "url_auth"
            else:
                bot_start = normalize_bot_start_url(url)
                if not bot_start and button_type == "url":
                    bot_start = _bare_bot_start_metadata_from_context({"text": text, "url": url}, context_text)
                action_hint = "start_bot_verification" if bot_start else "confirm_joined" if _is_confirm_button(text) else "join_channel" if _extract_channel_links(url) else ""
                bot_payload = bot_start or {}

            button_dict = {
                "index": len(buttons),
                "text": text,
                "type": button_type,
                "url": url,
                "data": data,
                "data_encoding": encoding,
                "action_hint": action_hint,
            }

            # Add button_id for url_auth buttons
            if button_id is not None:
                button_dict["button_id"] = button_id

            # Add bot metadata for start_bot_verification buttons
            if not is_url_auth and button_type == "url":
                bot_start = normalize_bot_start_url(url)
                if not bot_start:
                    bot_start = _bare_bot_start_metadata_from_context({"text": text, "url": url}, context_text)
                if bot_start:
                    button_dict.update(bot_start)

            buttons.append(button_dict)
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
        if button.get("action_hint") == "start_bot_verification":
            continue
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


async def _collect_verification_messages_for_refresh(request: GroupVerificationRequest) -> list[Any]:
    messages: list[Any] = []
    seen: set[str] = set()

    def add_message(message: Any) -> None:
        message_id = str(getattr(message, "id", "") or id(message))
        if not message_id or message_id in seen:
            return
        seen.add(message_id)
        messages.append(message)

    try:
        async for message in request.client.iter_messages(request.entity, limit=max(1, request.recent_message_limit)):
            add_message(message)
    except Exception as exc:
        await _log_verification_event(
            request,
            "warning",
            "group_verification_refresh_recent_messages_failed",
            f"刷新群验证快照时读取最近消息失败：{exc}",
            {"error": str(exc)},
        )

    observe_seconds = max(0, min(2, int(request.observe_timeout_seconds or 0)))
    if observe_seconds <= 0:
        return messages

    from telethon import events

    async def message_handler(event: Any) -> None:
        add_message(event.message)

    request.client.add_event_handler(message_handler, events.NewMessage(chats=request.entity))
    try:
        await asyncio.sleep(observe_seconds)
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


def _normalize_identity_token(value: str) -> str:
    return re.sub(r"\s+", " ", (value or "").strip().lower())


def _extract_user_reference_ids(text: str) -> set[str]:
    return {item for item in re.findall(r"tg://user\?id=(\d+)", text or "", re.IGNORECASE) if item}


def _extract_user_reference_usernames(text: str) -> set[str]:
    return {item.lower() for item in re.findall(r"@([a-zA-Z0-9_]{5,32})", text or "") if item}


def _has_username_user_reference_context(text: str) -> bool:
    value = text or ""
    lower_value = value.lower()
    return (
        any(keyword in value for keyword in ("欢迎", "歡迎"))
        or any(phrase in lower_value for phrase in ("welcome", "joined the group", "new member"))
    )


def _extract_joined_user_reference_usernames(text: str) -> set[str]:
    """Return @usernames that are likely the joined account, not channel links.

    Telegram group verification prompts often mix user mentions and @channel links in the
    same message. Treating every @name in a welcome-style verification as another account
    would reject legitimate generic channel-follow challenges such as
    "欢迎加入，请关注 @channel 后验证". Keep the "other account" signal conservative: only
    usernames that appear in the direct joined-user slot are considered explicit owners.
    """
    value = text or ""
    usernames: set[str] = set()
    patterns = (
        r"(?:欢迎|歡迎)(?:回来|回來)?\s*@([a-zA-Z0-9_]{5,32})",
        r"welcome(?:\s+back)?\s+@([a-zA-Z0-9_]{5,32})",
        r"@([a-zA-Z0-9_]{5,32})\s+(?:joined|has\s+joined|welcome)",
    )
    for pattern in patterns:
        usernames.update(item.lower() for item in re.findall(pattern, value, re.IGNORECASE) if item)
    return usernames


def _classify_message_ownership(text: str, identity: AccountIdentity | None) -> dict[str, Any]:
    """Classify whether a public group message appears to target the current account.

    Explicit references to another Telegram user must not be reused for this account; generic
    no-reference verification prompts stay eligible as a fallback for bots that do not mention users.
    """
    value = text or ""
    lower_value = value.lower()
    reference_ids = _extract_user_reference_ids(value)
    reference_usernames = _extract_user_reference_usernames(value)
    current_matches: list[str] = []
    other_references: list[str] = []

    if identity is not None:
        if identity.user_id and identity.user_id in reference_ids:
            current_matches.append("tg_user_id")
        elif reference_ids:
            other_references.extend(f"tg_user_id:{item}" for item in sorted(reference_ids))

        username = identity.username.lower().lstrip("@") if identity.username else ""
        joined_usernames = _extract_joined_user_reference_usernames(value)
        if username and username in reference_usernames:
            current_matches.append("username")
        elif joined_usernames and _has_username_user_reference_context(value):
            other_references.extend(f"username:{item}" for item in sorted(joined_usernames))

        for label, token in (("display_name", identity.display_name), ("first_name", identity.first_name)):
            normalized = _normalize_identity_token(token)
            if len(normalized) >= 3 and re.search(rf"(?<![\w@]){re.escape(normalized)}(?![\w@])", lower_value):
                current_matches.append(label)
                break
    else:
        # Without the current account identity, preserve legacy matching behavior.
        pass

    has_strong_current_match = any(item in current_matches for item in ("tg_user_id", "username"))
    if other_references and not has_strong_current_match:
        classification = "other_account"
        rank = -1
    elif current_matches:
        classification = "current_account"
        rank = 2
    elif reference_ids or reference_usernames:
        classification = "referenced_unknown"
        rank = 1
    else:
        classification = "generic"
        rank = 1
    return {
        "classification": classification,
        "rank": rank,
        "current_match_fields": current_matches,
        "other_references": other_references,
        "reference_ids": sorted(reference_ids),
        "reference_usernames": sorted(reference_usernames),
    }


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


async def _match_message(message: Any, chat_id: Any, client: Any = None, chat: Any = None, account_identity: AccountIdentity | None = None) -> VerificationMatch | None:
    text = _message_text(message)
    buttons = extract_buttons(message, text)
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
    callback_buttons = [button for button in buttons if button.get("type") == "callback"]
    has_callback = bool(callback_buttons)
    has_contextual_consequence = has_consequence and (has_verify_keyword or has_joined_user or has_verify_callback)
    message_id = str(getattr(message, "id", ""))
    sender = await _sender_info(message, client, chat)
    ownership = _classify_message_ownership(text, account_identity)
    likely_sender = bool(sender.get("is_likely_verification_sender"))
    if ownership.get("classification") == "other_account":
        return None
    metadata = {**sender, "ownership": ownership}
    has_targeted_callback_flow = (
        likely_sender
        and bool(callback_buttons)
        and ownership.get("classification") == "current_account"
        and has_joined_user
        and not channel_links
    )
    has_targeted_single_callback = has_targeted_callback_flow and len(callback_buttons) == 1
    # 普通欢迎、广告、搜索、签到、导航类消息经常带用户和按钮，必须先排除。
    if has_non_verify_context and not ((has_strong_verify or has_consequence) and has_verify_callback):
        return None
    if has_plain_welcome and not (has_strong_verify or has_consequence or has_verify_callback or has_targeted_callback_flow):
        return None
    if not (has_strong_verify or has_consequence or has_verify_callback or has_targeted_callback_flow):
        return None
    if not likely_sender:
        return None
    bot_start_buttons = [button for button in buttons if button.get("action_hint") == "start_bot_verification"]
    if bot_start_buttons and (has_strong_verify or has_consequence or has_joined_user):
        return VerificationMatch(True, 0.94, "bot_private_confirm", "BotPrivateConfirmHandler", message, message_id, chat_id, text, buttons, channel_links, "检测到 Bot 私聊确认验证", metadata)
    if channel_links and has_verify_callback and _has_channel_follow_instruction(text):
        return VerificationMatch(True, 0.96 if likely_sender else 0.82, "channel_follow_confirm", "ChannelFollowConfirmHandler", message, message_id, chat_id, text, buttons, channel_links, "检测到频道关注验证", metadata)
    if len(callback_buttons) == 1 and (
        has_targeted_single_callback
        or has_verify_callback and (has_strong_verify or has_consequence or has_joined_user)
        or has_strong_verify
        or has_contextual_consequence
    ):
        return VerificationMatch(True, 0.88 if likely_sender else 0.74, "simple_callback_confirm", "SimpleCallbackConfirmHandler", message, message_id, chat_id, text, buttons, channel_links, "检测到确认按钮验证", metadata)
    if (has_strong_verify or has_contextual_consequence or has_targeted_callback_flow) and len(callback_buttons) > 1:
        return VerificationMatch(True, 0.8 if likely_sender else 0.66, "button_quiz", "ButtonQuizHandler", message, message_id, chat_id, text, buttons, channel_links, "检测到按钮问答验证", metadata)
    if likely_sender and (has_strong_verify or has_verify_keyword) and ("?" in text or "？" in text or "回答" in text or "输入" in text):
        return VerificationMatch(True, 0.72, "text_answer", "TextAnswerHandler", message, message_id, chat_id, text, buttons, channel_links, "检测到文字回答验证", metadata)
    if likely_sender and (has_strong_verify or has_contextual_consequence) and (has_callback or buttons or has_joined_user):
        return VerificationMatch(True, 0.45, "manual_unknown", "FallbackManualHandler", message, message_id, chat_id, text, buttons, channel_links, "疑似验证但无法自动识别", metadata)
    return None


def _match_sort_key(match: VerificationMatch) -> tuple[int, float]:
    ownership = (match.metadata or {}).get("ownership") or {}
    try:
        rank = int(ownership.get("rank", 1))
    except Exception:
        rank = 1
    return (rank, match.confidence)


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


async def _wait_for_new_bot_messages(client: Any, peer: Any, after_message_id: int, timeout_seconds: int) -> list[Any]:
    deadline = asyncio.get_running_loop().time() + max(1, timeout_seconds)
    while True:
        messages: list[Any] = []
        async for message in client.iter_messages(peer, limit=8):
            if getattr(message, "out", False):
                continue
            try:
                if int(getattr(message, "id", 0) or 0) <= after_message_id:
                    continue
            except (TypeError, ValueError):
                continue
            messages.append(message)
        if messages:
            messages.sort(key=lambda item: int(getattr(item, "id", 0) or 0))
            return messages
        if asyncio.get_running_loop().time() >= deadline:
            return []
        await asyncio.sleep(BOT_AUTO_REPLY_POLL_INTERVAL_SECONDS)


async def _handle_single_step_bot_confirm(request: GroupVerificationRequest, match: VerificationMatch) -> GroupVerificationOutcome | None:
    start_buttons = [button for button in match.buttons if button.get("action_hint") == "start_bot_verification"]
    if len(start_buttons) != 1:
        return None
    metadata = bot_start_metadata_from_button(start_buttons[0], match.text)
    if not metadata:
        return None

    bot_username = str(metadata.get("bot_username") or "").lstrip("@").strip()
    peer = await request.client.get_entity(bot_username)
    payload = str(metadata.get("start_payload") or "").strip()
    async with typing_feedback(request.client, peer):
        sent_message = await request.client.send_message(peer, f"/start {payload}".strip())
    sent_message_id = int(getattr(sent_message, "id", 0) or 0)
    if sent_message_id <= 0:
        raise RuntimeError("Bot 验证启动消息缺少 message id")

    messages = await _wait_for_new_bot_messages(
        request.client,
        peer,
        sent_message_id,
        request.bot_reply_timeout_seconds,
    )
    actionable: list[tuple[Any, dict[str, Any]]] = []
    for message in messages:
        message_text = _message_text(message)
        for button in extract_buttons(message, message_text):
            if button.get("type") == "callback" and _is_confirm_button(str(button.get("text") or "")):
                actionable.append((message, button))
    if len(actionable) != 1:
        return None

    bot_message, confirm_button = actionable[0]
    await click_verification_callback(
        request.client,
        peer,
        str(getattr(bot_message, "id", "")),
        confirm_button,
    )
    await asyncio.sleep(BOT_AUTO_CONFIRM_SETTLE_SECONDS)

    membership = await inspect_group_membership(request.client, request.group_link)
    if not (membership.get("known") and membership.get("joined") is True):
        return None
    try:
        permission = await inspect_group_send_permission(request.client, request.group_link)
    except Exception as exc:
        permission = {"known": False, "can_send_messages": None, "reason": str(exc).strip() or type(exc).__name__}

    button_text = str(confirm_button.get("text") or "")
    await record_verification(
        request.task_id,
        request.account_id,
        request.group_link,
        match.verification_type,
        match.text,
        button_text,
        1.0,
        "bot_auto",
        True,
    )
    return GroupVerificationOutcome(
        "auto_completed",
        True,
        True,
        False,
        match.verification_type,
        match.handler_name,
        "自动完成 Bot 私聊确认验证",
        message_id=match.message_id,
        chat_id=str(match.chat_id),
        details={
            "bot_username": bot_username,
            "bot_message_id": str(getattr(bot_message, "id", "")),
            "button_text": button_text,
            "membership": membership,
            "permission": permission,
        },
    )


def _evaluate_arithmetic_node(node: ast.AST) -> float:
    if isinstance(node, ast.Expression):
        return _evaluate_arithmetic_node(node.body)
    if isinstance(node, ast.Constant) and type(node.value) in {int, float}:
        value = float(node.value)
    elif isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        operand = _evaluate_arithmetic_node(node.operand)
        value = operand if isinstance(node.op, ast.UAdd) else -operand
    elif isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div)):
        left = _evaluate_arithmetic_node(node.left)
        right = _evaluate_arithmetic_node(node.right)
        if isinstance(node.op, ast.Add):
            value = left + right
        elif isinstance(node.op, ast.Sub):
            value = left - right
        elif isinstance(node.op, ast.Mult):
            value = left * right
        else:
            if right == 0:
                raise ValueError("division by zero")
            value = left / right
    else:
        raise ValueError("unsupported arithmetic expression")
    if not (-1_000_000_000 <= value <= 1_000_000_000):
        raise ValueError("arithmetic result out of range")
    return value


def _solve_arithmetic_challenge(text: str) -> str:
    matches = re.findall(r"(?<![\w.])([0-9.\s()+\-*/×÷]{3,64})\s*=\s*[?？]", text or "")
    if not matches:
        return ""
    expression = str(matches[-1] or "").strip().replace("×", "*").replace("÷", "/")
    if not expression or len(expression) > 64:
        return ""
    try:
        parsed = ast.parse(expression, mode="eval")
        result = _evaluate_arithmetic_node(parsed)
    except (SyntaxError, TypeError, ValueError, ZeroDivisionError):
        return ""
    if result.is_integer():
        return str(int(result))
    return format(result, ".10g")


async def _handle_auto(request: GroupVerificationRequest, match: VerificationMatch) -> GroupVerificationOutcome:
    manual_fallback_reason = "当前验证类型需人工处理"
    if request.mode == "manual_only":
        return await _create_manual_conversation(request, match, "配置为人工处理验证")
    if match.verification_type == "bot_private_confirm" and request.allow_auto_bot_confirm:
        outcome = await _handle_single_step_bot_confirm(request, match)
        if outcome:
            return outcome
        manual_fallback_reason = "Bot 私聊验证未返回唯一可确认按钮，或点击后无法确认账号仍在群内，已转人工处理"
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
        callback_buttons = [button for button in match.buttons if button.get("type") == "callback"]
        confirm_button = next((button for button in callback_buttons if _is_confirm_button(str(button.get("text") or ""))), None)
        if confirm_button is None and len(callback_buttons) == 1:
            confirm_button = callback_buttons[0]
        if confirm_button:
            await click_verification_callback(request.client, request.entity, match.message_id, confirm_button, group_link=request.group_link)
            await asyncio.sleep(SIMPLE_CALLBACK_CONFIRM_SETTLE_SECONDS)
            membership = await inspect_group_membership(request.client, request.group_link)
            try:
                permission = await inspect_group_send_permission(request.client, request.group_link)
            except Exception as exc:
                permission = {"known": False, "can_send_messages": None, "reason": str(exc).strip() or type(exc).__name__}
            membership_failed = membership.get("known") and membership.get("joined") is False
            account_still_muted = (
                permission.get("known")
                and permission.get("can_send_messages") is False
                and str(permission.get("send_permission_scope") or "") == "account"
            )
            if membership_failed or account_still_muted:
                reason = "验证按钮已点击，但账号未留在群内或仍处于账号级禁言状态"
                if request.manual_fallback:
                    return await _create_manual_conversation(request, match, reason)
                return GroupVerificationOutcome("failed", False, False, False, match.verification_type, match.handler_name, reason, message_id=match.message_id, chat_id=str(match.chat_id), details={"membership": membership, "permission": permission})
            await record_verification(request.task_id, request.account_id, request.group_link, match.verification_type, match.text, str(confirm_button.get("text") or ""), 1.0, "auto", True)
            return GroupVerificationOutcome("auto_completed", True, True, False, match.verification_type, match.handler_name, "自动点击唯一确认验证按钮", message_id=match.message_id, chat_id=str(match.chat_id), details={"membership": membership, "permission": permission, "button_text": str(confirm_button.get("text") or "")})
    if match.verification_type == "button_quiz" and request.allow_auto_click_callback:
        callback_buttons = [button for button in match.buttons if button.get("type") == "callback" and str(button.get("text") or "").strip()]
        arithmetic_answer = _solve_arithmetic_challenge(match.text) if request.allow_auto_arithmetic_quiz else ""
        arithmetic_buttons = [button for button in callback_buttons if str(button.get("text") or "").strip() == arithmetic_answer]
        arithmetic_clicked = False
        if arithmetic_answer and len(arithmetic_buttons) == 1:
            selected_button = arithmetic_buttons[0]
            await click_verification_callback(request.client, request.entity, match.message_id, selected_button, group_link=request.group_link)
            arithmetic_clicked = True
            await asyncio.sleep(ARITHMETIC_AUTO_CONFIRM_SETTLE_SECONDS)
            membership = await inspect_group_membership(request.client, request.group_link)
            if not (membership.get("known") and membership.get("joined") is False):
                await record_verification(request.task_id, request.account_id, request.group_link, match.verification_type, match.text, arithmetic_answer, 1.0, "rule_auto", True)
                return GroupVerificationOutcome("auto_completed", True, True, False, match.verification_type, match.handler_name, "自动完成群内算术按钮验证", message_id=match.message_id, chat_id=str(match.chat_id), details={"answer": arithmetic_answer, "membership": membership})
            manual_fallback_reason = "算术验证按钮已点击，但账号已不在群内，已转人工处理"

        media_payload = await _build_verification_media_payload(request, match) if not arithmetic_clicked else []
        image = next((item for item in media_payload if item.get("type") == "image" and item.get("data_url")), None)
        if arithmetic_clicked:
            pass
        elif not image:
            manual_fallback_reason = "按钮验证没有可自动求解的算术题或可用于 AI 识别的图片，已转人工处理"
        elif not callback_buttons:
            manual_fallback_reason = "图片按钮验证码缺少可点击的候选按钮，已转人工处理"
        else:
            candidate_texts = [str(button.get("text") or "") for button in callback_buttons]
            try:
                decision = await solve_verification_captcha(image_data_url=str(image.get("data_url") or ""), candidate_buttons=candidate_texts)
            except Exception as exc:
                decision = {"ok": False, "reason": str(exc).strip() or type(exc).__name__}
            selected_text = str(decision.get("selected_text") or "").strip()
            confidence = _ai_decision_confidence(decision)
            selected_button = next((button for button in callback_buttons if str(button.get("text") or "").strip() == selected_text), None)
            if decision.get("ok") and selected_button and confidence >= AI_CAPTCHA_AUTO_CLICK_MIN_CONFIDENCE:
                await click_verification_callback(request.client, request.entity, match.message_id, selected_button, group_link=request.group_link)
                await asyncio.sleep(3)
                await record_verification(request.task_id, request.account_id, request.group_link, match.verification_type, match.text, selected_text, confidence, "ai_auto", True)
                return GroupVerificationOutcome("auto_completed", True, True, False, match.verification_type, match.handler_name, "AI 自动选择图片验证码按钮", message_id=match.message_id, chat_id=str(match.chat_id), details={"ai_decision": decision})
            manual_fallback_reason = _format_ai_captcha_decision_message(decision, candidate_texts)
            metadata = dict(match.metadata or {})
            metadata["ai_captcha_decision"] = _sanitize_ai_captcha_decision(decision, candidate_texts, manual_fallback_reason)
            match.metadata = metadata
    if request.manual_fallback:
        return await _create_manual_conversation(request, match, manual_fallback_reason)
    return GroupVerificationOutcome("not_supported", False, False, False, match.verification_type, match.handler_name, "当前验证类型不支持自动处理", message_id=match.message_id, chat_id=str(match.chat_id))


async def _create_manual_conversation(request: GroupVerificationRequest, match: VerificationMatch, reason: str) -> GroupVerificationOutcome:
    verification_media = await _build_verification_media_payload(request, match)
    context = dict(request.context or {})
    ai_captcha_decision = (match.metadata or {}).get("ai_captcha_decision", {})
    verification_data = {
        "source": request.source,
        "task_id": request.task_id,
        "account_id": request.account_id,
        "group_link": request.group_link,
        "target_id": context.get("target_id") or 0,
        "context": context,
        "verification_type": match.verification_type,
        "handler_name": match.handler_name,
        "question": match.text,
        "buttons": match.buttons,
        "message_id": match.message_id,
        "chat_id": str(match.chat_id),
        "channel_links": match.channel_links,
        "reason": reason,
        "debug_snapshot": (match.metadata or {}).get("debug_snapshot", {}),
        "action_history": [],
        "media": verification_media,
    }
    if isinstance(ai_captcha_decision, dict) and ai_captcha_decision:
        verification_data["ai_captcha_decision"] = ai_captcha_decision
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
            "INSERT INTO conversation_messages(conversation_id, role, text, verification_buttons, verification_media) VALUES (?, 'system', ?, ?, ?)",
            (conversation_id, _format_manual_message(match, reason), json.dumps(match.buttons, ensure_ascii=False), json.dumps(verification_media, ensure_ascii=False)),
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
    bot_start_buttons = [button for button in match.buttons if button.get("action_hint") == "start_bot_verification"]
    callback_choices = [
        str(button.get("text") or "").strip()
        for button in match.buttons
        if button.get("type") == "callback"
        and (button.get("action_hint") != "confirm_joined" or match.verification_type != "channel_follow_confirm")
        and str(button.get("text") or "").strip()
    ]
    has_join_flow = match.verification_type == "channel_follow_confirm" and (match.channel_links or join_buttons) and confirm_buttons
    is_button_quiz = match.verification_type == "button_quiz" or len(callback_choices) > 1
    if bot_start_buttons:
        instructions = (
            "请点击 Bot 验证按钮，在当前系统会话中完成机器人私聊问题；完成后点击检查是否已入群。 / "
            "Click the bot verification button, complete the bot private-chat questions here, then check group membership."
        )
    elif has_join_flow:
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
    ai_captcha_decision = (match.metadata or {}).get("ai_captcha_decision", {})
    ai_status = ""
    if isinstance(ai_captcha_decision, dict) and ai_captcha_decision.get("display_message"):
        ai_status = f"\n\nAI 识别状态 / AI captcha status：{ai_captcha_decision.get('display_message')}"
    return (
        "群组验证需要人工处理 / Group verification needs manual handling\n\n"
        f"原因 / Reason：{reason}\n\n"
        f"操作说明 / Instructions：{instructions}\n\n"
        f"验证内容 / Verification content：{match.text or '-'}\n\n"
        f"频道/链接 / Channel links：{channels}"
        f"{ai_status}"
        f"{button_summary}"
    )


def _safe_ai_decision_text(value: Any, limit: int = 300) -> str:
    text = str(value or "").replace("\r", " ").replace("\n", " ").strip()
    text = re.sub(r"(?i)(api[_-]?key|authorization|bearer|access[_-]?token|auth[_-]?key)(\s*[:=]\s*|\s+)[^\s,;&]+", r"\1\2[redacted]", text)
    text = re.sub(r"(?i)([?&](?:key|api_key|access_token)=)[^\s&]+", r"\1[redacted]", text)
    text = re.sub(r"sk-[A-Za-z0-9_-]{12,}", "sk-[redacted]", text)
    return text if len(text) <= limit else f"{text[:limit]}..."


def _format_confidence(value: Any) -> str:
    try:
        return f"{float(value):.2f}"
    except (TypeError, ValueError):
        return "0.00"


def _ai_decision_confidence(decision: dict[str, Any]) -> float:
    try:
        return float(decision.get("confidence") or 0)
    except (TypeError, ValueError):
        return 0.0


def _format_ai_captcha_decision_message(decision: dict[str, Any], candidate_buttons: list[str]) -> str:
    reason = str(decision.get("reason") or "").strip()
    selected_text = str(decision.get("selected_text") or "").strip()
    confidence = _ai_decision_confidence(decision)
    candidates = {str(item or "").strip() for item in candidate_buttons if str(item or "").strip()}

    if decision.get("ok") and selected_text in candidates and confidence < AI_CAPTCHA_AUTO_CLICK_MIN_CONFIDENCE:
        return (
            "AI 已识别图片验证码候选按钮"
            f"“{_safe_ai_decision_text(selected_text, 80)}”，但置信度 {_format_confidence(confidence)} "
            f"低于自动点击阈值 {_format_confidence(AI_CAPTCHA_AUTO_CLICK_MIN_CONFIDENCE)}，已转人工确认"
        )
    if reason == "vision_requires_custom_ai_provider":
        return "AI 图片验证码识别未执行：当前 AI 服务未提供可用的图片识别能力，请稍后重试或切换到支持图片输入的自定义 AI"
    if reason == "builtin_ai_quota_blocked":
        detail = _safe_ai_decision_text(decision.get("message") or "内置 AI 服务额度不可用")
        return f"AI 图片验证码识别未执行：{detail}"
    if reason == "ai_vision_request_failed":
        detail = _safe_ai_decision_text(decision.get("message") or "接口请求失败")
        return f"AI 图片验证码识别请求失败：{detail}"
    if reason == "ai_api_key_missing":
        return "AI 图片验证码识别未执行：自定义 AI API Key 未配置，请先在设置中填写可用 Key"
    if reason == "missing_image_or_candidates":
        return "AI 图片验证码识别未执行：验证码图片或候选按钮缺失"
    if reason == "selected_button_not_in_candidates":
        selected = _safe_ai_decision_text(selected_text, 80) or "空"
        return f"AI 返回的答案“{selected}”不在候选按钮中，已转人工确认"
    if selected_text and selected_text not in candidates:
        selected = _safe_ai_decision_text(selected_text, 80)
        return f"AI 返回的答案“{selected}”不在候选按钮中，已转人工确认"
    if not decision.get("ok"):
        detail = _safe_ai_decision_text(reason or "未知原因")
        return f"AI 图片验证码识别请求失败或未能自动完成：{detail}"
    return "AI 图片验证码识别结果不足以安全自动点击，已转人工确认"


def _sanitize_ai_captcha_decision(decision: dict[str, Any], candidate_buttons: list[str], display_message: str) -> dict[str, Any]:
    selected_text = str(decision.get("selected_text") or "").strip()
    confidence = _ai_decision_confidence(decision)
    candidate_set = {str(item or "").strip() for item in candidate_buttons if str(item or "").strip()}
    reason = str(decision.get("reason") or "").strip()
    fallback_code = reason or "captcha_ai_manual_fallback"
    if decision.get("ok") and confidence < AI_CAPTCHA_AUTO_CLICK_MIN_CONFIDENCE:
        fallback_code = "confidence_below_threshold"
    elif selected_text and selected_text not in candidate_set:
        fallback_code = "selected_button_not_in_candidates"
    return {
        "ok": bool(decision.get("ok")),
        "selected_text": _safe_ai_decision_text(selected_text, 120),
        "confidence": confidence,
        "reason": _safe_ai_decision_text(reason),
        "message": _safe_ai_decision_text(decision.get("message")),
        "auto_click_allowed": False,
        "manual_fallback_reason": fallback_code,
        "display_message": display_message,
    }


async def _log_verification_event(request: GroupVerificationRequest, level: str, event_type: str, message: str, details: dict[str, Any] | None = None) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await _append_event_log(db, level=level, event_type=event_type, message=message, details={"task_id": request.task_id, "account_id": request.account_id, "group_link": request.group_link, **(details or {})})
        await db.commit()


async def handle_group_verification(request: GroupVerificationRequest) -> GroupVerificationOutcome:
    request = _policy_from_request(request)
    if request.mode == "off":
        return GroupVerificationOutcome("disabled", True, False, False, reason="群验证处理未启用")
    await _log_verification_event(request, "info", "group_verification_check_started", f"开始检测群验证：{request.group_link}", {"source": request.source, "mode": request.mode})
    account_identity = await _resolve_account_identity(request.client)
    messages = await _collect_verification_messages(request)
    matches: list[VerificationMatch] = []
    for message in messages:
        match = await _match_message(message, getattr(request.entity, "id", request.group_link), request.client, request.entity, account_identity)
        if match:
            matches.append(match)
    matches.sort(key=_match_sort_key, reverse=True)
    if not matches:
        await _log_verification_event(request, "info", "group_verification_not_detected", f"未检测到群验证：{request.group_link}", {"message_count": len(messages), "account_identity": _account_identity_to_debug(account_identity)})
        return GroupVerificationOutcome("no_verification", True, False, False, reason="未检测到验证")
    match = matches[0]
    metadata = dict(match.metadata or {})
    metadata["debug_snapshot"] = build_verification_debug_snapshot(request, match, messages, matches, account_identity)
    match.metadata = metadata
    await _log_verification_event(request, "info", "group_verification_detected", f"检测到群验证：{match.verification_type} - {request.group_link}", {"verification_type": match.verification_type, "handler_name": match.handler_name, "question": match.text[:500], "buttons": match.buttons, "channel_links": match.channel_links, "sender": match.metadata or {}})
    try:
        return await _handle_auto(request, match)
    except Exception as exc:
        safe_error = _safe_ai_decision_text(str(exc) or type(exc).__name__, 500)
        fallback_reason = STALE_CALLBACK_USER_MESSAGE if is_stale_callback_error(exc) else f"自动处理失败：{safe_error}"
        await _log_verification_event(request, "warning", "group_verification_auto_failed", f"自动处理群验证失败：{safe_error}", {"verification_type": match.verification_type, "error": safe_error})
        if request.manual_fallback:
            return await _create_manual_conversation(request, match, fallback_reason)
        return GroupVerificationOutcome("failed", False, False, False, match.verification_type, match.handler_name, fallback_reason, message_id=match.message_id, chat_id=str(match.chat_id))


def _safe_int(value: Any) -> int:
    try:
        return int(value or 0)
    except Exception:
        return 0


def _load_verification_data(conversation: dict[str, Any]) -> dict[str, Any]:
    try:
        data = json.loads(str(conversation.get("verification_data") or "{}"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _collect_nested_values(*containers: Any, keys: tuple[str, ...]) -> list[str]:
    values: list[str] = []
    for container in containers:
        if not isinstance(container, dict):
            continue
        for key in keys:
            value = str(container.get(key) or "").strip()
            if value and value not in values:
                values.append(value)
    return values


def _unique_pending_attempt(rows: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not rows:
        return None
    attempt_ids = {int(row.get("id") or 0) for row in rows}
    return rows[0] if len(attempt_ids) == 1 else None


def _tg_chat_id_candidates(value: str) -> list[str]:
    text = str(value or "").strip()
    if not text:
        return []
    candidates = [text]
    if text.startswith("-100") and len(text) > 4:
        candidates.append(text[4:])
    elif text.startswith("-") and len(text) > 1:
        candidates.append(text[1:])
    elif text.isdigit():
        candidates.append(f"-100{text}")
    return [item for index, item in enumerate(candidates) if item and item not in candidates[:index]]


async def _find_pending_bulk_join_attempt(db: aiosqlite.Connection, conversation: dict[str, Any], verification_data: dict[str, Any]) -> dict[str, Any] | None:
    task_id = _safe_int(conversation.get("task_id") or verification_data.get("task_id"))
    account_id = _safe_int(conversation.get("account_id") or verification_data.get("account_id"))
    if task_id <= 0 or account_id <= 0:
        return None
    context = verification_data.get("context") if isinstance(verification_data.get("context"), dict) else {}
    select_sql = """
        SELECT a.*, t.group_link, t.display_link, t.tg_resource_id, t.tg_chat_id, t.group_name, t.success_count, t.target_count
        FROM bulk_join_group_attempts a
        JOIN bulk_join_group_targets t ON t.id = a.target_id
    """
    pending_sql = """
        a.task_id = ? AND a.account_id = ?
        AND a.status = 'skipped' AND a.error_code = 'PENDING_VERIFICATION'
    """
    target_id = _safe_int(context.get("target_id") or verification_data.get("target_id"))
    if target_id > 0:
        cursor = await db.execute(
            f"""
            {select_sql}
            WHERE {pending_sql} AND a.target_id = ?
            ORDER BY a.updated_at DESC, a.id DESC
            LIMIT 1
            """,
            (task_id, account_id, target_id),
        )
        row = await cursor.fetchone()
        await cursor.close()
        if row:
            return dict(row)

    tg_chat_ids = _collect_nested_values(
        verification_data,
        context,
        conversation,
        keys=("tg_chat_id", "target_tg_chat_id", "chat_id", "group_chat_id"),
    )
    tg_chat_ids = [candidate for value in tg_chat_ids for candidate in _tg_chat_id_candidates(value)]
    tg_chat_ids = [value for index, value in enumerate(tg_chat_ids) if value and value not in tg_chat_ids[:index]]
    if tg_chat_ids:
        placeholders = ",".join("?" for _ in tg_chat_ids)
        cursor = await db.execute(
            f"""
            {select_sql}
            WHERE {pending_sql} AND COALESCE(t.tg_chat_id, '') IN ({placeholders})
            ORDER BY a.updated_at DESC, a.id DESC
            LIMIT 2
            """,
            (task_id, account_id, *tg_chat_ids),
        )
        rows = [dict(row) for row in await cursor.fetchall()]
        await cursor.close()
        match = _unique_pending_attempt(rows)
        if match:
            return match

    resource_ids = sorted({value for value in (_safe_int(item) for item in _collect_nested_values(verification_data, context, conversation, keys=("tg_resource_id", "target_resource_id", "resource_id"))) if value > 0})
    if resource_ids:
        placeholders = ",".join("?" for _ in resource_ids)
        cursor = await db.execute(
            f"""
            {select_sql}
            WHERE {pending_sql} AND COALESCE(t.tg_resource_id, 0) IN ({placeholders})
            ORDER BY a.updated_at DESC, a.id DESC
            LIMIT 2
            """,
            (task_id, account_id, *resource_ids),
        )
        rows = [dict(row) for row in await cursor.fetchall()]
        await cursor.close()
        match = _unique_pending_attempt(rows)
        if match:
            return match

    raw_links = _collect_nested_values(
        verification_data,
        context,
        conversation,
        keys=("group_link", "source_group_link", "display_link", "target_group_link"),
    )
    normalized_links = {_normalize_group_link(link) for link in raw_links if _normalize_group_link(link)}
    if not normalized_links:
        return None
    cursor = await db.execute(
        f"""
        {select_sql}
        WHERE {pending_sql}
        ORDER BY a.updated_at DESC, a.id DESC
        """,
        (task_id, account_id),
    )
    rows = [dict(row) for row in await cursor.fetchall()]
    await cursor.close()
    link_matches = [
        row
        for row in rows
        if _normalize_group_link(str(row.get("group_link") or "")) in normalized_links
        or _normalize_group_link(str(row.get("display_link") or "")) in normalized_links
    ]
    return _unique_pending_attempt(link_matches)


async def _complete_bulk_join_pending_verification(db: aiosqlite.Connection, conversation: dict[str, Any], verification_data: dict[str, Any], action_text: str) -> dict[str, Any]:
    if str(verification_data.get("source") or "") != "bulk_join_groups":
        return {"updated": False, "reason": "not_bulk_join_groups"}
    attempt = await _find_pending_bulk_join_attempt(db, conversation, verification_data)
    if not attempt:
        return {"updated": False, "reason": "pending_attempt_not_found"}

    task_id = int(attempt["task_id"])
    target_id = int(attempt["target_id"])
    account_id = int(attempt["account_id"])
    group_link = str(attempt.get("display_link") or attempt.get("group_link") or conversation.get("group_link") or "")

    cursor = await db.execute(
        """
        UPDATE bulk_join_group_attempts
        SET status = 'success', error_code = '', error_message = ?, floodwait_until = '', completed_at = CURRENT_TIMESTAMP, updated_at = CURRENT_TIMESTAMP
        WHERE id = ? AND task_id = ? AND target_id = ? AND account_id = ?
          AND status = 'skipped' AND error_code = 'PENDING_VERIFICATION'
        """,
        (action_text[:500], int(attempt["id"]), task_id, target_id, account_id),
    )
    changed = int(cursor.rowcount or 0)
    await cursor.close()
    if changed <= 0:
        return {"updated": False, "reason": "already_completed"}

    cursor = await db.execute("SELECT success_count, target_count FROM bulk_join_group_targets WHERE id = ?", (target_id,))
    target_row = await cursor.fetchone()
    await cursor.close()
    current_success = int(target_row["success_count"] or 0) if target_row else 0
    target_count = max(1, int(target_row["target_count"] or 1)) if target_row else 1
    restricted = await memberships.restricted_for_target(db, target_id, account_id)
    target_success_delta = int(current_success < target_count and not restricted)
    next_success = current_success + target_success_delta
    target_status = "success" if next_success >= target_count else "partial"

    await db.execute(
        """
        UPDATE bulk_join_group_targets
        SET success_count = success_count + ?,
            skipped_count = CASE WHEN skipped_count > 0 THEN skipped_count - 1 ELSE 0 END,
            status = ?, error_code = '', error_message = '', updated_at = CURRENT_TIMESTAMP
        WHERE id = ?
        """,
        (target_success_delta, target_status, target_id),
    )
    await db.execute(
        """
        UPDATE bulk_join_group_account_states
        SET success_count = success_count + 1,
            skipped_count = CASE WHEN skipped_count > 0 THEN skipped_count - 1 ELSE 0 END,
            error_message = '', updated_at = CURRENT_TIMESTAMP
        WHERE task_id = ? AND account_id = ?
        """,
        (task_id, account_id),
    )
    if group_link:
        await db.execute("INSERT INTO action_counters(account_id, kind, target_key) VALUES (?, 'join', ?)", (account_id, group_link))

    tg_chat_id = str(attempt.get("tg_chat_id") or "").strip()
    resource_id = int(attempt.get("tg_resource_id") or 0)
    if tg_chat_id:
        await db.execute(
            """
            INSERT INTO account_joined_groups(account_id, tg_resource_id, tg_chat_id, title, link, member_count, status, synced_at)
            VALUES (?, ?, ?, ?, ?, 0, 'active', CURRENT_TIMESTAMP)
            ON CONFLICT(account_id, tg_chat_id) DO UPDATE SET
                tg_resource_id = excluded.tg_resource_id,
                title = excluded.title,
                link = excluded.link,
                status = 'active',
                synced_at = CURRENT_TIMESTAMP
            """,
            (account_id, resource_id if resource_id > 0 else None, tg_chat_id, str(attempt.get("group_name") or ""), group_link),
        )
    return {"updated": True, "task_id": task_id, "target_id": target_id, "account_id": account_id, "group_link": group_link, "target_success_incremented": bool(target_success_delta)}


async def finalize_manual_verification(conversation_id: int, *, action_text: str = "人工处理完成") -> dict[str, Any]:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT * FROM conversations WHERE id = ?", (conversation_id,))
        row = await cursor.fetchone()
        await cursor.close()
        if not row:
            return {"ok": False, "message": "验证会话不存在"}
        conversation = dict(row)
        if conversation.get("status") != "pending_verification":
            return {"ok": False, "message": "会话不是待验证状态"}
        verification_data = _load_verification_data(conversation)
        bulk_join_update = await _complete_bulk_join_pending_verification(db, conversation, verification_data, action_text)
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
        await _append_event_log(db, level="info", event_type="group_verification_manual_completed", message=action_text, details={"conversation_id": conversation_id, "task_id": conversation["task_id"], "account_id": conversation["account_id"], "group_link": conversation["group_link"], "bulk_join_update": bulk_join_update})
        await db.commit()
    return {"ok": True, "message": action_text, "bulk_join_update": bulk_join_update}


def _verification_snapshot_summary(verification_data: dict[str, Any]) -> dict[str, Any]:
    return {
        "message_id": str(verification_data.get("message_id") or ""),
        "chat_id": str(verification_data.get("chat_id") or ""),
        "question": str(verification_data.get("question") or ""),
        "buttons": verification_data.get("buttons") if isinstance(verification_data.get("buttons"), list) else [],
        "channel_links": verification_data.get("channel_links") if isinstance(verification_data.get("channel_links"), list) else [],
        "media": verification_data.get("media") if isinstance(verification_data.get("media"), list) else [],
    }


def _verification_snapshot_changed(verification_data: dict[str, Any], match: VerificationMatch, verification_media: list[dict[str, Any]]) -> bool:
    previous = _verification_snapshot_summary(verification_data)
    current = {
        "message_id": str(match.message_id or ""),
        "chat_id": str(match.chat_id or ""),
        "question": str(match.text or ""),
        "buttons": match.buttons,
        "channel_links": match.channel_links,
        "media": verification_media,
    }
    return previous != current


def _message_sort_timestamp(message: Any) -> float:
    message_date = getattr(message, "date", None)
    if not isinstance(message_date, datetime):
        return 0.0
    if message_date.tzinfo is None:
        message_date = message_date.replace(tzinfo=timezone.utc)
    try:
        return message_date.timestamp()
    except Exception:
        return 0.0


def _refresh_match_sort_key(match: VerificationMatch, verification_media: list[dict[str, Any]], previous_snapshot: dict[str, Any]) -> tuple[int, int, int, float, float]:
    ownership = (match.metadata or {}).get("ownership") or {}
    try:
        rank = int(ownership.get("rank", 1))
    except Exception:
        rank = 1
    changed = _verification_snapshot_changed(previous_snapshot, match, verification_media)
    previous_message_id = str(previous_snapshot.get("message_id") or "")
    is_new_message = str(match.message_id or "") != previous_message_id
    return (
        1 if changed else 0,
        1 if is_new_message else 0,
        rank,
        _message_sort_timestamp(match.message),
        float(match.confidence or 0),
    )


async def _select_refresh_match_and_media(client: Any, matches: list[VerificationMatch], verification_data: dict[str, Any]) -> tuple[VerificationMatch, list[dict[str, Any]]] | None:
    previous_snapshot = _verification_snapshot_summary(verification_data)
    best: tuple[tuple[int, int, int, float, float], VerificationMatch, list[dict[str, Any]]] | None = None
    for match in matches:
        verification_media = await _build_verification_media_payload_for_message(client, match.message)
        sort_key = _refresh_match_sort_key(match, verification_media, previous_snapshot)
        if best is None or sort_key > best[0]:
            best = (sort_key, match, verification_media)
    if best is None or best[0][0] <= 0:
        return None
    return best[1], best[2]


async def refresh_manual_verification_snapshot(conversation_id: int, client: Any) -> dict[str, Any]:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT * FROM conversations WHERE id = ?", (conversation_id,))
        row = await cursor.fetchone()
        await cursor.close()
        if not row:
            return {"ok": False, "refreshed": False, "message": STALE_CALLBACK_USER_MESSAGE, "reason": "conversation_not_found"}
        conversation = dict(row)
        if conversation.get("status") != "pending_verification":
            return {"ok": False, "refreshed": False, "message": STALE_CALLBACK_USER_MESSAGE, "reason": "conversation_not_pending"}
        verification_data = _load_verification_data(conversation)

    group_link = str(verification_data.get("group_link") or conversation.get("group_link") or conversation.get("source_group_link") or "").strip()
    if not group_link:
        return {"ok": False, "refreshed": False, "message": STALE_CALLBACK_USER_MESSAGE, "reason": "group_link_missing"}

    peer_hint = verification_data.get("chat_id") or group_link
    entity = await resolve_verification_peer(client, peer_hint, group_link)
    context = verification_data.get("context") if isinstance(verification_data.get("context"), dict) else {}
    request = GroupVerificationRequest(
        task_id=_safe_int(conversation.get("task_id") or verification_data.get("task_id")),
        account_id=_safe_int(conversation.get("account_id") or verification_data.get("account_id")),
        group_link=group_link,
        entity=entity,
        client=client,
        source=str(verification_data.get("source") or "manual_verification_refresh"),
        context=context,
    )
    request = _policy_from_request(request)
    request.after_join_wait_seconds = 0
    request.observe_timeout_seconds = 1

    account_identity = await _resolve_account_identity(client)
    messages = await _collect_verification_messages_for_refresh(request)
    matches: list[VerificationMatch] = []
    for message in messages:
        match = await _match_message(message, getattr(entity, "id", group_link), client, entity, account_identity)
        if match:
            matches.append(match)
    matches.sort(key=_match_sort_key, reverse=True)
    if not matches:
        return {"ok": False, "refreshed": False, "message": STALE_CALLBACK_USER_MESSAGE, "reason": "no_match"}

    refresh_candidate = await _select_refresh_match_and_media(client, matches, verification_data)
    if refresh_candidate is None:
        return {"ok": True, "refreshed": False, "message": STALE_CALLBACK_USER_MESSAGE, "reason": "snapshot_unchanged"}
    match, verification_media = refresh_candidate

    metadata = dict(match.metadata or {})
    metadata["debug_snapshot"] = build_verification_debug_snapshot(request, match, messages, matches, account_identity)
    match.metadata = metadata
    refresh_reason = STALE_CALLBACK_REFRESHED_USER_MESSAGE
    updated_verification_data = dict(verification_data)
    updated_verification_data.update(
        {
            "group_link": group_link,
            "verification_type": match.verification_type,
            "handler_name": match.handler_name,
            "question": match.text,
            "buttons": match.buttons,
            "message_id": match.message_id,
            "chat_id": str(match.chat_id),
            "channel_links": match.channel_links,
            "reason": refresh_reason,
            "debug_snapshot": metadata.get("debug_snapshot", {}),
            "media": verification_media,
        }
    )
    verification_text = _format_manual_message(match, refresh_reason)
    verification_buttons_json = json.dumps(match.buttons, ensure_ascii=False)
    verification_media_json = json.dumps(verification_media, ensure_ascii=False)

    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        await db.execute(
            "UPDATE conversations SET verification_data = ?, reason = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (json.dumps(updated_verification_data, ensure_ascii=False), refresh_reason, conversation_id),
        )
        cursor = await db.execute(
            """
            SELECT id FROM conversation_messages
            WHERE conversation_id = ? AND role = 'system'
              AND COALESCE(tg_message_id, '') NOT LIKE 'bot:%'
              AND (COALESCE(verification_buttons, '') <> '' OR COALESCE(verification_media, '') <> '')
            ORDER BY id DESC
            LIMIT 1
            """,
            (conversation_id,),
        )
        message_row = await cursor.fetchone()
        await cursor.close()
        if message_row:
            await db.execute(
                "UPDATE conversation_messages SET text = ?, verification_buttons = ?, verification_media = ? WHERE id = ?",
                (verification_text, verification_buttons_json, verification_media_json, int(message_row["id"])),
            )
        else:
            await db.execute(
                "INSERT INTO conversation_messages(conversation_id, role, text, verification_buttons, verification_media) VALUES (?, 'system', ?, ?, ?)",
                (conversation_id, verification_text, verification_buttons_json, verification_media_json),
            )
        await db.commit()

    return {
        "ok": True,
        "refreshed": True,
        "message": STALE_CALLBACK_REFRESHED_USER_MESSAGE,
        "reason": "snapshot_refreshed",
        "message_id": match.message_id,
        "chat_id": str(match.chat_id),
    }
