"""Read-only delivery history for one asset group message task."""

from __future__ import annotations

from collections import defaultdict
import re


# The original message body and the group's name are never evidence of a rule.
# Keep old merged errors broad. Prefer precise RPC codes over generic wording.
_FORBID = r"(?:禁止|不允许|不能|不准|不可|禁)(?:成员)?(?:发送|发布|分享|使用|包含|发|带|贴)?"
_CHAT_RESTRICTED = (
    r"\b(?:(?:TARGET_)?CHAT_RESTRICTED|ChatRestrictedError)\b"
    r"|The chat is restricted and cannot be used in that request\b"
)
CHAT_RESTRICTED_MESSAGE = "当前目标群受限，本轮不再发送（CHAT_RESTRICTED）"


def is_restricted_chat_error(message: str, error_name: str = "") -> bool:
    return bool(re.search(_CHAT_RESTRICTED, message or "", re.I) or error_name == "ChatRestrictedError")


_RULES = [
    ("target", "target.chat_restricted", "当前目标群受限", _CHAT_RESTRICTED),
    ("membership", "membership.unverified", "成员身份或发言权限未确认", r"成员身份未确认"),
    ("target", "target.identity_changed", "群链接对应的群 ID 已变化", r"目标群 ID 已变化"),
    ("target", "target.not_group", "无法核实为群组", r"目标不是可核实的群组"),
    ("account", "account.join_daily_limit", "本地加群日上限", r"已达\s*JOIN\s*每日上限|加群每日上限|每日加群上限"),
    ("account", "account.join_hourly_limit", "本地加群小时上限", r"已达\s*JOIN\s*每小时上限"),
    ("account", "account.send_daily_limit", "本地群消息日上限", r"已达\s*GMSG\s*每日上限"),
    ("account", "account.send_hourly_limit", "本地群消息小时上限", r"已达\s*GMSG\s*每小时上限"),
    ("account", "account.local_limit", "本地账号发送限制", r"跨群发言时间间隔|隔离/冷启动模板|达到本任务发送上限|ACCOUNT_LIMIT_REACHED"),
    ("account", "account.restricted", "账号被平台限制发言", r"BANNED FROM SENDING MESSAGES IN SUPERGROUPS|限制在超级群/频道发言|ACCOUNT_RESTRICTED|PEER_FLOOD|账号触发 Telegram 反垃圾限制"),
    ("account", "account.frozen", "账号冻结、封禁或授权失效", r"ACCOUNT_FROZEN|FROZEN_METHOD_INVALID|PHONE_NUMBER_BANNED|USER_DEACTIVATED|AUTH_KEY_|SESSION_(?:REVOKED|EXPIRED)|账号.{0,16}(?:冻结|封号|授权失效)"),
    ("account", "account.session_busy", "账号会话被占用", r"DATABASE (?:TABLE )?IS LOCKED|账号会话正在被其他连接占用"),
    ("account", "account.unavailable", "账号不可用", r"账号不可用|账号未登录|账号离线|账号未授权|NO_CANDIDATE_ACCOUNT|没有可发送的候选账号"),
    ("target", "target.invite_expired", "加群链接已过期", r"INVITE_HASH_EXPIRED|TRIED TO JOIN HAS EXPIRED|邀请链接已过期"),
    ("target", "target.invalid_link", "群链接无效或已失效", r"INVITE_HASH_INVALID|INVITE HASH IS INVALID|群邀请链接已失效|群链接格式错误|CANNOT FIND ANY ENTITY|GROUP_INVALID_LINK"),
    ("target", "target.not_found", "群不存在或用户名无效", r"USERNAME_(?:NOT_OCCUPIED|INVALID)|GROUP_NOT_FOUND|群用户名无效|群已不存在|NO USER HAS .+ AS USERNAME"),
    ("target", "target.topic_closed", "话题已关闭", r"TOPIC_CLOSED|话题已关闭|主题已关闭"),
    ("target", "target.source_protected", "来源消息受保护，不能转发", r"CHAT_FORWARDS_RESTRICTED|FORWARD MESSAGES FROM A PROTECTED CHAT|来源.{0,8}(?:禁止转发|受保护)"),
    ("target", "target.source_unavailable", "找不到转发来源消息或无权访问", r"找不到频道消息|频道消息链接应包含有效的消息 ID"),
    ("membership", "membership.muted", "该账号在此群被禁言", r"账号在(?:该|此|本)?群被禁言|当前账号被禁言"),
    ("membership", "membership.private", "该账号无权访问私密群", r"CHANNEL_PRIVATE|CHANNEL SPECIFIED IS PRIVATE|私密群且当前账号无权访问"),
    ("membership", "membership.banned", "该账号在此群被封禁", r"USER_BANNED_IN_CHANNEL|账号已被该群封禁|被踢出"),
    ("membership", "membership.content", "此账号在该群的内容权限受限", r"账号在(?:该|此|本)?群(?:被禁止|不能|不允许|不可)(?:发送|发|使用|转发)"),
    ("membership", "membership.not_joined", "账号未加入此群", r"USER_NOT_PARTICIPANT|NOT A MEMBER OF THE SPECIFIED|不是群成员|不在该群|已不在群"),
    ("membership", "membership.approval", "加群等待审批", r"INVITE_REQUEST_SENT|SUCCESSFULLY REQUESTED TO JOIN|等待管理员审批"),
    ("group", "group.read_only", "群默认禁言或频道只读", r"目标是频道|默认禁止成员发言|全员禁言|仅管理员可发言|只读频道"),
    ("group", "group.paid", "发言需要付费", r"PAYMENT_REQUIRED|付费群|GROUP_PAID|付费才可发言"),
    ("group", "frequency.rate", "群慢速模式或发言频率限制", r"SLOW_?MODE|BEFORE SENDING ANOTHER MESSAGE IN THIS CHAT|启用了慢速模式|群发言频率限制"),
    ("account", "account.rate", "平台限制账号操作频率", r"FLOOD_?WAIT|A WAIT OF \d+ SECONDS IS REQUIRED|触发 Telegram 速率限制"),
    ("group", "account.new_member", "新成员发言限制", r"新成员(?:禁言|限制|不能发言)|新加入成员禁止发言|入群满.+才能发言"),
    ("group", "content.link_preview", "无法发送链接预览", r"(?:CHAT_)?(?:SEND_)?(?:EMBED_LINKS|LINK_PREVIEWS?)_FORBIDDEN|EMBED_LINKS_DISABLED|CAN(?:'T|NOT) SEND LINK PREVIEWS|" + _FORBID + r"(?:网页|链接|网址|外链)预览"),
    ("group", "content.external_link", "禁止发送链接", r"CHAT_SEND_(?:EXTERNAL_)?(?:URLS?|LINKS?)_FORBIDDEN|CAN(?:'T|NOT) SEND LINKS|" + _FORBID + r"(?:超链接|链接|外链|网址)"),
    ("group", "content.forward", "目标群限制转发", r"CHAT_SEND_FORWARDS?_FORBIDDEN|" + _FORBID + r"转发"),
    ("group", "content.advertisement", "禁止广告", _FORBID + r"(?:广告|推广)"),
    ("group", "content.text_length", "群消息长度限制", r"群.{0,5}(?:限制字数|字数限制|消息长度限制|最多允许发送\d+字)"),
    ("group", "content.photo", "禁止发送图片", r"CHAT_SEND_PHOTOS?_FORBIDDEN|CAN'T SEND PHOTOS IN THIS CHAT|" + _FORBID + r"图(?!片?\s*[/、或]\s*媒)"),
    ("group", "content.video", "禁止发送视频", r"CHAT_SEND_VIDEOS?_FORBIDDEN|" + _FORBID + r"视频"),
    ("group", "content.document", "禁止发送文件", r"CHAT_SEND_(?:DOCS?|DOCUMENTS?|FILES?)_FORBIDDEN|" + _FORBID + r"(?:文档|文件)"),
    ("group", "content.voice", "禁止发送语音", r"CHAT_SEND_VOICES?_FORBIDDEN|" + _FORBID + r"语音"),
    ("group", "content.audio", "禁止发送音频", r"CHAT_SEND_AUDIOS?_FORBIDDEN|" + _FORBID + r"(?:音乐|音频)"),
    ("group", "content.sticker", "禁止发送贴纸", r"CHAT_SEND_STICKERS?_FORBIDDEN|CAN'T SEND STICKERS IN THIS CHAT|" + _FORBID + r"贴纸"),
    ("group", "content.gif", "禁止发送动图", r"CHAT_SEND_GIFS?_FORBIDDEN|CAN'T SEND GIFS IN THIS CHAT|" + _FORBID + r"(?:GIF|动图)"),
    ("group", "content.inline", "禁止发送内联结果", r"CHAT_SEND_INLINE_FORBIDDEN|CANNOT SEND INLINE RESULTS IN THIS CHAT|" + _FORBID + r"内联"),
    ("group", "content.poll", "禁止发送投票", r"CHAT_SEND_POLLS?_FORBIDDEN|CAN'T SEND POLLS IN THIS CHAT|" + _FORBID + r"投票"),
    ("group", "content.text", "禁止发送文字", r"CHAT_SEND_(?:PLAIN|TEXT)_FORBIDDEN|" + _FORBID + r"(?:文字|文本|纯文字)"),
    ("group", "content.media", "图片或媒体发送受限", r"CHAT_SEND_MEDIA_FORBIDDEN|GROUP_MEDIA_FORBIDDEN|CAN'T SEND MEDIA IN THIS CHAT|" + _FORBID + r"(?:图片?\s*[/、或]\s*)?媒体"),
    ("membership", "membership.no_access", "此群发言权限不足，范围待核实", r"CHAT_WRITE_FORBIDDEN|CAN'T WRITE IN THIS CHAT|群不可发言|该群禁止发言|ACCOUNT_GROUP_UNAVAILABLE"),
    ("unknown", "delivery.too_long", "消息过长，限制来源待核实", r"MESSAGE_TOO_LONG|MEDIA_CAPTION_TOO_LONG|消息过长"),
    ("unknown", "delivery.accounts_exhausted", "此群没有可用账号，原因待核实", r"ALL_ACCOUNTS_BLOCKED|所有候选账号均不可"),
    ("network", "network.connection", "网络或代理连接异常", r"TIMEOUT|TIMED OUT|CONNECTION|SOCKET|PROXY|NETWORK|DNS|UNREACHABLE|网络(?:连接)?(?:异常|错误)|代理异常|连接(?:超时|失败|中断|断开)|域名解析失败"),
]
_PATTERNS = [(scope, code, label, re.compile(pattern, re.I)) for scope, code, label, pattern in _RULES]


