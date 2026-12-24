from __future__ import annotations

import asyncio
import os
import secrets
import shutil
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

import saas.database as saas_db
from saas.models import (
    Account,
    AgentCommissionLog,
    AgentProfile,
    CommercialOrder,
    EventLog,
    LicenseCard,
    Plan,
    PlatformSetting,
    Subscription,
    SystemAnnouncement,
    Task,
    Tenant,
    utcnow,
)
from saas.realtime import realtime_hub


def _as_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def generate_order_no() -> str:
    day = utcnow().strftime("%Y%m%d")
    return f"ORD-{day}-{secrets.token_hex(3).upper()}"


def generate_card_code(prefix: str = "SC", card_type: str = "renew") -> str:
    tag = {
        "register": "REG",
        "renew": "RNW",
        "upgrade": "UPG",
        "addon": "ADD",
    }.get(card_type, "KEY")
    clean_pre = "".join(ch for ch in (prefix or "SC").upper() if ch.isalnum())[:8] or "SC"
    p1 = secrets.token_hex(2).upper()
    p2 = secrets.token_hex(3).upper()
    return f"{clean_pre}-{tag}-{p1}-{p2}"


def estimate_face_value_usdt(
    plan: Plan | None,
    card_type: str,
    grant_days: int,
    addon_accounts: int = 0,
    addon_tasks: int = 0,
    addon_members: int = 0,
) -> float:
    """Estimate standard USDT retail face value for a card when none is explicitly provided."""
    if card_type == "addon":
        months = max(1.0, round(max(1, grant_days) / 30.0, 2))
        monthly = (max(0, addon_accounts) * 0.4) + (max(0, addon_tasks) * 4.0) + (max(0, addon_members) * 6.0)
        return round(max(5.0, monthly * months), 2)
    base_monthly = float(getattr(plan, "price_usdt", 0.0) or 0.0) if plan is not None else 0.0
    if base_monthly <= 0 and plan is not None and plan.price_cents > 0:
        base_monthly = round(plan.price_cents / 100.0 / 7.2, 2)
    if base_monthly <= 0:
        return 0.0
    return round(base_monthly * (max(1, grant_days) / 30.0), 2)


