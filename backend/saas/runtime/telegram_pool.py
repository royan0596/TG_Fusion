from __future__ import annotations

import asyncio
import base64
import mimetypes
import secrets
import time
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from telethon import TelegramClient, events
from telethon.errors import (
    FloodWaitError,
    InviteRequestSentError,
    PhoneCodeExpiredError,
    PhoneCodeInvalidError,
    SessionPasswordNeededError,
    UserAlreadyParticipantError,
    UserDeactivatedBanError,
    UserNotParticipantError,
)
from telethon.sessions import SQLiteSession, StringSession
from telethon.tl.functions.channels import GetFullChannelRequest, GetParticipantRequest, JoinChannelRequest
from telethon.tl.functions.contacts import AddContactRequest, ImportContactsRequest
from telethon.tl.functions.messages import CheckChatInviteRequest, GetBotCallbackAnswerRequest, ImportChatInviteRequest
from telethon.tl.types import (
    Channel,
    ChannelParticipantAdmin,
    ChannelParticipantBanned,
    ChannelParticipantCreator,
    ChannelParticipantLeft,
    Chat,
    ChatInviteAlready,
    InputPhoneContact,
    KeyboardButton,
    KeyboardButtonCallback,
    KeyboardButtonUrl,
    KeyboardButtonUrlAuth,
    PeerChannel,
    User,
)

from app.db import OFFICIAL_API_ENVIRONMENTS, TELEGRAM_TEST_API_HASH, TELEGRAM_TEST_API_ID
from saas.config import UPLOAD_ROOT
import saas.database as saas_db
from saas.database import set_tenant_context
from saas.models import (
    Account,
    AccountJoinedGroup,
    Conversation,
    ConversationMessage,
    EventLog,
    Task,
    TaskRunRecord,
    TenantSetting,
    TgResource,
    UploadedFile,
    utcnow,
)
from saas.realtime import realtime_hub
from saas.runtime.ai_engine import generate_tenant_reply
from saas.runtime.tg_links import canonicalize_tg_group_link, normalize_tg_group_key
from saas.runtime.proxy_engine import (
    SAAS_RUNTIME_ROOT,
    ensure_account_has_bound_proxy,
    is_network_error_text,
    pick_healthy_proxy_candidates,
    resolve_telethon_proxy,
    simplify_tg_error,
)
from saas.security import decrypt_secret_bytes, encrypt_secret_bytes


MAX_INLINE_MEDIA_BYTES = 768 * 1024


def _parse_tg_url_button(url: str) -> dict[str, str]:
    """Classify Telegram URL / `tg://` deep-link buttons into `bot_start`, `join_channel_url`, or plain `url`."""
    raw = str(url or "").strip()
    if not raw:
        return {"kind": "url", "url": ""}
    try:
        parsed = urlparse(raw)
        scheme = (parsed.scheme or "").lower()
        host = (parsed.netloc or "").lower()
        qs = parse_qs(parsed.query or "")

        # 1. Handle native `tg://` deep links (`tg://resolve?domain=...&start=...`, `tg://join?invite=...`)
        if scheme == "tg":
            if host == "resolve":
                domain = (qs.get("domain") or [""])[0].strip().lstrip("@")
                start_param = (qs.get("start") or qs.get("startgroup") or [""])[0].strip()
                if domain and (start_param or domain.lower().endswith("bot")):
                    return {
                        "kind": "bot_start",
                        "url": raw,
                        "bot_username": domain,
                        "bot_start_param": start_param,
                    }
                if domain:
                    return {"kind": "join_channel_url", "url": raw, "channel_ref": f"@{domain}"}
            elif host == "join":
                inv = (qs.get("invite") or [""])[0].strip().lstrip("+")
                if inv:
                    return {"kind": "join_channel_url", "url": raw, "channel_ref": f"https://t.me/+{inv}"}
            return {"kind": "url", "url": raw}

        # 2. Handle `https://t.me/...` and `https://telegram.me/...`
        if host in {"t.me", "telegram.me", "www.t.me", "www.telegram.me"}:
            path = (parsed.path or "").strip("/")
            start_param = (qs.get("start") or qs.get("startgroup") or [""])[0].strip()
            if path and "/" not in path and not path.startswith("+") and (start_param or path.lower().endswith("bot")):
                return {
                    "kind": "bot_start",
                    "url": raw,
                    "bot_username": path.lstrip("@"),
                    "bot_start_param": start_param,
                }
            if path and (path.startswith("+") or path.startswith("joinchat/") or ("/" not in path and not path.lower().endswith("bot"))):
                return {"kind": "join_channel_url", "url": raw, "channel_ref": raw}
    except Exception:
        pass
    return {"kind": "url", "url": raw}


def extract_tg_message_buttons(message: Any) -> list[list[dict[str, Any]]]:
    """Extract Telegram inline or reply keyboard rows into JSON-serializable button descriptors."""
    markup = getattr(message, "reply_markup", None)
    rows = getattr(markup, "rows", None) or []
    out: list[list[dict[str, Any]]] = []
    for r_idx, row in enumerate(rows):
        btn_row: list[dict[str, Any]] = []
        for c_idx, btn in enumerate(getattr(row, "buttons", None) or []):
            label = str(getattr(btn, "text", "") or "").strip()
            if not label:
                continue
            if isinstance(btn, KeyboardButtonCallback):
                raw_data = getattr(btn, "data", b"") or b""
                btn_row.append(
                    {
                        "id": f"cb_{r_idx}_{c_idx}",
                        "text": label,
                        "kind": "callback",
                        "data_b64": base64.b64encode(raw_data).decode("ascii"),
                    }
                )
            elif isinstance(btn, (KeyboardButtonUrl, KeyboardButtonUrlAuth)):
                info = _parse_tg_url_button(str(getattr(btn, "url", "") or ""))
                btn_row.append({"id": f"url_{r_idx}_{c_idx}", "text": label, **info})
            elif isinstance(btn, KeyboardButton):
                btn_row.append({"id": f"kb_{r_idx}_{c_idx}", "text": label, "kind": "reply_text"})
            else:
                url_attr = str(getattr(btn, "url", "") or "").strip()
                if url_attr:
                    info = _parse_tg_url_button(url_attr)
                    btn_row.append({"id": f"u_{r_idx}_{c_idx}", "text": label, **info})
        if btn_row:
            out.append(btn_row)
    return out


async def extract_tg_message_media(client: TelegramClient, message: Any) -> list[dict[str, Any]]:
    """Extract bounded image preview data URLs or structured media badges from a Telegram message."""
    media = getattr(message, "media", None)
    if media is None:
        return []
    out: list[dict[str, Any]] = []
    try:
        is_photo = getattr(message, "photo", None) is not None
        doc = getattr(message, "document", None)
        mime = str(getattr(doc, "mime_type", "") or "") if doc is not None else ("image/jpeg" if is_photo else "")
        size = int(getattr(doc, "size", 0) or 0) if doc is not None else 0
        filename = ""
        if doc is not None:
            for attr in getattr(doc, "attributes", None) or []:
                fn = getattr(attr, "file_name", None)
                if fn:
                    filename = str(fn)
                    break

        is_image_doc = bool(doc is not None and mime.lower().startswith("image/") and "webp" not in mime.lower() and (size == 0 or size <= MAX_INLINE_MEDIA_BYTES))
        is_sticker = bool(getattr(message, "sticker", None) is not None or "webp" in mime.lower())
        if is_photo or is_image_doc or (is_sticker and (size == 0 or size <= 256 * 1024)):
            raw_bytes = await asyncio.wait_for(client.download_media(message, file=bytes), timeout=10)
            if isinstance(raw_bytes, (bytes, bytearray)) and 0 < len(raw_bytes) <= MAX_INLINE_MEDIA_BYTES:
                eff_mime = mime or "image/jpeg"
                b64 = base64.b64encode(bytes(raw_bytes)).decode("ascii")
                out.append(
                    {
                        "kind": "sticker" if is_sticker else "image",
                        "mime_type": eff_mime,
                        "filename": filename or ("sticker.webp" if is_sticker else "photo.jpg"),
                        "size_bytes": len(raw_bytes),
                        "data_url": f"data:{eff_mime};base64,{b64}",
                    }
                )
                return out

        if getattr(message, "voice", None) is not None:
            out.append({"kind": "voice", "mime_type": mime or "audio/ogg", "filename": filename or "语音消息", "size_bytes": size})
        elif getattr(message, "video", None) is not None:
            out.append({"kind": "video", "mime_type": mime or "video/mp4", "filename": filename or "视频消息", "size_bytes": size})
        elif getattr(message, "audio", None) is not None:
            out.append({"kind": "audio", "mime_type": mime or "audio/mpeg", "filename": filename or "音频文件", "size_bytes": size})
        elif doc is not None:
            out.append({"kind": "document", "mime_type": mime or "application/octet-stream", "filename": filename or "文件附件", "size_bytes": size})
    except Exception:
        pass
    return out


async def build_rich_tg_message_meta(
    client: TelegramClient,
    message: Any,
    *,
    source_peer: str = "",
    sender_name: str = "",
    is_bot: bool = False,
) -> dict[str, Any]:
    """Build complete `ConversationMessage.meta` dict for rendering text, images, media & inline buttons."""
    buttons = extract_tg_message_buttons(message)
    media = await extract_tg_message_media(client, message)
    return {
        "tg_message_id": int(getattr(message, "id", 0) or 0),
        "source_peer": source_peer,
        "sender_name": sender_name,
        "is_bot": is_bot,
        "media": media,
        "buttons": buttons,
    }


