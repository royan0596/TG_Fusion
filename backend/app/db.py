from __future__ import annotations

from pathlib import Path
import asyncio
import base64
import csv
import errno
import hashlib
import io
import json
import os
import platform
import re
import shutil
import socket
import ssl
import time
import uuid
from urllib.error import HTTPError
from urllib.error import URLError
from urllib.request import build_opener
from urllib.request import HTTPSHandler
from urllib.request import ProxyHandler
from urllib.request import Request
from urllib.request import urlopen
from urllib.parse import parse_qs
from urllib.parse import unquote
from urllib.parse import urlparse
import html

import aiosqlite
import certifi
from Crypto.Cipher import AES
from datetime import datetime
from datetime import timedelta
from datetime import timezone

from app.proxy_runtime import ensure_proxy_runtime_started
from app.proxy_runtime import get_proxy_runtime_status
from app.proxy_runtime import restart_proxy_runtime
from app.proxy_runtime import stop_proxy_runtime
from app.proxy_runtime import supports_subscription_node
from app.presence_runtime import get_presence_runtime
from app import license_state


BASE_DIR = Path(__file__).resolve().parents[1]
DATA_DIR = Path(os.environ.get("TG_FUSION_DATA_DIR") or BASE_DIR / "data")
DB_PATH = DATA_DIR / "db.sqlite3"
LEGACY_DB_PATH = Path(r"C:\Users\yan\TG_Fusion\data\db.sqlite3")
LEGACY_IMPORT_PATH = DATA_DIR / "legacy-import.sqlite3"
SOCKS5_METHOD_NO_AUTH = 0x00
SOCKS5_METHOD_USERNAME_PASSWORD = 0x02
TELEGRAM_TEST_HOST = "149.154.167.50"
TELEGRAM_TEST_PORT = 443
TELEGRAM_TEST_API_ID = 2040
TELEGRAM_TEST_API_HASH = "b18441a1ff607e10a989891a5462e627"
API_ENVIRONMENT_FIELDS = ("device_model", "system_version", "app_version", "lang_code", "system_lang_code", "lang_pack")
OFFICIAL_API_ENVIRONMENTS = {
    6: {"device_model": "Samsung SM-G998B", "system_version": "SDK 31", "app_version": "8.4.1 (2522)", "lang_code": "en", "system_lang_code": "en", "lang_pack": "android"},
    2040: {"device_model": "Desktop", "system_version": "Windows 10", "app_version": "6.7.8 x64", "lang_code": "en", "system_lang_code": "en", "lang_pack": "tdesktop"},
    2834: {"device_model": "MacBook Pro", "system_version": "macOS 14.0", "app_version": "8.4", "lang_code": "en", "system_lang_code": "en", "lang_pack": "macos"},
    2496: {"device_model": "Chrome 120.0", "system_version": "Windows", "app_version": "1.28.3 Z", "lang_code": "en", "system_lang_code": "en", "lang_pack": ""},
    10840: {"device_model": "iPhone 13 Pro Max", "system_version": "iOS 17.0", "app_version": "8.4", "lang_code": "en", "system_lang_code": "en", "lang_pack": "ios"},
    21724: {"device_model": "Samsung SM-G998B", "system_version": "SDK 31", "app_version": "8.4.1 (2522)", "lang_code": "en", "system_lang_code": "en", "lang_pack": "android"},
}
TELEGRAM_CLIENTS: dict[int, object] = {}
ACCOUNT_CONNECT_LOCKS: dict[int, asyncio.Lock] = {}
ACCOUNT_LOGIN_SESSIONS: dict[str, dict] = {}
TRANSIENT_ACCOUNT_STATUSES = ("online", "connecting", "disconnecting", "validating")
SESSION_AUTO_API_SOURCE = "session_auto"
SESSION_DETECT_OPTION = "__detect_from_session__"
MAX_API_DETECT_ATTEMPTS = 3
API_DETECT_COOLDOWN = timedelta(minutes=10)
_URLLIB_HTTPS_CONTEXT: ssl.SSLContext | None = None


def _trusted_https_context() -> ssl.SSLContext:
    global _URLLIB_HTTPS_CONTEXT
    if _URLLIB_HTTPS_CONTEXT is None:
        _URLLIB_HTTPS_CONTEXT = ssl.create_default_context(cafile=certifi.where())
    return _URLLIB_HTTPS_CONTEXT


def _urlopen_with_trusted_certs(request: Request, *, timeout: int):
    if urlparse(request.full_url).scheme.lower() == "https":
        return urlopen(request, timeout=timeout, context=_trusted_https_context())
    return urlopen(request, timeout=timeout)


def _no_proxy_opener_with_trusted_certs():
    return build_opener(ProxyHandler({}), HTTPSHandler(context=_trusted_https_context()))


def _is_certificate_verify_error(exc: BaseException) -> bool:
    seen: set[int] = set()
    pending: list[BaseException] = [exc]
    while pending:
        current = pending.pop()
        if id(current) in seen:
            continue
        seen.add(id(current))
        if isinstance(current, ssl.SSLCertVerificationError):
            return True
        message = str(current).lower()
        if "certificate_verify_failed" in message or "self signed certificate" in message:
            return True
        for nested in (getattr(current, "reason", None), getattr(current, "__cause__", None), getattr(current, "__context__", None)):
            if isinstance(nested, BaseException):
                pending.append(nested)
    return False


def _is_telegram_web_url(url: str) -> bool:
    parsed = urlparse(url)
    host = parsed.hostname or ""
    return parsed.scheme.lower() == "https" and host.lower() in {"t.me", "telegram.me"}


SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    group_id INTEGER,
    api_profile_id INTEGER,
    proxy_id INTEGER,
    proxy_timeout_seconds INTEGER,
    phone TEXT NOT NULL DEFAULT '',
    display_name TEXT NOT NULL DEFAULT '',
    group_name TEXT NOT NULL DEFAULT '',
    api_source TEXT NOT NULL DEFAULT '',
    detected_api_id TEXT NOT NULL DEFAULT '',
    detected_api_hash TEXT NOT NULL DEFAULT '',
    api_detected_at TEXT NOT NULL DEFAULT '',
    api_detect_error TEXT NOT NULL DEFAULT '',
    api_detect_attempts INTEGER NOT NULL DEFAULT 0,
    message_notifications_enabled INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'offline',
    session_path TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS account_groups (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    api_profile_id INTEGER,
    default_proxy_id INTEGER,
    risk_policy TEXT NOT NULL DEFAULT 'trusted',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS proxy_servers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL DEFAULT '',
    proxy_type TEXT NOT NULL DEFAULT 'socks5',
    proxy_host TEXT NOT NULL DEFAULT '',
    proxy_port INTEGER NOT NULL DEFAULT 0,
    username TEXT NOT NULL DEFAULT '',
    password TEXT NOT NULL DEFAULT '',
    secret TEXT NOT NULL DEFAULT '',
    enabled INTEGER NOT NULL DEFAULT 1,
    account_usage_count INTEGER NOT NULL DEFAULT 0,
    group_usage_count INTEGER NOT NULL DEFAULT 0,
    is_valid INTEGER NOT NULL DEFAULT 0,
    last_test_result TEXT NOT NULL DEFAULT '',
    last_tested_at TEXT NOT NULL DEFAULT '',
    source_type TEXT NOT NULL DEFAULT 'manual',
    source_subscription_id INTEGER,
    source_node_key TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS proxy_subscriptions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL DEFAULT '',
    subscription_url TEXT NOT NULL DEFAULT '',
    enabled INTEGER NOT NULL DEFAULT 1,
    listen_start_port INTEGER NOT NULL DEFAULT 11001,
    port_count INTEGER NOT NULL DEFAULT 10,
    nodes_per_group INTEGER NOT NULL DEFAULT 3,
    strategy TEXT NOT NULL DEFAULT 'fallback',
    region_filter TEXT NOT NULL DEFAULT '',
    node_count INTEGER NOT NULL DEFAULT 0,
    node_summary TEXT NOT NULL DEFAULT '',
    nodes TEXT NOT NULL DEFAULT '[]',
    preview_nodes TEXT NOT NULL DEFAULT '[]',
    last_refresh_at TEXT NOT NULL DEFAULT '',
    last_error TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS event_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    level TEXT NOT NULL DEFAULT 'info',
    event_type TEXT NOT NULL DEFAULT 'event',
    message TEXT NOT NULL DEFAULT '',
    details TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS action_counters (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id INTEGER NOT NULL,
    kind TEXT NOT NULL,
    target_key TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_action_counters_account_kind_created ON action_counters(account_id, kind, created_at);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS risk_templates (
    key TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    hour INTEGER NOT NULL DEFAULT 0,
    day INTEGER NOT NULL DEFAULT 0,
    dm_interval_seconds INTEGER NOT NULL DEFAULT 0,
    join_day INTEGER NOT NULL DEFAULT 0,
    gmsg_hour INTEGER NOT NULL DEFAULT 0,
    gmsg_day INTEGER NOT NULL DEFAULT 0,
    cross_group_message_interval_seconds INTEGER NOT NULL DEFAULT 0,
    passive_reply_unlimited INTEGER NOT NULL DEFAULT 0,
    note TEXT NOT NULL DEFAULT '',
    color TEXT NOT NULL DEFAULT '#0F6CBD'
);

CREATE TABLE IF NOT EXISTS ai_knowledge_bases (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL DEFAULT '',
    content TEXT NOT NULL DEFAULT '',
    is_default INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS api_profiles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL DEFAULT '',
    api_id TEXT NOT NULL DEFAULT '',
    api_hash TEXT NOT NULL DEFAULT '',
    device_model TEXT NOT NULL DEFAULT '',
    system_version TEXT NOT NULL DEFAULT '',
    app_version TEXT NOT NULL DEFAULT '',
    lang_code TEXT NOT NULL DEFAULT '',
    system_lang_code TEXT NOT NULL DEFAULT '',
    lang_pack TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    is_default INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS tg_resource_categories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    color TEXT NOT NULL DEFAULT '#0F6CBD',
    sort_order INTEGER NOT NULL DEFAULT 0,
    note TEXT NOT NULL DEFAULT '',
    is_system INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS tg_resources (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL DEFAULT '',
    link TEXT NOT NULL UNIQUE,
    display_link TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL DEFAULT '',
    username TEXT NOT NULL DEFAULT '',
    tg_chat_id TEXT NOT NULL DEFAULT '',
    is_private INTEGER NOT NULL DEFAULT 0,
    member_count INTEGER NOT NULL DEFAULT 0,
    description TEXT NOT NULL DEFAULT '',
    language TEXT NOT NULL DEFAULT '',
    category_id INTEGER,
    tags TEXT NOT NULL DEFAULT '[]',
    quality_score INTEGER NOT NULL DEFAULT 0,
    availability TEXT NOT NULL DEFAULT 'unknown',
    can_send_messages INTEGER NOT NULL DEFAULT 0,
    slow_mode_seconds INTEGER NOT NULL DEFAULT 0,
    last_checked_at TEXT NOT NULL DEFAULT '',
    last_checked_by_account_id INTEGER,
    note TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT 'manual',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_tg_resources_category_id ON tg_resources(category_id);
CREATE INDEX IF NOT EXISTS idx_tg_resources_kind ON tg_resources(kind);
CREATE INDEX IF NOT EXISTS idx_tg_resources_availability ON tg_resources(availability);

CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL DEFAULT '',
    category TEXT NOT NULL DEFAULT 'monitor',
    behavior_mode TEXT NOT NULL DEFAULT 'dm',
    daily_user_trigger_limit INTEGER NOT NULL DEFAULT 0,
    monitor_collect_group_links INTEGER NOT NULL DEFAULT 0,
    skip_join_monitor INTEGER NOT NULL DEFAULT 0,
    poll_interval_seconds INTEGER NOT NULL DEFAULT 5,
    auto_collect_customers INTEGER NOT NULL DEFAULT 1,
    description TEXT NOT NULL DEFAULT '',
    keywords TEXT NOT NULL DEFAULT '',
    first_reply_templates TEXT NOT NULL DEFAULT '',
    forward_as_original INTEGER NOT NULL DEFAULT 0,
    ai_prompt_enabled INTEGER NOT NULL DEFAULT 0,
    ai_followup_enabled INTEGER NOT NULL DEFAULT 1,
    ai_knowledge_base_source TEXT NOT NULL DEFAULT 'default',
    ai_knowledge_base_id INTEGER,
    ai_knowledge_base TEXT NOT NULL DEFAULT '',
    ai_followup_auto_handoff_keywords TEXT NOT NULL DEFAULT '',
    ai_followup_safety_mode TEXT NOT NULL DEFAULT 'balanced',
    ai_intent_enabled INTEGER NOT NULL DEFAULT 0,
    ai_intent_prompt TEXT NOT NULL DEFAULT '',
    ai_intent_match_action TEXT NOT NULL DEFAULT 'skip',
    forward_append_context INTEGER NOT NULL DEFAULT 0,
    task_groups TEXT NOT NULL DEFAULT '[]',
    group_links TEXT NOT NULL DEFAULT '[]',
    account_ids TEXT NOT NULL DEFAULT '[]',
    hit_count INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'draft',
    started_at TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS conversations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id INTEGER NOT NULL,
    account_id INTEGER,
    source_group_link TEXT NOT NULL DEFAULT '',
    target_user_id TEXT NOT NULL DEFAULT '',
    target_access_hash TEXT NOT NULL DEFAULT '',
    target_username TEXT NOT NULL DEFAULT '',
    target_display_name TEXT NOT NULL DEFAULT '',
    hit_keyword TEXT NOT NULL DEFAULT '',
    hit_message_id TEXT NOT NULL DEFAULT '',
    hit_message_text TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'waiting',
    reply_mode TEXT NOT NULL DEFAULT 'manual',
    notifications_enabled INTEGER NOT NULL DEFAULT 0,
    last_action TEXT NOT NULL DEFAULT '',
    reason TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS conversation_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id INTEGER NOT NULL,
    role TEXT NOT NULL DEFAULT 'system',
    text TEXT NOT NULL DEFAULT '',
    tg_message_id TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS forward_records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id INTEGER NOT NULL,
    group_name TEXT NOT NULL DEFAULT '',
    group_link TEXT NOT NULL DEFAULT '',
    keyword TEXT NOT NULL DEFAULT '',
    target_name TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending',
    error_message TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS dm_queue (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id INTEGER NOT NULL,
    account_id INTEGER NOT NULL,
    text TEXT NOT NULL DEFAULT '',
    kind TEXT NOT NULL DEFAULT 'first_reply',
    status TEXT NOT NULL DEFAULT 'pending',
    attempts INTEGER NOT NULL DEFAULT 0,
    error_message TEXT NOT NULL DEFAULT '',
    scheduled_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    sent_at TEXT
);

CREATE TABLE IF NOT EXISTS processed_group_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id INTEGER NOT NULL,
    account_id INTEGER NOT NULL,
    group_link TEXT NOT NULL DEFAULT '',
    tg_message_id TEXT NOT NULL DEFAULT '',
    action TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(task_id, account_id, group_link, tg_message_id)
);

CREATE TABLE IF NOT EXISTS task_user_daily_triggers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id INTEGER NOT NULL,
    target_user_id TEXT NOT NULL DEFAULT '',
    trigger_date TEXT NOT NULL DEFAULT '',
    trigger_count INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(task_id, target_user_id, trigger_date)
);

CREATE TABLE IF NOT EXISTS task_user_daily_trigger_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id INTEGER NOT NULL,
    target_user_id TEXT NOT NULL DEFAULT '',
    group_link TEXT NOT NULL DEFAULT '',
    tg_message_id TEXT NOT NULL DEFAULT '',
    trigger_date TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(task_id, target_user_id, group_link, tg_message_id)
);

CREATE TABLE IF NOT EXISTS forwarded_group_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id INTEGER NOT NULL,
    group_link TEXT NOT NULL DEFAULT '',
    tg_message_id TEXT NOT NULL DEFAULT '',
    forward_target TEXT NOT NULL DEFAULT '',
    account_id INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'claimed',
    error_msg TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(task_id, group_link, tg_message_id, forward_target)
);

CREATE TABLE IF NOT EXISTS task_runtime_bindings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id INTEGER NOT NULL,
    group_link TEXT NOT NULL DEFAULT '',
    group_name TEXT NOT NULL DEFAULT '',
    account_id INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'assigned',
    in_group INTEGER NOT NULL DEFAULT 0,
    exception_reason TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(task_id, group_link, account_id)
);

CREATE TABLE IF NOT EXISTS group_message_task_configs (
    task_id INTEGER PRIMARY KEY,
    template_mode TEXT NOT NULL DEFAULT 'rotation',
    templates TEXT NOT NULL DEFAULT '[]',
    ai_prompt TEXT NOT NULL DEFAULT '',
    schedule_mode TEXT NOT NULL DEFAULT 'immediate',
    scheduled_at TEXT NOT NULL DEFAULT '',
    recurring_type TEXT NOT NULL DEFAULT 'daily',
    recurring_minutes INTEGER NOT NULL DEFAULT 60,
    active_window_start TEXT NOT NULL DEFAULT '09:00',
    active_window_end TEXT NOT NULL DEFAULT '22:00',
    end_condition TEXT NOT NULL DEFAULT 'never',
    end_until TEXT NOT NULL DEFAULT '',
    end_rounds INTEGER NOT NULL DEFAULT 1,
    messages_per_group INTEGER NOT NULL DEFAULT 1,
    intra_group_interval INTEGER NOT NULL DEFAULT 60,
    dedupe_per_group INTEGER NOT NULL DEFAULT 1,
    retry_max INTEGER NOT NULL DEFAULT 2,
    retry_interval INTEGER NOT NULL DEFAULT 60,
    floodwait_strategy TEXT NOT NULL DEFAULT 'respect',
    not_in_group_strategy TEXT NOT NULL DEFAULT 'auto_join',
    consecutive_fail_threshold INTEGER NOT NULL DEFAULT 3,
    assign_strategy TEXT NOT NULL DEFAULT 'even',
    allow_multi_account INTEGER NOT NULL DEFAULT 0,
    offline_strategy TEXT NOT NULL DEFAULT 'pause_group',
    enable_dm_reply INTEGER NOT NULL DEFAULT 0,
    dm_reply_mode TEXT NOT NULL DEFAULT 'manual',
    ai_knowledge_base_source TEXT NOT NULL DEFAULT 'default',
    ai_knowledge_base_id INTEGER,
    ai_knowledge_base TEXT NOT NULL DEFAULT '',
    ai_followup_auto_handoff_keywords TEXT NOT NULL DEFAULT '',
    ai_followup_safety_mode TEXT NOT NULL DEFAULT 'balanced',
    note TEXT NOT NULL DEFAULT '',
    attachment_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS group_message_send_records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id INTEGER NOT NULL,
    account_id INTEGER,
    group_link TEXT NOT NULL DEFAULT '',
    group_name TEXT NOT NULL DEFAULT '',
    message_text TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending',
    attempt_count INTEGER NOT NULL DEFAULT 0,
    error_message TEXT NOT NULL DEFAULT '',
    tg_message_id TEXT NOT NULL DEFAULT '',
    round_index INTEGER NOT NULL DEFAULT 0,
    message_index INTEGER NOT NULL DEFAULT 0,
    scheduled_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    sent_at TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_group_message_send_records_task_id ON group_message_send_records(task_id);
CREATE INDEX IF NOT EXISTS idx_group_message_send_records_status ON group_message_send_records(status);
CREATE INDEX IF NOT EXISTS idx_group_message_send_records_account_id ON group_message_send_records(account_id);

CREATE TABLE IF NOT EXISTS customers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    telegram_user_id TEXT NOT NULL DEFAULT '',
    access_hash TEXT NOT NULL DEFAULT '',
    username TEXT NOT NULL DEFAULT '',
    display_name TEXT NOT NULL DEFAULT '',
    phone TEXT NOT NULL DEFAULT '',
    bio TEXT NOT NULL DEFAULT '',
    tags TEXT NOT NULL DEFAULT '[]',
    source TEXT NOT NULL DEFAULT 'manual',
    hit_records TEXT NOT NULL DEFAULT '[]',
    notes TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'new',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(telegram_user_id)
);

CREATE INDEX IF NOT EXISTS idx_customers_status ON customers(status);
CREATE INDEX IF NOT EXISTS idx_customers_created_at ON customers(created_at);

CREATE TABLE IF NOT EXISTS contacts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    telegram_user_id TEXT NOT NULL DEFAULT '',
    access_hash TEXT NOT NULL DEFAULT '',
    username TEXT NOT NULL DEFAULT '',
    display_name TEXT NOT NULL DEFAULT '',
    bio TEXT NOT NULL DEFAULT '',
    language_code TEXT NOT NULL DEFAULT '',
    is_bot INTEGER NOT NULL DEFAULT 0,
    is_premium INTEGER NOT NULL DEFAULT 0,
    is_verified INTEGER NOT NULL DEFAULT 0,
    message_count INTEGER NOT NULL DEFAULT 0,
    first_seen_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    last_seen_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    groups_seen TEXT NOT NULL DEFAULT '[]',
    sampled_messages TEXT NOT NULL DEFAULT '[]',
    source_task_ids TEXT NOT NULL DEFAULT '[]',
    tags TEXT NOT NULL DEFAULT '[]',
    score INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'active',
    promoted_customer_id INTEGER,
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(telegram_user_id)
);

CREATE INDEX IF NOT EXISTS idx_contacts_status ON contacts(status);
CREATE INDEX IF NOT EXISTS idx_contacts_last_seen ON contacts(last_seen_at);
CREATE INDEX IF NOT EXISTS idx_contacts_message_count ON contacts(message_count);

CREATE TABLE IF NOT EXISTS active_user_collect_task_configs (
    task_id INTEGER PRIMARY KEY,
    lookback_hours INTEGER NOT NULL DEFAULT 24,
    min_messages INTEGER NOT NULL DEFAULT 3,
    sampled_messages_per_user INTEGER NOT NULL DEFAULT 3,
    exclude_bots INTEGER NOT NULL DEFAULT 1,
    require_username INTEGER NOT NULL DEFAULT 0,
    exclude_premium INTEGER NOT NULL DEFAULT 0,
    only_premium INTEGER NOT NULL DEFAULT 0,
    language_whitelist TEXT NOT NULL DEFAULT '',
    exclude_existing_customers INTEGER NOT NULL DEFAULT 1,
    dedupe_pool INTEGER NOT NULL DEFAULT 1,
    pool_tag TEXT NOT NULL DEFAULT '',
    max_users_per_group_per_run INTEGER NOT NULL DEFAULT 200,
    max_users_total INTEGER NOT NULL DEFAULT 0,
    schedule_mode TEXT NOT NULL DEFAULT 'continuous',
    recurring_minutes INTEGER NOT NULL DEFAULT 360,
    active_window_start TEXT NOT NULL DEFAULT '',
    active_window_end TEXT NOT NULL DEFAULT '',
    end_condition TEXT NOT NULL DEFAULT 'never',
    end_until TEXT NOT NULL DEFAULT '',
    end_target_count INTEGER NOT NULL DEFAULT 0,
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS verification_records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id INTEGER NOT NULL,
    account_id INTEGER NOT NULL,
    group_link TEXT NOT NULL DEFAULT '',
    verification_type TEXT NOT NULL DEFAULT '',
    question_text TEXT NOT NULL DEFAULT '',
    ai_answer TEXT NOT NULL DEFAULT '',
    ai_confidence REAL NOT NULL DEFAULT 0.0,
    handled_by TEXT NOT NULL DEFAULT '',
    success INTEGER NOT NULL DEFAULT 0,
    error_message TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    completed_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_verification_records_task ON verification_records(task_id);
CREATE INDEX IF NOT EXISTS idx_verification_records_account ON verification_records(account_id);
CREATE INDEX IF NOT EXISTS idx_verification_records_type ON verification_records(verification_type);
"""

DEFAULT_RISK_TEMPLATES = [
    ("trusted", "稳定账号", 3, 15, 60, 3, 5, 20, 0, 0, "02:00-07:00", "#7C3AED"),
    ("unlimited", "不受限", 0, 0, 0, 0, 0, 0, 0, 1, "不做频率限制", "#107C10"),
]
LEGACY_DEFAULT_RISK_KEYS = ("warmup", "observe", "normal", "quarantine")

TG_RESOURCE_SYSTEM_CATEGORY_FROM_TASK = "来自任务"
TG_GROUP_LINK_RE = re.compile(
    r"(?:(?:https?://)?(?:t\.me|telegram\.me)/(?:joinchat/[A-Za-z0-9_-]+|\+[A-Za-z0-9_-]+|[A-Za-z][A-Za-z0-9_]{2,31})(?:/[^\s<>()\[\]{}\"'，。！？、]*)?)",
    re.IGNORECASE,
)
TG_LINK_RESERVED_NAMES = {"addstickers", "bg", "boost", "iv", "login", "premium", "proxy", "s", "share", "socks"}

DEFAULT_API_PROFILES = [
    ("Android Official", "6", "eb06d4abfb49dc3eeb1aeb98ae0f581e", "Samsung SM-G998B", "SDK 31", "8.4.1 (2522)", "en", "en", "android", "Official Telegram Android API preset", 0),
    ("Desktop", "2040", "b18441a1ff607e10a989891a5462e627", "Desktop", "Windows 10", "6.7.8 x64", "en", "en", "tdesktop", "Official Telegram Desktop API preset", 0),
    ("macOS", "2834", "fb8d98bb49f34ae4f0d0d5c1f336d661", "MacBook Pro", "macOS 14.0", "8.4", "en", "en", "macos", "Official Telegram macOS API preset", 0),
    ("Web Z", "2496", "8da85b0d5bfe62527e5b244c209159c3", "Chrome 120.0", "Windows", "1.28.3 Z", "en", "en", "", "Official Telegram Web Z API preset", 0),
    ("iOS", "10840", "f6efc4f73d5efc98be8bd3a614d1bb4d", "iPhone 13 Pro Max", "iOS 17.0", "8.4", "en", "en", "ios", "Official Telegram iOS API preset", 0),
    ("Android X", "21724", "3e0cb5efcd52300aec5994fdfc5bdc16", "Samsung SM-G998B", "SDK 31", "8.4.1 (2522)", "en", "en", "android", "Official Telegram Android API preset", 0),
    ("Android APK 12.7.3", "4", "014b35b6184100b085b0d0572f9b5103", "Samsung SM-G998B", "SDK 31", "12.7.3", "en", "en", "android", "Extracted from Telegram.apk", 1),
]


async def initialize_database() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("PRAGMA journal_mode=WAL;")
        await db.executescript(SCHEMA)
        columns = await _get_columns(db, "accounts")
        if "group_id" not in columns:
            await db.execute("ALTER TABLE accounts ADD COLUMN group_id INTEGER")
        if "api_profile_id" not in columns:
            await db.execute("ALTER TABLE accounts ADD COLUMN api_profile_id INTEGER")
        if "proxy_id" not in columns:
            await db.execute("ALTER TABLE accounts ADD COLUMN proxy_id INTEGER")
        if "proxy_timeout_seconds" not in columns:
            await db.execute("ALTER TABLE accounts ADD COLUMN proxy_timeout_seconds INTEGER")
        if "api_source" not in columns:
            await db.execute("ALTER TABLE accounts ADD COLUMN api_source TEXT NOT NULL DEFAULT ''")
        if "detected_api_id" not in columns:
            await db.execute("ALTER TABLE accounts ADD COLUMN detected_api_id TEXT NOT NULL DEFAULT ''")
        if "detected_api_hash" not in columns:
            await db.execute("ALTER TABLE accounts ADD COLUMN detected_api_hash TEXT NOT NULL DEFAULT ''")
        if "api_detected_at" not in columns:
            await db.execute("ALTER TABLE accounts ADD COLUMN api_detected_at TEXT NOT NULL DEFAULT ''")
        if "api_detect_error" not in columns:
            await db.execute("ALTER TABLE accounts ADD COLUMN api_detect_error TEXT NOT NULL DEFAULT ''")
        if "api_detect_attempts" not in columns:
            await db.execute("ALTER TABLE accounts ADD COLUMN api_detect_attempts INTEGER NOT NULL DEFAULT 0")
        if "message_notifications_enabled" not in columns:
            await db.execute("ALTER TABLE accounts ADD COLUMN message_notifications_enabled INTEGER NOT NULL DEFAULT 0")
        group_columns = await _get_columns(db, "account_groups")
        if "api_profile_id" not in group_columns:
            await db.execute("ALTER TABLE account_groups ADD COLUMN api_profile_id INTEGER")
        if "default_proxy_id" not in group_columns:
            await db.execute("ALTER TABLE account_groups ADD COLUMN default_proxy_id INTEGER")
        proxy_columns = await _get_columns(db, "proxy_servers")
        if "username" not in proxy_columns:
            await db.execute("ALTER TABLE proxy_servers ADD COLUMN username TEXT NOT NULL DEFAULT ''")
        if "password" not in proxy_columns:
            await db.execute("ALTER TABLE proxy_servers ADD COLUMN password TEXT NOT NULL DEFAULT ''")
        if "secret" not in proxy_columns:
            await db.execute("ALTER TABLE proxy_servers ADD COLUMN secret TEXT NOT NULL DEFAULT ''")
        if "enabled" not in proxy_columns:
            await db.execute("ALTER TABLE proxy_servers ADD COLUMN enabled INTEGER NOT NULL DEFAULT 1")
        if "last_tested_at" not in proxy_columns:
            await db.execute("ALTER TABLE proxy_servers ADD COLUMN last_tested_at TEXT NOT NULL DEFAULT ''")
        if "source_type" not in proxy_columns:
            await db.execute("ALTER TABLE proxy_servers ADD COLUMN source_type TEXT NOT NULL DEFAULT 'manual'")
        if "source_subscription_id" not in proxy_columns:
            await db.execute("ALTER TABLE proxy_servers ADD COLUMN source_subscription_id INTEGER")
        if "source_node_key" not in proxy_columns:
            await db.execute("ALTER TABLE proxy_servers ADD COLUMN source_node_key TEXT NOT NULL DEFAULT ''")
        proxy_subscription_columns = await _get_columns(db, "proxy_subscriptions")
        if "node_count" not in proxy_subscription_columns:
            await db.execute("ALTER TABLE proxy_subscriptions ADD COLUMN node_count INTEGER NOT NULL DEFAULT 0")
        if "node_summary" not in proxy_subscription_columns:
            await db.execute("ALTER TABLE proxy_subscriptions ADD COLUMN node_summary TEXT NOT NULL DEFAULT ''")
        if "nodes" not in proxy_subscription_columns:
            await db.execute("ALTER TABLE proxy_subscriptions ADD COLUMN nodes TEXT NOT NULL DEFAULT '[]'")
        if "preview_nodes" not in proxy_subscription_columns:
            await db.execute("ALTER TABLE proxy_subscriptions ADD COLUMN preview_nodes TEXT NOT NULL DEFAULT '[]'")
        task_columns = await _get_columns(db, "tasks")
        if "first_reply_templates" not in task_columns:
            await db.execute("ALTER TABLE tasks ADD COLUMN first_reply_templates TEXT NOT NULL DEFAULT ''")
        if "forward_as_original" not in task_columns:
            await db.execute("ALTER TABLE tasks ADD COLUMN forward_as_original INTEGER NOT NULL DEFAULT 0")
        if "ai_prompt_enabled" not in task_columns:
            await db.execute("ALTER TABLE tasks ADD COLUMN ai_prompt_enabled INTEGER NOT NULL DEFAULT 0")
        if "enable_group_profile" not in task_columns:
            await db.execute("ALTER TABLE tasks ADD COLUMN enable_group_profile INTEGER NOT NULL DEFAULT 0")
        if "ai_followup_enabled" not in task_columns:
            await db.execute("ALTER TABLE tasks ADD COLUMN ai_followup_enabled INTEGER NOT NULL DEFAULT 1")
        if "ai_knowledge_base_source" not in task_columns:
            await db.execute("ALTER TABLE tasks ADD COLUMN ai_knowledge_base_source TEXT NOT NULL DEFAULT 'default'")
        if "ai_knowledge_base_id" not in task_columns:
            await db.execute("ALTER TABLE tasks ADD COLUMN ai_knowledge_base_id INTEGER")
        if "ai_knowledge_base" not in task_columns:
            await db.execute("ALTER TABLE tasks ADD COLUMN ai_knowledge_base TEXT NOT NULL DEFAULT ''")
        if "ai_followup_auto_handoff_keywords" not in task_columns:
            await db.execute("ALTER TABLE tasks ADD COLUMN ai_followup_auto_handoff_keywords TEXT NOT NULL DEFAULT ''")
        if "ai_followup_safety_mode" not in task_columns:
            await db.execute("ALTER TABLE tasks ADD COLUMN ai_followup_safety_mode TEXT NOT NULL DEFAULT 'balanced'")
        if "ai_intent_enabled" not in task_columns:
            await db.execute("ALTER TABLE tasks ADD COLUMN ai_intent_enabled INTEGER NOT NULL DEFAULT 0")
        if "ai_intent_prompt" not in task_columns:
            await db.execute("ALTER TABLE tasks ADD COLUMN ai_intent_prompt TEXT NOT NULL DEFAULT ''")
        if "ai_intent_match_action" not in task_columns:
            await db.execute("ALTER TABLE tasks ADD COLUMN ai_intent_match_action TEXT NOT NULL DEFAULT 'skip'")
        if "forward_append_context" not in task_columns:
            await db.execute("ALTER TABLE tasks ADD COLUMN forward_append_context INTEGER NOT NULL DEFAULT 0")
        if "task_groups" not in task_columns:
            await db.execute("ALTER TABLE tasks ADD COLUMN task_groups TEXT NOT NULL DEFAULT '[]'")
        if "group_links" not in task_columns:
            await db.execute("ALTER TABLE tasks ADD COLUMN group_links TEXT NOT NULL DEFAULT '[]'")
        if "account_ids" not in task_columns:
            await db.execute("ALTER TABLE tasks ADD COLUMN account_ids TEXT NOT NULL DEFAULT '[]'")
        if "daily_user_trigger_limit" not in task_columns:
            await db.execute("ALTER TABLE tasks ADD COLUMN daily_user_trigger_limit INTEGER NOT NULL DEFAULT 0")
        if "monitor_collect_group_links" not in task_columns:
            await db.execute("ALTER TABLE tasks ADD COLUMN monitor_collect_group_links INTEGER NOT NULL DEFAULT 0")
        if "skip_join_monitor" not in task_columns:
            await db.execute("ALTER TABLE tasks ADD COLUMN skip_join_monitor INTEGER NOT NULL DEFAULT 0")
        if "poll_interval_seconds" not in task_columns:
            await db.execute("ALTER TABLE tasks ADD COLUMN poll_interval_seconds INTEGER NOT NULL DEFAULT 5")
        if "hit_count" not in task_columns:
            await db.execute("ALTER TABLE tasks ADD COLUMN hit_count INTEGER NOT NULL DEFAULT 0")
        if "started_at" not in task_columns:
            await db.execute("ALTER TABLE tasks ADD COLUMN started_at TEXT")
        if "auto_collect_customers" not in task_columns:
            await db.execute("ALTER TABLE tasks ADD COLUMN auto_collect_customers INTEGER NOT NULL DEFAULT 1")
        group_message_config_columns = await _get_columns(db, "group_message_task_configs")
        group_message_config_defaults = {
            "template_mode": "TEXT NOT NULL DEFAULT 'rotation'",
            "templates": "TEXT NOT NULL DEFAULT '[]'",
            "ai_prompt": "TEXT NOT NULL DEFAULT ''",
            "enable_group_profile": "INTEGER NOT NULL DEFAULT 0",
            "schedule_mode": "TEXT NOT NULL DEFAULT 'immediate'",
            "scheduled_at": "TEXT NOT NULL DEFAULT ''",
            "recurring_type": "TEXT NOT NULL DEFAULT 'daily'",
            "recurring_minutes": "INTEGER NOT NULL DEFAULT 60",
            "active_window_start": "TEXT NOT NULL DEFAULT '09:00'",
            "active_window_end": "TEXT NOT NULL DEFAULT '22:00'",
            "end_condition": "TEXT NOT NULL DEFAULT 'never'",
            "end_until": "TEXT NOT NULL DEFAULT ''",
            "end_rounds": "INTEGER NOT NULL DEFAULT 1",
            "messages_per_group": "INTEGER NOT NULL DEFAULT 1",
            "intra_group_interval": "INTEGER NOT NULL DEFAULT 60",
            "dedupe_per_group": "INTEGER NOT NULL DEFAULT 1",
            "retry_max": "INTEGER NOT NULL DEFAULT 2",
            "retry_interval": "INTEGER NOT NULL DEFAULT 60",
            "floodwait_strategy": "TEXT NOT NULL DEFAULT 'respect'",
            "not_in_group_strategy": "TEXT NOT NULL DEFAULT 'auto_join'",
            "consecutive_fail_threshold": "INTEGER NOT NULL DEFAULT 3",
            "assign_strategy": "TEXT NOT NULL DEFAULT 'even'",
            "allow_multi_account": "INTEGER NOT NULL DEFAULT 0",
            "offline_strategy": "TEXT NOT NULL DEFAULT 'pause_group'",
            "enable_dm_reply": "INTEGER NOT NULL DEFAULT 0",
            "dm_reply_mode": "TEXT NOT NULL DEFAULT 'manual'",
            "ai_knowledge_base_source": "TEXT NOT NULL DEFAULT 'default'",
            "ai_knowledge_base_id": "INTEGER",
            "ai_knowledge_base": "TEXT NOT NULL DEFAULT ''",
            "ai_followup_auto_handoff_keywords": "TEXT NOT NULL DEFAULT ''",
            "ai_followup_safety_mode": "TEXT NOT NULL DEFAULT 'balanced'",
            "note": "TEXT NOT NULL DEFAULT ''",
            "attachment_json": "TEXT NOT NULL DEFAULT '{}'",
            "created_at": "TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP",
            "updated_at": "TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP",
        }
        for column, definition in group_message_config_defaults.items():
            if column not in group_message_config_columns:
                await db.execute(f"ALTER TABLE group_message_task_configs ADD COLUMN {column} {definition}")
        group_message_record_columns = await _get_columns(db, "group_message_send_records")
        group_message_record_defaults = {
            "task_id": "INTEGER NOT NULL DEFAULT 0",
            "account_id": "INTEGER",
            "group_link": "TEXT NOT NULL DEFAULT ''",
            "group_name": "TEXT NOT NULL DEFAULT ''",
            "message_text": "TEXT NOT NULL DEFAULT ''",
            "status": "TEXT NOT NULL DEFAULT 'pending'",
            "attempt_count": "INTEGER NOT NULL DEFAULT 0",
            "error_message": "TEXT NOT NULL DEFAULT ''",
            "tg_message_id": "TEXT NOT NULL DEFAULT ''",
            "round_index": "INTEGER NOT NULL DEFAULT 0",
            "message_index": "INTEGER NOT NULL DEFAULT 0",
            "scheduled_at": "TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP",
            "sent_at": "TEXT",
            "created_at": "TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP",
            "updated_at": "TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP",
        }
        for column, definition in group_message_record_defaults.items():
            if column not in group_message_record_columns:
                await db.execute(f"ALTER TABLE group_message_send_records ADD COLUMN {column} {definition}")
        
        # Active user collect task configs migration
        active_user_collect_config_columns = await _get_columns(db, "active_user_collect_task_configs")
        active_user_collect_config_defaults = {
            "lookback_hours": "INTEGER NOT NULL DEFAULT 24",
            "min_messages": "INTEGER NOT NULL DEFAULT 3",
            "sampled_messages_per_user": "INTEGER NOT NULL DEFAULT 3",
            "exclude_bots": "INTEGER NOT NULL DEFAULT 1",
            "require_username": "INTEGER NOT NULL DEFAULT 0",
            "exclude_premium": "INTEGER NOT NULL DEFAULT 0",
            "only_premium": "INTEGER NOT NULL DEFAULT 0",
            "language_whitelist": "TEXT NOT NULL DEFAULT ''",
            "exclude_existing_customers": "INTEGER NOT NULL DEFAULT 1",
            "dedupe_pool": "INTEGER NOT NULL DEFAULT 1",
            "pool_tag": "TEXT NOT NULL DEFAULT ''",
            "max_users_per_group_per_run": "INTEGER NOT NULL DEFAULT 200",
            "max_users_total": "INTEGER NOT NULL DEFAULT 0",
            "schedule_mode": "TEXT NOT NULL DEFAULT 'continuous'",
            "recurring_minutes": "INTEGER NOT NULL DEFAULT 360",
            "active_window_start": "TEXT NOT NULL DEFAULT ''",
            "active_window_end": "TEXT NOT NULL DEFAULT ''",
            "end_condition": "TEXT NOT NULL DEFAULT 'never'",
            "end_until": "TEXT NOT NULL DEFAULT ''",
            "end_target_count": "INTEGER NOT NULL DEFAULT 0",
            "note": "TEXT NOT NULL DEFAULT ''",
            "created_at": "TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP",
            "updated_at": "TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP",
        }
        for column, definition in active_user_collect_config_defaults.items():
            if column not in active_user_collect_config_columns:
                await db.execute(f"ALTER TABLE active_user_collect_task_configs ADD COLUMN {column} {definition}")
        
        # Contacts table migration
        contacts_columns = await _get_columns(db, "contacts")
        contacts_defaults = {
            "telegram_user_id": "TEXT NOT NULL DEFAULT ''",
            "access_hash": "TEXT NOT NULL DEFAULT ''",
            "username": "TEXT NOT NULL DEFAULT ''",
            "display_name": "TEXT NOT NULL DEFAULT ''",
            "bio": "TEXT NOT NULL DEFAULT ''",
            "language_code": "TEXT NOT NULL DEFAULT ''",
            "is_bot": "INTEGER NOT NULL DEFAULT 0",
            "is_premium": "INTEGER NOT NULL DEFAULT 0",
            "is_verified": "INTEGER NOT NULL DEFAULT 0",
            "message_count": "INTEGER NOT NULL DEFAULT 0",
            "first_seen_at": "TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP",
            "last_seen_at": "TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP",
            "groups_seen": "TEXT NOT NULL DEFAULT '[]'",
            "sampled_messages": "TEXT NOT NULL DEFAULT '[]'",
            "source_task_ids": "TEXT NOT NULL DEFAULT '[]'",
            "tags": "TEXT NOT NULL DEFAULT '[]'",
            "score": "INTEGER NOT NULL DEFAULT 0",
            "status": "TEXT NOT NULL DEFAULT 'active'",
            "promoted_customer_id": "INTEGER",
            "notes": "TEXT NOT NULL DEFAULT ''",
            "created_at": "TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP",
            "updated_at": "TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP",
        }
        for column, definition in contacts_defaults.items():
            if column not in contacts_columns:
                await db.execute(f"ALTER TABLE contacts ADD COLUMN {column} {definition}")
        
        conversation_columns = await _get_columns(db, "conversations")
        if "account_id" not in conversation_columns:
            await db.execute("ALTER TABLE conversations ADD COLUMN account_id INTEGER")
        if "source_group_link" not in conversation_columns:
            await db.execute("ALTER TABLE conversations ADD COLUMN source_group_link TEXT NOT NULL DEFAULT ''")
        if "target_user_id" not in conversation_columns:
            await db.execute("ALTER TABLE conversations ADD COLUMN target_user_id TEXT NOT NULL DEFAULT ''")
        if "target_access_hash" not in conversation_columns:
            await db.execute("ALTER TABLE conversations ADD COLUMN target_access_hash TEXT NOT NULL DEFAULT ''")
        if "target_username" not in conversation_columns:
            await db.execute("ALTER TABLE conversations ADD COLUMN target_username TEXT NOT NULL DEFAULT ''")
        if "hit_keyword" not in conversation_columns:
            await db.execute("ALTER TABLE conversations ADD COLUMN hit_keyword TEXT NOT NULL DEFAULT ''")
        if "hit_message_id" not in conversation_columns:
            await db.execute("ALTER TABLE conversations ADD COLUMN hit_message_id TEXT NOT NULL DEFAULT ''")
        if "hit_message_text" not in conversation_columns:
            await db.execute("ALTER TABLE conversations ADD COLUMN hit_message_text TEXT NOT NULL DEFAULT ''")
        if "reply_mode" not in conversation_columns:
            await db.execute("ALTER TABLE conversations ADD COLUMN reply_mode TEXT NOT NULL DEFAULT 'manual'")
        if "notifications_enabled" not in conversation_columns:
            await db.execute("ALTER TABLE conversations ADD COLUMN notifications_enabled INTEGER NOT NULL DEFAULT 0")
        await db.execute("UPDATE conversations SET notifications_enabled = 0")
        if "last_action" not in conversation_columns:
            await db.execute("ALTER TABLE conversations ADD COLUMN last_action TEXT NOT NULL DEFAULT ''")
        # 验证相关字段
        if "verification_type" not in conversation_columns:
            await db.execute("ALTER TABLE conversations ADD COLUMN verification_type TEXT NOT NULL DEFAULT ''")
        if "verification_data" not in conversation_columns:
            await db.execute("ALTER TABLE conversations ADD COLUMN verification_data TEXT NOT NULL DEFAULT ''")
        if "group_link" not in conversation_columns:
            await db.execute("ALTER TABLE conversations ADD COLUMN group_link TEXT NOT NULL DEFAULT ''")
        message_columns = await _get_columns(db, "conversation_messages")
        if "tg_message_id" not in message_columns:
            await db.execute("ALTER TABLE conversation_messages ADD COLUMN tg_message_id TEXT NOT NULL DEFAULT ''")
        # 验证按钮字段
        if "verification_buttons" not in message_columns:
            await db.execute("ALTER TABLE conversation_messages ADD COLUMN verification_buttons TEXT NOT NULL DEFAULT ''")
        forward_record_columns = await _get_columns(db, "forward_records")
        if "group_name" not in forward_record_columns:
            await db.execute("ALTER TABLE forward_records ADD COLUMN group_name TEXT NOT NULL DEFAULT ''")
        if "group_link" not in forward_record_columns:
            await db.execute("ALTER TABLE forward_records ADD COLUMN group_link TEXT NOT NULL DEFAULT ''")
        if "keyword" not in forward_record_columns:
            await db.execute("ALTER TABLE forward_records ADD COLUMN keyword TEXT NOT NULL DEFAULT ''")
        action_counter_columns = await _get_columns(db, "action_counters")
        if "target_key" not in action_counter_columns:
            await db.execute("ALTER TABLE action_counters ADD COLUMN target_key TEXT NOT NULL DEFAULT ''")
        risk_columns = await _get_columns(db, "risk_templates")
        if "dm_interval_seconds" not in risk_columns:
            await db.execute("ALTER TABLE risk_templates ADD COLUMN dm_interval_seconds INTEGER NOT NULL DEFAULT 0")
            await db.execute("UPDATE risk_templates SET dm_interval_seconds = 60 WHERE key = 'trusted' AND dm_interval_seconds = 0")
        if "passive_reply_unlimited" not in risk_columns:
            await db.execute("ALTER TABLE risk_templates ADD COLUMN passive_reply_unlimited INTEGER NOT NULL DEFAULT 0")
        if "cross_group_message_interval_seconds" not in risk_columns:
            await db.execute("ALTER TABLE risk_templates ADD COLUMN cross_group_message_interval_seconds INTEGER NOT NULL DEFAULT 0")
        legacy_risk_placeholders = ",".join("?" for _ in LEGACY_DEFAULT_RISK_KEYS)
        await db.execute(
            f"UPDATE account_groups SET risk_policy = 'trusted' WHERE risk_policy IN ({legacy_risk_placeholders})",
            LEGACY_DEFAULT_RISK_KEYS,
        )
        await db.execute(
            f"DELETE FROM risk_templates WHERE key IN ({legacy_risk_placeholders})",
            LEGACY_DEFAULT_RISK_KEYS,
        )
        api_profile_columns = await _get_columns(db, "api_profiles")
        if "is_default" not in api_profile_columns:
            await db.execute("ALTER TABLE api_profiles ADD COLUMN is_default INTEGER NOT NULL DEFAULT 0")
        category_columns = await _get_columns(db, "tg_resource_categories")
        if "is_system" not in category_columns:
            await db.execute("ALTER TABLE tg_resource_categories ADD COLUMN is_system INTEGER NOT NULL DEFAULT 0")
        # 群画像字段迁移
        tg_resources_columns = await _get_columns(db, "tg_resources")
        if "profile_style" not in tg_resources_columns:
            await db.execute("ALTER TABLE tg_resources ADD COLUMN profile_style TEXT NOT NULL DEFAULT ''")
        if "profile_tone" not in tg_resources_columns:
            await db.execute("ALTER TABLE tg_resources ADD COLUMN profile_tone TEXT NOT NULL DEFAULT ''")
        if "profile_topics" not in tg_resources_columns:
            await db.execute("ALTER TABLE tg_resources ADD COLUMN profile_topics TEXT NOT NULL DEFAULT '[]'")
        if "profile_ad_tolerance" not in tg_resources_columns:
            await db.execute("ALTER TABLE tg_resources ADD COLUMN profile_ad_tolerance TEXT NOT NULL DEFAULT ''")
        if "profile_activity_level" not in tg_resources_columns:
            await db.execute("ALTER TABLE tg_resources ADD COLUMN profile_activity_level TEXT NOT NULL DEFAULT ''")
        if "profile_summary" not in tg_resources_columns:
            await db.execute("ALTER TABLE tg_resources ADD COLUMN profile_summary TEXT NOT NULL DEFAULT ''")
        if "profile_analyzed_at" not in tg_resources_columns:
            await db.execute("ALTER TABLE tg_resources ADD COLUMN profile_analyzed_at TEXT NOT NULL DEFAULT ''")
        
        await db.execute(
            "INSERT OR IGNORE INTO tg_resource_categories(name, color, sort_order, note, is_system) VALUES (?, ?, ?, ?, ?)",
            (TG_RESOURCE_SYSTEM_CATEGORY_FROM_TASK, "#0F6CBD", -1, "由任务保存自动收录的群/频道", 1),
        )
        await db.execute(
            "UPDATE tg_resource_categories SET is_system = 1 WHERE name = ?",
            (TG_RESOURCE_SYSTEM_CATEGORY_FROM_TASK,),
        )
        await db.executemany(
            """
            INSERT OR IGNORE INTO risk_templates(key, name, hour, day, dm_interval_seconds, join_day, gmsg_hour, gmsg_day, cross_group_message_interval_seconds, passive_reply_unlimited, note, color)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            DEFAULT_RISK_TEMPLATES,
        )
        cursor = await db.execute("SELECT COUNT(*) FROM api_profiles")
        api_profile_count = int((await cursor.fetchone())[0] or 0)
        await cursor.close()
        if api_profile_count == 0:
            await db.executemany(
                """
                INSERT INTO api_profiles(name, api_id, api_hash, device_model, system_version, app_version, lang_code, system_lang_code, lang_pack, description, is_default)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                DEFAULT_API_PROFILES,
            )
        await db.commit()


async def _get_columns(db: aiosqlite.Connection, table: str) -> set[str]:
    cursor = await db.execute(f"PRAGMA table_info({table})")
    rows = await cursor.fetchall()
    await cursor.close()
    return {str(row[1]) for row in rows}


async def _append_event_log(
    db: aiosqlite.Connection,
    *,
    level: str,
    event_type: str,
    message: str,
    details: dict | None = None,
) -> None:
    await db.execute(
        "INSERT INTO event_logs(level, event_type, message, details) VALUES (?, ?, ?, ?)",
        (level, event_type, message, json.dumps(details or {}, ensure_ascii=True)),
    )


async def fetch_accounts() -> list[dict]:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            """
            SELECT a.id, a.group_id, a.api_profile_id, a.proxy_id, a.proxy_timeout_seconds, a.phone, a.display_name, a.group_name, a.status,
                   a.api_source, a.detected_api_id, a.detected_api_hash, a.api_detected_at, a.api_detect_error, a.api_detect_attempts, a.message_notifications_enabled,
                   a.session_path, a.created_at, a.updated_at,
                   COALESCE(ap.name, gap.name, '') AS api_profile_name,
                   p.name AS proxy_name,
                   gp.name AS group_proxy_name
            FROM accounts a
            LEFT JOIN api_profiles ap ON ap.id = a.api_profile_id
            LEFT JOIN account_groups g ON g.id = a.group_id
            LEFT JOIN api_profiles gap ON gap.id = g.api_profile_id
            LEFT JOIN proxy_servers p ON p.id = a.proxy_id
            LEFT JOIN proxy_servers gp ON gp.id = g.default_proxy_id
            ORDER BY a.id DESC
            """,
        )
        rows = await cursor.fetchall()
        await cursor.close()
    items = [dict(row) for row in rows]
    for item in items:
        item["status"] = _resolve_account_runtime_status(item)
        item["message_notifications_enabled"] = bool(item.get("message_notifications_enabled", 0))
    return items


def _resolve_account_runtime_status(account: dict) -> str:
    status = str(account.get("status") or "offline").strip() or "offline"
    if status != "online":
        return status
    account_id = int(account.get("id") or 0)
    client = TELEGRAM_CLIENTS.get(account_id)
    if client and client.is_connected():
        return "online"
    return "offline"


async def reset_account_runtime_statuses() -> None:
    placeholders = ",".join("?" for _ in TRANSIENT_ACCOUNT_STATUSES)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            f"UPDATE accounts SET status = 'offline', updated_at = CURRENT_TIMESTAMP WHERE status IN ({placeholders})",
            TRANSIENT_ACCOUNT_STATUSES,
        )
        await db.commit()


async def disconnect_all_accounts() -> None:
    for account_id in list(TELEGRAM_CLIENTS):
        try:
            await disconnect_account(account_id)
        except Exception:
            continue


async def fetch_account_groups() -> list[dict]:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            """
            SELECT g.id, g.name, g.description, g.api_profile_id, g.default_proxy_id, g.risk_policy, COUNT(a.id) AS account_count,
                   ap.name AS api_profile_name,
                   p.name AS proxy_name
            FROM account_groups g
            LEFT JOIN api_profiles ap ON ap.id = g.api_profile_id
            LEFT JOIN proxy_servers p ON p.id = g.default_proxy_id
            LEFT JOIN accounts a ON a.group_id = g.id
            GROUP BY g.id
            ORDER BY g.id ASC
            """
        )
        rows = await cursor.fetchall()
        await cursor.close()
    return [dict(row) for row in rows]


async def create_account_group(payload: dict) -> dict:
    name = str(payload.get("name") or "").strip()
    if not name:
        return {"ok": False, "message": "Group name is required"}
    license_block = await check_can_create_account_group()
    if license_block:
        return license_block
    description = str(payload.get("description") or "").strip()
    api_profile_id = payload.get("api_profile_id")
    default_proxy_id = payload.get("default_proxy_id")
    risk_policy = str(payload.get("risk_policy") or "").strip()
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            """
            INSERT INTO account_groups(name, description, api_profile_id, default_proxy_id, risk_policy)
            VALUES (?, ?, ?, ?, ?)
            """,
            (name, description, int(api_profile_id) if api_profile_id else None, int(default_proxy_id) if default_proxy_id else None, risk_policy),
        )
        await db.commit()
        group_id = cursor.lastrowid
        await cursor.close()
    return {"ok": True, "id": group_id}


async def update_account_group(group_id: int, payload: dict) -> dict:
    name = str(payload.get("name") or "").strip()
    if not name:
        return {"ok": False, "message": "Group name is required"}
    description = str(payload.get("description") or "").strip()
    api_profile_id = payload.get("api_profile_id")
    default_proxy_id = payload.get("default_proxy_id")
    risk_policy = str(payload.get("risk_policy") or "").strip()
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            """
            UPDATE account_groups
            SET name = ?, description = ?, api_profile_id = ?, default_proxy_id = ?, risk_policy = ?, updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (name, description, int(api_profile_id) if api_profile_id else None, int(default_proxy_id) if default_proxy_id else None, risk_policy, group_id),
        )
        updated = cursor.rowcount
        await cursor.close()
        await db.execute("UPDATE accounts SET group_name = ? WHERE group_id = ?", (name, group_id))
        await db.commit()
    return {"ok": updated > 0, "updated": updated}


async def delete_account_group(group_id: int) -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE accounts SET group_id = NULL, group_name = '' WHERE group_id = ?", (group_id,))
        cursor = await db.execute("DELETE FROM account_groups WHERE id = ?", (group_id,))
        deleted = cursor.rowcount
        await cursor.close()
        await db.commit()
    return {"ok": deleted > 0, "deleted": deleted}


def _json_tags(value: object) -> list[str]:
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return []
        try:
            loaded = json.loads(text)
            if isinstance(loaded, list):
                return [str(item).strip() for item in loaded if str(item).strip()]
        except json.JSONDecodeError:
            return [item.strip() for item in re.split(r"[|,，\n]+", text) if item.strip()]
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    return []


def _normalize_tg_resource_kind(value: object) -> str:
    text = str(value or "").strip().lower()
    mapping = {"群": "group", "群组": "group", "group": "group", "supergroup": "supergroup", "gigagroup": "gigagroup", "频道": "channel", "channel": "channel", "其它": "other", "其他": "other", "other": "other"}
    return mapping.get(text, "")


def _normalize_tg_resource_payload(payload: dict, *, source: str = "manual") -> dict:
    display_link = str(payload.get("display_link") or payload.get("link") or "").strip()
    link = _normalize_group_link(display_link)
    return {
        "link": link,
        "display_link": display_link or link,
        "title": str(payload.get("title") or payload.get("name") or payload.get("group_name") or "").strip(),
        "language": str(payload.get("language") or "").strip(),
        "kind": _normalize_tg_resource_kind(payload.get("kind") or payload.get("type")),
        "category_id": int(payload.get("category_id")) if payload.get("category_id") else None,
        "category_name": str(payload.get("category_name") or payload.get("category") or "").strip(),
        "tags": _json_tags(payload.get("tags")),
        "note": str(payload.get("note") or "").strip(),
        "source": str(payload.get("source") or source or "manual").strip() or "manual",
    }


def _decode_tg_resource_row(row: dict) -> dict:
    item = dict(row)
    try:
        item["tags"] = json.loads(str(item.get("tags") or "[]"))
        if not isinstance(item["tags"], list):
            item["tags"] = []
    except json.JSONDecodeError:
        item["tags"] = []
    item["is_private"] = bool(item.get("is_private"))
    item["can_send_messages"] = bool(item.get("can_send_messages"))
    return item


async def fetch_tg_resource_categories() -> list[dict]:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT id, name, color, sort_order, note, is_system, created_at, updated_at FROM tg_resource_categories ORDER BY is_system DESC, sort_order ASC, id ASC")
        rows = await cursor.fetchall()
        await cursor.close()
    return [dict(row) for row in rows]


async def create_tg_resource_category(payload: dict) -> dict:
    name = str(payload.get("name") or "").strip()
    if not name:
        return {"ok": False, "message": "分类名称为必填项"}
    if name == TG_RESOURCE_SYSTEM_CATEGORY_FROM_TASK:
        return {"ok": False, "message": "该名称为系统保留分类"}
    color = str(payload.get("color") or "#0F6CBD").strip() or "#0F6CBD"
    sort_order = int(payload.get("sort_order") or 0)
    note = str(payload.get("note") or "").strip()
    async with aiosqlite.connect(DB_PATH) as db:
        try:
            cursor = await db.execute("INSERT INTO tg_resource_categories(name, color, sort_order, note) VALUES (?, ?, ?, ?)", (name, color, sort_order, note))
            await db.commit()
            category_id = cursor.lastrowid
            await cursor.close()
        except aiosqlite.IntegrityError:
            return {"ok": False, "message": "分类名称已存在"}
    return {"ok": True, "id": category_id}


async def update_tg_resource_category(category_id: int, payload: dict) -> dict:
    name = str(payload.get("name") or "").strip()
    if not name:
        return {"ok": False, "message": "分类名称为必填项"}
    color = str(payload.get("color") or "#0F6CBD").strip() or "#0F6CBD"
    sort_order = int(payload.get("sort_order") or 0)
    note = str(payload.get("note") or "").strip()
    async with aiosqlite.connect(DB_PATH) as db:
        existing_cursor = await db.execute("SELECT is_system FROM tg_resource_categories WHERE id = ?", (category_id,))
        existing_row = await existing_cursor.fetchone()
        await existing_cursor.close()
        if existing_row and int(existing_row[0] or 0) == 1:
            return {"ok": False, "message": "系统分类不可编辑"}
        try:
            cursor = await db.execute("UPDATE tg_resource_categories SET name = ?, color = ?, sort_order = ?, note = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?", (name, color, sort_order, note, category_id))
            updated = cursor.rowcount
            await cursor.close()
            await db.commit()
        except aiosqlite.IntegrityError:
            return {"ok": False, "message": "分类名称已存在"}
    return {"ok": updated > 0, "updated": updated}


async def delete_tg_resource_category(category_id: int) -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        existing_cursor = await db.execute("SELECT is_system FROM tg_resource_categories WHERE id = ?", (category_id,))
        existing_row = await existing_cursor.fetchone()
        await existing_cursor.close()
        if existing_row and int(existing_row[0] or 0) == 1:
            return {"ok": False, "message": "系统分类不可删除"}
        await db.execute("UPDATE tg_resources SET category_id = NULL WHERE category_id = ?", (category_id,))
        cursor = await db.execute("DELETE FROM tg_resource_categories WHERE id = ?", (category_id,))
        deleted = cursor.rowcount
        await cursor.close()
        await db.commit()
    return {"ok": deleted > 0, "deleted": deleted}


async def _get_tg_resource_system_category_id(db: aiosqlite.Connection) -> int | None:
    cursor = await db.execute(
        "SELECT id FROM tg_resource_categories WHERE name = ? AND is_system = 1",
        (TG_RESOURCE_SYSTEM_CATEGORY_FROM_TASK,),
    )
    row = await cursor.fetchone()
    await cursor.close()
    return int(row[0]) if row else None


async def bulk_update_tg_resource_category(resource_ids: list[int], category_id: int | None) -> dict:
    normalized = sorted({int(resource_id) for resource_id in resource_ids if int(resource_id) > 0})
    if not normalized:
        return {"ok": False, "updated": 0, "message": "未选择资源"}
    target_category: int | None = None
    if category_id is not None:
        try:
            target_category = int(category_id)
        except (TypeError, ValueError):
            target_category = None
    placeholders = ",".join("?" for _ in normalized)
    async with aiosqlite.connect(DB_PATH) as db:
        if target_category:
            check_cursor = await db.execute("SELECT id FROM tg_resource_categories WHERE id = ?", (target_category,))
            check_row = await check_cursor.fetchone()
            await check_cursor.close()
            if not check_row:
                return {"ok": False, "updated": 0, "message": "目标分类不存在"}
        cursor = await db.execute(
            f"UPDATE tg_resources SET category_id = ?, updated_at = CURRENT_TIMESTAMP WHERE id IN ({placeholders})",
            (target_category, *normalized),
        )
        updated = cursor.rowcount
        await cursor.close()
        await db.commit()
    return {"ok": updated > 0, "updated": updated}


async def fetch_tg_resources(search: str = "", kind: str = "", category_id: int | None = None, availability: str = "", exclude_unavailable: bool = False) -> list[dict]:
    clauses: list[str] = []
    params: list[object] = []
    if search.strip():
        clauses.append("(r.link LIKE ? OR r.display_link LIKE ? OR r.title LIKE ? OR r.username LIKE ? OR r.language LIKE ? OR r.note LIKE ?)")
        term = f"%{search.strip()}%"
        params.extend([term, term, term, term, term, term])
    normalized_kind = _normalize_tg_resource_kind(kind)
    if normalized_kind:
        if normalized_kind == "group":
            clauses.append("r.kind IN ('group', 'supergroup', 'gigagroup', '')")
        else:
            clauses.append("r.kind = ?")
            params.append(normalized_kind)
    if category_id:
        clauses.append("r.category_id = ?")
        params.append(int(category_id))
    if availability.strip():
        clauses.append("r.availability = ?")
        params.append(availability.strip())
    if exclude_unavailable:
        # 已知不能群发的状态：禁言/只读/付费群/不存在/链接错误
        clauses.append("(r.availability IS NULL OR r.availability NOT IN ('muted', 'read_only', 'paid_only', 'not_found', 'invalid'))")
    where_sql = " WHERE " + " AND ".join(clauses) if clauses else ""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            f"""
            SELECT r.*, c.name AS category_name, c.color AS category_color
            FROM tg_resources r
            LEFT JOIN tg_resource_categories c ON c.id = r.category_id
            {where_sql}
            ORDER BY r.updated_at DESC, r.id DESC
            """,
            params,
        )
        rows = await cursor.fetchall()
        await cursor.close()
    return [_decode_tg_resource_row(dict(row)) for row in rows]


async def create_tg_resource(payload: dict) -> dict:
    item = _normalize_tg_resource_payload(payload, source="manual")
    if not item["link"]:
        return {"ok": False, "message": "链接为必填项"}
    license_block = await check_can_create_tg_resource()
    if license_block:
        return license_block
    async with aiosqlite.connect(DB_PATH) as db:
        try:
            cursor = await db.execute(
                """
                INSERT INTO tg_resources(kind, link, display_link, title, language, category_id, tags, note, source, is_private)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (item["kind"], item["link"], item["display_link"], item["title"], item["language"], item["category_id"], json.dumps(item["tags"], ensure_ascii=True), item["note"], item["source"], 1 if _extract_group_invite_hash(item["display_link"]) else 0),
            )
            await db.commit()
            resource_id = cursor.lastrowid
            await cursor.close()
        except aiosqlite.IntegrityError:
            return {"ok": False, "message": "该链接已存在"}
    return {"ok": True, "id": resource_id}


async def update_tg_resource(resource_id: int, payload: dict) -> dict:
    item = _normalize_tg_resource_payload(payload, source="manual")
    if not item["link"]:
        return {"ok": False, "message": "链接为必填项"}
    async with aiosqlite.connect(DB_PATH) as db:
        try:
            cursor = await db.execute(
                """
                UPDATE tg_resources
                SET kind = ?, link = ?, display_link = ?, title = ?, language = ?, category_id = ?, tags = ?, note = ?, is_private = ?, updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
                """,
                (item["kind"], item["link"], item["display_link"], item["title"], item["language"], item["category_id"], json.dumps(item["tags"], ensure_ascii=True), item["note"], 1 if _extract_group_invite_hash(item["display_link"]) else 0, resource_id),
            )
            updated = cursor.rowcount
            await cursor.close()
            await db.commit()
        except aiosqlite.IntegrityError:
            return {"ok": False, "message": "该链接已存在"}
    return {"ok": updated > 0, "updated": updated}


async def delete_tg_resource(resource_id: int) -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute("DELETE FROM tg_resources WHERE id = ?", (resource_id,))
        deleted = cursor.rowcount
        await cursor.close()
        await db.commit()
    return {"ok": deleted > 0, "deleted": deleted}


async def bulk_delete_tg_resources(resource_ids: list[int]) -> dict:
    normalized = sorted({int(resource_id) for resource_id in resource_ids if int(resource_id) > 0})
    if not normalized:
        return {"ok": False, "deleted": 0}
    placeholders = ",".join("?" for _ in normalized)
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(f"DELETE FROM tg_resources WHERE id IN ({placeholders})", normalized)
        deleted = cursor.rowcount
        await cursor.close()
        await db.commit()
    return {"ok": deleted > 0, "deleted": deleted}


async def save_group_profile(group_link: str, profile: dict) -> dict:
    """保存群画像到数据库"""
    normalized_link = _normalize_group_link(group_link)
    if not normalized_link:
        return {"ok": False, "message": "无效的群链接"}
    
    async with aiosqlite.connect(DB_PATH) as db:
        # 检查群是否存在
        cursor = await db.execute("SELECT id FROM tg_resources WHERE link = ?", (normalized_link,))
        row = await cursor.fetchone()
        await cursor.close()
        
        if not row:
            return {"ok": False, "message": "群不存在于资料库中"}
        
        # 更新群画像
        now = datetime.now(timezone.utc).isoformat()
        await db.execute(
            """UPDATE tg_resources 
               SET profile_style = ?, 
                   profile_tone = ?, 
                   profile_topics = ?, 
                   profile_ad_tolerance = ?, 
                   profile_activity_level = ?, 
                   profile_summary = ?,
                   profile_analyzed_at = ?,
                   updated_at = ?
               WHERE link = ?""",
            (
                str(profile.get("style", "")).strip(),
                str(profile.get("tone", "")).strip(),
                json.dumps(profile.get("topics", []), ensure_ascii=False),
                str(profile.get("ad_tolerance", "")).strip(),
                str(profile.get("activity_level", "")).strip(),
                str(profile.get("summary", "")).strip(),
                now,
                now,
                normalized_link,
            )
        )
        await db.commit()
    
    return {"ok": True}


async def fetch_group_profile(group_link: str) -> dict | None:
    """从数据库读取群画像"""
    normalized_link = _normalize_group_link(group_link)
    if not normalized_link:
        return None
    
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            """SELECT profile_style, profile_tone, profile_topics, 
                      profile_ad_tolerance, profile_activity_level, 
                      profile_summary, profile_analyzed_at
               FROM tg_resources 
               WHERE link = ?""",
            (normalized_link,)
        )
        row = await cursor.fetchone()
        await cursor.close()
        
        if not row:
            return None
        
        style, tone, topics_json, ad_tolerance, activity_level, summary, analyzed_at = row
        
        # 如果没有画像数据，返回 None
        if not style and not tone and not summary:
            return None
        
        try:
            topics = json.loads(topics_json) if topics_json else []
        except json.JSONDecodeError:
            topics = []
        
        return {
            "style": style or "",
            "tone": tone or "",
            "topics": topics if isinstance(topics, list) else [],
            "ad_tolerance": ad_tolerance or "",
            "activity_level": activity_level or "",
            "summary": summary or "",
            "analyzed_at": analyzed_at or ""
        }


async def clear_group_profiles(group_links: list[str]) -> dict:
    """清空指定群的画像"""
    normalized_links = [_normalize_group_link(link) for link in group_links]
    normalized_links = [link for link in normalized_links if link]
    
    if not normalized_links:
        return {"ok": False, "message": "没有有效的群链接", "cleared": 0}
    
    placeholders = ",".join("?" for _ in normalized_links)
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            f"""UPDATE tg_resources 
                SET profile_style = '', 
                    profile_tone = '', 
                    profile_topics = '[]', 
                    profile_ad_tolerance = '', 
                    profile_activity_level = '', 
                    profile_summary = '',
                    profile_analyzed_at = '',
                    updated_at = ?
                WHERE link IN ({placeholders})""",
            (datetime.now(timezone.utc).isoformat(), *normalized_links)
        )
        cleared = cursor.rowcount
        await cursor.close()
        await db.commit()
    
    return {"ok": True, "cleared": cleared}


def _parse_tg_resource_import_payload(payload: dict) -> list[dict]:
    format_name = str(payload.get("format") or "text").strip().lower()
    if format_name == "from_tasks":
        return []
    raw_items = payload.get("items")
    if isinstance(raw_items, list) and raw_items:
        return [item for item in raw_items if isinstance(item, dict)]
    text = str(payload.get("payload") or payload.get("text") or "").strip()
    if not text:
        return []
    if format_name == "json" or text.startswith("[") or text.startswith("{"):
        loaded = json.loads(text)
        if isinstance(loaded, dict):
            raw_categories = loaded.get("categories") if isinstance(loaded.get("categories"), list) else []
            category_names_by_id: dict[str, str] = {}
            for category in raw_categories:
                if not isinstance(category, dict):
                    continue
                name = str(category.get("name") or "").strip()
                if not name:
                    continue
                for key in (category.get("original_id"), category.get("id")):
                    if key not in (None, ""):
                        category_names_by_id[str(key)] = name
            raw_resources = loaded.get("resources") or loaded.get("items") or []
            resources = raw_resources if isinstance(raw_resources, list) else []
            normalized_resources: list[dict] = []
            for item in resources:
                if not isinstance(item, dict):
                    continue
                next_item = dict(item)
                if not str(next_item.get("category_name") or "").strip() and next_item.get("category_id") not in (None, ""):
                    category_name = category_names_by_id.get(str(next_item.get("category_id")))
                    if category_name:
                        next_item["category_name"] = category_name
                normalized_resources.append(next_item)
            return normalized_resources
        return loaded if isinstance(loaded, list) else []
    if format_name in {"csv", "tsv"} or ("," in text.splitlines()[0] if text.splitlines() else False):
        delimiter = "\t" if format_name == "tsv" else ","
        reader = csv.DictReader(io.StringIO(text), delimiter=delimiter)
        return [dict(row) for row in reader]
    return [{"link": line.strip()} for line in text.splitlines() if line.strip()]


async def _collect_tg_resources_from_tasks() -> list[dict]:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT task_groups, group_links FROM tasks ORDER BY id ASC")
        rows = await cursor.fetchall()
        await cursor.close()
    by_link: dict[str, dict] = {}
    for row in rows:
        try:
            groups = json.loads(row["task_groups"] or "[]")
        except (TypeError, json.JSONDecodeError):
            groups = []
        for group in groups if isinstance(groups, list) else []:
            if not isinstance(group, dict):
                continue
            link = _normalize_group_link(str(group.get("group_link") or ""))
            if link:
                by_link.setdefault(link, {"link": group.get("group_link") or link, "title": group.get("group_name") or "", "source": "auto_from_task"})
        try:
            links = json.loads(row["group_links"] or "[]")
        except (TypeError, json.JSONDecodeError):
            links = []
        for raw_link in links if isinstance(links, list) else []:
            link = _normalize_group_link(str(raw_link or ""))
            if link:
                by_link.setdefault(link, {"link": raw_link, "source": "auto_from_task"})
    return list(by_link.values())


async def bulk_import_tg_resources(payload: dict) -> dict:
    try:
        raw_items = await _collect_tg_resources_from_tasks() if str(payload.get("format") or "").strip().lower() == "from_tasks" else _parse_tg_resource_import_payload(payload)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "items": [], "summary": {"new": 0, "duplicate": 0, "invalid": 0}, "message": str(exc) or "导入内容解析失败"}
    default_category_id: int | None = None
    raw_default_category = payload.get("default_category_id")
    if raw_default_category not in (None, "", 0, "0"):
        try:
            default_category_id = int(raw_default_category)
        except (TypeError, ValueError):
            default_category_id = None
    items = [_normalize_tg_resource_payload(item, source=str(item.get("source") or payload.get("source") or "imported")) for item in raw_items if isinstance(item, dict)]
    async with aiosqlite.connect(DB_PATH) as category_db:
        category_cursor = await category_db.execute("SELECT id, name FROM tg_resource_categories")
        category_rows = await category_cursor.fetchall()
        await category_cursor.close()
        category_ids_by_name = {str(row[1]).strip(): int(row[0]) for row in category_rows if str(row[1]).strip()}
        if payload.get("commit"):
            missing_category_names = []
            for item in items:
                category_name = str(item.get("category_name") or "").strip()
                if category_name and category_name not in category_ids_by_name and category_name not in missing_category_names:
                    missing_category_names.append(category_name)
            for index, category_name in enumerate(missing_category_names):
                try:
                    cursor = await category_db.execute(
                        "INSERT INTO tg_resource_categories(name, color, sort_order, note) VALUES (?, ?, ?, ?)",
                        (category_name, "#0F6CBD", 1000 + index, "迁移导入自动创建"),
                    )
                    category_ids_by_name[category_name] = int(cursor.lastrowid)
                    await cursor.close()
                except aiosqlite.IntegrityError:
                    cursor = await category_db.execute("SELECT id FROM tg_resource_categories WHERE name = ?", (category_name,))
                    row = await cursor.fetchone()
                    await cursor.close()
                    if row:
                        category_ids_by_name[category_name] = int(row[0])
            await category_db.commit()
    for item in items:
        category_name = str(item.get("category_name") or "").strip()
        if category_name and category_name in category_ids_by_name:
            item["category_id"] = category_ids_by_name[category_name]
        elif default_category_id and not item.get("category_id"):
            item["category_id"] = default_category_id
    links = [item["link"] for item in items if item["link"]]
    existing: set[str] = set()
    if links:
        placeholders = ",".join("?" for _ in links)
        async with aiosqlite.connect(DB_PATH) as db:
            cursor = await db.execute(f"SELECT link FROM tg_resources WHERE link IN ({placeholders})", links)
            rows = await cursor.fetchall()
            await cursor.close()
        existing = {str(row[0]) for row in rows}
    preview: list[dict] = []
    seen: set[str] = set()
    for item in items:
        if not item["link"]:
            preview.append({**item, "status": "invalid", "message": "链接为必填项"})
            continue
        status = "duplicate_in_file" if item["link"] in seen else ("duplicate_in_db" if item["link"] in existing else "new")
        seen.add(item["link"])
        preview.append({**item, "status": status})
    summary = {"new": sum(1 for item in preview if item["status"] == "new"), "duplicate": sum(1 for item in preview if item["status"] in {"duplicate_in_db", "duplicate_in_file"}), "invalid": sum(1 for item in preview if item["status"] == "invalid")}
    if not payload.get("commit"):
        return {"ok": True, "items": preview, "summary": summary}
    on_conflict = str(payload.get("on_conflict") or "skip").strip().lower()
    inserted = 0
    updated = 0
    skipped = 0
    license_block_message = ""
    quota = await fetch_license_quota()
    resource_limit = license_state.quota_value(quota, "max_tg_resources", 0)
    async with aiosqlite.connect(DB_PATH) as db:
        if resource_limit > 0:
            current_total = await _count_table_rows(db, "tg_resources")
        else:
            current_total = 0
        for item in preview:
            if item["status"] in {"invalid", "duplicate_in_file"}:
                skipped += 1
                continue
            params = (item["kind"], item["link"], item["display_link"], item["title"], item["language"], item["category_id"], json.dumps(item["tags"], ensure_ascii=True), item["note"], item["source"], 1 if _extract_group_invite_hash(item["display_link"]) else 0)
            if item["status"] == "new":
                if resource_limit > 0 and current_total >= resource_limit:
                    skipped += 1
                    license_block_message = (
                        f"当前套餐群/频道资源库容量上限 {resource_limit} 条，"
                        "升级后可继续导入。"
                    )
                    continue
                await db.execute("INSERT INTO tg_resources(kind, link, display_link, title, language, category_id, tags, note, source, is_private) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", params)
                inserted += 1
                current_total += 1
            elif on_conflict == "overwrite":
                await db.execute("UPDATE tg_resources SET kind = ?, display_link = ?, title = ?, language = ?, category_id = ?, tags = ?, note = ?, source = ?, is_private = ?, updated_at = CURRENT_TIMESTAMP WHERE link = ?", (item["kind"], item["display_link"], item["title"], item["language"], item["category_id"], json.dumps(item["tags"], ensure_ascii=True), item["note"], item["source"], 1 if _extract_group_invite_hash(item["display_link"]) else 0, item["link"]))
                updated += 1
            elif on_conflict == "fill_empty":
                await db.execute("UPDATE tg_resources SET title = COALESCE(NULLIF(title, ''), ?), language = COALESCE(NULLIF(language, ''), ?), kind = COALESCE(NULLIF(kind, ''), ?), note = COALESCE(NULLIF(note, ''), ?), updated_at = CURRENT_TIMESTAMP WHERE link = ?", (item["title"], item["language"], item["kind"], item["note"], item["link"]))
                updated += 1
            else:
                skipped += 1
        await db.commit()
    result: dict = {"ok": True, "inserted": inserted, "updated": updated, "skipped": skipped, "summary": summary, "items": preview}
    if license_block_message:
        result["license_blocked"] = True
        result["message"] = license_block_message
    return result


async def refresh_tg_resource(resource_id: int, account_ids: list[int]) -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT * FROM tg_resources WHERE id = ?", (resource_id,))
        row = await cursor.fetchone()
        await cursor.close()
    if not row:
        return {"ok": False, "message": "资源不存在"}
    resource = dict(row)
    raw_link = str(resource.get("display_link") or resource.get("link") or "")
    try:
        snapshot = await _fetch_public_telegram_group_snapshot(raw_link, set())
    except Exception as exc:
        snapshot = None
        error_message = str(exc).strip() or type(exc).__name__
    else:
        error_message = "未获取到公开预览信息，请确认链接可公开访问。"
    if not snapshot:
        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute("UPDATE tg_resources SET availability = 'not_found', last_checked_at = CURRENT_TIMESTAMP, last_checked_by_account_id = NULL, updated_at = CURRENT_TIMESTAMP WHERE id = ?", (resource_id,))
            await db.commit()
        return {"ok": False, "message": error_message}
    title = str(snapshot.get("group_name") or resource.get("title") or "").strip()
    member_count = int(snapshot.get("member_count") or 0)
    kind = _normalize_tg_resource_kind(snapshot.get("kind")) or str(resource.get("kind") or "").strip()
    availability = "read_only" if kind == "channel" else "accessible"
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            UPDATE tg_resources
            SET title = COALESCE(NULLIF(?, ''), title), kind = COALESCE(NULLIF(?, ''), kind), member_count = ?, availability = ?,
                can_send_messages = CASE WHEN ? = 'channel' THEN 0 ELSE can_send_messages END,
                last_checked_at = CURRENT_TIMESTAMP, last_checked_by_account_id = NULL, updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (title, kind, member_count, availability, kind, resource_id),
        )
        await db.commit()
    return {"ok": True, "source": "public_preview", "item": {"id": resource_id, "group_link": raw_link, "group_name": title, "title": title, "kind": kind, "member_count": member_count, "availability": availability}}


async def fetch_tg_resource_usage(resource_id: int) -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT link FROM tg_resources WHERE id = ?", (resource_id,))
        resource = await cursor.fetchone()
        await cursor.close()
        if not resource:
            return {"ok": False, "items": [], "total": 0, "message": "资源不存在"}
        link = str(resource["link"] or "")
        cursor = await db.execute("SELECT id, name, task_groups, group_links, status FROM tasks ORDER BY id DESC")
        tasks = await cursor.fetchall()
        await cursor.close()
    items: list[dict] = []
    for task in tasks:
        matched = False
        try:
            groups = json.loads(task["task_groups"] or "[]")
        except (TypeError, json.JSONDecodeError):
            groups = []
        for group in groups if isinstance(groups, list) else []:
            if isinstance(group, dict) and _normalize_group_link(str(group.get("group_link") or "")) == link:
                matched = True
        try:
            links = json.loads(task["group_links"] or "[]")
        except (TypeError, json.JSONDecodeError):
            links = []
        if isinstance(links, list) and any(_normalize_group_link(str(raw_link or "")) == link for raw_link in links):
            matched = True
        if matched:
            items.append({"task_id": task["id"], "task_name": task["name"], "status": task["status"]})
    return {"ok": True, "items": items, "total": len(items)}


async def create_account(payload: dict) -> dict:
    phone = str(payload.get("phone") or "").strip()
    if not phone:
        return {"ok": False, "message": "Phone is required"}
    license_block = await check_can_create_account()
    if license_block:
        return license_block
    group_id = payload.get("group_id")
    api_profile_id = payload.get("api_profile_id")
    api_source = ""
    proxy_id = payload.get("proxy_id")
    proxy_timeout_seconds = payload.get("proxy_timeout_seconds")
    display_name = str(payload.get("display_name") or "").strip()
    session_path = str(payload.get("session_path") or "").strip()
    async with aiosqlite.connect(DB_PATH) as db:
        group_name = ""
        if group_id:
            cursor = await db.execute("SELECT name FROM account_groups WHERE id = ?", (int(group_id),))
            row = await cursor.fetchone()
            await cursor.close()
            group_name = str(row[0]) if row else ""
        cursor = await db.execute(
            """
            INSERT INTO accounts(group_id, api_profile_id, proxy_id, proxy_timeout_seconds, phone, display_name, group_name, api_source, status, session_path)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'offline', ?)
            """,
            (
                int(group_id) if group_id else None,
                int(api_profile_id) if api_profile_id else None,
                int(proxy_id) if proxy_id else None,
                int(proxy_timeout_seconds) if proxy_timeout_seconds else None,
                phone,
                display_name,
                group_name,
                api_source,
                session_path,
            ),
        )
        await db.commit()
        account_id = cursor.lastrowid
        await cursor.close()
    return {"ok": True, "id": account_id}


async def update_account(account_id: int, payload: dict) -> dict:
    phone = str(payload.get("phone") or "").strip()
    if not phone:
        return {"ok": False, "message": "Phone is required"}
    display_name = str(payload.get("display_name") or "").strip()
    group_id = payload.get("group_id")
    api_profile_id = payload.get("api_profile_id")
    api_source = ""
    proxy_id = payload.get("proxy_id")
    proxy_timeout_seconds = payload.get("proxy_timeout_seconds")
    session_path = str(payload.get("session_path") or "").strip()
    async with aiosqlite.connect(DB_PATH) as db:
        group_name = ""
        normalized_group_id = int(group_id) if group_id else None
        if normalized_group_id:
            cursor = await db.execute("SELECT name FROM account_groups WHERE id = ?", (normalized_group_id,))
            row = await cursor.fetchone()
            await cursor.close()
            group_name = str(row[0]) if row else ""
        cursor = await db.execute(
            """
            UPDATE accounts
            SET group_id = ?, api_profile_id = ?, proxy_id = ?, proxy_timeout_seconds = ?, phone = ?, display_name = ?, group_name = ?, api_source = ?,
                detected_api_id = '', detected_api_hash = '', api_detected_at = '', api_detect_error = '', api_detect_attempts = 0,
                session_path = ?, updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (
                normalized_group_id,
                int(api_profile_id) if api_profile_id else None,
                int(proxy_id) if proxy_id else None,
                int(proxy_timeout_seconds) if proxy_timeout_seconds else None,
                phone,
                display_name,
                group_name,
                api_source,
                session_path,
                account_id,
            ),
        )
        updated = cursor.rowcount
        await cursor.close()
        await db.commit()
    return {"ok": updated > 0, "updated": updated}


async def delete_account(account_id: int) -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute("DELETE FROM accounts WHERE id = ?", (account_id,))
        deleted = cursor.rowcount
        await cursor.close()
        await db.commit()
    return {"ok": deleted > 0, "deleted": deleted}


async def bulk_delete_accounts(account_ids: list[int]) -> dict:
    normalized = [int(account_id) for account_id in account_ids if int(account_id) > 0]
    if not normalized:
        return {"ok": False, "deleted": 0}
    placeholders = ",".join("?" for _ in normalized)
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(f"DELETE FROM accounts WHERE id IN ({placeholders})", normalized)
        deleted = cursor.rowcount
        await cursor.close()
        await db.commit()
    return {"ok": deleted > 0, "deleted": deleted}


async def bulk_move_accounts_to_group(account_ids: list[int], group_id: int | None) -> dict:
    normalized = sorted({int(account_id) for account_id in account_ids if int(account_id) > 0})
    if not normalized:
        return {"ok": False, "updated": 0, "message": "请选择至少一个账号"}
    normalized_group_id = int(group_id) if group_id else None
    async with aiosqlite.connect(DB_PATH) as db:
        group_name = ""
        if normalized_group_id:
            cursor = await db.execute("SELECT name FROM account_groups WHERE id = ?", (normalized_group_id,))
            row = await cursor.fetchone()
            await cursor.close()
            if not row:
                return {"ok": False, "updated": 0, "message": "目标分组不存在"}
            group_name = str(row[0] or "")
        placeholders = ",".join("?" for _ in normalized)
        cursor = await db.execute(
            f"UPDATE accounts SET group_id = ?, group_name = ?, updated_at = CURRENT_TIMESTAMP WHERE id IN ({placeholders})",
            (normalized_group_id, group_name, *normalized),
        )
        updated = cursor.rowcount
        await cursor.close()
        await _append_event_log(
            db,
            level="info",
            event_type="accounts_group_bulk_moved",
            message=f"批量移动账号到分组：{group_name or '未分组'}",
            details={"account_ids": normalized, "group_id": normalized_group_id, "group_name": group_name, "updated": updated},
        )
        await db.commit()
    return {"ok": updated > 0, "updated": updated, "group_id": normalized_group_id, "group_name": group_name}


async def bulk_set_accounts_online(account_ids: list[int], online: bool) -> dict:
    normalized = sorted({int(account_id) for account_id in account_ids if int(account_id) > 0})
    if not normalized:
        return {"ok": False, "updated": 0, "failed": 0, "message": "请选择至少一个账号"}

    semaphore = asyncio.Semaphore(3)

    async def run_one(account_id: int) -> dict:
        async with semaphore:
            result = await set_account_online(account_id, online)
            return {"account_id": account_id, **result}

    results = await asyncio.gather(*(run_one(account_id) for account_id in normalized))
    success = [item for item in results if item.get("ok")]
    failed = [item for item in results if not item.get("ok")]
    action = "上线" if online else "下线"
    message = f"批量{action}完成：成功 {len(success)} / {len(results)}"
    if failed:
        message += f"，失败 {len(failed)}"
    async with aiosqlite.connect(DB_PATH) as db:
        await _append_event_log(
            db,
            level="info" if not failed else "warning",
            event_type="accounts_bulk_online" if online else "accounts_bulk_offline",
            message=message,
            details={"account_ids": normalized, "online": bool(online), "success": len(success), "failed": len(failed), "results": results},
        )
        await db.commit()
    return {"ok": len(failed) == 0, "updated": len(success), "failed": len(failed), "message": message, "results": results}


def _proxy_latency_from_text(text: str) -> int | None:
    match = re.search(r"(\d+)\s*ms", text or "", re.IGNORECASE)
    return int(match.group(1)) if match else None


def _proxy_candidate_sort_key(candidate: dict) -> tuple[int, int, int]:
    latency = candidate.get("latency_ms")
    latency_value = int(latency) if isinstance(latency, int) else 999_999
    return (int(candidate.get("usage_count") or 0), latency_value, int(candidate.get("id") or 0))


def _interleave_proxy_candidates(tested: list[dict], untested: list[dict]) -> list[dict]:
    tested = sorted(tested, key=_proxy_candidate_sort_key)
    untested = sorted(untested, key=_proxy_candidate_sort_key)
    result: list[dict] = []
    first, second = (tested, untested) if len(tested) >= len(untested) else (untested, tested)
    max_length = max(len(first), len(second))
    for index in range(max_length):
        if index < len(first):
            result.append(first[index])
        if index < len(second):
            result.append(second[index])
    return result


async def _subscription_node_status_map(db: aiosqlite.Connection) -> dict[tuple[int, str], dict]:
    cursor = await db.execute("SELECT id, nodes FROM proxy_subscriptions")
    rows = await cursor.fetchall()
    await cursor.close()
    mapping: dict[tuple[int, str], dict] = {}
    for row in rows:
        subscription_id = int(row[0] or 0)
        try:
            nodes = json.loads(str(row[1] or "[]"))
        except json.JSONDecodeError:
            nodes = []
        for node in nodes:
            if not isinstance(node, dict):
                continue
            mapping[(subscription_id, _node_key(node))] = node
    return mapping


async def _fetch_proxy_assignment_candidates(db: aiosqlite.Connection, source_type: str, account_ids: list[int]) -> tuple[list[dict], int]:
    account_placeholders = ",".join("?" for _ in account_ids)
    account_join_filter = f"AND a.id NOT IN ({account_placeholders})" if account_ids else ""
    source_filter = "COALESCE(NULLIF(p.source_type, ''), 'manual') != 'subscription'" if source_type == "manual" else "p.source_type = 'subscription'"
    cursor = await db.execute(
        f"""
        SELECT p.id, p.source_type, p.source_subscription_id, p.source_node_key, p.is_valid, p.last_test_result, p.last_tested_at,
               COUNT(DISTINCT a.id) AS usage_count
        FROM proxy_servers p
        LEFT JOIN accounts a ON a.proxy_id = p.id {account_join_filter}
        WHERE p.enabled = 1 AND {source_filter}
        GROUP BY p.id
        ORDER BY p.id ASC
        """,
        account_ids,
    )
    rows = [dict(row) for row in await cursor.fetchall()]
    await cursor.close()

    subscription_nodes = await _subscription_node_status_map(db) if source_type == "subscription" else {}
    candidates: list[dict] = []
    skipped_failed = 0
    for row in rows:
        tested = False
        usable = True
        latency_ms = None
        if source_type == "subscription":
            node = subscription_nodes.get((int(row.get("source_subscription_id") or 0), str(row.get("source_node_key") or "")))
            status = str((node or {}).get("test_status") or "").strip().lower()
            tested = status in {"ok", "timeout", "error"}
            usable = status not in {"timeout", "error"}
            latency = (node or {}).get("latency_ms")
            latency_ms = int(latency) if isinstance(latency, int) else None
        else:
            result_text = str(row.get("last_test_result") or "").strip()
            tested = bool(result_text or str(row.get("last_tested_at") or "").strip())
            usable = not tested or bool(row.get("is_valid"))
            latency_ms = _proxy_latency_from_text(result_text)
        if not usable:
            skipped_failed += 1
            continue
        candidates.append({"id": int(row.get("id") or 0), "tested": tested, "latency_ms": latency_ms, "usage_count": int(row.get("usage_count") or 0)})
    return candidates, skipped_failed


async def bulk_assign_account_proxies(account_ids: list[int], source_type: str) -> dict:
    normalized = sorted({int(account_id) for account_id in account_ids if int(account_id) > 0})
    if not normalized:
        return {"ok": False, "updated": 0, "message": "请选择至少一个账号"}
    normalized_source = str(source_type or "").strip().lower()
    if normalized_source not in {"manual", "subscription"}:
        return {"ok": False, "updated": 0, "message": "代理来源必须是 manual 或 subscription"}

    placeholders = ",".join("?" for _ in normalized)
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(f"SELECT id FROM accounts WHERE id IN ({placeholders})", normalized)
        existing_ids = {int(row["id"] or 0) for row in await cursor.fetchall()}
        await cursor.close()
        target_ids = [account_id for account_id in normalized if account_id in existing_ids]
        if not target_ids:
            return {"ok": False, "updated": 0, "message": "所选账号不存在"}

        candidates, skipped_failed = await _fetch_proxy_assignment_candidates(db, normalized_source, target_ids)
        tested = [candidate for candidate in candidates if candidate.get("tested")]
        untested = [candidate for candidate in candidates if not candidate.get("tested")]
        ordered_candidates = _interleave_proxy_candidates(tested, untested)
        if not ordered_candidates:
            source_label = "手工代理" if normalized_source == "manual" else "机场订阅代理"
            return {"ok": False, "updated": 0, "message": f"没有可分配的{source_label}"}

        assignments = [(ordered_candidates[index % len(ordered_candidates)]["id"], account_id) for index, account_id in enumerate(target_ids)]
        await db.executemany("UPDATE accounts SET proxy_id = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?", assignments)
        await _append_event_log(
            db,
            level="info",
            event_type="accounts_proxy_bulk_assigned",
            message=f"已为 {len(assignments)} 个账号智能分配{'手工代理' if normalized_source == 'manual' else '机场订阅代理'}",
            details={
                "account_ids": target_ids,
                "source_type": normalized_source,
                "proxy_ids": [proxy_id for proxy_id, _ in assignments],
                "tested_proxy_count": len(tested),
                "untested_proxy_count": len(untested),
                "skipped_failed_proxy_count": skipped_failed,
            },
        )
        await db.commit()

    source_label = "手工代理" if normalized_source == "manual" else "机场订阅代理"
    return {
        "ok": True,
        "updated": len(assignments),
        "proxy_count": len(ordered_candidates),
        "tested_proxy_count": len(tested),
        "untested_proxy_count": len(untested),
        "skipped_failed_proxy_count": skipped_failed,
        "message": f"已为 {len(assignments)} 个账号智能分配{source_label}：已测速 {len(tested)} 条，未测速 {len(untested)} 条",
    }


async def start_account_login(payload: dict) -> dict:
    phone = str(payload.get("phone") or "").strip()
    if not phone:
        return {"ok": False, "message": "手机号为必填项"}
    api_profile_id = int(payload.get("api_profile_id") or 0) or None
    proxy_id = int(payload.get("proxy_id") or 0) or None
    profiles = await _fetch_api_profiles_for_login(api_profile_id)
    if not profiles:
        return {"ok": False, "message": "所选 API 不存在或不可用，请重新选择 API" if api_profile_id else "请先在设置里配置可用 API"}
    proxy = await _fetch_login_proxy(proxy_id) if proxy_id else None
    if proxy_id and not proxy:
        return {"ok": False, "message": "所选代理不存在或已禁用，请重新选择代理"}
    if proxy and str(proxy.get("source_type") or "").strip().lower() == "subscription":
        runtime_status = await ensure_proxy_runtime_started()
        if not runtime_status.get("running"):
            message = str(runtime_status.get("message") or runtime_status.get("last_error") or "机场代理核心未运行").strip() or "机场代理核心未运行"
            return {"ok": False, "message": message}
    try:
        from telethon import TelegramClient
    except ImportError as exc:
        return {"ok": False, "message": "缺少 telethon 依赖，请先安装 backend/requirements.txt", "error": str(exc)}

    session_dir = await _account_login_session_dir()
    errors: list[str] = []
    for profile in profiles:
        login_id = uuid.uuid4().hex
        api_id = int(str(profile.get("api_id") or "0").strip() or 0)
        api_hash = str(profile.get("api_hash") or "").strip()
        environment = _merge_api_environment(profile, api_id)
        session_base = _unique_account_login_session_base(session_dir, phone)
        client = TelegramClient(session=str(session_base), **_build_telethon_client_kwargs(api_id=api_id, api_hash=api_hash, environment=environment, proxy=proxy, connection_type=_telethon_connection_candidates(proxy)[0]))
        try:
            await asyncio.wait_for(client.connect(), timeout=20)
            sent = await asyncio.wait_for(client.send_code_request(phone), timeout=25)
        except Exception as exc:  # noqa: BLE001
            message = _classify_telegram_error(exc)
            errors.append(f"{profile.get('name') or profile.get('id')}(api_id={api_id}): {message}")
            try:
                await client.disconnect()
            except Exception:
                pass
            _cleanup_session_files(session_base)
            continue

        ACCOUNT_LOGIN_SESSIONS[login_id] = {
            "client": client,
            "phone": phone,
            "phone_code_hash": getattr(sent, "phone_code_hash", ""),
            "session_base": str(session_base),
            "session_path": str(session_base.with_suffix(".session")),
            "profile_id": profile.get("id"),
            "api_id": api_id,
            "api_profile_name": profile.get("name") or "",
            "proxy_id": proxy.get("id") if proxy else None,
            "proxy_name": proxy.get("name") if proxy else "",
            "created_at": time.time(),
            "authorized": False,
        }
        await _append_account_login_event("info", "account_login_code_sent", f"账号 {phone} 登录验证码已发送，API={profile.get('name') or api_id}({api_id})，代理={proxy.get('name') if proxy else '直连'}", {"login_id": login_id, "phone": phone, "api_profile_id": profile.get("id"), "api_id": api_id, "proxy_id": proxy.get("id") if proxy else None})
        api_label = f"{profile.get('name') or api_id}({api_id})"
        proxy_label = proxy.get("name") if proxy else "直连"
        return {"ok": True, "login_id": login_id, "phone": phone, "api_id": api_id, "api_profile_id": profile.get("id"), "api_profile_name": profile.get("name") or "", "proxy_id": proxy.get("id") if proxy else None, "proxy_name": proxy.get("name") if proxy else "", "message": f"验证码已发送，使用 API：{api_label}，代理：{proxy_label}"}
    return {"ok": False, "message": "所有 API 均发送验证码失败：" + "；".join(errors[-6:])}


async def confirm_account_login_code(login_id: str, code: str) -> dict:
    session = ACCOUNT_LOGIN_SESSIONS.get(login_id)
    if not session:
        return {"ok": False, "message": "登录会话已失效，请重新发送验证码"}
    normalized_code = str(code or "").strip()
    if not normalized_code:
        return {"ok": False, "message": "验证码为必填项"}
    client = session["client"]
    try:
        await asyncio.wait_for(client.sign_in(session["phone"], normalized_code, phone_code_hash=session.get("phone_code_hash") or None), timeout=25)
    except Exception as exc:  # noqa: BLE001
        if type(exc).__name__ == "SessionPasswordNeededError":
            return {"ok": True, "password_required": True, "message": "请输入二级密码"}
        return {"ok": False, "message": _classify_telegram_error(exc)}
    return await _finish_account_login_authorization(login_id)


async def confirm_account_login_password(login_id: str, password: str) -> dict:
    session = ACCOUNT_LOGIN_SESSIONS.get(login_id)
    if not session:
        return {"ok": False, "message": "登录会话已失效，请重新发送验证码"}
    normalized_password = str(password or "").strip()
    if not normalized_password:
        return {"ok": False, "message": "二级密码为必填项"}
    client = session["client"]
    try:
        await asyncio.wait_for(client.sign_in(password=normalized_password), timeout=25)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "message": _classify_telegram_error(exc)}
    return await _finish_account_login_authorization(login_id)


async def save_logged_in_account(login_id: str, payload: dict) -> dict:
    session = ACCOUNT_LOGIN_SESSIONS.get(login_id)
    if not session or not session.get("authorized"):
        return {"ok": False, "message": "请先完成验证码登录"}
    account_payload = dict(payload)
    account_payload["phone"] = session["phone"]
    account_payload["session_path"] = session["session_path"]
    account_payload.setdefault("display_name", "")
    result = await create_account(account_payload)
    if not result.get("ok"):
        return result
    client = session.get("client")
    try:
        if client:
            await client.disconnect()
    except Exception:
        pass
    ACCOUNT_LOGIN_SESSIONS.pop(login_id, None)
    await _append_account_login_event("info", "account_login_saved", f"账号 {session['phone']} 已通过登录新增", {"account_id": result.get("id"), "phone": session["phone"], "session_path": session["session_path"]})
    return {**result, "phone": session["phone"], "session_path": session["session_path"], "message": "账号已登录并保存"}


async def cancel_account_login(login_id: str) -> dict:
    session = ACCOUNT_LOGIN_SESSIONS.pop(login_id, None)
    if not session:
        return {"ok": True}
    client = session.get("client")
    try:
        if client:
            await client.disconnect()
    except Exception:
        pass
    if not session.get("authorized"):
        _cleanup_session_files(Path(str(session.get("session_base") or "")))
    return {"ok": True}


async def _fetch_api_profiles_for_login(profile_id: int | None = None) -> list[dict]:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        if profile_id:
            cursor = await db.execute(
                """
                SELECT id, name, api_id, api_hash, device_model, system_version, app_version, lang_code, system_lang_code, lang_pack, is_default
                FROM api_profiles
                WHERE id = ? AND TRIM(COALESCE(api_id, '')) != '' AND TRIM(COALESCE(api_hash, '')) != ''
                """,
                (profile_id,),
            )
        else:
            cursor = await db.execute(
                """
                SELECT id, name, api_id, api_hash, device_model, system_version, app_version, lang_code, system_lang_code, lang_pack, is_default
                FROM api_profiles
                WHERE TRIM(COALESCE(api_id, '')) != '' AND TRIM(COALESCE(api_hash, '')) != ''
                ORDER BY is_default DESC, id DESC
                """
            )
        rows = await cursor.fetchall()
        await cursor.close()
    return [dict(row) for row in rows]


async def _fetch_login_proxy(proxy_id: int) -> dict | None:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            """
            SELECT id, name, proxy_type, proxy_host, proxy_port, username, password, secret, enabled, source_type, source_subscription_id, source_node_key
            FROM proxy_servers
            WHERE id = ? AND enabled = 1
            """,
            (proxy_id,),
        )
        row = await cursor.fetchone()
        await cursor.close()
    return dict(row) if row else None


async def _account_login_session_dir() -> Path:
    settings = await fetch_settings()
    session_dir = Path(str(settings.get("session_dir") or DATA_DIR / "sessions")).expanduser()
    session_dir.mkdir(parents=True, exist_ok=True)
    return session_dir


def _safe_account_session_stem(phone: str) -> str:
    stem = re.sub(r"[^0-9A-Za-z_+-]+", "_", phone.strip())
    return stem.strip("._") or f"account_{int(time.time())}"


def _unique_account_login_session_base(session_dir: Path, phone: str) -> Path:
    base = session_dir / _safe_account_session_stem(phone)
    if not base.with_suffix(".session").exists():
        return base
    return session_dir / f"{base.name}_{int(time.time())}_{uuid.uuid4().hex[:6]}"


def _cleanup_session_files(session_base: Path) -> None:
    if not str(session_base):
        return
    for path in (session_base, session_base.with_suffix(".session"), session_base.with_suffix(".session-journal")):
        try:
            if path.exists() and path.is_file():
                path.unlink()
        except Exception:
            pass


async def _finish_account_login_authorization(login_id: str) -> dict:
    session = ACCOUNT_LOGIN_SESSIONS.get(login_id)
    if not session:
        return {"ok": False, "message": "登录会话已失效，请重新发送验证码"}
    client = session["client"]
    try:
        me = await asyncio.wait_for(client.get_me(), timeout=15)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "message": _classify_telegram_error(exc)}
    display_name = getattr(me, "first_name", None) or getattr(me, "username", None) or session["phone"]
    session["authorized"] = True
    session["display_name"] = str(display_name or "")
    await _append_account_login_event("info", "account_login_authorized", f"账号 {session['phone']} 验证码登录成功", {"login_id": login_id, "phone": session["phone"], "display_name": session["display_name"]})
    return {"ok": True, "authorized": True, "password_required": False, "phone": session["phone"], "display_name": session["display_name"], "session_path": session["session_path"], "message": "登录成功，请配置分组、API 和代理后保存"}


async def _append_account_login_event(level: str, event_type: str, message: str, details: dict) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await _append_event_log(db, level=level, event_type=event_type, message=message, details=details)
        await db.commit()


async def set_account_online(account_id: int, online: bool) -> dict:
    if online:
        return await connect_account(account_id)
    return await disconnect_account(account_id)


async def set_account_message_notifications_enabled(account_id: int, enabled: bool) -> dict:
    from app.task_runtime import get_task_runtime_manager

    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT phone, status FROM accounts WHERE id = ?", (account_id,))
        row = await cursor.fetchone()
        await cursor.close()
        if not row:
            return {"ok": False, "message": "账号不存在"}
        phone = str(row["phone"] or "").strip() or f"#{account_id}"
        status = str(row["status"] or "offline").strip() or "offline"
    if enabled and status != "online":
        return {"ok": False, "message": "请先让账号上线，再开启接收消息"}
    manager = get_task_runtime_manager()
    try:
        runtime_result = await (manager.enable_account_message_notifications(account_id) if enabled else manager.disable_account_message_notifications(account_id))
    except Exception as exc:  # noqa: BLE001
        async with aiosqlite.connect(DB_PATH) as db:
            await _append_event_log(
                db,
                level="error",
                event_type="account_message_notifications_change_failed",
                message=f"账号 {phone}（ID {account_id}）{'开启' if enabled else '关闭'}接收消息失败: {exc}",
                details={"account_id": account_id, "phone": phone, "enabled": bool(enabled), "error": str(exc), "error_type": type(exc).__name__},
            )
            await db.commit()
        return {"ok": False, "enabled": not bool(enabled), "message": str(exc) or ("开启接收消息失败" if enabled else "关闭接收消息失败")}
    if not runtime_result.get("ok"):
        return {"ok": False, "enabled": not bool(enabled), "message": str(runtime_result.get("message") or ("开启接收消息失败" if enabled else "关闭接收消息失败"))}
    normalized = 1 if enabled else 0
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE accounts SET message_notifications_enabled = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?", (normalized, account_id))
        await _append_event_log(
            db,
            level="info",
            event_type="account_message_notifications_changed",
            message=f"账号 {phone}（ID {account_id}）接收消息已{'开启' if enabled else '关闭'}",
            details={"account_id": account_id, "phone": phone, "enabled": bool(normalized), "runtime_message": runtime_result.get("message") or ""},
        )
        await db.commit()
    return {"ok": True, "enabled": bool(normalized), "message": str(runtime_result.get("message") or ("接收消息已开启" if enabled else "接收消息已关闭"))}


def _telegram_datetime_value(value: object) -> str:
    if isinstance(value, datetime):
        if value.tzinfo:
            value = value.astimezone(timezone.utc).replace(tzinfo=None)
        return value.isoformat(sep=" ", timespec="seconds")
    return str(value or "")


async def fetch_account_login_devices(account_id: int) -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT phone, display_name, status FROM accounts WHERE id = ?", (account_id,))
        row = await cursor.fetchone()
        await cursor.close()
        if not row:
            return {"ok": False, "items": [], "total": 0, "message": "账号不存在"}
        phone = str(row["phone"] or "").strip() or f"#{account_id}"
        status = str(row["status"] or "offline").strip() or "offline"
    client = TELEGRAM_CLIENTS.get(account_id)
    if status != "online" or not client or not client.is_connected():
        return {"ok": False, "items": [], "total": 0, "message": "请先设置账号上线"}
    try:
        from telethon.tl.functions.account import GetAuthorizationsRequest

        result = await asyncio.wait_for(client(GetAuthorizationsRequest()), timeout=15)
        devices = []
        for item in getattr(result, "authorizations", []) or []:
            devices.append({
                "current": bool(getattr(item, "current", False)),
                "device_model": str(getattr(item, "device_model", "") or ""),
                "platform": str(getattr(item, "platform", "") or ""),
                "system_version": str(getattr(item, "system_version", "") or ""),
                "app_name": str(getattr(item, "app_name", "") or ""),
                "app_version": str(getattr(item, "app_version", "") or ""),
                "api_id": int(getattr(item, "api_id", 0) or 0),
                "ip": str(getattr(item, "ip", "") or ""),
                "country": str(getattr(item, "country", "") or ""),
                "region": str(getattr(item, "region", "") or ""),
                "date_created": _telegram_datetime_value(getattr(item, "date_created", None)),
                "date_active": _telegram_datetime_value(getattr(item, "date_active", None)),
            })
        async with aiosqlite.connect(DB_PATH) as db:
            await _append_event_log(db, level="info", event_type="account_login_devices_loaded", message=f"账号 {phone}（ID {account_id}）登录设备已读取，共 {len(devices)} 个", details={"account_id": account_id, "phone": phone, "device_count": len(devices)})
            await db.commit()
        return {"ok": True, "items": devices, "total": len(devices), "message": "登录设备已加载"}
    except Exception as exc:  # noqa: BLE001
        message = _classify_telegram_error(exc)
        await _append_account_event(account_id, "error", "account_login_devices_failed", f"账号 {phone}（ID {account_id}）读取登录设备失败: {message}", {"account_id": account_id, "phone": phone, "error": str(exc), "telegram_error_type": type(exc).__name__})
        return {"ok": False, "items": [], "total": 0, "message": message}


async def fetch_account_profile(account_id: int) -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT phone, status FROM accounts WHERE id = ?", (account_id,))
        row = await cursor.fetchone()
        await cursor.close()
        if not row:
            return {"ok": False, "message": "账号不存在"}
        phone = str(row["phone"] or "").strip() or f"#{account_id}"
        status = str(row["status"] or "offline").strip() or "offline"
    client = TELEGRAM_CLIENTS.get(account_id)
    if status != "online" or not client or not client.is_connected():
        return {"ok": False, "message": "请先设置账号上线"}
    try:
        from telethon.tl.functions.users import GetFullUserRequest

        me = await asyncio.wait_for(client.get_me(), timeout=15)
        full = await asyncio.wait_for(client(GetFullUserRequest("me")), timeout=15)
        full_user = getattr(full, "full_user", None)
        full_name = " ".join(part for part in [str(getattr(me, "first_name", "") or "").strip(), str(getattr(me, "last_name", "") or "").strip()] if part).strip()
        profile = {
            "full_name": full_name,
            "username": str(getattr(me, "username", "") or ""),
            "bio": str(getattr(full_user, "about", "") or ""),
            "avatar_url": await _download_account_avatar_data_url(client, me),
        }
        return {"ok": True, "profile": profile, "message": "账号资料已加载"}
    except Exception as exc:  # noqa: BLE001
        message = _classify_telegram_error(exc)
        await _append_account_event(account_id, "error", "account_profile_load_failed", f"账号 {phone}（ID {account_id}）读取资料失败: {message}", {"account_id": account_id, "phone": phone, "error": str(exc), "telegram_error_type": type(exc).__name__})
        return {"ok": False, "message": message}


def _decode_data_url_payload(value: str) -> bytes:
    raw = str(value or "").strip()
    if not raw:
        return b""
    payload = raw.split(",", 1)[1] if raw.startswith("data:") and "," in raw else raw
    return base64.b64decode(payload)


async def _download_account_avatar_data_url(client: object, entity: object) -> str:
    try:
        avatar_bytes = await asyncio.wait_for(client.download_profile_photo(entity, file=bytes), timeout=20)
    except Exception:
        return ""
    if not avatar_bytes:
        return ""
    return f"data:image/jpeg;base64,{base64.b64encode(avatar_bytes).decode('ascii')}"


async def update_account_profile(account_id: int, payload: dict) -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT phone, status FROM accounts WHERE id = ?", (account_id,))
        row = await cursor.fetchone()
        await cursor.close()
        if not row:
            return {"ok": False, "message": "账号不存在"}
        phone = str(row["phone"] or "").strip() or f"#{account_id}"
        status = str(row["status"] or "offline").strip() or "offline"
    client = TELEGRAM_CLIENTS.get(account_id)
    if status != "online" or not client or not client.is_connected():
        return {"ok": False, "message": "请先设置账号上线"}

    full_name = str(payload.get("full_name") or "").strip()
    username = str(payload.get("username") or "").strip().lstrip("@")
    bio = str(payload.get("bio") or "").strip()
    avatar_base64 = str(payload.get("avatar_base64") or "").strip()
    if not full_name:
        return {"ok": False, "message": "姓名不能为空"}

    try:
        from telethon.tl.functions.account import UpdateProfileRequest, UpdateUsernameRequest
        from telethon.tl.functions.photos import UploadProfilePhotoRequest
        from telethon.tl.functions.users import GetFullUserRequest

        current_me = await asyncio.wait_for(client.get_me(), timeout=15)
        current_full = await asyncio.wait_for(client(GetFullUserRequest("me")), timeout=15)
        current_full_user = getattr(current_full, "full_user", None)
        current_full_name = " ".join(part for part in [str(getattr(current_me, "first_name", "") or "").strip(), str(getattr(current_me, "last_name", "") or "").strip()] if part).strip()
        current_username = str(getattr(current_me, "username", "") or "").strip()
        current_bio = str(getattr(current_full_user, "about", "") or "").strip()
        current_avatar_url = await _download_account_avatar_data_url(client, current_me)

        if current_full_name != full_name or current_bio != bio:
            await asyncio.wait_for(client(UpdateProfileRequest(first_name=full_name, last_name="", about=bio)), timeout=20)
        if current_username != username:
            await asyncio.wait_for(client(UpdateUsernameRequest(username=username)), timeout=20)
        if avatar_base64:
            avatar_bytes = _decode_data_url_payload(avatar_base64)
            uploaded_file = await asyncio.wait_for(client.upload_file(avatar_bytes, file_name="profile-avatar.jpg"), timeout=30)
            await asyncio.wait_for(client(UploadProfilePhotoRequest(file=uploaded_file)), timeout=30)

        changed = current_full_name != full_name or current_username != username or current_bio != bio or bool(avatar_base64)
        if not changed:
            return {"ok": True, "message": "资料没有变化", "profile": {"full_name": current_full_name, "username": current_username, "bio": current_bio, "avatar_url": current_avatar_url}}

        me = await asyncio.wait_for(client.get_me(), timeout=15)
        full = await asyncio.wait_for(client(GetFullUserRequest("me")), timeout=15)
        full_user = getattr(full, "full_user", None)
        display_name = str(getattr(me, "first_name", "") or "").strip() or str(getattr(me, "username", "") or "").strip() or phone
        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute("UPDATE accounts SET display_name = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?", (display_name, account_id))
            await _append_event_log(db, level="info", event_type="account_profile_updated", message=f"账号 {phone}（ID {account_id}）资料已更新", details={"account_id": account_id, "phone": phone, "full_name": full_name, "username": username, "bio_length": len(bio), "avatar_updated": bool(avatar_base64)})
            await db.commit()

        next_full_name = " ".join(part for part in [str(getattr(me, "first_name", "") or "").strip(), str(getattr(me, "last_name", "") or "").strip()] if part).strip()
        return {
            "ok": True,
            "message": "账号资料已更新",
            "profile": {
                "full_name": next_full_name,
                "username": str(getattr(me, "username", "") or ""),
                "bio": str(getattr(full_user, "about", "") or ""),
                "avatar_url": await _download_account_avatar_data_url(client, me),
            },
        }
    except Exception as exc:  # noqa: BLE001
        message = _classify_telegram_error(exc)
        await _append_account_event(account_id, "error", "account_profile_update_failed", f"账号 {phone}（ID {account_id}）更新资料失败: {message}", {"account_id": account_id, "phone": phone, "error": str(exc), "telegram_error_type": type(exc).__name__})
        return {"ok": False, "message": message}


async def connect_account(account_id: int) -> dict:
    lock = ACCOUNT_CONNECT_LOCKS.setdefault(account_id, asyncio.Lock())
    async with lock:
        return await _connect_account_locked(account_id)


async def _connect_account_locked(account_id: int) -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        config = await _fetch_account_runtime_config(db, account_id)
        if not config:
            return {"ok": False, "status": "missing_account", "message": "账号不存在"}
        phone = config["phone"] or f"#{account_id}"

    client = TELEGRAM_CLIENTS.get(account_id)
    if client and client.is_connected():
        await _update_account_status(account_id, "online")
        return {"ok": True, "status": "online", "message": "账号已在线"}

    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE accounts SET status = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?", ("connecting", account_id))
        await _append_event_log(db, level="info", event_type="account_connect_start", message=f"账号 {phone}（ID {account_id}）开始上线连接，{_runtime_config_summary(config)}", details=_runtime_config_details(config, account_id, phone))
        await db.commit()

    runtime_check = await _ensure_subscription_proxy_runtime(config, account_id, phone, operation="connect")
    if runtime_check:
        return runtime_check

    if _requires_tdlib_mtproto(config):
        message = "当前账号使用的是 ee/domain MTProto 代理，Telethon 不兼容；请改用 SOCKS5 或普通 MTProto 代理"
        await _mark_account_status(account_id, "connect_failed", "warning", "account_proxy_incompatible", f"账号 {phone}（ID {account_id}）上线失败: {message}，{_runtime_config_summary(config)}", {**_runtime_config_details(config, account_id, phone), "message": message, "connection_stack": "telethon"})
        return {"ok": False, "status": "connect_failed", "message": message}

    client = TELEGRAM_CLIENTS.get(account_id)
    try:
        if client and client.is_connected():
            await _update_account_status(account_id, "online")
            return {"ok": True, "status": "online", "message": "账号已在线"}
        client = await _create_telegram_client(config)
        await asyncio.wait_for(client.connect(), timeout=_account_proxy_timeout_seconds(config))
        if not await client.is_user_authorized():
            await client.disconnect()
            await _mark_account_status(account_id, "session_unauthorized", "warning", "account_unauthorized", f"账号 {phone}（ID {account_id}）Session 未授权，无法上线，{_runtime_config_summary(config)}", _runtime_config_details(config, account_id, phone))
            return {"ok": False, "status": "session_unauthorized", "message": "Session 未授权或已失效"}
        try:
            from telethon.tl.functions.account import UpdateStatusRequest

            await asyncio.wait_for(client(UpdateStatusRequest(offline=False)), timeout=10)
        except Exception as exc:  # noqa: BLE001
            await _append_account_event(account_id, "warning", "account_presence_online_failed", f"账号 {phone}（ID {account_id}）已连接，但 Telegram 在线状态上报失败，{_runtime_config_summary(config)}", {**_runtime_config_details(config, account_id, phone), "error": str(exc), "telegram_error_type": type(exc).__name__})
        TELEGRAM_CLIENTS[account_id] = client
        get_presence_runtime().register(account_id)
        await _mark_account_status(account_id, "online", "info", "account_login_success", f"账号 {phone}（ID {account_id}）已真实连接上线，{_runtime_config_summary(config)}", _runtime_config_details(config, account_id, phone))
        return {"ok": True, "status": "online", "message": "账号已真实连接上线"}
    except Exception as exc:  # noqa: BLE001
        if client:
            try:
                await client.disconnect()
            except Exception:
                pass
        TELEGRAM_CLIENTS.pop(account_id, None)
        message = _classify_telegram_error(exc)
        await _mark_account_status(account_id, "connect_failed", "error", "account_connect_failed", f"账号 {phone}（ID {account_id}）上线失败: {message}，{_runtime_config_summary(config)}", {**_runtime_config_details(config, account_id, phone), "error": str(exc), "telegram_error_type": type(exc).__name__})
        return {"ok": False, "status": "connect_failed", "message": message}


async def disconnect_account(account_id: int) -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT phone FROM accounts WHERE id = ?", (account_id,))
        row = await cursor.fetchone()
        await cursor.close()
        if not row:
            return {"ok": False, "status": "missing_account", "message": "账号不存在"}
        phone = str(row["phone"] or "").strip() or f"#{account_id}"
        await db.execute("UPDATE accounts SET status = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?", ("disconnecting", account_id))
        await _append_event_log(db, level="info", event_type="account_disconnect_start", message=f"账号 {phone}（ID {account_id}）开始下线断开", details={"account_id": account_id, "phone": phone})
        await db.commit()

    client = TELEGRAM_CLIENTS.pop(account_id, None)
    get_presence_runtime().unregister(account_id)
    if client:
        try:
            if client.is_connected():
                try:
                    from telethon.tl.functions.account import UpdateStatusRequest

                    await asyncio.wait_for(client(UpdateStatusRequest(offline=True)), timeout=10)
                except Exception:
                    pass
                await client.disconnect()
        except Exception as exc:  # noqa: BLE001
            await _mark_account_status(account_id, "offline", "warning", "account_disconnect_failed", f"账号 {phone}（ID {account_id}）断开时出现异常: {exc}", {"account_id": account_id, "phone": phone, "error": str(exc), "telegram_error_type": type(exc).__name__})
            return {"ok": False, "status": "offline", "message": str(exc)}
    await _mark_account_status(account_id, "offline", "info", "account_offline", f"账号 {phone}（ID {account_id}）已下线", {"account_id": account_id, "phone": phone})
    return {"ok": True, "status": "offline", "message": "账号已下线"}


async def _ensure_account_runtime_ready(account_id: int, *, task_id: int | None = None, action: str = "dm_active") -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        config = await _fetch_account_runtime_config(db, account_id)
        if not config:
            return {"ok": False, "status": "missing_account", "message": "账号不存在"}
        phone = config["phone"] or f"#{account_id}"
        risk = await _check_account_risk(db, account_id, action)
        if not risk["allow"]:
            details = {**_runtime_config_details(config, account_id, phone, task_id), "action": action}
            await _append_event_log(db, level="warning", event_type="task_account_risk_blocked", message=f"账号 {phone}（ID {account_id}）被风控阻止: {risk['reason']}", details={**details, **risk})
            await db.commit()
            return {"ok": False, "status": "risk_blocked", "message": risk["reason"], "phone": phone}
        await db.commit()

    result = await connect_account(account_id)
    if result.get("ok"):
        return {"ok": True, "status": "ready", "message": "账号运行时已就绪", "phone": phone}
    return {"ok": False, "status": result.get("status") or "connect_failed", "message": result.get("message") or "账号连接失败", "phone": phone}


async def _check_account_risk(db: aiosqlite.Connection, account_id: int, action: str, target_key: str = "") -> dict:
    template = await _resolve_account_risk_template(db, account_id)
    if not template:
        return {"allow": True, "reason": "", "cooldown_seconds": 0}
    if (
        int(template.get("hour") or 0) == 0
        and int(template.get("day") or 0) == 0
        and int(template.get("join_day") or 0) == 0
        and int(template.get("gmsg_hour") or 0) == 0
        and int(template.get("gmsg_day") or 0) == 0
        and int(template.get("cross_group_message_interval_seconds") or 0) == 0
        and not bool(template.get("passive_reply_unlimited"))
    ):
        return {"allow": False, "reason": "账号处于隔离/冷启动模板，禁止写操作", "cooldown_seconds": 0}
    if action in {"dm_active", "dm_passive"}:
        interval_risk = await _check_action_interval(db, account_id, "dm", int(template.get("dm_interval_seconds") or 0))
        if not interval_risk["allow"]:
            return interval_risk
        if action == "dm_passive" and bool(template.get("passive_reply_unlimited")):
            return {"allow": True, "reason": "", "cooldown_seconds": 0}
        return await _check_action_counter(db, account_id, "dm", int(template.get("hour") or 0), int(template.get("day") or 0))
    if action == "group_join":
        return await _check_action_counter(db, account_id, "join", 0, int(template.get("join_day") or 0))
    if action in {"group_msg_active", "group_msg_passive"}:
        cross_group_risk = await _check_cross_group_message_interval(db, account_id, target_key, int(template.get("cross_group_message_interval_seconds") or 0))
        if not cross_group_risk["allow"]:
            return cross_group_risk
        if action == "group_msg_passive" and bool(template.get("passive_reply_unlimited")):
            return {"allow": True, "reason": "", "cooldown_seconds": 0}
        return await _check_action_counter(db, account_id, "gmsg", int(template.get("gmsg_hour") or 0), int(template.get("gmsg_day") or 0))
    return {"allow": True, "reason": "", "cooldown_seconds": 0}


async def _resolve_account_risk_template(db: aiosqlite.Connection, account_id: int) -> dict | None:
    cursor = await db.execute(
        """
        SELECT COALESCE(g.risk_policy, '') AS risk_policy
        FROM accounts a
        LEFT JOIN account_groups g ON g.id = a.group_id
        WHERE a.id = ?
        """,
        (account_id,),
    )
    row = await cursor.fetchone()
    await cursor.close()
    if not row:
        return None
    policy_key = str(row["risk_policy"] or "")
    if not policy_key:
        return None
    cursor = await db.execute("SELECT key, hour, day, dm_interval_seconds, join_day, gmsg_hour, gmsg_day, cross_group_message_interval_seconds, passive_reply_unlimited FROM risk_templates WHERE key = ?", (policy_key,))
    template = await cursor.fetchone()
    await cursor.close()
    if template:
        item = dict(template)
        item["passive_reply_unlimited"] = bool(item.get("passive_reply_unlimited"))
        return item
    builtin = {
        "trusted": {"hour": 3, "day": 15, "dm_interval_seconds": 60, "join_day": 3, "gmsg_hour": 5, "gmsg_day": 20, "cross_group_message_interval_seconds": 0, "passive_reply_unlimited": False},
        "unlimited": {"hour": 0, "day": 0, "dm_interval_seconds": 0, "join_day": 0, "gmsg_hour": 0, "gmsg_day": 0, "cross_group_message_interval_seconds": 0, "passive_reply_unlimited": True},
    }
    return builtin.get(policy_key, builtin["trusted"])


async def _check_action_interval(db: aiosqlite.Connection, account_id: int, kind: str, min_interval_seconds: int) -> dict:
    if min_interval_seconds <= 0:
        return {"allow": True, "reason": "", "cooldown_seconds": 0}
    cursor = await db.execute(
        "SELECT CAST(strftime('%s', 'now') - strftime('%s', MAX(created_at)) AS INTEGER) AS elapsed FROM action_counters WHERE account_id = ? AND kind = ?",
        (account_id, kind),
    )
    row = await cursor.fetchone()
    await cursor.close()
    elapsed = row["elapsed"] if row and hasattr(row, "keys") else row[0] if row else None
    if elapsed is None:
        return {"allow": True, "reason": "", "cooldown_seconds": 0}
    remaining = max(0, min_interval_seconds - int(elapsed or 0))
    if remaining > 0:
        return {"allow": False, "reason": f"{kind} 发送间隔未满足，还需等待 {remaining} 秒", "cooldown_seconds": remaining}
    return {"allow": True, "reason": "", "cooldown_seconds": 0}


async def _check_cross_group_message_interval(db: aiosqlite.Connection, account_id: int, target_key: str, min_interval_seconds: int) -> dict:
    current_target = str(target_key or "").strip()
    if min_interval_seconds <= 0 or not current_target:
        return {"allow": True, "reason": "", "cooldown_seconds": 0}
    cursor = await db.execute(
        """
        SELECT target_key, CAST(strftime('%s', 'now') - strftime('%s', created_at) AS INTEGER) AS elapsed
        FROM action_counters
        WHERE account_id = ? AND kind = 'gmsg' AND target_key <> ''
        ORDER BY created_at DESC, id DESC
        LIMIT 1
        """,
        (account_id,),
    )
    row = await cursor.fetchone()
    await cursor.close()
    if not row:
        return {"allow": True, "reason": "", "cooldown_seconds": 0}
    last_target = str(row["target_key"] if hasattr(row, "keys") else row[0] or "").strip()
    if not last_target or last_target == current_target:
        return {"allow": True, "reason": "", "cooldown_seconds": 0}
    elapsed = row["elapsed"] if hasattr(row, "keys") else row[1]
    remaining = max(0, min_interval_seconds - int(elapsed or 0))
    if remaining > 0:
        return {"allow": False, "reason": f"跨群发言时间间隔未满足，还需等待 {remaining} 秒", "cooldown_seconds": remaining}
    return {"allow": True, "reason": "", "cooldown_seconds": 0}


async def _check_action_counter(db: aiosqlite.Connection, account_id: int, kind: str, hour_limit: int, day_limit: int) -> dict:
    now = datetime.now()
    hour_ago = (now - timedelta(hours=1)).strftime("%Y-%m-%d %H:%M:%S")
    day_ago = (now - timedelta(days=1)).strftime("%Y-%m-%d %H:%M:%S")
    if hour_limit > 0:
        cursor = await db.execute("SELECT COUNT(*) AS cnt FROM action_counters WHERE account_id = ? AND kind = ? AND created_at >= ?", (account_id, kind, hour_ago))
        row = await cursor.fetchone()
        await cursor.close()
        if row and int(row["cnt"] or 0) >= hour_limit:
            return {"allow": False, "reason": f"已达 {kind} 每小时上限 {hour_limit}", "cooldown_seconds": 3600}
    if day_limit > 0:
        cursor = await db.execute("SELECT COUNT(*) AS cnt FROM action_counters WHERE account_id = ? AND kind = ? AND created_at >= ?", (account_id, kind, day_ago))
        row = await cursor.fetchone()
        await cursor.close()
        if row and int(row["cnt"] or 0) >= day_limit:
            return {"allow": False, "reason": f"已达 {kind} 每日上限 {day_limit}", "cooldown_seconds": 86400}
    return {"allow": True, "reason": "", "cooldown_seconds": 0}


async def _mark_account_status(account_id: int, status: str, level: str, event_type: str, message: str, details: dict) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE accounts SET status = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?", (status, account_id))
        await _append_event_log(db, level=level, event_type=event_type, message=message, details={**details, "status": status})
        await db.commit()


async def _update_account_status(account_id: int, status: str) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE accounts SET status = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?", (status, account_id))
        await db.commit()


async def _append_account_event(account_id: int, level: str, event_type: str, message: str, details: dict) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await _append_event_log(db, level=level, event_type=event_type, message=message, details=details)
        await db.commit()


def _effective_api_source(config: dict) -> str:
    account = config.get("account") or {}
    group = config.get("group") or {}
    profile = config.get("profile") or {}
    if account.get("api_profile_id"):
        return "account"
    if group.get("api_profile_id"):
        return "group"
    if profile.get("is_default"):
        return "default"
    return "fallback"


def _effective_proxy_source(config: dict) -> str:
    account = config.get("account") or {}
    group = config.get("group") or {}
    if account.get("proxy_id"):
        return "account"
    if group.get("default_proxy_id"):
        return "group"
    return "none"


def _runtime_config_details(config: dict, account_id: int, phone: str, task_id: int | None = None) -> dict:
    profile = config.get("profile") or {}
    proxy = config.get("proxy") or {}
    return {
        "task_id": task_id,
        "account_id": account_id,
        "phone": phone,
        "api_profile_id": profile.get("id"),
        "api_profile_name": profile.get("name") or "",
        "api_id": profile.get("api_id") or "",
        "api_source": _effective_api_source(config),
        "proxy_id": proxy.get("id"),
        "proxy_name": proxy.get("name") or "",
        "proxy_source": _effective_proxy_source(config),
        "proxy_type": proxy.get("proxy_type") or "",
        "proxy_host": proxy.get("proxy_host") or "",
        "proxy_port": proxy.get("proxy_port") or 0,
        "proxy_timeout_seconds": _account_proxy_timeout_seconds(config),
        "risk_policy": (config.get("group") or {}).get("risk_policy") or "",
    }


def _runtime_config_summary(config: dict) -> str:
    profile = config.get("profile") or {}
    proxy = config.get("proxy") or {}
    api_label = profile.get("name") or profile.get("api_id") or "未配置API"
    if proxy:
        proxy_label = f"{proxy.get('name') or proxy.get('proxy_host') or '代理'}({proxy.get('proxy_type') or '-'}://{proxy.get('proxy_host') or '-'}:{proxy.get('proxy_port') or '-'})"
        if str(proxy.get("proxy_type") or "").lower() == "mtproto":
            note = _mtproto_secret_note(str(proxy.get("secret") or ""))
            if note:
                proxy_label = f"{proxy_label}，{note}"
    else:
        proxy_label = "直连/未配置代理"
    return f"API={api_label}，代理={proxy_label}"


def _account_proxy_timeout_seconds(config: dict) -> int:
    account = config.get("account") or {}
    value = account.get("proxy_timeout_seconds")
    try:
        timeout = int(value or 0)
    except (TypeError, ValueError):
        timeout = 0
    return max(5, timeout) if timeout > 0 else 30


def _requires_tdlib_mtproto(config: dict) -> bool:
    proxy = config.get("proxy") or {}
    return str(proxy.get("proxy_type") or "").lower() == "mtproto" and bool(_mtproto_secret_note(str(proxy.get("secret") or "")))


async def _check_tdlib_proxy_for_account(config: dict, account_id: int, phone: str, operation: str) -> dict:
    proxy = config.get("proxy") or {}
    host = str(proxy.get("proxy_host") or "").strip()
    port = int(proxy.get("proxy_port") or 0)
    secret = str(proxy.get("secret") or "").strip()
    await _append_account_event(
        account_id,
        "info",
        "account_tdlib_proxy_check_start",
        f"账号 {phone}（ID {account_id}）检测到 ee/domain MTProto 代理，开始使用 TDLib 检查代理连通性，{_runtime_config_summary(config)}",
        {**_runtime_config_details(config, account_id, phone), "operation": operation, "connection_stack": "tdlib"},
    )
    try:
        _, message = await _tdlib_test_mtproto_proxy(host, port, secret)
        await _append_account_event(
            account_id,
            "info",
            "account_tdlib_proxy_check_success",
            f"账号 {phone}（ID {account_id}）TDLib 代理检查通过: {message}",
            {**_runtime_config_details(config, account_id, phone), "operation": operation, "connection_stack": "tdlib", "message": message},
        )
        return {"ok": True, "message": message}
    except Exception as exc:  # noqa: BLE001
        message = str(exc).strip() or type(exc).__name__
        await _append_account_event(
            account_id,
            "error",
            "account_tdlib_proxy_check_failed",
            f"账号 {phone}（ID {account_id}）TDLib 代理检查失败: {message}",
            {**_runtime_config_details(config, account_id, phone), "operation": operation, "connection_stack": "tdlib", "error": message},
        )
        return {"ok": False, "message": message}


async def validate_account(account_id: int) -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        config = await _fetch_account_runtime_config(db, account_id)
        if not config:
            return {"ok": False, "message": "Account not found"}
        phone = config["phone"] or f"#{account_id}"
        await db.execute("UPDATE accounts SET status = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?", ("validating", account_id))
        await _append_event_log(db, level="info", event_type="account_validate_start", message=f"账号 {phone}（ID {account_id}）开始真实校验 Session，{_runtime_config_summary(config)}", details={**_runtime_config_details(config, account_id, phone), "status": "validating", "step": "start"})
        await db.commit()

    runtime_check = await _ensure_subscription_proxy_runtime(config, account_id, phone, operation="validate")
    if runtime_check:
        return runtime_check
    handshake_check = await _ensure_account_mtproto_handshake(config, account_id, phone, operation="validate")
    if handshake_check:
        return handshake_check
    profile = config.get("profile") or {}
    if not str(profile.get("api_id") or "").strip() or not str(profile.get("api_hash") or "").strip():
        status = "missing_api"
        message = "账号未配置 API ID / API Hash，且所属分组没有绑定有效 API 配置"
        await _mark_account_status(account_id, status, "warning", "account_validate_failed", f"账号 {phone}（ID {account_id}）验证失败: {message}，{_runtime_config_summary(config)}", {**_runtime_config_details(config, account_id, phone), "message": message})
        return {"ok": False, "status": status, "message": message}
    if _requires_tdlib_mtproto(config):
        status = "login_check_failed"
        message = "当前账号使用的是 ee/domain MTProto 代理，Telethon 不兼容；请改用 SOCKS5 或普通 MTProto 代理"
        await _mark_account_status(account_id, status, "warning", "account_proxy_incompatible", f"账号 {phone}（ID {account_id}）验证失败: {message}，{_runtime_config_summary(config)}", {**_runtime_config_details(config, account_id, phone), "message": message, "connection_stack": "telethon"})
        return {"ok": False, "status": status, "message": message}
    try:
        client = await _create_telegram_client(config)
        await _append_account_event(account_id, "info", "account_validate_connecting", f"账号 {phone}（ID {account_id}）正在连接 Telegram，{_runtime_config_summary(config)}", {**_runtime_config_details(config, account_id, phone), "status": "validating", "step": "connect"})
        await asyncio.wait_for(client.connect(), timeout=_account_proxy_timeout_seconds(config))
        try:
            await _append_account_event(account_id, "info", "account_validate_authorization", f"账号 {phone}（ID {account_id}）正在检查 Session 授权，{_runtime_config_summary(config)}", {**_runtime_config_details(config, account_id, phone), "status": "validating", "step": "authorization"})
            if not await client.is_user_authorized():
                status = "session_unauthorized"
                message = "Session 可打开，但当前未授权登录"
            else:
                await _append_account_event(account_id, "info", "account_validate_profile", f"账号 {phone}（ID {account_id}）正在读取账号资料，{_runtime_config_summary(config)}", {**_runtime_config_details(config, account_id, phone), "status": "validating", "step": "profile"})
                me = await client.get_me()
                if getattr(me, "deleted", False):
                    status = "frozen"
                    message = "账号已注销或不可用"
                else:
                    await _append_account_event(account_id, "info", "account_validate_health", f"账号 {phone}（ID {account_id}）正在执行账号健康探测，{_runtime_config_summary(config)}", {**_runtime_config_details(config, account_id, phone), "status": "validating", "step": "health_probe"})
                    display_name = getattr(me, "first_name", None) or getattr(me, "username", None) or phone
                    try:
                        await _probe_account_health(client)
                        status = "session_ok"
                        message = f"账号正常，Session 已授权，可正常调用 Telegram API: {display_name}"
                    except Exception as probe_exc:  # noqa: BLE001
                        probe_status, probe_message = _classify_probe_error(probe_exc)
                        await _append_account_event(account_id, "warning", "account_validate_health_probe_failed", f"账号 {phone}（ID {account_id}）健康探测失败: {probe_message}，{_runtime_config_summary(config)}", {**_runtime_config_details(config, account_id, phone), "status": probe_status, "step": "health_probe", "error": str(probe_exc), "telegram_error_type": type(probe_exc).__name__, "message": probe_message})
                        status = probe_status
                        message = f"Session 已授权并可登录，但{probe_message}: {display_name}"
        finally:
            await client.disconnect()
    except Exception as exc:  # noqa: BLE001
        status, message = _classify_validation_error(exc)

    level = "info" if status in {"session_ok"} else "warning"
    await _mark_account_status(account_id, status, level, "account_validate_finished", f"账号 {phone}（ID {account_id}）验证完成: {message}，{_runtime_config_summary(config)}", {**_runtime_config_details(config, account_id, phone), "message": message})
    return {"ok": status in {"session_ok"}, "status": status, "message": message}


async def _probe_account_health(client: object) -> None:
    from telethon.tl.functions.account import GetAuthorizationsRequest
    from telethon.tl.functions.account import UpdateStatusRequest
    from telethon.tl.functions.users import GetFullUserRequest
    from telethon.tl.types import InputUserSelf

    await client(GetFullUserRequest(InputUserSelf()))
    await client(GetAuthorizationsRequest())
    await client(UpdateStatusRequest(offline=False))
    saved_messages = await client.get_input_entity("me")
    probe_message = await client.send_message(saved_messages, f"TG Fusion validation probe {uuid.uuid4().hex}")
    await client.delete_messages(saved_messages, [probe_message.id], revoke=True)


async def _fetch_account_runtime_config(db: aiosqlite.Connection, account_id: int) -> dict | None:
    cursor = await db.execute("SELECT id, group_id, api_profile_id, api_source, detected_api_id, detected_api_hash, api_detected_at, api_detect_error, api_detect_attempts, proxy_id, proxy_timeout_seconds, phone, session_path FROM accounts WHERE id = ?", (account_id,))
    account_row = await cursor.fetchone()
    await cursor.close()
    if not account_row:
        return None
    account = dict(account_row)

    group = None
    if account.get("group_id"):
        cursor = await db.execute("SELECT api_profile_id, default_proxy_id, risk_policy FROM account_groups WHERE id = ?", (account["group_id"],))
        group_row = await cursor.fetchone()
        await cursor.close()
        group = dict(group_row) if group_row else None

    profile = await _resolve_account_api_profile(db, account, group or {})

    proxy_id = account.get("proxy_id") or (group or {}).get("default_proxy_id")
    proxy = None
    if proxy_id:
        cursor = await db.execute("SELECT id, name, proxy_type, proxy_host, proxy_port, username, password, secret, enabled, source_type, source_subscription_id FROM proxy_servers WHERE id = ?", (proxy_id,))
        proxy_row = await cursor.fetchone()
        await cursor.close()
        proxy = dict(proxy_row) if proxy_row and int(proxy_row["enabled"] or 0) else None

    return {"account": account, "group": group or {}, "phone": str(account.get("phone") or "").strip(), "session_path": str(account.get("session_path") or "").strip(), "profile": profile, "proxy": proxy}


async def _resolve_account_api_profile(db: aiosqlite.Connection, account: dict, group: dict) -> dict | None:
    profile_id = account.get("api_profile_id") or group.get("api_profile_id")
    if profile_id:
        profile = await _fetch_api_profile_by_id(db, int(profile_id))
        if profile:
            return profile
    return await _fetch_default_api_profile(db)


async def _fetch_api_profile_by_id(db: aiosqlite.Connection, profile_id: int) -> dict | None:
    cursor = await db.execute("SELECT id, name, api_id, api_hash, device_model, system_version, app_version, lang_code, system_lang_code, lang_pack, is_default FROM api_profiles WHERE id = ?", (profile_id,))
    profile_row = await cursor.fetchone()
    await cursor.close()
    return dict(profile_row) if profile_row else None


async def _fetch_default_api_profile(db: aiosqlite.Connection) -> dict | None:
    cursor = await db.execute("SELECT id, name, api_id, api_hash, device_model, system_version, app_version, lang_code, system_lang_code, lang_pack, is_default FROM api_profiles WHERE is_default = 1 ORDER BY id DESC LIMIT 1")
    profile_row = await cursor.fetchone()
    await cursor.close()
    if profile_row:
        return dict(profile_row)
    cursor = await db.execute("SELECT id, name, api_id, api_hash, device_model, system_version, app_version, lang_code, system_lang_code, lang_pack, is_default FROM api_profiles WHERE TRIM(COALESCE(api_id, '')) != '' AND TRIM(COALESCE(api_hash, '')) != '' ORDER BY id DESC LIMIT 1")
    profile_row = await cursor.fetchone()
    await cursor.close()
    return dict(profile_row) if profile_row else None


async def _resolve_detected_api_profile(db: aiosqlite.Connection, account: dict) -> dict | None:
    detected_api_id = str(account.get("detected_api_id") or "").strip()
    detected_api_hash = str(account.get("detected_api_hash") or "").strip()
    if not detected_api_id or not detected_api_hash:
        return None
    cursor = await db.execute(
        "SELECT id, name, api_id, api_hash, device_model, system_version, app_version, lang_code, system_lang_code, lang_pack, is_default FROM api_profiles WHERE api_id = ? ORDER BY is_default DESC, id DESC LIMIT 1",
        (detected_api_id,),
    )
    row = await cursor.fetchone()
    await cursor.close()
    if row:
        profile = dict(row)
        profile["api_hash"] = detected_api_hash
        return profile
    return {
        "id": None,
        "name": f"Session API {detected_api_id}",
        "api_id": detected_api_id,
        "api_hash": detected_api_hash,
        "device_model": "",
        "system_version": "",
        "app_version": "",
        "lang_code": "",
        "system_lang_code": "",
        "lang_pack": "",
        "is_default": 0,
    }


def _can_attempt_api_detection(account: dict) -> bool:
    try:
        attempts = int(account.get("api_detect_attempts") or 0)
    except (TypeError, ValueError):
        attempts = 0
    if attempts >= MAX_API_DETECT_ATTEMPTS:
        return False
    detected_at = _parse_account_detected_at(str(account.get("api_detected_at") or ""))
    if detected_at and datetime.now() - detected_at < API_DETECT_COOLDOWN:
        return False
    return True


def _parse_account_detected_at(value: str) -> datetime | None:
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(value, fmt)
        except ValueError:
            continue
    return None


async def _detect_session_api_profile(db: aiosqlite.Connection, account: dict, group: dict | None = None) -> dict | None:
    session_path = str(account.get("session_path") or "").strip()
    if not session_path or not Path(session_path).exists():
        await db.execute(
            "UPDATE accounts SET api_detect_error = ?, api_detected_at = CURRENT_TIMESTAMP WHERE id = ?",
            ("无法根据 Session 判断 API：Session 文件不存在", int(account["id"])),
        )
        await db.commit()
        return None
    await db.execute(
        "UPDATE accounts SET api_detect_attempts = COALESCE(api_detect_attempts, 0) + 1, api_detected_at = CURRENT_TIMESTAMP WHERE id = ?",
        (int(account["id"]),),
    )
    await db.commit()
    candidate_ids = [account.get("api_profile_id"), (group or {}).get("api_profile_id")]
    placeholders = ",".join("?" for item in candidate_ids if item)
    where = f"id IN ({placeholders}) OR is_default = 1" if placeholders else "is_default = 1"
    params = tuple(int(item) for item in candidate_ids if item)
    cursor = await db.execute(
        f"SELECT id, name, api_id, api_hash, device_model, system_version, app_version, lang_code, system_lang_code, lang_pack, is_default FROM api_profiles WHERE ({where}) AND TRIM(COALESCE(api_id, '')) != '' AND TRIM(COALESCE(api_hash, '')) != '' ORDER BY CASE WHEN is_default = 1 THEN 0 ELSE 1 END, id DESC",
        params,
    )
    rows = await cursor.fetchall()
    await cursor.close()
    for row in rows:
        profile = dict(row)
        detected = await _try_detect_session_api(account, profile)
        if not detected:
            continue
        await db.execute(
            "UPDATE accounts SET detected_api_id = ?, detected_api_hash = ?, api_detect_error = '', api_detected_at = CURRENT_TIMESTAMP WHERE id = ?",
            (detected["api_id"], detected["api_hash"], int(account["id"])),
        )
        await db.commit()
        profile["api_id"] = detected["api_id"]
        profile["api_hash"] = detected["api_hash"]
        return profile
    await db.execute(
        "UPDATE accounts SET api_detect_error = ?, api_detected_at = CURRENT_TIMESTAMP WHERE id = ?",
        ("无法根据 Session 判断 API，请为账号或分组手动选择可用 API", int(account["id"])),
    )
    await db.commit()
    return None


async def _try_detect_session_api(account: dict, profile: dict) -> dict[str, str] | None:
    session_path = str(account.get("session_path") or "").strip()
    api_id = str(profile.get("api_id") or "").strip()
    api_hash = str(profile.get("api_hash") or "").strip()
    if not session_path or not api_id or not api_hash:
        return None
    session_file = Path(session_path).expanduser()
    if session_file.suffix == ".session" and session_file.exists():
        await _ensure_telethon_session_compatible(session_file)
    try:
        from telethon import TelegramClient
        from telethon.tl.functions.account import GetAuthorizationsRequest
    except ImportError:
        return None
    api_id_int = int(api_id)
    environment = _merge_api_environment(profile, api_id_int)
    client = TelegramClient(
        session=str(session_file.with_suffix("")) if session_file.suffix == ".session" else session_path,
        **_build_telethon_client_kwargs(api_id=api_id_int, api_hash=api_hash, environment=environment, proxy=None, connection_type=_telethon_connection_candidates(None)[0]),
    )
    lang_pack = environment.get("lang_pack", "")
    if lang_pack and hasattr(client, "_init_request"):
        client._init_request.lang_pack = lang_pack
    try:
        await asyncio.wait_for(client.connect(), timeout=6)
        if not await client.is_user_authorized():
            return None
        result = await asyncio.wait_for(client(GetAuthorizationsRequest()), timeout=6)
        authorization = next((item for item in getattr(result, "authorizations", []) if getattr(item, "current", False)), None)
        if not authorization:
            return {"api_id": api_id, "api_hash": api_hash}
        return {"api_id": str(getattr(authorization, "api_id", None) or api_id), "api_hash": api_hash}
    except Exception:
        return None
    finally:
        try:
            await client.disconnect()
        except Exception:
            pass


def _uses_subscription_proxy(config: dict) -> bool:
    proxy = config.get("proxy") or {}
    return str(proxy.get("source_type") or "").strip().lower() == "subscription"


async def _ensure_subscription_proxy_runtime(config: dict, account_id: int, phone: str, *, operation: str) -> dict | None:
    if not _uses_subscription_proxy(config):
        return None
    runtime_status = await ensure_proxy_runtime_started()
    if runtime_status.get("running"):
        return None
    message = str(runtime_status.get("message") or runtime_status.get("last_error") or "机场代理核心未运行").strip() or "机场代理核心未运行"
    status = "connect_failed" if operation == "connect" else "login_check_failed"
    await _mark_account_status(
        account_id,
        status,
        "warning",
        "account_subscription_runtime_unavailable",
        f"账号 {phone}（ID {account_id}）{ '上线' if operation == 'connect' else '验证' }失败: {message}，{_runtime_config_summary(config)}",
        {**_runtime_config_details(config, account_id, phone), "message": message, "operation": operation, "runtime_status": runtime_status},
    )
    return {"ok": False, "status": status, "message": message}


async def _ensure_account_mtproto_handshake(config: dict, account_id: int, phone: str, *, operation: str) -> dict | None:
    profile = config.get("profile") or {}
    proxy = config.get("proxy") or None
    proxy_backend = _telethon_proxy_backend(proxy)
    api_id = str(profile.get("api_id") or "").strip()
    api_hash = str(profile.get("api_hash") or "").strip()
    if not api_id or not api_hash:
        return None
    timeout_seconds = min(max(_account_proxy_timeout_seconds(config), 10), 20)
    await _append_account_event(account_id, "info", "account_mtproto_handshake_start", f"账号 {phone}（ID {account_id}）开始 Telegram MTProto 握手预检，{_runtime_config_summary(config)}", {**_runtime_config_details(config, account_id, phone), "operation": operation, "timeout_seconds": timeout_seconds, "telethon_proxy_backend": proxy_backend})
    ok, latency_ms, message = await _test_telegram_mtproto_handshake(
        api_id=int(api_id),
        api_hash=api_hash,
        environment=_merge_api_environment(profile, int(api_id)),
        proxy=proxy,
        timeout_seconds=timeout_seconds,
    )
    if ok:
        await _append_account_event(account_id, "info", "account_mtproto_handshake_success", f"账号 {phone}（ID {account_id}）Telegram MTProto 握手预检成功，{_runtime_config_summary(config)}", {**_runtime_config_details(config, account_id, phone), "operation": operation, "latency_ms": latency_ms, "message": message, "telethon_proxy_backend": proxy_backend})
        return None
    status = "connect_failed" if operation == "connect" else "login_check_failed"
    await _mark_account_status(account_id, status, "warning", "account_mtproto_handshake_failed", f"账号 {phone}（ID {account_id}）Telegram MTProto 握手预检失败: {message}，{_runtime_config_summary(config)}", {**_runtime_config_details(config, account_id, phone), "operation": operation, "message": message, "latency_ms": latency_ms, "telethon_proxy_backend": proxy_backend})
    return {"ok": False, "status": status, "message": message}


async def _create_telegram_client(config: dict):
    try:
        from telethon import TelegramClient
    except ImportError as exc:
        raise RuntimeError("缺少 telethon 依赖，请先安装 backend/requirements.txt") from exc

    profile = config.get("profile") or {}
    session_path = str(config.get("session_path") or "").strip()
    if not session_path:
        raise RuntimeError("未填写 Session 路径")
    session_file = Path(session_path).expanduser()
    if not session_file.exists():
        raise RuntimeError("Session 文件不存在")
    if session_file.suffix != ".session":
        raise RuntimeError("当前文件不是 .session 格式")
    await _ensure_telethon_session_compatible(session_file)
    api_id = str(profile.get("api_id") or "").strip()
    api_hash = str(profile.get("api_hash") or "").strip()
    if not api_id or not api_hash:
        raise RuntimeError("账号未配置 API ID / API Hash，且没有可用默认 API 配置")
    api_id_int = int(api_id)
    environment = _merge_api_environment(profile, api_id_int)
    connection_type = _telethon_connection_candidates(config.get("proxy") or None)[0]
    client = TelegramClient(session=str(session_file.with_suffix("")), **_build_telethon_client_kwargs(api_id=api_id_int, api_hash=api_hash, environment=environment, proxy=config.get("proxy") or None, connection_type=connection_type))
    lang_pack = environment.get("lang_pack", "")
    if lang_pack and hasattr(client, "_init_request"):
        client._init_request.lang_pack = lang_pack
    return client


def _session_backup_path(session_file: Path) -> Path:
    timestamp = datetime.now().strftime("%Y%m%d%H%M%S")
    candidate = session_file.with_name(f"{session_file.name}.bak-{timestamp}")
    index = 1
    while candidate.exists():
        candidate = session_file.with_name(f"{session_file.name}.bak-{timestamp}-{index}")
        index += 1
    return candidate


async def _ensure_telethon_session_compatible(session_file: Path) -> bool:
    expected_columns = ["dc_id", "server_address", "port", "auth_key", "takeout_id"]
    try:
        async with aiosqlite.connect(session_file) as db:
            cursor = await db.execute("PRAGMA table_info(sessions)")
            rows = await cursor.fetchall()
            await cursor.close()
            columns = [str(row[1]) for row in rows]
            if columns == expected_columns:
                return False
            if columns != [*expected_columns, "tmp_auth_key"]:
                return False

            backup_path = _session_backup_path(session_file)
            shutil.copy2(session_file, backup_path)
            await db.execute("BEGIN IMMEDIATE")
            await db.execute("ALTER TABLE sessions RENAME TO sessions_legacy")
            await db.execute(
                """
                CREATE TABLE sessions (
                    dc_id integer primary key,
                    server_address text,
                    port integer,
                    auth_key blob,
                    takeout_id integer
                )
                """
            )
            await db.execute(
                """
                INSERT INTO sessions(dc_id, server_address, port, auth_key, takeout_id)
                SELECT dc_id, server_address, port, auth_key, takeout_id
                FROM sessions_legacy
                """
            )
            await db.execute("DROP TABLE sessions_legacy")
            await db.commit()
            return True
    except aiosqlite.Error as exc:
        raise RuntimeError(f"Session 文件无法读取或迁移: {exc}") from exc


def _merge_api_environment(profile: dict, api_id: int) -> dict[str, str]:
    environment = dict(OFFICIAL_API_ENVIRONMENTS.get(api_id, {}))
    for field in API_ENVIRONMENT_FIELDS:
        value = str((profile or {}).get(field) or "").strip()
        if value:
            environment[field] = value
    return environment


def _build_telethon_proxy_kwargs(proxy: dict) -> dict:
    proxy_type = str(proxy.get("proxy_type") or "").strip().lower()
    host = str(proxy.get("proxy_host") or "").strip()
    port = int(proxy.get("proxy_port") or 0)
    if not proxy_type or not host or port <= 0:
        return {}
    if proxy_type == "mtproto":
        try:
            from telethon.network.connection.tcpmtproxy import ConnectionTcpMTProxyRandomizedIntermediate
        except ImportError:
            return {}
        return {"connection": ConnectionTcpMTProxyRandomizedIntermediate, "proxy": (host, port, _mtproto_secret_for_telethon(str(proxy.get("secret") or "")))}
    if proxy_type == "socks5":
        try:
            import socks
        except ImportError as exc:
            raise RuntimeError("缺少 PySocks 依赖，无法使用 SOCKS5 代理") from exc
        username = str(proxy.get("username") or "").strip()
        password = str(proxy.get("password") or "").strip()
        # Let the SOCKS5 proxy resolve Telegram endpoints to avoid local DNS pollution/BGP issues.
        if username or password:
            return {"proxy": (socks.SOCKS5, host, port, True, username, password)}
        return {"proxy": (socks.SOCKS5, host, port, True)}
    return {}


def _telethon_connection_candidates(proxy: dict | None = None) -> list[type]:
    from telethon.network.connection.tcpabridged import ConnectionTcpAbridged
    from telethon.network.connection.tcpfull import ConnectionTcpFull
    from telethon.network.connection.tcpintermediate import ConnectionTcpIntermediate
    from telethon.network.connection.tcpobfuscated import ConnectionTcpObfuscated

    proxy_type = str((proxy or {}).get("proxy_type") or "").strip().lower()
    if proxy_type == "mtproto":
        from telethon.network.connection.tcpmtproxy import ConnectionTcpMTProxyAbridged
        from telethon.network.connection.tcpmtproxy import ConnectionTcpMTProxyIntermediate
        from telethon.network.connection.tcpmtproxy import ConnectionTcpMTProxyRandomizedIntermediate

        return [ConnectionTcpMTProxyRandomizedIntermediate, ConnectionTcpMTProxyIntermediate, ConnectionTcpMTProxyAbridged]
    return [ConnectionTcpAbridged, ConnectionTcpIntermediate, ConnectionTcpFull, ConnectionTcpObfuscated]


def _build_telethon_client_kwargs(*, api_id: int, api_hash: str, environment: dict[str, str], proxy: dict | None, connection_type: type) -> dict:
    kwargs = _build_telethon_proxy_kwargs(proxy or {})
    return {
        "api_id": api_id,
        "api_hash": api_hash,
        "connection": connection_type,
        "device_model": environment.get("device_model", platform.node() or "Desktop"),
        "system_version": environment.get("system_version", platform.system()),
        "app_version": environment.get("app_version", "1.0"),
        "lang_code": environment.get("lang_code") or environment.get("system_lang_code", "en"),
        "system_lang_code": environment.get("system_lang_code", "en"),
        **kwargs,
    }


def _telethon_proxy_backend(proxy: dict | None) -> str:
    proxy_type = str((proxy or {}).get("proxy_type") or "").strip().lower()
    if proxy_type != "socks5":
        return "built-in" if proxy_type else "direct"
    try:
        import telethon.network.connection.connection as connection_module
    except Exception:
        return "unknown"
    return "python-socks" if getattr(connection_module, "python_socks", None) else "PySocks"


async def _test_telegram_mtproto_handshake(*, api_id: int, api_hash: str, environment: dict[str, str], proxy: dict | None, timeout_seconds: int = 15) -> tuple[bool, int | None, str]:
    start = time.perf_counter()
    try:
        from telethon import TelegramClient
        from telethon.sessions import StringSession
    except ImportError as exc:
        raise RuntimeError("缺少 telethon 依赖，无法执行 Telegram 握手预检") from exc

    errors: list[str] = []
    proxy_backend = _telethon_proxy_backend(proxy)
    for connection_type in _telethon_connection_candidates(proxy):
        client = TelegramClient(StringSession(), **_build_telethon_client_kwargs(api_id=api_id, api_hash=api_hash, environment=environment, proxy=proxy, connection_type=connection_type))
        lang_pack = environment.get("lang_pack", "")
        if lang_pack and hasattr(client, "_init_request"):
            client._init_request.lang_pack = lang_pack
        try:
            await asyncio.wait_for(client.connect(), timeout=timeout_seconds)
            if not client.is_connected():
                errors.append(f"{connection_type.__name__}: not connected")
                continue
            latency_ms = int((time.perf_counter() - start) * 1000)
            return True, latency_ms, f"Telegram MTProto 握手成功（{connection_type.__name__}，proxy backend={proxy_backend}），{latency_ms}ms"
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{connection_type.__name__}: {_classify_telegram_error(exc)}")
        finally:
            try:
                await client.disconnect()
            except Exception:
                pass
    return False, None, "；".join(errors) if errors else "Telegram MTProto 握手失败"


def _classify_validation_error(exc: Exception) -> tuple[str, str]:
    error_text = str(exc)
    error_name = type(exc).__name__
    upper = error_text.upper()
    frozen_error_names = {
        "FrozenMethodInvalidError",
        "InputUserDeactivatedError",
        "PhoneNumberBannedError",
        "UserDeactivatedBanError",
        "UserDeactivatedError",
        "UserDeletedError",
        "UserRestrictedError",
    }
    if error_name in frozen_error_names or any(token in upper or token in error_name.upper() for token in ("FROZEN", "DEACTIVATED", "BANNED", "PHONE_NUMBER_BANNED", "USER_DELETED", "USER_RESTRICTED")):
        return "frozen", f"账号已冻结、注销或封禁: {error_text}"
    if ("PEERIDINVALID" in error_name.upper() or "INVALID PEER" in upper or "PEER_ID_INVALID" in upper) and "SENDMESSAGEREQUEST" in upper:
        return "frozen", "账号无法发送验证消息，疑似已被冻结、限制发送或不是可用的普通用户账号"
    auth_error_names = {
        "AuthKeyDuplicatedError",
        "AuthKeyError",
        "AuthKeyInvalidError",
        "AuthKeyNotFound",
        "AuthKeyPermEmptyError",
        "AuthKeyUnregisteredError",
        "SessionExpiredError",
        "SessionRevokedError",
        "UnauthorizedError",
    }
    if error_name in auth_error_names or any(token in upper or token in error_name.upper() for token in ("AUTH_KEY", "SESSION", "UNAUTHORIZED")):
        return "session_unauthorized", f"Session 失效或未授权: {error_text}"
    return "login_check_failed", _classify_telegram_error(exc)


def _classify_probe_error(exc: Exception) -> tuple[str, str]:
    error_text = str(exc).strip()
    error_name = type(exc).__name__
    upper = error_text.upper()
    if "PEERIDINVALID" in error_name.upper() or "PEER_ID_INVALID" in upper or "INVALID PEER" in upper:
        return "session_limited", "无法发送验证消息"
    if any(token in upper or token in error_name.upper() for token in ("CHAT_WRITE_FORBIDDEN", "USER_RESTRICTED", "BANNED", "FORBIDDEN", "SENDMESSAGE")):
        return "session_limited", "发送能力受限"
    if isinstance(exc, asyncio.TimeoutError):
        return "login_check_failed", "健康探测超时"
    return "login_check_failed", f"健康探测失败（{error_name or 'unknown'}）"


def _classify_telegram_error(exc: Exception) -> str:
    if isinstance(exc, asyncio.TimeoutError):
        return "Telegram 连接超时，请检查网络、代理、API 配置或 Session 状态"
    return f"Telegram 操作失败: {exc}"


async def import_session_files(payload: dict) -> dict:
    directory = Path(str(payload.get("directory") or "").strip())
    if not directory.exists() or not directory.is_dir():
        return {"ok": False, "imported": 0, "skipped": 0, "message": f"Session 目录不存在: {directory}"}
    group_id = payload.get("group_id")
    api_profile_id = payload.get("api_profile_id")
    proxy_id = payload.get("proxy_id")
    imported = 0
    skipped = 0
    for session_file in directory.rglob("*.session"):
        stem = session_file.stem.strip()
        if not stem:
            skipped += 1
            continue
        phone = stem if stem.startswith("+") else f"+{stem}"
        existing = await fetch_account_by_phone(phone)
        if existing:
            skipped += 1
            continue
        await create_account(
            {
                "phone": phone,
                "display_name": stem,
                "group_id": group_id,
                "api_profile_id": api_profile_id,
                "proxy_id": proxy_id,
                "session_path": str(session_file),
            }
        )
        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute(
                "UPDATE accounts SET session_path = ? WHERE phone = ?",
                (str(session_file), phone),
            )
            await db.commit()
        imported += 1
    async with aiosqlite.connect(DB_PATH) as db:
        await _append_event_log(
            db,
            level="info",
            event_type="session_import",
            message=f"Session 导入完成: 新增 {imported}, 跳过 {skipped}",
            details={"directory": str(directory), "imported": imported, "skipped": skipped},
        )
        await db.commit()
    return {"ok": True, "imported": imported, "skipped": skipped, "message": f"Scanned {directory}"}


async def fetch_account_by_phone(phone: str) -> dict | None:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT id, phone FROM accounts WHERE phone = ?", (phone,))
        row = await cursor.fetchone()
        await cursor.close()
    return dict(row) if row else None


async def fetch_proxies() -> list[dict]:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            """
            SELECT p.id, p.name, p.proxy_type, p.proxy_host, p.proxy_port, p.username, p.password, p.secret, p.enabled,
                   COUNT(DISTINCT a.id) AS account_usage_count,
                   COUNT(DISTINCT g.id) AS group_usage_count,
                   p.is_valid, p.last_test_result, p.last_tested_at, p.source_type, p.source_subscription_id,
                   p.source_node_key, p.updated_at
            FROM proxy_servers p
            LEFT JOIN accounts a ON a.proxy_id = p.id
            LEFT JOIN account_groups g ON g.default_proxy_id = p.id
            GROUP BY p.id
            ORDER BY p.id DESC
            """
        )
        rows = await cursor.fetchall()
        await cursor.close()
    return [dict(row) for row in rows]


async def create_proxy(payload: dict) -> dict:
    name = str(payload.get("name") or "").strip()
    proxy_type = str(payload.get("proxy_type") or "socks5").strip().lower()
    proxy_host = str(payload.get("proxy_host") or "").strip()
    proxy_port = int(payload.get("proxy_port") or 0)
    username = str(payload.get("username") or "").strip()
    password = str(payload.get("password") or "").strip()
    secret = str(payload.get("secret") or "").strip()
    source_type = str(payload.get("source_type") or "manual").strip().lower() or "manual"
    source_subscription_id = int(payload.get("source_subscription_id") or 0) or None
    source_node_key = str(payload.get("source_node_key") or "").strip()
    if proxy_type not in {"socks5", "mtproto"}:
        return {"ok": False, "message": "Proxy type must be socks5 or mtproto"}
    if not name or not proxy_host or proxy_port <= 0:
        return {"ok": False, "message": "Proxy name, host and port are required"}
    if proxy_type == "mtproto" and not secret:
        return {"ok": False, "message": "MTProto secret is required"}
    if source_type not in {"manual", "subscription"}:
        return {"ok": False, "message": "Unsupported proxy source type"}
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            """
            INSERT INTO proxy_servers(name, proxy_type, proxy_host, proxy_port, username, password, secret,
                                      source_type, source_subscription_id, source_node_key, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
            """,
            (
                name,
                proxy_type,
                proxy_host,
                proxy_port,
                username if proxy_type == "socks5" else "",
                password if proxy_type == "socks5" else "",
                secret if proxy_type == "mtproto" else "",
                source_type,
                source_subscription_id,
                source_node_key,
            ),
        )
        await db.commit()
        proxy_id = cursor.lastrowid
        await cursor.close()
    return {"ok": True, "id": proxy_id}


async def update_proxy(proxy_id: int, payload: dict) -> dict:
    name = str(payload.get("name") or "").strip()
    proxy_type = str(payload.get("proxy_type") or "socks5").strip().lower()
    proxy_host = str(payload.get("proxy_host") or "").strip()
    proxy_port = int(payload.get("proxy_port") or 0)
    username = str(payload.get("username") or "").strip()
    password = str(payload.get("password") or "").strip()
    secret = str(payload.get("secret") or "").strip()
    if proxy_type not in {"socks5", "mtproto"}:
        return {"ok": False, "message": "Proxy type must be socks5 or mtproto"}
    if not name or not proxy_host or proxy_port <= 0:
        return {"ok": False, "message": "Proxy name, host and port are required"}
    if proxy_type == "mtproto" and not secret:
        return {"ok": False, "message": "MTProto secret is required"}
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute("SELECT source_type FROM proxy_servers WHERE id = ?", (proxy_id,))
        row = await cursor.fetchone()
        await cursor.close()
        if row and str(row[0] or "manual") == "subscription":
            return {"ok": False, "message": "订阅同步代理不可手动编辑，请在机场订阅中刷新或调整"}
        cursor = await db.execute(
            """
            UPDATE proxy_servers
            SET name = ?, proxy_type = ?, proxy_host = ?, proxy_port = ?, username = ?, password = ?, secret = ?, updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (name, proxy_type, proxy_host, proxy_port, username if proxy_type == "socks5" else "", password if proxy_type == "socks5" else "", secret if proxy_type == "mtproto" else "", proxy_id),
        )
        updated = cursor.rowcount
        await cursor.close()
        await db.commit()
    return {"ok": updated > 0, "updated": updated}


async def delete_proxy(proxy_id: int) -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute("SELECT source_type FROM proxy_servers WHERE id = ?", (proxy_id,))
        row = await cursor.fetchone()
        await cursor.close()
        if row and str(row[0] or "manual") == "subscription":
            return {"ok": False, "message": "订阅同步代理不可直接删除，请停用或删除对应机场订阅"}
        cursor = await db.execute("DELETE FROM proxy_servers WHERE id = ?", (proxy_id,))
        deleted = cursor.rowcount
        await cursor.close()
        await db.commit()
    return {"ok": deleted > 0, "deleted": deleted}


async def set_proxy_enabled(proxy_id: int, enabled: bool) -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute("SELECT source_type, source_subscription_id FROM proxy_servers WHERE id = ?", (proxy_id,))
        row = await cursor.fetchone()
        await cursor.close()
        if row and str(row[0] or "manual") == "subscription":
            return {"ok": False, "enabled": not bool(enabled), "message": "订阅同步代理不可单独启停，请在机场订阅中统一操作"}
        cursor = await db.execute(
            "UPDATE proxy_servers SET enabled = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (1 if enabled else 0, proxy_id),
        )
        updated = cursor.rowcount
        await cursor.close()
        if updated:
            await _append_event_log(
                db,
                level="info",
                event_type="proxy_enabled_toggle",
                message=f"代理 {proxy_id} 已{'启用' if enabled else '停用'}",
                details={"proxy_id": proxy_id, "enabled": bool(enabled)},
            )
        await db.commit()
    return {"ok": updated > 0, "enabled": bool(enabled)}


async def fetch_proxy_subscriptions() -> list[dict]:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            """
            SELECT id, name, subscription_url, enabled, listen_start_port, port_count, nodes_per_group,
                   strategy, region_filter, node_count, node_summary, nodes, preview_nodes, last_refresh_at,
                   last_error, created_at, updated_at
            FROM proxy_subscriptions
            ORDER BY id DESC
            """
        )
        rows = await cursor.fetchall()
        await cursor.close()
    items: list[dict] = []
    for row in rows:
        item = dict(row)
        try:
            item["nodes"] = json.loads(item.get("nodes") or "[]")
        except json.JSONDecodeError:
            item["nodes"] = []
        try:
            item["preview_nodes"] = json.loads(item.get("preview_nodes") or "[]")
        except json.JSONDecodeError:
            item["preview_nodes"] = []
        items.append(item)
    return items


def _proxy_subscription_payload(payload: dict) -> tuple[str, str, int, int, int, int, str, str]:
    strategy = "fallback"
    return (
        str(payload.get("name") or "").strip(),
        str(payload.get("subscription_url") or "").strip(),
        1,
        11001,
        10,
        3,
        strategy,
        "",
    )


def _default_proxy_subscription_name(subscription_url: str) -> str:
    parsed = urlparse(subscription_url)
    host = str(parsed.netloc or parsed.hostname or "").strip()
    path = str(parsed.path or "").strip("/")
    if host and path:
        return f"{host}/{path.split('/')[-1]}"
    if host:
        return host
    return "机场订阅"


def _looks_like_yaml_subscription(text: str) -> bool:
    lowered = text.lower()
    return "proxies:" in lowered or "proxy-providers:" in lowered or "proxy-groups:" in lowered


def _looks_like_uri_subscription(text: str) -> bool:
    sample = [line.strip() for line in text.splitlines() if line.strip()][:5]
    if not sample:
        return False
    return all("://" in line for line in sample)


def _decode_subscription_text(raw: bytes) -> str:
    text = raw.decode("utf-8", errors="replace").strip()
    if _looks_like_yaml_subscription(text):
        return text
    compact = "".join(text.split())
    try:
        decoded = base64.b64decode(compact + "=" * (-len(compact) % 4), validate=False).decode("utf-8", errors="replace").strip()
    except Exception:
        return text
    return decoded or text


def _parse_clash_subscription_document(text: str) -> tuple[list[dict], str]:
    if not text.strip():
        raise ValueError("订阅内容为空")
    try:
        import yaml
    except ImportError as exc:
        raise RuntimeError("缺少 PyYAML 依赖，无法解析 Clash YAML 订阅") from exc
    try:
        document = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ValueError(f"订阅 YAML 解析失败: {exc}") from exc
    if not isinstance(document, dict):
        raise ValueError("订阅内容不是有效的 Clash YAML")
    proxies = document.get("proxies")
    if not isinstance(proxies, list):
        raise ValueError("当前仅支持包含 proxies 列表的 Clash/Mihomo YAML 订阅")
    nodes: list[dict] = []
    for item in proxies:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        proxy_type = str(item.get("type") or "").strip()
        server = str(item.get("server") or item.get("servername") or "").strip()
        port = item.get("port")
        if not name or not proxy_type:
            continue
        try:
            port_value = int(port) if port is not None else 0
        except (TypeError, ValueError):
            port_value = 0
        nodes.append({"name": name, "type": proxy_type, "server": server, "port": port_value, "latency_ms": None, "test_status": "idle", "assigned_port": None, "raw": item})
    if not nodes:
        raise ValueError("订阅中没有可识别的代理节点")
    return nodes, "clash"


def _parse_uri_subscription_document(text: str) -> tuple[list[dict], str]:
    nodes: list[dict] = []
    for line in text.splitlines():
        raw = line.strip()
        if not raw or "://" not in raw:
            continue
        parsed = urlparse(raw)
        scheme = str(parsed.scheme or "").strip().lower()
        if not scheme:
            continue
        if scheme == "vless":
            node = _parse_vless_uri_node(raw, parsed)
            if node:
                nodes.append(node)
                continue
        if scheme == "anytls":
            node = _parse_anytls_uri_node(raw, parsed)
            if node:
                nodes.append(node)
                continue
        name = unquote(parsed.fragment or "").strip()
        server = parsed.hostname or ""
        try:
            port_value = int(parsed.port) if parsed.port is not None else 0
        except (TypeError, ValueError):
            port_value = 0
        if not name:
            name = server or raw[:48]
        nodes.append({"name": name, "type": scheme, "server": server, "port": port_value, "latency_ms": None, "test_status": "idle", "assigned_port": None, "raw": {"name": name, "type": scheme, "server": server, "port": port_value}})
    if not nodes:
        raise ValueError("订阅中没有可识别的 URI 节点")
    return nodes, "uri-list"


def _parse_vless_uri_node(raw_uri: str, parsed) -> dict | None:
    server = parsed.hostname or ""
    try:
        port_value = int(parsed.port) if parsed.port is not None else 0
    except (TypeError, ValueError):
        port_value = 0
    uuid = unquote(parsed.username or "").strip()
    if not server or port_value <= 0 or not uuid:
        return None
    query = parse_qs(parsed.query, keep_blank_values=True)
    name = unquote(parsed.fragment or "").strip() or server
    network = str((query.get("type") or [""])[0] or "tcp").strip().lower() or "tcp"
    security = str((query.get("security") or [""])[0] or "none").strip().lower() or "none"
    raw: dict[str, object] = {
        "name": name,
        "type": "vless",
        "server": server,
        "port": port_value,
        "uuid": uuid,
        "network": network,
    }
    encryption = str((query.get("encryption") or [""])[0] or "none").strip()
    if encryption:
        raw["encryption"] = encryption
    flow = str((query.get("flow") or [""])[0] or "").strip()
    if flow:
        raw["flow"] = flow
    sni = str((query.get("sni") or query.get("serverName") or [""])[0] or "").strip()
    if sni:
        raw["sni"] = sni
    fp = str((query.get("fp") or query.get("fingerprint") or [""])[0] or "").strip()
    if fp:
        raw["client-fingerprint"] = fp
    alpn = str((query.get("alpn") or [""])[0] or "").strip()
    if alpn:
        raw["alpn"] = [item.strip() for item in alpn.split(",") if item.strip()]
    allow_insecure = str((query.get("allowInsecure") or [""])[0] or "").strip()
    if allow_insecure:
        raw["skip-cert-verify"] = allow_insecure in {"1", "true", "yes"}
    if security in {"tls", "reality"}:
        raw["tls"] = True
    if security == "reality":
        reality_opts: dict[str, str] = {}
        public_key = str((query.get("pbk") or query.get("publicKey") or [""])[0] or "").strip()
        short_id = str((query.get("sid") or query.get("shortId") or [""])[0] or "").strip()
        spider_x = str((query.get("spx") or query.get("spiderX") or [""])[0] or "").strip()
        if public_key:
            reality_opts["public-key"] = public_key
        if short_id:
            reality_opts["short-id"] = short_id
        if spider_x:
            reality_opts["spider-x"] = spider_x
        if reality_opts:
            raw["reality-opts"] = reality_opts
    host = str((query.get("host") or [""])[0] or "").strip()
    path = unquote(str((query.get("path") or [""])[0] or "").strip())
    service_name = unquote(str((query.get("serviceName") or [""])[0] or "").strip())
    if network == "ws":
        raw["ws-opts"] = {"path": path or "/", "headers": {"Host": host}} if host else {"path": path or "/"}
    elif network in {"grpc", "gun"}:
        raw["grpc-opts"] = {"grpc-service-name": service_name or "grpc"}
    elif network in {"http", "h2"}:
        hosts = [item.strip() for item in host.split(",") if item.strip()] if host else []
        http_opts: dict[str, object] = {"path": path or "/"}
        if hosts:
            http_opts["host"] = hosts
        raw["http-opts"] = http_opts
    elif network == "httpupgrade":
        raw["httpupgrade-opts"] = {"host": host, "path": path or "/"}
    return {"name": name, "type": "vless", "server": server, "port": port_value, "latency_ms": None, "test_status": "idle", "assigned_port": None, "raw": raw}


def _parse_anytls_uri_node(raw_uri: str, parsed) -> dict | None:
    server = parsed.hostname or ""
    try:
        port_value = int(parsed.port) if parsed.port is not None else 0
    except (TypeError, ValueError):
        port_value = 0
    password = _parsed_userinfo_value(parsed)
    if not server or port_value <= 0 or not password:
        return None
    query = parse_qs(parsed.query, keep_blank_values=True)
    name = unquote(parsed.fragment or "").strip() or server
    raw: dict[str, object] = {
        "name": name,
        "type": "anytls",
        "server": server,
        "port": port_value,
        "password": password,
        "tls": True,
        "skip-cert-verify": True,
    }
    sni = str((query.get("sni") or query.get("serverName") or [""])[0] or "").strip()
    if sni:
        raw["sni"] = sni
    fp = str((query.get("fp") or query.get("fingerprint") or [""])[0] or "").strip()
    if fp:
        raw["client-fingerprint"] = fp
    allow_insecure = str((query.get("allowInsecure") or [""])[0] or "").strip()
    if allow_insecure:
        raw["skip-cert-verify"] = allow_insecure in {"1", "true", "yes"}
    return {"name": name, "type": "anytls", "server": server, "port": port_value, "latency_ms": None, "test_status": "idle", "assigned_port": None, "raw": raw}


def _parsed_userinfo_value(parsed) -> str:
    username = unquote(parsed.username or "").strip()
    password = unquote(parsed.password or "").strip()
    if username and password:
        return f"{username}:{password}"
    return username or password


def _parse_subscription_document(text: str) -> tuple[list[dict], str]:
    if _looks_like_yaml_subscription(text):
        return _parse_clash_subscription_document(text)
    if _looks_like_uri_subscription(text):
        return _parse_uri_subscription_document(text)
    raise ValueError("当前仅支持 Clash/Mihomo YAML 或 Base64/纯文本 URI 节点订阅")


def _build_node_summary(nodes: list[dict]) -> str:
    counts: dict[str, int] = {}
    for node in nodes:
        key = str(node.get("type") or "unknown").strip().lower() or "unknown"
        counts[key] = counts.get(key, 0) + 1
    parts = [f"{key} {counts[key]}" for key in sorted(counts.keys())]
    return "，".join(parts)


def _supported_node_summary(nodes: list[dict]) -> str:
    supported = [node for node in nodes if supports_subscription_node(node)]
    if len(supported) == len(nodes):
        return ""
    return f"支持 {len(supported)} / {len(nodes)}"


def _test_tcp_endpoint(host: str, port: int) -> tuple[str, int | None]:
    if not host or port <= 0:
        return "invalid", None
    start = time.perf_counter()
    try:
        with socket.create_connection((host, port), timeout=4):
            latency_ms = int((time.perf_counter() - start) * 1000)
            return "ok", latency_ms
    except TimeoutError:
        return "timeout", None
    except OSError:
        return "error", None


def _speed_test_nodes(nodes: list[dict], limit: int | None = None) -> list[dict]:
    tested: list[dict] = []
    for index, node in enumerate(nodes):
        next_node = dict(node)
        if limit is None or index < limit:
            status, latency = _test_tcp_endpoint(str(node.get("server") or "").strip(), int(node.get("port") or 0))
            next_node["test_status"] = status
            next_node["latency_ms"] = latency
        else:
            next_node["test_status"] = "idle"
            next_node["latency_ms"] = None
        tested.append(next_node)
    return tested


def _node_key(node: dict) -> str:
    return "|".join([
        str(node.get("name") or "").strip(),
        str(node.get("type") or "").strip(),
        str(node.get("server") or "").strip(),
        str(node.get("port") or 0),
    ])


def _node_key_name(node_key: str) -> str:
    return str(node_key or "").split("|", 1)[0].strip()


def _subscription_proxy_name(subscription_name: str, node_name: str) -> str:
    left = subscription_name.strip() or "机场订阅"
    right = node_name.strip() or "节点"
    return f"{left} / {right}"


async def _sync_subscription_proxies(db: aiosqlite.Connection, subscription_id: int, *, enabled: bool | None = None) -> dict:
    db.row_factory = aiosqlite.Row
    cursor = await db.execute(
        "SELECT id, name, enabled, nodes FROM proxy_subscriptions WHERE id = ?",
        (subscription_id,),
    )
    row = await cursor.fetchone()
    await cursor.close()
    if not row:
        return {"created": 0, "updated": 0, "deleted": 0, "disabled": 0, "supported": 0}
    item = dict(row)
    try:
        nodes = json.loads(str(item.get("nodes") or "[]"))
    except json.JSONDecodeError:
        nodes = []

    subscription_enabled = bool(item.get("enabled")) if enabled is None else bool(enabled)
    supported_nodes = [node for node in nodes if isinstance(node, dict) and supports_subscription_node(node)]
    desired: dict[str, dict] = {}
    if subscription_enabled:
        for node in supported_nodes:
            assigned_port = int((node or {}).get("assigned_port") or 0)
            if assigned_port <= 0:
                continue
            node_key = _node_key(node)
            desired[node_key] = {
                "name": _subscription_proxy_name(str(item.get("name") or ""), str(node.get("name") or "")),
                "proxy_host": "127.0.0.1",
                "proxy_port": assigned_port,
                "node_key": node_key,
            }

    cursor = await db.execute(
        "SELECT id, source_node_key FROM proxy_servers WHERE source_type = 'subscription' AND source_subscription_id = ?",
        (subscription_id,),
    )
    existing_rows = await cursor.fetchall()
    await cursor.close()
    existing = {str(row["source_node_key"] or ""): int(row["id"] or 0) for row in existing_rows}
    existing_by_name: dict[str, str] = {}
    for node_key in existing:
        node_name = _node_key_name(node_key)
        if node_name and node_name not in existing_by_name:
            existing_by_name[node_name] = node_key

    created = 0
    updated = 0
    disabled = 0
    deleted = 0
    for node_key, payload in desired.items():
        existing_id = existing.pop(node_key, 0)
        if not existing_id:
            previous_key = existing_by_name.get(_node_key_name(node_key), "")
            if previous_key:
                existing_id = existing.pop(previous_key, 0)
        if existing_id:
            await db.execute(
                """
                UPDATE proxy_servers
                SET name = ?, proxy_type = 'socks5', proxy_host = ?, proxy_port = ?, username = '', password = '', secret = '',
                    enabled = 1, source_node_key = ?, updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
                """,
                (payload["name"], payload["proxy_host"], payload["proxy_port"], node_key, existing_id),
            )
            updated += 1
        else:
            await db.execute(
                """
                INSERT INTO proxy_servers(name, proxy_type, proxy_host, proxy_port, username, password, secret, enabled,
                                          source_type, source_subscription_id, source_node_key, updated_at)
                VALUES (?, 'socks5', ?, ?, '', '', '', 1, 'subscription', ?, ?, CURRENT_TIMESTAMP)
                """,
                (payload["name"], payload["proxy_host"], payload["proxy_port"], subscription_id, node_key),
            )
            created += 1

    for node_key, proxy_id in existing.items():
        if subscription_enabled:
            await db.execute("DELETE FROM proxy_servers WHERE id = ?", (proxy_id,))
            deleted += 1
        else:
            await db.execute(
                "UPDATE proxy_servers SET enabled = 0, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                (proxy_id,),
            )
            disabled += 1
    return {"created": created, "updated": updated, "deleted": deleted, "disabled": disabled, "supported": len(supported_nodes)}


async def _delete_subscription_proxies(db: aiosqlite.Connection, subscription_id: int) -> int:
    cursor = await db.execute(
        "DELETE FROM proxy_servers WHERE source_type = 'subscription' AND source_subscription_id = ?",
        (subscription_id,),
    )
    deleted = cursor.rowcount
    await cursor.close()
    return deleted


async def _fetch_socks5_port_range(db: aiosqlite.Connection) -> tuple[int, int]:
    cursor = await db.execute("SELECT key, value FROM settings WHERE key IN ('socks5_port_start', 'socks5_port_end')")
    rows = await cursor.fetchall()
    await cursor.close()
    values = {str(row[0]): str(row[1] or "") for row in rows}
    start = int(values.get("socks5_port_start", "11001") or 11001)
    end = int(values.get("socks5_port_end", "11999") or 11999)
    if end < start:
        start, end = end, start
    return max(1, start), max(1, end)


async def _collect_assigned_ports(db: aiosqlite.Connection, *, exclude_subscription_id: int | None = None) -> set[int]:
    cursor = await db.execute("SELECT id, nodes FROM proxy_subscriptions WHERE enabled = 1")
    rows = await cursor.fetchall()
    await cursor.close()
    used_ports: set[int] = set()
    for row in rows:
        subscription_id = int(row[0] or 0)
        if exclude_subscription_id is not None and subscription_id == exclude_subscription_id:
            continue
        try:
            nodes = json.loads(str(row[1] or "[]"))
        except json.JSONDecodeError:
            continue
        for node in nodes:
            try:
                assigned_port = int((node or {}).get("assigned_port") or 0)
            except (TypeError, ValueError, AttributeError):
                assigned_port = 0
            if assigned_port > 0:
                used_ports.add(assigned_port)
    return used_ports


def _assign_ports_to_nodes(nodes: list[dict], *, start_port: int, end_port: int, used_ports: set[int], preserved_ports: dict[str, int]) -> list[dict]:
    next_port = start_port
    assigned_nodes: list[dict] = []
    local_used_ports = set(used_ports)
    unavailable_ports: set[int] = set()

    def is_port_available(port: int) -> bool:
        if port in unavailable_ports:
            return False
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
                if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                    try:
                        sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
                    except OSError:
                        pass
                sock.bind(("0.0.0.0", port))
            return True
        except OSError:
            unavailable_ports.add(port)
            return False

    for node in nodes:
        next_node = dict(node)
        next_node["assigned_port"] = None
        preserved_port = preserved_ports.get(_node_key(node))
        if preserved_port and start_port <= preserved_port <= end_port and preserved_port not in local_used_ports and is_port_available(preserved_port):
            next_node["assigned_port"] = preserved_port
            local_used_ports.add(preserved_port)
            assigned_nodes.append(next_node)
            continue
        while next_port <= end_port and (next_port in local_used_ports or not is_port_available(next_port)):
            next_port += 1
        if next_port <= end_port:
            next_node["assigned_port"] = next_port
            local_used_ports.add(next_port)
            next_port += 1
        assigned_nodes.append(next_node)
    return assigned_nodes


async def reassign_enabled_subscription_ports() -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT id, name, nodes FROM proxy_subscriptions WHERE enabled = 1 ORDER BY id ASC")
        rows = await cursor.fetchall()
        await cursor.close()
        if not rows:
            return {"ok": True, "changed": 0, "assigned_count": 0, "message": "当前没有启用的订阅节点"}

        start_port, end_port = await _fetch_socks5_port_range(db)
        changed = 0
        assigned_count = 0
        for row in rows:
            subscription_id = int(row["id"] or 0)
            if subscription_id <= 0:
                continue
            try:
                nodes = json.loads(str(row["nodes"] or "[]"))
            except json.JSONDecodeError:
                nodes = []
            if not nodes:
                continue
            preserved_ports = {
                _node_key(node): int(node.get("assigned_port") or 0)
                for node in nodes
                if isinstance(node, dict) and int(node.get("assigned_port") or 0) > 0
            }
            used_ports = await _collect_assigned_ports(db, exclude_subscription_id=subscription_id)
            updated_nodes = _assign_ports_to_nodes(nodes, start_port=start_port, end_port=end_port, used_ports=used_ports, preserved_ports=preserved_ports)
            next_assigned_count = len([node for node in updated_nodes if int(node.get("assigned_port") or 0) > 0])
            if updated_nodes != nodes:
                changed += 1
            assigned_count += next_assigned_count
            preview_nodes = updated_nodes[: min(8, len(updated_nodes))]
            await db.execute(
                "UPDATE proxy_subscriptions SET nodes = ?, preview_nodes = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                (json.dumps(updated_nodes, ensure_ascii=True), json.dumps(preview_nodes, ensure_ascii=True), subscription_id),
            )
            await _sync_subscription_proxies(db, subscription_id, enabled=True)
        await db.commit()

    return {
        "ok": True,
        "changed": changed,
        "assigned_count": assigned_count,
        "message": f"已重新分配 {changed} 个订阅的端口",
    }


def _subscription_request(url: str) -> Request:
    request = Request(
        url,
        headers={
            "User-Agent": "TG-Fusion/0.1.0",
            "Accept": "text/yaml, text/plain, application/x-yaml, application/octet-stream, */*",
        },
    )
    return request


def _read_subscription_response(response) -> str:
    return _decode_subscription_text(response.read())


def _is_missing_file_url_error(exc: BaseException) -> bool:
    reason = getattr(exc, "reason", exc)
    return isinstance(reason, FileNotFoundError) or getattr(reason, "errno", None) == errno.ENOENT


def _subscription_download_error_message(exc: BaseException) -> str:
    if isinstance(exc, HTTPError):
        reason = str(exc.reason or "").strip()
        suffix = f" {reason}" if reason else ""
        return f"订阅下载失败：HTTP {exc.code}{suffix}"
    reason = getattr(exc, "reason", exc)
    message = str(reason or exc).strip() or type(exc).__name__
    return f"订阅下载失败：{message}"


def _download_subscription_content(url: str) -> str:
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("订阅地址必须是有效的 http:// 或 https:// 链接")
    request = _subscription_request(url)
    try:
        with _urlopen_with_trusted_certs(request, timeout=20) as response:
            return _read_subscription_response(response)
    except HTTPError as exc:
        raise RuntimeError(_subscription_download_error_message(exc)) from exc
    except URLError as exc:
        if not _is_missing_file_url_error(exc):
            raise RuntimeError(_subscription_download_error_message(exc)) from exc

    no_proxy_opener = _no_proxy_opener_with_trusted_certs()
    try:
        with no_proxy_opener.open(_subscription_request(url), timeout=20) as response:
            return _read_subscription_response(response)
    except Exception as exc:
        raise RuntimeError(f"系统代理配置异常，直连重试仍失败：{_subscription_download_error_message(exc)}") from exc


async def create_proxy_subscription(payload: dict) -> dict:
    values = _proxy_subscription_payload(payload)
    name = values[0] or _default_proxy_subscription_name(values[1])
    values = (name, *values[1:])
    if not values[1]:
        return {"ok": False, "message": "Subscription URL is required"}
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            """
            INSERT INTO proxy_subscriptions(name, subscription_url, enabled, listen_start_port, port_count,
                                            nodes_per_group, strategy, region_filter, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
            """,
            values,
        )
        await db.commit()
        subscription_id = cursor.lastrowid
        await cursor.close()
    result = await refresh_proxy_subscription(int(subscription_id))
    return {"ok": bool(result.get("ok")), "id": subscription_id, "message": result.get("message") or "Subscription saved"}


async def update_proxy_subscription(subscription_id: int, payload: dict) -> dict:
    values = _proxy_subscription_payload(payload)
    name = values[0] or _default_proxy_subscription_name(values[1])
    values = (name, *values[1:])
    if not values[1]:
        return {"ok": False, "message": "Subscription URL is required"}
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            """
            UPDATE proxy_subscriptions
            SET name = ?, subscription_url = ?, enabled = ?, listen_start_port = ?, port_count = ?,
                nodes_per_group = ?, strategy = ?, region_filter = ?, updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (*values, subscription_id),
        )
        updated = cursor.rowcount
        await cursor.close()
        await db.commit()
    return {"ok": updated > 0, "updated": updated}


async def delete_proxy_subscription(subscription_id: int) -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        deleted_proxies = await _delete_subscription_proxies(db, subscription_id)
        cursor = await db.execute("DELETE FROM proxy_subscriptions WHERE id = ?", (subscription_id,))
        deleted = cursor.rowcount
        await cursor.close()
        await db.commit()
    if deleted:
        await restart_proxy_runtime()
    return {"ok": deleted > 0, "deleted": deleted, "deleted_proxies": deleted_proxies}


async def refresh_proxy_subscription(subscription_id: int) -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            "SELECT id, name, subscription_url, region_filter, enabled, nodes FROM proxy_subscriptions WHERE id = ?",
            (subscription_id,),
        )
        row = await cursor.fetchone()
        await cursor.close()
        if not row:
            return {"ok": False, "message": "Subscription not found"}
        item = dict(row)

    try:
        content = await asyncio.to_thread(_download_subscription_content, str(item.get("subscription_url") or "").strip())
        nodes, source_type = _parse_subscription_document(content)
        region_filter = [part.strip() for part in str(item.get("region_filter") or "").replace("，", ",").split(",") if part.strip()]
        filtered_nodes = nodes
        if region_filter:
            filtered_nodes = [node for node in nodes if any(keyword.lower() in str(node.get("name") or "").lower() for keyword in region_filter)]
        try:
            existing_nodes = json.loads(str(item.get("nodes") or "[]"))
        except json.JSONDecodeError:
            existing_nodes = []
        preserved_ports = {
            _node_key(existing): int(existing.get("assigned_port") or 0)
            for existing in existing_nodes
            if int(existing.get("assigned_port") or 0) > 0
        }
        preview_nodes = filtered_nodes[: min(8, len(filtered_nodes))]
        summary = _build_node_summary(filtered_nodes)
        supported_summary = _supported_node_summary(filtered_nodes)
        if supported_summary:
            summary = f"{summary} · {supported_summary}" if summary else supported_summary
        refreshed_at = datetime.now().isoformat(timespec="seconds")
        async with aiosqlite.connect(DB_PATH) as db:
            stored_nodes = filtered_nodes
            if int(item.get("enabled") or 0):
                start_port, end_port = await _fetch_socks5_port_range(db)
                used_ports = await _collect_assigned_ports(db, exclude_subscription_id=subscription_id)
                stored_nodes = _assign_ports_to_nodes(filtered_nodes, start_port=start_port, end_port=end_port, used_ports=used_ports, preserved_ports=preserved_ports)
                preview_nodes = stored_nodes[: min(8, len(stored_nodes))]
            await db.execute(
                """
                UPDATE proxy_subscriptions
                SET node_count = ?, node_summary = ?, nodes = ?, preview_nodes = ?, last_refresh_at = ?, last_error = '', updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
                """,
                (len(filtered_nodes), summary, json.dumps(stored_nodes, ensure_ascii=True), json.dumps(preview_nodes, ensure_ascii=True), refreshed_at, subscription_id),
            )
            await _append_event_log(
                db,
                level="info",
                event_type="proxy_subscription_refresh",
                message=f"机场订阅 {item.get('name') or subscription_id} 刷新成功",
                details={"subscription_id": subscription_id, "source_type": source_type, "node_count": len(filtered_nodes), "node_summary": summary},
            )
            sync_result = await _sync_subscription_proxies(db, subscription_id, enabled=bool(item.get("enabled") or 0))
            await db.commit()
        if int(item.get("enabled") or 0):
            await restart_proxy_runtime()
        else:
            await ensure_proxy_runtime_started()
        return {
            "ok": True,
            "message": f"订阅刷新成功，共 {len(filtered_nodes)} 个节点，支持 {sync_result['supported']} 个",
            "node_count": len(filtered_nodes),
            "node_summary": summary,
            "preview_nodes": preview_nodes,
            "source_type": source_type,
        }
    except Exception as exc:
        message = str(exc).strip() or type(exc).__name__
        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute(
                """
                UPDATE proxy_subscriptions
                SET node_count = 0, node_summary = '', nodes = '[]', preview_nodes = '[]', last_error = ?, updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
                """,
                (message, subscription_id),
            )
            await _append_event_log(
                db,
                level="error",
                event_type="proxy_subscription_refresh_failed",
                message=f"机场订阅 {item.get('name') or subscription_id} 刷新失败: {message}",
                details={"subscription_id": subscription_id, "error": message},
            )
            await _sync_subscription_proxies(db, subscription_id, enabled=False)
            await db.commit()
        await ensure_proxy_runtime_started()
        return {"ok": False, "message": message}


async def check_proxy_subscriptions_on_startup() -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            "SELECT id, name, subscription_url, region_filter, enabled, nodes FROM proxy_subscriptions WHERE enabled = 1 ORDER BY id ASC"
        )
        rows = [dict(row) for row in await cursor.fetchall()]
        await cursor.close()
        await _append_event_log(
            db,
            level="info",
            event_type="proxy_subscription_startup_check_start",
            message=f"启动静默检查机场订阅：{len(rows)} 条已启用订阅",
            details={"subscription_ids": [int(row.get("id") or 0) for row in rows]},
        )
        await db.commit()

    if not rows:
        return {"ok": True, "checked": 0, "refreshed": 0, "failed": 0}

    refreshed = 0
    failed = 0
    results: list[dict] = []
    for item in rows:
        subscription_id = int(item.get("id") or 0)
        subscription_name = str(item.get("name") or subscription_id).strip()
        try:
            content = await asyncio.to_thread(_download_subscription_content, str(item.get("subscription_url") or "").strip())
            nodes, source_type = _parse_subscription_document(content)
            region_filter = [part.strip() for part in str(item.get("region_filter") or "").replace("，", ",").split(",") if part.strip()]
            filtered_nodes = nodes
            if region_filter:
                filtered_nodes = [node for node in nodes if any(keyword.lower() in str(node.get("name") or "").lower() for keyword in region_filter)]
            try:
                existing_nodes = json.loads(str(item.get("nodes") or "[]"))
            except json.JSONDecodeError:
                existing_nodes = []
            preserved_ports = {
                _node_key(existing): int(existing.get("assigned_port") or 0)
                for existing in existing_nodes
                if isinstance(existing, dict) and int(existing.get("assigned_port") or 0) > 0
            }
            preview_nodes = filtered_nodes[: min(8, len(filtered_nodes))]
            summary = _build_node_summary(filtered_nodes)
            supported_summary = _supported_node_summary(filtered_nodes)
            if supported_summary:
                summary = f"{summary} · {supported_summary}" if summary else supported_summary
            refreshed_at = datetime.now().isoformat(timespec="seconds")
            async with aiosqlite.connect(DB_PATH) as db:
                start_port, end_port = await _fetch_socks5_port_range(db)
                used_ports = await _collect_assigned_ports(db, exclude_subscription_id=subscription_id)
                stored_nodes = _assign_ports_to_nodes(filtered_nodes, start_port=start_port, end_port=end_port, used_ports=used_ports, preserved_ports=preserved_ports)
                preview_nodes = stored_nodes[: min(8, len(stored_nodes))]
                await db.execute(
                    """
                    UPDATE proxy_subscriptions
                    SET node_count = ?, node_summary = ?, nodes = ?, preview_nodes = ?, last_refresh_at = ?, last_error = '', updated_at = CURRENT_TIMESTAMP
                    WHERE id = ?
                    """,
                    (len(filtered_nodes), summary, json.dumps(stored_nodes, ensure_ascii=True), json.dumps(preview_nodes, ensure_ascii=True), refreshed_at, subscription_id),
                )
                sync_result = await _sync_subscription_proxies(db, subscription_id, enabled=True)
                await _append_event_log(
                    db,
                    level="info",
                    event_type="proxy_subscription_startup_check_refreshed",
                    message=f"启动静默检查已刷新机场订阅 {subscription_name}",
                    details={"subscription_id": subscription_id, "source_type": source_type, "node_count": len(filtered_nodes), "node_summary": summary, "sync": sync_result},
                )
                await db.commit()
            refreshed += 1
            results.append({"subscription_id": subscription_id, "ok": True, "node_count": len(filtered_nodes), "node_summary": summary})
        except Exception as exc:
            failed += 1
            message = str(exc).strip() or type(exc).__name__
            results.append({"subscription_id": subscription_id, "ok": False, "message": message})
            async with aiosqlite.connect(DB_PATH) as db:
                await _append_event_log(
                    db,
                    level="warning",
                    event_type="proxy_subscription_startup_check_failed",
                    message=f"启动静默检查机场订阅 {subscription_name} 失败，已保留原缓存: {message}",
                    details={"subscription_id": subscription_id, "error": message},
                )
                await db.commit()

    if refreshed:
        await restart_proxy_runtime()
    else:
        await ensure_proxy_runtime_started()
    async with aiosqlite.connect(DB_PATH) as db:
        await _append_event_log(
            db,
            level="info" if failed == 0 else "warning",
            event_type="proxy_subscription_startup_check_finished",
            message=f"启动静默检查机场订阅完成：刷新 {refreshed} 条，失败 {failed} 条",
            details={"checked": len(rows), "refreshed": refreshed, "failed": failed, "results": results},
        )
        await db.commit()
    return {"ok": failed == 0, "checked": len(rows), "refreshed": refreshed, "failed": failed, "results": results}


async def speed_test_proxy_subscription(subscription_id: int) -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT name, nodes FROM proxy_subscriptions WHERE id = ?", (subscription_id,))
        row = await cursor.fetchone()
        await cursor.close()
        if not row:
            return {"ok": False, "message": "Subscription not found"}
        try:
            preview_nodes = json.loads(str(row["nodes"] or "[]"))
        except json.JSONDecodeError:
            preview_nodes = []
    if not preview_nodes:
        return {"ok": False, "message": "请先刷新订阅，当前没有可测速节点"}

    tested_nodes = _speed_test_nodes(preview_nodes)
    preview_nodes = tested_nodes[: min(8, len(tested_nodes))]
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE proxy_subscriptions SET nodes = ?, preview_nodes = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (json.dumps(tested_nodes, ensure_ascii=True), json.dumps(preview_nodes, ensure_ascii=True), subscription_id),
        )
        await _append_event_log(
            db,
            level="info",
            event_type="proxy_subscription_speed_test",
            message=f"机场订阅 {row['name'] or subscription_id} 节点测速完成",
            details={"subscription_id": subscription_id, "preview_count": len(tested_nodes)},
        )
        await db.commit()

    ok_count = len([node for node in tested_nodes if node.get("test_status") == "ok"])
    return {"ok": True, "message": f"测速完成：成功 {ok_count} / {len(tested_nodes)}", "nodes": tested_nodes}


async def speed_test_proxy_subscription_node(subscription_id: int, node_key: str) -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT name, nodes FROM proxy_subscriptions WHERE id = ?", (subscription_id,))
        row = await cursor.fetchone()
        await cursor.close()
        if not row:
            return {"ok": False, "message": "Subscription not found"}
        try:
            nodes = json.loads(str(row["nodes"] or "[]"))
        except json.JSONDecodeError:
            nodes = []
        if not nodes:
            return {"ok": False, "message": "请先刷新订阅，当前没有可测速节点"}

        updated_nodes: list[dict] = []
        matched_node: dict | None = None
        for item in nodes:
            next_node = dict(item) if isinstance(item, dict) else item
            if isinstance(next_node, dict) and _node_key(next_node) == node_key:
                status, latency = _test_tcp_endpoint(str(next_node.get("server") or "").strip(), int(next_node.get("port") or 0))
                next_node["test_status"] = status
                next_node["latency_ms"] = latency
                matched_node = next_node
            updated_nodes.append(next_node)

        if not matched_node:
            return {"ok": False, "message": "Node not found"}

        preview_nodes = updated_nodes[: min(8, len(updated_nodes))]
        await db.execute(
            "UPDATE proxy_subscriptions SET nodes = ?, preview_nodes = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (json.dumps(updated_nodes, ensure_ascii=True), json.dumps(preview_nodes, ensure_ascii=True), subscription_id),
        )
        await db.commit()

    return {"ok": True, "message": f"节点 {matched_node.get('name') or node_key} 测速完成", "node": matched_node}


async def _speed_test_subscription_nodes(nodes: list[dict]) -> list[dict]:
    tested: list[dict] = []
    for node in nodes:
        next_node = dict(node)
        assigned_port = int((node or {}).get("assigned_port") or 0)
        if assigned_port <= 0:
            next_node["test_status"] = "idle"
            next_node["latency_ms"] = None
            tested.append(next_node)
            continue
        proxy = {
            "proxy_type": "socks5",
            "proxy_host": "127.0.0.1",
            "proxy_port": assigned_port,
            "username": "",
            "password": "",
        }
        ok, latency_ms, _ = await _test_telegram_mtproto_handshake(
            api_id=TELEGRAM_TEST_API_ID,
            api_hash=TELEGRAM_TEST_API_HASH,
            environment=OFFICIAL_API_ENVIRONMENTS.get(TELEGRAM_TEST_API_ID, {}),
            proxy=proxy,
            timeout_seconds=12,
        )
        next_node["test_status"] = "ok" if ok else "timeout"
        next_node["latency_ms"] = latency_ms
        tested.append(next_node)
    return tested


async def set_proxy_subscription_enabled(subscription_id: int, enabled: bool) -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT name, nodes FROM proxy_subscriptions WHERE id = ?", (subscription_id,))
        row = await cursor.fetchone()
        await cursor.close()
        if not row:
            return {"ok": False, "message": "Subscription not found"}
        try:
            nodes = json.loads(str(row["nodes"] or "[]"))
        except json.JSONDecodeError:
            nodes = []
        if enabled:
            if not nodes:
                return {"ok": False, "message": "请先刷新订阅后再启用"}
            start_port, end_port = await _fetch_socks5_port_range(db)
            used_ports = await _collect_assigned_ports(db, exclude_subscription_id=subscription_id)
            preserved_ports = {
                _node_key(node): int(node.get("assigned_port") or 0)
                for node in nodes
                if int(node.get("assigned_port") or 0) > 0
            }
            updated_nodes = _assign_ports_to_nodes(nodes, start_port=start_port, end_port=end_port, used_ports=used_ports, preserved_ports=preserved_ports)
            assigned_count = len([node for node in updated_nodes if int(node.get("assigned_port") or 0) > 0])
            await db.execute(
                "UPDATE proxy_subscriptions SET enabled = 1, nodes = ?, preview_nodes = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                (json.dumps(updated_nodes, ensure_ascii=True), json.dumps(updated_nodes[: min(8, len(updated_nodes))], ensure_ascii=True), subscription_id),
            )
            sync_result = await _sync_subscription_proxies(db, subscription_id, enabled=True)
            await _append_event_log(db, level="info", event_type="proxy_subscription_enabled", message=f"机场订阅 {row['name'] or subscription_id} 已启用", details={"subscription_id": subscription_id, "assigned_count": assigned_count})
            await db.commit()
            await restart_proxy_runtime()
            return {"ok": True, "enabled": True, "message": f"已启用，并预分配 {assigned_count} 个端口，支持 {sync_result['supported']} 个节点"}

        for node in nodes:
            node["assigned_port"] = None
        await db.execute(
            "UPDATE proxy_subscriptions SET enabled = 0, nodes = ?, preview_nodes = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (json.dumps(nodes, ensure_ascii=True), json.dumps(nodes[: min(8, len(nodes))], ensure_ascii=True), subscription_id),
        )
        await _sync_subscription_proxies(db, subscription_id, enabled=False)
        await _append_event_log(db, level="info", event_type="proxy_subscription_disabled", message=f"机场订阅 {row['name'] or subscription_id} 已停用", details={"subscription_id": subscription_id})
        await db.commit()
    await ensure_proxy_runtime_started()
    return {"ok": True, "enabled": False, "message": "已停用并释放端口分配"}


def _recv_exact(sock: socket.socket, size: int) -> bytes:
    chunks = bytearray()
    while len(chunks) < size:
        chunk = sock.recv(size - len(chunks))
        if not chunk:
            raise ConnectionError("Connection closed unexpectedly")
        chunks.extend(chunk)
    return bytes(chunks)


def _normalize_mtproto_secret(secret: str) -> bytes:
    normalized = _normalize_mtproto_secret_text(secret)
    secret_bytes = bytes.fromhex(normalized)
    if len(secret_bytes) < 16:
        raise ValueError("MTProto secret must contain at least 16 bytes")
    return secret_bytes[:16]


def _normalize_mtproto_secret_text(secret: str) -> str:
    normalized = secret.strip().lower()
    if normalized.startswith(("ee", "dd")) and len(normalized) >= 34:
        normalized = normalized[2:]
    bytes.fromhex(normalized)
    if len(normalized) < 32:
        raise ValueError("MTProto secret must contain at least 16 bytes")
    return normalized[:32]


def _mtproto_secret_for_telethon(secret: str) -> str:
    text = secret.strip()
    if not text:
        raise ValueError("MTProto secret is required")
    return text


def _mtproto_secret_note(secret: str) -> str:
    text = secret.strip().lower()
    if text.startswith("ee") and len(text) > 34:
        try:
            domain = bytes.fromhex(text[34:]).decode("utf-8", errors="ignore").strip("\x00")
        except ValueError:
            domain = ""
        suffix = f"，domain={domain}" if domain else ""
        return f"检测到 ee/domain MTProto secret{suffix}；Telegram Desktop 支持，但 Telethon 1.39 内置 MTProxy 会忽略 domain 部分，可能导致测试或账号连接失败"
    return ""


def _td_send(client_id: int, payload: dict) -> None:
    import tdjson

    tdjson.td_send(client_id, json.dumps(payload).encode("utf-8"))


def _td_receive(timeout: float) -> dict | None:
    import tdjson

    raw = tdjson.td_receive(timeout)
    if not raw:
        return None
    text = raw.decode("utf-8", errors="replace") if isinstance(raw, bytes) else str(raw)
    return json.loads(text)


def _tdlib_parameters(database_dir: str, files_dir: str) -> dict:
    return {
        "@type": "setTdlibParameters",
        "database_directory": database_dir,
        "files_directory": files_dir,
        "use_message_database": False,
        "use_secret_chats": False,
        "api_id": TELEGRAM_TEST_API_ID,
        "api_hash": TELEGRAM_TEST_API_HASH,
        "system_language_code": "en",
        "device_model": "Desktop",
        "system_version": "Windows",
        "application_version": "1.0",
    }


def _build_mtproto_handshake(secret: bytes) -> bytes:
    keywords = (b"PVrG", b"GET ", b"POST", b"\xee\xee\xee\xee")
    while True:
        header = bytearray(os.urandom(64))
        if header[0] == 0xEF:
            continue
        if header[:4] in keywords:
            continue
        if header[4:8] == b"\x00\x00\x00\x00":
            continue
        break

    reversed_slice = header[55:7:-1]
    encrypt_key = hashlib.sha256(bytes(header[8:40]) + secret).digest()
    encrypt_iv = bytes(header[40:56])
    decrypt_key = hashlib.sha256(bytes(reversed_slice[:32]) + secret).digest()
    decrypt_iv = bytes(reversed_slice[32:48])

    encryptor = AES.new(encrypt_key, AES.MODE_CTR, nonce=b"", initial_value=int.from_bytes(encrypt_iv, "big"))
    AES.new(decrypt_key, AES.MODE_CTR, nonce=b"", initial_value=int.from_bytes(decrypt_iv, "big"))

    header[56:60] = b"\xee\xee\xee\xee"
    header[60:62] = (2).to_bytes(2, "little", signed=True)
    encrypted = encryptor.encrypt(bytes(header))
    header[56:64] = encrypted[56:64]
    return bytes(header)


def _test_socks5_proxy(host: str, port: int, username: str, password: str) -> tuple[bool, str]:
    start = time.perf_counter()
    with socket.create_connection((host, port), timeout=5) as sock:
        sock.settimeout(5)
        methods = [SOCKS5_METHOD_NO_AUTH]
        if username or password:
            methods.append(SOCKS5_METHOD_USERNAME_PASSWORD)
        sock.sendall(bytes([0x05, len(methods), *methods]))
        version, method = _recv_exact(sock, 2)
        if version != 0x05:
            raise ConnectionError(f"Invalid SOCKS5 version: {version}")
        if method == 0xFF:
            raise ConnectionError("SOCKS5 server rejected all authentication methods")
        if method == SOCKS5_METHOD_USERNAME_PASSWORD:
            username_bytes = username.encode("utf-8")
            password_bytes = password.encode("utf-8")
            if len(username_bytes) > 255 or len(password_bytes) > 255:
                raise ValueError("SOCKS5 username/password too long")
            sock.sendall(bytes([0x01, len(username_bytes)]) + username_bytes + bytes([len(password_bytes)]) + password_bytes)
            auth_version, auth_status = _recv_exact(sock, 2)
            if auth_version != 0x01 or auth_status != 0x00:
                raise ConnectionError("SOCKS5 authentication failed")
        elif method != SOCKS5_METHOD_NO_AUTH:
            raise ConnectionError(f"Unsupported SOCKS5 authentication method: {method}")
        target_ip = socket.inet_aton(TELEGRAM_TEST_HOST)
        sock.sendall(bytes([0x05, 0x01, 0x00, 0x01]) + target_ip + TELEGRAM_TEST_PORT.to_bytes(2, "big"))
        reply = _recv_exact(sock, 10)
        if reply[0] != 0x05:
            raise ConnectionError(f"Invalid SOCKS5 connect response version: {reply[0]}")
        if reply[1] != 0x00:
            errors = {
                0x01: "general SOCKS server failure",
                0x02: "connection not allowed by ruleset",
                0x03: "network unreachable",
                0x04: "host unreachable",
                0x05: "connection refused",
                0x06: "TTL expired",
                0x07: "command not supported",
                0x08: "address type not supported",
            }
            raise ConnectionError(f"SOCKS5 cannot connect to Telegram DC {TELEGRAM_TEST_HOST}:{TELEGRAM_TEST_PORT}: {errors.get(reply[1], reply[1])}")
        latency_ms = int((time.perf_counter() - start) * 1000)
        return True, f"SOCKS5 Telegram DC connect OK, {latency_ms}ms"


async def _tdlib_test_mtproto_proxy(host: str, port: int, secret: str) -> tuple[bool, str]:
    try:
        import tdjson
    except ImportError as exc:
        raise RuntimeError("缺少 tdjson/TDLib 依赖，无法使用 TDLib 测试 MTProto 代理") from exc

    def run() -> tuple[bool, str]:
        start = time.perf_counter()
        tdjson.td_execute(json.dumps({"@type": "setLogVerbosityLevel", "new_verbosity_level": 1}).encode("utf-8"))
        client_id = tdjson.td_create_client_id()
        test_token = uuid.uuid4().hex
        database_dir = str(DATA_DIR / "tdlib-proxy-test" / test_token)
        files_dir = str(DATA_DIR / "tdlib-proxy-files" / test_token)
        deadline = time.time() + 25
        request_id = f"tdlib_proxy_test_{int(time.time() * 1000)}"
        last_error = ""
        try:
            _td_send(client_id, _tdlib_parameters(database_dir, files_dir))
            while time.time() < deadline:
                event = _td_receive(0.5)
                if not event:
                    continue
                if event.get("@type") == "error":
                    last_error = event.get("message") or str(event)
                    continue
                if event.get("@type") != "updateAuthorizationState":
                    continue
                state = event.get("authorization_state") or {}
                state_type = state.get("@type")
                if state_type == "authorizationStateWaitTdlibParameters":
                    _td_send(client_id, _tdlib_parameters(database_dir, files_dir))
                elif state_type == "authorizationStateWaitEncryptionKey":
                    _td_send(client_id, {"@type": "checkDatabaseEncryptionKey", "encryption_key": ""})
                elif state_type in {"authorizationStateWaitPhoneNumber", "authorizationStateWaitCode", "authorizationStateWaitPassword", "authorizationStateReady"}:
                    break
            else:
                raise TimeoutError(last_error or "TDLib initialization timed out before proxy test")

            proxy_payload = {"@type": "proxy", "server": host, "port": port, "type": {"@type": "proxyTypeMtproto", "secret": secret.strip()}}
            pending_dc_ids = [1, 2, 3, 4, 5]
            pending_requests = {f"{request_id}_dc{dc_id}": dc_id for dc_id in pending_dc_ids}
            for extra, dc_id in pending_requests.items():
                _td_send(client_id, {"@type": "testProxy", "proxy": proxy_payload, "dc_id": dc_id, "timeout": 10.0, "@extra": extra})
            errors: list[str] = []
            while time.time() < deadline:
                event = _td_receive(0.5)
                extra = event.get("@extra") if event else None
                if not event or extra not in pending_requests:
                    continue
                if event.get("@type") == "error":
                    errors.append(f"dc{pending_requests[extra]}: {event.get('message') or str(event)}")
                    if len(errors) >= len(pending_requests):
                        raise ConnectionError("; ".join(errors))
                    continue
                latency_ms = int((time.perf_counter() - start) * 1000)
                return True, f"TDLib MTProto proxy test OK dc{pending_requests[extra]} ({event.get('@type')}), {latency_ms}ms"
            raise TimeoutError("; ".join(errors) or last_error or "TDLib testProxy timed out")
        finally:
            try:
                _td_send(client_id, {"@type": "close"})
            except Exception:
                pass

    return await asyncio.to_thread(run)


async def _test_mtproto_proxy(host: str, port: int, secret: str) -> tuple[bool, str]:
    start = time.perf_counter()
    try:
        return await _tdlib_test_mtproto_proxy(host, port, secret)
    except Exception as td_exc:  # noqa: BLE001
        td_error = str(td_exc).strip() or type(td_exc).__name__
    try:
        from telethon import TelegramClient
        from telethon.network.connection.tcpmtproxy import ConnectionTcpMTProxyAbridged
        from telethon.network.connection.tcpmtproxy import ConnectionTcpMTProxyIntermediate
        from telethon.network.connection.tcpmtproxy import ConnectionTcpMTProxyRandomizedIntermediate
        from telethon.sessions import StringSession
    except ImportError as exc:
        raise RuntimeError("缺少 telethon 依赖，无法真实测试 MTProto 代理") from exc

    errors: list[str] = []
    secret_text = _mtproto_secret_for_telethon(secret)
    secret_note = _mtproto_secret_note(secret_text)
    connections = [
        ("randomized", ConnectionTcpMTProxyRandomizedIntermediate),
        ("intermediate", ConnectionTcpMTProxyIntermediate),
        ("abridged", ConnectionTcpMTProxyAbridged),
    ]
    for label, connection in connections:
        client = TelegramClient(
            session=StringSession(),
            api_id=TELEGRAM_TEST_API_ID,
            api_hash=TELEGRAM_TEST_API_HASH,
            connection=connection,
            proxy=(host, port, secret_text),
        )
        try:
            await asyncio.wait_for(client.connect(), timeout=10)
            if not client.is_connected():
                raise ConnectionError("Telethon did not establish a Telegram connection through MTProto proxy")
            latency_ms = int((time.perf_counter() - start) * 1000)
            note = f"；{secret_note}" if secret_note else ""
            return True, f"MTProto Telegram connect OK ({label}), {latency_ms}ms{note}"
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{label}: {str(exc).strip() or type(exc).__name__}")
        finally:
            await client.disconnect()
    note = f"；{secret_note}" if secret_note else ""
    raise ConnectionError(f"TDLib: {td_error}; Telethon: " + (("; ".join(errors) or "MTProto Telegram connect failed") + note))


async def test_proxy(proxy_id: int) -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            "SELECT proxy_type, proxy_host, proxy_port, username, password, secret, source_type FROM proxy_servers WHERE id = ?",
            (proxy_id,),
        )
        row = await cursor.fetchone()
        await cursor.close()
        if not row:
            return {"ok": False, "message": "Proxy not found"}
        proxy_type = str(row["proxy_type"] or "socks5").strip().lower()
        host = str(row["proxy_host"] or "")
        port = int(row["proxy_port"] or 0)
        username = str(row["username"] or "")
        password = str(row["password"] or "")
        secret = str(row["secret"] or "")
        source_type = str(row["source_type"] or "manual")
        proxy_backend = _telethon_proxy_backend({"proxy_type": proxy_type} if proxy_type == "socks5" else None)
        await _append_event_log(
            db,
            level="info",
            event_type="proxy_test_start",
            message=f"开始测试代理 {host}:{port} ({proxy_type})",
            details={"proxy_id": proxy_id, "proxy_type": proxy_type, "host": host, "port": port, "telethon_proxy_backend": proxy_backend},
        )
        await db.commit()
        try:
            if proxy_type == "socks5":
                is_ok, latency_ms, message = await _test_telegram_mtproto_handshake(
                    api_id=TELEGRAM_TEST_API_ID,
                    api_hash=TELEGRAM_TEST_API_HASH,
                    environment=OFFICIAL_API_ENVIRONMENTS.get(TELEGRAM_TEST_API_ID, {}),
                    proxy={"proxy_type": "socks5", "proxy_host": host, "proxy_port": port, "username": username, "password": password},
                    timeout_seconds=20,
                )
            elif proxy_type == "mtproto":
                ok, message = await _test_mtproto_proxy(host, port, secret)
                is_ok = ok
                latency_ms = None
            else:
                raise ValueError("当前仅支持 SOCKS5 和 MTProto 代理")
            is_valid = 1 if is_ok else 0
        except Exception as exc:
            message = str(exc).strip() or type(exc).__name__
            is_valid = 0
            latency_ms = None
        if source_type == "subscription" and not is_valid:
            runtime_status = await get_proxy_runtime_status()
            runtime_message = str(runtime_status.get("message") or runtime_status.get("last_error") or "").strip()
            if runtime_message:
                message = f"{message}；代理核心: {runtime_message}"
        await db.execute(
            """
            UPDATE proxy_servers
            SET is_valid = ?, last_test_result = ?, last_tested_at = CURRENT_TIMESTAMP, updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (is_valid, message, proxy_id),
        )
        await _append_event_log(
            db,
            level="info" if is_valid else "error",
            event_type="proxy_test",
            message=message,
            details={"proxy_id": proxy_id, "proxy_type": proxy_type, "host": host, "port": port, "ok": bool(is_valid), "message": message, "telethon_proxy_backend": proxy_backend},
        )
        await db.commit()
    return {"ok": bool(is_valid), "message": message}


def _parse_proxy_line(line: str) -> dict | None:
    text = line.strip()
    if not text:
        return None
    parsed = urlparse(text)
    if parsed.scheme == "tg":
        proxy_kind = (parsed.netloc or parsed.path).strip("/").lower()
        query = parse_qs(parsed.query)
        host = (query.get("server") or [""])[0].strip()
        port_text = (query.get("port") or [""])[0].strip()
        if proxy_kind in {"socks", "proxy"} and host and port_text.isdigit() and not query.get("secret"):
            proxy_type = "socks5"
            return {
                "name": host,
                "proxy_type": proxy_type,
                "proxy_host": host,
                "proxy_port": int(port_text),
                "username": (query.get("user") or [""])[0].strip(),
                "password": (query.get("pass") or [""])[0].strip(),
                "secret": "",
            }
    if parsed.scheme in {"http", "https"} and parsed.netloc.lower() == "t.me":
        proxy_kind = parsed.path.strip("/").lower()
        query = parse_qs(parsed.query)
        host = (query.get("server") or [""])[0].strip()
        port_text = (query.get("port") or [""])[0].strip()
        if proxy_kind in {"socks", "proxy"} and host and port_text.isdigit() and not query.get("secret"):
            proxy_type = "socks5"
            return {
                "name": host,
                "proxy_type": proxy_type,
                "proxy_host": host,
                "proxy_port": int(port_text),
                "username": (query.get("user") or [""])[0].strip(),
                "password": (query.get("pass") or [""])[0].strip(),
                "secret": "",
            }
    if parsed.scheme and parsed.hostname and parsed.port:
        proxy_type = parsed.scheme.lower()
        return {
            "name": parsed.hostname,
            "proxy_type": proxy_type,
            "proxy_host": parsed.hostname,
            "proxy_port": parsed.port,
            "username": parsed.username or "",
            "password": parsed.password or "",
            "secret": "",
        }
    parts = [part.strip() for part in text.split(",")]
    if len(parts) >= 4:
        proxy_type = parts[1].lower()
        if proxy_type != "socks5":
            return None
        return {
            "name": parts[0],
            "proxy_type": proxy_type,
            "proxy_host": parts[2],
            "proxy_port": int(parts[3] or 0),
            "username": parts[4] if len(parts) >= 5 else "",
            "password": parts[5] if len(parts) >= 6 else "",
            "secret": "",
        }
    return None


async def bulk_import_proxies(text: str) -> dict:
    imported = 0
    skipped = 0
    for line in text.splitlines():
        item = _parse_proxy_line(line)
        if not item:
            skipped += 1
            continue
        result = await create_proxy(item)
        if result.get("ok"):
            imported += 1
        else:
            skipped += 1
    return {"ok": True, "imported": imported, "skipped": skipped}


async def fetch_logs(limit: int = 150) -> list[dict]:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            """
            SELECT id, level, event_type, message, details, created_at
            FROM event_logs
            ORDER BY id DESC
            LIMIT ?
            """,
            (limit,),
        )
        rows = await cursor.fetchall()
        await cursor.close()
    return [dict(row) for row in rows]


async def fetch_risk_templates() -> list[dict]:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            """
            SELECT key, name, hour, day, dm_interval_seconds, join_day, gmsg_hour, gmsg_day, cross_group_message_interval_seconds, passive_reply_unlimited, note, color
            FROM risk_templates
            ORDER BY rowid ASC
            """
        )
        rows = await cursor.fetchall()
        await cursor.close()
    return [dict(row) for row in rows]


def _risk_payload(payload: dict) -> tuple[str, int, int, int, int, int, int, int, int, str, str]:
    return (
        str(payload.get("name") or "").strip(),
        int(payload.get("hour") or 0),
        int(payload.get("day") or 0),
        int(payload.get("dm_interval_seconds") or 0),
        int(payload.get("join_day") or 0),
        int(payload.get("gmsg_hour") or 0),
        int(payload.get("gmsg_day") or 0),
        int(payload.get("cross_group_message_interval_seconds") or 0),
        1 if payload.get("passive_reply_unlimited") else 0,
        str(payload.get("note") or "").strip(),
        str(payload.get("color") or "#0F6CBD").strip() or "#0F6CBD",
    )


async def create_risk_template(payload: dict) -> dict:
    values = _risk_payload(payload)
    if not values[0]:
        return {"ok": False, "message": "Template name is required"}
    key = f"tpl_{int(time.time() * 1000)}"
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            INSERT INTO risk_templates(key, name, hour, day, dm_interval_seconds, join_day, gmsg_hour, gmsg_day, cross_group_message_interval_seconds, passive_reply_unlimited, note, color)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (key, *values),
        )
        await db.commit()
    return {"ok": True, "key": key}


async def update_risk_template(template_key: str, payload: dict) -> dict:
    values = _risk_payload(payload)
    if not values[0]:
        return {"ok": False, "message": "Template name is required"}
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            """
            UPDATE risk_templates
            SET name = ?, hour = ?, day = ?, dm_interval_seconds = ?, join_day = ?, gmsg_hour = ?, gmsg_day = ?, cross_group_message_interval_seconds = ?, passive_reply_unlimited = ?, note = ?, color = ?
            WHERE key = ?
            """,
            (*values, template_key),
        )
        updated = cursor.rowcount
        await cursor.close()
        await db.commit()
    return {"ok": updated > 0, "updated": updated}


async def fetch_settings() -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT key, value FROM settings")
        rows = await cursor.fetchall()
        await cursor.close()
    values = {str(row["key"]): str(row["value"] or "") for row in rows}
    return {
        "session_dir": values.get("session_dir", str(DATA_DIR / "sessions")),
        "tdata_dir": values.get("tdata_dir", str(DATA_DIR / "tdata")),
        "log_dir": values.get("log_dir", str(DATA_DIR / "logs")),
        "socks5_port_start": int(values.get("socks5_port_start", "11001") or 11001),
        "socks5_port_end": int(values.get("socks5_port_end", "11999") or 11999),
        "debug_mode": values.get("debug_mode", "true") == "true",
        "ai_mode": values.get("ai_mode", "builtin"),
        "ai_provider": values.get("ai_provider", "openai"),
        "ai_api_key": values.get("ai_api_key", ""),
        "ai_model_name": values.get("ai_model_name", ""),
        "ai_base_url": values.get("ai_base_url", ""),
    }


async def clear_logs() -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM event_logs")
        await db.commit()
    return {"ok": True}


async def save_settings(payload: dict) -> dict:
    allowed = {
        "session_dir",
        "tdata_dir",
        "log_dir",
        "socks5_port_start",
        "socks5_port_end",
        "debug_mode",
        "ai_mode",
        "ai_provider",
        "ai_api_key",
        "ai_model_name",
        "ai_base_url",
    }
    async with aiosqlite.connect(DB_PATH) as db:
        for key, value in payload.items():
            if key not in allowed:
                continue
            if isinstance(value, bool):
                text_value = "true" if value else "false"
            else:
                text_value = str(value or "")
            await db.execute(
                """
                INSERT INTO settings(key, value, updated_at)
                VALUES (?, ?, CURRENT_TIMESTAMP)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = CURRENT_TIMESTAMP
                """,
                (key, text_value),
            )
        await db.commit()
    if "socks5_port_start" in payload or "socks5_port_end" in payload:
        await restart_proxy_runtime()
    else:
        await ensure_proxy_runtime_started()
    return await fetch_settings()


async def fetch_proxy_runtime_status() -> dict:
    return await get_proxy_runtime_status()


async def restart_proxy_runtime_service() -> dict:
    return await restart_proxy_runtime()


async def stop_proxy_runtime_service() -> dict:
    return await stop_proxy_runtime()


async def copy_risk_template(template_key: str) -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT * FROM risk_templates WHERE key = ?", (template_key,))
        row = await cursor.fetchone()
        await cursor.close()
        if not row:
            return {"ok": False, "message": "Template not found"}
        new_key = f"tpl_{int(time.time() * 1000)}"
        await db.execute(
            """
            INSERT INTO risk_templates(key, name, hour, day, dm_interval_seconds, join_day, gmsg_hour, gmsg_day, cross_group_message_interval_seconds, passive_reply_unlimited, note, color)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                new_key,
                f"{row['name']} 副本",
                row["hour"],
                row["day"],
                row["dm_interval_seconds"],
                row["join_day"],
                row["gmsg_hour"],
                row["gmsg_day"],
                row["cross_group_message_interval_seconds"],
                row["passive_reply_unlimited"],
                row["note"],
                row["color"],
            ),
        )
        await db.commit()
    return {"ok": True, "key": new_key}


async def delete_risk_template(template_key: str) -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute("DELETE FROM risk_templates WHERE key = ?", (template_key,))
        deleted = cursor.rowcount
        await cursor.close()
        await db.commit()
    return {"ok": deleted > 0, "deleted": deleted}


async def fetch_knowledge_bases() -> list[dict]:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            """
            SELECT id, name, content, is_default, created_at, updated_at
            FROM ai_knowledge_bases
            ORDER BY is_default DESC, id DESC
            """
        )
        rows = await cursor.fetchall()
        await cursor.close()
    return [dict(row) for row in rows]


def _knowledge_base_payload(payload: dict) -> tuple[str, str, int]:
    return (
        str(payload.get("name") or "").strip(),
        str(payload.get("content") or "").strip(),
        1 if payload.get("is_default") else 0,
    )


async def create_knowledge_base(payload: dict) -> dict:
    name, content, is_default = _knowledge_base_payload(payload)
    if not name:
        return {"ok": False, "message": "Knowledge base name is required"}
    async with aiosqlite.connect(DB_PATH) as db:
        if is_default:
            await db.execute("UPDATE ai_knowledge_bases SET is_default = 0")
        cursor = await db.execute(
            """
            INSERT INTO ai_knowledge_bases(name, content, is_default)
            VALUES (?, ?, ?)
            """,
            (name, content, is_default),
        )
        knowledge_base_id = int(cursor.lastrowid)
        await cursor.close()
        await db.commit()
    return {"ok": True, "id": knowledge_base_id}


async def update_knowledge_base(knowledge_base_id: int, payload: dict) -> dict:
    name, content, is_default = _knowledge_base_payload(payload)
    if not name:
        return {"ok": False, "message": "Knowledge base name is required"}
    async with aiosqlite.connect(DB_PATH) as db:
        if is_default:
            await db.execute("UPDATE ai_knowledge_bases SET is_default = 0 WHERE id != ?", (knowledge_base_id,))
        cursor = await db.execute(
            """
            UPDATE ai_knowledge_bases
            SET name = ?, content = ?, is_default = ?, updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (name, content, is_default, knowledge_base_id),
        )
        updated = cursor.rowcount
        await cursor.close()
        await db.commit()
    return {"ok": updated > 0, "updated": updated}


async def set_default_knowledge_base(knowledge_base_id: int) -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute("SELECT id FROM ai_knowledge_bases WHERE id = ?", (knowledge_base_id,))
        row = await cursor.fetchone()
        await cursor.close()
        if not row:
            return {"ok": False, "message": "Knowledge base not found"}
        await db.execute("UPDATE ai_knowledge_bases SET is_default = 0")
        await db.execute("UPDATE ai_knowledge_bases SET is_default = 1, updated_at = CURRENT_TIMESTAMP WHERE id = ?", (knowledge_base_id,))
        await db.commit()
    return {"ok": True}


async def copy_knowledge_base(knowledge_base_id: int) -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT name, content FROM ai_knowledge_bases WHERE id = ?", (knowledge_base_id,))
        row = await cursor.fetchone()
        await cursor.close()
        if not row:
            return {"ok": False, "message": "Knowledge base not found"}
        cursor = await db.execute(
            """
            INSERT INTO ai_knowledge_bases(name, content, is_default)
            VALUES (?, ?, 0)
            """,
            (f"{row['name']} 副本", row["content"]),
        )
        new_id = int(cursor.lastrowid)
        await cursor.close()
        await db.commit()
    return {"ok": True, "id": new_id}


async def delete_knowledge_base(knowledge_base_id: int) -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute("DELETE FROM ai_knowledge_bases WHERE id = ?", (knowledge_base_id,))
        deleted = cursor.rowcount
        await cursor.close()
        await db.commit()
    return {"ok": deleted > 0, "deleted": deleted}


async def fetch_api_profiles() -> list[dict]:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            """
            SELECT id, name, api_id, api_hash, device_model, system_version, app_version,
                   lang_code, system_lang_code, lang_pack, description, is_default, created_at, updated_at
            FROM api_profiles
            ORDER BY id DESC
            """
        )
        rows = await cursor.fetchall()
        await cursor.close()
    return [dict(row) for row in rows]


def _api_profile_payload(payload: dict) -> tuple[str, str, str, str, str, str, str, str, str, str, int]:
    return (
        str(payload.get("name") or "").strip(),
        str(payload.get("api_id") or "").strip(),
        str(payload.get("api_hash") or "").strip(),
        str(payload.get("device_model") or "").strip(),
        str(payload.get("system_version") or "").strip(),
        str(payload.get("app_version") or "").strip(),
        str(payload.get("lang_code") or "").strip(),
        str(payload.get("system_lang_code") or "").strip(),
        str(payload.get("lang_pack") or "").strip(),
        str(payload.get("description") or "").strip(),
        1 if payload.get("is_default") else 0,
    )


async def create_api_profile(payload: dict) -> dict:
    values = _api_profile_payload(payload)
    if not values[0] or not values[1] or not values[2]:
        return {"ok": False, "message": "Name, API ID and API Hash are required"}
    async with aiosqlite.connect(DB_PATH) as db:
        if values[-1]:
            await db.execute("UPDATE api_profiles SET is_default = 0")
        cursor = await db.execute(
            """
            INSERT INTO api_profiles(name, api_id, api_hash, device_model, system_version, app_version,
                                     lang_code, system_lang_code, lang_pack, description, is_default)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            values,
        )
        await db.commit()
        profile_id = cursor.lastrowid
        await cursor.close()
    return {"ok": True, "id": profile_id}


async def update_api_profile(profile_id: int, payload: dict) -> dict:
    values = _api_profile_payload(payload)
    if not values[0] or not values[1] or not values[2]:
        return {"ok": False, "message": "Name, API ID and API Hash are required"}
    async with aiosqlite.connect(DB_PATH) as db:
        if values[-1]:
            await db.execute("UPDATE api_profiles SET is_default = 0 WHERE id != ?", (profile_id,))
        cursor = await db.execute(
            """
            UPDATE api_profiles
            SET name = ?, api_id = ?, api_hash = ?, device_model = ?, system_version = ?, app_version = ?,
                lang_code = ?, system_lang_code = ?, lang_pack = ?, description = ?, is_default = ?, updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (*values, profile_id),
        )
        updated = cursor.rowcount
        await cursor.close()
        await db.commit()
    return {"ok": updated > 0, "updated": updated}


async def delete_api_profile(profile_id: int) -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute("DELETE FROM api_profiles WHERE id = ?", (profile_id,))
        deleted = cursor.rowcount
        await cursor.close()
        await db.commit()
    return {"ok": deleted > 0, "deleted": deleted}


async def import_legacy_api_profiles() -> dict:
    if not LEGACY_DB_PATH.exists():
        return {"ok": False, "imported": 0, "updated": 0, "message": f"Legacy database not found: {LEGACY_DB_PATH}"}

    async with aiosqlite.connect(LEGACY_DB_PATH) as legacy_db:
        legacy_db.row_factory = aiosqlite.Row
        columns = await _get_columns(legacy_db, "api_profiles")
        if not columns:
            return {"ok": False, "imported": 0, "updated": 0, "message": "Legacy api_profiles table not found"}
        cursor = await legacy_db.execute("SELECT * FROM api_profiles ORDER BY id ASC")
        rows = await cursor.fetchall()
        await cursor.close()

    imported = 0
    updated = 0
    async with aiosqlite.connect(DB_PATH) as db:
        for row in rows:
            item = dict(row)
            name = str(item.get("name") or item.get("profile_name") or item.get("title") or "").strip()
            api_id = str(item.get("api_id") or "").strip()
            api_hash = str(item.get("api_hash") or "").strip()
            if not name or not api_id or not api_hash:
                continue
            device_model = str(item.get("device_model") or "").strip()
            system_version = str(item.get("system_version") or item.get("system") or "").strip()
            app_version = str(item.get("app_version") or "").strip()
            lang_code = str(item.get("lang_code") or "").strip()
            system_lang_code = str(item.get("system_lang_code") or "").strip()
            lang_pack = str(item.get("lang_pack") or "").strip()
            description = str(item.get("description") or item.get("note") or "").strip()
            is_default = 1 if item.get("is_default") or item.get("default") else 0
            if is_default:
                await db.execute("UPDATE api_profiles SET is_default = 0")
            existing = await db.execute("SELECT id FROM api_profiles WHERE api_id = ? AND api_hash = ?", (api_id, api_hash))
            existing_row = await existing.fetchone()
            await existing.close()
            values = (name, api_id, api_hash, device_model, system_version, app_version, lang_code, system_lang_code, lang_pack, description, is_default)
            if existing_row:
                await db.execute(
                    """
                    UPDATE api_profiles
                    SET name = ?, device_model = ?, system_version = ?, app_version = ?, lang_code = ?,
                        system_lang_code = ?, lang_pack = ?, description = ?, is_default = ?, updated_at = CURRENT_TIMESTAMP
                    WHERE id = ?
                    """,
                    (name, device_model, system_version, app_version, lang_code, system_lang_code, lang_pack, description, is_default, int(existing_row[0])),
                )
                updated += 1
            else:
                await db.execute(
                    """
                    INSERT INTO api_profiles(name, api_id, api_hash, device_model, system_version, app_version,
                                             lang_code, system_lang_code, lang_pack, description, is_default)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    values,
                )
                imported += 1
        await db.commit()
    return {"ok": True, "imported": imported, "updated": updated, "message": f"Imported {imported} legacy API profiles"}


async def fetch_tasks() -> list[dict]:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            """
            SELECT id, name, category, behavior_mode, description, keywords,
                   daily_user_trigger_limit, monitor_collect_group_links, skip_join_monitor, poll_interval_seconds,
                   first_reply_templates, forward_as_original, ai_prompt_enabled, ai_followup_enabled, ai_knowledge_base_source, ai_knowledge_base_id, ai_knowledge_base, ai_followup_auto_handoff_keywords, ai_followup_safety_mode, ai_intent_enabled, ai_intent_prompt, ai_intent_match_action, forward_append_context, task_groups, group_links, account_ids,
                   hit_count, status, started_at, created_at, updated_at
            FROM tasks
            ORDER BY id DESC
            """
        )
        rows = await cursor.fetchall()
        await cursor.close()
        binding_cursor = await db.execute(
            """
            WITH account_status AS (
                SELECT task_id,
                       account_id,
                       MAX(CASE WHEN status IN ('in_group', 'monitoring') THEN 1 ELSE 0 END) AS has_normal,
                       MAX(CASE WHEN status = 'exception' THEN 1 ELSE 0 END) AS has_exception
                FROM task_runtime_bindings
                GROUP BY task_id, account_id
            ), account_stats AS (
                SELECT task_id,
                       SUM(CASE WHEN has_normal = 1 THEN 1 ELSE 0 END) AS account_normal_count,
                       SUM(CASE WHEN has_normal = 0 AND has_exception = 1 THEN 1 ELSE 0 END) AS account_exception_count
                FROM account_status
                GROUP BY task_id
            ), group_stats AS (
                SELECT task_id,
                       COUNT(DISTINCT group_link) AS group_total,
                       COUNT(DISTINCT CASE WHEN status = 'monitoring' THEN group_link END) AS monitoring_group_count
                FROM task_runtime_bindings
                GROUP BY task_id
            )
            SELECT g.task_id,
                   g.group_total,
                   g.monitoring_group_count,
                   COALESCE(a.account_normal_count, 0) AS account_normal_count,
                   COALESCE(a.account_exception_count, 0) AS account_exception_count
            FROM group_stats g
            LEFT JOIN account_stats a ON a.task_id = g.task_id
            """
        )
        binding_rows = await binding_cursor.fetchall()
        await binding_cursor.close()
        task_ids = [int(row["id"]) for row in rows]
        group_message_configs = await _fetch_group_message_configs(db, task_ids)
        group_message_stats = await _fetch_group_message_stats(db, task_ids)
        active_user_collect_configs = await _fetch_active_user_collect_configs(db, task_ids)
    binding_stats = {int(row["task_id"]): dict(row) for row in binding_rows}
    items: list[dict] = []
    for row in rows:
        item = dict(row)
        item["forward_as_original"] = bool(item.get("forward_as_original", 0))
        item["daily_user_trigger_limit"] = max(0, int(item.get("daily_user_trigger_limit") or 0))
        item["monitor_collect_group_links"] = bool(item.get("monitor_collect_group_links", 0))
        item["skip_join_monitor"] = bool(item.get("skip_join_monitor", 0))
        item["poll_interval_seconds"] = max(3, min(60, int(item.get("poll_interval_seconds") or 5)))
        item["ai_prompt_enabled"] = bool(item.get("ai_prompt_enabled"))
        item["ai_followup_enabled"] = bool(item.get("ai_followup_enabled", 1))
        item["ai_knowledge_base_id"] = int(item.get("ai_knowledge_base_id") or 0) or None
        item["ai_intent_enabled"] = bool(item.get("ai_intent_enabled", 0))
        item["forward_append_context"] = bool(item.get("forward_append_context", 0))
        try:
            item["task_groups"] = json.loads(item.get("task_groups") or "[]")
        except json.JSONDecodeError:
            item["task_groups"] = []
        try:
            item["group_links"] = json.loads(item.get("group_links") or "[]")
        except json.JSONDecodeError:
            item["group_links"] = []
        try:
            item["account_ids"] = json.loads(item.get("account_ids") or "[]")
        except json.JSONDecodeError:
            item["account_ids"] = []
        account_ids = item.get("account_ids") or []
        stats = binding_stats.get(int(item["id"]), {})
        item["group_total"] = int(stats.get("group_total") or len(item.get("task_groups") or []))
        item["monitoring_group_count"] = int(stats.get("monitoring_group_count") or 0)
        item["account_normal_count"] = int(stats.get("account_normal_count") or 0)
        item["account_exception_count"] = int(stats.get("account_exception_count") or 0)
        if str(item.get("category") or "") in {"monitor", "nurture"}:
            item["account_total"] = item["account_normal_count"] + item["account_exception_count"]
        else:
            item["account_total"] = len(account_ids)
        if str(item.get("category") or "") == "group_message":
            config = group_message_configs.get(int(item["id"])) or _decode_group_message_config_row(None)
            send_stats = group_message_stats.get(int(item["id"])) or {}
            item["group_message_config"] = config
            item["send_total"] = int(send_stats.get("send_total") or 0)
            item["send_success_count"] = int(send_stats.get("send_success_count") or 0)
            item["send_failed_count"] = int(send_stats.get("send_failed_count") or 0)
            item["send_skipped_count"] = int(send_stats.get("send_skipped_count") or 0)
            item["send_pending_count"] = int(send_stats.get("send_pending_count") or 0)
        if str(item.get("category") or "") == "active_user_collect":
            item["active_user_collect_config"] = active_user_collect_configs.get(int(item["id"])) or _default_active_user_collect_config()
        item["runtime_seconds"] = _runtime_seconds(item.get("started_at")) if item.get("status") in {"running", "paused"} else 0
        items.append(item)
    return items


def _runtime_seconds(created_at: str | None) -> int:
    if not created_at:
        return 0
    try:
        created = datetime.fromisoformat(created_at)
    except ValueError:
        return 0
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    return max(0, int((datetime.now(timezone.utc) - created.astimezone(timezone.utc)).total_seconds()))


def _json_load_dict(value: object) -> dict:
    if isinstance(value, dict):
        return value
    if not isinstance(value, str) or not value.strip():
        return {}
    try:
        loaded = json.loads(value)
    except json.JSONDecodeError:
        return {}
    return loaded if isinstance(loaded, dict) else {}


def _json_load_list(value: object) -> list:
    if isinstance(value, list):
        return value
    if not isinstance(value, str) or not value.strip():
        return []
    try:
        loaded = json.loads(value)
    except json.JSONDecodeError:
        return []
    return loaded if isinstance(loaded, list) else []


def _default_active_user_collect_config() -> dict:
    return {
        "lookback_hours": 24,
        "min_messages": 3,
        "sampled_messages_per_user": 3,
        "exclude_bots": True,
        "require_username": False,
        "exclude_premium": False,
        "only_premium": False,
        "language_whitelist": "",
        "exclude_existing_customers": True,
        "dedupe_pool": True,
        "pool_tag": "",
        "max_users_per_group_per_run": 200,
        "max_users_total": 0,
        "schedule_mode": "continuous",
        "recurring_minutes": 360,
        "active_window_start": "",
        "active_window_end": "",
        "end_condition": "never",
        "end_until": "",
        "end_target_count": 0,
        "note": "",
    }


def _decode_active_user_collect_config_row(row: dict | None) -> dict:
    item = _default_active_user_collect_config()
    if not row:
        return item
    item.update(row)
    for key in ("exclude_bots", "require_username", "exclude_premium", "only_premium", "exclude_existing_customers", "dedupe_pool"):
        item[key] = bool(item.get(key))
    for key in ("lookback_hours", "min_messages", "sampled_messages_per_user", "max_users_per_group_per_run", "max_users_total", "recurring_minutes", "end_target_count"):
        item[key] = int(item.get(key) or 0)
    return item


async def _fetch_active_user_collect_configs(db: aiosqlite.Connection, task_ids: list[int]) -> dict[int, dict]:
    if not task_ids:
        return {}
    placeholders = ",".join("?" for _ in task_ids)
    cursor = await db.execute(f"SELECT * FROM active_user_collect_task_configs WHERE task_id IN ({placeholders})", task_ids)
    rows = await cursor.fetchall()
    await cursor.close()
    return {int(row["task_id"]): _decode_active_user_collect_config_row(dict(row)) for row in rows}


def _bool_int(value: object, default: bool = False) -> int:
    if isinstance(value, bool):
        return 1 if value else 0
    if value is None:
        return 1 if default else 0
    if isinstance(value, (int, float)):
        return 1 if value else 0
    text = str(value).strip().lower()
    if text in {"1", "true", "yes", "on", "是"}:
        return 1
    if text in {"0", "false", "no", "off", "否"}:
        return 0
    return 1 if default else 0


def _bounded_int(value: object, default: int, minimum: int, maximum: int | None = None) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        number = default
    number = max(minimum, number)
    if maximum is not None:
        number = min(maximum, number)
    return number


def _enum_text(value: object, allowed: set[str], default: str) -> str:
    text = str(value or "").strip()
    return text if text in allowed else default


def _split_templates(value: object) -> list[str]:
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    return [item.strip() for item in str(value or "").splitlines() if item.strip()]


def _normalize_group_message_config_payload(payload: dict) -> dict:
    raw = payload.get("group_message_config") or payload.get("group_send_config") or {}
    if not isinstance(raw, dict):
        raw = {}
    templates = _split_templates(raw.get("templates") or payload.get("first_reply_templates") or "")
    attachment_json = raw.get("attachment") if "attachment" in raw else raw.get("attachment_json", {})
    if not isinstance(attachment_json, str):
        attachment_json = json.dumps(attachment_json or {}, ensure_ascii=True)
    return {
        "template_mode": _enum_text(raw.get("template_mode"), {"rotation", "ai"}, "rotation"),
        "templates": json.dumps(templates, ensure_ascii=True),
        "ai_prompt": str(raw.get("ai_prompt") or "").strip(),
        "enable_dm_reply": _bool_int(raw.get("enable_dm_reply"), False),
        "dm_reply_mode": _enum_text(raw.get("dm_reply_mode"), {"manual", "ai"}, "manual"),
        "ai_knowledge_base_source": _enum_text(raw.get("ai_knowledge_base_source"), {"default", "select", "custom"}, "default"),
        "ai_knowledge_base_id": _bounded_int(raw.get("ai_knowledge_base_id"), 0, 0) or None,
        "ai_knowledge_base": str(raw.get("ai_knowledge_base") or "").strip(),
        "ai_followup_auto_handoff_keywords": str(raw.get("ai_followup_auto_handoff_keywords") or "").strip(),
        "ai_followup_safety_mode": _enum_text(raw.get("ai_followup_safety_mode"), {"strict", "balanced", "creative"}, "balanced"),
        "schedule_mode": _enum_text(raw.get("schedule_mode"), {"immediate", "scheduled", "recurring"}, "immediate"),
        "scheduled_at": str(raw.get("scheduled_at") or "").strip(),
        "recurring_type": _enum_text(raw.get("recurring_type"), {"daily", "weekly"}, "daily"),
        "recurring_minutes": _bounded_int(raw.get("recurring_minutes"), 60, 1),
        "active_window_start": str(raw.get("active_window_start") or "09:00").strip() or "09:00",
        "active_window_end": str(raw.get("active_window_end") or "22:00").strip() or "22:00",
        "end_condition": _enum_text(raw.get("end_condition"), {"never", "until", "rounds"}, "never"),
        "end_until": str(raw.get("end_until") or "").strip(),
        "end_rounds": _bounded_int(raw.get("end_rounds"), 1, 1),
        "messages_per_group": _bounded_int(raw.get("messages_per_group"), 1, 1, 5),
        "intra_group_interval": _bounded_int(raw.get("intra_group_interval") or raw.get("intra_group_interval_seconds"), 60, 10),
        "dedupe_per_group": _bool_int(raw.get("dedupe_per_group"), True),
        "retry_max": _bounded_int(raw.get("retry_max"), 2, 0, 10),
        "retry_interval": _bounded_int(raw.get("retry_interval") or raw.get("retry_interval_seconds"), 60, 10),
        "floodwait_strategy": _enum_text(raw.get("floodwait_strategy"), {"respect", "skip", "pause_task"}, "respect"),
        "not_in_group_strategy": _enum_text(raw.get("not_in_group_strategy"), {"auto_join", "skip", "fail"}, "auto_join"),
        "consecutive_fail_threshold": _bounded_int(raw.get("consecutive_fail_threshold"), 3, 1),
        "assign_strategy": _enum_text(raw.get("assign_strategy"), {"even", "round_robin", "random", "manual"}, "even"),
        "allow_multi_account": _bool_int(raw.get("allow_multi_account"), False),
        "offline_strategy": _enum_text(raw.get("offline_strategy"), {"pause_group", "failover"}, "pause_group"),
        "note": str(raw.get("note") or payload.get("description") or "").strip(),
        "attachment_json": attachment_json,
    }


def _decode_group_message_config_row(row: dict | None) -> dict:
    if not row:
        return _normalize_group_message_config_payload({"group_message_config": {}})
    item = dict(row)
    item["templates"] = _json_load_list(item.get("templates"))
    item["attachment"] = _json_load_dict(item.get("attachment_json"))
    item["dedupe_per_group"] = bool(item.get("dedupe_per_group"))
    item["allow_multi_account"] = bool(item.get("allow_multi_account"))
    item["enable_dm_reply"] = bool(item.get("enable_dm_reply"))
    item["ai_knowledge_base_id"] = int(item.get("ai_knowledge_base_id") or 0) or None
    return item


async def fetch_group_message_config(task_id: int) -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT * FROM group_message_task_configs WHERE task_id = ?", (task_id,))
        row = await cursor.fetchone()
        await cursor.close()
    return _decode_group_message_config_row(dict(row) if row else None)


async def _fetch_group_message_configs(db: aiosqlite.Connection, task_ids: list[int]) -> dict[int, dict]:
    if not task_ids:
        return {}
    placeholders = ",".join("?" for _ in task_ids)
    cursor = await db.execute(f"SELECT * FROM group_message_task_configs WHERE task_id IN ({placeholders})", task_ids)
    rows = await cursor.fetchall()
    await cursor.close()
    return {int(row["task_id"]): _decode_group_message_config_row(dict(row)) for row in rows}


async def _fetch_group_message_stats(db: aiosqlite.Connection, task_ids: list[int]) -> dict[int, dict]:
    if not task_ids:
        return {}
    placeholders = ",".join("?" for _ in task_ids)
    cursor = await db.execute(
        f"""
        SELECT task_id,
               COUNT(*) AS send_total,
               SUM(CASE WHEN status = 'sent' THEN 1 ELSE 0 END) AS send_success_count,
               SUM(CASE WHEN status = 'failed' THEN 1 ELSE 0 END) AS send_failed_count,
               SUM(CASE WHEN status = 'skipped' THEN 1 ELSE 0 END) AS send_skipped_count,
               SUM(CASE WHEN status IN ('pending', 'sending') THEN 1 ELSE 0 END) AS send_pending_count
        FROM group_message_send_records
        WHERE task_id IN ({placeholders})
        GROUP BY task_id
        """,
        task_ids,
    )
    rows = await cursor.fetchall()
    await cursor.close()
    return {int(row["task_id"]): dict(row) for row in rows}


async def _upsert_group_message_config(db: aiosqlite.Connection, task_id: int, payload: dict) -> None:
    config = _normalize_group_message_config_payload(payload)
    await db.execute(
        """
        INSERT INTO group_message_task_configs(
            task_id, template_mode, templates, ai_prompt, schedule_mode, scheduled_at, recurring_type, recurring_minutes,
            active_window_start, active_window_end, end_condition, end_until, end_rounds, messages_per_group,
            intra_group_interval, dedupe_per_group, retry_max, retry_interval, floodwait_strategy, not_in_group_strategy,
            consecutive_fail_threshold, assign_strategy, allow_multi_account, offline_strategy, enable_dm_reply, dm_reply_mode,
            ai_knowledge_base_source, ai_knowledge_base_id, ai_knowledge_base, ai_followup_auto_handoff_keywords, ai_followup_safety_mode,
            note, attachment_json, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
        ON CONFLICT(task_id) DO UPDATE SET
            template_mode = excluded.template_mode,
            templates = excluded.templates,
            ai_prompt = excluded.ai_prompt,
            schedule_mode = excluded.schedule_mode,
            scheduled_at = excluded.scheduled_at,
            recurring_type = excluded.recurring_type,
            recurring_minutes = excluded.recurring_minutes,
            active_window_start = excluded.active_window_start,
            active_window_end = excluded.active_window_end,
            end_condition = excluded.end_condition,
            end_until = excluded.end_until,
            end_rounds = excluded.end_rounds,
            messages_per_group = excluded.messages_per_group,
            intra_group_interval = excluded.intra_group_interval,
            dedupe_per_group = excluded.dedupe_per_group,
            retry_max = excluded.retry_max,
            retry_interval = excluded.retry_interval,
            floodwait_strategy = excluded.floodwait_strategy,
            not_in_group_strategy = excluded.not_in_group_strategy,
            consecutive_fail_threshold = excluded.consecutive_fail_threshold,
            assign_strategy = excluded.assign_strategy,
            allow_multi_account = excluded.allow_multi_account,
            offline_strategy = excluded.offline_strategy,
            enable_dm_reply = excluded.enable_dm_reply,
            dm_reply_mode = excluded.dm_reply_mode,
            ai_knowledge_base_source = excluded.ai_knowledge_base_source,
            ai_knowledge_base_id = excluded.ai_knowledge_base_id,
            ai_knowledge_base = excluded.ai_knowledge_base,
            ai_followup_auto_handoff_keywords = excluded.ai_followup_auto_handoff_keywords,
            ai_followup_safety_mode = excluded.ai_followup_safety_mode,
            note = excluded.note,
            attachment_json = excluded.attachment_json,
            updated_at = CURRENT_TIMESTAMP
        """,
        (
            task_id,
            config["template_mode"],
            config["templates"],
            config["ai_prompt"],
            config["schedule_mode"],
            config["scheduled_at"],
            config["recurring_type"],
            config["recurring_minutes"],
            config["active_window_start"],
            config["active_window_end"],
            config["end_condition"],
            config["end_until"],
            config["end_rounds"],
            config["messages_per_group"],
            config["intra_group_interval"],
            config["dedupe_per_group"],
            config["retry_max"],
            config["retry_interval"],
            config["floodwait_strategy"],
            config["not_in_group_strategy"],
            config["consecutive_fail_threshold"],
            config["assign_strategy"],
            config["allow_multi_account"],
            config["offline_strategy"],
            config["enable_dm_reply"],
            config["dm_reply_mode"],
            config["ai_knowledge_base_source"],
            config["ai_knowledge_base_id"],
            config["ai_knowledge_base"],
            config["ai_followup_auto_handoff_keywords"],
            config["ai_followup_safety_mode"],
            config["note"],
            config["attachment_json"],
        ),
    )


def _task_payload(payload: dict) -> tuple[str, str, str, int, int, int, int, str, str, str, int, int, int, str, int | None, str, str, str, int, str, int, str, str, str, str, str]:
    raw_task_groups = payload.get("task_groups") or []
    task_groups: list[dict] = []
    for item in raw_task_groups:
        if not isinstance(item, dict):
            continue
        group_link = str(item.get("group_link") or "").strip()
        if not group_link:
            continue
        group_name = str(item.get("group_name") or "").strip()
        member_count = int(item.get("member_count") or 0)
        group_account_ids = []
        for account_id in item.get("account_ids") or []:
            try:
                group_account_ids.append(int(account_id))
            except (TypeError, ValueError):
                continue
        group_payload = {
            "group_link": group_link,
            "group_name": group_name,
            "member_count": member_count,
            "account_ids": group_account_ids,
        }
        monitor_status = str(item.get("monitor_status") or "").strip()
        if monitor_status:
            group_payload["monitor_status"] = monitor_status
        monitor_pause_reason = str(item.get("monitor_pause_reason") or "").strip()
        if monitor_pause_reason:
            group_payload["monitor_pause_reason"] = monitor_pause_reason
        monitor_paused_at = str(item.get("monitor_paused_at") or "").strip()
        if monitor_paused_at:
            group_payload["monitor_paused_at"] = monitor_paused_at
        assigned_account_id = item.get("assigned_account_id")
        if assigned_account_id:
            try:
                group_payload["assigned_account_id"] = int(assigned_account_id)
            except (TypeError, ValueError):
                pass
        task_groups.append(group_payload)
    group_links = [item["group_link"] for item in task_groups]
    account_ids = {account_id for item in task_groups for account_id in item.get("account_ids", [])}
    for account_id in payload.get("account_ids") or []:
        try:
            account_ids.add(int(account_id))
        except (TypeError, ValueError):
            continue
    for item in task_groups:
        assigned_account_id = item.get("assigned_account_id")
        if assigned_account_id:
            account_ids.add(int(assigned_account_id))
    poll_interval = max(3, min(60, int(payload.get("poll_interval_seconds") or 5)))
    daily_user_trigger_limit = max(0, int(payload.get("daily_user_trigger_limit") or 0))
    return (
        str(payload.get("name") or "").strip(),
        str(payload.get("category") or "monitor").strip() or "monitor",
        str(payload.get("behavior_mode") or "dm").strip() or "dm",
        daily_user_trigger_limit,
        1 if payload.get("monitor_collect_group_links") else 0,
        1 if payload.get("skip_join_monitor") else 0,
        poll_interval,
        str(payload.get("description") or "").strip(),
        str(payload.get("keywords") or "").strip(),
        str(payload.get("first_reply_templates") or "").strip(),
        1 if payload.get("forward_as_original") else 0,
        1 if payload.get("ai_prompt_enabled") else 0,
        1 if payload.get("ai_followup_enabled", True) else 0,
        _enum_text(payload.get("ai_knowledge_base_source"), {"default", "select", "custom"}, "default"),
        _bounded_int(payload.get("ai_knowledge_base_id"), 0, 0) or None,
        str(payload.get("ai_knowledge_base") or "").strip(),
        str(payload.get("ai_followup_auto_handoff_keywords") or "").strip(),
        _enum_text(payload.get("ai_followup_safety_mode"), {"strict", "balanced", "creative"}, "balanced"),
        1 if payload.get("ai_intent_enabled") else 0,
        str(payload.get("ai_intent_prompt") or "").strip(),
        str(payload.get("ai_intent_match_action") or "skip").strip() or "skip",
        1 if payload.get("forward_append_context") else 0,
        json.dumps(task_groups, ensure_ascii=True),
        json.dumps(group_links, ensure_ascii=True),
        json.dumps(sorted(account_ids), ensure_ascii=True),
        str(payload.get("status") or "draft").strip() or "draft",
    )


async def _insert_auto_tg_resource_candidates(candidates: dict[str, dict]) -> int:
    if not candidates:
        return 0
    links = list(candidates.keys())
    placeholders = ",".join("?" for _ in links)
    inserted = 0
    try:
        async with aiosqlite.connect(DB_PATH) as db:
            cursor = await db.execute(f"SELECT link FROM tg_resources WHERE link IN ({placeholders})", links)
            rows = await cursor.fetchall()
            await cursor.close()
            existing = {str(row[0]) for row in rows}
            new_links = [link for link in links if link not in existing]
            if not new_links:
                return 0
            system_category_id = await _get_tg_resource_system_category_id(db)
            for link in new_links:
                item = candidates[link]
                display_link = str(item.get("display_link") or item.get("link") or link).strip()
                is_private = 1 if _extract_group_invite_hash(display_link) else 0
                try:
                    cursor = await db.execute(
                        """
                        INSERT INTO tg_resources(kind, link, display_link, title, language, category_id, tags, note, source, is_private)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        ("", link, display_link, str(item.get("title") or "").strip(), "", system_category_id, "[]", "", "auto_from_task", is_private),
                    )
                    inserted += cursor.rowcount if cursor.rowcount > 0 else 0
                    await cursor.close()
                except aiosqlite.IntegrityError:
                    continue
            await db.commit()
    except Exception:
        # Auto-ingest must never break task save or message processing.
        return 0
    return inserted


async def auto_ingest_task_message_group_links(raw_links: list[str]) -> int:
    candidates: dict[str, dict] = {}
    for raw_link in raw_links:
        link_text = str(raw_link or "").strip()
        if not link_text:
            continue
        normalized = _normalize_group_link(link_text)
        if not normalized:
            continue
        candidates.setdefault(normalized, {
            "link": normalized,
            "display_link": link_text,
            "title": _infer_group_name_from_link(link_text),
        })
    return await _insert_auto_tg_resource_candidates(candidates)


async def _auto_ingest_task_resources(payload: dict) -> None:
    """After a task is saved, insert any of its group/channel links that are not yet in tg_resources.
    Newly inserted rows are placed into the system category "来自任务" with source=auto_from_task.
    Existing rows are left untouched (skip strategy).
    """
    candidates: dict[str, dict] = {}
    raw_groups = payload.get("task_groups") or []
    if isinstance(raw_groups, list):
        for group in raw_groups:
            if not isinstance(group, dict):
                continue
            raw_link = str(group.get("group_link") or "").strip()
            if not raw_link:
                continue
            normalized = _normalize_group_link(raw_link)
            if not normalized:
                continue
            candidates.setdefault(normalized, {
                "link": normalized,
                "display_link": raw_link,
                "title": str(group.get("group_name") or "").strip(),
            })
    raw_links = payload.get("group_links") or []
    if isinstance(raw_links, list):
        for raw_link in raw_links:
            link_text = str(raw_link or "").strip()
            if not link_text:
                continue
            normalized = _normalize_group_link(link_text)
            if not normalized:
                continue
            candidates.setdefault(normalized, {
                "link": normalized,
                "display_link": link_text,
                "title": "",
            })
    if not candidates:
        return
    await _insert_auto_tg_resource_candidates(candidates)


async def create_task(payload: dict) -> dict:
    values = _task_payload(payload)
    if not values[0]:
        return {"ok": False, "message": "Task name is required"}
    license_block = await check_can_create_task()
    if license_block:
        return license_block
    license_block = await check_task_payload(payload)
    if license_block:
        return license_block
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            """
            INSERT INTO tasks(name, category, behavior_mode, daily_user_trigger_limit, monitor_collect_group_links, skip_join_monitor, poll_interval_seconds, description, keywords, first_reply_templates,
                               forward_as_original, ai_prompt_enabled, ai_followup_enabled, ai_knowledge_base_source, ai_knowledge_base_id, ai_knowledge_base, ai_followup_auto_handoff_keywords, ai_followup_safety_mode, ai_intent_enabled, ai_intent_prompt, ai_intent_match_action, forward_append_context, task_groups, group_links, account_ids, status)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            values,
        )
        await _append_event_log(
            db,
            level="info",
            event_type="task_saved",
            message=f"任务已创建: {values[0]}",
            details={"task_id": cursor.lastrowid, "status": values[-1], "category": values[1], "behavior_mode": values[2]},
        )
        task_id = int(cursor.lastrowid)
        if values[1] == "group_message":
            await _upsert_group_message_config(db, task_id, payload)
        elif values[1] == "active_user_collect":
            config = payload.get("active_user_collect_config") or {}
            await _upsert_active_user_collect_config(db, task_id, config)
        await db.commit()
        await cursor.close()
    await _auto_ingest_task_resources(payload)
    return {"ok": True, "id": task_id}


async def update_task(task_id: int, payload: dict) -> dict:
    values = _task_payload(payload)
    if not values[0]:
        return {"ok": False, "message": "Task name is required"}
    license_block = await check_task_payload(payload)
    if license_block:
        return license_block
    async with aiosqlite.connect(DB_PATH) as db:
        status_cursor = await db.execute("SELECT status FROM tasks WHERE id = ?", (task_id,))
        status_row = await status_cursor.fetchone()
        await status_cursor.close()
        if not status_row:
            return {"ok": False, "message": "Task not found"}
        current_status = str(status_row[0] or "draft").strip() or "draft"
        cursor = await db.execute(
            """
            UPDATE tasks
            SET name = ?, category = ?, behavior_mode = ?, daily_user_trigger_limit = ?, monitor_collect_group_links = ?, skip_join_monitor = ?, poll_interval_seconds = ?, description = ?, keywords = ?, first_reply_templates = ?,
                forward_as_original = ?, ai_prompt_enabled = ?, ai_followup_enabled = ?, ai_knowledge_base_source = ?, ai_knowledge_base_id = ?, ai_knowledge_base = ?, ai_followup_auto_handoff_keywords = ?, ai_followup_safety_mode = ?, ai_intent_enabled = ?, ai_intent_prompt = ?, ai_intent_match_action = ?, forward_append_context = ?, task_groups = ?, group_links = ?, account_ids = ?, updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (*values[:-1], task_id),
        )
        updated = cursor.rowcount
        await cursor.close()
        if updated:
            if values[1] == "group_message":
                await _upsert_group_message_config(db, task_id, payload)
            elif values[1] == "active_user_collect":
                config = payload.get("active_user_collect_config") or {}
                await _upsert_active_user_collect_config(db, task_id, config)
            else:
                await db.execute("DELETE FROM group_message_task_configs WHERE task_id = ?", (task_id,))
                await db.execute("DELETE FROM active_user_collect_task_configs WHERE task_id = ?", (task_id,))
            await _append_event_log(
                db,
                level="info",
                event_type="task_saved",
                message=f"任务已更新: {values[0]}",
                details={"task_id": task_id, "status": current_status, "category": values[1], "behavior_mode": values[2]},
            )
        await db.commit()
    if updated:
        await _auto_ingest_task_resources(payload)
    return {"ok": updated > 0, "updated": updated}


async def delete_task(task_id: int) -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        task_cursor = await db.execute("SELECT name FROM tasks WHERE id = ?", (task_id,))
        task_row = await task_cursor.fetchone()
        await task_cursor.close()
        await db.execute("DELETE FROM dm_queue WHERE conversation_id IN (SELECT id FROM conversations WHERE task_id = ?)", (task_id,))
        await db.execute(
            "DELETE FROM conversation_messages WHERE conversation_id IN (SELECT id FROM conversations WHERE task_id = ?)",
            (task_id,),
        )
        await db.execute("DELETE FROM conversations WHERE task_id = ?", (task_id,))
        await db.execute("DELETE FROM processed_group_messages WHERE task_id = ?", (task_id,))
        await db.execute("DELETE FROM task_user_daily_triggers WHERE task_id = ?", (task_id,))
        await db.execute("DELETE FROM task_user_daily_trigger_events WHERE task_id = ?", (task_id,))
        await db.execute("DELETE FROM forwarded_group_messages WHERE task_id = ?", (task_id,))
        await db.execute("DELETE FROM group_message_task_configs WHERE task_id = ?", (task_id,))
        await db.execute("DELETE FROM group_message_send_records WHERE task_id = ?", (task_id,))
        await db.execute("DELETE FROM task_runtime_bindings WHERE task_id = ?", (task_id,))
        await db.execute("DELETE FROM forward_records WHERE task_id = ?", (task_id,))
        cursor = await db.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
        deleted = cursor.rowcount
        await cursor.close()
        if deleted:
            await _append_event_log(
                db,
                level="info",
                event_type="task_deleted",
                message=f"任务已删除: {str(task_row[0]) if task_row else task_id}",
                details={"task_id": task_id},
            )
        await db.commit()
    return {"ok": deleted > 0, "deleted": deleted}


async def fetch_conversations() -> list[dict]:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            """
            SELECT c.id, c.task_id, t.name AS task_name, c.target_display_name, c.status, c.reason, c.updated_at,
                   c.hit_keyword, c.source_group_link, c.reply_mode, c.notifications_enabled,
                   c.account_id, a.phone AS account_phone, a.display_name AS account_display_name,
                   (
                     SELECT json_extract(value, '$.group_name')
                     FROM json_each(t.task_groups)
                     WHERE json_extract(value, '$.group_link') = c.source_group_link
                     LIMIT 1
                   ) AS source_group_name
            FROM conversations c
            LEFT JOIN tasks t ON t.id = c.task_id
            LEFT JOIN accounts a ON a.id = c.account_id
            WHERE c.status != 'pending_first_reply'
              AND NOT (
                c.status = 'exception'
                AND EXISTS (
                  SELECT 1 FROM dm_queue q
                  WHERE q.conversation_id = c.id
                    AND q.kind = 'first_reply'
                    AND q.status IN ('failed', 'blocked')
                )
                AND NOT EXISTS (
                  SELECT 1 FROM dm_queue q2
                  WHERE q2.conversation_id = c.id
                    AND q2.status = 'sent'
                )
              )
            ORDER BY c.id DESC
            """
        )
        rows = await cursor.fetchall()
        await cursor.close()
    items = [dict(row) for row in rows]
    for item in items:
        item["notifications_enabled"] = bool(item.get("notifications_enabled", 1))
    return items


async def fetch_conversation_messages(conversation_id: int) -> list[dict]:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            """
            SELECT id, conversation_id, role, text, created_at
            FROM conversation_messages
            WHERE conversation_id = ?
            ORDER BY id ASC
            """,
            (conversation_id,),
        )
        rows = await cursor.fetchall()
        await cursor.close()
    return [dict(row) for row in rows]


async def send_conversation_message(conversation_id: int, text: str) -> dict:
    message = text.strip()
    if not message:
        return {"ok": False, "message": "Message is required"}
    from app.task_runtime import get_task_runtime_manager

    return await get_task_runtime_manager().send_manual_message(conversation_id, message)


async def set_conversation_status(conversation_id: int, status: str) -> dict:
    normalized = status.strip() or "waiting"
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            "UPDATE conversations SET status = ?, reply_mode = CASE WHEN ? IN ('ai', 'manual') THEN ? ELSE reply_mode END, reason = CASE WHEN ? = 'manual' THEN '等待人工回复' WHEN ? = 'ai' THEN 'AI 接管中' WHEN ? = 'completed' THEN '会话已完成' WHEN ? = 'exception' THEN '会话异常' ELSE reason END, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (normalized, normalized, normalized, normalized, normalized, normalized, normalized, conversation_id),
        )
        updated = cursor.rowcount
        await cursor.close()
        await db.execute(
            "INSERT INTO conversation_messages(conversation_id, role, text) VALUES (?, 'system', ?)",
            (conversation_id, f"状态切换为 {normalized}"),
        )
        if updated:
            await _append_event_log(
                db,
                level="info",
                event_type="conversation_status_changed",
                message=f"会话状态切换为 {normalized}",
                details={"conversation_id": conversation_id, "status": normalized},
            )
        await db.commit()
    return {"ok": updated > 0, "status": normalized}


async def set_conversation_notifications_enabled(conversation_id: int, enabled: bool) -> dict:
    from app.task_runtime import get_task_runtime_manager

    normalized = 1 if enabled else 0
    manager = get_task_runtime_manager()
    try:
        runtime_result = await (manager.ensure_conversation_notifications(conversation_id) if enabled else manager.release_conversation_notifications(conversation_id))
    except Exception as exc:  # noqa: BLE001
        async with aiosqlite.connect(DB_PATH) as db:
            await _append_event_log(
                db,
                level="error",
                event_type="conversation_notifications_change_failed",
                message=f"会话 {conversation_id} {'开启' if enabled else '关闭'}接收消息失败: {exc}",
                details={"conversation_id": conversation_id, "enabled": bool(enabled), "error": str(exc), "error_type": type(exc).__name__},
            )
            await db.commit()
        return {"ok": False, "enabled": not bool(enabled), "message": str(exc) or ("开启接收失败" if enabled else "关闭接收失败")}
    if not runtime_result.get("ok"):
        return {"ok": False, "enabled": not bool(enabled), "message": str(runtime_result.get("message") or ("开启接收失败" if enabled else "关闭接收失败"))}
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            "UPDATE conversations SET notifications_enabled = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (normalized, conversation_id),
        )
        updated = cursor.rowcount
        await cursor.close()
        if updated:
            status_text = "开启" if normalized else "关闭"
            await db.execute(
                "INSERT INTO conversation_messages(conversation_id, role, text) VALUES (?, 'system', ?)",
                (conversation_id, f"接收消息已{status_text}" if normalized else f"接收消息已{status_text}"),
            )
            await _append_event_log(
                db,
                level="info",
                event_type="conversation_notifications_changed",
                message=f"会话接收消息已{status_text}",
                details={"conversation_id": conversation_id, "enabled": bool(normalized), "runtime_message": runtime_result.get("message") or "", "account_id": runtime_result.get("account_id")},
            )
        await db.commit()
    return {"ok": updated > 0, "enabled": bool(normalized), "message": str(runtime_result.get("message") or ("接收消息已开启" if enabled else "接收消息已关闭")), "account_id": runtime_result.get("account_id"), "kept_online": runtime_result.get("kept_online")}


async def delete_conversation(conversation_id: int) -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        row_cursor = await db.execute("SELECT target_display_name FROM conversations WHERE id = ?", (conversation_id,))
        row = await row_cursor.fetchone()
        await row_cursor.close()
        await db.execute("DELETE FROM dm_queue WHERE conversation_id = ?", (conversation_id,))
        await db.execute("DELETE FROM conversation_messages WHERE conversation_id = ?", (conversation_id,))
        cursor = await db.execute("DELETE FROM conversations WHERE id = ?", (conversation_id,))
        deleted = cursor.rowcount
        await cursor.close()
        if deleted:
            await _append_event_log(
                db,
                level="info",
                event_type="conversation_deleted",
                message=f"会话已删除: {str(row[0]) if row else conversation_id}",
                details={"conversation_id": conversation_id},
            )
        await db.commit()
    return {"ok": deleted > 0, "deleted": deleted}


async def fetch_forward_records() -> list[dict]:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            """
            SELECT f.id, f.task_id, t.name AS task_name, f.group_name, f.group_link, f.keyword, f.target_name, f.status, f.error_message, f.updated_at
            FROM forward_records f
            LEFT JOIN tasks t ON t.id = f.task_id
            ORDER BY f.id DESC
            """
        )
        rows = await cursor.fetchall()
        await cursor.close()
    items = [dict(row) for row in rows]
    for item in items:
        if str(item.get("status") or "").strip() == "forwarded":
            item["error_message"] = ""
    return items


async def fetch_group_message_records(task_id: int | None = None) -> list[dict]:
    clauses: list[str] = []
    params: list[object] = []
    if task_id:
        clauses.append("r.task_id = ?")
        params.append(int(task_id))
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            f"""
            SELECT r.id, r.task_id, t.name AS task_name, r.account_id, a.phone AS account_phone,
                   a.display_name AS account_display_name, r.group_name, r.group_link, r.message_text,
                   r.status, r.attempt_count, r.error_message, r.tg_message_id, r.round_index,
                   r.message_index, r.scheduled_at, r.sent_at, r.created_at, r.updated_at
            FROM group_message_send_records r
            LEFT JOIN tasks t ON t.id = r.task_id
            LEFT JOIN accounts a ON a.id = r.account_id
            {where}
            ORDER BY r.id DESC
            """,
            params,
        )
        rows = await cursor.fetchall()
        await cursor.close()
    items = [dict(row) for row in rows]
    for item in items:
        item["time"] = item.get("sent_at") or item.get("updated_at") or item.get("scheduled_at") or ""
        item["reason"] = item.get("tg_message_id") if item.get("status") == "sent" else item.get("error_message") or ""
    return items


async def retry_group_message_record(record_id: int) -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            """
            UPDATE group_message_send_records
            SET status = 'pending', error_message = '', scheduled_at = CURRENT_TIMESTAMP, updated_at = CURRENT_TIMESTAMP
            WHERE id = ? AND status IN ('failed', 'skipped')
            """,
            (record_id,),
        )
        updated = cursor.rowcount
        await cursor.close()
        if updated:
            await _append_event_log(db, level="info", event_type="group_message_record_retry", message=f"群发记录 {record_id} 已重新排队", details={"record_id": record_id})
        await db.commit()
    return {"ok": updated > 0, "updated": updated}


async def retry_group_message_failed_records(task_id: int) -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            """
            UPDATE group_message_send_records
            SET status = 'pending', error_message = '', scheduled_at = CURRENT_TIMESTAMP, updated_at = CURRENT_TIMESTAMP
            WHERE task_id = ? AND status IN ('failed', 'skipped')
            """,
            (task_id,),
        )
        updated = cursor.rowcount
        await cursor.close()
        if updated:
            await _append_event_log(db, level="info", event_type="group_message_failed_records_retry", message=f"任务 {task_id} 的失败群发记录已重新排队", details={"task_id": task_id, "updated": updated})
        await db.commit()
    return {"ok": updated > 0, "updated": updated}


def _normalize_group_link(value: str) -> str:
    text = value.strip().lower()
    text = re.sub(r"^https?://", "", text)
    for prefix in ("t.me/", "telegram.me/"):
        if text.startswith(prefix):
            text = text[len(prefix):]
            break
    return text.lstrip("@/").rstrip("/")


def extract_tg_group_links(text: str) -> list[str]:
    links: list[str] = []
    seen: set[str] = set()
    for match in TG_GROUP_LINK_RE.finditer(text or ""):
        raw_link = match.group(0).strip().rstrip(".,;:!?，。！？、)）]】}")
        normalized = _normalize_group_link(raw_link)
        first_segment = normalized.split("/", 1)[0].lstrip("+").lower()
        if first_segment in TG_LINK_RESERVED_NAMES:
            continue
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        links.append(raw_link)
    return links


def _infer_group_name_from_link(raw_link: str) -> str:
    cleaned = _normalize_group_link(raw_link)
    return cleaned or "未命名群"


def _infer_group_username(raw_link: str) -> str:
    normalized = _normalize_group_link(raw_link)
    invite_hash = _extract_group_invite_hash(raw_link)
    if not normalized or invite_hash:
        return ""
    return normalized.split("/", 1)[0].strip()


def _extract_group_invite_hash(raw_link: str) -> str:
    value = (raw_link or "").strip()
    if "+" in value:
        return value.rsplit("+", 1)[-1].strip("/")
    marker = "joinchat/"
    if marker in value:
        return value.split(marker, 1)[-1].strip("/")
    return ""


def _parse_group_member_count(text: str) -> int:
    # 先去掉千分位逗号；再去掉数字之间的各类空白（普通空格、NBSP \u00A0、窄空格 \u202F、薄空格 \u2009）
    # Telegram 公开预览页上常用空格作千位分隔符，例如 "8 945 subscribers"，
    # 不规范化会导致 8945 被误识别为 945。
    normalized = (text or "").replace(",", "")
    normalized = re.sub(r"(?<=\d)[\s\u00A0\u202F\u2009](?=\d)", "", normalized)
    patterns = [
        r"([0-9]+(?:\.[0-9]+)?)([KkMm万]?)\s*(?:members|subscribers|订阅者|成员|位成员)",
        r"(?:members|subscribers|订阅者|成员|位成员)\D{0,8}([0-9]+(?:\.[0-9]+)?)([KkMm万]?)",
    ]
    for pattern in patterns:
        match = re.search(pattern, normalized, re.IGNORECASE)
        if not match:
            continue
        value = float(match.group(1))
        unit = match.group(2).lower()
        if unit == "k":
            value *= 1000
        elif unit == "m":
            value *= 1000000
        elif unit == "万":
            value *= 10000
        return int(value)
    return 0


def _infer_tg_resource_kind_from_public_preview(text: str, extra_text: str, description: str, title: str) -> str:
    combined = " ".join([extra_text or "", description or "", title or ""])
    normalized = html.unescape(combined).lower()
    if re.search(r"\bsubscribers\b|订阅者", normalized):
        return "channel"
    if re.search(r"\bmembers\b|成员|位成员", normalized):
        return "group"
    if re.search(r"tgme_page_extra[^>]*>\s*[^<]*\bsubscribers\b", text or "", re.IGNORECASE):
        return "channel"
    if re.search(r"tgme_page_extra[^>]*>\s*[^<]*\bmembers\b", text or "", re.IGNORECASE):
        return "group"
    return "other"


async def _fetch_public_telegram_group_snapshot(raw_link: str, account_ids: set[int]) -> dict | None:
    target = (raw_link or "").strip()
    if not target:
        return None
    username = _infer_group_username(target)
    invite_hash = _extract_group_invite_hash(target)
    if invite_hash:
        url = f"https://t.me/+{invite_hash}"
    elif username:
        url = f"https://t.me/{username.lstrip('@')}"
    elif target.startswith("http://") or target.startswith("https://"):
        url = target
    else:
        return None

    text = ""
    last_error: Exception | None = None
    attempts = [None]
    for _ in attempts:
        try:
            text = await asyncio.to_thread(_download_public_preview_html, url)
            if text:
                break
        except Exception as exc:
            last_error = exc
            continue
    if not text:
        if last_error is not None:
            raise last_error
        return None

    title = _extract_html_meta(text, "og:title") or _extract_html_title(text)
    description = _extract_html_meta(text, "og:description") or ""
    title = html.unescape(re.sub(r"\s+", " ", title or "")).strip()
    description = html.unescape(re.sub(r"\s+", " ", description or "")).strip()
    if title.endswith(" Telegram"):
        title = title[: -len(" Telegram")].strip()
    extra_match = re.search(r'class=["\']tgme_page_extra["\'][^>]*>([^<]+)<', text, re.IGNORECASE)
    extra_text = html.unescape(extra_match.group(1)).strip() if extra_match else ""
    member_count = _parse_group_member_count(" ".join([extra_text, description, title]))
    if not title and member_count <= 0:
        return None
    kind = _infer_tg_resource_kind_from_public_preview(text, extra_text, description, title)
    return {
        "tg_group_id": target,
        "group_name": title or _infer_group_name_from_link(target),
        "group_username": username,
        "kind": kind,
        "member_count": member_count,
        "online_count": 0,
    }


def _download_public_preview_html(url: str) -> str:
    req = Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
            "Accept-Language": "en-US,en;q=0.9,zh-CN;q=0.8",
        },
    )
    try:
        response_context = _urlopen_with_trusted_certs(req, timeout=12)
    except URLError as exc:
        if not _is_certificate_verify_error(exc) or not _is_telegram_web_url(url):
            raise
        insecure_context = ssl._create_unverified_context()
        response_context = urlopen(req, timeout=12, context=insecure_context)
    with response_context as response:
        raw = response.read()
        charset = ""
        content_type = ""
        try:
            content_type = response.headers.get_content_charset() or ""
        except Exception:
            content_type = ""
        charset = (content_type or "utf-8").strip() or "utf-8"
        return raw.decode(charset, errors="replace")


def _extract_html_meta(text: str, property_name: str) -> str:
    patterns = [
        rf'<meta[^>]+property=["\']{re.escape(property_name)}["\'][^>]+content=["\']([^"\']*)["\']',
        rf'<meta[^>]+content=["\']([^"\']*)["\'][^>]+property=["\']{re.escape(property_name)}["\']',
    ]
    for pattern in patterns:
        match = re.search(pattern, text or "", re.IGNORECASE)
        if match:
            return match.group(1)
    return ""


def _extract_html_title(text: str) -> str:
    match = re.search(r"<title[^>]*>(.*?)</title>", text or "", re.IGNORECASE | re.DOTALL)
    return match.group(1) if match else ""


def _banned_rights_are_active(rights: object) -> bool:
    until_date = getattr(rights, "until_date", None)
    if isinstance(until_date, datetime):
        now = datetime.now(until_date.tzinfo) if until_date.tzinfo else datetime.now()
        return until_date > now
    return True


def _banned_rights_block_text(rights: object) -> bool:
    if not rights or not _banned_rights_are_active(rights):
        return False
    return bool(getattr(rights, "send_messages", False) or getattr(rights, "send_plain", False))


def _group_send_permission_from_entity(entity: object, full_chat: object | None = None) -> dict:
    slow_mode_seconds = int(getattr(full_chat, "slowmode_seconds", 0) or 0)
    if bool(getattr(entity, "broadcast", False)) and not bool(getattr(entity, "megagroup", False) or getattr(entity, "gigagroup", False)):
        return {"known": True, "can_send_messages": False, "send_permission_status": "channel", "slow_mode_seconds": slow_mode_seconds, "reason": "目标是频道，普通账号不能直接群内发言"}
    if _banned_rights_block_text(getattr(entity, "banned_rights", None)):
        return {"known": True, "can_send_messages": False, "send_permission_status": "muted", "slow_mode_seconds": slow_mode_seconds, "reason": "当前账号在该群被禁言"}
    if _banned_rights_block_text(getattr(entity, "default_banned_rights", None)):
        return {"known": True, "can_send_messages": False, "send_permission_status": "muted", "slow_mode_seconds": slow_mode_seconds, "reason": "该群默认禁止成员发言"}
    return {"known": True, "can_send_messages": True, "send_permission_status": "can_send", "slow_mode_seconds": slow_mode_seconds, "reason": ""}


def _availability_from_send_permission(permission: dict | None, *, fallback: str = "accessible") -> str:
    status = str((permission or {}).get("send_permission_status") or "").strip()
    if status == "can_send":
        return "can_send"
    if status == "muted":
        return "muted"
    if status == "channel":
        return "read_only"
    if _normalize_tg_resource_kind((permission or {}).get("kind")) == "channel":
        return "read_only"
    return fallback


async def mark_tg_resource_availability(raw_link: str, availability: str, *, reason: str = "", account_id: int | None = None) -> bool:
    """
    标记 tg_resources 表中某群的 availability（如 'muted' / 'paid_only' / 'not_found' 等）。
    用于在群发任务发送失败时，将群标记为不可用以便下次过滤。

    Args:
        raw_link: 原始群链接
        availability: 可用性标记值（参考 send_error_analyzer.AVAILABILITY_*）
        reason: 标记原因（写入 note 字段）
        account_id: 触发标记的账号 ID

    Returns:
        bool: 是否成功更新（False 表示资源库中没有该群记录）
    """
    if not raw_link or not availability:
        return False
    normalized_link = _normalize_group_link(raw_link)
    if not normalized_link:
        return False
    note_suffix = f"[自动标记: {reason[:200]}]" if reason else "[自动标记]"
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            """
            UPDATE tg_resources
            SET availability = ?,
                can_send_messages = CASE WHEN ? = 'can_send' THEN 1 ELSE 0 END,
                note = CASE
                    WHEN note = '' THEN ?
                    WHEN instr(note, ?) > 0 THEN note
                    ELSE note || ' ' || ?
                END,
                last_checked_at = CURRENT_TIMESTAMP,
                last_checked_by_account_id = COALESCE(?, last_checked_by_account_id),
                updated_at = CURRENT_TIMESTAMP
            WHERE link = ? OR display_link = ? OR lower(replace(replace(replace(display_link, 'https://t.me/', ''), 'http://t.me/', ''), '@', '')) = ?
            """,
            (
                availability,
                availability,
                note_suffix,
                note_suffix,
                note_suffix,
                account_id,
                normalized_link,
                raw_link,
                normalized_link,
            ),
        )
        rows_changed = cursor.rowcount or 0
        await cursor.close()
        await db.commit()
    return rows_changed > 0


async def _update_tg_resource_probe_status(db: aiosqlite.Connection, raw_link: str, snapshot: dict, account_id: int | None) -> None:
    normalized_link = _normalize_group_link(raw_link)
    availability = _availability_from_send_permission(snapshot)
    kind = _normalize_tg_resource_kind(snapshot.get("kind"))
    await db.execute(
        """
        UPDATE tg_resources
        SET title = COALESCE(NULLIF(?, ''), title), kind = COALESCE(NULLIF(?, ''), kind), member_count = ?, availability = ?, can_send_messages = ?, slow_mode_seconds = ?,
            last_checked_at = CURRENT_TIMESTAMP, last_checked_by_account_id = ?, updated_at = CURRENT_TIMESTAMP
        WHERE link = ? OR display_link = ? OR lower(replace(replace(replace(display_link, 'https://t.me/', ''), 'http://t.me/', ''), '@', '')) = ?
        """,
        (
            str(snapshot.get("group_name") or snapshot.get("title") or "").strip(),
            kind,
            int(snapshot.get("member_count") or 0),
            availability,
            0 if kind == "channel" else (1 if snapshot.get("can_send_messages") else 0),
            int(snapshot.get("slow_mode_seconds") or 0),
            account_id,
            normalized_link,
            raw_link,
            normalized_link,
        ),
    )


async def inspect_group_send_permission(client: object, raw_link: str) -> dict:
    from telethon.tl.functions.channels import GetFullChannelRequest
    from telethon.tl.functions.messages import GetFullChatRequest
    from telethon.tl.types import Channel
    from telethon.tl.types import Chat

    target = (raw_link or "").strip()
    if not target:
        return {"known": False, "can_send_messages": None, "send_permission_status": "unknown", "slow_mode_seconds": 0, "reason": "群链接为空"}
    try:
        entity = await client.get_entity(target)
    except Exception as exc:
        return {"known": False, "can_send_messages": None, "send_permission_status": "unknown", "slow_mode_seconds": 0, "reason": str(exc).strip() or type(exc).__name__}
    full_chat = None
    try:
        if isinstance(entity, Channel):
            full = await client(GetFullChannelRequest(entity))
            full_chat = getattr(full, "full_chat", None)
        elif isinstance(entity, Chat):
            full = await client(GetFullChatRequest(entity.id))
            full_chat = getattr(full, "full_chat", None)
    except Exception:
        full_chat = None
    return _group_send_permission_from_entity(entity, full_chat)


async def _fetch_telegram_group_snapshot(raw_link: str, account_ids: set[int]) -> dict | None:
    from telethon.tl.functions.channels import GetFullChannelRequest
    from telethon.tl.functions.messages import CheckChatInviteRequest
    from telethon.tl.functions.messages import GetFullChatRequest
    from telethon.tl.functions.messages import ImportChatInviteRequest
    from telethon.tl.types import Channel
    from telethon.tl.types import Chat

    target = (raw_link or "").strip()
    if not target:
        return None
    last_error: Exception | None = None
    for account_id in list(account_ids):
        client = TELEGRAM_CLIENTS.get(int(account_id))
        if client is None:
            result = await connect_account(int(account_id))
            if not result.get("ok"):
                continue
            client = TELEGRAM_CLIENTS.get(int(account_id))
        if not client:
            continue
        try:
            entity = None
            invite_hash = _extract_group_invite_hash(target)
            if not invite_hash:
                entity = await client.get_entity(target)
            else:
                try:
                    entity = await client.get_entity(target)
                except Exception:
                    invite = await client(CheckChatInviteRequest(invite_hash))
                    entity = getattr(invite, "chat", None)
                    if entity is None:
                        imported = await client(ImportChatInviteRequest(invite_hash))
                        chats = getattr(imported, "chats", []) or []
                        entity = chats[0] if chats else None
            if entity is None:
                continue
            group_name = getattr(entity, "title", "") or _infer_group_name_from_link(target)
            group_username = getattr(entity, "username", "") or _infer_group_username(target)
            tg_group_id = str(getattr(entity, "id", "") or target)
            member_count = int(getattr(entity, "participants_count", 0) or 0)
            online_count = 0
            full_chat = None
            try:
                if isinstance(entity, Channel):
                    full = await client(GetFullChannelRequest(entity))
                    full_chat = getattr(full, "full_chat", None)
                    member_count = int(getattr(full_chat, "participants_count", None) or member_count or 0)
                    online_count = int(getattr(full_chat, "online_count", 0) or 0)
                elif isinstance(entity, Chat):
                    full = await client(GetFullChatRequest(entity.id))
                    full_chat = getattr(full, "full_chat", None)
                    member_count = int(getattr(full_chat, "participants_count", None) or getattr(entity, "participants_count", 0) or member_count or 0)
                else:
                    member_count = int(getattr(entity, "participants_count", 0) or member_count or 0)
            except Exception:
                pass
            permission = _group_send_permission_from_entity(entity, full_chat)
            if getattr(entity, "broadcast", False) and not (getattr(entity, "megagroup", False) or getattr(entity, "gigagroup", False)):
                kind = "channel"
            elif getattr(entity, "gigagroup", False):
                kind = "gigagroup"
            elif getattr(entity, "megagroup", False) or isinstance(entity, Chat):
                kind = "group"
            else:
                kind = "other"
            return {
                "tg_group_id": tg_group_id,
                "group_name": group_name,
                "group_username": group_username,
                "kind": kind,
                "member_count": member_count,
                "online_count": online_count,
                **permission,
            }
        except Exception as exc:
            last_error = exc
    if last_error:
        raise last_error
    return None


async def refresh_task_group_snapshot(group_link: str, account_ids: list[int]) -> dict:
    normalized_link = str(group_link or "").strip()
    if not normalized_link:
        return {"ok": False, "message": "群链接不能为空"}
    normalized_account_ids = {int(account_id) for account_id in account_ids if int(account_id) > 0}
    public_error: Exception | None = None
    snapshot: dict | None = None
    source = "public_preview"
    if normalized_account_ids:
        try:
            snapshot = await _fetch_telegram_group_snapshot(normalized_link, normalized_account_ids)
            source = "telegram_account"
        except Exception as exc:
            public_error = exc
    if not snapshot:
        try:
            snapshot = await _fetch_public_telegram_group_snapshot(normalized_link, normalized_account_ids)
            source = "public_preview"
        except Exception as exc:
            public_error = exc
    if not snapshot:
        return {"ok": False, "message": str(public_error).strip() if public_error else "未获取到群信息，请确认群链接可公开访问，或账号已登录且可访问该群。"}
    async with aiosqlite.connect(DB_PATH) as db:
        await _update_tg_resource_probe_status(db, normalized_link, snapshot, int(account_ids[0]) if account_ids else None)
        await db.commit()
    kind = _normalize_tg_resource_kind(snapshot.get("kind"))
    return {"ok": True, "source": source, "item": {"group_link": normalized_link, "group_name": snapshot.get("group_name") or _infer_group_name_from_link(normalized_link), "kind": kind, "member_count": int(snapshot.get("member_count") or 0), "can_send_messages": False if kind == "channel" else snapshot.get("can_send_messages"), "send_permission_status": snapshot.get("send_permission_status") or ("channel" if kind == "channel" else "unknown"), "slow_mode_seconds": int(snapshot.get("slow_mode_seconds") or 0), "send_permission_reason": snapshot.get("reason") or ""}}


async def set_task_status(task_id: int, status: str) -> dict:
    normalized = status.strip() or "draft"
    if normalized == "running":
        license_block = await check_can_start_task(task_id)
        if license_block:
            return {**license_block, "status": "paused"}
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute("SELECT name FROM tasks WHERE id = ?", (task_id,))
        task = await cursor.fetchone()
        await cursor.close()
        if not task:
            return {"ok": False, "status": normalized, "message": "Task not found"}
        task_name = str(task[0] or task_id)
        await _append_event_log(
            db,
            level="warning" if normalized in {"paused", "stopped"} else "info",
            event_type="task_status_changed",
            message=f"任务 {task_name} 状态切换为 {normalized}",
            details={"task_id": task_id, "status": normalized},
        )
        await db.commit()
    from app.task_runtime import get_task_runtime_manager

    manager = get_task_runtime_manager()
    if normalized == "running":
        result = await manager.start_task(task_id)
        return {"ok": bool(result.get("ok")), "status": result.get("status") or normalized}
    if normalized == "paused":
        await manager.stop_task(task_id, final_status="paused")
        return {"ok": True, "status": normalized}
    if normalized == "stopped":
        await manager.stop_task(task_id, final_status="stopped")
        return {"ok": True, "status": normalized}
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE tasks SET status = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?", (normalized, task_id))
        await db.commit()
    return {"ok": True, "status": normalized}


async def _prepare_task_runtime(task_id: int) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT name, behavior_mode, account_ids FROM tasks WHERE id = ?", (task_id,))
        task = await cursor.fetchone()
        await cursor.close()
        if not task:
            return
        try:
            account_ids = [int(item) for item in json.loads(task["account_ids"] or "[]")]
        except (TypeError, ValueError, json.JSONDecodeError):
            account_ids = []
        await _append_event_log(db, level="info", event_type="task_runtime_prepare_start", message=f"任务 {task['name']} 开始准备运行账号", details={"task_id": task_id, "account_ids": account_ids, "behavior_mode": task["behavior_mode"]})
        await db.commit()

    action = "dm_active" if str(task["behavior_mode"] or "dm") == "dm" else "group_msg_active"
    ready = 0
    blocked = 0
    for account_id in account_ids:
        result = await _ensure_account_runtime_ready(account_id, task_id=task_id, action=action)
        if result.get("ok"):
            ready += 1
        else:
            blocked += 1
    async with aiosqlite.connect(DB_PATH) as db:
        level = "info" if ready > 0 else "error"
        await _append_event_log(db, level=level, event_type="task_runtime_prepare_finished", message=f"任务 {task['name']} 运行准备完成：可用账号 {ready}，阻止/异常 {blocked}", details={"task_id": task_id, "ready_accounts": ready, "blocked_accounts": blocked})
        if account_ids and ready == 0:
            await db.execute("UPDATE tasks SET status = 'stopped', updated_at = CURRENT_TIMESTAMP WHERE id = ?", (task_id,))
            await _append_event_log(db, level="error", event_type="task_auto_stopped_all_accounts_exception", message=f"任务 {task['name']} 所有账号均不可用，已自动停止", details={"task_id": task_id})
        await db.commit()


async def import_legacy_accounts() -> dict:
    if not LEGACY_DB_PATH.exists():
        return {
            "ok": False,
            "imported": 0,
            "updated": 0,
            "skipped": 0,
            "message": f"Legacy database not found: {LEGACY_DB_PATH}",
        }

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    shutil.copy2(LEGACY_DB_PATH, LEGACY_IMPORT_PATH)

    async with aiosqlite.connect(LEGACY_IMPORT_PATH) as legacy_db:
        legacy_db.row_factory = aiosqlite.Row
        group_cursor = await legacy_db.execute(
            """
            SELECT id, name, description, risk_policy
            FROM account_groups
            ORDER BY id ASC
            """
        )
        legacy_groups = await group_cursor.fetchall()
        await group_cursor.close()
        cursor = await legacy_db.execute(
            """
            SELECT a.id, a.group_id, a.phone, a.display_name, a.status, a.session_path, a.imported_at,
                   g.name AS group_name
            FROM accounts a
            LEFT JOIN account_groups g ON g.id = a.group_id
            ORDER BY a.id ASC
            """
        )
        rows = await cursor.fetchall()
        await cursor.close()

    imported = 0
    updated = 0
    skipped = 0
    group_map: dict[int, int] = {}
    async with aiosqlite.connect(DB_PATH) as db:
        for group in legacy_groups:
            legacy_id = int(group["id"])
            name = str(group["name"] or "").strip()
            if not name:
                continue
            existing = await db.execute("SELECT id FROM account_groups WHERE name = ?", (name,))
            existing_row = await existing.fetchone()
            await existing.close()
            if existing_row:
                group_map[legacy_id] = int(existing_row[0])
                continue
            cursor = await db.execute(
                """
                INSERT INTO account_groups(name, description, risk_policy)
                VALUES (?, ?, ?)
                """,
                (
                    name,
                    str(group["description"] or "").strip(),
                    str(group["risk_policy"] or "").strip(),
                ),
            )
            group_map[legacy_id] = int(cursor.lastrowid)
            await cursor.close()
        for row in rows:
            phone = str(row["phone"] or "").strip()
            if not phone:
                skipped += 1
                continue
            existing = await db.execute("SELECT id FROM accounts WHERE phone = ?", (phone,))
            existing_row = await existing.fetchone()
            await existing.close()
            group_id = group_map.get(int(row["group_id"] or 0))
            payload = (
                group_id,
                None,
                phone,
                str(row["display_name"] or "").strip(),
                str(row["group_name"] or "").strip(),
                str(row["status"] or "offline").strip() or "offline",
                str(row["session_path"] or "").strip(),
                str(row["imported_at"] or ""),
            )
            if existing_row:
                await db.execute(
                    """
                    UPDATE accounts
                    SET group_id = ?, api_profile_id = ?, display_name = ?, group_name = ?, status = ?, session_path = ?, updated_at = CURRENT_TIMESTAMP
                    WHERE phone = ?
                    """,
                    (payload[0], payload[1], payload[3], payload[4], payload[5], payload[6], payload[2]),
                )
                updated += 1
            else:
                await db.execute(
                    """
                    INSERT INTO accounts(group_id, api_profile_id, phone, display_name, group_name, status, session_path, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, COALESCE(NULLIF(?, ''), CURRENT_TIMESTAMP))
                    """,
                    payload,
                )
                imported += 1
        await db.commit()

    return {
        "ok": True,
        "imported": imported,
        "updated": updated,
        "skipped": skipped,
        "message": f"Copied legacy DB to {LEGACY_IMPORT_PATH}",
    }


async def import_legacy_tasks() -> dict:
    if not LEGACY_DB_PATH.exists():
        return {
            "ok": False,
            "imported": 0,
            "message": f"Legacy database not found: {LEGACY_DB_PATH}",
        }

    async with aiosqlite.connect(LEGACY_DB_PATH) as legacy_db:
        legacy_db.row_factory = aiosqlite.Row
        task_rows = await (await legacy_db.execute("SELECT id, name, topic, description, reply_mode, status FROM tasks ORDER BY id ASC")).fetchall()
        keyword_rows = await (await legacy_db.execute("SELECT task_id, keywords, first_reply_templates, ai_first_reply, metadata FROM task_keyword_groups ORDER BY id ASC")).fetchall()
        group_rows = await (await legacy_db.execute(
            """
            SELECT tg.task_id, tg.id AS task_group_id, mg.group_link, mg.group_name, mg.member_count
            FROM task_groups tg
            JOIN monitored_groups mg ON mg.id = tg.monitored_group_id
            ORDER BY tg.id ASC
            """
        )).fetchall()
        account_rows = await (await legacy_db.execute(
            """
            SELECT tga.task_group_id, tga.account_id
            FROM task_group_accounts tga
            ORDER BY tga.id ASC
            """
        )).fetchall()

    keyword_by_task: dict[int, dict] = {}
    for row in keyword_rows:
        item = dict(row)
        item["first_reply_templates"] = json.loads(item.get("first_reply_templates") or "[]")
        try:
            item["metadata"] = json.loads(item.get("metadata") or "{}")
        except json.JSONDecodeError:
            item["metadata"] = {}
        keyword_by_task[int(item["task_id"])] = item

    accounts_by_task_group: dict[int, list[int]] = {}
    for row in account_rows:
        item = dict(row)
        accounts_by_task_group.setdefault(int(item["task_group_id"]), []).append(int(item["account_id"]))

    groups_by_task: dict[int, list[dict]] = {}
    for row in group_rows:
        item = dict(row)
        groups_by_task.setdefault(int(item["task_id"]), []).append(
            {
                "group_link": str(item.get("group_link") or "").strip(),
                "group_name": str(item.get("group_name") or "").strip(),
                "member_count": int(item.get("member_count") or 0),
                "account_ids": accounts_by_task_group.get(int(item["task_group_id"]), []),
            }
        )

    imported = 0
    async with aiosqlite.connect(DB_PATH) as db:
        for row in task_rows:
            task = dict(row)
            legacy_task_id = int(task["id"])
            keyword = keyword_by_task.get(legacy_task_id, {})
            metadata = keyword.get("metadata") or {}
            behavior_mode = str(metadata.get("behavior_mode") or "dm").strip() or "dm"
            first_reply_templates = keyword.get("first_reply_templates") or []
            task_groups = groups_by_task.get(legacy_task_id, [])
            await db.execute(
                """
                INSERT INTO tasks(name, category, behavior_mode, description, keywords, first_reply_templates,
                                  ai_prompt_enabled, ai_followup_enabled, task_groups, group_links, account_ids, status)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(task.get("name") or "").strip(),
                    "nurture" if str(task.get("topic") or "").strip() == "nurture" else "monitor",
                    behavior_mode,
                    str(task.get("description") or "").strip(),
                    str(keyword.get("keywords") or "").strip(),
                    "\n".join(str(item).strip() for item in first_reply_templates if str(item).strip()),
                    1 if keyword.get("ai_first_reply") else 0,
                    1 if str(task.get("reply_mode") or "manual").strip() == "ai" else 0,
                    json.dumps(task_groups, ensure_ascii=True),
                    json.dumps([item.get("group_link") for item in task_groups if item.get("group_link")], ensure_ascii=True),
                    json.dumps(sorted({account_id for item in task_groups for account_id in item.get("account_ids", [])}), ensure_ascii=True),
                    str(task.get("status") or "draft").strip() or "draft",
                ),
            )
            imported += 1
        await db.commit()

    return {
        "ok": True,
        "imported": imported,
        "message": f"Imported {imported} legacy tasks",
    }


# ─── Customer Library ────────────────────────────────────────────────────────


async def collect_customer(
    telegram_user_id: str,
    access_hash: str,
    username: str,
    display_name: str,
    source: str,
    hit_record: dict | None = None,
) -> None:
    """Insert or update a customer. If exists, append hit_record and keyword tag."""
    keyword = str((hit_record or {}).get("keyword", "") or "").strip()
    keyword_tags = [keyword] if keyword else []
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            "SELECT id, hit_records, tags FROM customers WHERE telegram_user_id = ?",
            (telegram_user_id,),
        )
        row = await cursor.fetchone()
        await cursor.close()
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
        if row is None:
            # 新客户写入前做一次配额校验，避免免费版被任务运行长期填满
            block = await check_can_create_customer()
            if block:
                return
            records = [hit_record] if hit_record else []
            await db.execute(
                """INSERT INTO customers(telegram_user_id, access_hash, username, display_name, tags, source, hit_records, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (telegram_user_id, access_hash, username, display_name, json.dumps(keyword_tags, ensure_ascii=False), source, json.dumps(records, ensure_ascii=False), now, now),
            )
        else:
            existing_records = json.loads(row[1]) if row[1] else []
            existing_tags = json.loads(row[2]) if row[2] else []
            if hit_record:
                existing_records.append(hit_record)
            merged_tags = list(dict.fromkeys([str(tag).strip() for tag in existing_tags + keyword_tags if str(tag).strip()]))
            await db.execute(
                "UPDATE customers SET hit_records = ?, tags = ?, access_hash = ?, username = ?, display_name = ?, updated_at = ? WHERE id = ?",
                (json.dumps(existing_records, ensure_ascii=False), json.dumps(merged_tags, ensure_ascii=False), access_hash, username, display_name, now, row[0]),
            )
        await db.commit()



async def fetch_customers(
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
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        conditions: list[str] = []
        params: list = []
        if search:
            conditions.append("(username LIKE ? OR display_name LIKE ? OR notes LIKE ?)")
            params.extend([f"%{search}%"] * 3)
        if status:
            conditions.append("status = ?")
            params.append(status)
        if tag:
            conditions.append("tags LIKE ?")
            params.append(f'%"{tag}"%')
        if source:
            conditions.append("source = ?")
            params.append(source)
        if source_task_id is not None:
            conditions.append("hit_records LIKE ?")
            params.append(f'%"task_id": {source_task_id}%')
        if date_from:
            conditions.append("created_at >= ?")
            params.append(date_from)
        if date_to:
            conditions.append("created_at <= ?")
            params.append(date_to)
        where = (" WHERE " + " AND ".join(conditions)) if conditions else ""
        count_cursor = await db.execute(f"SELECT COUNT(*) FROM customers{where}", params)
        total = (await count_cursor.fetchone())[0]
        await count_cursor.close()
        offset = (page - 1) * page_size
        cursor = await db.execute(
            f"SELECT * FROM customers{where} ORDER BY updated_at DESC LIMIT ? OFFSET ?",
            params + [page_size, offset],
        )
        rows = await cursor.fetchall()
        await cursor.close()
        return {"total": total, "page": page, "page_size": page_size, "items": [dict(r) for r in rows]}


async def create_customer(data: dict) -> dict:
    license_block = await check_can_create_customer()
    if license_block:
        return license_block
    async with aiosqlite.connect(DB_PATH) as db:
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
        await db.execute(
            """INSERT INTO customers(telegram_user_id, access_hash, username, display_name, phone, bio, tags, source, hit_records, notes, status, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                data.get("telegram_user_id", ""),
                data.get("access_hash", ""),
                data.get("username", ""),
                data.get("display_name", ""),
                data.get("phone", ""),
                data.get("bio", ""),
                json.dumps(data.get("tags", []), ensure_ascii=False),
                data.get("source", "manual"),
                json.dumps(data.get("hit_records", []), ensure_ascii=False),
                data.get("notes", ""),
                data.get("status", "new"),
                now,
                now,
            ),
        )
        await db.commit()
        return {"ok": True}


async def update_customer(customer_id: int, data: dict) -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        sets: list[str] = []
        params: list = []
        for field in ("username", "display_name", "phone", "bio", "notes", "status"):
            if field in data:
                sets.append(f"{field} = ?")
                params.append(data[field])
        if "tags" in data:
            sets.append("tags = ?")
            params.append(json.dumps(data["tags"], ensure_ascii=False))
        if not sets:
            return {"ok": True}
        sets.append("updated_at = ?")
        params.append(datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S"))
        params.append(customer_id)
        await db.execute(f"UPDATE customers SET {', '.join(sets)} WHERE id = ?", params)
        await db.commit()
        return {"ok": True}


async def delete_customer(customer_id: int) -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM customers WHERE id = ?", (customer_id,))
        await db.commit()
        return {"ok": True}


async def send_customer_message(customer_id: int, text: str, account_id: int | None = None) -> dict:
    message = text.strip()
    if not message:
        return {"ok": False, "message": "消息内容不能为空"}
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT * FROM customers WHERE id = ?", (customer_id,))
        row = await cursor.fetchone()
        await cursor.close()
        if row is None:
            return {"ok": False, "message": "客户不存在"}
        customer = dict(row)

    hit_records = []
    try:
        parsed = json.loads(customer.get("hit_records") or "[]")
        if isinstance(parsed, list):
            hit_records = parsed
    except Exception:
        hit_records = []
    latest_hit = next((item for item in reversed(hit_records) if isinstance(item, dict)), {})
    resolved_account_id = int(account_id or latest_hit.get("account_id") or 0)
    if not resolved_account_id:
        return {"ok": False, "message": "客户缺少来源账号，无法确定发送账号"}
    target_user_id = str(customer.get("telegram_user_id") or "").strip()
    if not target_user_id:
        return {"ok": False, "message": "客户缺少 Telegram 用户ID"}

    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            """
            INSERT INTO conversations(
                task_id, account_id, source_group_link, target_user_id, target_access_hash, target_username,
                target_display_name, hit_keyword, hit_message_id, hit_message_text,
                status, reply_mode, notifications_enabled, last_action, reason, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, '', ?, 'manual', 'manual', 1, '客户库跟进', '客户库人工跟进', CURRENT_TIMESTAMP)
            """,
            (
                int(latest_hit.get("task_id") or 0),
                resolved_account_id,
                str(latest_hit.get("group_link") or ""),
                target_user_id,
                str(customer.get("access_hash") or ""),
                str(customer.get("username") or ""),
                str(customer.get("display_name") or customer.get("username") or target_user_id),
                str(latest_hit.get("keyword") or ""),
                str(latest_hit.get("message") or "")[:1000],
            ),
        )
        conversation_id = int(cursor.lastrowid)
        await cursor.close()
        await db.commit()

    result = await send_conversation_message(conversation_id, message)
    if result.get("ok"):
        await update_customer(customer_id, {"status": "contacted"})
        result["conversation_id"] = conversation_id
    return result


async def batch_tag_customers(customer_ids: list[int], tags: list[str]) -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
        for cid in customer_ids:
            cursor = await db.execute("SELECT tags FROM customers WHERE id = ?", (cid,))
            row = await cursor.fetchone()
            await cursor.close()
            if row:
                existing = json.loads(row[0]) if row[0] else []
                merged = list(dict.fromkeys(existing + tags))
                await db.execute("UPDATE customers SET tags = ?, updated_at = ? WHERE id = ?", (json.dumps(merged, ensure_ascii=False), now, cid))
        await db.commit()
        return {"ok": True}


async def batch_delete_customers(customer_ids: list[int]) -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        placeholders = ",".join("?" * len(customer_ids))
        await db.execute(f"DELETE FROM customers WHERE id IN ({placeholders})", customer_ids)
        await db.commit()
        return {"ok": True}


async def fetch_customer_stats() -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute("SELECT COUNT(*) FROM customers")
        total = (await cursor.fetchone())[0]
        await cursor.close()
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        cursor = await db.execute("SELECT COUNT(*) FROM customers WHERE created_at >= ?", (today,))
        today_new = (await cursor.fetchone())[0]
        await cursor.close()
        cursor = await db.execute("SELECT status, COUNT(*) FROM customers GROUP BY status")
        status_counts = {row[0]: row[1] for row in await cursor.fetchall()}
        await cursor.close()
        return {"total": total, "today_new": today_new, "status_counts": status_counts}


# ============================================================================
# Contacts (Active User Pool) Functions
# ============================================================================

async def upsert_contact(
    telegram_user_id: str,
    access_hash: str,
    username: str,
    display_name: str,
    bio: str = "",
    language_code: str = "",
    is_bot: bool = False,
    is_premium: bool = False,
    is_verified: bool = False,
    group_link: str = "",
    group_name: str = "",
    message_text: str = "",
    message_id: str = "",
    message_count_delta: int = 1,
    source_task_id: int = 0,
    pool_tag: str = "",
) -> None:
    """Insert or update a contact. If exists, increment message_count and merge data."""
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            "SELECT id, message_count, groups_seen, sampled_messages, source_task_ids, tags FROM contacts WHERE telegram_user_id = ?",
            (telegram_user_id,),
        )
        row = await cursor.fetchone()
        await cursor.close()
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
        message_delta = max(1, int(message_count_delta or 1))
        
        if row is None:
            # New contact
            block = await check_can_create_contact()
            if block:
                return
            groups_seen = [{"group_link": group_link, "group_name": group_name, "count": message_delta, "last_at": now}] if group_link else []
            sampled_messages = [{"group_link": group_link, "msg_id": message_id, "time": now, "text": message_text[:200]}] if message_text else []
            source_task_ids = [source_task_id] if source_task_id else []
            tags = [pool_tag] if pool_tag else []
            
            await db.execute(
                """INSERT INTO contacts(telegram_user_id, access_hash, username, display_name, bio, language_code, 
                   is_bot, is_premium, is_verified, message_count, first_seen_at, last_seen_at, 
                   groups_seen, sampled_messages, source_task_ids, tags, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    telegram_user_id, access_hash, username, display_name, bio, language_code,
                    1 if is_bot else 0, 1 if is_premium else 0, 1 if is_verified else 0,
                    message_delta, now, now,
                    json.dumps(groups_seen, ensure_ascii=False),
                    json.dumps(sampled_messages, ensure_ascii=False),
                    json.dumps(source_task_ids, ensure_ascii=False),
                    json.dumps(tags, ensure_ascii=False),
                    now, now,
                ),
            )
        else:
            # Update existing contact
            contact_id, message_count, groups_seen_json, sampled_messages_json, source_task_ids_json, tags_json = row
            
            groups_seen = json.loads(groups_seen_json) if groups_seen_json else []
            sampled_messages = json.loads(sampled_messages_json) if sampled_messages_json else []
            source_task_ids = json.loads(source_task_ids_json) if source_task_ids_json else []
            tags = json.loads(tags_json) if tags_json else []
            
            # Update groups_seen
            if group_link:
                found = False
                for g in groups_seen:
                    if g.get("group_link") == group_link:
                        g["count"] = g.get("count", 0) + message_delta
                        g["last_at"] = now
                        found = True
                        break
                if not found:
                    groups_seen.append({"group_link": group_link, "group_name": group_name, "count": message_delta, "last_at": now})
            
            # Update sampled_messages (keep last 10)
            if message_text:
                sampled_messages.append({"group_link": group_link, "msg_id": message_id, "time": now, "text": message_text[:200]})
                sampled_messages = sampled_messages[-10:]
            
            # Merge source_task_ids
            if source_task_id and source_task_id not in source_task_ids:
                source_task_ids.append(source_task_id)
            
            # Merge tags
            if pool_tag and pool_tag not in tags:
                tags.append(pool_tag)
            
            await db.execute(
                """UPDATE contacts SET message_count = ?, last_seen_at = ?, groups_seen = ?, sampled_messages = ?, 
                   source_task_ids = ?, tags = ?, access_hash = ?, username = ?, display_name = ?, 
                   bio = ?, language_code = ?, is_premium = ?, is_verified = ?, updated_at = ? WHERE id = ?""",
                (
                    message_count + message_delta, now,
                    json.dumps(groups_seen, ensure_ascii=False),
                    json.dumps(sampled_messages, ensure_ascii=False),
                    json.dumps(source_task_ids, ensure_ascii=False),
                    json.dumps(tags, ensure_ascii=False),
                    access_hash, username, display_name, bio, language_code,
                    1 if is_premium else 0, 1 if is_verified else 0,
                    now, contact_id,
                ),
            )
        await db.commit()


async def fetch_contacts(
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
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        conditions: list[str] = []
        params: list = []
        
        if search:
            conditions.append("(username LIKE ? OR display_name LIKE ? OR notes LIKE ?)")
            params.extend([f"%{search}%"] * 3)
        if status:
            conditions.append("status = ?")
            params.append(status)
        if tag:
            conditions.append("tags LIKE ?")
            params.append(f'%"{tag}"%')
        if source_task_id is not None:
            conditions.append(
                "EXISTS (SELECT 1 FROM json_each(contacts.source_task_ids) WHERE CAST(json_each.value AS INTEGER) = ?)"
            )
            params.append(source_task_id)
        if language_code:
            conditions.append("language_code = ?")
            params.append(language_code)
        if min_message_count > 0:
            conditions.append("message_count >= ?")
            params.append(min_message_count)
        if has_username is True:
            conditions.append("username != ''")
        elif has_username is False:
            conditions.append("username = ''")
        
        where = (" WHERE " + " AND ".join(conditions)) if conditions else ""
        count_cursor = await db.execute(f"SELECT COUNT(*) FROM contacts{where}", params)
        total = (await count_cursor.fetchone())[0]
        await count_cursor.close()
        
        offset = (page - 1) * page_size
        cursor = await db.execute(
            f"SELECT * FROM contacts{where} ORDER BY last_seen_at DESC LIMIT ? OFFSET ?",
            params + [page_size, offset],
        )
        rows = await cursor.fetchall()
        await cursor.close()
        return {"total": total, "page": page, "page_size": page_size, "items": [dict(r) for r in rows]}


async def get_contact(contact_id: int) -> dict | None:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT * FROM contacts WHERE id = ?", (contact_id,))
        row = await cursor.fetchone()
        await cursor.close()
        return dict(row) if row else None


async def promote_contact_to_customer(contact_id: int) -> dict:
    """Promote a contact to customer table."""
    contact = await get_contact(contact_id)
    if not contact:
        return {"ok": False, "message": "联系人不存在"}
    
    if contact.get("promoted_customer_id"):
        return {"ok": False, "message": "该联系人已提升为客户"}
    
    # Create hit_record from contact data
    groups_seen = json.loads(contact.get("groups_seen", "[]"))
    most_active_group = max(groups_seen, key=lambda g: g.get("count", 0)) if groups_seen else {}
    
    hit_record = {
        "task_id": json.loads(contact.get("source_task_ids", "[]"))[0] if contact.get("source_task_ids") != "[]" else 0,
        "group_link": most_active_group.get("group_link", ""),
        "keyword": "",
        "message": f"活跃用户（{contact.get('message_count', 0)}条消息）",
        "time": contact.get("last_seen_at", ""),
    }
    
    # Insert into customers
    await collect_customer(
        telegram_user_id=contact["telegram_user_id"],
        access_hash=contact["access_hash"],
        username=contact["username"],
        display_name=contact["display_name"],
        source="contact",
        hit_record=hit_record,
    )
    
    # Get the customer_id
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute("SELECT id FROM customers WHERE telegram_user_id = ?", (contact["telegram_user_id"],))
        row = await cursor.fetchone()
        await cursor.close()
        customer_id = row[0] if row else None
        
        if customer_id:
            # Update contact status
            await db.execute(
                "UPDATE contacts SET status = 'promoted', promoted_customer_id = ?, updated_at = ? WHERE id = ?",
                (customer_id, datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S"), contact_id),
            )
            await db.commit()
    
    return {"ok": True, "customer_id": customer_id}


async def update_contact_tags(contact_id: int, tags: list[str]) -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE contacts SET tags = ?, updated_at = ? WHERE id = ?",
            (json.dumps(tags, ensure_ascii=False), datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S"), contact_id),
        )
        await db.commit()
        return {"ok": True}


async def delete_contact(contact_id: int) -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM contacts WHERE id = ?", (contact_id,))
        await db.commit()
        return {"ok": True}


async def batch_delete_contacts(contact_ids: list[int]) -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        placeholders = ",".join("?" * len(contact_ids))
        await db.execute(f"DELETE FROM contacts WHERE id IN ({placeholders})", contact_ids)
        await db.commit()
        return {"ok": True}


async def batch_promote_contacts(contact_ids: list[int]) -> dict:
    results = []
    for cid in contact_ids:
        result = await promote_contact_to_customer(cid)
        results.append({"contact_id": cid, "ok": result.get("ok", False)})
    return {"ok": True, "results": results}


async def fetch_contact_stats() -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute("SELECT COUNT(*) FROM contacts")
        total = (await cursor.fetchone())[0]
        await cursor.close()
        
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        cursor = await db.execute("SELECT COUNT(*) FROM contacts WHERE created_at >= ?", (today,))
        today_new = (await cursor.fetchone())[0]
        await cursor.close()
        
        cursor = await db.execute("SELECT status, COUNT(*) FROM contacts GROUP BY status")
        status_counts = {row[0]: row[1] for row in await cursor.fetchall()}
        await cursor.close()
        
        return {"total": total, "today_new": today_new, "status_counts": status_counts}


async def fetch_active_user_collect_config(task_id: int) -> dict | None:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT * FROM active_user_collect_task_configs WHERE task_id = ?", (task_id,))
        row = await cursor.fetchone()
        await cursor.close()
        return dict(row) if row else None


async def _upsert_active_user_collect_config(db: aiosqlite.Connection, task_id: int, config: dict) -> None:
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
    await db.execute(
        """INSERT INTO active_user_collect_task_configs(
            task_id, lookback_hours, min_messages, sampled_messages_per_user,
            exclude_bots, require_username, exclude_premium, only_premium,
            language_whitelist, exclude_existing_customers, dedupe_pool, pool_tag,
            max_users_per_group_per_run, max_users_total,
            schedule_mode, recurring_minutes, active_window_start, active_window_end,
            end_condition, end_until, end_target_count, note, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(task_id) DO UPDATE SET
            lookback_hours = excluded.lookback_hours,
            min_messages = excluded.min_messages,
            sampled_messages_per_user = excluded.sampled_messages_per_user,
            exclude_bots = excluded.exclude_bots,
            require_username = excluded.require_username,
            exclude_premium = excluded.exclude_premium,
            only_premium = excluded.only_premium,
            language_whitelist = excluded.language_whitelist,
            exclude_existing_customers = excluded.exclude_existing_customers,
            dedupe_pool = excluded.dedupe_pool,
            pool_tag = excluded.pool_tag,
            max_users_per_group_per_run = excluded.max_users_per_group_per_run,
            max_users_total = excluded.max_users_total,
            schedule_mode = excluded.schedule_mode,
            recurring_minutes = excluded.recurring_minutes,
            active_window_start = excluded.active_window_start,
            active_window_end = excluded.active_window_end,
            end_condition = excluded.end_condition,
            end_until = excluded.end_until,
            end_target_count = excluded.end_target_count,
            note = excluded.note,
            updated_at = excluded.updated_at
        """,
        (
            task_id,
            int(config.get("lookback_hours") or 24),
            int(config.get("min_messages") or 3),
            int(config.get("sampled_messages_per_user") or 3),
            1 if config.get("exclude_bots", 1) else 0,
            1 if config.get("require_username", 0) else 0,
            1 if config.get("exclude_premium", 0) else 0,
            1 if config.get("only_premium", 0) else 0,
            str(config.get("language_whitelist") or ""),
            1 if config.get("exclude_existing_customers", 1) else 0,
            1 if config.get("dedupe_pool", 1) else 0,
            str(config.get("pool_tag") or ""),
            int(config.get("max_users_per_group_per_run") or 200),
            int(config.get("max_users_total") or 0),
            str(config.get("schedule_mode") or "continuous"),
            int(config.get("recurring_minutes") or 360),
            str(config.get("active_window_start") or ""),
            str(config.get("active_window_end") or ""),
            str(config.get("end_condition") or "never"),
            str(config.get("end_until") or ""),
            int(config.get("end_target_count") or 0),
            str(config.get("note") or ""),
            now,
            now,
        ),
    )


async def upsert_active_user_collect_config(task_id: int, config: dict) -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        await _upsert_active_user_collect_config(db, task_id, config)
        await db.commit()
        return {"ok": True}


# ---------------------------------------------------------------------------
# License & Quota helpers
# ---------------------------------------------------------------------------
#
# 这些函数把 backend/app/license_state.py 的能力以 db.py 风格暴露给上层调用，
# 便于 api.py / task_runtime.py 统一使用。


async def fetch_license_state() -> dict:
    """读取当前授权状态，包含 plan、到期时间、剩余天数和当前生效配额。"""
    return await license_state.get_license_state(DB_PATH)


async def fetch_license_quota() -> dict:
    """读取当前生效配额。免费版默认配额来自 license_state.DEFAULT_QUOTAS。"""
    return await license_state.get_quota(DB_PATH)


async def activate_license_key(license_key: str) -> dict:
    return await license_state.activate_license(DB_PATH, license_key)


async def refresh_license_state() -> dict:
    return await license_state.refresh_license(DB_PATH)


async def deactivate_license_state() -> dict:
    return await license_state.deactivate_license(DB_PATH)


async def fetch_license_identity() -> dict:
    return await license_state.get_license_identity(DB_PATH)


async def post_license_service_json(path: str, payload: dict, *, timeout: int = 30) -> dict:
    return await license_state.post_license_service_json(path, payload, timeout=timeout)


async def _count_table_rows(db: aiosqlite.Connection, table: str, where: str = "", params: tuple = ()) -> int:
    sql = f"SELECT COUNT(*) FROM {table}"
    if where:
        sql += f" WHERE {where}"
    cursor = await db.execute(sql, params)
    row = await cursor.fetchone()
    await cursor.close()
    return int(row[0] or 0) if row else 0


async def _quota_violation(message: str) -> dict:
    """统一的限制提示返回结构。前端可以判断 license_blocked 标志。"""
    return {"ok": False, "license_blocked": True, "message": message}


async def check_can_create_task() -> dict | None:
    """创建任务前的配额校验。返回 None 表示通过，否则返回错误结构体。"""
    quota = await fetch_license_quota()
    limit = license_state.quota_value(quota, "max_tasks", 0)
    if limit <= 0:
        return None
    async with aiosqlite.connect(DB_PATH) as db:
        total = await _count_table_rows(db, "tasks")
    if total >= limit:
        return await _quota_violation(
            f"当前套餐最多创建 {limit} 个任务，升级 PRO 版可创建更多任务。"
        )
    return None


async def check_can_start_task(task_id: int | None = None) -> dict | None:
    """启动任务前的并发校验，避免双开/连点穿透免费版限制。"""
    quota = await fetch_license_quota()
    limit = license_state.quota_value(quota, "max_running_tasks", 0)
    if limit <= 0:
        return None
    async with aiosqlite.connect(DB_PATH) as db:
        running_states = ("running", "starting")
        placeholders = ",".join("?" for _ in running_states)
        if task_id is not None:
            sql = f"SELECT COUNT(*) FROM tasks WHERE status IN ({placeholders}) AND id != ?"
            params = (*running_states, int(task_id))
        else:
            sql = f"SELECT COUNT(*) FROM tasks WHERE status IN ({placeholders})"
            params = running_states
        cursor = await db.execute(sql, params)
        row = await cursor.fetchone()
        await cursor.close()
    running = int(row[0] or 0) if row else 0
    if running >= limit:
        return await _quota_violation(
            f"当前套餐最多同时运行 {limit} 个任务，升级 PRO 版可并行运行更多任务。"
        )
    return None


async def check_task_payload(payload: dict) -> dict | None:
    """校验任务保存时的群数 / 关键词数。"""
    quota = await fetch_license_quota()
    group_links = payload.get("group_links") or []
    task_groups = payload.get("task_groups") or []
    group_count = max(len(group_links), len(task_groups))
    keywords_text = str(payload.get("keywords") or "")
    keyword_count = len([k for k in re.split(r"[\n,，]+", keywords_text) if k.strip()])

    max_groups = license_state.quota_value(quota, "max_groups_per_task", 0)
    if max_groups > 0 and group_count > max_groups:
        return await _quota_violation(
            f"当前套餐每个任务最多 {max_groups} 个目标群，升级后可扩展。"
        )
    max_keywords = license_state.quota_value(quota, "max_keywords_per_task", 0)
    if max_keywords > 0 and keyword_count > max_keywords:
        return await _quota_violation(
            f"当前套餐每个任务最多 {max_keywords} 个关键词，升级后可扩展。"
        )
    return None


async def check_can_create_account() -> dict | None:
    quota = await fetch_license_quota()
    limit = license_state.quota_value(quota, "max_accounts", 0)
    if limit <= 0:
        return None
    async with aiosqlite.connect(DB_PATH) as db:
        total = await _count_table_rows(db, "accounts")
    if total >= limit:
        return await _quota_violation(
            f"当前套餐最多管理 {limit} 个 Telegram 账号，升级 PRO 版可管理更多账号。"
        )
    return None


async def check_can_create_account_group() -> dict | None:
    quota = await fetch_license_quota()
    limit = license_state.quota_value(quota, "max_account_groups", 0)
    if limit <= 0:
        return None
    async with aiosqlite.connect(DB_PATH) as db:
        total = await _count_table_rows(db, "account_groups")
    if total >= limit:
        return await _quota_violation(
            f"当前套餐最多创建 {limit} 个账号分组，升级后可创建更多。"
        )
    return None


async def check_can_create_customer() -> dict | None:
    quota = await fetch_license_quota()
    limit = license_state.quota_value(quota, "max_customers", 0)
    if limit <= 0:
        return None
    async with aiosqlite.connect(DB_PATH) as db:
        total = await _count_table_rows(db, "customers")
    if total >= limit:
        return await _quota_violation(
            f"当前套餐客户库容量上限 {limit} 条，升级后可继续沉淀客户。"
        )
    return None


async def check_can_create_contact() -> dict | None:
    quota = await fetch_license_quota()
    limit = license_state.quota_value(quota, "max_contacts", 0)
    if limit <= 0:
        return None
    async with aiosqlite.connect(DB_PATH) as db:
        total = await _count_table_rows(db, "contacts")
    if total >= limit:
        return await _quota_violation(
            f"当前套餐联系人库容量上限 {limit} 条，升级后可继续采集。"
        )
    return None


async def check_can_create_tg_resource() -> dict | None:
    quota = await fetch_license_quota()
    limit = license_state.quota_value(quota, "max_tg_resources", 0)
    if limit <= 0:
        return None
    async with aiosqlite.connect(DB_PATH) as db:
        total = await _count_table_rows(db, "tg_resources")
    if total >= limit:
        return await _quota_violation(
            f"当前套餐群/频道资源库容量上限 {limit} 条，升级后可继续添加。"
        )
    return None