def get_subscription_expiry_state(sub: Subscription | None, grace_days: int = 3) -> dict[str, Any]:
    now = utcnow()
    if sub is None or sub.current_period_end is None:
        return {
            "expired": False,
            "in_grace": False,
            "hard_expired": False,
            "days_left": 999,
            "period_end": None,
        }
    end_dt = _as_utc(sub.current_period_end)
    assert end_dt is not None
    delta_secs = (end_dt - now).total_seconds()
    days_left = int(delta_secs // 86400) if delta_secs >= 0 else -int((abs(delta_secs) + 86399) // 86400)
    expired = delta_secs < 0
    in_grace = expired and abs(delta_secs) <= max(0, grace_days) * 86400
    hard_expired = expired and not in_grace
    return {
        "expired": expired,
        "in_grace": in_grace,
        "hard_expired": hard_expired,
        "days_left": days_left,
        "period_end": end_dt.isoformat(),
    }


async def load_operations_settings(db: AsyncSession) -> dict[str, Any]:
    row = await db.get(PlatformSetting, "operations")
    val = dict(row.value) if row and isinstance(row.value, dict) else {}
    return {
        "support_contact": str(val.get("support_contact") or "@StarCoreSupport"),
        "backup_domains": [str(x).strip() for x in (val.get("backup_domains") or []) if str(x).strip()],
        "grace_days": max(0, min(30, int(val.get("grace_days") if val.get("grace_days") is not None else 3))),
        "sleep_after_expired_days": max(1, min(90, int(val.get("sleep_after_expired_days") or 7))),
        "usdt_trc20_receiver": str(val.get("usdt_trc20_receiver") or ""),
        "default_first_order_rate": float(val.get("default_first_order_rate") if val.get("default_first_order_rate") is not None else 0.30),
        "default_renewal_rate": float(val.get("default_renewal_rate") if val.get("default_renewal_rate") is not None else 0.20),
        "default_wholesale_discount": float(val.get("default_wholesale_discount") if val.get("default_wholesale_discount") is not None else 0.65),
        "maintenance_notice": str(val.get("maintenance_notice") or ""),
    }


async def resolve_tenant_support_contact(db: AsyncSession, tenant: Tenant | None) -> dict[str, str]:
    ops = await load_operations_settings(db)
    platform_contact = ops["support_contact"]
    if tenant is not None and tenant.referred_by_agent_id:
        ag = await db.get(AgentProfile, tenant.referred_by_agent_id)
        if ag is not None and ag.status == "active" and ag.support_contact.strip():
            return {
                "support_contact": ag.support_contact.strip(),
                "source": "agent",
                "agent_name": ag.name,
            }
    return {
        "support_contact": platform_contact,
        "source": "platform",
        "agent_name": "",
    }


async def settle_agent_commission(
    db: AsyncSession,
    agent_id: str | None,
    order: CommercialOrder,
    tenant: Tenant | None,
    *,
    is_first_order: bool,
) -> float:
    """Credit referral commission to an active commission-enabled agent (never double-credits wholesale cards)."""
    if not agent_id or order.amount_usdt <= 0:
        return 0.0
    if order.pay_method == "prepaid_deduct":
        return 0.0
    ag = await db.get(AgentProfile, agent_id)
    if ag is None or ag.status != "active":
        return 0.0
    if ag.mode not in {"both", "commission"}:
        return 0.0
    rate = float(ag.first_order_rate if is_first_order else ag.renewal_rate)
    if rate <= 0:
        return 0.0
    comm = round(order.amount_usdt * rate, 2)
    if comm <= 0:
        return 0.0
    ag.commission_balance_usdt = round(float(ag.commission_balance_usdt or 0.0) + comm, 2)
    ag.total_earned_usdt = round(float(ag.total_earned_usdt or 0.0) + comm, 2)
    ag.updated_at = utcnow()
    order.commission_usdt = comm
    db.add(
        AgentCommissionLog(
            agent_id=ag.id,
            order_id=order.id,
            tenant_id=tenant.id if tenant else order.tenant_id,
            tenant_name=tenant.name if tenant else order.tenant_name,
            kind="first_order" if is_first_order else "renewal",
            wallet="commission",
            amount_usdt=comm,
            balance_after_usdt=ag.commission_balance_usdt,
            rate=rate,
            note=f"{'首单' if is_first_order else '续费/升级'}返佣（订单 {order.order_no}，实付 {order.amount_usdt:.2f} USDT × {int(round(rate * 100))}%）",
        )
    )
    return comm


async def apply_card_redemption(
    db: AsyncSession,
    tenant: Tenant,
    sub: Subscription,
    card: LicenseCard,
    actor_email: str,
) -> tuple[CommercialOrder, float, str]:
    """
    Redeem a renew / upgrade / addon card onto an existing workspace.
    Returns `(order, commission_usdt, summary_message)`.
    """
    now = utcnow()
    if card.status != "unused":
        raise ValueError("该卡密已被核销或已作废")
    if card.card_type == "register":
        raise ValueError("该卡密为「开户注册码」，请在新账号注册页面使用")
    exp = _as_utc(card.expires_at)
    if exp is not None and exp < now:
        raise ValueError("该卡密已超过有效核销期限")

    summary_parts: list[str] = []
    if card.card_type in {"renew", "upgrade"}:
        target_plan = await db.get(Plan, card.plan_code)
        if target_plan is None:
            raise ValueError(f"卡密关联的套餐「{card.plan_code}」不存在")
        cur_end = _as_utc(sub.current_period_end) or now
        base_dt = cur_end if cur_end > now else now
        if card.card_type == "upgrade":
            sub.plan_code = target_plan.code
            if card.grant_days > 0:
                sub.current_period_end = base_dt + timedelta(days=card.grant_days)
            summary_parts.append(f"已升级至「{target_plan.name}」")
            if card.grant_days > 0:
                summary_parts.append(f"有效期顺延 {card.grant_days} 天")
        else:
            # Renew: extend period; if previously on free/trial, switch to card plan
            if sub.plan_code == "free" and target_plan.code != "free":
                sub.plan_code = target_plan.code
            sub.current_period_end = base_dt + timedelta(days=max(1, card.grant_days))
            summary_parts.append(f"套餐续期 +{max(1, card.grant_days)} 天")
        sub.status = "active"
        if tenant.status == "suspended" and "到期" in (tenant.suspended_reason or ""):
            tenant.status = "active"
            tenant.suspended_reason = ""
    elif card.card_type == "addon":
        cur_addon_end = _as_utc(tenant.addon_expires_at)
        addon_base = cur_addon_end if (cur_addon_end and cur_addon_end > now) else now
        if cur_addon_end is None or cur_addon_end <= now:
            tenant.extra_accounts = 0
            tenant.extra_running_tasks = 0
            tenant.extra_members = 0
        tenant.extra_accounts = int(tenant.extra_accounts or 0) + max(0, int(card.addon_accounts or 0))
        tenant.extra_running_tasks = int(tenant.extra_running_tasks or 0) + max(0, int(card.addon_tasks or 0))
        tenant.extra_members = int(tenant.extra_members or 0) + max(0, int(card.addon_members or 0))
        tenant.addon_expires_at = addon_base + timedelta(days=max(1, int(card.grant_days or 30)))
        bits = []
        if card.addon_accounts > 0:
            bits.append(f"+{card.addon_accounts} 托管号")
        if card.addon_tasks > 0:
            bits.append(f"+{card.addon_tasks} 并行任务")
        if card.addon_members > 0:
            bits.append(f"+{card.addon_members} 团队席位")
        summary_parts.append(f"扩容包生效（{' / '.join(bits) or '配额扩展'}，有效期 +{max(1, int(card.grant_days or 30))} 天）")

    # Attribute unattributed tenant to card's agent if applicable
    if not tenant.referred_by_agent_id and card.agent_id:
        tenant.referred_by_agent_id = card.agent_id

    card.status = "redeemed"
    card.redeemed_by_tenant_id = tenant.id
    card.redeemed_by_email = actor_email
    card.redeemed_at = now

    is_wholesale_paid = bool(card.agent_id and float(card.wholesale_cost_usdt or 0.0) > 0)
    order = CommercialOrder(
        order_no=generate_order_no(),
        tenant_id=tenant.id,
        tenant_name=tenant.name,
        agent_id=tenant.referred_by_agent_id or card.agent_id,
        order_type=card.card_type,
        plan_code=card.plan_code,
        grant_days=int(card.grant_days or 0),
        amount_usdt=0.0 if is_wholesale_paid else float(card.face_value_usdt or 0.0),
        amount_cny=0.0,
        currency="USDT",
        pay_method="prepaid_deduct" if is_wholesale_paid else "card_redeem",
        card_code=card.code,
        status="paid",
        note=f"卡密核销（{card.code}）" + (f" · {card.note}" if card.note else ""),
        operator_email=actor_email,
    )
    db.add(order)
    await db.flush()

    comm = 0.0
    if not is_wholesale_paid and tenant.referred_by_agent_id and float(card.face_value_usdt or 0.0) > 0:
        comm = await settle_agent_commission(
            db, tenant.referred_by_agent_id, order, tenant, is_first_order=False
        )

    db.add(
        EventLog(
            tenant_id=tenant.id,
            level="info",
            event_type="CARD_REDEEMED",
            message=f"{actor_email} 核销卡密 {card.code}：{'，'.join(summary_parts)}",
        )
    )
    return order, comm, "，".join(summary_parts)


def read_host_resource_snapshot() -> dict[str, Any]:
    """Read real CPU, RAM, disk, and process footprint cleanly on both Linux & Windows."""
    cpu_pct = 0.0
    ram_total_mb = 0
    ram_used_mb = 0
    ram_pct = 0.0
    proc_rss_mb = 0
    try:
        import psutil  # type: ignore

        cpu_pct = round(float(psutil.cpu_percent(interval=0.05)), 1)
        vm = psutil.virtual_memory()
        ram_total_mb = int(vm.total // (1024 * 1024))
        ram_used_mb = int(vm.used // (1024 * 1024))
        ram_pct = round(float(vm.percent), 1)
        proc = psutil.Process(os.getpid())
        proc_rss_mb = int(proc.memory_info().rss // (1024 * 1024))
    except Exception:
        # Clean stdlib fallback if psutil isn't installed
        if os.name == "nt":
            try:
                import ctypes

                class _MEM(ctypes.Structure):
                    _fields_ = [
                        ("dwLength", ctypes.c_ulong),
                        ("dwMemoryLoad", ctypes.c_ulong),
                        ("ullTotalPhys", ctypes.c_ulonglong),
                        ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong),
                        ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong),
                        ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
                    ]

                mem = _MEM()
                mem.dwLength = ctypes.sizeof(_MEM)
                if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(mem)):
                    ram_total_mb = int(mem.ullTotalPhys // (1024 * 1024))
                    ram_used_mb = int((mem.ullTotalPhys - mem.ullAvailPhys) // (1024 * 1024))
                    ram_pct = float(mem.dwMemoryLoad)
            except Exception:
                pass
        else:
            try:
                with open("/proc/meminfo", "r", encoding="utf-8") as fh:
                    kv = {}
                    for ln in fh:
                        parts = ln.split(":")
                        if len(parts) == 2:
                            kv[parts[0].strip()] = int(parts[1].strip().split()[0])
                    tot_kb = kv.get("MemTotal", 0)
                    avail_kb = kv.get("MemAvailable", kv.get("MemFree", 0))
                    if tot_kb > 0:
                        ram_total_mb = tot_kb // 1024
                        ram_used_mb = max(0, (tot_kb - avail_kb) // 1024)
                        ram_pct = round(ram_used_mb * 100.0 / max(1, ram_total_mb), 1)
            except Exception:
                pass

    disk_total_gb = 0.0
    disk_used_gb = 0.0
    disk_pct = 0.0
    try:
        du = shutil.disk_usage(os.getcwd())
        disk_total_gb = round(du.total / (1024 ** 3), 1)
        disk_used_gb = round(du.used / (1024 ** 3), 1)
        disk_pct = round(du.used * 100.0 / max(1, du.total), 1)
    except Exception:
        pass

    return {
        "cpu_percent": cpu_pct,
        "cpu_cores": os.cpu_count() or 1,
        "ram_total_mb": ram_total_mb,
        "ram_used_mb": ram_used_mb,
        "ram_percent": ram_pct,
        "process_rss_mb": proc_rss_mb,
        "disk_total_gb": disk_total_gb,
        "disk_used_gb": disk_used_gb,
        "disk_percent": disk_pct,
    }


async def run_expiry_sweep_once() -> dict[str, int]:
    """
    Periodic subscription lifecycle sweeper:
    1. Expired (> 0s past current_period_end): pause running tasks cleanly.
    2. Hard-expired (> sleep_after_expired_days): disconnect live TG sessions to reclaim RAM & proxy routes.
    """
    from saas.runtime.task_engine import task_executor
    from saas.runtime.telegram_pool import telegram_pool

    paused_tasks = 0
    disconnected_accounts = 0
    now = utcnow()
    try:
        async with saas_db.SessionLocal() as db:
            ops = await load_operations_settings(db)
            sleep_days = int(ops.get("sleep_after_expired_days") or 7)
            subs = (await db.scalars(select(Subscription))).all()
            for sub in subs:
                end_dt = _as_utc(sub.current_period_end)
                if end_dt is None or end_dt >= now:
                    continue
                if sub.status in {"active", "trialing"}:
                    sub.status = "past_due"
                # 1) Pause any running tasks for this expired tenant
                run_tasks = (
                    await db.scalars(
                        select(Task).where(Task.tenant_id == sub.tenant_id, Task.status == "running")
                    )
                ).all()
                for t in run_tasks:
                    await task_executor.stop_task(sub.tenant_id, t.id)
                    t.status = "paused"
                    m = dict(t.metrics or {})
                    m["live_stage"] = "expired"
                    m["live_message"] = "套餐已到期，任务已自动暂停，续费后可继续执行"
                    t.metrics = m
                    paused_tasks += 1
                if run_tasks:
                    db.add(
                        EventLog(
                            tenant_id=sub.tenant_id,
                            level="warn",
                            event_type="SUBSCRIPTION_EXPIRED_PAUSED",
                            message=f"空间套餐已到期，系统已自动暂停 {len(run_tasks)} 个运行中任务，续费后可立即恢复",
                        )
                    )
                # 2) If expired past sleep threshold, disconnect live TG sessions to free RAM
                if (now - end_dt).total_seconds() >= sleep_days * 86400:
                    live_accs = (
                        await db.scalars(select(Account).where(Account.tenant_id == sub.tenant_id))
                    ).all()
                    for acc in live_accs:
                        if telegram_pool.get_live_client(sub.tenant_id, acc.id) is not None:
                            try:
                                await telegram_pool.disconnect_account_real(db, sub.tenant_id, acc)
                                disconnected_accounts += 1
                            except Exception:
                                pass
            await db.commit()
    except Exception:
        pass
    return {"paused_tasks": paused_tasks, "disconnected_accounts": disconnected_accounts}


class SubscriptionExpiryScheduler:
    """Background hourly sweeper enforcing expired-workspace task pause and session sleep."""

    def __init__(self) -> None:
        self._task: asyncio.Task | None = None

    def start(self) -> None:
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._loop(), name="saas-expiry-sweeper")

    async def stop(self) -> None:
        if self._task is not None and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        self._task = None

    async def _loop(self) -> None:
        try:
            await asyncio.sleep(45)
            while True:
                await run_expiry_sweep_once()
                await asyncio.sleep(3600)
        except asyncio.CancelledError:
            raise


expiry_scheduler = SubscriptionExpiryScheduler()
