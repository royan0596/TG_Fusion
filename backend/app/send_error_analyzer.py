"""
群发任务错误分析与友好提示辅助模块

将各种 Telegram 错误码 / 异常文本映射为：
- 错误类别（用于路由处理逻辑）
- 友好的中文提示（直接展示给用户）
- 影响范围（账号级 / 群级 / 单次）
- 后续操作（标记群不可用 / 冻结账号 / 跳过等）
"""

from __future__ import annotations

from dataclasses import dataclass


# 错误类别常量
CATEGORY_GROUP_FORBIDDEN = "group_forbidden"        # 群里不能发言
CATEGORY_GROUP_MEDIA_FORBIDDEN = "group_media_forbidden"  # 群里禁止发送图片/媒体
CATEGORY_GROUP_PAID = "group_paid"                  # 付费群（Stars）
CATEGORY_GROUP_NOT_FOUND = "group_not_found"        # 群不存在 / 链接错误
CATEGORY_GROUP_INVALID_LINK = "group_invalid_link"  # 链接格式错误
CATEGORY_PENDING_APPROVAL = "pending_approval"      # 申请加群审批中
CATEGORY_ACCOUNT_FROZEN = "account_frozen"          # 账号被冻结
CATEGORY_ACCOUNT_RESTRICTED = "account_restricted"  # 账号被限制
CATEGORY_FLOODWAIT = "floodwait"                    # 速率限制
CATEGORY_NETWORK = "network"                        # 网络异常
CATEGORY_SESSION_DATABASE_LOCKED = "session_database_locked"  # Telegram Session SQLite 被占用
CATEGORY_UNKNOWN = "unknown"                        # 未识别


# tg_resources.availability 标记值（与现有体系兼容）
AVAILABILITY_CAN_SEND = "can_send"
AVAILABILITY_MUTED = "muted"            # 不可发言
AVAILABILITY_READ_ONLY = "read_only"    # 只读频道
AVAILABILITY_PAID_ONLY = "paid_only"    # 付费才可发言
AVAILABILITY_NOT_FOUND = "not_found"    # 不存在
AVAILABILITY_INVALID = "invalid"        # 链接错误


@dataclass
class ErrorAnalysis:
    """错误分析结果"""
    category: str                         # 错误类别
    friendly_message: str                 # 友好提示（中文）
    record_status: str                    # 记录应标为 'failed' / 'skipped'
    mark_group_unavailable: str | None    # 应在 tg_resources 中标记的 availability，None 表示不标记
    mark_account_frozen: bool             # 是否将账号标为冻结
    is_retryable: bool                    # 是否可以重试


