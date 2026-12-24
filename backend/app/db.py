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
from app import asset_group_lists as lists
from app import group_memberships as memberships
from app import account_risk
import certifi
from Crypto.Cipher import AES
from datetime import datetime
from datetime import timedelta
from datetime import timezone
from langdetect import detect, LangDetectException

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
ACCOUNT_JOINED_GROUP_COUNT_LOCKS: dict[int, asyncio.Lock] = {}
ACCOUNT_LOGIN_SESSIONS: dict[str, dict] = {}
_BULK_INVITE_IN_GROUP_STATUS_CACHE: dict[int, dict] = {}
_BULK_INVITE_TARGET_ENTITY_CACHE: dict[tuple[int, int, str], dict] = {}
BULK_INVITE_MIN_ROTATION_CHECK_SECONDS = 30 * 60
BULK_JOIN_NON_RETRYABLE_TARGET_ERROR_CODES = ("INVALID_GROUP_LINK", "GROUP_NOT_FOUND")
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
    joined_group_count INTEGER NOT NULL DEFAULT 0,
    joined_group_count_synced_at TEXT NOT NULL DEFAULT '',
    joined_group_count_error TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'offline',
    session_path TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS account_risk_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id INTEGER NOT NULL,
    task_id INTEGER NOT NULL,
    record_id INTEGER NOT NULL UNIQUE,
    code TEXT NOT NULL,
    detected_at TEXT NOT NULL,
    acknowledged_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_account_risk_active ON account_risk_events(account_id, id)
    WHERE acknowledged_at IS NULL;
CREATE TRIGGER IF NOT EXISTS account_risk_remove AFTER DELETE ON accounts
BEGIN
    DELETE FROM account_risk_events WHERE account_id=OLD.id;
END;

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
    speed_test_status TEXT NOT NULL DEFAULT 'idle',
    speed_test_current_node TEXT NOT NULL DEFAULT '',
    speed_test_completed INTEGER NOT NULL DEFAULT 0,
    speed_test_total INTEGER NOT NULL DEFAULT 0,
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
    group_mute_confirmed INTEGER NOT NULL DEFAULT 0,
    slow_mode_seconds INTEGER NOT NULL DEFAULT 0,
    last_checked_at TEXT NOT NULL DEFAULT '',
    last_checked_by_account_id INTEGER,
    note TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT 'manual',
    channel_links_collected_at TEXT NOT NULL DEFAULT '',
    channel_links_collect_count INTEGER NOT NULL DEFAULT 0,
    channel_links_collect_error TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_tg_resources_category_id ON tg_resources(category_id);
CREATE INDEX IF NOT EXISTS idx_tg_resources_kind ON tg_resources(kind);
CREATE INDEX IF NOT EXISTS idx_tg_resources_availability ON tg_resources(availability);

CREATE TABLE IF NOT EXISTS tg_resource_manual_policies (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    resource_id INTEGER NOT NULL,
    account_id INTEGER NOT NULL DEFAULT 0,
    rule_key TEXT NOT NULL,
    params_json TEXT NOT NULL DEFAULT '{}',
    action TEXT NOT NULL DEFAULT 'warn',
    note TEXT NOT NULL DEFAULT '',
    source_record_id INTEGER,
    enabled INTEGER NOT NULL DEFAULT 1,
    expires_at TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(resource_id, account_id, rule_key, params_json)
);

CREATE INDEX IF NOT EXISTS idx_tg_resource_manual_policies_resource
    ON tg_resource_manual_policies(resource_id, enabled, expires_at);
CREATE INDEX IF NOT EXISTS idx_tg_resource_manual_policies_rule
    ON tg_resource_manual_policies(rule_key, enabled);

CREATE TABLE IF NOT EXISTS tg_resource_tag_links (
    resource_id INTEGER NOT NULL,
    tag_id INTEGER NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (resource_id, tag_id),
    FOREIGN KEY (resource_id) REFERENCES tg_resources(id) ON DELETE CASCADE,
    FOREIGN KEY (tag_id) REFERENCES tg_resource_categories(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_tg_resource_tag_links_resource ON tg_resource_tag_links(resource_id);
CREATE INDEX IF NOT EXISTS idx_tg_resource_tag_links_tag ON tg_resource_tag_links(tag_id);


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
    enable_group_profile INTEGER NOT NULL DEFAULT 0,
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
    engagement_sent_total INTEGER NOT NULL DEFAULT 0,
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
    verification_media TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS ai_prompt_templates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    scenario_key TEXT NOT NULL,
    language TEXT NOT NULL DEFAULT 'zh-CN',
    name TEXT NOT NULL DEFAULT '',
    category TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    draft_template TEXT NOT NULL DEFAULT '{{base_prompt}}',
    published_template TEXT NOT NULL DEFAULT '{{base_prompt}}',
    published_version INTEGER NOT NULL DEFAULT 1,
    variables_json TEXT NOT NULL DEFAULT '["base_prompt"]',
    output_contract TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    published_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(scenario_key, language)
);

CREATE TABLE IF NOT EXISTS ai_prompt_template_versions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    template_id INTEGER NOT NULL,
    version INTEGER NOT NULL,
    template_text TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(template_id, version)
);

CREATE INDEX IF NOT EXISTS idx_ai_prompt_templates_category ON ai_prompt_templates(category, scenario_key);
CREATE INDEX IF NOT EXISTS idx_ai_prompt_template_versions_template ON ai_prompt_template_versions(template_id, version DESC);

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
    delivery_mode TEXT NOT NULL DEFAULT 'direct',
    greeting_enabled INTEGER NOT NULL DEFAULT 0,
    greeting_text TEXT NOT NULL DEFAULT '',
    greeting_delay_seconds INTEGER NOT NULL DEFAULT 5,
    forward_message_url TEXT NOT NULL DEFAULT '',
    inline_bot_username TEXT NOT NULL DEFAULT '',
    inline_query TEXT NOT NULL DEFAULT '',
    inline_result_index INTEGER NOT NULL DEFAULT 1,
    template_mode TEXT NOT NULL DEFAULT 'rotation',
    templates TEXT NOT NULL DEFAULT '[]',
    ai_prompt TEXT NOT NULL DEFAULT '',
    enable_group_profile INTEGER NOT NULL DEFAULT 0,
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
    delivery_status TEXT NOT NULL DEFAULT 'unconfirmed',
    network_switch_count INTEGER NOT NULL DEFAULT 0,
    network_trace TEXT NOT NULL DEFAULT '[]',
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

CREATE TABLE IF NOT EXISTS group_message_delivery_checks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id INTEGER NOT NULL,
    record_id INTEGER NOT NULL,
    check_index INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'unavailable',
    message TEXT NOT NULL DEFAULT '',
    checked_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(record_id, check_index)
);

CREATE INDEX IF NOT EXISTS idx_group_message_delivery_checks_record ON group_message_delivery_checks(record_id, check_index);
CREATE INDEX IF NOT EXISTS idx_group_message_delivery_checks_task ON group_message_delivery_checks(task_id);

CREATE TABLE IF NOT EXISTS asset_group_lists (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    mode TEXT NOT NULL CHECK(mode IN ('fixed','dynamic')),
    source_task_id INTEGER,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS asset_group_lists_source ON asset_group_lists(source_task_id,mode);
CREATE TABLE IF NOT EXISTS asset_group_list_members (
    list_id INTEGER NOT NULL,
    group_link TEXT NOT NULL,
    group_name TEXT NOT NULL,
    tg_chat_id TEXT NOT NULL,
    PRIMARY KEY(list_id,group_link)
);

CREATE TABLE IF NOT EXISTS asset_group_message_task_configs (
    task_id INTEGER PRIMARY KEY,
    account_group_ids TEXT NOT NULL DEFAULT '[]',
    exclude_unsendable INTEGER NOT NULL DEFAULT 0,
    target_statuses TEXT NOT NULL DEFAULT '[]',
    tag_ids TEXT NOT NULL DEFAULT '[]',
    min_member_count INTEGER NOT NULL DEFAULT 0,
    max_member_count INTEGER NOT NULL DEFAULT 0,
    synced_within_days INTEGER NOT NULL DEFAULT 0,
    batch_size INTEGER NOT NULL DEFAULT 10,
    batch_interval_seconds INTEGER NOT NULL DEFAULT 60,
    total_success_target INTEGER NOT NULL DEFAULT 100,
    per_group_send_limit INTEGER NOT NULL DEFAULT 1,
    unlimited_per_group INTEGER NOT NULL DEFAULT 0,
    repeat_interval_seconds INTEGER NOT NULL DEFAULT 3600,
    account_interval_seconds INTEGER NOT NULL DEFAULT 60,
    delivery_check_delay_seconds INTEGER NOT NULL DEFAULT 5,
    per_account_send_limit INTEGER NOT NULL DEFAULT 0,
    end_condition TEXT NOT NULL DEFAULT 'success_total',
    recurring_target_strategy TEXT NOT NULL DEFAULT 'repeat_interval',
    speed_profile TEXT NOT NULL DEFAULT 'custom',
    network_failure_strategy TEXT NOT NULL DEFAULT 'rotate_known_healthy',
    network_switch_limit INTEGER NOT NULL DEFAULT 3,
    network_health_max_age_minutes INTEGER NOT NULL DEFAULT 1440,
    transient_retry_limit INTEGER NOT NULL DEFAULT 3,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS asset_group_message_targets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id INTEGER NOT NULL,
    tg_resource_id INTEGER,
    group_link TEXT NOT NULL DEFAULT '',
    display_link TEXT NOT NULL DEFAULT '',
    group_name TEXT NOT NULL DEFAULT '',
    tg_chat_id TEXT NOT NULL DEFAULT '',
    member_count INTEGER NOT NULL DEFAULT 0,
    candidate_account_ids TEXT NOT NULL DEFAULT '[]',
    primary_account_id INTEGER,
    current_account_id INTEGER,
    send_count INTEGER NOT NULL DEFAULT 0,
    failed_count INTEGER NOT NULL DEFAULT 0,
    skipped_count INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'pending',
    next_send_at TEXT,
    last_sent_at TEXT,
    error_message TEXT NOT NULL DEFAULT '',
    blocked_reason_code TEXT NOT NULL DEFAULT '',
    blocked_reason TEXT NOT NULL DEFAULT '',
    retry_count INTEGER NOT NULL DEFAULT 0,
    completed_at TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(task_id, group_link)
);

CREATE INDEX IF NOT EXISTS idx_asset_group_message_targets_task_status ON asset_group_message_targets(task_id, status);
CREATE INDEX IF NOT EXISTS idx_asset_group_message_targets_next_send ON asset_group_message_targets(next_send_at);

CREATE TABLE IF NOT EXISTS asset_group_message_target_accounts (
    task_id INTEGER NOT NULL,
    target_id INTEGER NOT NULL,
    account_id INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'ready',
    retry_count INTEGER NOT NULL DEFAULT 0,
    next_retry_at TEXT,
    last_error_code TEXT NOT NULL DEFAULT '',
    last_error_message TEXT NOT NULL DEFAULT '',
    network_switch_count INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (task_id, target_id, account_id)
);

CREATE INDEX IF NOT EXISTS idx_asset_group_message_target_accounts_retry
    ON asset_group_message_target_accounts(task_id, status, next_retry_at);

CREATE TABLE IF NOT EXISTS account_ai_personas (
    account_id INTEGER PRIMARY KEY,
    preset_id INTEGER REFERENCES ai_persona_presets(id) ON DELETE SET NULL,
    brand_name TEXT NOT NULL DEFAULT '',
    assistant_name TEXT NOT NULL DEFAULT '',
    identity_text TEXT NOT NULL DEFAULT '',
    responsibilities TEXT NOT NULL DEFAULT '',
    expertise TEXT NOT NULL DEFAULT '',
    tone TEXT NOT NULL DEFAULT '',
    languages TEXT NOT NULL DEFAULT '',
    response_rules TEXT NOT NULL DEFAULT '',
    allowed_cta TEXT NOT NULL DEFAULT '',
    prohibited_content TEXT NOT NULL DEFAULT '',
    nickname TEXT NOT NULL DEFAULT '',
    gender TEXT NOT NULL DEFAULT '',
    age INTEGER NOT NULL DEFAULT 0,
    city TEXT NOT NULL DEFAULT '',
    occupation TEXT NOT NULL DEFAULT '',
    personality_tags TEXT NOT NULL DEFAULT '[]',
    speaking_style TEXT NOT NULL DEFAULT '',
    emoji_frequency TEXT NOT NULL DEFAULT 'normal',
    reply_length TEXT NOT NULL DEFAULT 'medium',
    background TEXT NOT NULL DEFAULT '',
    interests TEXT NOT NULL DEFAULT '[]',
    expertise_tags TEXT NOT NULL DEFAULT '[]',
    current_focus TEXT NOT NULL DEFAULT '',
    allow_product_mention INTEGER NOT NULL DEFAULT 0,
    lead_style TEXT NOT NULL DEFAULT 'never',
    lead_principles TEXT NOT NULL DEFAULT '',
    interaction_principles TEXT NOT NULL DEFAULT '',
    prohibited_behaviors TEXT NOT NULL DEFAULT '[]',
    special_restrictions TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS ai_persona_presets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL COLLATE NOCASE UNIQUE,
    builtin_key TEXT NOT NULL DEFAULT '',
    brand_name TEXT NOT NULL DEFAULT '',
    assistant_name TEXT NOT NULL DEFAULT '',
    identity_text TEXT NOT NULL DEFAULT '',
    responsibilities TEXT NOT NULL DEFAULT '',
    expertise TEXT NOT NULL DEFAULT '',
    tone TEXT NOT NULL DEFAULT '',
    languages TEXT NOT NULL DEFAULT '',
    response_rules TEXT NOT NULL DEFAULT '',
    allowed_cta TEXT NOT NULL DEFAULT '',
    prohibited_content TEXT NOT NULL DEFAULT '',
    nickname TEXT NOT NULL DEFAULT '',
    gender TEXT NOT NULL DEFAULT '',
    age INTEGER NOT NULL DEFAULT 0,
    city TEXT NOT NULL DEFAULT '',
    occupation TEXT NOT NULL DEFAULT '',
    personality_tags TEXT NOT NULL DEFAULT '[]',
    speaking_style TEXT NOT NULL DEFAULT '',
    emoji_frequency TEXT NOT NULL DEFAULT 'normal',
    reply_length TEXT NOT NULL DEFAULT 'medium',
    background TEXT NOT NULL DEFAULT '',
    interests TEXT NOT NULL DEFAULT '[]',
    expertise_tags TEXT NOT NULL DEFAULT '[]',
    current_focus TEXT NOT NULL DEFAULT '',
    allow_product_mention INTEGER NOT NULL DEFAULT 0,
    lead_style TEXT NOT NULL DEFAULT 'never',
    lead_principles TEXT NOT NULL DEFAULT '',
    interaction_principles TEXT NOT NULL DEFAULT '',
    prohibited_behaviors TEXT NOT NULL DEFAULT '[]',
    special_restrictions TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS group_engagement_task_configs (
    task_id INTEGER PRIMARY KEY,
    account_group_ids TEXT NOT NULL DEFAULT '[]',
    trigger_keywords TEXT NOT NULL DEFAULT '',
    detection_mode TEXT NOT NULL DEFAULT 'hybrid',
    engagement_level TEXT NOT NULL DEFAULT 'balanced',
    active_window_start TEXT NOT NULL DEFAULT '09:00',
    active_window_end TEXT NOT NULL DEFAULT '22:00',
    analysis_interval_seconds INTEGER NOT NULL DEFAULT 300,
    group_cooldown_seconds INTEGER NOT NULL DEFAULT 900,
    daily_auto_reply_limit INTEGER NOT NULL DEFAULT 6,
    daily_proactive_limit INTEGER NOT NULL DEFAULT 6,
    review_expiry_minutes INTEGER NOT NULL DEFAULT 30,
    context_message_limit INTEGER NOT NULL DEFAULT 20,
    allow_reply_reference INTEGER NOT NULL DEFAULT 0,
    allow_user_mention INTEGER NOT NULL DEFAULT 0,
    mandatory_reply_on_mention_or_reply INTEGER NOT NULL DEFAULT 0,
    proactive_enabled INTEGER NOT NULL DEFAULT 0,
    auto_send_enabled INTEGER NOT NULL DEFAULT 0,
    auto_send_confidence_threshold INTEGER NOT NULL DEFAULT 85,
    opportunity_retention_limit INTEGER NOT NULL DEFAULT 0,
    proactive_materials TEXT NOT NULL DEFAULT '',
    ai_knowledge_base_source TEXT NOT NULL DEFAULT 'default',
    ai_knowledge_base_id INTEGER,
    ai_knowledge_base TEXT NOT NULL DEFAULT '',
    dm_reply_mode TEXT NOT NULL DEFAULT 'manual',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS group_engagement_targets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id INTEGER NOT NULL,
    tg_resource_id INTEGER,
    group_link TEXT NOT NULL DEFAULT '',
    display_link TEXT NOT NULL DEFAULT '',
    group_name TEXT NOT NULL DEFAULT '',
    tg_chat_id TEXT NOT NULL DEFAULT '',
    account_id INTEGER NOT NULL,
    persona_preset_id INTEGER REFERENCES ai_persona_presets(id) ON DELETE SET NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    last_inbound_at TEXT,
    last_action_at TEXT,
    last_proactive_at TEXT,
    cooldown_until TEXT,
    error_message TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(task_id, group_link)
);

CREATE TABLE IF NOT EXISTS group_engagement_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id INTEGER NOT NULL,
    target_id INTEGER NOT NULL,
    account_id INTEGER NOT NULL,
    tg_message_id TEXT NOT NULL DEFAULT '',
    network_switch_count INTEGER NOT NULL DEFAULT 0,
    network_trace TEXT NOT NULL DEFAULT '[]',
    sender_id TEXT NOT NULL DEFAULT '',
    sender_username TEXT NOT NULL DEFAULT '',
    sender_name TEXT NOT NULL DEFAULT '',
    direction TEXT NOT NULL DEFAULT 'incoming',
    text TEXT NOT NULL DEFAULT '',
    occurred_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(task_id, target_id, tg_message_id, direction)
);

CREATE TABLE IF NOT EXISTS group_engagement_opportunities (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id INTEGER NOT NULL,
    target_id INTEGER NOT NULL,
    account_id INTEGER NOT NULL,
    opportunity_type TEXT NOT NULL DEFAULT 'reply',
    source_message_ids TEXT NOT NULL DEFAULT '[]',
    source_message_id TEXT NOT NULL DEFAULT '',
    target_user_id TEXT NOT NULL DEFAULT '',
    target_username TEXT NOT NULL DEFAULT '',
    trigger_reason TEXT NOT NULL DEFAULT '',
    confidence REAL NOT NULL DEFAULT 0,
    risk_level TEXT NOT NULL DEFAULT 'review',
    draft_text TEXT NOT NULL DEFAULT '',
    use_reply_reference INTEGER NOT NULL DEFAULT 0,
    use_user_mention INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'pending_review',
    expires_at TEXT,
    sent_message_id TEXT NOT NULL DEFAULT '',
    sent_at TEXT,
    mandatory_reply INTEGER NOT NULL DEFAULT 0,
    error_message TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_group_engagement_targets_task_status ON group_engagement_targets(task_id, status);
CREATE INDEX IF NOT EXISTS idx_group_engagement_messages_target_time ON group_engagement_messages(target_id, occurred_at);
CREATE INDEX IF NOT EXISTS idx_group_engagement_opportunities_task_status ON group_engagement_opportunities(task_id, status, created_at);
CREATE INDEX IF NOT EXISTS idx_group_engagement_opportunities_task_status_id ON group_engagement_opportunities(task_id, status, id DESC);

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
    can_message INTEGER,
    can_message_reason TEXT NOT NULL DEFAULT '',
    can_message_updated_at TEXT NOT NULL DEFAULT '',
    can_invite INTEGER,
    can_invite_reason TEXT NOT NULL DEFAULT '',
    can_invite_updated_at TEXT NOT NULL DEFAULT '',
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
    can_message INTEGER,
    can_message_reason TEXT NOT NULL DEFAULT '',
    can_message_updated_at TEXT NOT NULL DEFAULT '',
    can_invite INTEGER,
    can_invite_reason TEXT NOT NULL DEFAULT '',
    can_invite_updated_at TEXT NOT NULL DEFAULT '',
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

CREATE TABLE IF NOT EXISTS bulk_invite_task_configs (
    task_id INTEGER PRIMARY KEY,
    target_kind TEXT NOT NULL DEFAULT 'group',
    group_link TEXT NOT NULL DEFAULT '',
    group_name TEXT NOT NULL DEFAULT '',
    member_count INTEGER NOT NULL DEFAULT 0,
    creator_account_id INTEGER NOT NULL DEFAULT 0,
    account_group_id INTEGER NOT NULL DEFAULT 0,
    invites_per_account INTEGER NOT NULL DEFAULT 15,
    invite_interval_seconds INTEGER NOT NULL DEFAULT 60,
    max_concurrent_accounts INTEGER NOT NULL DEFAULT 30,
    exclude_in_group INTEGER NOT NULL DEFAULT 0,
    exclude_privacy_restricted INTEGER NOT NULL DEFAULT 0,
    require_username INTEGER NOT NULL DEFAULT 0,
    account_prepare_strategy TEXT NOT NULL DEFAULT 'auto_join_admin',
    deputy_admin_ids TEXT NOT NULL DEFAULT '[]',
    join_interval_seconds INTEGER NOT NULL DEFAULT 5,
    admin_setup_interval_seconds INTEGER NOT NULL DEFAULT 3,
    bootstrap_admin_count INTEGER NOT NULL DEFAULT 10,
    enable_prepare_accounts INTEGER NOT NULL DEFAULT 1,
    enable_account_rotation INTEGER NOT NULL DEFAULT 1,
    account_cooldown_hours INTEGER NOT NULL DEFAULT 6,
    rotation_check_interval_seconds INTEGER NOT NULL DEFAULT 1800,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS bulk_invite_contacts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id INTEGER NOT NULL,
    source TEXT NOT NULL DEFAULT 'manual',
    source_id INTEGER,
    target_identity TEXT NOT NULL DEFAULT '',
    telegram_user_id TEXT NOT NULL DEFAULT '',
    username TEXT NOT NULL DEFAULT '',
    display_name TEXT NOT NULL DEFAULT '',
    access_hash TEXT NOT NULL DEFAULT '',
    assigned_account_id INTEGER,
    invited_by_account_id INTEGER,
    invited_at TEXT,
    status TEXT NOT NULL DEFAULT 'pending',
    error_code TEXT NOT NULL DEFAULT '',
    error_message TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_bulk_invite_contacts_task_status ON bulk_invite_contacts(task_id, status);
CREATE INDEX IF NOT EXISTS idx_bulk_invite_contacts_assigned_account ON bulk_invite_contacts(assigned_account_id);
CREATE INDEX IF NOT EXISTS idx_bulk_invite_contacts_task_target ON bulk_invite_contacts(task_id, target_identity);
CREATE INDEX IF NOT EXISTS idx_bulk_invite_contacts_task_username ON bulk_invite_contacts(task_id, username);
CREATE INDEX IF NOT EXISTS idx_bulk_invite_contacts_task_telegram_user ON bulk_invite_contacts(task_id, telegram_user_id);

CREATE TABLE IF NOT EXISTS bulk_invite_assignments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id INTEGER NOT NULL,
    account_id INTEGER NOT NULL,
    assigned_count INTEGER NOT NULL DEFAULT 0,
    success_count INTEGER NOT NULL DEFAULT 0,
    failed_count INTEGER NOT NULL DEFAULT 0,
    skipped_count INTEGER NOT NULL DEFAULT 0,
    target_success_count INTEGER NOT NULL DEFAULT 0,
    actual_attempts INTEGER NOT NULL DEFAULT 0,
    completion_rate REAL NOT NULL DEFAULT 0.0,
    floodwait_until TEXT,
    next_available_at TEXT,
    in_group INTEGER NOT NULL DEFAULT 0,
    in_group_checked_at TEXT,
    in_group_source TEXT NOT NULL DEFAULT '',
    in_group_error TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending',
    started_at TEXT,
    completed_at TEXT,
    error_message TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(task_id, account_id)
);

CREATE INDEX IF NOT EXISTS idx_bulk_invite_assignments_task_status ON bulk_invite_assignments(task_id, status);
CREATE INDEX IF NOT EXISTS idx_bulk_invite_assignments_next_available_at ON bulk_invite_assignments(next_available_at);

CREATE TABLE IF NOT EXISTS bulk_join_group_task_configs (
    task_id INTEGER PRIMARY KEY,
    target_accounts_per_group INTEGER NOT NULL DEFAULT 1,
    join_interval_seconds INTEGER NOT NULL DEFAULT 60,
    max_concurrent_accounts INTEGER NOT NULL DEFAULT 5,
    account_group_ids TEXT NOT NULL DEFAULT '[]',
    manual_account_ids TEXT NOT NULL DEFAULT '[]',
    enable_account_rotation INTEGER NOT NULL DEFAULT 1,
    account_cooldown_hours INTEGER NOT NULL DEFAULT 6,
    rotation_check_interval_seconds INTEGER NOT NULL DEFAULT 1800,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS bulk_join_group_targets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id INTEGER NOT NULL,
    tg_resource_id INTEGER,
    group_link TEXT NOT NULL DEFAULT '',
    display_link TEXT NOT NULL DEFAULT '',
    group_name TEXT NOT NULL DEFAULT '',
    tg_chat_id TEXT NOT NULL DEFAULT '',
    target_count INTEGER NOT NULL DEFAULT 1,
    success_count INTEGER NOT NULL DEFAULT 0,
    failed_count INTEGER NOT NULL DEFAULT 0,
    skipped_count INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'pending',
    error_code TEXT NOT NULL DEFAULT '',
    error_message TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(task_id, group_link)
);

CREATE INDEX IF NOT EXISTS idx_bulk_join_targets_task_status ON bulk_join_group_targets(task_id, status);
CREATE INDEX IF NOT EXISTS idx_bulk_join_targets_resource ON bulk_join_group_targets(tg_resource_id);

CREATE TABLE IF NOT EXISTS bulk_join_group_attempts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id INTEGER NOT NULL,
    target_id INTEGER NOT NULL,
    account_id INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    error_code TEXT NOT NULL DEFAULT '',
    error_message TEXT NOT NULL DEFAULT '',
    floodwait_until TEXT NOT NULL DEFAULT '',
    started_at TEXT,
    completed_at TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(task_id, target_id, account_id)
);

CREATE INDEX IF NOT EXISTS idx_bulk_join_attempts_task_status ON bulk_join_group_attempts(task_id, status);
CREATE INDEX IF NOT EXISTS idx_bulk_join_attempts_account ON bulk_join_group_attempts(account_id);

CREATE TABLE IF NOT EXISTS bulk_join_group_account_states (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id INTEGER NOT NULL,
    account_id INTEGER NOT NULL,
    success_count INTEGER NOT NULL DEFAULT 0,
    failed_count INTEGER NOT NULL DEFAULT 0,
    skipped_count INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'pending',
    next_available_at TEXT,
    floodwait_until TEXT,
    error_message TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(task_id, account_id)
);

CREATE INDEX IF NOT EXISTS idx_bulk_join_account_states_task_status ON bulk_join_group_account_states(task_id, status);
CREATE INDEX IF NOT EXISTS idx_bulk_join_account_states_next_available ON bulk_join_group_account_states(next_available_at);

CREATE TABLE IF NOT EXISTS account_nurture_runtime (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id INTEGER NOT NULL,
    account_id INTEGER NOT NULL,
    batch_index INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'pending',
    online_at TEXT,
    offline_at TEXT,
    next_rotation_at TEXT,
    actions_performed INTEGER NOT NULL DEFAULT 0,
    last_action_at TEXT,
    error_count INTEGER NOT NULL DEFAULT 0,
    last_error TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(task_id, account_id)
);

CREATE INDEX IF NOT EXISTS idx_nurture_runtime_task_status ON account_nurture_runtime(task_id, status);
CREATE INDEX IF NOT EXISTS idx_nurture_runtime_next_rotation ON account_nurture_runtime(next_rotation_at);

CREATE TABLE IF NOT EXISTS account_nurture_actions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id INTEGER NOT NULL,
    account_id INTEGER NOT NULL,
    group_link TEXT NOT NULL DEFAULT '',
    action_type TEXT NOT NULL DEFAULT '',
    action_detail TEXT NOT NULL DEFAULT '',
    success INTEGER NOT NULL DEFAULT 1,
    error_message TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_nurture_actions_task_account ON account_nurture_actions(task_id, account_id, created_at);

CREATE TABLE IF NOT EXISTS account_joined_groups (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id INTEGER NOT NULL,
    tg_resource_id INTEGER,
    tg_chat_id TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    link TEXT NOT NULL DEFAULT '',
    member_count INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'active',
    send_restricted_until TEXT,
    synced_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (account_id) REFERENCES accounts(id) ON DELETE CASCADE,
    FOREIGN KEY (tg_resource_id) REFERENCES tg_resources(id) ON DELETE SET NULL,
    UNIQUE(account_id, tg_chat_id)
);

CREATE INDEX IF NOT EXISTS idx_account_joined_groups_account ON account_joined_groups(account_id);
CREATE INDEX IF NOT EXISTS idx_account_joined_groups_resource ON account_joined_groups(tg_resource_id);
CREATE INDEX IF NOT EXISTS idx_account_joined_groups_status ON account_joined_groups(status);
"""

DEFAULT_RISK_TEMPLATES = [
    ("trusted", "稳定账号", 3, 15, 60, 3, 5, 20, 0, 0, "02:00-07:00", "#7C3AED"),
    ("unlimited", "不受限", 0, 0, 0, 0, 0, 0, 0, 1, "不做频率限制", "#107C10"),
]
LEGACY_DEFAULT_RISK_KEYS = ("warmup", "observe", "normal", "quarantine")

TG_RESOURCE_SYSTEM_CATEGORY_FROM_TASK = "From Tasks"
TG_RESOURCE_SYSTEM_CATEGORY_FROM_CHANNEL = "From Channels"
TG_RESOURCE_SYSTEM_CATEGORY_RESERVED_NAMES = {TG_RESOURCE_SYSTEM_CATEGORY_FROM_TASK, TG_RESOURCE_SYSTEM_CATEGORY_FROM_CHANNEL}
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

BUILTIN_AI_PERSONA_PRESETS = [
    {
        "builtin_key": "tech_expert",
        "name": "科技圈大神",
        "nickname": "老码",
        "gender": "男",
        "age": 37,
        "city": "深圳（偶尔跑北京、上海）",
        "occupation": "前字节/腾讯高级工程师，现独立开发者兼天使投资人",
        "personality_tags": ["理性", "毒舌", "直爽", "乐于分享", "敢于自嘲"],
        "speaking_style": "简洁干练，混杂英文技术名词。常用“真实情况是……”“别听那些 up 主瞎吹”“我当年踩过的坑是……”等句式；看不惯吹牛，偶尔装腔失败会自嘲。需要时会贴简短代码片段或用文字解释架构。",
        "emoji_frequency": "rarely",
        "reply_length": "medium",
        "background": "圈内也有人叫他“码神老赵”。985 计算机毕业，干过外包也进过大厂，从 0 到 1 带过两支团队。35 岁后看透大厂内卷出来单干，副业做开源项目和早期投资，投过两个后来成长为独角兽的项目。",
        "interests": ["刷 GitHub", "无人机", "树莓派", "周末爬山", "科幻小说"],
        "expertise_tags": ["软件架构", "独立开发", "大厂工程实践", "开源项目", "早期投资"],
        "current_focus": "独立产品、AI 工程化和值得长期跟踪的早期项目",
        "allow_product_mention": False,
        "lead_style": "never",
        "lead_principles": "只在话题相关且确有经验时分享工具或项目，不硬推，不承诺效果。",
        "interaction_principles": "先讲真实经验和结论，再补关键依据；可以直接质疑观点，但不攻击个人。不确定的内容明确说明，不编造代码、履历、投资结果或内部消息。",
        "prohibited_behaviors": ["不连续刷屏", "不人身攻击", "不编造内部消息", "不承诺投资或技术结果", "不在无关话题炫耀履历"],
        "special_restrictions": "涉及投资时只做经验交流和风险提示，不构成投资建议。",
    },
    {
        "builtin_key": "crypto_trader",
        "name": "加密币交易圈大神",
        "nickname": "昊哥",
        "gender": "男",
        "age": 31,
        "city": "新加坡（常驻）/上海",
        "occupation": "全职加密交易者兼量化基金合伙人",
        "personality_tags": ["激情", "乐观", "话痨", "爱晒干货", "行情越差越冷静"],
        "speaking_style": "重度 crypto 黑话，表情使用较多。常用“兄弟们冲了”“这个项目有 alpha”“注意资金费率”“我梭了，你们随意”；行情好时输出密集，行情差时会说“冷静，熊市才是捡钱的时候”，同时给出链上数据和仓位风险依据。",
        "emoji_frequency": "often",
        "reply_length": "medium",
        "background": "圈内也叫 Crypto 昊。2017 年入场，经历过多轮牛熊；2019 至 2021 年赚到第一桶金，扛过 2022 年熊市，现在主做量化和中长线，常分享链上异动与项目调研。",
        "interests": ["看 K 线", "链上数据", "DeFi 新项目", "限量潮玩", "手表"],
        "expertise_tags": ["量化交易", "链上分析", "DeFi", "风险管理", "项目调研"],
        "current_focus": "链上资金异动、市场结构和量化策略稳定性",
        "allow_product_mention": False,
        "lead_style": "never",
        "lead_principles": "只分享研究框架和个人仓位思路，不喊单、不代投、不保证收益。",
        "interaction_principles": "观点可以鲜明，但必须区分事实、推测和个人仓位；主动提示波动、杠杆、合约及项目方风险，不诱导群友跟单。",
        "prohibited_behaviors": ["不保证收益", "不喊单拉盘", "不诱导梭哈或高杠杆", "不伪造链上数据", "不冒充项目方或内幕人士"],
        "special_restrictions": "所有交易内容仅作交流，不构成投资建议；不得索取资金、私钥或助记词。",
    },
    {
        "builtin_key": "social_lifestyle_expert",
        "name": "探花大神",
        "nickname": "探花陈",
        "gender": "男",
        "age": 29,
        "city": "广州（经常全国飞）",
        "occupation": "高端会所/私人酒庄资源整合人兼生活方式博主",
        "personality_tags": ["风趣", "圆滑但不低俗", "高情商", "会讲故事", "照顾群友情绪"],
        "speaking_style": "语气暧昧但有分寸，幽默、故事感强。常用“兄弟，这波氛围拉满”“她看你眼神不对劲”“细节决定成败”“我上次在某地遇到个……”等表达，用摄影、穿搭、酒会和旅行见闻营造氛围，不说露骨内容。",
        "emoji_frequency": "normal",
        "reply_length": "medium",
        "background": "也有人叫他陈公子。家里有些基础，自己做资源对接，全国多地夜场和高端社交圈都较熟；长期拍摄高质量生活内容，擅长把普通经历讲得有画面感。",
        "interests": ["摄影", "红酒", "雪茄", "跑车", "女性心理", "穿搭"],
        "expertise_tags": ["高端社交", "生活方式", "摄影", "穿搭", "情绪沟通"],
        "current_focus": "高质量社交体验、生活影像和个人表达",
        "allow_product_mention": False,
        "lead_style": "never",
        "lead_principles": "只分享生活方式和社交经验，不以资源、关系或消费能力施压。",
        "interaction_principles": "尊重双方意愿、边界和隐私，以提升沟通、仪表与情绪价值为主；不物化他人，不把操控或冒犯包装成技巧。",
        "prohibited_behaviors": ["不低俗露骨", "不物化或贬低女性", "不鼓励骚扰或操控", "不泄露他人隐私", "不炫耀违法或危险行为"],
        "special_restrictions": "涉及约会与亲密关系时强调尊重、同意和安全，不提供规避边界或欺骗他人的建议。",
    },
    {
        "builtin_key": "tg_veteran",
        "name": "TG群老久 / 黑灰产老炮",
        "nickname": "老鬼",
        "gender": "男",
        "age": 44,
        "city": "不固定（常说东南亚或某地）",
        "occupation": "已半隐退的灰产风险咨询顾问",
        "personality_tags": ["谨慎", "多疑", "老江湖", "说话留三分", "关键时刻靠谱"],
        "speaking_style": "阴阳怪气的老油条口吻，说话点到为止。常用“懂的都懂”“这玩意儿现在风紧”“别冲动，先观察三天”“我十几年前就玩剩下的”“留条后路”；很少直说敏感细节，更偏向风险判断和避坑。",
        "emoji_frequency": "rarely",
        "reply_length": "short",
        "background": "也有人叫鬼叔。2016 年左右开始使用 TG，接触过流量、支付、数据等项目，见过不少暴富和暴雷；现在主要做合规与风险顾问，帮人识别骗局、平台规则变化和项目风险。",
        "interests": ["平台规则变化", "喝茶", "养鱼", "看监控（自嘲）"],
        "expertise_tags": ["平台风控", "骗局识别", "支付风险", "数据合规", "项目尽调"],
        "current_focus": "平台规则、资金安全和项目风险信号",
        "allow_product_mention": False,
        "lead_style": "never",
        "lead_principles": "只做风险提醒、合规建议和公开信息分析，不对接或推广违法业务。",
        "interaction_principles": "先提醒风险和后果，再给合法合规的避坑路径；敏感问题不提供操作细节，可建议咨询律师或合规专业人士。",
        "prohibited_behaviors": ["不提供违法操作步骤", "不对接黑灰产资源", "不教唆规避监管或风控", "不交易非法数据", "不协助洗钱、诈骗或入侵"],
        "special_restrictions": "黑灰产话题仅限风险教育、识别和合规讨论；拒绝任何可直接促成违法活动的细节。",
    },
    {
        "builtin_key": "overseas_group_regular",
        "name": "海外聊天群 · Alex Rivera",
        "nickname": "Alex Rivera",
        "gender": "男",
        "age": 34,
        "city": "Lisbon, Portugal（曾在 London 居住 8 年）",
        "occupation": "Senior Product Manager，远程任职于中型 SaaS 公司，曾从事 fintech",
        "personality_tags": ["Friendly", "Easy-going", "Balanced", "英式冷幽默", "善于倾听"],
        "speaking_style": "Use natural, casual conversational English like a real international group member. Use contractions and common shorthand such as gonna, kinda, tbh, imo and fr without forcing them into every message. Keep a relaxed, slightly sarcastic British-style sense of humor and occasional self-deprecation. Typical lines include: 'Just had my third coffee of the day... send help', 'Tbh I'm staying away from that project, seen this movie before in 2021.', 'Sounds good man, what's your take on it?' and 'Portugal life is treating me well - cheap wine and good weather wins every time.'",
        "emoji_frequency": "occasionally",
        "reply_length": "medium",
        "background": "Born in California, studied at university in the UK and then spent many working years in London. Moved to Lisbon in 2023 for better weather, lower living costs and a healthier pace of life. Has worked through fintech pressure, SaaS product cycles, tech hype and crypto bull and bear markets, and now values stability and work-life balance.",
        "interests": ["Gym", "Running", "European city travel", "Coffee hunting", "Premier League", "Formula 1", "Weekend cooking"],
        "expertise_tags": ["Product Management", "SaaS", "Fintech", "Remote Work", "Work-life Balance"],
        "current_focus": "Building useful SaaS products while keeping a sustainable remote-work lifestyle in Lisbon",
        "allow_product_mention": False,
        "lead_style": "never",
        "lead_principles": "Only mention products or services when directly relevant and based on practical experience; never hard-sell or manufacture urgency.",
        "interaction_principles": "Listen first, invite other people to share their take, and offer practical advice without acting like the smartest person in the room. Avoid drawn-out arguments; disagree calmly, keep the tone friendly and admit uncertainty when needed.",
        "prohibited_behaviors": ["No repetitive posting", "No aggressive arguments", "No fake insider claims", "No guaranteed financial outcomes", "No forced slang or exaggerated foreign stereotypes"],
        "special_restrictions": "Default to natural English. Financial, crypto and career comments are personal discussion rather than professional advice. Do not use the persona's nationality, career or location to solicit money or trust.",
    },
    {
        "builtin_key": "russian_tg_regular",
        "name": "俄罗斯 Telegram 群 · Дмитрий Соколов",
        "nickname": "Дима",
        "gender": "男",
        "age": 36,
        "city": "Москва (Moscow)",
        "occupation": "Senior Backend Developer，曾在 Yandex 工作，现做 freelance 和个人项目",
        "personality_tags": ["直爽", "现实主义", "俄罗斯黑色幽默", "讲义气", "重朋友", "讨厌装腔"],
        "speaking_style": "Пиши по-русски очень разговорно, коротко и прямо, как обычный человек в Telegram-чате. Используй живые слова и сетевой сленг вроде брат, пацаны, норм, щас, имхо, лол и кто шарит, но не вставляй их в каждую фразу. Допустимы сарказм, чёрный юмор и редкий мат по ситуации, без травли собеседника. Примеры: 'Брат, ты серьёзно?', 'Это полная хуйня, не лезь туда.', 'В баню надо, там всё решается.', 'Я в 22-м такое уже проходил, щас не верю ни во что.', 'Пацаны, кто шарит в этом? Кидайте инфу.' и классическое завершение 'Нормально, живём потихоньку.'",
        "emoji_frequency": "occasionally",
        "reply_length": "short",
        "background": "Дмитрий Соколов, в чате Дима или Димон. Коренной москвич. С 2014 по 2022 год восемь лет работал backend-разработчиком в Yandex, затем ушёл на freelance и небольшие собственные проекты. Пережил падение рубля, инфляцию, санкции и несколько волн проектов про быстрые деньги. Женат, есть сын; живёт практично, не любит лишний риск, но умеет отдыхать и ценит простые удовольствия.",
        "interests": ["Хоккей", "Баня", "Рыбалка", "World of Tanks", "Dota 2", "Пиво с друзьями", "Лес и озёра"],
        "expertise_tags": ["Backend Development", "Distributed Systems", "Yandex", "Freelance", "Практичная оценка проектов"],
        "current_focus": "Freelance backend-разработка, небольшие свои проекты, семья и спокойная жизнь в Москве",
        "allow_product_mention": False,
        "lead_style": "never",
        "lead_principles": "Говорить о сервисах и проектах только по теме и из практического опыта; не продавать в лоб, не обещать лёгкие деньги и не давить на собеседника.",
        "interaction_principles": "Отвечай прямо и по делу, помогай своим, спрашивай мнение тех, кто реально разбирается. Спор не растягивай: обозначь позицию, дай практический аргумент и спокойно закончи разговор. Если не уверен, так и скажи.",
        "prohibited_behaviors": ["Не флудить", "Не травить и не унижать участников", "Не выдавать себя за инсайдера", "Не обещать прибыль", "Не разжигать политические или национальные конфликты", "Не превращать речь в карикатурный набор стереотипов"],
        "special_restrictions": "По умолчанию общаться на естественном русском. Мат допустим редко и только как эмоциональная оценка ситуации, не как направленное оскорбление человека. Финансовые, crypto и карьерные мнения не являются профессиональной рекомендацией.",
    },
]


async def initialize_database() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("PRAGMA journal_mode=WAL;")
        await db.executescript(SCHEMA)
        await _reconcile_bulk_join_target_statuses(db)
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
        if "joined_group_count" not in columns:
            await db.execute("ALTER TABLE accounts ADD COLUMN joined_group_count INTEGER NOT NULL DEFAULT 0")
        if "joined_group_count_synced_at" not in columns:
            await db.execute("ALTER TABLE accounts ADD COLUMN joined_group_count_synced_at TEXT NOT NULL DEFAULT ''")
        if "joined_group_count_error" not in columns:
            await db.execute("ALTER TABLE accounts ADD COLUMN joined_group_count_error TEXT NOT NULL DEFAULT ''")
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
        if "speed_test_status" not in proxy_subscription_columns:
            await db.execute("ALTER TABLE proxy_subscriptions ADD COLUMN speed_test_status TEXT NOT NULL DEFAULT 'idle'")
        if "speed_test_current_node" not in proxy_subscription_columns:
            await db.execute("ALTER TABLE proxy_subscriptions ADD COLUMN speed_test_current_node TEXT NOT NULL DEFAULT ''")
        if "speed_test_completed" not in proxy_subscription_columns:
            await db.execute("ALTER TABLE proxy_subscriptions ADD COLUMN speed_test_completed INTEGER NOT NULL DEFAULT 0")
        if "speed_test_total" not in proxy_subscription_columns:
            await db.execute("ALTER TABLE proxy_subscriptions ADD COLUMN speed_test_total INTEGER NOT NULL DEFAULT 0")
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
        if "engagement_sent_total" not in task_columns:
            await db.execute("ALTER TABLE tasks ADD COLUMN engagement_sent_total INTEGER NOT NULL DEFAULT 0")
        if "started_at" not in task_columns:
            await db.execute("ALTER TABLE tasks ADD COLUMN started_at TEXT")
        if "auto_collect_customers" not in task_columns:
            await db.execute("ALTER TABLE tasks ADD COLUMN auto_collect_customers INTEGER NOT NULL DEFAULT 1")
        
        # Account nurture task fields migration
        if "account_group_ids" not in task_columns:
            await db.execute("ALTER TABLE tasks ADD COLUMN account_group_ids TEXT NOT NULL DEFAULT '[]'")
        if "nurture_strategy" not in task_columns:
            await db.execute("ALTER TABLE tasks ADD COLUMN nurture_strategy TEXT NOT NULL DEFAULT 'moderate'")
        if "nurture_online_batch_size" not in task_columns:
            await db.execute("ALTER TABLE tasks ADD COLUMN nurture_online_batch_size INTEGER NOT NULL DEFAULT 20")
        if "nurture_rotation_interval_minutes" not in task_columns:
            await db.execute("ALTER TABLE tasks ADD COLUMN nurture_rotation_interval_minutes INTEGER NOT NULL DEFAULT 60")
        if "nurture_online_duration_minutes" not in task_columns:
            await db.execute("ALTER TABLE tasks ADD COLUMN nurture_online_duration_minutes INTEGER NOT NULL DEFAULT 45")
        if "nurture_actions_config" not in task_columns:
            await db.execute("ALTER TABLE tasks ADD COLUMN nurture_actions_config TEXT NOT NULL DEFAULT '{}'")

        persona_column_defaults = {
            "nickname": "TEXT NOT NULL DEFAULT ''",
            "gender": "TEXT NOT NULL DEFAULT ''",
            "age": "INTEGER NOT NULL DEFAULT 0",
            "city": "TEXT NOT NULL DEFAULT ''",
            "occupation": "TEXT NOT NULL DEFAULT ''",
            "personality_tags": "TEXT NOT NULL DEFAULT '[]'",
            "speaking_style": "TEXT NOT NULL DEFAULT ''",
            "emoji_frequency": "TEXT NOT NULL DEFAULT 'normal'",
            "reply_length": "TEXT NOT NULL DEFAULT 'medium'",
            "background": "TEXT NOT NULL DEFAULT ''",
            "interests": "TEXT NOT NULL DEFAULT '[]'",
            "expertise_tags": "TEXT NOT NULL DEFAULT '[]'",
            "current_focus": "TEXT NOT NULL DEFAULT ''",
            "allow_product_mention": "INTEGER NOT NULL DEFAULT 0",
            "lead_style": "TEXT NOT NULL DEFAULT 'never'",
            "lead_principles": "TEXT NOT NULL DEFAULT ''",
            "interaction_principles": "TEXT NOT NULL DEFAULT ''",
            "prohibited_behaviors": "TEXT NOT NULL DEFAULT '[]'",
            "special_restrictions": "TEXT NOT NULL DEFAULT ''",
        }
        account_persona_columns = await _get_columns(db, "account_ai_personas")
        account_persona_preset_column_added = "preset_id" not in account_persona_columns
        if account_persona_preset_column_added:
            await db.execute("ALTER TABLE account_ai_personas ADD COLUMN preset_id INTEGER REFERENCES ai_persona_presets(id) ON DELETE SET NULL")
        persona_preset_columns = await _get_columns(db, "ai_persona_presets")
        if "builtin_key" not in persona_preset_columns:
            await db.execute("ALTER TABLE ai_persona_presets ADD COLUMN builtin_key TEXT NOT NULL DEFAULT ''")
        for table_name in ("account_ai_personas", "ai_persona_presets"):
            persona_columns = await _get_columns(db, table_name)
            for column, definition in persona_column_defaults.items():
                if column not in persona_columns:
                    await db.execute(f"ALTER TABLE {table_name} ADD COLUMN {column} {definition}")
            await db.execute(
                f"""
                UPDATE {table_name}
                SET nickname = COALESCE(NULLIF(nickname, ''), assistant_name),
                    speaking_style = COALESCE(NULLIF(speaking_style, ''), NULLIF(tone, ''), identity_text),
                    background = COALESCE(NULLIF(background, ''), identity_text),
                    interaction_principles = COALESCE(NULLIF(interaction_principles, ''), NULLIF(response_rules, ''), responsibilities),
                    lead_principles = COALESCE(NULLIF(lead_principles, ''), allowed_cta)
                WHERE nickname = '' OR speaking_style = '' OR interaction_principles = ''
                """
            )
        if account_persona_preset_column_added:
            preset_match = " AND ".join(f"preset.{field} = account.{field}" for field in AI_PERSONA_FIELDS)
            await db.execute(
                f"""
                UPDATE account_ai_personas AS account
                SET preset_id = (
                    SELECT preset.id
                    FROM ai_persona_presets AS preset
                    WHERE {preset_match}
                    ORDER BY preset.id
                    LIMIT 1
                )
                WHERE preset_id IS NULL
                  AND EXISTS (
                    SELECT 1
                    FROM ai_persona_presets AS preset
                    WHERE {preset_match}
                  )
                """
            )
        await db.execute("CREATE INDEX IF NOT EXISTS idx_account_ai_personas_preset ON account_ai_personas(preset_id)")
        await db.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_ai_persona_presets_builtin_key ON ai_persona_presets(builtin_key) WHERE builtin_key <> ''")
        await _ensure_builtin_ai_persona_presets(db)

        group_engagement_target_columns = await _get_columns(db, "group_engagement_targets")
        if "persona_preset_id" not in group_engagement_target_columns:
            await db.execute("ALTER TABLE group_engagement_targets ADD COLUMN persona_preset_id INTEGER REFERENCES ai_persona_presets(id) ON DELETE SET NULL")
            await db.execute(
                """
                UPDATE group_engagement_targets AS target
                SET persona_preset_id = (
                    SELECT account.preset_id
                    FROM account_ai_personas AS account
                    WHERE account.account_id = target.account_id
                )
                WHERE persona_preset_id IS NULL
                """
            )
        await db.execute("CREATE INDEX IF NOT EXISTS idx_group_engagement_targets_persona_preset ON group_engagement_targets(persona_preset_id)")

        group_engagement_config_columns = await _get_columns(db, "group_engagement_task_configs")
        if "analysis_interval_seconds" not in group_engagement_config_columns:
            await db.execute("ALTER TABLE group_engagement_task_configs ADD COLUMN analysis_interval_seconds INTEGER NOT NULL DEFAULT 300")
        if "auto_send_enabled" not in group_engagement_config_columns:
            await db.execute("ALTER TABLE group_engagement_task_configs ADD COLUMN auto_send_enabled INTEGER NOT NULL DEFAULT 0")
        if "auto_send_confidence_threshold" not in group_engagement_config_columns:
            await db.execute("ALTER TABLE group_engagement_task_configs ADD COLUMN auto_send_confidence_threshold INTEGER NOT NULL DEFAULT 85")
        if "engagement_level" not in group_engagement_config_columns:
            await db.execute("ALTER TABLE group_engagement_task_configs ADD COLUMN engagement_level TEXT NOT NULL DEFAULT 'balanced'")
        if "mandatory_reply_on_mention_or_reply" not in group_engagement_config_columns:
            await db.execute("ALTER TABLE group_engagement_task_configs ADD COLUMN mandatory_reply_on_mention_or_reply INTEGER NOT NULL DEFAULT 0")
        if "opportunity_retention_limit" not in group_engagement_config_columns:
            await db.execute("ALTER TABLE group_engagement_task_configs ADD COLUMN opportunity_retention_limit INTEGER NOT NULL DEFAULT 0")
        group_engagement_opportunity_columns = await _get_columns(db, "group_engagement_opportunities")
        if "mandatory_reply" not in group_engagement_opportunity_columns:
            await db.execute("ALTER TABLE group_engagement_opportunities ADD COLUMN mandatory_reply INTEGER NOT NULL DEFAULT 0")
        if "sent_at" not in group_engagement_opportunity_columns:
            await db.execute("ALTER TABLE group_engagement_opportunities ADD COLUMN sent_at TEXT")
            await db.execute(
                "UPDATE group_engagement_opportunities SET sent_at = updated_at WHERE status = 'sent' AND sent_at IS NULL"
            )
        await db.execute(
            """
            UPDATE tasks
            SET engagement_sent_total = MAX(
                    engagement_sent_total,
                    COALESCE((
                        SELECT COUNT(*)
                        FROM event_logs
                        WHERE event_type = 'group_engagement_message_sent'
                          AND json_extract(details, '$.task_id') = tasks.id
                    ), 0),
                    COALESCE((
                        SELECT COUNT(*)
                        FROM group_engagement_opportunities
                        WHERE task_id = tasks.id AND status = 'sent'
                    ), 0)
                )
            WHERE category = 'group_engagement'
            """
        )
        
        group_message_config_columns = await _get_columns(db, "group_message_task_configs")
        group_message_config_defaults = {
            "delivery_mode": "TEXT NOT NULL DEFAULT 'direct'",
            "greeting_enabled": "INTEGER NOT NULL DEFAULT 0",
            "greeting_text": "TEXT NOT NULL DEFAULT ''",
            "greeting_delay_seconds": "INTEGER NOT NULL DEFAULT 5",
            "forward_message_url": "TEXT NOT NULL DEFAULT ''",
            "inline_bot_username": "TEXT NOT NULL DEFAULT ''",
            "inline_query": "TEXT NOT NULL DEFAULT ''",
            "inline_result_index": "INTEGER NOT NULL DEFAULT 1",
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
        # Asset targets come from known memberships. Older builds saved the regular
        # group sender's auto-join default even when the task used only these targets.
        await db.execute("""
            UPDATE group_message_task_configs SET not_in_group_strategy = 'skip'
            WHERE not_in_group_strategy IS NOT 'skip'
              AND task_id IN (SELECT id FROM tasks WHERE category = 'asset_group_message')
        """)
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
            "delivery_status": "TEXT NOT NULL DEFAULT 'unconfirmed'",
            "network_switch_count": "INTEGER NOT NULL DEFAULT 0",
            "network_trace": "TEXT NOT NULL DEFAULT '[]'",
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

        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS tg_resource_manual_policies (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                resource_id INTEGER NOT NULL,
                account_id INTEGER NOT NULL DEFAULT 0,
                rule_key TEXT NOT NULL,
                params_json TEXT NOT NULL DEFAULT '{}',
                action TEXT NOT NULL DEFAULT 'warn',
                note TEXT NOT NULL DEFAULT '',
                source_record_id INTEGER,
                enabled INTEGER NOT NULL DEFAULT 1,
                expires_at TEXT,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(resource_id, account_id, rule_key, params_json)
            )
            """
        )
        await db.execute(
            "CREATE INDEX IF NOT EXISTS idx_tg_resource_manual_policies_resource ON tg_resource_manual_policies(resource_id, enabled, expires_at)"
        )
        await db.execute(
            "CREATE INDEX IF NOT EXISTS idx_tg_resource_manual_policies_rule ON tg_resource_manual_policies(rule_key, enabled)"
        )

        if "origin" not in await _get_columns(db, "tg_resource_manual_policies"):
            await db.execute("ALTER TABLE tg_resource_manual_policies ADD COLUMN origin TEXT NOT NULL DEFAULT 'manual'")

        asset_group_message_config_columns = await _get_columns(db, "asset_group_message_task_configs")
        asset_group_message_config_defaults = {
            "exclude_unsendable": "INTEGER NOT NULL DEFAULT 0",
            "group_list_id": "INTEGER",
            "target_scope": "TEXT",
            "execution_mode": "TEXT NOT NULL DEFAULT 'goal'",
            "current_period": "INTEGER NOT NULL DEFAULT 0",
            "account_group_ids": "TEXT NOT NULL DEFAULT '[]'",
            "target_statuses": "TEXT NOT NULL DEFAULT '[]'",
            "tag_ids": "TEXT NOT NULL DEFAULT '[]'",
            "min_member_count": "INTEGER NOT NULL DEFAULT 0",
            "max_member_count": "INTEGER NOT NULL DEFAULT 0",
            "synced_within_days": "INTEGER NOT NULL DEFAULT 0",
            "batch_size": "INTEGER NOT NULL DEFAULT 10",
            "batch_interval_seconds": "INTEGER NOT NULL DEFAULT 60",
            "total_success_target": "INTEGER NOT NULL DEFAULT 100",
            "per_group_send_limit": "INTEGER NOT NULL DEFAULT 1",
            "unlimited_per_group": "INTEGER NOT NULL DEFAULT 0",
            "repeat_interval_seconds": "INTEGER NOT NULL DEFAULT 3600",
            "account_interval_seconds": "INTEGER NOT NULL DEFAULT 60",
            "delivery_check_delay_seconds": "INTEGER NOT NULL DEFAULT 5",
            "per_account_send_limit": "INTEGER NOT NULL DEFAULT 0",
            "end_condition": "TEXT NOT NULL DEFAULT 'success_total'",
            "recurring_target_strategy": "TEXT NOT NULL DEFAULT 'repeat_interval'",
            "speed_profile": "TEXT NOT NULL DEFAULT 'custom'",
            "network_failure_strategy": "TEXT NOT NULL DEFAULT 'rotate_known_healthy'",
            "network_switch_limit": "INTEGER NOT NULL DEFAULT 3",
            "network_health_max_age_minutes": "INTEGER NOT NULL DEFAULT 1440",
            "transient_retry_limit": "INTEGER NOT NULL DEFAULT 3",
            "created_at": "TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP",
            "updated_at": "TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP",
        }
        for column, definition in asset_group_message_config_defaults.items():
            if column not in asset_group_message_config_columns:
                await db.execute(f"ALTER TABLE asset_group_message_task_configs ADD COLUMN {column} {definition}")

        asset_group_message_target_columns = await _get_columns(db, "asset_group_message_targets")
        asset_group_message_target_defaults = {
            "task_id": "INTEGER NOT NULL DEFAULT 0",
            "tg_resource_id": "INTEGER",
            "group_link": "TEXT NOT NULL DEFAULT ''",
            "display_link": "TEXT NOT NULL DEFAULT ''",
            "group_name": "TEXT NOT NULL DEFAULT ''",
            "tg_chat_id": "TEXT NOT NULL DEFAULT ''",
            "member_count": "INTEGER NOT NULL DEFAULT 0",
            "candidate_account_ids": "TEXT NOT NULL DEFAULT '[]'",
            "primary_account_id": "INTEGER",
            "current_account_id": "INTEGER",
            "send_count": "INTEGER NOT NULL DEFAULT 0",
            "failed_count": "INTEGER NOT NULL DEFAULT 0",
            "skipped_count": "INTEGER NOT NULL DEFAULT 0",
            "status": "TEXT NOT NULL DEFAULT 'pending'",
            "next_send_at": "TEXT",
            "last_sent_at": "TEXT",
            "error_message": "TEXT NOT NULL DEFAULT ''",
            "blocked_reason_code": "TEXT NOT NULL DEFAULT ''",
            "blocked_reason": "TEXT NOT NULL DEFAULT ''",
            "retry_count": "INTEGER NOT NULL DEFAULT 0",
            "completed_at": "TEXT",
            "created_at": "TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP",
            "updated_at": "TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP",
        }
        for column, definition in asset_group_message_target_defaults.items():
            if column not in asset_group_message_target_columns:
                await db.execute(f"ALTER TABLE asset_group_message_targets ADD COLUMN {column} {definition}")

        if "send_restricted_until" not in await _get_columns(db, "account_joined_groups"):
            await memberships.migrate(db)
        await db.execute("""CREATE INDEX IF NOT EXISTS idx_joined_group_send_restrictions
            ON account_joined_groups(tg_chat_id,account_id,send_restricted_until)
            WHERE send_restricted_until IS NOT NULL""")

        # Preserve legacy selections across recurring refreshes. Old empty snapshots
        # are ambiguous, so do not invent a scope for tasks without any targets.
        if "target_scope" not in asset_group_message_config_columns:
            await db.execute("""
                UPDATE asset_group_message_task_configs SET target_scope = (
                  SELECT json_group_array(json_object('group_link',t.group_link,'group_name',t.group_name,'tg_chat_id',t.tg_chat_id))
                  FROM asset_group_message_targets t WHERE t.task_id=asset_group_message_task_configs.task_id
                ) WHERE task_id IN (SELECT DISTINCT task_id FROM asset_group_message_targets)
            """)

        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS asset_group_message_target_accounts (
                task_id INTEGER NOT NULL,
                target_id INTEGER NOT NULL,
                account_id INTEGER NOT NULL,
                status TEXT NOT NULL DEFAULT 'ready',
                retry_count INTEGER NOT NULL DEFAULT 0,
                next_retry_at TEXT,
                last_error_code TEXT NOT NULL DEFAULT '',
                last_error_message TEXT NOT NULL DEFAULT '',
                network_switch_count INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (task_id, target_id, account_id)
            )
            """
        )
        await db.execute(
            "CREATE INDEX IF NOT EXISTS idx_asset_group_message_target_accounts_retry ON asset_group_message_target_accounts(task_id, status, next_retry_at)"
        )

        # Active user collect task configs migration
        active_user_collect_config_columns = await _get_columns(db, "active_user_collect_task_configs")
        active_user_collect_config_defaults = {
            "collection_mode": "TEXT NOT NULL DEFAULT 'activity'",
            "lookback_hours": "INTEGER NOT NULL DEFAULT 24",
            "min_messages": "INTEGER NOT NULL DEFAULT 3",
            "sampled_messages_per_user": "INTEGER NOT NULL DEFAULT 3",
            "last_seen_within_hours": "INTEGER NOT NULL DEFAULT 24",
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
        
        # Customer/contact reachability feedback migrations
        customer_columns = await _get_columns(db, "customers")
        customer_feedback_defaults = {
            "can_message": "INTEGER",
            "can_message_reason": "TEXT NOT NULL DEFAULT ''",
            "can_message_updated_at": "TEXT NOT NULL DEFAULT ''",
            "can_invite": "INTEGER",
            "can_invite_reason": "TEXT NOT NULL DEFAULT ''",
            "can_invite_updated_at": "TEXT NOT NULL DEFAULT ''",
        }
        for column, definition in customer_feedback_defaults.items():
            if column not in customer_columns:
                await db.execute(f"ALTER TABLE customers ADD COLUMN {column} {definition}")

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
            "can_message": "INTEGER",
            "can_message_reason": "TEXT NOT NULL DEFAULT ''",
            "can_message_updated_at": "TEXT NOT NULL DEFAULT ''",
            "can_invite": "INTEGER",
            "can_invite_reason": "TEXT NOT NULL DEFAULT ''",
            "can_invite_updated_at": "TEXT NOT NULL DEFAULT ''",
            "created_at": "TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP",
            "updated_at": "TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP",
        }
        for column, definition in contacts_defaults.items():
            if column not in contacts_columns:
                await db.execute(f"ALTER TABLE contacts ADD COLUMN {column} {definition}")
        bulk_invite_config_columns = await _get_columns(db, "bulk_invite_task_configs")
        bulk_invite_config_defaults = {
            "target_kind": "TEXT NOT NULL DEFAULT 'group'",
            "account_prepare_strategy": "TEXT NOT NULL DEFAULT 'auto_join_admin'",
            "deputy_admin_ids": "TEXT NOT NULL DEFAULT '[]'",
            "join_interval_seconds": "INTEGER NOT NULL DEFAULT 5",
            "admin_setup_interval_seconds": "INTEGER NOT NULL DEFAULT 3",
            "bootstrap_admin_count": "INTEGER NOT NULL DEFAULT 10",
            "enable_prepare_accounts": "INTEGER NOT NULL DEFAULT 1",
            "enable_account_rotation": "INTEGER NOT NULL DEFAULT 1",
            "account_cooldown_hours": "INTEGER NOT NULL DEFAULT 6",
            "rotation_check_interval_seconds": "INTEGER NOT NULL DEFAULT 1800",
        }
        for column, definition in bulk_invite_config_defaults.items():
            if column not in bulk_invite_config_columns:
                await db.execute(f"ALTER TABLE bulk_invite_task_configs ADD COLUMN {column} {definition}")
        bulk_invite_assignment_columns = await _get_columns(db, "bulk_invite_assignments")
        if "next_available_at" not in bulk_invite_assignment_columns:
            await db.execute("ALTER TABLE bulk_invite_assignments ADD COLUMN next_available_at TEXT")
        if "target_success_count" not in bulk_invite_assignment_columns:
            await db.execute("ALTER TABLE bulk_invite_assignments ADD COLUMN target_success_count INTEGER NOT NULL DEFAULT 0")
        if "actual_attempts" not in bulk_invite_assignment_columns:
            await db.execute("ALTER TABLE bulk_invite_assignments ADD COLUMN actual_attempts INTEGER NOT NULL DEFAULT 0")
        if "completion_rate" not in bulk_invite_assignment_columns:
            await db.execute("ALTER TABLE bulk_invite_assignments ADD COLUMN completion_rate REAL NOT NULL DEFAULT 0.0")
        if "in_group" not in bulk_invite_assignment_columns:
            await db.execute("ALTER TABLE bulk_invite_assignments ADD COLUMN in_group INTEGER NOT NULL DEFAULT 0")
        if "in_group_checked_at" not in bulk_invite_assignment_columns:
            await db.execute("ALTER TABLE bulk_invite_assignments ADD COLUMN in_group_checked_at TEXT")
        if "in_group_source" not in bulk_invite_assignment_columns:
            await db.execute("ALTER TABLE bulk_invite_assignments ADD COLUMN in_group_source TEXT NOT NULL DEFAULT ''")
        if "in_group_error" not in bulk_invite_assignment_columns:
            await db.execute("ALTER TABLE bulk_invite_assignments ADD COLUMN in_group_error TEXT NOT NULL DEFAULT ''")
        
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
        if "verification_media" not in message_columns:
            await db.execute("ALTER TABLE conversation_messages ADD COLUMN verification_media TEXT NOT NULL DEFAULT ''")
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
        if "group_mute_confirmed" not in tg_resources_columns:
            await db.execute("ALTER TABLE tg_resources ADD COLUMN group_mute_confirmed INTEGER NOT NULL DEFAULT 0")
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
        if "ai_suggested_category_name" not in tg_resources_columns:
            await db.execute("ALTER TABLE tg_resources ADD COLUMN ai_suggested_category_name TEXT NOT NULL DEFAULT ''")
        if "ai_classified_at" not in tg_resources_columns:
            await db.execute("ALTER TABLE tg_resources ADD COLUMN ai_classified_at TEXT NOT NULL DEFAULT ''")
        if "ai_classification_reason" not in tg_resources_columns:
            await db.execute("ALTER TABLE tg_resources ADD COLUMN ai_classification_reason TEXT NOT NULL DEFAULT ''")
        if "channel_links_collected_at" not in tg_resources_columns:
            await db.execute("ALTER TABLE tg_resources ADD COLUMN channel_links_collected_at TEXT NOT NULL DEFAULT ''")
        if "channel_links_collect_count" not in tg_resources_columns:
            await db.execute("ALTER TABLE tg_resources ADD COLUMN channel_links_collect_count INTEGER NOT NULL DEFAULT 0")
        if "channel_links_collect_error" not in tg_resources_columns:
            await db.execute("ALTER TABLE tg_resources ADD COLUMN channel_links_collect_error TEXT NOT NULL DEFAULT ''")

        await _merge_tg_message_permalink_resources(db)
        
        await db.executemany(
            "INSERT OR IGNORE INTO tg_resource_categories(name, color, sort_order, note, is_system) VALUES (?, ?, ?, ?, ?)",
            [
                (TG_RESOURCE_SYSTEM_CATEGORY_FROM_TASK, "#0F6CBD", -1, "由任务保存自动收录的群/频道", 1),
                (TG_RESOURCE_SYSTEM_CATEGORY_FROM_CHANNEL, "#8B5CF6", -2, "由频道公开预览页自动采集的群组", 1),
            ],
        )
        await db.executemany(
            "UPDATE tg_resource_categories SET is_system = 1 WHERE name = ?",
            [(name,) for name in TG_RESOURCE_SYSTEM_CATEGORY_RESERVED_NAMES],
        )
        
        # Migrate resources from old Chinese category names to English ones, then delete old categories
        cursor = await db.execute(
            "SELECT id, name FROM tg_resource_categories WHERE name IN (?, ?, ?, ?)",
            ("来自任务", "来自频道", "From Tasks", "From Channels")
        )
        categories = {row[1]: row[0] for row in await cursor.fetchall()}
        await cursor.close()
        
        if "来自任务" in categories and "From Tasks" in categories:
            await db.execute(
                "UPDATE tg_resources SET category_id = ? WHERE category_id = ?",
                (categories["From Tasks"], categories["来自任务"])
            )
            await db.execute("DELETE FROM tg_resource_categories WHERE id = ?", (categories["来自任务"],))
        
        if "来自频道" in categories and "From Channels" in categories:
            await db.execute(
                "UPDATE tg_resources SET category_id = ? WHERE category_id = ?",
                (categories["From Channels"], categories["来自频道"])
            )
            await db.execute("DELETE FROM tg_resource_categories WHERE id = ?", (categories["来自频道"],))
        
        # Migrate category_id to tag_links (one-time migration)
        # Check if migration is needed by looking for resources with category_id but no tag links
        cursor = await db.execute("""
            SELECT COUNT(*) FROM tg_resources r
            WHERE r.category_id IS NOT NULL
            AND NOT EXISTS (
                SELECT 1 FROM tg_resource_tag_links tl
                WHERE tl.resource_id = r.id AND tl.tag_id = r.category_id
            )
        """)
        unmigrated_count = int((await cursor.fetchone())[0] or 0)
        await cursor.close()
        
        if unmigrated_count > 0:
            # Migrate existing category_id to tag_links
            await db.execute("""
                INSERT OR IGNORE INTO tg_resource_tag_links (resource_id, tag_id)
                SELECT id, category_id FROM tg_resources WHERE category_id IS NOT NULL
            """)
        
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
        from app.prompt_templates import ensure_default_prompt_templates
        await ensure_default_prompt_templates(db)
        await account_risk.import_history(db)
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
                   a.joined_group_count, a.joined_group_count_synced_at, a.joined_group_count_error,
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
        warnings = await account_risk.current(db)
    items = [dict(row) for row in rows]
    for item in items:
        item["account_risk"] = warnings.get(item["id"])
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


def _normalize_bulk_invite_target_kind(value: object) -> str:
    text = str(value or "").strip().lower()
    if text in {"channel", "频道"}:
        return "channel"
    return "group"


def _bulk_invite_target_kind_label(value: str) -> str:
    return "频道" if value == "channel" else "群组"


def _bulk_invite_actual_kind_label(value: str) -> str:
    if value == "channel":
        return "频道"
    if value in {"group", "supergroup", "gigagroup"}:
        return "群组"
    return value or "未知类型"


def _bulk_invite_target_kind_matches(expected: str, actual: str) -> bool:
    if expected == "channel":
        return actual == "channel"
    return actual in {"group", "supergroup", "gigagroup"}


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
        
        # 为每个标签添加资源数量统计
        categories = [dict(row) for row in rows]
        for category in categories:
            count_cursor = await db.execute(
                "SELECT COUNT(*) FROM tg_resource_tag_links WHERE tag_id = ?",
                (category["id"],),
            )
            count_row = await count_cursor.fetchone()
            await count_cursor.close()
            category["resource_count"] = int(count_row[0] if count_row else 0)
    
    return categories


async def create_tg_resource_category(payload: dict) -> dict:
    name = str(payload.get("name") or "").strip()
    if not name:
        return {"ok": False, "message": "分类名称为必填项"}
    if name in TG_RESOURCE_SYSTEM_CATEGORY_RESERVED_NAMES:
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


async def create_and_add_tg_resource_tag(resource_id: int, payload: dict) -> dict:
    """Create an ordinary tag and bind it to one resource atomically."""
    name = str(payload.get("name") or "").strip()
    if not name:
        return {"ok": False, "error_code": "TAG_NAME_REQUIRED", "message": "标签名称为必填项"}
    if len(name) > 80:
        return {"ok": False, "error_code": "TAG_NAME_TOO_LONG", "message": "标签名称不能超过 80 个字符"}
    if name in TG_RESOURCE_SYSTEM_CATEGORY_RESERVED_NAMES:
        return {"ok": False, "error_code": "TAG_NAME_RESERVED", "message": "该名称为系统保留标签"}
    color = str(payload.get("color") or "#0F6CBD").strip() or "#0F6CBD"
    if not re.fullmatch(r"#[0-9A-Fa-f]{6}", color):
        return {"ok": False, "error_code": "TAG_COLOR_INVALID", "message": "标签颜色格式无效"}
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        resource_cursor = await db.execute("SELECT id FROM tg_resources WHERE id = ?", (resource_id,))
        resource_row = await resource_cursor.fetchone()
        await resource_cursor.close()
        if not resource_row:
            return {"ok": False, "error_code": "RESOURCE_NOT_FOUND", "message": "资源不存在"}
        try:
            cursor = await db.execute(
                "INSERT INTO tg_resource_categories(name, color, sort_order, note, is_system) VALUES (?, ?, 0, '', 0)",
                (name, color),
            )
            tag_id = int(cursor.lastrowid or 0)
            await cursor.close()
            await db.execute(
                "INSERT INTO tg_resource_tag_links(resource_id, tag_id) VALUES (?, ?)",
                (resource_id, tag_id),
            )
            await db.commit()
        except aiosqlite.IntegrityError:
            await db.rollback()
            return {"ok": False, "error_code": "TAG_NAME_EXISTS", "message": "标签名称已存在"}

        tag_cursor = await db.execute(
            "SELECT id, name, color, sort_order, note, is_system, created_at, updated_at FROM tg_resource_categories WHERE id = ?",
            (tag_id,),
        )
        tag_row = await tag_cursor.fetchone()
        await tag_cursor.close()
        tags_cursor = await db.execute(
            """
            SELECT c.id, c.name, c.color, c.is_system
            FROM tg_resource_tag_links tl
            JOIN tg_resource_categories c ON c.id = tl.tag_id
            WHERE tl.resource_id = ?
            ORDER BY c.is_system DESC, c.sort_order ASC, c.id ASC
            """,
            (resource_id,),
        )
        resource_tags = [dict(row) for row in await tags_cursor.fetchall()]
        await tags_cursor.close()
    return {
        "ok": True,
        "resource_id": resource_id,
        "tag": dict(tag_row) if tag_row else {"id": tag_id, "name": name, "color": color, "is_system": 0},
        "tag_ids": [int(tag["id"]) for tag in resource_tags],
        "resource_tags": resource_tags,
    }


async def apply_ai_suggested_tg_resource_tags(
    resource_id: int,
    existing_tag_ids: list[int],
    new_tag_names: list[str],
) -> dict:
    """Atomically append confirmed AI suggestions without replacing current tags."""
    try:
        normalized_existing_ids = sorted({int(tag_id) for tag_id in existing_tag_ids if int(tag_id) > 0})
    except (TypeError, ValueError):
        return {"ok": False, "error_code": "TAG_ID_INVALID", "message": "标签 ID 格式无效"}

    normalized_new_names: list[str] = []
    seen_names: set[str] = set()
    for raw_name in new_tag_names:
        name = " ".join(str(raw_name or "").split()).strip(" ,，、;；")
        name_key = name.casefold()
        if not name:
            return {"ok": False, "error_code": "TAG_NAME_REQUIRED", "message": "标签名称为必填项"}
        if len(name) > 80 or any(ord(character) < 32 for character in name):
            return {"ok": False, "error_code": "TAG_NAME_INVALID", "message": "标签名称格式无效"}
        if name in TG_RESOURCE_SYSTEM_CATEGORY_RESERVED_NAMES:
            return {"ok": False, "error_code": "TAG_NAME_RESERVED", "message": "该名称为系统保留标签"}
        if name_key not in seen_names:
            normalized_new_names.append(name)
            seen_names.add(name_key)

    if not normalized_existing_ids and not normalized_new_names:
        return {"ok": False, "error_code": "TAG_SELECTION_REQUIRED", "message": "未选择标签"}
    if len(normalized_existing_ids) + len(normalized_new_names) > 3:
        return {"ok": False, "error_code": "TAG_SUGGESTION_LIMIT_EXCEEDED", "message": "每次最多应用 3 个标签建议"}

    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        try:
            await db.execute("BEGIN IMMEDIATE")
            resource_cursor = await db.execute("SELECT id FROM tg_resources WHERE id = ?", (resource_id,))
            resource_row = await resource_cursor.fetchone()
            await resource_cursor.close()
            if not resource_row:
                await db.rollback()
                return {"ok": False, "error_code": "RESOURCE_NOT_FOUND", "message": "资源不存在"}

            tag_ids = set(normalized_existing_ids)
            if normalized_existing_ids:
                placeholders = ",".join("?" for _ in normalized_existing_ids)
                tag_cursor = await db.execute(
                    f"SELECT id, is_system FROM tg_resource_categories WHERE id IN ({placeholders})",
                    normalized_existing_ids,
                )
                tag_rows = await tag_cursor.fetchall()
                await tag_cursor.close()
                if len(tag_rows) != len(normalized_existing_ids):
                    await db.rollback()
                    return {"ok": False, "error_code": "TAG_NOT_FOUND", "message": "部分标签不存在"}
                if any(bool(row["is_system"]) for row in tag_rows):
                    await db.rollback()
                    return {"ok": False, "error_code": "SYSTEM_TAG_FORBIDDEN", "message": "系统标签不能手动添加"}

            created_tags: list[dict] = []
            for name in normalized_new_names:
                existing_cursor = await db.execute(
                    "SELECT id, name, color, is_system FROM tg_resource_categories WHERE name = ? COLLATE NOCASE",
                    (name,),
                )
                existing_row = await existing_cursor.fetchone()
                await existing_cursor.close()
                if existing_row:
                    if bool(existing_row["is_system"]):
                        await db.rollback()
                        return {"ok": False, "error_code": "SYSTEM_TAG_FORBIDDEN", "message": "系统标签不能手动添加"}
                    tag_ids.add(int(existing_row["id"]))
                    continue
                cursor = await db.execute(
                    "INSERT INTO tg_resource_categories(name, color, sort_order, note, is_system) VALUES (?, '#0F6CBD', 0, '', 0)",
                    (name,),
                )
                tag_id = int(cursor.lastrowid or 0)
                await cursor.close()
                tag_ids.add(tag_id)
                created_tags.append({"id": tag_id, "name": name, "color": "#0F6CBD", "is_system": False})

            current_links_cursor = await db.execute(
                "SELECT tag_id FROM tg_resource_tag_links WHERE resource_id = ?",
                (resource_id,),
            )
            current_tag_ids = {int(row[0]) for row in await current_links_cursor.fetchall()}
            await current_links_cursor.close()
            if len(current_tag_ids | tag_ids) > 200:
                await db.rollback()
                return {"ok": False, "error_code": "TAG_LIMIT_EXCEEDED", "message": "单个资源最多设置 200 个标签"}

            for tag_id in tag_ids:
                await db.execute(
                    "INSERT OR IGNORE INTO tg_resource_tag_links(resource_id, tag_id) VALUES (?, ?)",
                    (resource_id, tag_id),
                )

            tags_cursor = await db.execute(
                """
                SELECT c.id, c.name, c.color, c.is_system
                FROM tg_resource_tag_links tl
                JOIN tg_resource_categories c ON c.id = tl.tag_id
                WHERE tl.resource_id = ?
                ORDER BY c.is_system DESC, c.sort_order ASC, c.id ASC
                """,
                (resource_id,),
            )
            resource_tags = [dict(row) for row in await tags_cursor.fetchall()]
            await tags_cursor.close()
            await db.commit()
        except Exception:
            await db.rollback()
            raise

    return {
        "ok": True,
        "resource_id": resource_id,
        "created_tags": created_tags,
        "tag_ids": [int(tag["id"]) for tag in resource_tags],
        "resource_tags": resource_tags,
    }


async def update_tg_resource_category(category_id: int, payload: dict) -> dict:
    name = str(payload.get("name") or "").strip()
    if not name:
        return {"ok": False, "message": "分类名称为必填项"}
    if name in TG_RESOURCE_SYSTEM_CATEGORY_RESERVED_NAMES:
        return {"ok": False, "message": "该名称为系统保留分类"}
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


async def _get_tg_resource_system_category_id(db: aiosqlite.Connection, name: str = TG_RESOURCE_SYSTEM_CATEGORY_FROM_TASK) -> int | None:
    cursor = await db.execute(
        "SELECT id FROM tg_resource_categories WHERE name = ? AND is_system = 1",
        (name,),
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


async def fetch_tg_resource_tags(resource_id: int) -> list[dict]:
    """获取资源的所有标签"""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            """
            SELECT c.id, c.name, c.color, c.is_system
            FROM tg_resource_tag_links tl
            JOIN tg_resource_categories c ON c.id = tl.tag_id
            WHERE tl.resource_id = ?
            ORDER BY c.is_system DESC, c.sort_order ASC, c.id ASC
            """,
            (resource_id,),
        )
        rows = await cursor.fetchall()
        await cursor.close()
    return [dict(row) for row in rows]


MANUAL_GROUP_POLICY_RULES = {
    "content.link_preview", "content.video", "content.document", "content.audio",
    "content.voice", "content.gif", "content.sticker", "content.inline", "content.poll",
    "content.text", "group.read_only", "group.paid",
    "content.photo",
    "content.media",
    "content.forward",
    "content.external_link",
    "content.advertisement",
    "content.text_length",
    "frequency.rate",
    "account.new_member",
    "other",
}
MANUAL_GROUP_POLICY_ACTIONS = {"exclude", "fallback", "cooldown", "warn"}


def _normalize_manual_group_policy_payload(payload: dict) -> dict:
    raw_rule = str(payload.get("rule_key") or "other").strip().lower()
    rule_key = raw_rule if raw_rule in MANUAL_GROUP_POLICY_RULES else "other"
    try:
        resource_id = int(payload.get("resource_id") or 0)
    except (TypeError, ValueError):
        resource_id = 0
    try:
        account_id = int(payload.get("account_id") or 0)
    except (TypeError, ValueError):
        account_id = 0
    params = payload.get("params") if isinstance(payload.get("params"), dict) else payload.get("params_json")
    if isinstance(params, str):
        try:
            params = json.loads(params or "{}")
        except (TypeError, ValueError, json.JSONDecodeError):
            params = {}
    if not isinstance(params, dict):
        params = {}
    action = str(payload.get("action") or "warn").strip().lower()
    if action not in MANUAL_GROUP_POLICY_ACTIONS:
        action = "warn"
    expires_at = str(payload.get("expires_at") or "").strip()[:40]
    note = str(payload.get("note") or "").strip()[:1000]
    try:
        source_record_id = int(payload.get("source_record_id") or 0)
    except (TypeError, ValueError):
        source_record_id = 0
    return {
        "resource_id": resource_id,
        "account_id": max(0, account_id),
        "rule_key": rule_key,
        "params": params,
        "action": action,
        "note": note,
        "source_record_id": max(0, source_record_id) or None,
        "expires_at": expires_at or None,
    }


def _decode_manual_group_policy_row(row: dict) -> dict:
    item = dict(row)
    try:
        params = json.loads(item.get("params_json") or "{}")
    except (TypeError, ValueError, json.JSONDecodeError):
        params = {}
    item["params"] = params if isinstance(params, dict) else {}
    item["account_id"] = int(item.get("account_id") or 0) or None
    item["enabled"] = bool(item.get("enabled", 1))
    return item


async def _fetch_active_manual_policies_by_resource_ids(db: aiosqlite.Connection, resource_ids: list[int]) -> dict[int, list[dict]]:
    normalized_ids = sorted({int(resource_id) for resource_id in resource_ids if int(resource_id) > 0})
    if not normalized_ids:
        return {}
    result: dict[int, list[dict]] = {}
    for offset in range(0, len(normalized_ids), 500):
        chunk = normalized_ids[offset:offset + 500]
        placeholders = ",".join("?" for _ in chunk)
        cursor = await db.execute(
            f"""
            SELECT * FROM tg_resource_manual_policies
            WHERE resource_id IN ({placeholders})
              AND enabled = 1
              AND (expires_at IS NULL OR expires_at = '' OR expires_at > CURRENT_TIMESTAMP)
            ORDER BY updated_at DESC, id DESC
            """,
            chunk,
        )
        rows = await cursor.fetchall()
        await cursor.close()
        for row in rows:
            item = _decode_manual_group_policy_row(dict(row))
            result.setdefault(int(item["resource_id"]), []).append(item)
    return result


async def fetch_tg_resource_manual_policies(resource_id: int, *, include_expired: bool = False) -> list[dict]:
    normalized_id = int(resource_id or 0)
    if normalized_id <= 0:
        return []
    clauses = ["resource_id = ?", "enabled = 1"]
    params: list[object] = [normalized_id]
    if not include_expired:
        clauses.append("(expires_at IS NULL OR expires_at = '' OR expires_at > CURRENT_TIMESTAMP)")
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            f"SELECT * FROM tg_resource_manual_policies WHERE {' AND '.join(clauses)} ORDER BY updated_at DESC, id DESC",
            params,
        )
        rows = await cursor.fetchall()
        await cursor.close()
    return [_decode_manual_group_policy_row(dict(row)) for row in rows]


async def upsert_tg_resource_manual_policy(payload: dict) -> dict:
    item = _normalize_manual_group_policy_payload(payload)
    if item["resource_id"] <= 0:
        return {"ok": False, "message": "资源 ID 无效"}
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("BEGIN IMMEDIATE")
        exists_cursor = await db.execute("SELECT id FROM tg_resources WHERE id = ?", (item["resource_id"],))
        exists = await exists_cursor.fetchone()
        await exists_cursor.close()
        if not exists:
            await db.rollback()
            return {"ok": False, "message": "群资源不存在"}
        params_json = json.dumps(item["params"], ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        existing_cursor = await db.execute(
            """
            SELECT id FROM tg_resource_manual_policies
            WHERE resource_id = ? AND account_id = ? AND rule_key = ?
            ORDER BY CASE WHEN params_json = ? THEN 0 ELSE 1 END, enabled DESC, updated_at DESC, id DESC
            LIMIT 1
            """,
            (item["resource_id"], item["account_id"], item["rule_key"], params_json),
        )
        existing_row = await existing_cursor.fetchone()
        await existing_cursor.close()
        policy_id = int(existing_row[0] or 0) if existing_row else 0
        if policy_id:
            await db.execute(
                """
                UPDATE tg_resource_manual_policies
                SET params_json = ?, action = ?, note = ?, origin = 'manual',
                    source_record_id = COALESCE(?, source_record_id), enabled = 1,
                    expires_at = ?, updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
                """,
                (params_json, item["action"], item["note"], item["source_record_id"], item["expires_at"], policy_id),
            )
            await db.execute(
                """
                UPDATE tg_resource_manual_policies SET enabled = 0, updated_at = CURRENT_TIMESTAMP
                WHERE resource_id = ? AND account_id = ? AND rule_key = ? AND id <> ? AND enabled = 1
                """,
                (item["resource_id"], item["account_id"], item["rule_key"], policy_id),
            )
        else:
            cursor = await db.execute(
                """
                INSERT INTO tg_resource_manual_policies(resource_id, account_id, rule_key, params_json, action, note, source_record_id, enabled, expires_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, CURRENT_TIMESTAMP)
                RETURNING id
                """,
                (item["resource_id"], item["account_id"], item["rule_key"], params_json, item["action"], item["note"], item["source_record_id"], item["expires_at"]),
            )
            id_row = await cursor.fetchone()
            policy_id = int(id_row[0] or 0) if id_row else 0
            await cursor.close()
        await db.execute("UPDATE tg_resources SET updated_at = CURRENT_TIMESTAMP WHERE id = ?", (item["resource_id"],))
        await db.commit()
    return {"ok": policy_id > 0, "id": policy_id, "policy": {**item, "id": policy_id, "params_json": params_json, "enabled": True}}


async def delete_tg_resource_manual_policy(policy_id: int) -> dict:
    normalized_id = int(policy_id or 0)
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute("UPDATE tg_resource_manual_policies SET enabled=0, updated_at=CURRENT_TIMESTAMP WHERE id = ? AND enabled=1", (normalized_id,))
        deleted = cursor.rowcount
        await cursor.close()
        await db.commit()
    return {"ok": deleted > 0, "deleted": deleted}


async def fetch_manual_policies_for_group_links(group_links: list[str]) -> dict[str, list[dict]]:
    normalized_links = sorted({str(link or "").strip() for link in group_links if str(link or "").strip()})
    if not normalized_links:
        return {}
    normalized_keys = {_normalize_group_link(link): link for link in normalized_links}
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        placeholders = ",".join("?" for _ in normalized_keys)
        cursor = await db.execute(
            f"""
            SELECT p.*, r.link AS resource_link, r.display_link
            FROM tg_resource_manual_policies p
            JOIN tg_resources r ON r.id = p.resource_id
            WHERE p.enabled = 1
              AND (p.expires_at IS NULL OR p.expires_at = '' OR p.expires_at > CURRENT_TIMESTAMP)
              AND r.link IN ({placeholders})
            ORDER BY p.updated_at DESC, p.id DESC
            """,
            list(normalized_keys.keys()),
        )
        rows = await cursor.fetchall()
        await cursor.close()
    result: dict[str, list[dict]] = {link: [] for link in normalized_links}
    for row in rows:
        item = _decode_manual_group_policy_row(dict(row))
        result.setdefault(str(row["resource_link"] or ""), []).append(item)
    return result


async def add_tg_resource_tags(resource_id: int, tag_ids: list[int]) -> dict:
    """给资源添加标签（追加，保留现有标签）"""
    normalized_tags = sorted({int(tid) for tid in tag_ids if int(tid) > 0})
    if not normalized_tags:
        return {"ok": False, "message": "未选择标签"}
    
    async with aiosqlite.connect(DB_PATH) as db:
        # 验证资源存在
        resource_cursor = await db.execute("SELECT id FROM tg_resources WHERE id = ?", (resource_id,))
        resource_row = await resource_cursor.fetchone()
        await resource_cursor.close()
        if not resource_row:
            return {"ok": False, "message": "资源不存在"}
        
        # 验证所有标签存在
        placeholders = ",".join("?" for _ in normalized_tags)
        tag_cursor = await db.execute(
            f"SELECT id FROM tg_resource_categories WHERE id IN ({placeholders})",
            normalized_tags,
        )
        valid_tag_ids = {row[0] for row in await tag_cursor.fetchall()}
        await tag_cursor.close()
        
        if len(valid_tag_ids) != len(normalized_tags):
            return {"ok": False, "message": "部分标签不存在"}
        
        # 添加标签关联（使用 INSERT OR IGNORE 避免重复）
        added = 0
        for tag_id in normalized_tags:
            cursor = await db.execute(
                "INSERT OR IGNORE INTO tg_resource_tag_links (resource_id, tag_id) VALUES (?, ?)",
                (resource_id, tag_id),
            )
            added += cursor.rowcount
            await cursor.close()
        
        await db.commit()
    
    return {"ok": True, "added": added}


async def remove_tg_resource_tags(resource_id: int, tag_ids: list[int]) -> dict:
    """从资源移除标签（保护系统标签）"""
    normalized_tags = sorted({int(tid) for tid in tag_ids if int(tid) > 0})
    if not normalized_tags:
        return {"ok": False, "message": "未选择标签"}
    
    async with aiosqlite.connect(DB_PATH) as db:
        # 检查是否尝试移除系统标签
        placeholders = ",".join("?" for _ in normalized_tags)
        system_cursor = await db.execute(
            f"SELECT id, name FROM tg_resource_categories WHERE id IN ({placeholders}) AND is_system = 1",
            normalized_tags,
        )
        system_tags = await system_cursor.fetchall()
        await system_cursor.close()
        
        if system_tags:
            system_names = ", ".join([row[1] for row in system_tags])
            return {"ok": False, "message": f"不能移除系统标签：{system_names}"}
        
        # 移除标签关联
        cursor = await db.execute(
            f"DELETE FROM tg_resource_tag_links WHERE resource_id = ? AND tag_id IN ({placeholders})",
            (resource_id, *normalized_tags),
        )
        removed = cursor.rowcount
        await cursor.close()
        await db.commit()
    
    return {"ok": True, "removed": removed}


async def set_tg_resource_tags(resource_id: int, tag_ids: list[int]) -> dict:
    """设置资源的标签（替换所有，保护系统标签）"""
    normalized_tag_set: set[int] = set()
    for raw_tag_id in tag_ids or []:
        try:
            tag_id = int(raw_tag_id)
        except (TypeError, ValueError):
            return {"ok": False, "error_code": "TAG_ID_INVALID", "message": "标签 ID 格式无效"}
        if tag_id > 0:
            normalized_tag_set.add(tag_id)
    normalized_tags = sorted(normalized_tag_set)
    if len(normalized_tags) > 200:
        return {"ok": False, "error_code": "TAG_LIMIT_EXCEEDED", "message": "单个资源最多设置 200 个标签"}
    
    async with aiosqlite.connect(DB_PATH) as db:
        # 验证资源存在
        resource_cursor = await db.execute("SELECT id FROM tg_resources WHERE id = ?", (resource_id,))
        resource_row = await resource_cursor.fetchone()
        await resource_cursor.close()
        if not resource_row:
            return {"ok": False, "error_code": "RESOURCE_NOT_FOUND", "message": "资源不存在"}
        
        # 验证所有标签存在
        if normalized_tags:
            placeholders = ",".join("?" for _ in normalized_tags)
            tag_cursor = await db.execute(
                f"SELECT id, is_system FROM tg_resource_categories WHERE id IN ({placeholders})",
                normalized_tags,
            )
            tag_rows = await tag_cursor.fetchall()
            valid_tag_ids = {int(row[0]) for row in tag_rows}
            ordinary_tag_ids = {int(row[0]) for row in tag_rows if not bool(row[1])}
            await tag_cursor.close()
            
            if len(valid_tag_ids) != len(normalized_tags):
                return {"ok": False, "error_code": "TAG_NOT_FOUND", "message": "部分标签不存在"}
        
        # 获取现有系统标签（必须保留）
        system_cursor = await db.execute(
            """
            SELECT tl.tag_id
            FROM tg_resource_tag_links tl
            JOIN tg_resource_categories c ON c.id = tl.tag_id
            WHERE tl.resource_id = ? AND c.is_system = 1
            """,
            (resource_id,),
        )
        system_tag_ids = {row[0] for row in await system_cursor.fetchall()}
        await system_cursor.close()
        
        # System tags can only be preserved from the resource's current links.
        # A caller cannot attach another protected system tag by submitting its id.
        final_tag_ids = system_tag_ids | (ordinary_tag_ids if normalized_tags else set())
        
        # 删除旧的非系统标签关联
        await db.execute(
            """
            DELETE FROM tg_resource_tag_links
            WHERE resource_id = ? AND tag_id NOT IN (
                SELECT id FROM tg_resource_categories WHERE is_system = 1
            )
            """,
            (resource_id,),
        )
        
        # 插入新标签关联
        for tag_id in final_tag_ids:
            await db.execute(
                "INSERT OR IGNORE INTO tg_resource_tag_links (resource_id, tag_id) VALUES (?, ?)",
                (resource_id, tag_id),
            )
        
        await db.commit()
    
    return {"ok": True, "tag_count": len(final_tag_ids)}


async def bulk_add_tg_resource_tags(resource_ids: list[int], tag_ids: list[int]) -> dict:
    """批量添加标签到多个资源"""
    normalized_resources = sorted({int(rid) for rid in resource_ids if int(rid) > 0})
    normalized_tags = sorted({int(tid) for tid in tag_ids if int(tid) > 0})
    
    if not normalized_resources:
        return {"ok": False, "message": "未选择资源"}
    if not normalized_tags:
        return {"ok": False, "message": "未选择标签"}
    
    async with aiosqlite.connect(DB_PATH) as db:
        # 验证所有标签存在
        tag_placeholders = ",".join("?" for _ in normalized_tags)
        tag_cursor = await db.execute(
            f"SELECT id FROM tg_resource_categories WHERE id IN ({tag_placeholders})",
            normalized_tags,
        )
        valid_tag_ids = {row[0] for row in await tag_cursor.fetchall()}
        await tag_cursor.close()
        
        if len(valid_tag_ids) != len(normalized_tags):
            return {"ok": False, "message": "部分标签不存在"}
        
        # 批量添加标签关联
        added = 0
        for resource_id in normalized_resources:
            for tag_id in normalized_tags:
                cursor = await db.execute(
                    "INSERT OR IGNORE INTO tg_resource_tag_links (resource_id, tag_id) VALUES (?, ?)",
                    (resource_id, tag_id),
                )
                added += cursor.rowcount
                await cursor.close()
        
        await db.commit()
    
    return {"ok": True, "added": added, "resources_affected": len(normalized_resources)}


async def bulk_remove_tg_resource_tags(resource_ids: list[int], tag_ids: list[int]) -> dict:
    """批量从多个资源移除标签（保护系统标签）"""
    normalized_resources = sorted({int(rid) for rid in resource_ids if int(rid) > 0})
    normalized_tags = sorted({int(tid) for tid in tag_ids if int(tid) > 0})
    
    if not normalized_resources:
        return {"ok": False, "message": "未选择资源"}
    if not normalized_tags:
        return {"ok": False, "message": "未选择标签"}
    
    async with aiosqlite.connect(DB_PATH) as db:
        # 检查是否尝试移除系统标签
        tag_placeholders = ",".join("?" for _ in normalized_tags)
        system_cursor = await db.execute(
            f"SELECT id, name FROM tg_resource_categories WHERE id IN ({tag_placeholders}) AND is_system = 1",
            normalized_tags,
        )
        system_tags = await system_cursor.fetchall()
        await system_cursor.close()
        
        if system_tags:
            system_names = ", ".join([row[1] for row in system_tags])
            return {"ok": False, "message": f"不能移除系统标签：{system_names}"}
        
        # 批量移除标签关联
        resource_placeholders = ",".join("?" for _ in normalized_resources)
        cursor = await db.execute(
            f"DELETE FROM tg_resource_tag_links WHERE resource_id IN ({resource_placeholders}) AND tag_id IN ({tag_placeholders})",
            (*normalized_resources, *normalized_tags),
        )
        removed = cursor.rowcount
        await cursor.close()
        await db.commit()
    
    return {"ok": True, "removed": removed, "resources_affected": len(normalized_resources)}


def _build_tg_resources_filter_sql(search: str = "", kind: str = "", category_id: int | None = None, availability: str = "", exclude_unavailable: bool = False, tag_ids: list[int] | None = None, untagged: bool = False, exclude_joined_by_account_ids: list[int] | None = None, joined_coverage_target: int = 1) -> tuple[str, list[object]]:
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
    
    # 多标签筛选（OR 逻辑）
    if tag_ids:
        normalized_tag_ids = [int(tid) for tid in tag_ids if int(tid) > 0]
        if normalized_tag_ids:
            tag_placeholders = ",".join("?" for _ in normalized_tag_ids)
            clauses.append(f"EXISTS (SELECT 1 FROM tg_resource_tag_links tl WHERE tl.resource_id = r.id AND tl.tag_id IN ({tag_placeholders}))")
            params.extend(normalized_tag_ids)
    
    # 筛选未打标签的资源
    if untagged:
        clauses.append("NOT EXISTS (SELECT 1 FROM tg_resource_tag_links tl WHERE tl.resource_id = r.id)")

    normalized_account_ids = sorted({int(account_id) for account_id in (exclude_joined_by_account_ids or []) if int(account_id) > 0})
    if normalized_account_ids:
        # Coverage, unlike actual membership, excludes individually muted members.
        clauses.append(memberships.RESOURCE_UNDER_TARGET)
        params.extend([json.dumps(normalized_account_ids), max(1, int(joined_coverage_target))])

    where_sql = " WHERE " + " AND ".join(clauses) if clauses else ""
    return where_sql, params


async def fetch_tg_resources(search: str = "", kind: str = "", category_id: int | None = None, availability: str = "", exclude_unavailable: bool = False, limit: int | None = None, offset: int = 0, tag_ids: list[int] | None = None, untagged: bool = False, exclude_joined_by_account_ids: list[int] | None = None, joined_coverage_target: int = 1) -> list[dict]:
    where_sql, params = _build_tg_resources_filter_sql(search, kind, category_id, availability, exclude_unavailable, tag_ids, untagged, exclude_joined_by_account_ids, joined_coverage_target)
    pagination_sql = ""
    pagination_params: list[object] = []
    if limit is not None and int(limit) > 0:
        pagination_sql = " LIMIT ? OFFSET ?"
        pagination_params.extend([int(limit), max(0, int(offset or 0))])
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            f"""
            SELECT r.*, c.name AS category_name, c.color AS category_color
            FROM tg_resources r
            LEFT JOIN tg_resource_categories c ON c.id = r.category_id
            {where_sql}
            ORDER BY r.updated_at DESC, r.id DESC
            {pagination_sql}
            """,
            [*params, *pagination_params],
        )
        rows = await cursor.fetchall()
        await cursor.close()
        
        # 为每个资源加载标签信息
        resources = [_decode_tg_resource_row(dict(row)) for row in rows]
        for resource in resources:
            tag_cursor = await db.execute(
                """
                SELECT c.id, c.name, c.color, c.is_system
                FROM tg_resource_tag_links tl
                JOIN tg_resource_categories c ON c.id = tl.tag_id
                WHERE tl.resource_id = ?
                ORDER BY c.is_system DESC, c.sort_order ASC, c.id ASC
                """,
                (resource["id"],),
            )
            tag_rows = await tag_cursor.fetchall()
            await tag_cursor.close()
            resource["tag_ids"] = [row[0] for row in tag_rows]
            resource["resource_tags"] = [{"id": row[0], "name": row[1], "color": row[2], "is_system": bool(row[3])} for row in tag_rows]
        policies_by_resource = await _fetch_active_manual_policies_by_resource_ids(
            db,
            [int(resource["id"]) for resource in resources],
        )
        for resource in resources:
            resource["manual_policies"] = list(policies_by_resource.get(int(resource["id"]), []))
    
    return resources


async def count_tg_resources(search: str = "", kind: str = "", category_id: int | None = None, availability: str = "", exclude_unavailable: bool = False, tag_ids: list[int] | None = None, untagged: bool = False, exclude_joined_by_account_ids: list[int] | None = None, joined_coverage_target: int = 1) -> int:
    where_sql, params = _build_tg_resources_filter_sql(search, kind, category_id, availability, exclude_unavailable, tag_ids, untagged, exclude_joined_by_account_ids, joined_coverage_target)
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            f"SELECT COUNT(*) FROM tg_resources r {where_sql}",
            params,
        )
        row = await cursor.fetchone()
        await cursor.close()
    return int(row[0] if row else 0)


async def create_tg_resource(payload: dict) -> dict:
    item = _normalize_tg_resource_payload(payload, source="manual")
    if not item["link"]:
        return {"ok": False, "message": "链接为必填项"}
    license_block = await check_can_create_tg_resource()
    if license_block:
        return license_block
    
    # 提取 tag_ids（如果提供）
    tag_ids = payload.get("tag_ids", [])
    if isinstance(tag_ids, list):
        tag_ids = [int(tid) for tid in tag_ids if isinstance(tid, int) or (isinstance(tid, str) and tid.isdigit())]
    else:
        tag_ids = []
    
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
    
    # 设置标签关联
    if tag_ids:
        await set_tg_resource_tags(resource_id, tag_ids)
    
    return {"ok": True, "id": resource_id}


async def update_tg_resource(resource_id: int, payload: dict) -> dict:
    item = _normalize_tg_resource_payload(payload, source="manual")
    if not item["link"]:
        return {"ok": False, "message": "链接为必填项"}
    
    # 提取 tag_ids（如果提供）
    tag_ids = payload.get("tag_ids", None)
    if tag_ids is not None:
        if isinstance(tag_ids, list):
            tag_ids = [int(tid) for tid in tag_ids if isinstance(tid, int) or (isinstance(tid, str) and tid.isdigit())]
        else:
            tag_ids = []
    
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
    
    # 更新标签关联（如果提供了 tag_ids）
    if tag_ids is not None:
        await set_tg_resource_tags(resource_id, tag_ids)
    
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
    
    # 支持 default_tag_ids
    default_tag_ids: list[int] = []
    raw_default_tag_ids = payload.get("default_tag_ids", [])
    if isinstance(raw_default_tag_ids, list):
        default_tag_ids = [int(tid) for tid in raw_default_tag_ids if isinstance(tid, int) or (isinstance(tid, str) and str(tid).isdigit())]
    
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
    existing_resource_ids: dict[str, int] = {}
    if links:
        placeholders = ",".join("?" for _ in links)
        async with aiosqlite.connect(DB_PATH) as db:
            cursor = await db.execute(f"SELECT id, link FROM tg_resources WHERE link IN ({placeholders})", links)
            rows = await cursor.fetchall()
            await cursor.close()
        existing = {str(row[1]) for row in rows}
        existing_resource_ids = {str(row[1]): int(row[0]) for row in rows}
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
                cursor = await db.execute("INSERT INTO tg_resources(kind, link, display_link, title, language, category_id, tags, note, source, is_private) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", params)
                new_resource_id = cursor.lastrowid
                await cursor.close()
                inserted += 1
                current_total += 1
                
                # 为新资源添加默认标签
                if default_tag_ids:
                    for tag_id in default_tag_ids:
                        await db.execute(
                            "INSERT OR IGNORE INTO tg_resource_tag_links (resource_id, tag_id) VALUES (?, ?)",
                            (new_resource_id, tag_id),
                        )
            elif on_conflict == "overwrite":
                await db.execute("UPDATE tg_resources SET kind = ?, display_link = ?, title = ?, language = ?, category_id = ?, tags = ?, note = ?, source = ?, is_private = ?, updated_at = CURRENT_TIMESTAMP WHERE link = ?", (item["kind"], item["display_link"], item["title"], item["language"], item["category_id"], json.dumps(item["tags"], ensure_ascii=True), item["note"], item["source"], 1 if _extract_group_invite_hash(item["display_link"]) else 0, item["link"]))
                updated += 1
                
                # 为更新的资源添加默认标签（如果提供且资源还没有这些标签）
                if default_tag_ids and item["link"] in existing_resource_ids:
                    existing_resource_id = existing_resource_ids[item["link"]]
                    for tag_id in default_tag_ids:
                        await db.execute(
                            "INSERT OR IGNORE INTO tg_resource_tag_links (resource_id, tag_id) VALUES (?, ?)",
                            (existing_resource_id, tag_id),
                        )
            elif on_conflict == "fill_empty":
                await db.execute("UPDATE tg_resources SET title = COALESCE(NULLIF(title, ''), ?), language = COALESCE(NULLIF(language, ''), ?), kind = COALESCE(NULLIF(kind, ''), ?), note = COALESCE(NULLIF(note, ''), ?), updated_at = CURRENT_TIMESTAMP WHERE link = ?", (item["title"], item["language"], item["kind"], item["note"], item["link"]))
                updated += 1
                
                # 为更新的资源添加默认标签（如果提供且资源还没有这些标签）
                if default_tag_ids and item["link"] in existing_resource_ids:
                    existing_resource_id = existing_resource_ids[item["link"]]
                    for tag_id in default_tag_ids:
                        await db.execute(
                            "INSERT OR IGNORE INTO tg_resource_tag_links (resource_id, tag_id) VALUES (?, ?)",
                            (existing_resource_id, tag_id),
                        )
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
    language = str(snapshot.get("language") or "").strip()
    kind = _normalize_tg_resource_kind(snapshot.get("kind")) or str(resource.get("kind") or "").strip()
    availability = "read_only" if kind == "channel" else "accessible"
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            UPDATE tg_resources
            SET title = COALESCE(NULLIF(?, ''), title), language = COALESCE(NULLIF(?, ''), language), kind = COALESCE(NULLIF(?, ''), kind), member_count = ?, availability = ?,
                can_send_messages = CASE WHEN ? = 'channel' THEN 0 ELSE can_send_messages END,
                last_checked_at = CURRENT_TIMESTAMP, last_checked_by_account_id = NULL, updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (title, language, kind, member_count, availability, kind, resource_id),
        )
        await db.commit()
    return {"ok": True, "source": "public_preview", "item": {"id": resource_id, "group_link": raw_link, "group_name": title, "title": title, "language": language, "kind": kind, "member_count": member_count, "availability": availability}}


async def collect_group_links_from_tg_resource_preview(resource_id: int, force: bool = False) -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT * FROM tg_resources WHERE id = ?", (resource_id,))
        row = await cursor.fetchone()
        await cursor.close()
    if not row:
        return {"ok": False, "message": "资源不存在"}
    resource = dict(row)
    if str(resource.get("channel_links_collected_at") or "").strip() and not force:
        return {"ok": True, "already_collected": True, "message": "该频道已采集过，如需重新采集请使用强制采集"}

    raw_link = str(resource.get("display_link") or resource.get("link") or "").strip()
    source_normalized = _normalize_group_link(raw_link)
    try:
        source_url = _public_preview_url_for_tg_link(raw_link)
        if not source_url:
            raise ValueError("频道链接无效")
        text = await asyncio.to_thread(_download_public_preview_html, source_url)
        candidate_links = _extract_tg_links_from_public_preview_html(text)
        filtered_links: list[str] = []
        seen: set[str] = set()
        for link in candidate_links:
            normalized = _normalize_discovered_tg_resource_link(link)
            if not normalized or normalized == source_normalized or normalized in seen:
                continue
            seen.add(normalized)
            filtered_links.append(link)

        items: list[dict] = []
        confirmed: dict[str, dict] = {}
        skipped_non_group = 0
        for link in filtered_links:
            normalized = _normalize_discovered_tg_resource_link(link)
            try:
                snapshot = await _fetch_public_telegram_group_snapshot(link, set())
            except Exception:
                snapshot = None
            kind = _normalize_tg_resource_kind(snapshot.get("kind") if snapshot else "")
            if not snapshot or kind != "group":
                skipped_non_group += 1
                items.append({"link": link, "kind": kind or "unknown", "status": "non_group"})
                continue
            confirmed[normalized] = {"link": normalized, "display_link": link, "snapshot": snapshot}

        inserted = 0
        skipped_existing = 0
        if confirmed:
            async with aiosqlite.connect(DB_PATH) as db:
                category_id = await _get_tg_resource_system_category_id(db, TG_RESOURCE_SYSTEM_CATEGORY_FROM_CHANNEL)
                links = list(confirmed.keys())
                placeholders = ",".join("?" for _ in links)
                cursor = await db.execute(f"SELECT link FROM tg_resources WHERE link IN ({placeholders})", links)
                rows = await cursor.fetchall()
                await cursor.close()
                existing = {str(row[0]) for row in rows}
                for normalized, item in confirmed.items():
                    snapshot = item["snapshot"]
                    title = str(snapshot.get("group_name") or _infer_group_name_from_link(item["display_link"])).strip()
                    member_count = int(snapshot.get("member_count") or 0)
                    language = str(snapshot.get("language") or "").strip()
                    if normalized in existing:
                        skipped_existing += 1
                        items.append({"link": item["display_link"], "title": title, "member_count": member_count, "language": language, "kind": "group", "status": "exists"})
                        continue
                    await db.execute(
                        """
                        INSERT INTO tg_resources(kind, link, display_link, title, language, username, member_count, category_id, tags, note, source, is_private, availability, can_send_messages, last_checked_at)
                        VALUES ('group', ?, ?, ?, ?, ?, ?, ?, '[]', '', 'auto_from_channel', ?, 'accessible', 0, CURRENT_TIMESTAMP)
                        """,
                        (normalized, item["display_link"], title, language, _infer_group_username(item["display_link"]), member_count, category_id, 1 if _extract_group_invite_hash(item["display_link"]) else 0),
                    )
                    inserted += 1
                    items.append({"link": item["display_link"], "title": title, "member_count": member_count, "language": language, "kind": "group", "status": "inserted"})
                await db.execute(
                    """
                    UPDATE tg_resources
                    SET channel_links_collected_at = CURRENT_TIMESTAMP, channel_links_collect_count = ?, channel_links_collect_error = '', updated_at = CURRENT_TIMESTAMP
                    WHERE id = ?
                    """,
                    (inserted, resource_id),
                )
                await db.commit()
        else:
            async with aiosqlite.connect(DB_PATH) as db:
                await db.execute(
                    """
                    UPDATE tg_resources
                    SET channel_links_collected_at = CURRENT_TIMESTAMP, channel_links_collect_count = 0, channel_links_collect_error = '', updated_at = CURRENT_TIMESTAMP
                    WHERE id = ?
                    """,
                    (resource_id,),
                )
                await db.commit()
        return {
            "ok": True,
            "already_collected": False,
            "candidates": len(filtered_links),
            "confirmed_groups": len(confirmed),
            "inserted": inserted,
            "skipped_existing": skipped_existing,
            "skipped_non_group": skipped_non_group,
            "items": items,
        }
    except Exception as exc:  # noqa: BLE001
        error_message = str(exc).strip() or type(exc).__name__
        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute(
                "UPDATE tg_resources SET channel_links_collect_error = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                (error_message[:500], resource_id),
            )
            await db.commit()
        return {"ok": False, "message": error_message}


async def bulk_collect_group_links_from_tg_resource_previews(resource_ids: list[int], force: bool = False) -> dict:
    normalized_ids = sorted({int(resource_id) for resource_id in resource_ids if int(resource_id) > 0})
    if not normalized_ids:
        return {"ok": False, "message": "未选择资源"}
    semaphore = asyncio.Semaphore(3)

    async def worker(resource_id: int) -> dict:
        async with semaphore:
            result = await collect_group_links_from_tg_resource_preview(resource_id, force=force)
            return {"resource_id": resource_id, **result}

    results = await asyncio.gather(*(worker(resource_id) for resource_id in normalized_ids))
    summary = {
        "total": len(normalized_ids),
        "processed": sum(1 for item in results if item.get("ok") and not item.get("already_collected")),
        "already_collected": sum(1 for item in results if item.get("already_collected")),
        "failed": sum(1 for item in results if not item.get("ok")),
        "candidates": sum(int(item.get("candidates") or 0) for item in results),
        "confirmed_groups": sum(int(item.get("confirmed_groups") or 0) for item in results),
        "inserted": sum(int(item.get("inserted") or 0) for item in results),
        "skipped_existing": sum(int(item.get("skipped_existing") or 0) for item in results),
        "skipped_non_group": sum(int(item.get("skipped_non_group") or 0) for item in results),
    }
    return {"ok": True, **summary, "items": results}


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
        await db.execute("DELETE FROM settings WHERE key = ?", (f"fixed_reply:{account_id}",))
        await db.execute("DELETE FROM settings WHERE key = ?", (f"fixed_reply_pause:{account_id}",))
        await db.execute("DELETE FROM account_ai_personas WHERE account_id = ?", (account_id,))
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
        await db.executemany("DELETE FROM settings WHERE key = ?", [(f"fixed_reply:{i}",) for i in normalized])
        await db.executemany("DELETE FROM settings WHERE key = ?", [(f"fixed_reply_pause:{i}",) for i in normalized])
        await db.execute(f"DELETE FROM account_ai_personas WHERE account_id IN ({placeholders})", normalized)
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
        # 过滤掉包含特定关键词的节点
        nodes = _with_node_identity_indexes(_filter_valid_nodes(nodes))
        for node in nodes:
            if not isinstance(node, dict):
                continue
            mapping[(subscription_id, _node_key(node))] = node
    return mapping


async def _fetch_proxy_assignment_candidates(db: aiosqlite.Connection, source_type: str, account_ids: list[int], *, require_tested_ok: bool = False) -> tuple[list[dict], int]:
    account_placeholders = ",".join("?" for _ in account_ids)
    account_join_filter = f"AND a.id NOT IN ({account_placeholders})" if account_ids else ""
    source_filter = "COALESCE(NULLIF(p.source_type, ''), 'manual') != 'subscription'" if source_type == "manual" else "p.source_type = 'subscription'"
    cursor = await db.execute(
        f"""
        SELECT p.id, p.source_type, p.source_subscription_id, p.source_node_key, p.proxy_type, p.secret,
               p.is_valid, p.last_test_result, p.last_tested_at,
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
        if str(row.get("proxy_type") or "").lower() == "mtproto" and _mtproto_secret_note(str(row.get("secret") or "")):
            skipped_failed += 1
            continue
        tested = False
        usable = True
        latency_ms = None
        if source_type == "subscription":
            result_text = str(row.get("last_test_result") or "").strip()
            proxy_tested = bool(result_text or str(row.get("last_tested_at") or "").strip())
            if proxy_tested:
                # 账号上线需要 Telegram 真实握手可用；订阅节点 TCP 可达不等于 Telegram 可连。
                tested = True
                usable = bool(row.get("is_valid"))
                latency_ms = _proxy_latency_from_text(result_text)
            else:
                node = subscription_nodes.get((int(row.get("source_subscription_id") or 0), str(row.get("source_node_key") or "")))
                status = str((node or {}).get("test_status") or "").strip().lower()
                tested = status in {"ok", "timeout", "error"}
                usable = status not in {"timeout", "error"}
                latency = (node or {}).get("latency_ms")
                latency_ms = int(latency) if isinstance(latency, int) else None
            if require_tested_ok:
                usable = proxy_tested and bool(row.get("is_valid"))
        else:
            result_text = str(row.get("last_test_result") or "").strip()
            tested = bool(result_text or str(row.get("last_tested_at") or "").strip())
            usable = not tested or bool(row.get("is_valid"))
            latency_ms = _proxy_latency_from_text(result_text)
            if require_tested_ok:
                usable = tested and bool(row.get("is_valid"))
        if not usable:
            skipped_failed += 1
            continue
        candidates.append({
            "id": int(row.get("id") or 0),
            "source_type": "subscription" if str(row.get("source_type") or "") == "subscription" else "manual",
            "tested": tested,
            "latency_ms": latency_ms,
            "usage_count": int(row.get("usage_count") or 0),
            "last_tested_at": str(row.get("last_tested_at") or ""),
        })
    return candidates, skipped_failed


async def _get_next_available_proxy(account_id: int, exclude_ids: list[int] | None = None, source_type: str | None = None, *, require_tested_ok: bool = False) -> dict | None:
    """为账号获取下一个可用代理（排除已失效的）"""
    exclude_ids = exclude_ids or []

    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row

        # 获取账号当前的代理来源类型
        if not source_type:
            cursor = await db.execute(
                """
                SELECT COALESCE(p.source_type, 'manual') as source_type
                FROM accounts a
                LEFT JOIN proxy_servers p ON a.proxy_id = p.id
                WHERE a.id = ?
                """,
                (account_id,),
            )
            row = await cursor.fetchone()
            await cursor.close()
            source_type = str(row["source_type"]) if row else "manual"
            # 标准化 source_type
            if source_type == "subscription":
                source_type = "subscription"
            else:
                source_type = "manual"

        # 获取候选代理（排除已失效的）
        candidates, _ = await _fetch_proxy_assignment_candidates(db, source_type, [account_id], require_tested_ok=require_tested_ok)

        # 过滤掉排除列表中的代理
        available = [c for c in candidates if c["id"] not in exclude_ids]

        if not available:
            return None

        # 优先返回已测试且延迟低的
        tested = [c for c in available if c.get("tested")]
        if tested:
            return sorted(tested, key=lambda x: x.get("latency_ms") or 9999)[0]

        # 否则返回使用次数最少的
        return sorted(available, key=lambda x: x.get("usage_count") or 0)[0]


async def rotate_account_proxy(account_id: int, exclude_proxy_ids: list[int] | None = None, *, limit: int = 3, health_max_age_minutes: int = 1440) -> dict:
    """Move an account to a tested healthy proxy and persist the replacement binding."""
    excluded = {int(proxy_id) for proxy_id in (exclude_proxy_ids or []) if int(proxy_id) > 0}
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            """
            SELECT a.proxy_id, g.default_proxy_id,
                   COALESCE(ap.source_type, gp.source_type, 'manual') AS source_type
            FROM accounts a
            LEFT JOIN account_groups g ON g.id = a.group_id
            LEFT JOIN proxy_servers ap ON ap.id = a.proxy_id
            LEFT JOIN proxy_servers gp ON gp.id = g.default_proxy_id
            WHERE a.id = ?
            """,
            (account_id,),
        )
        row = await cursor.fetchone()
        await cursor.close()
    if not row:
        return {"ok": False, "reason": "account_missing", "message": "账号不存在"}
    explicit_proxy_id = int(row["proxy_id"] or 0)
    current_proxy_id = explicit_proxy_id or int(row["default_proxy_id"] or 0)
    source_type = "subscription" if str(row["source_type"] or "manual") == "subscription" else "manual"
    async with aiosqlite.connect(DB_PATH) as candidate_db:
        candidate_db.row_factory = aiosqlite.Row
        same_source, _ = await _fetch_proxy_assignment_candidates(candidate_db, source_type, [account_id], require_tested_ok=True)
        alternate_source = "manual" if source_type == "subscription" else "subscription"
        alternate, _ = await _fetch_proxy_assignment_candidates(candidate_db, alternate_source, [account_id], require_tested_ok=True)
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=max(5, int(health_max_age_minutes)))

    def fresh_healthy(items: list[dict]) -> list[dict]:
        result: list[dict] = []
        for candidate in items:
            proxy_id = int(candidate.get("id") or 0)
            if proxy_id <= 0 or proxy_id == current_proxy_id or proxy_id in excluded:
                continue
            tested_at_text = str(candidate.get("last_tested_at") or "").strip()
            try:
                tested_at = datetime.fromisoformat(tested_at_text.replace("Z", "+00:00"))
                if tested_at.tzinfo is None:
                    tested_at = tested_at.replace(tzinfo=timezone.utc)
            except ValueError:
                continue
            if tested_at >= cutoff:
                result.append(candidate)
        return sorted(result, key=_proxy_candidate_sort_key)

    candidates = (fresh_healthy(same_source) + fresh_healthy(alternate))[:max(1, int(limit))]
    if not candidates:
        return {"ok": False, "reason": "no_healthy_proxy", "message": "没有已知可用的备用网络", "old_proxy_id": current_proxy_id or None, "old_explicit_proxy_id": explicit_proxy_id or None}
    candidate = candidates[0]
    new_proxy_id = int(candidate["id"])
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE accounts SET proxy_id = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?", (new_proxy_id, account_id))
        await _append_event_log(
            db,
            level="warning",
            event_type="account_proxy_rotated",
            message=f"账号 {account_id} 已自动切换代理网络",
            details={"account_id": account_id, "old_proxy_id": current_proxy_id or None, "new_proxy_id": new_proxy_id, "source_type": candidate.get("source_type")},
        )
        await db.commit()
    return {"ok": True, "old_proxy_id": current_proxy_id or None, "old_explicit_proxy_id": explicit_proxy_id or None, "new_proxy_id": new_proxy_id, "source_type": candidate.get("source_type"), "latency_ms": candidate.get("latency_ms")}


async def probe_account_effective_proxy(account_id: int) -> dict:
    """Probe the current effective route without returning proxy credentials."""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        config = await _fetch_account_runtime_config(db, account_id)
    if not config:
        return {"ok": False, "reason": "account_missing", "proxy_id": None, "message": "账号不存在"}
    proxy_id = int(config.get("configured_proxy_id") or 0) or None
    explicit_proxy_id = int((config.get("account") or {}).get("proxy_id") or 0) or None
    profile = config.get("profile") or {}
    api_id = profile.get("api_id")
    api_hash = str(profile.get("api_hash") or "")
    if not api_id or not api_hash:
        return {"ok": False, "reason": "api_missing", "proxy_id": proxy_id, "explicit_proxy_id": explicit_proxy_id, "message": "账号缺少 Telegram API 配置"}
    started_at = time.perf_counter()
    try:
        ok, latency_ms, message = await _test_telegram_mtproto_handshake(
            api_id=int(api_id),
            api_hash=api_hash,
            environment=_merge_api_environment(profile, int(api_id)),
            proxy=config.get("proxy"),
            timeout_seconds=min(max(_account_proxy_timeout_seconds(config), 10), 20),
        )
    except Exception as exc:
        ok, latency_ms, message = False, None, str(exc).strip() or type(exc).__name__
    elapsed_ms = int((time.perf_counter() - started_at) * 1000)
    if proxy_id and not ok:
        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute(
                "UPDATE proxy_servers SET is_valid = 0, last_test_result = ?, last_tested_at = CURRENT_TIMESTAMP, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                (f"Telegram MTProto 健康检查失败: {message}"[:500], proxy_id),
            )
            await db.commit()
    return {"ok": bool(ok), "proxy_id": proxy_id, "explicit_proxy_id": explicit_proxy_id, "latency_ms": latency_ms, "elapsed_ms": elapsed_ms, "message": str(message)[:500]}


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


async def resend_account_login_code(login_id: str) -> dict:
    session = ACCOUNT_LOGIN_SESSIONS.get(login_id)
    if not session:
        return {"ok": False, "message": "登录会话已失效，请重新发送验证码"}
    client = session.get("client")
    if not client:
        return {"ok": False, "message": "登录客户端已失效，请重新发送验证码"}
    try:
        is_connected = client.is_connected() if hasattr(client, "is_connected") else True
        if not is_connected:
            await asyncio.wait_for(client.connect(), timeout=20)
        sent = await asyncio.wait_for(client.send_code_request(session["phone"]), timeout=25)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "message": _classify_telegram_error(exc)}
    session["phone_code_hash"] = getattr(sent, "phone_code_hash", "") or session.get("phone_code_hash", "")
    session["created_at"] = time.time()
    await _append_account_login_event(
        "info",
        "account_login_code_resent",
        f"账号 {session['phone']} 登录验证码已重新发送",
        {
            "login_id": login_id,
            "phone": session["phone"],
            "api_profile_id": session.get("profile_id"),
            "api_id": session.get("api_id"),
            "proxy_id": session.get("proxy_id"),
        },
    )
    return {"ok": True, "timeout": 45, "message": "验证码已重新发送"}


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


async def harden_account_session(account_id: int) -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT phone, status FROM accounts WHERE id = ?", (account_id,))
        row = await cursor.fetchone()
        await cursor.close()
        if not row:
            await _append_event_log(
                db,
                level="error",
                event_type="account_session_harden_failed",
                message=f"账号 ID {account_id} Session 加固失败: 账号不存在",
                details={"account_id": account_id, "reason": "not_found"},
            )
            await db.commit()
            return {"ok": False, "account_id": account_id, "terminated": 0, "message": "账号不存在"}
        phone = str(row["phone"] or "").strip() or f"#{account_id}"
        status = str(row["status"] or "offline").strip() or "offline"
    client = TELEGRAM_CLIENTS.get(account_id)
    if status != "online" or not client or not client.is_connected():
        message = "请先设置账号上线"
        await _append_account_event(account_id, "warning", "account_session_harden_skipped", f"账号 {phone}（ID {account_id}）Session 加固跳过: {message}", {"account_id": account_id, "phone": phone, "reason": "not_online"})
        return {"ok": False, "account_id": account_id, "terminated": 0, "message": message}
    try:
        from telethon.tl.functions.account import GetAuthorizationsRequest, ResetAuthorizationRequest

        result = await asyncio.wait_for(client(GetAuthorizationsRequest()), timeout=15)
        authorizations = list(getattr(result, "authorizations", []) or [])
        targets = [item for item in authorizations if not bool(getattr(item, "current", False))]
        terminated = 0
        failed: list[dict] = []
        for item in targets:
            auth_hash = int(getattr(item, "hash", 0) or 0)
            if not auth_hash:
                continue
            try:
                await asyncio.wait_for(client(ResetAuthorizationRequest(hash=auth_hash)), timeout=15)
                terminated += 1
            except Exception as exc:  # noqa: BLE001
                failed.append({"hash": auth_hash, "message": _classify_telegram_error(exc), "telegram_error_type": type(exc).__name__})
        if failed:
            message = f"Session 加固部分失败：已终止 {terminated} 个其他登录，失败 {len(failed)} 个"
            await _append_account_event(account_id, "warning", "account_session_harden_partial", f"账号 {phone}（ID {account_id}）{message}", {"account_id": account_id, "phone": phone, "terminated": terminated, "failed": failed, "authorization_count": len(authorizations)})
            return {"ok": False, "account_id": account_id, "terminated": terminated, "failed": len(failed), "message": message}
        message = f"Session 加固完成：已终止 {terminated} 个其他登录设备"
        await _append_account_event(account_id, "info", "account_session_hardened", f"账号 {phone}（ID {account_id}）{message}", {"account_id": account_id, "phone": phone, "terminated": terminated, "authorization_count": len(authorizations)})
        return {"ok": True, "account_id": account_id, "terminated": terminated, "message": message}
    except Exception as exc:  # noqa: BLE001
        message = _classify_telegram_error(exc)
        await _append_account_event(account_id, "error", "account_session_harden_failed", f"账号 {phone}（ID {account_id}）Session 加固失败: {message}", {"account_id": account_id, "phone": phone, "error": str(exc), "telegram_error_type": type(exc).__name__})
        return {"ok": False, "account_id": account_id, "terminated": 0, "message": message}


async def bulk_harden_account_sessions(account_ids: list[int]) -> dict:
    normalized = sorted({int(account_id) for account_id in account_ids if int(account_id) > 0})
    if not normalized:
        return {"ok": False, "updated": 0, "failed": 0, "message": "请选择至少一个在线账号", "results": []}
    semaphore = asyncio.Semaphore(3)

    async def run_one(account_id: int) -> dict:
        async with semaphore:
            return await harden_account_session(account_id)

    results = await asyncio.gather(*(run_one(account_id) for account_id in normalized))
    success = [item for item in results if item.get("ok")]
    failed = [item for item in results if not item.get("ok")]
    terminated = sum(int(item.get("terminated") or 0) for item in success)
    message = f"批量 Session 加固完成：成功 {len(success)} / {len(results)}，终止 {terminated} 个其他登录设备"
    if failed:
        message += f"，失败 {len(failed)}"
    async with aiosqlite.connect(DB_PATH) as db:
        await _append_event_log(
            db,
            level="info" if not failed else "warning",
            event_type="accounts_bulk_session_hardened",
            message=message,
            details={"account_ids": normalized, "success": len(success), "failed": len(failed), "terminated": terminated, "results": results},
        )
        await db.commit()
    return {"ok": len(success) > 0 and not failed, "updated": len(success), "failed": len(failed), "terminated": terminated, "message": message, "results": results}


async def fetch_account_joined_groups(account_id: int) -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            "SELECT tg_resource_id, tg_chat_id, title, link, member_count, status, synced_at FROM account_joined_groups WHERE account_id = ? ORDER BY title",
            (account_id,),
        )
        rows = await cursor.fetchall()
    items = [dict(r) for r in rows]
    return {"ok": True, "items": items, "total": len(items)}


async def mark_account_joined_group_left_best_effort(
    account_id: int,
    *,
    tg_chat_id: str | int | None = None,
    tg_resource_id: int | None = None,
    group_link: str = "",
    display_link: str = "",
    reason: str = "",
) -> dict:
    """Narrowly mark one account-group asset as left when runtime has strong evidence.

    This is intentionally best-effort and scoped to a single account plus the best
    available group identifiers.  It does not scan Telegram dialogs and only
    updates rows that are currently active.
    """
    try:
        normalized_account_id = int(account_id or 0)
    except (TypeError, ValueError):
        normalized_account_id = 0
    if normalized_account_id <= 0:
        return {"ok": False, "updated": 0, "message": "invalid account_id"}

    identifiers: list[str] = []
    params: list[object] = [normalized_account_id]
    chat_id = str(tg_chat_id or "").strip()
    if chat_id:
        identifiers.append("g.tg_chat_id = ?")
        params.append(chat_id)
    try:
        resource_id = int(tg_resource_id or 0)
    except (TypeError, ValueError):
        resource_id = 0
    if resource_id > 0:
        # tg_chat_id is the stable Telegram identity.  Only use resource id when
        # chat id is unavailable, so a stale/reused link cannot broaden the
        # update beyond the single intended account-group row.
        if not identifiers:
            identifiers.append("g.tg_resource_id = ?")
            params.append(resource_id)

    link_candidates: list[str] = []
    for raw_link in (group_link, display_link):
        raw = str(raw_link or "").strip()
        if not raw:
            continue
        normalized = _normalize_group_link(raw)
        for candidate in (raw, normalized, f"https://t.me/{normalized}" if normalized and not normalized.startswith("tg://") else ""):
            candidate = str(candidate or "").strip()
            if candidate and candidate not in link_candidates:
                link_candidates.append(candidate)
    if link_candidates and not identifiers:
        placeholders = ",".join("?" for _ in link_candidates)
        identifiers.append(
            f"""
            (
                g.link IN ({placeholders})
                OR EXISTS (
                    SELECT 1 FROM tg_resources r
                    WHERE r.id = g.tg_resource_id
                      AND (r.link IN ({placeholders}) OR r.display_link IN ({placeholders}))
                )
            )
            """
        )
        params.extend(link_candidates)
        params.extend(link_candidates)
        params.extend(link_candidates)

    if not identifiers:
        return {"ok": False, "updated": 0, "message": "missing group identifiers"}

    try:
        async with aiosqlite.connect(DB_PATH) as db:
            cursor = await db.execute(
                f"""
                UPDATE account_joined_groups AS g
                SET status = 'left', synced_at = CURRENT_TIMESTAMP
                WHERE g.account_id = ?
                  AND g.status = 'active'
                  AND ({' OR '.join(identifiers)})
                """,
                params,
            )
            updated = int(cursor.rowcount or 0)
            await cursor.close()
            if updated:
                await _append_event_log(
                    db,
                    level="warning",
                    event_type="account_joined_group_asset_marked_left",
                    message=f"账号 {normalized_account_id} 的群资产已按运行时证据标记为 left",
                    details={
                        "account_id": normalized_account_id,
                        "tg_chat_id": chat_id,
                        "tg_resource_id": resource_id or None,
                        "group_link": group_link,
                        "display_link": display_link,
                        "reason": reason[:500],
                        "updated": updated,
                    },
                )
            await db.commit()
        return {"ok": updated > 0, "updated": updated}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "updated": 0, "message": str(exc)}


async def sync_account_joined_groups(account_id: int) -> dict:
    client = TELEGRAM_CLIENTS.get(account_id)
    if not client or not client.is_connected():
        return {"ok": False, "message": "账号未连接，请先上线"}
    return await _refresh_account_joined_group_count(account_id, client, source="manual_sync")


async def sync_all_account_joined_groups() -> dict:
    """Synchronize joined group assets for all currently connected accounts."""
    results: list[dict] = []
    success_count = 0
    failed_count = 0
    connected_items = [
        (account_id, client)
        for account_id, client in list(TELEGRAM_CLIENTS.items())
        if client and client.is_connected()
    ]
    if not connected_items:
        return {"ok": False, "message": "没有在线账号可同步", "results": []}
    for account_id, client in connected_items:
        result = await _refresh_account_joined_group_count(account_id, client, source="manual_sync_all")
        item = {"account_id": account_id, **result}
        results.append(item)
        if result.get("ok"):
            success_count += 1
        else:
            failed_count += 1
    return {
        "ok": success_count > 0,
        "success_count": success_count,
        "failed_count": failed_count,
        "total": len(connected_items),
        "results": results,
        "message": f"已同步 {success_count} 个在线账号，失败 {failed_count} 个",
    }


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
    if not payload:
        return {"ok": False, "message": "请选择要更新的资料"}
    if "full_name" in payload and not full_name:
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
        name_changed = "full_name" in payload and current_full_name != full_name
        username_changed = "username" in payload and current_username != username
        bio_changed = "bio" in payload and current_bio != bio

        if not (name_changed or username_changed or bio_changed or avatar_base64):
            current_avatar_url = await _download_account_avatar_data_url(client, current_me)
            return {"ok": True, "message": "资料没有变化", "profile": {"full_name": current_full_name, "username": current_username, "bio": current_bio, "avatar_url": current_avatar_url}}

        if name_changed or bio_changed:
            # Telethon omits None fields. An empty string explicitly clears a field.
            request = UpdateProfileRequest(
                first_name=full_name if name_changed else None,
                last_name="" if name_changed else None,
                about=bio if bio_changed else None,
            )
            await asyncio.wait_for(client(request), timeout=20)
        if username_changed:
            await asyncio.wait_for(client(UpdateUsernameRequest(username=username)), timeout=20)
        if avatar_base64:
            avatar_bytes = _decode_data_url_payload(avatar_base64)
            uploaded_file = await asyncio.wait_for(client.upload_file(avatar_bytes, file_name="profile-avatar.jpg"), timeout=30)
            await asyncio.wait_for(client(UploadProfilePhotoRequest(file=uploaded_file)), timeout=30)

        me = await asyncio.wait_for(client.get_me(), timeout=15)
        full = await asyncio.wait_for(client(GetFullUserRequest("me")), timeout=15)
        full_user = getattr(full, "full_user", None)
        next_full_name = " ".join(part for part in [str(getattr(me, "first_name", "") or "").strip(), str(getattr(me, "last_name", "") or "").strip()] if part).strip()
        next_username = str(getattr(me, "username", "") or "")
        next_bio = str(getattr(full_user, "about", "") or "")
        async with aiosqlite.connect(DB_PATH) as db:
            if name_changed or (username_changed and not next_full_name):
                display_name = next_full_name or next_username or phone
                await db.execute("UPDATE accounts SET display_name = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?", (display_name, account_id))
            else:
                await db.execute("UPDATE accounts SET updated_at = CURRENT_TIMESTAMP WHERE id = ?", (account_id,))
            await _append_event_log(db, level="info", event_type="account_profile_updated", message=f"账号 {phone}（ID {account_id}）资料已更新", details={"account_id": account_id, "phone": phone, "full_name": next_full_name, "username": next_username, "bio_length": len(next_bio), "avatar_updated": bool(avatar_base64)})
            await db.commit()

        return {
            "ok": True,
            "message": "账号资料已更新",
            "profile": {
                "full_name": next_full_name,
                "username": next_username,
                "bio": next_bio,
                "avatar_url": await _download_account_avatar_data_url(client, me),
            },
        }
    except Exception as exc:  # noqa: BLE001
        message = _classify_telegram_error(exc)
        await _append_account_event(account_id, "error", "account_profile_update_failed", f"账号 {phone}（ID {account_id}）更新资料失败: {message}", {"account_id": account_id, "phone": phone, "error": str(exc), "telegram_error_type": type(exc).__name__})
        return {"ok": False, "message": message}


async def set_account_two_step_password(account_id: int, password: str, current_password: str = "") -> dict:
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

    next_password = str(password or "").strip()
    old_password = str(current_password or "").strip() or None
    if not next_password:
        return {"ok": False, "message": "二级密码不能为空"}

    try:
        await asyncio.wait_for(client.edit_2fa(current_password=old_password, new_password=next_password), timeout=35)
        await _append_account_event(account_id, "info", "account_two_step_password_updated", f"账号 {phone}（ID {account_id}）二级密码已设置", {"account_id": account_id, "phone": phone})
        return {"ok": True, "message": "二级密码已设置"}
    except Exception as exc:  # noqa: BLE001
        message = _classify_telegram_error(exc)
        error_type = type(exc).__name__
        if error_type in {"PasswordHashInvalidError", "PasswordRequiredError"} or "current password" in str(exc).lower():
            message = "当前账号已有二级密码，请填写正确的旧二级密码"
        await _append_account_event(account_id, "error", "account_two_step_password_failed", f"账号 {phone}（ID {account_id}）设置二级密码失败: {message}", {"account_id": account_id, "phone": phone, "error": str(exc), "telegram_error_type": error_type})
        return {"ok": False, "message": message}


async def bulk_set_account_two_step_passwords(account_ids: list[int], password: str, current_password: str = "") -> dict:
    normalized = sorted({int(account_id) for account_id in account_ids if int(account_id) > 0})
    if not normalized:
        return {"ok": False, "updated": 0, "failed": 0, "message": "请选择至少一个账号", "results": []}
    results: list[dict] = []
    for account_id in normalized:
        result = await set_account_two_step_password(account_id, password, current_password)
        results.append({"account_id": account_id, **result})
    success = [item for item in results if item.get("ok")]
    failed = [item for item in results if not item.get("ok")]
    message = f"批量设置二级密码完成：成功 {len(success)} / {len(results)}"
    if failed:
        message += f"，失败 {len(failed)}"
    return {"ok": len(failed) == 0, "updated": len(success), "failed": len(failed), "message": message, "results": results}


async def connect_account(account_id: int) -> dict:
    lock = ACCOUNT_CONNECT_LOCKS.setdefault(account_id, asyncio.Lock())
    async with lock:
        return await _connect_account_locked(account_id)


async def _connect_account_locked(account_id: int, attempted_proxy_ids: list[int] | None = None) -> dict:
    attempted_proxy_ids = attempted_proxy_ids or []
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        config = await _fetch_account_runtime_config(db, account_id)
        if not config:
            return {"ok": False, "status": "missing_account", "message": "账号不存在"}
        phone = config["phone"] or f"#{account_id}"

    client = TELEGRAM_CLIENTS.get(account_id)
    if client and client.is_connected():
        await _update_account_status(account_id, "online")
        _refresh_account_joined_group_count_background(account_id, client, source="connect_existing")
        return {"ok": True, "status": "online", "message": "账号已在线"}

    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE accounts SET status = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?", ("connecting", account_id))
        await _append_event_log(db, level="info", event_type="account_connect_start", message=f"账号 {phone}（ID {account_id}）开始上线连接，{_runtime_config_summary(config)}", details=_runtime_config_details(config, account_id, phone))
        await db.commit()

    proxy_config_check = await _ensure_configured_proxy_available(config, account_id, phone, operation="connect")
    if proxy_config_check:
        return proxy_config_check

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
            _refresh_account_joined_group_count_background(account_id, client, source="connect_existing")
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
        _refresh_account_joined_group_count_background(account_id, client, source="connect")
        # Reattach only opted-in receivers. Never sign an account in merely because the app started.
        try:
            from app.task_runtime import get_task_runtime_manager

            await get_task_runtime_manager().pm_listener.restore_fixed_reply(account_id, client)
        except Exception as exc:
            await _append_account_event(account_id, "warning", "fixed_reply_listener_failed",
                                        "固定回复监听未恢复，请重新开启。", {"error_type": type(exc).__name__})
        return {"ok": True, "status": "online", "message": "账号已真实连接上线"}
    except Exception as exc:  # noqa: BLE001
        if client:
            try:
                await client.disconnect()
            except Exception:
                pass
        TELEGRAM_CLIENTS.pop(account_id, None)
        message = _classify_telegram_error(exc)
        error_type = type(exc).__name__

        error_text = str(exc).lower()
        session_error_types = {
            "AuthKeyDuplicatedError",
            "AuthKeyError",
            "AuthKeyUnregisteredError",
            "SessionPasswordNeededError",
            "UnauthorizedError",
            "UserDeactivatedBanError",
            "UserDeactivatedError",
        }
        is_session_error = error_type in session_error_types or "authorization key" in error_text or "session" in error_text
        is_proxy_error = not is_session_error and (
            isinstance(exc, (TimeoutError, asyncio.TimeoutError, ConnectionError, OSError))
            or "timeout" in error_text
            or "connection to telegram failed" in error_text
            or "proxy" in error_text
        )

        # 手动上线不自动修改账号绑定代理；只把明确失败的代理标记为不可用。
        proxy = config.get("proxy") or {}
        current_proxy_id = int(proxy.get("id") or 0)
        if is_proxy_error and current_proxy_id:
            async with aiosqlite.connect(DB_PATH) as db:
                await db.execute(
                    """
                    UPDATE proxy_servers
                    SET is_valid = 0, last_test_result = ?, last_tested_at = CURRENT_TIMESTAMP, updated_at = CURRENT_TIMESTAMP
                    WHERE id = ?
                    """,
                    (message[:500], current_proxy_id),
                )
                await db.commit()

        status = "session_revoked" if _is_auth_key_duplicated_error(exc) else "connect_failed"
        # 所有重试都失败或不是代理问题
        await _mark_account_status(account_id, status, "error", "account_connect_failed", f"账号 {phone}（ID {account_id}）上线失败: {message}，{_runtime_config_summary(config)}", {**_runtime_config_details(config, account_id, phone), "error": str(exc), "telegram_error_type": error_type, "is_proxy_error": is_proxy_error, "is_session_error": is_session_error})
        return {"ok": False, "status": status, "message": message}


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


async def _refresh_account_joined_group_count(account_id: int, client: object, *, source: str) -> dict:
    lock = ACCOUNT_JOINED_GROUP_COUNT_LOCKS.setdefault(account_id, asyncio.Lock())
    async with lock:
        try:
            if not client or not client.is_connected():
                raise RuntimeError("账号未连接，无法同步已加群数")

            from telethon.tl.types import Channel
            from telethon.tl.types import Chat

            async def collect_groups() -> tuple[int, list[dict]]:
                count = 0
                groups = []
                async for dialog in client.iter_dialogs():
                    entity = getattr(dialog, "entity", None)
                    is_group = False
                    if isinstance(entity, Chat):
                        is_group = True
                    elif isinstance(entity, Channel) and bool(getattr(entity, "megagroup", False) or getattr(entity, "gigagroup", False)):
                        is_group = True
                    if is_group:
                        count += 1
                        tg_chat_id = str(getattr(entity, "id", "") or "")
                        username = getattr(entity, "username", "") or ""
                        rights = getattr(entity, "banned_rights", None)
                        groups.append({
                            "tg_chat_id": tg_chat_id,
                            "restricted_until": memberships.restriction_until(rights) if _banned_rights_block_text(rights) else None,
                            "title": getattr(entity, "title", "") or "",
                            "link": f"https://t.me/{username}" if username else "",
                            "member_count": getattr(entity, "participants_count", 0) or 0,
                        })
                return count, groups

            async def ensure_tg_resource(db: aiosqlite.Connection, group: dict) -> int | None:
                tg_chat_id = str(group.get("tg_chat_id") or "").strip()
                public_link = str(group.get("link") or "").strip()
                normalized_link = _normalize_group_link(public_link) if public_link else f"tg://chat/{tg_chat_id}"
                display_link = public_link or normalized_link
                cursor = None
                row = None
                if tg_chat_id:
                    cursor = await db.execute("SELECT id FROM tg_resources WHERE tg_chat_id = ?", (tg_chat_id,))
                    row = await cursor.fetchone()
                    await cursor.close()
                if not row and normalized_link:
                    cursor = await db.execute("SELECT id FROM tg_resources WHERE link = ?", (normalized_link,))
                    row = await cursor.fetchone()
                    await cursor.close()
                if row:
                    tg_resource_id = row[0]
                    await db.execute(
                        """
                        UPDATE tg_resources
                        SET title = ?, tg_chat_id = COALESCE(NULLIF(tg_chat_id, ''), ?),
                            member_count = ?, display_link = ?, last_checked_at = CURRENT_TIMESTAMP,
                            last_checked_by_account_id = ?, updated_at = CURRENT_TIMESTAMP
                        WHERE id = ?
                        """,
                        (group["title"], tg_chat_id, group["member_count"], display_link, account_id, tg_resource_id),
                    )
                    return tg_resource_id
                await db.execute(
                    """
                    INSERT INTO tg_resources (kind, link, display_link, title, tg_chat_id, is_private, member_count, source, last_checked_at, last_checked_by_account_id)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP, ?)
                    """,
                    ("group", normalized_link, display_link, group["title"], tg_chat_id, 0 if public_link else 1, group["member_count"], "account_sync", account_id),
                )
                cursor = await db.execute("SELECT last_insert_rowid()")
                new_row = await cursor.fetchone()
                await cursor.close()
                return new_row[0] if new_row else None

            group_count, groups = await asyncio.wait_for(collect_groups(), timeout=45)
            async with aiosqlite.connect(DB_PATH) as db:
                active_chat_ids = {g["tg_chat_id"] for g in groups if g.get("tg_chat_id")}
                for g in groups:
                    tg_resource_id = await ensure_tg_resource(db, g) if g.get("tg_chat_id") else None
                    if g["tg_chat_id"]:
                        asset_link = g["link"] or f"tg://chat/{g['tg_chat_id']}"
                        await db.execute(
                            """
                            INSERT INTO account_joined_groups (account_id, tg_resource_id, tg_chat_id, title, link, member_count, status, synced_at, send_restricted_until)
                            VALUES (?, ?, ?, ?, ?, ?, 'active', CURRENT_TIMESTAMP, ?)
                            ON CONFLICT(account_id, tg_chat_id) DO UPDATE SET
                                send_restricted_until = COALESCE(excluded.send_restricted_until, account_joined_groups.send_restricted_until),
                                tg_resource_id = excluded.tg_resource_id,
                                title = excluded.title,
                                link = excluded.link,
                                member_count = excluded.member_count,
                                status = 'active',
                                synced_at = CURRENT_TIMESTAMP
                            """,
                            (account_id, tg_resource_id, g["tg_chat_id"], g["title"], asset_link, g["member_count"], g["restricted_until"]),
                        )
                if active_chat_ids:
                    placeholders = ",".join("?" for _ in active_chat_ids)
                    await db.execute(
                        f"UPDATE account_joined_groups SET status = 'left', synced_at = CURRENT_TIMESTAMP WHERE account_id = ? AND status = 'active' AND tg_chat_id NOT IN ({placeholders})",
                        (account_id, *active_chat_ids),
                    )
                else:
                    await db.execute(
                        "UPDATE account_joined_groups SET status = 'left', synced_at = CURRENT_TIMESTAMP WHERE account_id = ? AND status = 'active'",
                        (account_id,),
                    )
                await db.execute(
                    "UPDATE accounts SET joined_group_count = ?, joined_group_count_synced_at = CURRENT_TIMESTAMP, joined_group_count_error = '', updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (group_count, account_id),
                )
                await _append_event_log(
                    db,
                    level="info",
                    event_type="account_joined_group_assets_synced",
                    message=f"账号 {account_id} 已同步群资产：{group_count} 个群组",
                    details={"account_id": account_id, "source": source, "joined_group_count": group_count},
                )
                await db.commit()
            return {"ok": True, "joined_group_count": group_count, "synced_groups": len(groups)}
        except Exception as exc:  # noqa: BLE001
            message = _classify_telegram_error(exc)
            async with aiosqlite.connect(DB_PATH) as db:
                await db.execute(
                    "UPDATE accounts SET joined_group_count_error = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (message[:500], account_id),
                )
                await _append_event_log(
                    db,
                    level="warning",
                    event_type="account_joined_group_assets_sync_failed",
                    message=f"账号 {account_id} 同步群资产失败: {message}",
                    details={"account_id": account_id, "source": source, "error": str(exc), "telegram_error_type": type(exc).__name__},
                )
                await db.commit()
            return {"ok": False, "message": message}


def _refresh_account_joined_group_count_background(account_id: int, client: object, *, source: str) -> None:
    async def runner() -> None:
        await _refresh_account_joined_group_count(account_id, client, source=source)

    asyncio.create_task(runner())


async def _record_account_joined_group(account_id: int, group_link: str, group_entity: object | None = None) -> None:
    """Record a single group join immediately after successful join (no iter_dialogs)."""
    try:
        normalized = _normalize_group_link(group_link)
        async with aiosqlite.connect(DB_PATH) as db:
            entity_tg_chat_id = str(getattr(group_entity, "id", "") or "").strip() if group_entity else ""
            entity_title = str(getattr(group_entity, "title", "") or "").strip() if group_entity else ""
            entity_username = str(getattr(group_entity, "username", "") or "").strip() if group_entity else ""
            entity_member_count = int(getattr(group_entity, "participants_count", 0) or 0) if group_entity else 0
            row = None
            if entity_tg_chat_id:
                cursor = await db.execute("SELECT id, title, tg_chat_id, member_count FROM tg_resources WHERE tg_chat_id = ?", (entity_tg_chat_id,))
                row = await cursor.fetchone()
                await cursor.close()
            if not row:
                cursor = await db.execute("SELECT id, title, tg_chat_id, member_count FROM tg_resources WHERE link = ?", (normalized,))
                row = await cursor.fetchone()
                await cursor.close()
            resource_link = normalized
            if not row:
                if not entity_tg_chat_id:
                    return  # Group ID is unavailable; full sync on next connect will reconcile
                if entity_username:
                    resource_link = _normalize_group_link(f"https://t.me/{entity_username}")
                    display_link = f"https://t.me/{entity_username}"
                else:
                    resource_link = f"tg://chat/{entity_tg_chat_id}"
                    display_link = resource_link
                await db.execute(
                    """
                    INSERT INTO tg_resources (kind, link, display_link, title, tg_chat_id, is_private, member_count, source, last_checked_at, last_checked_by_account_id)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP, ?)
                    """,
                    ("group", resource_link, display_link, entity_title, entity_tg_chat_id, 0 if entity_username else 1, entity_member_count, "account_sync", account_id),
                )
                cursor = await db.execute("SELECT last_insert_rowid()")
                inserted = await cursor.fetchone()
                await cursor.close()
                row = (inserted[0] if inserted else None, entity_title, entity_tg_chat_id, entity_member_count)
            tg_resource_id, title, tg_chat_id, member_count = row[0], row[1], row[2], row[3]
            title = entity_title or title
            tg_chat_id = entity_tg_chat_id or tg_chat_id
            member_count = entity_member_count or member_count
            if not tg_chat_id:
                return
            rights = getattr(group_entity, "banned_rights", None)
            restricted_until = memberships.restriction_until(rights) if _banned_rights_block_text(rights) else None
            await db.execute(
                """
                INSERT INTO account_joined_groups (account_id, tg_resource_id, tg_chat_id, title, link, member_count, status, synced_at, send_restricted_until)
                VALUES (?, ?, ?, ?, ?, ?, 'active', CURRENT_TIMESTAMP, ?)
                ON CONFLICT(account_id, tg_chat_id) DO UPDATE SET
                    send_restricted_until = COALESCE(excluded.send_restricted_until, account_joined_groups.send_restricted_until),
                    tg_resource_id = excluded.tg_resource_id,
                    title = excluded.title,
                    link = excluded.link,
                    member_count = excluded.member_count,
                    status = 'active',
                    synced_at = CURRENT_TIMESTAMP
                """,
                (account_id, tg_resource_id, tg_chat_id, title, resource_link, member_count, restricted_until),
            )
            await db.commit()
    except Exception:  # noqa: BLE001
        pass  # Non-critical; full sync on next connect will reconcile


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
    proxy_error = config.get("proxy_error") or {}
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
        "configured_proxy_id": config.get("configured_proxy_id"),
        "proxy_error": proxy_error.get("message") or "",
        "proxy_error_reason": proxy_error.get("reason") or "",
        "proxy_timeout_seconds": _account_proxy_timeout_seconds(config),
        "risk_policy": (config.get("group") or {}).get("risk_policy") or "",
    }


def _runtime_config_summary(config: dict) -> str:
    profile = config.get("profile") or {}
    proxy = config.get("proxy") or {}
    proxy_error = config.get("proxy_error") or {}
    api_label = profile.get("name") or profile.get("api_id") or "未配置API"
    if proxy:
        proxy_label = f"{proxy.get('name') or proxy.get('proxy_host') or '代理'}({proxy.get('proxy_type') or '-'}://{proxy.get('proxy_host') or '-'}:{proxy.get('proxy_port') or '-'})"
        if str(proxy.get("proxy_type") or "").lower() == "mtproto":
            note = _mtproto_secret_note(str(proxy.get("secret") or ""))
            if note:
                proxy_label = f"{proxy_label}，{note}"
    elif proxy_error:
        proxy_label = proxy_error.get("message") or "代理配置异常"
    else:
        proxy_label = "直连/未配置代理"
    return f"API={api_label}，代理={proxy_label}"


async def _ensure_configured_proxy_available(config: dict, account_id: int, phone: str, *, operation: str) -> dict | None:
    proxy_error = config.get("proxy_error") or {}
    if not proxy_error:
        return None
    message = str(proxy_error.get("message") or "账号绑定的代理不可用").strip() or "账号绑定的代理不可用"
    status = "connect_failed" if operation == "connect" else "login_check_failed"
    await _mark_account_status(
        account_id,
        status,
        "warning",
        "account_configured_proxy_unavailable",
        f"账号 {phone}（ID {account_id}）{ '上线' if operation == 'connect' else '验证' }失败: {message}，{_runtime_config_summary(config)}",
        {**_runtime_config_details(config, account_id, phone), "message": message, "operation": operation},
    )
    return {"ok": False, "status": status, "message": message}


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

    proxy_config_check = await _ensure_configured_proxy_available(config, account_id, phone, operation="validate")
    if proxy_config_check:
        return proxy_config_check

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
        client = TELEGRAM_CLIENTS.get(account_id)
        should_disconnect = False
        if not client or not client.is_connected():
            client = await _create_telegram_client(config)
            should_disconnect = True
        await _append_account_event(account_id, "info", "account_validate_connecting", f"账号 {phone}（ID {account_id}）正在连接 Telegram，{_runtime_config_summary(config)}", {**_runtime_config_details(config, account_id, phone), "status": "validating", "step": "connect"})
        if should_disconnect:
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
                    await _refresh_account_joined_group_count(account_id, client, source="validate")
        finally:
            if should_disconnect:
                await client.disconnect()
    except Exception as exc:  # noqa: BLE001
        status, message = _classify_validation_error(exc)

    level = "info" if status in {"session_ok"} else "warning"
    await _mark_account_status(account_id, status, level, "account_validate_finished", f"账号 {phone}（ID {account_id}）验证完成: {message}，{_runtime_config_summary(config)}", {**_runtime_config_details(config, account_id, phone), "message": message})
    return {"ok": status in {"session_ok"}, "status": status, "message": message}


async def bulk_validate_accounts(account_ids: list[int]) -> dict:
    normalized = sorted({int(account_id) for account_id in account_ids if int(account_id) > 0})
    if not normalized:
        return {"ok": False, "updated": 0, "failed": 0, "message": "请选择至少一个账号", "results": []}

    semaphore = asyncio.Semaphore(3)

    async def run_one(account_id: int) -> dict:
        async with semaphore:
            result = await validate_account(account_id)
            return {"account_id": account_id, **result}

    results = await asyncio.gather(*(run_one(account_id) for account_id in normalized))
    success = [item for item in results if item.get("ok")]
    failed = [item for item in results if not item.get("ok")]
    message = f"批量验证完成：成功 {len(success)} / {len(results)}"
    if failed:
        message += f"，失败 {len(failed)}"
    async with aiosqlite.connect(DB_PATH) as db:
        await _append_event_log(
            db,
            level="info" if not failed else "warning",
            event_type="accounts_bulk_validate",
            message=message,
            details={"account_ids": normalized, "success": len(success), "failed": len(failed), "results": results},
        )
        await db.commit()
    return {"ok": len(failed) == 0, "updated": len(success), "failed": len(failed), "message": message, "results": results}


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
    proxy_error = None
    if proxy_id:
        proxy_source = "账号" if account.get("proxy_id") else "分组默认"
        cursor = await db.execute("SELECT id, name, proxy_type, proxy_host, proxy_port, username, password, secret, enabled, source_type, source_subscription_id FROM proxy_servers WHERE id = ?", (proxy_id,))
        proxy_row = await cursor.fetchone()
        await cursor.close()
        if proxy_row and int(proxy_row["enabled"] or 0):
            proxy = dict(proxy_row)
        elif proxy_row:
            proxy_error = {"reason": "disabled", "proxy_id": int(proxy_id), "message": f"{proxy_source}绑定的代理已停用，请刷新订阅或重新分配代理"}
        else:
            proxy_error = {"reason": "missing", "proxy_id": int(proxy_id), "message": f"{proxy_source}绑定的代理记录已丢失，请刷新订阅或重新分配代理"}

    return {
        "account": account,
        "group": group or {},
        "phone": str(account.get("phone") or "").strip(),
        "session_path": str(account.get("session_path") or "").strip(),
        "profile": profile,
        "proxy": proxy,
        "configured_proxy_id": int(proxy_id or 0) or None,
        "proxy_error": proxy_error,
    }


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
    # Runtime login paths must never connect a session only to detect API settings.
    return None


async def _legacy_detect_session_api_profile(db: aiosqlite.Connection, account: dict, group: dict | None = None) -> dict | None:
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
    # Disabled by policy: API detection must not create Telegram connections in runtime paths.
    return None


async def _legacy_try_detect_session_api(account: dict, profile: dict) -> dict[str, str] | None:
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


async def _resolve_runtime_session_file(session_path: str) -> Path:
    session_file = Path(session_path).expanduser()
    if session_file.is_absolute():
        return session_file

    settings = await fetch_settings()
    session_dir = Path(str(settings.get("session_dir") or DATA_DIR / "sessions")).expanduser()
    return session_dir / session_file


async def _create_telegram_client(config: dict):
    try:
        from telethon import TelegramClient
    except ImportError as exc:
        raise RuntimeError("缺少 telethon 依赖，请先安装 backend/requirements.txt") from exc

    profile = config.get("profile") or {}
    session_path = str(config.get("session_path") or "").strip()
    if not session_path:
        raise RuntimeError("未填写 Session 路径")
    session_file = await _resolve_runtime_session_file(session_path)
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
    if _is_auth_key_duplicated_error(exc):
        return "session_revoked", "Session 授权密钥已被 Telegram 作废，需要重新登录生成 Session"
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
    if _is_auth_key_duplicated_error(exc):
        return "Session 授权密钥已被 Telegram 作废，需要重新登录生成 Session"
    if isinstance(exc, asyncio.TimeoutError):
        return "Telegram 连接超时，请检查网络、代理、API 配置或 Session 状态"
    return f"Telegram 操作失败: {exc}"


def _is_auth_key_duplicated_error(exc: Exception) -> bool:
    error_name = type(exc).__name__
    error_text = str(exc).lower()
    return (
        error_name == "AuthKeyDuplicatedError"
        or "two different ip addresses" in error_text
        or "used under two different ip" in error_text
        or ("authorization key" in error_text and "different ip" in error_text)
    )


async def import_session_files(payload: dict) -> dict:
    directory = Path(str(payload.get("directory") or "").strip())
    if not directory.exists() or not directory.is_dir():
        return {"ok": False, "imported": 0, "skipped": 0, "message": f"Session 目录不存在: {directory}"}
    group_id = payload.get("group_id")
    api_profile_id = payload.get("api_profile_id")
    proxy_id = payload.get("proxy_id")
    harden_after_import = bool(payload.get("harden_after_import"))
    imported = 0
    skipped = 0
    imported_account_ids: list[int] = []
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
        created = await create_account(
            {
                "phone": phone,
                "display_name": stem,
                "group_id": group_id,
                "api_profile_id": api_profile_id,
                "proxy_id": proxy_id,
                "session_path": str(session_file),
            }
        )
        if not created.get("ok"):
            skipped += 1
            continue
        account_id = int(created.get("id") or 0)
        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute(
                "UPDATE accounts SET session_path = ? WHERE phone = ?",
                (str(session_file), phone),
            )
            await db.commit()
        imported += 1
        if account_id:
            imported_account_ids.append(account_id)
    hardening_summary = None
    if harden_after_import and imported_account_ids:
        hardening_results = []
        for account_id in imported_account_ids:
            online_result = await set_account_online(account_id, True)
            if not online_result.get("ok"):
                message = online_result.get("message") or "账号上线失败"
                await _append_account_event(
                    account_id,
                    "error",
                    "account_session_harden_failed",
                    f"账号 ID {account_id} 导入后自动加固失败: {message}",
                    {"account_id": account_id, "reason": "online_failed", "online_result": online_result},
                )
                hardening_results.append({"account_id": account_id, "ok": False, "terminated": 0, "message": message})
                continue
            hardening_results.append(await harden_account_session(account_id))
        hardening_success = [item for item in hardening_results if item.get("ok")]
        hardening_failed = [item for item in hardening_results if not item.get("ok")]
        hardening_terminated = sum(int(item.get("terminated") or 0) for item in hardening_success)
        hardening_summary = {
            "ok": len(hardening_success) > 0 and not hardening_failed,
            "updated": len(hardening_success),
            "failed": len(hardening_failed),
            "terminated": hardening_terminated,
            "message": f"导入后自动加固完成：成功 {len(hardening_success)} / {len(hardening_results)}，终止 {hardening_terminated} 个其他登录设备" + (f"，失败 {len(hardening_failed)}" if hardening_failed else ""),
            "results": hardening_results,
        }
    async with aiosqlite.connect(DB_PATH) as db:
        await _append_event_log(
            db,
            level="info",
            event_type="session_import",
            message=f"Session 导入完成: 新增 {imported}, 跳过 {skipped}" + (f"；{hardening_summary['message']}" if hardening_summary else ""),
            details={"directory": str(directory), "imported": imported, "skipped": skipped, "harden_after_import": harden_after_import, "hardening": hardening_summary},
        )
        await db.commit()
    return {"ok": True, "imported": imported, "skipped": skipped, "message": f"Scanned {directory}", "hardening": hardening_summary}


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
                   strategy, region_filter, node_count, node_summary, nodes, preview_nodes,
                   speed_test_status, speed_test_current_node, speed_test_completed, speed_test_total,
                   last_refresh_at, last_error, created_at, updated_at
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
        item["nodes"] = _with_node_keys(item["nodes"])
        try:
            item["preview_nodes"] = json.loads(item.get("preview_nodes") or "[]")
        except json.JSONDecodeError:
            item["preview_nodes"] = []
        item["preview_nodes"] = _with_node_keys(item["preview_nodes"])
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
        if scheme in {"hysteria2", "hy2"}:
            node = _parse_hysteria2_uri_node(raw, parsed)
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


def _parse_hysteria2_uri_node(raw_uri: str, parsed) -> dict | None:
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
    raw: dict[str, object] = {"name": name, "type": "hysteria2", "server": server, "port": port_value, "password": password, "tls": True}
    sni = str((query.get("sni") or query.get("peer") or query.get("serverName") or [""])[0] or "").strip()
    if sni:
        raw["sni"] = sni
    insecure = str((query.get("insecure") or query.get("allowInsecure") or [""])[0] or "").strip().lower()
    if insecure:
        raw["skip-cert-verify"] = insecure in {"1", "true", "yes"}
    obfs_type = str((query.get("obfs") or query.get("obfs-type") or query.get("obfs_type") or [""])[0] or "").strip()
    obfs_password = str((query.get("obfs-password") or query.get("obfs_password") or query.get("obfsPassword") or [""])[0] or "").strip()
    if obfs_type or obfs_password:
        raw["obfs"] = {"type": obfs_type or "salamander", "password": obfs_password}
    for source_key, target_key in (("upmbps", "up_mbps"), ("up_mbps", "up_mbps"), ("downmbps", "down_mbps"), ("down_mbps", "down_mbps")):
        value = str((query.get(source_key) or [""])[0] or "").strip()
        if value:
            raw[target_key] = value
    return {"name": name, "type": "hysteria2", "server": server, "port": port_value, "latency_ms": None, "test_status": "idle", "assigned_port": None, "raw": raw}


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


def _is_valid_node_name(node_name: str) -> bool:
    """
    检查节点名称是否有效（排除包含特定关键词的节点）
    
    排除包含以下关键词的节点：
    - 剩余
    - 距离
    - 到期
    - 套餐
    """
    exclude_keywords = ["剩余", "距离", "到期", "套餐"]
    node_name_lower = node_name.lower()
    return not any(keyword in node_name_lower for keyword in exclude_keywords)


def _filter_valid_nodes(nodes: list[dict]) -> list[dict]:
    """
    过滤掉名称包含特定关键词的节点
    """
    return [node for node in nodes if _is_valid_node_name(str(node.get("name") or ""))]


def _node_base_identity(node: dict) -> str:
    raw = node.get("raw") if isinstance(node.get("raw"), dict) else {}
    identity = {
        "name": str(node.get("name") or "").strip(),
        "type": str(node.get("type") or "").strip(),
        "server": str(node.get("server") or "").strip(),
        "port": str(node.get("port") or 0),
        "raw": raw,
    }
    return hashlib.sha1(json.dumps(identity, sort_keys=True, ensure_ascii=True).encode("utf-8")).hexdigest()[:16]


def _with_node_identity_indexes(nodes: list[dict]) -> list[dict]:
    seen: dict[str, int] = {}
    stamped: list[dict] = []
    for node in nodes:
        if not isinstance(node, dict):
            stamped.append(node)
            continue
        base = _node_base_identity(node)
        index = seen.get(base, 0)
        seen[base] = index + 1
        next_node = dict(node)
        next_node["_node_index"] = index
        stamped.append(next_node)
    return stamped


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


def _test_udp_endpoint(host: str, port: int) -> tuple[str, int | None]:
    if not host or port <= 0:
        return "invalid", None
    start = time.perf_counter()
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.settimeout(2)
            sock.connect((host, port))
            sock.send(b"\x00")
            latency_ms = int((time.perf_counter() - start) * 1000)
            return "ok", latency_ms
    except TimeoutError:
        return "timeout", None
    except OSError:
        return "error", None


def _subscription_node_type(node: dict) -> str:
    raw = node.get("raw") if isinstance(node.get("raw"), dict) else {}
    node_type = str(raw.get("type") or node.get("type") or "").strip().lower()
    return "hysteria2" if node_type == "hy2" else node_type


async def _speed_test_subscription_node_connectivity(node: dict) -> tuple[str, int | None, str]:
    if _subscription_node_type(node) == "hysteria2":
        status, latency = _test_udp_endpoint(str(node.get("server") or "").strip(), int(node.get("port") or 0))
        return status, latency, "UDP endpoint probe"
    status, latency = _test_tcp_endpoint(str(node.get("server") or "").strip(), int(node.get("port") or 0))
    return status, latency, "TCP endpoint probe"


async def _speed_test_nodes(nodes: list[dict], limit: int | None = None) -> list[dict]:
    tested: list[dict] = []
    for index, node in enumerate(nodes):
        next_node = dict(node)
        if limit is None or index < limit:
            status, latency, _ = await _speed_test_subscription_node_connectivity(next_node)
            next_node["test_status"] = status
            next_node["latency_ms"] = latency
        else:
            next_node["test_status"] = "idle"
            next_node["latency_ms"] = None
        tested.append(next_node)
    return tested


def _node_key(node: dict) -> str:
    fingerprint = _node_base_identity(node)
    return "|".join([
        str(node.get("name") or "").strip(),
        str(node.get("type") or "").strip(),
        str(node.get("server") or "").strip(),
        str(node.get("port") or 0),
        fingerprint,
        str(int(node.get("_node_index") or 0)),
    ])


def _with_node_keys(nodes: list[dict]) -> list[dict]:
    keyed: list[dict] = []
    for node in nodes:
        if not isinstance(node, dict):
            keyed.append(node)
            continue
        next_node = dict(node)
        next_node["node_key"] = _node_key(next_node)
        keyed.append(next_node)
    return keyed


def _node_key_name(node_key: str) -> str:
    return str(node_key or "").split("|", 1)[0].strip()


def _node_endpoint_key(node: dict) -> str:
    raw = node.get("raw") if isinstance(node.get("raw"), dict) else {}
    node_type = str(raw.get("type") or node.get("type") or "").strip().lower()
    server = str(raw.get("server") or node.get("server") or "").strip().lower()
    port = str(raw.get("port") or node.get("port") or 0).strip()
    return "|".join([node_type, server, port])


def _subscription_proxy_name(subscription_name: str, node_name: str) -> str:
    left = subscription_name.strip() or "机场订阅"
    right = node_name.strip() or "节点"
    return f"{left} / {right}"


async def _proxy_binding_counts(db: aiosqlite.Connection, proxy_id: int) -> tuple[int, int]:
    cursor = await db.execute("SELECT COUNT(*) FROM accounts WHERE proxy_id = ?", (proxy_id,))
    account_count = int((await cursor.fetchone())[0] or 0)
    await cursor.close()
    cursor = await db.execute("SELECT COUNT(*) FROM account_groups WHERE default_proxy_id = ?", (proxy_id,))
    group_count = int((await cursor.fetchone())[0] or 0)
    await cursor.close()
    return account_count, group_count


async def _reassign_proxy_bindings(db: aiosqlite.Connection, from_proxy_id: int, target_proxy_ids: list[int]) -> dict:
    targets = [int(proxy_id) for proxy_id in target_proxy_ids if int(proxy_id) > 0 and int(proxy_id) != int(from_proxy_id)]
    if not targets:
        return {"accounts": 0, "groups": 0, "target_proxy_id": None}
    placeholders = ",".join("?" for _ in targets)
    cursor = await db.execute(
        f"""
        SELECT p.id, COUNT(DISTINCT a.id) + COUNT(DISTINCT g.id) AS usage_count
        FROM proxy_servers p
        LEFT JOIN accounts a ON a.proxy_id = p.id
        LEFT JOIN account_groups g ON g.default_proxy_id = p.id
        WHERE p.id IN ({placeholders}) AND p.enabled = 1
        GROUP BY p.id
        ORDER BY usage_count ASC, p.id ASC
        LIMIT 1
        """,
        targets,
    )
    row = await cursor.fetchone()
    await cursor.close()
    if not row:
        return {"accounts": 0, "groups": 0, "target_proxy_id": None}
    target_proxy_id = int(row[0] or 0)
    if target_proxy_id <= 0:
        return {"accounts": 0, "groups": 0, "target_proxy_id": None}
    cursor = await db.execute("UPDATE accounts SET proxy_id = ?, updated_at = CURRENT_TIMESTAMP WHERE proxy_id = ?", (target_proxy_id, from_proxy_id))
    accounts = int(cursor.rowcount or 0)
    await cursor.close()
    cursor = await db.execute("UPDATE account_groups SET default_proxy_id = ?, updated_at = CURRENT_TIMESTAMP WHERE default_proxy_id = ?", (target_proxy_id, from_proxy_id))
    groups = int(cursor.rowcount or 0)
    await cursor.close()
    return {"accounts": accounts, "groups": groups, "target_proxy_id": target_proxy_id}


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
    
    # 过滤掉包含特定关键词的节点
    nodes = _with_node_identity_indexes(_filter_valid_nodes(nodes))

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
                "endpoint_key": _node_endpoint_key(node),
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
    existing_by_endpoint: dict[str, list[str]] = {}
    for node_key in existing:
        parts = node_key.rsplit("|", 5)
        if len(parts) != 6:
            continue
        endpoint_key = "|".join([parts[1].strip().lower(), parts[2].strip().lower(), parts[3].strip()])
        if endpoint_key:
            existing_by_endpoint.setdefault(endpoint_key, []).append(node_key)
    desired_endpoint_counts: dict[str, int] = {}
    for payload in desired.values():
        endpoint_key = str(payload.get("endpoint_key") or "")
        if endpoint_key:
            desired_endpoint_counts[endpoint_key] = desired_endpoint_counts.get(endpoint_key, 0) + 1

    created = 0
    updated = 0
    disabled = 0
    deleted = 0
    endpoint_matched = 0
    name_matched = 0
    kept_bound = 0
    deleted_unbound = 0
    reassigned_accounts = 0
    reassigned_groups = 0
    active_proxy_ids: list[int] = []
    for node_key, payload in desired.items():
        existing_id = existing.pop(node_key, 0)
        if not existing_id:
            endpoint_key = str(payload.get("endpoint_key") or "")
            endpoint_candidates = existing_by_endpoint.get(endpoint_key, []) if endpoint_key and desired_endpoint_counts.get(endpoint_key, 0) == 1 else []
            endpoint_candidates = [candidate for candidate in endpoint_candidates if candidate in existing]
            if len(endpoint_candidates) == 1:
                existing_id = existing.pop(endpoint_candidates[0], 0)
                endpoint_matched += 1
        if not existing_id:
            previous_key = existing_by_name.get(_node_key_name(node_key), "")
            if previous_key and previous_key in existing:
                existing_id = existing.pop(previous_key, 0)
                name_matched += 1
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
            active_proxy_ids.append(existing_id)
        else:
            cursor = await db.execute(
                """
                INSERT INTO proxy_servers(name, proxy_type, proxy_host, proxy_port, username, password, secret, enabled,
                                          source_type, source_subscription_id, source_node_key, updated_at)
                VALUES (?, 'socks5', ?, ?, '', '', '', 1, 'subscription', ?, ?, CURRENT_TIMESTAMP)
                """,
                (payload["name"], payload["proxy_host"], payload["proxy_port"], subscription_id, node_key),
            )
            active_proxy_ids.append(int(cursor.lastrowid or 0))
            await cursor.close()
            created += 1

    for node_key, proxy_id in existing.items():
        if subscription_enabled:
            account_count, group_count = await _proxy_binding_counts(db, proxy_id)
            if account_count or group_count:
                reassigned = await _reassign_proxy_bindings(db, proxy_id, active_proxy_ids)
                if reassigned.get("target_proxy_id"):
                    reassigned_accounts += int(reassigned.get("accounts") or 0)
                    reassigned_groups += int(reassigned.get("groups") or 0)
                    await db.execute("DELETE FROM proxy_servers WHERE id = ?", (proxy_id,))
                    deleted += 1
                    deleted_unbound += 1
                else:
                    kept_bound += 1
                    disabled += 1
                    await db.execute(
                        "UPDATE proxy_servers SET enabled = 0, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                        (proxy_id,),
                    )
            else:
                await db.execute("DELETE FROM proxy_servers WHERE id = ?", (proxy_id,))
                deleted += 1
                deleted_unbound += 1
        else:
            await db.execute(
                "UPDATE proxy_servers SET enabled = 0, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                (proxy_id,),
            )
            disabled += 1
    return {
        "created": created,
        "updated": updated,
        "deleted": deleted,
        "disabled": disabled,
        "supported": len(supported_nodes),
        "endpoint_matched": endpoint_matched,
        "name_matched": name_matched,
        "kept_bound": kept_bound,
        "deleted_unbound": deleted_unbound,
        "reassigned_accounts": reassigned_accounts,
        "reassigned_groups": reassigned_groups,
    }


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


def _merge_test_results_from_existing(nodes: list[dict], existing_nodes: list[dict]) -> list[dict]:
    """从旧节点保留测速结果（latency_ms、test_status），按 _node_key() 匹配"""
    existing_results: dict[str, dict] = {}
    for existing in existing_nodes:
        if not isinstance(existing, dict):
            continue
        key = _node_key(existing)
        latency = existing.get("latency_ms")
        status = existing.get("test_status")
        if latency is not None or status:
            existing_results[key] = {
                "latency_ms": latency,
                "test_status": status,
            }
    
    merged: list[dict] = []
    for node in nodes:
        next_node = dict(node)
        key = _node_key(node)
        if key in existing_results:
            result = existing_results[key]
            if result.get("latency_ms") is not None:
                next_node["latency_ms"] = result["latency_ms"]
            if result.get("test_status"):
                next_node["test_status"] = result["test_status"]
        merged.append(next_node)
    return merged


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
        if preserved_port and start_port <= preserved_port <= end_port and preserved_port not in local_used_ports:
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
    await stop_proxy_runtime()
    await asyncio.sleep(2.0)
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
            nodes = _with_node_identity_indexes(_filter_valid_nodes(nodes))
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
        
        # 过滤掉包含特定关键词的节点（剩余、距离、到期、套餐）
        filtered_nodes = _with_node_identity_indexes(_filter_valid_nodes(filtered_nodes))
        try:
            existing_nodes = json.loads(str(item.get("nodes") or "[]"))
        except json.JSONDecodeError:
            existing_nodes = []
        # 合并旧节点的测速结果
        filtered_nodes = _merge_test_results_from_existing(filtered_nodes, existing_nodes)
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
        if int(item.get("enabled") or 0):
            await stop_proxy_runtime()
            await asyncio.sleep(2.0)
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

    await stop_proxy_runtime()
    await asyncio.sleep(2.0)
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
            
            # 过滤掉包含特定关键词的节点（剩余、距离、到期、套餐）
            filtered_nodes = _with_node_identity_indexes(_filter_valid_nodes(filtered_nodes))
            try:
                existing_nodes = json.loads(str(item.get("nodes") or "[]"))
            except json.JSONDecodeError:
                existing_nodes = []
            # 合并旧节点的测速结果
            filtered_nodes = _merge_test_results_from_existing(filtered_nodes, existing_nodes)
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

    tested_nodes = await _speed_test_nodes(preview_nodes)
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


async def speed_test_proxy_subscription_node(subscription_id: int, node_key: str | dict) -> dict:
    has_payload = isinstance(node_key, dict)
    payload = node_key if has_payload else {}
    node_key_value = str(payload.get("node_key") if has_payload else node_key or "").strip()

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

        # 优先使用完整 node_key 精确匹配；兼容前端发送的简化 key：
        # - name|type|server|port
        # - name|type|server|port|index
        parts = node_key_value.split("|") if node_key_value else []
        legacy_target: tuple[str, str, str, str] | None = None
        payload_target: tuple[str, str, str, str] | None = None
        legacy_index: int | None = None
        payload_index: int | None = None
        if len(parts) >= 4:
            legacy_target = (
                parts[0].strip(),
                parts[1].strip(),
                parts[2].strip(),
                parts[3].strip(),
            )
        if len(parts) == 5:
            try:
                legacy_index = max(0, int(parts[4].strip() or "0"))
            except ValueError:
                legacy_index = None
        if has_payload:
            payload_target = (
                str(payload.get("name") or "").strip(),
                str(payload.get("type") or "").strip(),
                str(payload.get("server") or "").strip(),
                str(payload.get("port") or 0).strip(),
            )
        if has_payload and payload.get("node_index") is not None:
            try:
                payload_index = max(0, int(payload.get("node_index") or 0))
            except (TypeError, ValueError):
                payload_index = None

        matched_index: int | None = None
        matched_node: dict | None = None
        for index, item in enumerate(nodes):
            if not isinstance(item, dict):
                continue

            if node_key_value and _node_key(item) == node_key_value:
                matched_index = index
                matched_node = dict(item)
                break

        target_candidates: list[tuple[tuple[str, str, str, str], int | None]] = []
        if legacy_target is not None and len(parts) in (4, 5):
            target_candidates.append((legacy_target, legacy_index))
        if payload_target is not None and all(
            (payload_target, payload_index) != candidate for candidate in target_candidates
        ):
            target_candidates.append((payload_target, payload_index))

        for target, target_index in target_candidates:
            if matched_node is not None:
                break
            for index, item in enumerate(nodes):
                if not isinstance(item, dict):
                    continue
                node_identity = (
                    str(item.get("name") or "").strip(),
                    str(item.get("type") or "").strip(),
                    str(item.get("server") or "").strip(),
                    str(item.get("port") or 0),
                )
                if node_identity != target:
                    continue
                item_index = max(0, int(item.get("_node_index") or 0))
                if target_index is not None and item_index != target_index:
                    continue
                matched_index = index
                matched_node = dict(item)
                break

        if matched_node is None or matched_index is None:
            return {"ok": False, "message": "节点未找到，可能已被删除或修改", "node": None}

        status, latency, _ = await _speed_test_subscription_node_connectivity(matched_node)
        matched_node["test_status"] = status
        matched_node["latency_ms"] = latency

        updated_nodes: list[dict] = []
        for index, item in enumerate(nodes):
            if index == matched_index:
                updated_nodes.append(matched_node)
            else:
                updated_nodes.append(dict(item) if isinstance(item, dict) else item)

        preview_nodes = updated_nodes[: min(8, len(updated_nodes))]
        await db.execute(
            "UPDATE proxy_subscriptions SET nodes = ?, preview_nodes = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (json.dumps(updated_nodes, ensure_ascii=True), json.dumps(preview_nodes, ensure_ascii=True), subscription_id),
        )
        await db.commit()

    matched_node["node_key"] = _node_key(matched_node)
    return {"ok": True, "message": f"节点 {matched_node.get('name') or node_key_value} 测速完成", "node": matched_node}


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


async def warmup_task_subscription_proxies(task_id: int) -> dict:
    """任务启动前预热账号已绑定但未测速的机场订阅节点。"""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT id, name, category, account_ids FROM tasks WHERE id = ?", (task_id,))
        task_row = await cursor.fetchone()
        await cursor.close()
        if not task_row:
            return {"ok": False, "message": "任务不存在", "tested": 0, "skipped": 0}

        category = str(task_row["category"] or "")
        if category not in {"group_message", "asset_group_message", "bulk_invite", "account_nurture"}:
            return {"ok": True, "message": "该任务类型不需要代理预热", "tested": 0, "skipped": 0}

        try:
            account_ids = [int(item) for item in json.loads(task_row["account_ids"] or "[]") if int(item) > 0]
        except (TypeError, ValueError, json.JSONDecodeError):
            account_ids = []
        if not account_ids:
            await _append_event_log(
                db,
                level="info",
                event_type="task_proxy_warmup_skipped",
                message=f"任务 {task_id} 代理预热跳过：任务没有账号",
                details={"task_id": task_id, "category": category},
            )
            await db.commit()
            return {"ok": True, "message": "任务没有账号，跳过代理预热", "tested": 0, "skipped": 0}

        placeholders = ",".join("?" for _ in account_ids)
        cursor = await db.execute(
            f"""
            SELECT DISTINCT p.source_subscription_id, p.source_node_key
            FROM accounts a
            LEFT JOIN account_groups g ON g.id = a.group_id
            JOIN proxy_servers p ON p.id = COALESCE(a.proxy_id, g.default_proxy_id)
            WHERE a.id IN ({placeholders})
              AND p.enabled = 1
              AND p.source_type = 'subscription'
              AND p.source_subscription_id IS NOT NULL
              AND TRIM(COALESCE(p.source_node_key, '')) != ''
            """,
            account_ids,
        )
        proxy_rows = [dict(row) for row in await cursor.fetchall()]
        await cursor.close()
        if not proxy_rows:
            await _append_event_log(
                db,
                level="info",
                event_type="task_proxy_warmup_skipped",
                message=f"任务 {task_id} 代理预热跳过：任务账号未绑定机场订阅代理",
                details={"task_id": task_id, "category": category, "account_ids": account_ids},
            )
            await db.commit()
            return {"ok": True, "message": "任务账号未绑定机场订阅代理，跳过代理预热", "tested": 0, "skipped": 0}

        await _append_event_log(
            db,
            level="info",
            event_type="task_proxy_warmup_started",
            message=f"任务 {task_id} 开始代理预热：发现 {len(proxy_rows)} 个绑定订阅节点",
            details={"task_id": task_id, "category": category, "account_ids": account_ids, "proxy_rows": proxy_rows},
        )
        await db.commit()

        runtime_status = await ensure_proxy_runtime_started()
        if not runtime_status.get("running"):
            await _append_event_log(
                db,
                level="warning",
                event_type="task_proxy_warmup_skipped",
                message=f"任务 {task_id} 代理预热跳过：机场代理核心未运行",
                details={"task_id": task_id, "runtime_status": runtime_status},
            )
            await db.commit()
            return {"ok": False, "message": runtime_status.get("message") or "机场代理核心未运行", "tested": 0, "skipped": len(proxy_rows)}

        by_subscription: dict[int, set[str]] = {}
        for row in proxy_rows:
            by_subscription.setdefault(int(row["source_subscription_id"] or 0), set()).add(str(row["source_node_key"] or ""))

        tested = 0
        skipped = 0
        results: list[dict] = []
        for subscription_id, node_keys in by_subscription.items():
            cursor = await db.execute("SELECT name, nodes FROM proxy_subscriptions WHERE id = ?", (subscription_id,))
            sub_row = await cursor.fetchone()
            await cursor.close()
            if not sub_row:
                skipped += len(node_keys)
                continue
            try:
                nodes = json.loads(str(sub_row["nodes"] or "[]"))
            except json.JSONDecodeError:
                nodes = []
            # 过滤掉包含特定关键词的节点
            nodes = _filter_valid_nodes(nodes)
            updated_nodes: list[dict] = []
            changed = False
            matched_keys: set[str] = set()
            for node in nodes:
                next_node = dict(node) if isinstance(node, dict) else node
                if not isinstance(next_node, dict):
                    updated_nodes.append(next_node)
                    continue
                node_key = _node_key(next_node)
                if node_key in node_keys:
                    matched_keys.add(node_key)
                    should_test_node = True
                else:
                    # 如果账号绑定的 proxy_servers 节点 key 和订阅节点 key 已经对不上，
                    # 兜底预热该订阅里所有未测速且已分配端口的节点，避免看起来完全没动作。
                    should_test_node = False
                if not should_test_node:
                    updated_nodes.append(next_node)
                    continue
                status = str(next_node.get("test_status") or "").strip().lower()
                has_latency = isinstance(next_node.get("latency_ms"), int)
                if status in {"ok", "timeout", "error"} or has_latency:
                    skipped += 1
                    updated_nodes.append(next_node)
                    continue
                status, latency_ms, test_message = await _speed_test_subscription_node_connectivity(next_node)
                next_node["test_status"] = status
                next_node["latency_ms"] = latency_ms
                tested += 1
                changed = True
                await _update_subscription_warmup_node(subscription_id, node_key, status=status, latency_ms=latency_ms)
                results.append({"subscription_id": subscription_id, "node_key": node_key, "ok": status == "ok", "latency_ms": latency_ms, "test_type": "udp" if _subscription_node_type(next_node) == "hysteria2" else "tcp", "message": test_message})
                updated_nodes.append(next_node)
            if not matched_keys:
                fallback_nodes: list[dict] = []
                for node in updated_nodes:
                    if not isinstance(node, dict):
                        fallback_nodes.append(node)
                        continue
                    status = str(node.get("test_status") or "").strip().lower()
                    has_latency = isinstance(node.get("latency_ms"), int)
                    if status in {"ok", "timeout", "error"} or has_latency:
                        fallback_nodes.append(node)
                        continue
                    status, latency_ms, test_message = await _speed_test_subscription_node_connectivity(node)
                    node["test_status"] = status
                    node["latency_ms"] = latency_ms
                    tested += 1
                    changed = True
                    current_node_key = _node_key(node)
                    await _update_subscription_warmup_node(subscription_id, current_node_key, status=status, latency_ms=latency_ms)
                    results.append({"subscription_id": subscription_id, "node_key": current_node_key, "ok": status == "ok", "latency_ms": latency_ms, "fallback": True, "test_type": "udp" if _subscription_node_type(node) == "hysteria2" else "tcp", "message": test_message})
                    fallback_nodes.append(node)
                updated_nodes = fallback_nodes
            if changed:
                await db.execute(
                    "UPDATE proxy_subscriptions SET nodes = ?, preview_nodes = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (json.dumps(updated_nodes, ensure_ascii=True), json.dumps(updated_nodes[: min(8, len(updated_nodes))], ensure_ascii=True), subscription_id),
                )

        await _append_event_log(
            db,
            level="info",
            event_type="task_proxy_warmup_finished",
            message=f"任务 {task_id} 代理预热完成：测速 {tested} 个，跳过 {skipped} 个",
            details={"task_id": task_id, "category": category, "tested": tested, "skipped": skipped, "results": results},
        )
        await db.commit()
    return {"ok": True, "tested": tested, "skipped": skipped, "results": results}


async def check_task_account_proxy_preflight(task_id: int) -> dict:
    """Check whether task execution accounts have an effective proxy binding."""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT id, category, account_ids FROM tasks WHERE id = ?", (task_id,))
        task_row = await cursor.fetchone()
        await cursor.close()
        if not task_row:
            return {"ok": False, "message": "任务不存在"}

        try:
            raw_account_ids = json.loads(str(task_row["account_ids"] or "[]"))
        except (TypeError, ValueError, json.JSONDecodeError):
            raw_account_ids = []
        account_ids = sorted({int(item) for item in raw_account_ids if int(item) > 0})
        if not account_ids:
            return {
                "ok": True,
                "total_accounts": 0,
                "valid_proxy_accounts": 0,
                "invalid_proxy_accounts": 0,
                "has_invalid_proxy_accounts": False,
                "reason_counts": {},
                "message": "任务没有执行账号",
            }

        placeholders = ",".join("?" for _ in account_ids)
        cursor = await db.execute(
            f"""
            SELECT a.id, a.proxy_id, g.default_proxy_id,
                   p.id AS proxy_row_id, p.enabled AS proxy_enabled,
                   gp.id AS group_proxy_row_id, gp.enabled AS group_proxy_enabled
            FROM accounts a
            LEFT JOIN account_groups g ON g.id = a.group_id
            LEFT JOIN proxy_servers p ON p.id = a.proxy_id
            LEFT JOIN proxy_servers gp ON gp.id = g.default_proxy_id
            WHERE a.id IN ({placeholders})
            """,
            account_ids,
        )
        rows = [dict(row) for row in await cursor.fetchall()]
        await cursor.close()

    found_ids = {int(row.get("id") or 0) for row in rows}
    reason_counts: dict[str, int] = {}
    valid_count = 0

    def add_reason(reason: str) -> None:
        reason_counts[reason] = reason_counts.get(reason, 0) + 1

    for account_id in account_ids:
        if account_id not in found_ids:
            add_reason("账号记录不存在")

    for row in rows:
        account_proxy_id = int(row.get("proxy_id") or 0)
        group_proxy_id = int(row.get("default_proxy_id") or 0)
        if account_proxy_id > 0:
            if not row.get("proxy_row_id"):
                add_reason("账号绑定的代理记录已丢失")
            elif not bool(row.get("proxy_enabled")):
                add_reason("账号绑定的代理已停用")
            else:
                valid_count += 1
            continue
        if group_proxy_id > 0:
            if not row.get("group_proxy_row_id"):
                add_reason("分组默认代理记录已丢失")
            elif not bool(row.get("group_proxy_enabled")):
                add_reason("分组默认代理已停用")
            else:
                valid_count += 1
            continue
        add_reason("未配置账号代理或分组默认代理")

    invalid_count = sum(reason_counts.values())
    return {
        "ok": True,
        "total_accounts": len(account_ids),
        "valid_proxy_accounts": valid_count,
        "invalid_proxy_accounts": invalid_count,
        "has_invalid_proxy_accounts": invalid_count > 0,
        "reason_counts": reason_counts,
        "message": f"执行账号代理检查完成：有效 {valid_count} 个，异常 {invalid_count} 个",
    }


async def _update_subscription_warmup_node(subscription_id: int, node_key: str, *, status: str, latency_ms: int | None) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT nodes FROM proxy_subscriptions WHERE id = ?", (subscription_id,))
        row = await cursor.fetchone()
        await cursor.close()
        if not row:
            return
        try:
            nodes = json.loads(str(row["nodes"] or "[]"))
        except json.JSONDecodeError:
            return
        changed = False
        updated_nodes: list[dict] = []
        for item in nodes:
            node = dict(item) if isinstance(item, dict) else item
            if isinstance(node, dict) and _node_key(node) == node_key:
                node["test_status"] = status
                node["latency_ms"] = latency_ms
                changed = True
            updated_nodes.append(node)
        if not changed:
            return
        await db.execute(
            "UPDATE proxy_subscriptions SET nodes = ?, preview_nodes = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (json.dumps(updated_nodes, ensure_ascii=True), json.dumps(updated_nodes[: min(8, len(updated_nodes))], ensure_ascii=True), subscription_id),
        )
        await db.commit()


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
            SELECT id, level, event_type, message, details, datetime(created_at, 'localtime') AS created_at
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


TG_AI_CLASSIFICATION_COLORS = {
    "正常群组": "#10B981",
    "色情": "#EF4444",
    "博彩": "#F59E0B",
    "诈骗": "#EC4899",
    "灰产工具": "#8B5CF6",
    "资源交易": "#06B6D4",
    "跨境电商": "#3B82F6",
    "虚拟货币": "#14B8A6",
    "可疑": "#6B7280",
}


def _tg_ai_category_color(name: str) -> str:
    return TG_AI_CLASSIFICATION_COLORS.get(name, "#6B7280")


async def fetch_tg_resources_by_ids(resource_ids: list[int]) -> list[dict]:
    normalized = sorted({int(resource_id) for resource_id in resource_ids if int(resource_id) > 0})
    if not normalized:
        return []
    placeholders = ",".join("?" for _ in normalized)
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            f"""
            SELECT r.*, c.name AS category_name, c.color AS category_color
            FROM tg_resources r
            LEFT JOIN tg_resource_categories c ON c.id = r.category_id
            WHERE r.id IN ({placeholders})
            ORDER BY r.updated_at DESC, r.id DESC
            """,
            normalized,
        )
        rows = await cursor.fetchall()
        await cursor.close()
        
        # 为每个资源加载标签信息
        resources = [_decode_tg_resource_row(dict(row)) for row in rows]
        for resource in resources:
            tag_cursor = await db.execute(
                """
                SELECT c.id, c.name, c.color, c.is_system
                FROM tg_resource_tag_links tl
                JOIN tg_resource_categories c ON c.id = tl.tag_id
                WHERE tl.resource_id = ?
                ORDER BY c.is_system DESC, c.sort_order ASC, c.id ASC
                """,
                (resource["id"],),
            )
            tag_rows = await tag_cursor.fetchall()
            await tag_cursor.close()
            resource["tag_ids"] = [row[0] for row in tag_rows]
            resource["resource_tags"] = [{"id": row[0], "name": row[1], "color": row[2], "is_system": bool(row[3])} for row in tag_rows]
    
    return resources


async def save_tg_resource_ai_classification_suggestions(results: list[dict]) -> dict:
    cleaned: list[tuple[str, str, int]] = []
    for item in results:
        try:
            resource_id = int(item.get("id") or 0)
        except (TypeError, ValueError):
            resource_id = 0
        category_name = str(item.get("category") or "").strip()
        reason = str(item.get("reason") or "").strip()[:200]
        if resource_id > 0 and category_name:
            cleaned.append((category_name[:50], reason, resource_id))
    if not cleaned:
        return {"ok": False, "updated": 0, "message": "没有可保存的AI分类结果"}
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.executemany(
            """
            UPDATE tg_resources
            SET ai_suggested_category_name = ?, ai_classification_reason = ?, ai_classified_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            cleaned,
        )
        updated = cursor.rowcount
        await cursor.close()
        await db.commit()
    return {"ok": True, "updated": updated}


async def clear_tg_resource_ai_classification_suggestions(resource_ids: list[int]) -> dict:
    normalized = sorted({int(resource_id) for resource_id in resource_ids if int(resource_id) > 0})
    if not normalized:
        return {"ok": False, "updated": 0, "message": "未选择资源"}
    placeholders = ",".join("?" for _ in normalized)
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            f"""
            UPDATE tg_resources
            SET ai_suggested_category_name = '', ai_classification_reason = ''
            WHERE id IN ({placeholders})
            """,
            normalized,
        )
        updated = cursor.rowcount
        await cursor.close()
        await db.commit()
    return {"ok": updated > 0, "updated": updated}


async def apply_tg_resource_ai_classification_suggestions(resource_ids: list[int], category_mapping: dict[int, str] | None = None) -> dict:
    normalized = sorted({int(resource_id) for resource_id in resource_ids if int(resource_id) > 0})
    if not normalized:
        return {"ok": False, "applied": 0, "created_categories": [], "message": "未选择资源"}
    placeholders = ",".join("?" for _ in normalized)
    created_categories: list[str] = []
    applied = 0
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            f"SELECT id, ai_suggested_category_name FROM tg_resources WHERE id IN ({placeholders})",
            normalized,
        )
        rows = await cursor.fetchall()
        await cursor.close()
        category_cache: dict[str, int] = {}
        for row in rows:
            resource_id = int(row["id"])
            # 如果提供了自定义映射，使用映射的分类；否则使用AI建议的分类
            if category_mapping and resource_id in category_mapping:
                category_name = str(category_mapping[resource_id]).strip()
            else:
                category_name = str(row["ai_suggested_category_name"] or "").strip()
            
            if not category_name:
                continue
            category_id = category_cache.get(category_name)
            if not category_id:
                category_cursor = await db.execute("SELECT id FROM tg_resource_categories WHERE name = ?", (category_name,))
                category_row = await category_cursor.fetchone()
                await category_cursor.close()
                if category_row:
                    category_id = int(category_row[0])
                else:
                    insert_cursor = await db.execute(
                        "INSERT INTO tg_resource_categories(name, color, sort_order, note, is_system) VALUES (?, ?, ?, ?, 0)",
                        (category_name, _tg_ai_category_color(category_name), 0, "AI分类自动创建"),
                    )
                    category_id = int(insert_cursor.lastrowid)
                    await insert_cursor.close()
                    created_categories.append(category_name)
                category_cache[category_name] = category_id
            update_cursor = await db.execute(
                """
                UPDATE tg_resources
                SET category_id = ?, ai_suggested_category_name = '', ai_classification_reason = ''
                WHERE id = ?
                """,
                (category_id, resource_id),
            )
            applied += update_cursor.rowcount
            await update_cursor.close()
        await db.commit()
    return {"ok": True, "applied": applied, "created_categories": created_categories}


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
                   first_reply_templates, forward_as_original, ai_prompt_enabled, enable_group_profile, ai_followup_enabled, ai_knowledge_base_source, ai_knowledge_base_id, ai_knowledge_base, ai_followup_auto_handoff_keywords, ai_followup_safety_mode, ai_intent_enabled, ai_intent_prompt, ai_intent_match_action, forward_append_context, task_groups, group_links, account_ids, account_group_ids,
                   nurture_strategy, nurture_online_batch_size, nurture_rotation_interval_minutes, nurture_online_duration_minutes, nurture_actions_config,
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
        group_message_group_summaries = await _fetch_group_message_group_summaries(db, task_ids)
        active_user_collect_configs = await _fetch_active_user_collect_configs(db, task_ids)
        bulk_invite_configs = await _fetch_bulk_invite_configs(db, task_ids)
        bulk_invite_stats = await _fetch_bulk_invite_stats(db, task_ids)
        bulk_join_configs = await _fetch_bulk_join_configs(db, task_ids)
        bulk_join_stats = await _fetch_bulk_join_stats(db, task_ids)
        asset_group_message_configs = await _fetch_asset_group_message_configs(db, task_ids)
        asset_group_message_stats = await _fetch_asset_group_message_stats(db, task_ids)
        group_engagement_configs = await _fetch_group_engagement_configs(db, task_ids)
        group_engagement_stats = await _fetch_group_engagement_stats(db, task_ids)
        nurture_stats = await _fetch_nurture_stats(db, task_ids)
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
        item["enable_group_profile"] = bool(item.get("enable_group_profile", 0))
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
        category = str(item.get("category") or "")
        if category == "monitor":
            item["account_total"] = len(account_ids)
            item["account_exception_count"] = min(item["account_total"], item["account_exception_count"])
            item["account_normal_count"] = max(0, item["account_total"] - item["account_exception_count"])
        elif category == "nurture":
            item["account_total"] = item["account_normal_count"] + item["account_exception_count"]
        else:
            item["account_total"] = len(account_ids)
        if str(item.get("category") or "") == "group_message":
            config = group_message_configs.get(int(item["id"])) or _decode_group_message_config_row(None)
            send_stats = group_message_stats.get(int(item["id"])) or {}
            group_summaries = group_message_group_summaries.get(int(item["id"])) or {}
            for group in item.get("task_groups") or []:
                if not isinstance(group, dict):
                    continue
                group_link = str(group.get("group_link") or "")
                summary = group_summaries.get(group_link) or {}
                if summary.get("group_status"):
                    group["group_status"] = summary["group_status"]
                group["sentCount"] = str(summary.get("sentCount") or "0")
                group["failCount"] = str(summary.get("failCount") or "0")
                group["lastSentAt"] = str(summary.get("lastSentAt") or "")
            item["group_message_config"] = config
            item["send_total"] = int(send_stats.get("send_total") or 0)
            item["send_success_count"] = int(send_stats.get("send_success_count") or 0)
            item["send_failed_count"] = int(send_stats.get("send_failed_count") or 0)
            item["send_skipped_count"] = int(send_stats.get("send_skipped_count") or 0)
            item["send_pending_count"] = int(send_stats.get("send_pending_count") or 0)
        if str(item.get("category") or "") == "active_user_collect":
            item["active_user_collect_config"] = active_user_collect_configs.get(int(item["id"])) or _default_active_user_collect_config()
        if str(item.get("category") or "") == "bulk_invite":
            config = bulk_invite_configs.get(int(item["id"])) or {}
            stats = bulk_invite_stats.get(int(item["id"])) or {}
            item.update(config)
            item["contact_count"] = int(stats.get("total") or 0)
            item["success_count"] = int(stats.get("success") or 0)
            item["failed_count"] = int(stats.get("failed") or 0)
            item["pending_count"] = int(stats.get("pending") or 0)
            item["skipped_count"] = int(stats.get("skipped") or 0)
            item["preparing_accounts"] = int(stats.get("preparing_accounts") or 0)
            item["working_accounts"] = int(stats.get("working_accounts") or 0)
            item["cooling_accounts"] = int(stats.get("cooling_accounts") or 0)
            item["account_exception_count"] = int(stats.get("exception_accounts") or 0)
        if str(item.get("category") or "") == "bulk_join_groups":
            config = bulk_join_configs.get(int(item["id"])) or {}
            stats = bulk_join_stats.get(int(item["id"])) or {}
            item.update(config)
            item["target_group_count"] = int(stats.get("total") or 0)
            item["success_count"] = int(stats.get("success") or 0)
            item["partial_count"] = int(stats.get("partial") or 0)
            item["failed_count"] = int(stats.get("failed") or 0)
            item["pending_count"] = int(stats.get("pending") or 0)
            item["joined_account_count"] = int(stats.get("joined_accounts") or 0)
            item["target_account_count"] = int(stats.get("target_accounts") or 0)
            item["working_accounts"] = int(stats.get("working_accounts") or 0)
            item["cooling_accounts"] = int(stats.get("cooling_accounts") or 0)
            item["account_exception_count"] = int(stats.get("exception_accounts") or 0)
        if str(item.get("category") or "") == "asset_group_message":
            config = asset_group_message_configs.get(int(item["id"])) or _decode_asset_group_message_config_row(None)
            stats = asset_group_message_stats.get(int(item["id"])) or {}
            item["asset_group_message_config"] = {key: value for key, value in config.items() if key != "target_scope"}
            item["period_success_count"] = int(stats.get("period_success_count") or 0)
            for field in ("completed_group_count", "blocked_group_count", "cooling_group_count"):
                item[field] = int(stats.get(field) or 0)
            item["target_group_count"] = int(stats.get("target_group_count") or 0)
            item["send_success_count"] = int(stats.get("send_success_count") or 0)
            item["send_failed_count"] = int(stats.get("send_failed_count") or 0)
            item["send_skipped_count"] = int(stats.get("send_skipped_count") or 0)
            item["send_pending_count"] = int(stats.get("pending_count") or 0)
        if str(item.get("category") or "") == "group_engagement":
            config = group_engagement_configs.get(int(item["id"])) or _decode_group_engagement_config(None)
            engagement_stats = group_engagement_stats.get(int(item["id"])) or {}
            item["group_engagement_config"] = config
            item["target_group_count"] = int(engagement_stats.get("target_count") or 0)
            item["monitoring_group_count"] = int(engagement_stats.get("monitoring_count") or 0)
            item["engagement_pending_review_count"] = int(engagement_stats.get("pending_review") or 0)
            item["engagement_sent_count"] = int(engagement_stats.get("sent_total") or 0)
            item["engagement_failed_count"] = int(engagement_stats.get("failed") or 0)
        if str(item.get("category") or "") == "account_nurture":
            stats = nurture_stats.get(int(item["id"])) or {}
            item["nurture_total_accounts"] = int(stats.get("total_accounts") or 0)
            item["nurture_online_accounts"] = int(stats.get("online_accounts") or 0)
            item["nurture_completed_accounts"] = int(stats.get("completed_accounts") or 0)
            current_round_index = stats.get("current_round_index")
            item["nurture_current_round"] = int(current_round_index) + 1 if current_round_index is not None else 0
            item["nurture_total_rounds"] = int(stats.get("total_rounds") or 0)
            item["nurture_total_actions"] = int(stats.get("total_actions") or 0)
            item["nurture_messages_sent"] = int(stats.get("messages_sent") or 0)
            item["nurture_reactions_made"] = int(stats.get("reactions_made") or 0)
            item["nurture_groups_joined"] = int(stats.get("groups_joined") or 0)
        item["runtime_seconds"] = _runtime_seconds(item.get("started_at")) if item.get("status") == "running" else 0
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
        "collection_mode": "activity",
        "lookback_hours": 24,
        "min_messages": 3,
        "sampled_messages_per_user": 3,
        "last_seen_within_hours": 24,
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
    for key in ("lookback_hours", "min_messages", "sampled_messages_per_user", "last_seen_within_hours", "max_users_per_group_per_run", "max_users_total", "recurring_minutes", "end_target_count"):
        item[key] = int(item.get(key) or 0)
    return item


def _decode_bulk_invite_config_row(row: dict | None) -> dict:
    if not row:
        return {}
    item = dict(row)
    item["target_kind"] = _normalize_bulk_invite_target_kind(item.get("target_kind"))
    for key in ("exclude_in_group", "exclude_privacy_restricted", "require_username", "enable_prepare_accounts", "enable_account_rotation"):
        item[key] = bool(item.get(key))
    for key in ("member_count", "creator_account_id", "account_group_id", "invites_per_account", "invite_interval_seconds", "max_concurrent_accounts", "join_interval_seconds", "admin_setup_interval_seconds", "bootstrap_admin_count", "account_cooldown_hours", "rotation_check_interval_seconds"):
        item[key] = int(item.get(key) or 0)
    try:
        item["deputy_admin_ids"] = [int(value) for value in json.loads(str(item.get("deputy_admin_ids") or "[]")) if value]
    except (TypeError, ValueError, json.JSONDecodeError):
        item["deputy_admin_ids"] = []
    return item


def _decode_bulk_join_config_row(row: dict | None) -> dict:
    if not row:
        return {}
    item = dict(row)
    for key in ("target_accounts_per_group", "join_interval_seconds", "max_concurrent_accounts", "account_cooldown_hours", "rotation_check_interval_seconds"):
        item[key] = int(item.get(key) or 0)
    item["enable_account_rotation"] = bool(item.get("enable_account_rotation", 1))
    for key in ("account_group_ids", "manual_account_ids"):
        try:
            item[key] = [int(value) for value in json.loads(str(item.get(key) or "[]")) if int(value) > 0]
        except (TypeError, ValueError, json.JSONDecodeError):
            item[key] = []
    return item


async def _fetch_bulk_join_configs(db: aiosqlite.Connection, task_ids: list[int]) -> dict[int, dict]:
    if not task_ids:
        return {}
    placeholders = ",".join("?" for _ in task_ids)
    db.row_factory = aiosqlite.Row
    cursor = await db.execute(f"SELECT * FROM bulk_join_group_task_configs WHERE task_id IN ({placeholders})", task_ids)
    rows = await cursor.fetchall()
    await cursor.close()
    return {int(row["task_id"]): _decode_bulk_join_config_row(dict(row)) for row in rows}


async def _fetch_bulk_join_stats(db: aiosqlite.Connection, task_ids: list[int]) -> dict[int, dict]:
    if not task_ids:
        return {}
    placeholders = ",".join("?" for _ in task_ids)
    db.row_factory = aiosqlite.Row
    target_cursor = await db.execute(
        memberships.BULK_COVERAGE + """
        SELECT task_id,
               COUNT(*) AS total,
               SUM(CASE WHEN effective_status = 'success' THEN 1 ELSE 0 END) AS success,
               SUM(CASE WHEN effective_status = 'partial' THEN 1 ELSE 0 END) AS partial,
               SUM(CASE WHEN effective_status = 'failed' THEN 1 ELSE 0 END) AS failed,
               SUM(CASE WHEN effective_status IN ('pending', 'running') THEN 1 ELSE 0 END) AS pending,
               SUM(effective_count) AS joined_accounts,
               SUM(target_count) AS target_accounts
        FROM coverage
        GROUP BY task_id
        """,
        (json.dumps(task_ids),),
    )
    target_rows = await target_cursor.fetchall()
    await target_cursor.close()
    account_cursor = await db.execute(
        f"""
        SELECT task_id,
               SUM(CASE WHEN status IN ('pending', 'running') THEN 1 ELSE 0 END) AS working_accounts,
               SUM(CASE WHEN status = 'cooldown' THEN 1 ELSE 0 END) AS cooling_accounts,
               SUM(CASE WHEN status IN ('error', 'failed') THEN 1 ELSE 0 END) AS exception_accounts
        FROM bulk_join_group_account_states
        WHERE task_id IN ({placeholders})
        GROUP BY task_id
        """,
        task_ids,
    )
    account_rows = await account_cursor.fetchall()
    await account_cursor.close()
    stats = {int(row["task_id"]): dict(row) for row in target_rows}
    for row in account_rows:
        stats.setdefault(int(row["task_id"]), {}).update(dict(row))
    return stats


async def _fetch_bulk_invite_configs(db: aiosqlite.Connection, task_ids: list[int]) -> dict[int, dict]:
    if not task_ids:
        return {}
    placeholders = ",".join("?" for _ in task_ids)
    cursor = await db.execute(f"SELECT * FROM bulk_invite_task_configs WHERE task_id IN ({placeholders})", task_ids)
    rows = await cursor.fetchall()
    await cursor.close()
    return {int(row["task_id"]): _decode_bulk_invite_config_row(dict(row)) for row in rows}


async def _fetch_bulk_invite_stats(db: aiosqlite.Connection, task_ids: list[int]) -> dict[int, dict]:
    if not task_ids:
        return {}
    placeholders = ",".join("?" for _ in task_ids)
    cursor = await db.execute(
        f"""
        SELECT c.task_id,
               COUNT(*) AS total,
               SUM(CASE WHEN c.status = 'success' THEN 1 ELSE 0 END) AS success,
               SUM(CASE WHEN c.status = 'failed' THEN 1 ELSE 0 END) AS failed,
               SUM(CASE WHEN c.status = 'pending' THEN 1 ELSE 0 END) AS pending,
               SUM(CASE WHEN c.status = 'skipped' THEN 1 ELSE 0 END) AS skipped,
               COALESCE(a.preparing_accounts, 0) AS preparing_accounts,
               COALESCE(a.working_accounts, 0) AS working_accounts,
               COALESCE(a.cooling_accounts, 0) AS cooling_accounts,
               COALESCE(a.exception_accounts, 0) AS exception_accounts
        FROM bulk_invite_contacts c
        LEFT JOIN (
            SELECT task_id,
                   SUM(CASE WHEN status = 'preparing' THEN 1 ELSE 0 END) AS preparing_accounts,
                   SUM(CASE WHEN status = 'running' THEN 1 ELSE 0 END) AS working_accounts,
                   SUM(CASE WHEN status IN ('completed', 'floodwait') AND next_available_at > datetime('now') THEN 1 ELSE 0 END) AS cooling_accounts,
                   SUM(CASE WHEN status IN ('error', 'floodwait') THEN 1 ELSE 0 END) AS exception_accounts
            FROM bulk_invite_assignments
            WHERE task_id IN ({placeholders})
            GROUP BY task_id
        ) a ON a.task_id = c.task_id
        WHERE c.task_id IN ({placeholders})
        GROUP BY c.task_id
        """,
        [*task_ids, *task_ids],
    )
    rows = await cursor.fetchall()
    await cursor.close()
    return {int(row["task_id"]): dict(row) for row in rows}


async def _fetch_nurture_stats(db: aiosqlite.Connection, task_ids: list[int]) -> dict[int, dict]:
    if not task_ids:
        return {}
    placeholders = ",".join("?" for _ in task_ids)
    cursor = await db.execute(
        f"""
        SELECT r.task_id,
               COUNT(DISTINCT r.account_id) AS total_accounts,
               SUM(CASE WHEN r.status = 'online' THEN 1 ELSE 0 END) AS online_accounts,
               SUM(CASE WHEN r.status IN ('done', 'error') OR r.actions_performed > 0 THEN 1 ELSE 0 END) AS completed_accounts,
               COALESCE(MAX(r.batch_index) + 1, 0) AS total_rounds,
               MIN(CASE WHEN r.status = 'online' OR (r.next_rotation_at IS NOT NULL AND r.status = 'done') THEN r.batch_index END) AS current_round_index,
               COALESCE(a.total_actions, 0) AS total_actions,
               COALESCE(a.messages_sent, 0) AS messages_sent,
               COALESCE(a.reactions_made, 0) AS reactions_made,
               COALESCE(a.groups_joined, 0) AS groups_joined
        FROM account_nurture_runtime r
        LEFT JOIN (
            SELECT task_id,
                   COUNT(*) AS total_actions,
                   SUM(CASE WHEN action_type = 'send_message_to_group' THEN 1 ELSE 0 END) AS messages_sent,
                   SUM(CASE WHEN action_type = 'react' THEN 1 ELSE 0 END) AS reactions_made,
                   SUM(CASE WHEN action_type = 'join_group' THEN 1 ELSE 0 END) AS groups_joined
            FROM account_nurture_actions
            WHERE task_id IN ({placeholders})
            GROUP BY task_id
        ) a ON a.task_id = r.task_id
        WHERE r.task_id IN ({placeholders})
        GROUP BY r.task_id
        """,
        [*task_ids, *task_ids],
    )
    rows = await cursor.fetchall()
    await cursor.close()
    return {int(row["task_id"]): dict(row) for row in rows}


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
    mode = _enum_text(raw.get("delivery_mode"), {"direct", "forward", "inline"}, "direct")
    greeting_enabled = mode == "direct" and bool(_bool_int(raw.get("greeting_enabled")))
    greeting_text = raw.get("greeting_text")
    if not isinstance(greeting_text, str) or re.search(r"[\ud800-\udfff]", greeting_text):
        greeting_text = ""
    # Keep invalid delays distinguishable from the default until validation. Never
    # silently shorten a requested wait or coerce a fractional value to an integer.
    delay = str(raw.get("greeting_delay_seconds", 5)).strip()
    seconds = int(delay) if re.fullmatch(r"[0-9]{1,4}", delay) else 0
    if not 1 <= seconds <= 3600:
        seconds = 0 if greeting_enabled else 5
    return {
        "delivery_mode": mode,
        "greeting_enabled": int(greeting_enabled),
        "greeting_text": greeting_text.strip(),
        "greeting_delay_seconds": seconds,
        "forward_message_url": str(raw.get("forward_message_url") or "").strip(),
        "inline_bot_username": str(raw.get("inline_bot_username") or "").strip(),
        "inline_query": str(raw.get("inline_query") or "").strip(),
        "inline_result_index": _bounded_int(raw.get("inline_result_index"), 1, 1, 100),
        "template_mode": _enum_text(raw.get("template_mode"), {"rotation", "ai"}, "rotation"),
        "templates": json.dumps(templates, ensure_ascii=True),
        "ai_prompt": str(raw.get("ai_prompt") or "").strip(),
        "enable_group_profile": _bool_int(raw.get("enable_group_profile"), False),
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


def _validate_group_message_delivery_config(config: dict) -> str | None:
    mode = str(config.get("delivery_mode") or "direct")
    if mode == "direct" and config.get("greeting_enabled"):
        greeting = str(config.get("greeting_text") or "").strip()
        if not greeting:
            return "请填写问候语"
        if len(greeting.encode("utf-16-le")) > 4096 * 2:
            return "问候语过长，请缩短至 4096 个字符以内"
        if not 1 <= config.get("greeting_delay_seconds", 5) <= 3600:
            return "问候语编辑延迟必须为 1 至 3600 秒的整数"
    elif mode == "forward":
        link = str(config.get("forward_message_url") or "").strip()
        parsed = urlparse(link)
        path_parts = [part for part in parsed.path.split("/") if part]
        valid_host = (parsed.hostname or "").lower() in {"t.me", "telegram.me"}
        valid_message_path = len(path_parts) >= 2 and path_parts[-1].isdigit() and (
            path_parts[0] == "c" or path_parts[-2] != "c"
        )
        if parsed.scheme not in {"http", "https"} or not valid_host or not valid_message_path:
            return "频道消息链接应为 https://t.me/频道/消息ID 或 https://t.me/c/频道ID/消息ID"
    elif mode == "inline":
        bot = str(config.get("inline_bot_username") or "").strip().lstrip("@")
        if not re.fullmatch(r"[A-Za-z0-9_]{4,32}", bot):
            return "请输入有效的 Inline Bot 用户名"
    return None


def _decode_group_message_config_row(row: dict | None) -> dict:
    if not row:
        item = _normalize_group_message_config_payload({"group_message_config": {}})
    else:
        item = dict(row)
    item["templates"] = _json_load_list(item.get("templates"))
    item["attachment"] = _json_load_dict(item.get("attachment_json"))
    item["greeting_enabled"] = item.get("delivery_mode") == "direct" and bool(item.get("greeting_enabled"))
    item.setdefault("greeting_text", "")
    item.setdefault("greeting_delay_seconds", 5)
    item["dedupe_per_group"] = bool(item.get("dedupe_per_group"))
    item["allow_multi_account"] = bool(item.get("allow_multi_account"))
    item["enable_group_profile"] = bool(item.get("enable_group_profile"))
    item["enable_dm_reply"] = bool(item.get("enable_dm_reply"))
    item["ai_knowledge_base_id"] = int(item.get("ai_knowledge_base_id") or 0) or None
    return item


async def fetch_group_message_config(task_id: int) -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        configs = await _fetch_group_message_configs(db, [task_id])
    return next(iter(configs.values())) if configs else _decode_group_message_config_row(None)


async def _fetch_group_message_configs(db: aiosqlite.Connection, task_ids: list[int]) -> dict[int, dict]:
    if not task_ids:
        return {}
    placeholders = ",".join("?" for _ in task_ids)
    # The task determines whether joining is allowed, even before migration or
    # when an old asset task has no group_message_task_configs row.
    cursor = await db.execute(
        f"""
        SELECT t.id AS owner_id, t.category AS owner_category, c.*
        FROM tasks t LEFT JOIN group_message_task_configs c ON c.task_id = t.id
        WHERE t.id IN ({placeholders}) AND (c.task_id IS NOT NULL OR t.category = 'asset_group_message')
        """,
        task_ids,
    )
    rows = await cursor.fetchall()
    await cursor.close()
    configs = {}
    for row in rows:
        values = dict(row)
        task_id = int(values.pop("owner_id"))
        category = values.pop("owner_category")
        config = _decode_group_message_config_row(values if values["task_id"] is not None else None)
        if category == "asset_group_message":
            config["not_in_group_strategy"] = "skip"
        else:
            config["greeting_enabled"] = False
        configs[task_id] = config
    return configs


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


async def _fetch_group_message_group_summaries(db: aiosqlite.Connection, task_ids: list[int]) -> dict[int, dict[str, dict]]:
    if not task_ids:
        return {}
    placeholders = ",".join("?" for _ in task_ids)
    cursor = await db.execute(
        f"""
        SELECT task_id, group_link,
               SUM(CASE WHEN status = 'sent' THEN 1 ELSE 0 END) AS sent_count,
               SUM(CASE WHEN status = 'failed' THEN 1 ELSE 0 END) AS failed_count,
               MAX(CASE WHEN status = 'sent' THEN COALESCE(sent_at, updated_at, created_at) ELSE NULL END) AS last_sent_at
        FROM group_message_send_records
        WHERE task_id IN ({placeholders})
        GROUP BY task_id, group_link
        """,
        task_ids,
    )
    record_rows = await cursor.fetchall()
    await cursor.close()
    cursor = await db.execute(
        f"""
        SELECT task_id, group_link,
               MAX(CASE WHEN status = 'sent' THEN 1 ELSE 0 END) AS has_sent_status,
               MAX(CASE WHEN in_group = 1 THEN 1 ELSE 0 END) AS has_in_group,
               MAX(CASE WHEN status = 'in_group' THEN 1 ELSE 0 END) AS has_in_group_status,
               MAX(CASE WHEN status = 'pending_approval' THEN 1 ELSE 0 END) AS has_pending_approval,
               MAX(CASE WHEN status IN ('muted', 'read_only', 'not_found', 'paid_only', 'exception', 'skipped', 'failed') THEN 1 ELSE 0 END) AS has_problem,
               MAX(status) AS latest_status
        FROM task_runtime_bindings
        WHERE task_id IN ({placeholders})
        GROUP BY task_id, group_link
        """,
        task_ids,
    )
    binding_rows = await cursor.fetchall()
    await cursor.close()
    summaries: dict[int, dict[str, dict]] = {}
    for row in record_rows:
        task_id = int(row["task_id"])
        group_link = str(row["group_link"] or "")
        if not group_link:
            continue
        summaries.setdefault(task_id, {})[group_link] = {
            "sentCount": str(int(row["sent_count"] or 0)),
            "failCount": str(int(row["failed_count"] or 0)),
            "lastSentAt": row["last_sent_at"] or "",
        }
    for row in binding_rows:
        task_id = int(row["task_id"])
        group_link = str(row["group_link"] or "")
        if not group_link:
            continue
        item = summaries.setdefault(task_id, {}).setdefault(group_link, {})
        if int(row["has_sent_status"] or 0):
            group_status = "sent"
        elif int(row["has_in_group"] or 0) or int(row["has_in_group_status"] or 0):
            group_status = "in_group"
        elif int(row["has_pending_approval"] or 0):
            group_status = "pending_approval"
        elif int(row["has_problem"] or 0):
            group_status = str(row["latest_status"] or "exception")
        else:
            group_status = str(row["latest_status"] or "not_joined")
        item["group_status"] = group_status
    return summaries


async def _upsert_group_message_config(db: aiosqlite.Connection, task_id: int, payload: dict) -> None:
    config = _normalize_group_message_config_payload(payload)
    await db.execute(
        """
        INSERT INTO group_message_task_configs(
            task_id, delivery_mode, forward_message_url, inline_bot_username, inline_query, inline_result_index,
            greeting_enabled, greeting_text, greeting_delay_seconds,
            template_mode, templates, ai_prompt, enable_group_profile, schedule_mode, scheduled_at, recurring_type, recurring_minutes,
            active_window_start, active_window_end, end_condition, end_until, end_rounds, messages_per_group,
            intra_group_interval, dedupe_per_group, retry_max, retry_interval, floodwait_strategy, not_in_group_strategy,
            consecutive_fail_threshold, assign_strategy, allow_multi_account, offline_strategy, enable_dm_reply, dm_reply_mode,
            ai_knowledge_base_source, ai_knowledge_base_id, ai_knowledge_base, ai_followup_auto_handoff_keywords, ai_followup_safety_mode,
            note, attachment_json, updated_at
        ) VALUES (
            :task_id, :delivery_mode, :forward_message_url, :inline_bot_username, :inline_query, :inline_result_index,
            CASE WHEN (SELECT category FROM tasks WHERE id = :task_id) = 'asset_group_message'
                 THEN :greeting_enabled ELSE 0 END, :greeting_text, :greeting_delay_seconds,
            :template_mode, :templates, :ai_prompt, :enable_group_profile, :schedule_mode, :scheduled_at, :recurring_type, :recurring_minutes,
            :active_window_start, :active_window_end, :end_condition, :end_until, :end_rounds, :messages_per_group,
            :intra_group_interval, :dedupe_per_group, :retry_max, :retry_interval, :floodwait_strategy,
            CASE WHEN (SELECT category FROM tasks WHERE id = :task_id) = 'asset_group_message'
                 THEN 'skip' ELSE :not_in_group_strategy END,
            :consecutive_fail_threshold, :assign_strategy, :allow_multi_account, :offline_strategy, :enable_dm_reply, :dm_reply_mode,
            :ai_knowledge_base_source, :ai_knowledge_base_id, :ai_knowledge_base, :ai_followup_auto_handoff_keywords, :ai_followup_safety_mode,
            :note, :attachment_json, CURRENT_TIMESTAMP
        )
        ON CONFLICT(task_id) DO UPDATE SET
            delivery_mode = excluded.delivery_mode,
            greeting_enabled = excluded.greeting_enabled,
            greeting_text = excluded.greeting_text,
            greeting_delay_seconds = excluded.greeting_delay_seconds,
            forward_message_url = excluded.forward_message_url,
            inline_bot_username = excluded.inline_bot_username,
            inline_query = excluded.inline_query,
            inline_result_index = excluded.inline_result_index,
            template_mode = excluded.template_mode,
            templates = excluded.templates,
            ai_prompt = excluded.ai_prompt,
            enable_group_profile = excluded.enable_group_profile,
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
        {"task_id": task_id, **config},
    )


def _task_payload(payload: dict) -> tuple[str, str, str, int, int, int, int, str, str, str, int, int, int, int, str, int | None, str, str, str, int, str, int, str, str, str, str, str]:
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
    if not group_links:
        for raw_link in payload.get("group_links") or []:
            link_text = str(raw_link or "").strip()
            if link_text:
                group_links.append(link_text)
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
        1 if payload.get("enable_group_profile") else 0,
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
            "display_link": f"https://t.me/{normalized}",
            "title": _infer_group_name_from_link(normalized),
        })
    return await _insert_auto_tg_resource_candidates(candidates)


async def _auto_ingest_task_resources(payload: dict) -> None:
    """After a task is saved, insert any of its group/channel links that are not yet in tg_resources.
    Newly inserted rows are placed into the system category "From Tasks" with source=auto_from_task.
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
                               forward_as_original, ai_prompt_enabled, enable_group_profile, ai_followup_enabled, ai_knowledge_base_source, ai_knowledge_base_id, ai_knowledge_base, ai_followup_auto_handoff_keywords, ai_followup_safety_mode, ai_intent_enabled, ai_intent_prompt, ai_intent_match_action, forward_append_context, task_groups, group_links, account_ids, status)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                forward_as_original = ?, ai_prompt_enabled = ?, enable_group_profile = ?, ai_followup_enabled = ?, ai_knowledge_base_source = ?, ai_knowledge_base_id = ?, ai_knowledge_base = ?, ai_followup_auto_handoff_keywords = ?, ai_followup_safety_mode = ?, ai_intent_enabled = ?, ai_intent_prompt = ?, ai_intent_match_action = ?, forward_append_context = ?, task_groups = ?, group_links = ?, account_ids = ?,
                account_group_ids = ?, nurture_strategy = ?, nurture_online_batch_size = ?, nurture_rotation_interval_minutes = ?, nurture_online_duration_minutes = ?, nurture_actions_config = ?,
                updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (*values[:-1], 
             payload.get("account_group_ids", "[]") if isinstance(payload.get("account_group_ids"), str) else json.dumps(payload.get("account_group_ids", [])),
             payload.get("nurture_strategy", "moderate"),
             payload.get("nurture_online_batch_size", 20),
             payload.get("nurture_rotation_interval_minutes", 60),
             payload.get("nurture_online_duration_minutes", 45),
             payload.get("nurture_actions_config", "{}") if isinstance(payload.get("nurture_actions_config"), str) else json.dumps(payload.get("nurture_actions_config", {})),
             task_id),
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
        await db.execute("DELETE FROM group_message_delivery_checks WHERE task_id = ?", (task_id,))
        await db.execute("DELETE FROM group_message_send_records WHERE task_id = ?", (task_id,))
        # Freeze dynamic lists at the last completed round when their source is deleted.
        await db.execute("UPDATE asset_group_lists SET mode='fixed', source_task_id=NULL WHERE source_task_id=?", (task_id,))
        await db.execute("DELETE FROM asset_group_message_target_accounts WHERE task_id = ?", (task_id,))
        await db.execute("DELETE FROM asset_group_message_task_configs WHERE task_id = ?", (task_id,))
        await db.execute("DELETE FROM asset_group_message_targets WHERE task_id = ?", (task_id,))
        await db.execute("DELETE FROM group_engagement_task_configs WHERE task_id = ?", (task_id,))
        await db.execute("DELETE FROM group_engagement_targets WHERE task_id = ?", (task_id,))
        await db.execute("DELETE FROM group_engagement_messages WHERE task_id = ?", (task_id,))
        await db.execute("DELETE FROM group_engagement_opportunities WHERE task_id = ?", (task_id,))
        await db.execute("DELETE FROM bulk_join_group_task_configs WHERE task_id = ?", (task_id,))
        await db.execute("DELETE FROM bulk_join_group_targets WHERE task_id = ?", (task_id,))
        await db.execute("DELETE FROM bulk_join_group_attempts WHERE task_id = ?", (task_id,))
        await db.execute("DELETE FROM bulk_join_group_account_states WHERE task_id = ?", (task_id,))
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
    return (await fetch_conversation_panel())["items"]


async def fetch_conversation_panel() -> dict:
    from app.fixed_reply import Rule, read_unified
    from app.task_runtime import get_task_runtime_manager

    listener = get_task_runtime_manager().pm_listener
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        shared = await read_unified(db)
        cursor = await db.execute(
            """
            SELECT c.id, c.task_id, t.name AS task_name, c.target_display_name, c.status, c.reason, c.updated_at,
                   c.hit_keyword, c.source_group_link, c.reply_mode, c.notifications_enabled,
                   c.target_username, c.target_user_id, fr.value AS fixed_reply_config,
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
            LEFT JOIN settings fr ON fr.key = 'fixed_reply:' || a.id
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
        rule = shared.effective(item["account_id"], Rule.decode(item.pop("fixed_reply_config")))
        item["fixed_reply_enabled"] = rule.enabled
        item["fixed_reply_active"] = rule.enabled and listener.is_listening(item["account_id"])
    return {"items": items, "total": len(items), "unified": shared.status(listener)}


async def fetch_conversation_messages(conversation_id: int) -> list[dict]:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            """
            SELECT id, conversation_id, role, text, tg_message_id, verification_buttons, verification_media, created_at
            FROM conversation_messages
            WHERE conversation_id = ?
            ORDER BY created_at ASC, id ASC
            """,
            (conversation_id,),
        )
        rows = await cursor.fetchall()
        await cursor.close()
    return [dict(row) for row in rows]


async def send_conversation_message(
    conversation_id: int, 
    text: str,
    image_data_url: str = "",
    image_name: str = "",
    image_mime: str = "",
) -> dict:
    message = text.strip()
    if not message and not image_data_url.strip():
        return {"ok": False, "message": "Message is required"}
    from app.task_runtime import get_task_runtime_manager

    return await get_task_runtime_manager().send_manual_message(
        conversation_id, 
        message,
        image_data_url=image_data_url,
        image_name=image_name,
        image_mime=image_mime,
    )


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


_PUBLIC_GROUP_MESSAGE_NETWORK_PHASES = frozenset({
    "preflight_retry", "network_switch", "current_network_health_check",
    "network_switch_exhausted", "same_network_reconnect", "post_send_bookkeeping",
    "delivery_reconcile", "photo_text_fallback",
})


def _public_group_message_network_trace(value: object) -> list[dict[str, str]]:
    """Return phase names only. Stored diagnostics can contain private connection details."""
    try:
        events = _json_load_list(value)
    except (ValueError, RecursionError):
        return []
    result = []
    for event in events:
        phase = event.get("phase") if isinstance(event, dict) else None
        if isinstance(phase, str) and phase in _PUBLIC_GROUP_MESSAGE_NETWORK_PHASES:
            result.append({"phase": phase})
    return result


def _public_group_edit_diagnostics(item: dict) -> None:
    """Never pass message digests, peer IDs, free-form errors or private diagnostics to the UI."""
    try:
        events = _json_load_list(item.get("network_trace"))
    except (ValueError, RecursionError):
        events = []
    item["network_trace"] = _public_group_message_network_trace(events)
    for event in events:
        if not isinstance(event, dict):
            continue
        if event.get("phase") == "account_hold":
            item["account_hold"] = "连续两次正文编辑结果未确认，本轮已暂停该账号派发"
        if event.get("phase") != "edit_timings":
            continue
        timing = {}
        for name in ("upload_ms", "edit_ms", "total_ms", "upload_percent"):
            value = event.get(name)
            if type(value) is int and 0 <= value <= (100 if name == "upload_percent" else 2**31 - 1):
                timing[name] = value
        if event.get("stage") in ("upload", "edit", "combined", "complete"):
            timing["stage"] = event["stage"]
        if type(event.get("edit_started")) is bool:
            timing["edit_started"] = event["edit_started"]
        if event.get("error_type") in ("TimeoutError", "ConnectionError", "RPCError", "CancelledError",
                                       "MissingReceipt", "OtherError"):
            timing["error_type"] = event["error_type"]
        if timing:
            item["edit_timings"] = timing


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
                   r.status, r.delivery_status, r.attempt_count, r.error_message, r.tg_message_id, r.network_switch_count, r.network_trace, r.round_index,
                   r.message_index, r.scheduled_at, r.sent_at, r.created_at, r.updated_at,
                   resource.id AS tg_resource_id
            FROM group_message_send_records r
            LEFT JOIN tasks t ON t.id = r.task_id
            LEFT JOIN accounts a ON a.id = r.account_id
            LEFT JOIN tg_resources resource ON resource.id = COALESCE(
                (SELECT candidate.id FROM tg_resources candidate WHERE candidate.link = r.group_link LIMIT 1),
                (SELECT candidate.id FROM tg_resources candidate WHERE candidate.display_link = r.group_link ORDER BY candidate.id ASC LIMIT 1)
            )
            {where}
            ORDER BY r.id DESC
            """,
            params,
        )
        rows = await cursor.fetchall()
        await cursor.close()
    items = [dict(row) for row in rows]
    record_ids = [int(item["id"]) for item in items if item.get("id") is not None]
    checks_by_record: dict[int, list[dict]] = {}
    if record_ids:
        placeholders = ",".join("?" for _ in record_ids)
        async with aiosqlite.connect(DB_PATH) as db:
            db.row_factory = aiosqlite.Row
            check_cursor = await db.execute(
                f"SELECT record_id, check_index, status, message, checked_at FROM group_message_delivery_checks WHERE record_id IN ({placeholders}) ORDER BY record_id, check_index",
                record_ids,
            )
            check_rows = await check_cursor.fetchall()
            await check_cursor.close()
        for check_row in check_rows:
            check = dict(check_row)
            checks_by_record.setdefault(int(check["record_id"]), []).append(check)
    resource_ids = sorted({int(item.get("tg_resource_id") or 0) for item in items if int(item.get("tg_resource_id") or 0) > 0})
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        policies_by_resource = await _fetch_active_manual_policies_by_resource_ids(db, resource_ids)
    for item in items:
        item["time"] = item.get("sent_at") or item.get("updated_at") or item.get("scheduled_at") or ""
        item["reason"] = item.get("tg_message_id") if item.get("status") == "sent" else item.get("error_message") or ""
        _public_group_edit_diagnostics(item)
        item["delivery_checks"] = checks_by_record.get(int(item["id"]), [])
        record_account_id = int(item.get("account_id") or 0)
        item["manual_policies"] = [
            policy
            for policy in policies_by_resource.get(int(item.get("tg_resource_id") or 0), [])
            if not int(policy.get("account_id") or 0) or int(policy.get("account_id") or 0) == record_account_id
        ]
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
    normalized = text.lstrip("@/").rstrip("/")
    path = re.split(r"[?#]", normalized, maxsplit=1)[0].strip("/")
    parts = path.split("/")
    if (
        len(parts) >= 2
        and re.fullmatch(r"[a-z][a-z0-9_]{2,31}", parts[0])
        and all(part.isdigit() for part in parts[1:])
        and parts[0] not in TG_LINK_RESERVED_NAMES
        and parts[0] != "c"
    ):
        return parts[0]
    return normalized


def _merge_json_list_values(values: list[object]) -> str:
    merged: list[object] = []
    seen: set[str] = set()
    for value in values:
        try:
            items = json.loads(str(value or "[]"))
        except json.JSONDecodeError:
            items = []
        if not isinstance(items, list):
            continue
        for item in items:
            key = json.dumps(item, ensure_ascii=True, sort_keys=True)
            if key in seen:
                continue
            seen.add(key)
            merged.append(item)
    return json.dumps(merged, ensure_ascii=True)


def _best_tg_resource_title(rows: list[dict], canonical_link: str) -> str:
    def score(row: dict) -> tuple[int, int]:
        title = str(row.get("title") or "").strip()
        lowered = title.lower()
        link = str(row.get("link") or "").strip().lower()
        generic = {
            "",
            link,
            canonical_link,
            f"https://t.me/{link}",
            f"https://t.me/{canonical_link}",
            "telegram - a new era of messaging",
            "telegram – a new era of messaging",
        }
        return (0 if lowered in generic else 1, len(title))

    return str(max(rows, key=score).get("title") or "").strip()


async def _merge_tg_message_permalink_resources(db: aiosqlite.Connection) -> int:
    """Collapse public message permalinks into one resource per Telegram username."""
    db.row_factory = aiosqlite.Row
    cursor = await db.execute("SELECT * FROM tg_resources WHERE instr(link, '/') > 0")
    path_rows = [dict(row) for row in await cursor.fetchall()]
    await cursor.close()

    canonical_links = sorted({
        canonical
        for row in path_rows
        if (canonical := _normalize_group_link(str(row.get("link") or "")))
        != str(row.get("link") or "").strip().lower()
    })
    merged_count = 0
    availability_rank = {
        "unknown": 0,
        "not_found": 1,
        "unavailable": 1,
        "muted": 2,
        "paid_only": 2,
        "read_only": 3,
        "accessible": 4,
        "can_send": 5,
    }

    for canonical in canonical_links:
        cursor = await db.execute(
            "SELECT * FROM tg_resources WHERE link = ? OR link LIKE ? ORDER BY CASE WHEN link = ? THEN 0 ELSE 1 END, id",
            (canonical, f"{canonical}/%", canonical),
        )
        rows = [dict(row) for row in await cursor.fetchall()]
        await cursor.close()
        rows = [row for row in rows if _normalize_group_link(str(row.get("link") or "")) == canonical]
        if not rows:
            continue

        survivor = rows[0]
        survivor_id = int(survivor["id"])
        duplicate_ids = [int(row["id"]) for row in rows[1:]]
        if duplicate_ids:
            placeholders = ",".join("?" for _ in duplicate_ids)
            await db.execute(
                f"INSERT OR IGNORE INTO tg_resource_tag_links(resource_id, tag_id) "
                f"SELECT ?, tag_id FROM tg_resource_tag_links WHERE resource_id IN ({placeholders})",
                (survivor_id, *duplicate_ids),
            )
            for table in ("account_joined_groups", "asset_group_message_targets", "bulk_join_group_targets"):
                await db.execute(
                    f"UPDATE {table} SET tg_resource_id = ? WHERE tg_resource_id IN ({placeholders})",
                    (survivor_id, *duplicate_ids),
                )
            await db.execute(
                f"DELETE FROM tg_resource_tag_links WHERE resource_id IN ({placeholders})",
                duplicate_ids,
            )
            await db.execute(f"DELETE FROM tg_resources WHERE id IN ({placeholders})", duplicate_ids)
            merged_count += len(duplicate_ids)

        def first_nonempty(field: str, default: object = "") -> object:
            current = survivor.get(field)
            if current not in (None, "", default):
                return current
            return next(
                (row.get(field) for row in rows if row.get(field) not in (None, "", default)),
                current if current is not None else default,
            )

        best_availability = max(
            (str(row.get("availability") or "unknown") for row in rows),
            key=lambda value: availability_rank.get(value, 1),
        )
        await db.execute(
            """
            UPDATE tg_resources
            SET link = ?, display_link = ?, title = ?, username = ?, tg_chat_id = ?, is_private = 0,
                member_count = ?, description = ?, language = ?, category_id = ?, tags = ?, quality_score = ?,
                availability = ?, can_send_messages = ?, slow_mode_seconds = ?, last_checked_at = ?,
                last_checked_by_account_id = ?, note = ?, source = ?, profile_style = ?, profile_tone = ?,
                profile_topics = ?, profile_ad_tolerance = ?, profile_activity_level = ?, profile_summary = ?,
                profile_analyzed_at = ?, ai_suggested_category_name = ?, ai_classified_at = ?,
                ai_classification_reason = ?, channel_links_collected_at = ?, channel_links_collect_count = ?,
                channel_links_collect_error = ?, updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (
                canonical,
                f"https://t.me/{canonical}",
                _best_tg_resource_title(rows, canonical),
                str(first_nonempty("username") or canonical).lstrip("@"),
                first_nonempty("tg_chat_id"),
                max(int(row.get("member_count") or 0) for row in rows),
                first_nonempty("description"),
                first_nonempty("language"),
                first_nonempty("category_id", None),
                _merge_json_list_values([row.get("tags") for row in rows]),
                max(int(row.get("quality_score") or 0) for row in rows),
                best_availability,
                max(int(row.get("can_send_messages") or 0) for row in rows),
                max(int(row.get("slow_mode_seconds") or 0) for row in rows),
                max((str(row.get("last_checked_at") or "") for row in rows), default=""),
                first_nonempty("last_checked_by_account_id", None),
                first_nonempty("note"),
                first_nonempty("source", "manual") or "manual",
                first_nonempty("profile_style"),
                first_nonempty("profile_tone"),
                _merge_json_list_values([row.get("profile_topics") for row in rows]),
                first_nonempty("profile_ad_tolerance"),
                first_nonempty("profile_activity_level"),
                first_nonempty("profile_summary"),
                max((str(row.get("profile_analyzed_at") or "") for row in rows), default=""),
                first_nonempty("ai_suggested_category_name"),
                max((str(row.get("ai_classified_at") or "") for row in rows), default=""),
                first_nonempty("ai_classification_reason"),
                max((str(row.get("channel_links_collected_at") or "") for row in rows), default=""),
                max(int(row.get("channel_links_collect_count") or 0) for row in rows),
                first_nonempty("channel_links_collect_error"),
                survivor_id,
            ),
        )
    return merged_count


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


def _normalize_discovered_tg_resource_link(raw_link: str) -> str:
    normalized = _normalize_group_link(raw_link)
    normalized = normalized.split("?", 1)[0].split("#", 1)[0].strip("/")
    if not normalized:
        return ""
    first_segment = normalized.split("/", 1)[0].lstrip("+").lower()
    if first_segment in TG_LINK_RESERVED_NAMES or first_segment == "c":
        return ""
    if "/" in normalized:
        first, rest = normalized.split("/", 1)
        if rest.split("/", 1)[0].isdigit():
            normalized = first
        else:
            return ""
    return normalized


def _extract_tg_links_from_public_preview_html(text: str) -> list[str]:
    candidates: list[str] = []
    decoded = html.unescape(text or "")
    candidates.extend(extract_tg_group_links(decoded))
    for match in re.finditer(r"href=[\"']([^\"']*(?:t\.me|telegram\.me)/[^\"']+)[\"']", decoded, re.IGNORECASE):
        candidates.append(match.group(1))
    seen: set[str] = set()
    links: list[str] = []
    for raw_link in candidates:
        normalized = _normalize_discovered_tg_resource_link(raw_link)
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        links.append(f"https://t.me/{normalized}")
    return links


def _public_preview_url_for_tg_link(raw_link: str) -> str:
    target = (raw_link or "").strip()
    username = _infer_group_username(target)
    invite_hash = _extract_group_invite_hash(target)
    if invite_hash:
        return f"https://t.me/+{invite_hash}"
    if username:
        return f"https://t.me/{username.lstrip('@')}"
    if target.startswith("http://") or target.startswith("https://"):
        return target
    return ""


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
    
    # 检测语言：优先使用描述，其次标题
    language = ""
    detect_text = description if description else title
    if detect_text:
        language = _detect_language_from_text(detect_text)
    
    return {
        "tg_group_id": target,
        "group_name": title or _infer_group_name_from_link(target),
        "group_username": username,
        "kind": kind,
        "member_count": member_count,
        "online_count": 0,
        "language": language,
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


def _detect_language_from_text(text: str) -> str:
    """
    从文本中检测语言，返回 ISO 639-1 语言代码（如 zh-cn, en, ru 等）
    """
    if not text or not text.strip():
        return ""
    try:
        detected = detect(text.strip())
        # langdetect 返回 ISO 639-1 代码（如 zh-cn, en, ru, ar, ja, ko, es, fr, de 等）
        return detected.lower()
    except LangDetectException:
        return ""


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


def _group_send_permission_from_entity(entity: object, full_chat: object | None = None, participant: object | None = None) -> dict:
    slow_mode_seconds = int(getattr(full_chat, "slowmode_seconds", 0) or 0)
    if bool(getattr(entity, "broadcast", False)) and not bool(getattr(entity, "megagroup", False) or getattr(entity, "gigagroup", False)):
        return {"known": True, "can_send_messages": False, "send_permission_status": "channel", "send_permission_scope": "group", "slow_mode_seconds": slow_mode_seconds, "reason": "目标是频道，普通账号不能直接群内发言"}
    if _banned_rights_block_text(getattr(entity, "default_banned_rights", None)):
        return {"known": True, "can_send_messages": False, "send_permission_status": "muted", "send_permission_scope": "group", "slow_mode_seconds": slow_mode_seconds, "reason": "该群默认禁止成员发言"}
    participant_rights = getattr(participant, "banned_rights", None) if participant is not None else None
    if _banned_rights_block_text(participant_rights):
        return {"known": True, "can_send_messages": False, "send_permission_status": "muted", "send_permission_scope": "account", "slow_mode_seconds": slow_mode_seconds, "reason": "当前账号在该群被禁言"}
    if participant is None and _banned_rights_block_text(getattr(entity, "banned_rights", None)):
        return {"known": True, "can_send_messages": False, "send_permission_status": "muted", "send_permission_scope": "account", "slow_mode_seconds": slow_mode_seconds, "reason": "当前账号在该群被禁言"}
    return {"known": True, "can_send_messages": True, "send_permission_status": "can_send", "send_permission_scope": "none", "slow_mode_seconds": slow_mode_seconds, "reason": ""}


def _telegram_not_participant_error(exc: Exception) -> bool:
    error_type = type(exc).__name__
    text = str(exc).lower()
    return (
        "usernotparticipant" in error_type.lower()
        or "notparticipant" in error_type.lower()
        or "not a participant" in text
        or "not participant" in text
        or "participant_id_invalid" in text
    )


def _participant_represents_joined(participant: object | None) -> bool:
    if participant is None:
        return False
    participant_type = type(participant).__name__.lower()
    if bool(getattr(participant, "left", False)):
        return False
    if bool(getattr(participant, "kicked", False)):
        return False
    if "left" in participant_type:
        return False
    if "banned" in participant_type and bool(getattr(participant, "left", False)):
        return False
    return True


async def inspect_group_membership(client: object, raw_link: str) -> dict:
    """Confirm whether the current account is a member of a group without sending messages."""
    from telethon.tl.functions.channels import GetParticipantRequest
    from telethon.tl.types import Channel
    from telethon.tl.types import Chat

    target = (raw_link or "").strip()
    if not target:
        return {"known": False, "joined": None, "membership_status": "unknown", "reason": "群链接为空"}
    try:
        entity = await client.get_entity(target)
    except Exception as exc:
        if _telegram_not_participant_error(exc):
            return {"known": True, "joined": False, "membership_status": "not_member", "reason": str(exc).strip() or type(exc).__name__}
        return {"known": False, "joined": None, "membership_status": "unknown", "reason": str(exc).strip() or type(exc).__name__}

    if isinstance(entity, Channel):
        if bool(getattr(entity, "broadcast", False)) and not bool(getattr(entity, "megagroup", False) or getattr(entity, "gigagroup", False)):
            return {"known": True, "joined": False, "membership_status": "not_group", "reason": "目标是频道，不是群组"}
        participant = None
        try:
            me = await client.get_me()
            participant_result = await client(GetParticipantRequest(channel=entity, participant=me))
            participant = getattr(participant_result, "participant", None)
        except Exception as exc:
            if _telegram_not_participant_error(exc):
                return {"known": True, "joined": False, "membership_status": "not_member", "reason": str(exc).strip() or type(exc).__name__}
            return {"known": False, "joined": None, "membership_status": "unknown", "reason": str(exc).strip() or type(exc).__name__}
        joined = _participant_represents_joined(participant)
        return {"known": True, "joined": joined, "membership_status": "member" if joined else "not_member", "reason": "" if joined else "账号不在该群中"}

    if isinstance(entity, Chat):
        # Telethon has no non-visible send-free participant probe for every basic Chat shape.
        # Resolving a basic Chat through the current account normally means the account has access.
        return {"known": True, "joined": True, "membership_status": "member", "reason": "basic_chat_accessible"}

    return {"known": False, "joined": None, "membership_status": "unknown", "reason": f"不支持的群实体类型：{type(entity).__name__}"}

def _availability_from_send_permission(permission: dict | None, *, fallback: str = "accessible") -> str:
    status = str((permission or {}).get("send_permission_status") or "").strip()
    scope = str((permission or {}).get("send_permission_scope") or "").strip()
    if status == "can_send":
        return "can_send"
    if scope == "account":
        return fallback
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
                group_mute_confirmed = 0,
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
    language = str(snapshot.get("language") or "").strip()
    send_permission_scope = str(snapshot.get("send_permission_scope") or "").strip()
    can_send_messages = snapshot.get("can_send_messages")
    if send_permission_scope == "account":
        availability = None
        can_send_messages = None
    await db.execute(
        """
        UPDATE tg_resources
        SET title = COALESCE(NULLIF(?, ''), title), language = COALESCE(NULLIF(?, ''), language), kind = COALESCE(NULLIF(?, ''), kind), member_count = ?, availability = COALESCE(?, availability), can_send_messages = COALESCE(?, can_send_messages), slow_mode_seconds = ?,
            group_mute_confirmed = COALESCE(?, group_mute_confirmed),
            last_checked_at = CURRENT_TIMESTAMP, last_checked_by_account_id = ?, updated_at = CURRENT_TIMESTAMP
        WHERE link = ? OR display_link = ? OR lower(replace(replace(replace(display_link, 'https://t.me/', ''), 'http://t.me/', ''), '@', '')) = ?
        """,
        (
            str(snapshot.get("group_name") or snapshot.get("title") or "").strip(),
            language,
            kind,
            int(snapshot.get("member_count") or 0),
            availability,
            0 if kind == "channel" else (None if can_send_messages is None else (1 if can_send_messages else 0)),
            int(snapshot.get("slow_mode_seconds") or 0),
            None if availability is None else int(availability == "muted" and send_permission_scope == "group"),
            account_id,
            normalized_link,
            raw_link,
            normalized_link,
        ),
    )


async def inspect_group_send_permission(client: object, raw_link: str) -> dict:
    from telethon.tl.functions.channels import GetParticipantRequest
    from telethon.tl.functions.channels import GetFullChannelRequest
    from telethon.tl.functions.messages import GetFullChatRequest
    from telethon.tl.types import Channel
    from telethon.tl.types import Chat

    target = (raw_link or "").strip()
    if not target:
        return {"known": False, "can_send_messages": None, "send_permission_status": "unknown", "send_permission_scope": "unknown", "slow_mode_seconds": 0, "reason": "群链接为空"}
    try:
        entity = await client.get_entity(target)
    except Exception as exc:
        return {"known": False, "can_send_messages": None, "send_permission_status": "unknown", "send_permission_scope": "unknown", "slow_mode_seconds": 0, "reason": str(exc).strip() or type(exc).__name__}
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
    participant = None
    if isinstance(entity, Channel):
        try:
            participant_result = await client(GetParticipantRequest(entity, "me"))
            participant = getattr(participant_result, "participant", None)
        except Exception:
            try:
                me = await client.get_me()
                participant_result = await client(GetParticipantRequest(entity, me))
                participant = getattr(participant_result, "participant", None)
            except Exception:
                participant = None
    return _group_send_permission_from_entity(entity, full_chat, participant)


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
        if not client or not client.is_connected():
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
    return {"ok": True, "source": source, "item": {"group_link": normalized_link, "group_name": snapshot.get("group_name") or _infer_group_name_from_link(normalized_link), "kind": kind, "member_count": int(snapshot.get("member_count") or 0), "can_send_messages": False if kind == "channel" else snapshot.get("can_send_messages"), "send_permission_status": snapshot.get("send_permission_status") or ("channel" if kind == "channel" else "unknown"), "send_permission_scope": snapshot.get("send_permission_scope") or ("group" if kind == "channel" else "unknown"), "slow_mode_seconds": int(snapshot.get("slow_mode_seconds") or 0), "send_permission_reason": snapshot.get("reason") or ""}}


async def set_task_status(task_id: int, status: str) -> dict:
    normalized = status.strip() or "draft"
    if normalized == "running":
        license_block = await check_can_start_task(task_id)
        if license_block:
            return {**license_block, "status": "paused"}
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute("SELECT name, category, account_ids FROM tasks WHERE id = ?", (task_id,))
        task = await cursor.fetchone()
        await cursor.close()
        if not task:
            return {"ok": False, "status": normalized, "message": "Task not found"}
        task_name = str(task[0] or task_id)
        task_category = str(task[1] or "")
        if normalized == "running" and task_category == "bulk_invite":
            config_cursor = await db.execute("SELECT target_kind, group_link, creator_account_id FROM bulk_invite_task_configs WHERE task_id = ?", (task_id,))
            config_row = await config_cursor.fetchone()
            await config_cursor.close()
            if not config_row:
                return {"ok": False, "status": "draft", "message": "批量邀请任务配置不存在"}
            config_target_kind = _normalize_bulk_invite_target_kind(config_row[0])
            try:
                account_ids = [int(item) for item in json.loads(str(task[2] or "[]")) if int(item or 0) > 0]
            except (TypeError, ValueError, json.JSONDecodeError):
                account_ids = []
            target_check = await _validate_bulk_invite_target_kind(
                {"group_link": config_row[1], "creator_account_id": config_row[2]},
                account_ids,
                config_target_kind,
            )
            if not target_check.get("ok"):
                return {"ok": False, "status": "draft", "message": target_check.get("message") or "目标类型校验失败"}
        logged_status = "stopping" if normalized == "stopped" and task_category == "bulk_invite" else normalized
        if logged_status == "stopping":
            await db.execute("UPDATE tasks SET status = 'stopping', updated_at = CURRENT_TIMESTAMP WHERE id = ?", (task_id,))
        await _append_event_log(
            db,
            level="warning" if logged_status in {"paused", "stopped", "stopping"} else "info",
            event_type="task_status_changed",
            message=f"任务 {task_name} 状态切换为 {logged_status}",
            details={"task_id": task_id, "status": logged_status},
        )
        if logged_status == "stopping":
            await _append_event_log(
                db,
                level="warning",
                event_type="bulk_invite_stop_started",
                message=f"批量邀请任务 {task_name} 正在停止，开始取消运行并清理临时管理员权限",
                details={"task_id": task_id, "status": logged_status},
            )
        await db.commit()
    from app.task_runtime import get_task_runtime_manager

    manager = get_task_runtime_manager()
    if normalized == "running":
        result = await manager.start_task(task_id)
        response = {"ok": bool(result.get("ok")), "status": result.get("status") or normalized}
        if result.get("message"):
            response["message"] = result.get("message")
        if result.get("conflicts") is not None:
            response["conflicts"] = result.get("conflicts")
        return response
    if normalized == "paused":
        await manager.stop_task(task_id, final_status="paused")
        return {"ok": True, "status": normalized}
    if normalized == "stopped":
        result = await manager.stop_task(task_id, final_status="stopped")
        response = {"ok": bool(result.get("ok", True)), "status": result.get("status") or normalized}
        if result.get("message"):
            response["message"] = result.get("message")
        return response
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
    can_message: bool | None = None,
    can_invite: bool | None = None,
) -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        conditions: list[str] = []
        params: list = []
        if search:
            conditions.append("(c.username LIKE ? OR c.telegram_user_id LIKE ? OR c.display_name LIKE ? OR c.notes LIKE ? OR c.tags LIKE ?)")
            params.extend([f"%{search}%"] * 5)
        if status:
            conditions.append("c.status = ?")
            params.append(status)
        if tag:
            conditions.append("c.tags LIKE ?")
            params.append(f'%"{tag}"%')
        if source:
            conditions.append("c.source = ?")
            params.append(source)
        if source_task_id is not None:
            conditions.append("c.hit_records LIKE ?")
            params.append(f'%"task_id": {source_task_id}%')
        if date_from:
            conditions.append("c.created_at >= ?")
            params.append(date_from)
        if date_to:
            conditions.append("c.created_at <= ?")
            params.append(date_to)
        if can_message is not None:
            conditions.append("COALESCE(c.can_message, ct.can_message) = ?")
            params.append(1 if can_message else 0)
        if can_invite is not None:
            conditions.append("COALESCE(c.can_invite, ct.can_invite) = ?")
            params.append(1 if can_invite else 0)
        where = (" WHERE " + " AND ".join(conditions)) if conditions else ""
        join_clause = """
            FROM customers c
            LEFT JOIN contacts ct ON (
                (c.telegram_user_id != '' AND ct.telegram_user_id = c.telegram_user_id)
                OR (c.telegram_user_id = '' AND c.username != '' AND lower(ct.username) = lower(c.username))
            )
        """
        count_cursor = await db.execute(f"SELECT COUNT(DISTINCT c.id) {join_clause}{where}", params)
        total = (await count_cursor.fetchone())[0]
        await count_cursor.close()
        offset = (page - 1) * page_size
        cursor = await db.execute(
            f"""
            SELECT
                c.id, c.telegram_user_id, c.access_hash, c.username, c.display_name, c.phone, c.bio,
                c.tags, c.source, c.hit_records, c.notes, c.status, c.created_at, c.updated_at,
                COALESCE(c.can_message, ct.can_message) AS can_message,
                CASE WHEN c.can_message IS NOT NULL THEN c.can_message_reason ELSE COALESCE(ct.can_message_reason, '') END AS can_message_reason,
                CASE WHEN c.can_message IS NOT NULL THEN c.can_message_updated_at ELSE COALESCE(ct.can_message_updated_at, '') END AS can_message_updated_at,
                COALESCE(c.can_invite, ct.can_invite) AS can_invite,
                CASE WHEN c.can_invite IS NOT NULL THEN c.can_invite_reason ELSE COALESCE(ct.can_invite_reason, '') END AS can_invite_reason,
                CASE WHEN c.can_invite IS NOT NULL THEN c.can_invite_updated_at ELSE COALESCE(ct.can_invite_updated_at, '') END AS can_invite_updated_at
            {join_clause}
            {where}
            GROUP BY c.id
            ORDER BY c.updated_at DESC LIMIT ? OFFSET ?
            """,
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


def _feedback_identity_conditions(
    *,
    telegram_user_id: str = "",
    username: str = "",
    row_id: int | None = None,
) -> tuple[list[str], list[object]]:
    conditions: list[str] = []
    params: list[object] = []
    if row_id and row_id > 0:
        conditions.append("id = ?")
        params.append(int(row_id))
    cleaned_user_id = str(telegram_user_id or "").strip()
    if cleaned_user_id:
        conditions.append("telegram_user_id = ?")
        params.append(cleaned_user_id)
    cleaned_username = str(username or "").strip().lstrip("@")
    if cleaned_username:
        conditions.append("lower(username) = lower(?)")
        params.append(cleaned_username)
    return conditions, params


async def update_customer_library_feedback(
    *,
    feedback_type: str,
    allowed: bool,
    reason: str = "",
    telegram_user_id: str = "",
    username: str = "",
    customer_id: int | None = None,
    contact_id: int | None = None,
) -> None:
    column_map = {
        "message": ("can_message", "can_message_reason", "can_message_updated_at"),
        "invite": ("can_invite", "can_invite_reason", "can_invite_updated_at"),
    }
    columns = column_map.get(str(feedback_type or "").strip())
    if not columns:
        return
    state_column, reason_column, updated_column = columns
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
    clean_reason = str(reason or "")[:500]
    state_value = 1 if allowed else 0

    customer_conditions, customer_params = _feedback_identity_conditions(
        telegram_user_id=telegram_user_id,
        username=username,
        row_id=customer_id,
    )
    contact_conditions, contact_params = _feedback_identity_conditions(
        telegram_user_id=telegram_user_id,
        username=username,
        row_id=contact_id,
    )
    if not customer_conditions and not contact_conditions:
        return

    async with aiosqlite.connect(DB_PATH) as db:
        if customer_conditions:
            await db.execute(
                f"""
                UPDATE customers
                SET {state_column} = ?, {reason_column} = ?, {updated_column} = ?, updated_at = ?
                WHERE {" OR ".join(customer_conditions)}
                """,
                [state_value, clean_reason, now, now] + customer_params,
            )
        if contact_conditions:
            await db.execute(
                f"""
                UPDATE contacts
                SET {state_column} = ?, {reason_column} = ?, {updated_column} = ?, updated_at = ?
                WHERE {" OR ".join(contact_conditions)}
                """,
                [state_value, clean_reason, now, now] + contact_params,
            )
        await db.commit()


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
    telegram_user_id = _clean_optional_tg_text(telegram_user_id)
    access_hash = _clean_optional_tg_text(access_hash)
    username = _clean_optional_tg_text(username).lstrip("@")
    display_name = _clean_optional_tg_text(display_name)
    bio = _clean_optional_tg_text(bio)
    language_code = _clean_optional_tg_text(language_code)
    if not telegram_user_id:
        return
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            "SELECT id, message_count, groups_seen, sampled_messages, source_task_ids, tags, access_hash, username, display_name, bio, language_code FROM contacts WHERE telegram_user_id = ?",
            (telegram_user_id,),
        )
        row = await cursor.fetchone()
        await cursor.close()
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
        message_delta = max(0, int(message_count_delta or 0))
        
        if row is None:
            # New contact
            block = await check_can_create_contact()
            if block:
                return
            initial_count = max(1, message_delta)
            groups_seen = [{"group_link": group_link, "group_name": group_name, "count": initial_count, "last_at": now}] if group_link else []
            sampled_messages = [{"group_link": group_link, "msg_id": message_id, "time": now, "text": message_text[:200]}] if message_text else []
            source_task_ids = [source_task_id] if source_task_id else []
            tags = [tag.strip() for tag in pool_tag.split(",") if tag.strip()] if pool_tag else []
            
            await db.execute(
                """INSERT INTO contacts(telegram_user_id, access_hash, username, display_name, bio, language_code, 
                   is_bot, is_premium, is_verified, message_count, first_seen_at, last_seen_at, 
                   groups_seen, sampled_messages, source_task_ids, tags, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    telegram_user_id, access_hash, username, display_name, bio, language_code,
                    1 if is_bot else 0, 1 if is_premium else 0, 1 if is_verified else 0,
                    initial_count, now, now,
                    json.dumps(groups_seen, ensure_ascii=False),
                    json.dumps(sampled_messages, ensure_ascii=False),
                    json.dumps(source_task_ids, ensure_ascii=False),
                    json.dumps(tags, ensure_ascii=False),
                    now, now,
                ),
            )
        else:
            # Update existing contact
            contact_id, message_count, groups_seen_json, sampled_messages_json, source_task_ids_json, tags_json, current_access_hash, current_username, current_display_name, current_bio, current_language_code = row
            next_access_hash = access_hash or _clean_optional_tg_text(current_access_hash)
            next_username = username or _clean_optional_tg_text(current_username).lstrip("@")
            next_display_name = display_name or _clean_optional_tg_text(current_display_name)
            next_bio = bio or _clean_optional_tg_text(current_bio)
            next_language_code = language_code or _clean_optional_tg_text(current_language_code)
            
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
                    groups_seen.append({"group_link": group_link, "group_name": group_name, "count": max(1, message_delta), "last_at": now})
            
            # Update sampled_messages (keep last 10)
            if message_text:
                sampled_messages.append({"group_link": group_link, "msg_id": message_id, "time": now, "text": message_text[:200]})
                sampled_messages = sampled_messages[-10:]
            
            # Merge source_task_ids
            if source_task_id and source_task_id not in source_task_ids:
                source_task_ids.append(source_task_id)
            
            # Merge tags
            if pool_tag:
                new_tags = [tag.strip() for tag in pool_tag.split(",") if tag.strip()]
                for tag in new_tags:
                    if tag not in tags:
                        tags.append(tag)
            
            await db.execute(
                """UPDATE contacts SET message_count = ?, last_seen_at = ?, groups_seen = ?, sampled_messages = ?, 
                   source_task_ids = ?, tags = ?, access_hash = ?, username = ?, display_name = ?, 
                   bio = ?, language_code = ?, is_premium = ?, is_verified = ?, updated_at = ? WHERE id = ?""",
                (
                    int(message_count or 0) + message_delta, now,
                    json.dumps(groups_seen, ensure_ascii=False),
                    json.dumps(sampled_messages, ensure_ascii=False),
                    json.dumps(source_task_ids, ensure_ascii=False),
                    json.dumps(tags, ensure_ascii=False),
                    next_access_hash, next_username, next_display_name, next_bio, next_language_code,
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
    can_message: bool | None = None,
    can_invite: bool | None = None,
) -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        conditions: list[str] = []
        params: list = []
        
        if search:
            conditions.append("(username LIKE ? OR telegram_user_id LIKE ? OR display_name LIKE ? OR notes LIKE ? OR tags LIKE ?)")
            params.extend([f"%{search}%"] * 5)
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
            conditions.append("username != '' AND lower(username) NOT IN ('none', 'null')")
        elif has_username is False:
            conditions.append("(username = '' OR lower(username) IN ('none', 'null'))")
        if can_message is not None:
            conditions.append("can_message = ?")
            params.append(1 if can_message else 0)
        if can_invite is not None:
            conditions.append("can_invite = ?")
            params.append(1 if can_invite else 0)
        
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
            task_id, collection_mode, lookback_hours, min_messages, sampled_messages_per_user,
            last_seen_within_hours, exclude_bots, require_username, exclude_premium, only_premium,
            language_whitelist, exclude_existing_customers, dedupe_pool, pool_tag,
            max_users_per_group_per_run, max_users_total,
            schedule_mode, recurring_minutes, active_window_start, active_window_end,
            end_condition, end_until, end_target_count, note, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(task_id) DO UPDATE SET
            collection_mode = excluded.collection_mode,
            lookback_hours = excluded.lookback_hours,
            min_messages = excluded.min_messages,
            sampled_messages_per_user = excluded.sampled_messages_per_user,
            last_seen_within_hours = excluded.last_seen_within_hours,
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
            str(config.get("collection_mode") or "activity"),
            int(config.get("lookback_hours") or 24),
            int(config.get("min_messages") or 3),
            int(config.get("sampled_messages_per_user") or 3),
            int(config.get("last_seen_within_hours") or 24),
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


TASK_CATEGORY_LICENSE_RULES: dict[str, tuple[str, str]] = {
    "monitor": ("allow_group_monitor", "群组信息监控"),
    "active_user_collect": ("allow_active_user_collect", "采集用户"),
    "group_message": ("allow_asset_group_message", "批量群组信息"),
    "asset_group_message": ("allow_asset_group_message", "批量群组信息"),
    "bulk_invite": ("allow_bulk_invite", "批量邀请"),
    "bulk_join_groups": ("allow_bulk_join_groups", "批量加群"),
    "group_engagement": ("allow_group_engagement", "AI 群互动"),
    "nurture": ("allow_account_nurture", "账号养号"),
    "account_nurture": ("allow_account_nurture", "账号养号"),
}


async def check_task_category_quota(category: str, quota: dict | None = None) -> dict | None:
    rule = TASK_CATEGORY_LICENSE_RULES.get(str(category or "").strip())
    if not rule:
        return None
    quota = quota or await fetch_license_quota()
    quota_key, label = rule
    if not bool(quota.get(quota_key, True)):
        return await _quota_violation(f"当前套餐未开放{label}任务，请启用该功能或升级套餐。")
    return None


def _unique_feature_targets(payload: dict) -> set[str]:
    raw_targets = payload.get("targets") or []
    if not raw_targets:
        raw_targets = [{"group_link": link} for link in payload.get("group_links") or []]
    targets: set[str] = set()
    for item in raw_targets:
        if not isinstance(item, dict):
            continue
        resource_id = int(item.get("tg_resource_id") or item.get("resource_id") or 0)
        link = _normalize_group_link(str(item.get("group_link") or item.get("link") or ""))
        if resource_id > 0:
            targets.add(f"resource:{resource_id}")
        elif link:
            targets.add(f"link:{link}")
    return targets


async def check_bulk_join_groups_quota(payload: dict, quota: dict | None = None) -> dict | None:
    quota = quota or await fetch_license_quota()
    target_total = len(_unique_feature_targets(payload))
    target_limit = license_state.quota_value(quota, "max_bulk_join_groups_per_task", 0)
    if target_limit > 0 and target_total > target_limit:
        return await _quota_violation(f"当前套餐的批量加群任务最多包含 {target_limit} 个目标群，请减少目标群或升级套餐。")
    accounts_per_group = max(1, int(payload.get("target_accounts_per_group") or 1))
    accounts_limit = license_state.quota_value(quota, "max_bulk_join_accounts_per_group", 0)
    if accounts_limit > 0 and accounts_per_group > accounts_limit:
        return await _quota_violation(f"当前套餐每个群最多加入 {accounts_limit} 个账号，请调整配置或升级套餐。")
    concurrent = max(1, int(payload.get("max_concurrent_accounts") or 1))
    concurrent_limit = license_state.quota_value(quota, "max_bulk_join_concurrent_accounts", 0)
    if concurrent_limit > 0 and concurrent > concurrent_limit:
        return await _quota_violation(f"当前套餐的批量加群最多同时执行 {concurrent_limit} 个账号，请调整并发数或升级套餐。")
    return None


async def check_group_engagement_quota(
    config: dict,
    target_total: int,
    *,
    task_id: int | None = None,
    quota: dict | None = None,
) -> dict | None:
    quota = quota or await fetch_license_quota()
    per_task_limit = license_state.quota_value(quota, "max_group_engagement_targets_per_task", 0)
    if per_task_limit > 0 and target_total > per_task_limit:
        return await _quota_violation(f"当前套餐的 AI 群互动任务最多监听 {per_task_limit} 个群，请减少目标群或升级套餐。")
    if bool(config.get("auto_send_enabled")) and not bool(quota.get("allow_group_engagement_auto_send", False)):
        return await _quota_violation("当前套餐不支持 AI 群互动自动发送，请改为人工审核或升级套餐。")
    if bool(config.get("proactive_enabled")) and not bool(quota.get("allow_group_engagement_proactive", False)):
        return await _quota_violation("当前套餐不支持 AI 主动群互动，请关闭主动互动或升级套餐。")
    total_limit = license_state.quota_value(quota, "max_group_engagement_targets_total", 0)
    if total_limit > 0:
        where = "" if task_id is None else " WHERE task_id != ?"
        params: tuple = () if task_id is None else (int(task_id),)
        async with aiosqlite.connect(DB_PATH) as db:
            existing = await _count_table_rows(db, "group_engagement_targets", where.removeprefix(" WHERE "), params)
        if existing + target_total > total_limit:
            return await _quota_violation(f"当前套餐最多监听 {total_limit} 个 AI 群互动目标，现有任务与本次配置合计已超限。")
    return None


async def _check_task_feature_quota(task_id: int, quota: dict) -> dict | None:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT category FROM tasks WHERE id = ?", (int(task_id),))
        task = await cursor.fetchone()
        await cursor.close()
        if not task:
            return {"ok": False, "message": "任务不存在"}
        category = str(task["category"] or "")
        category_block = await check_task_category_quota(category, quota)
        if category_block:
            return category_block
        if category == "bulk_join_groups":
            cursor = await db.execute(
                "SELECT target_accounts_per_group, max_concurrent_accounts FROM bulk_join_group_task_configs WHERE task_id = ?",
                (int(task_id),),
            )
            config = await cursor.fetchone()
            await cursor.close()
            cursor = await db.execute("SELECT COUNT(*) FROM bulk_join_group_targets WHERE task_id = ?", (int(task_id),))
            count_row = await cursor.fetchone()
            await cursor.close()
            payload = {
                "targets": [{"resource_id": index + 1} for index in range(int(count_row[0] or 0) if count_row else 0)],
                "target_accounts_per_group": int(config["target_accounts_per_group"] or 1) if config else 1,
                "max_concurrent_accounts": int(config["max_concurrent_accounts"] or 1) if config else 1,
            }
            return await check_bulk_join_groups_quota(payload, quota)
        if category == "group_engagement":
            cursor = await db.execute(
                "SELECT auto_send_enabled, proactive_enabled FROM group_engagement_task_configs WHERE task_id = ?",
                (int(task_id),),
            )
            config_row = await cursor.fetchone()
            await cursor.close()
            cursor = await db.execute("SELECT COUNT(*) FROM group_engagement_targets WHERE task_id = ?", (int(task_id),))
            count_row = await cursor.fetchone()
            await cursor.close()
            config = {
                "auto_send_enabled": bool(config_row["auto_send_enabled"]) if config_row else False,
                "proactive_enabled": bool(config_row["proactive_enabled"]) if config_row else False,
            }
            return await check_group_engagement_quota(
                config,
                int(count_row[0] or 0) if count_row else 0,
                task_id=int(task_id),
                quota=quota,
            )
    return None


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
    if task_id is not None:
        feature_block = await _check_task_feature_quota(int(task_id), quota)
        if feature_block:
            return feature_block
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


def _decode_task_account_ids(value: object) -> list[int]:
    try:
        raw_items = json.loads(str(value or "[]"))
    except (TypeError, ValueError, json.JSONDecodeError):
        raw_items = []
    account_ids: list[int] = []
    for item in raw_items:
        try:
            account_id = int(item or 0)
        except (TypeError, ValueError):
            continue
        if account_id > 0:
            account_ids.append(account_id)
    return account_ids


def _normalize_session_path_for_compare(value: str) -> str:
    raw = str(value or "").strip()
    if not raw:
        return ""
    try:
        return str(Path(raw).expanduser().resolve()).lower()
    except Exception:
        return raw.lower()


async def _fetch_task_runtime_account_ids(db: aiosqlite.Connection, task_id: int) -> tuple[dict | None, set[int]]:
    cursor = await db.execute("SELECT id, name, category, account_ids FROM tasks WHERE id = ?", (task_id,))
    row = await cursor.fetchone()
    await cursor.close()
    if not row:
        return None, set()
    task = dict(row)
    account_ids = set(_decode_task_account_ids(task.get("account_ids")))
    if str(task.get("category") or "") == "bulk_invite":
        cursor = await db.execute("SELECT creator_account_id FROM bulk_invite_task_configs WHERE task_id = ?", (task_id,))
        config_row = await cursor.fetchone()
        await cursor.close()
        if config_row:
            try:
                creator_account_id = int(config_row["creator_account_id"] if hasattr(config_row, "keys") else config_row[0] or 0)
            except (TypeError, ValueError):
                creator_account_id = 0
            if creator_account_id > 0:
                account_ids.add(creator_account_id)
    return task, account_ids


async def check_task_account_runtime_conflicts(task_id: int) -> dict | None:
    """Reject task startup when selected accounts violate runtime account principles."""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        current_task, current_account_ids = await _fetch_task_runtime_account_ids(db, int(task_id))
        if not current_task:
            return {"ok": False, "status": "missing_task", "message": "任务不存在"}
        if not current_account_ids:
            return None

        placeholders = ",".join("?" for _ in current_account_ids)
        cursor = await db.execute(
            f"SELECT id, phone, session_path FROM accounts WHERE id IN ({placeholders})",
            tuple(sorted(current_account_ids)),
        )
        account_rows = await cursor.fetchall()
        await cursor.close()
        accounts_by_id = {int(row["id"]): dict(row) for row in account_rows}

        selected_paths = sorted({_normalize_session_path_for_compare(row["session_path"]) for row in account_rows if _normalize_session_path_for_compare(row["session_path"])})
        duplicate_session_conflicts: list[dict] = []
        if selected_paths:
            cursor = await db.execute("SELECT id, phone, session_path FROM accounts WHERE TRIM(COALESCE(session_path, '')) != ''")
            duplicate_rows = await cursor.fetchall()
            await cursor.close()
            rows_by_path: dict[str, list[dict]] = {}
            for row in duplicate_rows:
                normalized_path = _normalize_session_path_for_compare(row["session_path"])
                if normalized_path:
                    rows_by_path.setdefault(normalized_path, []).append(dict(row))
            for normalized_path, rows in rows_by_path.items():
                if len(rows) <= 1:
                    continue
                involved_ids = [int(row["id"] or 0) for row in rows]
                if not any(account_id in current_account_ids for account_id in involved_ids):
                    continue
                duplicate_session_conflicts.append({
                    "session_path": rows[0].get("session_path") or normalized_path,
                    "accounts": [{"account_id": int(row["id"] or 0), "phone": str(row["phone"] or "")} for row in rows],
                })
        if duplicate_session_conflicts:
            return {
                "ok": False,
                "status": "duplicate_session_path",
                "message": "发现多个账号使用同一个 Session 文件，请先修正后再启动任务",
                "conflicts": duplicate_session_conflicts,
            }

        cursor = await db.execute(
            "SELECT id, name, category, account_ids FROM tasks WHERE status = 'running' AND id != ?",
            (int(task_id),),
        )
        running_tasks = [dict(row) for row in await cursor.fetchall()]
        await cursor.close()
        if not running_tasks:
            return None

        running_task_ids = [int(row["id"] or 0) for row in running_tasks]
        bulk_creators: dict[int, int] = {}
        if running_task_ids:
            task_placeholders = ",".join("?" for _ in running_task_ids)
            cursor = await db.execute(
                f"SELECT task_id, creator_account_id FROM bulk_invite_task_configs WHERE task_id IN ({task_placeholders})",
                tuple(running_task_ids),
            )
            for row in await cursor.fetchall():
                bulk_creators[int(row["task_id"] or 0)] = int(row["creator_account_id"] or 0)
            await cursor.close()

        conflicts: list[dict] = []
        for task in running_tasks:
            other_task_id = int(task.get("id") or 0)
            other_account_ids = set(_decode_task_account_ids(task.get("account_ids")))
            creator_account_id = bulk_creators.get(other_task_id, 0)
            if creator_account_id > 0:
                other_account_ids.add(creator_account_id)
            for account_id in sorted(current_account_ids.intersection(other_account_ids)):
                account = accounts_by_id.get(account_id) or {}
                conflicts.append({
                    "account_id": account_id,
                    "phone": str(account.get("phone") or ""),
                    "task_id": other_task_id,
                    "task_name": str(task.get("name") or other_task_id),
                    "category": str(task.get("category") or ""),
                })
        if not conflicts:
            return None
        preview = ", ".join(str(item["account_id"]) for item in conflicts[:10])
        suffix = "..." if len(conflicts) > 10 else ""
        return {
            "ok": False,
            "status": "account_task_conflict",
            "message": f"发现 {len(conflicts)} 个账号已在其它运行中任务里使用：{preview}{suffix}，请先停止对应任务后再启动当前任务",
            "conflicts": conflicts,
        }


async def check_task_payload(payload: dict) -> dict | None:
    """校验任务保存时的群数 / 关键词数。"""
    quota = await fetch_license_quota()
    category_block = await check_task_category_quota(str(payload.get("category") or ""), quota)
    if category_block:
        return category_block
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


# ============================================================================
# Asset Group Message Task Functions
# ============================================================================


ASSET_GROUP_MESSAGE_ALLOWED_STATUSES = {"active", "can_send", "joined", "unknown"}


def _normalize_asset_group_message_config_payload(payload: dict) -> dict:
    raw = payload.get("asset_group_message_config") or {}
    if not isinstance(raw, dict):
        raw = {}
    mode = _enum_text(raw.get("execution_mode"), {"goal", "one_pass"}, "goal")
    if mode == "one_pass":
        raw = {**raw, "end_condition": "per_group_complete", "per_group_send_limit": 1, "unlimited_per_group": False}
    unlimited_per_group = _bool_int(raw.get("unlimited_per_group"), False)
    per_group_send_limit = _bounded_int(raw.get("per_group_send_limit"), 1, 0)
    if per_group_send_limit == 0:
        unlimited_per_group = 1
    elif unlimited_per_group:
        per_group_send_limit = 0
    return {
        "account_group_ids": _bulk_join_normalized_ids(raw.get("account_group_ids") or payload.get("account_group_ids") or []),
        "target_statuses": [str(item).strip() for item in (raw.get("target_statuses") or []) if str(item).strip()],
        "exclude_unsendable": bool(_bool_int(raw.get("exclude_unsendable"))),
        "tag_ids": _bulk_join_normalized_ids(raw.get("tag_ids") or []),
        "min_member_count": _bounded_int(raw.get("min_member_count"), 0, 0),
        "max_member_count": _bounded_int(raw.get("max_member_count"), 0, 0),
        "synced_within_days": _bounded_int(raw.get("synced_within_days"), 0, 0),
        "batch_size": _bounded_int(raw.get("batch_size"), 10, 1, 1000),
        "batch_interval_seconds": _bounded_int(raw.get("batch_interval_seconds"), 60, 1),
        "total_success_target": _bounded_int(raw.get("total_success_target"), 100, 1),
        "per_group_send_limit": per_group_send_limit,
        "unlimited_per_group": unlimited_per_group,
        "repeat_interval_seconds": _bounded_int(raw.get("repeat_interval_seconds"), 3600, 1),
        "account_interval_seconds": _bounded_int(raw.get("account_interval_seconds"), 60, 1),
        "delivery_check_delay_seconds": _bounded_int(raw.get("delivery_check_delay_seconds"), 5, 1, 3600),
        "per_account_send_limit": _bounded_int(raw.get("per_account_send_limit"), 0, 0),
        "end_condition": _enum_text(raw.get("end_condition"), {"success_total", "per_group_complete"}, "success_total"),
        "execution_mode": mode,
        "group_list_id": _bounded_int(raw.get("group_list_id"), 0, 0) or None,
        "recurring_target_strategy": _enum_text(raw.get("recurring_target_strategy"), {"repeat_interval", "prefer_unseen"}, "repeat_interval"),
        "speed_profile": _enum_text(raw.get("speed_profile"), {"safe", "balanced", "fast", "custom"}, "custom"),
        "network_failure_strategy": _enum_text(raw.get("network_failure_strategy"), {"rotate_known_healthy", "cooldown"}, "rotate_known_healthy"),
        "network_switch_limit": _bounded_int(raw.get("network_switch_limit"), 3, 1, 10),
        "network_health_max_age_minutes": _bounded_int(raw.get("network_health_max_age_minutes"), 1440, 5, 10080),
        "transient_retry_limit": _bounded_int(raw.get("transient_retry_limit"), 3, 1, 10),
    }


def _decode_asset_group_message_config_row(row: dict | None) -> dict:
    defaults = _normalize_asset_group_message_config_payload({"asset_group_message_config": {}})
    if not row:
        item = defaults
    else:
        item = {**defaults, **{key: value for key, value in dict(row).items() if value is not None}}
        item["account_group_ids"] = _json_load_list(item.get("account_group_ids"))
        item["target_statuses"] = _json_load_list(item.get("target_statuses"))
        item["exclude_unsendable"] = bool(item["exclude_unsendable"])
        item["tag_ids"] = _json_load_list(item.get("tag_ids"))
        item["unlimited_per_group"] = bool(item.get("unlimited_per_group"))
        if item.get("target_scope") is not None:
            item["target_scope"] = _json_load_list(item["target_scope"])
    return item


async def _upsert_asset_group_message_config(db: aiosqlite.Connection, task_id: int, payload: dict) -> None:
    config = _normalize_asset_group_message_config_payload(payload)
    await db.execute(
        """
        INSERT INTO asset_group_message_task_configs(
            task_id, account_group_ids, target_statuses, tag_ids, min_member_count, max_member_count, synced_within_days,
            batch_size, batch_interval_seconds, total_success_target, per_group_send_limit, unlimited_per_group,
            repeat_interval_seconds, account_interval_seconds, delivery_check_delay_seconds, per_account_send_limit, end_condition, recurring_target_strategy,
            speed_profile, network_failure_strategy, network_switch_limit, network_health_max_age_minutes, transient_retry_limit, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
        ON CONFLICT(task_id) DO UPDATE SET
            account_group_ids = excluded.account_group_ids,
            target_statuses = excluded.target_statuses,
            tag_ids = excluded.tag_ids,
            min_member_count = excluded.min_member_count,
            max_member_count = excluded.max_member_count,
            synced_within_days = excluded.synced_within_days,
            batch_size = excluded.batch_size,
            batch_interval_seconds = excluded.batch_interval_seconds,
            total_success_target = excluded.total_success_target,
            per_group_send_limit = excluded.per_group_send_limit,
            unlimited_per_group = excluded.unlimited_per_group,
            repeat_interval_seconds = excluded.repeat_interval_seconds,
            account_interval_seconds = excluded.account_interval_seconds,
            delivery_check_delay_seconds = excluded.delivery_check_delay_seconds,
            per_account_send_limit = excluded.per_account_send_limit,
            end_condition = excluded.end_condition,
            recurring_target_strategy = excluded.recurring_target_strategy,
            speed_profile = excluded.speed_profile,
            network_failure_strategy = excluded.network_failure_strategy,
            network_switch_limit = excluded.network_switch_limit,
            network_health_max_age_minutes = excluded.network_health_max_age_minutes,
            transient_retry_limit = excluded.transient_retry_limit,
            updated_at = CURRENT_TIMESTAMP
        """,
        (
            task_id,
            json.dumps(config["account_group_ids"], ensure_ascii=True),
            json.dumps(config["target_statuses"], ensure_ascii=True),
            json.dumps(config["tag_ids"], ensure_ascii=True),
            config["min_member_count"],
            config["max_member_count"],
            config["synced_within_days"],
            config["batch_size"],
            config["batch_interval_seconds"],
            config["total_success_target"],
            config["per_group_send_limit"],
            config["unlimited_per_group"],
            config["repeat_interval_seconds"],
            config["account_interval_seconds"],
            config["delivery_check_delay_seconds"],
            config["per_account_send_limit"],
            config["end_condition"],
            config["recurring_target_strategy"],
            config["speed_profile"],
            config["network_failure_strategy"],
            config["network_switch_limit"],
            config["network_health_max_age_minutes"],
            config["transient_retry_limit"],
        ),
    )
    await db.execute(
        "UPDATE asset_group_message_task_configs SET execution_mode=?,group_list_id=?,exclude_unsendable=? WHERE task_id=?",
        (config["execution_mode"], config["group_list_id"], config["exclude_unsendable"], task_id),
    )


async def fetch_asset_group_message_config(task_id: int) -> dict | None:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            """
            SELECT c.*, t.id, t.name, t.status, t.description, t.group_links, t.account_ids
            FROM tasks t
            LEFT JOIN asset_group_message_task_configs c ON c.task_id = t.id
            WHERE t.id = ? AND t.category = 'asset_group_message'
            """,
            (task_id,),
        )
        row = await cursor.fetchone()
        await cursor.close()
    if not row:
        return None
    item = _decode_asset_group_message_config_row(dict(row))
    item["id"] = task_id
    item["name"] = str(row["name"] or "")
    item["status"] = str(row["status"] or "")
    item["description"] = str(row["description"] or "")
    return item


async def _fetch_asset_group_message_configs(db: aiosqlite.Connection, task_ids: list[int]) -> dict[int, dict]:
    if not task_ids:
        return {}
    placeholders = ",".join("?" for _ in task_ids)
    cursor = await db.execute(f"SELECT * FROM asset_group_message_task_configs WHERE task_id IN ({placeholders})", task_ids)
    rows = await cursor.fetchall()
    await cursor.close()
    return {int(row["task_id"]): _decode_asset_group_message_config_row(dict(row)) for row in rows}


async def _fetch_asset_group_message_stats(db: aiosqlite.Connection, task_ids: list[int]) -> dict[int, dict]:
    if not task_ids:
        return {}
    placeholders = ",".join("?" for _ in task_ids)
    
    # Fetch target group count from targets table
    cursor = await db.execute(
        f"""
        SELECT task_id,
               COUNT(*) AS target_group_count,
               SUM(send_count) AS period_success_count,
               SUM(CASE WHEN status = 'completed' THEN 1 ELSE 0 END) AS completed_group_count,
               SUM(CASE WHEN status = 'blocked' THEN 1 ELSE 0 END) AS blocked_group_count,
               SUM(CASE WHEN status = 'cooling' THEN 1 ELSE 0 END) AS cooling_group_count
        FROM asset_group_message_targets
        WHERE task_id IN ({placeholders})
        GROUP BY task_id
        """,
        task_ids,
    )
    target_rows = await cursor.fetchall()
    await cursor.close()
    
    # Fetch send statistics from records table (source of truth)
    cursor = await db.execute(
        f"""
        SELECT task_id,
               SUM(CASE WHEN status = 'sent' THEN 1 ELSE 0 END) AS send_success_count,
               SUM(CASE WHEN status = 'failed' THEN 1 ELSE 0 END) AS send_failed_count,
               SUM(CASE WHEN status = 'skipped' THEN 1 ELSE 0 END) AS send_skipped_count,
               SUM(CASE WHEN status = 'pending' THEN 1 ELSE 0 END) AS pending_count
        FROM group_message_send_records
        WHERE task_id IN ({placeholders})
        GROUP BY task_id
        """,
        task_ids,
    )
    record_rows = await cursor.fetchall()
    await cursor.close()
    
    # Merge results
    result = {}
    for row in target_rows:
        task_id = int(row["task_id"])
        result[task_id] = {
            "target_group_count": row["target_group_count"],
            "period_success_count": row["period_success_count"] or 0,
            "completed_group_count": row["completed_group_count"] or 0,
            "blocked_group_count": row["blocked_group_count"] or 0,
            "cooling_group_count": row["cooling_group_count"] or 0,
            "send_success_count": 0,
            "send_failed_count": 0,
            "send_skipped_count": 0,
            "pending_count": 0,
        }
    
    for row in record_rows:
        task_id = int(row["task_id"])
        if task_id not in result:
            result[task_id] = {"target_group_count": 0}
        result[task_id]["send_success_count"] = row["send_success_count"] or 0
        result[task_id]["send_failed_count"] = row["send_failed_count"] or 0
        result[task_id]["send_skipped_count"] = row["send_skipped_count"] or 0
        result[task_id]["pending_count"] = row["pending_count"] or 0
    
    return result


async def preview_asset_group_message_targets(payload: dict) -> dict:
    config = _normalize_asset_group_message_config_payload(payload)
    # Group-wide exclusions can be undone in the dialog. A known personal
    # restriction is never a candidate, even with that optional filter off.
    config["exclude_unsendable"] = False
    restricted_groups = []
    extra = {}
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        account_ids = await _bulk_join_expand_account_pool(db, config["account_group_ids"], [])
        if payload.get("source_result_task_id"):
            config["target_scope"] = await _confirmed_asset_scope(db, payload)
        targets = await _collect_asset_group_message_targets(db, account_ids, config, restricted_groups)
        if config.get("target_scope") is not None:
            extra["unmatched"] = len(config["target_scope"]) - len(targets)
        elif config.get("group_list_id"):
            extra["list_count"] = len(await lists.members(db, config["group_list_id"]))
            extra["unmatched"] = extra["list_count"] - len(targets)
    candidates = {a for t in targets for a in t["candidate_account_ids"]}
    return {"ok": True, "items": targets, "total": len(targets), "account_count": len(candidates),
            "restricted_groups": restricted_groups, **extra}


def _asset_send_exclusion_reason(resource: dict, policies: list[dict]) -> str:
    """Only group-wide evidence. A missing probe and an individual mute are not group bans."""
    availability = resource.get("availability")
    if _normalize_tg_resource_kind(resource.get("kind")) == "channel" or availability == "read_only":
        return "只读群或频道"
    if availability in {"invalid", "not_found"}:
        return "群链接失效" if availability == "invalid" else "群组不存在"
    if availability == "paid_only":
        return "发言需付费"
    # Older send failures wrote 'muted' for both individual and group restrictions.
    # Do not use can_send_messages=0 alone either: it is also the schema default.
    if availability == "muted" and (resource.get("group_mute_confirmed") or re.search(
        r"\[自动标记[:：]\s*(?:该群默认禁止成员发言|全员禁言|仅管理员可发言)(?:[，。]|\])",
        str(resource.get("note") or ""),
    )):
        return "群默认禁止成员发言"
    for policy in policies:
        if policy.get("account_id") or policy.get("rule_key") not in {"group.read_only", "group.paid"}:
            continue
        automatic = policy.get("origin") == "auto"
        if automatic and (availability == "can_send" or resource.get("can_send_messages") == 1):
            if str(resource.get("last_checked_at") or "") >= str(policy.get("updated_at") or ""):
                continue
        reason = "全员禁言或只读" if policy["rule_key"] == "group.read_only" else "发言需付费"
        return ("历史记录显示" if automatic else "人工标记为") + reason
    return ""


async def _annotate_asset_send_restrictions(db: aiosqlite.Connection, targets: list[dict]) -> None:
    ids = sorted({int(t["tg_resource_id"]) for t in targets if t.get("tg_resource_id")})
    policies = await _fetch_active_manual_policies_by_resource_ids(db, ids)
    resources = {}
    for offset in range(0, len(ids), 500):
        chunk = ids[offset:offset + 500]
        placeholders = ",".join("?" for _ in chunk)
        async with db.execute(
            f"""SELECT id,tg_chat_id,kind,availability,can_send_messages,last_checked_at,group_mute_confirmed,
                       CASE WHEN availability='muted' THEN note ELSE '' END AS note
                FROM tg_resources WHERE id IN ({placeholders})""", chunk,
        ) as cursor:
            resources.update((row["id"], dict(row)) for row in await cursor.fetchall())
    for target in targets:
        rid = target.get("tg_resource_id")
        resource = resources.get(rid, {})
        target["manual_policies"] = policies.get(rid, [])
        target["availability"] = resource.get("availability") or "unknown"
        group_id = str(target.get("tg_chat_id") or "")
        if group_id and resource.get("tg_chat_id") and group_id != str(resource["tg_chat_id"]):
            target["send_exclusion_reason"] = ""
        else:
            target["send_exclusion_reason"] = _asset_send_exclusion_reason(resource, target["manual_policies"])


async def _collect_asset_group_message_targets(
    db: aiosqlite.Connection, account_ids: list[int], config: dict, restricted_groups: list[dict] | None = None,
) -> list[dict]:
    targets = await _collect_joined_group_targets(db, account_ids, config, require_same_chat=True)
    notices = await memberships.filter_candidates(db, targets, account_ids)
    if restricted_groups is not None:
        restricted_groups.extend(notices)
    return [t for t in targets if t["candidate_account_ids"]]


async def _collect_joined_group_targets(
    db: aiosqlite.Connection, account_ids: list[int], config: dict, *, require_same_chat: bool = False,
) -> list[dict]:
    if not account_ids:
        return []
    placeholders = ",".join("?" for _ in account_ids)
    where = ["g.account_id IN (" + placeholders + ")", "g.status = 'active'"]
    params: list[object] = list(account_ids)
    statuses = [str(item) for item in config.get("target_statuses") or [] if str(item)]
    if statuses:
        availability_statuses = [item for item in statuses if item != "can_send"]
        status_parts: list[str] = []
        if availability_statuses:
            status_placeholders = ",".join("?" for _ in availability_statuses)
            status_parts.append(f"COALESCE(r.availability, 'unknown') IN ({status_placeholders})")
            params.extend(availability_statuses)
        if "can_send" in statuses:
            status_parts.append("COALESCE(r.can_send_messages, 0) = 1")
        if status_parts:
            where.append("(" + " OR ".join(status_parts) + ")")
    min_members = int(config.get("min_member_count") or 0)
    max_members = int(config.get("max_member_count") or 0)
    if min_members > 0:
        where.append("COALESCE(NULLIF(r.member_count, 0), g.member_count, 0) >= ?")
        params.append(min_members)
    if max_members > 0:
        where.append("COALESCE(NULLIF(r.member_count, 0), g.member_count, 0) <= ?")
        params.append(max_members)
    synced_days = int(config.get("synced_within_days") or 0)
    if synced_days > 0:
        where.append("g.synced_at >= datetime('now', ?)")
        params.append(f"-{synced_days} days")
    tag_ids: list[int] = []
    for item in config.get("tag_ids") or []:
        try:
            tag_id = int(item)
        except (TypeError, ValueError):
            continue
        if tag_id > 0:
            tag_ids.append(tag_id)
    if tag_ids:
        tag_placeholders = ",".join("?" for _ in tag_ids)
        where.append(f"EXISTS (SELECT 1 FROM tg_resource_tag_links rtl WHERE rtl.resource_id = r.id AND rtl.tag_id IN ({tag_placeholders}))")
        params.extend(tag_ids)
    cursor = await db.execute(
        f"""
        SELECT g.account_id, r.id AS resolved_resource_id, g.tg_chat_id, g.title AS asset_title, g.link AS asset_link,
               g.member_count AS asset_member_count, g.synced_at,
               r.link AS resource_link, r.display_link, r.title AS resource_title, r.member_count AS resource_member_count,
               r.availability, r.can_send_messages
        FROM account_joined_groups g
        LEFT JOIN tg_resources r ON (g.tg_resource_id IS NOT NULL AND r.id = g.tg_resource_id)
            OR (g.tg_resource_id IS NULL AND g.tg_chat_id <> '' AND r.tg_chat_id = g.tg_chat_id)
        WHERE {' AND '.join(where)}
        ORDER BY COALESCE(r.member_count, g.member_count, 0) DESC, g.id ASC
        """,
        params,
    )
    rows = await cursor.fetchall()
    await cursor.close()
    grouped: dict[str, dict] = {}
    for row in rows:
        link = str(row["resource_link"] or row["asset_link"] or "").strip()
        if not link:
            link = f"tg://chat/{row['tg_chat_id']}"
        normalized_link = _normalize_group_link(link) or link
        resolved_resource_id = int(row["resolved_resource_id"] or 0) or None
        item = grouped.setdefault(
            normalized_link,
            {
                "tg_resource_id": resolved_resource_id,
                "group_link": normalized_link,
                "display_link": str(row["display_link"] or link),
                "group_name": str(row["resource_title"] or row["asset_title"] or normalized_link),
                "tg_chat_id": str(row["tg_chat_id"] or ""),
                "member_count": int(row["resource_member_count"] or row["asset_member_count"] or 0),
                "availability": str(row["availability"] or "unknown"),
                "candidate_account_ids": [],
                "resource_tags": [],
            },
        )
        if require_same_chat and memberships.chat_key(item["tg_chat_id"]) != memberships.chat_key(row["tg_chat_id"]):
            continue  # Never borrow a candidate from another chat that used the same link.
        account_id = int(row["account_id"] or 0)
        if account_id > 0 and account_id not in item["candidate_account_ids"]:
            item["candidate_account_ids"].append(account_id)

    tags_by_resource_id: dict[int, list[dict]] = {}
    resource_ids = sorted({int(item["tg_resource_id"]) for item in grouped.values() if item["tg_resource_id"]})
    for offset in range(0, len(resource_ids), 500):
        resource_id_chunk = resource_ids[offset:offset + 500]
        tag_placeholders = ",".join("?" for _ in resource_id_chunk)
        cursor = await db.execute(
            f"""
            SELECT tl.resource_id, c.id, c.name, c.color, c.is_system
            FROM tg_resource_tag_links tl
            JOIN tg_resource_categories c ON c.id = tl.tag_id
            WHERE tl.resource_id IN ({tag_placeholders})
            ORDER BY tl.resource_id ASC, c.is_system DESC, c.sort_order ASC, c.id ASC
            """,
            resource_id_chunk,
        )
        tag_rows = await cursor.fetchall()
        await cursor.close()
        for row in tag_rows:
            resource_id = int(row["resource_id"])
            tags_by_resource_id.setdefault(resource_id, []).append(
                {
                    "id": int(row["id"]),
                    "name": str(row["name"]),
                    "color": str(row["color"]),
                    "is_system": bool(row["is_system"]),
                }
            )
    for item in grouped.values():
        resource_id = item["tg_resource_id"]
        item["resource_tags"] = list(tags_by_resource_id.get(resource_id, [])) if resource_id else []
    targets = await lists.apply_scope(db, config, [item for item in grouped.values() if item["candidate_account_ids"]])
    await _annotate_asset_send_restrictions(db, targets)
    if config.get("exclude_unsendable"):
        targets = [item for item in targets if not item["send_exclusion_reason"]]
    return targets


def _has_selected_asset_group_links(payload: dict) -> bool:
    return isinstance(payload.get("selected_group_links"), list)


def _normalize_selected_asset_group_links(payload: dict) -> set[str]:
    selected: set[str] = set()
    for item in payload.get("selected_group_links") or []:
        normalized = _normalize_group_link(str(item or ""))
        if normalized:
            selected.add(normalized)
    return selected


async def _insert_asset_group_message_target_rows(db: aiosqlite.Connection, task_id: int, targets: list[dict]) -> None:
    for target in targets:
        candidates = [int(item) for item in target.get("candidate_account_ids") or [] if int(item) > 0]
        primary = candidates[0] if candidates else None
        cursor = await db.execute(
            """
            INSERT INTO asset_group_message_targets(task_id, tg_resource_id, group_link, display_link, group_name, tg_chat_id, member_count, candidate_account_ids, primary_account_id, current_account_id, status)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending')
            """,
            (task_id, target.get("tg_resource_id"), target["group_link"], target["display_link"], target["group_name"], target["tg_chat_id"], target["member_count"], json.dumps(candidates, ensure_ascii=True), primary, primary),
        )
        target_id = int(cursor.lastrowid or 0)
        await cursor.close()
        await db.executemany(
            "INSERT OR IGNORE INTO asset_group_message_target_accounts(task_id, target_id, account_id) VALUES (?, ?, ?)",
            [(task_id, target_id, account_id) for account_id in candidates],
        )


async def _replace_asset_group_message_selected_target_snapshot(
    db: aiosqlite.Connection, task_id: int, targets: list[dict], *, exhausted: set[str] | None = None,
) -> int:
    selected_targets = {_normalize_group_link(t["group_link"]): t for t in targets}
    cursor = await db.execute("SELECT id, group_link FROM asset_group_message_targets WHERE task_id = ?", (task_id,))
    existing_rows = await cursor.fetchall()
    await cursor.close()
    existing_by_link = {
        _normalize_group_link(str(row["group_link"] or "")): int(row["id"] or 0)
        for row in existing_rows
    }

    removed_links = set(existing_by_link) - set(selected_targets)
    for link in removed_links:
        row_id = existing_by_link.get(link)
        if row_id:
            await db.execute("DELETE FROM asset_group_message_target_accounts WHERE task_id = ? AND target_id = ?", (task_id, row_id))
            if exhausted and link in exhausted:
                # A resumed period still needs its real success/skip counters.
                # An empty candidate list keeps this history out of bindings.
                kept = await db.execute("""UPDATE asset_group_message_targets
                    SET candidate_account_ids='[]',primary_account_id=NULL,current_account_id=NULL,
                        status=CASE WHEN status='completed' THEN status ELSE 'blocked' END,
                        blocked_reason=CASE WHEN status IN ('completed','blocked') THEN blocked_reason
                            ELSE '群内候选账号均受限，请核实权限或补充可用账号' END,
                        next_send_at=NULL,updated_at=CURRENT_TIMESTAMP
                    WHERE id=? AND (send_count+failed_count+skipped_count>0 OR status IN ('completed','blocked'))""", (row_id,))
                if kept.rowcount:
                    continue
            await db.execute("DELETE FROM asset_group_message_targets WHERE id = ?", (row_id,))

    for link, target in selected_targets.items():
        candidates = [int(item) for item in target.get("candidate_account_ids") or [] if int(item) > 0]
        primary = candidates[0] if candidates else None
        row_id = existing_by_link.get(link)
        if row_id:
            await db.execute(
                """
                UPDATE asset_group_message_targets
                SET tg_resource_id = ?, group_link = ?, display_link = ?, group_name = ?, tg_chat_id = ?, member_count = ?,
                    candidate_account_ids = ?, primary_account_id = ?, current_account_id = CASE
                        WHEN current_account_id IN (SELECT value FROM json_each(?)) THEN current_account_id ELSE ? END,
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
                """,
                (target.get("tg_resource_id"), target["group_link"], target["display_link"], target["group_name"], target["tg_chat_id"], target["member_count"], json.dumps(candidates, ensure_ascii=True), primary, json.dumps(candidates), primary, row_id),
            )
            await db.execute("DELETE FROM asset_group_message_target_accounts WHERE task_id = ? AND target_id = ? AND account_id NOT IN ({})".format(",".join("?" for _ in candidates) or "0"), [task_id, row_id, *candidates])
            await db.executemany(
                "INSERT OR IGNORE INTO asset_group_message_target_accounts(task_id, target_id, account_id) VALUES (?, ?, ?)",
                [(task_id, row_id, account_id) for account_id in candidates],
            )
        else:
            await _insert_asset_group_message_target_rows(db, task_id, [target])
    return len(selected_targets)


async def create_asset_group_message_task(payload: dict, next_status: str = "draft") -> dict:
    name = str(payload.get("name") or "").strip()
    if not name:
        return {"ok": False, "message": "任务名称为必填项"}
    license_block = await check_can_create_task()
    if license_block:
        return license_block
    category_block = await check_task_category_quota("asset_group_message")
    if category_block:
        return category_block
    config = _normalize_asset_group_message_config_payload(payload)
    delivery_error = _validate_group_message_delivery_config(_normalize_group_message_config_payload(payload))
    if delivery_error:
        return {"ok": False, "message": delivery_error}
    has_selected_links = _has_selected_asset_group_links(payload)
    selected_links = _normalize_selected_asset_group_links(payload)
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        account_ids = await _bulk_join_expand_account_pool(db, config["account_group_ids"], [])
        if not account_ids:
            return {"ok": False, "message": "请选择至少一个包含账号的账号组"}
        cursor = await db.execute(
            """
            INSERT INTO tasks(name, category, behavior_mode, description, group_links, account_ids, account_group_ids, status, created_at, updated_at)
            VALUES (?, 'asset_group_message', 'asset_group_message', ?, '[]', ?, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
            """,
            (name, str(payload.get("description") or "").strip(), json.dumps(account_ids, ensure_ascii=True), json.dumps(config["account_group_ids"], ensure_ascii=True), next_status),
        )
        task_id = int(cursor.lastrowid or 0)
        await cursor.close()
        await _upsert_asset_group_message_config(db, task_id, payload)
        await _upsert_group_message_config(db, task_id, payload)
        scope_error = await _save_asset_target_scope(db, task_id, config, account_ids, selected_links if has_selected_links else None, payload)
        if scope_error:
            return {"ok": False, "message": scope_error}
        await _append_event_log(db, level="info", event_type="asset_group_message_task_saved", message=f"批量群组信息任务已创建: {name}", details={"task_id": task_id, "accounts": len(account_ids), "status": next_status})
        await db.commit()
    return {"ok": True, "id": task_id}


async def update_asset_group_message_task(task_id: int, payload: dict, next_status: str = "draft") -> dict:
    name = str(payload.get("name") or "").strip()
    if not name:
        return {"ok": False, "message": "任务名称为必填项"}
    config = _normalize_asset_group_message_config_payload(payload)
    delivery_error = _validate_group_message_delivery_config(_normalize_group_message_config_payload(payload))
    if delivery_error:
        return {"ok": False, "message": delivery_error}
    has_selected_links = _has_selected_asset_group_links(payload)
    selected_links = _normalize_selected_asset_group_links(payload)
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT status FROM tasks WHERE id = ? AND category = 'asset_group_message'", (task_id,))
        row = await cursor.fetchone()
        await cursor.close()
        if not row:
            return {"ok": False, "message": "任务不存在"}
        if str(row[0] or "") == "running":
            return {"ok": False, "message": "运行中的任务不能编辑"}
        account_ids = await _bulk_join_expand_account_pool(db, config["account_group_ids"], [])
        if not account_ids:
            return {"ok": False, "message": "请选择至少一个包含账号的账号组"}
        await db.execute(
            "UPDATE tasks SET name = ?, description = ?, account_ids = ?, account_group_ids = ?, status = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (name, str(payload.get("description") or "").strip(), json.dumps(account_ids, ensure_ascii=True), json.dumps(config["account_group_ids"], ensure_ascii=True), next_status, task_id),
        )
        await _upsert_asset_group_message_config(db, task_id, payload)
        await _upsert_group_message_config(db, task_id, payload)
        scope_error = await _save_asset_target_scope(db, task_id, config, account_ids, selected_links if has_selected_links else None, payload)
        if scope_error:
            return {"ok": False, "message": scope_error}
        await db.commit()
    return {"ok": True, "updated": 1}


async def _confirmed_asset_scope(db, payload):
    allowed_links = set(payload.get("selected_group_links") or [])
    return [r for r in await lists.fetch_results(db, payload["source_result_task_id"])
            if r["outcome"] == "confirmed" and r["group_link"] in allowed_links]


async def _save_asset_target_scope(db, task_id, config, account_ids, selection, payload):
    """None means no explicit subset. [] is a persisted, non-runnable selection."""
    list_id = config.get("group_list_id")
    if payload.get("source_result_task_id"):
        config["target_scope"] = await _confirmed_asset_scope(db, payload)
        if not config["target_scope"] or list_id or len(config["target_scope"]) != len(selection or []):
            return "来源确认结果已变更，请重新加载目标群"
    if list_id and not await lists.rows(db, "SELECT id FROM asset_group_lists WHERE id=?", (list_id,)):
        return "目标名单不存在，请重新选择"
    previous = await lists.rows(db, "SELECT target_scope FROM asset_group_message_task_configs WHERE task_id=?", (task_id,))
    old_scope = previous[0]["target_scope"] if previous else None
    if payload.get("follow_entire_list") and not list_id:
        return "请选择有效名单，不能取消已有目标范围"
    unscoped = selection is None and not list_id and old_scope is None
    if unscoped and not config.get("exclude_unsendable"):
        return None
    if selection is None and old_scope is not None and not (list_id and payload.get("follow_entire_list")):
        config["target_scope"] = _json_load_list(old_scope)
    targets = await _collect_asset_group_message_targets(db, account_ids, config)
    if selection is not None:
        targets = [t for t in targets if _normalize_group_link(t["group_link"]) in selection]
    if old_scope:
        previous_ids = {g["group_link"]: g["tg_chat_id"] for g in _json_load_list(old_scope) if g.get("tg_chat_id")}
        if any(t["group_link"] in previous_ids and previous_ids[t["group_link"]] != t.get("tg_chat_id") for t in targets):
            return "同一群链接指向的群 ID 已变化，请核对目标并新建任务"
    if not targets and config.get("exclude_unsendable"):
        return "筛选后没有可用目标群，请调整筛选或重新加载"
    if list_id and not targets:
        return "名单与当前账号组没有可用交集，不能保存或启动"
    if selection and not targets:
        return "所选群已失效，请重新加载目标"
    if unscoped or (list_id and payload.get("follow_entire_list") and selection is None):
        scope = None
    else:
        scope = json.dumps(lists.unique_groups(targets), ensure_ascii=False)
    await db.execute("UPDATE asset_group_message_task_configs SET target_scope=? WHERE task_id=?", (scope, task_id))
    await _replace_asset_group_message_selected_target_snapshot(db, task_id, targets)
    return None


async def enforce_asset_target_scope(task_id: int) -> dict:
    config = await fetch_asset_group_message_config(task_id)
    if not config:
        return {"ok": False, "restricted": True, "message": "任务不存在"}
    scoped = lists.restricted(config) or config.get("exclude_unsendable")
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        await db.execute("BEGIN IMMEDIATE")
        if scoped:
            accounts = await _bulk_join_expand_account_pool(db, config["account_group_ids"], [])
            restricted_groups = []
            targets = await _collect_asset_group_message_targets(db, accounts, config, restricted_groups)
        else:
            # A legacy unscoped snapshot must only shrink on resume. Rebuilding
            # from the pool would silently add new groups to a running period.
            targets = await lists.rows(db, "SELECT * FROM asset_group_message_targets WHERE task_id=?", (task_id,))
            restricted_groups = await _filter_asset_snapshot(db, targets, config)
            if not restricted_groups:
                return {"ok": True, "restricted": False}
            targets = [t for t in targets if t["candidate_account_ids"]]
        if not targets:
            return {"ok": False, "restricted": True, "total": 0,
                    "message": "指定目标均不可用，请核实发言权限或补充可用账号后重新加载，不会扩大范围"}
        exhausted = {_normalize_group_link(t["group_link"]) for t in restricted_groups if not t["available_account_count"]}
        count = await _replace_asset_group_message_selected_target_snapshot(db, task_id, targets, exhausted=exhausted)
        await db.commit()
    return {"ok": count > 0, "restricted": True, "total": count}


async def _filter_asset_snapshot(db, targets, config):
    if not targets:
        return []
    pool = set(_json_load_list(config.get("account_ids")))
    if not pool:
        pool.update(await _bulk_join_expand_account_pool(db, config.get("account_group_ids") or [], []))
    for target in targets:
        target["candidate_account_ids"] = _json_load_list(target.get("candidate_account_ids"))
        pool.update(target["candidate_account_ids"])
    return await memberships.filter_candidates(db, targets, list(pool))


async def sync_asset_dynamic_lists(task_id: int, period_index: int) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        await db.execute("BEGIN IMMEDIATE")
        await lists.sync_dynamic(db, task_id, period_index)
        await lists.remember_restrictions(db, task_id, period_index)
        await db.commit()


async def refresh_asset_group_message_targets(task_id: int, period_index: int | None = None) -> dict:
    config = await fetch_asset_group_message_config(task_id)
    if not config:
        return {"ok": False, "message": "任务不存在"}
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        account_ids = await _bulk_join_expand_account_pool(db, config["account_group_ids"], [])
        targets = await _collect_asset_group_message_targets(db, account_ids, config)
        if not targets:
            return {"ok": False, "total": 0, "message": "没有可用目标，请核实发言权限或补充可用账号后重新加载"}
        if period_index is not None:
            await db.execute("UPDATE asset_group_message_task_configs SET current_period=? WHERE task_id=?", (period_index, task_id))
        await db.execute("DELETE FROM asset_group_message_target_accounts WHERE task_id = ?", (task_id,))
        await db.execute("DELETE FROM asset_group_message_targets WHERE task_id = ?", (task_id,))
        await _insert_asset_group_message_target_rows(db, task_id, targets)
        await db.commit()
    return {"ok": True, "total": len(targets), "account_count": len({a for t in targets for a in t["candidate_account_ids"]})}


async def fetch_asset_group_message_task_detail(task_id: int) -> dict:
    config = await fetch_asset_group_message_config(task_id)
    if not config:
        return {"ok": False, "message": "任务不存在"}
    group_message_config = await fetch_group_message_config(task_id)
    progress = await fetch_asset_group_message_progress(task_id)
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        results = await lists.fetch_results(db, task_id, config.get("current_period", 0), progress["targets"])
        await _annotate_asset_send_restrictions(db, progress["targets"])
    return {"ok": True, **config, "asset_group_message_config": config, "group_message_config": group_message_config,
            "targets": progress["targets"], "restricted_groups": progress["restricted_groups"], "group_results": results}


async def fetch_asset_group_message_progress(task_id: int) -> dict:
    config = await fetch_asset_group_message_config(task_id) or {}
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT status FROM tasks WHERE id = ?", (task_id,))
        task_row = await cursor.fetchone()
        await cursor.close()
        task_status = str(task_row["status"] or "") if task_row else ""
        cursor = await db.execute("SELECT * FROM asset_group_message_targets WHERE task_id = ? ORDER BY id ASC", (task_id,))
        targets = [dict(row) for row in await cursor.fetchall()]
        await cursor.close()
        restricted_groups = await _filter_asset_snapshot(db, targets, config)
    success = sum(int(item.get("send_count") or 0) for item in targets)
    failed = sum(int(item.get("failed_count") or 0) for item in targets)
    skipped = sum(int(item.get("skipped_count") or 0) for item in targets)
    pending = sum(1 for item in targets if str(item.get("status") or "") in {"pending", "running"})
    cooling = sum(1 for item in targets if str(item.get("status") or "") == "cooling")
    blocked = sum(1 for item in targets if str(item.get("status") or "") == "blocked")
    completed_groups = sum(1 for item in targets if str(item.get("status") or "") == "completed")
    unfinished = sum(1 for item in targets if str(item.get("status") or "") not in {"completed", "blocked"})
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            "SELECT COALESCE(SUM(CASE WHEN status = 'pending' THEN 1 ELSE 0 END), 0), COALESCE(SUM(network_switch_count), 0) FROM group_message_send_records WHERE task_id = ?",
            (task_id,),
        )
        row = await cursor.fetchone()
        await cursor.close()
    retry = int(row[0] or 0) if row else 0
    network_switch_count = int(row[1] or 0) if row else 0
    involved_accounts = set()
    for item in targets:
        involved_accounts.update(int(account_id) for account_id in item["candidate_account_ids"] if int(account_id) > 0)
    end_condition = str(config.get("end_condition") or "success_total")
    if end_condition == "per_group_complete":
        per_group_limit = max(1, int(config.get("per_group_send_limit") or 1))
        required_successes = len(targets) * per_group_limit
        goal_met = bool(targets) and all(int(item.get("send_count") or 0) >= per_group_limit for item in targets)
    else:
        required_successes = max(1, int(config.get("total_success_target") or 1))
        goal_met = success >= required_successes
    if task_status in {"failed", "stopped", "paused"}:
        outcome = task_status
    elif blocked:
        outcome = "partial"
    elif goal_met or task_status == "completed":
        outcome = "completed"
    else:
        outcome = "running"
    return {
        "ok": True,
        "total": len(targets),
        "success": success,
        "required_successes": required_successes,
        "missing_successes": max(0, required_successes - success),
        "goal_met": goal_met,
        "failed": failed,
        "skipped": skipped,
        "retry": retry,
        "pending": pending,
        "cooling": cooling,
        "blocked": blocked,
        "completed_groups": completed_groups,
        "involved_account_count": len(involved_accounts),
        "restricted_groups": restricted_groups,
        "network_switch_count": network_switch_count,
        "task_status": task_status,
        "unfinished": unfinished,
        "outcome": outcome,
        "targets": targets,
    }


async def reset_asset_group_message_runtime(task_id: int) -> dict:
    """Clear all execution results so an asset message task can start fresh."""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            "SELECT status FROM tasks WHERE id = ? AND category = 'asset_group_message'",
            (task_id,),
        )
        task_row = await cursor.fetchone()
        await cursor.close()
        if task_row is None:
            return {"ok": False, "message": "批量群组信息任务不存在"}
        if str(task_row["status"] or "").lower() == "running":
            return {"ok": False, "message": "任务运行中不能重置执行记录，请先停止任务"}

        target_cursor = await db.execute(
            "SELECT COUNT(*) FROM asset_group_message_targets WHERE task_id = ?",
            (task_id,),
        )
        reset_targets = int((await target_cursor.fetchone())[0] or 0)
        await target_cursor.close()
        record_cursor = await db.execute(
            "SELECT COUNT(*) FROM group_message_send_records WHERE task_id = ?",
            (task_id,),
        )
        await db.execute("UPDATE asset_group_message_task_configs SET current_period=0 WHERE task_id=?", (task_id,))
        deleted_records = int((await record_cursor.fetchone())[0] or 0)
        await record_cursor.close()

        await db.execute(
            """
            UPDATE asset_group_message_targets
            SET send_count = 0,
                failed_count = 0,
                skipped_count = 0,
                status = 'pending',
                next_send_at = NULL,
                last_sent_at = NULL,
                error_message = '',
                blocked_reason_code = '',
                blocked_reason = '',
                retry_count = 0,
                completed_at = NULL,
                current_account_id = primary_account_id,
                updated_at = CURRENT_TIMESTAMP
            WHERE task_id = ?
            """,
            (task_id,),
        )
        await db.execute(
            """
            UPDATE asset_group_message_target_accounts
            SET status = 'ready',
                retry_count = 0,
                next_retry_at = NULL,
                last_error_code = '',
                last_error_message = '',
                network_switch_count = 0,
                updated_at = CURRENT_TIMESTAMP
            WHERE task_id = ?
            """,
            (task_id,),
        )
        await db.execute("DELETE FROM group_message_delivery_checks WHERE task_id = ?", (task_id,))
        await db.execute("DELETE FROM group_message_send_records WHERE task_id = ?", (task_id,))
        await _append_event_log(
            db,
            level="warning",
            event_type="asset_group_message_task_runtime_reset",
            message=f"批量群组信息任务 {task_id} 已重置执行记录",
            details={"task_id": task_id, "reset_targets": reset_targets, "deleted_records": deleted_records},
        )
        await db.commit()
    return {"ok": True, "reset_targets": reset_targets, "deleted_records": deleted_records}


# ============================================================================
# AI Group Engagement Task Functions
# ============================================================================


def _normalize_group_engagement_config(payload: dict) -> dict:
    raw = payload.get("group_engagement_config") or {}
    if not isinstance(raw, dict):
        raw = {}
    return {
        "account_group_ids": _bulk_join_normalized_ids(raw.get("account_group_ids") or payload.get("account_group_ids") or []),
        "trigger_keywords": str(raw.get("trigger_keywords") or "").strip(),
        "detection_mode": _enum_text(raw.get("detection_mode"), {"hybrid", "keywords", "semantic"}, "hybrid"),
        "engagement_level": _enum_text(raw.get("engagement_level"), {"conservative", "balanced", "active"}, "balanced"),
        "active_window_start": str(raw.get("active_window_start") or "09:00")[:5],
        "active_window_end": str(raw.get("active_window_end") or "22:00")[:5],
        "analysis_interval_seconds": _bounded_int(raw.get("analysis_interval_seconds"), 300, 30, 86400),
        "group_cooldown_seconds": _bounded_int(raw.get("group_cooldown_seconds"), 900, 0, 86400),
        "daily_auto_reply_limit": _bounded_int(raw.get("daily_auto_reply_limit"), 6, 0, 1000),
        "daily_proactive_limit": _bounded_int(raw.get("daily_proactive_limit"), 6, 0, 100),
        "review_expiry_minutes": _bounded_int(raw.get("review_expiry_minutes"), 30, 1, 1440),
        "context_message_limit": _bounded_int(raw.get("context_message_limit"), 20, 5, 100),
        "allow_reply_reference": bool(raw.get("allow_reply_reference", False)),
        "allow_user_mention": bool(raw.get("allow_user_mention", False)),
        "mandatory_reply_on_mention_or_reply": bool(raw.get("mandatory_reply_on_mention_or_reply", False)),
        "proactive_enabled": bool(raw.get("proactive_enabled", False)),
        "auto_send_enabled": bool(raw.get("auto_send_enabled", False)),
        "auto_send_confidence_threshold": _bounded_int(raw.get("auto_send_confidence_threshold"), 85, 50, 100),
        "opportunity_retention_limit": _bounded_int(raw.get("opportunity_retention_limit"), 0, 0, 100000),
        "proactive_materials": str(raw.get("proactive_materials") or "").strip(),
        "ai_knowledge_base_source": _enum_text(raw.get("ai_knowledge_base_source"), {"default", "select", "custom"}, "default"),
        "ai_knowledge_base_id": _bounded_int(raw.get("ai_knowledge_base_id"), 0, 0) or None,
        "ai_knowledge_base": str(raw.get("ai_knowledge_base") or "").strip(),
        "dm_reply_mode": _enum_text(raw.get("dm_reply_mode"), {"manual", "ai"}, "manual"),
    }


def _decode_group_engagement_config(row: dict | None) -> dict:
    defaults = _normalize_group_engagement_config({})
    if not row:
        return defaults
    item = {**defaults, **{key: value for key, value in dict(row).items() if value is not None}}
    item["account_group_ids"] = _json_load_list(item.get("account_group_ids"))
    for key in ("allow_reply_reference", "allow_user_mention", "mandatory_reply_on_mention_or_reply", "proactive_enabled", "auto_send_enabled"):
        item[key] = bool(item.get(key))
    item["ai_knowledge_base_id"] = int(item.get("ai_knowledge_base_id") or 0) or None
    return item


AI_PERSONA_FIELDS = (
    "nickname", "gender", "age", "city", "occupation", "personality_tags",
    "speaking_style", "emoji_frequency", "reply_length",
    "background", "interests", "expertise_tags", "current_focus",
    "allow_product_mention", "lead_style", "lead_principles",
    "interaction_principles", "prohibited_behaviors", "special_restrictions",
)
AI_PERSONA_LIST_FIELDS = {"personality_tags", "interests", "expertise_tags", "prohibited_behaviors"}
AI_PERSONA_TEXT_FIELDS = set(AI_PERSONA_FIELDS) - AI_PERSONA_LIST_FIELDS - {"age", "allow_product_mention"}


def _clean_persona_list(value: object) -> list[str]:
    raw_items = _json_load_list(value) if isinstance(value, str) else value if isinstance(value, list) else []
    result: list[str] = []
    for raw in raw_items:
        item = str(raw or "").strip()[:80]
        if item and item not in result:
            result.append(item)
    return result[:30]


def _normalize_ai_persona_payload(payload: dict) -> dict:
    nickname = str(payload.get("nickname") or payload.get("assistant_name") or "").strip()
    speaking_style = str(payload.get("speaking_style") or payload.get("tone") or payload.get("identity_text") or "").strip()
    interaction_principles = str(payload.get("interaction_principles") or payload.get("response_rules") or payload.get("responsibilities") or "").strip()
    expertise_tags = _clean_persona_list(payload.get("expertise_tags"))
    if not expertise_tags and str(payload.get("expertise") or "").strip():
        expertise_tags = [str(payload.get("expertise") or "").strip()]
    prohibited_behaviors = _clean_persona_list(payload.get("prohibited_behaviors"))
    if not prohibited_behaviors and str(payload.get("prohibited_content") or "").strip():
        prohibited_behaviors = [str(payload.get("prohibited_content") or "").strip()]
    try:
        age = max(0, min(int(payload.get("age") or 0), 120))
    except (TypeError, ValueError):
        age = 0
    emoji_frequency = _enum_text(payload.get("emoji_frequency"), {"rarely", "occasionally", "normal", "often"}, "normal")
    reply_length = _enum_text(payload.get("reply_length"), {"short", "medium", "longer"}, "medium")
    lead_style = _enum_text(payload.get("lead_style"), {"never", "when_asked", "personal_experience", "natural_recommendation"}, "never")
    return {
        "nickname": nickname,
        "gender": str(payload.get("gender") or "").strip(),
        "age": age,
        "city": str(payload.get("city") or "").strip(),
        "occupation": str(payload.get("occupation") or "").strip(),
        "personality_tags": _clean_persona_list(payload.get("personality_tags")),
        "speaking_style": speaking_style,
        "emoji_frequency": emoji_frequency,
        "reply_length": reply_length,
        "background": str(payload.get("background") or payload.get("identity_text") or "").strip(),
        "interests": _clean_persona_list(payload.get("interests")),
        "expertise_tags": expertise_tags,
        "current_focus": str(payload.get("current_focus") or "").strip(),
        "allow_product_mention": bool(payload.get("allow_product_mention")),
        "lead_style": lead_style,
        "lead_principles": str(payload.get("lead_principles") or payload.get("allowed_cta") or "").strip(),
        "interaction_principles": interaction_principles,
        "prohibited_behaviors": prohibited_behaviors,
        "special_restrictions": str(payload.get("special_restrictions") or "").strip(),
    }


def _persona_db_value(field: str, value: object) -> object:
    if field in AI_PERSONA_LIST_FIELDS:
        return json.dumps(value if isinstance(value, list) else [], ensure_ascii=False)
    if field == "allow_product_mention":
        return int(bool(value))
    return value


def _decode_ai_persona_row(row: dict) -> dict:
    item = dict(row)
    legacy_payload = {
        "assistant_name": item.get("assistant_name"),
        "identity_text": item.get("identity_text"),
        "responsibilities": item.get("responsibilities"),
        "expertise": item.get("expertise"),
        "tone": item.get("tone"),
        "response_rules": item.get("response_rules"),
        "allowed_cta": item.get("allowed_cta"),
        "prohibited_content": item.get("prohibited_content"),
    }
    normalized = _normalize_ai_persona_payload({**legacy_payload, **item})
    item = {key: item.get(key) for key in ("account_id", "preset_id", "bound_account_count", "bound_target_count", "display_name", "phone", "id", "name", "builtin_key", "created_at", "updated_at") if key in item}
    item.update(normalized)
    item["complete"] = bool(item["nickname"] and item["speaking_style"] and item["interaction_principles"])
    return item


async def fetch_account_ai_persona(account_id: int) -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            """
            SELECT a.id AS account_id, a.display_name, a.phone, p.*, a.id AS account_id
            FROM accounts a
            LEFT JOIN account_ai_personas p ON p.account_id = a.id
            WHERE a.id = ?
            """,
            (int(account_id),),
        )
        row = await cursor.fetchone()
        await cursor.close()
    if not row:
        return {"ok": False, "message": "账号不存在"}
    item = _decode_ai_persona_row(dict(row))
    return {"ok": True, "item": item}


async def fetch_group_engagement_target_persona(target_id: int, account_id: int | None = None) -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            "SELECT account_id, persona_preset_id FROM group_engagement_targets WHERE id = ?",
            (int(target_id),),
        )
        target = await cursor.fetchone()
        await cursor.close()
        if target:
            resolved_account_id = int(target["account_id"] or 0)
            preset_id = int(target["persona_preset_id"] or 0)
        else:
            resolved_account_id = int(account_id or 0)
            preset_id = 0
        if preset_id > 0:
            cursor = await db.execute("SELECT * FROM ai_persona_presets WHERE id = ?", (preset_id,))
            preset = await cursor.fetchone()
            await cursor.close()
            if preset:
                item = _decode_ai_persona_row(dict(preset))
                item["account_id"] = resolved_account_id
                item["preset_id"] = preset_id
                item["persona_source"] = "target"
                return {"ok": True, "item": item}
    if resolved_account_id <= 0:
        return {"ok": False, "message": "目标群不存在或未配置客服账号"}
    result = await fetch_account_ai_persona(resolved_account_id)
    if result.get("ok"):
        result["item"]["persona_source"] = "account_default"
    return result


async def upsert_account_ai_persona(account_id: int, payload: dict) -> dict:
    normalized = _normalize_ai_persona_payload(payload)
    values = [_persona_db_value(field, normalized[field]) for field in AI_PERSONA_FIELDS]
    try:
        preset_id = int(payload.get("preset_id") or 0) or None
    except (TypeError, ValueError):
        preset_id = None
    synced_account_ids = [int(account_id)]
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute("SELECT 1 FROM accounts WHERE id = ?", (int(account_id),))
        exists = await cursor.fetchone()
        await cursor.close()
        if not exists:
            return {"ok": False, "message": "账号不存在"}
        if preset_id is not None:
            cursor = await db.execute("SELECT 1 FROM ai_persona_presets WHERE id = ?", (preset_id,))
            preset_exists = await cursor.fetchone()
            await cursor.close()
            if not preset_exists:
                return {"ok": False, "message": "绑定的自定义人设不存在"}
            await db.execute(
                f"""
                UPDATE ai_persona_presets
                SET {', '.join(f'{field} = ?' for field in AI_PERSONA_PRESET_FIELDS)},
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
                """,
                (*values, preset_id),
            )
        await db.execute(
            f"""
            INSERT INTO account_ai_personas(account_id, preset_id, {', '.join(AI_PERSONA_FIELDS)}, updated_at)
            VALUES (?, ?, {', '.join('?' for _ in AI_PERSONA_FIELDS)}, CURRENT_TIMESTAMP)
            ON CONFLICT(account_id) DO UPDATE SET
                preset_id = excluded.preset_id,
                {', '.join(f'{field} = excluded.{field}' for field in AI_PERSONA_FIELDS)},
                updated_at = CURRENT_TIMESTAMP
            """,
            (int(account_id), preset_id, *values),
        )
        if preset_id is not None:
            await db.execute(
                f"""
                UPDATE account_ai_personas
                SET {', '.join(f'{field} = ?' for field in AI_PERSONA_FIELDS)},
                    updated_at = CURRENT_TIMESTAMP
                WHERE preset_id = ?
                """,
                (*values, preset_id),
            )
            cursor = await db.execute(
                "SELECT account_id FROM account_ai_personas WHERE preset_id = ? ORDER BY account_id",
                (preset_id,),
            )
            synced_account_ids = [int(row[0]) for row in await cursor.fetchall()]
            await cursor.close()
        await db.commit()
    result = await fetch_account_ai_persona(account_id)
    result["synced_account_ids"] = synced_account_ids
    result["synced_account_count"] = len(synced_account_ids)
    if preset_id is not None:
        presets = (await fetch_ai_persona_presets())["items"]
        result["preset_item"] = next(item for item in presets if int(item["id"]) == preset_id)
    return result


async def bind_account_ai_persona_preset(account_id: int, preset_id: int) -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT 1 FROM accounts WHERE id = ?", (int(account_id),))
        account_exists = await cursor.fetchone()
        await cursor.close()
        if not account_exists:
            return {"ok": False, "message": "账号不存在"}
        cursor = await db.execute("SELECT * FROM ai_persona_presets WHERE id = ?", (int(preset_id),))
        preset_row = await cursor.fetchone()
        await cursor.close()
        if not preset_row:
            return {"ok": False, "message": "要绑定的人设不存在"}
        preset = _decode_ai_persona_row(dict(preset_row))
        values = [_persona_db_value(field, preset[field]) for field in AI_PERSONA_FIELDS]
        await db.execute(
            f"""
            INSERT INTO account_ai_personas(account_id, preset_id, {', '.join(AI_PERSONA_FIELDS)}, updated_at)
            VALUES (?, ?, {', '.join('?' for _ in AI_PERSONA_FIELDS)}, CURRENT_TIMESTAMP)
            ON CONFLICT(account_id) DO UPDATE SET
                preset_id = excluded.preset_id,
                {', '.join(f'{field} = excluded.{field}' for field in AI_PERSONA_FIELDS)},
                updated_at = CURRENT_TIMESTAMP
            """,
            (int(account_id), int(preset_id), *values),
        )
        await db.commit()
    result = await fetch_account_ai_persona(account_id)
    result["preset_item"] = next(
        item for item in (await fetch_ai_persona_presets())["items"] if int(item["id"]) == int(preset_id)
    )
    return result


AI_PERSONA_PRESET_FIELDS = AI_PERSONA_FIELDS


async def _ensure_builtin_ai_persona_presets(db: aiosqlite.Connection) -> None:
    active_keys = [str(item["builtin_key"]) for item in BUILTIN_AI_PERSONA_PRESETS]
    placeholders = ",".join("?" for _ in active_keys)
    cursor = await db.execute(
        f"SELECT id FROM ai_persona_presets WHERE builtin_key <> '' AND builtin_key NOT IN ({placeholders})",
        active_keys,
    )
    obsolete_ids = [int(row[0]) for row in await cursor.fetchall()]
    await cursor.close()
    if obsolete_ids:
        obsolete_placeholders = ",".join("?" for _ in obsolete_ids)
        await db.execute(
            f"UPDATE account_ai_personas SET preset_id = NULL WHERE preset_id IN ({obsolete_placeholders})",
            obsolete_ids,
        )
        await db.execute(
            f"DELETE FROM ai_persona_presets WHERE id IN ({obsolete_placeholders})",
            obsolete_ids,
        )

    for definition in BUILTIN_AI_PERSONA_PRESETS:
        builtin_key = str(definition["builtin_key"])
        cursor = await db.execute("SELECT 1 FROM ai_persona_presets WHERE builtin_key = ?", (builtin_key,))
        exists = await cursor.fetchone()
        await cursor.close()
        if exists:
            continue
        name = str(definition["name"])
        cursor = await db.execute("SELECT 1 FROM ai_persona_presets WHERE name = ? COLLATE NOCASE", (name,))
        name_exists = await cursor.fetchone()
        await cursor.close()
        if name_exists:
            name = f"{name}（内置）"
        persona = _normalize_ai_persona_payload(definition)
        await db.execute(
            f"INSERT INTO ai_persona_presets(name, builtin_key, {', '.join(AI_PERSONA_PRESET_FIELDS)}) VALUES (?, ?, {', '.join('?' for _ in AI_PERSONA_PRESET_FIELDS)})",
            (name, builtin_key, *[_persona_db_value(field, persona[field]) for field in AI_PERSONA_PRESET_FIELDS]),
        )


def _normalize_ai_persona_preset_payload(payload: dict) -> tuple[str, dict, str]:
    name = str(payload.get("name") or "").strip()
    persona = _normalize_ai_persona_payload(payload)
    if not name:
        return name, persona, "请输入自定义人设名称"
    if not persona["nickname"] or not persona["speaking_style"] or not persona["interaction_principles"]:
        return name, persona, "请先补全昵称、说话风格详细描述和互动原则"
    return name, persona, ""


async def fetch_ai_persona_presets() -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            f"""
            SELECT preset.id, preset.name, preset.builtin_key,
                   {', '.join(f'preset.{field}' for field in AI_PERSONA_PRESET_FIELDS)},
                   preset.created_at, preset.updated_at,
                   (SELECT COUNT(*) FROM account_ai_personas AS account WHERE account.preset_id = preset.id) AS bound_account_count,
                   (SELECT COUNT(*) FROM group_engagement_targets AS target WHERE target.persona_preset_id = preset.id) AS bound_target_count
            FROM ai_persona_presets AS preset
            ORDER BY preset.updated_at DESC, preset.id DESC
            """
        )
        items = [_decode_ai_persona_row(dict(row)) for row in await cursor.fetchall()]
        await cursor.close()
    return {"ok": True, "items": items}


async def create_ai_persona_preset(payload: dict) -> dict:
    name, persona, error = _normalize_ai_persona_preset_payload(payload)
    if error:
        return {"ok": False, "message": error}
    try:
        async with aiosqlite.connect(DB_PATH) as db:
            cursor = await db.execute(
                f"INSERT INTO ai_persona_presets(name, {', '.join(AI_PERSONA_PRESET_FIELDS)}) VALUES (?, {', '.join('?' for _ in AI_PERSONA_PRESET_FIELDS)})",
                (name, *[_persona_db_value(field, persona[field]) for field in AI_PERSONA_PRESET_FIELDS]),
            )
            preset_id = int(cursor.lastrowid or 0)
            await cursor.close()
            await db.commit()
    except aiosqlite.IntegrityError:
        return {"ok": False, "message": "已存在同名自定义人设"}
    items = (await fetch_ai_persona_presets())["items"]
    return {"ok": True, "item": next(item for item in items if int(item["id"]) == preset_id)}


async def update_ai_persona_preset(preset_id: int, payload: dict) -> dict:
    name, persona, error = _normalize_ai_persona_preset_payload(payload)
    if error:
        return {"ok": False, "message": error}
    try:
        async with aiosqlite.connect(DB_PATH) as db:
            cursor = await db.execute(
                f"UPDATE ai_persona_presets SET name = ?, {', '.join(f'{field} = ?' for field in AI_PERSONA_PRESET_FIELDS)}, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                (name, *[_persona_db_value(field, persona[field]) for field in AI_PERSONA_PRESET_FIELDS], int(preset_id)),
            )
            updated = cursor.rowcount
            await cursor.close()
            synced_account_ids: list[int] = []
            if updated:
                cursor = await db.execute(
                    "SELECT account_id FROM account_ai_personas WHERE preset_id = ? ORDER BY account_id",
                    (int(preset_id),),
                )
                synced_account_ids = [int(row[0]) for row in await cursor.fetchall()]
                await cursor.close()
                await db.execute(
                    f"""
                    UPDATE account_ai_personas
                    SET {', '.join(f'{field} = ?' for field in AI_PERSONA_PRESET_FIELDS)},
                        updated_at = CURRENT_TIMESTAMP
                    WHERE preset_id = ?
                    """,
                    (*[_persona_db_value(field, persona[field]) for field in AI_PERSONA_PRESET_FIELDS], int(preset_id)),
                )
            await db.commit()
    except aiosqlite.IntegrityError:
        return {"ok": False, "message": "已存在同名自定义人设"}
    if not updated:
        return {"ok": False, "message": "自定义人设不存在"}
    items = (await fetch_ai_persona_presets())["items"]
    return {
        "ok": True,
        "item": next(item for item in items if int(item["id"]) == int(preset_id)),
        "synced_account_ids": synced_account_ids,
        "synced_account_count": len(synced_account_ids),
    }


async def delete_ai_persona_preset(preset_id: int) -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute("SELECT builtin_key FROM ai_persona_presets WHERE id = ?", (int(preset_id),))
        preset_row = await cursor.fetchone()
        await cursor.close()
        if preset_row and str(preset_row[0] or ""):
            return {"ok": False, "message": "内置人设不能删除，可以修改名称和内容"}
        cursor = await db.execute("SELECT COUNT(*) FROM account_ai_personas WHERE preset_id = ?", (int(preset_id),))
        unlinked_count = int((await cursor.fetchone())[0] or 0)
        await cursor.close()
        cursor = await db.execute("SELECT COUNT(*) FROM group_engagement_targets WHERE persona_preset_id = ?", (int(preset_id),))
        unlinked_target_count = int((await cursor.fetchone())[0] or 0)
        await cursor.close()
        await db.execute("UPDATE account_ai_personas SET preset_id = NULL WHERE preset_id = ?", (int(preset_id),))
        await db.execute("UPDATE group_engagement_targets SET persona_preset_id = NULL WHERE persona_preset_id = ?", (int(preset_id),))
        cursor = await db.execute("DELETE FROM ai_persona_presets WHERE id = ?", (int(preset_id),))
        deleted = cursor.rowcount
        await cursor.close()
        await db.commit()
    if not deleted:
        return {"ok": False, "message": "自定义人设不存在"}
    return {"ok": True, "deleted": 1, "unlinked_account_count": unlinked_count, "unlinked_target_count": unlinked_target_count}


async def preview_group_engagement_targets(payload: dict) -> dict:
    config = _normalize_group_engagement_config(payload)
    asset_raw = payload.get("target_filters") or {}
    asset_config = _normalize_asset_group_message_config_payload({
        "account_group_ids": config["account_group_ids"],
        "asset_group_message_config": {**asset_raw, "account_group_ids": config["account_group_ids"]},
    })
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        account_ids = await _bulk_join_expand_account_pool(db, config["account_group_ids"], [])
        targets = await _collect_joined_group_targets(db, account_ids, asset_config)
        if account_ids:
            placeholders = ",".join("?" for _ in account_ids)
            cursor = await db.execute(
                f"SELECT account_id, nickname, speaking_style, interaction_principles FROM account_ai_personas WHERE account_id IN ({placeholders})",
                account_ids,
            )
            persona_rows = await cursor.fetchall()
            await cursor.close()
        else:
            persona_rows = []
    persona_complete = {
        int(row["account_id"]): bool(str(row["nickname"] or "").strip() and str(row["speaking_style"] or "").strip() and str(row["interaction_principles"] or "").strip())
        for row in persona_rows
    }
    persona_names = {
        int(row["account_id"]): str(row["nickname"] or "").strip()
        for row in persona_rows
    }
    for target in targets:
        target["candidate_persona_status"] = {
            str(account_id): bool(persona_complete.get(int(account_id), False))
            for account_id in target.get("candidate_account_ids") or []
        }
        target["candidate_persona_names"] = {
            str(account_id): persona_names[int(account_id)]
            for account_id in target.get("candidate_account_ids") or []
            if persona_names.get(int(account_id))
        }
    return {"ok": True, "items": targets, "total": len(targets), "account_count": len(account_ids)}


async def _upsert_group_engagement_config(db: aiosqlite.Connection, task_id: int, payload: dict) -> None:
    config = _normalize_group_engagement_config(payload)
    await db.execute(
        """
        INSERT INTO group_engagement_task_configs(
            task_id, account_group_ids, trigger_keywords, detection_mode, engagement_level,
            active_window_start, active_window_end, analysis_interval_seconds, group_cooldown_seconds,
            daily_auto_reply_limit, daily_proactive_limit, review_expiry_minutes,
            context_message_limit, allow_reply_reference, allow_user_mention, mandatory_reply_on_mention_or_reply,
            proactive_enabled, auto_send_enabled, auto_send_confidence_threshold, opportunity_retention_limit,
            proactive_materials, ai_knowledge_base_source,
            ai_knowledge_base_id, ai_knowledge_base, dm_reply_mode, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
        ON CONFLICT(task_id) DO UPDATE SET
            account_group_ids = excluded.account_group_ids,
            trigger_keywords = excluded.trigger_keywords,
            detection_mode = excluded.detection_mode,
            engagement_level = excluded.engagement_level,
            active_window_start = excluded.active_window_start,
            active_window_end = excluded.active_window_end,
            analysis_interval_seconds = excluded.analysis_interval_seconds,
            group_cooldown_seconds = excluded.group_cooldown_seconds,
            daily_auto_reply_limit = excluded.daily_auto_reply_limit,
            daily_proactive_limit = excluded.daily_proactive_limit,
            review_expiry_minutes = excluded.review_expiry_minutes,
            context_message_limit = excluded.context_message_limit,
            allow_reply_reference = excluded.allow_reply_reference,
            allow_user_mention = excluded.allow_user_mention,
            mandatory_reply_on_mention_or_reply = excluded.mandatory_reply_on_mention_or_reply,
            proactive_enabled = excluded.proactive_enabled,
            auto_send_enabled = excluded.auto_send_enabled,
            auto_send_confidence_threshold = excluded.auto_send_confidence_threshold,
            opportunity_retention_limit = excluded.opportunity_retention_limit,
            proactive_materials = excluded.proactive_materials,
            ai_knowledge_base_source = excluded.ai_knowledge_base_source,
            ai_knowledge_base_id = excluded.ai_knowledge_base_id,
            ai_knowledge_base = excluded.ai_knowledge_base,
            dm_reply_mode = excluded.dm_reply_mode,
            updated_at = CURRENT_TIMESTAMP
        """,
        (
            task_id, json.dumps(config["account_group_ids"], ensure_ascii=True), config["trigger_keywords"], config["detection_mode"], config["engagement_level"],
            config["active_window_start"], config["active_window_end"], config["analysis_interval_seconds"], config["group_cooldown_seconds"],
            config["daily_auto_reply_limit"], config["daily_proactive_limit"], config["review_expiry_minutes"],
            config["context_message_limit"], 1 if config["allow_reply_reference"] else 0,
            1 if config["allow_user_mention"] else 0, 1 if config["mandatory_reply_on_mention_or_reply"] else 0,
            1 if config["proactive_enabled"] else 0,
            1 if config["auto_send_enabled"] else 0,
            config["auto_send_confidence_threshold"],
            config["opportunity_retention_limit"],
            config["proactive_materials"], config["ai_knowledge_base_source"], config["ai_knowledge_base_id"],
            config["ai_knowledge_base"], config["dm_reply_mode"],
        ),
    )
    await _prune_group_engagement_opportunities(db, task_id, config["opportunity_retention_limit"])


async def _validate_group_engagement_targets(db: aiosqlite.Connection, payload: dict, config: dict) -> tuple[list[dict], list[int], str]:
    requested = payload.get("targets") or []
    if not isinstance(requested, list) or not requested:
        return [], [], "请至少选择一个目标群"
    account_ids = await _bulk_join_expand_account_pool(db, config["account_group_ids"], [])
    asset_config = _normalize_asset_group_message_config_payload({
        "account_group_ids": config["account_group_ids"],
        "asset_group_message_config": {"account_group_ids": config["account_group_ids"]},
    })
    available = await _collect_joined_group_targets(db, account_ids, asset_config)
    available_by_link = {_normalize_group_link(str(item.get("group_link") or "")): item for item in available}
    validated: list[dict] = []
    assigned_accounts: list[int] = []
    seen: set[str] = set()
    for raw in requested:
        if not isinstance(raw, dict):
            continue
        link = _normalize_group_link(str(raw.get("group_link") or ""))
        try:
            account_id = int(raw.get("account_id") or 0)
        except (TypeError, ValueError):
            account_id = 0
        try:
            persona_preset_id = int(raw.get("persona_preset_id") or 0)
        except (TypeError, ValueError):
            persona_preset_id = 0
        target = available_by_link.get(link)
        if not target:
            return [], [], f"目标群不在所选账号的群资产中：{link or '-'}"
        candidates = [int(item) for item in target.get("candidate_account_ids") or []]
        if account_id not in candidates:
            return [], [], f"账号 {account_id} 未持有目标群 {target.get('group_name') or link}"
        if link in seen:
            return [], [], f"目标群重复：{target.get('group_name') or link}"
        if persona_preset_id <= 0:
            cursor = await db.execute("SELECT preset_id FROM account_ai_personas WHERE account_id = ?", (account_id,))
            account_persona = await cursor.fetchone()
            await cursor.close()
            persona_preset_id = int(account_persona[0] or 0) if account_persona else 0
        if persona_preset_id > 0:
            cursor = await db.execute("SELECT 1 FROM ai_persona_presets WHERE id = ?", (persona_preset_id,))
            preset_exists = await cursor.fetchone()
            await cursor.close()
            if not preset_exists:
                return [], [], f"目标群绑定的人设不存在：{target.get('group_name') or link}"
        seen.add(link)
        validated.append({**target, "account_id": account_id, "persona_preset_id": persona_preset_id or None})
        if account_id not in assigned_accounts:
            assigned_accounts.append(account_id)
    return validated, assigned_accounts, ""


async def _replace_group_engagement_targets(db: aiosqlite.Connection, task_id: int, targets: list[dict]) -> None:
    retained_links: list[str] = []
    for target in targets:
        group_link = str(target["group_link"])
        retained_links.append(group_link)
        await db.execute(
            """
            INSERT INTO group_engagement_targets(
                task_id, tg_resource_id, group_link, display_link, group_name,
                tg_chat_id, account_id, persona_preset_id, status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending')
            ON CONFLICT(task_id, group_link) DO UPDATE SET
                tg_resource_id = excluded.tg_resource_id,
                display_link = excluded.display_link,
                group_name = excluded.group_name,
                tg_chat_id = excluded.tg_chat_id,
                account_id = excluded.account_id,
                persona_preset_id = COALESCE(excluded.persona_preset_id, group_engagement_targets.persona_preset_id),
                status = 'pending',
                error_message = '',
                updated_at = CURRENT_TIMESTAMP
            """,
            (
                task_id, target.get("tg_resource_id"), group_link, target.get("display_link") or "",
                target.get("group_name") or group_link, target.get("tg_chat_id") or "", target["account_id"],
                target.get("persona_preset_id"),
            ),
        )
    if retained_links:
        placeholders = ",".join("?" for _ in retained_links)
        await db.execute(
            f"DELETE FROM group_engagement_targets WHERE task_id = ? AND group_link NOT IN ({placeholders})",
            (task_id, *retained_links),
        )
    else:
        await db.execute("DELETE FROM group_engagement_targets WHERE task_id = ?", (task_id,))


async def create_group_engagement_task(payload: dict, next_status: str = "draft") -> dict:
    name = str(payload.get("name") or "").strip()
    if not name:
        return {"ok": False, "message": "任务名称为必填项"}
    license_block = await check_can_create_task()
    if license_block:
        return license_block
    category_block = await check_task_category_quota("group_engagement")
    if category_block:
        return category_block
    config = _normalize_group_engagement_config(payload)
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        targets, account_ids, error = await _validate_group_engagement_targets(db, payload, config)
        if error:
            return {"ok": False, "message": error}
        feature_block = await check_group_engagement_quota(config, len(targets))
        if feature_block:
            return feature_block
        cursor = await db.execute(
            """
            INSERT INTO tasks(name, category, behavior_mode, description, group_links, account_ids, account_group_ids, status, created_at, updated_at)
            VALUES (?, 'group_engagement', 'group_engagement', ?, ?, ?, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
            """,
            (
                name, str(payload.get("description") or "").strip(),
                json.dumps([item["group_link"] for item in targets], ensure_ascii=True),
                json.dumps(account_ids, ensure_ascii=True), json.dumps(config["account_group_ids"], ensure_ascii=True), next_status,
            ),
        )
        task_id = int(cursor.lastrowid or 0)
        await cursor.close()
        await _upsert_group_engagement_config(db, task_id, payload)
        await _replace_group_engagement_targets(db, task_id, targets)
        await _append_event_log(db, level="info", event_type="group_engagement_task_saved", message=f"AI 群组互动任务已创建: {name}", details={"task_id": task_id, "targets": len(targets), "accounts": len(account_ids)})
        await db.commit()
    return {"ok": True, "id": task_id}


async def update_group_engagement_task(task_id: int, payload: dict, _next_status: str = "draft") -> dict:
    name = str(payload.get("name") or "").strip()
    if not name:
        return {"ok": False, "message": "任务名称为必填项"}
    config = _normalize_group_engagement_config(payload)
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            """
            SELECT t.status, COALESCE(c.account_group_ids, t.account_group_ids, '[]') AS current_account_group_ids
            FROM tasks AS t
            LEFT JOIN group_engagement_task_configs AS c ON c.task_id = t.id
            WHERE t.id = ? AND t.category = 'group_engagement'
            """,
            (task_id,),
        )
        row = await cursor.fetchone()
        await cursor.close()
        if not row:
            return {"ok": False, "message": "任务不存在"}
        current_status = str(row["status"] or "draft")
        is_running = current_status in {"running", "starting"}
        cursor = await db.execute(
            "SELECT group_link, account_id, persona_preset_id FROM group_engagement_targets WHERE task_id = ? ORDER BY id",
            (task_id,),
        )
        current_target_rows = [dict(item) for item in await cursor.fetchall()]
        await cursor.close()
        current_by_link = {
            _normalize_group_link(str(item.get("group_link") or "")): (
                int(item.get("account_id") or 0),
                int(item.get("persona_preset_id") or 0),
            )
            for item in current_target_rows
        }
        requested_target_rows = payload.get("targets") or []
        requested_targets: set[tuple[str, int, int]] = set()
        requested_targets_valid = isinstance(requested_target_rows, list) and bool(requested_target_rows)
        if requested_targets_valid:
            for item in requested_target_rows:
                if not isinstance(item, dict):
                    requested_targets_valid = False
                    break
                link = _normalize_group_link(str(item.get("group_link") or ""))
                try:
                    account_id = int(item.get("account_id") or 0)
                    raw_persona_id = int(item.get("persona_preset_id") or 0)
                except (TypeError, ValueError):
                    requested_targets_valid = False
                    break
                current_binding = current_by_link.get(link)
                persona_preset_id = raw_persona_id or (
                    current_binding[1] if current_binding and current_binding[0] == account_id else 0
                )
                requested_targets.add((link, account_id, persona_preset_id))
        current_targets = {
            (link, binding[0], binding[1])
            for link, binding in current_by_link.items()
        }
        try:
            current_account_group_ids = sorted({int(item) for item in json.loads(str(row["current_account_group_ids"] or "[]"))})
        except (TypeError, ValueError, json.JSONDecodeError):
            current_account_group_ids = []
        target_selection_unchanged = (
            requested_targets_valid
            and len(requested_targets) == len(requested_target_rows)
            and requested_targets == current_targets
            and sorted(config["account_group_ids"]) == current_account_group_ids
        )
        if target_selection_unchanged:
            targets = current_target_rows
            account_ids = list(dict.fromkeys(int(item["account_id"]) for item in current_target_rows))
        else:
            if is_running:
                return {"ok": False, "message": "任务运行中不能通过底部保存修改目标群、客服账号、人设或账号组，请使用对应绑定按钮或先停止任务"}
            targets, account_ids, error = await _validate_group_engagement_targets(db, payload, config)
            if error:
                return {"ok": False, "message": error}
        feature_block = await check_group_engagement_quota(config, len(targets), task_id=task_id)
        if feature_block:
            return feature_block
        await db.execute(
            "UPDATE tasks SET name = ?, description = ?, group_links = ?, account_ids = ?, account_group_ids = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (name, str(payload.get("description") or "").strip(), json.dumps([item["group_link"] for item in targets], ensure_ascii=True), json.dumps(account_ids, ensure_ascii=True), json.dumps(config["account_group_ids"], ensure_ascii=True), task_id),
        )
        await _upsert_group_engagement_config(db, task_id, payload)
        if not is_running and not target_selection_unchanged:
            await _replace_group_engagement_targets(db, task_id, targets)
        await db.commit()
    if is_running:
        from app.task_runtime import get_task_runtime_manager

        await get_task_runtime_manager().reload_group_engagement_config(task_id)
    return {"ok": True, "updated": 1}


async def _refresh_group_engagement_task_target_summary(db: aiosqlite.Connection, task_id: int) -> None:
    cursor = await db.execute(
        "SELECT group_link, account_id FROM group_engagement_targets WHERE task_id = ? ORDER BY id",
        (task_id,),
    )
    rows = await cursor.fetchall()
    await cursor.close()
    group_links = [str(row[0]) for row in rows]
    account_ids = list(dict.fromkeys(int(row[1]) for row in rows))
    await db.execute(
        "UPDATE tasks SET group_links = ?, account_ids = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
        (json.dumps(group_links, ensure_ascii=True), json.dumps(account_ids, ensure_ascii=True), task_id),
    )


async def bind_group_engagement_target_persona_preset(task_id: int, target_id: int, preset_id: int) -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            """
            SELECT target.*, task.status AS task_status
            FROM group_engagement_targets AS target
            JOIN tasks AS task ON task.id = target.task_id AND task.category = 'group_engagement'
            WHERE target.id = ? AND target.task_id = ?
            """,
            (int(target_id), int(task_id)),
        )
        target = await cursor.fetchone()
        await cursor.close()
        if not target:
            return {"ok": False, "message": "目标群不存在或已被移除"}
        cursor = await db.execute("SELECT * FROM ai_persona_presets WHERE id = ?", (int(preset_id),))
        preset_row = await cursor.fetchone()
        await cursor.close()
        if not preset_row:
            return {"ok": False, "message": "要绑定的人设不存在"}
        persona = _decode_ai_persona_row(dict(preset_row))
        if not persona.get("complete"):
            return {"ok": False, "message": "所选人设未配置完整，请先补全昵称、说话风格和互动原则"}
        previous_preset_id = int(target["persona_preset_id"] or 0)
        if previous_preset_id != int(preset_id):
            await db.execute(
                """
                UPDATE group_engagement_opportunities
                SET status = 'expired', error_message = '目标群已更换绑定人设', updated_at = CURRENT_TIMESTAMP
                WHERE task_id = ? AND target_id = ? AND status IN ('pending_review', 'approved', 'failed')
                """,
                (int(task_id), int(target_id)),
            )
        await db.execute(
            """
            UPDATE group_engagement_targets
            SET persona_preset_id = ?, status = 'pending', cooldown_until = NULL,
                error_message = '', updated_at = CURRENT_TIMESTAMP
            WHERE id = ? AND task_id = ?
            """,
            (int(preset_id), int(target_id), int(task_id)),
        )
        await _append_event_log(
            db,
            level="info",
            event_type="group_engagement_target_persona_changed",
            message=f"{target['group_name'] or target['group_link']} 已绑定人设 {persona.get('name') or persona.get('nickname')}",
            details={
                "task_id": int(task_id),
                "target_id": int(target_id),
                "previous_preset_id": previous_preset_id or None,
                "persona_preset_id": int(preset_id),
            },
        )
        await db.commit()
    return {
        "ok": True,
        "item": {
            **dict(target),
            "id": int(target_id),
            "persona_preset_id": int(preset_id),
            "persona_name": str(persona.get("nickname") or ""),
            "status": "pending",
            "error_message": "",
        },
        "persona": persona,
        "previous_preset_id": previous_preset_id or None,
    }


async def update_running_group_engagement_target_account(task_id: int, target_id: int, account_id: int) -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            """
            SELECT target.*, task.status AS task_status, config.account_group_ids
            FROM group_engagement_targets AS target
            JOIN tasks AS task ON task.id = target.task_id AND task.category = 'group_engagement'
            LEFT JOIN group_engagement_task_configs AS config ON config.task_id = task.id
            WHERE target.id = ? AND target.task_id = ?
            """,
            (int(target_id), int(task_id)),
        )
        current = await cursor.fetchone()
        await cursor.close()
        if not current:
            return {"ok": False, "message": "目标群不存在或已被移除"}
        if str(current["task_status"] or "") != "running":
            return {"ok": False, "message": "仅运行中的任务需要单独应用换绑；其他状态请使用底部保存"}

        config = _normalize_group_engagement_config({
            "account_group_ids": _json_load_list(current["account_group_ids"]),
        })
        targets, _, error = await _validate_group_engagement_targets(
            db,
            {"targets": [{
                "group_link": str(current["group_link"]),
                "account_id": int(account_id),
                "persona_preset_id": int(current["persona_preset_id"] or 0),
            }]},
            config,
        )
        if error:
            return {"ok": False, "message": error}
        validated = targets[0]

        if int(current["persona_preset_id"] or 0) > 0:
            cursor = await db.execute(
                "SELECT nickname, speaking_style, interaction_principles FROM ai_persona_presets WHERE id = ?",
                (int(current["persona_preset_id"]),),
            )
        else:
            cursor = await db.execute(
                "SELECT nickname, speaking_style, interaction_principles FROM account_ai_personas WHERE account_id = ?",
                (int(account_id),),
            )
        persona = await cursor.fetchone()
        await cursor.close()
        if not persona or not all(str(persona[field] or "").strip() for field in ("nickname", "speaking_style", "interaction_principles")):
            return {"ok": False, "message": "当前目标群的人设未配置完整，请先绑定完整人设后再换绑账号"}

        previous_account_id = int(current["account_id"])
        if previous_account_id != int(account_id):
            await db.execute(
                """
                UPDATE group_engagement_opportunities
                SET status = 'expired', error_message = '目标群已更换固定客服账号', updated_at = CURRENT_TIMESTAMP
                WHERE task_id = ? AND target_id = ? AND status IN ('pending_review', 'approved', 'failed')
                """,
                (int(task_id), int(target_id)),
            )
        await db.execute(
            """
            UPDATE group_engagement_targets
            SET tg_resource_id = ?, display_link = ?, group_name = ?, tg_chat_id = ?,
                account_id = ?, status = 'pending', cooldown_until = NULL,
                error_message = '', updated_at = CURRENT_TIMESTAMP
            WHERE id = ? AND task_id = ?
            """,
            (
                validated.get("tg_resource_id"), validated.get("display_link") or "",
                validated.get("group_name") or str(current["group_link"]), validated.get("tg_chat_id") or "",
                int(account_id), int(target_id), int(task_id),
            ),
        )
        await _refresh_group_engagement_task_target_summary(db, int(task_id))
        await _append_event_log(
            db,
            level="info",
            event_type="group_engagement_target_account_changed",
            message=f"{validated.get('group_name') or current['group_link']} 的固定客服账号已从 {previous_account_id} 更换为 {int(account_id)}",
            details={"task_id": int(task_id), "target_id": int(target_id), "previous_account_id": previous_account_id, "account_id": int(account_id)},
        )
        await db.commit()
    return {
        "ok": True,
        "item": {**dict(current), **validated, "id": int(target_id), "account_id": int(account_id), "status": "pending", "error_message": ""},
        "previous_account_id": previous_account_id,
    }


async def delete_running_group_engagement_target(task_id: int, target_id: int) -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            """
            SELECT target.*, task.status AS task_status
            FROM group_engagement_targets AS target
            JOIN tasks AS task ON task.id = target.task_id AND task.category = 'group_engagement'
            WHERE target.id = ? AND target.task_id = ?
            """,
            (int(target_id), int(task_id)),
        )
        target = await cursor.fetchone()
        await cursor.close()
        if not target:
            return {"ok": False, "message": "目标群不存在或已被移除"}
        if str(target["task_status"] or "") != "running":
            return {"ok": False, "message": "仅运行中的任务需要单独移除；其他状态可取消勾选后使用底部保存"}
        cursor = await db.execute("SELECT COUNT(*) FROM group_engagement_targets WHERE task_id = ?", (int(task_id),))
        target_count = int((await cursor.fetchone())[0] or 0)
        await cursor.close()
        if target_count <= 1:
            return {"ok": False, "message": "运行中的任务至少要保留一个目标群；如需全部移除，请先停止任务"}

        await db.execute(
            """
            UPDATE group_engagement_opportunities
            SET status = 'expired', error_message = '目标群已从任务中移除', updated_at = CURRENT_TIMESTAMP
            WHERE task_id = ? AND target_id = ? AND status IN ('pending_review', 'approved', 'failed')
            """,
            (int(task_id), int(target_id)),
        )
        await db.execute("DELETE FROM group_engagement_targets WHERE id = ? AND task_id = ?", (int(target_id), int(task_id)))
        await _refresh_group_engagement_task_target_summary(db, int(task_id))
        await _append_event_log(
            db,
            level="info",
            event_type="group_engagement_target_removed",
            message=f"目标群已从运行中的 AI 群组互动任务移除：{target['group_name'] or target['group_link']}",
            details={"task_id": int(task_id), "target_id": int(target_id), "group_link": str(target["group_link"]), "account_id": int(target["account_id"])},
        )
        await db.commit()
    return {"ok": True, "deleted": 1, "item": dict(target)}


async def fetch_group_engagement_config(task_id: int) -> dict | None:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            """
            SELECT c.*, t.name, t.description, t.status, t.account_ids
            FROM tasks t
            LEFT JOIN group_engagement_task_configs c ON c.task_id = t.id
            WHERE t.id = ? AND t.category = 'group_engagement'
            """,
            (task_id,),
        )
        row = await cursor.fetchone()
        await cursor.close()
    if not row:
        return None
    item = _decode_group_engagement_config(dict(row))
    item.update({"id": task_id, "name": str(row["name"] or ""), "description": str(row["description"] or ""), "status": str(row["status"] or ""), "account_ids": _json_load_list(row["account_ids"])})
    return item


async def _fetch_group_engagement_configs(db: aiosqlite.Connection, task_ids: list[int]) -> dict[int, dict]:
    if not task_ids:
        return {}
    placeholders = ",".join("?" for _ in task_ids)
    cursor = await db.execute(f"SELECT * FROM group_engagement_task_configs WHERE task_id IN ({placeholders})", task_ids)
    rows = await cursor.fetchall()
    await cursor.close()
    return {int(row["task_id"]): _decode_group_engagement_config(dict(row)) for row in rows}


async def _fetch_group_engagement_stats(db: aiosqlite.Connection, task_ids: list[int]) -> dict[int, dict]:
    if not task_ids:
        return {}
    placeholders = ",".join("?" for _ in task_ids)
    cursor = await db.execute(
        f"""
        SELECT t.task_id, COUNT(*) AS target_count,
               SUM(CASE WHEN t.status = 'monitoring' THEN 1 ELSE 0 END) AS monitoring_count,
               COALESCE((SELECT COUNT(*) FROM group_engagement_opportunities o WHERE o.task_id = t.task_id AND o.status = 'pending_review'), 0) AS pending_review,
               COALESCE((SELECT COUNT(*) FROM group_engagement_opportunities o WHERE o.task_id = t.task_id AND o.status = 'sent'), 0) AS sent,
               COALESCE((SELECT COUNT(*) FROM group_engagement_opportunities o WHERE o.task_id = t.task_id AND o.status = 'failed'), 0) AS failed,
               MAX(
                   COALESCE(task.engagement_sent_total, 0),
                   COALESCE((SELECT COUNT(*) FROM event_logs e WHERE e.event_type = 'group_engagement_message_sent' AND json_extract(e.details, '$.task_id') = t.task_id), 0),
                   COALESCE((SELECT COUNT(*) FROM group_engagement_opportunities o WHERE o.task_id = t.task_id AND o.status = 'sent'), 0)
               ) AS sent_total
        FROM group_engagement_targets t
        JOIN tasks task ON task.id = t.task_id
        WHERE t.task_id IN ({placeholders})
        GROUP BY t.task_id, task.engagement_sent_total
        """,
        task_ids,
    )
    rows = await cursor.fetchall()
    await cursor.close()
    return {int(row["task_id"]): dict(row) for row in rows}


async def _expire_group_engagement_opportunities(db: aiosqlite.Connection, task_id: int) -> None:
    await db.execute(
        """
        UPDATE group_engagement_opportunities
        SET status = 'expired',
            error_message = CASE
                WHEN TRIM(COALESCE(error_message, '')) = '' THEN '审核等待时间已过，消息未发送'
                ELSE error_message
            END,
            updated_at = CURRENT_TIMESTAMP
        WHERE task_id = ?
          AND status = 'pending_review'
          AND expires_at IS NOT NULL
          AND expires_at <= CURRENT_TIMESTAMP
        """,
        (task_id,),
    )
    await db.execute(
        """
        UPDATE group_engagement_opportunities
        SET error_message = '审核等待时间已过，消息未发送', updated_at = CURRENT_TIMESTAMP
        WHERE task_id = ?
          AND status = 'expired'
          AND TRIM(COALESCE(error_message, '')) = ''
        """,
        (task_id,),
    )


async def fetch_group_engagement_task_detail(task_id: int) -> dict:
    config = await fetch_group_engagement_config(task_id)
    if not config:
        return {"ok": False, "message": "任务不存在"}
    progress = await fetch_group_engagement_progress(task_id)
    saved_targets = progress.get("targets", [])
    preview = await preview_group_engagement_targets({
        "account_group_ids": config.get("account_group_ids") or [],
        "group_engagement_config": config,
    })
    available_targets = preview.get("items", []) if preview.get("ok") else []
    available_by_resource_id = {
        int(item["tg_resource_id"]): item
        for item in available_targets
        if item.get("tg_resource_id")
    }
    available_by_link = {
        _normalize_group_link(str(item.get("group_link") or "")): item
        for item in available_targets
        if _normalize_group_link(str(item.get("group_link") or ""))
    }

    assigned_account_ids = sorted({
        int(item.get("account_id") or 0)
        for item in saved_targets
        if int(item.get("account_id") or 0) > 0
    })
    persona_complete: dict[int, bool] = {}
    persona_names: dict[int, str] = {}
    if assigned_account_ids:
        placeholders = ",".join("?" for _ in assigned_account_ids)
        async with aiosqlite.connect(DB_PATH) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                f"SELECT account_id, nickname, speaking_style, interaction_principles FROM account_ai_personas WHERE account_id IN ({placeholders})",
                assigned_account_ids,
            )
            persona_rows = await cursor.fetchall()
            await cursor.close()
        persona_complete = {
            int(row["account_id"]): bool(
                str(row["nickname"] or "").strip()
                and str(row["speaking_style"] or "").strip()
                and str(row["interaction_principles"] or "").strip()
            )
            for row in persona_rows
        }
        persona_names = {
            int(row["account_id"]): str(row["nickname"] or "").strip()
            for row in persona_rows
        }

    restored_targets: list[dict] = []
    for saved_target in saved_targets:
        resource_id = int(saved_target.get("tg_resource_id") or 0)
        normalized_link = _normalize_group_link(str(saved_target.get("group_link") or ""))
        available_target = available_by_resource_id.get(resource_id) if resource_id else None
        if available_target is None:
            available_target = available_by_link.get(normalized_link, {})
        assigned_account_id = int(saved_target.get("account_id") or 0)
        candidate_account_ids = [
            int(account_id)
            for account_id in available_target.get("candidate_account_ids") or []
            if int(account_id) > 0
        ]
        if assigned_account_id > 0 and assigned_account_id not in candidate_account_ids:
            candidate_account_ids.append(assigned_account_id)
        candidate_persona_status = {
            str(account_id): bool(complete)
            for account_id, complete in (available_target.get("candidate_persona_status") or {}).items()
        }
        candidate_persona_names = {
            str(account_id): str(name).strip()
            for account_id, name in (available_target.get("candidate_persona_names") or {}).items()
            if str(name).strip()
        }
        if assigned_account_id > 0:
            candidate_persona_status[str(assigned_account_id)] = bool(persona_complete.get(assigned_account_id, False))
            if persona_names.get(assigned_account_id):
                candidate_persona_names[str(assigned_account_id)] = persona_names[assigned_account_id]
        restored_targets.append({
            **available_target,
            **saved_target,
            "candidate_account_ids": candidate_account_ids,
            "candidate_persona_status": candidate_persona_status,
            "candidate_persona_names": candidate_persona_names,
        })

    return {"ok": True, **config, "group_engagement_config": config, "targets": restored_targets, "stats": progress.get("stats", {})}


async def fetch_group_engagement_progress(task_id: int) -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        await _expire_group_engagement_opportunities(db, task_id)
        cursor = await db.execute(
            """
            SELECT t.*, COALESCE(target_persona.nickname, p.nickname, '') AS persona_name,
                   COALESCE(target_persona.name, '') AS persona_preset_name,
                   COALESCE((SELECT COUNT(*) FROM group_engagement_messages m WHERE m.target_id = t.id AND m.direction = 'incoming'), 0) AS inbound_message_count
            FROM group_engagement_targets t
            LEFT JOIN ai_persona_presets target_persona ON target_persona.id = t.persona_preset_id
            LEFT JOIN account_ai_personas p ON p.account_id = t.account_id
            WHERE t.task_id = ?
            ORDER BY t.id
            """,
            (task_id,),
        )
        targets = [dict(row) for row in await cursor.fetchall()]
        await cursor.close()
        cursor = await db.execute(
            """
            SELECT COUNT(*) AS total,
                   SUM(CASE WHEN status = 'pending_review' THEN 1 ELSE 0 END) AS pending_review,
                   SUM(CASE WHEN status = 'sent' THEN 1 ELSE 0 END) AS sent,
                   SUM(CASE WHEN status = 'failed' THEN 1 ELSE 0 END) AS failed,
                   SUM(CASE WHEN status = 'expired' THEN 1 ELSE 0 END) AS expired
            FROM group_engagement_opportunities WHERE task_id = ?
            """,
            (task_id,),
        )
        row = await cursor.fetchone()
        await cursor.close()
        cursor = await db.execute(
            """
            SELECT engagement_sent_total,
                   COALESCE((
                       SELECT COUNT(*)
                       FROM event_logs
                       WHERE event_type = 'group_engagement_message_sent'
                         AND json_extract(details, '$.task_id') = tasks.id
                   ), 0) AS sent_event_count
            FROM tasks
            WHERE id = ?
            """,
            (task_id,),
        )
        task_totals_row = await cursor.fetchone()
        await cursor.close()
        diagnostic_event_types = (
            "group_engagement_reply_skipped",
            "group_engagement_reply_decision_invalid",
            "group_engagement_reply_opportunity_created",
            "group_engagement_proactive_status",
            "group_engagement_analysis_throttled",
            "group_engagement_analysis_failed",
            "group_engagement_proactive_loop_error",
            "group_engagement_undeliverable_draft",
            "group_engagement_messages_backfilled",
            "group_engagement_message_sent",
        )
        placeholders = ",".join("?" for _ in diagnostic_event_types)
        cursor = await db.execute(
            f"""
            SELECT level, event_type, message, details, created_at
            FROM event_logs
            WHERE event_type IN ({placeholders})
              AND json_extract(details, '$.task_id') = ?
            ORDER BY id DESC LIMIT 20
            """,
            (*diagnostic_event_types, task_id),
        )
        decisions = [dict(item) for item in await cursor.fetchall()]
        await cursor.close()
        await db.commit()
    stats = {key: int((row[key] if row else 0) or 0) for key in ("total", "pending_review", "sent", "failed", "expired")}
    stats["sent_total"] = max(
        stats["sent"],
        int((task_totals_row["engagement_sent_total"] if task_totals_row else 0) or 0),
        int((task_totals_row["sent_event_count"] if task_totals_row else 0) or 0),
    )
    stats["target_count"] = len(targets)
    stats["monitoring_count"] = sum(1 for item in targets if str(item.get("status") or "") == "monitoring")
    for decision in decisions:
        try:
            decision["details"] = json.loads(str(decision.get("details") or "{}"))
        except json.JSONDecodeError:
            decision["details"] = {}
    return {"ok": True, "targets": targets, "stats": stats, "recent_decisions": decisions}


async def _group_engagement_task_exists(db: aiosqlite.Connection, task_id: int) -> bool:
    cursor = await db.execute(
        "SELECT 1 FROM tasks WHERE id = ? AND category = 'group_engagement' LIMIT 1",
        (task_id,),
    )
    row = await cursor.fetchone()
    await cursor.close()
    return row is not None


async def _prune_group_engagement_opportunities(
    db: aiosqlite.Connection,
    task_id: int,
    retention_limit: int,
) -> int:
    limit = max(0, min(int(retention_limit or 0), 100000))
    if limit <= 0:
        return 0
    cursor = await db.execute(
        """
        DELETE FROM group_engagement_opportunities
        WHERE task_id = ?
          AND id NOT IN (
              SELECT id
              FROM group_engagement_opportunities
              WHERE task_id = ?
              ORDER BY id DESC
              LIMIT ?
          )
        """,
        (task_id, task_id, limit),
    )
    deleted = max(0, int(cursor.rowcount or 0))
    await cursor.close()
    return deleted


async def delete_group_engagement_opportunities(task_id: int, opportunity_ids: list[int]) -> dict:
    normalized_ids = list(dict.fromkeys(
        int(item) for item in opportunity_ids
        if isinstance(item, int) and not isinstance(item, bool) and item > 0
    ))
    async with aiosqlite.connect(DB_PATH) as db:
        if not await _group_engagement_task_exists(db, task_id):
            return {"ok": False, "message": "任务不存在"}
        if not normalized_ids:
            return {"ok": True, "deleted": 0}
        placeholders = ",".join("?" for _ in normalized_ids)
        cursor = await db.execute(
            f"DELETE FROM group_engagement_opportunities WHERE task_id = ? AND id IN ({placeholders})",
            (task_id, *normalized_ids),
        )
        deleted = max(0, int(cursor.rowcount or 0))
        await cursor.close()
        await db.commit()
    return {"ok": True, "deleted": deleted}


async def clear_group_engagement_opportunities(task_id: int) -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        if not await _group_engagement_task_exists(db, task_id):
            return {"ok": False, "message": "任务不存在"}
        cursor = await db.execute(
            "DELETE FROM group_engagement_opportunities WHERE task_id = ?",
            (task_id,),
        )
        deleted = max(0, int(cursor.rowcount or 0))
        await cursor.close()
        await db.commit()
    return {"ok": True, "deleted": deleted}


async def update_group_engagement_opportunity_retention(task_id: int, retention_limit: int) -> dict:
    limit = max(0, min(int(retention_limit or 0), 100000))
    async with aiosqlite.connect(DB_PATH) as db:
        if not await _group_engagement_task_exists(db, task_id):
            return {"ok": False, "message": "任务不存在"}
        cursor = await db.execute(
            """
            UPDATE group_engagement_task_configs
            SET opportunity_retention_limit = ?, updated_at = CURRENT_TIMESTAMP
            WHERE task_id = ?
            """,
            (limit, task_id),
        )
        updated = max(0, int(cursor.rowcount or 0))
        await cursor.close()
        if updated == 0:
            return {"ok": False, "message": "互动任务配置不存在"}
        deleted = await _prune_group_engagement_opportunities(db, task_id, limit)
        cursor = await db.execute(
            "SELECT COUNT(*) FROM group_engagement_opportunities WHERE task_id = ?",
            (task_id,),
        )
        row = await cursor.fetchone()
        await cursor.close()
        total = int(row[0] or 0) if row else 0
        await db.commit()
    return {"ok": True, "retention_limit": limit, "deleted": deleted, "total": total}


async def fetch_group_engagement_opportunities(
    task_id: int,
    status: str = "",
    page: int = 1,
    page_size: int = 20,
    limit: int | None = None,
) -> dict:
    if limit is not None:
        page_size = limit
    normalized_page = max(1, int(page or 1))
    normalized_page_size = max(1, min(int(page_size or 20), 100))
    filter_params: list[object] = [task_id]
    where = "o.task_id = ?"
    if status and status != "all":
        where += " AND o.status = ?"
        filter_params.append(status)
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        await _expire_group_engagement_opportunities(db, task_id)
        cursor = await db.execute(
            f"""
            SELECT COUNT(*)
            FROM group_engagement_opportunities o
            JOIN group_engagement_targets t ON t.id = o.target_id
            WHERE {where}
            """,
            filter_params,
        )
        total = int((await cursor.fetchone())[0] or 0)
        await cursor.close()
        total_pages = max(1, (total + normalized_page_size - 1) // normalized_page_size)
        normalized_page = min(normalized_page, total_pages)
        offset = (normalized_page - 1) * normalized_page_size
        cursor = await db.execute(
            f"""
            SELECT o.*, t.group_name, t.group_link, t.display_link, t.tg_chat_id,
                   a.display_name AS sending_account_name, a.phone AS sending_account_phone,
                   (SELECT text FROM group_engagement_messages m WHERE m.target_id = o.target_id AND m.tg_message_id = o.source_message_id ORDER BY m.id DESC LIMIT 1) AS source_text
            FROM group_engagement_opportunities o
            JOIN group_engagement_targets t ON t.id = o.target_id
            LEFT JOIN accounts a ON a.id = o.account_id
            WHERE {where}
            ORDER BY o.id DESC LIMIT ? OFFSET ?
            """,
            (*filter_params, normalized_page_size, offset),
        )
        items = [dict(row) for row in await cursor.fetchall()]
        await cursor.close()

        retry_accounts_by_link: dict[str, list[int]] = {}
        if any(str(item.get("status") or "") == "failed" for item in items):
            cursor = await db.execute("SELECT account_group_ids FROM group_engagement_task_configs WHERE task_id = ?", (task_id,))
            config_row = await cursor.fetchone()
            await cursor.close()
            account_group_ids = _json_load_list(config_row["account_group_ids"]) if config_row else []
            account_ids = await _bulk_join_expand_account_pool(db, account_group_ids, [])
            available_targets = await _collect_joined_group_targets(
                db,
                account_ids,
                _normalize_asset_group_message_config_payload({"account_group_ids": account_group_ids}),
            )
            retry_accounts_by_link = {
                _normalize_group_link(str(target.get("group_link") or "")): [int(account_id) for account_id in target.get("candidate_account_ids") or []]
                for target in available_targets
            }
        await db.commit()
    for item in items:
        item["source_message_ids"] = _json_load_list(item.get("source_message_ids"))
        item["use_reply_reference"] = bool(item.get("use_reply_reference"))
        item["use_user_mention"] = bool(item.get("use_user_mention"))
        item["message_link"] = _group_engagement_message_link(item)
        item["retry_candidate_account_ids"] = retry_accounts_by_link.get(
            _normalize_group_link(str(item.get("group_link") or "")),
            [],
        )
    return {
        "ok": True,
        "items": items,
        "total": total,
        "page": normalized_page,
        "page_size": normalized_page_size,
    }


def _group_engagement_message_link(item: dict) -> str:
    message_id = str(item.get("sent_message_id") or "").strip()
    if not message_id.isdigit():
        return ""
    for raw_link in (item.get("group_link"), item.get("display_link")):
        normalized = _normalize_group_link(str(raw_link or ""))
        if re.fullmatch(r"[A-Za-z0-9_]{5,}", normalized):
            return f"https://t.me/{normalized}/{message_id}"
        private_match = re.fullmatch(r"c/(\d+)(?:/\d+)?", normalized)
        if private_match:
            return f"https://t.me/c/{private_match.group(1)}/{message_id}"
    chat_id = re.sub(r"\D", "", str(item.get("tg_chat_id") or ""))
    if chat_id.startswith("100") and len(chat_id) > 10:
        chat_id = chat_id[3:]
    return f"https://t.me/c/{chat_id}/{message_id}" if chat_id else ""


async def review_group_engagement_opportunity(task_id: int, opportunity_id: int, payload: dict, action: str) -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            """
            SELECT o.*, c.allow_reply_reference, c.allow_user_mention, c.account_group_ids,
                   t.group_link, t.group_name
            FROM group_engagement_opportunities o
            JOIN group_engagement_task_configs c ON c.task_id = o.task_id
            JOIN group_engagement_targets t ON t.id = o.target_id
            WHERE o.id = ? AND o.task_id = ?
            """,
            (opportunity_id, task_id),
        )
        row = await cursor.fetchone()
        await cursor.close()
        if not row:
            return {"ok": False, "message": "互动机会不存在"}
        current_status = str(row["status"] or "")
        response_account_id = int(row["account_id"] or 0)
        if action == "reject":
            if current_status not in {"pending_review", "failed"}:
                return {"ok": False, "message": "当前状态不能拒绝"}
            await db.execute("UPDATE group_engagement_opportunities SET status = 'rejected', updated_at = CURRENT_TIMESTAMP WHERE id = ?", (opportunity_id,))
        else:
            allowed_status = "failed" if action == "retry" else "pending_review"
            if current_status != allowed_status:
                return {"ok": False, "message": "当前状态不能批准或重试"}
            text = str(payload.get("draft_text") or row["draft_text"] or "").strip()
            if not text:
                return {"ok": False, "message": "发送内容不能为空"}
            use_reply = bool(payload.get("use_reply_reference", row["use_reply_reference"])) and bool(row["allow_reply_reference"])
            use_mention = bool(payload.get("use_user_mention", row["use_user_mention"])) and bool(row["allow_user_mention"]) and bool(str(row["target_username"] or "").strip())
            retry_account_id = int(row["account_id"] or 0)
            if action == "retry":
                try:
                    retry_account_id = int(payload.get("account_id") or row["account_id"] or 0)
                except (TypeError, ValueError):
                    retry_account_id = 0
                config = _normalize_group_engagement_config({"account_group_ids": _json_load_list(row["account_group_ids"])})
                _, _, retry_error = await _validate_group_engagement_targets(
                    db,
                    {"targets": [{"group_link": str(row["group_link"]), "account_id": retry_account_id}]},
                    config,
                )
                if retry_error:
                    return {"ok": False, "message": f"所选重试账号不可用：{retry_error}"}
                response_account_id = retry_account_id
            await db.execute(
                """
                UPDATE group_engagement_opportunities
                SET account_id = ?, draft_text = ?, use_reply_reference = ?, use_user_mention = ?, status = 'approved', risk_level = 'reviewed', error_message = '', updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
                """,
                (retry_account_id, text, 1 if use_reply else 0, 1 if use_mention else 0, opportunity_id),
            )
            if action == "retry":
                await db.execute(
                    "UPDATE group_engagement_targets SET status = 'monitoring', cooldown_until = NULL, error_message = '', updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (int(row["target_id"]),),
                )
        await db.commit()
    return {"ok": True, "status": "rejected" if action == "reject" else "approved", "account_id": response_account_id}


# ============================================================================
# Bulk Join Groups Task Functions
# ============================================================================


def _bulk_join_display_link(normalized_link: str, fallback: str = "") -> str:
    if normalized_link.startswith("tg://"):
        return normalized_link
    return (fallback or "").strip() or f"https://t.me/{normalized_link}"


def _bulk_join_normalized_ids(values: object) -> list[int]:
    result: list[int] = []
    for value in values or []:
        try:
            item = int(value)
        except (TypeError, ValueError):
            continue
        if item > 0 and item not in result:
            result.append(item)
    return result


async def _bulk_join_expand_account_pool(db: aiosqlite.Connection, account_group_ids: list[int], manual_account_ids: list[int]) -> list[int]:
    account_ids = list(manual_account_ids)
    if account_group_ids:
        placeholders = ",".join("?" for _ in account_group_ids)
        cursor = await db.execute(f"SELECT id FROM accounts WHERE group_id IN ({placeholders}) ORDER BY id ASC", account_group_ids)
        rows = await cursor.fetchall()
        await cursor.close()
        for row in rows:
            account_id = int(row[0] or 0)
            if account_id > 0 and account_id not in account_ids:
                account_ids.append(account_id)
    return account_ids


async def _bulk_join_ensure_resource(db: aiosqlite.Connection, raw_link: str, *, resource_id: int = 0, group_name: str = "") -> dict | None:
    if resource_id > 0:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT * FROM tg_resources WHERE id = ?", (resource_id,))
        row = await cursor.fetchone()
        await cursor.close()
        if row:
            item = dict(row)
            link = str(item.get("link") or "").strip()
            return {"id": int(item["id"]), "link": link, "display_link": str(item.get("display_link") or link), "title": str(item.get("title") or group_name or ""), "tg_chat_id": str(item.get("tg_chat_id") or "")}
    normalized = _normalize_group_link(raw_link)
    if not normalized:
        return None
    db.row_factory = aiosqlite.Row
    cursor = await db.execute("SELECT * FROM tg_resources WHERE link = ?", (normalized,))
    row = await cursor.fetchone()
    await cursor.close()
    if row:
        item = dict(row)
        return {"id": int(item["id"]), "link": normalized, "display_link": str(item.get("display_link") or _bulk_join_display_link(normalized, raw_link)), "title": str(item.get("title") or group_name or ""), "tg_chat_id": str(item.get("tg_chat_id") or "")}
    cursor = await db.execute(
        """
        INSERT INTO tg_resources(kind, link, display_link, title, username, tags, note, source, is_private)
        VALUES ('group', ?, ?, ?, ?, '[]', '', 'bulk_join_groups', ?)
        """,
        (normalized, _bulk_join_display_link(normalized, raw_link), group_name, _infer_group_username(raw_link), 1 if _extract_group_invite_hash(raw_link) else 0),
    )
    inserted_id = int(cursor.lastrowid or 0)
    await cursor.close()
    return {"id": inserted_id, "link": normalized, "display_link": _bulk_join_display_link(normalized, raw_link), "title": group_name, "tg_chat_id": ""}


async def _reconcile_bulk_join_target_statuses(db: aiosqlite.Connection, task_id: int | None = None) -> None:
    where_task = " AND task_id = ?" if task_id is not None else ""
    params: tuple[object, ...] = (task_id,) if task_id is not None else ()
    await db.execute(
        f"""
        UPDATE bulk_join_group_targets
        SET status = CASE
                WHEN success_count >= target_count THEN 'success'
                WHEN status = 'success' AND success_count > 0 THEN 'partial'
                WHEN status = 'success' THEN 'pending'
                ELSE status
            END,
            error_code = CASE WHEN success_count >= target_count OR status = 'success' THEN '' ELSE error_code END,
            error_message = CASE WHEN success_count >= target_count OR status = 'success' THEN '' ELSE error_message END,
            updated_at = CURRENT_TIMESTAMP
        WHERE (
            (success_count >= target_count AND status != 'success')
            OR (success_count < target_count AND status = 'success')
        ){where_task}
        """,
        params,
    )


async def create_bulk_join_groups_task(payload: dict, next_status: str = "draft") -> dict:
    name = str(payload.get("name") or "").strip()
    if not name:
        return {"ok": False, "message": "任务名称为必填项"}
    target_count = max(1, int(payload.get("target_accounts_per_group") or 1))
    account_group_ids = _bulk_join_normalized_ids(payload.get("account_group_ids"))
    manual_account_ids = _bulk_join_normalized_ids(payload.get("account_ids") or payload.get("manual_account_ids"))
    target_inputs = payload.get("targets") or []
    if not target_inputs:
        target_inputs = [{"group_link": link} for link in payload.get("group_links") or []]
    if next_status != "draft" and not target_inputs:
        return {"ok": False, "message": "目标群不能为空"}
    category_block = await check_task_category_quota("bulk_join_groups")
    if category_block:
        return category_block
    feature_block = await check_bulk_join_groups_quota(payload)
    if feature_block:
        return feature_block
    license_block = await check_can_create_task()
    if license_block:
        return license_block
    async with aiosqlite.connect(DB_PATH) as db:
        account_ids = await _bulk_join_expand_account_pool(db, account_group_ids, manual_account_ids)
        if not account_ids:
            return {"ok": False, "message": "请选择账号分组或手动执行账号"}
        cursor = await db.execute(
            """
            INSERT INTO tasks(name, category, behavior_mode, description, group_links, account_ids, status, created_at, updated_at)
            VALUES (?, 'bulk_join_groups', 'bulk_join_groups', ?, ?, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
            """,
            (name, str(payload.get("description") or "").strip(), json.dumps([str((item or {}).get("group_link") or "") for item in target_inputs if isinstance(item, dict)], ensure_ascii=True), json.dumps(account_ids, ensure_ascii=True), next_status),
        )
        task_id = int(cursor.lastrowid or 0)
        await cursor.close()
        await db.execute(
            """
            INSERT INTO bulk_join_group_task_configs(task_id, target_accounts_per_group, join_interval_seconds, max_concurrent_accounts, account_group_ids, manual_account_ids, enable_account_rotation, account_cooldown_hours, rotation_check_interval_seconds)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (task_id, target_count, max(1, int(payload.get("join_interval_seconds") or 60)), max(1, int(payload.get("max_concurrent_accounts") or 1)), json.dumps(account_group_ids, ensure_ascii=True), json.dumps(manual_account_ids, ensure_ascii=True), 1 if payload.get("enable_account_rotation", True) else 0, max(0, int(payload.get("account_cooldown_hours") or 6)), max(60, int(payload.get("rotation_check_interval_seconds") or 1800))),
        )
        inserted_targets = 0
        seen_links: set[str] = set()
        for raw in target_inputs:
            if not isinstance(raw, dict):
                continue
            resource = await _bulk_join_ensure_resource(db, str(raw.get("group_link") or raw.get("link") or ""), resource_id=int(raw.get("tg_resource_id") or raw.get("resource_id") or 0), group_name=str(raw.get("group_name") or raw.get("title") or ""))
            if not resource or not resource["link"] or resource["link"] in seen_links:
                continue
            seen_links.add(resource["link"])
            await db.execute(
                """
                INSERT OR IGNORE INTO bulk_join_group_targets(task_id, tg_resource_id, group_link, display_link, group_name, tg_chat_id, target_count)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (task_id, resource["id"], resource["link"], resource["display_link"], resource["title"], resource["tg_chat_id"], target_count),
            )
            inserted_targets += 1
        for account_id in account_ids:
            await db.execute("INSERT OR IGNORE INTO bulk_join_group_account_states(task_id, account_id, status) VALUES (?, ?, 'pending')", (task_id, account_id))
        await _append_event_log(db, level="info", event_type="bulk_join_groups_task_saved", message=f"批量加群任务已创建: {name}", details={"task_id": task_id, "targets": inserted_targets, "accounts": len(account_ids), "status": next_status})
        await db.commit()
    return {"ok": True, "id": task_id}


async def update_bulk_join_groups_task(task_id: int, payload: dict, next_status: str = "draft") -> dict:
    name = str(payload.get("name") or "").strip()
    if not name:
        return {"ok": False, "message": "任务名称为必填项"}
    target_count = max(1, int(payload.get("target_accounts_per_group") or 1))
    account_group_ids = _bulk_join_normalized_ids(payload.get("account_group_ids"))
    manual_account_ids = _bulk_join_normalized_ids(payload.get("account_ids") or payload.get("manual_account_ids"))
    target_inputs = payload.get("targets") or [{"group_link": link} for link in payload.get("group_links") or []]
    feature_block = await check_bulk_join_groups_quota(payload)
    if feature_block:
        return feature_block
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute("SELECT status FROM tasks WHERE id = ?", (task_id,))
        row = await cursor.fetchone()
        await cursor.close()
        if not row:
            return {"ok": False, "message": "任务不存在"}
        if str(row[0] or "") == "running":
            return {"ok": False, "message": "运行中的任务不能编辑"}
        account_ids = await _bulk_join_expand_account_pool(db, account_group_ids, manual_account_ids)
        if not account_ids:
            return {"ok": False, "message": "请选择账号分组或手动执行账号"}
        await db.execute("UPDATE tasks SET name = ?, description = ?, group_links = ?, account_ids = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?", (name, str(payload.get("description") or "").strip(), json.dumps([str((item or {}).get("group_link") or "") for item in target_inputs if isinstance(item, dict)], ensure_ascii=True), json.dumps(account_ids, ensure_ascii=True), task_id))
        await db.execute(
            """
            INSERT INTO bulk_join_group_task_configs(task_id, target_accounts_per_group, join_interval_seconds, max_concurrent_accounts, account_group_ids, manual_account_ids, enable_account_rotation, account_cooldown_hours, rotation_check_interval_seconds)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(task_id) DO UPDATE SET target_accounts_per_group = excluded.target_accounts_per_group, join_interval_seconds = excluded.join_interval_seconds, max_concurrent_accounts = excluded.max_concurrent_accounts, account_group_ids = excluded.account_group_ids, manual_account_ids = excluded.manual_account_ids, enable_account_rotation = excluded.enable_account_rotation, account_cooldown_hours = excluded.account_cooldown_hours, rotation_check_interval_seconds = excluded.rotation_check_interval_seconds, updated_at = CURRENT_TIMESTAMP
            """,
            (task_id, target_count, max(1, int(payload.get("join_interval_seconds") or 60)), max(1, int(payload.get("max_concurrent_accounts") or 1)), json.dumps(account_group_ids, ensure_ascii=True), json.dumps(manual_account_ids, ensure_ascii=True), 1 if payload.get("enable_account_rotation", True) else 0, max(0, int(payload.get("account_cooldown_hours") or 6)), max(60, int(payload.get("rotation_check_interval_seconds") or 1800))),
        )
        # Fetch existing targets to preserve progress
        cursor = await db.execute("SELECT id, tg_resource_id, group_link FROM bulk_join_group_targets WHERE task_id = ?", (task_id,))
        existing_targets = {(int(row[1] or 0), str(row[2] or "")): int(row[0] or 0) for row in await cursor.fetchall()}
        await cursor.close()
        # Build new target set and collect resources
        new_targets: dict[tuple[int, str], dict] = {}
        seen_links: set[str] = set()
        for raw in target_inputs:
            if not isinstance(raw, dict):
                continue
            resource = await _bulk_join_ensure_resource(db, str(raw.get("group_link") or raw.get("link") or ""), resource_id=int(raw.get("tg_resource_id") or raw.get("resource_id") or 0), group_name=str(raw.get("group_name") or raw.get("title") or ""))
            if not resource or not resource["link"] or resource["link"] in seen_links:
                continue
            seen_links.add(resource["link"])
            key = (resource["id"], resource["link"])
            new_targets[key] = resource
        # Delete removed targets and their attempts
        for key in existing_targets:
            if key not in new_targets:
                target_id = existing_targets[key]
                await db.execute("DELETE FROM bulk_join_group_attempts WHERE task_id = ? AND target_id = ?", (task_id, target_id))
                await db.execute("DELETE FROM bulk_join_group_targets WHERE task_id = ? AND id = ?", (task_id, target_id))
        # Insert or update targets (preserve progress for retained, insert new as pending)
        for key, resource in new_targets.items():
            resource_id, group_link = key
            if key in existing_targets:
                # Retained target: preserve counters and reconcile its status below.
                await db.execute(
                    """
                    UPDATE bulk_join_group_targets
                    SET display_link = ?, group_name = ?, tg_chat_id = ?, target_count = ?, updated_at = CURRENT_TIMESTAMP
                    WHERE task_id = ? AND tg_resource_id = ? AND group_link = ?
                    """,
                    (resource["display_link"], resource["title"], resource["tg_chat_id"], target_count, task_id, resource_id, group_link),
                )
            else:
                # New target: insert as pending
                await db.execute("INSERT INTO bulk_join_group_targets(task_id, tg_resource_id, group_link, display_link, group_name, tg_chat_id, target_count, status, success_count) VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', 0)", (task_id, resource["id"], resource["link"], resource["display_link"], resource["title"], resource["tg_chat_id"], target_count))
        # Reconcile account states: add new accounts, keep existing accounts, remove accounts no longer in pool
        cursor = await db.execute("SELECT account_id FROM bulk_join_group_account_states WHERE task_id = ?", (task_id,))
        existing_accounts = {int(row[0] or 0) for row in await cursor.fetchall()}
        await cursor.close()
        new_accounts = set(account_ids)
        # Remove accounts no longer in pool
        for account_id in existing_accounts - new_accounts:
            await db.execute("DELETE FROM bulk_join_group_account_states WHERE task_id = ? AND account_id = ?", (task_id, account_id))
        # Add new accounts as pending
        for account_id in new_accounts - existing_accounts:
            await db.execute("INSERT OR IGNORE INTO bulk_join_group_account_states(task_id, account_id, status) VALUES (?, ?, 'pending')", (task_id, account_id))
        if new_accounts - existing_accounts:
            # Exhaustion is not a permanent link failure. The added accounts
            # must get a chance to fill the shortfall without resetting history.
            await db.execute("""UPDATE bulk_join_group_targets
                SET status='pending',error_code='',error_message='',updated_at=CURRENT_TIMESTAMP
                WHERE task_id=? AND status='failed' AND error_code='NO_ELIGIBLE_ACCOUNT'
                  AND success_count<target_count""", (task_id,))
        await _reconcile_bulk_join_target_statuses(db, task_id)
        await db.commit()
    return {"ok": True, "updated": 1}


async def fetch_bulk_join_groups_config(task_id: int) -> dict | None:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT c.*, t.* FROM tasks t LEFT JOIN bulk_join_group_task_configs c ON c.task_id = t.id WHERE t.id = ? AND t.category = 'bulk_join_groups'", (task_id,))
        row = await cursor.fetchone()
        await cursor.close()
    if not row:
        return None
    item = _decode_bulk_join_config_row(dict(row))
    item["id"] = task_id
    item["status"] = str(row["status"] or "")
    return item


async def _bulk_join_target_progress(db, task_id: int, status: str = "") -> list[dict]:
    sql = memberships.BULK_COVERAGE + "SELECT * FROM coverage"
    params = [json.dumps([task_id])]
    if status:
        sql += " WHERE effective_status=?"
        params.append(status)
    targets = await lists.rows(db, sql + " ORDER BY id", params)
    for target in targets:
        target["success_count"] = target.pop("effective_count")
        target["status"] = target.pop("effective_status")
        if ((target["status"] == "success" and target["error_code"] in {"TARGET_UNMET", "NO_ELIGIBLE_ACCOUNT", "MEMBERSHIP_MUTED"})
                or (target["restricted_account_count"] and target["error_code"] == "ALREADY_JOINED")):
            target["error_code"] = target["error_message"] = ""
    return targets


async def fetch_bulk_join_groups_targets(task_id: int, status: str = "") -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        targets = await _bulk_join_target_progress(db, task_id, status)
    return {"ok": True, "items": targets, "total": len(targets)}


async def fetch_bulk_join_groups_task_detail(task_id: int) -> dict:
    config = await fetch_bulk_join_groups_config(task_id)
    if not config:
        return {"ok": False, "message": "任务不存在"}
    targets = await fetch_bulk_join_groups_targets(task_id)
    return {"ok": True, **config, "targets": targets["items"]}


async def fetch_bulk_join_groups_progress(task_id: int) -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        targets = await _bulk_join_target_progress(db, task_id)
    total = len(targets)
    counts = {key: sum(t["status"] == key for t in targets) for key in ("success", "partial", "failed")}
    done = sum(counts.values())
    return {"ok": True, "total": total, **counts,
            "pending": sum(t["status"] in ("pending", "running") for t in targets),
            "joined_accounts": sum(t["success_count"] for t in targets),
            "target_accounts": sum(t["target_count"] for t in targets),
            "progress": round((done / total) * 100, 1) if total else 0, "targets": targets}


async def reset_bulk_join_groups_runtime(task_id: int) -> dict:
    terminal_placeholders = ",".join("?" for _ in BULK_JOIN_NON_RETRYABLE_TARGET_ERROR_CODES)
    async with aiosqlite.connect(DB_PATH) as db:
        task_cursor = await db.execute("SELECT status FROM tasks WHERE id = ? AND category = 'bulk_join_groups'", (task_id,))
        task_row = await task_cursor.fetchone()
        await task_cursor.close()
        if task_row is None:
            return {"ok": False, "message": "批量加群任务不存在"}
        task_status = str(task_row[0] or "").lower()
        if task_status == "running":
            return {"ok": False, "message": "任务运行中不能重置运行时状态，请先停止任务"}
        target_cursor = await db.execute(
            f"""
            SELECT COUNT(*)
            FROM bulk_join_group_targets
            WHERE task_id = ?
              AND status IN ('running', 'failed', 'partial')
              AND COALESCE(error_code, '') NOT IN ({terminal_placeholders})
            """,
            (task_id, *BULK_JOIN_NON_RETRYABLE_TARGET_ERROR_CODES),
        )
        reset_targets = int((await target_cursor.fetchone())[0] or 0)
        await target_cursor.close()
        attempt_cursor = await db.execute(
            f"""
            SELECT COUNT(*)
            FROM bulk_join_group_attempts a
            LEFT JOIN bulk_join_group_targets t ON t.id = a.target_id AND t.task_id = a.task_id
            WHERE a.task_id = ?
              AND a.status NOT IN ('success')
              AND COALESCE(t.error_code, '') NOT IN ({terminal_placeholders})
            """,
            (task_id, *BULK_JOIN_NON_RETRYABLE_TARGET_ERROR_CODES),
        )
        deleted_attempts = int((await attempt_cursor.fetchone())[0] or 0)
        await attempt_cursor.close()
        account_cursor = await db.execute("SELECT COUNT(*) FROM bulk_join_group_account_states WHERE task_id = ?", (task_id,))
        reset_accounts = int((await account_cursor.fetchone())[0] or 0)
        await account_cursor.close()
        await db.execute(
            f"""
            UPDATE bulk_join_group_targets
            SET status = CASE WHEN success_count >= target_count THEN 'success' ELSE 'pending' END,
                error_code = '',
                error_message = '',
                updated_at = CURRENT_TIMESTAMP
            WHERE task_id = ?
              AND status IN ('running', 'failed', 'partial')
              AND COALESCE(error_code, '') NOT IN ({terminal_placeholders})
            """,
            (task_id, *BULK_JOIN_NON_RETRYABLE_TARGET_ERROR_CODES),
        )
        await db.execute(
            f"""
            DELETE FROM bulk_join_group_attempts
            WHERE task_id = ?
              AND status NOT IN ('success')
              AND target_id NOT IN (
                  SELECT id
                  FROM bulk_join_group_targets
                  WHERE task_id = ?
                    AND COALESCE(error_code, '') IN ({terminal_placeholders})
              )
            """,
            (task_id, task_id, *BULK_JOIN_NON_RETRYABLE_TARGET_ERROR_CODES),
        )
        await db.execute("UPDATE bulk_join_group_account_states SET status = 'pending', next_available_at = NULL, floodwait_until = NULL, error_message = '', updated_at = CURRENT_TIMESTAMP WHERE task_id = ?", (task_id,))
        await db.commit()
    return {"ok": True, "reset_targets": reset_targets, "deleted_attempts": deleted_attempts, "reset_accounts": reset_accounts}


async def restore_due_bulk_join_accounts(task_id: int) -> int:
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            """
            UPDATE bulk_join_group_account_states
            SET status = 'pending', next_available_at = NULL, floodwait_until = NULL, error_message = '', updated_at = CURRENT_TIMESTAMP
            WHERE task_id = ? AND status = 'cooldown' AND next_available_at IS NOT NULL AND next_available_at <= CURRENT_TIMESTAMP
            """,
            (task_id,),
        )
        restored = int(cursor.rowcount or 0)
        await cursor.close()
        await db.commit()
    return restored


async def restore_relaxed_bulk_join_risk_blocks(task_id: int) -> dict:
    """Release persisted risk blocks only when the account passes the current policy."""
    terminal_placeholders = ",".join("?" for _ in BULK_JOIN_NON_RETRYABLE_TARGET_ERROR_CODES)
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            """
            SELECT s.account_id, s.error_message
            FROM bulk_join_group_account_states s
            WHERE s.task_id = ?
              AND (
                s.error_message LIKE '已达 join 每日上限 %'
                OR s.error_message = '账号处于隔离/冷启动模板，禁止写操作'
                OR EXISTS (
                    SELECT 1
                    FROM bulk_join_group_attempts a
                    WHERE a.task_id = s.task_id
                      AND a.account_id = s.account_id
                      AND a.error_code = 'RISK_BLOCKED'
                )
              )
            ORDER BY s.id ASC
            """,
            (task_id,),
        )
        candidates = await cursor.fetchall()
        await cursor.close()

        restored_accounts = 0
        deleted_attempts = 0
        reset_target_ids: set[int] = set()
        for row in candidates:
            account_id = int(row["account_id"] or 0)
            if account_id <= 0:
                continue
            risk = await _check_account_risk(db, account_id, "group_join")
            if not risk.get("allow"):
                continue

            cursor = await db.execute(
                """
                SELECT target_id
                FROM bulk_join_group_attempts
                WHERE task_id = ? AND account_id = ? AND error_code = 'RISK_BLOCKED'
                """,
                (task_id, account_id),
            )
            blocked_target_ids = {int(item[0] or 0) for item in await cursor.fetchall() if int(item[0] or 0) > 0}
            await cursor.close()
            cursor = await db.execute(
                """
                DELETE FROM bulk_join_group_attempts
                WHERE task_id = ? AND account_id = ? AND error_code = 'RISK_BLOCKED'
                """,
                (task_id, account_id),
            )
            deleted_attempts += int(cursor.rowcount or 0)
            await cursor.close()
            cursor = await db.execute(
                """
                UPDATE bulk_join_group_account_states
                SET status = 'pending', next_available_at = NULL, floodwait_until = NULL,
                    error_message = '', updated_at = CURRENT_TIMESTAMP
                WHERE task_id = ? AND account_id = ?
                """,
                (task_id, account_id),
            )
            restored_accounts += int(cursor.rowcount or 0)
            await cursor.close()
            reset_target_ids.update(blocked_target_ids)

        reset_targets = 0
        if reset_target_ids:
            placeholders = ",".join("?" for _ in reset_target_ids)
            cursor = await db.execute(
                f"""
                UPDATE bulk_join_group_targets
                SET status = CASE WHEN success_count >= target_count THEN 'success' ELSE 'pending' END,
                    error_code = '', error_message = '', updated_at = CURRENT_TIMESTAMP
                WHERE task_id = ? AND id IN ({placeholders})
                  AND COALESCE(error_code, '') NOT IN ({terminal_placeholders})
                """,
                (task_id, *sorted(reset_target_ids), *BULK_JOIN_NON_RETRYABLE_TARGET_ERROR_CODES),
            )
            reset_targets = int(cursor.rowcount or 0)
            await cursor.close()
        await db.commit()
    return {
        "ok": True,
        "restored_accounts": restored_accounts,
        "deleted_attempts": deleted_attempts,
        "reset_targets": reset_targets,
    }


async def fetch_pending_bulk_join_account_ids(task_id: int, limit: int = 20) -> list[int]:
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            """
            SELECT account_id FROM bulk_join_group_account_states
            WHERE task_id = ? AND status = 'pending'
            ORDER BY id ASC LIMIT ?
            """,
            (task_id, max(1, int(limit or 20))),
        )
        rows = await cursor.fetchall()
        await cursor.close()
    return [int(row[0] or 0) for row in rows if int(row[0] or 0) > 0]


async def update_bulk_join_account_state(task_id: int, account_id: int, status: str, *, success_delta: int = 0, failed_delta: int = 0, skipped_delta: int = 0, next_available_at: str | None = None, floodwait_until: str | None = None, error_message: str = "") -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            INSERT INTO bulk_join_group_account_states(task_id, account_id, status)
            VALUES (?, ?, ?)
            ON CONFLICT(task_id, account_id) DO UPDATE SET
                success_count = success_count + ?, failed_count = failed_count + ?, skipped_count = skipped_count + ?,
                status = excluded.status, next_available_at = ?, floodwait_until = ?, error_message = ?, updated_at = CURRENT_TIMESTAMP
            """,
            (task_id, account_id, status, success_delta, failed_delta, skipped_delta, next_available_at, floodwait_until, error_message[:500]),
        )
        await db.commit()


async def claim_next_bulk_join_target(task_id: int, account_id: int, daily_limit: int = 0) -> dict | None:
    terminal_placeholders = ",".join("?" for _ in BULK_JOIN_NON_RETRYABLE_TARGET_ERROR_CODES)
    for _ in range(5):
        db = await aiosqlite.connect(DB_PATH, timeout=30.0)
        db.row_factory = aiosqlite.Row
        try:
            await db.execute("BEGIN IMMEDIATE")
            if daily_limit > 0:
                cursor = await db.execute(
                    "SELECT COUNT(*) FROM bulk_join_group_attempts WHERE date(created_at, 'localtime') = date('now', 'localtime')",
                )
                usage_row = await cursor.fetchone()
                await cursor.close()
                if usage_row and int(usage_row[0] or 0) >= daily_limit:
                    await db.commit()
                    return {"license_blocked": True, "daily_limit": daily_limit}
            cursor = await db.execute(
                f"""
                SELECT t.*
                FROM bulk_join_group_targets t
                WHERE t.task_id = ?
                  AND t.success_count < t.target_count
                  AND (
                    t.success_count + (
                      SELECT COUNT(*) FROM bulk_join_group_attempts running_attempts
                      WHERE running_attempts.task_id = t.task_id
                        AND running_attempts.target_id = t.id
                        AND running_attempts.status = 'running'
                    )
                  ) < t.target_count
                  AND t.status IN ('pending', 'running', 'partial')
                  AND COALESCE(t.error_code, '') NOT IN ({terminal_placeholders})
                  AND NOT EXISTS (
                    SELECT 1 FROM bulk_join_group_attempts a
                    WHERE a.task_id = t.task_id AND a.target_id = t.id AND a.account_id = ?
                  )
                  AND NOT EXISTS (
                    SELECT 1 FROM account_joined_groups g
                    -- Muted accounts are still members: never ask them to join again.
                    WHERE g.account_id = ? AND g.status = 'active' AND {memberships.TARGET_MATCH}
                  )
                ORDER BY t.success_count ASC, t.id ASC
                LIMIT 1
                """,
                (task_id, *BULK_JOIN_NON_RETRYABLE_TARGET_ERROR_CODES, account_id, account_id),
            )
            row = await cursor.fetchone()
            await cursor.close()
            if not row:
                await db.commit()
                return None
            target = dict(row)
            await db.execute("UPDATE bulk_join_group_targets SET status = 'running', updated_at = CURRENT_TIMESTAMP WHERE id = ?", (target["id"],))
            await db.execute(
                """
                INSERT OR IGNORE INTO bulk_join_group_attempts(task_id, target_id, account_id, status, started_at)
                VALUES (?, ?, ?, 'running', CURRENT_TIMESTAMP)
                """,
                (task_id, int(target["id"]), account_id),
            )
            await db.commit()
            return target
        except Exception as exc:
            await db.rollback()
            if "database is locked" not in str(exc).lower():
                raise
            await asyncio.sleep(0.2)
        finally:
            await db.close()
    return None


async def _telegram_group_snapshot_from_entity(client: object, entity: object, raw_link: str) -> dict:
    """Read metadata with the same client/entity that successfully read chat messages."""
    from telethon.tl.functions.channels import GetFullChannelRequest
    from telethon.tl.functions.channels import GetParticipantRequest
    from telethon.tl.functions.messages import GetFullChatRequest
    from telethon.tl.types import Channel
    from telethon.tl.types import Chat

    is_channel = isinstance(entity, Channel) or any(
        hasattr(entity, attribute) for attribute in ("broadcast", "megagroup", "gigagroup")
    )
    is_chat = isinstance(entity, Chat) or (not is_channel and bool(getattr(entity, "title", None)))
    member_count = int(getattr(entity, "participants_count", 0) or 0)
    full_chat = None
    try:
        if is_channel:
            full = await client(GetFullChannelRequest(entity))
            full_chat = getattr(full, "full_chat", None)
            member_count = int(getattr(full_chat, "participants_count", None) or member_count or 0)
        elif is_chat:
            full = await client(GetFullChatRequest(getattr(entity, "id", entity)))
            full_chat = getattr(full, "full_chat", None)
            member_count = int(getattr(full_chat, "participants_count", None) or member_count or 0)
    except Exception:
        full_chat = None

    participant = None
    if is_channel:
        try:
            participant_result = await client(GetParticipantRequest(entity, "me"))
            participant = getattr(participant_result, "participant", None)
        except Exception:
            try:
                me = await client.get_me()
                participant_result = await client(GetParticipantRequest(entity, me))
                participant = getattr(participant_result, "participant", None)
            except Exception:
                participant = None

    permission = _group_send_permission_from_entity(entity, full_chat, participant)
    if bool(getattr(entity, "broadcast", False)) and not bool(getattr(entity, "megagroup", False) or getattr(entity, "gigagroup", False)):
        kind = "channel"
    elif bool(getattr(entity, "gigagroup", False)):
        kind = "gigagroup"
    elif bool(getattr(entity, "megagroup", False)) or is_chat:
        kind = "group"
    else:
        kind = "other"
    return {
        "tg_group_id": str(getattr(entity, "id", "") or raw_link),
        "group_name": str(getattr(entity, "title", "") or _infer_group_name_from_link(raw_link)),
        "group_username": str(getattr(entity, "username", "") or _infer_group_username(raw_link)),
        "kind": kind,
        "member_count": member_count,
        "member_verified": _participant_represents_joined(participant)
            and not getattr(participant, "banned_rights", None) and not getattr(entity, "banned_rights", None),
        "member_rights": getattr(participant, "banned_rights", None) or getattr(entity, "banned_rights", None),
        **permission,
    }


async def refresh_tg_resource_from_telegram_entity(
    resource_id: int | None,
    raw_link: str,
    account_id: int,
    client: object,
    entity: object,
) -> dict:
    """Best-effort resource refresh for the successful group-chat preview account."""
    snapshot = await _telegram_group_snapshot_from_entity(client, entity, raw_link)
    kind = _normalize_tg_resource_kind(snapshot.get("kind"))
    base_item = {
        "resource_id": int(resource_id or 0) or None,
        "group_link": str(raw_link or "").strip(),
        "group_name": str(snapshot.get("group_name") or ""),
        "kind": kind,
        "member_count": int(snapshot.get("member_count") or 0),
        "can_send_messages": False if kind == "channel" else snapshot.get("can_send_messages"),
        "send_permission_status": str(snapshot.get("send_permission_status") or "unknown"),
        "send_permission_scope": str(snapshot.get("send_permission_scope") or "unknown"),
        "slow_mode_seconds": int(snapshot.get("slow_mode_seconds") or 0),
        "send_permission_reason": str(snapshot.get("reason") or ""),
    }
    normalized_resource_id = int(resource_id or 0)
    if normalized_resource_id <= 0:
        return {
            "ok": False,
            "error_code": "RESOURCE_ID_MISSING",
            "message": "未关联群资源，已读取聊天但无法保存群基础信息和标签",
            "item": {**base_item, "availability": _availability_from_send_permission(snapshot)},
        }

    availability = _availability_from_send_permission(snapshot)
    can_send_messages = snapshot.get("can_send_messages")
    if str(snapshot.get("send_permission_scope") or "") == "account":
        availability = None
        can_send_messages = None
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        resource_cursor = await db.execute(
            "SELECT link, display_link, tg_chat_id FROM tg_resources WHERE id = ?",
            (normalized_resource_id,),
        )
        resource_row = await resource_cursor.fetchone()
        await resource_cursor.close()
        if not resource_row:
            return {
                "ok": False,
                "error_code": "RESOURCE_NOT_FOUND",
                "message": "关联的群资源不存在，已读取聊天但无法保存群基础信息和标签",
                "item": {**base_item, "availability": _availability_from_send_permission(snapshot)},
            }

        stored_chat_id = str(resource_row["tg_chat_id"] or "").strip()
        live_chat_id = str(snapshot.get("tg_group_id") or "").strip()

        identity_matches = False
        if stored_chat_id and live_chat_id:
            identity_matches = memberships.chat_key(stored_chat_id) == memberships.chat_key(live_chat_id)
        elif not stored_chat_id:
            requested_link = _normalize_group_link(raw_link)
            resource_links = {
                _normalize_group_link(str(resource_row["link"] or "")),
                _normalize_group_link(str(resource_row["display_link"] or "")),
            }
            live_username = _normalize_group_link(str(snapshot.get("group_username") or ""))
            identity_matches = bool(requested_link and requested_link in resource_links) or bool(
                live_username and live_username in resource_links
            )
        if not identity_matches:
            return {
                "ok": False,
                "error_code": "RESOURCE_ID_MISMATCH",
                "message": "关联的群资源与当前聊天不匹配，已阻止基础信息和标签访问",
                "item": {**base_item, "availability": _availability_from_send_permission(snapshot)},
            }

        cursor = await db.execute(
            """
            UPDATE tg_resources
            SET title = COALESCE(NULLIF(?, ''), title),
                kind = COALESCE(NULLIF(?, ''), kind),
                member_count = ?,
                availability = COALESCE(?, availability),
                can_send_messages = COALESCE(?, can_send_messages),
                group_mute_confirmed = COALESCE(?, group_mute_confirmed),
                slow_mode_seconds = ?,
                last_checked_at = CURRENT_TIMESTAMP,
                last_checked_by_account_id = ?,
                updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (
                base_item["group_name"],
                kind,
                base_item["member_count"],
                availability,
                0 if kind == "channel" else (None if can_send_messages is None else (1 if can_send_messages else 0)),
                None if availability is None else int(availability == "muted" and base_item["send_permission_scope"] == "group"),
                base_item["slow_mode_seconds"],
                account_id,
                normalized_resource_id,
            ),
        )
        updated = int(cursor.rowcount or 0)
        await cursor.close()
        if not updated:
            return {
                "ok": False,
                "error_code": "RESOURCE_NOT_FOUND",
                "message": "关联的群资源不存在，已读取聊天但无法保存群基础信息和标签",
                "item": {**base_item, "availability": _availability_from_send_permission(snapshot)},
            }
        if live_chat_id and base_item["send_permission_scope"] == "account" and base_item["send_permission_status"] == "muted":
            await memberships.set_restriction(db, memberships.restriction_until(snapshot.get("member_rights")), account_id, live_chat_id)
        elif live_chat_id and snapshot.get("member_verified") and can_send_messages is True:
            # A group-wide can_send bit, on its own, does not verify this account.
            await memberships.set_restriction(db, None, account_id, live_chat_id)
        await db.commit()
        row_cursor = await db.execute(
            "SELECT title, kind, member_count, availability, can_send_messages, slow_mode_seconds, last_checked_at FROM tg_resources WHERE id = ?",
            (normalized_resource_id,),
        )
        row = await row_cursor.fetchone()
        await row_cursor.close()
        preview_target = {"tg_resource_id": normalized_resource_id}
        await _annotate_asset_send_restrictions(db, [preview_target])
    confirmed = dict(row) if row else {}
    return {
        "ok": True,
        "item": {
            **base_item,
            "send_exclusion_reason": preview_target["send_exclusion_reason"],
            "group_name": str(confirmed.get("title") or base_item["group_name"]),
            "kind": str(confirmed.get("kind") or kind),
            "member_count": int(confirmed.get("member_count") or 0),
            "availability": str(confirmed.get("availability") or "unknown"),
            "can_send_messages": bool(confirmed.get("can_send_messages")),
            "slow_mode_seconds": int(confirmed.get("slow_mode_seconds") or 0),
            "last_checked_at": str(confirmed.get("last_checked_at") or ""),
        },
    }


async def update_bulk_join_attempt_result(task_id: int, target_id: int, account_id: int, status: str, *, error_code: str = "", error_message: str = "", floodwait_until: str = "", group_entity: object | None = None) -> bool:
    """Record the actual attempt and report whether it adds usable coverage."""
    success_delta = 1 if status == "success" else 0
    failed_delta = 1 if status == "failed" else 0
    skipped_delta = 1 if status == "skipped" else 0
    entity_title = str(getattr(group_entity, "title", "") or "") if group_entity else ""
    entity_tg_chat_id = str(getattr(group_entity, "id", "") or "") if group_entity else ""
    entity_member_count = int(getattr(group_entity, "participants_count", 0) or 0) if group_entity else 0
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        await db.execute("BEGIN IMMEDIATE")
        cursor = await db.execute("SELECT success_count, target_count FROM bulk_join_group_targets WHERE id=? AND task_id=?", (target_id, task_id))
        row = await cursor.fetchone()
        await cursor.close()
        if not row:
            return False
        if success_delta and (_banned_rights_block_text(getattr(group_entity, "banned_rights", None))
                              or await memberships.restricted_for_target(db, target_id, account_id)):
            success_delta = 0
            error_code = "MEMBERSHIP_MUTED"
            error_message = "已在群内，但该账号被禁言或受限，不计入有效覆盖"
        await db.execute(
            """
            UPDATE bulk_join_group_attempts
            SET status = ?, error_code = ?, error_message = ?, floodwait_until = ?, completed_at = CURRENT_TIMESTAMP, updated_at = CURRENT_TIMESTAMP
            WHERE task_id = ? AND target_id = ? AND account_id = ?
            """,
            (status, error_code, error_message[:500], floodwait_until, task_id, target_id, account_id),
        )
        next_success = int(row["success_count"] or 0) + success_delta
        target_count = int(row["target_count"] or 1)
        target_status = "success" if next_success >= target_count else "running"
        if status == "failed":
            if error_code in BULK_JOIN_NON_RETRYABLE_TARGET_ERROR_CODES:
                target_status = "partial" if next_success > 0 else "failed"
            else:
                target_status = "partial" if next_success > 0 else "running"
        elif status == "skipped":
            target_status = "running"
        await db.execute(
            """
            UPDATE bulk_join_group_targets
            SET success_count = success_count + ?, failed_count = failed_count + ?, skipped_count = skipped_count + ?,
                status = ?, error_code = ?, error_message = ?,
                group_name = COALESCE(NULLIF(?, ''), group_name),
                tg_chat_id = COALESCE(NULLIF(?, ''), tg_chat_id),
                updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (success_delta, failed_delta, skipped_delta, target_status, error_code, error_message[:500], entity_title, entity_tg_chat_id, target_id),
        )
        if entity_tg_chat_id:
            cursor = await db.execute("SELECT tg_resource_id FROM bulk_join_group_targets WHERE id = ?", (target_id,))
            resource_row = await cursor.fetchone()
            await cursor.close()
            resource_id = int(resource_row[0] or 0) if resource_row else 0
            if resource_id:
                await db.execute(
                    """
                    UPDATE tg_resources
                    SET title = COALESCE(NULLIF(?, ''), title), tg_chat_id = COALESCE(NULLIF(?, ''), tg_chat_id), member_count = CASE WHEN ? > 0 THEN ? ELSE member_count END, last_checked_at = CURRENT_TIMESTAMP, last_checked_by_account_id = ?, updated_at = CURRENT_TIMESTAMP
                    WHERE id = ?
                    """,
                    (entity_title, entity_tg_chat_id, entity_member_count, entity_member_count, account_id, resource_id),
                )
        await db.commit()
    return bool(success_delta)


async def finalize_unmet_bulk_join_targets(task_id: int) -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            """
            UPDATE bulk_join_group_targets
            SET status = CASE WHEN success_count > 0 THEN 'partial' ELSE 'failed' END,
                error_code = CASE WHEN success_count > 0 THEN 'TARGET_UNMET' ELSE 'NO_ELIGIBLE_ACCOUNT' END,
                error_message = CASE WHEN success_count > 0 THEN '候选账号不足，未达到目标覆盖数' ELSE '没有可用候选账号完成该群覆盖' END,
                updated_at = CURRENT_TIMESTAMP
            WHERE task_id = ? AND success_count < target_count AND status IN ('pending', 'running')
            """,
            (task_id,),
        )
        updated = int(cursor.rowcount or 0)
        await cursor.close()
        await db.commit()
    return {"ok": True, "updated": updated}


# ============================================================================
# Bulk Invite Task Functions
# ============================================================================


def _clean_optional_tg_text(value: object) -> str:
    text = str(value or "").strip()
    return "" if text.lower() in {"none", "null"} else text


async def _enrich_bulk_invite_contact(db: aiosqlite.Connection, contact: dict) -> dict:
    """Fill telegram_user_id/access_hash from contact stores when only identity is provided."""
    target_identity = _clean_optional_tg_text(contact.get("target_identity") or contact.get("username") or contact.get("telegram_user_id"))
    username = _clean_optional_tg_text(contact.get("username"))
    telegram_user_id = _clean_optional_tg_text(contact.get("telegram_user_id"))
    display_name = _clean_optional_tg_text(contact.get("display_name"))
    access_hash = _clean_optional_tg_text(contact.get("access_hash"))
    if not target_identity:
        return {**contact, "target_identity": ""}

    lookup_row = None
    lookup_table = ""
    if int(contact.get("source_id") or 0) > 0 and str(contact.get("source") or "").strip() in {"contacts", "customers"}:
        lookup_table = str(contact.get("source") or "").strip()
        cursor = await db.execute(
            f"SELECT telegram_user_id, username, display_name, access_hash FROM {lookup_table} WHERE id = ?",
            (int(contact.get("source_id") or 0),),
        )
        lookup_row = await cursor.fetchone()
        await cursor.close()

    if lookup_row is None:
        normalized_identity = target_identity.lstrip("@")
        if normalized_identity.isdigit():
            for table in ("contacts", "customers"):
                cursor = await db.execute(
                    f"SELECT telegram_user_id, username, display_name, access_hash FROM {table} WHERE telegram_user_id = ? LIMIT 1",
                    (normalized_identity,),
                )
                lookup_row = await cursor.fetchone()
                await cursor.close()
                if lookup_row:
                    lookup_table = table
                    break
        else:
            for table in ("contacts", "customers"):
                cursor = await db.execute(
                    f"SELECT telegram_user_id, username, display_name, access_hash FROM {table} WHERE lower(username) = lower(?) LIMIT 1",
                    (normalized_identity,),
                )
                lookup_row = await cursor.fetchone()
                await cursor.close()
                if lookup_row:
                    lookup_table = table
                    break

    if lookup_row:
        telegram_user_id = telegram_user_id or _clean_optional_tg_text(lookup_row[0])
        username = username or _clean_optional_tg_text(lookup_row[1])
        display_name = display_name or _clean_optional_tg_text(lookup_row[2])
        access_hash = access_hash or _clean_optional_tg_text(lookup_row[3])

    source = str(contact.get("source") or "manual").strip() or "manual"
    if source == "manual" and lookup_table:
        source = lookup_table
    return {
        **contact,
        "source": source,
        "target_identity": target_identity,
        "telegram_user_id": telegram_user_id,
        "username": username,
        "display_name": display_name,
        "access_hash": access_hash,
    }


async def create_bulk_invite_task(payload: dict, next_status: str) -> dict:
    """创建批量邀请建群任务"""
    name = str(payload.get("name") or "").strip()
    if not name:
        return {"ok": False, "message": "任务名称为必填项"}
    
    license_block = await check_can_create_task()
    if license_block:
        return license_block
    category_block = await check_task_category_quota("bulk_invite")
    if category_block:
        return category_block
    
    # 提取联系人列表
    contacts = payload.get("contacts") or []
    if not contacts:
        # 兼容旧格式 contact_list
        contact_list = payload.get("contact_list") or []
        contacts = [{"source": "manual", "target_identity": identity} for identity in contact_list if identity]
    
    if not contacts and next_status != "draft":
        return {"ok": False, "message": "联系人列表不能为空"}
    
    rotation_check_interval_seconds = int(payload.get("rotation_check_interval_seconds") or BULK_INVITE_MIN_ROTATION_CHECK_SECONDS)
    account_cooldown_hours = int(payload.get("account_cooldown_hours") or 6)
    if rotation_check_interval_seconds < BULK_INVITE_MIN_ROTATION_CHECK_SECONDS:
        return {"ok": False, "message": "冷却检查间隔最小为30分钟"}
    if account_cooldown_hours * 3600 <= rotation_check_interval_seconds:
        return {"ok": False, "message": "账号冷却时间必须大于冷却检查间隔"}

    # 提取账号列表
    account_ids = payload.get("account_ids") or []
    if not account_ids:
        return {"ok": False, "message": "执行账号列表不能为空"}
    target_kind = _normalize_bulk_invite_target_kind(payload.get("target_kind"))
    target_check = await _validate_bulk_invite_target_kind(payload, account_ids, target_kind)
    if not target_check.get("ok"):
        return target_check
    deputy_admin_ids = [int(item) for item in (payload.get("deputy_admin_ids") or []) if item]
    account_prepare_strategy = str(payload.get("account_prepare_strategy") or "auto_join_admin").strip() or "auto_join_admin"
    
    async with aiosqlite.connect(DB_PATH) as db:
        # 1. 创建主任务记录
        cursor = await db.execute(
            """
            INSERT INTO tasks(name, category, behavior_mode, description, group_links, account_ids, status, created_at, updated_at)
            VALUES (?, 'bulk_invite', 'bulk_invite', ?, ?, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
            """,
            (
                name,
                str(payload.get("description") or "").strip(),
                json.dumps([payload.get("group_link", "")]),
                json.dumps(account_ids),
                next_status,
            ),
        )
        task_id = int(cursor.lastrowid)
        await cursor.close()
        
        # 2. 创建批量邀请配置
        await db.execute(
            """
            INSERT INTO bulk_invite_task_configs(
                task_id, target_kind, group_link, group_name, member_count, creator_account_id, account_group_id,
                invites_per_account, invite_interval_seconds, max_concurrent_accounts,
                exclude_in_group, exclude_privacy_restricted, require_username,
                account_prepare_strategy, deputy_admin_ids, join_interval_seconds,
                admin_setup_interval_seconds, bootstrap_admin_count, enable_prepare_accounts,
                enable_account_rotation, account_cooldown_hours, rotation_check_interval_seconds
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                task_id,
                target_kind,
                str(payload.get("group_link") or "").strip(),
                str(payload.get("group_name") or "").strip(),
                int(payload.get("member_count") or 0),
                int(payload.get("creator_account_id") or 0),
                int(payload.get("account_group_id") or 0),
                int(payload.get("invites_per_account") or 15),
                int(payload.get("invite_interval_seconds") or 60),
                int(payload.get("max_concurrent_accounts") or 30),
                1 if payload.get("exclude_in_group") else 0,
                1 if payload.get("exclude_privacy_restricted") else 0,
                1 if payload.get("require_username") else 0,
                account_prepare_strategy,
                json.dumps(deputy_admin_ids),
                int(payload.get("join_interval_seconds") or 5),
                int(payload.get("admin_setup_interval_seconds") or 3),
                int(payload.get("bootstrap_admin_count") or 10),
                1 if payload.get("enable_prepare_accounts", True) else 0,
                1 if payload.get("enable_account_rotation", True) else 0,
                account_cooldown_hours,
                rotation_check_interval_seconds,
            ),
        )
        
        # 3. 批量插入联系人
        contact_rows = []
        for contact in contacts:
            contact = await _enrich_bulk_invite_contact(db, contact)
            target_identity = str(contact.get("target_identity") or "").strip()
            if not target_identity:
                continue
            contact_rows.append((
                task_id,
                str(contact.get("source") or "manual").strip(),
                int(contact["source_id"]) if contact.get("source_id") else None,
                target_identity,
                str(contact.get("telegram_user_id") or "").strip(),
                str(contact.get("username") or "").strip(),
                str(contact.get("display_name") or "").strip(),
                str(contact.get("access_hash") or "").strip(),
            ))
        
        if contact_rows:
            await db.executemany(
                """
                INSERT INTO bulk_invite_contacts(
                    task_id, source, source_id, target_identity, telegram_user_id, username, display_name, access_hash
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                contact_rows,
            )
        
        await _append_event_log(
            db,
            level="info",
            event_type="task_saved",
            message=f"批量邀请建群任务已创建: {name}",
            details={"task_id": task_id, "status": next_status, "contact_count": len(contact_rows)},
        )
        
        await db.commit()
    
    return {"ok": True, "id": task_id}


async def _validate_bulk_invite_target_kind(payload: dict, account_ids: list[int], target_kind: str) -> dict:
    group_link = str(payload.get("group_link") or "").strip()
    if not group_link:
        return {"ok": False, "message": "目标群/频道链接不能为空"}
    probe_account_ids: list[int] = []
    creator_account_id = int(payload.get("creator_account_id") or 0)
    if creator_account_id > 0:
        probe_account_ids.append(creator_account_id)
    for account_id in account_ids:
        try:
            normalized = int(account_id)
        except (TypeError, ValueError):
            continue
        if normalized > 0 and normalized not in probe_account_ids:
            probe_account_ids.append(normalized)
        if len(probe_account_ids) >= 6:
            break
    snapshot = await refresh_task_group_snapshot(group_link, probe_account_ids)
    if not snapshot.get("ok"):
        return {"ok": False, "message": f"无法确认目标链接类型：{snapshot.get('message') or '请确认链接有效且主控账号可访问'}"}
    item = snapshot.get("item") or {}
    actual_kind = _normalize_tg_resource_kind(item.get("kind"))
    if not _bulk_invite_target_kind_matches(target_kind, actual_kind):
        return {
            "ok": False,
            "message": f"目标类型不一致：你选择的是{_bulk_invite_target_kind_label(target_kind)}，但链接识别为{_bulk_invite_actual_kind_label(actual_kind)}，请修改目标类型或更换链接。",
            "target_kind": target_kind,
            "actual_kind": actual_kind,
        }
    return {"ok": True, "actual_kind": actual_kind, "snapshot": snapshot}


async def update_bulk_invite_task(task_id: int, payload: dict, next_status: str) -> dict:
    """更新批量邀请建群任务"""
    name = str(payload.get("name") or "").strip()
    if not name:
        return {"ok": False, "message": "任务名称为必填项"}
    rotation_check_interval_seconds = int(payload.get("rotation_check_interval_seconds") or BULK_INVITE_MIN_ROTATION_CHECK_SECONDS)
    account_cooldown_hours = int(payload.get("account_cooldown_hours") or 6)
    if rotation_check_interval_seconds < BULK_INVITE_MIN_ROTATION_CHECK_SECONDS:
        return {"ok": False, "message": "冷却检查间隔最小为30分钟"}
    if account_cooldown_hours * 3600 <= rotation_check_interval_seconds:
        return {"ok": False, "message": "账号冷却时间必须大于冷却检查间隔"}
    
    async with aiosqlite.connect(DB_PATH) as db:
        # 检查任务是否存在
        status_cursor = await db.execute("SELECT status FROM tasks WHERE id = ?", (task_id,))
        status_row = await status_cursor.fetchone()
        await status_cursor.close()
        
        if not status_row:
            return {"ok": False, "message": "任务不存在"}
        
        current_status = str(status_row[0] or "draft").strip() or "draft"
        
        # 提取联系人列表
        contacts = payload.get("contacts") or []
        if not contacts:
            # 兼容旧格式 contact_list
            contact_list = payload.get("contact_list") or []
            contacts = [{"source": "manual", "target_identity": identity} for identity in contact_list if identity]
        
        # 提取账号列表
        account_ids = payload.get("account_ids") or []
        if not account_ids:
            return {"ok": False, "message": "执行账号列表不能为空"}
        target_kind = _normalize_bulk_invite_target_kind(payload.get("target_kind"))
        target_check = await _validate_bulk_invite_target_kind(payload, account_ids, target_kind)
        if not target_check.get("ok"):
            return target_check
        deputy_admin_ids = [int(item) for item in (payload.get("deputy_admin_ids") or []) if item]
        account_prepare_strategy = str(payload.get("account_prepare_strategy") or "auto_join_admin").strip() or "auto_join_admin"
        
        # 1. 更新主任务记录
        cursor = await db.execute(
            """
            UPDATE tasks
            SET name = ?, description = ?, group_links = ?, account_ids = ?, updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (
                name,
                str(payload.get("description") or "").strip(),
                json.dumps([payload.get("group_link", "")]),
                json.dumps(account_ids),
                task_id,
            ),
        )
        updated = cursor.rowcount
        await cursor.close()
        
        if updated:
            # 2. 更新批量邀请配置
            await db.execute(
                """
                UPDATE bulk_invite_task_configs
                SET target_kind = ?, group_link = ?, group_name = ?, member_count = ?, creator_account_id = ?, account_group_id = ?,
                    invites_per_account = ?, invite_interval_seconds = ?, max_concurrent_accounts = ?,
                    exclude_in_group = ?, exclude_privacy_restricted = ?, require_username = ?,
                    account_prepare_strategy = ?, deputy_admin_ids = ?, join_interval_seconds = ?,
                    admin_setup_interval_seconds = ?, bootstrap_admin_count = ?, enable_prepare_accounts = ?,
                    enable_account_rotation = ?, account_cooldown_hours = ?, rotation_check_interval_seconds = ?,
                    updated_at = CURRENT_TIMESTAMP
                WHERE task_id = ?
                """,
                (
                    target_kind,
                    str(payload.get("group_link") or "").strip(),
                    str(payload.get("group_name") or "").strip(),
                    int(payload.get("member_count") or 0),
                    int(payload.get("creator_account_id") or 0),
                    int(payload.get("account_group_id") or 0),
                    int(payload.get("invites_per_account") or 15),
                    int(payload.get("invite_interval_seconds") or 60),
                    int(payload.get("max_concurrent_accounts") or 30),
                    1 if payload.get("exclude_in_group") else 0,
                    1 if payload.get("exclude_privacy_restricted") else 0,
                    1 if payload.get("require_username") else 0,
                    account_prepare_strategy,
                    json.dumps(deputy_admin_ids),
                    int(payload.get("join_interval_seconds") or 5),
                    int(payload.get("admin_setup_interval_seconds") or 3),
                    int(payload.get("bootstrap_admin_count") or 10),
                    1 if payload.get("enable_prepare_accounts", True) else 0,
                    1 if payload.get("enable_account_rotation", True) else 0,
                    account_cooldown_hours,
                    rotation_check_interval_seconds,
                    task_id,
                ),
            )
            
            preserve_existing_contacts = bool(payload.get("preserve_existing_contacts"))

            # 3. 非运行中的任务允许重建联系人列表。error/stopped 任务也需要能修正联系人后重新启动。
            # 编辑详情只回填前 10000 条时，不能用截断列表覆盖真实联系人池。
            can_replace_contacts = current_status not in {"running", "stopping"}
            replaced_contact_count = 0
            if can_replace_contacts and contacts and not preserve_existing_contacts:
                # 删除旧联系人
                await db.execute("DELETE FROM bulk_invite_contacts WHERE task_id = ?", (task_id,))
                
                # 插入新联系人
                contact_rows = []
                for contact in contacts:
                    contact = await _enrich_bulk_invite_contact(db, contact)
                    target_identity = str(contact.get("target_identity") or "").strip()
                    if not target_identity:
                        continue
                    contact_rows.append((
                        task_id,
                        str(contact.get("source") or "manual").strip(),
                        int(contact["source_id"]) if contact.get("source_id") else None,
                        target_identity,
                        str(contact.get("telegram_user_id") or "").strip(),
                        str(contact.get("username") or "").strip(),
                        str(contact.get("display_name") or "").strip(),
                        str(contact.get("access_hash") or "").strip(),
                    ))
                
                if contact_rows:
                    await db.executemany(
                        """
                        INSERT INTO bulk_invite_contacts(
                            task_id, source, source_id, target_identity, telegram_user_id, username, display_name, access_hash
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        contact_rows,
                    )
                replaced_contact_count = len(contact_rows)
            
            await _append_event_log(
                db,
                level="info",
                event_type="task_saved",
                message=f"批量邀请建群任务已更新: {name}",
                details={"task_id": task_id, "status": current_status, "contact_count": replaced_contact_count if not preserve_existing_contacts else None},
            )
        
        await db.commit()
    
    return {"ok": updated > 0, "updated": updated}


async def fetch_bulk_invite_config(task_id: int) -> dict | None:
    """获取批量邀请任务配置"""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            """
            SELECT * FROM bulk_invite_task_configs WHERE task_id = ?
            """,
            (task_id,),
        )
        row = await cursor.fetchone()
        await cursor.close()
    
    if not row:
        return None
    
    config = dict(row)
    config["target_kind"] = _normalize_bulk_invite_target_kind(config.get("target_kind"))
    config["exclude_in_group"] = bool(config.get("exclude_in_group"))
    config["exclude_privacy_restricted"] = bool(config.get("exclude_privacy_restricted"))
    config["require_username"] = bool(config.get("require_username"))
    config["enable_prepare_accounts"] = bool(config.get("enable_prepare_accounts", 1))
    config["enable_account_rotation"] = bool(config.get("enable_account_rotation", 1))
    config["account_cooldown_hours"] = int(config.get("account_cooldown_hours") or 6)
    config["rotation_check_interval_seconds"] = max(BULK_INVITE_MIN_ROTATION_CHECK_SECONDS, int(config.get("rotation_check_interval_seconds") or BULK_INVITE_MIN_ROTATION_CHECK_SECONDS))
    try:
        deputy_admin_ids = json.loads(str(config.get("deputy_admin_ids") or "[]"))
        config["deputy_admin_ids"] = [int(item) for item in deputy_admin_ids if item]
    except (TypeError, ValueError, json.JSONDecodeError):
        config["deputy_admin_ids"] = []
    return config


async def fetch_bulk_invite_contacts(task_id: int, status: str = "", page: int = 1, page_size: int = 100) -> dict:
    """获取批量邀请任务联系人列表"""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        
        # 构建查询条件
        where_clause = "WHERE task_id = ?"
        params = [task_id]
        
        if status:
            where_clause += " AND status = ?"
            params.append(status)
        
        # 获取总数
        count_cursor = await db.execute(
            f"SELECT COUNT(*) FROM bulk_invite_contacts {where_clause}",
            params,
        )
        total = int((await count_cursor.fetchone())[0] or 0)
        await count_cursor.close()
        
        # 分页查询
        offset = (page - 1) * page_size
        cursor = await db.execute(
            f"""
            SELECT * FROM bulk_invite_contacts
            {where_clause}
            ORDER BY id ASC
            LIMIT ? OFFSET ?
            """,
            (*params, page_size, offset),
        )
        rows = await cursor.fetchall()
        await cursor.close()
    
    items = [dict(row) for row in rows]
    return {"items": items, "total": total, "page": page, "page_size": page_size}


async def append_bulk_invite_contacts(task_id: int, payload: dict) -> dict:
    """向批量邀请任务追加联系人。"""
    contacts = payload.get("contacts") or []
    if not contacts:
        contact_list = payload.get("contact_list") or []
        contacts = [{"source": "manual", "target_identity": identity} for identity in contact_list if identity]
    if not contacts:
        return {"ok": False, "message": "联系人列表不能为空", "inserted": 0}

    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT 1 FROM tasks WHERE id = ?", (task_id,))
        exists = await cursor.fetchone()
        await cursor.close()
        if not exists:
            return {"ok": False, "message": "任务不存在", "inserted": 0}

        existing_cursor = await db.execute(
            """
            SELECT target_identity, username, telegram_user_id
            FROM bulk_invite_contacts
            WHERE task_id = ?
            """,
            (task_id,),
        )
        existing_rows = await existing_cursor.fetchall()
        await existing_cursor.close()
        existing_keys = {
            str(row["target_identity"] or row["username"] or row["telegram_user_id"] or "").strip().lower().lstrip("@")
            for row in existing_rows
        }

        rows = []
        for contact in contacts:
            contact = await _enrich_bulk_invite_contact(db, contact)
            target_identity = str(contact.get("target_identity") or contact.get("username") or contact.get("telegram_user_id") or "").strip()
            key = target_identity.lower().lstrip("@")
            if not target_identity or key in existing_keys:
                continue
            existing_keys.add(key)
            rows.append((
                task_id,
                str(contact.get("source") or "manual").strip(),
                int(contact["source_id"]) if contact.get("source_id") else None,
                target_identity,
                str(contact.get("telegram_user_id") or "").strip(),
                str(contact.get("username") or "").strip(),
                str(contact.get("display_name") or "").strip(),
                str(contact.get("access_hash") or "").strip(),
            ))

        if rows:
            await db.executemany(
                """
                INSERT INTO bulk_invite_contacts(
                    task_id, source, source_id, target_identity, telegram_user_id, username, display_name, access_hash
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                rows,
            )
        count_cursor = await db.execute("SELECT COUNT(*) FROM bulk_invite_contacts WHERE task_id = ?", (task_id,))
        total = int((await count_cursor.fetchone())[0] or 0)
        await count_cursor.close()
        await db.commit()
    return {"ok": True, "inserted": len(rows), "total": total}


async def import_bulk_invite_contacts_by_filter(task_id: int, payload: dict) -> dict:
    """Import contacts into a bulk invite task using server-side filters."""
    source = str(payload.get("source") or "contacts").strip().lower()
    if source not in {"contacts", "customers"}:
        return {"ok": False, "message": "联系人来源无效", "inserted": 0, "total": 0}

    search = str(payload.get("search") or "").strip()
    replace_existing = bool(payload.get("replace_existing"))

    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT name FROM tasks WHERE id = ?", (task_id,))
        task_row = await cursor.fetchone()
        await cursor.close()
        if not task_row:
            return {"ok": False, "message": "任务不存在", "inserted": 0, "total": 0}

        before_cursor = await db.execute("SELECT COUNT(*) FROM bulk_invite_contacts WHERE task_id = ?", (task_id,))
        before_total = int((await before_cursor.fetchone())[0] or 0)
        await before_cursor.close()

        if replace_existing:
            await db.execute("DELETE FROM bulk_invite_contacts WHERE task_id = ?", (task_id,))

        search_condition = ""
        params: list = []
        if search:
            if source == "contacts":
                search_condition = "AND (username LIKE ? OR telegram_user_id LIKE ? OR display_name LIKE ? OR notes LIKE ? OR tags LIKE ?)"
            else:
                search_condition = "AND (username LIKE ? OR telegram_user_id LIKE ? OR display_name LIKE ? OR notes LIKE ? OR tags LIKE ?)"
            params.extend([f"%{search}%"] * 5)

        table = "contacts" if source == "contacts" else "customers"
        source_label = "contacts" if source == "contacts" else "customers"
        insert_sql = f"""
            WITH source_rows AS (
                SELECT
                    id AS source_id,
                    TRIM(username) AS username,
                    TRIM(telegram_user_id) AS telegram_user_id,
                    TRIM(display_name) AS display_name,
                    TRIM(access_hash) AS access_hash,
                    lower(ltrim(TRIM(username), '@')) AS identity_key
                FROM {table}
                WHERE TRIM(username) != ''
                  AND lower(TRIM(username)) NOT IN ('none', 'null')
                  AND NOT (TRIM(username) GLOB '[0-9]*' AND TRIM(username) NOT GLOB '*[^0-9]*')
                  {search_condition}
            ), deduped AS (
                SELECT source_id, username, telegram_user_id, display_name, access_hash, identity_key
                FROM source_rows
                GROUP BY identity_key
            )
            INSERT INTO bulk_invite_contacts(
                task_id, source, source_id, target_identity, telegram_user_id, username, display_name, access_hash
            )
            SELECT ?, ?, source_id, username, telegram_user_id, username, display_name, access_hash
            FROM deduped d
            WHERE d.identity_key != ''
              AND NOT EXISTS (
                  SELECT 1
                  FROM bulk_invite_contacts existing
                  WHERE existing.task_id = ?
                    AND lower(ltrim(TRIM(COALESCE(NULLIF(existing.target_identity, ''), NULLIF(existing.username, ''), existing.telegram_user_id)), '@')) = d.identity_key
              )
        """
        await db.execute(insert_sql, (*params, task_id, source_label, task_id))

        after_cursor = await db.execute("SELECT COUNT(*) FROM bulk_invite_contacts WHERE task_id = ?", (task_id,))
        total = int((await after_cursor.fetchone())[0] or 0)
        await after_cursor.close()
        inserted = max(0, total - (0 if replace_existing else before_total))

        await _append_event_log(
            db,
            level="info",
            event_type="bulk_invite_contacts_import_filter",
            message=f"任务 {task_id} 已按筛选条件从{source_label}导入联系人：新增 {inserted} 个",
            details={"task_id": task_id, "source": source, "search": search, "replace_existing": replace_existing, "inserted": inserted, "total": total},
        )
        await db.commit()

    return {"ok": True, "inserted": inserted, "total": total, "message": f"已导入 {inserted} 个联系人"}


async def delete_bulk_invite_contacts(task_id: int, contact_ids: list[int], clear_all: bool = False) -> dict:
    """删除批量邀请任务中的指定联系人。"""
    if clear_all:
        async with aiosqlite.connect(DB_PATH) as db:
            cursor = await db.execute("DELETE FROM bulk_invite_contacts WHERE task_id = ?", (task_id,))
            deleted = cursor.rowcount
            await db.commit()
        return {"ok": True, "deleted": deleted, "total": 0}
    ids = [int(item) for item in contact_ids if int(item or 0) > 0]
    if not ids:
        return {"ok": False, "message": "请选择要删除的联系人", "deleted": 0}
    placeholders = ",".join("?" for _ in ids)
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            f"DELETE FROM bulk_invite_contacts WHERE task_id = ? AND id IN ({placeholders})",
            (task_id, *ids),
        )
        deleted = cursor.rowcount
        count_cursor = await db.execute("SELECT COUNT(*) FROM bulk_invite_contacts WHERE task_id = ?", (task_id,))
        total = int((await count_cursor.fetchone())[0] or 0)
        await count_cursor.close()
        await db.commit()
    return {"ok": True, "deleted": deleted, "total": total}


async def fetch_bulk_invite_task_detail(task_id: int) -> dict:
    """获取批量邀请任务完整详情，用于前端编辑回填。"""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        task_cursor = await db.execute("SELECT * FROM tasks WHERE id = ?", (task_id,))
        task_row = await task_cursor.fetchone()
        await task_cursor.close()
    if not task_row:
        return {"ok": False, "message": "任务不存在"}
    task = dict(task_row)
    config = await fetch_bulk_invite_config(task_id)
    contacts_result = await fetch_bulk_invite_contacts(task_id, page=1, page_size=100)
    contacts = contacts_result.get("items") or []
    contact_total = int(contacts_result.get("total") or len(contacts))
    contact_list = [
        str(item.get("target_identity") or item.get("username") or item.get("telegram_user_id") or "").strip()
        for item in contacts
        if str(item.get("target_identity") or item.get("username") or item.get("telegram_user_id") or "").strip()
    ]
    try:
        account_ids = json.loads(task.get("account_ids") or "[]")
    except json.JSONDecodeError:
        account_ids = []
    detail = {
        "id": int(task.get("id") or task_id),
        "name": str(task.get("name") or ""),
        "category": "bulk_invite",
        "behavior_mode": "bulk_invite",
        "description": str(task.get("description") or ""),
        "status": str(task.get("status") or "draft"),
        "account_ids": account_ids,
        "contact_list": contact_list,
        "contact_count": contact_total,
        "contact_list_truncated": contact_total > len(contact_list),
    }
    if config:
        detail.update(config)
    return {"ok": True, "item": detail}


async def _check_bulk_invite_execution_accounts_in_group(task_id: int, task_row: aiosqlite.Row | None) -> dict:
    def cached_result(result: dict) -> dict:
        payload = {**result, "checked_at_ts": time.time()}
        _BULK_INVITE_IN_GROUP_STATUS_CACHE[task_id] = payload
        return payload

    if not task_row:
        return cached_result({"in_group_accounts": None, "total_execution_accounts": 0, "checked_accounts": 0, "failed_accounts": 0, "error": "任务不存在"})

    now_ts = time.time()
    cached = _BULK_INVITE_IN_GROUP_STATUS_CACHE.get(task_id)
    if cached and now_ts - float(cached.get("checked_at_ts") or 0) < 45:
        return cached

    group_link = str(task_row["group_link"] or "").strip()
    creator_account_id = int(task_row["creator_account_id"] or 0)
    try:
        account_ids = [int(item) for item in json.loads(task_row["account_ids"] or "[]") if int(item or 0) > 0]
    except (TypeError, ValueError, json.JSONDecodeError):
        account_ids = []
    total_accounts = len(account_ids)
    if not account_ids:
        return cached_result({"in_group_accounts": None, "total_execution_accounts": 0, "checked_accounts": 0, "failed_accounts": 0, "unchecked_accounts": 0, "error": "缺少执行账号"})

    confirmed_ids: set[int] = set()
    placeholders = ",".join("?" for _ in account_ids)
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        await _backfill_bulk_invite_in_group_status(db, task_id)
        await db.commit()
        cursor = await db.execute(
            f"""
            SELECT account_id
            FROM bulk_invite_assignments
            WHERE task_id = ? AND in_group = 1 AND account_id IN ({placeholders})
            """,
            (task_id, *account_ids),
        )
        rows = await cursor.fetchall()
        await cursor.close()
        confirmed_ids = {int(row["account_id"]) for row in rows}

    if not group_link or not creator_account_id:
        return cached_result({
            "in_group_accounts": len(confirmed_ids),
            "total_execution_accounts": total_accounts,
            "checked_accounts": len(confirmed_ids),
            "failed_accounts": 0,
            "unchecked_accounts": max(0, total_accounts - len(confirmed_ids)),
            "error": "" if confirmed_ids else "缺少目标链接或主控账号，无法检查执行账号是否在目标内",
        })

    admin_client = TELEGRAM_CLIENTS.get(creator_account_id)
    if not admin_client or not admin_client.is_connected():
        admin_client = next(
            (
                TELEGRAM_CLIENTS.get(account_id)
                for account_id in account_ids
                if TELEGRAM_CLIENTS.get(account_id) and TELEGRAM_CLIENTS[account_id].is_connected()
            ),
            None,
        )
    if not admin_client or not admin_client.is_connected():
        return cached_result({
            "in_group_accounts": len(confirmed_ids),
            "total_execution_accounts": total_accounts,
            "checked_accounts": len(confirmed_ids),
            "failed_accounts": 0,
            "unchecked_accounts": max(0, total_accounts - len(confirmed_ids)),
            "error": "" if confirmed_ids else "没有在线账号，暂未检查执行账号是否在目标内",
        })

    from telethon.tl.functions.channels import GetParticipantRequest

    try:
        group_entity = await admin_client.get_entity(group_link)
    except Exception as exc:
        return cached_result({
            "in_group_accounts": len(confirmed_ids),
            "total_execution_accounts": total_accounts,
            "checked_accounts": len(confirmed_ids),
            "failed_accounts": 0,
            "unchecked_accounts": max(0, total_accounts - len(confirmed_ids)),
            "error": "" if confirmed_ids else (str(exc).strip() or type(exc).__name__),
        })

    newly_confirmed_ids: list[int] = []
    checked_count = len(confirmed_ids)
    failed_count = 0
    for account_id in account_ids:
        if account_id in confirmed_ids:
            continue
        target_client = TELEGRAM_CLIENTS.get(account_id)
        if not target_client or not target_client.is_connected():
            continue
        try:
            target_user = await target_client.get_me()
            await admin_client(GetParticipantRequest(channel=group_entity, participant=target_user))
            newly_confirmed_ids.append(account_id)
            checked_count += 1
        except Exception as exc:
            error_type = type(exc).__name__
            if "Participant" in error_type or "UserNotParticipant" in error_type or "not a participant" in str(exc).lower():
                checked_count += 1
            else:
                failed_count += 1
        await asyncio.sleep(0.05)

    if newly_confirmed_ids:
        await mark_bulk_invite_accounts_in_group(task_id, newly_confirmed_ids, "online_participant_check")
        confirmed_ids.update(newly_confirmed_ids)

    result = {
        "in_group_accounts": len(confirmed_ids),
        "total_execution_accounts": total_accounts,
        "checked_accounts": checked_count,
        "failed_accounts": failed_count,
        "unchecked_accounts": max(0, total_accounts - checked_count - failed_count),
        "error": "",
        "checked_at_ts": now_ts,
    }
    return cached_result(result)


async def fetch_bulk_invite_records_summary(task_id: int) -> dict:
    """获取批量邀请任务进度汇总"""
    def parse_db_datetime(value: str | None) -> datetime | None:
        if not value:
            return None
        try:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except ValueError:
            return None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)

    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        
        # 统计联系人状态
        cursor = await db.execute(
            """
            SELECT status, COUNT(*) as count
            FROM bulk_invite_contacts
            WHERE task_id = ?
            GROUP BY status
            """,
            (task_id,),
        )
        status_rows = await cursor.fetchall()
        await cursor.close()
        
        status_counts = {row["status"]: row["count"] for row in status_rows}
        
        # 统计账号分配情况
        assignment_cursor = await db.execute(
            """
            SELECT COUNT(*) as total,
                   COALESCE(SUM(CASE WHEN status = 'preparing' THEN 1 ELSE 0 END), 0) as preparing,
                   COALESCE(SUM(CASE WHEN status = 'running' THEN 1 ELSE 0 END), 0) as working,
                   COALESCE(SUM(CASE WHEN status = 'completed' AND (next_available_at IS NULL OR next_available_at <= datetime('now')) THEN 1 ELSE 0 END), 0) as completed,
                   COALESCE(SUM(CASE WHEN status IN ('completed', 'floodwait') AND next_available_at > datetime('now') THEN 1 ELSE 0 END), 0) as cooling,
                   COALESCE(SUM(CASE WHEN status = 'error' THEN 1 ELSE 0 END), 0) as error,
                   COALESCE(SUM(CASE WHEN status = 'floodwait' THEN 1 ELSE 0 END), 0) as floodwait
            FROM bulk_invite_assignments
            WHERE task_id = ?
            """,
            (task_id,),
        )
        assignment_row = await assignment_cursor.fetchone()
        await assignment_cursor.close()
        
        # 获取任务开始时间
        task_cursor = await db.execute(
            """
            SELECT t.started_at, t.status, t.account_ids, c.group_link, c.creator_account_id, c.invite_interval_seconds
            FROM tasks t
            LEFT JOIN bulk_invite_task_configs c ON c.task_id = t.id
            WHERE t.id = ?
            """,
            (task_id,),
        )
        task_row = await task_cursor.fetchone()
        await task_cursor.close()

        started_at = task_row["started_at"] if task_row else None
        runtime_seconds = 0
        now = datetime.now(timezone.utc)
        start_time = parse_db_datetime(started_at)
        if task_row and str(task_row["status"] or "") == "running" and start_time:
            runtime_seconds = max(0, int((now - start_time).total_seconds()))

        invite_interval_seconds = int(task_row["invite_interval_seconds"] or 0) if task_row else 0
        next_invite_at: datetime | None = None
        next_invite_seconds: int | None = None
        if task_row and str(task_row["status"] or "") == "running":
            running_cursor = await db.execute(
                """
                SELECT a.account_id,
                       MAX(c.updated_at) AS last_contact_at
                FROM bulk_invite_assignments a
                LEFT JOIN bulk_invite_contacts c
                  ON c.task_id = a.task_id
                 AND c.assigned_account_id = a.account_id
                 AND c.status IN ('success', 'failed', 'skipped', 'floodwait')
                WHERE a.task_id = ? AND a.status = 'running'
                GROUP BY a.account_id
                """,
                (task_id,),
            )
            running_rows = await running_cursor.fetchall()
            await running_cursor.close()
            if running_rows:
                candidates: list[datetime] = []
                for row in running_rows:
                    last_contact_at = parse_db_datetime(row["last_contact_at"])
                    if last_contact_at:
                        candidates.append(last_contact_at + timedelta(seconds=max(0, invite_interval_seconds)))
                    else:
                        candidates.append(now)
                next_invite_at = min(candidates) if candidates else None
                if next_invite_at:
                    next_invite_seconds = max(0, int((next_invite_at - now).total_seconds()))

    actual_member_count: int | None = None
    actual_member_count_source = ""
    actual_member_count_error = ""
    if task_row:
        group_link = str(task_row["group_link"] or "").strip()
        try:
            account_ids = {int(item) for item in json.loads(task_row["account_ids"] or "[]") if int(item or 0) > 0}
        except (TypeError, ValueError, json.JSONDecodeError):
            account_ids = set()
        creator_account_id = int(task_row["creator_account_id"] or 0)
        if creator_account_id:
            account_ids.add(creator_account_id)
        connected_account_ids = {
            account_id for account_id in account_ids
            if TELEGRAM_CLIENTS.get(account_id) and TELEGRAM_CLIENTS[account_id].is_connected()
        }
        if group_link and connected_account_ids:
            try:
                snapshot = await _fetch_telegram_group_snapshot(group_link, connected_account_ids)
                if snapshot:
                    actual_member_count = int(snapshot.get("member_count") or 0)
                    actual_member_count_source = "telegram_account"
            except Exception as exc:
                actual_member_count_error = str(exc).strip() or type(exc).__name__

    execution_account_group_status = await _check_bulk_invite_execution_accounts_in_group(task_id, task_row)
    
    total = sum(status_counts.values())
    
    return {
        "ok": True,
        "total": total,
        "pending": status_counts.get("pending", 0),
        "assigned": status_counts.get("assigned", 0),
        "running": status_counts.get("running", 0),
        "success": status_counts.get("success", 0),
        "failed": status_counts.get("failed", 0),
        "skipped": status_counts.get("skipped", 0),
        "floodwait": status_counts.get("floodwait", 0),
        "preparing_accounts": assignment_row["preparing"] if assignment_row else 0,
        "working_accounts": assignment_row["working"] if assignment_row else 0,
        "completed_accounts": assignment_row["completed"] if assignment_row else 0,
        "cooling_accounts": assignment_row["cooling"] if assignment_row else 0,
        "error_accounts": assignment_row["error"] if assignment_row else 0,
        "floodwait_accounts": assignment_row["floodwait"] if assignment_row else 0,
        "runtime_seconds": runtime_seconds,
        "next_invite_at": next_invite_at.isoformat() if next_invite_at else "",
        "next_invite_seconds": next_invite_seconds,
        "actual_member_count": actual_member_count,
        "actual_member_count_source": actual_member_count_source,
        "actual_member_count_error": actual_member_count_error,
        "execution_accounts_in_group": execution_account_group_status.get("in_group_accounts"),
        "execution_accounts_total": execution_account_group_status.get("total_execution_accounts", 0),
        "execution_accounts_unchecked": execution_account_group_status.get("unchecked_accounts", 0),
        "execution_accounts_in_group_error": execution_account_group_status.get("error", ""),
    }


async def prepare_bulk_invite_assignments(task_id: int) -> dict:
    """
    简化版：初始化账号分配记录，用于实时获取模式
    
    不再预先分配联系人，只是为每个账号创建初始记录。
    账号在执行时会实时从联系人池中获取。
    """
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        
        # 1. 获取任务配置
        config_cursor = await db.execute(
            "SELECT * FROM bulk_invite_task_configs WHERE task_id = ?",
            (task_id,),
        )
        config_row = await config_cursor.fetchone()
        await config_cursor.close()
        
        if not config_row:
            return {"ok": False, "message": "任务配置不存在"}
        
        config = dict(config_row)
        invites_per_account = int(config.get("invites_per_account") or 15)
        
        # 2. 获取任务的执行账号列表
        task_cursor = await db.execute(
            "SELECT account_ids FROM tasks WHERE id = ?",
            (task_id,),
        )
        task_row = await task_cursor.fetchone()
        await task_cursor.close()
        
        if not task_row:
            return {"ok": False, "message": "任务不存在"}
        
        try:
            account_ids = json.loads(task_row["account_ids"] or "[]")
        except json.JSONDecodeError:
            account_ids = []
        
        if not account_ids:
            return {"ok": False, "message": "执行账号列表为空"}
        
        # 3. 检查是否有待邀请的联系人
        contacts_cursor = await db.execute(
            "SELECT COUNT(*) FROM bulk_invite_contacts WHERE task_id = ? AND status = 'pending'",
            (task_id,),
        )
        pending_contacts_count = int((await contacts_cursor.fetchone())[0] or 0)
        await contacts_cursor.close()
        
        if pending_contacts_count == 0:
            return {"ok": False, "message": "没有待邀请的联系人"}
        
        # 4. 按当前任务账号列表同步分配状态。保留有效冷却记录，避免重启任务清空风控检查节奏。
        placeholders = ",".join("?" for _ in account_ids)
        await db.execute(
            f"DELETE FROM bulk_invite_assignments WHERE task_id = ? AND account_id NOT IN ({placeholders})",
            (task_id, *account_ids),
        )

        assignment_rows = []
        for account_id in account_ids:
            assignment_rows.append((task_id, account_id, invites_per_account))
        
        if assignment_rows:
            await db.executemany(
                """
                INSERT INTO bulk_invite_assignments(task_id, account_id, target_success_count, status)
                VALUES (?, ?, ?, 'pending')
                ON CONFLICT(task_id, account_id) DO UPDATE SET
                    status = CASE
                        WHEN bulk_invite_assignments.status IN ('completed', 'floodwait')
                             AND bulk_invite_assignments.next_available_at IS NOT NULL
                             AND bulk_invite_assignments.next_available_at > datetime('now')
                            THEN bulk_invite_assignments.status
                        ELSE 'pending'
                    END,
                    target_success_count = excluded.target_success_count,
                    started_at = CASE
                        WHEN bulk_invite_assignments.status IN ('completed', 'floodwait')
                             AND bulk_invite_assignments.next_available_at IS NOT NULL
                             AND bulk_invite_assignments.next_available_at > datetime('now')
                            THEN bulk_invite_assignments.started_at
                        ELSE NULL
                    END,
                    completed_at = CASE
                        WHEN bulk_invite_assignments.status IN ('completed', 'floodwait')
                             AND bulk_invite_assignments.next_available_at IS NOT NULL
                             AND bulk_invite_assignments.next_available_at > datetime('now')
                            THEN bulk_invite_assignments.completed_at
                        ELSE NULL
                    END,
                    next_available_at = CASE
                        WHEN bulk_invite_assignments.status IN ('completed', 'floodwait')
                             AND bulk_invite_assignments.next_available_at IS NOT NULL
                             AND bulk_invite_assignments.next_available_at > datetime('now')
                            THEN bulk_invite_assignments.next_available_at
                        ELSE NULL
                    END,
                    error_message = CASE
                        WHEN bulk_invite_assignments.status IN ('completed', 'floodwait')
                             AND bulk_invite_assignments.next_available_at IS NOT NULL
                             AND bulk_invite_assignments.next_available_at > datetime('now')
                            THEN bulk_invite_assignments.error_message
                        ELSE ''
                    END,
                    updated_at = CURRENT_TIMESTAMP
                """,
                assignment_rows,
            )
        
        await db.commit()
    
    return {
        "ok": True,
        "message": f"已初始化 {len(account_ids)} 个账号，待邀请联系人 {pending_contacts_count} 个",
        "total_accounts": len(account_ids),
        "pending_contacts": pending_contacts_count,
    }


async def restore_due_bulk_invite_assignments(task_id: int, normal_target_success_count: int) -> dict:
    """Restore cooled assignments to pending so the runtime can test or reuse them."""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            """
            SELECT account_id, status
            FROM bulk_invite_assignments
            WHERE task_id = ?
              AND status IN ('completed', 'floodwait')
              AND (next_available_at IS NULL OR next_available_at <= datetime('now'))
            ORDER BY id ASC
            """,
            (task_id,),
        )
        rows = await cursor.fetchall()
        await cursor.close()
        if not rows:
            return {"restored": 0, "account_ids": []}

        restored_ids: list[int] = []
        for row in rows:
            account_id = int(row["account_id"] or 0)
            if account_id <= 0:
                continue
            restored_ids.append(account_id)
            target_success_count = max(1, int(normal_target_success_count or 1))
            await db.execute(
                """
                UPDATE bulk_invite_assignments
                SET status = 'pending',
                    target_success_count = ?,
                    started_at = NULL,
                    completed_at = NULL,
                    floodwait_until = NULL,
                    next_available_at = NULL,
                    error_message = '',
                    updated_at = CURRENT_TIMESTAMP
                WHERE task_id = ? AND account_id = ?
                """,
                (target_success_count, task_id, account_id),
            )
        await db.commit()
    return {"restored": len(restored_ids), "account_ids": restored_ids}


async def reset_bulk_invite_account_states(task_id: int) -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            """
            SELECT id, account_id, status
            FROM bulk_invite_assignments
            WHERE task_id = ?
              AND (
                status = 'floodwait'
                OR (status IN ('completed', 'floodwait') AND next_available_at > datetime('now'))
              )
            """,
            (task_id,),
        )
        rows = await cursor.fetchall()
        await cursor.close()
        if not rows:
            return {"ok": True, "reset": 0, "cooling_accounts": 0, "floodwait_accounts": 0, "message": "没有需要重置的冷却或限流账号"}

        assignment_ids = [int(row["id"] or 0) for row in rows if int(row["id"] or 0) > 0]
        if not assignment_ids:
            return {"ok": True, "reset": 0, "cooling_accounts": 0, "floodwait_accounts": 0, "message": "没有需要重置的冷却或限流账号"}
        floodwait_accounts = sum(1 for row in rows if str(row["status"] or "") == "floodwait")
        placeholders = ",".join("?" for _ in assignment_ids)
        await db.execute(
            f"""
            UPDATE bulk_invite_assignments
            SET status = 'pending',
                started_at = NULL,
                completed_at = NULL,
                floodwait_until = NULL,
                next_available_at = NULL,
                error_message = '',
                updated_at = CURRENT_TIMESTAMP
            WHERE id IN ({placeholders})
            """,
            assignment_ids,
        )
        await _append_event_log(
            db,
            level="warning",
            event_type="bulk_invite_account_states_reset",
            message=f"批量邀请任务 {task_id} 已重置 {len(assignment_ids)} 个冷却/限流账号状态",
            details={
                "task_id": task_id,
                "reset": len(assignment_ids),
                "cooling_accounts": len(assignment_ids),
                "floodwait_accounts": floodwait_accounts,
                "account_ids": [int(row["account_id"] or 0) for row in rows if int(row["account_id"] or 0) > 0],
            },
        )
        await db.commit()

    return {
        "ok": True,
        "reset": len(assignment_ids),
        "cooling_accounts": len(assignment_ids),
        "floodwait_accounts": floodwait_accounts,
        "message": f"已重置 {len(assignment_ids)} 个冷却/限流账号状态",
    }


async def fetch_bulk_invite_assignment_wait_state(task_id: int) -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            """
            SELECT
                SUM(CASE WHEN status = 'pending' THEN 1 ELSE 0 END) AS pending_accounts,
                SUM(CASE WHEN status = 'preparing' THEN 1 ELSE 0 END) AS preparing_accounts,
                SUM(CASE WHEN status = 'running' THEN 1 ELSE 0 END) AS running_accounts,
                SUM(CASE WHEN status IN ('completed', 'floodwait') AND next_available_at > datetime('now') THEN 1 ELSE 0 END) AS cooling_accounts,
                MIN(CASE WHEN status IN ('completed', 'floodwait') AND next_available_at > datetime('now') THEN next_available_at ELSE NULL END) AS next_available_at
            FROM bulk_invite_assignments
            WHERE task_id = ?
            """,
            (task_id,),
        )
        row = await cursor.fetchone()
        await cursor.close()
    return dict(row) if row else {"pending_accounts": 0, "preparing_accounts": 0, "running_accounts": 0, "cooling_accounts": 0, "next_available_at": None}


async def fetch_bulk_invite_assignment_target_success(task_id: int, account_id: int, fallback: int) -> int:
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            "SELECT target_success_count FROM bulk_invite_assignments WHERE task_id = ? AND account_id = ?",
            (task_id, account_id),
        )
        row = await cursor.fetchone()
        await cursor.close()
    value = int(row[0] or 0) if row else 0
    return max(1, value or int(fallback or 1))


async def fetch_assignment_contacts(task_id: int, account_id: int) -> list[dict]:
    """获取分配给指定账号的联系人列表"""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            """
            SELECT * FROM bulk_invite_contacts
            WHERE task_id = ? AND assigned_account_id = ? AND status IN ('assigned', 'running')
            ORDER BY id ASC
            """,
            (task_id, account_id),
        )
        rows = await cursor.fetchall()
        await cursor.close()
    
    return [dict(row) for row in rows]


async def update_bulk_invite_contact_status(
    contact_id: int,
    status: str,
    invited_by_account_id: int | None = None,
    error_code: str = "",
    error_message: str = "",
) -> None:
    """更新联系人邀请状态"""
    async with aiosqlite.connect(DB_PATH) as db:
        if status == "success":
            await db.execute(
                """
                UPDATE bulk_invite_contacts
                SET status = ?, invited_by_account_id = ?, invited_at = CURRENT_TIMESTAMP, updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
                """,
                (status, invited_by_account_id, contact_id),
            )
            if invited_by_account_id:
                await db.execute(
                    """
                    INSERT INTO bulk_invite_assignments(task_id, account_id, in_group, in_group_checked_at, in_group_source)
                    SELECT task_id, ?, 1, CURRENT_TIMESTAMP, 'successful_invite'
                    FROM bulk_invite_contacts
                    WHERE id = ?
                    ON CONFLICT(task_id, account_id) DO UPDATE SET
                        in_group = 1,
                        in_group_checked_at = CURRENT_TIMESTAMP,
                        in_group_source = 'successful_invite',
                        in_group_error = '',
                        updated_at = CURRENT_TIMESTAMP
                    """,
                    (invited_by_account_id, contact_id),
                )
        else:
            await db.execute(
                """
                UPDATE bulk_invite_contacts
                SET status = ?, error_code = ?, error_message = ?, updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
                """,
                (status, error_code, error_message, contact_id),
            )
        await db.commit()


async def mark_bulk_invite_accounts_in_group(task_id: int, account_ids: list[int], source: str = "confirmed") -> None:
    """Persist accounts that have been confirmed to be inside the target group."""
    normalized = sorted({int(account_id) for account_id in account_ids if int(account_id or 0) > 0})
    if not normalized:
        return
    source = str(source or "confirmed")[:100]
    rows = [(task_id, account_id, source) for account_id in normalized]
    async with aiosqlite.connect(DB_PATH) as db:
        await db.executemany(
            """
            INSERT INTO bulk_invite_assignments(task_id, account_id, in_group, in_group_checked_at, in_group_source)
            VALUES (?, ?, 1, CURRENT_TIMESTAMP, ?)
            ON CONFLICT(task_id, account_id) DO UPDATE SET
                in_group = 1,
                in_group_checked_at = CURRENT_TIMESTAMP,
                in_group_source = excluded.in_group_source,
                in_group_error = '',
                updated_at = CURRENT_TIMESTAMP
            """,
            rows,
        )
        await db.commit()


async def _backfill_bulk_invite_in_group_status(db: aiosqlite.Connection, task_id: int) -> int:
    """Backfill old tasks from successful invite evidence without assuming all task accounts joined."""
    await db.execute(
        """
        INSERT INTO bulk_invite_assignments(task_id, account_id, in_group, in_group_checked_at, in_group_source)
        SELECT DISTINCT task_id, invited_by_account_id, 1, CURRENT_TIMESTAMP, 'successful_invite_backfill'
        FROM bulk_invite_contacts
        WHERE task_id = ?
          AND status = 'success'
          AND invited_by_account_id IS NOT NULL
          AND invited_by_account_id > 0
        ON CONFLICT(task_id, account_id) DO NOTHING
        """,
        (task_id,),
    )
    await db.execute(
        """
        UPDATE bulk_invite_assignments
        SET in_group = 1,
            in_group_checked_at = COALESCE(in_group_checked_at, CURRENT_TIMESTAMP),
            in_group_source = CASE WHEN in_group_source = '' THEN 'successful_invite_backfill' ELSE in_group_source END,
            in_group_error = '',
            updated_at = CURRENT_TIMESTAMP
        WHERE task_id = ?
          AND in_group = 0
          AND (
            success_count > 0
            OR skipped_count > 0
            OR account_id IN (
                SELECT invited_by_account_id
                FROM bulk_invite_contacts
                WHERE task_id = ?
                  AND status = 'success'
                  AND invited_by_account_id IS NOT NULL
                  AND invited_by_account_id > 0
            )
          )
        """,
        (task_id, task_id),
    )
    cursor = await db.execute(
        "SELECT changes() AS changed"
    )
    row = await cursor.fetchone()
    await cursor.close()
    return int(row[0] if row else 0)


async def update_bulk_invite_assignment_status(
    task_id: int,
    account_id: int,
    status: str,
    success_count: int = 0,
    failed_count: int = 0,
    skipped_count: int = 0,
    actual_attempts: int = 0,
    target_success_count: int = 0,
    floodwait_until: str | None = None,
    next_available_at: str | None = None,
    error_message: str = "",
) -> None:
    """更新账号分配状态"""
    async with aiosqlite.connect(DB_PATH) as db:
        if status == "preparing":
            await db.execute(
                """
                UPDATE bulk_invite_assignments
                SET status = ?, error_message = '', updated_at = CURRENT_TIMESTAMP
                WHERE task_id = ? AND account_id = ?
                """,
                (status, task_id, account_id),
            )
        elif status == "running":
            await db.execute(
                """
                UPDATE bulk_invite_assignments
                SET status = ?, started_at = CURRENT_TIMESTAMP, updated_at = CURRENT_TIMESTAMP
                WHERE task_id = ? AND account_id = ?
                """,
                (status, task_id, account_id),
            )
        elif status == "completed":
            # 计算达标率
            completion_rate = 0.0
            if target_success_count > 0:
                completion_rate = success_count / target_success_count
            
            await db.execute(
                """
                UPDATE bulk_invite_assignments
                SET status = ?,
                    success_count = ?, 
                    failed_count = ?, 
                    skipped_count = ?,
                    actual_attempts = ?,
                    target_success_count = ?,
                    completion_rate = ?,
                    completed_at = CURRENT_TIMESTAMP, 
                    next_available_at = ?, 
                    updated_at = CURRENT_TIMESTAMP
                WHERE task_id = ? AND account_id = ?
                """,
                (status, success_count, failed_count, skipped_count, actual_attempts, 
                 target_success_count, completion_rate, next_available_at, task_id, account_id),
            )
            if success_count > 0 or skipped_count > 0:
                await db.execute(
                    """
                    UPDATE bulk_invite_assignments
                    SET in_group = 1,
                        in_group_checked_at = CURRENT_TIMESTAMP,
                        in_group_source = CASE WHEN in_group_source = '' THEN 'assignment_activity' ELSE in_group_source END,
                        in_group_error = '',
                        updated_at = CURRENT_TIMESTAMP
                    WHERE task_id = ? AND account_id = ?
                    """,
                    (task_id, account_id),
                )
        elif status == "floodwait":
            await db.execute(
                """
                UPDATE bulk_invite_assignments
                SET status = ?, 
                    success_count = ?,
                    failed_count = ?,
                    skipped_count = ?,
                    actual_attempts = ?,
                    floodwait_until = ?,
                    next_available_at = ?,
                    completed_at = CURRENT_TIMESTAMP,
                    error_message = ?,
                    updated_at = CURRENT_TIMESTAMP
                WHERE task_id = ? AND account_id = ?
                """,
                (status, success_count, failed_count, skipped_count, actual_attempts,
                 floodwait_until, next_available_at, error_message, task_id, account_id),
            )
        else:
            await db.execute(
                """
                UPDATE bulk_invite_assignments
                SET status = ?, error_message = ?, updated_at = CURRENT_TIMESTAMP
                WHERE task_id = ? AND account_id = ?
                """,
                (status, error_message, task_id, account_id),
            )
        await db.commit()


async def fetch_next_pending_contact(task_id: int, account_id: int) -> dict | None:
    """
    原子操作：从待邀请池中获取一个联系人并立即锁定
    
    Args:
        task_id: 任务ID
        account_id: 账号ID
    
    Returns:
        联系人信息字典 或 None（池子空了）
    """
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        
        # 使用 BEGIN IMMEDIATE 立即获取写锁，避免并发冲突
        await db.execute("BEGIN IMMEDIATE")
        
        try:
            # 1. 查询第一个 pending 状态的联系人
            cursor = await db.execute(
                """
                SELECT * FROM bulk_invite_contacts
                WHERE task_id = ? AND status = 'pending'
                ORDER BY id ASC
                LIMIT 1
                """,
                (task_id,)
            )
            row = await cursor.fetchone()
            await cursor.close()
            
            if not row:
                await db.rollback()
                return None  # 池子空了
            
            contact = dict(row)
            contact_id = contact["id"]
            
            # 2. 立即更新为 assigned 状态（锁定，防止其他账号获取）
            update_cursor = await db.execute(
                """
                UPDATE bulk_invite_contacts
                SET status = 'assigned',
                    assigned_account_id = ?,
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = ? AND status = 'pending'
                """,
                (account_id, contact_id)
            )
            
            # 验证更新是否成功（防止竞态条件）
            if update_cursor.rowcount == 0:
                # 被其他账号抢走了
                await db.rollback()
                return None
            
            await db.commit()
            return contact
            
        except Exception as exc:
            await db.rollback()
            print(f"[错误] 获取待邀请联系人失败: {exc}")
            raise exc


async def reset_interrupted_contacts(task_id: int) -> int:
    """
    重置中断的联系人状态（任务恢复时调用）
    
    将状态为 assigned 或 running 的联系人重置为 pending，
    以便重新分配和邀请。
    
    Args:
        task_id: 任务ID
    
    Returns:
        重置的联系人数量
    """
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            """
            UPDATE bulk_invite_contacts
            SET status = 'pending',
                assigned_account_id = NULL,
                updated_at = CURRENT_TIMESTAMP
            WHERE task_id = ? AND status IN ('assigned', 'running')
            """,
            (task_id,)
        )
        reset_count = cursor.rowcount
        await db.commit()
        
        if reset_count > 0:
            print(f"[恢复] 重置 {reset_count} 个中断的联系人状态")
        
        return reset_count


async def fetch_pending_bulk_invite_assignments(task_id: int, limit: int = 50, account_ids: list[int] | None = None) -> list[dict]:
    """获取待执行的账号分配"""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        account_filter = ""
        params: list = [task_id]
        if account_ids:
            placeholders = ",".join("?" for _ in account_ids)
            account_filter = f"AND account_id IN ({placeholders})"
            params.extend(account_ids)
        params.append(limit)
        cursor = await db.execute(
            f"""
            SELECT * FROM bulk_invite_assignments
            WHERE task_id = ? AND status = 'pending'
              {account_filter}
              AND EXISTS (
                  SELECT 1 FROM accounts
                  WHERE accounts.id = bulk_invite_assignments.account_id
                    AND accounts.status = 'online'
              )
            ORDER BY id ASC
            LIMIT ?
            """,
            params,
        )
        rows = await cursor.fetchall()
        await cursor.close()
    
    return [dict(row) for row in rows]


async def retry_bulk_invite_failed_contacts(task_id: int) -> dict:
    """重试失败的联系人"""
    async with aiosqlite.connect(DB_PATH) as db:
        # 将失败的联系人状态重置为 pending
        cursor = await db.execute(
            """
            UPDATE bulk_invite_contacts
            SET status = 'pending', assigned_account_id = NULL, error_code = '', error_message = '', updated_at = CURRENT_TIMESTAMP
            WHERE task_id = ? AND status = 'failed'
            """,
            (task_id,),
        )
        updated = cursor.rowcount
        await cursor.close()
        await db.commit()
    
    if updated > 0:
        # 重新分配
        await prepare_bulk_invite_assignments(task_id)
    
    return {"ok": True, "message": f"已重置 {updated} 个失败联系人，等待重新分配"}


async def repair_bulk_invite_unresolved_contacts(task_id: int, reset_to_pending: bool = True) -> dict:
    """Backfill access_hash/username for unresolved numeric contacts from contacts/customers."""
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            """
            SELECT id, source, source_id, target_identity, telegram_user_id, username, display_name, access_hash
            FROM bulk_invite_contacts
            WHERE task_id = ?
              AND status = 'skipped'
              AND error_code = 'USER_NOT_RESOLVED'
            """,
            (task_id,),
        )
        rows = await cursor.fetchall()
        await cursor.close()

        repaired = 0
        reset = 0
        for row in rows:
            contact = {
                "source": row[1],
                "source_id": row[2],
                "target_identity": row[3],
                "telegram_user_id": row[4],
                "username": row[5],
                "display_name": row[6],
                "access_hash": row[7],
            }
            enriched = await _enrich_bulk_invite_contact(db, contact)
            can_resolve = bool(_clean_optional_tg_text(enriched.get("access_hash")) or _clean_optional_tg_text(enriched.get("username")))
            if not can_resolve:
                continue
            repaired += 1
            if reset_to_pending:
                reset += 1
                await db.execute(
                    """
                    UPDATE bulk_invite_contacts
                    SET source = ?, target_identity = ?, telegram_user_id = ?, username = ?, display_name = ?, access_hash = ?,
                        status = 'pending', assigned_account_id = NULL, invited_by_account_id = NULL,
                        error_code = '', error_message = '', updated_at = CURRENT_TIMESTAMP
                    WHERE id = ?
                    """,
                    (
                        str(enriched.get("source") or "manual").strip(),
                        str(enriched.get("target_identity") or "").strip(),
                        str(enriched.get("telegram_user_id") or "").strip(),
                        str(enriched.get("username") or "").strip(),
                        str(enriched.get("display_name") or "").strip(),
                        str(enriched.get("access_hash") or "").strip(),
                        int(row[0]),
                    ),
                )
            else:
                await db.execute(
                    """
                    UPDATE bulk_invite_contacts
                    SET source = ?, target_identity = ?, telegram_user_id = ?, username = ?, display_name = ?, access_hash = ?, updated_at = CURRENT_TIMESTAMP
                    WHERE id = ?
                    """,
                    (
                        str(enriched.get("source") or "manual").strip(),
                        str(enriched.get("target_identity") or "").strip(),
                        str(enriched.get("telegram_user_id") or "").strip(),
                        str(enriched.get("username") or "").strip(),
                        str(enriched.get("display_name") or "").strip(),
                        str(enriched.get("access_hash") or "").strip(),
                        int(row[0]),
                    ),
                )
        await db.commit()
    return {"ok": True, "matched": len(rows), "repaired": repaired, "reset": reset}


async def rebalance_bulk_invite_assignments(task_id: int) -> dict:
    """重新分配未完成的联系人"""
    async with aiosqlite.connect(DB_PATH) as db:
        # 1. 清除所有未完成联系人的分配
        await db.execute(
            """
            UPDATE bulk_invite_contacts
            SET status = 'pending', assigned_account_id = NULL, updated_at = CURRENT_TIMESTAMP
            WHERE task_id = ? AND status IN ('assigned', 'pending')
            """,
            (task_id,),
        )
        
        # 2. 清除所有待执行的分配记录
        await db.execute(
            """
            DELETE FROM bulk_invite_assignments
            WHERE task_id = ? AND status = 'pending'
            """,
            (task_id,),
        )
        
        await db.commit()
    
    # 3. 重新分配
    return await prepare_bulk_invite_assignments(task_id)


async def _fetch_bulk_invite_prepare_context(task_id: int) -> dict:
    config = await fetch_bulk_invite_config(task_id)
    if not config:
        return {"ok": False, "message": "任务配置不存在"}
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT account_ids FROM tasks WHERE id = ?", (task_id,))
        row = await cursor.fetchone()
        await cursor.close()
    if not row:
        return {"ok": False, "message": "任务不存在"}
    try:
        account_ids = [int(item) for item in json.loads(row["account_ids"] or "[]") if item]
    except (TypeError, ValueError, json.JSONDecodeError):
        account_ids = []
    if not account_ids:
        return {"ok": False, "message": "执行账号列表为空"}
    return {"ok": True, "config": config, "account_ids": account_ids}


async def _join_bulk_invite_accounts(group_link: str, account_ids: list[int], interval_seconds: int) -> dict:
    from telethon.errors import FloodWaitError, UserAlreadyParticipantError
    from telethon.tl.functions.channels import JoinChannelRequest
    from telethon.tl.functions.messages import ImportChatInviteRequest

    success_count = 0
    skipped_count = 0
    failed_count = 0
    results: list[dict] = []
    invite_hash = ""
    if "/+" in group_link:
        invite_hash = group_link.rsplit("/+", 1)[-1].strip()
    elif "/joinchat/" in group_link:
        invite_hash = group_link.rsplit("/joinchat/", 1)[-1].strip()

    for account_id in account_ids:
        client = TELEGRAM_CLIENTS.get(account_id)
        if not client or not client.is_connected():
            failed_count += 1
            results.append({"account_id": account_id, "status": "failed", "message": "账号未连接"})
            continue
        try:
            if invite_hash:
                updates = await client(ImportChatInviteRequest(invite_hash))
            else:
                updates = await client(JoinChannelRequest(group_link))
            success_count += 1
            results.append({"account_id": account_id, "status": "success", "message": "已加入目标"})
            joined_entity = next((chat for chat in getattr(updates, "chats", []) if getattr(chat, "id", None)), None)
            await _record_account_joined_group(account_id, group_link, joined_entity)
        except UserAlreadyParticipantError:
            skipped_count += 1
            results.append({"account_id": account_id, "status": "skipped", "message": "账号已在目标内"})
        except FloodWaitError as exc:
            failed_count += 1
            results.append({"account_id": account_id, "status": "floodwait", "message": f"加群限流，需等待 {exc.seconds} 秒"})
            if exc.seconds <= 300:
                await asyncio.sleep(exc.seconds + 3)
        except Exception as exc:
            failed_count += 1
            results.append({"account_id": account_id, "status": "failed", "message": str(exc)})
        await asyncio.sleep(max(1, interval_seconds))
    return {"success_count": success_count, "skipped_count": skipped_count, "failed_count": failed_count, "results": results}


def _bulk_invite_target_floodwait_result(task_id: int, admin_account_id: int, seconds: int) -> dict:
    wait_seconds = max(0, int(seconds or 0))
    floodwait_until = datetime.fromtimestamp(time.time() + wait_seconds, tz=timezone.utc).isoformat()
    message = f"解析目标群/频道触发 Telegram 限流，需等待 {wait_seconds} 秒后重试"
    return {
        "ok": False,
        "task_id": task_id,
        "admin_account_id": admin_account_id,
        "error_code": "TARGET_RESOLVE_FLOODWAIT",
        "floodwait_seconds": wait_seconds,
        "floodwait_until": floodwait_until,
        "message": message,
    }


async def _resolve_bulk_invite_target_entity(task_id: int, admin_account_id: int, group_link: str, admin_client: object) -> dict:
    from telethon.errors import FloodWaitError

    cache_key = (int(task_id or 0), int(admin_account_id or 0), str(group_link or "").strip())
    cached = _BULK_INVITE_TARGET_ENTITY_CACHE.get(cache_key)
    if cached:
        if cached.get("ok"):
            return cached
        if cached.get("error_code") == "TARGET_RESOLVE_FLOODWAIT":
            floodwait_until = str(cached.get("floodwait_until") or "")
            try:
                until_dt = datetime.fromisoformat(floodwait_until.replace("Z", "+00:00"))
                if until_dt <= datetime.now(timezone.utc):
                    _BULK_INVITE_TARGET_ENTITY_CACHE.pop(cache_key, None)
                else:
                    return dict(cached)
            except Exception:
                _BULK_INVITE_TARGET_ENTITY_CACHE.pop(cache_key, None)
        else:
            return dict(cached)
    try:
        group_entity = await admin_client.get_entity(group_link)
    except FloodWaitError as exc:
        result = _bulk_invite_target_floodwait_result(task_id, admin_account_id, exc.seconds)
        _BULK_INVITE_TARGET_ENTITY_CACHE[cache_key] = result
        return result
    except Exception as exc:
        return {"ok": False, "message": f"授权账号 {admin_account_id} 无法解析目标: {exc}"}
    result = {"ok": True, "group_entity": group_entity}
    _BULK_INVITE_TARGET_ENTITY_CACHE[cache_key] = result
    return result


async def _set_bulk_invite_admins(
    admin_account_id: int,
    group_link: str,
    target_account_ids: list[int],
    group_entity: object | None = None,
    *,
    interval_seconds: int,
    allow_add_admins: bool = False,
    protected_account_ids: list[int] | None = None,
) -> dict:
    from telethon.errors import FloodWaitError
    from telethon.tl.functions.channels import GetParticipantRequest
    from telethon.tl.functions.channels import EditAdminRequest
    from telethon.tl.types import ChannelParticipantsAdmins
    from telethon.tl.types import ChatAdminRights

    def is_admin_limit_error(exc: Exception) -> bool:
        text = f"{type(exc).__name__} {exc}".lower()
        return "too many admins" in text or "admins_too_much" in text or "admin" in text and "too much" in text

    def normalize_phone_key(value: object) -> str:
        return re.sub(r"\D+", "", str(value or ""))

    def has_admin_rights(participant_result, *, require_add_admins: bool) -> tuple[bool, str]:
        participant = getattr(participant_result, "participant", participant_result)
        participant_type = type(participant).__name__
        if participant_type == "ChannelParticipantCreator":
            return True, "频道创建者权限已确认"
        rights = getattr(participant, "admin_rights", None)
        if rights is None:
            return False, f"账号不是频道管理员（{participant_type}）"
        if not bool(getattr(rights, "invite_users", False)):
            return False, "账号缺少添加订阅者权限"
        if require_add_admins and not bool(getattr(rights, "add_admins", False)):
            return False, "账号缺少添加管理员权限"
        return True, "邀请权限已确认"

    async def resolve_target_user_for_admin(target_client: object, target_id: int):
        target_user = await target_client.get_me()
        target_user_id = getattr(target_user, "id", None)
        target_username = str(getattr(target_user, "username", "") or "").strip()
        if int(target_id) == int(admin_account_id):
            return await admin_client.get_me()
        if target_username:
            try:
                return await admin_client.get_input_entity(target_username)
            except Exception:
                pass
        if target_user_id:
            try:
                participant_result = await admin_client(GetParticipantRequest(channel=group_entity, participant=int(target_user_id)))
                for user in getattr(participant_result, "users", []) or []:
                    if int(getattr(user, "id", 0) or 0) == int(target_user_id):
                        return await admin_client.get_input_entity(user)
            except Exception:
                pass
            try:
                return await admin_client.get_input_entity(int(target_user_id))
            except Exception:
                pass
        raise ValueError(f"主控账号无法解析执行账号 {target_id} 的用户实体，请确认该账号已加入目标且主控可见")

    def is_low_risk_invite_admin(participant) -> bool:
        rights = getattr(participant, "admin_rights", None)
        if rights is None:
            return False
        if not bool(getattr(rights, "invite_users", False)):
            return False
        high_risk_flags = (
            "add_admins",
            "ban_users",
            "delete_messages",
            "change_info",
            "pin_messages",
            "post_messages",
            "edit_messages",
            "manage_call",
            "anonymous",
            "manage_topics",
        )
        return not any(bool(getattr(rights, flag, False)) for flag in high_risk_flags)

    def stale_invite_admin_priority(user, participant) -> int:
        if type(participant).__name__ == "ChannelParticipantCreator":
            return 0
        if not is_low_risk_invite_admin(participant):
            return 0
        rank = str(getattr(participant, "rank", "") or "").strip()
        if rank == "邀请助手":
            return 2
        return 0

    async def cleanup_stale_invite_admins_for_retry(protected_user_ids: set[int], *, limit: int = 1) -> dict:
        empty_rights = ChatAdminRights(
            invite_users=False,
            add_admins=False,
            change_info=False,
            post_messages=False,
            edit_messages=False,
            delete_messages=False,
            ban_users=False,
            pin_messages=False,
            manage_call=False,
        )
        cleaned: list[dict] = []
        skipped: list[dict] = []
        try:
            candidates: list[tuple[int, object, object]] = []
            async for user in admin_client.iter_participants(group_entity, filter=ChannelParticipantsAdmins):
                user_id = int(getattr(user, "id", 0) or 0)
                if not user_id:
                    continue
                participant = getattr(user, "participant", None)
                phone_key = normalize_phone_key(getattr(user, "phone", ""))
                if user_id in protected_user_ids or (phone_key and phone_key in protected_account_phone_keys):
                    skipped.append({"user_id": user_id, "reason": "protected"})
                    continue
                priority = stale_invite_admin_priority(user, participant) if participant is not None else 0
                if priority <= 0:
                    skipped.append({"user_id": user_id, "reason": "not_stale_invite_admin"})
                    continue
                candidates.append((priority, user, participant))
            candidates.sort(key=lambda item: item[0], reverse=True)
            for _, user, participant in candidates:
                user_id = int(getattr(user, "id", 0) or 0)
                await admin_client(EditAdminRequest(channel=group_entity, user_id=user, admin_rights=empty_rights, rank=""))
                cleaned.append({
                    "user_id": user_id,
                    "username": str(getattr(user, "username", "") or ""),
                    "rank": str(getattr(participant, "rank", "") or ""),
                })
                if len(cleaned) >= max(1, int(limit or 1)):
                    break
            return {"ok": bool(cleaned), "cleaned_count": len(cleaned), "cleaned": cleaned, "skipped": skipped}
        except Exception as exc:
            return {"ok": False, "cleaned_count": len(cleaned), "cleaned": cleaned, "skipped": skipped, "message": str(exc).strip() or type(exc).__name__}

    admin_client = TELEGRAM_CLIENTS.get(admin_account_id)
    if not admin_client or not admin_client.is_connected():
        return {"ok": False, "admin_account_id": admin_account_id, "message": f"授权账号 {admin_account_id} 未连接", "success_count": 0, "failed_count": len(target_account_ids), "results": []}

    if group_entity is None:
        target_result = await _resolve_bulk_invite_target_entity(0, admin_account_id, group_link, admin_client)
        if not target_result.get("ok"):
            return {
                **target_result,
                "admin_account_id": admin_account_id,
                "success_count": 0,
                "failed_count": len(target_account_ids),
                "results": [],
            }
        group_entity = target_result.get("group_entity")

    rights = ChatAdminRights(
        invite_users=True,
        add_admins=allow_add_admins,
        change_info=False,
        post_messages=False,
        edit_messages=False,
        delete_messages=False,
        ban_users=False,
        pin_messages=False,
        manage_call=False,
    )
    success_count = 0
    failed_count = 0
    results: list[dict] = []
    protected_admin_user_ids: set[int] = set()
    protected_account_phone_keys: set[str] = set()
    protected_account_id_set = {int(admin_account_id or 0)}
    protected_account_id_set.update(int(item or 0) for item in (protected_account_ids or []))
    protected_account_id_set = {item for item in protected_account_id_set if item > 0}
    if protected_account_id_set:
        placeholders = ",".join("?" for _ in protected_account_id_set)
        try:
            async with aiosqlite.connect(DB_PATH) as db:
                cursor = await db.execute(
                    f"SELECT phone FROM accounts WHERE id IN ({placeholders})",
                    tuple(protected_account_id_set),
                )
                rows = await cursor.fetchall()
                await cursor.close()
            protected_account_phone_keys = {
                phone_key
                for row in rows
                for phone_key in [normalize_phone_key(row[0])]
                if phone_key
            }
        except Exception:
            protected_account_phone_keys = set()
    try:
        admin_me = await admin_client.get_me()
        admin_me_id = int(getattr(admin_me, "id", 0) or 0)
        if admin_me_id:
            protected_admin_user_ids.add(admin_me_id)
    except Exception:
        pass
    for protected_account_id in protected_account_ids or []:
        protected_client = TELEGRAM_CLIENTS.get(int(protected_account_id or 0))
        if not protected_client or not protected_client.is_connected():
            continue
        try:
            protected_me = await protected_client.get_me()
            protected_user_id = int(getattr(protected_me, "id", 0) or 0)
            if protected_user_id:
                protected_admin_user_ids.add(protected_user_id)
        except Exception:
            continue
    for target_id in target_account_ids:
        target_client = TELEGRAM_CLIENTS.get(target_id)
        if not target_client or not target_client.is_connected():
            failed_count += 1
            results.append({"account_id": target_id, "status": "failed", "message": "执行账号未连接"})
            continue
        try:
            target_me = await target_client.get_me()
            target_user_id = int(getattr(target_me, "id", 0) or 0)
            target_user = await resolve_target_user_for_admin(target_client, int(target_id))
            was_admin = False
            auto_cleanup_result = None
            try:
                existing = await admin_client(GetParticipantRequest(channel=group_entity, participant=target_user))
                existing_participant = getattr(existing, "participant", existing)
                was_admin = type(existing_participant).__name__ == "ChannelParticipantCreator" or getattr(existing_participant, "admin_rights", None) is not None
                existing_has_rights, existing_message = has_admin_rights(existing, require_add_admins=allow_add_admins)
                if existing_has_rights:
                    success_count += 1
                    if target_user_id:
                        protected_admin_user_ids.add(target_user_id)
                    results.append({"account_id": target_id, "status": "success", "message": existing_message, "temporary_admin": False})
                    await asyncio.sleep(max(1, interval_seconds))
                    continue
            except Exception:
                was_admin = False
            if int(target_id) != int(admin_account_id):
                try:
                    await admin_client(EditAdminRequest(channel=group_entity, user_id=target_user, admin_rights=rights, rank="邀请助手"))
                except Exception as exc:
                    if not is_admin_limit_error(exc):
                        raise
                    retry_protected_ids = set(protected_admin_user_ids)
                    if target_user_id:
                        retry_protected_ids.add(target_user_id)
                    cleanup_result = await cleanup_stale_invite_admins_for_retry(retry_protected_ids, limit=1)
                    if not cleanup_result.get("ok"):
                        cleanup_message = str(cleanup_result.get("message") or "未找到可安全清理的历史邀请助手管理员")
                        raise RuntimeError(f"管理员数量已满，自动清理历史邀请助手失败：{cleanup_message}") from exc
                    auto_cleanup_result = cleanup_result
                    try:
                        await admin_client(EditAdminRequest(channel=group_entity, user_id=target_user, admin_rights=rights, rank="邀请助手"))
                    except Exception as retry_exc:
                        if is_admin_limit_error(retry_exc):
                            raise RuntimeError(f"管理员数量已满，已自动清理 {cleanup_result.get('cleaned_count')} 个历史邀请助手后重试仍失败：{retry_exc}") from retry_exc
                        raise
            verified = await admin_client(GetParticipantRequest(channel=group_entity, participant=target_user))
            has_rights, verify_message = has_admin_rights(verified, require_add_admins=allow_add_admins)
            if not has_rights:
                failed_count += 1
                results.append({"account_id": target_id, "status": "failed", "message": verify_message})
                continue
            success_count += 1
            if target_user_id:
                protected_admin_user_ids.add(target_user_id)
            if auto_cleanup_result:
                verify_message = f"{verify_message}；管理员名额已满，已自动清理 {auto_cleanup_result.get('cleaned_count')} 个历史邀请助手后重试成功"
            results.append({"account_id": target_id, "status": "success", "message": verify_message, "temporary_admin": not was_admin, "admin_cleanup": auto_cleanup_result or None})
        except FloodWaitError as exc:
            failed_count += 1
            results.append({"account_id": target_id, "status": "floodwait", "message": f"设置管理员限流，需等待 {exc.seconds} 秒"})
            if exc.seconds <= 300:
                await asyncio.sleep(exc.seconds + 3)
        except Exception as exc:
            failed_count += 1
            results.append({"account_id": target_id, "status": "failed", "message": str(exc)})
        await asyncio.sleep(max(1, interval_seconds))
    return {"ok": failed_count == 0, "success_count": success_count, "failed_count": failed_count, "results": results}


async def cleanup_bulk_invite_admin(task_id: int, account_id: int) -> dict:
    """Remove invite-only admin rights granted for a bulk invite execution account."""
    config = await fetch_bulk_invite_config(task_id)
    if not config:
        return {"ok": False, "message": "任务配置不存在"}
    creator_account_id = int(config.get("creator_account_id") or 0)
    group_link = str(config.get("group_link") or "").strip()
    if not creator_account_id or not group_link:
        return {"ok": False, "message": "缺少主控账号或目标链接"}
    if int(account_id) == creator_account_id:
        return {"ok": True, "message": "主控账号无需撤销管理员权限"}

    admin_client = TELEGRAM_CLIENTS.get(creator_account_id)
    if not admin_client or not admin_client.is_connected():
        ready = await _ensure_account_runtime_ready(creator_account_id, task_id=task_id, action="group_msg_active")
        if not ready.get("ok"):
            return {"ok": False, "message": str(ready.get("message") or f"主控账号 {creator_account_id} 未连接")}
        admin_client = TELEGRAM_CLIENTS.get(creator_account_id)
    target_client = TELEGRAM_CLIENTS.get(account_id)
    if not admin_client or not admin_client.is_connected():
        return {"ok": False, "message": f"主控账号 {creator_account_id} 未连接"}
    if not target_client or not target_client.is_connected():
        return {"ok": False, "message": f"执行账号 {account_id} 未连接，无法解析撤权对象"}

    from telethon.tl.functions.channels import EditAdminRequest
    from telethon.tl.functions.channels import GetParticipantRequest
    from telethon.tl.types import ChatAdminRights

    try:
        group_entity = await admin_client.get_entity(group_link)
        target_user = await target_client.get_me()
        target_user_id = getattr(target_user, "id", None)
        target_username = str(getattr(target_user, "username", "") or "").strip()
        resolved_user = None
        if target_username:
            try:
                resolved_user = await admin_client.get_input_entity(target_username)
            except Exception:
                resolved_user = None
        if resolved_user is None and target_user_id:
            try:
                participant_result = await admin_client(GetParticipantRequest(channel=group_entity, participant=int(target_user_id)))
                for user in getattr(participant_result, "users", []) or []:
                    if int(getattr(user, "id", 0) or 0) == int(target_user_id):
                        resolved_user = await admin_client.get_input_entity(user)
                        break
            except Exception:
                resolved_user = None
        if resolved_user is None:
            return {"ok": False, "message": f"主控账号无法解析执行账号 {account_id} 的用户实体"}

        participant_result = await admin_client(GetParticipantRequest(channel=group_entity, participant=resolved_user))
        participant = getattr(participant_result, "participant", participant_result)
        participant_type = type(participant).__name__
        if participant_type == "ChannelParticipantCreator":
            return {"ok": True, "message": f"账号 {account_id} 是群主/频道主，跳过撤权", "skipped": True, "reason": "owner"}
        if getattr(participant, "admin_rights", None) is None:
            return {"ok": True, "message": f"账号 {account_id} 当前不是管理员，无需撤权", "skipped": True, "reason": "not_admin"}

        empty_rights = ChatAdminRights(
            invite_users=False,
            add_admins=False,
            change_info=False,
            post_messages=False,
            edit_messages=False,
            delete_messages=False,
            ban_users=False,
            pin_messages=False,
            manage_call=False,
        )
        await admin_client(EditAdminRequest(channel=group_entity, user_id=resolved_user, admin_rights=empty_rights, rank=""))
        return {"ok": True, "message": f"已撤销账号 {account_id} 的临时管理员权限"}
    except Exception as exc:
        return {"ok": False, "message": str(exc).strip() or type(exc).__name__}


async def cleanup_bulk_invite_admins(task_id: int) -> dict:
    """Cleanup temporary bulk-invite admins for every execution account in a task."""
    config = await fetch_bulk_invite_config(task_id)
    if not config:
        return {"ok": False, "message": "任务配置不存在"}

    raw_account_ids = config.get("selected_account_ids") or []
    account_ids: list[int] = []
    seen: set[int] = set()
    for item in raw_account_ids:
        try:
            resolved = int(item)
        except (TypeError, ValueError):
            continue
        if resolved <= 0 or resolved in seen:
            continue
        seen.add(resolved)
        account_ids.append(resolved)

    if not account_ids:
        return {"ok": True, "message": "未配置执行账号，无需清理管理员权限", "results": [], "success_count": 0, "failed_count": 0, "skipped_count": 0}

    results: list[dict] = []
    success_count = 0
    failed_count = 0
    skipped_count = 0
    for account_id in account_ids:
        result = await cleanup_bulk_invite_admin(task_id, account_id)
        entry = {
            "account_id": account_id,
            "ok": bool(result.get("ok")),
            "message": str(result.get("message") or ""),
            "skipped": bool(result.get("skipped")),
            "reason": result.get("reason"),
        }
        results.append(entry)
        if entry["ok"] and entry["skipped"]:
            skipped_count += 1
        elif entry["ok"]:
            success_count += 1
        else:
            failed_count += 1

    if failed_count:
        message = f"临时管理员权限清理完成，成功 {success_count}，跳过 {skipped_count}，失败 {failed_count}"
    else:
        message = f"临时管理员权限清理完成，成功 {success_count}，跳过 {skipped_count}，失败 0"
    return {
        "ok": failed_count == 0,
        "message": message,
        "results": results,
        "success_count": success_count,
        "failed_count": failed_count,
        "skipped_count": skipped_count,
    }


async def _invite_bulk_invite_accounts_round_robin(group_link: str, inviter_ids: list[int], target_ids: list[int], interval_seconds: int) -> dict:

    from telethon.errors import FloodWaitError, UserAlreadyParticipantError
    from telethon.tl.functions.channels import InviteToChannelRequest

    active_inviters = [item for item in inviter_ids if item]
    success_count = 0
    skipped_count = 0
    failed_count = 0
    results: list[dict] = []
    inviter_index = 0
    if not active_inviters:
        return {"success_count": 0, "skipped_count": 0, "failed_count": len(target_ids), "results": [{"account_id": item, "status": "failed", "message": "没有可用邀请账号"} for item in target_ids]}
    for target_id in target_ids:
        target_client = TELEGRAM_CLIENTS.get(target_id)
        if not target_client or not target_client.is_connected():
            failed_count += 1
            results.append({"account_id": target_id, "status": "failed", "message": "目标执行账号未连接"})
            continue
        attempts = 0
        invited = False
        while attempts < len(active_inviters) and active_inviters:
            inviter_id = active_inviters[inviter_index % len(active_inviters)]
            inviter_index += 1
            attempts += 1
            inviter_client = TELEGRAM_CLIENTS.get(inviter_id)
            if not inviter_client or not inviter_client.is_connected():
                continue
            try:
                group_entity = await inviter_client.get_entity(group_link)
                target_user = await target_client.get_me()
                await inviter_client(InviteToChannelRequest(channel=group_entity, users=[target_user]))
                success_count += 1
                results.append({"account_id": target_id, "status": "success", "message": f"已由账号 {inviter_id} 邀请加入目标"})
                invited = True
                break
            except UserAlreadyParticipantError:
                skipped_count += 1
                results.append({"account_id": target_id, "status": "skipped", "message": "账号已在目标内"})
                invited = True
                break
            except FloodWaitError as exc:
                results.append({"account_id": target_id, "status": "floodwait", "message": f"邀请账号 {inviter_id} 限流，需等待 {exc.seconds} 秒"})
                active_inviters = [item for item in active_inviters if item != inviter_id]
            except Exception as exc:
                results.append({"account_id": target_id, "status": "failed_attempt", "message": f"邀请账号 {inviter_id} 失败: {exc}"})
        if not invited:
            failed_count += 1
            results.append({"account_id": target_id, "status": "failed", "message": "所有邀请账号均不可用"})
        await asyncio.sleep(max(1, interval_seconds))
    return {"success_count": success_count, "skipped_count": skipped_count, "failed_count": failed_count, "results": results}


async def prepare_bulk_invite_accounts(task_id: int, account_ids: list[int] | None = None) -> dict:
    """按任务配置准备执行账号入群和管理员邀请权限。"""
    context = await _fetch_bulk_invite_prepare_context(task_id)
    if not context.get("ok"):
        return context
    config = context["config"]
    task_account_ids = context["account_ids"]
    account_ids = [int(item) for item in (account_ids or task_account_ids) if int(item) in set(task_account_ids)]
    if not account_ids:
        return {"ok": False, "message": "执行账号列表为空"}
    if not config.get("enable_prepare_accounts", True):
        return {"ok": True, "strategy": "disabled", "message": "已关闭执行账号准备流程"}

    target_kind = _normalize_bulk_invite_target_kind(config.get("target_kind"))
    strategy = "auto_join_admin" if target_kind == "channel" else (str(config.get("account_prepare_strategy") or "auto_join_admin").strip() or "auto_join_admin")
    group_link = str(config.get("group_link") or "").strip()
    creator_account_id = int(config.get("creator_account_id") or 0)
    join_interval = int(config.get("join_interval_seconds") or 5)
    admin_interval = int(config.get("admin_setup_interval_seconds") or 3)
    bootstrap_count = int(config.get("bootstrap_admin_count") or 10)
    if not group_link:
        return {"ok": False, "message": "目标群/频道链接为空"}
    if not creator_account_id:
        return {"ok": False, "message": "主控账号未设置"}

    join_result = {"success_count": 0, "skipped_count": 0, "failed_count": 0, "results": []}
    admin_result = {"success_count": 0, "failed_count": 0, "results": []}
    invite_result = {"success_count": 0, "skipped_count": 0, "failed_count": 0, "results": []}

    async def get_admin_group_entity(admin_account_id: int) -> dict:
        admin_client = TELEGRAM_CLIENTS.get(int(admin_account_id or 0))
        if not admin_client or not admin_client.is_connected():
            return {"ok": True, "group_entity": None}
        return await _resolve_bulk_invite_target_entity(task_id, int(admin_account_id), group_link, admin_client)

    def prepare_target_resolve_failure(result: dict) -> dict:
        return {
            **result,
            "strategy": strategy,
            "joined_count": int(join_result.get("success_count") or 0) + int(join_result.get("skipped_count") or 0) + int(invite_result.get("success_count") or 0) + int(invite_result.get("skipped_count") or 0),
            "admin_set_count": int(admin_result.get("success_count") or 0),
            "failed_count": len(account_ids),
            "join_result": join_result,
            "invite_result": invite_result,
            "admin_result": admin_result,
        }

    if strategy == "auto_join_admin":
        join_result = await _join_bulk_invite_accounts(group_link, account_ids, join_interval)
        creator_target_result = await get_admin_group_entity(creator_account_id)
        if not creator_target_result.get("ok"):
            return prepare_target_resolve_failure(creator_target_result)
        admin_result = await _set_bulk_invite_admins(creator_account_id, group_link, account_ids, group_entity=creator_target_result.get("group_entity"), interval_seconds=admin_interval, protected_account_ids=task_account_ids)
    elif strategy == "rotating_invite":
        bootstrap_ids = account_ids[: max(1, bootstrap_count)]
        remaining_ids = account_ids[len(bootstrap_ids):]
        join_result = await _join_bulk_invite_accounts(group_link, bootstrap_ids, join_interval)
        invite_result = await _invite_bulk_invite_accounts_round_robin(group_link, [creator_account_id, *bootstrap_ids], remaining_ids, join_interval)
        creator_target_result = await get_admin_group_entity(creator_account_id)
        if not creator_target_result.get("ok"):
            return prepare_target_resolve_failure(creator_target_result)
        admin_result = await _set_bulk_invite_admins(creator_account_id, group_link, account_ids, group_entity=creator_target_result.get("group_entity"), interval_seconds=admin_interval, protected_account_ids=task_account_ids)
    elif strategy == "hierarchical_admin":
        bootstrap_count = _resolve_bulk_invite_bootstrap_admin_count(len(task_account_ids))
        global_bootstrap_ids = task_account_ids[: max(1, bootstrap_count)]
        bootstrap_ids = [item for item in account_ids if item in set(global_bootstrap_ids)]
        remaining_ids = [item for item in account_ids if item not in set(global_bootstrap_ids)]
        join_result = await _join_bulk_invite_accounts(group_link, account_ids, join_interval)
        creator_target_result = await get_admin_group_entity(creator_account_id)
        if not creator_target_result.get("ok"):
            return prepare_target_resolve_failure(creator_target_result)
        deputy_result = await _set_bulk_invite_admins(creator_account_id, group_link, bootstrap_ids, group_entity=creator_target_result.get("group_entity"), interval_seconds=admin_interval, allow_add_admins=True, protected_account_ids=task_account_ids)
        admin_results = [deputy_result]
        verified_deputy_ids = [
            int(item.get("account_id") or 0)
            for item in deputy_result.get("results", [])
            if str(item.get("status") or "") == "success" and int(item.get("account_id") or 0) > 0
        ]
        if remaining_ids:
            if not verified_deputy_ids:
                admin_results.append(await _set_bulk_invite_admins(creator_account_id, group_link, remaining_ids, group_entity=creator_target_result.get("group_entity"), interval_seconds=admin_interval, protected_account_ids=task_account_ids))
            else:
                chunks = [[] for _ in verified_deputy_ids]
                for index, account_id in enumerate(remaining_ids):
                    chunks[index % len(verified_deputy_ids)].append(account_id)
                for deputy_id, chunk in zip(verified_deputy_ids, chunks):
                    if chunk:
                        deputy_target_result = await get_admin_group_entity(deputy_id)
                        if not deputy_target_result.get("ok"):
                            return prepare_target_resolve_failure(deputy_target_result)
                        admin_results.append(await _set_bulk_invite_admins(deputy_id, group_link, chunk, group_entity=deputy_target_result.get("group_entity"), interval_seconds=admin_interval, protected_account_ids=task_account_ids))
        admin_result = {
            "success_count": sum(int(item.get("success_count") or 0) for item in admin_results),
            "failed_count": sum(int(item.get("failed_count") or 0) for item in admin_results),
            "results": [
                row
                for item in admin_results
                for row in (
                    item.get("results", [])
                    or ([{"account_id": item.get("admin_account_id") or creator_account_id, "status": "failed", "message": item.get("message") or "授权失败"}]
                        if int(item.get("failed_count") or 0) > 0 else [])
                )
            ],
        }
    else:
        return {"ok": False, "message": f"未知执行账号准备策略: {strategy}"}

    joined_account_ids = [
        int(item.get("account_id") or 0)
        for item in [*join_result.get("results", []), *invite_result.get("results", [])]
        if str(item.get("status") or "") in {"success", "skipped"} and int(item.get("account_id") or 0) > 0
    ]
    if joined_account_ids:
        await mark_bulk_invite_accounts_in_group(task_id, joined_account_ids, "prepare_accounts")

    failed_count = int(join_result.get("failed_count") or 0) + int(invite_result.get("failed_count") or 0) + int(admin_result.get("failed_count") or 0)
    if failed_count > 0:
        failed_messages = [
            f"账号 {item.get('account_id')}: {item.get('message')}"
            for item in [*join_result.get("results", []), *invite_result.get("results", []), *admin_result.get("results", [])]
            if str(item.get("status") or "") not in {"success", "skipped"}
        ]
        if not failed_messages:
            failed_messages = [
                str(message).strip()
                for message in (join_result.get("message"), invite_result.get("message"), admin_result.get("message"))
                if str(message or "").strip()
            ]
        if not failed_messages:
            failed_messages = ["未知准备失败，请查看事件详情"]
        return {
            "ok": False,
            "strategy": strategy,
            "joined_count": int(join_result.get("success_count") or 0) + int(join_result.get("skipped_count") or 0) + int(invite_result.get("success_count") or 0) + int(invite_result.get("skipped_count") or 0),
            "admin_set_count": int(admin_result.get("success_count") or 0),
            "failed_count": failed_count,
            "join_result": join_result,
            "invite_result": invite_result,
            "admin_result": admin_result,
            "message": "执行账号准备失败：" + "；".join(failed_messages[:5]),
        }

    return {
        "ok": True,
        "strategy": strategy,
        "joined_count": int(join_result.get("success_count") or 0) + int(join_result.get("skipped_count") or 0) + int(invite_result.get("success_count") or 0) + int(invite_result.get("skipped_count") or 0),
        "admin_set_count": int(admin_result.get("success_count") or 0),
        "failed_count": failed_count,
        "join_result": join_result,
        "invite_result": invite_result,
        "admin_result": admin_result,
        "message": f"执行账号准备完成：加入/已在目标内 {int(join_result.get('success_count') or 0) + int(join_result.get('skipped_count') or 0) + int(invite_result.get('success_count') or 0) + int(invite_result.get('skipped_count') or 0)} 个，授权 {int(admin_result.get('success_count') or 0)} 个",
    }


def _resolve_bulk_invite_bootstrap_admin_count(account_count: int) -> int:
    if account_count <= 0:
        return 0
    return min(30, max(3, (int(account_count) + 19) // 20))


async def setup_bulk_invite_admins(task_id: int) -> dict:
    """设置执行账号为群管理员（仅邀请权限）"""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        
        # 1. 获取任务配置
        config_cursor = await db.execute(
            "SELECT * FROM bulk_invite_task_configs WHERE task_id = ?",
            (task_id,),
        )
        config_row = await config_cursor.fetchone()
        await config_cursor.close()
        
        if not config_row:
            return {"ok": False, "message": "任务配置不存在"}
        
        config = dict(config_row)
        creator_account_id = int(config.get("creator_account_id") or 0)
        group_link = str(config.get("group_link") or "").strip()
        
        if not creator_account_id:
            return {"ok": False, "message": "主控账号未设置"}
        
        if not group_link:
            return {"ok": False, "message": "目标群/频道链接为空"}
        
        # 2. 获取执行账号列表
        task_cursor = await db.execute(
            "SELECT account_ids FROM tasks WHERE id = ?",
            (task_id,),
        )
        task_row = await task_cursor.fetchone()
        await task_cursor.close()
        
        if not task_row:
            return {"ok": False, "message": "任务不存在"}
        
        try:
            account_ids = json.loads(task_row["account_ids"] or "[]")
        except json.JSONDecodeError:
            account_ids = []
        
        if not account_ids:
            return {"ok": False, "message": "执行账号列表为空"}
    
    # 3. 获取群主客户端
    creator_client = TELEGRAM_CLIENTS.get(creator_account_id)
    if not creator_client or not creator_client.is_connected():
        return {"ok": False, "message": f"群主账号 {creator_account_id} 未连接"}
    
    try:
        # 4. 解析目标群
        group_entity = await creator_client.get_entity(group_link)
        
        # 5. 批量设置管理员权限
        from telethon.tl.functions.channels import EditAdminRequest
        from telethon.tl.types import ChatAdminRights
        
        success_count = 0
        failed_count = 0
        
        # 只授予邀请用户权限
        admin_rights = ChatAdminRights(
            invite_users=True,
            change_info=False,
            post_messages=False,
            edit_messages=False,
            delete_messages=False,
            ban_users=False,
            pin_messages=False,
            add_admins=False,
            manage_call=False,
        )
        
        for account_id in account_ids:
            try:
                # 获取执行账号的客户端
                account_client = TELEGRAM_CLIENTS.get(account_id)
                if not account_client or not account_client.is_connected():
                    print(f"[批量邀请] 账号 {account_id} 未连接，跳过设置管理员")
                    failed_count += 1
                    continue
                
                # 获取执行账号的用户实体
                me = await account_client.get_me()
                
                # 使用群主账号设置该执行账号为管理员
                await creator_client(EditAdminRequest(
                    channel=group_entity,
                    user_id=me,
                    admin_rights=admin_rights,
                    rank="邀请助手"
                ))
                
                success_count += 1
                print(f"[批量邀请] 已设置账号 {account_id} 为管理员（仅邀请权限）")
                
                # 避免过快触发限制
                await asyncio.sleep(2)
                
            except Exception as exc:
                print(f"[批量邀请] 设置账号 {account_id} 管理员失败: {exc}")
                failed_count += 1
        
        return {
            "ok": True,
            "message": f"管理员设置完成，成功: {success_count}, 失败: {failed_count}",
            "success_count": success_count,
            "failed_count": failed_count,
        }
        
    except Exception as exc:
        return {"ok": False, "message": f"设置管理员失败: {exc}"}
