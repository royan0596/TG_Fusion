"""License and quota management for Telegram AI 自动获客系统.

授权状态本地缓存 + 服务端校验 + 配额下发模型。

核心思想：
- 客户端不硬编码任何配额数字，所有限制都从本模块统一读取。
- 默认免费版（plan=free）无需联网即可使用。
- 专业版 / 企业版通过授权码激活；激活/刷新通过远程授权服务（阶段 2 接入 Cloudflare）。
- 授权状态保存在 settings 表里，键名以 ``license.`` 前缀，便于复用现有 settings 体系。
- 所有规模限制（任务、账号、客户库等）都集中在 ``DEFAULT_QUOTAS`` 中，按 plan 区分。

详细设计见 .kilo/plans/1779788950574-misty-sailor.md。
"""

from __future__ import annotations

import asyncio
import json
import os
from urllib.error import HTTPError
from urllib.error import URLError
from urllib.request import Request
from urllib.request import urlopen
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import aiosqlite


# ---------- 数据库设置键 ----------

LICENSE_SETTING_KEYS = {
    "plan": "license.plan",
    "license_key": "license.license_key",
    "license_status": "license.license_status",
    "billing_period": "license.billing_period",
    "subscription_status": "license.subscription_status",
    "device_id": "license.device_id",
    "expires_at": "license.expires_at",
    "activated_at": "license.activated_at",
    "renewed_at": "license.renewed_at",
    "last_checked_at": "license.last_checked_at",
    "quota_json": "license.quota_json",
    "signature": "license.signature",
    "device_limit": "license.device_limit",
    "ai_usage_json": "license.ai_usage_json",
}


# ---------- 默认配额 ----------
#
# 客户端只把这份 default 当作“服务端不可达时的兜底”。
# 真实生效配额来自 settings 中的 quota_json（由远程授权服务下发）。
# 调整免费版/PRO 版默认值，只需要修改这里即可。

DEFAULT_QUOTAS: dict[str, dict[str, Any]] = {
    "free": {
        "max_running_tasks": 1,
        "max_tasks": 3,
        "max_accounts": 10,
        "max_account_groups": 0,
        "max_groups_per_task": 50,
        "max_keywords_per_task": 10,
        "max_customers": 200,
        "max_contacts": 1000,
        "max_tg_resources": 100,
        "max_daily_hits": 50,
        "max_daily_dm_sends": 0,
        "max_daily_forward_records": 0,
        "max_daily_group_message_groups": 0,
        "max_daily_collected_contacts": 0,
        "allow_group_monitor": True,
        "allow_active_user_collect": True,
        "allow_asset_group_message": True,
        "allow_bulk_invite": True,
        "max_bulk_invite_per_account": 5,
        "max_bulk_invite_contacts_import": 1000,
        "allow_bulk_join_groups": True,
        "max_bulk_join_groups_per_task": 10,
        "max_bulk_join_accounts_per_group": 1,
        "max_bulk_join_concurrent_accounts": 1,
        "max_daily_bulk_join_attempts": 20,
        "max_group_engagement_targets_per_task": 2,
        "max_group_engagement_targets_total": 2,
        "max_daily_group_engagement_sends": 10,
        "allow_group_engagement": True,
        "allow_group_engagement_auto_send": False,
        "allow_group_engagement_proactive": False,
        "allow_account_nurture": True,
        "max_ai_requests_monthly": 500,
        "log_retention_count": 0,
        "log_retention_days": 0,
        "allow_export": True,
    },
    "pro": {
        "max_running_tasks": 10,
        "max_tasks": 100,
        "max_accounts": 0,
        "max_account_groups": 0,
        "max_groups_per_task": 1000,
        "max_keywords_per_task": 0,
        "max_customers": 50000,
        "max_contacts": 100000,
        "max_tg_resources": 50000,
        "max_daily_hits": 5000,
        "max_daily_dm_sends": 0,  # 0 表示按风控/账号状态执行，不单独限额
        "max_daily_forward_records": 0,
        "max_daily_group_message_groups": 0,  # 0 表示按风控执行
        "max_daily_collected_contacts": 0,
        "allow_group_monitor": True,
        "allow_active_user_collect": True,
        "allow_asset_group_message": True,
        "allow_bulk_invite": True,
        "max_bulk_invite_per_account": 0,
        "max_bulk_invite_contacts_import": 10000,
        "allow_bulk_join_groups": True,
        "max_bulk_join_groups_per_task": 500,
        "max_bulk_join_accounts_per_group": 10,
        "max_bulk_join_concurrent_accounts": 10,
        "max_daily_bulk_join_attempts": 1000,
        "max_group_engagement_targets_per_task": 50,
        "max_group_engagement_targets_total": 100,
        "max_daily_group_engagement_sends": 200,
        "allow_group_engagement": True,
        "allow_group_engagement_auto_send": True,
        "allow_group_engagement_proactive": True,
        "allow_account_nurture": True,
        "max_ai_requests_monthly": 5000,
        "log_retention_count": 0,
        "log_retention_days": 0,
        "allow_export": True,
    },
    "team": {
        "max_running_tasks": 0,
        "max_tasks": 0,  # 0 表示不限
        "max_accounts": 0,
        "max_account_groups": 0,
        "max_groups_per_task": 0,
        "max_keywords_per_task": 0,
        "max_customers": 0,
        "max_contacts": 0,
        "max_tg_resources": 0,
        "max_daily_hits": 0,
        "max_daily_dm_sends": 0,
        "max_daily_forward_records": 0,
        "max_daily_group_message_groups": 0,
        "max_daily_collected_contacts": 0,
        "allow_group_monitor": True,
        "allow_active_user_collect": True,
        "allow_asset_group_message": True,
        "allow_bulk_invite": True,
        "max_bulk_invite_per_account": 0,
        "max_bulk_invite_contacts_import": 0,
        "allow_bulk_join_groups": True,
        "max_bulk_join_groups_per_task": 0,
        "max_bulk_join_accounts_per_group": 0,
        "max_bulk_join_concurrent_accounts": 30,
        "max_daily_bulk_join_attempts": 5000,
        "max_group_engagement_targets_per_task": 300,
        "max_group_engagement_targets_total": 1000,
        "max_daily_group_engagement_sends": 2000,
        "allow_group_engagement": True,
        "allow_group_engagement_auto_send": True,
        "allow_group_engagement_proactive": True,
        "allow_account_nurture": True,
        "max_ai_requests_monthly": 30000,
        "log_retention_count": 0,
        "log_retention_days": 0,
        "allow_export": True,
    },
}