def _delivery(record: dict) -> str:
    status = str(record.get("delivery_status") or "").strip().lower()
    checks = record.get("delivery_checks") or []
    if status == "deleted" or "消息已被删除" in str(record.get("error_message") or ""):
        return "deleted"
    if checks:
        # The API returns check_index ascending. Also accept unsorted exports.
        latest = max(reversed(checks), key=lambda check: int(check.get("check_index") or 0))
        status = str(latest.get("status") or status).strip().lower()
    return status


def classify_asset_failure(record: dict) -> dict:
    """Return a stable reason for one failed/skipped attempt, without exporting raw error text."""
    if _delivery(record) == "deleted":
        return {"scope": "unknown", "code": "delivery.deleted", "label": "消息被删除，原因未确认"}
    for field in ("error_code", "raw_error", "error_message", "blocked_reason", "blocked_reason_code", "reason"):
        value = str(record.get(field) or "")
        if not value:
            continue
        for scope, code, label, pattern in _PATTERNS:
            if pattern.search(value):
                return {"scope": scope, "code": code, "label": label}
    if record.get("delivery_status") == "edit_interrupted":
        return {"scope": "unknown", "code": "delivery.edit_interrupted", "label": "问候语已发送，正文编辑中断"}
    if record.get("delivery_status") == "edit_failed":
        return {"scope": "unknown", "code": "delivery.edit_failed", "label": "问候语已发送，正文编辑失败"}
    return {"scope": "unknown", "code": "unknown", "label": "原因未确认"}


