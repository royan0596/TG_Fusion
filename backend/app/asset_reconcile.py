"""Read-only verification of the original Telegram message after a lost edit receipt."""
from __future__ import annotations

import asyncio
import hashlib
import json
import time
from typing import Any

from telethon import errors, types, utils
from telethon.extensions import markdown


def error_name(exc: BaseException) -> str:
    if isinstance(exc, (TimeoutError, asyncio.TimeoutError)):
        return "TimeoutError"
    if isinstance(exc, (ConnectionError, asyncio.IncompleteReadError)):
        return "ConnectionError"
    if isinstance(exc, errors.RPCError):
        return "RPCError"
    if isinstance(exc, asyncio.CancelledError):
        return "CancelledError"
    return "OtherError"


async def timed_edit(client, entity, message_id, text, file, timings, *, still_active, report=None):
    """Use the client's own file conversion so scaling and upload attributes stay intact."""
    start = time.monotonic()
    split = start
    prepared = file
    timings.update(phase="edit_timings", stage="edit", edit_started=False)
    try:
        convert = getattr(client, "_file_to_media", None)
        if file and callable(convert):
            timings.update(stage="upload", upload_percent=0)
            next_update = 10
            if report:
                await report(dict(timings))

            def progress(current, total):
                nonlocal next_update
                if total:
                    timings["upload_percent"] = min(100, max(0, int(current * 100 / total)))
                    if report and next_update <= timings["upload_percent"] < 100:
                        next_update = timings["upload_percent"] + 10
                        return report(dict(timings))

            _, prepared, _ = await asyncio.wait_for(convert(file, progress_callback=progress), timeout=60 - (time.monotonic() - start))
            if prepared is None:
                raise ValueError("附件未上传，无法编辑原消息")
            split = time.monotonic()
            timings.update(stage="edit", upload_ms=round((split - start) * 1000), upload_percent=100)
            if report:
                await report(dict(timings))
        elif file:
            timings["stage"] = "combined"
        if not still_active():
            raise RuntimeError("任务已停止或原账号已断开")
        remaining = (60 if file else 30) - (time.monotonic() - start)
        if remaining <= 0:
            raise asyncio.TimeoutError()
        timings["edit_started"] = True
        result = await asyncio.wait_for(
            client.edit_message(entity, int(message_id), text, **({"file": prepared} if file else {})),
            timeout=remaining,
        )
        if timings["stage"] != "combined":
            timings["stage"] = "complete"
        return result
    except (Exception, asyncio.CancelledError) as exc:
        timings["error_type"] = error_name(exc)
        raise
    finally:
        end = time.monotonic()
        timings["total_ms"] = round((end - start) * 1000)
        if timings["stage"] == "upload":
            timings["upload_ms"] = timings["total_ms"]
        elif timings["stage"] != "combined":
            timings["edit_ms"] = round((end - split) * 1000)


async def timed_text_fallback(request, timings):
    """Include the text-only edit in the same logical operation as the denied photo."""
    start = time.monotonic()
    timings.pop("error_type", None)
    timings["stage"] = "edit"
    try:
        result = await asyncio.wait_for(request, timeout=30)
        timings["stage"] = "complete"
        return result
    except (Exception, asyncio.CancelledError) as exc:
        timings["error_type"] = error_name(exc)
        raise
    finally:
        elapsed = round((time.monotonic() - start) * 1000)
        timings["edit_ms"] = timings.get("edit_ms", 0) + elapsed
        timings["total_ms"] = timings.get("total_ms", 0) + elapsed


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def expected_edit(chat_id: str, text: str, greeting: str, file: str, *, peer_id: int = 0) -> dict:
    # Edit requests use the client's normal Markdown parsing, while the initial
    # greeting is sent literally. Compare Telegram's raw message, without markup.
    body = markdown.parse(text)[0] if text else ""
    return {
        "phase": "edit_expected", "chat_id": str(chat_id), "peer_id": peer_id,
        "body_sha256": _digest(body), "greeting_sha256": _digest(greeting) if greeting else "",
        "media": ("photo" if utils.is_image(file) else "document") if file else "text",
    }


def _same_group(chat_id: str, peer_id: int) -> bool:
    if not chat_id or not chat_id.lstrip("-").isdigit() or peer_id >= 0:
        return False
    raw, _ = utils.resolve_id(peer_id)
    return str(chat_id) in {str(peer_id), str(raw)}