# ---------- 套餐元信息（用于 UI 展示） ----------

PLAN_LABELS = {
    "free": "免费版",
    "pro": "PRO 版",
    "team": "Team 企业版",
}


# ---------- 远程授权服务地址 ----------
#
# 阶段 2 接入 Cloudflare 后填入实际 URL。这里允许通过环境变量覆盖，方便切换环境。

LICENSE_ENDPOINT = os.environ.get(
    "TG_AI_LICENSE_ENDPOINT",
    "https://telegram-ai-license-worker.freedom2130.workers.dev",
).rstrip("/")

# 离线宽限期：服务端不可达时，本地缓存允许继续被使用的时间窗
OFFLINE_GRACE_DAYS = 7


# ---------- 启动锁，避免并发激活/刷新 ----------

_LICENSE_LOCK: asyncio.Lock | None = None


def _license_lock() -> asyncio.Lock:
    global _LICENSE_LOCK
    if _LICENSE_LOCK is None:
        _LICENSE_LOCK = asyncio.Lock()
    return _LICENSE_LOCK


# ---------- 工具函数 ----------


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def _utc_iso(value: datetime) -> str:
    return value.strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    text = value.strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return None


def _ensure_aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def _normalize_plan(value: Any) -> str:
    plan = str(value or "").strip().lower()
    if plan in DEFAULT_QUOTAS:
        return plan
    return "free"


def _generate_device_id() -> str:
    """生成一个稳定的本机设备 ID。"""
    return uuid.uuid4().hex