class TelegramSaasPool:
    """Multi-tenant Telethon connection pool with real OTP/2FA login and live PM listener."""

    def __init__(self) -> None:
        self._clients: dict[tuple[str, str], TelegramClient] = {}
        self._locks: dict[tuple[str, str], asyncio.Lock] = {}
        self._login_sessions: dict[tuple[str, str], dict[str, Any]] = {}
        self._fixed_reply_throttle: dict[tuple[str, str, str], float] = {}

    def _lock_for(self, tenant_id: str, account_id: str) -> asyncio.Lock:
        key = (tenant_id, account_id)
        if key not in self._locks:
            self._locks[key] = asyncio.Lock()
        return self._locks[key]

    def get_live_client(self, tenant_id: str, account_id: str) -> TelegramClient | None:
        client = self._clients.get((tenant_id, account_id))
        if client and client.is_connected():
            return client
        return None

    def get_any_tenant_client(self, tenant_id: str) -> tuple[str, TelegramClient] | None:
        for (tid, aid), client in self._clients.items():
            if tid == tenant_id and client and client.is_connected():
                return aid, client
        return None

    def _build_client(self, session: Any, api_id: int, api_hash: str, proxy: tuple | None) -> TelegramClient:
        env = OFFICIAL_API_ENVIRONMENTS.get(api_id, OFFICIAL_API_ENVIRONMENTS[TELEGRAM_TEST_API_ID])
        return TelegramClient(
            session,
            api_id,
            api_hash,
            proxy=proxy,
            device_model=env.get("device_model", "Desktop"),
            system_version=env.get("system_version", "Windows 10"),
            app_version=env.get("app_version", "6.7.8 x64"),
            lang_code=env.get("lang_code", "en"),
            system_lang_code=env.get("system_lang_code", "en"),
            connection_retries=2,
            request_retries=2,
            timeout=15,
        )

    # =========================================================================
    # 1. REAL TELEGRAM PHONE OTP + 2FA LOGIN FLOW
    # =========================================================================
    async def start_phone_login(
        self,
        db: AsyncSession,
        tenant_id: str,
        *,
        phone: str,
        display_name: str,
        group_name: str,
        proxy_id: str | None,
        proxy_node_key: str = "",
        api_id: int | None = None,
        api_hash: str | None = None,
    ) -> dict[str, Any]:
        aid = int(api_id or TELEGRAM_TEST_API_ID)
        ahash = (api_hash or "").strip() or TELEGRAM_TEST_API_HASH
        proxy = await resolve_telethon_proxy(db, tenant_id, proxy_id, proxy_node_key)
        client = self._build_client(StringSession(), aid, ahash, proxy)

        try:
            await asyncio.wait_for(client.connect(), timeout=18)
            sent = await asyncio.wait_for(client.send_code_request(phone.strip()), timeout=18)
        except Exception as exc:
            await client.disconnect()
            raise RuntimeError(f"连接 Telegram 发送验证码失败：{exc}") from exc

        login_id = secrets.token_hex(12)
        self._login_sessions[(tenant_id, login_id)] = {
            "client": client,
            "phone": phone.strip(),
            "phone_code_hash": sent.phone_code_hash,
            "display_name": display_name.strip(),
            "group_name": group_name.strip() or "默认分组",
            "proxy_id": proxy_id or None,
            "proxy_node_key": proxy_node_key.strip(),
            "api_id": aid,
            "api_hash": ahash,
            "created_at": time.time(),
        }
        return {"login_id": login_id, "phone": phone.strip(), "needs_code": True, "message": "验证码已发送至 Telegram 客户端/短信"}

    async def submit_login_code(self, db: AsyncSession, tenant_id: str, login_id: str, code: str) -> dict[str, Any]:
        entry = self._login_sessions.get((tenant_id, login_id))
        if not entry:
            raise RuntimeError("登录会话已过期，请重新获取验证码")
        client: TelegramClient = entry["client"]
        try:
            await asyncio.wait_for(
                client.sign_in(phone=entry["phone"], code=code.strip(), phone_code_hash=entry["phone_code_hash"]),
                timeout=20,
            )
        except SessionPasswordNeededError:
            entry["needs_password"] = True
            return {"login_id": login_id, "needs_password": True, "message": "该账号开启了两步验证，请输入 2FA 密码"}
        except (PhoneCodeInvalidError, PhoneCodeExpiredError) as exc:
            raise RuntimeError(f"验证码无效或已过期：{exc}") from exc
        except Exception as exc:
            raise RuntimeError(f"验证码登录失败：{exc}") from exc

        return await self._finalize_login(db, tenant_id, login_id)

    async def submit_login_password(self, db: AsyncSession, tenant_id: str, login_id: str, password: str) -> dict[str, Any]:
        entry = self._login_sessions.get((tenant_id, login_id))
        if not entry:
            raise RuntimeError("登录会话已过期，请重新登录")
        client: TelegramClient = entry["client"]
        try:
            await asyncio.wait_for(client.sign_in(password=password), timeout=20)
        except Exception as exc:
            raise RuntimeError(f"两步验证密码错误或失败：{exc}") from exc
        return await self._finalize_login(db, tenant_id, login_id)

    async def _finalize_login(self, db: AsyncSession, tenant_id: str, login_id: str) -> dict[str, Any]:
        entry = self._login_sessions.pop((tenant_id, login_id))
        client: TelegramClient = entry["client"]
        me = await client.get_me()
        joined_groups = await self._count_joined_groups(client)
        session_str = client.session.save()
        cipher = encrypt_secret_bytes(session_str.encode("utf-8"))

        full_name = f"{getattr(me, 'first_name', '') or ''} {getattr(me, 'last_name', '') or ''}".strip()
        username = getattr(me, "username", "") or ""
        acc = Account(
            tenant_id=tenant_id,
            proxy_id=entry["proxy_id"],
            proxy_node_key=entry.get("proxy_node_key", ""),
            phone=entry["phone"],
            display_name=entry["display_name"] or full_name or entry["phone"],
            handle=f"@{username}" if username else f"@tg_{getattr(me, 'id', 'user')}",
            group_name=entry["group_name"],
            status="online",
            joined_group_count=joined_groups,
            api_id=entry["api_id"],
            api_hash=entry["api_hash"],
            session_format="string",
            session_cipher=cipher,
            session_source="phone_login",
        )
        db.add(acc)
        await db.flush()
        db.add(
            EventLog(
                tenant_id=tenant_id,
                level="info",
                event_type="TG_LOGIN_OK",
                message=f"Telegram 账号 {acc.display_name}（{acc.handle}）真实登录成功，已入群 {joined_groups} 个，会话已 AES-256 加密落库",
            )
        )
        await db.commit()

        self._clients[(tenant_id, acc.id)] = client
        self._attach_pm_listener(tenant_id, acc.id, acc.handle, client)
        sync_info = {"groups_synced": 0, "chats_synced": 0}
        try:
            sync_info = await self.sync_account_dialogs(db, tenant_id, acc, max_groups=40, max_chats=10)
        except Exception:
            pass
        await realtime_hub.broadcast(tenant_id, "account_updated", {"account_id": acc.id, "status": "online"})
        return {
            "completed": True,
            "sync": sync_info,
            "account": {
                "id": acc.id,
                "display_name": acc.display_name,
                "handle": acc.handle,
                "joined_group_count": acc.joined_group_count,
                "status": "online",
            },
        }

    # =========================================================================
    # 2. REAL CONNECT / VERIFY / DISCONNECT (SUPPORTS UPLOADED .SESSION FILES)
    # =========================================================================
    @staticmethod
    def _classify_account_error(exc: Exception) -> tuple[str, str, str]:
        """Classify a Telethon/network/proxy exception into (risk_code, risk_reason, status)."""
        if isinstance(exc, (asyncio.TimeoutError, TimeoutError)):
            return "TIMEOUT", "连接超时（节点延迟过高或网络波动）", "offline"
        raw = str(exc or "").strip()
        cls_name = type(exc).__name__
        combined = f"{cls_name} {raw}".strip()
        low = combined.lower()
        simp = simplify_tg_error(raw or cls_name)
        short = simp.get("short") or ""

        if isinstance(exc, UserDeactivatedBanError) or any(
            k in low for k in ("userdeactivated", "phone_number_banned", "已被封禁", "封禁")
        ):
            return "BANNED", "账号已被 Telegram 封禁", "restricted"
        if any(k in low for k in ("frozen_method_invalid", "frozen", "冻结")):
            return "FROZEN", "账号已被 Telegram 冻结", "restricted"
        if any(
            k in low
            for k in (
                "authkeyunregistered",
                "authkeyduplicated",
                "sessionrevoked",
                "sessionexpired",
                "unauthorized",
                "未授权",
                "授权已失效",
                "会话已失效",
                "已被踢出",
            )
        ):
            return "UNAUTHORIZED", "授权已失效，请重新登录", "offline"
        if any(k in low for k in ("peer_flood", "peerflood", "flood_wait", "floodwait", "a wait of", "频控")):
            return "FLOOD_WAIT", (short if short and short != "未知异常" else raw[:160]), "restricted"
        if any(k in low for k in ("timeout", "timed out", "超时")):
            return "TIMEOUT", "连接超时（节点延迟过高或网络波动）", "offline"
        if any(k in low for k in ("未绑定代理", "代理", "proxy", "socks", "sing-box", "节点不可用", "网关")):
            return "PROXY_ERROR", (short if short and short != "未知异常" else raw[:160] or "代理节点连接失败"), "offline"
        if any(
            k in low
            for k in (
                "connectionrefused",
                "connectionreset",
                "connectionaborted",
                "brokenpipe",
                "incompleteread",
                "eoferror",
                "network",
                "unreachable",
                "getaddrinfo",
                "ssl",
                "connection",
                "reset by peer",
                "断开",
                "网络",
            )
        ):
            return "NETWORK_ERROR", (short if short and short != "未知异常" else raw[:160] or "网络连接失败"), "offline"
        reason = short if short and short != "未知异常" else (raw[:160] or cls_name or "未知异常")
        return "CONNECT_FAILED", reason[:180], "offline"

    async def connect_account_real(
        self,
        db: AsyncSession,
        tenant_id: str,
        account: Account,
        *,
        fast_dispatch: bool = False,
    ) -> dict[str, Any]:
        async with self._lock_for(tenant_id, account.id):
            existing = self.get_live_client(tenant_id, account.id)
            if existing:
                account.status = "online"
                await db.commit()
                return {"ok": True, "status": "online", "message": "账号已在线"}

            if not account.session_cipher:
                raise RuntimeError("该账号尚未完成 Telegram 授权登录或上传有效 .session 文件")

            # Enforce mandatory proxy binding whenever own or system proxies/nodes exist
            try:
                await ensure_account_has_bound_proxy(db, tenant_id, account)
                raw_bytes = decrypt_secret_bytes(account.session_cipher)
                proxy = await resolve_telethon_proxy(db, tenant_id, account.proxy_id, account.proxy_node_key or "")
            except Exception as exc:
                rc, rr, st = self._classify_account_error(exc)
                account.status = st
                account.risk_code = rc
                account.risk_reason = rr
                await db.commit()
                raise RuntimeError(rr) from exc

            if account.session_format == "string":
                session_obj: Any = StringSession(raw_bytes.decode("utf-8"))
            elif account.session_format == "sqlite_file":
                sess_dir = SAAS_RUNTIME_ROOT / tenant_id / "sessions"
                sess_dir.mkdir(parents=True, exist_ok=True)
                sess_path = sess_dir / f"{account.id}.session"
                sess_path.write_bytes(raw_bytes)
                session_obj = SQLiteSession(str(sess_path))
            else:
                raise RuntimeError("当前 TData 压缩包需先转换或上传标准 Telethon .session / 手机号在线登录")

            client = self._build_client(session_obj, account.api_id, account.api_hash, proxy)
            try:
                await asyncio.wait_for(client.connect(), timeout=18)
                authorized = await asyncio.wait_for(client.is_user_authorized(), timeout=15)
                if not authorized:
                    await client.disconnect()
                    account.status = "offline"
                    account.risk_code = "UNAUTHORIZED"
                    account.risk_reason = "会话未授权或已失效，请重新登录"
                    await db.commit()
                    raise RuntimeError("Telegram 会话未授权或已被踢出，请重新登录")

                me = await asyncio.wait_for(client.get_me(), timeout=15)
                joined = account.joined_group_count if fast_dispatch else await self._count_joined_groups(client)
                # Upgrade sqlite_file to portable StringSession encrypted in PG
                if account.session_format == "sqlite_file":
                    try:
                        s_str = StringSession.save(client.session)
                        if s_str:
                            account.session_cipher = encrypt_secret_bytes(s_str.encode("utf-8"))
                            account.session_format = "string"
                    except Exception:
                        pass

                username = getattr(me, "username", "") or ""
                if username:
                    account.handle = f"@{username}"
                full_name = f"{getattr(me, 'first_name', '') or ''} {getattr(me, 'last_name', '') or ''}".strip()
                if full_name and not account.display_name:
                    account.display_name = full_name
                account.joined_group_count = joined
                account.status = "online"
                account.risk_code = ""
                account.risk_reason = ""
                db.add(
                    EventLog(
                        tenant_id=tenant_id,
                        level="info",
                        event_type="TG_ONLINE",
                        message=f"账号 {account.display_name}（{account.handle}）已真实连接上线 · 已加入 {joined} 个群/频道",
                    )
                )
                await db.commit()
            except UserDeactivatedBanError:
                await client.disconnect()
                account.status = "restricted"
                account.risk_code = "BANNED"
                account.risk_reason = "账号已被 Telegram 封禁"
                await db.commit()
                raise RuntimeError("账号已被 Telegram 封禁")
            except RuntimeError:
                raise
            except Exception as exc:
                await client.disconnect()
                rc, rr, st = self._classify_account_error(exc)
                account.status = st
                account.risk_code = rc
                account.risk_reason = rr
                await db.commit()
                raw_tail = str(exc).strip()[:100]
                detail = f"{rr}（{raw_tail}）" if raw_tail and raw_tail not in rr else rr
                raise RuntimeError(detail) from exc

            self._clients[(tenant_id, account.id)] = client
            self._attach_pm_listener(tenant_id, account.id, account.handle, client)
            sync_info = {"groups_synced": 0, "chats_synced": 0}
            if not fast_dispatch:
                try:
                    sync_info = await self.sync_account_dialogs(db, tenant_id, account, max_groups=40, max_chats=10)
                except Exception:
                    pass
            await realtime_hub.broadcast(tenant_id, "account_updated", {"account_id": account.id, "status": "online"})
            return {
                "ok": True,
                "status": "online",
                "joined_group_count": account.joined_group_count,
                "sync": sync_info,
            }

    async def rotate_account_proxy_and_reconnect(
        self,
        db: AsyncSession,
        tenant_id: str,
        account: Account,
        *,
        max_switches: int = 3,
        fast_dispatch: bool = True,
        excluded_pairs: set[tuple[str, str]] | None = None,
    ) -> dict[str, Any]:
        """
        Plan B auto-network failover:
        Drops broken client, tries up to `max_switches` alternate healthy nodes via the
        single-port hot-swap gateway, verifies real Telegram auth (`get_me()`), and rolls back
        to the original proxy binding if every alternate node fails.
        """
        orig_proxy_id = account.proxy_id
        orig_node_key = account.proxy_node_key or ""
        excluded = set(excluded_pairs or set())
        if orig_proxy_id:
            excluded.add((orig_proxy_id, orig_node_key))

        # Drop any dead/stale client first
        old_client = self._clients.pop((tenant_id, account.id), None)
        if old_client is not None:
            try:
                await old_client.disconnect()
            except Exception:
                pass

        candidates = await pick_healthy_proxy_candidates(
            db, tenant_id, orig_proxy_id, orig_node_key, excluded, limit=max(1, min(10, max_switches))
        )
        if not candidates:
            return {"ok": False, "switched": False, "attempts": 0, "error": "代理池暂无其他可用健康节点"}

        attempts = 0
        last_err = ""
        verified = False
        chosen_label = ""
        for cand in candidates:
            attempts += 1
            account.proxy_id = cand["proxy_id"]
            account.proxy_node_key = cand["proxy_node_key"]
            await db.commit()
            try:
                await self.connect_account_real(db, tenant_id, account, fast_dispatch=fast_dispatch)
                client = self.get_live_client(tenant_id, account.id)
                if client is not None:
                    verified = True
                    chosen_label = cand["label"]
                    db.add(
                        EventLog(
                            tenant_id=tenant_id,
                            level="info",
                            event_type="PROXY_AUTO_SWITCH",
                            message=f"账号 {account.handle or account.display_name} 自动换网成功 → {chosen_label}（第 {attempts} 次切换）",
                        )
                    )
                    await db.commit()
                    await realtime_hub.broadcast(
                        tenant_id,
                        "account_updated",
                        {"account_id": account.id, "status": "online", "proxy_switched": True},
                    )
                    return {
                        "ok": True,
                        "switched": True,
                        "attempts": attempts,
                        "new_label": chosen_label,
                        "proxy_id": cand["proxy_id"],
                        "proxy_node_key": cand["proxy_node_key"],
                    }
            except Exception as exc:
                raw_e = str(exc)
                last_err = simplify_tg_error(raw_e)["short"]
                if not is_network_error_text(raw_e):
                    # Non-network failure (e.g. account banned / session revoked): stop rotating proxies
                    break

        if not verified:
            # Roll back proxy binding so we never corrupt the user's original assignment
            account.proxy_id = orig_proxy_id
            account.proxy_node_key = orig_node_key
            await db.commit()
        return {
            "ok": False,
            "switched": False,
            "attempts": attempts,
            "error": last_err or "尝试切换节点后仍无法连通 Telegram",
        }

    async def disconnect_account_real(self, db: AsyncSession, tenant_id: str, account: Account) -> dict[str, Any]:
        async with self._lock_for(tenant_id, account.id):
            client = self._clients.pop((tenant_id, account.id), None)
            if client:
                try:
                    await client.disconnect()
                except Exception:
                    pass
            account.status = "offline"
            db.add(EventLog(tenant_id=tenant_id, level="info", event_type="TG_OFFLINE", message=f"账号 {account.handle} 已下线断开连接"))
            await db.commit()
            await realtime_hub.broadcast(tenant_id, "account_updated", {"account_id": account.id, "status": "offline"})
            return {"ok": True, "status": "offline"}

    async def _count_joined_groups(self, client: TelegramClient) -> int:
        try:
            dialogs = await asyncio.wait_for(client.get_dialogs(limit=200), timeout=15)
            return sum(1 for d in dialogs if d.is_group or d.is_channel)
        except Exception:
            return 0

    # =========================================================================
    # 3. REAL LIVE PM LISTENER + FIXED REPLY + AI AUTO-FOLLOWUP
    # =========================================================================
    def _attach_pm_listener(self, tenant_id: str, account_id: str, account_handle: str, client: TelegramClient) -> None:
        @client.on(events.NewMessage(incoming=True, func=lambda e: e.is_private))
        async def _on_incoming_pm(event):
            try:
                sender = await event.get_sender()
                if getattr(sender, "bot", False):
                    return
                peer_tg_id = str(getattr(sender, "id", "") or event.chat_id)
                peer_username = getattr(sender, "username", "") or ""
                peer_handle = f"@{peer_username}" if peer_username else f"id:{peer_tg_id}"
                peer_name = f"{getattr(sender, 'first_name', '') or ''} {getattr(sender, 'last_name', '') or ''}".strip() or peer_handle
                initials = (peer_name[:2] if peer_name else "TG").upper()
                text_body = (event.raw_text or "").strip() or "[媒体消息]"

                async with saas_db.SessionLocal() as db:
                    await set_tenant_context(db, tenant_id)
                    acc_row = await db.get(Account, account_id)
                    if acc_row is not None and not acc_row.message_notifications_enabled:
                        return
                    conv = await db.scalar(
                        select(Conversation).where(
                            Conversation.tenant_id == tenant_id,
                            Conversation.account_id == account_id,
                            Conversation.peer_tg_id == peer_tg_id,
                        )
                    )
                    if conv is None:
                        conv = Conversation(
                            tenant_id=tenant_id,
                            account_id=account_id,
                            account_handle=account_handle,
                            peer_tg_id=peer_tg_id,
                            peer_name=peer_name,
                            peer_handle=peer_handle,
                            initials=initials,
                            source_group="Telegram 实时私聊",
                            stage="新咨询",
                            mode="ai",
                            unread_count=1,
                            tags=["实时来信"],
                        )
                        db.add(conv)
                        await db.flush()
                    else:
                        conv.unread_count += 1
                        conv.updated_at = utcnow()

                    msg_meta = await build_rich_tg_message_meta(
                        client,
                        event.message,
                        source_peer=peer_tg_id,
                        sender_name=peer_name,
                        is_bot=bool(getattr(sender, "bot", False)),
                    )
                    db.add(
                        ConversationMessage(
                            tenant_id=tenant_id,
                            conversation_id=conv.id,
                            direction="in",
                            sender_type="peer",
                            content=text_body,
                            meta=msg_meta,
                        )
                    )
                    db.add(
                        EventLog(
                            tenant_id=tenant_id,
                            level="info",
                            event_type="TG_PM_IN",
                            message=f"{account_handle} 收到 {peer_name}（{peer_handle}）真实私聊",
                        )
                    )
                    await db.commit()
                    await realtime_hub.broadcast(tenant_id, "message_created", {"conversation_id": conv.id})

                    # Check unified fixed reply first
                    fixed = await db.get(TenantSetting, (tenant_id, "fixed_reply_all"))
                    fixed_val = fixed.value if fixed and isinstance(fixed.value, dict) else {}
                    if fixed_val.get("enabled") and str(fixed_val.get("text") or "").strip():
                        throttle_key = (tenant_id, account_id, peer_tg_id)
                        now = time.time()
                        if now - self._fixed_reply_throttle.get(throttle_key, 0.0) >= 300:
                            reply_text = str(fixed_val["text"]).strip()
                            await event.respond(reply_text)
                            self._fixed_reply_throttle[throttle_key] = now
                            db.add(
                                ConversationMessage(
                                    tenant_id=tenant_id,
                                    conversation_id=conv.id,
                                    direction="out",
                                    sender_type="fixed",
                                    content=reply_text,
                                )
                            )
                            await db.commit()
                            await realtime_hub.broadcast(tenant_id, "message_created", {"conversation_id": conv.id})
                        return

                    # Otherwise, if conversation is in AI mode and tenant configured AI key, auto-reply!
                    if conv.mode == "ai":
                        msgs = (
                            await db.scalars(
                                select(ConversationMessage)
                                .where(ConversationMessage.conversation_id == conv.id)
                                .order_by(ConversationMessage.created_at.asc())
                            )
                        ).all()
                        history = [
                            {"role": "assistant" if m.direction == "out" else "user", "content": m.content}
                            for m in msgs[-10:]
                        ]
                        try:
                            ai_text, _ = await generate_tenant_reply(db, tenant_id, history=history)
                            await event.respond(ai_text)
                            db.add(
                                ConversationMessage(
                                    tenant_id=tenant_id,
                                    conversation_id=conv.id,
                                    direction="out",
                                    sender_type="ai",
                                    content=ai_text,
                                )
                            )
                            await db.commit()
                            await realtime_hub.broadcast(tenant_id, "message_created", {"conversation_id": conv.id})
                        except Exception:
                            pass
            except Exception:
                pass

    # =========================================================================
    # 4. REAL OUTGOING DM & REAL GROUP REFRESH
    # =========================================================================
    async def _get_or_connect_account_client(
        self, db: AsyncSession, tenant_id: str, account_id: str | None
    ) -> TelegramClient | None:
        if account_id:
            client = self.get_live_client(tenant_id, account_id)
            if client is not None:
                return client
            acc = await db.scalar(select(Account).where(Account.id == account_id, Account.tenant_id == tenant_id))
            if acc is not None and acc.session_cipher is not None and acc.session_format in {"string", "sqlite_file"}:
                try:
                    await self.connect_account_real(db, tenant_id, acc, fast_dispatch=True)
                    return self.get_live_client(tenant_id, acc.id)
                except Exception:
                    pass
        pair = self.get_any_tenant_client(tenant_id)
        return pair[1] if pair else None

    async def _resolve_conv_target_peer(
        self, client: TelegramClient, conv: Conversation, *, prefer_bot: bool = False
    ) -> tuple[Any, str]:
        cmeta = conv.meta if isinstance(conv.meta, dict) else {}
        if cmeta.get("conv_kind") == "group_verification":
            bot_u = str(cmeta.get("active_bot_username") or "").strip().lstrip("@")
            if prefer_bot and bot_u:
                return await asyncio.wait_for(client.get_entity(f"@{bot_u}"), timeout=15), f"bot:{bot_u}"
            raw_cid = str(cmeta.get("tg_chat_id") or conv.peer_tg_id or "").strip()
            g_link = str(cmeta.get("group_link") or conv.peer_handle or "").strip()
            if raw_cid.lstrip("-").isdigit():
                cid_int = int(raw_cid)
                try:
                    ent = await asyncio.wait_for(
                        client.get_entity(cid_int if cid_int < 0 else PeerChannel(cid_int)),
                        timeout=15,
                    )
                    return ent, raw_cid
                except Exception:
                    pass
            if g_link:
                ent = await asyncio.wait_for(client.get_entity(g_link), timeout=15)
                return ent, g_link
        raw_t: Any = int(conv.peer_tg_id) if conv.peer_tg_id.lstrip("-").isdigit() else conv.peer_handle
        return raw_t, str(raw_t or "")

    async def send_real_dm(
        self,
        db: AsyncSession,
        tenant_id: str,
        conv: Conversation,
        content: str,
        attachment_file_id: str | None = None,
        *,
        reply_channel: str = "auto",
    ) -> dict[str, Any]:
        client = await self._get_or_connect_account_client(db, tenant_id, conv.account_id)
        if client is None:
            return {"delivered": False, "note": "当前账号离线且自动上线失败，消息已保存至云端会话记录"}

        cmeta = conv.meta if isinstance(conv.meta, dict) else {}
        use_bot = (
            cmeta.get("conv_kind") == "group_verification"
            and bool(cmeta.get("active_bot_username"))
            and reply_channel in {"auto", "bot"}
        )
        try:
            target, target_label = await self._resolve_conv_target_peer(client, conv, prefer_bot=use_bot)
        except Exception as exc:
            return {"delivered": False, "note": f"解析会话目标失败：{simplify_tg_error(str(exc))['short']}"}
        if not target:
            return {"delivered": False, "note": "缺少对方 Telegram 用户名或 ID"}

        file_path: str | None = None
        out_media: list[dict[str, Any]] = []
        if attachment_file_id:
            rec = await db.scalar(
                select(UploadedFile).where(UploadedFile.id == attachment_file_id, UploadedFile.tenant_id == tenant_id)
            )
            if rec and not rec.is_encrypted and not rec.storage_key.startswith(("pg://", "inline://")):
                cand = (UPLOAD_ROOT / rec.storage_key).resolve()
                if cand.is_file():
                    file_path = str(cand)
                    mime = rec.content_type or mimetypes.guess_type(rec.filename)[0] or "application/octet-stream"
                    if mime.startswith("image/") and cand.stat().st_size <= MAX_INLINE_MEDIA_BYTES:
                        b64 = base64.b64encode(cand.read_bytes()).decode("ascii")
                        out_media.append(
                            {
                                "kind": "image",
                                "mime_type": mime,
                                "filename": rec.filename,
                                "size_bytes": cand.stat().st_size,
                                "data_url": f"data:{mime};base64,{b64}",
                            }
                        )
                    else:
                        out_media.append(
                            {
                                "kind": "document",
                                "mime_type": mime,
                                "filename": rec.filename,
                                "size_bytes": cand.stat().st_size,
                            }
                        )

        try:
            if file_path:
                sent = await client.send_file(target, file=file_path, caption=content if not content.startswith("[云端附件]") else "")
            else:
                sent = await client.send_message(target, content)
            return {
                "delivered": True,
                "note": f"已真实发送至 Telegram（{target_label}）",
                "tg_message_id": int(getattr(sent, "id", 0) or 0),
                "source_peer": target_label,
                "media": out_media,
            }
        except FloodWaitError as exc:
            return {"delivered": False, "note": f"触发 Telegram 限速，需等待 {exc.seconds} 秒", "media": out_media}
        except Exception as exc:
            return {"delivered": False, "note": f"Telegram 发送失败：{simplify_tg_error(str(exc))['short']}", "media": out_media}

    async def _upsert_live_messages_into_conv(
        self,
        db: AsyncSession,
        tenant_id: str,
        conv: Conversation,
        client: TelegramClient,
        tg_messages: list[Any],
        *,
        source_peer: str,
    ) -> int:
        existing_rows = (
            await db.scalars(
                select(ConversationMessage).where(
                    ConversationMessage.conversation_id == conv.id,
                    ConversationMessage.tenant_id == tenant_id,
                )
            )
        ).all()
        by_tg_id: dict[tuple[str, int], ConversationMessage] = {}
        for row in existing_rows:
            rm = row.meta if isinstance(row.meta, dict) else {}
            mid = int(rm.get("tg_message_id") or 0)
            sp = str(rm.get("source_peer") or "")
            if mid > 0:
                by_tg_id[(sp, mid)] = row

        changed = 0
        for m in sorted(tg_messages, key=lambda x: int(getattr(x, "id", 0) or 0)):
            mid = int(getattr(m, "id", 0) or 0)
            if mid <= 0:
                continue
            sender = None
            try:
                sender = await m.get_sender()
            except Exception:
                pass
            is_out = bool(getattr(m, "out", False))
            is_bot = bool(getattr(sender, "bot", False))
            sname = (
                f"{getattr(sender, 'first_name', '') or ''} {getattr(sender, 'last_name', '') or ''}".strip()
                or (f"@{getattr(sender, 'username', '')}" if getattr(sender, "username", "") else "")
                or ("验证机器人" if is_bot else "群消息")
            )
            txt = (getattr(m, "raw_text", None) or "").strip()
            meta = await build_rich_tg_message_meta(client, m, source_peer=source_peer, sender_name=sname, is_bot=is_bot)
            if not txt:
                if meta["media"]:
                    txt = f"[{meta['media'][0].get('filename') or '媒体消息'}]"
                elif meta["buttons"]:
                    txt = "[互动按钮消息]"
                else:
                    continue

            hit = by_tg_id.get((source_peer, mid)) or by_tg_id.get(("", mid))
            if hit is not None:
                old_m = hit.meta if isinstance(hit.meta, dict) else {}
                if hit.content != txt or old_m.get("buttons") != meta["buttons"] or len(old_m.get("media") or []) != len(meta["media"]):
                    hit.content = txt
                    hit.meta = meta
                    changed += 1
            else:
                rec = ConversationMessage(
                    tenant_id=tenant_id,
                    conversation_id=conv.id,
                    direction="out" if is_out else "in",
                    sender_type="human" if is_out else ("bot" if is_bot else "peer"),
                    content=txt,
                    meta=meta,
                )
                db.add(rec)
                by_tg_id[(source_peer, mid)] = rec
                changed += 1
        return changed

    async def click_conversation_button(
        self,
        db: AsyncSession,
        tenant_id: str,
        conv: Conversation,
        *,
        message_id: str,
        button: dict[str, Any],
    ) -> dict[str, Any]:
        """Execute an explicit human-clicked Telegram inline/reply button inside 实时会话."""
        client = await self._get_or_connect_account_client(db, tenant_id, conv.account_id)
        if client is None:
            raise RuntimeError("当前账号离线且无法按需上线，请先检查账号与代理状态")

        msg_row = await db.scalar(
            select(ConversationMessage).where(
                ConversationMessage.id == message_id,
                ConversationMessage.conversation_id == conv.id,
                ConversationMessage.tenant_id == tenant_id,
            )
        )
        m_meta = (msg_row.meta if msg_row and isinstance(msg_row.meta, dict) else {})
        tg_msg_id = int(m_meta.get("tg_message_id") or 0)
        msg_source_peer = str(m_meta.get("source_peer") or "")
        b_kind = str(button.get("kind") or "callback")
        b_text = str(button.get("text") or "按钮").strip()
        # Re-classify any legacy stored `url` button that is actually a `tg://` or `t.me/?start=` deep link
        if b_kind == "url" and button.get("url"):
            reparsed = _parse_tg_url_button(str(button.get("url")))
            if reparsed.get("kind") in {"bot_start", "join_channel_url"}:
                button = {**button, **reparsed}
                b_kind = reparsed["kind"]

        cmeta = dict(conv.meta or {})
        toast_msg = ""

        if b_kind == "bot_start":
            bot_u = str(button.get("bot_username") or "").strip().lstrip("@")
            param = str(button.get("bot_start_param") or "").strip()
            if not bot_u:
                raise RuntimeError("该按钮缺少验证机器人用户名")
            bot_ent = await asyncio.wait_for(client.get_entity(f"@{bot_u}"), timeout=15)
            cmd = f"/start {param}".strip() if param else "/start"
            await client.send_message(bot_ent, cmd)
            cmeta["active_bot_username"] = bot_u
            conv.meta = cmeta
            db.add(
                ConversationMessage(
                    tenant_id=tenant_id,
                    conversation_id=conv.id,
                    direction="out",
                    sender_type="system",
                    content=f"已点击「{b_text}」并向 @{bot_u} 发送 {cmd}，正在获取机器人回复...",
                    meta={"source_peer": f"bot:{bot_u}"},
                )
            )
            await db.commit()
            await asyncio.sleep(2.5)
            replies = await asyncio.wait_for(client.get_messages(bot_ent, limit=6), timeout=15)
            added = await self._upsert_live_messages_into_conv(
                db, tenant_id, conv, client, list(replies or []), source_peer=f"bot:{bot_u}"
            )
            conv.updated_at = utcnow()
            await db.commit()
            await realtime_hub.broadcast(tenant_id, "message_created", {"conversation_id": conv.id})
            return {
                "ok": True,
                "message": f"已打开 @{bot_u} 验证会话" + (f"（收到 {added} 条机器人消息）" if added else "（暂未收到回复，可点击「刷新最新消息」）"),
            }

        if b_kind == "join_channel_url":
            ch_ref = str(button.get("channel_ref") or button.get("url") or "").strip()
            if not ch_ref:
                raise RuntimeError("按钮缺少频道链接")
            try:
                if "/+" in ch_ref or "joinchat/" in ch_ref:
                    inv = ch_ref.rstrip("/").split("/")[-1].lstrip("+")
                    await client(ImportChatInviteRequest(inv))
                else:
                    ch_ent = await asyncio.wait_for(client.get_entity(ch_ref), timeout=15)
                    await client(JoinChannelRequest(ch_ent))
                note_txt = f"✅ 已按你的操作加入前置频道：{ch_ref}"
            except UserAlreadyParticipantError:
                note_txt = f"ℹ️ 当前账号已在频道内：{ch_ref}"
            db.add(
                ConversationMessage(
                    tenant_id=tenant_id,
                    conversation_id=conv.id,
                    direction="out",
                    sender_type="system",
                    content=note_txt,
                )
            )
            conv.updated_at = utcnow()
            await db.commit()
            await realtime_hub.broadcast(tenant_id, "message_created", {"conversation_id": conv.id})
            return {"ok": True, "message": note_txt}

        if b_kind == "reply_text":
            res = await self.send_real_dm(db, tenant_id, conv, b_text)
            db.add(
                ConversationMessage(
                    tenant_id=tenant_id,
                    conversation_id=conv.id,
                    direction="out",
                    sender_type="human",
                    content=b_text,
                    meta={"tg_message_id": res.get("tg_message_id") or 0, "source_peer": res.get("source_peer") or ""},
                )
            )
            await db.commit()
            await asyncio.sleep(1.8)
            await self.refresh_conversation_live(db, tenant_id, conv)
            return {"ok": bool(res.get("delivered")), "message": res.get("note") or f"已发送「{b_text}」"}

        # Default: Telegram inline callback button (`KeyboardButtonCallback`)
        data_b64 = str(button.get("data_b64") or "").strip()
        if not data_b64 or tg_msg_id <= 0:
            raise RuntimeError("该按钮缺少回调数据或原始消息 ID，请先点击「刷新最新消息」")
        raw_cb = base64.b64decode(data_b64)
        is_bot_msg = msg_source_peer.startswith("bot:")
        if is_bot_msg:
            bot_u = msg_source_peer[4:]
            peer_ent = await asyncio.wait_for(client.get_entity(f"@{bot_u}"), timeout=15)
            sp_key = msg_source_peer
        else:
            peer_ent, sp_key = await self._resolve_conv_target_peer(client, conv, prefer_bot=False)

        try:
            ans = await asyncio.wait_for(
                client(GetBotCallbackAnswerRequest(peer=peer_ent, msg_id=tg_msg_id, data=raw_cb)),
                timeout=15,
            )
            toast_msg = str(getattr(ans, "message", "") or "").strip()
            ans_url = str(getattr(ans, "url", "") or "").strip()
            if ans_url and not toast_msg:
                toast_msg = f"机器人返回链接：{ans_url}"
        except Exception as exc:
            simp = simplify_tg_error(str(exc))
            raise RuntimeError(f"点击按钮失败：{simp['short']}（若按钮已过期请点「刷新最新消息」）") from exc

        db.add(
            ConversationMessage(
                tenant_id=tenant_id,
                conversation_id=conv.id,
                direction="out",
                sender_type="system",
                content=f"已点击按钮「{b_text}」" + (f" · 机器人提示：{toast_msg}" if toast_msg else ""),
                meta={"source_peer": sp_key},
            )
        )
        await db.commit()

        # Fetch updated message & any follow-up verification step from Telegram
        await asyncio.sleep(1.5)
        try:
            latest = await asyncio.wait_for(client.get_messages(peer_ent, limit=6), timeout=15)
            await self._upsert_live_messages_into_conv(db, tenant_id, conv, client, list(latest or []), source_peer=sp_key)
            conv.updated_at = utcnow()
            await db.commit()
        except Exception:
            pass
        await realtime_hub.broadcast(tenant_id, "message_created", {"conversation_id": conv.id})
        return {"ok": True, "message": toast_msg or f"已点击「{b_text}」并刷新最新消息"}

    async def refresh_conversation_live(
        self, db: AsyncSession, tenant_id: str, conv: Conversation
    ) -> dict[str, Any]:
        """Pull latest messages (with images & inline buttons) from the live Telegram chat/group/bot."""
        client = await self._get_or_connect_account_client(db, tenant_id, conv.account_id)
        if client is None:
            raise RuntimeError("当前账号离线且无法按需上线")
        cmeta = conv.meta if isinstance(conv.meta, dict) else {}
        total_changed = 0
        # 1. Refresh primary target (group or DM)
        peer_ent, sp_key = await self._resolve_conv_target_peer(client, conv, prefer_bot=False)
        msgs = await asyncio.wait_for(client.get_messages(peer_ent, limit=10), timeout=15)
        total_changed += await self._upsert_live_messages_into_conv(db, tenant_id, conv, client, list(msgs or []), source_peer=sp_key)
        # 2. If a bot verification sub-flow is active, refresh bot messages too
        bot_u = str(cmeta.get("active_bot_username") or "").strip().lstrip("@")
        if bot_u:
            try:
                bot_ent = await asyncio.wait_for(client.get_entity(f"@{bot_u}"), timeout=15)
                b_msgs = await asyncio.wait_for(client.get_messages(bot_ent, limit=6), timeout=15)
                total_changed += await self._upsert_live_messages_into_conv(
                    db, tenant_id, conv, client, list(b_msgs or []), source_peer=f"bot:{bot_u}"
                )
            except Exception:
                pass
        conv.updated_at = utcnow()
        await db.commit()
        await realtime_hub.broadcast(tenant_id, "message_created", {"conversation_id": conv.id})
        return {"ok": True, "updated": total_changed, "message": f"已刷新实时消息（同步 {total_changed} 条变更）"}

    async def check_verification_status(
        self, db: AsyncSession, tenant_id: str, conv: Conversation
    ) -> dict[str, Any]:
        """Re-check real Telegram group membership & send permission after human verification."""
        cmeta = dict(conv.meta or {})
        if cmeta.get("conv_kind") != "group_verification":
            raise RuntimeError("当前会话不是入群验证会话")
        client = await self._get_or_connect_account_client(db, tenant_id, conv.account_id)
        if client is None:
            raise RuntimeError("当前账号离线且无法按需上线")

        group_ent, _ = await self._resolve_conv_target_peer(client, conv, prefer_bot=False)
        perms = await asyncio.wait_for(client.get_permissions(group_ent, "me"), timeout=15)
        part = getattr(perms, "participant", None)
        is_banned = bool(getattr(perms, "is_banned", False))
        can_send = bool(getattr(perms, "send_messages", True))
        if part is None or is_banned:
            return {"ok": False, "verified": False, "message": "当前账号尚未正式入群或仍被移出/受限，请先完成验证后再复核"}
        if not can_send:
            return {"ok": False, "verified": False, "message": "当前账号仍在群内禁言中（未通过验证），请继续点击按钮或回复机器人后再复核"}

        # Verified! Update conversation, AccountJoinedGroup, TaskRunRecord, and Task.metrics
        cmeta["verification_status"] = "verified"
        cmeta["verified_at"] = utcnow().isoformat()
        conv.meta = cmeta
        conv.stage = "验证已通过"
        conv.unread_count = 0
        conv.tags = ["入群验证", "已通过"]
        conv.updated_at = utcnow()
        db.add(
            ConversationMessage(
                tenant_id=tenant_id,
                conversation_id=conv.id,
                direction="out",
                sender_type="system",
                content="✅ 复核通过：当前账号已正式入群并具备发言权限，已自动写入账号群资产并更新任务进度。",
            )
        )

        # Write AccountJoinedGroup asset
        group_link = str(cmeta.get("group_link") or conv.peer_handle or "")
        group_title = str(cmeta.get("group_title") or getattr(group_ent, "title", "") or conv.peer_name or group_link)
        tg_cid = str(getattr(group_ent, "id", "") or cmeta.get("tg_chat_id") or "")
        if conv.account_id and group_link:
            nk = group_link.lower().replace("https://t.me/", "").replace("http://t.me/", "").replace("t.me/", "").lstrip("@").strip("/")
            jgs = (
                await db.scalars(
                    select(AccountJoinedGroup).where(
                        AccountJoinedGroup.tenant_id == tenant_id,
                        AccountJoinedGroup.account_id == conv.account_id,
                    )
                )
            ).all()
            hit = next(
                (
                    j
                    for j in jgs
                    if j.link.lower().replace("https://t.me/", "").replace("http://t.me/", "").replace("t.me/", "").lstrip("@").strip("/") == nk
                ),
                None,
            )
            if hit is None:
                db.add(
                    AccountJoinedGroup(
                        tenant_id=tenant_id,
                        account_id=conv.account_id,
                        tg_chat_id=tg_cid,
                        title=group_title[:190],
                        link=group_link[:250],
                        member_count=int(getattr(group_ent, "participants_count", 0) or 0),
                        permission="可发言",
                    )
                )
                acc_row = await db.get(Account, conv.account_id)
                if acc_row is not None:
                    acc_row.joined_group_count = int(acc_row.joined_group_count or 0) + 1
            else:
                hit.permission = "可发言"

        # Flip linked TaskRunRecord from manual_verify -> success & update Task.metrics
        rec_id = str(cmeta.get("record_id") or "")
        task_id = str(cmeta.get("task_id") or "")
        if rec_id:
            rec = await db.get(TaskRunRecord, rec_id)
            if rec is not None and rec.status == "manual_verify":
                rec.status = "success"
                rec.keyword_or_action = "人工验证通过"
                rec.content = f"已通过人工入群验证并写入群资产（{conv.account_handle}）"
                rec.error_message = ""
                rm = dict(rec.meta or {})
                rm["followup"] = "人工验证已通过"
                rec.meta = rm
                rec.updated_at = utcnow()
        if task_id:
            t = await db.get(Task, task_id)
            if t is not None:
                tm = dict(t.metrics or {})
                tm["done"] = int(tm.get("done") or 0) + 1
                tm["confirmed"] = int(tm.get("confirmed") or 0) + 1
                tm["manual_verify"] = max(0, int(tm.get("manual_verify") or 0) - 1)
                t.metrics = tm
                t.updated_at = utcnow()

        await db.commit()
        await realtime_hub.broadcast(tenant_id, "message_created", {"conversation_id": conv.id, "verified": True})
        if task_id:
            await realtime_hub.broadcast(tenant_id, "task_updated", {"task_id": task_id})
        return {"ok": True, "verified": True, "message": "✅ 验证通过！已写入账号群资产并同步更新批量加群进度"}

    async def refresh_group_real(self, db: AsyncSession, tenant_id: str, group: TgResource) -> dict[str, Any]:
        pair = self.get_any_tenant_client(tenant_id)
        if not pair:
            raise RuntimeError("请先在「账号库」将至少 1 个 Telegram 账号真实上线后再刷新群信息")
        _, client = pair
        entity = await asyncio.wait_for(client.get_entity(group.link), timeout=15)
        title = getattr(entity, "title", None) or getattr(entity, "username", None) or group.title
        member_count = int(getattr(entity, "participants_count", 0) or 0)
        try:
            full = await asyncio.wait_for(client(GetFullChannelRequest(entity)), timeout=15)
            member_count = int(getattr(full.full_chat, "participants_count", member_count) or member_count)
        except Exception:
            pass
        banned = getattr(entity, "default_banned_rights", None)
        can_send = not bool(getattr(banned, "send_messages", False)) if banned else True
        is_broadcast = bool(getattr(entity, "broadcast", False))
        group.title = str(title)[:190]
        group.kind = "channel" if is_broadcast else "group"
        group.member_count = member_count
        group.permission = "可发言" if (can_send and not is_broadcast) else "禁言/仅浏览"
        await db.commit()
        return {
            "ok": True,
            "title": group.title,
            "kind": group.kind,
            "member_count": group.member_count,
            "permission": group.permission,
        }

    async def collect_channel_links_real(
        self,
        db: AsyncSession,
        tenant_id: str,
        group: TgResource,
        max_messages: int = 60,
    ) -> dict[str, Any]:
        """Scan recent messages of a channel/group and extract t.me / @username links into TgResource."""
        import re

        pair = self.get_any_tenant_client(tenant_id)
        if not pair:
            raise RuntimeError("请先在「账号库」将至少 1 个 Telegram 账号真实上线后再采集频道群链接")
        _, client = pair
        entity = await asyncio.wait_for(client.get_entity(group.link), timeout=15)
        msgs = await asyncio.wait_for(client.get_messages(entity, limit=max(5, min(max_messages, 200))), timeout=20)

        tme_re = re.compile(r"(?:https?://)?(?:t\.me|telegram\.me)/([A-Za-z0-9_+/\-]{4,64})", re.IGNORECASE)
        at_re = re.compile(r"(?<![A-Za-z0-9_])@([A-Za-z][A-Za-z0-9_]{4,31})")

        candidates: set[str] = set()
        for m in msgs or []:
            text_val = getattr(m, "raw_text", None) or getattr(m, "message", None) or ""
            for match in tme_re.findall(text_val):
                slug = match.strip().rstrip(".,);:!?")
                if not slug or slug.lower().startswith(("c/", "s/", "addstickers/", "proxy", "socks", "setlanguage")):
                    continue
                if slug.lower().endswith("bot"):
                    continue
                candidates.add(f"https://t.me/{slug}")
            for uname in at_re.findall(text_val):
                if uname.lower().endswith("bot"):
                    continue
                candidates.add(f"https://t.me/{uname}")

        if not candidates:
            return {"ok": True, "found": 0, "created": 0}

        existing = (
            await db.scalars(select(TgResource.link).where(TgResource.tenant_id == tenant_id))
        ).all()
        existing_keys = {normalize_tg_group_key(x) for x in existing if normalize_tg_group_key(x)}
        created = 0
        for raw_link in sorted(candidates):
            canon = canonicalize_tg_group_link(raw_link)
            key = normalize_tg_group_key(canon)
            if not key or key in existing_keys:
                continue
            existing_keys.add(key)
            slug = canon.rsplit("/", 1)[-1]
            db.add(
                TgResource(
                    tenant_id=tenant_id,
                    title=slug[:190],
                    link=canon[:250],
                    kind="group",
                    member_count=0,
                    permission="待核验",
                    list_type="频道采集",
                    tags=["From Channels"],
                )
            )
            created += 1
        if created:
            await db.commit()
        return {"ok": True, "found": len(candidates), "created": created}

    async def _ensure_live_client(self, db: AsyncSession, tenant_id: str, account: Account) -> TelegramClient:
        cli = self.get_live_client(tenant_id, account.id)
        if cli is not None:
            return cli
        if not account.session_cipher:
            raise RuntimeError(f"账号 {account.handle or account.phone} 暂无加密会话文件，无法执行操作")
        await self.connect_account_real(db, tenant_id, account, fast_dispatch=True)
        cli = self.get_live_client(tenant_id, account.id)
        if cli is None:
            raise RuntimeError(f"账号 {account.handle or account.phone} 连接上线失败")
        return cli

    async def add_contact_real(
        self,
        db: AsyncSession,
        tenant_id: str,
        account: Account,
        target: str,
        first_name: str = "",
        last_name: str = "",
    ) -> dict[str, Any]:
        """Add a Telegram user (@username / t.me/username / phone) as a contact for this execution account."""
        import re

        raw = str(target or "").strip()
        if not raw:
            raise RuntimeError("请填写要添加的联系人 @用户名 或手机号")

        client = await self._ensure_live_client(db, tenant_id, account)
        acc_label = account.handle or account.phone

        # Detect phone number input (+123456789 or 7-15 digits)
        digits_only = re.sub(r"[\s\-()]", "", raw)
        is_phone = bool(re.fullmatch(r"\+?\d{7,15}", digits_only)) and not raw.startswith("@") and "t.me/" not in raw.lower()

        user_ent: Any = None
        if is_phone:
            phone_val = digits_only if digits_only.startswith("+") else f"+{digits_only}"
            fn = (first_name or phone_val).strip()[:64]
            ln = (last_name or "").strip()[:64]
            res = await asyncio.wait_for(
                client(
                    ImportContactsRequest(
                        [InputPhoneContact(client_id=0, phone=phone_val, first_name=fn, last_name=ln)]
                    )
                ),
                timeout=18,
            )
            users = getattr(res, "users", None) or []
            if not users:
                raise RuntimeError(f"未在 Telegram 上找到手机号 {phone_val} 对应的用户，或对方隐藏了手机号查找")
            user_ent = users[0]
        else:
            nk = normalize_tg_group_key(raw)
            lookup = nk[2:] if nk.startswith("u:") else raw.lstrip("@").strip()
            try:
                ent = await asyncio.wait_for(client.get_entity(lookup), timeout=18)
            except Exception as exc:
                raise RuntimeError(f"无法找到目标「{raw}」：{exc}")
            if not isinstance(ent, User):
                raise RuntimeError(f"「{raw}」是群组或频道，请使用「+ 加群/频道」操作")
            if getattr(ent, "is_self", False):
                raise RuntimeError("不能将本号自身添加为联系人")
            fn = (first_name or getattr(ent, "first_name", "") or getattr(ent, "username", "") or lookup).strip()[:64]
            ln = (last_name or getattr(ent, "last_name", "") or "").strip()[:64]
            phone_val = str(getattr(ent, "phone", "") or "")
            await asyncio.wait_for(
                client(
                    AddContactRequest(
                        id=ent,
                        first_name=fn,
                        last_name=ln,
                        phone=phone_val,
                        add_phone_privacy_exception=False,
                    )
                ),
                timeout=18,
            )
            try:
                user_ent = await asyncio.wait_for(client.get_entity(ent.id), timeout=12)
            except Exception:
                user_ent = ent

        uname = str(getattr(user_ent, "username", "") or "")
        disp = f"{getattr(user_ent, 'first_name', '') or ''} {getattr(user_ent, 'last_name', '') or ''}".strip() or (f"@{uname}" if uname else raw)
        is_contact = bool(getattr(user_ent, "contact", True))
        is_mutual = bool(getattr(user_ent, "mutual_contact", False))
        target_disp = f"@{uname}" if uname else disp
        if is_mutual:
            msg = f"已添加 {target_disp} 为联系人，双方已互为联系人"
        else:
            msg = f"已添加 {target_disp} 为联系人（注意：对方尚未添加 {acc_label}，请让对方也加本号以达成互为联系人）"
        return {
            "ok": True,
            "user_id": str(getattr(user_ent, "id", "") or ""),
            "username": uname,
            "display_name": disp,
            "is_contact": is_contact,
            "is_mutual_contact": is_mutual,
            "message": msg,
        }

    async def join_group_or_channel_real(
        self,
        db: AsyncSession,
        tenant_id: str,
        account: Account,
        target: str,
    ) -> dict[str, Any]:
        """Join a Telegram group or subscribe to a Telegram channel for this execution account."""
        raw = str(target or "").strip()
        if not raw:
            raise RuntimeError("请填写要加入的群链接、@用户名 或频道链接")

        client = await self._ensure_live_client(db, tenant_id, account)
        nk = normalize_tg_group_key(raw)
        already_joined = False
        pending_approval = False
        ent: Any = None

        if nk.startswith("invite:"):
            inv_hash = nk[7:]
            try:
                upd = await asyncio.wait_for(client(ImportChatInviteRequest(inv_hash)), timeout=20)
                chats = getattr(upd, "chats", None) or []
                ent = chats[0] if chats else None
            except UserAlreadyParticipantError:
                already_joined = True
                try:
                    chk = await asyncio.wait_for(client(CheckChatInviteRequest(inv_hash)), timeout=15)
                    if isinstance(chk, ChatInviteAlready):
                        ent = chk.chat
                except Exception:
                    ent = None
            except InviteRequestSentError:
                pending_approval = True
            except Exception as exc:
                raise RuntimeError(f"加入邀请链接失败：{exc}")
        else:
            lookup = nk[2:] if nk.startswith("u:") else raw.lstrip("@").strip()
            try:
                ent = await asyncio.wait_for(client.get_entity(lookup), timeout=18)
            except Exception as exc:
                raise RuntimeError(f"无法解析群/频道「{raw}」：{exc}")
            if isinstance(ent, User):
                raise RuntimeError(f"「{raw}」是个人用户，请使用「+ 联系人」操作")
            try:
                await asyncio.wait_for(client(JoinChannelRequest(ent)), timeout=20)
            except UserAlreadyParticipantError:
                already_joined = True
            except InviteRequestSentError:
                pending_approval = True
            except Exception as exc:
                raise RuntimeError(f"加入群/订阅频道失败：{exc}")

        if pending_approval:
            return {
                "ok": True,
                "kind": "group",
                "title": raw,
                "link": canonicalize_tg_group_link(raw) or raw,
                "already_joined": False,
                "pending_approval": True,
                "is_admin": False,
                "message": f"已向「{raw}」提交入群申请，等待群管理员审核通过",
            }

        uname = str(getattr(ent, "username", "") or "") if ent is not None else ""
        title = str(getattr(ent, "title", "") or uname or raw)[:190]
        canon_link = canonicalize_tg_group_link(f"https://t.me/{uname}" if uname else raw) or raw
        is_channel = bool(isinstance(ent, Channel) and getattr(ent, "broadcast", False) and not getattr(ent, "megagroup", False))
        members = int(getattr(ent, "participants_count", 0) or 0) if ent is not None else 0
        is_admin = bool(getattr(ent, "creator", False) or getattr(ent, "admin_rights", None)) if ent is not None else False

        if isinstance(ent, Channel) and not is_admin:
            try:
                part_res = await asyncio.wait_for(client(GetParticipantRequest(ent, "me")), timeout=12)
                p = getattr(part_res, "participant", None)
                if isinstance(p, (ChannelParticipantCreator, ChannelParticipantAdmin)):
                    is_admin = True
            except Exception:
                pass

        # Persist to AccountJoinedGroup cleanly (deduped by canonical key)
        tg_cid = str(getattr(ent, "id", "") or "") if ent is not None else ""
        banned = getattr(ent, "default_banned_rights", None) if ent is not None else None
        can_send = (not is_channel) and (not bool(getattr(banned, "send_messages", False)) if banned else True)
        perm_label = "可发言" if (can_send or is_admin) else "禁言/仅浏览"
        key_canon = normalize_tg_group_key(canon_link)
        existing_rows = (
            await db.scalars(
                select(AccountJoinedGroup).where(
                    AccountJoinedGroup.tenant_id == tenant_id,
                    AccountJoinedGroup.account_id == account.id,
                )
            )
        ).all()
        hit = next((x for x in existing_rows if normalize_tg_group_key(x.link) == key_canon), None)
        if hit is None:
            db.add(
                AccountJoinedGroup(
                    tenant_id=tenant_id,
                    account_id=account.id,
                    tg_chat_id=tg_cid,
                    title=title,
                    link=canon_link[:250],
                    member_count=members,
                    permission=perm_label,
                )
            )
            account.joined_group_count = int(account.joined_group_count or 0) + 1
        else:
            hit.link = canon_link[:250]
            hit.title = title
            if members > 0:
                hit.member_count = members
            hit.permission = perm_label
            hit.synced_at = utcnow()
        await db.commit()

        if is_channel:
            if is_admin:
                msg = f"已订阅频道「{title}」，且当前已是频道管理员"
            else:
                msg = f"{'已订阅过' if already_joined else '已订阅'}频道「{title}」（提示：转发到频道还需要将该号设为频道管理员）"
        else:
            msg = f"{'已在' if already_joined else '已加入'}群组「{title}」"
        return {
            "ok": True,
            "kind": "channel" if is_channel else "group",
            "title": title,
            "link": canon_link,
            "already_joined": already_joined,
            "pending_approval": False,
            "is_admin": is_admin,
            "message": msg,
        }

    async def check_forward_targets_preflight(
        self,
        db: AsyncSession,
        tenant_id: str,
        accounts: list[Account],
        forward_targets: list[str],
    ) -> dict[str, Any]:
        """Verify forward prerequisites for monitor tasks:
        - User target: both parties must be mutual contacts (互为联系人)
        - Group/Supergroup target: execution account must be an active group member
        - Broadcast channel target: execution account must be a channel admin/creator with post permission
        """
        clean_targets = [str(t).strip() for t in (forward_targets or []) if str(t).strip()]
        if not clean_targets:
            err = {
                "account_id": "",
                "account_handle": "-",
                "target": "-",
                "target_type": "config",
                "fix_hint": "set_target",
                "ok": False,
                "reason": "未配置转发目标，请先在「基础与规则」中填写至少一个转发目标（@用户名 / 群链接 / 频道）",
            }
            return {"ok": False, "checks": [err], "errors": [err], "summary": err["reason"]}

        if not accounts:
            err = {
                "account_id": "",
                "account_handle": "-",
                "target": clean_targets[0],
                "target_type": "account",
                "fix_hint": "pick_account",
                "ok": False,
                "reason": "未找到可用的执行账号，请先在「执行账号」中选择带有效会话的账号",
            }
            return {"ok": False, "checks": [err], "errors": [err], "summary": err["reason"]}

        # Pre-warm proxy routes for offline accounts in a single reload
        offline_ids = [a.id for a in accounts if self.get_live_client(tenant_id, a.id) is None and a.session_cipher]
        if offline_ids:
            try:
                from saas.runtime.proxy_engine import prewarm_accounts_proxy_routes

                await prewarm_accounts_proxy_routes(db, tenant_id, offline_ids)
            except Exception:
                pass

        checks: list[dict[str, Any]] = []
        errors: list[dict[str, Any]] = []

        for acc in accounts:
            acc_label = acc.handle or acc.phone
            try:
                cli = await self._ensure_live_client(db, tenant_id, acc)
            except Exception as exc:
                item = {
                    "account_id": acc.id,
                    "account_handle": acc_label,
                    "target": ", ".join(clean_targets[:2]),
                    "target_type": "account",
                    "fix_hint": "online",
                    "ok": False,
                    "reason": f"执行账号 {acc_label} 上线失败：{str(exc)[:120]}",
                }
                checks.append(item)
                errors.append(item)
                continue

            for raw_t in clean_targets:
                nk = normalize_tg_group_key(raw_t)
                ent: Any = None
                try:
                    if nk.startswith("invite:"):
                        inv_hash = nk[7:]
                        chk = await asyncio.wait_for(cli(CheckChatInviteRequest(inv_hash)), timeout=15)
                        if isinstance(chk, ChatInviteAlready):
                            ent = chk.chat
                        else:
                            t_title = str(getattr(chk, "title", "") or raw_t)
                            is_ch = bool(getattr(chk, "broadcast", False) and not getattr(chk, "megagroup", False))
                            item = {
                                "account_id": acc.id,
                                "account_handle": acc_label,
                                "target": raw_t,
                                "target_title": t_title,
                                "target_type": "channel" if is_ch else "group",
                                "fix_hint": "join_and_admin" if is_ch else "join_group",
                                "ok": False,
                                "reason": (
                                    f"账号 {acc_label} 尚未订阅频道「{t_title}」且不是频道管理员，请先订阅并设为管理员"
                                    if is_ch
                                    else f"账号 {acc_label} 尚未加入目标群「{t_title}」，请先加入该群"
                                ),
                            }
                            checks.append(item)
                            errors.append(item)
                            continue
                    else:
                        lookup = nk[2:] if nk.startswith("u:") else raw_t.lstrip("@").strip()
                        ent = await asyncio.wait_for(cli.get_entity(lookup), timeout=15)
                except Exception as exc:
                    item = {
                        "account_id": acc.id,
                        "account_handle": acc_label,
                        "target": raw_t,
                        "target_type": "unknown",
                        "fix_hint": "check_target",
                        "ok": False,
                        "reason": f"账号 {acc_label} 无法访问转发目标「{raw_t}」：{str(exc)[:100]}",
                    }
                    checks.append(item)
                    errors.append(item)
                    continue

                # Case A: Telegram User
                if isinstance(ent, User):
                    u_disp = f"@{ent.username}" if getattr(ent, "username", None) else (getattr(ent, "first_name", "") or raw_t)
                    if getattr(ent, "is_self", False):
                        checks.append(
                            {
                                "account_id": acc.id,
                                "account_handle": acc_label,
                                "target": raw_t,
                                "target_title": u_disp,
                                "target_type": "user",
                                "fix_hint": "",
                                "ok": True,
                                "reason": f"本号收藏夹（{u_disp}）",
                            }
                        )
                        continue
                    if getattr(ent, "bot", False):
                        checks.append(
                            {
                                "account_id": acc.id,
                                "account_handle": acc_label,
                                "target": raw_t,
                                "target_title": u_disp,
                                "target_type": "bot",
                                "fix_hint": "",
                                "ok": True,
                                "reason": f"机器人目标（{u_disp}）",
                            }
                        )
                        continue
                    # Refresh user object to get up-to-date mutual_contact flag
                    try:
                        ent = await asyncio.wait_for(cli.get_entity(ent.id), timeout=10)
                    except Exception:
                        pass
                    is_mutual = bool(getattr(ent, "mutual_contact", False))
                    is_contact = bool(getattr(ent, "contact", False))
                    if is_mutual:
                        checks.append(
                            {
                                "account_id": acc.id,
                                "account_handle": acc_label,
                                "target": raw_t,
                                "target_title": u_disp,
                                "target_type": "user",
                                "fix_hint": "",
                                "ok": True,
                                "reason": f"账号 {acc_label} 与 {u_disp} 已互为联系人",
                            }
                        )
                    elif is_contact:
                        item = {
                            "account_id": acc.id,
                            "account_handle": acc_label,
                            "target": raw_t,
                            "target_title": u_disp,
                            "target_type": "user",
                            "fix_hint": "mutual_wait",
                            "ok": False,
                            "reason": f"账号 {acc_label} 已添加 {u_disp}，但对方尚未添加本号（未互为联系人），请让对方也将 {acc_label} 加为联系人",
                        }
                        checks.append(item)
                        errors.append(item)
                    else:
                        item = {
                            "account_id": acc.id,
                            "account_handle": acc_label,
                            "target": raw_t,
                            "target_title": u_disp,
                            "target_type": "user",
                            "fix_hint": "add_contact",
                            "ok": False,
                            "reason": f"账号 {acc_label} 与目标账号 {u_disp} 尚未互为联系人（请先添加对方为联系人，并让对方也添加 {acc_label}）",
                        }
                        checks.append(item)
                        errors.append(item)
                    continue

                # Case B: Broadcast Channel -> MUST be admin/creator with post permission
                if isinstance(ent, Channel) and bool(getattr(ent, "broadcast", False)) and not bool(getattr(ent, "megagroup", False)):
                    ch_title = str(getattr(ent, "title", "") or raw_t)
                    is_ok_admin = False
                    fail_reason = ""
                    fix_hint = "need_admin"
                    try:
                        part_res = await asyncio.wait_for(cli(GetParticipantRequest(ent, "me")), timeout=12)
                        p = getattr(part_res, "participant", None)
                        if isinstance(p, ChannelParticipantCreator):
                            is_ok_admin = True
                        elif isinstance(p, ChannelParticipantAdmin):
                            ar = getattr(p, "admin_rights", None)
                            if ar is None or getattr(ar, "post_messages", True):
                                is_ok_admin = True
                            else:
                                fail_reason = f"账号 {acc_label} 是频道「{ch_title}」管理员，但缺少「发布消息」权限"
                        else:
                            fail_reason = f"账号 {acc_label} 已订阅频道「{ch_title}」，但还不是频道管理员（请先设为管理员）"
                    except UserNotParticipantError:
                        fix_hint = "join_and_admin"
                        fail_reason = f"账号 {acc_label} 尚未订阅频道「{ch_title}」且不是频道管理员（请先订阅并设为管理员）"
                    except Exception:
                        if bool(getattr(ent, "creator", False)) or (
                            getattr(ent, "admin_rights", None) is not None
                            and getattr(ent.admin_rights, "post_messages", True)
                        ):
                            is_ok_admin = True
                        else:
                            fix_hint = "join_and_admin"
                            fail_reason = f"账号 {acc_label} 不是频道「{ch_title}」的管理员（请先订阅频道并设为管理员）"

                    item = {
                        "account_id": acc.id,
                        "account_handle": acc_label,
                        "target": raw_t,
                        "target_title": ch_title,
                        "target_type": "channel",
                        "fix_hint": "" if is_ok_admin else fix_hint,
                        "ok": is_ok_admin,
                        "reason": f"账号 {acc_label} 是频道「{ch_title}」管理员" if is_ok_admin else fail_reason,
                    }
                    checks.append(item)
                    if not is_ok_admin:
                        errors.append(item)
                    continue

                # Case C: Supergroup / Legacy Group -> MUST be an active member
                g_title = str(getattr(ent, "title", "") or raw_t)
                is_member = False
                fail_reason = ""
                fix_hint = "join_group"
                if isinstance(ent, Channel):
                    try:
                        part_res = await asyncio.wait_for(cli(GetParticipantRequest(ent, "me")), timeout=12)
                        p = getattr(part_res, "participant", None)
                        if isinstance(p, ChannelParticipantLeft):
                            fail_reason = f"账号 {acc_label} 尚未加入目标群「{g_title}」"
                        elif isinstance(p, ChannelParticipantBanned):
                            br = getattr(p, "banned_rights", None)
                            if br and (getattr(br, "view_messages", False) or getattr(br, "send_messages", False)):
                                fix_hint = "banned"
                                fail_reason = f"账号 {acc_label} 在目标群「{g_title}」被禁言或封禁，无法转发"
                            else:
                                is_member = True
                        else:
                            is_member = True
                    except UserNotParticipantError:
                        fail_reason = f"账号 {acc_label} 尚未加入目标群「{g_title}」（请先加入该群）"
                    except Exception:
                        if not bool(getattr(ent, "left", False)):
                            is_member = True
                        else:
                            fail_reason = f"账号 {acc_label} 尚未加入目标群「{g_title}」"
                elif isinstance(ent, Chat):
                    if bool(getattr(ent, "left", False)) or bool(getattr(ent, "kicked", False)):
                        fail_reason = f"账号 {acc_label} 尚未加入目标群「{g_title}」"
                    else:
                        is_member = True
                else:
                    fail_reason = f"无法识别转发目标「{raw_t}」的类型"

                item = {
                    "account_id": acc.id,
                    "account_handle": acc_label,
                    "target": raw_t,
                    "target_title": g_title,
                    "target_type": "group",
                    "fix_hint": "" if is_member else fix_hint,
                    "ok": is_member,
                    "reason": f"账号 {acc_label} 已加入目标群「{g_title}」" if is_member else fail_reason,
                }
                checks.append(item)
                if not is_member:
                    errors.append(item)

        summary = (
            f"全部 {len(checks)} 项转发权限校验通过"
            if not errors
            else f"共 {len(errors)} 项转发前置条件未满足：" + "；".join(e["reason"] for e in errors[:2]) + (" 等" if len(errors) > 2 else "")
        )
        return {
            "ok": len(errors) == 0,
            "checks": checks,
            "errors": errors,
            "summary": summary,
        }

    async def sync_account_dialogs(
        self,
        db: AsyncSession,
        tenant_id: str,
        account: Account,
        max_groups: int = 120,
        max_chats: int = 15,
        allow_temp_connect: bool = True,
        sync_chats: bool = True,
    ) -> dict[str, Any]:
        """Pull REAL joined Telegram groups/channels (and optionally recent private chats) into PostgreSQL."""
        live = self.get_live_client(tenant_id, account.id)
        temp_client: TelegramClient | None = None
        client = live
        if client is None:
            if not allow_temp_connect:
                raise RuntimeError("该账号尚未实时在线，请先点击「连接上线」")
            temp_client = await self._open_temp_client_for_account(db, tenant_id, account)
            client = temp_client

        try:
            dialogs = await asyncio.wait_for(client.get_dialogs(limit=200), timeout=25)
        except Exception:
            if temp_client is not None:
                try:
                    await temp_client.disconnect()
                except Exception:
                    pass
            raise

        try:
            return await self._persist_synced_dialogs(
                db, tenant_id, account, client, dialogs, max_groups=max_groups, max_chats=max_chats if sync_chats else 0
            )
        finally:
            if temp_client is not None:
                try:
                    await temp_client.disconnect()
                except Exception:
                    pass

    async def _persist_synced_dialogs(
        self,
        db: AsyncSession,
        tenant_id: str,
        account: Account,
        client: TelegramClient,
        dialogs: list[Any],
        *,
        max_groups: int,
        max_chats: int,
    ) -> dict[str, Any]:
        existing_resources = (
            await db.scalars(select(TgResource).where(TgResource.tenant_id == tenant_id))
        ).all()
        res_by_key: dict[str, TgResource] = {}
        for r in existing_resources:
            rk = normalize_tg_group_key(r.link)
            if rk and rk not in res_by_key:
                res_by_key[rk] = r

        existing_acc_rows = (
            await db.scalars(
                select(AccountJoinedGroup).where(
                    AccountJoinedGroup.tenant_id == tenant_id,
                    AccountJoinedGroup.account_id == account.id,
                )
            )
        ).all()
        acc_by_key: dict[str, AccountJoinedGroup] = {}
        for aj in existing_acc_rows:
            ak = normalize_tg_group_key(aj.link) or aj.tg_chat_id
            if ak and ak not in acc_by_key:
                acc_by_key[ak] = aj
        groups_synced = 0
        joined_total = 0
        chats_synced = 0

        for d in dialogs:
            entity = d.entity
            if d.is_group or d.is_channel:
                joined_total += 1
                uname = getattr(entity, "username", "") or ""
                link = canonicalize_tg_group_link(f"https://t.me/{uname}" if uname else f"tg://chat/{d.id}")
                link_key = normalize_tg_group_key(link)
                title = (d.name or uname or link)[:190]
                members = int(getattr(entity, "participants_count", 0) or 0)
                is_broadcast = bool(getattr(entity, "broadcast", False)) and not bool(getattr(entity, "megagroup", False))
                banned = getattr(entity, "default_banned_rights", None)
                can_send = (not is_broadcast) and (not bool(getattr(banned, "send_messages", False)) if banned else True)
                perm_label = "可发言" if can_send else "禁言/仅浏览"
                res_kind = "channel" if is_broadcast else "group"

                acc_row = acc_by_key.get(link_key) or acc_by_key.get(str(d.id))
                if acc_row is None:
                    acc_row = AccountJoinedGroup(
                        tenant_id=tenant_id,
                        account_id=account.id,
                        tg_chat_id=str(d.id),
                        title=title,
                        link=link[:250],
                        member_count=members,
                        permission=perm_label,
                    )
                    db.add(acc_row)
                    if link_key:
                        acc_by_key[link_key] = acc_row
                else:
                    acc_row.tg_chat_id = str(d.id)
                    acc_row.title = title
                    acc_row.link = link[:250]
                    if members > 0:
                        acc_row.member_count = members
                    acc_row.permission = perm_label
                    acc_row.synced_at = utcnow()

                if groups_synced >= max_groups:
                    continue
                existing_res = res_by_key.get(link_key) if link_key else None
                if existing_res is None:
                    new_res = TgResource(
                        tenant_id=tenant_id,
                        title=title,
                        link=link[:250],
                        kind=res_kind,
                        member_count=members,
                        permission=perm_label,
                        list_type="账号已加群",
                        tags=[],
                    )
                    db.add(new_res)
                    if link_key:
                        res_by_key[link_key] = new_res
                    groups_synced += 1
                else:
                    # Update existing group in place instead of creating a duplicate row
                    existing_res.link = link[:255]
                    if title and not title.startswith(("http://", "https://", "@", "tg://")):
                        existing_res.title = title
                    if members > 0:
                        existing_res.member_count = members
                    if is_broadcast:
                        existing_res.kind = "channel"
                    has_block_pol = any(
                        isinstance(p, dict)
                        and p.get("enabled") is not False
                        and str(p.get("rule_key") or "") in {"group.read_only", "group.paid"}
                        for p in (existing_res.manual_policies or [])
                    )
                    if not can_send:
                        existing_res.permission = "禁言/仅浏览"
                    elif not has_block_pol:
                        existing_res.permission = "可发言"
            elif d.is_user and not getattr(entity, "bot", False) and not getattr(entity, "is_self", False):
                if chats_synced >= max_chats:
                    continue
                peer_tg_id = str(getattr(entity, "id", "") or d.id)
                peer_uname = getattr(entity, "username", "") or ""
                peer_handle = f"@{peer_uname}" if peer_uname else f"id:{peer_tg_id}"
                peer_name = (d.name or peer_handle)[:150]
                initials = (peer_name[:2] if peer_name else "TG").upper()

                conv = await db.scalar(
                    select(Conversation).where(
                        Conversation.tenant_id == tenant_id,
                        Conversation.account_id == account.id,
                        Conversation.peer_tg_id == peer_tg_id,
                    )
                )
                is_new = conv is None
                if conv is None:
                    conv = Conversation(
                        tenant_id=tenant_id,
                        account_id=account.id,
                        account_handle=account.handle,
                        peer_tg_id=peer_tg_id,
                        peer_name=peer_name,
                        peer_handle=peer_handle,
                        initials=initials,
                        source_group="Telegram 历史私聊同步",
                        stage="跟进中",
                        mode="human",
                        unread_count=int(d.unread_count or 0),
                        tags=["已同步"],
                    )
                    db.add(conv)
                    await db.flush()
                if is_new:
                    try:
                        recent_msgs = await asyncio.wait_for(client.get_messages(entity, limit=8), timeout=10)
                        for m in reversed(recent_msgs):
                            body = (getattr(m, "raw_text", None) or "").strip()
                            if not body and getattr(m, "media", None):
                                body = "[媒体消息]"
                            if not body:
                                continue
                            is_out = bool(getattr(m, "out", False))
                            db.add(
                                ConversationMessage(
                                    tenant_id=tenant_id,
                                    conversation_id=conv.id,
                                    direction="out" if is_out else "in",
                                    sender_type="human" if is_out else "peer",
                                    content=body[:4000],
                                )
                            )
                    except Exception:
                        pass
                chats_synced += 1

        account.joined_group_count = joined_total
        db.add(
            EventLog(
                tenant_id=tenant_id,
                level="info",
                event_type="TG_SYNC",
                message=f"已从 {account.handle} 同步真实 Telegram 数据：新增群 {groups_synced} 个（共 {joined_total} 群），同步私聊 {chats_synced} 条",
            )
        )
        await db.commit()
        return {"ok": True, "groups_synced": groups_synced, "chats_synced": chats_synced, "joined_group_count": joined_total}

    async def start_new_dm(
        self,
        db: AsyncSession,
        tenant_id: str,
        account_id: str | None,
        target_ref: str,
        first_message: str,
    ) -> dict[str, Any]:
        """Initiate a brand new real Telegram private message to @username or phone."""
        client: TelegramClient | None = None
        acc_id = account_id or ""
        if acc_id:
            client = self.get_live_client(tenant_id, acc_id)
        if client is None:
            pair = self.get_any_tenant_client(tenant_id)
            if pair:
                acc_id, client = pair
        if client is None:
            raise RuntimeError("当前无已实时上线的 Telegram 账号，请先到「账号库」登录并上线账号")

        acc = await db.get(Account, acc_id)
        acc_handle = acc.handle if acc else "@tg"
        clean_target = target_ref.strip()
        entity = await asyncio.wait_for(client.get_entity(clean_target), timeout=15)
        await asyncio.wait_for(client.send_message(entity, first_message.strip()), timeout=15)

        peer_tg_id = str(getattr(entity, "id", ""))
        peer_uname = getattr(entity, "username", "") or ""
        peer_handle = f"@{peer_uname}" if peer_uname else clean_target
        peer_name = f"{getattr(entity, 'first_name', '') or ''} {getattr(entity, 'last_name', '') or ''}".strip() or peer_handle

        conv = await db.scalar(
            select(Conversation).where(
                Conversation.tenant_id == tenant_id,
                Conversation.account_id == acc_id,
                Conversation.peer_tg_id == peer_tg_id,
            )
        )
        if conv is None:
            conv = Conversation(
                tenant_id=tenant_id,
                account_id=acc_id,
                account_handle=acc_handle,
                peer_tg_id=peer_tg_id,
                peer_name=peer_name[:150],
                peer_handle=peer_handle[:110],
                initials=(peer_name[:2] if peer_name else "TG").upper(),
                source_group="主动发起私聊",
                stage="已联系",
                mode="human",
                unread_count=0,
                tags=["主动私聊"],
            )
            db.add(conv)
            await db.flush()
        else:
            conv.updated_at = utcnow()
            conv.mode = "human"

        db.add(
            ConversationMessage(
                tenant_id=tenant_id,
                conversation_id=conv.id,
                direction="out",
                sender_type="human",
                content=first_message.strip(),
            )
        )
        await db.commit()
        await realtime_hub.broadcast(tenant_id, "message_created", {"conversation_id": conv.id})
        return {"ok": True, "conversation_id": conv.id, "peer_name": conv.peer_name}

    async def _open_temp_client_for_account(self, db: AsyncSession, tenant_id: str, account: Account) -> TelegramClient:
        if not account.session_cipher:
            raise RuntimeError("该账号没有加密 Session，无法连接 Telegram")
        raw_bytes = decrypt_secret_bytes(account.session_cipher)
        proxy = await resolve_telethon_proxy(db, tenant_id, account.proxy_id, account.proxy_node_key or "")
        if account.session_format == "string":
            session_obj: Any = StringSession(raw_bytes.decode("utf-8"))
        elif account.session_format == "sqlite_file":
            sess_dir = SAAS_RUNTIME_ROOT / tenant_id / "sessions"
            sess_dir.mkdir(parents=True, exist_ok=True)
            sess_file = sess_dir / f"{account.id}.session"
            sess_file.write_bytes(raw_bytes)
            session_obj = SQLiteSession(str(sess_file.with_suffix("")))
        else:
            raise RuntimeError(f"暂不支持格式 {account.session_format}，请上传 .session 或使用手机号登录")
        client = self._build_client(session_obj, account.api_id or TELEGRAM_TEST_API_ID, account.api_hash or TELEGRAM_TEST_API_HASH, proxy)
        await asyncio.wait_for(client.connect(), timeout=15)
        if not await asyncio.wait_for(client.is_user_authorized(), timeout=12):
            await client.disconnect()
            raise RuntimeError("Session 已失效或未授权")
        return client

    async def validate_account_real(self, db: AsyncSession, tenant_id: str, account: Account) -> dict[str, Any]:
        """Real Telegram session check (reuses live client or opens a brief check connection)."""
        live = self.get_live_client(tenant_id, account.id)
        temp_client: TelegramClient | None = None
        client = live
        try:
            if client is None:
                temp_client = await self._open_temp_client_for_account(db, tenant_id, account)
                client = temp_client
            me = await asyncio.wait_for(client.get_me(), timeout=12)
            if not me:
                raise RuntimeError("无法获取 Telegram 用户信息")
            uname = getattr(me, "username", "") or ""
            if uname:
                account.handle = f"@{uname}"
            full_name = f"{getattr(me, 'first_name', '') or ''} {getattr(me, 'last_name', '') or ''}".strip()
            if full_name:
                account.display_name = full_name[:115]
            account.risk_code = ""
            account.risk_reason = ""
            if account.status == "restricted":
                account.status = "online" if live is not None else "offline"
            if temp_client is not None and account.session_format == "sqlite_file":
                try:
                    s_str = StringSession.save(temp_client.session)
                    if s_str:
                        account.session_cipher = encrypt_secret_bytes(s_str.encode("utf-8"))
                        account.session_format = "string"
                except Exception:
                    pass
            return {"ok": True, "account_id": account.id, "phone": account.phone, "handle": account.handle, "message": "账号会话有效"}
        except UserDeactivatedBanError:
            account.status = "restricted"
            account.risk_code = "BANNED"
            account.risk_reason = "账号已被 Telegram 封禁"
            return {"ok": False, "account_id": account.id, "phone": account.phone, "message": "账号已被封禁"}
        except Exception as exc:
            rc, rr, st = self._classify_account_error(exc)
            account.status = st
            account.risk_code = rc
            account.risk_reason = rr
            return {"ok": False, "account_id": account.id, "phone": account.phone, "message": rr}
        finally:
            if temp_client is not None:
                try:
                    await temp_client.disconnect()
                except Exception:
                    pass

    async def set_account_2fa_real(
        self, db: AsyncSession, tenant_id: str, account: Account, new_password: str, current_password: str = ""
    ) -> dict[str, Any]:
        """Set or update Telegram Two-Step Verification password (2FA) via real Telethon edit_2fa."""
        live = self.get_live_client(tenant_id, account.id)
        temp_client: TelegramClient | None = None
        client = live
        try:
            if client is None:
                temp_client = await self._open_temp_client_for_account(db, tenant_id, account)
                client = temp_client
            await asyncio.wait_for(
                client.edit_2fa(
                    current_password=current_password or None,
                    new_password=new_password,
                ),
                timeout=20,
            )
            return {"ok": True, "account_id": account.id, "phone": account.phone, "message": "二级密码设置成功"}
        except Exception as exc:
            return {"ok": False, "account_id": account.id, "phone": account.phone, "message": str(exc)[:160]}
        finally:
            if temp_client is not None:
                try:
                    await temp_client.disconnect()
                except Exception:
                    pass

    async def harden_account_session_real(self, db: AsyncSession, tenant_id: str, account: Account) -> dict[str, Any]:
        """Terminate all other active Telegram login authorizations (exact desktop harden_account_session logic)."""
        from telethon.tl.functions.account import GetAuthorizationsRequest, ResetAuthorizationRequest

        live = self.get_live_client(tenant_id, account.id)
        temp_client: TelegramClient | None = None
        client = live
        try:
            if client is None:
                temp_client = await self._open_temp_client_for_account(db, tenant_id, account)
                client = temp_client
            res = await asyncio.wait_for(client(GetAuthorizationsRequest()), timeout=15)
            auths = list(getattr(res, "authorizations", []) or [])
            others = [a for a in auths if not bool(getattr(a, "current", False))]
            terminated = 0
            errors: list[str] = []
            for item in others:
                h = int(getattr(item, "hash", 0) or 0)
                if not h:
                    continue
                try:
                    await asyncio.wait_for(client(ResetAuthorizationRequest(hash=h)), timeout=12)
                    terminated += 1
                except Exception as exc:
                    errors.append(str(exc)[:80])
            if errors and terminated == 0:
                return {"ok": False, "account_id": account.id, "phone": account.phone, "terminated": 0, "message": f"踢出其他设备失败：{errors[0]}"}
            msg = f"已踢出 {terminated} 台其他设备" if others else "当前仅本设备在线，无需清理"
            if errors:
                msg += f"（另有 {len(errors)} 台受新设备保护期限制暂未踢出）"
            return {"ok": True, "account_id": account.id, "phone": account.phone, "terminated": terminated, "message": msg}
        except Exception as exc:
            return {"ok": False, "account_id": account.id, "phone": account.phone, "terminated": 0, "message": str(exc)[:160]}
        finally:
            if temp_client is not None:
                try:
                    await temp_client.disconnect()
                except Exception:
                    pass

    async def update_account_profile_real(
        self,
        db: AsyncSession,
        tenant_id: str,
        account: Account,
        *,
        first_name: str | None = None,
        last_name: str | None = None,
        bio: str | None = None,
        username: str | None = None,
        avatar_path: str | None = None,
    ) -> dict[str, Any]:
        """Update real Telegram profile (name, bio, username, cloud-uploaded avatar)."""
        from telethon.tl.functions.account import UpdateProfileRequest, UpdateUsernameRequest
        from telethon.tl.functions.photos import UploadProfilePhotoRequest

        live = self.get_live_client(tenant_id, account.id)
        temp_client: TelegramClient | None = None
        client = live
        try:
            if client is None:
                temp_client = await self._open_temp_client_for_account(db, tenant_id, account)
                client = temp_client

            updated_parts: list[str] = []
            if first_name is not None or last_name is not None or bio is not None:
                kwargs: dict[str, Any] = {}
                if first_name is not None and first_name != "":
                    kwargs["first_name"] = first_name[:64]
                if last_name is not None:
                    kwargs["last_name"] = last_name[:64]
                if bio is not None:
                    kwargs["about"] = bio[:70]
                if kwargs:
                    await asyncio.wait_for(client(UpdateProfileRequest(**kwargs)), timeout=15)
                    if "first_name" in kwargs:
                        full = f"{kwargs.get('first_name', '')} {kwargs.get('last_name', '')}".strip()
                        if full:
                            account.display_name = full[:115]
                    updated_parts.append("昵称/简介")

            if username is not None and username.strip():
                clean_u = username.strip().lstrip("@")
                await asyncio.wait_for(client(UpdateUsernameRequest(username=clean_u)), timeout=15)
                account.handle = f"@{clean_u}"
                updated_parts.append("用户名")

            if avatar_path and Path(avatar_path).is_file():
                uploaded_file = await asyncio.wait_for(client.upload_file(avatar_path), timeout=25)
                await asyncio.wait_for(client(UploadProfilePhotoRequest(file=uploaded_file)), timeout=20)
                updated_parts.append("头像")

            return {
                "ok": True,
                "account_id": account.id,
                "phone": account.phone,
                "message": f"已更新{'、'.join(updated_parts)}" if updated_parts else "无变更字段",
            }
        except Exception as exc:
            return {"ok": False, "account_id": account.id, "phone": account.phone, "message": str(exc)[:160]}
        finally:
            if temp_client is not None:
                try:
                    await temp_client.disconnect()
                except Exception:
                    pass

    async def fetch_login_devices_real(self, db: AsyncSession, tenant_id: str, account: Account) -> dict[str, Any]:
        """Fetch real active Telegram login sessions via GetAuthorizationsRequest."""
        from telethon.tl.functions.account import GetAuthorizationsRequest

        live = self.get_live_client(tenant_id, account.id)
        temp_client: TelegramClient | None = None
        client = live
        try:
            if client is None:
                temp_client = await self._open_temp_client_for_account(db, tenant_id, account)
                client = temp_client
            res = await asyncio.wait_for(client(GetAuthorizationsRequest()), timeout=15)
            auths = list(getattr(res, "authorizations", []) or [])
            items = []
            for a in auths:
                dc = getattr(a, "date_created", None)
                da = getattr(a, "date_active", None)
                items.append(
                    {
                        "hash": str(getattr(a, "hash", 0) or 0),
                        "current": bool(getattr(a, "current", False)),
                        "official_app": bool(getattr(a, "official_app", False)),
                        "device_model": str(getattr(a, "device_model", "") or ""),
                        "platform": str(getattr(a, "platform", "") or ""),
                        "system_version": str(getattr(a, "system_version", "") or ""),
                        "app_name": str(getattr(a, "app_name", "") or ""),
                        "app_version": str(getattr(a, "app_version", "") or ""),
                        "ip": str(getattr(a, "ip", "") or ""),
                        "country": str(getattr(a, "country", "") or ""),
                        "region": str(getattr(a, "region", "") or ""),
                        "date_created": dc.isoformat() if dc else "",
                        "date_active": da.isoformat() if da else "",
                    }
                )
            items.sort(key=lambda x: (not x["current"], x["date_active"]), reverse=False)
            return {"ok": True, "items": items, "total": len(items)}
        finally:
            if temp_client is not None:
                try:
                    await temp_client.disconnect()
                except Exception:
                    pass

    async def terminate_login_device_real(
        self, db: AsyncSession, tenant_id: str, account: Account, auth_hash: str
    ) -> dict[str, Any]:
        """Kick one specific remote Telegram session by hash."""
        from telethon.tl.functions.account import ResetAuthorizationRequest

        live = self.get_live_client(tenant_id, account.id)
        temp_client: TelegramClient | None = None
        client = live
        try:
            if client is None:
                temp_client = await self._open_temp_client_for_account(db, tenant_id, account)
                client = temp_client
            await asyncio.wait_for(client(ResetAuthorizationRequest(hash=int(auth_hash))), timeout=15)
            return {"ok": True, "message": "已踢出该登录设备"}
        finally:
            if temp_client is not None:
                try:
                    await temp_client.disconnect()
                except Exception:
                    pass

    async def fetch_account_profile_real(self, db: AsyncSession, tenant_id: str, account: Account) -> dict[str, Any]:
        """Fetch real current Telegram profile (first_name, last_name, username, bio)."""
        from telethon.tl.functions.users import GetFullUserRequest

        live = self.get_live_client(tenant_id, account.id)
        temp_client: TelegramClient | None = None
        client = live
        try:
            if client is None:
                temp_client = await self._open_temp_client_for_account(db, tenant_id, account)
                client = temp_client
            me = await asyncio.wait_for(client.get_me(), timeout=12)
            bio = ""
            try:
                full = await asyncio.wait_for(client(GetFullUserRequest("me")), timeout=12)
                bio = str(getattr(getattr(full, "full_user", None), "about", "") or "")
            except Exception:
                pass
            first_name = str(getattr(me, "first_name", "") or "")
            last_name = str(getattr(me, "last_name", "") or "")
            username = str(getattr(me, "username", "") or "")
            phone = str(getattr(me, "phone", "") or account.phone)
            return {
                "ok": True,
                "first_name": first_name,
                "last_name": last_name,
                "username": username,
                "bio": bio,
                "phone": phone,
            }
        finally:
            if temp_client is not None:
                try:
                    await temp_client.disconnect()
                except Exception:
                    pass

    async def disconnect_tenant_all(self, tenant_id: str) -> None:
        for key in [k for k in list(self._clients.keys()) if k[0] == tenant_id]:
            client = self._clients.pop(key, None)
            if client:
                try:
                    await client.disconnect()
                except Exception:
                    pass
        for key in [k for k in list(self._login_sessions.keys()) if k[0] == tenant_id]:
            entry = self._login_sessions.pop(key, None)
            if entry:
                try:
                    await entry["client"].disconnect()
                except Exception:
                    pass

    async def shutdown_all(self) -> None:
        for client in list(self._clients.values()):
            try:
                await client.disconnect()
            except Exception:
                pass
        self._clients.clear()
        for entry in list(self._login_sessions.values()):
            try:
                await entry["client"].disconnect()
            except Exception:
                pass
        self._login_sessions.clear()


telegram_pool = TelegramSaasPool()