def expected_from_record(record: dict, config: dict, chat_id: str) -> dict:
    """Prefer an immutable edit snapshot. Never infer an old body from the current template."""
    try:
        events = record.get("network_trace") or "[]"
        if isinstance(events, str):
            events = json.loads(events)
        if not isinstance(events, list) or not all(isinstance(e, dict) for e in events):
            return {}
        chat_id = str(chat_id or "").strip()
        if not chat_id or not chat_id.lstrip("-").isdigit():
            return {}
        snapshot = next((e for e in reversed(events) if e.get("phase") == "edit_expected"), None)
        fallback = any(e.get("phase") == "photo_text_fallback" for e in events)
        if snapshot is not None:
            if (str(snapshot.get("chat_id")) != chat_id
                    or not _same_group(chat_id, int(snapshot.get("peer_id") or 0))
                    or snapshot.get("media") not in ("text", "photo", "document")
                    or not snapshot.get("body_sha256")):
                return {}
            return {**snapshot, "media": "text"} if fallback else snapshot
        # Older direct greetings have the rendered template (capped at 4000)
        # but no snapshot. Only use a configuration that predates the send.
        if (not config or (config.get("delivery_mode") or "direct") != "direct"
                or config.get("greeting_enabled") not in (1, True)
                or str(config.get("updated_at") or "") > str(record.get("created_at") or "")
                or not (record.get("status") == "sent" or "问候语" in str(record.get("error_message") or ""))):
            return {}
        body = str(record.get("message_text") or "")
        if not body.strip() or len(body) >= 4000:
            return {}
        attachment = config.get("attachment_json") or config.get("attachment") or {}
        if isinstance(attachment, str):
            attachment = json.loads(attachment)
        if not isinstance(attachment, dict):
            return {}
        path = "" if fallback else str(attachment.get("path") or "")
        greeting = str(config.get("greeting_text") or "")
        if "{" in greeting:
            greeting = ""  # No historical rendered greeting to compare.
        return expected_edit(chat_id, body, greeting, path)
    except (TypeError, ValueError, KeyError, RecursionError):
        return {}


async def read_original(client: Any, chat_id: str, message_id: str, expected: dict) -> tuple[str, str]:
    """One bounded read. No joining, login, editing, sending or account selection."""
    if not (expected and str(expected.get("chat_id")) == str(chat_id)
            and str(message_id).isdigit() and 0 < int(message_id) <= 2147483647):
        return "uncertain", "缺少可验证的原群、消息编号或正文快照"
    try:
        if client is None or not client.is_connected():
            return "uncertain", "原账号未连接，未能核实"
        peer = int(expected.get("peer_id") or 0)
        if peer and not _same_group(str(chat_id), peer):
            return "uncertain", "群编号与发送时不一致"
        # Never use a mutable username. Positive legacy IDs in this app refer
        # to channels. A signed ID also preserves the basic group/channel type.
        key = peer or (int(chat_id) if int(chat_id) < 0 else types.PeerChannel(int(chat_id)))
        entity = await asyncio.wait_for(client.get_entity(key), timeout=10)
        if not isinstance(entity, (types.Chat, types.Channel)) or getattr(entity, "broadcast", False):
            return "uncertain", "无法核实原群"
        resolved = utils.get_peer_id(entity)
        if not _same_group(str(chat_id), resolved) or (peer and resolved != peer):
            return "uncertain", "原群身份不匹配"
        current = await asyncio.wait_for(client.get_messages(entity, ids=int(message_id)), timeout=12)
        if isinstance(current, (list, tuple)):
            if len(current) > 1:
                return "uncertain", "返回了多条消息，无法唯一核实原消息"
            current = current[0] if current else None
        if not current or isinstance(current, types.MessageEmpty) or getattr(current, "empty", False):
            return "deleted", "复查时原消息不可见，可能已删除"
        if (str(getattr(current, "id", "")) != str(message_id) or getattr(current, "out", False) is not True
                or utils.get_peer_id(getattr(current, "peer_id", None)) != resolved):
            return "uncertain", "无法核对原消息的群、编号或发送方"
        actual = getattr(current, "message", None)
        if not isinstance(actual, str):
            return "uncertain", "无法读取正文"
        actual_hash = _digest(actual)
        media = getattr(current, "media", None)
        if isinstance(media, types.MessageMediaPhoto):
            category = "photo"
        elif isinstance(media, types.MessageMediaDocument):
            category = "document"
        elif media is None or isinstance(media, (types.MessageMediaEmpty, types.MessageMediaWebPage)):
            category = "text"
        else:
            return "uncertain", "无法确认原消息的附件类型"
        if category == "text" and actual_hash == expected.get("greeting_sha256"):
            if actual_hash == expected.get("body_sha256"):
                return "uncertain", "问候语和正文相同，无法判断是否已替换"
            return "edit_failed", "复查时仍为原问候语，正文未确认"
        if actual_hash != expected.get("body_sha256") or category != expected.get("media"):
            return "uncertain", "复查正文或附件类型与预期不符"
        return "confirmed", "已核实原消息的正文及附件类型"
    except (asyncio.TimeoutError, TimeoutError, ConnectionError):
        return "uncertain", "核实原消息时网络异常"
    except (errors.ChannelPrivateError, errors.UserNotParticipantError, errors.ForbiddenError):
        return "uncertain", "原账号暂无权限读取该群"
    except Exception:
        return "uncertain", "原消息暂时无法核实"