async def _post_remote_json(path: str, payload: dict[str, Any]) -> dict[str, Any]:
    """通过标准库调用远程授权服务。

    这里用 asyncio.to_thread 包一层，避免引入额外 HTTP 客户端依赖。
    """

    def _send() -> dict[str, Any]:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        request = Request(
            f"{LICENSE_ENDPOINT}{path}",
            data=body,
            headers={
                "Content-Type": "application/json",
                "User-Agent": f"telegram-ai-autogrowth/{os.environ.get('TG_AI_APP_VERSION', '1.0.0')}",
            },
            method="POST",
        )
        try:
            with urlopen(request, timeout=8) as response:
                text = response.read().decode("utf-8", errors="replace")
        except HTTPError as exc:
            text = exc.read().decode("utf-8", errors="replace")
            try:
                data = json.loads(text) if text else {}
            except json.JSONDecodeError as decode_exc:
                raise RuntimeError(f"授权服务返回异常：HTTP {exc.code}") from decode_exc
            message = str(data.get("message") or f"授权服务返回异常：HTTP {exc.code}").strip()
            raise RuntimeError(message) from exc
        except URLError as exc:
            raise RuntimeError("无法连接授权服务，请稍后再试") from exc

        try:
            data = json.loads(text) if text else {}
        except json.JSONDecodeError as exc:
            raise RuntimeError("授权服务返回了无效数据") from exc
        if not isinstance(data, dict):
            raise RuntimeError("授权服务返回了无效结构")
        return data

    return await asyncio.to_thread(_send)


async def post_license_service_json(path: str, payload: dict[str, Any], *, timeout: int = 30) -> dict[str, Any]:
    """调用远程授权/AI 控制服务，供 AI Gateway 等业务复用。"""

    def _send() -> dict[str, Any]:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        request = Request(
            f"{LICENSE_ENDPOINT}{path}",
            data=body,
            headers={
                "Content-Type": "application/json",
                "User-Agent": f"telegram-ai-autogrowth/{os.environ.get('TG_AI_APP_VERSION', '1.0.0')}",
            },
            method="POST",
        )
        try:
            with urlopen(request, timeout=timeout) as response:
                text = response.read().decode("utf-8", errors="replace")
        except HTTPError as exc:
            text = exc.read().decode("utf-8", errors="replace")
            try:
                data = json.loads(text) if text else {}
            except json.JSONDecodeError as decode_exc:
                raise RuntimeError(f"远程服务返回异常：HTTP {exc.code}") from decode_exc
            if isinstance(data, dict):
                return data
            raise RuntimeError(f"远程服务返回异常：HTTP {exc.code}") from exc
        except URLError as exc:
            raise RuntimeError("无法连接 AI 服务，请稍后再试") from exc

        try:
            data = json.loads(text) if text else {}
        except json.JSONDecodeError as exc:
            raise RuntimeError("AI 服务返回了无效数据") from exc
        if not isinstance(data, dict):
            raise RuntimeError("AI 服务返回了无效结构")
        return data

    return await asyncio.to_thread(_send)


async def get_license_identity(db_path) -> dict[str, Any]:
    """返回远端 AI 控制层需要的授权身份。未激活免费版不能使用远端内置 AI。"""
    state = await get_license_state(db_path)
    return {
        "license_key": state.get("license_key") or "",
        "device_id": state.get("device_id") or "",
        "plan": state.get("plan") or "free",
    }


async def _get_remote_json(path: str) -> dict[str, Any]:
    """读取远程公开配置，例如免费版后台配额。"""

    def _send() -> dict[str, Any]:
        request = Request(
            f"{LICENSE_ENDPOINT}{path}",
            headers={
                "Accept": "application/json",
                "User-Agent": f"telegram-ai-autogrowth/{os.environ.get('TG_AI_APP_VERSION', '1.0.0')}",
            },
            method="GET",
        )
        try:
            with urlopen(request, timeout=5) as response:
                text = response.read().decode("utf-8", errors="replace")
        except (HTTPError, URLError) as exc:
            raise RuntimeError("无法读取远程免费版配额") from exc
        try:
            data = json.loads(text) if text else {}
        except json.JSONDecodeError as exc:
            raise RuntimeError("远程免费版配额返回了无效数据") from exc
        if not isinstance(data, dict):
            raise RuntimeError("远程免费版配额返回了无效结构")
        return data

    return await asyncio.to_thread(_send)


