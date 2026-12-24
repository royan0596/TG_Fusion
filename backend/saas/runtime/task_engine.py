from __future__ import annotations

import asyncio
import random
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import or_, select
from telethon import events
from telethon.errors import (
    ChatAdminRequiredError,
    ChatWriteForbiddenError,
    FloodWaitError,
    PeerFloodError,
    UserAlreadyParticipantError,
    UserBannedInChannelError,
    UserChannelsTooMuchError,
    UserKickedError,
    UserNotMutualContactError,
    UserPrivacyRestrictedError,
    UsersTooMuchError,
)
from telethon.tl.functions.channels import EditAdminRequest, GetFullChannelRequest, InviteToChannelRequest, JoinChannelRequest
from telethon.tl.functions.messages import CheckChatInviteRequest, ImportChatInviteRequest, SendReactionRequest
from telethon.tl.types import Channel as TgChannel, ChatAdminRights, ChatInviteAlready, ReactionEmoji

from saas.config import UPLOAD_ROOT
import saas.database as saas_db
from saas.database import set_tenant_context
from saas.models import (
    Account,
    AccountGroup,
    AccountJoinedGroup,
    AccountLease,
    ContactCustomer,
    Conversation,
    ConversationMessage,
    EventLog,
    ProxyServer,
    Task,
    TaskRunRecord,
    TgResource,
    UploadedFile,
    utcnow,
)
from saas.realtime import realtime_hub
from saas.runtime.ai_engine import evaluate_group_engagement, evaluate_monitor_intent, generate_tenant_reply
from saas.runtime.tg_links import canonicalize_tg_group_link, normalize_tg_group_key
from saas.runtime.proxy_engine import is_network_error_text, prewarm_accounts_proxy_routes, simplify_tg_error
from saas.runtime.telegram_pool import (
    build_rich_tg_message_meta,
    extract_tg_message_buttons,
    telegram_pool,
)

WORKER_ID = "cloud-worker-01"


def _in_active_window(start_hhmm: str, end_hhmm: str) -> bool:
    if not start_hhmm or not end_hhmm:
        return True
    try:
        now_t = datetime.now().strftime("%H:%M")
        if start_hhmm <= end_hhmm:
            return start_hhmm <= now_t <= end_hhmm
        return now_t >= start_hhmm or now_t <= end_hhmm
    except Exception:
        return True


def _norm_group_key(raw: str) -> str:
    return normalize_tg_group_key(raw)


def _localize_tg_error(raw: str) -> str:
    return simplify_tg_error(raw)["short"]