def _record_time(record: dict) -> str:
    return str(record.get("updated_at") or record.get("sent_at") or record.get("created_at") or record.get("time") or "")


def build_asset_message_results(targets: list[dict], records: list[dict]) -> list[dict]:
    """Summarize one task's current snapshot. A successful retry keeps earlier failure evidence."""
    by_link = defaultdict(dict)
    for index, record in enumerate(records):
        link = record.get("group_link")
        if not link:
            continue
        key = record.get("id") if record.get("id") is not None else ("row", index)
        previous = by_link[link].get(key)
        if previous is None or _record_time(record) >= _record_time(previous):
            by_link[link][key] = record

    results = []
    for target in targets:
        link = str(target.get("group_link") or "")
        task_id = target.get("task_id")
        attempts = [
            item for item in by_link.get(link, {}).values()
            if task_id is None or item.get("task_id") in (None, task_id)
        ]
        reasons = {}
        last_failure = {}
        confirmed = failed = 0
        unconfirmed = pending = False
        for record in attempts:
            status = str(record.get("status") or "").strip().lower()
            delivery = _delivery(record)
            if status in {"failed", "skipped"} or delivery == "deleted":
                failed += 1
                reason = classify_asset_failure(record)
                code = reason["code"]
                reasons.setdefault(code, {**reason, "count": 0})["count"] += 1
                last_failure[code] = max(_record_time(record), last_failure.get(code, ""))
            elif status == "sent":
                if delivery in {"confirmed", "exists"}:
                    confirmed += 1
                else:
                    unconfirmed = True
            else:
                pending = True

        blocked = target.get("status") == "blocked"
        if blocked and not attempts:
            # Some targets are blocked before an attempt is created.
            reason = classify_asset_failure(target)
            reasons[reason["code"]] = {**reason, "count": 0}
        if confirmed:
            outcome = "confirmed"
        elif unconfirmed:
            outcome = "unconfirmed"
        elif blocked or (failed and not pending):
            outcome = "failed"
        else:
            outcome = "pending"

        ordered = sorted(
            reasons.values(),
            key=lambda reason: (reason["scope"] == "group", reason["count"], last_failure.get(reason["code"], ""), reason["code"]),
            reverse=True,
        )
        results.append({
            "target_id": int(target.get("id") or target.get("target_id") or 0),
            "group_link": link,
            "group_name": str(target.get("group_name") or target.get("display_link") or link),
            "outcome": outcome,
            "attempts": len(attempts),
            "confirmed_count": confirmed,
            "fail_count": failed,
            "last_at": max(map(_record_time, attempts), default=""),
            "reasons": ordered,
        })
    return results