def _normalize_quota(raw_quota: Any, fallback: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(raw_quota, dict):
        return dict(fallback)
    quota = dict(fallback)
    for key, fallback_value in fallback.items():
        value = raw_quota.get(key, fallback_value)
        if isinstance(fallback_value, bool):
            quota[key] = bool(value)
            continue
        try:
            quota[key] = max(0, int(value))
        except (TypeError, ValueError):
            quota[key] = int(fallback_value or 0)
    return quota


async def refresh_free_quota(db_path) -> dict[str, Any] | None:
    """从授权后台拉取免费版计划配额，并写入本地缓存。失败时返回 None。"""
    try:
        response = await _get_remote_json("/api/license/free-quota")
    except RuntimeError:
        return None
    if not response.get("ok"):
        return None
    quota = _normalize_quota(response.get("quota"), DEFAULT_QUOTAS["free"])
    async with aiosqlite.connect(db_path) as db:
        await _ensure_default_state(db)
        await _write_settings(
            db,
            {
                LICENSE_SETTING_KEYS["quota_json"]: json.dumps(quota, ensure_ascii=False),
                LICENSE_SETTING_KEYS["last_checked_at"]: str(response.get("last_checked_at") or _utc_iso(_utcnow())),
            },
        )
        await db.commit()
    return quota


async def _write_license_state(db_path, state: dict[str, Any]) -> None:
    async with aiosqlite.connect(db_path) as db:
        await _ensure_default_state(db)
        plan = _normalize_plan(state.get("plan"))
        quota = _normalize_quota(
            state.get("quota"),
            DEFAULT_QUOTAS.get(plan, DEFAULT_QUOTAS["free"]),
        )
        updates = {
            LICENSE_SETTING_KEYS["plan"]: plan,
            LICENSE_SETTING_KEYS["license_key"]: str(state.get("license_key") or "").strip(),
            LICENSE_SETTING_KEYS["license_status"]: str(state.get("license_status") or "active").strip(),
            LICENSE_SETTING_KEYS["billing_period"]: str(state.get("billing_period") or "").strip(),
            LICENSE_SETTING_KEYS["subscription_status"]: str(state.get("subscription_status") or "").strip(),
            LICENSE_SETTING_KEYS["device_id"]: str(state.get("device_id") or "").strip() or _generate_device_id(),
            LICENSE_SETTING_KEYS["expires_at"]: str(state.get("expires_at") or "").strip(),
            LICENSE_SETTING_KEYS["activated_at"]: str(state.get("activated_at") or "").strip(),
            LICENSE_SETTING_KEYS["renewed_at"]: str(state.get("renewed_at") or "").strip(),
            LICENSE_SETTING_KEYS["last_checked_at"]: str(state.get("last_checked_at") or _utc_iso(_utcnow())).strip(),
            LICENSE_SETTING_KEYS["quota_json"]: json.dumps(quota, ensure_ascii=False),
            LICENSE_SETTING_KEYS["signature"]: str(state.get("signature") or "").strip(),
            LICENSE_SETTING_KEYS["device_limit"]: str(int(state.get("device_limit") or 1)),
            LICENSE_SETTING_KEYS["ai_usage_json"]: json.dumps(state.get("ai_usage") if isinstance(state.get("ai_usage"), dict) else {}, ensure_ascii=False),
        }
        await _write_settings(db, updates)
        await db.commit()


async def _get_device_id(db_path) -> str:
    async with aiosqlite.connect(db_path) as db:
        state = await _ensure_default_state(db)
        return state.get(LICENSE_SETTING_KEYS["device_id"]) or _generate_device_id()


# ---------- settings 读写 ----------


async def _read_settings(db: aiosqlite.Connection, keys: list[str]) -> dict[str, str]:
    placeholders = ",".join("?" for _ in keys)
    cursor = await db.execute(
        f"SELECT key, value FROM settings WHERE key IN ({placeholders})",
        keys,
    )
    rows = await cursor.fetchall()
    await cursor.close()
    return {str(row[0]): str(row[1] or "") for row in rows}


async def _write_settings(db: aiosqlite.Connection, values: dict[str, str]) -> None:
    if not values:
        return
    for key, value in values.items():
        await db.execute(
            "INSERT INTO settings(key, value, updated_at) VALUES (?, ?, CURRENT_TIMESTAMP) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = CURRENT_TIMESTAMP",
            (key, value),
        )


# ---------- 默认免费版状态初始化 ----------


async def _ensure_default_state(db: aiosqlite.Connection) -> dict[str, str]:
    keys = list(LICENSE_SETTING_KEYS.values())
    state = await _read_settings(db, keys)
    updates: dict[str, str] = {}

    if not state.get(LICENSE_SETTING_KEYS["plan"]):
        updates[LICENSE_SETTING_KEYS["plan"]] = "free"
    if not state.get(LICENSE_SETTING_KEYS["license_status"]):
        updates[LICENSE_SETTING_KEYS["license_status"]] = "unactivated"
    if not state.get(LICENSE_SETTING_KEYS["device_id"]):
        updates[LICENSE_SETTING_KEYS["device_id"]] = _generate_device_id()
    if not state.get(LICENSE_SETTING_KEYS["quota_json"]):
        updates[LICENSE_SETTING_KEYS["quota_json"]] = json.dumps(
            DEFAULT_QUOTAS["free"], ensure_ascii=False
        )
    if not state.get(LICENSE_SETTING_KEYS["ai_usage_json"]):
        updates[LICENSE_SETTING_KEYS["ai_usage_json"]] = "{}"

    if updates:
        await _write_settings(db, updates)
        await db.commit()
        state.update(updates)

    return state


# ---------- 状态读取 ----------


async def get_license_state(db_path) -> dict[str, Any]:
    """读取当前授权状态，返回结构稳定的字典。

    `db_path` 用 Path 类型也可以，aiosqlite 会接收。
    """
    async with aiosqlite.connect(db_path) as db:
        state = await _ensure_default_state(db)

    plan = _normalize_plan(state.get(LICENSE_SETTING_KEYS["plan"]))
    if plan == "free" and not state.get(LICENSE_SETTING_KEYS["license_key"]):
        refreshed_quota = await refresh_free_quota(db_path)
        if refreshed_quota is not None:
            async with aiosqlite.connect(db_path) as db:
                state = await _ensure_default_state(db)
    quota_text = state.get(LICENSE_SETTING_KEYS["quota_json"]) or ""
    try:
        cached_quota = json.loads(quota_text) if quota_text else {}
    except json.JSONDecodeError:
        cached_quota = {}
    if not isinstance(cached_quota, dict):
        cached_quota = {}
    quota = _normalize_quota(
        cached_quota,
        DEFAULT_QUOTAS.get(plan, DEFAULT_QUOTAS["free"]),
    )
    if quota != cached_quota:
        async with aiosqlite.connect(db_path) as db:
            await _write_settings(
                db,
                {
                    LICENSE_SETTING_KEYS["quota_json"]: json.dumps(
                        quota, ensure_ascii=False
                    )
                },
            )
            await db.commit()
    ai_usage_text = state.get(LICENSE_SETTING_KEYS["ai_usage_json"]) or ""
    try:
        ai_usage = json.loads(ai_usage_text) if ai_usage_text else {}
    except json.JSONDecodeError:
        ai_usage = {}
    if not isinstance(ai_usage, dict):
        ai_usage = {}

    expires_at = _ensure_aware(_parse_iso(state.get(LICENSE_SETTING_KEYS["expires_at"])))
    last_checked = _ensure_aware(
        _parse_iso(state.get(LICENSE_SETTING_KEYS["last_checked_at"]))
    )
    now = _utcnow()
    expired = bool(expires_at and expires_at < now)
    if expired and plan != "free":
        plan = "free"
        quota = DEFAULT_QUOTAS["free"]

    days_remaining: int | None = None
    if expires_at and not expired:
        days_remaining = max(0, (expires_at - now).days)

    return {
        "plan": plan,
        "plan_label": PLAN_LABELS.get(plan, plan),
        "license_key": state.get(LICENSE_SETTING_KEYS["license_key"]) or "",
        "license_status": state.get(LICENSE_SETTING_KEYS["license_status"]) or "unactivated",
        "billing_period": state.get(LICENSE_SETTING_KEYS["billing_period"]) or "",
        "subscription_status": state.get(LICENSE_SETTING_KEYS["subscription_status"]) or "",
        "device_id": state.get(LICENSE_SETTING_KEYS["device_id"]) or "",
        "device_limit": int(state.get(LICENSE_SETTING_KEYS["device_limit"]) or 0) or 1,
        "expires_at": _utc_iso(expires_at) if expires_at else "",
        "activated_at": state.get(LICENSE_SETTING_KEYS["activated_at"]) or "",
        "renewed_at": state.get(LICENSE_SETTING_KEYS["renewed_at"]) or "",
        "last_checked_at": _utc_iso(last_checked) if last_checked else "",
        "quota": quota,
        "ai_usage": ai_usage,
        "expired": expired,
        "days_remaining": days_remaining,
        "endpoint": LICENSE_ENDPOINT,
    }


async def get_quota(db_path) -> dict[str, Any]:
    """快捷方法：返回当前生效的配额对象。"""
    state = await get_license_state(db_path)
    return state.get("quota") or DEFAULT_QUOTAS["free"]


async def get_plan(db_path) -> str:
    state = await get_license_state(db_path)
    return state.get("plan") or "free"


# ---------- 配额辅助 ----------


def quota_value(quota: dict[str, Any], key: str, default: int = 0) -> int:
    """读取配额数字。0 表示不限。"""
    try:
        value = int(quota.get(key, default))
    except (TypeError, ValueError):
        value = default
    return value


def is_unlimited(quota: dict[str, Any], key: str) -> bool:
    return quota_value(quota, key, 0) == 0


# ---------- 激活 / 刷新 / 解绑 ----------


async def activate_license(db_path, license_key: str) -> dict[str, Any]:
    """激活授权码，向远程授权服务请求并写入本地缓存。"""
    key = (license_key or "").strip()
    if not key:
        return {"ok": False, "message": "授权码不能为空"}

    async with _license_lock():
        device_id = await _get_device_id(db_path)
        response = await _post_remote_json(
            "/api/license/activate",
            {
                "license_key": key,
                "device_id": device_id,
                "app_version": os.environ.get("TG_AI_APP_VERSION", "1.0.0"),
                "os": "windows",
            },
        )
        if not response.get("ok"):
            return {"ok": False, "message": str(response.get("message") or "授权激活失败")}
        state = response.get("state")
        if not isinstance(state, dict):
            return {"ok": False, "message": "授权服务返回了无效状态"}
        await _write_license_state(db_path, state)
        return {"ok": True, "state": await get_license_state(db_path)}


async def refresh_license(db_path) -> dict[str, Any]:
    """刷新授权状态。

    - 免费版或未激活：只返回本地状态。
    - 已激活：远程刷新后回写本地缓存。
    - 远程不可达：在离线宽限期内继续使用本地缓存。
    """
    current = await get_license_state(db_path)
    if current.get("plan") == "free" or not current.get("license_key"):
        await refresh_free_quota(db_path)
        current = await get_license_state(db_path)
        return {"ok": True, "state": current}

    async with _license_lock():
        current = await get_license_state(db_path)
        if current.get("plan") == "free" or not current.get("license_key"):
            return {"ok": True, "state": current}

        try:
            response = await _post_remote_json(
                "/api/license/refresh",
                {
                    "license_key": current.get("license_key") or "",
                    "device_id": current.get("device_id") or "",
                    "app_version": os.environ.get("TG_AI_APP_VERSION", "1.0.0"),
                    "os": "windows",
                },
            )
        except RuntimeError:
            last_checked = _ensure_aware(_parse_iso(current.get("last_checked_at") or ""))
            if last_checked and _utcnow() - last_checked <= timedelta(days=OFFLINE_GRACE_DAYS):
                return {"ok": True, "state": current, "offline": True}
            return {"ok": False, "message": "无法连接授权服务，且已超过离线宽限期"}

        if not response.get("ok"):
            message = str(response.get("message") or "授权刷新失败").strip()
            return {"ok": False, "message": message}

        state = response.get("state")
        if not isinstance(state, dict):
            return {"ok": False, "message": "授权服务返回了无效状态"}
        await _write_license_state(db_path, state)
        return {"ok": True, "state": await get_license_state(db_path)}


async def deactivate_license(db_path) -> dict[str, Any]:
    """本机解绑授权，恢复为免费版。"""
    async with _license_lock():
        async with aiosqlite.connect(db_path) as db:
            await _ensure_default_state(db)
            updates = {
                LICENSE_SETTING_KEYS["plan"]: "free",
                LICENSE_SETTING_KEYS["license_key"]: "",
                LICENSE_SETTING_KEYS["license_status"]: "unactivated",
                LICENSE_SETTING_KEYS["billing_period"]: "",
                LICENSE_SETTING_KEYS["subscription_status"]: "",
                LICENSE_SETTING_KEYS["expires_at"]: "",
                LICENSE_SETTING_KEYS["activated_at"]: "",
                LICENSE_SETTING_KEYS["renewed_at"]: "",
                LICENSE_SETTING_KEYS["last_checked_at"]: _utc_iso(_utcnow()),
                LICENSE_SETTING_KEYS["quota_json"]: json.dumps(
                    DEFAULT_QUOTAS["free"], ensure_ascii=False
                ),
                LICENSE_SETTING_KEYS["signature"]: "",
                LICENSE_SETTING_KEYS["device_limit"]: "1",
                LICENSE_SETTING_KEYS["ai_usage_json"]: "{}",
            }
            await _write_settings(db, updates)
            await db.commit()
    state = await get_license_state(db_path)
    return {"ok": True, "state": state}