def detect_group_policy_from_error(raw_error: str, category: str = "") -> dict[str, Any] | None:
    """
    Map runtime Telegram send errors into canonical 21-rule group library policies (`TgResource.manual_policies`).
    Returns dict `{rule_key, label, action, params, note, permission}` or None if not a group-level restriction.
    """
    txt = str(raw_error or "").strip()
    low = txt.lower()
    cat = (category or "").strip().lower()

    if any(k in low for k in ("allow_payment_required", "stars_required", "paid_media", "付费")):
        return {
            "rule_key": "group.paid",
            "label": "发言需付费",
            "action": "exclude",
            "params": {},
            "note": "任务执行自动检测：该群发言需付费/Stars",
            "permission": "禁言/受限",
        }
    if any(k in low for k in ("chat_send_photos_forbidden",)) or (
        "chat admin privileges are required" in low and ("sendmediarequest" in low or "send_file" in low)
    ):
        return {
            "rule_key": "content.photo",
            "label": "禁止图片",
            "action": "fallback",
            "params": {},
            "note": "任务执行自动检测：该群禁止普通成员发送图片（已支持自动降级纯文字）",
            "permission": "",
        }
    if "chat_send_gifs_forbidden" in low:
        return {
            "rule_key": "content.gif",
            "label": "禁止动图",
            "action": "fallback",
            "params": {},
            "note": "任务执行自动检测：该群禁止发送 GIF 动图",
            "permission": "",
        }
    if "chat_send_stickers_forbidden" in low:
        return {
            "rule_key": "content.sticker",
            "label": "禁止贴纸",
            "action": "fallback",
            "params": {},
            "note": "任务执行自动检测：该群禁止发送贴纸",
            "permission": "",
        }
    if "chat_send_videos_forbidden" in low:
        return {
            "rule_key": "content.video",
            "label": "禁止视频",
            "action": "fallback",
            "params": {},
            "note": "任务执行自动检测：该群禁止发送视频",
            "permission": "",
        }
    if "chat_send_docs_forbidden" in low:
        return {
            "rule_key": "content.document",
            "label": "禁止文件",
            "action": "fallback",
            "params": {},
            "note": "任务执行自动检测：该群禁止发送文件附件",
            "permission": "",
        }
    if cat == "media_forbidden" or any(k in low for k in ("chat_send_media_forbidden", "send_media_invalid")):
        return {
            "rule_key": "content.media",
            "label": "图片或媒体受限",
            "action": "fallback",
            "params": {},
            "note": "任务执行自动检测：该群禁止发送图片或媒体附件",
            "permission": "",
        }
    if "chat_send_plain_forbidden" in low:
        return {
            "rule_key": "content.text",
            "label": "禁止文字",
            "action": "exclude",
            "params": {},
            "note": "任务执行自动检测：该群禁止发送纯文字消息",
            "permission": "",
        }
    if "chat_send_polls_forbidden" in low:
        return {
            "rule_key": "content.poll",
            "label": "禁止投票",
            "action": "warn",
            "params": {},
            "note": "任务执行自动检测：该群禁止发送投票",
            "permission": "",
        }
    if "chat_send_inline_forbidden" in low:
        return {
            "rule_key": "content.inline",
            "label": "禁止内联结果",
            "action": "warn",
            "params": {},
            "note": "任务执行自动检测：该群禁止发送内联机器人消息",
            "permission": "",
        }
    if "chat_forwards_restricted" in low:
        return {
            "rule_key": "content.forward",
            "label": "禁止转发",
            "action": "warn",
            "params": {},
            "note": "任务执行自动检测：该群禁止转发消息",
            "permission": "",
        }
    if cat == "group_readonly" or any(
        k in low
        for k in (
            "chatwriteforbidden",
            "can't write in this chat",
            "chat admin privileges are required",
            "chat_restricted",
            "chatrestrictederror",
            "the chat is restricted",
        )
    ):
        return {
            "rule_key": "group.read_only",
            "label": "全员禁言或只读",
            "action": "exclude",
            "params": {},
            "note": f"任务执行自动检测：{simplify_tg_error(txt)['short']}",
            "permission": "禁言/仅浏览",
        }
    if cat == "slowmode" or "slowmode_wait" in low or "slowmodewait" in low:
        m = re.search(r"(\d+)\s*s|wait of\s+(\d+)|slowmode_wait_(\d+)", low)
        secs = int(next((g for g in (m.groups() if m else ()) if g), "0") or 0)
        max_per_hour = max(1, 3600 // secs) if secs > 0 else 1
        return {
            "rule_key": "frequency.rate",
            "label": "频率限制",
            "action": "cooldown",
            "params": {"max_per_hour": max_per_hour},
            "note": f"任务执行自动检测：触发群慢速模式{f'（间隔 {secs}s）' if secs > 0 else ''}",
            "permission": "",
        }
    if cat == "content_error" or "message_too_long" in low or "messagetoolong" in low:
        return {
            "rule_key": "content.text_length",
            "label": "字数限制",
            "action": "warn",
            "params": {},
            "note": "任务执行自动检测：消息超出群/平台字数限制",
            "permission": "",
        }
    return None


def build_tg_message_url(target_ref: str, sent_msg: Any = None, tg_chat_id: str = "") -> str:
    """Build a direct Telegram message link (`https://t.me/<user>/<id>` or `https://t.me/c/<cid>/<id>`)."""
    msg_id = getattr(sent_msg, "id", None) if sent_msg is not None else None
    if not msg_id:
        return ""
    # 1. Public username from target_ref or sent_msg.chat
    ref = str(target_ref or "").strip()
    username = ""
    for prefix in ("https://t.me/", "http://t.me/", "https://telegram.me/", "http://telegram.me/", "t.me/", "telegram.me/"):
        if ref.lower().startswith(prefix):
            ref = ref[len(prefix) :]
            break
    ref = ref.lstrip("@").strip("/")
    if ref and not ref.startswith(("+", "joinchat/", "c/", "tg://")) and "/" not in ref and not ref.lstrip("-").isdigit():
        username = ref
    if not username and sent_msg is not None:
        chat_obj = getattr(sent_msg, "chat", None)
        u = str(getattr(chat_obj, "username", "") or "").strip().lstrip("@")
        if u:
            username = u
    if username:
        return f"https://t.me/{username}/{msg_id}"

    # 2. Private supergroup / channel internal ID (`https://t.me/c/<channel_id>/<msg_id>`)
    cid = ""
    if sent_msg is not None:
        peer = getattr(sent_msg, "peer_id", None)
        ch_id = getattr(peer, "channel_id", None)
        if ch_id:
            cid = str(ch_id)
        else:
            raw_cid = str(getattr(sent_msg, "chat_id", "") or "")
            if raw_cid.startswith("-100") and len(raw_cid) > 4:
                cid = raw_cid[4:]
    if not cid and tg_chat_id:
        raw_cid = str(tg_chat_id).strip()
        if raw_cid.startswith("-100") and len(raw_cid) > 4:
            cid = raw_cid[4:]
        elif raw_cid.isdigit():
            cid = raw_cid
    if cid:
        return f"https://t.me/c/{cid}/{msg_id}"
    return ""


def _extract_group_links(config: dict[str, Any]) -> list[str]:
    raw = (
        config.get("selected_group_links")
        or config.get("targets")
        or config.get("group_links")
        or []
    )
    out: list[str] = []
    for item in raw:
        if isinstance(item, dict):
            val = str(item.get("group_link") or item.get("link") or "").strip()
        else:
            val = str(item or "").strip()
        if val and val not in out:
            out.append(val)
    return out


_VERIFY_HINT_KEYWORDS = (
    "入群验证", "入群驗證", "新人验证", "新人驗證", "安全验证", "安全驗證", "请完成验证",
    "点击验证", "點擊驗證", "通过验证", "解除禁言", "机器人验证", "防机器人", "不是机器人",
    "captcha", "verify", "verification", "human", "anti-spam", "prove you are", "not a bot",
    "unlock chat", "muted", "才能发言", "分钟内", "否则踢出", "将被移除",
)


async def _observe_post_join_verification(client: Any, entity: Any) -> dict[str, Any]:
    """
    Read-only observation after joining a group: distinguishes between:
      1. Real verification bot prompts (mentions/buttons/captcha/verify keywords) -> `needs_manual=True`
      2. Group-wide all-muted / read-only groups or broadcast channels -> `group_read_only=True` (NOT verification!)
      3. Individual newcomer mute (group is NOT group-wide muted, only this account is restricted) -> `needs_manual=True`
    NEVER auto-solves or auto-clicks any verification challenge.
    """
    if entity is None:
        return {"needs_manual": False, "group_read_only": False}
    await asyncio.sleep(2.5)

    is_broadcast_channel = bool(
        getattr(entity, "broadcast", False)
        and not getattr(entity, "megagroup", False)
        and not getattr(entity, "gigagroup", False)
    )
    def_rights = getattr(entity, "default_banned_rights", None)
    group_wide_muted = bool(def_rights is not None and getattr(def_rights, "send_messages", False))
    individually_muted = False
    cannot_send = False
    try:
        perms = await asyncio.wait_for(client.get_permissions(entity, "me"), timeout=12)
        participant = getattr(perms, "participant", None)
        p_rights = getattr(participant, "banned_rights", None)
        individually_muted = bool(
            getattr(perms, "is_banned", False)
            or (p_rights is not None and getattr(p_rights, "send_messages", False))
        )
        cannot_send = bool(getattr(perms, "send_messages", True) is False)
        # If account cannot send AND has NO individual restriction, it's a group-wide read-only/all-muted group!
        if cannot_send and not individually_muted and not getattr(perms, "is_admin", False):
            group_wide_muted = True
    except Exception:
        pass

    me = None
    try:
        me = await asyncio.wait_for(client.get_me(), timeout=8)
    except Exception:
        pass
    my_id = str(getattr(me, "id", "") or "")
    my_user = (getattr(me, "username", "") or "").lower()
    my_first = (getattr(me, "first_name", "") or "").strip().lower()

    async def _scan_verify_msgs() -> list[Any]:
        found: list[Any] = []
        now_utc = utcnow()
        try:
            recent = await asyncio.wait_for(client.get_messages(entity, limit=8), timeout=12)
            for m in list(recent or []):
                if getattr(m, "out", False):
                    continue
                m_date = getattr(m, "date", None)
                if m_date is not None:
                    try:
                        if (now_utc - m_date).total_seconds() > 90:
                            continue
                    except Exception:
                        pass
                sender = None
                try:
                    sender = await m.get_sender()
                except Exception:
                    pass
                is_bot = bool(getattr(sender, "bot", False))
                txt = (getattr(m, "raw_text", None) or "").strip()
                low = txt.lower()
                btns = extract_tg_message_buttons(m)
                has_verify_kw = any(k in low for k in _VERIFY_HINT_KEYWORDS)
                mentions_me = bool(
                    (my_user and my_user in low)
                    or (my_id and my_id in low)
                    or (my_first and len(my_first) >= 2 and my_first in low)
                )
                if not mentions_me and getattr(m, "entities", None):
                    for ent in m.entities:
                        if str(getattr(ent, "user_id", "") or "") == my_id and my_id:
                            mentions_me = True
                            break
                if (is_bot and (btns or has_verify_kw or getattr(m, "photo", None) is not None)) or (
                    mentions_me and (btns or has_verify_kw)
                ):
                    found.append((m, sender, is_bot))
        except Exception:
            pass
        return found

    verify_msgs = await _scan_verify_msgs()
    if verify_msgs:
        return {
            "needs_manual": True,
            "group_read_only": False,
            "reason": "检测到入群验证消息（已推入实时会话待人工处理）",
            "messages": verify_msgs,
        }

    # Broadcast channel or group-wide all-muted with NO verification bot prompt -> Read-only group, NOT verification!
    if is_broadcast_channel or group_wide_muted:
        return {
            "needs_manual": False,
            "group_read_only": True,
            "reason": "该目标为广播频道（仅管理员发言）" if is_broadcast_channel else "该群处于全员禁言/只读状态（非入群验证）",
            "messages": [],
        }

    # Individual newcomer mute (not group-wide): give bot 2.5s more to post a real challenge
    if individually_muted:
        await asyncio.sleep(2.5)
        verify_msgs = await _scan_verify_msgs()
        if verify_msgs:
            return {
                "needs_manual": True,
                "group_read_only": False,
                "individually_muted": True,
                "reason": "检测到入群验证消息（已推入实时会话待人工处理）",
                "messages": verify_msgs,
            }
        # No verification bot message at all -> do NOT create an empty useless verification chat!
        return {
            "needs_manual": False,
            "group_read_only": False,
            "individually_muted": True,
            "reason": "入群后当前账号处于禁言状态（群内无验证机器人消息，可能为新成员禁言限制）",
            "messages": [],
        }

    return {"needs_manual": False, "group_read_only": False, "individually_muted": False}


async def _handoff_join_verification_to_chat(
    tenant_id: str,
    *,
    task_id: str,
    record_id: str,
    account_id: str,
    account_handle: str,
    group_link: str,
    group_title: str,
    entity: Any,
    client: Any,
    obs: dict[str, Any],
) -> str:
    """Create or update a pinned `入群验证` Conversation in 实时会话 with captured images & inline buttons."""
    tg_chat_id = str(getattr(entity, "id", "") or "")
    peer_handle = group_link[:78]
    conv_title = f"入群验证 · {group_title or group_link}"[:115]
    initials = "验证"

    async with saas_db.SessionLocal() as db:
        await set_tenant_context(db, tenant_id)
        existing_convs = (
            await db.scalars(
                select(Conversation).where(
                    Conversation.tenant_id == tenant_id,
                    Conversation.account_id == account_id,
                )
            )
        ).all()
        nk = _norm_group_key(group_link)
        conv = None
        for c in existing_convs:
            cm = c.meta if isinstance(c.meta, dict) else {}
            if cm.get("conv_kind") == "group_verification" and _norm_group_key(str(cm.get("group_link") or c.peer_handle)) == nk:
                conv = c
                break

        cmeta = {
            "conv_kind": "group_verification",
            "verification_status": "pending",
            "task_id": task_id,
            "record_id": record_id,
            "group_link": group_link,
            "group_title": group_title or group_link,
            "tg_chat_id": tg_chat_id,
            "active_bot_username": "",
            "reason": str(obs.get("reason") or "需人工完成入群验证"),
        }
        if conv is None:
            conv = Conversation(
                tenant_id=tenant_id,
                account_id=account_id,
                account_handle=account_handle,
                peer_tg_id=tg_chat_id,
                peer_name=conv_title,
                peer_handle=peer_handle,
                initials=initials,
                source_group=group_title or group_link,
                stage="待人工验证",
                mode="human",
                unread_count=1,
                tags=["入群验证", "待人工"],
                meta=cmeta,
            )
            db.add(conv)
            await db.flush()
        else:
            conv.peer_name = conv_title
            conv.stage = "待人工验证"
            conv.mode = "human"
            conv.unread_count = int(conv.unread_count or 0) + 1
            conv.tags = ["入群验证", "待人工"]
            conv.meta = cmeta
            conv.updated_at = utcnow()

        db.add(
            ConversationMessage(
                tenant_id=tenant_id,
                conversation_id=conv.id,
                direction="in",
                sender_type="system",
                content=f"⚠️ 账号 {account_handle} 加入「{group_title or group_link}」触发入群验证：{cmeta['reason']}。请在下方直接点击按钮、查看图片或回复完成验证，随后点上方「复核入群状态」。",
                meta={"source_peer": tg_chat_id or group_link},
            )
        )

        captured = obs.get("messages") or []
        for m, sender, is_bot in reversed(captured):
            sname = (
                f"{getattr(sender, 'first_name', '') or ''} {getattr(sender, 'last_name', '') or ''}".strip()
                or (f"@{getattr(sender, 'username', '')}" if getattr(sender, "username", "") else "")
                or ("验证机器人" if is_bot else "群提示")
            )
            txt = (getattr(m, "raw_text", None) or "").strip()
            m_meta = await build_rich_tg_message_meta(
                client, m, source_peer=tg_chat_id or group_link, sender_name=sname, is_bot=is_bot
            )
            if not txt:
                if m_meta["media"]:
                    txt = f"[{m_meta['media'][0].get('filename') or '验证图片'}]"
                elif m_meta["buttons"]:
                    txt = "[请点击下方互动验证按钮]"
                else:
                    txt = "[入群验证消息]"
            db.add(
                ConversationMessage(
                    tenant_id=tenant_id,
                    conversation_id=conv.id,
                    direction="in",
                    sender_type="bot" if is_bot else "peer",
                    content=txt,
                    meta=m_meta,
                )
            )

        db.add(
            EventLog(
                tenant_id=tenant_id,
                level="warn",
                event_type="JOIN_VERIFY_MANUAL",
                message=f"账号 {account_handle} 加入「{group_title or group_link}」需人工验证，已推送至实时会话",
            )
        )
        await db.commit()
        conv_id = conv.id

    await realtime_hub.broadcast(tenant_id, "message_created", {"conversation_id": conv_id, "manual_verify": True})
    return conv_id


class CloudTaskExecutor:
    """Real multi-tenant background executor honoring full desktop-parity parameters for all 7 task types."""

    def __init__(self) -> None:
        self._running: dict[tuple[str, str], asyncio.Task] = {}

    async def start_task(self, tenant_id: str, task_id: str) -> None:
        key = (tenant_id, task_id)
        existing = self._running.get(key)
        if existing and not existing.done():
            return
        self._running[key] = asyncio.create_task(self._run_task_wrapper(tenant_id, task_id))

    async def stop_task(self, tenant_id: str, task_id: str) -> None:
        key = (tenant_id, task_id)
        worker = self._running.pop(key, None)
        if worker and not worker.done():
            worker.cancel()
            try:
                await worker
            except asyncio.CancelledError:
                pass

    async def stop_tenant_all(self, tenant_id: str) -> None:
        for key in [k for k in list(self._running.keys()) if k[0] == tenant_id]:
            await self.stop_task(key[0], key[1])

    async def shutdown_all(self) -> None:
        for key in list(self._running.keys()):
            await self.stop_task(key[0], key[1])

    async def _log(self, tenant_id: str, level: str, event_type: str, message: str) -> None:
        async with saas_db.SessionLocal() as db:
            await set_tenant_context(db, tenant_id)
            db.add(EventLog(tenant_id=tenant_id, level=level, event_type=event_type, message=message))
            await db.commit()

    async def _sync_detected_group_restriction(
        self,
        tenant_id: str,
        target_ref: str,
        target_title: str,
        raw_error: str,
        category: str = "",
        account_id: str | None = None,
    ) -> str:
        """
        Automatically persist runtime-detected group restrictions back into `tg_resources.manual_policies`
        (and `tg_resources.permission` / `account_joined_groups.permission`) so the Group Library &
        future Target Pool alignments immediately reflect real restrictions!
        Returns human-readable policy label if synced, else "".
        """
        nk = _norm_group_key(target_ref)
        if not nk:
            return ""

        # Account-specific mute/ban in a single group: update ONLY that account's joined-group permission
        if category == "account_muted" and account_id:
            try:
                async with saas_db.SessionLocal() as db:
                    await set_tenant_context(db, tenant_id)
                    jg_rows = (
                        await db.scalars(
                            select(AccountJoinedGroup).where(
                                AccountJoinedGroup.tenant_id == tenant_id,
                                AccountJoinedGroup.account_id == account_id,
                            )
                        )
                    ).all()
                    changed = False
                    for j in jg_rows:
                        if _norm_group_key(j.link) == nk and j.permission != "禁言/受限":
                            j.permission = "禁言/受限"
                            changed = True
                    if changed:
                        await db.commit()
                return "单号被该群禁言"
            except Exception:
                return ""

        detected = detect_group_policy_from_error(raw_error, category)
        if not detected:
            return ""

        rule_key = str(detected["rule_key"])
        label = str(detected["label"])
        now_iso = utcnow().isoformat()
        try:
            async with saas_db.SessionLocal() as db:
                await set_tenant_context(db, tenant_id)
                res_rows = (
                    await db.scalars(select(TgResource).where(TgResource.tenant_id == tenant_id))
                ).all()
                grp = next((r for r in res_rows if _norm_group_key(r.link) == nk), None)

                new_policy = {
                    "id": str(uuid.uuid4()),
                    "rule_key": rule_key,
                    "action": str(detected["action"]),
                    "params": dict(detected.get("params") or {}),
                    "note": str(detected.get("note") or "")[:400],
                    "expires_at": None,
                    "origin": "runtime_auto",
                    "enabled": True,
                    "created_at": now_iso,
                }

                if grp is None:
                    canon_ref = canonicalize_tg_group_link(target_ref) or target_ref
                    grp = TgResource(
                        tenant_id=tenant_id,
                        title=(target_title or canon_ref)[:190],
                        link=canon_ref[:250],
                        kind="group",
                        list_type="账号持有群",
                        permission=str(detected.get("permission") or "可发言"),
                        tags=[],
                        manual_policies=[new_policy],
                        ai_profile={},
                    )
                    db.add(grp)
                else:
                    existing = [dict(p) for p in (grp.manual_policies or []) if isinstance(p, dict)]
                    found_idx = -1
                    for i, p in enumerate(existing):
                        if str(p.get("rule_key") or "") == rule_key and p.get("enabled") is not False:
                            found_idx = i
                            break
                    if found_idx >= 0:
                        # Respect user's manual rule if already present; refresh runtime_auto rules in place
                        if str(existing[found_idx].get("origin") or "manual") == "runtime_auto":
                            existing[found_idx]["note"] = new_policy["note"]
                            existing[found_idx]["params"] = new_policy["params"]
                            existing[found_idx]["created_at"] = now_iso
                    else:
                        existing.append(new_policy)
                    grp.manual_policies = list(existing)
                    if detected.get("permission"):
                        grp.permission = str(detected["permission"])

                db.add(
                    EventLog(
                        tenant_id=tenant_id,
                        level="info",
                        event_type="GROUP_RESTRICTION_SYNCED",
                        message=f"已自动更新群库限制：「{target_title or target_ref}」→ {label}",
                    )
                )
                await db.commit()
            await realtime_hub.broadcast(tenant_id, "groups_updated", {"link": target_ref, "rule_key": rule_key})
            return label
        except Exception:
            return ""

    async def _record(
        self,
        tenant_id: str,
        task_id: str,
        *,
        record_type: str,
        status: str,
        account_id: str | None = None,
        account_handle: str = "",
        target_ref: str = "",
        target_name: str = "",
        keyword_or_action: str = "",
        content: str = "",
        error_message: str = "",
        meta: dict[str, Any] | None = None,
    ) -> str:
        async with saas_db.SessionLocal() as db:
            await set_tenant_context(db, tenant_id)
            rec = TaskRunRecord(
                tenant_id=tenant_id,
                task_id=task_id,
                record_type=record_type[:30],
                status=status[:30],
                account_id=account_id,
                account_handle=account_handle[:78],
                target_ref=target_ref[:250],
                target_name=(target_name or target_ref)[:195],
                keyword_or_action=keyword_or_action[:115],
                content=content[:4000],
                error_message=error_message[:1000],
                meta=meta or {},
            )
            db.add(rec)
            await db.commit()
            return rec.id

    async def _update_record(
        self,
        tenant_id: str,
        record_id: str,
        *,
        status: str | None = None,
        account_id: str | None = None,
        account_handle: str | None = None,
        target_name: str | None = None,
        keyword_or_action: str | None = None,
        content: str | None = None,
        error_message: str | None = None,
        meta: dict[str, Any] | None = None,
    ) -> None:
        async with saas_db.SessionLocal() as db:
            await set_tenant_context(db, tenant_id)
            rec = await db.get(TaskRunRecord, record_id)
            if rec is None:
                return
            if status is not None:
                rec.status = status[:30]
            if account_id is not None:
                rec.account_id = account_id
            if account_handle is not None:
                rec.account_handle = account_handle[:78]
            if target_name is not None:
                rec.target_name = target_name[:195]
            if keyword_or_action is not None:
                rec.keyword_or_action = keyword_or_action[:115]
            if content is not None:
                rec.content = content[:4000]
            if error_message is not None:
                rec.error_message = error_message[:1000]
            if meta is not None:
                rec.meta = meta
            rec.updated_at = utcnow()
            await db.commit()

    async def _ensure_account_online(
        self,
        tenant_id: str,
        account_id: str,
        task_name: str,
        *,
        auto_switch_network: bool = False,
        max_network_switches: int = 3,
        transient_retry_limit: int = 2,
        on_stage: Any = None,
    ):
        """
        Return `(client, err_info, network_switches, switched_node_label)`.
        Brings an offline account online on-demand; on consecutive network errors and when
        `auto_switch_network=True`, automatically rotates to another healthy proxy node via Plan B.
        """
        existing = telegram_pool.get_live_client(tenant_id, account_id)
        if existing is not None:
            return existing, None, 0, ""

        async with saas_db.SessionLocal() as db:
            await set_tenant_context(db, tenant_id)
            acc = await db.scalar(select(Account).where(Account.id == account_id, Account.tenant_id == tenant_id))
            if acc is None or acc.session_cipher is None or acc.session_format not in {"string", "sqlite_file"}:
                return None, {"short": "账号缺少有效登录会话", "raw": "missing_session", "category": "account_auth", "followup": "自动换号"}, 0, ""
            label = acc.handle or acc.display_name or acc.phone or acc.id[:8]
            last_raw = ""
            net_failures = 0
            initial_tries = max(1, min(2, transient_retry_limit))
            for try_idx in range(1, initial_tries + 1):
                try:
                    if try_idx == 1:
                        await self._log(tenant_id, "info", "ACCOUNT_AUTO_ONLINE", f"任务「{task_name}」按需调配账号 {label} 上线中...")
                    elif on_stage is not None:
                        await on_stage("原节点重连中", f"{label} 节点波动，正在原节点第 {try_idx} 次重试...")
                    await telegram_pool.connect_account_real(db, tenant_id, acc, fast_dispatch=True)
                    await realtime_hub.broadcast(tenant_id, "account_updated", {"account_id": acc.id, "status": "online"})
                    return telegram_pool.get_live_client(tenant_id, acc.id), None, 0, ""
                except Exception as exc:
                    last_raw = str(exc)
                    if is_network_error_text(last_raw):
                        net_failures += 1
                        if try_idx < initial_tries:
                            await asyncio.sleep(1.5)
                            continue
                    else:
                        simp = simplify_tg_error(last_raw)
                        await self._log(tenant_id, "warn", "ACCOUNT_AUTO_ONLINE_FAILED", f"调配账号 {label} 上线失败：{simp['short']}")
                        return None, {**simp, "raw": last_raw[:400]}, 0, ""

            if net_failures > 0 and auto_switch_network:
                if on_stage is not None:
                    await on_stage("自动换网重连中", f"{label} 当前代理节点异常，正在自动切换健康节点重连...")
                res = await telegram_pool.rotate_account_proxy_and_reconnect(
                    db,
                    tenant_id,
                    acc,
                    max_switches=max_network_switches,
                    fast_dispatch=True,
                )
                if res.get("ok"):
                    return (
                        telegram_pool.get_live_client(tenant_id, acc.id),
                        None,
                        int(res.get("attempts") or 1),
                        str(res.get("new_label") or ""),
                    )
                last_raw = str(res.get("error") or last_raw)

            simp = simplify_tg_error(last_raw)
            await self._log(tenant_id, "warn", "ACCOUNT_AUTO_ONLINE_FAILED", f"调配账号 {label} 上线失败：{simp['short']}")
            return None, {**simp, "raw": last_raw[:400]}, 0, ""

    async def _acquire_account_lease(
        self,
        tenant_id: str,
        group_name: str,
        config: dict[str, Any] | None = None,
        task_name: str = "",
    ):
        """Find or dynamically bring online a Telegram account matching task's selected accounts/groups and lease it in PG."""
        cfg = config or {}
        preferred_acc_ids = {str(x) for x in (cfg.get("account_ids") or []) if x}
        preferred_grp_ids = {str(x) for x in (cfg.get("account_group_ids") or []) if x}
        if cfg.get("account_group_id"):
            preferred_grp_ids.add(str(cfg["account_group_id"]))

        async with saas_db.SessionLocal() as db:
            await set_tenant_context(db, tenant_id)
            preferred_grp_names: set[str] = set()
            if preferred_grp_ids:
                ag_rows = (
                    await db.scalars(
                        select(AccountGroup).where(
                            AccountGroup.tenant_id == tenant_id,
                            AccountGroup.id.in_(list(preferred_grp_ids)),
                        )
                    )
                ).all()
                preferred_grp_names = {g.name for g in ag_rows if g.name}

            accounts = (
                await db.scalars(
                    select(Account).where(Account.tenant_id == tenant_id, Account.status != "restricted")
                )
            ).all()

            eligible: list[Account] = []
            for a in accounts:
                is_live = telegram_pool.get_live_client(tenant_id, a.id) is not None
                has_sess = a.session_cipher is not None and a.session_format in {"string", "sqlite_file"}
                if is_live or has_sess:
                    eligible.append(a)

            def _score(a: Account) -> tuple[int, int]:
                live_rank = 0 if telegram_pool.get_live_client(tenant_id, a.id) is not None else 1
                if preferred_acc_ids and a.id in preferred_acc_ids:
                    scope_rank = 0
                elif preferred_grp_ids and (a.group_id in preferred_grp_ids or a.group_name in preferred_grp_names):
                    scope_rank = 1
                elif group_name and a.group_name == group_name:
                    scope_rank = 2
                else:
                    scope_rank = 3
                return (scope_rank, live_rank)

            ordered = sorted(eligible, key=_score)
            connect_attempts = 0
            for acc in ordered:
                lease = await db.get(AccountLease, acc.id)
                now = utcnow()
                if lease and lease.expires_at > now:
                    continue
                client = telegram_pool.get_live_client(tenant_id, acc.id)
                if client is None:
                    if connect_attempts >= 6:
                        break
                    connect_attempts += 1
                    client, _, _, _ = await self._ensure_account_online(
                        tenant_id, acc.id, task_name or "云端任务", auto_switch_network=True, max_network_switches=2
                    )
                    if client is None:
                        continue
                lease = await db.get(AccountLease, acc.id)
                if lease is None:
                    db.add(
                        AccountLease(
                            account_id=acc.id,
                            tenant_id=tenant_id,
                            worker_id=WORKER_ID,
                            fencing_token=1,
                            expires_at=now + timedelta(minutes=30),
                        )
                    )
                else:
                    lease.worker_id = WORKER_ID
                    lease.fencing_token += 1
                    lease.expires_at = now + timedelta(minutes=30)
                await db.commit()
                return acc.id, (acc.handle or acc.display_name or acc.phone), client
        return None

    async def _release_lease(self, tenant_id: str, account_id: str) -> None:
        async with saas_db.SessionLocal() as db:
            await set_tenant_context(db, tenant_id)
            lease = await db.get(AccountLease, account_id)
            if lease:
                await db.delete(lease)
                await db.commit()

    async def _mark_account_flood(self, tenant_id: str, account_id: str, seconds: int) -> None:
        async with saas_db.SessionLocal() as db:
            await set_tenant_context(db, tenant_id)
            acc = await db.get(Account, account_id)
            if acc:
                acc.status = "restricted"
                acc.risk_code = "FLOOD_WAIT"
                acc.risk_reason = f"FLOOD_WAIT 冷却 {max(1, seconds // 60)}m"
                await db.commit()
        await realtime_hub.broadcast(tenant_id, "account_updated", {"account_id": account_id, "risk": "FLOOD_WAIT"})

    async def _resolve_attachment_paths(self, tenant_id: str, file_ids: list[str]) -> list[str]:
        if not file_ids:
            return []
        paths: list[str] = []
        async with saas_db.SessionLocal() as db:
            await set_tenant_context(db, tenant_id)
            for fid in file_ids:
                rec = await db.scalar(select(UploadedFile).where(UploadedFile.id == fid, UploadedFile.tenant_id == tenant_id))
                if rec and not rec.is_encrypted and not rec.storage_key.startswith(("pg://", "inline://")):
                    p = (UPLOAD_ROOT / rec.storage_key).resolve()
                    if p.is_file():
                        paths.append(str(p))
        return paths

    async def _run_task_wrapper(self, tenant_id: str, task_id: str) -> None:
        leased_acc_id: str | None = None
        try:
            async with saas_db.SessionLocal() as db:
                await set_tenant_context(db, tenant_id)
                task = await db.scalar(select(Task).where(Task.id == task_id, Task.tenant_id == tenant_id))
                if not task or task.status != "running":
                    return
                task_kind = task.kind
                task_name = task.name
                group_name = task.group_name
                config = dict(task.config or {})
                attachment_ids = list(task.attachment_file_ids or [])

            if task_kind == "monitor":
                await self._exec_monitor_dynamic(
                    tenant_id, task_id, task_name, group_name, config
                )
                return

            if task_kind in {"asset_group_message", "group_message"}:
                await self._exec_asset_group_message_dynamic(
                    tenant_id, task_id, task_name, group_name, config, attachment_ids
                )
                return

            if task_kind == "bulk_join_groups":
                await self._exec_bulk_join_dynamic(
                    tenant_id, task_id, task_name, group_name, config
                )
                return

            if task_kind == "group_engagement":
                await self._exec_group_engagement_dynamic(
                    tenant_id, task_id, task_name, group_name, config
                )
                return

            if task_kind == "active_user_collect":
                await self._exec_collect_users_dynamic(
                    tenant_id, task_id, task_name, group_name, config
                )
                return

            if task_kind == "bulk_invite":
                await self._exec_bulk_invite_dynamic(
                    tenant_id, task_id, task_name, group_name, config
                )
                return

            if task_kind == "account_nurture":
                await self._exec_nurture_dynamic(
                    tenant_id, task_id, task_name, group_name, config
                )
                return

            acquired = await self._acquire_account_lease(tenant_id, group_name, config, task_name=task_name)
            if not acquired:
                await self._log(
                    tenant_id,
                    "warn",
                    "TASK_WAITING_ACCOUNT",
                    f"任务「{task_name}」未能调配到可用 Telegram 账号（所选账号上线均失败或缺少有效会话）",
                )
                async with saas_db.SessionLocal() as db:
                    await set_tenant_context(db, tenant_id)
                    t = await db.get(Task, task_id)
                    if t and t.status == "running":
                        t.status = "paused"
                        await db.commit()
                await realtime_hub.broadcast(tenant_id, "task_updated", {"task_id": task_id, "status": "paused"})
                return

            leased_acc_id, acc_handle, client = acquired
            await self._log(tenant_id, "info", "TASK_STARTED", f"任务「{task_name}」已由账号 {acc_handle} 开始真实执行")

            if task_kind == "monitor":
                await self._exec_monitor(tenant_id, task_id, task_name, leased_acc_id, acc_handle, client, config)
            elif task_kind == "active_user_collect":
                await self._exec_collect_users(tenant_id, task_id, leased_acc_id, acc_handle, client, config)
            elif task_kind == "bulk_join_groups":
                await self._exec_bulk_join(tenant_id, task_id, leased_acc_id, acc_handle, client, config)
            elif task_kind == "bulk_invite":
                await self._exec_bulk_invite(tenant_id, task_id, leased_acc_id, acc_handle, client, config)
            elif task_kind == "group_engagement":
                await self._exec_group_engagement(tenant_id, task_id, leased_acc_id, acc_handle, client, config)
            elif task_kind == "account_nurture":
                await self._exec_nurture(tenant_id, task_id, leased_acc_id, acc_handle, client, config)
        except asyncio.CancelledError:
            try:
                async with saas_db.SessionLocal() as db:
                    await set_tenant_context(db, tenant_id)
                    stale_recs = (
                        await db.scalars(
                            select(TaskRunRecord).where(
                                TaskRunRecord.tenant_id == tenant_id,
                                TaskRunRecord.task_id == task_id,
                                TaskRunRecord.status == "running",
                            )
                        )
                    ).all()
                    for sr in stale_recs:
                        await db.delete(sr)
                    t = await db.get(Task, task_id)
                    if t is not None:
                        m = dict(t.metrics or {})
                        m["live_stage"] = "paused"
                        m["live_message"] = "任务已暂停，随时可继续执行"
                        m["active_concurrency"] = 0
                        m["next_run_at"] = ""
                        m["next_target"] = ""
                        m["wait_reason"] = ""
                        t.metrics = m
                    await db.commit()
            except Exception:
                pass
            raise
        except Exception as exc:
            err_msg = f"任务执行异常（已自动暂停）：{str(exc)[:180]}"
            await self._log(tenant_id, "error", "TASK_ERROR", f"任务执行异常：{exc}")
            async with saas_db.SessionLocal() as db:
                await set_tenant_context(db, tenant_id)
                t = await db.get(Task, task_id)
                if t is not None:
                    m = dict(t.metrics or {})
                    m["live_stage"] = "error"
                    m["live_message"] = err_msg
                    m["active_concurrency"] = 0
                    m["next_run_at"] = ""
                    t.metrics = m
                    if t.status == "running":
                        t.status = "paused"
                    await db.commit()
            await realtime_hub.broadcast(tenant_id, "task_updated", {"task_id": task_id, "status": "paused"})
        finally:
            if leased_acc_id:
                await self._release_lease(tenant_id, leased_acc_id)
            self._running.pop((tenant_id, task_id), None)

    async def _update_task_progress(self, tenant_id: str, task_id: str, metrics: dict[str, Any], status: str | None = None) -> None:
        async with saas_db.SessionLocal() as db:
            await set_tenant_context(db, tenant_id)
            t = await db.get(Task, task_id)
            if t:
                t.metrics = metrics
                if status:
                    t.status = status
                t.updated_at = utcnow()
                await db.commit()
        await realtime_hub.broadcast(tenant_id, "task_updated", {"task_id": task_id})

    # 1. Monitor (Multi-account continuous listener + skip-join polling, AI intent filter, forward/DM, live telemetry)
    async def _exec_monitor_dynamic(
        self, tenant_id: str, task_id: str, task_name: str, group_name: str, config: dict
    ) -> None:
        targets = _extract_group_links(config)
        def _parse_kw_list(raw_val: Any) -> list[str]:
            if isinstance(raw_val, str):
                return [k.strip().lower() for k in raw_val.replace("，", ",").replace("\n", ",").split(",") if k.strip()]
            return [str(x).strip().lower() for x in (raw_val or []) if str(x).strip()]

        keywords = _parse_kw_list(config.get("keywords"))
        behavior_mode = str(config.get("behavior_mode") or "dm")
        daily_limit = int(config.get("daily_user_trigger_limit") or 1)
        auto_collect = bool(config.get("auto_collect_customers", True))
        skip_join_monitor = True  # Always enabled for group monitor tasks (polls unjoined public groups + live push for joined)
        poll_interval_s = max(3, min(300, int(config.get("poll_interval_seconds") or 15)))
        max_message_length = max(0, int(config.get("max_message_length") or 0))
        templates_raw = str(config.get("first_reply_templates") or config.get("message") or "").strip()
        templates = [ln.strip() for ln in templates_raw.splitlines() if ln.strip()]
        ai_prompt_enabled = bool(config.get("ai_prompt_enabled", False))
        ai_intent_enabled = bool(config.get("ai_intent_enabled", False))
        ai_intent_prompt = str(config.get("ai_intent_prompt") or "").strip()
        ai_intent_match_action = str(config.get("ai_intent_match_action") or "skip").strip() or "skip"
        forward_as_original = bool(config.get("forward_as_original", False))
        forward_append_context = bool(config.get("forward_append_context", False))
        selected_acc_ids = [str(x) for x in (config.get("account_ids") or []) if str(x).strip()]

        async def _hot_reload_config() -> bool:
            """Hot-reload keywords / length / AI intent / forward settings from PG while running."""
            nonlocal keywords, behavior_mode, daily_limit, auto_collect, poll_interval_s, max_message_length
            nonlocal templates_raw, templates, ai_prompt_enabled, ai_intent_enabled, ai_intent_prompt
            nonlocal ai_intent_match_action, forward_as_original, forward_append_context
            try:
                async with saas_db.SessionLocal() as db:
                    await set_tenant_context(db, tenant_id)
                    fresh = await db.get(Task, task_id)
                    if fresh is None or not isinstance(fresh.config, dict):
                        return False
                    fc = fresh.config
                new_kw = _parse_kw_list(fc.get("keywords"))
                new_max_len = max(0, int(fc.get("max_message_length") or 0))
                rules_changed = (new_kw != keywords) or (new_max_len != max_message_length)
                keywords = new_kw
                max_message_length = new_max_len
                behavior_mode = str(fc.get("behavior_mode") or "dm")
                daily_limit = int(fc.get("daily_user_trigger_limit") or 1)
                auto_collect = bool(fc.get("auto_collect_customers", True))
                poll_interval_s = max(3, min(300, int(fc.get("poll_interval_seconds") or 15)))
                templates_raw = str(fc.get("first_reply_templates") or fc.get("message") or "").strip()
                templates = [ln.strip() for ln in templates_raw.splitlines() if ln.strip()]
                ai_prompt_enabled = bool(fc.get("ai_prompt_enabled", False))
                ai_intent_enabled = bool(fc.get("ai_intent_enabled", False))
                ai_intent_prompt = str(fc.get("ai_intent_prompt") or "").strip()
                ai_intent_match_action = str(fc.get("ai_intent_match_action") or "skip").strip() or "skip"
                forward_as_original = bool(fc.get("forward_as_original", False))
                forward_append_context = bool(fc.get("forward_append_context", False))
                return rules_changed
            except Exception:
                return False

        started_at = utcnow()
        user_hits_today: dict[tuple[str, int], int] = {}
        processed_msg_keys: set[tuple[int, int]] = set()
        hits = 0
        dm_cnt = 0
        fwd_cnt = 0
        ai_filtered_cnt = 0
        length_filtered_cnt = 0
        scanned_messages = 0
        poll_rounds = 0
        resolved_count = 0
        unreachable_count = 0
        active_handles: list[str] = []
        last_scan_at = ""
        last_metrics_push = 0.0

        def _fmt_elapsed() -> str:
            sec = max(0, int((utcnow() - started_at).total_seconds()))
            if sec < 60:
                return f"{sec}s"
            mins = sec // 60
            if mins < 60:
                return f"{mins}m"
            hrs = mins // 60
            rem_m = mins % 60
            return f"{hrs}h{rem_m}m" if rem_m else f"{hrs}h"

        async def _push_monitor_metrics(
            live_msg: str,
            *,
            live_stage: str = "monitoring",
            next_run_at: str = "",
            wait_reason: str = "",
            force: bool = False,
        ) -> None:
            nonlocal last_metrics_push
            now_m = asyncio.get_running_loop().time()
            if not force and (now_m - last_metrics_push) < 1.2:
                return
            last_metrics_push = now_m
            await self._update_task_progress(
                tenant_id,
                task_id,
                {
                    "covered_groups": len(targets),
                    "resolved_groups": resolved_count,
                    "unreachable_groups": unreachable_count,
                    "active_hours": _fmt_elapsed(),
                    "active_accounts": list(active_handles),
                    "poll_rounds": poll_rounds,
                    "scanned_messages": scanned_messages,
                    "hits": hits,
                    "length_filtered": length_filtered_cnt,
                    "ai_filtered": ai_filtered_cnt,
                    "dm_count": dm_cnt,
                    "forward_count": fwd_cnt,
                    "last_scan_at": last_scan_at,
                    "live_stage": live_stage,
                    "live_message": live_msg,
                    "next_run_at": next_run_at,
                    "wait_reason": wait_reason,
                },
            )

        await _push_monitor_metrics(
            f"正在调配执行账号上线（目标 {len(targets)} 群）...",
            live_stage="initializing",
            force=True,
        )

        # 1) Load & connect ALL selected execution accounts (or group accounts if none explicitly selected)
        async with saas_db.SessionLocal() as db:
            await set_tenant_context(db, tenant_id)
            q = select(Account).where(Account.tenant_id == tenant_id)
            if selected_acc_ids:
                q = q.where(Account.id.in_(selected_acc_ids))
            elif group_name and group_name not in {"all", "全部"}:
                q = q.where(Account.group_name == group_name)
            cand_accounts = (await db.scalars(q.order_by(Account.joined_group_count.desc()))).all()
            if not cand_accounts and not selected_acc_ids:
                cand_accounts = (
                    await db.scalars(
                        select(Account).where(Account.tenant_id == tenant_id).order_by(Account.joined_group_count.desc()).limit(3)
                    )
                ).all()

        # Pre-warm proxy routes for offline candidate accounts in one batch
        offline_ids = [
            a.id for a in cand_accounts if telegram_pool.get_live_client(tenant_id, a.id) is None and a.session_cipher
        ]
        if offline_ids:
            try:
                async with saas_db.SessionLocal() as db:
                    await set_tenant_context(db, tenant_id)
                    await prewarm_accounts_proxy_routes(db, tenant_id, offline_ids)
            except Exception:
                pass

        # Connect accounts (limit to up to 10 simultaneous monitor accounts if group fallback had many)
        max_mon_accs = len(selected_acc_ids) if selected_acc_ids else 5
        online_workers: list[tuple[str, str, Any]] = []  # (account_id, handle, client)
        connect_errors: list[str] = []

        for acc in cand_accounts[:max_mon_accs]:
            live_cli = telegram_pool.get_live_client(tenant_id, acc.id)
            if live_cli is not None:
                online_workers.append((acc.id, acc.handle or acc.phone, live_cli))
                continue
            if not acc.session_cipher:
                connect_errors.append(f"{acc.handle or acc.phone}: 无加密会话")
                continue
            try:
                async with saas_db.SessionLocal() as db:
                    await set_tenant_context(db, tenant_id)
                    acc_row = await db.get(Account, acc.id)
                    if acc_row is None:
                        continue
                    await telegram_pool.connect_account_real(db, tenant_id, acc_row, fast_dispatch=True)
                live_cli = telegram_pool.get_live_client(tenant_id, acc.id)
                if live_cli is not None:
                    online_workers.append((acc.id, acc.handle or acc.phone, live_cli))
            except Exception as exc:
                connect_errors.append(f"{acc.handle or acc.phone}: {simplify_tg_error(str(exc))['short']}")

        if not online_workers:
            err_summary = "；".join(connect_errors[:3]) or "无可用加密会话账号"
            await self._log(
                tenant_id,
                "warn",
                "TASK_WAITING_ACCOUNT",
                f"监控任务「{task_name}」未能调配到可用在线账号：{err_summary}",
            )
            await self._update_task_progress(
                tenant_id,
                task_id,
                {
                    "covered_groups": len(targets),
                    "resolved_groups": 0,
                    "unreachable_groups": 0,
                    "active_hours": "已暂停",
                    "active_accounts": [],
                    "poll_rounds": 0,
                    "scanned_messages": 0,
                    "hits": hits,
                    "length_filtered": length_filtered_cnt,
                    "ai_filtered": ai_filtered_cnt,
                    "dm_count": dm_cnt,
                    "forward_count": fwd_cnt,
                    "live_stage": "paused",
                    "live_message": f"账号上线失败，监控已暂停：{err_summary}",
                },
                status="paused",
            )
            return

        active_handles = [h for _, h, _ in online_workers]

        # Safety-net pre-flight check for forward mode (mutual contact / group member / channel admin)
        if behavior_mode == "forward":
            async with saas_db.SessionLocal() as db:
                await set_tenant_context(db, tenant_id)
                worker_acc_rows = (
                    await db.scalars(
                        select(Account).where(
                            Account.tenant_id == tenant_id,
                            Account.id.in_([aid for aid, _, _ in online_workers]),
                        )
                    )
                ).all()
                pf = await telegram_pool.check_forward_targets_preflight(db, tenant_id, worker_acc_rows, templates)
            if not pf["ok"]:
                await self._log(
                    tenant_id,
                    "warn",
                    "MONITOR_PREFLIGHT_FAILED",
                    f"监控任务「{task_name}」转发前置校验未通过（已暂停启动）：{pf['summary']}",
                )
                await self._update_task_progress(
                    tenant_id,
                    task_id,
                    {
                        "covered_groups": len(targets),
                        "resolved_groups": 0,
                        "unreachable_groups": 0,
                        "active_hours": "已暂停",
                        "active_accounts": list(active_handles),
                        "poll_rounds": 0,
                        "scanned_messages": 0,
                        "hits": hits,
                        "length_filtered": length_filtered_cnt,
                        "ai_filtered": ai_filtered_cnt,
                        "dm_count": dm_cnt,
                        "forward_count": fwd_cnt,
                        "live_stage": "preflight_failed",
                        "live_message": pf["summary"],
                        "preflight_errors": pf["errors"],
                        "preflight_checks": pf["checks"],
                    },
                    status="paused",
                )
                return

        await self._log(
            tenant_id,
            "info",
            "TASK_STARTED",
            f"监控任务「{task_name}」已由 {len(online_workers)} 个账号（{', '.join(active_handles)}）开始持续监控 {len(targets)} 个目标群",
        )
        await _push_monitor_metrics(
            f"已挂载 {len(online_workers)} 个执行号（{', '.join(active_handles)}），正在加载已加群索引...",
            live_stage="indexing",
            force=True,
        )

        # 2) Build per-account dialogs index (username -> entity, id -> entity) with 1 fast call per account
        dialog_maps: dict[str, dict[str, Any]] = {}
        for acc_id, acc_handle, cli in online_workers:
            dmap: dict[str, Any] = {}
            try:
                dialogs = await asyncio.wait_for(cli.get_dialogs(limit=250), timeout=20)
                for d in dialogs:
                    ent = d.entity
                    if not (d.is_group or d.is_channel):
                        continue
                    uname = str(getattr(ent, "username", "") or "").strip().lower()
                    if uname:
                        dmap[f"u:{uname}"] = ent
                    eid = int(getattr(ent, "id", 0) or 0)
                    did = int(getattr(d, "id", 0) or 0)
                    if eid:
                        dmap[f"id:{eid}"] = ent
                    if did:
                        dmap[f"id:{did}"] = ent
                        dmap[f"id:{abs(did)}"] = ent
            except Exception:
                pass
            dialog_maps[acc_id] = dmap

        # Helper to parse raw target link into lookup descriptor
        def _parse_monitor_target(raw: str) -> tuple[str, str]:
            s = str(raw or "").strip()
            if not s:
                return "", ""
            low = s.lower()
            if low.startswith("tg://chat/"):
                cid = s[10:].strip().strip("/")
                return "chat_id", cid
            if low.startswith("tgid:"):
                return "chat_id", s[5:].strip()
            nk = normalize_tg_group_key(s)
            if nk.startswith("u:"):
                return "username", nk[2:]
            if nk.startswith("invite:"):
                return "invite", nk[7:]
            return "raw", s

        # Assign each target to a worker (prefer worker that already joined the group)
        # Entry: {raw, kind, val, acc_id, acc_handle, client, entity, chat_id, title, failed_reason}
        target_slots: list[dict[str, Any]] = []
        monitored_chat_ids_by_acc: dict[str, set[int]] = {acc_id: set() for acc_id, _, _ in online_workers}
        worker_by_id = {acc_id: (acc_id, acc_handle, cli) for acc_id, acc_handle, cli in online_workers}

        for idx, raw_t in enumerate(targets):
            tkind, tval = _parse_monitor_target(raw_t)
            if not tkind:
                continue
            matched_worker = None
            matched_ent = None
            for acc_id, acc_handle, cli in online_workers:
                dm = dialog_maps.get(acc_id) or {}
                if tkind == "username" and f"u:{tval}" in dm:
                    matched_worker = (acc_id, acc_handle, cli)
                    matched_ent = dm[f"u:{tval}"]
                    break
                if tkind == "chat_id":
                    clean_cid = tval.lstrip("-")
                    bare_cid = clean_cid[3:] if clean_cid.startswith("100") and len(clean_cid) > 6 else clean_cid
                    ent = dm.get(f"id:{tval}") or dm.get(f"id:{clean_cid}") or dm.get(f"id:{bare_cid}")
                    if ent is not None:
                        matched_worker = (acc_id, acc_handle, cli)
                        matched_ent = ent
                        break
            if matched_worker is None:
                matched_worker = online_workers[idx % len(online_workers)]
            acc_id, acc_handle, cli = matched_worker
            cid = 0
            title = raw_t
            if matched_ent is not None:
                cid = int(getattr(matched_ent, "id", 0) or 0)
                title = str(getattr(matched_ent, "title", "") or getattr(matched_ent, "username", "") or raw_t)
                if cid:
                    monitored_chat_ids_by_acc[acc_id].add(cid)
                    monitored_chat_ids_by_acc[acc_id].add(-1000000000000 - abs(cid))
            target_slots.append(
                {
                    "raw": raw_t,
                    "kind": tkind,
                    "val": tval,
                    "acc_id": acc_id,
                    "acc_handle": acc_handle,
                    "client": cli,
                    "entity": matched_ent,
                    "chat_id": cid,
                    "title": title,
                    "failed": False,
                    "last_msg_id": 0,
                    "seeded": False,
                }
            )

        resolved_count = sum(1 for sl in target_slots if sl["entity"] is not None)
        mode_tag = "免加群轮询 + 实时监听" if skip_join_monitor else "实时事件监听"

        # 3) Shared message handler for BOTH real-time NewMessage push and skip-join polling
        async def _process_monitor_message(
            *,
            acc_id: str,
            acc_handle: str,
            cli: Any,
            msg: Any,
            chat_ent: Any,
            source_tag: str,
            fallback_link: str = "",
        ) -> None:
            nonlocal hits, dm_cnt, fwd_cnt, ai_filtered_cnt, length_filtered_cnt, scanned_messages
            if msg is None or getattr(msg, "out", False):
                return
            text = (getattr(msg, "raw_text", None) or getattr(msg, "message", None) or "").strip()
            if not text:
                return
            msg_id = int(getattr(msg, "id", 0) or 0)
            cid = int(getattr(chat_ent, "id", 0) or getattr(msg, "chat_id", 0) or 0)
            dedupe_key = (abs(cid), msg_id)
            if msg_id and dedupe_key in processed_msg_keys:
                return
            if msg_id:
                processed_msg_keys.add(dedupe_key)
                if len(processed_msg_keys) > 20000:
                    # Keep bounded memory
                    for old_k in list(processed_msg_keys)[:5000]:
                        processed_msg_keys.discard(old_k)

            scanned_messages += 1
            matched = [kw for kw in keywords if kw in text.lower()] if keywords else ["*"]
            if not matched:
                return

            try:
                sender = await msg.get_sender()
            except Exception:
                sender = None
            uid = int(getattr(sender, "id", 0) or getattr(msg, "sender_id", 0) or 0)
            uname = getattr(sender, "username", "") or ""
            sname = (
                f"{getattr(sender, 'first_name', '') or ''} {getattr(sender, 'last_name', '') or ''}".strip()
                or getattr(sender, "title", "")
                or uname
                or (f"ID:{uid}" if uid else "群成员")
            )
            chat_title = str(getattr(chat_ent, "title", "") or getattr(chat_ent, "username", "") or fallback_link or "群组")
            chat_uname = str(getattr(chat_ent, "username", "") or "")
            src_ref = f"https://t.me/{chat_uname}" if chat_uname else (fallback_link or f"tg://chat/{cid}")
            src_msg_url = build_tg_message_url(src_ref, msg_id, tg_chat_id=str(cid)) if msg_id else ""
            handle_str = f"@{uname}" if uname else (f"id:{uid}" if uid else src_ref)

            # Length filter runs BEFORE AI intent filter to save AI tokens on long ads,
            # while logging skipped hits so the user can inspect filtered messages!
            if max_message_length > 0 and len(text) > max_message_length:
                length_filtered_cnt += 1
                await self._record(
                    tenant_id,
                    task_id,
                    record_type="hit",
                    status="skipped",
                    account_id=acc_id,
                    account_handle=acc_handle,
                    target_ref=src_ref,
                    target_name=f"{chat_title} / {sname}",
                    keyword_or_action=f"{matched[0]} · 超长过滤({len(text)}字)",
                    content=text[:240],
                    error_message=f"消息共 {len(text)} 字，超过上限 {max_message_length} 字已跳过（未消耗 AI）",
                    meta={
                        "message_id": msg_id or None,
                        "message_url": src_msg_url,
                        "tg_chat_id": str(cid),
                        "followup": f"字数过滤 (>{max_message_length}字)",
                    },
                )
                return

            # AI intent filter (applies to BOTH forward & dm!)
            if ai_intent_enabled:
                try:
                    async with saas_db.SessionLocal() as db:
                        await set_tenant_context(db, tenant_id)
                        intent_passed, intent_reason, _ = await evaluate_monitor_intent(
                            db,
                            tenant_id,
                            behavior_mode=behavior_mode,
                            matched_keyword=matched[0],
                            original_text=text,
                            intent_prompt=ai_intent_prompt,
                            match_action=ai_intent_match_action,
                        )
                except Exception as exc:
                    ai_filtered_cnt += 1
                    err_txt = str(exc)[:180]
                    await self._record(
                        tenant_id,
                        task_id,
                        record_type="hit",
                        status="failed",
                        account_id=acc_id,
                        account_handle=acc_handle,
                        target_ref=src_ref,
                        target_name=f"{chat_title} / {sname}",
                        keyword_or_action=f"{behavior_mode}:{matched[0]} · AI意向异常",
                        content=text[:240],
                        error_message=f"AI意向过滤调用失败（已拦截）：{err_txt}",
                        meta={"message_id": msg_id or None, "message_url": src_msg_url, "tg_chat_id": str(cid), "followup": source_tag},
                    )
                    await _push_monitor_metrics(f"AI意向过滤调用异常：{err_txt[:60]}", force=True)
                    return

                if not intent_passed:
                    ai_filtered_cnt += 1
                    await self._record(
                        tenant_id,
                        task_id,
                        record_type="hit",
                        status="skipped",
                        account_id=acc_id,
                        account_handle=acc_handle,
                        target_ref=src_ref,
                        target_name=f"{chat_title} / {sname}",
                        keyword_or_action=f"{behavior_mode}:{matched[0]} · AI过滤跳过",
                        content=text[:240],
                        error_message=f"AI意向过滤未通过：{intent_reason[:160]}" if intent_reason else "AI意向过滤未通过",
                        meta={"message_id": msg_id or None, "message_url": src_msg_url, "tg_chat_id": str(cid), "followup": "AI过滤跳过"},
                    )
                    await _push_monitor_metrics(
                        f"AI 拦截「{chat_title[:16]}」命中（关键词：{matched[0]}）",
                        force=True,
                    )
                    return

            day_key = utcnow().strftime("%Y-%m-%d")
            if daily_limit > 0 and uid and user_hits_today.get((day_key, uid), 0) >= daily_limit:
                return
            if uid:
                user_hits_today[(day_key, uid)] = user_hits_today.get((day_key, uid), 0) + 1

            hits += 1
            action_err = ""
            reply_sent = ""
            fwd_ok_targets: list[str] = []

            if behavior_mode == "forward" and templates:
                context_header = (
                    f"【来源群】{chat_title} ({src_ref})\n"
                    f"【发信用户】{sname} ({handle_str})\n"
                    f"【命中关键词】{matched[0]}"
                    + (f"\n【原消息链接】{src_msg_url}" if src_msg_url else "")
                )
                for fwd_target in templates:
                    try:
                        if forward_as_original:
                            await cli.forward_messages(fwd_target, msg)
                            if forward_append_context:
                                await cli.send_message(fwd_target, context_header, link_preview=False)
                        else:
                            body = f"{context_header}\n\n{text}" if forward_append_context else text
                            await cli.send_message(fwd_target, body, link_preview=False)
                        fwd_cnt += 1
                        fwd_ok_targets.append(fwd_target)
                    except Exception as exc:
                        action_err = simplify_tg_error(str(exc))["short"]
                if fwd_ok_targets:
                    reply_sent = f"已转发至 {', '.join(fwd_ok_targets)} · 原文：{text[:140]}"
            elif behavior_mode == "dm" and sender is not None:
                try:
                    msg_to_send = ""
                    if ai_prompt_enabled:
                        async with saas_db.SessionLocal() as db:
                            await set_tenant_context(db, tenant_id)
                            msg_to_send, _ = await generate_tenant_reply(
                                db,
                                tenant_id,
                                history=[{"role": "user", "content": f"群消息：{text}\n请根据以下首句要求回复：\n{templates_raw}"}],
                            )
                    elif templates:
                        msg_to_send = templates[(hits - 1) % len(templates)]
                    if msg_to_send:
                        await cli.send_message(sender, msg_to_send)
                        dm_cnt += 1
                        reply_sent = msg_to_send[:200]
                except Exception as exc:
                    action_err = simplify_tg_error(str(exc))["short"]

            if auto_collect and uid:
                try:
                    async with saas_db.SessionLocal() as db:
                        await set_tenant_context(db, tenant_id)
                        existing_cust = await db.scalar(
                            select(ContactCustomer).where(
                                ContactCustomer.tenant_id == tenant_id,
                                ContactCustomer.handle == handle_str,
                            )
                        )
                        if existing_cust is None:
                            db.add(
                                ContactCustomer(
                                    tenant_id=tenant_id,
                                    name=sname[:110],
                                    handle=handle_str,
                                    kind="contact",
                                    stage="监控命中",
                                    source=f"监控命中 ({matched[0]})",
                                    account_handle=acc_handle,
                                    notes=text[:400],
                                )
                            )
                        else:
                            existing_cust.hit_count = int(existing_cust.hit_count or 0) + 1
                            existing_cust.notes = text[:400]
                        db.add(
                            EventLog(
                                tenant_id=tenant_id,
                                level="info" if not action_err else "warn",
                                event_type="MONITOR_HIT",
                                message=f"「{task_name}」命中「{matched[0]}」：{chat_title} / {sname} - {text[:80]}",
                            )
                        )
                        await db.commit()
                except Exception:
                    pass

            await self._record(
                tenant_id,
                task_id,
                record_type="hit",
                status="failed" if action_err else "success",
                account_id=acc_id,
                account_handle=acc_handle,
                target_ref=src_ref,
                target_name=f"{chat_title} / {sname}",
                keyword_or_action=f"{behavior_mode}:{matched[0]}",
                content=reply_sent or text[:240],
                error_message=action_err,
                meta={
                    "message_id": msg_id or None,
                    "message_url": src_msg_url,
                    "tg_chat_id": str(cid),
                    "followup": source_tag,
                },
            )
            await _push_monitor_metrics(
                f"命中「{matched[0]}」· {chat_title[:18]}（{'转发成功' if fwd_ok_targets else ('已私聊' if dm_cnt else '执行失败')}）",
                force=True,
            )

        # 4) Attach real-time NewMessage listener on each execution account
        registered_handlers: list[tuple[Any, Any]] = []
        for acc_id, acc_handle, cli in online_workers:
            def _make_handler(_acc_id: str, _acc_handle: str, _cli: Any):
                async def _on_new_msg(event):
                    if targets:
                        allowed = monitored_chat_ids_by_acc.get(_acc_id) or set()
                        ev_cid = int(getattr(event, "chat_id", 0) or 0)
                        if ev_cid not in allowed and abs(ev_cid) not in allowed:
                            return
                    try:
                        chat_ent = await event.get_chat()
                    except Exception:
                        chat_ent = None
                    await _process_monitor_message(
                        acc_id=_acc_id,
                        acc_handle=_acc_handle,
                        cli=_cli,
                        msg=event.message,
                        chat_ent=chat_ent,
                        source_tag="实时监听",
                    )
                return _on_new_msg

            h = _make_handler(acc_id, acc_handle, cli)
            cli.add_event_handler(h, events.NewMessage(incoming=True))
            registered_handlers.append((cli, h))

        await _push_monitor_metrics(
            f"{mode_tag}已启动 · {len(online_workers)} 号在线 · 已识别 {resolved_count}/{len(targets)} 群"
            + (" · 开始首轮扫描..." if skip_join_monitor and target_slots else ""),
            live_stage="monitoring",
            force=True,
        )

        # 5) Main continuous monitoring loop (polling when skip_join_monitor=True, heartbeat when push-only)
        try:
            if skip_join_monitor and target_slots:
                last_cfg_check = asyncio.get_running_loop().time()
                while True:
                    # Hot-reload config at start of each round; if keywords or max_message_length changed, re-scan recent messages!
                    if await _hot_reload_config():
                        processed_msg_keys.clear()
                        for _sl in target_slots:
                            _sl["seeded"] = False
                        await _push_monitor_metrics(
                            f"检测到监控规则更新（关键词 {len(keywords)} 个 · 字数上限 {max_message_length or '不限'}），立即重新扫描最近消息...",
                            live_stage="scanning",
                            force=True,
                        )
                    poll_rounds += 1
                    round_checked = 0
                    round_total = len(target_slots)
                    cutoff_utc = utcnow() - timedelta(hours=24)

                    for idx, sl in enumerate(target_slots):
                        if sl["failed"]:
                            continue
                        # Also hot-reload every 15s mid-round so edits take effect within seconds!
                        now_t = asyncio.get_running_loop().time()
                        if now_t - last_cfg_check >= 15.0:
                            last_cfg_check = now_t
                            if await _hot_reload_config():
                                processed_msg_keys.clear()
                                for _sl in target_slots:
                                    _sl["seeded"] = False
                                await _push_monitor_metrics(
                                    f"监控规则已热更新（关键词：{', '.join(keywords[:5]) or '全部'}），立即重新扫描...",
                                    live_stage="scanning",
                                    force=True,
                                )
                                break
                        cli = sl["client"]
                        acc_id = sl["acc_id"]
                        acc_handle = sl["acc_handle"]
                        ent = sl["entity"]

                        # Lazily resolve public username targets not yet in dialogs
                        if ent is None:
                            if sl["kind"] == "username":
                                try:
                                    ent = await asyncio.wait_for(cli.get_entity(sl["val"]), timeout=12)
                                    sl["entity"] = ent
                                    cid = int(getattr(ent, "id", 0) or 0)
                                    sl["chat_id"] = cid
                                    sl["title"] = str(getattr(ent, "title", "") or getattr(ent, "username", "") or sl["raw"])
                                    if cid:
                                        monitored_chat_ids_by_acc[acc_id].add(cid)
                                        monitored_chat_ids_by_acc[acc_id].add(-1000000000000 - abs(cid))
                                    resolved_count += 1
                                except FloodWaitError as fwe:
                                    wait_s = min(max(3, int(getattr(fwe, "seconds", 10) or 10)), 30)
                                    await _push_monitor_metrics(
                                        f"第 {poll_rounds} 轮触发 Telegram 限速，冷却 {wait_s}s 后继续扫描...",
                                        next_run_at=(utcnow() + timedelta(seconds=wait_s)).isoformat(),
                                        wait_reason="Telegram 频率保护",
                                        force=True,
                                    )
                                    await asyncio.sleep(wait_s)
                                    continue
                                except Exception:
                                    sl["failed"] = True
                                    unreachable_count += 1
                                    continue
                            else:
                                # Private invite or unjoined numeric chat ID cannot be preview-polled without joining
                                sl["failed"] = True
                                unreachable_count += 1
                                continue

                        # Fetch recent messages for this group
                        try:
                            if not sl["seeded"]:
                                msgs = await asyncio.wait_for(cli.get_messages(ent, limit=10), timeout=12)
                                sl["seeded"] = True
                                if msgs:
                                    sl["last_msg_id"] = max(int(getattr(m, "id", 0) or 0) for m in msgs)
                                    for m in reversed(msgs):
                                        m_dt = getattr(m, "date", None)
                                        if m_dt is not None:
                                            try:
                                                m_naive = m_dt.replace(tzinfo=None)
                                                if m_naive < cutoff_utc.replace(tzinfo=None):
                                                    continue
                                            except Exception:
                                                pass
                                        await _process_monitor_message(
                                            acc_id=acc_id,
                                            acc_handle=acc_handle,
                                            cli=cli,
                                            msg=m,
                                            chat_ent=ent,
                                            source_tag="免加群轮询",
                                            fallback_link=sl["raw"],
                                        )
                            else:
                                msgs = await asyncio.wait_for(
                                    cli.get_messages(ent, limit=15, min_id=sl["last_msg_id"]),
                                    timeout=12,
                                )
                                if msgs:
                                    max_id = max(int(getattr(m, "id", 0) or 0) for m in msgs)
                                    if max_id > sl["last_msg_id"]:
                                        sl["last_msg_id"] = max_id
                                    for m in reversed(msgs):
                                        await _process_monitor_message(
                                            acc_id=acc_id,
                                            acc_handle=acc_handle,
                                            cli=cli,
                                            msg=m,
                                            chat_ent=ent,
                                            source_tag="免加群轮询",
                                            fallback_link=sl["raw"],
                                        )
                            round_checked += 1
                            last_scan_at = utcnow().isoformat()
                        except FloodWaitError as fwe:
                            wait_s = min(max(3, int(getattr(fwe, "seconds", 10) or 10)), 30)
                            await _push_monitor_metrics(
                                f"第 {poll_rounds} 轮触发限速，冷却 {wait_s}s 后继续...",
                                next_run_at=(utcnow() + timedelta(seconds=wait_s)).isoformat(),
                                wait_reason="Telegram 频率保护",
                                force=True,
                            )
                            await asyncio.sleep(wait_s)
                        except Exception:
                            # Transient or private channel error; skip this round (mark unreachable if private)
                            pass

                        # Update live telemetry smoothly so UI reflects real scanning activity!
                        if (idx + 1) % 5 == 0 or idx == round_total - 1:
                            await _push_monitor_metrics(
                                f"第 {poll_rounds} 轮扫描中（{idx + 1}/{round_total} 群 · 当前：{sl['title'][:18]}）· 已扫 {scanned_messages} 条消息",
                                live_stage="scanning",
                            )
                        await asyncio.sleep(0.25)

                    # Round complete: wait poll_interval_s with visible countdown
                    next_ts = (utcnow() + timedelta(seconds=poll_interval_s)).isoformat()
                    await _push_monitor_metrics(
                        f"第 {poll_rounds} 轮完成（可访问 {resolved_count}/{len(targets)} 群 · 已扫 {scanned_messages} 条 · 命中 {hits} 次），{poll_interval_s}s 后开始下一轮",
                        live_stage="monitoring",
                        next_run_at=next_ts,
                        wait_reason=f"免加群轮询间隔 ({poll_interval_s}s)",
                        force=True,
                    )
                    await asyncio.sleep(poll_interval_s)
            else:
                # Pure real-time event listening mode (heartbeat every 10s so active_hours stays live)
                while True:
                    last_scan_at = utcnow().isoformat()
                    await _push_monitor_metrics(
                        f"实时监听中 · {len(online_workers)} 号在线 · 覆盖 {resolved_count}/{len(targets) or '全部'} 群 · 已扫 {scanned_messages} 条 · 命中 {hits} 次",
                        live_stage="monitoring",
                        force=True,
                    )
                    await asyncio.sleep(10)
        finally:
            for cli, h in registered_handlers:
                try:
                    cli.remove_event_handler(h)
                except Exception:
                    pass

    # Legacy single-account monitor kept as thin alias
    async def _exec_monitor(
        self, tenant_id: str, task_id: str, task_name: str, account_id: str, acc_handle: str, client, config: dict
    ) -> None:
        await self._exec_monitor_dynamic(tenant_id, task_id, task_name, "", config)

    # 2. Asset Group Message: Multi-account on-demand dispatch strictly matched to each group's holder accounts!
    async def _exec_asset_group_message_dynamic(
        self,
        tenant_id: str,
        task_id: str,
        task_name: str,
        group_name: str,
        config: dict,
        attachment_ids: list[str],
    ) -> None:
        agm = config.get("asset_group_message_config") or {}
        gmc = config.get("group_message_config") or {}

        interval_s = max(2, int(agm.get("account_interval_seconds") or 10))
        batch_size = max(1, int(agm.get("batch_size") or 5))
        batch_interval_s = max(2, int(agm.get("batch_interval_seconds") or 60))
        total_goal = max(1, int(agm.get("total_success_target") or 100))
        execution_mode = str(agm.get("execution_mode") or "goal")
        exclude_unsendable = bool(agm.get("exclude_unsendable", True))
        check_delay = max(0, int(agm.get("delivery_check_delay_seconds") or 0))
        network_strategy = str(agm.get("network_failure_strategy") or "rotate_known_healthy")
        auto_switch_network = network_strategy == "rotate_known_healthy"
        network_switch_limit = max(1, min(10, int(agm.get("network_switch_limit") or 3)))
        transient_retry_limit = max(1, min(10, int(agm.get("transient_retry_limit") or 3)))
        greeting_enabled = bool(gmc.get("greeting_enabled", False))
        greeting_text = str(gmc.get("greeting_text") or "").strip()
        greeting_delay = max(1, int(gmc.get("greeting_delay_seconds") or 5))
        template_mode = str(gmc.get("template_mode") or "rotation")
        templates = [str(x).strip() for x in (gmc.get("templates") or []) if str(x).strip()]
        if not templates and str(config.get("message") or "").strip():
            templates = [str(config["message"]).strip()]
        ai_prompt = str(gmc.get("ai_prompt") or "").strip()
        delivery_mode = str(gmc.get("delivery_mode") or "direct")
        win_start = str(gmc.get("active_window_start") or "")
        win_end = str(gmc.get("active_window_end") or "")

        # Resolve candidate accounts in the selected account groups
        g_ids = [str(x).strip() for x in (config.get("account_group_ids") or []) if str(x).strip()]
        async with saas_db.SessionLocal() as db:
            await set_tenant_context(db, tenant_id)
            g_names: list[str] = []
            if g_ids:
                ag_rows = (
                    await db.scalars(
                        select(AccountGroup).where(AccountGroup.tenant_id == tenant_id, AccountGroup.id.in_(g_ids))
                    )
                ).all()
                g_names = [g.name for g in ag_rows if g.name]
            elif group_name and group_name != "默认分组":
                g_names = [group_name]

            stmt = select(Account).where(Account.tenant_id == tenant_id, Account.status != "restricted")
            conds = []
            if g_ids:
                conds.append(Account.group_id.in_(g_ids))
            if g_names:
                conds.append(Account.group_name.in_(g_names))
            if conds:
                stmt = stmt.where(or_(*conds))
            scope_accounts = [
                a
                for a in (await db.scalars(stmt)).all()
                if telegram_pool.get_live_client(tenant_id, a.id) is not None
                or (a.session_cipher is not None and a.session_format in {"string", "sqlite_file"})
            ]
            acc_by_id = {a.id: a for a in scope_accounts}
            holders_by_key: dict[str, list[str]] = {}
            link_by_key: dict[str, str] = {}
            title_by_key: dict[str, str] = {}
            chat_id_by_key: dict[str, str] = {}
            if acc_by_id:
                jg_rows = (
                    await db.scalars(
                        select(AccountJoinedGroup).where(
                            AccountJoinedGroup.tenant_id == tenant_id,
                            AccountJoinedGroup.account_id.in_(list(acc_by_id.keys())),
                        )
                    )
                ).all()
                for j in jg_rows:
                    if exclude_unsendable and (j.permission or "可发言") != "可发言":
                        continue
                    lnk = (j.link or "").strip()
                    nk = _norm_group_key(lnk)
                    if not nk:
                        continue
                    link_by_key.setdefault(nk, lnk)
                    if j.title:
                        title_by_key.setdefault(nk, j.title)
                    if j.tg_chat_id:
                        chat_id_by_key.setdefault(nk, str(j.tg_chat_id))
                    lst = holders_by_key.setdefault(nk, [])
                    if j.account_id not in lst:
                        lst.append(j.account_id)

        targets = _extract_group_links(config)
        if not targets and bool(config.get("follow_entire_list")):
            targets = list(link_by_key.values())

        if not scope_accounts or not targets:
            reason = "所选账号分组内无可用会话账号" if not scope_accounts else "目标群池为空，请在「目标群池」勾选持有群或开启动态名单"
            await self._log(tenant_id, "warn", "TASK_STOPPED_EMPTY", f"任务「{task_name}」无法继续：{reason}")
            await self._update_task_progress(
                tenant_id, task_id,
                {
                    "done": 0, "confirmed": 0, "total": len(targets), "groups_total": len(targets),
                    "processed": 0, "failed": 0, "skipped": 0,
                    "live_stage": "paused", "live_message": reason,
                },
                status="paused",
            )
            return

        # Checkpoint Resume: load already-processed targets from PostgreSQL so Pause -> Start NEVER resets to 0 or double-sends!
        prior_state: dict[str, str] = {}
        prev_acc_sw = 0
        prev_net_sw = 0
        prev_photo_fb = 0
        async with saas_db.SessionLocal() as db:
            await set_tenant_context(db, tenant_id)
            prev_recs = (
                await db.scalars(
                    select(TaskRunRecord)
                    .where(TaskRunRecord.tenant_id == tenant_id, TaskRunRecord.task_id == task_id)
                    .order_by(TaskRunRecord.created_at.asc())
                )
            ).all()
            for r in prev_recs:
                rm = r.meta if isinstance(r.meta, dict) else {}
                prev_acc_sw += int(rm.get("account_switches") or 0)
                prev_net_sw += int(rm.get("network_switches") or 0)
                if rm.get("photo_text_fallback"):
                    prev_photo_fb += 1
                rk = _norm_group_key(r.target_ref)
                if not rk:
                    continue
                # Records interrupted mid-flight by pause/restart should be re-tried on resume
                if r.status == "running" or (r.keyword_or_action or "") in {"已暂停中断", "服务重启中断"}:
                    continue
                if r.status == "confirmed":
                    prior_state[rk] = "confirmed"
                elif r.status in {"success", "approved"}:
                    if prior_state.get(rk) != "confirmed":
                        prior_state[rk] = "success"
                elif r.status == "failed":
                    if prior_state.get(rk) not in {"confirmed", "success"}:
                        prior_state[rk] = "failed"
                elif r.status == "skipped":
                    if prior_state.get(rk) not in {"confirmed", "success", "failed"}:
                        prior_state[rk] = "skipped"

        files = await self._resolve_attachment_paths(tenant_id, attachment_ids)
        done = sum(1 for t in targets if prior_state.get(_norm_group_key(t)) in {"confirmed", "success"})
        confirmed = sum(1 for t in targets if prior_state.get(_norm_group_key(t)) == "confirmed")
        failed = sum(1 for t in targets if prior_state.get(_norm_group_key(t)) == "failed")
        skipped = sum(1 for t in targets if prior_state.get(_norm_group_key(t)) == "skipped")
        auto_account_switches = prev_acc_sw
        auto_network_switches = prev_net_sw
        photo_text_fallbacks = prev_photo_fb
        total = len(targets)
        remaining_targets = [t for t in targets if _norm_group_key(t) not in prior_state]
        already_processed = done + failed + skipped
        is_resume = already_processed > 0
        total_batches = max(1, (len(remaining_targets) + batch_size - 1) // batch_size) if remaining_targets else 1
        failed_connect_accs: set[str] = set()
        in_use_accs: set[str] = set()
        account_locks: dict[str, asyncio.Lock] = {}
        last_used_at: dict[str, float] = {}
        in_flight_groups: dict[str, str] = {}
        progress_lock = asyncio.Lock()
        loop_time = asyncio.get_event_loop().time
        cur_batch_num = 0

        if (execution_mode == "goal" and done >= total_goal) or not remaining_targets:
            await self._update_task_progress(
                tenant_id,
                task_id,
                {
                    "done": done,
                    "confirmed": confirmed,
                    "total": total,
                    "groups_total": total,
                    "processed": already_processed,
                    "failed": failed,
                    "skipped": skipped,
                    "auto_account_switches": auto_account_switches,
                    "auto_network_switches": auto_network_switches,
                    "photo_text_fallbacks": photo_text_fallbacks,
                    "live_stage": "completed",
                    "live_message": f"全部目标已处理完毕：成功 {done}（确认 {confirmed}），失败 {failed}，跳过 {skipped}",
                    "next_run_at": "",
                    "next_target": "",
                    "wait_reason": "",
                },
                status="completed",
            )
            return

        await self._log(
            tenant_id,
            "info",
            "TASK_RESUMED" if is_resume else "TASK_STARTED",
            (
                f"任务「{task_name}」断点续传恢复：已完成 {already_processed}/{total} 群（成功 {done} · 失败 {failed} · 跳过 {skipped}），继续并发处理剩余 {len(remaining_targets)} 群（{batch_size} 群/批）"
                if is_resume
                else f"任务「{task_name}」已启动：候选账号 {len(scope_accounts)} 个，目标群 {total} 个，每批并发 {batch_size} 群（批次间隔 {batch_interval_s}s，同号间隔 {interval_s}s）"
            ),
        )

        def _mk_metrics(
            stage: str,
            msg: str,
            cur_target: str = "",
            cur_acc: str = "",
            next_run_at: str = "",
            next_target: str = "",
            wait_reason: str = "",
        ) -> dict[str, Any]:
            active_n = len(in_flight_groups)
            active_accs_str = cur_acc
            if not active_accs_str and in_use_accs:
                active_accs_str = f"{len(in_use_accs)} 个号并发中"
            return {
                "done": done,
                "confirmed": confirmed,
                "total": total,
                "groups_total": total,
                "processed": done + failed + skipped,
                "failed": failed,
                "skipped": skipped,
                "auto_account_switches": auto_account_switches,
                "auto_network_switches": auto_network_switches,
                "photo_text_fallbacks": photo_text_fallbacks,
                "active_concurrency": active_n,
                "batch_size": batch_size,
                "batch_index": cur_batch_num,
                "batch_total": total_batches,
                "live_stage": stage,
                "live_message": msg,
                "current_target": cur_target,
                "current_account": active_accs_str,
                "next_run_at": next_run_at,
                "next_target": next_target,
                "wait_reason": wait_reason,
            }

        async def _push_progress(
            stage: str,
            msg: str,
            *,
            cur_target: str = "",
            cur_acc: str = "",
            next_run_at: str = "",
            next_target: str = "",
            wait_reason: str = "",
            status: str | None = None,
        ) -> None:
            async with progress_lock:
                await self._update_task_progress(
                    tenant_id,
                    task_id,
                    _mk_metrics(
                        stage,
                        msg,
                        cur_target=cur_target,
                        cur_acc=cur_acc,
                        next_run_at=next_run_at,
                        next_target=next_target,
                        wait_reason=wait_reason,
                    ),
                    status=status,
                )

        await _push_progress(
            "preparing",
            (
                f"断点续传：跳过已处理 {already_processed} 群，继续并发处理剩余 {len(remaining_targets)}/{total} 群（{batch_size} 群/批）"
                if is_resume
                else f"已就绪：候选账号 {len(scope_accounts)} 个，目标 {total} 群 · 并发 {batch_size} 群/批（共 {total_batches} 批）"
            ),
        )

        async def _process_one_target(global_idx: int, slot_idx: int, target: str) -> None:
            nonlocal done, confirmed, failed, skipped, auto_account_switches, auto_network_switches, photo_text_fallbacks
            # Tiny stagger so concurrent batch coroutines don't hammer Telegram/gateway in the exact same millisecond
            if slot_idx > 0:
                await asyncio.sleep(min(slot_idx * 0.35, 3.0))

            if execution_mode == "goal" and done >= total_goal:
                return

            nk = _norm_group_key(target)
            target_title = title_by_key.get(nk) or target
            now_t = loop_time()
            candidate_ids = [aid for aid in holders_by_key.get(nk, []) if aid not in failed_connect_accs]
            if not candidate_ids:
                skipped += 1
                await self._record(
                    tenant_id,
                    task_id,
                    record_type="message",
                    status="skipped",
                    target_ref=target,
                    target_name=target_title,
                    keyword_or_action="无可用持有号",
                    error_message="所选账号分组内无可用持有号（未加该群或持有号均受限/离线）",
                    meta={"followup": "本轮不再重试", "error_category": "no_candidate"},
                )
                await _push_progress(
                    "running",
                    f"第 {cur_batch_num}/{total_batches} 批并发中（{len(in_flight_groups)}/{batch_size}）：已跳过「{target_title}」（无可用持有号）",
                    cur_target=target_title,
                )
                return

            # Prefer idle + cooled-down + already-online holder accounts so parallel groups use DIFFERENT accounts!
            candidate_ids.sort(
                key=lambda aid: (
                    1 if aid in in_use_accs else 0,
                    1 if (now_t - last_used_at.get(aid, -9999.0)) < interval_s else 0,
                    0 if telegram_pool.get_live_client(tenant_id, aid) is not None else 1,
                    last_used_at.get(aid, 0.0),
                )
            )

            body_text = ""
            if template_mode == "ai" and ai_prompt:
                try:
                    async with saas_db.SessionLocal() as db:
                        await set_tenant_context(db, tenant_id)
                        body_text, _ = await generate_tenant_reply(
                            db, tenant_id, history=[{"role": "user", "content": f"目标群：{target_title}\n{ai_prompt}"}]
                        )
                except Exception:
                    body_text = templates[global_idx % len(templates)] if templates else ""
            elif templates:
                body_text = (
                    templates[global_idx % len(templates)]
                    .replace("{task_name}", task_name)
                    .replace("{group_name}", target_title)
                )

            if not body_text and not files:
                skipped += 1
                await self._record(
                    tenant_id,
                    task_id,
                    record_type="message",
                    status="skipped",
                    target_ref=target,
                    target_name=target_title,
                    keyword_or_action="跳过",
                    error_message="无发送文案或附件",
                    meta={"followup": "本轮不再重试"},
                )
                return

            first_acc = acc_by_id.get(candidate_ids[0])
            first_handle = (first_acc.handle or first_acc.display_name or first_acc.phone) if first_acc else ""
            live_rec_id = await self._record(
                tenant_id,
                task_id,
                record_type="message",
                status="running",
                account_id=first_acc.id if first_acc else None,
                account_handle=first_handle,
                target_ref=target,
                target_name=target_title,
                keyword_or_action="并发调度中",
                content=body_text[:400],
                meta={"followup": "执行中"},
            )

            in_flight_groups[target] = target_title
            sent_ok = False
            last_short_err = ""
            last_raw_err = ""
            last_category = ""
            last_followup = "本轮不再重试"
            used_acc_id = first_acc.id if first_acc else ""
            used_handle = first_handle
            prev_handle = ""
            local_acc_switches = 0
            local_net_switches = 0
            switched_node_label = ""
            used_photo_fallback = False
            synced_policy_label = ""
            stop_group_now = False

            try:
                for acc_pos, aid in enumerate(candidate_ids[:3]):
                    if stop_group_now or (execution_mode == "goal" and done >= total_goal):
                        break
                    acc = acc_by_id.get(aid)
                    if acc is None:
                        continue
                    if acc_pos > 0:
                        auto_account_switches += 1
                        local_acc_switches += 1
                    used_acc_id = acc.id
                    used_handle = acc.handle or acc.display_name or acc.phone

                    acc_lock = account_locks.setdefault(aid, asyncio.Lock())
                    in_use_accs.add(aid)
                    try:
                        async with acc_lock:
                            # Respect per-account interval strictly if this same account just sent to another group
                            elapsed = loop_time() - last_used_at.get(aid, -9999.0)
                            if last_used_at.get(aid) is not None and elapsed < interval_s:
                                rem_wait = max(1.0, interval_s - elapsed)
                                await self._update_record(
                                    tenant_id,
                                    live_rec_id,
                                    status="running",
                                    account_id=used_acc_id,
                                    account_handle=used_handle,
                                    keyword_or_action=f"同号冷却 {int(rem_wait)}s",
                                )
                                await asyncio.sleep(rem_wait)

                            stage_label = f"自动换号 → {used_handle}" if acc_pos > 0 else "调配上线中"
                            live_msg = (
                                f"第 {cur_batch_num}/{total_batches} 批并发中（{len(in_flight_groups)}/{batch_size} 群）：{prev_handle} {last_short_err or '异常'}，已自动换号至 {used_handle} → {target_title}"
                                if acc_pos > 0
                                else f"第 {cur_batch_num}/{total_batches} 批并发中（{len(in_flight_groups)}/{batch_size} 群）：调配 {used_handle} 上线 → {target_title}"
                            )
                            await self._update_record(
                                tenant_id,
                                live_rec_id,
                                status="running",
                                account_id=used_acc_id,
                                account_handle=used_handle,
                                keyword_or_action=stage_label,
                                meta={
                                    "followup": "自动换号重试中" if acc_pos > 0 else "执行中",
                                    "account_switches": local_acc_switches,
                                    "network_switches": local_net_switches,
                                },
                            )
                            await _push_progress("connecting", live_msg, cur_target=target_title, cur_acc=used_handle)

                            async def _on_conn_stage(st_tag: str, st_msg: str) -> None:
                                await self._update_record(
                                    tenant_id,
                                    live_rec_id,
                                    status="running",
                                    account_id=used_acc_id,
                                    account_handle=used_handle,
                                    keyword_or_action=st_tag,
                                )
                                await _push_progress(
                                    "connecting",
                                    f"第 {cur_batch_num}/{total_batches} 批并发中（{len(in_flight_groups)}/{batch_size} 群）：{st_msg}",
                                    cur_target=target_title,
                                    cur_acc=used_handle,
                                )

                            client, conn_err, conn_net_sw, conn_node_lbl = await self._ensure_account_online(
                                tenant_id,
                                acc.id,
                                task_name,
                                auto_switch_network=auto_switch_network,
                                max_network_switches=network_switch_limit,
                                transient_retry_limit=transient_retry_limit,
                                on_stage=_on_conn_stage,
                            )
                            if conn_net_sw > 0:
                                auto_network_switches += conn_net_sw
                                local_net_switches += conn_net_sw
                                if conn_node_lbl:
                                    switched_node_label = conn_node_lbl

                            if client is None:
                                failed_connect_accs.add(aid)
                                prev_handle = used_handle
                                last_short_err = (conn_err or {}).get("short") or "账号按需上线失败"
                                last_raw_err = (conn_err or {}).get("raw") or last_short_err
                                last_category = (conn_err or {}).get("category") or "network"
                                last_followup = "无更多可用号" if acc_pos + 1 >= len(candidate_ids[:3]) else "自动换号"
                                continue

                            send_net_failures = 0
                            send_switched_net = False
                            for send_try in range(1, transient_retry_limit + 1):
                                if execution_mode == "goal" and done >= total_goal:
                                    break
                                try:
                                    await self._update_record(
                                        tenant_id,
                                        live_rec_id,
                                        status="running",
                                        account_id=used_acc_id,
                                        account_handle=used_handle,
                                        keyword_or_action="自动换网后重发" if send_switched_net else ("正在重试发送" if send_try > 1 else "正在发送"),
                                    )
                                    await _push_progress(
                                        "sending",
                                        f"第 {cur_batch_num}/{total_batches} 批并发中（{len(in_flight_groups)}/{batch_size} 群）：{used_handle} → {target_title}"
                                        + (f"（已换网：{switched_node_label}）" if switched_node_label else ""),
                                        cur_target=target_title,
                                        cur_acc=used_handle,
                                    )

                                    sent_msg = None
                                    if delivery_mode == "direct" and greeting_enabled and greeting_text and not files:
                                        g_txt = greeting_text.replace("{task_name}", task_name).replace("{group_name}", target_title)
                                        sent_msg = await client.send_message(target, g_txt)
                                        g_wait = min(greeting_delay, 15)
                                        await self._update_record(
                                            tenant_id,
                                            live_rec_id,
                                            keyword_or_action=f"已发问候，{g_wait}s后替换正文",
                                        )
                                        await asyncio.sleep(g_wait)
                                        if body_text:
                                            await client.edit_message(target, sent_msg.id, body_text)
                                    elif files and not used_photo_fallback:
                                        try:
                                            sent_msg = await client.send_file(target, file=files[0], caption=body_text)
                                        except Exception as media_exc:
                                            m_raw = str(media_exc)
                                            m_simp = simplify_tg_error(m_raw)
                                            if m_simp["category"] == "media_forbidden" and body_text:
                                                used_photo_fallback = True
                                                photo_text_fallbacks += 1
                                                synced_lbl = await self._sync_detected_group_restriction(
                                                    tenant_id, target, target_title, m_raw, m_simp["category"], account_id=aid
                                                )
                                                if synced_lbl:
                                                    synced_policy_label = synced_lbl
                                                await self._update_record(
                                                    tenant_id,
                                                    live_rec_id,
                                                    keyword_or_action="禁图自动改发纯文字",
                                                )
                                                await _push_progress(
                                                    "sending",
                                                    f"第 {cur_batch_num}/{total_batches} 批并发中：{target_title} 禁止发图，已自动改发纯文字",
                                                    cur_target=target_title,
                                                    cur_acc=used_handle,
                                                )
                                                sent_msg = await client.send_message(target, body_text)
                                            else:
                                                raise
                                    else:
                                        sent_msg = await client.send_message(target, body_text)

                                    last_used_at[aid] = loop_time()
                                    done += 1
                                    sent_ok = True
                                    rec_status = "success"
                                    stage_tag = "禁图改纯文·已发送" if used_photo_fallback else "已发送"
                                    if check_delay > 0 and sent_msg is not None:
                                        await self._update_record(tenant_id, live_rec_id, keyword_or_action="送达核验中")
                                        await asyncio.sleep(min(check_delay, 10))
                                        try:
                                            chk = await client.get_messages(target, ids=sent_msg.id)
                                            if chk is not None:
                                                rec_status = "confirmed"
                                                confirmed += 1
                                                stage_tag = "禁图改纯文·已确认" if used_photo_fallback else "已确认送达"
                                        except Exception:
                                            pass

                                    followup_tags: list[str] = []
                                    if local_net_switches > 0:
                                        followup_tags.append(f"已自动换网({local_net_switches}次)")
                                    if local_acc_switches > 0:
                                        followup_tags.append(f"已自动换号({local_acc_switches}次)")
                                    if used_photo_fallback:
                                        followup_tags.append("禁图改纯文")
                                    followup_str = " · ".join(followup_tags) if followup_tags else ("已确认" if rec_status == "confirmed" else "已完成")

                                    sent_msg_id = getattr(sent_msg, "id", None)
                                    sent_msg_url = build_tg_message_url(target, sent_msg, chat_id_by_key.get(nk, ""))
                                    await self._update_record(
                                        tenant_id,
                                        live_rec_id,
                                        status=rec_status,
                                        account_id=used_acc_id,
                                        account_handle=used_handle,
                                        keyword_or_action=stage_tag,
                                        content=body_text[:400],
                                        error_message="",
                                        meta={
                                            "message_id": sent_msg_id,
                                            "message_url": sent_msg_url,
                                            "tg_chat_id": chat_id_by_key.get(nk, ""),
                                            "followup": followup_str,
                                            "account_switches": local_acc_switches,
                                            "network_switches": local_net_switches,
                                            "switched_node": switched_node_label,
                                            "photo_text_fallback": used_photo_fallback,
                                            "synced_group_policy": synced_policy_label,
                                        },
                                    )
                                    await self._log(tenant_id, "info", "GROUP_MSG_SENT", f"{used_handle} 已向 {target_title} 发送群消息")
                                    break
                                except FloodWaitError as exc:
                                    failed_connect_accs.add(aid)
                                    await self._mark_account_flood(tenant_id, aid, exc.seconds)
                                    prev_handle = used_handle
                                    last_short_err = f"账号触发频控冷却 ({exc.seconds}s)"
                                    last_raw_err = str(exc)
                                    last_category = "account_flood"
                                    last_followup = "已换号跳过" if acc_pos + 1 < len(candidate_ids[:3]) else "本轮不再重试"
                                    break
                                except ChatWriteForbiddenError as exc:
                                    raw_e = str(exc) or "ChatWriteForbidden"
                                    simp = simplify_tg_error(raw_e)
                                    last_short_err = simp["short"]
                                    last_raw_err = raw_e
                                    last_category = simp["category"]
                                    last_followup = simp["followup"]
                                    synced_lbl = await self._sync_detected_group_restriction(
                                        tenant_id, target, target_title, raw_e, simp["category"], account_id=aid
                                    )
                                    if synced_lbl:
                                        synced_policy_label = synced_lbl
                                    stop_group_now = True
                                    break
                                except Exception as exc:
                                    raw_e = str(exc)
                                    simp = simplify_tg_error(raw_e)
                                    last_short_err = simp["short"]
                                    last_raw_err = raw_e
                                    last_category = simp["category"]
                                    last_followup = simp["followup"]
                                    if simp["category"] in {"group_readonly", "media_forbidden", "slowmode", "content_error", "account_muted"} or "payment_required" in raw_e.lower():
                                        synced_lbl = await self._sync_detected_group_restriction(
                                            tenant_id, target, target_title, raw_e, simp["category"], account_id=aid
                                        )
                                        if synced_lbl:
                                            synced_policy_label = synced_lbl

                                    if simp["category"] == "network" and send_try < transient_retry_limit:
                                        send_net_failures += 1
                                        await asyncio.sleep(min(2 ** (send_try - 1), 6))
                                        if send_net_failures >= 2 and auto_switch_network and not send_switched_net:
                                            send_switched_net = True
                                            await self._update_record(
                                                tenant_id, live_rec_id, keyword_or_action="发送异常·自动换网中"
                                            )
                                            await _push_progress(
                                                "connecting",
                                                f"第 {cur_batch_num}/{total_batches} 批并发中：{used_handle} 网络超时，正在自动换网重连...",
                                                cur_target=target_title,
                                                cur_acc=used_handle,
                                            )
                                            async with saas_db.SessionLocal() as db:
                                                await set_tenant_context(db, tenant_id)
                                                acc_db = await db.get(Account, acc.id)
                                                if acc_db is not None:
                                                    rot = await telegram_pool.rotate_account_proxy_and_reconnect(
                                                        db,
                                                        tenant_id,
                                                        acc_db,
                                                        max_switches=network_switch_limit,
                                                        fast_dispatch=True,
                                                    )
                                                    if rot.get("ok"):
                                                        sw_n = int(rot.get("attempts") or 1)
                                                        auto_network_switches += sw_n
                                                        local_net_switches += sw_n
                                                        switched_node_label = str(rot.get("new_label") or "")
                                                        new_cli = telegram_pool.get_live_client(tenant_id, acc.id)
                                                        if new_cli is not None:
                                                            client = new_cli
                                                            continue
                                        continue

                                    if simp["category"] in {"group_readonly", "group_invalid", "slowmode", "content_error", "media_forbidden", "gateway_stopped"}:
                                        stop_group_now = True
                                        break

                                    prev_handle = used_handle
                                    if simp["category"] in {"account_banned", "account_auth", "account_flood"}:
                                        failed_connect_accs.add(aid)
                                    break
                    finally:
                        in_use_accs.discard(aid)

                    if sent_ok:
                        break

                if not sent_ok and not (execution_mode == "goal" and done >= total_goal):
                    failed += 1
                    fail_tags = [last_followup or "本轮不再重试"]
                    if local_acc_switches > 0:
                        fail_tags.insert(0, f"已尝试换号{local_acc_switches}次")
                    if local_net_switches > 0:
                        fail_tags.insert(0, f"已换网{local_net_switches}次")
                    await self._update_record(
                        tenant_id,
                        live_rec_id,
                        status="failed",
                        account_id=used_acc_id or None,
                        account_handle=used_handle,
                        keyword_or_action="发送失败",
                        error_message=last_short_err or "发送失败",
                        meta={
                            "raw_error": last_raw_err[:500],
                            "error_category": last_category,
                            "followup": " · ".join(fail_tags),
                            "account_switches": local_acc_switches,
                            "network_switches": local_net_switches,
                            "switched_node": switched_node_label,
                            "synced_group_policy": synced_policy_label,
                        },
                    )
                elif not sent_ok:
                    skipped += 1
                    await self._update_record(
                        tenant_id,
                        live_rec_id,
                        status="skipped",
                        account_id=used_acc_id or None,
                        account_handle=used_handle,
                        keyword_or_action="已达目标跳过",
                        error_message="已达成总目标成功条数，其余并发项自动终止",
                        meta={"followup": "任务达标结束"},
                    )
            finally:
                in_flight_groups.pop(target, None)
                await _push_progress(
                    "running",
                    f"第 {cur_batch_num}/{total_batches} 批并发中（剩余 {len(in_flight_groups)} 群）：已完成 {done + failed + skipped}/{total} 群（成功 {done} · 失败 {failed}）",
                    cur_target=target_title,
                )

        # Execute remaining unprocessed targets in TRUE concurrent batches of `batch_size`!
        rem_total = len(remaining_targets)
        for batch_start in range(0, rem_total, batch_size):
            if execution_mode == "goal" and done >= total_goal:
                break
            cur_batch_num = (batch_start // batch_size) + 1
            batch_targets = remaining_targets[batch_start : batch_start + batch_size]

            while win_start and win_end and not _in_active_window(win_start, win_end):
                next_check_iso = (utcnow() + timedelta(seconds=30)).isoformat()
                first_t_title = title_by_key.get(_norm_group_key(batch_targets[0])) or batch_targets[0]
                await _push_progress(
                    "waiting",
                    f"当前不在活跃时段 ({win_start}-{win_end})，等待进入时段自动执行第 {cur_batch_num}/{total_batches} 批",
                    next_run_at=next_check_iso,
                    next_target=f"第 {cur_batch_num} 批 {len(batch_targets)} 群（首个：{first_t_title}）",
                    wait_reason=f"等待活跃时段 ({win_start}-{win_end})",
                )
                await asyncio.sleep(30)

            # Pre-warm proxy routes for this batch's primary holder accounts in ONE single gateway reload!
            prewarm_pairs: list[tuple[str | None, str]] = []
            seen_prewarm_accs: set[str] = set()
            for bt in batch_targets:
                for aid in holders_by_key.get(_norm_group_key(bt), [])[:2]:
                    if aid in seen_prewarm_accs or aid in failed_connect_accs:
                        continue
                    if telegram_pool.get_live_client(tenant_id, aid) is not None:
                        continue
                    a_obj = acc_by_id.get(aid)
                    if a_obj and a_obj.proxy_id:
                        seen_prewarm_accs.add(aid)
                        prewarm_pairs.append((a_obj.proxy_id, a_obj.proxy_node_key or ""))
                        break
            if prewarm_pairs:
                await _push_progress(
                    "preparing",
                    f"第 {cur_batch_num}/{total_batches} 批（并发 {len(batch_targets)} 群）：正在一次性预热 {len(prewarm_pairs)} 条代理路由...",
                )
                try:
                    async with saas_db.SessionLocal() as db:
                        await set_tenant_context(db, tenant_id)
                        await prewarm_accounts_proxy_routes(db, tenant_id, prewarm_pairs)
                except Exception:
                    pass

            await _push_progress(
                "running",
                f"第 {cur_batch_num}/{total_batches} 批开始并发执行（同时推进 {len(batch_targets)} 个群）",
            )

            results = await asyncio.gather(
                *(
                    _process_one_target(already_processed + batch_start + slot_i, slot_i, tgt)
                    for slot_i, tgt in enumerate(batch_targets)
                ),
                return_exceptions=True,
            )
            for res in results:
                if isinstance(res, asyncio.CancelledError):
                    raise res
                if isinstance(res, Exception):
                    await self._log(tenant_id, "error", "TASK_BATCH_ERROR", f"并发批次执行异常：{res}")

            next_start = batch_start + batch_size
            if next_start < rem_total and not (execution_mode == "goal" and done >= total_goal):
                wait_s = max(2, batch_interval_s)
                next_batch = remaining_targets[next_start : next_start + batch_size]
                next_first_title = title_by_key.get(_norm_group_key(next_batch[0])) or next_batch[0]
                next_run_iso = (utcnow() + timedelta(seconds=wait_s)).isoformat()
                await _push_progress(
                    "cooldown",
                    f"第 {cur_batch_num}/{total_batches} 批完成（累计成功 {done} · 失败 {failed} · 跳过 {skipped}），批次冷却 {wait_s}s 后并发执行下批 {len(next_batch)} 群",
                    next_run_at=next_run_iso,
                    next_target=f"下批 {len(next_batch)} 群（首个：{next_first_title}）",
                    wait_reason=f"批次风控冷却（{batch_size} 群/批）",
                )
                await asyncio.sleep(wait_s)

        await _push_progress(
            "completed",
            f"执行完成：成功 {done}（确认 {confirmed}），失败 {failed}，跳过 {skipped}",
            status="completed",
        )
        await self._log(
            tenant_id,
            "info",
            "TASK_COMPLETED",
            f"任务「{task_name}」已完成：成功 {done}（确认 {confirmed}），失败 {failed}，跳过 {skipped}",
        )

    # Legacy single-account group message helper kept for compatibility
    async def _exec_group_message(
        self,
        tenant_id: str,
        task_id: str,
        task_name: str,
        account_id: str,
        acc_handle: str,
        client,
        config: dict,
        attachment_ids: list[str],
    ) -> None:
        targets = _extract_group_links(config)
        agm = config.get("asset_group_message_config") or {}
        gmc = config.get("group_message_config") or {}

        interval_s = max(2, int(agm.get("account_interval_seconds") or 10))
        check_delay = max(0, int(agm.get("delivery_check_delay_seconds") or 0))
        greeting_enabled = bool(gmc.get("greeting_enabled", False))
        greeting_text = str(gmc.get("greeting_text") or "").strip()
        greeting_delay = max(1, int(gmc.get("greeting_delay_seconds") or 5))
        template_mode = str(gmc.get("template_mode") or "rotation")
        templates = [str(x).strip() for x in (gmc.get("templates") or []) if str(x).strip()]
        if not templates and str(config.get("message") or "").strip():
            templates = [str(config["message"]).strip()]
        ai_prompt = str(gmc.get("ai_prompt") or "").strip()
        delivery_mode = str(gmc.get("delivery_mode") or "direct")
        win_start = str(gmc.get("active_window_start") or "")
        win_end = str(gmc.get("active_window_end") or "")

        files = await self._resolve_attachment_paths(tenant_id, attachment_ids)
        done = 0
        confirmed = 0
        failed = 0
        skipped = 0
        total = len(targets)

        for idx, target in enumerate(targets):
            if win_start and win_end and not _in_active_window(win_start, win_end):
                await asyncio.sleep(30)
            body_text = ""
            if template_mode == "ai" and ai_prompt:
                try:
                    async with saas_db.SessionLocal() as db:
                        await set_tenant_context(db, tenant_id)
                        body_text, _ = await generate_tenant_reply(
                            db, tenant_id, history=[{"role": "user", "content": f"目标群：{target}\n{ai_prompt}"}]
                        )
                except Exception:
                    body_text = templates[idx % len(templates)] if templates else ""
            elif templates:
                body_text = templates[idx % len(templates)].replace("{task_name}", task_name).replace("{group_name}", target)

            try:
                sent_msg = None
                if delivery_mode == "direct" and greeting_enabled and greeting_text and not files:
                    g_txt = greeting_text.replace("{task_name}", task_name).replace("{group_name}", target)
                    sent_msg = await client.send_message(target, g_txt)
                    await asyncio.sleep(min(greeting_delay, 15))
                    if body_text:
                        await client.edit_message(target, sent_msg.id, body_text)
                elif files:
                    sent_msg = await client.send_file(target, file=files[0], caption=body_text)
                elif body_text:
                    sent_msg = await client.send_message(target, body_text)
                else:
                    skipped += 1
                    await self._record(
                        tenant_id, task_id, record_type="message", status="skipped",
                        account_id=account_id, account_handle=acc_handle, target_ref=target,
                        error_message="无发送文案或附件",
                    )
                    continue

                done += 1
                rec_status = "success"
                if check_delay > 0 and sent_msg is not None:
                    await asyncio.sleep(min(check_delay, 10))
                    try:
                        chk = await client.get_messages(target, ids=sent_msg.id)
                        if chk is not None:
                            rec_status = "confirmed"
                            confirmed += 1
                    except Exception:
                        pass

                await self._record(
                    tenant_id, task_id, record_type="message", status=rec_status,
                    account_id=account_id, account_handle=acc_handle, target_ref=target,
                    keyword_or_action=delivery_mode, content=body_text[:400],
                    meta={"message_id": getattr(sent_msg, "id", None)},
                )
                await self._log(tenant_id, "info", "GROUP_MSG_SENT", f"{acc_handle} 已向 {target} 发送群消息")
            except FloodWaitError as exc:
                failed += 1
                await self._mark_account_flood(tenant_id, account_id, exc.seconds)
                await self._record(
                    tenant_id, task_id, record_type="message", status="failed",
                    account_id=account_id, account_handle=acc_handle, target_ref=target,
                    error_message=f"FLOOD_WAIT {exc.seconds}s",
                )
                await self._update_task_progress(
                    tenant_id, task_id,
                    {"done": done, "confirmed": confirmed, "total": total, "groups_total": total, "failed": failed, "skipped": skipped},
                    status="paused",
                )
                return
            except ChatWriteForbiddenError:
                failed += 1
                await self._record(
                    tenant_id, task_id, record_type="message", status="failed",
                    account_id=account_id, account_handle=acc_handle, target_ref=target,
                    error_message="目标群禁止发言 (ChatWriteForbidden)",
                )
            except Exception as exc:
                failed += 1
                await self._record(
                    tenant_id, task_id, record_type="message", status="failed",
                    account_id=account_id, account_handle=acc_handle, target_ref=target,
                    error_message=_localize_tg_error(str(exc)), meta={"raw_error": str(exc)[:400]},
                )
            await self._update_task_progress(
                tenant_id, task_id,
                {"done": done, "confirmed": confirmed, "total": total, "groups_total": total, "failed": failed, "skipped": skipped},
            )
            await asyncio.sleep(min(interval_s, 30))

        await self._update_task_progress(
            tenant_id, task_id,
            {"done": done, "confirmed": confirmed, "total": total, "groups_total": total, "failed": failed, "skipped": skipped},
            status="completed",
        )

    # 3. Active User Collect (Full multi-account engine: last_seen + activity + all 9 filters + once/recurring/continuous)
    async def _exec_collect_users_dynamic(
        self, tenant_id: str, task_id: str, task_name: str, group_name: str, config: dict
    ) -> None:
        targets = _extract_group_links(config)
        auc = config.get("active_user_collect_config") or {}
        collection_mode = str(auc.get("collection_mode") or "activity").strip()
        lookback_hours = max(1, int(auc.get("lookback_hours") or 24))
        min_msgs = max(1, int(auc.get("min_messages") or 3))
        sampled_per_user = max(1, min(10, int(auc.get("sampled_messages_per_user") or 3)))
        last_seen_hours = max(1, int(auc.get("last_seen_within_hours") or 24))
        exclude_bots = bool(auc.get("exclude_bots", 1))
        require_username = bool(auc.get("require_username", 0))
        only_premium = bool(auc.get("only_premium", 0))
        exclude_premium = bool(auc.get("exclude_premium", 0))
        exclude_existing_customers = bool(auc.get("exclude_existing_customers", 1))
        dedupe_pool = bool(auc.get("dedupe_pool", 1))
        lang_whitelist = [
            x.strip().lower()
            for x in re.split(r"[,，\s;]+", str(auc.get("language_whitelist") or ""))
            if x.strip()
        ]
        pool_tags = [
            x.strip()
            for x in re.split(r"[,，\r\n]+", str(auc.get("pool_tag") or ""))
            if x.strip()
        ]
        max_per_group = max(1, int(auc.get("max_users_per_group_per_run") or 200))
        max_total = max(0, int(auc.get("max_users_total") or 0))
        schedule_mode = str(auc.get("schedule_mode") or "continuous").strip()
        recurring_minutes = max(5, int(auc.get("recurring_minutes") or 360))
        selected_acc_ids = [str(x) for x in (config.get("account_ids") or []) if str(x).strip()]

        if not targets:
            await self._update_task_progress(
                tenant_id,
                task_id,
                {
                    "done": 0,
                    "skipped": 0,
                    "failed": 0,
                    "groups_total": 0,
                    "covered_groups": 0,
                    "live_stage": "paused",
                    "live_message": "未配置目标群，请先在「目标群」中添加至少 1 个群",
                },
                status="paused",
            )
            return

        started_at = utcnow()
        done = 0
        skipped = 0
        failed_groups = 0
        poll_rounds = 0
        scanned_groups = 0
        active_handles: list[str] = []

        def _fmt_elapsed() -> str:
            sec = max(0, int((utcnow() - started_at).total_seconds()))
            if sec < 60:
                return f"{sec}s"
            mins = sec // 60
            if mins < 60:
                return f"{mins}m"
            hrs, rem = divmod(mins, 60)
            return f"{hrs}h{rem}m" if rem else f"{hrs}h"

        async def _push_collect_metrics(
            live_msg: str,
            *,
            live_stage: str = "collecting",
            next_run_at: str = "",
            wait_reason: str = "",
            status_override: str | None = None,
        ) -> None:
            await self._update_task_progress(
                tenant_id,
                task_id,
                {
                    "done": done,
                    "hits": done,
                    "skipped": skipped,
                    "failed": failed_groups,
                    "total": max_total if max_total > 0 else max(len(targets), scanned_groups),
                    "groups_total": len(targets),
                    "covered_groups": len(targets),
                    "scanned_groups": scanned_groups,
                    "poll_rounds": poll_rounds,
                    "active_hours": _fmt_elapsed(),
                    "active_accounts": list(active_handles),
                    "live_stage": live_stage,
                    "live_message": live_msg,
                    "next_run_at": next_run_at,
                    "wait_reason": wait_reason,
                },
                status=status_override,
            )

        await _push_collect_metrics(f"正在调配采集账号上线（共 {len(targets)} 个目标群）...", live_stage="initializing")

        # 1) Verify explicitly selected execution accounts are present and online
        if not selected_acc_ids:
            msg = "未选择执行账号，请先在「执行账号」中至少勾选 1 个账号并上线后再启动"
            await self._log(tenant_id, "warn", "COLLECT_PREFLIGHT_FAILED", f"采集任务「{task_name}」已暂停：{msg}")
            await _push_collect_metrics(msg, live_stage="preflight_failed", status_override="paused")
            return

        async with saas_db.SessionLocal() as db:
            await set_tenant_context(db, tenant_id)
            cand_accounts = list(
                (
                    await db.scalars(
                        select(Account).where(Account.tenant_id == tenant_id, Account.id.in_(selected_acc_ids))
                    )
                ).all()
            )

        online_workers: list[tuple[str, str, Any]] = []
        offline_labels: list[str] = []
        for acc in cand_accounts:
            cli = telegram_pool.get_live_client(tenant_id, acc.id)
            is_live = False
            if cli is not None:
                try:
                    is_live = bool(cli.is_connected())
                except Exception:
                    is_live = True
            if is_live and cli is not None:
                online_workers.append((acc.id, acc.handle or acc.phone or acc.display_name, cli))
            else:
                offline_labels.append(acc.handle or acc.phone or acc.display_name or acc.id[:8])

        if not online_workers or offline_labels:
            if not online_workers:
                msg = f"所选执行账号均未在线（{'、'.join(offline_labels[:3]) or '无有效账号'}），请先在「执行账号」页上线后再启动"
            else:
                msg = f"部分已选执行账号离线（{'、'.join(offline_labels[:3])}），请先在「执行账号」页上线或取消勾选后再启动"
            await self._log(tenant_id, "warn", "COLLECT_PREFLIGHT_FAILED", f"采集任务「{task_name}」已暂停：{msg}")
            await _push_collect_metrics(msg, live_stage="preflight_failed", status_override="paused")
            return

        active_handles = [h for _, h, _ in online_workers]
        await self._log(
            tenant_id,
            "info",
            "TASK_STARTED",
            f"采集任务「{task_name}」已由 {', '.join(active_handles)} 启动（模式：{collection_mode}，调度：{schedule_mode}，目标 {len(targets)} 群）",
        )

        # Build dialogs index so tg://chat/... and already-joined groups resolve cleanly
        dialog_maps: dict[str, dict[str, Any]] = {}
        for acc_id, _, cli in online_workers:
            dmap: dict[str, Any] = {}
            try:
                dialogs = await asyncio.wait_for(cli.get_dialogs(limit=250), timeout=20)
                for d in dialogs:
                    ent = d.entity
                    if not (d.is_group or d.is_channel):
                        continue
                    un = str(getattr(ent, "username", "") or "").strip().lower()
                    if un:
                        dmap[f"u:{un}"] = ent
                    eid = int(getattr(ent, "id", 0) or 0)
                    did = int(getattr(d, "id", 0) or 0)
                    if eid:
                        dmap[f"id:{eid}"] = ent
                    if did:
                        dmap[f"id:{did}"] = ent
                        dmap[f"id:{abs(did)}"] = ent
            except Exception:
                pass
            dialog_maps[acc_id] = dmap

        # Pre-load existing CRM index for dedupe_pool & exclude_existing_customers
        existing_by_tgid: dict[str, str] = {}
        existing_by_handle: dict[str, str] = {}
        async with saas_db.SessionLocal() as db:
            await set_tenant_context(db, tenant_id)
            crm_rows = (
                await db.execute(
                    select(ContactCustomer.telegram_user_id, ContactCustomer.handle, ContactCustomer.kind).where(
                        ContactCustomer.tenant_id == tenant_id
                    )
                )
            ).all()
            for tgid, hdl, knd in crm_rows:
                if tgid:
                    existing_by_tgid[str(tgid).strip()] = str(knd or "contact")
                if hdl:
                    existing_by_handle[str(hdl).strip().lower()] = str(knd or "contact")

        def _detect_lang_match(user: Any, sample_texts: list[str]) -> tuple[bool, str]:
            lc = str(getattr(user, "lang_code", "") or "").strip().lower()
            if not lang_whitelist:
                return True, lc
            if lc and any(lc == w or lc.startswith(f"{w}-") or lc.startswith(f"{w}_") for w in lang_whitelist):
                return True, lc
            blob = " ".join(
                [
                    str(getattr(user, "first_name", "") or ""),
                    str(getattr(user, "last_name", "") or ""),
                    *sample_texts[:3],
                ]
            )
            if not blob.strip():
                return False, lc
            has_zh = bool(re.search(r"[\u4e00-\u9fff]", blob))
            has_ru = bool(re.search(r"[\u0400-\u04ff]", blob))
            has_ar = bool(re.search(r"[\u0600-\u06ff]", blob))
            has_ja = bool(re.search(r"[\u3040-\u30ff]", blob))
            has_ko = bool(re.search(r"[\uac00-\ud7af]", blob))
            has_en = bool(re.search(r"[A-Za-z]{3,}", blob)) and not has_zh and not has_ru
            guessed = (
                "zh" if has_zh else "ru" if has_ru else "ar" if has_ar else "ja" if has_ja else "ko" if has_ko else "en" if has_en else ""
            )
            ok = bool(guessed and any(guessed == w or w.startswith(guessed) for w in lang_whitelist))
            return ok, lc or guessed

        def _check_last_seen(user: Any, cutoff_dt: datetime) -> tuple[bool, str]:
            st = getattr(user, "status", None)
            sname = type(st).__name__ if st is not None else ""
            now_utc = datetime.now(timezone.utc)
            if sname == "UserStatusOnline":
                return True, now_utc.strftime("%Y-%m-%d %H:%M")
            if sname == "UserStatusOffline":
                wo = getattr(st, "was_online", None)
                if wo is None:
                    return False, ""
                wo_utc = wo.replace(tzinfo=timezone.utc) if wo.tzinfo is None else wo.astimezone(timezone.utc)
                return wo_utc >= cutoff_dt, wo_utc.strftime("%Y-%m-%d %H:%M")
            if sname == "UserStatusRecently":
                return last_seen_hours >= 24, "近期在线(1-3天)"
            if sname == "UserStatusLastWeek":
                return last_seen_hours >= 168, "一周内在线"
            if sname == "UserStatusLastMonth":
                return last_seen_hours >= 720, "一月内在线"
            return False, ""

        async def _save_collected_user(
            *,
            user: Any,
            acc_id: str,
            acc_handle: str,
            group_link: str,
            group_title: str,
            detail_note: str,
            last_seen_str: str = "",
            msg_cnt: int = 0,
            sample_texts: list[str] | None = None,
        ) -> bool:
            nonlocal done, skipped
            uid = int(getattr(user, "id", 0) or 0)
            if not uid or getattr(user, "deleted", False) or getattr(user, "is_self", False):
                return False
            if exclude_bots and getattr(user, "bot", False):
                skipped += 1
                return False
            uname = str(getattr(user, "username", "") or "").strip()
            if require_username and not uname:
                skipped += 1
                return False
            is_prem = bool(getattr(user, "premium", False))
            if only_premium and not is_prem:
                skipped += 1
                return False
            if exclude_premium and is_prem:
                skipped += 1
                return False
            lang_ok, detected_lang = _detect_lang_match(user, sample_texts or [])
            if not lang_ok:
                skipped += 1
                return False

            uid_str = str(uid)
            handle = f"@{uname}" if uname else f"id:{uid}"
            handle_low = handle.lower()
            prev_kind = existing_by_tgid.get(uid_str) or existing_by_handle.get(handle_low)

            if prev_kind == "customer" and exclude_existing_customers:
                skipped += 1
                return False
            if prev_kind is not None and dedupe_pool:
                if pool_tags:
                    try:
                        async with saas_db.SessionLocal() as db:
                            await set_tenant_context(db, tenant_id)
                            row = await db.scalar(
                                select(ContactCustomer).where(
                                    ContactCustomer.tenant_id == tenant_id,
                                    or_(
                                        ContactCustomer.telegram_user_id == uid_str,
                                        ContactCustomer.handle == handle,
                                    ),
                                )
                            )
                            if row is not None:
                                cur_tags = list(row.tags or [])
                                merged_t = list(dict.fromkeys([*cur_tags, *pool_tags]))
                                if merged_t != cur_tags:
                                    row.tags = merged_t
                                cur_grps = list(row.groups_seen or [])
                                if group_title and group_title not in cur_grps:
                                    row.groups_seen = [*cur_grps, group_title][:20]
                                if last_seen_str:
                                    row.last_seen_at = last_seen_str
                                await db.commit()
                    except Exception:
                        pass
                skipped += 1
                return False

            full_name = f"{getattr(user, 'first_name', '') or ''} {getattr(user, 'last_name', '') or ''}".strip() or uname or f"User_{uid}"
            phone_val = str(getattr(user, "phone", "") or "").strip()
            sample_preview = " | ".join(t[:80] for t in (sample_texts or [])[:sampled_per_user] if t.strip())
            notes_val = (f"{detail_note}" + (f" · 采样：{sample_preview}" if sample_preview else ""))[:500]

            async with saas_db.SessionLocal() as db:
                await set_tenant_context(db, tenant_id)
                db.add(
                    ContactCustomer(
                        tenant_id=tenant_id,
                        name=full_name[:110],
                        handle=handle[:78],
                        telegram_user_id=uid_str,
                        phone=phone_val[:45],
                        language_code=detected_lang[:30],
                        kind="contact",
                        stage="active",
                        source=f"用户采集 ({group_title[:45]})",
                        account_handle=acc_handle,
                        tags=list(pool_tags),
                        hit_count=max(1, msg_cnt),
                        groups_seen=[group_title] if group_title else [],
                        is_premium=is_prem,
                        last_seen_at=last_seen_str[:60],
                        notes=notes_val,
                    )
                )
                await db.commit()

            existing_by_tgid[uid_str] = "contact"
            existing_by_handle[handle_low] = "contact"
            done += 1

            await self._record(
                tenant_id,
                task_id,
                record_type="collect",
                status="success",
                account_id=acc_id,
                account_handle=acc_handle,
                target_ref=handle,
                target_name=full_name,
                keyword_or_action=group_title[:80] or group_link,
                content=detail_note + (" · Premium" if is_prem else "") + (f" · 标签:{','.join(pool_tags)}" if pool_tags else ""),
                meta={
                    "telegram_user_id": uid_str,
                    "message_count": msg_cnt,
                    "last_seen": last_seen_str,
                    "premium": is_prem,
                    "language": detected_lang,
                    "tags": pool_tags,
                },
            )
            return True

        async def _resolve_group_entity(raw_link: str, worker_idx: int) -> tuple[str, str, Any, Any, str]:
            nk = normalize_tg_group_key(raw_link)
            for acc_id, acc_handle, cli in online_workers:
                dm = dialog_maps.get(acc_id) or {}
                if nk.startswith("u:") and nk in dm:
                    ent = dm[nk]
                    return acc_id, acc_handle, cli, ent, str(getattr(ent, "title", "") or getattr(ent, "username", "") or raw_link)
                if nk.startswith("chat:"):
                    cid = nk[5:].lstrip("-")
                    bare = cid[3:] if cid.startswith("100") and len(cid) > 6 else cid
                    ent = dm.get(f"id:{nk[5:]}") or dm.get(f"id:{cid}") or dm.get(f"id:{bare}")
                    if ent is not None:
                        return acc_id, acc_handle, cli, ent, str(getattr(ent, "title", "") or raw_link)
            acc_id, acc_handle, cli = online_workers[worker_idx % len(online_workers)]
            lookup = nk[2:] if nk.startswith("u:") else raw_link.lstrip("@").strip()
            ent = await asyncio.wait_for(cli.get_entity(lookup), timeout=15)
            return acc_id, acc_handle, cli, ent, str(getattr(ent, "title", "") or getattr(ent, "username", "") or raw_link)

        async def _run_one_full_scan_round() -> bool:
            nonlocal poll_rounds, scanned_groups, failed_groups
            poll_rounds += 1
            round_scanned = 0
            cutoff_last_seen = datetime.now(timezone.utc) - timedelta(hours=last_seen_hours)
            cutoff_activity = datetime.now(timezone.utc) - timedelta(hours=lookback_hours)

            for idx, raw_group in enumerate(targets):
                if max_total > 0 and done >= max_total:
                    return True
                try:
                    acc_id, acc_handle, cli, ent, g_title = await _resolve_group_entity(raw_group, idx)
                except Exception as exc:
                    failed_groups += 1
                    await self._record(
                        tenant_id,
                        task_id,
                        record_type="collect",
                        status="failed",
                        account_id=online_workers[0][0],
                        account_handle=online_workers[0][1],
                        target_ref=raw_group,
                        target_name=raw_group,
                        keyword_or_action="解析群失败",
                        error_message=simplify_tg_error(str(exc))["short"],
                        meta={"raw_error": str(exc)[:300]},
                    )
                    continue

                if bool(getattr(ent, "broadcast", False)) and not bool(getattr(ent, "megagroup", False)):
                    await self._record(
                        tenant_id,
                        task_id,
                        record_type="collect",
                        status="skipped",
                        account_id=acc_id,
                        account_handle=acc_handle,
                        target_ref=raw_group,
                        target_name=g_title,
                        keyword_or_action="广播频道跳过",
                        error_message="该目标为广播频道，无法采集群成员",
                    )
                    continue

                await _push_collect_metrics(
                    f"第 {poll_rounds} 轮采集中（{idx + 1}/{len(targets)} 群 · {g_title[:18]}）· 已入池 {done} 人 · 去重/过滤 {skipped} 人",
                    live_stage="collecting",
                )

                grp_added = 0
                if collection_mode == "last_seen":
                    fallback_to_msgs = False
                    try:
                        scan_cap = max(400, max_per_group * 4)
                        async for member in cli.iter_participants(ent, limit=scan_cap):
                            if grp_added >= max_per_group or (max_total > 0 and done >= max_total):
                                break
                            ok_seen, seen_label = _check_last_seen(member, cutoff_last_seen)
                            if not ok_seen:
                                continue
                            saved = await _save_collected_user(
                                user=member,
                                acc_id=acc_id,
                                acc_handle=acc_handle,
                                group_link=raw_group,
                                group_title=g_title,
                                detail_note=f"最近上线：{seen_label}",
                                last_seen_str=seen_label,
                            )
                            if saved:
                                grp_added += 1
                    except FloodWaitError as fwe:
                        wait_s = min(max(3, int(getattr(fwe, "seconds", 10) or 10)), 30)
                        await asyncio.sleep(wait_s)
                    except Exception:
                        fallback_to_msgs = True

                    if fallback_to_msgs:
                        seen_senders: dict[int, Any] = {}
                        try:
                            async for msg in cli.iter_messages(ent, limit=400):
                                snd = await msg.get_sender()
                                suid = int(getattr(snd, "id", 0) or 0)
                                if suid and suid not in seen_senders:
                                    seen_senders[suid] = snd
                        except Exception as exc:
                            failed_groups += 1
                            await self._record(
                                tenant_id,
                                task_id,
                                record_type="collect",
                                status="failed",
                                account_id=acc_id,
                                account_handle=acc_handle,
                                target_ref=raw_group,
                                target_name=g_title,
                                keyword_or_action="采集失败",
                                error_message=simplify_tg_error(str(exc))["short"],
                            )
                            continue
                        for snd in seen_senders.values():
                            if grp_added >= max_per_group or (max_total > 0 and done >= max_total):
                                break
                            ok_seen, seen_label = _check_last_seen(snd, cutoff_last_seen)
                            if not ok_seen:
                                continue
                            saved = await _save_collected_user(
                                user=snd,
                                acc_id=acc_id,
                                acc_handle=acc_handle,
                                group_link=raw_group,
                                group_title=g_title,
                                detail_note=f"隐藏成员表改扫发言 · 上线：{seen_label}",
                                last_seen_str=seen_label,
                            )
                            if saved:
                                grp_added += 1
                else:
                    msg_counts: dict[int, int] = {}
                    senders: dict[int, Any] = {}
                    samples: dict[int, list[str]] = {}
                    try:
                        msg_scan_cap = min(1500, max(300, max_per_group * 5))
                        async for msg in cli.iter_messages(ent, limit=msg_scan_cap):
                            m_dt = getattr(msg, "date", None)
                            if m_dt is not None:
                                m_utc = m_dt.replace(tzinfo=timezone.utc) if m_dt.tzinfo is None else m_dt.astimezone(timezone.utc)
                                if m_utc < cutoff_activity:
                                    break
                            snd = await msg.get_sender()
                            suid = int(getattr(snd, "id", 0) or 0)
                            if not suid:
                                continue
                            msg_counts[suid] = msg_counts.get(suid, 0) + 1
                            senders[suid] = snd
                            txt = (getattr(msg, "raw_text", None) or "").strip()
                            if txt:
                                lst = samples.setdefault(suid, [])
                                if len(lst) < sampled_per_user:
                                    lst.append(txt[:100])
                    except FloodWaitError as fwe:
                        wait_s = min(max(3, int(getattr(fwe, "seconds", 10) or 10)), 30)
                        await asyncio.sleep(wait_s)
                    except Exception as exc:
                        failed_groups += 1
                        await self._record(
                            tenant_id,
                            task_id,
                            record_type="collect",
                            status="failed",
                            account_id=acc_id,
                            account_handle=acc_handle,
                            target_ref=raw_group,
                            target_name=g_title,
                            keyword_or_action="采集失败",
                            error_message=simplify_tg_error(str(exc))["short"],
                        )
                        continue

                    for suid, cnt in sorted(msg_counts.items(), key=lambda kv: kv[1], reverse=True):
                        if grp_added >= max_per_group or (max_total > 0 and done >= max_total):
                            break
                        if cnt < min_msgs:
                            continue
                        snd = senders[suid]
                        _, seen_label = _check_last_seen(snd, cutoff_last_seen)
                        saved = await _save_collected_user(
                            user=snd,
                            acc_id=acc_id,
                            acc_handle=acc_handle,
                            group_link=raw_group,
                            group_title=g_title,
                            detail_note=f"{lookback_hours}h 内发言 {cnt} 条",
                            last_seen_str=seen_label,
                            msg_cnt=cnt,
                            sample_texts=samples.get(suid, []),
                        )
                        if saved:
                            grp_added += 1

                round_scanned += 1
                scanned_groups = max(scanned_groups, round_scanned)
                await _push_collect_metrics(
                    f"第 {poll_rounds} 轮完成「{g_title[:16]}」（本群 +{grp_added} 人 · 累计入池 {done} 人）",
                    live_stage="collecting",
                )
                await asyncio.sleep(0.5)

            return bool(max_total > 0 and done >= max_total)

        # 2) Schedule loop: once | recurring | continuous
        while True:
            reached_cap = await _run_one_full_scan_round()
            if reached_cap:
                await _push_collect_metrics(
                    f"已达到全任务采集上限（共入池 {done} 人 · 过滤/去重 {skipped} 人），任务自动完成",
                    live_stage="completed",
                    status_override="completed",
                )
                return
            if schedule_mode == "once":
                await _push_collect_metrics(
                    f"单次采集完成：扫描 {len(targets)} 群，累计入池 {done} 人（去重/过滤 {skipped} 人）",
                    live_stage="completed",
                    status_override="completed",
                )
                return
            wait_sec = 300 if schedule_mode == "continuous" else recurring_minutes * 60
            next_at = (utcnow() + timedelta(seconds=wait_sec)).isoformat()
            reason = "持续监听下轮增量扫描 (5分钟)" if schedule_mode == "continuous" else f"周期定时采集间隔 ({recurring_minutes} 分钟)"
            await _push_collect_metrics(
                f"第 {poll_rounds} 轮采集完成（累计入池 {done} 人 · 去重/过滤 {skipped} 人），等待下轮增量扫描...",
                live_stage="waiting",
                next_run_at=next_at,
                wait_reason=reason,
            )
            await asyncio.sleep(wait_sec)

    # Legacy alias
    async def _exec_collect_users(
        self, tenant_id: str, task_id: str, account_id: str, acc_handle: str, client, config: dict
    ) -> None:
        await self._exec_collect_users_dynamic(tenant_id, task_id, "", "", config)

    # 4. Bulk Join Groups (Multi-account concurrent batch engine with live progress, failover, countdown & asset sync)
    async def _exec_bulk_join_dynamic(
        self,
        tenant_id: str,
        task_id: str,
        task_name: str,
        group_name: str,
        config: dict,
    ) -> None:
        targets = _extract_group_links(config)
        per_group_goal = max(1, int(config.get("target_accounts_per_group") or 1))
        interval_s = max(2, int(config.get("join_interval_seconds") or 30))
        max_conc = max(1, min(20, int(config.get("max_concurrent_accounts") or 3)))
        enable_rotation = bool(config.get("enable_account_rotation", True))
        g_ids = [str(x).strip() for x in (config.get("account_group_ids") or []) if str(x).strip()]

        async with saas_db.SessionLocal() as db:
            await set_tenant_context(db, tenant_id)
            g_names: list[str] = []
            if g_ids:
                ag_rows = (
                    await db.scalars(
                        select(AccountGroup).where(AccountGroup.tenant_id == tenant_id, AccountGroup.id.in_(g_ids))
                    )
                ).all()
                g_names = [g.name for g in ag_rows if g.name]
            elif group_name and group_name != "默认分组":
                g_names = [group_name]

            stmt = select(Account).where(Account.tenant_id == tenant_id, Account.status != "restricted")
            conds = []
            if g_ids:
                conds.append(Account.group_id.in_(g_ids))
            if g_names:
                conds.append(Account.group_name.in_(g_names))
            if conds:
                stmt = stmt.where(or_(*conds))
            scope_accounts = [
                a
                for a in (await db.scalars(stmt)).all()
                if telegram_pool.get_live_client(tenant_id, a.id) is not None
                or (a.session_cipher is not None and a.session_format in {"string", "sqlite_file"})
            ]
            acc_by_id = {a.id: a for a in scope_accounts}

            # Load existing group holdings so we skip accounts already in target groups
            existing_holders_by_key: dict[str, set[str]] = {}
            title_by_key: dict[str, str] = {}
            if acc_by_id:
                jg_rows = (
                    await db.scalars(
                        select(AccountJoinedGroup).where(
                            AccountJoinedGroup.tenant_id == tenant_id,
                            AccountJoinedGroup.account_id.in_(list(acc_by_id.keys())),
                        )
                    )
                ).all()
                for j in jg_rows:
                    nk = _norm_group_key(j.link)
                    if not nk:
                        continue
                    existing_holders_by_key.setdefault(nk, set()).add(j.account_id)
                    if j.title:
                        title_by_key.setdefault(nk, j.title)

            # Enrich titles from TgResource
            res_rows = (
                await db.execute(select(TgResource.link, TgResource.title).where(TgResource.tenant_id == tenant_id))
            ).all()
            for rlink, rtitle in res_rows:
                nk = _norm_group_key(rlink)
                if nk and rtitle:
                    title_by_key.setdefault(nk, rtitle)

            # Checkpoint resume from existing TaskRunRecord
            prev_recs = (
                await db.scalars(
                    select(TaskRunRecord)
                    .where(TaskRunRecord.tenant_id == tenant_id, TaskRunRecord.task_id == task_id)
                    .order_by(TaskRunRecord.created_at.asc())
                )
            ).all()

        if not scope_accounts or not targets:
            reason = "所选账号分组内无可用会话账号" if not scope_accounts else "目标群列表为空，请先在「目标群」选择或导入目标群"
            await self._log(tenant_id, "warn", "BULK_JOIN_EMPTY", f"任务「{task_name}」无法继续：{reason}")
            await self._update_task_progress(
                tenant_id,
                task_id,
                {
                    "done": 0, "confirmed": 0, "total": len(targets), "groups_total": len(targets),
                    "processed": 0, "failed": 0, "skipped": 0, "pending_approval": 0,
                    "live_stage": "paused", "live_message": reason,
                },
                status="paused",
            )
            return

        # Reconstruct checkpoint per target group
        prior_state: dict[str, str] = {}
        prev_acc_sw = 0
        prev_net_sw = 0
        for r in prev_recs:
            rm = r.meta if isinstance(r.meta, dict) else {}
            prev_acc_sw += int(rm.get("account_switches") or 0)
            prev_net_sw += int(rm.get("network_switches") or 0)
            rk = _norm_group_key(r.target_ref)
            if not rk:
                continue
            if r.status == "running" or (r.keyword_or_action or "") in {"已暂停中断", "服务重启中断"}:
                continue
            if r.status in {"confirmed", "success"}:
                prior_state[rk] = "success"
            elif r.status == "manual_verify" and prior_state.get(rk) != "success":
                prior_state[rk] = "manual_verify"
            elif r.status == "pending_review" and prior_state.get(rk) not in {"success", "manual_verify"}:
                prior_state[rk] = "pending_review"
            elif r.status == "skipped" and prior_state.get(rk) not in {"success", "manual_verify", "pending_review"}:
                prior_state[rk] = "skipped"
            elif r.status == "failed" and prior_state.get(rk) not in {"success", "manual_verify", "pending_review", "skipped"}:
                prior_state[rk] = "failed"

        total = len(targets)
        done = sum(1 for t in targets if prior_state.get(_norm_group_key(t)) == "success")
        manual_verify = sum(1 for t in targets if prior_state.get(_norm_group_key(t)) == "manual_verify")
        pending_approval = sum(1 for t in targets if prior_state.get(_norm_group_key(t)) == "pending_review")
        failed = sum(1 for t in targets if prior_state.get(_norm_group_key(t)) == "failed")
        skipped = sum(1 for t in targets if prior_state.get(_norm_group_key(t)) == "skipped")
        auto_account_switches = prev_acc_sw
        auto_network_switches = prev_net_sw
        remaining_targets = [t for t in targets if _norm_group_key(t) not in prior_state]
        already_processed = done + manual_verify + pending_approval + failed + skipped
        is_resume = already_processed > 0
        batch_size = min(max_conc, max(1, len(scope_accounts)))
        total_batches = max(1, (len(remaining_targets) + batch_size - 1) // batch_size) if remaining_targets else 1

        failed_accs: set[str] = set()
        in_use_accs: set[str] = set()
        account_locks: dict[str, asyncio.Lock] = {}
        last_used_at: dict[str, float] = {}
        in_flight_groups: dict[str, str] = {}
        progress_lock = asyncio.Lock()
        loop_time = asyncio.get_event_loop().time
        cur_batch_num = 0

        def _mk_metrics(
            stage: str,
            msg: str,
            cur_target: str = "",
            cur_acc: str = "",
            next_run_at: str = "",
            next_target: str = "",
            wait_reason: str = "",
        ) -> dict[str, Any]:
            return {
                "done": done,
                "confirmed": done,
                "manual_verify": manual_verify,
                "pending_approval": pending_approval,
                "total": total,
                "groups_total": total,
                "processed": done + manual_verify + pending_approval + failed + skipped,
                "failed": failed,
                "skipped": skipped,
                "auto_account_switches": auto_account_switches,
                "auto_network_switches": auto_network_switches,
                "active_concurrency": len(in_flight_groups),
                "batch_size": batch_size,
                "batch_index": cur_batch_num,
                "batch_total": total_batches,
                "live_stage": stage,
                "live_message": msg,
                "current_target": cur_target,
                "current_account": cur_acc or (f"{len(in_use_accs)} 个号并发中" if in_use_accs else ""),
                "next_run_at": next_run_at,
                "next_target": next_target,
                "wait_reason": wait_reason,
            }

        async def _push_progress(
            stage: str,
            msg: str,
            *,
            cur_target: str = "",
            cur_acc: str = "",
            next_run_at: str = "",
            next_target: str = "",
            wait_reason: str = "",
            status: str | None = None,
        ) -> None:
            async with progress_lock:
                await self._update_task_progress(
                    tenant_id,
                    task_id,
                    _mk_metrics(
                        stage, msg, cur_target=cur_target, cur_acc=cur_acc,
                        next_run_at=next_run_at, next_target=next_target, wait_reason=wait_reason,
                    ),
                    status=status,
                )

        if not remaining_targets:
            await _push_progress(
                "completed",
                f"全部 {total} 个目标群已处理完毕：成功加群 {done} · 待审核 {pending_approval} · 跳过 {skipped} · 失败 {failed}",
                status="completed",
            )
            return

        await self._log(
            tenant_id,
            "info",
            "TASK_RESUMED" if is_resume else "TASK_STARTED",
            (
                f"批量加群「{task_name}」断点续传：已处理 {already_processed}/{total} 群，继续并发处理剩余 {len(remaining_targets)} 群（并发 {batch_size}）"
                if is_resume
                else f"批量加群「{task_name}」已启动：候选账号 {len(scope_accounts)} 个，目标 {total} 群，每群目标 {per_group_goal} 号，并发 {batch_size}"
            ),
        )
        await _push_progress(
            "preparing",
            (
                f"断点续传：跳过已处理 {already_processed} 群，继续并发加群剩余 {len(remaining_targets)}/{total} 群（并发 {batch_size}）"
                if is_resume
                else f"已就绪：候选账号 {len(scope_accounts)} 个，目标 {total} 群 · 并发 {batch_size} 群/批（共 {total_batches} 批）"
            ),
        )

        async def _persist_joined_asset(
            account_id: str, link: str, title: str, entity: Any = None, *, permission: str = "可发言"
        ) -> None:
            nk = _norm_group_key(link)
            existing_holders_by_key.setdefault(nk, set()).add(account_id)
            tg_cid = str(getattr(entity, "id", "") or "") if entity is not None else ""
            real_title = str(getattr(entity, "title", "") or title or link)[:190]
            mem_cnt = int(getattr(entity, "participants_count", 0) or 0) if entity is not None else 0
            try:
                async with saas_db.SessionLocal() as db:
                    await set_tenant_context(db, tenant_id)
                    rows = (
                        await db.scalars(
                            select(AccountJoinedGroup).where(
                                AccountJoinedGroup.tenant_id == tenant_id,
                                AccountJoinedGroup.account_id == account_id,
                            )
                        )
                    ).all()
                    hit = next((x for x in rows if _norm_group_key(x.link) == nk), None)
                    canon_link = canonicalize_tg_group_link(link) or link
                    if hit is None:
                        db.add(
                            AccountJoinedGroup(
                                tenant_id=tenant_id,
                                account_id=account_id,
                                tg_chat_id=tg_cid,
                                title=real_title,
                                link=canon_link[:250],
                                member_count=mem_cnt,
                                permission=permission,
                            )
                        )
                        acc_row = await db.get(Account, account_id)
                        if acc_row is not None:
                            acc_row.joined_group_count = int(acc_row.joined_group_count or 0) + 1
                    else:
                        hit.link = canon_link[:250]
                        if real_title:
                            hit.title = real_title
                        if mem_cnt > 0:
                            hit.member_count = mem_cnt
                        hit.permission = permission
                    await db.commit()
            except Exception:
                pass

        async def _join_one_group(slot_idx: int, link: str) -> None:
            nonlocal done, manual_verify, pending_approval, failed, skipped, auto_account_switches, auto_network_switches
            if slot_idx > 0:
                await asyncio.sleep(min(slot_idx * 0.4, 3.0))

            nk = _norm_group_key(link)
            target_title = title_by_key.get(nk) or link
            already_holders = existing_holders_by_key.get(nk, set())
            needed = max(0, per_group_goal - len(already_holders))

            if needed <= 0:
                skipped += 1
                await self._record(
                    tenant_id,
                    task_id,
                    record_type="join",
                    status="skipped",
                    target_ref=link,
                    target_name=target_title,
                    keyword_or_action="已达目标覆盖",
                    content=f"已有 {len(already_holders)}/{per_group_goal} 个号在群内，无需重复加群",
                    meta={"followup": "已在群内跳过"},
                )
                await _push_progress(
                    "running",
                    f"第 {cur_batch_num}/{total_batches} 批：跳过「{target_title}」（已有 {len(already_holders)}/{per_group_goal} 号在群）",
                    cur_target=target_title,
                )
                return

            now_t = loop_time()
            cand_accs = [
                a.id
                for a in scope_accounts
                if a.id not in already_holders and a.id not in failed_accs
            ]
            cand_accs.sort(
                key=lambda aid: (
                    1 if aid in in_use_accs else 0,
                    1 if (now_t - last_used_at.get(aid, -9999.0)) < interval_s else 0,
                    0 if telegram_pool.get_live_client(tenant_id, aid) is not None else 1,
                    last_used_at.get(aid, 0.0),
                )
            )
            if not cand_accs:
                skipped += 1
                await self._record(
                    tenant_id,
                    task_id,
                    record_type="join",
                    status="skipped",
                    target_ref=link,
                    target_name=target_title,
                    keyword_or_action="无可用加群号",
                    error_message="所选分组内无更多未入群且可用的账号",
                    meta={"followup": "本轮不再重试"},
                )
                return

            first_acc = acc_by_id.get(cand_accs[0])
            first_handle = (first_acc.handle or first_acc.display_name or first_acc.phone) if first_acc else ""
            live_rec_id = await self._record(
                tenant_id,
                task_id,
                record_type="join",
                status="running",
                account_id=first_acc.id if first_acc else None,
                account_handle=first_handle,
                target_ref=link,
                target_name=target_title,
                keyword_or_action="并发加群调度中",
                meta={"followup": "加群中"},
            )
            in_flight_groups[link] = target_title

            joined_in_this_group = 0
            requested_approval = False
            manual_verify_conv_id = ""
            manual_verify_reason = ""
            joined_readonly_reason = ""
            synced_join_policy = ""
            local_acc_switches = 0
            local_net_switches = 0
            switched_node_label = ""
            last_short_err = ""
            last_raw_err = ""
            last_followup = "本轮不再重试"
            used_acc_id = first_acc.id if first_acc else ""
            used_handle = first_handle
            max_tries = min(len(cand_accs), max(needed + 2, 3) if enable_rotation else needed)

            try:
                for try_pos, aid in enumerate(cand_accs[:max_tries]):
                    if joined_in_this_group >= needed:
                        break
                    acc = acc_by_id.get(aid)
                    if acc is None:
                        continue
                    if try_pos > 0 and joined_in_this_group == 0:
                        auto_account_switches += 1
                        local_acc_switches += 1
                    used_acc_id = acc.id
                    used_handle = acc.handle or acc.display_name or acc.phone

                    acc_lock = account_locks.setdefault(aid, asyncio.Lock())
                    in_use_accs.add(aid)
                    try:
                        async with acc_lock:
                            elapsed = loop_time() - last_used_at.get(aid, -9999.0)
                            if last_used_at.get(aid) is not None and elapsed < interval_s:
                                rem_w = max(1.0, interval_s - elapsed)
                                await self._update_record(
                                    tenant_id, live_rec_id, status="running",
                                    account_id=used_acc_id, account_handle=used_handle,
                                    keyword_or_action=f"同号冷却 {int(rem_w)}s",
                                )
                                await asyncio.sleep(rem_w)

                            await self._update_record(
                                tenant_id, live_rec_id, status="running",
                                account_id=used_acc_id, account_handle=used_handle,
                                keyword_or_action="自动换号加群" if (try_pos > 0 and joined_in_this_group == 0) else "调配上线中",
                            )
                            await _push_progress(
                                "connecting",
                                f"第 {cur_batch_num}/{total_batches} 批并发中（{len(in_flight_groups)}/{batch_size}）：调配 {used_handle} 加入「{target_title}」",
                                cur_target=target_title, cur_acc=used_handle,
                            )

                            async def _on_st(st_tag: str, st_msg: str) -> None:
                                await self._update_record(tenant_id, live_rec_id, keyword_or_action=st_tag)
                                await _push_progress(
                                    "connecting",
                                    f"第 {cur_batch_num}/{total_batches} 批并发中：{st_msg}",
                                    cur_target=target_title, cur_acc=used_handle,
                                )

                            client, conn_err, conn_net_sw, conn_node_lbl = await self._ensure_account_online(
                                tenant_id, acc.id, task_name,
                                auto_switch_network=True, max_network_switches=3, transient_retry_limit=2,
                                on_stage=_on_st,
                            )
                            if conn_net_sw > 0:
                                auto_network_switches += conn_net_sw
                                local_net_switches += conn_net_sw
                                if conn_node_lbl:
                                    switched_node_label = conn_node_lbl

                            if client is None:
                                failed_accs.add(aid)
                                last_short_err = (conn_err or {}).get("short") or "账号按需上线失败"
                                last_raw_err = (conn_err or {}).get("raw") or last_short_err
                                continue

                            try:
                                await self._update_record(tenant_id, live_rec_id, keyword_or_action="正在执行加群")
                                await _push_progress(
                                    "joining",
                                    f"第 {cur_batch_num}/{total_batches} 批并发中（{len(in_flight_groups)}/{batch_size}）：{used_handle} 正在加入「{target_title}」",
                                    cur_target=target_title, cur_acc=used_handle,
                                )
                                joined_entity = None
                                if "/+" in link or "joinchat/" in link or link.startswith("+"):
                                    invite_hash = link.rstrip("/").split("/")[-1].lstrip("+")
                                    res_join = await client(ImportChatInviteRequest(invite_hash))
                                    chats = getattr(res_join, "chats", None) or []
                                    joined_entity = chats[0] if chats else None
                                else:
                                    entity = await client.get_entity(link)
                                    await client(JoinChannelRequest(entity))
                                    joined_entity = entity

                                last_used_at[aid] = loop_time()
                                if joined_entity is not None and getattr(joined_entity, "title", None):
                                    target_title = str(joined_entity.title)

                                # Observe post-join verification prompt (read-only; hands off to human in 实时会话)
                                await self._update_record(tenant_id, live_rec_id, keyword_or_action="检测入群验证")
                                obs = await _observe_post_join_verification(client, joined_entity)
                                if obs.get("needs_manual"):
                                    manual_verify_conv_id = await _handoff_join_verification_to_chat(
                                        tenant_id,
                                        task_id=task_id,
                                        record_id=live_rec_id,
                                        account_id=aid,
                                        account_handle=used_handle,
                                        group_link=link,
                                        group_title=target_title,
                                        entity=joined_entity,
                                        client=client,
                                        obs=obs,
                                    )
                                    manual_verify_reason = str(obs.get("reason") or "需人工完成入群验证")
                                    break

                                is_ro = bool(obs.get("group_read_only"))
                                is_indiv_muted = bool(obs.get("individually_muted"))
                                joined_in_this_group += 1
                                await _persist_joined_asset(
                                    aid, link, target_title, joined_entity,
                                    permission="禁言/仅浏览" if is_ro else ("禁言/受限" if is_indiv_muted else "可发言"),
                                )
                                if is_ro:
                                    joined_readonly_reason = str(obs.get("reason") or "该群为全员禁言/只读群")
                                    synced_join_policy = await self._sync_detected_group_restriction(
                                        tenant_id, link, target_title, "ChatWriteForbiddenError", "group_readonly", account_id=aid
                                    )
                                elif is_indiv_muted:
                                    joined_readonly_reason = str(obs.get("reason") or "入群后处于禁言受限状态（无验证机器人消息）")
                            except UserAlreadyParticipantError:
                                last_used_at[aid] = loop_time()
                                joined_in_this_group += 1
                                await _persist_joined_asset(aid, link, target_title, None)
                            except FloodWaitError as exc:
                                failed_accs.add(aid)
                                await self._mark_account_flood(tenant_id, aid, exc.seconds)
                                last_short_err = f"账号触发加群频控 ({exc.seconds}s)"
                                last_raw_err = str(exc)
                                last_followup = "已自动换号" if enable_rotation else "账号冷却"
                                continue
                            except Exception as exc:
                                raw_e = str(exc)
                                low_e = raw_e.lower()
                                if "successfully requested to join" in low_e or "inviterequestsent" in low_e:
                                    last_used_at[aid] = loop_time()
                                    requested_approval = True
                                    break
                                simp = simplify_tg_error(raw_e)
                                last_short_err = simp["short"]
                                last_raw_err = raw_e
                                last_followup = simp["followup"]
                                if simp["category"] in {"group_invalid"} or "invite_hash_expired" in low_e or "invite_hash_invalid" in low_e:
                                    if "invite_hash" in low_e:
                                        last_short_err = "邀请链接已失效或已过期"
                                    last_followup = "本轮不再重试"
                                    break
                                if simp["category"] in {"account_banned", "account_auth", "account_flood", "limit"}:
                                    failed_accs.add(aid)
                                continue
                    finally:
                        in_use_accs.discard(aid)

                if manual_verify_conv_id:
                    manual_verify += 1
                    await self._update_record(
                        tenant_id,
                        live_rec_id,
                        status="manual_verify",
                        account_id=used_acc_id,
                        account_handle=used_handle,
                        target_name=target_title,
                        keyword_or_action="待人工验证",
                        content=f"{manual_verify_reason} · 请前往「实时会话」点击按钮/回复完成验证",
                        error_message="",
                        meta={
                            "followup": "已转实时会话待人工",
                            "conversation_id": manual_verify_conv_id,
                            "account_switches": local_acc_switches,
                            "network_switches": local_net_switches,
                            "switched_node": switched_node_label,
                        },
                    )
                elif joined_in_this_group > 0:
                    done += 1
                    tags_ok: list[str] = []
                    if local_net_switches > 0:
                        tags_ok.append(f"已换网({local_net_switches}次)")
                    if local_acc_switches > 0:
                        tags_ok.append(f"已换号({local_acc_switches}次)")
                    cov_now = len(existing_holders_by_key.get(nk, set()))
                    await self._update_record(
                        tenant_id,
                        live_rec_id,
                        status="success",
                        account_id=used_acc_id,
                        account_handle=used_handle,
                        target_name=target_title,
                        keyword_or_action="已加群·全员禁言" if joined_readonly_reason else "已加群入库",
                        content=(
                            f"已加入（{joined_readonly_reason}），已自动写入群库「全员禁言或只读」限制 · 覆盖 {cov_now}/{per_group_goal} 号"
                            if joined_readonly_reason
                            else f"本次新加入 {joined_in_this_group} 号 · 当前覆盖 {cov_now}/{per_group_goal} 号（已自动写入群资产）"
                        ),
                        error_message="",
                        meta={
                            "followup": " · ".join(tags_ok) if tags_ok else f"覆盖 {cov_now}/{per_group_goal} 号",
                            "account_switches": local_acc_switches,
                            "network_switches": local_net_switches,
                            "switched_node": switched_node_label,
                            "synced_group_policy": synced_join_policy,
                        },
                    )
                elif requested_approval:
                    pending_approval += 1
                    await self._update_record(
                        tenant_id,
                        live_rec_id,
                        status="pending_review",
                        account_id=used_acc_id,
                        account_handle=used_handle,
                        target_name=target_title,
                        keyword_or_action="待群主审核",
                        content="已提交入群申请，等待群管理员通过后自动入群",
                        error_message="",
                        meta={"followup": "等待群主审批"},
                    )
                else:
                    failed += 1
                    fail_tags = [last_followup or "本轮不再重试"]
                    if local_acc_switches > 0:
                        fail_tags.insert(0, f"已换号{local_acc_switches}次")
                    if local_net_switches > 0:
                        fail_tags.insert(0, f"已换网{local_net_switches}次")
                    await self._update_record(
                        tenant_id,
                        live_rec_id,
                        status="failed",
                        account_id=used_acc_id or None,
                        account_handle=used_handle,
                        target_name=target_title,
                        keyword_or_action="加群失败",
                        error_message=last_short_err or "加群失败",
                        meta={
                            "raw_error": last_raw_err[:500],
                            "followup": " · ".join(fail_tags),
                            "account_switches": local_acc_switches,
                            "network_switches": local_net_switches,
                            "switched_node": switched_node_label,
                        },
                    )
            except Exception as unexp:
                failed += 1
                try:
                    await self._update_record(
                        tenant_id,
                        live_rec_id,
                        status="failed",
                        account_id=used_acc_id or None,
                        account_handle=used_handle,
                        target_name=target_title,
                        keyword_or_action="加群异常",
                        error_message=_localize_tg_error(str(unexp)),
                        meta={"raw_error": str(unexp)[:400], "followup": "本轮不再重试"},
                    )
                except Exception:
                    pass
                await self._log(tenant_id, "error", "BULK_JOIN_SLOT_ERROR", f"加群「{target_title}」内部异常：{unexp}")
            finally:
                in_flight_groups.pop(link, None)
                await _push_progress(
                    "running",
                    f"第 {cur_batch_num}/{total_batches} 批并发中（剩余 {len(in_flight_groups)} 群）：已处理 {done + manual_verify + pending_approval + failed + skipped}/{total} 群（已加 {done} · 待人工验证 {manual_verify} · 待审 {pending_approval} · 失败 {failed}）",
                    cur_target=target_title,
                )

        rem_total = len(remaining_targets)
        for batch_start in range(0, rem_total, batch_size):
            cur_batch_num = (batch_start // batch_size) + 1
            batch_links = remaining_targets[batch_start : batch_start + batch_size]

            # Pre-warm proxy routes for this batch's candidate accounts in ONE single reload
            prewarm_pairs: list[tuple[str | None, str]] = []
            seen_pw: set[str] = set()
            for a in scope_accounts:
                if len(prewarm_pairs) >= batch_size:
                    break
                if a.id in failed_accs or a.id in seen_pw or not a.proxy_id:
                    continue
                if telegram_pool.get_live_client(tenant_id, a.id) is not None:
                    continue
                seen_pw.add(a.id)
                prewarm_pairs.append((a.proxy_id, a.proxy_node_key or ""))
            if prewarm_pairs:
                await _push_progress(
                    "preparing",
                    f"第 {cur_batch_num}/{total_batches} 批（并发 {len(batch_links)} 群）：正在预热 {len(prewarm_pairs)} 条代理路由...",
                )
                try:
                    async with saas_db.SessionLocal() as db:
                        await set_tenant_context(db, tenant_id)
                        await prewarm_accounts_proxy_routes(db, tenant_id, prewarm_pairs)
                except Exception:
                    pass

            await _push_progress(
                "running",
                f"第 {cur_batch_num}/{total_batches} 批开始并发加群（同时推进 {len(batch_links)} 个群）",
            )
            results = await asyncio.gather(
                *(_join_one_group(si, lnk) for si, lnk in enumerate(batch_links)),
                return_exceptions=True,
            )
            for res in results:
                if isinstance(res, asyncio.CancelledError):
                    raise res
                if isinstance(res, Exception):
                    await self._log(tenant_id, "error", "BULK_JOIN_BATCH_ERROR", f"批量加群并发异常：{res}")

            next_start = batch_start + batch_size
            if next_start < rem_total:
                wait_s = max(2, interval_s)
                next_batch = remaining_targets[next_start : next_start + batch_size]
                next_first_title = title_by_key.get(_norm_group_key(next_batch[0])) or next_batch[0]
                next_run_iso = (utcnow() + timedelta(seconds=wait_s)).isoformat()
                await _push_progress(
                    "cooldown",
                    f"第 {cur_batch_num}/{total_batches} 批完成（已加 {done} · 待审 {pending_approval} · 跳过 {skipped} · 失败 {failed}），冷却 {wait_s}s 后继续下批 {len(next_batch)} 群",
                    next_run_at=next_run_iso,
                    next_target=f"下批 {len(next_batch)} 群（首个：{next_first_title}）",
                    wait_reason=f"加群风控间隔（并发 {batch_size}）",
                )
                await asyncio.sleep(wait_s)

        await _push_progress(
            "completed",
            f"批量加群完成：成功加群 {done} · 待群主审核 {pending_approval} · 已在群/跳过 {skipped} · 失败 {failed}",
            status="completed",
        )
        await self._log(
            tenant_id,
            "info",
            "TASK_COMPLETED",
            f"批量加群「{task_name}」已完成：成功 {done} · 待审核 {pending_approval} · 跳过 {skipped} · 失败 {failed}",
        )

    # Legacy single-account bulk join kept for compatibility
    async def _exec_bulk_join(
        self, tenant_id: str, task_id: str, account_id: str, acc_handle: str, client, config: dict
    ) -> None:
        targets = _extract_group_links(config)
        interval_s = max(2, int(config.get("join_interval_seconds") or 10))
        prior_done: set[str] = set()
        prior_fail: set[str] = set()
        async with saas_db.SessionLocal() as db:
            await set_tenant_context(db, tenant_id)
            prev_recs = (
                await db.scalars(select(TaskRunRecord).where(TaskRunRecord.tenant_id == tenant_id, TaskRunRecord.task_id == task_id))
            ).all()
            for r in prev_recs:
                rk = _norm_group_key(r.target_ref)
                if not rk or r.status == "running":
                    continue
                if r.status in {"success", "confirmed"}:
                    prior_done.add(rk)
                elif r.status == "failed":
                    prior_fail.add(rk)
        done = sum(1 for lnk in targets if _norm_group_key(lnk) in prior_done)
        failed = sum(1 for lnk in targets if _norm_group_key(lnk) in prior_fail and _norm_group_key(lnk) not in prior_done)
        total = len(targets)
        remaining = [lnk for lnk in targets if _norm_group_key(lnk) not in prior_done and _norm_group_key(lnk) not in prior_fail]
        for link in remaining:
            try:
                if "/+" in link or "joinchat/" in link:
                    invite_hash = link.rstrip("/").split("/")[-1].lstrip("+")
                    await client(ImportChatInviteRequest(invite_hash))
                else:
                    entity = await client.get_entity(link)
                    await client(JoinChannelRequest(entity))
                done += 1
                await self._record(
                    tenant_id, task_id, record_type="join", status="success",
                    account_id=account_id, account_handle=acc_handle, target_ref=link,
                    content="加群成功",
                )
            except UserAlreadyParticipantError:
                done += 1
                await self._record(
                    tenant_id, task_id, record_type="join", status="success",
                    account_id=account_id, account_handle=acc_handle, target_ref=link,
                    content="已在群内",
                )
            except FloodWaitError as exc:
                failed += 1
                await self._mark_account_flood(tenant_id, account_id, exc.seconds)
                await self._record(
                    tenant_id, task_id, record_type="join", status="failed",
                    account_id=account_id, account_handle=acc_handle, target_ref=link,
                    error_message=f"FLOOD_WAIT {exc.seconds}s",
                )
                await self._update_task_progress(tenant_id, task_id, {"done": done, "total": total, "groups_total": total, "failed": failed}, status="paused")
                return
            except Exception as exc:
                failed += 1
                await self._record(
                    tenant_id, task_id, record_type="join", status="failed",
                    account_id=account_id, account_handle=acc_handle, target_ref=link,
                    error_message=_localize_tg_error(str(exc)), meta={"raw_error": str(exc)[:400]},
                )
            await self._update_task_progress(tenant_id, task_id, {"done": done, "total": total, "groups_total": total, "failed": failed})
            await asyncio.sleep(min(interval_s, 30))
        await self._update_task_progress(tenant_id, task_id, {"done": done, "total": total, "groups_total": total, "failed": failed}, status="completed")

    # 5. Bulk Invite — Full Multi-Account Dynamic Engine
    # Supports 3 practical strategies:
    #   - smart_direct_join (default): reuse in-group accounts & auto-join as normal members (0 EditAdmin), auto-fallback to sliding admin if group locks invites
    #   - existing_members_only: strictly use accounts already in target group (0 join, 0 EditAdmin)
    #   - sliding_admin_pool: channel (<=200) or locked groups — sliding window of temp invite-only admins with automatic demotion on finish/flood
    async def _exec_bulk_invite_dynamic(
        self,
        tenant_id: str,
        task_id: str,
        task_name: str,
        group_name: str,
        config: dict[str, Any],
    ) -> None:
        from saas.runtime.proxy_engine import has_available_proxies, visible_proxy_clause

        dest_group = str(config.get("group_link") or "").strip()
        raw_contacts = [str(x).strip() for x in (config.get("contact_list") or []) if str(x).strip()]
        if not dest_group or not raw_contacts:
            legacy = _extract_group_links(config)
            if len(legacy) >= 2:
                dest_group = dest_group or legacy[0]
                raw_contacts = raw_contacts or legacy[1:]

        # Deduplicate contact list preserving order
        invitees: list[str] = []
        seen_c: set[str] = set()
        for c in raw_contacts:
            ck = c.lower()
            if ck not in seen_c:
                seen_c.add(ck)
                invitees.append(c)

        if not dest_group or not invitees:
            msg = "批量邀请缺少目标群/频道链接或待邀请联系人名单"
            await self._log(tenant_id, "warn", "INVITE_CONFIG", f"「{task_name}」{msg}")
            await self._update_task_progress(
                tenant_id,
                task_id,
                {"done": 0, "total": len(invitees), "failed": 0, "skipped": 0, "waiting": len(invitees), "live_message": msg},
                status="paused",
            )
            return

        target_kind = str(config.get("target_kind") or "group").strip().lower()
        raw_strategy = str(config.get("account_prepare_strategy") or "smart_direct_join").strip().lower()
        if raw_strategy in {"auto_join_admin", "rotating_invite", "hierarchical_admin", "sliding_admin_pool"}:
            strategy = "sliding_admin_pool"
        elif raw_strategy == "existing_members_only":
            strategy = "existing_members_only"
        else:
            strategy = "smart_direct_join"
        if target_kind == "channel":
            strategy = "sliding_admin_pool"

        invites_per_acc = max(1, int(config.get("invites_per_account") or 15))
        interval_s = max(3, int(config.get("invite_interval_seconds") or 45))
        max_concurrent = max(1, min(15, int(config.get("max_concurrent_accounts") or 5)))
        enable_rotation = bool(config.get("enable_account_rotation", True))
        cooldown_hours = max(1, int(config.get("account_cooldown_hours") or 6))
        join_interval_s = max(1, int(config.get("join_interval_seconds") or 5))
        admin_setup_interval_s = max(1, int(config.get("admin_setup_interval_seconds") or 3))
        exclude_privacy_restricted = bool(config.get("exclude_privacy_restricted", True))
        require_username = bool(config.get("require_username", False))
        creator_acc_id = str(config.get("creator_account_id") or "").strip()
        acc_group_id = str(config.get("account_group_id") or "").strip()

        dest_key = normalize_tg_group_key(dest_group)
        total = len(invitees)

        # 1) Load checkpoint records so pause/resume never repeats already-handled invitees
        prior_seen: dict[str, str] = {}
        crm_blocked_handles: set[str] = set()
        async with saas_db.SessionLocal() as db:
            await set_tenant_context(db, tenant_id)
            prev_recs = (
                await db.scalars(
                    select(TaskRunRecord).where(
                        TaskRunRecord.tenant_id == tenant_id,
                        TaskRunRecord.task_id == task_id,
                    )
                )
            ).all()
            for r in prev_recs:
                if r.status == "running":
                    await db.delete(r)
                    continue
                k = str(r.target_ref or "").strip().lower()
                if not k:
                    continue
                if r.status in {"success", "confirmed"}:
                    prior_seen[k] = "success"
                elif r.status == "skipped" and prior_seen.get(k) != "success":
                    prior_seen[k] = "skipped"
                elif r.status == "failed" and prior_seen.get(k) not in {"success", "skipped"}:
                    prior_seen[k] = "failed"
            await db.commit()

            if exclude_privacy_restricted:
                blocked_rows = (
                    await db.execute(
                        select(ContactCustomer.handle, ContactCustomer.telegram_user_id).where(
                            ContactCustomer.tenant_id == tenant_id,
                            ContactCustomer.can_invite.is_(False),
                        )
                    )
                ).all()
                for bh, buid in blocked_rows:
                    if bh and bh != "-":
                        crm_blocked_handles.add(str(bh).strip().lower())
                    if buid:
                        crm_blocked_handles.add(str(buid).strip().lower())

        done = sum(1 for u in invitees if prior_seen.get(u.lower()) == "success")
        skipped = sum(1 for u in invitees if prior_seen.get(u.lower()) == "skipped")
        failed = sum(1 for u in invitees if prior_seen.get(u.lower()) == "failed")
        pending_list: list[str] = []

        for u in invitees:
            uk = u.lower()
            if uk in prior_seen:
                continue
            if require_username and not u.startswith("@"):
                skipped += 1
                await self._record(
                    tenant_id,
                    task_id,
                    record_type="invite",
                    status="skipped",
                    account_id=None,
                    account_handle="规则过滤",
                    target_ref=u,
                    target_name=dest_group,
                    error_message="无 @username，按过滤规则跳过",
                )
                continue
            if exclude_privacy_restricted and uk in crm_blocked_handles:
                skipped += 1
                await self._record(
                    tenant_id,
                    task_id,
                    record_type="invite",
                    status="skipped",
                    account_id=None,
                    account_handle="CRM 预筛",
                    target_ref=u,
                    target_name=dest_group,
                    error_message="客户库已标记不可邀请（隐私受限），自动跳过",
                )
                continue
            pending_list.append(u)

        if not pending_list:
            await self._update_task_progress(
                tenant_id,
                task_id,
                {
                    "done": done,
                    "skipped": skipped,
                    "failed": failed,
                    "total": total,
                    "waiting": 0,
                    "live_stage": "completed",
                    "live_message": f"全部 {total} 名联系人已处理完毕（成功 {done} · 跳过 {skipped} · 失败 {failed}）",
                },
                status="completed",
            )
            return

        # 2) Build ordered worker account pool (prioritize accounts already in target group & live online)
        fatal_risks = {"BANNED", "AUTH_EXPIRED", "UNAUTHORIZED", "DEACTIVATED", "PHONE_BANNED", "SESSION_REVOKED"}
        in_group_ids: set[str] = set()
        async with saas_db.SessionLocal() as db:
            await set_tenant_context(db, tenant_id)
            proxies_exist = await has_available_proxies(db, tenant_id)
            valid_proxy_ids: set[str] = set()
            if proxies_exist:
                p_rows = (
                    await db.scalars(
                        select(ProxyServer).where(visible_proxy_clause(tenant_id), ProxyServer.enabled.is_(True))
                    )
                ).all()
                valid_proxy_ids = {p.id for p in p_rows}

            q = select(Account).where(Account.tenant_id == tenant_id)
            if acc_group_id:
                grp_row = await db.scalar(
                    select(AccountGroup).where(AccountGroup.id == acc_group_id, AccountGroup.tenant_id == tenant_id)
                )
                if grp_row is not None:
                    q = q.where(or_(Account.group_id == grp_row.id, Account.group_name == grp_row.name))
                else:
                    q = q.where(Account.group_id == acc_group_id)
            elif group_name and group_name not in {"all", "全部"}:
                q = q.where(Account.group_name == group_name)
            raw_pool = list((await db.scalars(q)).all())

            # Check which accounts already hold the destination group in AccountJoinedGroup
            if dest_key:
                jg_rows = (
                    await db.execute(
                        select(AccountJoinedGroup.account_id, AccountJoinedGroup.link).where(
                            AccountJoinedGroup.tenant_id == tenant_id
                        )
                    )
                ).all()
                for aid, lnk in jg_rows:
                    if normalize_tg_group_key(lnk or "") == dest_key:
                        in_group_ids.add(str(aid))

        now_utc = utcnow()
        worker_candidates: list[Account] = []
        for a in raw_pool:
            if not a.session_cipher or a.session_format not in {"string", "sqlite_file"}:
                continue
            if proxies_exist and (not a.proxy_id or a.proxy_id not in valid_proxy_ids):
                continue
            rc = str(a.risk_code or "").upper()
            if rc in fatal_risks:
                continue
            if rc == "FLOOD_WAIT" and a.updated_at is not None:
                upd_dt = a.updated_at if a.updated_at.tzinfo else a.updated_at.replace(tzinfo=timezone.utc)
                if (now_utc - upd_dt).total_seconds() < cooldown_hours * 3600:
                    continue
            worker_candidates.append(a)

        # Keep creator out of worker list when we have other workers (protects owner account!)
        if creator_acc_id and len(worker_candidates) > 1:
            non_creator = [a for a in worker_candidates if a.id != creator_acc_id]
            if non_creator:
                worker_candidates = non_creator

        if strategy == "existing_members_only":
            worker_candidates = [a for a in worker_candidates if a.id in in_group_ids]
            if not worker_candidates:
                msg = "「已有成员直拉模式」在所选号池内未找到已加入目标群的账号，请先同步群资产或改用「智能免提权模式」"
                await self._log(tenant_id, "warn", "INVITE_NO_HOLDERS", f"「{task_name}」{msg}")
                await self._update_task_progress(
                    tenant_id,
                    task_id,
                    {"done": done, "skipped": skipped, "failed": failed, "total": total, "waiting": len(pending_list), "live_message": msg},
                    status="paused",
                )
                return

        if not worker_candidates:
            msg = "所选邀请号池内无可用账号（请检查账号会话、代理绑定或冷却状态）"
            await self._log(tenant_id, "warn", "INVITE_NO_ACCOUNTS", f"「{task_name}」{msg}")
            await self._update_task_progress(
                tenant_id,
                task_id,
                {"done": done, "skipped": skipped, "failed": failed, "total": total, "waiting": len(pending_list), "live_message": msg},
                status="paused",
            )
            return

        worker_candidates.sort(
            key=lambda a: (
                0 if telegram_pool.get_live_client(tenant_id, a.id) is not None else 1,
                0 if a.id in in_group_ids else 1,
                0 if not a.risk_code else 1,
                0 if a.status == "online" else 1,
                -int(a.joined_group_count or 0),
            )
        )

        # 3) Shared execution state & helper routines
        state_lock = asyncio.Lock()
        pool_lock = asyncio.Lock()
        join_lock = asyncio.Lock()
        admin_lock = asyncio.Lock()
        pool_cursor = 0
        auto_switches = 0
        auto_net_switches = 0
        active_workers_cnt = 0
        need_admin_mode = strategy == "sliding_admin_pool"
        stop_reason = ""
        stop_task_flag = False
        target_validated = False
        creator_client: Any = None
        creator_channel: Any = None
        promoted_admins: dict[str, tuple[str, Any]] = {}  # acc_id -> (handle, user_entity)
        retry_counts: dict[str, int] = {}

        contact_queue: asyncio.Queue[str] = asyncio.Queue()
        for u in pending_list:
            contact_queue.put_nowait(u)

        async def _push_progress(
            live_msg: str,
            *,
            live_stage: str = "inviting",
            next_run_at: str = "",
            next_target: str = "",
            status_override: str | None = None,
        ) -> None:
            waiting_now = max(0, total - done - skipped - failed)
            await self._update_task_progress(
                tenant_id,
                task_id,
                {
                    "done": done,
                    "skipped": skipped,
                    "failed": failed,
                    "total": total,
                    "waiting": waiting_now,
                    "processed": done + skipped + failed,
                    "batch_size": max_concurrent,
                    "active_concurrency": active_workers_cnt,
                    "auto_account_switches": auto_switches,
                    "auto_network_switches": auto_net_switches,
                    "active_admins": len(promoted_admins),
                    "strategy": strategy,
                    "live_stage": live_stage,
                    "live_message": live_msg,
                    "next_run_at": next_run_at,
                    "next_target": next_target,
                },
                status=status_override,
            )

        async def _mark_crm_invite_status(user_ref: str, can_inv: bool, reason: str = "") -> None:
            clean = user_ref.strip()
            if not clean:
                return
            try:
                async with saas_db.SessionLocal() as db:
                    await set_tenant_context(db, tenant_id)
                    conds = [ContactCustomer.handle.ilike(clean)]
                    if clean.lstrip("@").isdigit():
                        conds.append(ContactCustomer.telegram_user_id == clean.lstrip("@"))
                    row = await db.scalar(
                        select(ContactCustomer).where(
                            ContactCustomer.tenant_id == tenant_id,
                            or_(*conds),
                        )
                    )
                    if row is not None:
                        row.can_invite = can_inv
                        row.can_invite_reason = reason[:380]
                        await db.commit()
            except Exception:
                pass

        async def _ensure_creator_ready() -> tuple[Any, Any] | None:
            nonlocal creator_client, creator_channel, auto_net_switches
            async with admin_lock:
                if creator_client is not None and creator_channel is not None:
                    return creator_client, creator_channel
                if not creator_acc_id:
                    return None
                async def _on_creator_stage(_st: str, msg_txt: str) -> None:
                    await _push_progress(f"主控账号连接中：{msg_txt}", live_stage="preparing")

                cli, _err, net_sw, _new_lbl = await self._ensure_account_online(
                    tenant_id,
                    creator_acc_id,
                    task_name,
                    auto_switch_network=True,
                    max_network_switches=2,
                    transient_retry_limit=1,
                    on_stage=_on_creator_stage,
                )
                if net_sw:
                    async with state_lock:
                        auto_net_switches += net_sw
                if cli is None:
                    return None
                ch = await asyncio.wait_for(cli.get_entity(dest_group), timeout=15)
                creator_client = cli
                creator_channel = ch
                return creator_client, creator_channel

        async def _promote_temp_admin(acc_id: str, acc_handle: str, worker_cli: Any) -> bool:
            pair = await _ensure_creator_ready()
            if pair is None:
                return False
            c_cli, c_ch = pair
            async with admin_lock:
                if acc_id in promoted_admins:
                    return True
                try:
                    w_me = await asyncio.wait_for(worker_cli.get_me(), timeout=12)
                    w_ref: Any = f"@{w_me.username}" if getattr(w_me, "username", None) else int(w_me.id)
                    try:
                        w_ent = await asyncio.wait_for(c_cli.get_entity(w_ref), timeout=12)
                    except Exception:
                        w_ent = await asyncio.wait_for(c_cli.get_input_entity(w_me.id), timeout=12)
                    rights = ChatAdminRights(invite_users=True)
                    await asyncio.wait_for(
                        c_cli(EditAdminRequest(channel=c_ch, user_id=w_ent, admin_rights=rights, rank="helper")),
                        timeout=15,
                    )
                    promoted_admins[acc_id] = (acc_handle, w_ent)
                    await self._log(tenant_id, "info", "INVITE_ADMIN_PROMOTED", f"主控号已临时授予 {acc_handle} 最小拉人权限（窗口 {len(promoted_admins)}）")
                    await asyncio.sleep(admin_setup_interval_s)
                    return True
                except Exception as exc:
                    await self._log(tenant_id, "warn", "INVITE_ADMIN_PROMOTE_FAIL", f"授予 {acc_handle} 临时拉人权限失败：{_localize_tg_error(str(exc))}")
                    return False

        async def _demote_temp_admin(acc_id: str) -> None:
            async with admin_lock:
                info = promoted_admins.pop(acc_id, None)
                if not info or creator_client is None or creator_channel is None:
                    return
                acc_handle, w_ent = info
                try:
                    await asyncio.wait_for(
                        creator_client(EditAdminRequest(channel=creator_channel, user_id=w_ent, admin_rights=ChatAdminRights(), rank="")),
                        timeout=15,
                    )
                    await self._log(tenant_id, "info", "INVITE_ADMIN_DEMOTED", f"已自动回收 {acc_handle} 的临时管理员权限")
                except Exception:
                    pass

        async def _ensure_worker_in_target(acc: Account, worker_cli: Any) -> Any:
            nonlocal target_validated, stop_task_flag, stop_reason
            ch = await asyncio.wait_for(worker_cli.get_entity(dest_group), timeout=15)
            # Validate target_kind & channel 200 cap once
            if not target_validated and isinstance(ch, TgChannel):
                target_validated = True
                is_broadcast = bool(getattr(ch, "broadcast", False)) and not bool(getattr(ch, "megagroup", False))
                if target_kind == "group" and is_broadcast:
                    stop_task_flag = True
                    stop_reason = "目标类型不一致：所选为「群组」，但链接实际为广播频道，已暂停"
                    raise RuntimeError(stop_reason)
                if target_kind == "channel" and not is_broadcast:
                    stop_task_flag = True
                    stop_reason = "目标类型不一致：所选为「频道」，但链接实际为超级群组，已暂停"
                    raise RuntimeError(stop_reason)
                if target_kind == "channel" and is_broadcast:
                    try:
                        full = await asyncio.wait_for(worker_cli(GetFullChannelRequest(ch)), timeout=10)
                        pcnt = int(getattr(getattr(full, "full_chat", None), "participants_count", 0) or 0)
                        if pcnt >= 200:
                            stop_task_flag = True
                            stop_reason = f"该频道当前已有 {pcnt} 名订阅者，已达 Telegram 官方 200 人邀请上限，无法继续拉人"
                            raise RuntimeError(stop_reason)
                    except RuntimeError:
                        raise
                    except Exception:
                        pass

            if acc.id not in in_group_ids and strategy != "existing_members_only":
                async with join_lock:
                    try:
                        if "/+" in dest_group or "joinchat/" in dest_group:
                            inv_hash = dest_group.rstrip("/").split("/")[-1].lstrip("+")
                            await asyncio.wait_for(worker_cli(ImportChatInviteRequest(inv_hash)), timeout=18)
                        else:
                            await asyncio.wait_for(worker_cli(JoinChannelRequest(ch)), timeout=18)
                        in_group_ids.add(acc.id)
                        # Persist joined-group membership for future tasks
                        try:
                            async with saas_db.SessionLocal() as db:
                                await set_tenant_context(db, tenant_id)
                                ch_title = str(getattr(ch, "title", "") or dest_group)[:200]
                                canon = canonicalize_tg_group_link(dest_group) or dest_group
                                exists_jg = await db.scalar(
                                    select(AccountJoinedGroup).where(
                                        AccountJoinedGroup.tenant_id == tenant_id,
                                        AccountJoinedGroup.account_id == acc.id,
                                        AccountJoinedGroup.link == canon,
                                    )
                                )
                                if exists_jg is None:
                                    db.add(
                                        AccountJoinedGroup(
                                            tenant_id=tenant_id,
                                            account_id=acc.id,
                                            tg_chat_id=str(getattr(ch, "id", "") or ""),
                                            title=ch_title,
                                            link=canon,
                                            permission="sendable",
                                        )
                                    )
                                    await db.commit()
                        except Exception:
                            pass
                        await asyncio.sleep(max(1.0, join_interval_s * random.uniform(0.8, 1.25)))
                    except UserAlreadyParticipantError:
                        in_group_ids.add(acc.id)
            return ch

        async def _pull_next_worker() -> tuple[Account, str, Any] | None:
            nonlocal pool_cursor, auto_switches, auto_net_switches
            total_pool = len(worker_candidates)
            while True:
                if stop_task_flag:
                    return None
                async with pool_lock:
                    if pool_cursor >= total_pool:
                        return None
                    acc = worker_candidates[pool_cursor]
                    pool_cursor += 1
                    cur_idx = pool_cursor
                handle = acc.handle or acc.phone or acc.display_name
                cli = telegram_pool.get_live_client(tenant_id, acc.id)
                if cli is None:
                    if done + skipped + failed == 0:
                        await _push_progress(
                            f"正在调配邀请号 ({cur_idx}/{total_pool})：{handle} 上线中（已换号 {auto_switches} · 换网 {auto_net_switches}）...",
                            live_stage="preparing",
                        )

                    async def _on_acc_stage(_st: str, msg_txt: str, _idx: int = cur_idx) -> None:
                        if done + skipped + failed == 0:
                            await _push_progress(
                                f"调配号池 ({_idx}/{total_pool})：{msg_txt}",
                                live_stage="preparing",
                            )

                    cli, err_info, net_sw, new_lbl = await self._ensure_account_online(
                        tenant_id,
                        acc.id,
                        task_name,
                        auto_switch_network=True,
                        max_network_switches=2,
                        transient_retry_limit=1,
                        on_stage=_on_acc_stage,
                    )
                    if net_sw:
                        async with state_lock:
                            auto_net_switches += net_sw
                    if cli is None:
                        short_err = (err_info or {}).get("short") or "上线失败"
                        async with state_lock:
                            auto_switches += 1
                        await self._log(
                            tenant_id,
                            "warn",
                            "INVITE_ACC_CONNECT_FAIL",
                            f"邀请号 {handle} 上线失败，自动顺延下一号：{short_err}",
                        )
                        if done + skipped + failed == 0:
                            await _push_progress(
                                f"调配号池 ({cur_idx}/{total_pool})：{handle} {short_err}，已自动换下一号（换号 {auto_switches} · 换网 {auto_net_switches}）",
                                live_stage="preparing",
                            )
                        continue
                    if new_lbl:
                        await self._log(
                            tenant_id,
                            "info",
                            "INVITE_ACC_NET_SWITCHED",
                            f"邀请号 {handle} 自动换网至 {new_lbl} 并上线成功",
                        )
                if cli is not None:
                    if done + skipped + failed == 0:
                        await _push_progress(
                            f"邀请号 {handle} 已上线就绪，正在进群并准备拉人（并发 {active_workers_cnt + 1}/{max_concurrent}）...",
                            live_stage="inviting",
                        )
                    return acc, handle, cli

        # Prewarm proxy routes for the initial wave of workers in one batch
        init_wave = worker_candidates[: max_concurrent * 2]
        offline_pairs = [
            (a.proxy_id, a.proxy_node_key or "")
            for a in init_wave
            if telegram_pool.get_live_client(tenant_id, a.id) is None and a.proxy_id
        ]
        if offline_pairs:
            try:
                async with saas_db.SessionLocal() as db:
                    await set_tenant_context(db, tenant_id)
                    await prewarm_accounts_proxy_routes(db, tenant_id, offline_pairs)
            except Exception:
                pass

        strat_label = {
            "smart_direct_join": "智能免提权模式",
            "existing_members_only": "已有成员直拉模式",
            "sliding_admin_pool": "滑动窗口主控提权模式",
        }.get(strategy, strategy)
        await _push_progress(
            f"正在调配邀请号池（策略：{strat_label} · 并发上限 {max_concurrent} · 待邀 {len(pending_list)} 人）...",
            live_stage="preparing",
        )
        await self._log(
            tenant_id,
            "info",
            "TASK_STARTED",
            f"批量邀请「{task_name}」已启动（策略：{strat_label}，号池 {len(worker_candidates)} 号，待邀 {len(pending_list)} 人）",
        )

        # If sliding_admin_pool is explicitly selected, verify creator account first
        if need_admin_mode:
            cr = await _ensure_creator_ready()
            if cr is None:
                msg = "主控账号上线或解析目标失败，无法授予临时管理员权限，任务已暂停"
                await self._log(tenant_id, "warn", "INVITE_CREATOR_FAILED", f"「{task_name}」{msg}")
                await _push_progress(msg, live_stage="paused", status_override="paused")
                return

        async def _worker_slot(slot_idx: int) -> None:
            nonlocal done, skipped, failed, auto_switches, active_workers_cnt, need_admin_mode, stop_task_flag, stop_reason
            while not stop_task_flag and not contact_queue.empty():
                got = await _pull_next_worker()
                if got is None:
                    return
                acc, handle, cli = got
                async with state_lock:
                    active_workers_cnt += 1
                used_by_acc = 0
                try:
                    channel = await _ensure_worker_in_target(acc, cli)
                    if need_admin_mode:
                        ok_prom = await _promote_temp_admin(acc.id, handle, cli)
                        if not ok_prom:
                            async with state_lock:
                                auto_switches += 1
                            continue

                    while not stop_task_flag and used_by_acc < invites_per_acc:
                        try:
                            user_ref = contact_queue.get_nowait()
                        except asyncio.QueueEmpty:
                            break

                        try:
                            lookup_key: Any = int(user_ref) if user_ref.isdigit() else user_ref
                            user_entity = await asyncio.wait_for(cli.get_entity(lookup_key), timeout=15)
                            await asyncio.wait_for(cli(InviteToChannelRequest(channel, [user_entity])), timeout=18)
                            used_by_acc += 1
                            async with state_lock:
                                done += 1
                            await _mark_crm_invite_status(user_ref, True, "")
                            await self._record(
                                tenant_id,
                                task_id,
                                record_type="invite",
                                status="success",
                                account_id=acc.id,
                                account_handle=handle,
                                target_ref=user_ref,
                                target_name=dest_group,
                                content="邀请成功",
                            )
                        except UserAlreadyParticipantError:
                            async with state_lock:
                                skipped += 1
                            await self._record(
                                tenant_id,
                                task_id,
                                record_type="invite",
                                status="skipped",
                                account_id=acc.id,
                                account_handle=handle,
                                target_ref=user_ref,
                                target_name=dest_group,
                                error_message="用户已在目标群/频道内",
                            )
                        except (
                            UserPrivacyRestrictedError,
                            UserNotMutualContactError,
                            UserChannelsTooMuchError,
                            UserKickedError,
                            UserBannedInChannelError,
                        ) as exc:
                            err_name = type(exc).__name__
                            reason_map = {
                                "UserPrivacyRestrictedError": "对方隐私设置禁止被拉入群",
                                "UserNotMutualContactError": "对方限制仅双向联系人可邀请",
                                "UserChannelsTooMuchError": "对方加入群/频道数量已达上限",
                                "UserKickedError": "对方曾被踢出目标群，无法再次拉入",
                                "UserBannedInChannelError": "对方在目标群被封禁，无法拉入",
                            }
                            short_r = reason_map.get(err_name, "对方隐私或状态限制不可邀请")
                            async with state_lock:
                                skipped += 1
                            await _mark_crm_invite_status(user_ref, False, short_r)
                            await self._record(
                                tenant_id,
                                task_id,
                                record_type="invite",
                                status="skipped",
                                account_id=acc.id,
                                account_handle=handle,
                                target_ref=user_ref,
                                target_name=dest_group,
                                error_message=short_r,
                            )
                        except (ChatAdminRequiredError, ChatWriteForbiddenError):
                            if not need_admin_mode and creator_acc_id:
                                need_admin_mode = True
                                await self._log(
                                    tenant_id,
                                    "info",
                                    "INVITE_FALLBACK_ADMIN",
                                    f"检测到目标群禁止普通成员拉人，已自动切换为「滑动窗口临时提权模式」",
                                )
                                ok_p = await _promote_temp_admin(acc.id, handle, cli)
                                if ok_p and retry_counts.get(user_ref.lower(), 0) < 2:
                                    retry_counts[user_ref.lower()] = retry_counts.get(user_ref.lower(), 0) + 1
                                    contact_queue.put_nowait(user_ref)
                                    continue
                            stop_task_flag = True
                            stop_reason = "目标群禁止普通成员拉人且未配置可用主控账号，请配置主控账号或开启群成员拉人权限"
                            async with state_lock:
                                failed += 1
                            await self._record(
                                tenant_id,
                                task_id,
                                record_type="invite",
                                status="failed",
                                account_id=acc.id,
                                account_handle=handle,
                                target_ref=user_ref,
                                target_name=dest_group,
                                error_message=stop_reason,
                            )
                            break
                        except UsersTooMuchError:
                            stop_task_flag = True
                            stop_reason = (
                                "该频道已达 Telegram 官方 200 人邀请上限，已自动暂停"
                                if target_kind == "channel"
                                else "目标群成员数已达上限，已自动暂停"
                            )
                            async with state_lock:
                                failed += 1
                            await self._record(
                                tenant_id,
                                task_id,
                                record_type="invite",
                                status="failed",
                                account_id=acc.id,
                                account_handle=handle,
                                target_ref=user_ref,
                                target_name=dest_group,
                                error_message=stop_reason,
                            )
                            break
                        except (PeerFloodError, FloodWaitError) as exc:
                            is_pf = isinstance(exc, PeerFloodError)
                            wait_s = cooldown_hours * 3600 if is_pf else max(int(getattr(exc, "seconds", 300) or 300), 60)
                            await self._mark_account_flood(tenant_id, acc.id, wait_s)
                            err_lbl = f"触发 PeerFlood（冷却 {cooldown_hours}h），自动换号补位" if is_pf else f"触发 FLOOD_WAIT {wait_s}s，自动换号补位"
                            await self._log(tenant_id, "warn", "INVITE_ACC_ROTATE", f"{handle} {err_lbl}")
                            async with state_lock:
                                auto_switches += 1
                            if enable_rotation and retry_counts.get(user_ref.lower(), 0) < 2:
                                retry_counts[user_ref.lower()] = retry_counts.get(user_ref.lower(), 0) + 1
                                contact_queue.put_nowait(user_ref)
                            else:
                                async with state_lock:
                                    failed += 1
                                await self._record(
                                    tenant_id,
                                    task_id,
                                    record_type="invite",
                                    status="failed",
                                    account_id=acc.id,
                                    account_handle=handle,
                                    target_ref=user_ref,
                                    target_name=dest_group,
                                    error_message=err_lbl,
                                )
                            break
                        except Exception as exc:
                            raw_e = str(exc)
                            async with state_lock:
                                failed += 1
                            await self._record(
                                tenant_id,
                                task_id,
                                record_type="invite",
                                status="failed",
                                account_id=acc.id,
                                account_handle=handle,
                                target_ref=user_ref,
                                target_name=dest_group,
                                error_message=_localize_tg_error(raw_e),
                                meta={"raw_error": raw_e[:400]},
                            )

                        # Progress update + humanized jitter sleep before next invite
                        delay = round(interval_s * random.uniform(0.75, 1.25), 1)
                        nxt_iso = (utcnow() + timedelta(seconds=delay)).isoformat() if not contact_queue.empty() else ""
                        await _push_progress(
                            f"并发 {active_workers_cnt} 号拉人中 · 已成功 {done} / 跳过 {skipped} / 失败 {failed}（当前：{handle} → {user_ref}）",
                            live_stage="inviting",
                            next_run_at=nxt_iso,
                            next_target=user_ref,
                        )
                        if not stop_task_flag and used_by_acc < invites_per_acc and not contact_queue.empty():
                            await asyncio.sleep(delay)

                except Exception as exc:
                    if not stop_task_flag:
                        await self._log(
                            tenant_id,
                            "warn",
                            "INVITE_WORKER_ERR",
                            f"邀请号 {handle} 准备异常，自动换下一号：{_localize_tg_error(str(exc))}",
                        )
                        async with state_lock:
                            auto_switches += 1
                finally:
                    await _demote_temp_admin(acc.id)
                    async with state_lock:
                        active_workers_cnt = max(0, active_workers_cnt - 1)

                if not enable_rotation:
                    return

        slot_count = min(max_concurrent, len(worker_candidates), len(pending_list))
        if need_admin_mode:
            slot_count = min(slot_count, 10)  # Sliding window cap well below Telegram's 50-admin limit
        try:
            await asyncio.gather(*(_worker_slot(i) for i in range(max(1, slot_count))))
        finally:
            for aid in list(promoted_admins.keys()):
                await _demote_temp_admin(aid)

        remaining_after = contact_queue.qsize()
        if stop_task_flag:
            await _push_progress(
                stop_reason or "批量邀请已暂停",
                live_stage="paused",
                status_override="paused",
            )
            return

        if remaining_after > 0:
            msg = (
                f"本轮号池已筛查 {pool_cursor}/{len(worker_candidates)} 号且无可用在线号"
                f"（成功 {done} · 跳过 {skipped} · 失败 {failed} · 自动换号 {auto_switches} · 自动换网 {auto_net_switches} · 剩余 {remaining_after} 人待续）"
            )
            await self._log(tenant_id, "warn", "INVITE_POOL_EXHAUSTED", f"「{task_name}」{msg}")
            await _push_progress(msg, live_stage="paused", status_override="paused")
            return

        final_msg = f"批量邀请已完成：成功 {done} · 跳过 {skipped} · 失败 {failed}（自动换号 {auto_switches} 次 · 自动换网 {auto_net_switches} 次）"
        await self._log(tenant_id, "info", "TASK_COMPLETED", f"「{task_name}」{final_msg}")
        await _push_progress(final_msg, live_stage="completed", status_override="completed")

    # Legacy single-account alias kept for backward compatibility
    async def _exec_bulk_invite(
        self, tenant_id: str, task_id: str, account_id: str, acc_handle: str, client, config: dict
    ) -> None:
        await self._exec_bulk_invite_dynamic(tenant_id, task_id, "批量邀请", "", config)

    @staticmethod
    def _format_account_persona(p: dict[str, Any] | None, fallback: str) -> str:
        if not isinstance(p, dict) or not p:
            return fallback
        parts: list[str] = []
        if p.get("nickname") or p.get("assistant_name"):
            parts.append(f"昵称：{p.get('nickname') or p.get('assistant_name')}")
        if p.get("occupation"):
            parts.append(f"职业身份：{p['occupation']}")
        elif p.get("identity_text"):
            parts.append(f"身份定位：{p['identity_text']}")
        meta_bits = [str(p[k]).strip() for k in ("gender", "age", "city") if p.get(k)]
        if meta_bits:
            parts.append("基础信息：" + " / ".join(meta_bits))
        if p.get("background"):
            parts.append(f"背景经历：{str(p['background'])[:300]}")
        for label, key in (("擅长领域", "expertise_tags"), ("性格特征", "personality_tags"), ("擅长方向", "expertise")):
            val = p.get(key)
            if val:
                parts.append(f"{label}：{val}")
        if p.get("speaking_style") or p.get("tone"):
            parts.append(f"说话风格：{str(p.get('speaking_style') or p.get('tone'))[:350]}")
        if p.get("reply_length"):
            parts.append(f"回复长度偏好：{p['reply_length']}")
        if p.get("emoji_frequency"):
            parts.append(f"表情使用频率：{p['emoji_frequency']}")
        if p.get("interaction_principles") or p.get("response_rules"):
            parts.append(f"互动原则：{str(p.get('interaction_principles') or p.get('response_rules'))[:320]}")
        if p.get("lead_principles"):
            parts.append(f"引流原则：{str(p['lead_principles'])[:200]}")
        if p.get("prohibited_behaviors") or p.get("prohibited_content"):
            parts.append(f"禁止行为：{p.get('prohibited_behaviors') or p.get('prohibited_content')}")
        if p.get("special_restrictions"):
            parts.append(f"特殊限制：{str(p['special_restrictions'])[:200]}")
        return "\n".join(parts) if parts else fallback

    # 6. AI Group Engagement (Multi-account per-group assignment + individual account AI personas!)
    async def _exec_group_engagement_dynamic(
        self, tenant_id: str, task_id: str, task_name: str, group_name: str, config: dict
    ) -> None:
        targets = _extract_group_links(config)
        ge = config.get("group_engagement_config") or {}
        auto_send = bool(ge.get("auto_send_enabled", False))
        interval_s = max(30, int(ge.get("analysis_interval_seconds") or 120))
        daily_limit = int(ge.get("daily_auto_reply_limit") or 6)
        win_start = str(ge.get("active_window_start") or "")
        win_end = str(ge.get("active_window_end") or "")
        fallback_persona = str(config.get("persona") or config.get("message") or "友好专业的群成员")
        raw_map = config.get("group_account_map") if isinstance(config.get("group_account_map"), dict) else {}
        norm_map: dict[str, str] = {}
        for k, v in raw_map.items():
            nk = _norm_group_key(str(k))
            if nk and str(v or "").strip():
                norm_map[nk] = str(v).strip()

        # Resolve per-group assigned accounts (falling back to joined holder or group account)
        group_assignments: list[tuple[str, str]] = []  # (group_link, account_id)
        needed_acc_ids: set[str] = set()
        async with saas_db.SessionLocal() as db:
            await set_tenant_context(db, tenant_id)
            ajg_rows = (await db.scalars(select(AccountJoinedGroup).where(AccountJoinedGroup.tenant_id == tenant_id))).all()
            holders_by_key: dict[str, list[str]] = {}
            for j in ajg_rows:
                jk = _norm_group_key(j.link)
                if jk:
                    holders_by_key.setdefault(jk, []).append(j.account_id)
            fallback_acc = await db.scalar(
                select(Account)
                .where(Account.tenant_id == tenant_id, Account.session_cipher.is_not(None))
                .order_by(Account.joined_group_count.desc())
                .limit(1)
            )
            fallback_acc_id = fallback_acc.id if fallback_acc else ""
            for gl in targets:
                nk = _norm_group_key(gl)
                aid = norm_map.get(nk) or (holders_by_key.get(nk) or [fallback_acc_id])[0]
                if aid:
                    group_assignments.append((gl, aid))
                    needed_acc_ids.add(aid)

        if not group_assignments:
            await self._update_task_progress(
                tenant_id,
                task_id,
                {
                    "covered_groups": len(targets),
                    "active_hours": "已暂停",
                    "live_message": "未配置目标群或可用互动小号，已暂停",
                },
                status="paused",
            )
            return

        # Pre-warm proxy routes and connect needed accounts
        offline_ids = [aid for aid in needed_acc_ids if telegram_pool.get_live_client(tenant_id, aid) is None]
        if offline_ids:
            try:
                async with saas_db.SessionLocal() as db:
                    await set_tenant_context(db, tenant_id)
                    await prewarm_accounts_proxy_routes(db, tenant_id, offline_ids)
            except Exception:
                pass

        clients_by_acc: dict[str, tuple[str, Any]] = {}  # acc_id -> (handle, client)
        for aid in needed_acc_ids:
            async with saas_db.SessionLocal() as db:
                await set_tenant_context(db, tenant_id)
                acc = await db.get(Account, aid)
                if acc is None:
                    continue
                cli = telegram_pool.get_live_client(tenant_id, aid)
                if cli is None and acc.session_cipher:
                    try:
                        await telegram_pool.connect_account_real(db, tenant_id, acc, fast_dispatch=True)
                        cli = telegram_pool.get_live_client(tenant_id, aid)
                    except Exception:
                        cli = None
                if cli is not None:
                    clients_by_acc[aid] = (acc.handle or acc.phone, cli)

        if not clients_by_acc:
            await self._update_task_progress(
                tenant_id,
                task_id,
                {
                    "covered_groups": len(targets),
                    "active_hours": "已暂停",
                    "live_message": "所选互动小号均未能上线，已暂停",
                },
                status="paused",
            )
            return

        hits = 0
        pending_review = 0
        sent_total = 0
        failed = 0
        await self._update_task_progress(
            tenant_id,
            task_id,
            {
                "covered_groups": len(targets),
                "active_hours": "互动中",
                "hits": hits,
                "pending_review": pending_review,
                "sent_total": sent_total,
                "failed": failed,
                "live_message": f"已上线 {len(clients_by_acc)} 个互动小号，正在按群人设监测 {len(group_assignments)} 个目标群",
            },
        )

        while True:
            if win_start and win_end and not _in_active_window(win_start, win_end):
                await asyncio.sleep(60)
                continue
            for group, aid in group_assignments:
                if daily_limit > 0 and sent_total >= daily_limit * max(1, len(group_assignments)):
                    break
                pair = clients_by_acc.get(aid)
                if not pair:
                    continue
                acc_handle, cli = pair
                try:
                    # Load latest per-account AI persona so live persona edits take effect immediately
                    async with saas_db.SessionLocal() as db:
                        await set_tenant_context(db, tenant_id)
                        acc_row = await db.get(Account, aid)
                        persona_text = self._format_account_persona(
                            acc_row.ai_persona if acc_row else None, fallback_persona
                        )
                    recent = [m.raw_text.strip() async for m in cli.iter_messages(group, limit=8) if m.raw_text]
                    if not recent:
                        continue
                    async with saas_db.SessionLocal() as db:
                        await set_tenant_context(db, tenant_id)
                        should_reply, reply_text, _ = await evaluate_group_engagement(
                            db, tenant_id, persona=persona_text, recent_messages=list(reversed(recent))
                        )
                    if should_reply and reply_text:
                        hits += 1
                        if auto_send:
                            await cli.send_message(group, reply_text)
                            sent_total += 1
                            await self._record(
                                tenant_id,
                                task_id,
                                record_type="opportunity",
                                status="approved",
                                account_id=aid,
                                account_handle=acc_handle,
                                target_ref=group,
                                keyword_or_action=str(ge.get("detection_mode") or "hybrid"),
                                content=reply_text,
                                meta={"source_text": recent[0][:200], "confidence": 90},
                            )
                        else:
                            pending_review += 1
                            await self._record(
                                tenant_id,
                                task_id,
                                record_type="opportunity",
                                status="pending_review",
                                account_id=aid,
                                account_handle=acc_handle,
                                target_ref=group,
                                keyword_or_action=str(ge.get("detection_mode") or "hybrid"),
                                content=reply_text,
                                meta={"source_text": recent[0][:200], "confidence": 85},
                            )
                        await self._update_task_progress(
                            tenant_id,
                            task_id,
                            {
                                "covered_groups": len(targets),
                                "active_hours": "互动中",
                                "hits": hits,
                                "pending_review": pending_review,
                                "sent_total": sent_total,
                                "failed": failed,
                                "live_message": f"{acc_handle} 在 {group} 生成互动建议（已发 {sent_total} · 待审 {pending_review}）",
                            },
                        )
                except Exception as exc:
                    failed += 1
                    await self._log(tenant_id, "warn", "AI_ENGAGE_SKIP", f"群 {group}（{acc_handle}）AI 互动跳过：{exc}")
                await asyncio.sleep(15)
            await asyncio.sleep(interval_s)

    # Legacy alias
    async def _exec_group_engagement(
        self, tenant_id: str, task_id: str, account_id: str, acc_handle: str, client, config: dict
    ) -> None:
        await self._exec_group_engagement_dynamic(tenant_id, task_id, "", "", config)

    # 7. Account Nurture (True multi-account batch rotation, auto-network-switch, 5 humanized actions,
    #    real chat-context AI generation, typing simulation, conflict avoidance & clean batch teardown)
    async def _exec_nurture_dynamic(
        self, tenant_id: str, task_id: str, task_name: str, group_name: str, config: dict[str, Any]
    ) -> None:
        na = config.get("nurture_actions_config") if isinstance(config.get("nurture_actions_config"), dict) else {}
        strategy = str(config.get("nurture_strategy") or "moderate").strip().lower()
        batch_size = max(1, min(50, int(config.get("nurture_online_batch_size") or 10)))
        # Unified batch rotation window (minutes): prefer duration, fallback to legacy rotation_interval
        batch_duration_min = max(
            5,
            min(
                240,
                int(
                    config.get("nurture_online_duration_minutes")
                    or config.get("nurture_rotation_interval_minutes")
                    or 45
                ),
            ),
        )
        default_act_interval = 180 if strategy == "conservative" else 45 if strategy == "aggressive" else 90
        default_max_acts = 3 if strategy == "conservative" else 8 if strategy == "aggressive" else 5
        action_interval_s = max(15, min(3600, int(na.get("action_interval_seconds") or default_act_interval)))
        max_actions_per_batch = max(1, min(30, int(na.get("max_actions_per_batch") or default_max_acts)))

        do_read = bool(na.get("read_messages", True))
        do_react = bool(na.get("react_to_messages", True))
        do_send = bool(na.get("send_message_to_group", False))
        do_reply = bool(na.get("reply_to_group_messages", False))
        do_join = bool(na.get("join_group", False))

        if not any((do_read, do_react, do_send, do_reply, do_join)):
            msg = "未勾选任何养号互动动作，请至少启用 1 项动作后重新启动"
            await self._log(tenant_id, "warn", "NURTURE_NO_ACTIONS", f"「{task_name}」{msg}")
            await self._update_task_progress(
                tenant_id,
                task_id,
                {"live_stage": "paused", "live_message": msg, "active_hours": "已暂停"},
                status="paused",
            )
            return

        gen_mode = str(na.get("message_generation_mode") or "ai").strip().lower()
        ai_prompt = str(na.get("ai_prompt") or "你是一个对该话题感兴趣的普通用户，用简短自然的语言参与讨论。").strip()
        tpl_lines = [
            ln.strip()
            for ln in str(na.get("message_templates") or "这个话题很有意思\n学习了\n感谢分享").splitlines()
            if ln.strip()
        ]
        config_targets = _extract_group_links(config)
        group_source = str(config.get("nurture_group_source") or "auto").strip().lower()
        selected_group_ids = [str(x).strip() for x in (config.get("account_group_ids") or []) if str(x).strip()]
        emojis_pool = ["👍", "❤️", "🔥", "👏", "👀", "🎉", "👌"]
        fatal_risks = {"BANNED", "FROZEN", "UNAUTHORIZED", "INVALID"}

        # Restore cumulative counters across pauses so telemetry never resets to 0 unexpectedly
        started_at = utcnow()
        actions = 0
        reads = 0
        reactions = 0
        msgs_sent = 0
        replies_sent = 0
        joins = 0
        failed_actions = 0
        round_num = 0
        auto_net_switches = 0
        skipped_bad_accounts = 0
        nurtured_acc_ids: set[str] = set()
        try:
            async with saas_db.SessionLocal() as db:
                await set_tenant_context(db, tenant_id)
                t_row = await db.get(Task, task_id)
                if t_row and isinstance(t_row.metrics, dict):
                    pm = t_row.metrics
                    actions = int(pm.get("hits") or 0)
                    reads = int(pm.get("reads") or 0)
                    reactions = int(pm.get("reactions") or 0)
                    msgs_sent = int(pm.get("messages_sent") or 0)
                    replies_sent = int(pm.get("replies_sent") or 0)
                    joins = int(pm.get("joins") or 0)
                    failed_actions = int(pm.get("failed") or 0)
                    round_num = int(pm.get("round") or 0)
                    auto_net_switches = int(pm.get("auto_network_switches") or 0)
        except Exception:
            pass

        def _fmt_elapsed() -> str:
            mins = max(1, int((utcnow() - started_at).total_seconds() // 60))
            if mins < 60:
                return f"{mins}m"
            return f"{mins // 60}h{mins % 60:02d}m"

        state_lock = asyncio.Lock()
        batch_idx = 0
        batch_total = 0
        pool_total = 0
        current_online_cnt = 0
        next_rotation_iso = ""

        async def _push_progress(live_msg: str, *, live_stage: str = "nurturing", status_override: str | None = None) -> None:
            await self._update_task_progress(
                tenant_id,
                task_id,
                {
                    "covered_groups": len(config_targets),
                    "pool_total": pool_total,
                    "batch_index": batch_idx,
                    "batch_total": batch_total,
                    "online_accounts": current_online_cnt,
                    "nurtured_accounts": len(nurtured_acc_ids),
                    "round": round_num,
                    "hits": actions,
                    "reads": reads,
                    "reactions": reactions,
                    "messages_sent": msgs_sent,
                    "replies_sent": replies_sent,
                    "joins": joins,
                    "failed": failed_actions,
                    "auto_network_switches": auto_net_switches,
                    "skipped_accounts": skipped_bad_accounts,
                    "active_hours": _fmt_elapsed(),
                    "next_run_at": next_rotation_iso,
                    "live_stage": live_stage,
                    "live_message": live_msg,
                },
                status=status_override,
            )

        async def _load_candidate_pool() -> list[Account]:
            """Load eligible accounts from selected groups while avoiding fatal/cooled/busy accounts."""
            now_utc = utcnow()
            async with saas_db.SessionLocal() as db:
                await set_tenant_context(db, tenant_id)
                from saas.runtime.proxy_engine import has_available_proxies, visible_proxy_clause

                proxies_exist = await has_available_proxies(db, tenant_id)
                valid_proxy_ids: set[str] = set()
                if proxies_exist:
                    p_rows = (
                        await db.scalars(
                            select(ProxyServer).where(
                                visible_proxy_clause(tenant_id),
                                ProxyServer.enabled.is_(True),
                            )
                        )
                    ).all()
                    valid_proxy_ids = {p.id for p in p_rows}

                # Collect account IDs currently leased or explicitly used by running higher-priority tasks
                busy_acc_ids: set[str] = set()
                lease_rows = (
                    await db.scalars(
                        select(AccountLease.account_id).where(
                            AccountLease.tenant_id == tenant_id,
                            AccountLease.expires_at > now_utc,
                        )
                    )
                ).all()
                busy_acc_ids.update(str(x) for x in lease_rows)

                other_running = (
                    await db.scalars(
                        select(Task).where(
                            Task.tenant_id == tenant_id,
                            Task.status == "running",
                            Task.id != task_id,
                            Task.kind != "account_nurture",
                        )
                    )
                ).all()
                for ot in other_running:
                    ocfg = ot.config if isinstance(ot.config, dict) else {}
                    for aid in ocfg.get("account_ids") or []:
                        if aid:
                            busy_acc_ids.add(str(aid))
                    if ocfg.get("creator_account_id"):
                        busy_acc_ids.add(str(ocfg["creator_account_id"]))

                q = select(Account).where(Account.tenant_id == tenant_id)
                if selected_group_ids:
                    ag_rows = (
                        await db.scalars(
                            select(AccountGroup).where(
                                AccountGroup.tenant_id == tenant_id,
                                AccountGroup.id.in_(selected_group_ids),
                            )
                        )
                    ).all()
                    g_names = [g.name for g in ag_rows if g.name]
                    conds = [Account.group_id.in_(selected_group_ids)]
                    if g_names:
                        conds.append(Account.group_name.in_(g_names))
                    q = q.where(or_(*conds))
                elif group_name and group_name not in {"all", "全部"}:
                    q = q.where(Account.group_name == group_name)

                raw_rows = list((await db.scalars(q)).all())

            eligible: list[Account] = []
            for a in raw_rows:
                if a.id in busy_acc_ids:
                    continue
                if not a.session_cipher or a.session_format not in {"string", "sqlite_file"}:
                    continue
                if proxies_exist and (not a.proxy_id or a.proxy_id not in valid_proxy_ids):
                    continue
                rc = str(a.risk_code or "").upper()
                if rc in fatal_risks:
                    continue
                if rc == "FLOOD_WAIT" and a.updated_at is not None:
                    upd_dt = a.updated_at if a.updated_at.tzinfo else a.updated_at.replace(tzinfo=timezone.utc)
                    if (now_utc - upd_dt).total_seconds() < 6 * 3600:
                        continue
                eligible.append(a)

            # Prefer healthy/clean accounts first
            eligible.sort(
                key=lambda a: (
                    0 if not a.risk_code else 1,
                    0 if telegram_pool.get_live_client(tenant_id, a.id) is not None else 1,
                    -int(a.joined_group_count or 0),
                )
            )
            return eligible

        async def _load_account_own_groups(acc_id: str) -> tuple[list[str], dict[str, str]]:
            async with saas_db.SessionLocal() as db:
                await set_tenant_context(db, tenant_id)
                rows = (
                    await db.scalars(
                        select(AccountJoinedGroup).where(
                            AccountJoinedGroup.tenant_id == tenant_id,
                            AccountJoinedGroup.account_id == acc_id,
                        )
                    )
                ).all()
                links: list[str] = []
                chat_id_by_key: dict[str, str] = {}
                for r in rows:
                    if r.permission in {"禁言/受限", "readonly", "restricted"}:
                        continue
                    lnk = (r.link or "").strip()
                    if lnk:
                        links.append(lnk)
                        if r.tg_chat_id:
                            chat_id_by_key[_norm_group_key(lnk)] = str(r.tg_chat_id).strip()
                return links, chat_id_by_key

        def _is_private_invite_link(raw: str) -> bool:
            s = (raw or "").strip().lower()
            return "/+" in s or "joinchat/" in s

        def _extract_invite_hash(raw: str) -> str:
            s = (raw or "").strip().rstrip("/")
            if "joinchat/" in s.lower():
                return s.split("joinchat/", 1)[-1].split("?", 1)[0].strip("/")
            if "/+" in s:
                return s.rsplit("/+", 1)[-1].split("?", 1)[0].strip("/")
            return ""

        async def _resolve_nurture_entity(
            cli: Any, link: str, chat_id_hint: str = "", entity_cache: dict[str, Any] | None = None
        ) -> Any:
            gk = _norm_group_key(link)
            if entity_cache is not None and gk in entity_cache:
                return entity_cache[gk]
            ent = None
            if chat_id_hint and chat_id_hint.lstrip("-").isdigit():
                try:
                    ent = await asyncio.wait_for(cli.get_entity(int(chat_id_hint)), timeout=15)
                except Exception:
                    ent = None
            if ent is None and _is_private_invite_link(link):
                inv_h = _extract_invite_hash(link)
                if inv_h:
                    chk = await asyncio.wait_for(cli(CheckChatInviteRequest(inv_h)), timeout=15)
                    if isinstance(chk, ChatInviteAlready) and getattr(chk, "chat", None) is not None:
                        ent = chk.chat
                    else:
                        raise RuntimeError("账号尚未加入该私有群，请勾选「加入新群组」或先加群")
            if ent is None:
                ent = await asyncio.wait_for(cli.get_entity(link), timeout=15)
            if entity_cache is not None and ent is not None:
                entity_cache[gk] = ent
            return ent

        async def _generate_contextual_nurture_text(
            recent_lines: list[str], reply_to_text: str = ""
        ) -> str:
            fallback = random.choice(tpl_lines) if tpl_lines else "很有启发，学习了"
            if gen_mode != "ai":
                return fallback
            try:
                ctx_block = "\n".join(f"- {ln}" for ln in recent_lines[:8]) if recent_lines else "（群内正在日常讨论）"
                if reply_to_text:
                    user_msg = (
                        f"群内最近讨论：\n{ctx_block}\n\n"
                        f"请你以真实普通群成员的身份，针对下面这条消息写一条 6~22 字的简短自然中文或同语种回复（不要带引号、不要加前缀、不要像客服或广告）：\n"
                        f"「{reply_to_text[:200]}」"
                    )
                else:
                    user_msg = (
                        f"群内最近讨论：\n{ctx_block}\n\n"
                        f"请你以真实普通群成员的身份，结合群内话题顺着说一句 6~25 字的简短自然发言（与群内语言一致、不要带引号、不要像客服或广告）。"
                    )
                async with saas_db.SessionLocal() as db:
                    await set_tenant_context(db, tenant_id)
                    out, _meta = await generate_tenant_reply(
                        db,
                        tenant_id,
                        history=[
                            {"role": "system", "content": ai_prompt},
                            {"role": "user", "content": user_msg},
                        ],
                    )
                clean = str(out or "").strip().strip('"').strip("“”").strip()
                if clean and len(clean) <= 180 and "未配置" not in clean and "API Key" not in clean:
                    return clean
            except Exception:
                pass
            return fallback

        def _choose_weighted_action(*, can_send_or_reply: bool) -> str | None:
            pool_w: list[tuple[str, int]] = []
            if do_read:
                pool_w.append(("read_messages", 35))
            if do_react:
                pool_w.append(("react_to_messages", 30))
            if can_send_or_reply and do_reply:
                pool_w.append(("reply_to_group_messages", 20))
            if can_send_or_reply and do_send:
                pool_w.append(("send_message_to_group", 15))
            if not pool_w:
                return None
            names = [p[0] for p in pool_w]
            weights = [p[1] for p in pool_w]
            return random.choices(names, weights=weights, k=1)[0]

        async def _teardown_batch(brought_ids: set[str]) -> None:
            if not brought_ids:
                return
            sem = asyncio.Semaphore(5)

            async def _disc(aid: str) -> None:
                async with sem:
                    try:
                        async with saas_db.SessionLocal() as db:
                            await set_tenant_context(db, tenant_id)
                            a_row = await db.get(Account, aid)
                            if a_row is not None:
                                await telegram_pool.disconnect_account_real(db, tenant_id, a_row)
                    except Exception:
                        pass

            await asyncio.gather(*(_disc(aid) for aid in list(brought_ids)), return_exceptions=True)

        brought_online_by_nurture: set[str] = set()
        try:
            while True:
                pool = await _load_candidate_pool()
                pool_total = len(pool)
                if not pool:
                    msg = "所选养号分组内无可用账号（可能均已失效、未绑定代理、冷却中或正被其他任务占用）"
                    await self._log(tenant_id, "warn", "NURTURE_NO_ACCOUNTS", f"「{task_name}」{msg}")
                    await _push_progress(msg, live_stage="paused", status_override="paused")
                    return

                round_num += 1
                batches = [pool[i : i + batch_size] for i in range(0, len(pool), batch_size)]
                batch_total = len(batches)

                await self._log(
                    tenant_id,
                    "info",
                    "NURTURE_ROUND_STARTED",
                    f"养号「{task_name}」开始第 {round_num} 轮：共 {pool_total} 号，分 {batch_total} 批（每批 {batch_size} 号 · 轮换 {batch_duration_min} 分钟）",
                )

                for b_i, batch_accounts in enumerate(batches, start=1):
                    batch_idx = b_i
                    current_online_cnt = 0
                    brought_online_by_nurture = set()
                    next_rotation_iso = (utcnow() + timedelta(minutes=batch_duration_min)).isoformat()

                    await _push_progress(
                        f"第 {round_num} 轮 · 第 {batch_idx}/{batch_total} 批：正在并发上线 {len(batch_accounts)} 个账号（自动换网保护中）...",
                        live_stage="connecting",
                    )

                    # Prewarm proxy routes for this batch
                    offline_pairs = [
                        (a.proxy_id, a.proxy_node_key or "")
                        for a in batch_accounts
                        if telegram_pool.get_live_client(tenant_id, a.id) is None and a.proxy_id
                    ]
                    if offline_pairs:
                        try:
                            async with saas_db.SessionLocal() as db:
                                await set_tenant_context(db, tenant_id)
                                await prewarm_accounts_proxy_routes(db, tenant_id, offline_pairs)
                        except Exception:
                            pass

                    # Connect batch with bounded 5-way concurrency + auto network switch
                    conn_sem = asyncio.Semaphore(5)
                    ready_workers: list[tuple[Account, str, Any]] = []

                    async def _bring_up(acc: Account) -> None:
                        nonlocal auto_net_switches, skipped_bad_accounts, current_online_cnt
                        handle = acc.handle or acc.phone or acc.display_name
                        async with conn_sem:
                            was_live = telegram_pool.get_live_client(tenant_id, acc.id) is not None
                            if was_live:
                                cli = telegram_pool.get_live_client(tenant_id, acc.id)
                                if cli is not None:
                                    async with state_lock:
                                        ready_workers.append((acc, handle, cli))
                                        current_online_cnt = len(ready_workers)
                                    return

                            async def _on_st(_st: str, msg_txt: str) -> None:
                                await _push_progress(
                                    f"第 {round_num} 轮 · 第 {batch_idx}/{batch_total} 批：{msg_txt}",
                                    live_stage="connecting",
                                )

                            cli, err_info, net_sw, _new_lbl = await self._ensure_account_online(
                                tenant_id,
                                acc.id,
                                task_name,
                                auto_switch_network=True,
                                max_network_switches=2,
                                transient_retry_limit=1,
                                on_stage=_on_st,
                            )
                            if net_sw:
                                async with state_lock:
                                    auto_net_switches += net_sw
                            if cli is None:
                                async with state_lock:
                                    skipped_bad_accounts += 1
                                short_e = (err_info or {}).get("short") or "上线失败"
                                await self._log(
                                    tenant_id,
                                    "warn",
                                    "NURTURE_ACC_SKIP",
                                    f"养号「{task_name}」跳过异常号 {handle}：{short_e}",
                                )
                                return
                            async with state_lock:
                                brought_online_by_nurture.add(acc.id)
                                ready_workers.append((acc, handle, cli))
                                current_online_cnt = len(ready_workers)

                    await asyncio.gather(*(_bring_up(a) for a in batch_accounts))

                    if not ready_workers:
                        await _push_progress(
                            f"第 {round_num} 轮 · 第 {batch_idx}/{batch_total} 批无可用上线账号，自动切入下一批...",
                            live_stage="rotating",
                        )
                        await asyncio.sleep(3)
                        continue

                    batch_deadline = utcnow() + timedelta(minutes=batch_duration_min)
                    next_rotation_iso = batch_deadline.isoformat()
                    await _push_progress(
                        f"第 {round_num} 轮 · 第 {batch_idx}/{batch_total} 批已上线 {len(ready_workers)}/{len(batch_accounts)} 号，开始拟人养号互动...",
                        live_stage="nurturing",
                    )

                    # Run per-account humanized warmup concurrently across this batch
                    async def _warmup_account(acc: Account, handle: str, cli: Any, slot_idx: int) -> None:
                        nonlocal actions, reads, reactions, msgs_sent, replies_sent, joins, failed_actions
                        # Stagger account starts so batch never spikes simultaneously
                        await asyncio.sleep(random.uniform(1.0, min(14.0, 2.5 * (slot_idx + 1))))

                        own_links, own_chat_ids = await _load_account_own_groups(acc.id)
                        own_keys = {_norm_group_key(x) for x in own_links if x}
                        entity_cache: dict[str, Any] = {}

                        # Deterministic per-account rotation of configured targets so accounts spread out
                        ordered_cfg_targets = list(config_targets)
                        if ordered_cfg_targets:
                            offset = abs(hash(acc.id)) % len(ordered_cfg_targets)
                            ordered_cfg_targets = ordered_cfg_targets[offset:] + ordered_cfg_targets[:offset]

                        use_own_only = group_source == "own_groups" or (group_source == "auto" and not ordered_cfg_targets)
                        interactive_groups: list[str] = []
                        if use_own_only:
                            interactive_groups = list(own_links)
                            random.shuffle(interactive_groups)
                        else:
                            # First include configured targets the account is already in (DB record OR live CheckChatInviteAlready)
                            for tg in ordered_cfg_targets:
                                gk = _norm_group_key(tg)
                                if gk in own_keys:
                                    interactive_groups.append(tg)
                                elif _is_private_invite_link(tg):
                                    inv_h = _extract_invite_hash(tg)
                                    if inv_h:
                                        try:
                                            chk = await asyncio.wait_for(cli(CheckChatInviteRequest(inv_h)), timeout=12)
                                            if isinstance(chk, ChatInviteAlready) and getattr(chk, "chat", None) is not None:
                                                entity_cache[gk] = chk.chat
                                                own_keys.add(gk)
                                                interactive_groups.append(tg)
                                        except Exception:
                                            pass
                            # If join_group enabled, join at most 1 new target group per batch (safe pacing!)
                            if do_join:
                                unjoined = [tg for tg in ordered_cfg_targets if _norm_group_key(tg) not in own_keys]
                                if unjoined:
                                    join_target = unjoined[0]
                                    try:
                                        if _is_private_invite_link(join_target):
                                            inv_h = _extract_invite_hash(join_target)
                                            upd = await asyncio.wait_for(cli(ImportChatInviteRequest(inv_h)), timeout=18)
                                            chats = getattr(upd, "chats", None) or []
                                            ent = chats[0] if chats else None
                                            if ent is None:
                                                chk2 = await asyncio.wait_for(cli(CheckChatInviteRequest(inv_h)), timeout=12)
                                                ent = getattr(chk2, "chat", None)
                                        else:
                                            ent = await asyncio.wait_for(cli.get_entity(join_target), timeout=15)
                                            await asyncio.wait_for(cli(JoinChannelRequest(ent)), timeout=18)
                                        gk_j = _norm_group_key(join_target)
                                        if ent is not None:
                                            entity_cache[gk_j] = ent
                                        interactive_groups.insert(0, join_target)
                                        own_keys.add(gk_j)
                                        # Persist joined group membership
                                        try:
                                            async with saas_db.SessionLocal() as db:
                                                await set_tenant_context(db, tenant_id)
                                                canon = canonicalize_tg_group_link(join_target) or join_target
                                                exists_jg = await db.scalar(
                                                    select(AccountJoinedGroup).where(
                                                        AccountJoinedGroup.tenant_id == tenant_id,
                                                        AccountJoinedGroup.account_id == acc.id,
                                                        AccountJoinedGroup.link == canon,
                                                    )
                                                )
                                                if exists_jg is None:
                                                    db.add(
                                                        AccountJoinedGroup(
                                                            tenant_id=tenant_id,
                                                            account_id=acc.id,
                                                            tg_chat_id=str(getattr(ent, "id", "") or ""),
                                                            title=str(getattr(ent, "title", "") or join_target)[:200],
                                                            link=canon,
                                                            permission="sendable",
                                                        )
                                                    )
                                                    await db.commit()
                                        except Exception:
                                            pass
                                        async with state_lock:
                                            joins += 1
                                            actions += 1
                                            nurtured_acc_ids.add(acc.id)
                                        await self._record(
                                            tenant_id,
                                            task_id,
                                            record_type="nurture_action",
                                            status="success",
                                            account_id=acc.id,
                                            account_handle=handle,
                                            target_ref=join_target,
                                            target_name=str(getattr(ent, "title", "") or join_target)[:120],
                                            keyword_or_action="join_group",
                                            content="错峰加入新养号群",
                                        )
                                        await _push_progress(
                                            f"第 {round_num} 轮 · 第 {batch_idx}/{batch_total} 批：{handle} 已加入新群 {join_target}（累计动作 {actions}）"
                                        )
                                        await asyncio.sleep(random.uniform(4.0, 9.0))
                                    except UserAlreadyParticipantError:
                                        gk_j = _norm_group_key(join_target)
                                        interactive_groups.insert(0, join_target)
                                        own_keys.add(gk_j)
                                    except (FloodWaitError, PeerFloodError) as exc:
                                        wait_s = max(int(getattr(exc, "seconds", 300) or 300), 60)
                                        await self._mark_account_flood(tenant_id, acc.id, wait_s)
                                        async with state_lock:
                                            failed_actions += 1
                                        await self._record(
                                            tenant_id,
                                            task_id,
                                            record_type="nurture_action",
                                            status="failed",
                                            account_id=acc.id,
                                            account_handle=handle,
                                            target_ref=join_target,
                                            keyword_or_action="join_group",
                                            error_message=f"加群触发频控冷却（{wait_s}s）",
                                        )
                                        return
                                    except Exception as exc:
                                        async with state_lock:
                                            failed_actions += 1
                                        await self._record(
                                            tenant_id,
                                            task_id,
                                            record_type="nurture_action",
                                            status="failed",
                                            account_id=acc.id,
                                            account_handle=handle,
                                            target_ref=join_target,
                                            keyword_or_action="join_group",
                                            error_message=_localize_tg_error(str(exc)),
                                        )
                            # Smart fallback when account hasn't joined any configured target and join_group is off:
                            if not interactive_groups:
                                public_targets = [tg for tg in ordered_cfg_targets if not _is_private_invite_link(tg)]
                                if group_source == "auto" and own_links:
                                    # Gracefully warm up using account's own joined groups instead of failing on unjoined private links!
                                    interactive_groups = list(own_links)
                                    random.shuffle(interactive_groups)
                                elif public_targets:
                                    interactive_groups = public_targets[:5]
                                else:
                                    # Only unjoined private invite links configured & join_group disabled -> record 1 clear notice and stop
                                    async with state_lock:
                                        failed_actions += 1
                                    await self._record(
                                        tenant_id,
                                        task_id,
                                        record_type="nurture_action",
                                        status="failed",
                                        account_id=acc.id,
                                        account_handle=handle,
                                        target_ref=ordered_cfg_targets[0],
                                        keyword_or_action="join_group",
                                        error_message="账号尚未加入该私有目标群，请勾选「加入新群组」以便自动错峰进群，或改为「仅养账号自身已加群」",
                                    )
                                    return

                        if not interactive_groups:
                            return

                        blocked_send_groups: set[str] = set()
                        blocked_react_groups: set[str] = set()
                        done_acts_this_acc = 0

                        while interactive_groups and done_acts_this_acc < max_actions_per_batch and utcnow() < batch_deadline:
                            g_link = random.choice(interactive_groups)
                            g_key = _norm_group_key(g_link)
                            can_speak_here = g_key not in blocked_send_groups
                            act = _choose_weighted_action(can_send_or_reply=can_speak_here)
                            if act is None:
                                break
                            if act == "react_to_messages" and g_key in blocked_react_groups:
                                act = "read_messages" if do_read else None
                                if act is None:
                                    break

                            try:
                                ent = await _resolve_nurture_entity(
                                    cli, g_link, own_chat_ids.get(g_key, ""), entity_cache
                                )
                                g_title = str(getattr(ent, "title", "") or g_link)[:120]
                                recent_msgs = [m async for m in cli.iter_messages(ent, limit=8)]

                                if act == "read_messages":
                                    if recent_msgs:
                                        await asyncio.sleep(random.uniform(1.5, 3.8))
                                        await asyncio.wait_for(
                                            cli.send_read_acknowledge(ent, max_id=recent_msgs[0].id), timeout=12
                                        )
                                        async with state_lock:
                                            reads += 1
                                            actions += 1
                                            nurtured_acc_ids.add(acc.id)
                                        done_acts_this_acc += 1
                                        await self._record(
                                            tenant_id,
                                            task_id,
                                            record_type="nurture_action",
                                            status="success",
                                            account_id=acc.id,
                                            account_handle=handle,
                                            target_ref=g_link,
                                            target_name=g_title,
                                            keyword_or_action="read_messages",
                                            content=f"拟人浏览 {len(recent_msgs)} 条群消息并标记已读",
                                        )

                                elif act == "react_to_messages":
                                    pick_pool = [m for m in recent_msgs[:6] if getattr(m, "id", None)]
                                    if pick_pool:
                                        target_m = random.choice(pick_pool)
                                        emoji = random.choice(emojis_pool)
                                        try:
                                            await asyncio.wait_for(
                                                cli(
                                                    SendReactionRequest(
                                                        peer=ent,
                                                        msg_id=target_m.id,
                                                        reaction=[ReactionEmoji(emoticon=emoji)],
                                                    )
                                                ),
                                                timeout=12,
                                            )
                                            async with state_lock:
                                                reactions += 1
                                                actions += 1
                                                nurtured_acc_ids.add(acc.id)
                                            done_acts_this_acc += 1
                                            await self._record(
                                                tenant_id,
                                                task_id,
                                                record_type="nurture_action",
                                                status="success",
                                                account_id=acc.id,
                                                account_handle=handle,
                                                target_ref=g_link,
                                                target_name=g_title,
                                                keyword_or_action="react_to_messages",
                                                content=f"对群消息 #{target_m.id} 表情回应 {emoji}",
                                            )
                                        except Exception as react_exc:
                                            r_low = str(react_exc).lower()
                                            if any(k in r_low for k in ("reaction", "forbidden", "invalid", "not allowed")):
                                                blocked_react_groups.add(g_key)
                                                # Fall back cleanly to reading so the slot isn't wasted
                                                if do_read and recent_msgs:
                                                    try:
                                                        await asyncio.wait_for(
                                                            cli.send_read_acknowledge(ent, max_id=recent_msgs[0].id),
                                                            timeout=10,
                                                        )
                                                        async with state_lock:
                                                            reads += 1
                                                            actions += 1
                                                            nurtured_acc_ids.add(acc.id)
                                                        done_acts_this_acc += 1
                                                    except Exception:
                                                        pass
                                            else:
                                                raise

                                elif act in {"send_message_to_group", "reply_to_group_messages"}:
                                    text_msgs = [
                                        m
                                        for m in recent_msgs
                                        if getattr(m, "text", None)
                                        and len(str(m.text).strip()) >= 4
                                        and not getattr(m, "out", False)
                                    ]
                                    recent_lines = [str(m.text).strip().replace("\n", " ")[:140] for m in text_msgs[:8]]
                                    reply_target = random.choice(text_msgs[:5]) if (act == "reply_to_group_messages" and text_msgs) else None
                                    reply_snippet = str(reply_target.text).strip()[:160] if reply_target else ""
                                    text_out = await _generate_contextual_nurture_text(recent_lines, reply_snippet)

                                    # Realistic typing simulation before sending
                                    try:
                                        async with cli.action(ent, "typing"):
                                            await asyncio.sleep(random.uniform(2.0, 5.0))
                                    except Exception:
                                        await asyncio.sleep(random.uniform(1.5, 3.0))

                                    sent_msg = await asyncio.wait_for(
                                        cli.send_message(
                                            ent,
                                            text_out,
                                            reply_to=reply_target.id if reply_target is not None else None,
                                        ),
                                        timeout=18,
                                    )
                                    msg_id = int(getattr(sent_msg, "id", 0) or 0)
                                    msg_url = build_tg_message_url(g_link, msg_id) if msg_id else ""
                                    actual_act = "reply_to_group_messages" if reply_target is not None else "send_message_to_group"
                                    async with state_lock:
                                        if actual_act == "reply_to_group_messages":
                                            replies_sent += 1
                                        else:
                                            msgs_sent += 1
                                        actions += 1
                                        nurtured_acc_ids.add(acc.id)
                                    done_acts_this_acc += 1
                                    await self._record(
                                        tenant_id,
                                        task_id,
                                        record_type="nurture_action",
                                        status="success",
                                        account_id=acc.id,
                                        account_handle=handle,
                                        target_ref=g_link,
                                        target_name=g_title,
                                        keyword_or_action=actual_act,
                                        content=text_out[:240],
                                        meta={"tg_message_id": msg_id, "message_url": msg_url} if msg_id else {},
                                    )

                                await _push_progress(
                                    f"第 {round_num} 轮 · 第 {batch_idx}/{batch_total} 批（在线 {current_online_cnt} 号）· 累计动作 {actions}（最新：{handle}）"
                                )

                            except (FloodWaitError, PeerFloodError) as exc:
                                is_pf = isinstance(exc, PeerFloodError)
                                wait_s = 6 * 3600 if is_pf else max(int(getattr(exc, "seconds", 300) or 300), 60)
                                await self._mark_account_flood(tenant_id, acc.id, wait_s)
                                async with state_lock:
                                    failed_actions += 1
                                await self._record(
                                    tenant_id,
                                    task_id,
                                    record_type="nurture_action",
                                    status="failed",
                                    account_id=acc.id,
                                    account_handle=handle,
                                    target_ref=g_link,
                                    keyword_or_action=act,
                                    error_message=f"触发频控冷却（{wait_s}s），本批停止该号互动",
                                )
                                return
                            except (ChatWriteForbiddenError, ChatAdminRequiredError, UserBannedInChannelError) as exc:
                                raw_e = str(exc)
                                simp = simplify_tg_error(raw_e)
                                blocked_send_groups.add(g_key)
                                await self._sync_detected_group_restriction(
                                    tenant_id, g_link, g_link, raw_e, simp.get("category", ""), account_id=acc.id
                                )
                                async with state_lock:
                                    failed_actions += 1
                                await self._record(
                                    tenant_id,
                                    task_id,
                                    record_type="nurture_action",
                                    status="failed",
                                    account_id=acc.id,
                                    account_handle=handle,
                                    target_ref=g_link,
                                    keyword_or_action=act,
                                    error_message=f"{simp['short']}（已回写群限制并跳过该群）",
                                )
                            except Exception as exc:
                                raw_e = str(exc)
                                low_e = raw_e.lower()
                                if any(k in low_e for k in ("not part of", "尚未加入该私有群", "channel_private", "channelprivate", "cannot get entity")):
                                    interactive_groups = [x for x in interactive_groups if _norm_group_key(x) != g_key]
                                async with state_lock:
                                    failed_actions += 1
                                await self._record(
                                    tenant_id,
                                    task_id,
                                    record_type="nurture_action",
                                    status="failed",
                                    account_id=acc.id,
                                    account_handle=handle,
                                    target_ref=g_link,
                                    keyword_or_action=act,
                                    error_message=_localize_tg_error(raw_e),
                                    meta={"raw_error": raw_e[:400]},
                                )

                            if done_acts_this_acc < max_actions_per_batch and utcnow() < batch_deadline:
                                jitter_s = max(10.0, action_interval_s * random.uniform(0.7, 1.3))
                                remain_s = max(0.0, (batch_deadline - utcnow()).total_seconds())
                                await asyncio.sleep(min(jitter_s, remain_s))

                    await asyncio.gather(
                        *(_warmup_account(acc, h, cli, idx) for idx, (acc, h, cli) in enumerate(ready_workers)),
                        return_exceptions=True,
                    )

                    # Keep batch naturally online until rotation deadline (if time remains)
                    rem_wait = (batch_deadline - utcnow()).total_seconds()
                    if rem_wait > 5:
                        await _push_progress(
                            f"第 {round_num} 轮 · 第 {batch_idx}/{batch_total} 批动作已完成，保持在线等待轮换下一批...",
                            live_stage="holding",
                        )
                        while utcnow() < batch_deadline:
                            await asyncio.sleep(min(10.0, max(1.0, (batch_deadline - utcnow()).total_seconds())))

                    # Cleanly disconnect only the accounts brought online by this nurture batch before rotating
                    await _push_progress(
                        f"第 {round_num} 轮 · 第 {batch_idx}/{batch_total} 批养号结束，正在下线并切换下一批...",
                        live_stage="rotating",
                    )
                    await _teardown_batch(brought_online_by_nurture)
                    brought_online_by_nurture = set()
                    current_online_cnt = 0
                    await asyncio.sleep(3)
        finally:
            await _teardown_batch(brought_online_by_nurture)

    # Legacy alias kept for compatibility
    async def _exec_nurture(
        self, tenant_id: str, task_id: str, account_id: str, acc_handle: str, client, config: dict
    ) -> None:
        await self._exec_nurture_dynamic(tenant_id, task_id, "账号养号", "", config)


task_executor = CloudTaskExecutor()