def analyze_send_error(error_text: str, error_name: str = "") -> ErrorAnalysis:
    """
    分析发送失败错误，返回处理建议

    Args:
        error_text: 错误文本（str(exception)）
        error_name: 异常类型名（type(exception).__name__）
    """
    upper_text = (error_text or "").upper()
    upper_name = (error_name or "").upper()

    # ─── 群级错误：群里不能发言 ───
    if "CAN'T WRITE IN THIS CHAT" in upper_text or "CHAT_WRITE_FORBIDDEN" in upper_text or "群不可发言" in (error_text or ""):
        return ErrorAnalysis(
            category=CATEGORY_GROUP_FORBIDDEN,
            friendly_message="该群禁止发言（已被禁言/群默认禁言/慢速模式限制），已自动跳过该群后续发送",
            record_status="skipped",
            mark_group_unavailable=AVAILABILITY_MUTED,
            mark_account_frozen=False,
            is_retryable=False,
        )

    if "USER_BANNED_IN_CHANNEL" in upper_text:
        return ErrorAnalysis(
            category=CATEGORY_GROUP_FORBIDDEN,
            friendly_message="该账号已被该群封禁，仅跳过当前账号与群组合",
            record_status="failed",
            mark_group_unavailable=None,
            mark_account_frozen=False,
            is_retryable=False,
        )

    if "SLOWMODE_WAIT" in upper_text or "SLOW_MODE_WAIT" in upper_text:
        return ErrorAnalysis(
            category=CATEGORY_GROUP_FORBIDDEN,
            friendly_message="群启用了慢速模式，发送过于频繁，已稍后重试",
            record_status="failed",
            mark_group_unavailable=None,  # 不标记，慢速模式可重试
            mark_account_frozen=False,
            is_retryable=True,
        )

    if (
        "CHAT_SEND_PHOTOS_FORBIDDEN" in upper_text
        or "CHAT_SEND_MEDIA_FORBIDDEN" in upper_text
        or "禁止发送图片" in (error_text or "")
        or "禁止发送媒体" in (error_text or "")
    ):
        return ErrorAnalysis(
            category=CATEGORY_GROUP_MEDIA_FORBIDDEN,
            friendly_message="该群禁止发送图片/媒体，已自动跳过该群",
            record_status="skipped",
            mark_group_unavailable=None,
            mark_account_frozen=False,
            is_retryable=False,
        )

    # ─── 群级错误：付费群（Telegram Stars）───
    if "ALLOW_PAYMENT_REQUIRED" in upper_text or "PAYMENT_REQUIRED" in upper_text or "付费群" in (error_text or ""):
        return ErrorAnalysis(
            category=CATEGORY_GROUP_PAID,
            friendly_message="该群为付费群（需要 Telegram Stars 才能发言），已自动跳过",
            record_status="skipped",
            mark_group_unavailable=AVAILABILITY_PAID_ONLY,
            mark_account_frozen=False,
            is_retryable=False,
        )

    # ─── 群级错误：群不存在 ───
    if "NO USER HAS" in upper_text and "AS USERNAME" in upper_text:
        return ErrorAnalysis(
            category=CATEGORY_GROUP_NOT_FOUND,
            friendly_message="群链接错误或群已不存在（找不到对应用户名），请检查群链接",
            record_status="failed",
            mark_group_unavailable=AVAILABILITY_NOT_FOUND,
            mark_account_frozen=False,
            is_retryable=False,
        )

    if "CANNOT FIND ANY ENTITY" in upper_text or "群链接格式错误" in (error_text or ""):
        return ErrorAnalysis(
            category=CATEGORY_GROUP_INVALID_LINK,
            friendly_message="群链接格式错误（疑似带消息 ID），无法定位群组",
            record_status="failed",
            mark_group_unavailable=AVAILABILITY_INVALID,
            mark_account_frozen=False,
            is_retryable=False,
        )

    if "USERNAME_NOT_OCCUPIED" in upper_text or "USERNAME_INVALID" in upper_text or "群用户名无效" in (error_text or "") or "群已不存在" in (error_text or ""):
        return ErrorAnalysis(
            category=CATEGORY_GROUP_NOT_FOUND,
            friendly_message="群用户名无效或不存在，请检查群链接",
            record_status="failed",
            mark_group_unavailable=AVAILABILITY_NOT_FOUND,
            mark_account_frozen=False,
            is_retryable=False,
        )

    if "CHANNEL_PRIVATE" in upper_text or "CHANNEL SPECIFIED IS PRIVATE" in upper_text:
        return ErrorAnalysis(
            category=CATEGORY_GROUP_FORBIDDEN,
            friendly_message="该群是私密群且当前账号无权访问（可能被踢出或群已私有化）",
            record_status="failed",
            mark_group_unavailable=AVAILABILITY_MUTED,
            mark_account_frozen=False,
            is_retryable=False,
        )

    if "INVITE_HASH_EXPIRED" in upper_text or "INVITE_HASH_INVALID" in upper_text:
        return ErrorAnalysis(
            category=CATEGORY_GROUP_INVALID_LINK,
            friendly_message="群邀请链接已失效或无效，请重新获取邀请链接",
            record_status="failed",
            mark_group_unavailable=AVAILABILITY_INVALID,
            mark_account_frozen=False,
            is_retryable=False,
        )

    # ─── 加群审批中（不是失败）───
    if "SUCCESSFULLY REQUESTED TO JOIN" in upper_text or "INVITE_REQUEST_SENT" in upper_text:
        return ErrorAnalysis(
            category=CATEGORY_PENDING_APPROVAL,
            friendly_message="加群申请已提交，等待管理员审批通过",
            record_status="skipped",
            mark_group_unavailable=None,
            mark_account_frozen=False,
            is_retryable=True,  # 审批通过后可重试
        )

    # ─── 账号级错误：发送能力受限，但账号仍可能正常登录 ───
    if "BANNED FROM SENDING MESSAGES IN SUPERGROUPS/CHANNELS" in upper_text:
        return ErrorAnalysis(
            category=CATEGORY_ACCOUNT_RESTRICTED,
            friendly_message="账号被 Telegram 限制在超级群/频道发言，需要降低发送频率或等待限制解除",
            record_status="failed",
            mark_group_unavailable=None,
            mark_account_frozen=False,
            is_retryable=False,
        )

    # ─── 账号级错误：冻结/封禁 ───
    frozen_tokens = (
        "FROZEN_METHOD_INVALID", "FROZEN", "DEACTIVATED",
        "PHONE_NUMBER_BANNED", "USER_DELETED",
        "AUTH_KEY_UNREGISTERED", "AUTH_KEY_INVALID", "AUTH_KEY_DUPLICATED",
        "SESSION_REVOKED", "SESSION_EXPIRED", "SESSION_PASSWORD_NEEDED",
        "UNAUTHORIZED", "NOT AUTHORIZED", "NOT AUTHORISED",
        "SESSION INVALID", "SESSION EXPIRED", "AUTH KEY",
    )
    frozen_names = (
        "PHONENUMBERBANNEDERROR", "USERDEACTIVATEDBANERROR",
        "USERDEACTIVATEDERROR", "USERDELETEDERROR",
        "AUTHKEYUNREGISTEREDERROR", "AUTHKEYINVALIDERROR",
        "AUTHKEYDUPLICATEDERROR", "SESSIONREVOKEDERROR",
        "UNAUTHORIZEDERROR",
    )
    if any(token in upper_text for token in frozen_tokens) or upper_name in frozen_names:
        return ErrorAnalysis(
            category=CATEGORY_ACCOUNT_FROZEN,
            friendly_message="账号已被 Telegram 冻结/封禁/限制，已自动标记账号为冻结状态，停止派单",
            record_status="failed",
            mark_group_unavailable=None,
            mark_account_frozen=True,
            is_retryable=False,
        )

    if "PEER_FLOOD" in upper_text:
        return ErrorAnalysis(
            category=CATEGORY_ACCOUNT_RESTRICTED,
            friendly_message="账号触发 Telegram 反垃圾限制（PEER_FLOOD），需要降低发送频率",
            record_status="failed",
            mark_group_unavailable=None,
            mark_account_frozen=False,
            is_retryable=False,
        )

    # ─── 速率限制 ───
    if "FLOOD_WAIT" in upper_text or "FLOODWAIT" in upper_text:
        return ErrorAnalysis(
            category=CATEGORY_FLOODWAIT,
            friendly_message="触发 Telegram 速率限制（FloodWait），按返回时间等待后将重试",
            record_status="failed",
            mark_group_unavailable=None,
            mark_account_frozen=False,
            is_retryable=True,
        )

    # ─── Telegram Session 数据库锁 ───
    if (
        "DATABASE IS LOCKED" in upper_text
        or "DATABASE TABLE IS LOCKED" in upper_text
        or "账号会话正在被其他连接占用" in (error_text or "")
    ):
        return ErrorAnalysis(
            category=CATEGORY_SESSION_DATABASE_LOCKED,
            friendly_message="账号会话正在被其他连接占用，已自动重连并稍后重试",
            record_status="failed",
            mark_group_unavailable=None,
            mark_account_frozen=False,
            is_retryable=True,
        )

    # ─── 网络相关 ───
    network_tokens = (
        "TIMEOUT", "TIMED OUT", "CONNECTION", "CONNECT ERROR",
        "CONNECTIONRESET", "CONNECTION RESET", "CONNECTIONREFUSED",
        "CONNECTION REFUSED", "CONNECTIONABORTED", "CONNECTION ABORTED",
        "NETWORK", "UNREACHABLE", "DNS", "NAME RESOLUTION",
        "GETADDRINFO", "SOCKET", "BROKEN PIPE", "PROXY", "TUNNEL",
        "REMOTE HOST CLOSED", "SERVER DISCONNECTED",
    )
    network_names = (
        "TIMEOUTERROR", "ASYNCIOTIMEOUTERROR", "CONNECTIONERROR",
        "CONNECTIONRESETERROR", "CONNECTIONREFUSEDERROR",
        "CONNECTIONABORTEDERROR", "BROKENPIPEERROR", "GAIERROR",
        "SOCKETERROR", "PROXYERROR",
    )
    network_text_tokens = (
        "代理异常", "代理连接失败", "网络异常", "网络连接异常", "网络错误", "连接超时",
        "连接失败", "连接中断", "连接断开", "域名解析失败", "套接字错误",
    )
    if (
        any(token in upper_text for token in network_tokens)
        or upper_name in network_names
        or any(token in (error_text or "") for token in network_text_tokens)
    ):
        return ErrorAnalysis(
            category=CATEGORY_NETWORK,
            friendly_message="网络连接异常，将稍后重试",
            record_status="failed",
            mark_group_unavailable=None,
            mark_account_frozen=False,
            is_retryable=True,
        )

    # ─── 未识别 ───
    return ErrorAnalysis(
        category=CATEGORY_UNKNOWN,
        friendly_message=f"未识别错误：{(error_text or '未知错误')[:200]}",
        record_status="failed",
        mark_group_unavailable=None,
        mark_account_frozen=False,
        is_retryable=True,
    )


def normalize_group_link_for_send(raw: str) -> str:
    """
    规范化群链接，去除消息 ID 路径

    例：
    - https://t.me/qunz0080/56146732 → https://t.me/qunz0080
    - https://t.me/joinchat/AbCdEf → 保持不变
    - https://t.me/+AbCdEf → 保持不变
    - @username → 保持不变
    """
    from urllib.parse import urlparse

    value = (raw or "").strip()
    if not value:
        return ""
    if value.startswith("@"):
        return value

    parsed = urlparse(value)
    if not parsed.netloc.lower().endswith("t.me"):
        return value

    path = parsed.path.strip("/")
    if not path:
        return value

    parts = path.split("/")
    # 邀请链接：joinchat/HASH 或 +HASH
    if parts[0] == "joinchat" or parts[0].startswith("+"):
        return f"https://t.me/{path}"

    # 普通群链接：username/messageId → username
    if len(parts) >= 2 and parts[1].isdigit():
        return f"https://t.me/{parts[0]}"

    # 普通群链接：username
    return f"https://t.me/{parts[0]}"
