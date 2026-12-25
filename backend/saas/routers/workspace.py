from __future__ import annotations

from typing import Annotated, Any
import asyncio
import secrets
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from saas import database as saas_db
from saas.commerce import (
    apply_card_redemption,
    get_subscription_expiry_state,
    load_operations_settings,
    resolve_tenant_support_contact,
)
from saas.config import UPLOAD_ROOT
from saas.database import get_db
from saas.deps import AuthContext, compute_effective_quotas, get_current_ctx, require_operator, require_permission, require_superadmin
from saas.models import (
    Account,
    AccountGroup,
    AccountJoinedGroup,
    AccountLease,
    ApiProfile,
    CommercialOrder,
    ContactCustomer,
    Conversation,
    ConversationMessage,
    EventLog,
    KnowledgeBase,
    LicenseCard,
    Plan,
    PlatformSetting,
    ProxyRuntimeState,
    ProxyServer,
    RiskTemplate,
    Subscription,
    Task,
    TaskOutboxEvent,
    TaskRunRecord,
    Tenant,
    TenantSetting,
    TgResource,
    TgResourceTag,
    UploadedFile,
    utcnow,
)
from saas.realtime import realtime_hub
from saas.runtime.ai_engine import (
    PROVIDER_DEFAULTS,
    generate_tenant_reply,
    load_tenant_ai_config,
    save_tenant_ai_config,
    test_tenant_ai_connection,
)
from saas.runtime.proxy_engine import (
    ensure_account_has_bound_proxy,
    get_tenant_plan_code,
    get_tenant_proxy_quotas,
    get_tenant_test_progress,
    has_available_proxies,
    make_route_id,
    proxy_allowed_for_plan,
    proxy_gateway,
    refresh_subscription_proxy,
    restart_tenant_proxy_gateway,
    set_tenant_test_progress,
    stop_tenant_proxy_gateway,
    test_proxies_concurrent,
    test_single_proxy_real,
    test_single_subscription_node_real,
    visible_proxy_clause,
)
from saas.runtime.task_engine import build_tg_message_url, task_executor
from saas.runtime.telegram_pool import telegram_pool
from saas.runtime.tg_links import (
    canonicalize_tg_group_link,
    deduplicate_tenant_groups,
    normalize_tg_group_key,
)
from saas.security import encrypt_secret_bytes
from saas.seed import populate_tenant_sample_data

router = APIRouter(prefix="/api/saas", tags=["workspace"])

CONTINUOUS_KINDS = {"monitor", "group_engagement", "account_nurture"}


# =============================================================================
# PROXY & NODE STATUS AGGREGATION (REAL METRICS FROM PG + SING-BOX GATEWAY)
# =============================================================================
TG_SLOW_LATENCY_MS = 1000


def _node_status(rt_status: str, proxy: ProxyServer) -> tuple[str, str]:
    if rt_status == "stopped":
        return "off", "核心已停"
    if rt_status == "error" or not proxy.is_valid or proxy.nodes_online <= 0:
        return "err", "不可用"
    if proxy.nodes_online < proxy.nodes_total:
        return "warn", f"部分离线 ({proxy.nodes_total - proxy.nodes_online})"
    if proxy.latency_ms >= TG_SLOW_LATENCY_MS:
        return "warn", "延迟偏高"
    return "ok", "正常工作"


async def compute_proxy_summary(db: AsyncSession, tenant_id: str) -> dict[str, Any]:
    rt = await db.get(ProxyRuntimeState, tenant_id)
    if rt is None:
        rt = ProxyRuntimeState(tenant_id=tenant_id, status="running", engine="sing-box-cloud", pid=0)
        db.add(rt)
        await db.flush()

    plan_code = await get_tenant_plan_code(db, tenant_id)
    all_proxies = (
        await db.scalars(
            select(ProxyServer)
            .where(visible_proxy_clause(tenant_id), ProxyServer.enabled.is_(True))
            .order_by(ProxyServer.is_system.desc(), ProxyServer.created_at.asc())
        )
    ).all()
    proxies = [p for p in all_proxies if proxy_allowed_for_plan(p, plan_code)]

    bound_rows = (
        await db.execute(
            select(Account.proxy_id, func.count(Account.id))
            .where(Account.tenant_id == tenant_id, Account.proxy_id.is_not(None))
            .group_by(Account.proxy_id)
        )
    ).all()
    bound_map = {str(pid): int(cnt) for pid, cnt in bound_rows}

    node_bound_rows = (
        await db.execute(
            select(Account.proxy_id, Account.proxy_node_key, func.count(Account.id))
            .where(Account.tenant_id == tenant_id, Account.proxy_id.is_not(None))
            .group_by(Account.proxy_id, Account.proxy_node_key)
        )
    ).all()
    node_bound_map = {(str(pid), str(nk or "")): int(cnt) for pid, nk, cnt in node_bound_rows}

    manual_count = sum(1 for p in proxies if p.proxy_type != "订阅")
    sub_count = len(proxies) - manual_count
    nodes_total = 0
    nodes_online = 0
    nodes_healthy = 0
    nodes_slow = 0
    nodes_offline = 0
    lat_sum = 0
    lat_cnt = 0
    bound_total = 0
    node_items: list[dict[str, Any]] = []

    gw_stats = proxy_gateway.get_stats()
    max_subs, max_nodes = await get_tenant_proxy_quotas(db, tenant_id)
    tenant_active_routes = proxy_gateway.tenant_active_route_count(tenant_id)

    is_off = rt.status in {"stopped", "error"}
    for p in proxies:
        nt = max(1, p.nodes_total)
        no = 0 if is_off or not p.is_valid else max(0, min(nt, p.nodes_online))
        off = nt - no
        nodes_total += nt
        nodes_online += no
        nodes_offline += off
        if no > 0:
            if p.proxy_type == "订阅" and (p.subscription_nodes or []):
                sub_ok_nodes = [
                    n for n in (p.subscription_nodes or [])
                    if isinstance(n, dict) and bool(n.get("ok", True))
                ]
                if sub_ok_nodes:
                    sub_slow = min(
                        no,
                        sum(1 for n in sub_ok_nodes if int(n.get("latency_ms") or 0) >= TG_SLOW_LATENCY_MS),
                    )
                    nodes_slow += sub_slow
                    nodes_healthy += no - sub_slow
                elif p.latency_ms >= TG_SLOW_LATENCY_MS:
                    nodes_slow += no
                else:
                    nodes_healthy += no
            elif p.latency_ms >= TG_SLOW_LATENCY_MS:
                nodes_slow += no
            else:
                nodes_healthy += no
            if p.latency_ms > 0:
                lat_sum += p.latency_ms
                lat_cnt += 1
        b_cnt = bound_map.get(p.id, 0)
        bound_total += b_cnt
        st_cls, st_label = _node_status(rt.status, p)
        is_sys = bool(p.is_system)
        sub_nodes_fmt: list[dict[str, Any]] = []
        if p.proxy_type == "订阅":
            for raw_n in p.subscription_nodes or []:
                if not isinstance(raw_n, dict):
                    continue
                nk = str(raw_n.get("node_key") or "")
                rid = str(raw_n.get("route_id") or make_route_id(tenant_id, p.id, nk))
                raw_ok = bool(raw_n.get("ok", True)) and not is_off
                raw_err = str(raw_n.get("last_error") or "")
                safe_err = ("节点暂不可用" if (not raw_ok and raw_err) else "") if is_sys else raw_err
                sub_nodes_fmt.append(
                    {
                        "node_key": nk,
                        "route_id": rid,
                        "is_active": rid in proxy_gateway._active_routes,
                        "name": str(raw_n.get("name") or "未命名节点"),
                        "protocol": "" if is_sys else str(raw_n.get("type") or "vless").upper(),
                        "server": "" if is_sys else str(raw_n.get("server") or ""),
                        "port": 0 if is_sys else int(raw_n.get("port") or 0),
                        "masked_endpoint": "系统加密节点" if is_sys else "",
                        "is_system": is_sys,
                        "assigned_port": 0,
                        "ok": raw_ok,
                        "latency_ms": 0 if is_off else int(raw_n.get("latency_ms") or 0),
                        "handshake_ms": 0 if is_off else int(raw_n.get("handshake_ms") or 0),
                        "bound_accounts": node_bound_map.get((p.id, nk), 0),
                        "last_error": safe_err,
                    }
                )
        display_ep = (
            ("系统内置加密线路 · 平台统一维护" if p.proxy_type == "订阅" else "系统托管专线 · 自动加密路由")
            if is_sys
            else p.endpoint
        )
        display_test_res = (
            (
                f"系统线路就绪 · {no}/{nt} 节点在线"
                if p.proxy_type == "订阅"
                else ("系统专线可用" if p.is_valid else "系统专线维护中")
            )
            if is_sys
            else (p.last_test_result or "")
        )
        eff_handshake_ms = int(getattr(p, "handshake_ms", 0) or 0)
        if eff_handshake_ms <= 0 and sub_nodes_fmt:
            hs_vals = [int(n.get("handshake_ms") or 0) for n in sub_nodes_fmt if n.get("ok") and int(n.get("handshake_ms") or 0) > 0]
            if hs_vals:
                eff_handshake_ms = round(sum(hs_vals) / len(hs_vals))
        node_items.append(
            {
                "id": p.id,
                "name": p.name,
                "short_name": p.short_name or p.name[:14],
                "proxy_type": p.proxy_type,
                "endpoint": display_ep,
                "is_system": is_sys,
                "nodes_total": nt,
                "nodes_online": no,
                "latency_ms": 0 if is_off else p.latency_ms,
                "handshake_ms": 0 if is_off else eff_handshake_ms,
                "status_cls": st_cls,
                "status_label": st_label,
                "last_test_result": display_test_res,
                "bound_accounts": b_cnt,
                "sub_nodes": sub_nodes_fmt,
            }
        )

    avg_latency = round(lat_sum / lat_cnt) if lat_cnt else 0
    effective_state = rt.status
    if effective_state == "running" and nodes_total > 0 and (nodes_online == 0 or nodes_healthy == 0):
        effective_state = "degraded"

    return {
        "status": effective_state,
        "raw_status": rt.status,
        "engine": f"single-port:{gw_stats['mode']}",
        "gateway_mode": gw_stats["mode"],
        "gateway_port": gw_stats["socks_port"],
        "active_routes": gw_stats["active_routes"],
        "tenant_active_routes": tenant_active_routes,
        "max_proxy_subs": max_subs,
        "max_proxy_nodes": max_nodes,
        "gateway_node": rt.gateway_node,
        "pid": int(gw_stats["pid"] or rt.pid or 0),
        "error_message": rt.error_message,
        "last_checked_at": rt.last_checked_at.isoformat(),
        "proxy_count": len(proxies),
        "manual_count": manual_count,
        "sub_count": sub_count,
        "nodes_total": nodes_total,
        "nodes_online": nodes_online,
        "nodes_healthy": nodes_healthy,
        "nodes_slow": nodes_slow,
        "nodes_offline": nodes_offline,
        "avg_latency_ms": avg_latency,
        "bound_accounts": bound_total,
        "items": node_items,
    }


def _fmt_task(t: Task) -> dict[str, Any]:
    return {
        "id": t.id,
        "kind": t.kind,
        "name": t.name,
        "status": t.status,
        "group_name": t.group_name,
        "continuous": t.continuous,
        "config": t.config,
        "metrics": t.metrics,
        "attachment_file_ids": t.attachment_file_ids or [],
        "updated_at": t.updated_at.isoformat(),
    }


# =============================================================================
# OVERVIEW
# =============================================================================
@router.get("/overview")
async def get_overview(
    ctx: Annotated[AuthContext, Depends(get_current_ctx)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict[str, Any]:
    accounts = (await db.scalars(select(Account).where(Account.tenant_id == ctx.tenant_id))).all()
    tasks = (
        await db.scalars(
            select(Task).where(Task.tenant_id == ctx.tenant_id).order_by(Task.updated_at.desc())
        )
    ).all()
    convs = (await db.scalars(select(Conversation).where(Conversation.tenant_id == ctx.tenant_id))).all()
    fixed_setting = await db.get(TenantSetting, (ctx.tenant_id, "fixed_reply_all"))

    online_accounts = sum(1 for a in accounts if telegram_pool.get_live_client(ctx.tenant_id, a.id) is not None)
    real_accounts = sum(1 for a in accounts if a.session_cipher is not None)
    demo_accounts = sum(1 for a in accounts if a.session_cipher is None)
    risk_accounts = [a for a in accounts if a.risk_code or a.status == "restricted"]
    running_tasks = sum(1 for t in tasks if t.status == "running")
    unread_total = sum(c.unread_count for c in convs)

    monitor_hits = sum(int(t.metrics.get("hits", 0)) for t in tasks if t.kind == "monitor")
    engage_hits = sum(int(t.metrics.get("hits", 0)) for t in tasks if t.kind == "group_engagement")

    proxy_summary = await compute_proxy_summary(db, ctx.tenant_id)
    await db.commit()

    fixed_val = fixed_setting.value if fixed_setting and isinstance(fixed_setting.value, dict) else {}
    return {
        "kpis": {
            "online_accounts": online_accounts,
            "total_accounts": len(accounts),
            "real_accounts": real_accounts,
            "demo_accounts": demo_accounts,
            "risk_accounts": len(risk_accounts),
            "running_tasks": running_tasks,
            "total_tasks": len(tasks),
            "unread_messages": unread_total,
            "today_leads": monitor_hits + engage_hits,
            "monitor_hits": monitor_hits,
            "engage_hits": engage_hits,
        },
        "proxy_summary": proxy_summary,
        "risk_alert": (
            {
                "account_id": risk_accounts[0].id,
                "handle": risk_accounts[0].handle,
                "reason": risk_accounts[0].risk_reason or risk_accounts[0].risk_code,
            }
            if risk_accounts
            else None
        ),
        "fixed_reply_all": bool(fixed_val.get("enabled", False)),
        "fixed_reply_text": str(fixed_val.get("text") or "您好，消息已收到，我们将在 5 分钟内回复您。"),
        "recent_tasks": [_fmt_task(t) for t in tasks[:4]],
    }


# =============================================================================
# TASKS (REAL 7-TASK CLOUD EXECUTION ENGINE WITH FULL DESKTOP PARAMETER PARITY)
# =============================================================================
class TaskCreateRequest(BaseModel):
    kind: str = Field(min_length=2, max_length=48)
    name: str = Field(min_length=1, max_length=200)
    group_name: str = Field(default="默认分组", max_length=120)
    targets: list[str] = Field(default_factory=list)
    keywords: list[str] = Field(default_factory=list)
    message_text: str = Field(default="")
    config: dict[str, Any] = Field(default_factory=dict)
    attachment_file_ids: list[str] = Field(default_factory=list)
    start_immediately: bool = Field(default=True)


class TaskUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    group_name: str | None = Field(default=None, max_length=120)
    config: dict[str, Any] | None = None
    attachment_file_ids: list[str] | None = None


class TaskRecordActionRequest(BaseModel):
    action: str = Field(pattern="^(approve|reject|retry|delete)$")
    content: str | None = None


class TaskRecordsClearRequest(BaseModel):
    record_ids: list[str] = Field(default_factory=list)
    retention_limit: int | None = None


def _normalize_task_config(body_cfg: dict[str, Any], targets: list[str], keywords: list[str], message_text: str) -> dict[str, Any]:
    cfg = dict(body_cfg or {})
    if targets and not cfg.get("targets"):
        cfg["targets"] = targets
    if keywords and not cfg.get("keywords"):
        cfg["keywords"] = keywords
    if message_text and not cfg.get("message"):
        cfg["message"] = message_text
    return cfg


def _derive_task_metrics(kind: str, config: dict[str, Any], prev: dict[str, Any] | None = None) -> dict[str, Any]:
    prev_m = dict(prev or {})
    targets = config.get("targets") or config.get("group_links") or config.get("selected_group_links") or []
    t_cnt = len(targets) if isinstance(targets, list) else 0
    if kind == "monitor":
        return {
            "covered_groups": t_cnt,
            "resolved_groups": int(prev_m.get("resolved_groups") or 0),
            "unreachable_groups": int(prev_m.get("unreachable_groups") or 0),
            "active_hours": prev_m.get("active_hours", "待启动"),
            "active_accounts": list(prev_m.get("active_accounts") or []),
            "poll_rounds": int(prev_m.get("poll_rounds") or 0),
            "scanned_messages": int(prev_m.get("scanned_messages") or 0),
            "hits": int(prev_m.get("hits") or 0),
            "length_filtered": int(prev_m.get("length_filtered") or 0),
            "ai_filtered": int(prev_m.get("ai_filtered") or 0),
            "dm_count": int(prev_m.get("dm_count") or 0),
            "forward_count": int(prev_m.get("forward_count") or 0),
            "last_scan_at": str(prev_m.get("last_scan_at") or ""),
            "live_message": str(prev_m.get("live_message") or ""),
        }
    if kind == "group_engagement":
        return {
            "covered_groups": t_cnt,
            "active_hours": prev_m.get("active_hours", "待启动"),
            "hits": int(prev_m.get("hits") or 0),
            "pending_review": int(prev_m.get("pending_review") or 0),
            "sent_total": int(prev_m.get("sent_total") or 0),
            "failed": int(prev_m.get("failed") or 0),
        }
    if kind == "account_nurture":
        return {
            "covered_groups": t_cnt,
            "active_hours": prev_m.get("active_hours", "待启动"),
            "hits": int(prev_m.get("hits") or 0),
            "messages_sent": int(prev_m.get("messages_sent") or 0),
            "replies_sent": int(prev_m.get("replies_sent") or 0),
            "reactions": int(prev_m.get("reactions") or 0),
            "reads": int(prev_m.get("reads") or 0),
            "joins": int(prev_m.get("joins") or 0),
            "failed": int(prev_m.get("failed") or 0),
            "round": int(prev_m.get("round") or 0),
            "pool_total": int(prev_m.get("pool_total") or 0),
            "batch_index": int(prev_m.get("batch_index") or 0),
            "batch_total": int(prev_m.get("batch_total") or 0),
            "online_accounts": int(prev_m.get("online_accounts") or 0),
            "nurtured_accounts": int(prev_m.get("nurtured_accounts") or 0),
            "auto_network_switches": int(prev_m.get("auto_network_switches") or 0),
            "skipped_accounts": int(prev_m.get("skipped_accounts") or 0),
            "live_message": str(prev_m.get("live_message") or ""),
        }
    if kind == "asset_group_message":
        agm = config.get("asset_group_message_config") or {}
        end_cond = str(agm.get("end_condition") or "success_total")
        goal_tot = int(agm.get("total_success_target") or t_cnt or 1) if end_cond == "success_total" else max(1, t_cnt)
        return {
            "done": int(prev_m.get("done") or 0),
            "confirmed": int(prev_m.get("confirmed") or 0),
            "total": goal_tot if agm.get("execution_mode") == "goal" else max(1, t_cnt),
            "groups_total": t_cnt,
            "failed": int(prev_m.get("failed") or 0),
            "skipped": int(prev_m.get("skipped") or 0),
        }
    if kind == "active_user_collect":
        auc = config.get("active_user_collect_config") or {}
        max_tot = max(0, int(auc.get("max_users_total") or 0))
        return {
            "done": int(prev_m.get("done") or 0),
            "hits": int(prev_m.get("hits") or prev_m.get("done") or 0),
            "skipped": int(prev_m.get("skipped") or 0),
            "failed": int(prev_m.get("failed") or 0),
            "total": max_tot if max_tot > 0 else max(1, t_cnt),
            "groups_total": t_cnt,
            "covered_groups": t_cnt,
            "poll_rounds": int(prev_m.get("poll_rounds") or 0),
            "active_hours": prev_m.get("active_hours", "待启动"),
            "live_message": str(prev_m.get("live_message") or ""),
        }
    if kind == "bulk_invite":
        contacts = config.get("contact_list") or []
        c_cnt = len(contacts) if isinstance(contacts, list) else max(0, t_cnt - 1)
        return {
            "done": int(prev_m.get("done") or 0),
            "total": c_cnt,
            "failed": int(prev_m.get("failed") or 0),
            "skipped": int(prev_m.get("skipped") or 0),
            "waiting": max(0, c_cnt - int(prev_m.get("done") or 0) - int(prev_m.get("failed") or 0) - int(prev_m.get("skipped") or 0)),
        }
    if kind == "bulk_join_groups":
        per_g = max(1, int(config.get("target_accounts_per_group") or 1))
        return {
            "done": int(prev_m.get("done") or 0),
            "total": max(1, t_cnt * per_g) if t_cnt else 0,
            "groups_total": t_cnt,
            "failed": int(prev_m.get("failed") or 0),
        }
    # active_user_collect
    max_tot = int((config.get("active_user_collect_config") or {}).get("max_users_total") or 0)
    return {
        "done": int(prev_m.get("done") or 0),
        "total": max_tot or max(1, t_cnt * 20),
        "groups_total": t_cnt,
        "failed": int(prev_m.get("failed") or 0),
    }


def _fmt_task_record(r: TaskRunRecord) -> dict[str, Any]:
    return {
        "id": r.id,
        "task_id": r.task_id,
        "record_type": r.record_type,
        "status": r.status,
        "account_id": r.account_id,
        "account_handle": r.account_handle,
        "target_ref": r.target_ref,
        "target_name": r.target_name,
        "keyword_or_action": r.keyword_or_action,
        "content": r.content,
        "error_message": r.error_message,
        "meta": r.meta or {},
        "created_at": r.created_at.isoformat(),
        "updated_at": r.updated_at.isoformat(),
    }


@router.get("/tasks")
async def list_tasks(
    ctx: Annotated[AuthContext, Depends(get_current_ctx)],
    db: Annotated[AsyncSession, Depends(get_db)],
    status_filter: str | None = Query(default=None, alias="status"),
    q: str | None = Query(default=None),
) -> dict:
    stmt = select(Task).where(Task.tenant_id == ctx.tenant_id)
    if status_filter and status_filter != "all":
        stmt = stmt.where(Task.status == status_filter)
    rows = (await db.scalars(stmt.order_by(Task.updated_at.desc()))).all()
    if q:
        ql = q.strip().lower()
        rows = [t for t in rows if ql in t.name.lower()]
    return {"items": [_fmt_task(t) for t in rows]}


async def _count_dispatchable_accounts(
    db: AsyncSession,
    tenant_id: str,
    group_name: str,
    config: dict[str, Any] | None = None,
) -> tuple[int, int]:
    """Return `(live_count, dispatchable_with_session_count)` for a task's selected account scope."""
    from sqlalchemy import or_

    cfg = config or {}
    g_ids = [str(x).strip() for x in (cfg.get("account_group_ids") or []) if str(x).strip()]
    if cfg.get("account_group_id"):
        g_ids.append(str(cfg["account_group_id"]).strip())
    a_ids = [str(x).strip() for x in (cfg.get("account_ids") or []) if str(x).strip()]

    g_names: list[str] = []
    if g_ids:
        ag_rows = (
            await db.scalars(
                select(AccountGroup).where(AccountGroup.tenant_id == tenant_id, AccountGroup.id.in_(g_ids))
            )
        ).all()
        g_names = [g.name for g in ag_rows if g.name]

    stmt = select(Account).where(Account.tenant_id == tenant_id)
    conds = []
    if a_ids:
        conds.append(Account.id.in_(a_ids))
    if g_ids:
        conds.append(Account.group_id.in_(g_ids))
    if g_names:
        conds.append(Account.group_name.in_(g_names))
    if conds:
        stmt = stmt.where(or_(*conds))

    rows = (await db.scalars(stmt)).all()
    if not rows and conds:
        # Check if tenant has accounts at all so error message can be specific
        return 0, 0
    proxies_exist = await has_available_proxies(db, tenant_id)
    valid_proxy_ids: set[str] = set()
    if proxies_exist:
        p_rows = (
            await db.scalars(
                select(ProxyServer).where(visible_proxy_clause(tenant_id), ProxyServer.enabled.is_(True))
            )
        ).all()
        valid_proxy_ids = {p.id for p in p_rows}

    live_cnt = 0
    dispatchable_cnt = 0
    unbound_with_session = 0
    for a in rows:
        has_sess = a.session_cipher is not None and a.session_format in {"string", "sqlite_file"}
        has_bound_proxy = (not proxies_exist) or (bool(a.proxy_id) and a.proxy_id in valid_proxy_ids)
        if telegram_pool.get_live_client(tenant_id, a.id) is not None and has_bound_proxy:
            live_cnt += 1
            dispatchable_cnt += 1
        elif has_sess:
            if has_bound_proxy:
                dispatchable_cnt += 1
            else:
                unbound_with_session += 1
    return live_cnt, dispatchable_cnt


async def _check_task_proxy_binding_gap(
    db: AsyncSession,
    tenant_id: str,
    group_name: str,
    config: dict[str, Any] | None = None,
) -> tuple[bool, int]:
    """Return `(proxies_exist, unbound_session_accounts_count)` for clearer error messages when all candidate accounts lack proxies."""
    from sqlalchemy import or_

    proxies_exist = await has_available_proxies(db, tenant_id)
    if not proxies_exist:
        return False, 0
    p_rows = (
        await db.scalars(
            select(ProxyServer).where(visible_proxy_clause(tenant_id), ProxyServer.enabled.is_(True))
        )
    ).all()
    valid_proxy_ids = {p.id for p in p_rows}

    cfg = config or {}
    g_ids = [str(x).strip() for x in (cfg.get("account_group_ids") or []) if str(x).strip()]
    if cfg.get("account_group_id"):
        g_ids.append(str(cfg["account_group_id"]).strip())
    a_ids = [str(x).strip() for x in (cfg.get("account_ids") or []) if str(x).strip()]
    g_names: list[str] = []
    if g_ids:
        ag_rows = (
            await db.scalars(
                select(AccountGroup).where(AccountGroup.tenant_id == tenant_id, AccountGroup.id.in_(g_ids))
            )
        ).all()
        g_names = [g.name for g in ag_rows if g.name]

    stmt = select(Account).where(Account.tenant_id == tenant_id)
    conds = []
    if a_ids:
        conds.append(Account.id.in_(a_ids))
    if g_ids:
        conds.append(Account.group_id.in_(g_ids))
    if g_names:
        conds.append(Account.group_name.in_(g_names))
    if conds:
        stmt = stmt.where(or_(*conds))
    rows = (await db.scalars(stmt)).all()
    unbound = sum(
        1
        for a in rows
        if a.session_cipher is not None
        and a.session_format in {"string", "sqlite_file"}
        and (not a.proxy_id or a.proxy_id not in valid_proxy_ids)
    )
    return True, unbound


async def _load_monitor_forward_accounts(
    db: AsyncSession, tenant_id: str, group_name: str, config: dict[str, Any]
) -> list[Account]:
    selected_acc_ids = [str(x) for x in (config.get("account_ids") or []) if str(x).strip()]
    q = select(Account).where(Account.tenant_id == tenant_id)
    if selected_acc_ids:
        q = q.where(Account.id.in_(selected_acc_ids))
    elif group_name and group_name not in {"all", "全部"}:
        q = q.where(Account.group_name == group_name)
    rows = (await db.scalars(q.order_by(Account.joined_group_count.desc()))).all()
    if not rows and not selected_acc_ids:
        rows = (
            await db.scalars(
                select(Account).where(Account.tenant_id == tenant_id).order_by(Account.joined_group_count.desc()).limit(3)
            )
        ).all()
    max_n = len(selected_acc_ids) if selected_acc_ids else 5
    return rows[:max_n]


def _extract_monitor_forward_targets(config: dict[str, Any]) -> list[str]:
    raw = str(config.get("first_reply_templates") or config.get("message") or "").strip()
    return [ln.strip() for ln in raw.splitlines() if ln.strip()]


class MonitorForwardPreflightRequest(BaseModel):
    account_ids: list[str] = Field(default_factory=list)
    group_name: str = Field(default="")
    forward_targets: list[str] = Field(default_factory=list)


class EngagementTargetHoldersRequest(BaseModel):
    target_links: list[str] = Field(default_factory=list)
    account_group_ids: list[str] = Field(default_factory=list)


def _summarize_persona(p: dict[str, Any] | None) -> tuple[bool, str, str, str]:
    if not isinstance(p, dict) or not p:
        return False, "", "", ""
    name = str(p.get("nickname") or p.get("assistant_name") or "").strip()
    occ = str(p.get("occupation") or p.get("identity_text") or "").strip()
    style = str(p.get("speaking_style") or p.get("tone") or "").strip()
    has_any = bool(name or occ or style or p.get("background") or p.get("interaction_principles"))
    if not has_any:
        return False, "", "", ""
    summary = " · ".join([x for x in [name, occ[:44]] if x]) or style[:48] or "已配置人设"
    return True, name, occ[:80], summary


@router.post("/tasks/engagement-target-holders")
async def get_engagement_target_holders(
    body: EngagementTargetHoldersRequest,
    ctx: Annotated[AuthContext, Depends(get_current_ctx)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    """For each target group link in a Group Engagement task, return all accounts that joined it + their AI personas,
    plus reusable persona templates already configured in this workspace."""
    all_accs = (
        await db.scalars(select(Account).where(Account.tenant_id == ctx.tenant_id).order_by(Account.joined_group_count.desc()))
    ).all()
    acc_by_id = {a.id: a for a in all_accs}

    # Optional scope filter: restrict holders strictly to selected account_group_ids
    allowed_acc_ids: set[str] | None = None
    sel_gids = [str(g).strip() for g in (body.account_group_ids or []) if str(g).strip()]
    if sel_gids:
        ag_rows = (
            await db.scalars(
                select(AccountGroup).where(
                    AccountGroup.tenant_id == ctx.tenant_id,
                    AccountGroup.id.in_(sel_gids),
                )
            )
        ).all()
        sel_gnames = {g.name for g in ag_rows}
        sel_gid_set = set(sel_gids)
        allowed_acc_ids = {
            a.id for a in all_accs if (a.group_id in sel_gid_set) or (a.group_name in sel_gnames)
        }

    # Build reusable persona templates from existing configured accounts
    seen_tpl_names: set[str] = set()
    persona_templates: list[dict[str, Any]] = []
    for a in all_accs:
        has_p, pname, pocc, psummary = _summarize_persona(a.ai_persona)
        if not has_p:
            continue
        tpl_name = pname or f"{a.display_name} 的人设"
        dedupe_k = f"{tpl_name.lower()}::{pocc.lower()[:30]}"
        if dedupe_k in seen_tpl_names:
            continue
        seen_tpl_names.add(dedupe_k)
        persona_templates.append(
            {
                "id": a.id,
                "name": tpl_name,
                "occupation": pocc,
                "summary": psummary,
                "source_account": a.handle or a.display_name,
                "persona": dict(a.ai_persona or {}),
            }
        )

    clean_links = [str(x).strip() for x in (body.target_links or []) if str(x).strip()]
    if not clean_links:
        return {"items": [], "persona_templates": persona_templates}

    # Index TgResource metadata by normalized key
    res_rows = (await db.scalars(select(TgResource).where(TgResource.tenant_id == ctx.tenant_id))).all()
    res_by_key: dict[str, TgResource] = {}
    for r in res_rows:
        rk = normalize_tg_group_key(r.link)
        if rk and rk not in res_by_key:
            res_by_key[rk] = r

    # Index AccountJoinedGroup holders by normalized key
    ajg_rows = (await db.scalars(select(AccountJoinedGroup).where(AccountJoinedGroup.tenant_id == ctx.tenant_id))).all()
    holders_by_key: dict[str, list[AccountJoinedGroup]] = {}
    for j in ajg_rows:
        jk = normalize_tg_group_key(j.link)
        if jk:
            holders_by_key.setdefault(jk, []).append(j)

    items: list[dict[str, Any]] = []
    for raw_link in clean_links:
        canon = canonicalize_tg_group_link(raw_link) or raw_link
        nk = normalize_tg_group_key(canon)
        res = res_by_key.get(nk)
        j_list = holders_by_key.get(nk, [])
        seen_acc: set[str] = set()
        holders: list[dict[str, Any]] = []
        for j in j_list:
            if j.account_id in seen_acc:
                continue
            if allowed_acc_ids is not None and j.account_id not in allowed_acc_ids:
                continue
            acc = acc_by_id.get(j.account_id)
            if acc is None:
                continue
            seen_acc.add(j.account_id)
            live = telegram_pool.get_live_client(ctx.tenant_id, acc.id) is not None
            has_p, pname, pocc, psummary = _summarize_persona(acc.ai_persona)
            holders.append(
                {
                    "account_id": acc.id,
                    "display_name": acc.display_name,
                    "handle": acc.handle,
                    "phone": acc.phone,
                    "group_name": acc.group_name,
                    "live_connected": live,
                    "has_encrypted_session": bool(acc.session_cipher),
                    "risk_code": acc.risk_code or "",
                    "risk_reason": acc.risk_reason or "",
                    "permission": j.permission or "可发言",
                    "has_persona": has_p,
                    "persona_name": pname,
                    "persona_occupation": pocc,
                    "persona_summary": psummary,
                    "ai_persona": dict(acc.ai_persona or {}),
                }
            )
        # Sort holders: healthy (has session & no risk) first, then has_persona, then online, then sendable
        holders.sort(
            key=lambda h: (
                1 if (h["has_encrypted_session"] and not h["risk_code"]) else 0,
                1 if h["has_persona"] else 0,
                1 if h["live_connected"] else 0,
                0 if h["permission"] in {"禁言/受限", "禁言/仅浏览"} else 1,
            ),
            reverse=True,
        )
        items.append(
            {
                "link": raw_link,
                "canonical_link": canon,
                "norm_key": nk,
                "title": (res.title if res else "") or (j_list[0].title if j_list else "") or canon,
                "member_count": int(res.member_count if res else (j_list[0].member_count if j_list else 0)),
                "permission": (res.permission if res else "") or (j_list[0].permission if j_list else "待核验"),
                "holders": holders,
            }
        )

    return {"items": items, "persona_templates": persona_templates}


class EngagementAccountsPreflightRequest(BaseModel):
    account_ids: list[str] = Field(default_factory=list)


async def _run_engagement_accounts_preflight(
    db: AsyncSession,
    tenant_id: str,
    account_ids: list[str],
) -> dict[str, Any]:
    clean_ids = list(dict.fromkeys([str(x).strip() for x in (account_ids or []) if str(x).strip()]))
    if not clean_ids:
        return {
            "ok": False,
            "checked": 0,
            "healthy": 0,
            "failed": 0,
            "summary": "尚未为任何目标群指定互动小号，请先勾选目标群并选择小号",
            "results": [],
            "errors": [],
        }

    accs = (
        await db.scalars(
            select(Account).where(Account.tenant_id == tenant_id, Account.id.in_(clean_ids))
        )
    ).all()
    acc_by_id = {a.id: a for a in accs}

    offline_ids = [
        a.id for a in accs if telegram_pool.get_live_client(tenant_id, a.id) is None and a.session_cipher
    ]
    if offline_ids:
        try:
            from saas.runtime.proxy_engine import prewarm_accounts_proxy_routes

            await prewarm_accounts_proxy_routes(db, tenant_id, offline_ids)
        except Exception:
            pass

    results: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    healthy = 0

    for aid in clean_ids:
        acc = acc_by_id.get(aid)
        if acc is None:
            item = {
                "account_id": aid,
                "display_name": aid[:8],
                "handle": aid[:8],
                "ok": False,
                "live_connected": False,
                "risk_code": "NOT_FOUND",
                "message": "账号已不存在或已被删除",
            }
            results.append(item)
            errors.append(item)
            continue

        acc_label = acc.handle or acc.phone
        if not acc.session_cipher:
            item = {
                "account_id": acc.id,
                "display_name": acc.display_name,
                "handle": acc_label,
                "ok": False,
                "live_connected": False,
                "risk_code": "NO_SESSION",
                "message": "缺少加密会话文件，无法上线",
            }
            results.append(item)
            errors.append(item)
            continue

        # Reuse live client if already connected and authorized; otherwise connect to verify authorization!
        live_cli = telegram_pool.get_live_client(tenant_id, acc.id)
        if live_cli is not None:
            try:
                is_auth = await asyncio.wait_for(live_cli.is_user_authorized(), timeout=10)
                if is_auth:
                    healthy += 1
                    results.append(
                        {
                            "account_id": acc.id,
                            "display_name": acc.display_name,
                            "handle": acc_label,
                            "ok": True,
                            "live_connected": True,
                            "risk_code": "",
                            "message": "在线正常，授权有效",
                        }
                    )
                    continue
            except Exception:
                pass

        try:
            await telegram_pool.connect_account_real(db, tenant_id, acc, fast_dispatch=True)
            healthy += 1
            results.append(
                {
                    "account_id": acc.id,
                    "display_name": acc.display_name,
                    "handle": acc_label,
                    "ok": True,
                    "live_connected": True,
                    "risk_code": "",
                    "message": "上线检测通过，授权有效",
                }
            )
        except Exception as exc:
            err_txt = str(exc).strip()[:160] or "上线失败"
            low = err_txt.lower()
            rc = "AUTH_EXPIRED" if any(k in low for k in ("过期", "失效", "auth", "unregistered", "revoked", "重新登录")) else (
                "BANNED" if any(k in low for k in ("封禁", "deactivated", "banned")) else "CONNECT_FAILED"
            )
            acc.risk_code = rc
            acc.risk_reason = err_txt
            acc.status = "restricted" if rc in {"AUTH_EXPIRED", "BANNED"} else "offline"
            item = {
                "account_id": acc.id,
                "display_name": acc.display_name,
                "handle": acc_label,
                "ok": False,
                "live_connected": False,
                "risk_code": rc,
                "message": err_txt,
            }
            results.append(item)
            errors.append(item)

    await db.commit()
    failed = len(errors)
    summary = (
        f"全部 {healthy} 个已选互动小号检测通过并已在线"
        if failed == 0
        else f"检测到 {failed}/{len(clean_ids)} 个小号异常无法上线："
        + "；".join(f"{e['handle']}({e['message']})" for e in errors[:2])
        + (" 等" if len(errors) > 2 else "")
    )
    return {
        "ok": failed == 0,
        "checked": len(clean_ids),
        "healthy": healthy,
        "failed": failed,
        "summary": summary,
        "results": results,
        "errors": errors,
    }


async def _run_collect_accounts_preflight(
    db: AsyncSession,
    tenant_id: str,
    cfg: dict[str, Any],
) -> dict[str, Any]:
    """Validate before starting an active_user_collect task:
    1) At least one execution account must be selected;
    2) Every selected execution account must currently be online (live connected).
    """
    raw_ids = cfg.get("account_ids") if isinstance(cfg, dict) else []
    selected_ids = list(dict.fromkeys([str(x).strip() for x in (raw_ids or []) if str(x).strip()]))
    if not selected_ids:
        msg = "请先在「执行账号」中至少勾选 1 个执行账号并确保其在线后再启动采集任务"
        return {
            "ok": False,
            "summary": msg,
            "errors": [
                {
                    "account_id": "",
                    "account_handle": "未选择执行账号",
                    "target": "执行账号",
                    "reason": "采集任务启动前必须至少选择 1 个执行账号",
                    "fix_hint": "select_account",
                }
            ],
            "checks": [],
        }

    accs = (
        await db.scalars(
            select(Account).where(Account.tenant_id == tenant_id, Account.id.in_(selected_ids))
        )
    ).all()
    acc_map = {a.id: a for a in accs}
    errors: list[dict[str, Any]] = []
    checks: list[dict[str, Any]] = []

    for aid in selected_ids:
        acc = acc_map.get(aid)
        if acc is None:
            errors.append(
                {
                    "account_id": aid,
                    "account_handle": aid[:8],
                    "target": "账号状态",
                    "reason": "所选执行账号不存在或已被删除，请重新勾选有效账号",
                    "fix_hint": "select_account",
                }
            )
            continue
        label = acc.handle or acc.phone or acc.display_name or aid[:8]
        cli = telegram_pool.get_live_client(tenant_id, acc.id)
        is_live = False
        if cli is not None:
            try:
                is_live = bool(cli.is_connected())
            except Exception:
                is_live = True
        if is_live:
            checks.append(
                {
                    "account_id": acc.id,
                    "account_handle": label,
                    "ok": True,
                    "status": "online",
                }
            )
        else:
            if not acc.session_cipher:
                reason = "账号缺少有效加密会话，无法上线，请更换其他账号"
                fix_hint = "no_session"
            elif acc.risk_code:
                reason = f"账号当前离线（异常标记：{acc.risk_code}），请先点击「上线」验证或更换其他在线号"
                fix_hint = "go_online"
            else:
                reason = "账号当前离线，请先在「执行账号」页点击「上线」后再启动任务"
                fix_hint = "go_online"
            errors.append(
                {
                    "account_id": acc.id,
                    "account_handle": label,
                    "target": "在线状态",
                    "reason": reason,
                    "fix_hint": fix_hint,
                }
            )

    if errors:
        offline_names = "、".join(e["account_handle"] for e in errors[:3])
        extra = f" 等 {len(errors)} 个账号" if len(errors) > 3 else ""
        summary = f"所选执行账号未全部在线（{offline_names}{extra}），请先在「执行账号」页上线后再启动"
        return {"ok": False, "summary": summary, "errors": errors, "checks": checks}

    return {
        "ok": True,
        "summary": f"全部 {len(checks)} 个已选采集账号均已在线，可启动采集",
        "errors": [],
        "checks": checks,
    }


async def _run_bulk_invite_preflight(
    db: AsyncSession,
    tenant_id: str,
    cfg: dict[str, Any],
) -> dict[str, Any]:
    """Pre-flight validation before starting a bulk_invite task."""
    dest_link = str(cfg.get("group_link") or "").strip()
    contacts = [str(x).strip() for x in (cfg.get("contact_list") or []) if str(x).strip()]
    target_kind = str(cfg.get("target_kind") or "group").strip().lower()
    raw_strategy = str(cfg.get("account_prepare_strategy") or "smart_direct_join").strip().lower()
    needs_creator = target_kind == "channel" or raw_strategy in {
        "sliding_admin_pool",
        "auto_join_admin",
        "hierarchical_admin",
    }
    creator_id = str(cfg.get("creator_account_id") or "").strip()
    acc_group_id = str(cfg.get("account_group_id") or "").strip()

    errors: list[dict[str, Any]] = []
    if not dest_link:
        errors.append(
            {
                "account_id": "",
                "account_handle": "目标群 / 频道",
                "target": "基础配置",
                "reason": "请先填写目标群或频道链接（如 @target_group 或 https://t.me/...）",
                "fix_hint": "config_target",
            }
        )
    if not contacts:
        errors.append(
            {
                "account_id": "",
                "account_handle": "待邀请名单",
                "target": "联系人",
                "reason": "待邀请名单为空，请先在「联系人」标签导入或筛选待邀请用户",
                "fix_hint": "pick_contacts",
            }
        )

    proxies_exist = await has_available_proxies(db, tenant_id)
    valid_proxy_ids: set[str] = set()
    if proxies_exist:
        p_rows = (
            await db.scalars(
                select(ProxyServer).where(visible_proxy_clause(tenant_id), ProxyServer.enabled.is_(True))
            )
        ).all()
        valid_proxy_ids = {p.id for p in p_rows}

    if needs_creator:
        if not creator_id:
            errors.append(
                {
                    "account_id": "",
                    "account_handle": "主控账号",
                    "target": "主控授权",
                    "reason": "频道拉人或「滑动窗口主控提权模式」必须指定拥有授权权限的主控账号",
                    "fix_hint": "pick_creator",
                }
            )
        else:
            c_acc = await db.scalar(
                select(Account).where(Account.id == creator_id, Account.tenant_id == tenant_id)
            )
            if c_acc is None or not c_acc.session_cipher:
                errors.append(
                    {
                        "account_id": creator_id,
                        "account_handle": c_acc.handle if c_acc else creator_id[:8],
                        "target": "主控账号",
                        "reason": "所选主控账号不存在或缺少有效会话，请更换",
                        "fix_hint": "pick_creator",
                    }
                )
            elif proxies_exist and (not c_acc.proxy_id or c_acc.proxy_id not in valid_proxy_ids):
                errors.append(
                    {
                        "account_id": c_acc.id,
                        "account_handle": c_acc.handle or c_acc.phone,
                        "target": "主控账号代理",
                        "reason": "主控账号尚未绑定可用代理，请先到「账号管理」为其绑定代理",
                        "fix_hint": "bind_proxy",
                    }
                )

    # Check worker pool availability
    pool_q = select(Account).where(Account.tenant_id == tenant_id)
    if acc_group_id:
        grp_row = await db.scalar(
            select(AccountGroup).where(AccountGroup.id == acc_group_id, AccountGroup.tenant_id == tenant_id)
        )
        if grp_row is not None:
            pool_q = pool_q.where(
                or_(Account.group_id == grp_row.id, Account.group_name == grp_row.name)
            )
        else:
            pool_q = pool_q.where(Account.group_id == acc_group_id)
    pool_accs = (await db.scalars(pool_q)).all()
    usable_workers = [
        a
        for a in pool_accs
        if a.session_cipher is not None
        and a.session_format in {"string", "sqlite_file"}
        and ((not proxies_exist) or (bool(a.proxy_id) and a.proxy_id in valid_proxy_ids))
    ]
    if not usable_workers:
        reason = (
            "所选邀请号池内没有已绑定代理且含有效会话的执行账号"
            if proxies_exist
            else "所选邀请号池内没有含有效会话的执行账号"
        )
        errors.append(
            {
                "account_id": "",
                "account_handle": "邀请号池",
                "target": "执行账号组",
                "reason": reason,
                "fix_hint": "pick_pool",
            }
        )

    # Fast live target-kind & channel 200-subscriber check if creator or any worker is already live
    if not errors and dest_link:
        probe_cli = None
        if creator_id:
            probe_cli = telegram_pool.get_live_client(tenant_id, creator_id)
        if probe_cli is None:
            for wa in usable_workers[:10]:
                c = telegram_pool.get_live_client(tenant_id, wa.id)
                if c is not None:
                    probe_cli = c
                    break
        if probe_cli is not None:
            try:
                from telethon.tl.functions.channels import GetFullChannelRequest
                from telethon.tl.types import Channel as _TgChannel

                ent = await asyncio.wait_for(probe_cli.get_entity(dest_link), timeout=10)
                if isinstance(ent, _TgChannel):
                    is_broadcast = bool(getattr(ent, "broadcast", False)) and not bool(getattr(ent, "megagroup", False))
                    if target_kind == "group" and is_broadcast:
                        errors.append(
                            {
                                "account_id": "",
                                "account_handle": dest_link,
                                "target": "目标类型不一致",
                                "reason": "你选择了「群组」，但该链接实际为广播频道，请切换目标类型为「频道」或更换群链接",
                                "fix_hint": "config_target",
                            }
                        )
                    elif target_kind == "channel" and not is_broadcast:
                        errors.append(
                            {
                                "account_id": "",
                                "account_handle": dest_link,
                                "target": "目标类型不一致",
                                "reason": "你选择了「频道」，但该链接实际为超级群组，请切换目标类型为「群组」",
                                "fix_hint": "config_target",
                            }
                        )
                    elif target_kind == "channel" and is_broadcast:
                        try:
                            full = await asyncio.wait_for(probe_cli(GetFullChannelRequest(ent)), timeout=8)
                            part_cnt = int(getattr(getattr(full, "full_chat", None), "participants_count", 0) or 0)
                            if part_cnt >= 200:
                                errors.append(
                                    {
                                        "account_id": "",
                                        "account_handle": dest_link,
                                        "target": "频道拉人上限",
                                        "reason": f"该广播频道当前已有 {part_cnt} 名订阅者，已达到 Telegram 官方邀请拉人 200 人硬上限，无法继续通过接口邀请",
                                        "fix_hint": "config_target",
                                    }
                                )
                        except Exception:
                            pass
            except Exception:
                pass

    if errors:
        return {
            "ok": False,
            "summary": "；".join(e["reason"] for e in errors[:2]),
            "errors": errors,
            "checks": [],
        }
    return {
        "ok": True,
        "summary": f"批量邀请校验通过（待邀 {len(contacts)} 人，号池可用 {len(usable_workers)} 号）",
        "errors": [],
        "checks": [],
    }


async def _run_nurture_preflight(
    db: AsyncSession, tenant_id: str, group_name: str, cfg: dict[str, Any]
) -> dict[str, Any]:
    """Startup pre-flight validation for Account Nurture tasks."""
    errors: list[dict[str, Any]] = []
    na = cfg.get("nurture_actions_config") if isinstance(cfg.get("nurture_actions_config"), dict) else {}
    do_read = bool(na.get("read_messages", True))
    do_react = bool(na.get("react_to_messages", True))
    do_send = bool(na.get("send_message_to_group", False))
    do_reply = bool(na.get("reply_to_group_messages", False))
    do_join = bool(na.get("join_group", False))

    if not any((do_read, do_react, do_send, do_reply, do_join)):
        errors.append({
            "fix_hint": "pick_actions",
            "message": "请至少勾选 1 项「拟人互动动作类型」（如阅读群消息、表情反应或群内发言）",
        })

    selected_group_ids = [str(x).strip() for x in (cfg.get("account_group_ids") or []) if str(x).strip()]
    targets = [str(x).strip() for x in (cfg.get("targets") or []) if str(x).strip()]
    group_source = str(cfg.get("nurture_group_source") or "auto").strip().lower()

    if not selected_group_ids:
        errors.append({
            "fix_hint": "pick_account_groups",
            "message": "请先在「执行账号分组」中至少选择 1 个要养号的账号分组",
        })

    proxies_exist = await has_available_proxies(db, tenant_id)
    valid_proxy_ids: set[str] = set()
    if proxies_exist:
        p_rows = (
            await db.scalars(
                select(ProxyServer).where(visible_proxy_clause(tenant_id), ProxyServer.enabled.is_(True))
            )
        ).all()
        valid_proxy_ids = {p.id for p in p_rows}

    usable_ids: list[str] = []
    if selected_group_ids:
        ag_rows = (
            await db.scalars(
                select(AccountGroup).where(AccountGroup.tenant_id == tenant_id, AccountGroup.id.in_(selected_group_ids))
            )
        ).all()
        g_names = [g.name for g in ag_rows if g.name]
        conds = [Account.group_id.in_(selected_group_ids)]
        if g_names:
            conds.append(Account.group_name.in_(g_names))
        accs = (await db.scalars(select(Account).where(Account.tenant_id == tenant_id, or_(*conds)))).all()
        fatal_risks = {"BANNED", "FROZEN", "UNAUTHORIZED", "INVALID"}
        unbound_cnt = 0
        for a in accs:
            if not a.session_cipher or a.session_format not in {"string", "sqlite_file"}:
                continue
            if str(a.risk_code or "").upper() in fatal_risks:
                continue
            if proxies_exist and (not a.proxy_id or a.proxy_id not in valid_proxy_ids):
                unbound_cnt += 1
                continue
            usable_ids.append(a.id)
        if not usable_ids:
            if proxies_exist and unbound_cnt > 0:
                errors.append({
                    "fix_hint": "pick_account_groups",
                    "message": f"所选分组中有 {unbound_cnt} 个账号尚未绑定可用代理节点，请先在「账号管理」绑定代理后再启动养号",
                })
            else:
                errors.append({
                    "fix_hint": "pick_account_groups",
                    "message": "所选养号分组内没有可用的有效会话账号（可能为空组或均已授权失效/封禁）",
                })

    if (do_join or group_source == "target_pool") and not targets:
        errors.append({
            "fix_hint": "pick_targets",
            "message": "当前已勾选「加入新群组」或指定「仅目标群池」，请先在「目标群」标签添加至少 1 个养号目标群",
        })
    elif not targets and usable_ids:
        own_cnt = int(
            (
                await db.scalar(
                    select(func.count(AccountJoinedGroup.id)).where(
                        AccountJoinedGroup.tenant_id == tenant_id,
                        AccountJoinedGroup.account_id.in_(usable_ids[:200]),
                    )
                )
            )
            or 0
        )
        if own_cnt == 0:
            errors.append({
                "fix_hint": "pick_targets",
                "message": "未配置养号目标群，且所选账号分组内暂无已同步的已加群记录；请在「目标群」添加公共养号群或先同步账号群资产",
            })

    if errors:
        return {
            "ok": False,
            "summary": "；".join(e["message"] for e in errors[:2]),
            "errors": errors,
            "checks": [],
        }

    return {
        "ok": True,
        "summary": f"养号校验通过（可用号池 {len(usable_ids)} 号，目标群 {len(targets)} 个）",
        "errors": [],
        "checks": [],
    }


@router.post("/tasks/preflight-engagement-accounts")
async def preflight_engagement_accounts(
    body: EngagementAccountsPreflightRequest,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    return await _run_engagement_accounts_preflight(db, ctx.tenant_id, body.account_ids)


@router.post("/tasks/preflight-forward")
async def preflight_monitor_forward(
    body: MonitorForwardPreflightRequest,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    accs = await _load_monitor_forward_accounts(
        db, ctx.tenant_id, body.group_name, {"account_ids": body.account_ids}
    )
    return await telegram_pool.check_forward_targets_preflight(db, ctx.tenant_id, accs, body.forward_targets)


@router.post("/tasks", status_code=status.HTTP_201_CREATED)
async def create_task(
    body: TaskCreateRequest,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    from saas.deps import compute_effective_quotas

    is_cont = body.kind in CONTINUOUS_KINDS or (
        body.kind == "active_user_collect"
        and str((body.config.get("active_user_collect_config") or {}).get("schedule_mode") or "continuous") == "continuous"
    )
    cfg = _normalize_task_config(body.config, body.targets, body.keywords, body.message_text)
    if body.start_immediately:
        sub_check = await db.scalar(select(Subscription).where(Subscription.tenant_id == ctx.tenant_id))
        if get_subscription_expiry_state(sub_check)["expired"]:
            raise HTTPException(
                status_code=402,
                detail="当前空间套餐已到期，请先在「套餐与工作空间」核销续费卡密或联系客服续期后再启动任务",
            )
    live_cnt, dispatchable_cnt = await _count_dispatchable_accounts(db, ctx.tenant_id, body.group_name, cfg)
    warning_msg = ""
    preflight_res: dict[str, Any] | None = None
    if body.start_immediately and dispatchable_cnt <= 0:
        desired_status = "draft"
        has_p, unbound_cnt = await _check_task_proxy_binding_gap(db, ctx.tenant_id, body.group_name, cfg)
        if has_p and unbound_cnt > 0:
            warning_msg = f"任务已保存为草稿：当前存在可用系统/自定义代理节点，所选范围内 {unbound_cnt} 个账号尚未绑定代理。请先到「账号管理」绑定节点（支持智能分配）后再启动"
        else:
            warning_msg = "任务已保存为草稿：所选分组内暂无含有效会话的 Telegram 账号，请先在「账号库」登录或上传 .session 后再启动"
    else:
        desired_status = "running" if body.start_immediately else "draft"
        if desired_status == "running" and live_cnt == 0 and dispatchable_cnt > 0:
            warning_msg = f"任务已启动：将按任务流程从 {dispatchable_cnt} 个可用账号中适时自动调配上线"

    if desired_status == "running" and body.kind == "monitor" and str(cfg.get("behavior_mode") or "dm") == "forward":
        fwd_targets = _extract_monitor_forward_targets(cfg)
        mon_accs = await _load_monitor_forward_accounts(db, ctx.tenant_id, body.group_name, cfg)
        preflight_res = await telegram_pool.check_forward_targets_preflight(db, ctx.tenant_id, mon_accs, fwd_targets)
        if not preflight_res["ok"]:
            desired_status = "paused"
            warning_msg = f"任务已保存但已暂停启动：{preflight_res['summary']}"

    if body.start_immediately and body.kind == "active_user_collect":
        preflight_res = await _run_collect_accounts_preflight(db, ctx.tenant_id, cfg)
        if not preflight_res["ok"]:
            desired_status = "paused"
            warning_msg = f"任务已保存但已暂停启动：{preflight_res['summary']}"

    if body.start_immediately and body.kind == "bulk_invite":
        preflight_res = await _run_bulk_invite_preflight(db, ctx.tenant_id, cfg)
        if not preflight_res["ok"]:
            desired_status = "paused"
            warning_msg = f"任务已保存但已暂停启动：{preflight_res['summary']}"

    if body.start_immediately and body.kind == "account_nurture":
        preflight_res = await _run_nurture_preflight(db, ctx.tenant_id, body.group_name, cfg)
        if not preflight_res["ok"]:
            desired_status = "paused"
            warning_msg = f"任务已保存但已暂停启动：{preflight_res['summary']}"

    if desired_status == "running":
        sub = await db.scalar(select(Subscription).where(Subscription.tenant_id == ctx.tenant_id))
        plan = await db.get(Plan, sub.plan_code) if sub else None
        tenant_row = await db.get(Tenant, ctx.tenant_id)
        exp_state = get_subscription_expiry_state(sub)
        if exp_state["expired"]:
            raise HTTPException(status_code=402, detail="当前空间套餐已到期，请先在「账户与套餐」核销续费卡密或联系客服续期后再启动任务")
        limit = compute_effective_quotas(plan, sub, tenant_row)["max_running_tasks"]
        running_cnt = int(
            (await db.scalar(select(func.count(Task.id)).where(Task.tenant_id == ctx.tenant_id, Task.status == "running"))) or 0
        )
        if running_cnt >= limit:
            raise HTTPException(status_code=402, detail=f"并行运行任务已达套餐上限（{limit} 个），请暂停其他任务或升级套餐")

    metrics = _derive_task_metrics(body.kind, cfg)
    if preflight_res is not None and not preflight_res["ok"]:
        metrics["live_stage"] = "preflight_failed"
        metrics["live_message"] = preflight_res["summary"]
        metrics["preflight_errors"] = preflight_res["errors"]
        metrics["preflight_checks"] = preflight_res["checks"]

    task = Task(
        tenant_id=ctx.tenant_id,
        kind=body.kind,
        name=body.name.strip(),
        status=desired_status,
        group_name=body.group_name.strip() or "默认分组",
        continuous=is_cont,
        config=cfg,
        metrics=metrics,
        attachment_file_ids=body.attachment_file_ids,
    )
    db.add(task)
    await db.flush()

    if desired_status == "running":
        db.add(
            TaskOutboxEvent(
                tenant_id=ctx.tenant_id,
                task_id=task.id,
                event_type="task.start",
                payload={"kind": task.kind, "group_name": task.group_name},
            )
        )
    if preflight_res is not None and not preflight_res["ok"]:
        db.add(
            EventLog(
                tenant_id=ctx.tenant_id,
                level="warn",
                event_type="MONITOR_PREFLIGHT_FAILED",
                message=f"「{task.name}」启动前置校验未通过（已暂停启动）：{preflight_res['summary']}",
            )
        )
    db.add(
        EventLog(
            tenant_id=ctx.tenant_id,
            level="info",
            event_type="TASK_CREATED",
            message=f"创建云端任务「{task.name}」（状态：{task.status}，附件 {len(task.attachment_file_ids)} 个）",
        )
    )
    await db.commit()
    if desired_status == "running":
        await task_executor.start_task(ctx.tenant_id, task.id)
    await realtime_hub.broadcast(ctx.tenant_id, "task_updated", {"task_id": task.id, "status": task.status})
    res = _fmt_task(task)
    if warning_msg:
        res["warning"] = warning_msg
    if preflight_res is not None and not preflight_res["ok"]:
        res["preflight_failed"] = True
        res["preflight_errors"] = preflight_res["errors"]
        res["preflight_checks"] = preflight_res["checks"]
        res["preflight_message"] = preflight_res["summary"]
    return res


@router.post("/tasks/{task_id}/toggle")
async def toggle_task(
    task_id: str,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    from saas.deps import compute_effective_quotas

    task = await db.scalar(select(Task).where(Task.id == task_id, Task.tenant_id == ctx.tenant_id))
    if task is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    if task.status == "completed":
        return _fmt_task(task)

    next_status = "paused" if task.status == "running" else "running"
    if next_status == "running":
        # Automatic pre-flight check when starting an Active User Collect task:
        # Run BEFORE generic group dispatchable check so missing/offline selected accounts always return actionable preflight_failed.
        if task.kind == "active_user_collect":
            pf_col = await _run_collect_accounts_preflight(db, ctx.tenant_id, task.config or {})
            if not pf_col["ok"]:
                task.status = "paused"
                m = dict(task.metrics or {})
                m["live_stage"] = "preflight_failed"
                m["live_message"] = pf_col["summary"]
                m["preflight_errors"] = pf_col["errors"]
                m["preflight_checks"] = pf_col["checks"]
                task.metrics = m
                task.updated_at = utcnow()
                db.add(
                    EventLog(
                        tenant_id=ctx.tenant_id,
                        level="warn",
                        event_type="COLLECT_PREFLIGHT_FAILED",
                        message=f"「{task.name}」采集启动前置校验未通过（已暂停启动）：{pf_col['summary']}",
                    )
                )
                await db.commit()
                await realtime_hub.broadcast(ctx.tenant_id, "task_updated", {"task_id": task.id, "status": "paused"})
                return {
                    **_fmt_task(task),
                    "preflight_failed": True,
                    "preflight_errors": pf_col["errors"],
                    "preflight_checks": pf_col["checks"],
                    "preflight_message": pf_col["summary"],
                }
            m = dict(task.metrics or {})
            m.pop("preflight_errors", None)
            m.pop("preflight_checks", None)
            task.metrics = m

        if task.kind == "bulk_invite":
            pf_inv = await _run_bulk_invite_preflight(db, ctx.tenant_id, task.config or {})
            if not pf_inv["ok"]:
                task.status = "paused"
                m = dict(task.metrics or {})
                m["live_stage"] = "preflight_failed"
                m["live_message"] = pf_inv["summary"]
                m["preflight_errors"] = pf_inv["errors"]
                task.metrics = m
                task.updated_at = utcnow()
                db.add(
                    EventLog(
                        tenant_id=ctx.tenant_id,
                        level="warn",
                        event_type="INVITE_PREFLIGHT_FAILED",
                        message=f"「{task.name}」批量邀请启动校验未通过（已暂停启动）：{pf_inv['summary']}",
                    )
                )
                await db.commit()
                await realtime_hub.broadcast(ctx.tenant_id, "task_updated", {"task_id": task.id, "status": "paused"})
                return {
                    **_fmt_task(task),
                    "preflight_failed": True,
                    "preflight_errors": pf_inv["errors"],
                    "preflight_checks": pf_inv["checks"],
                    "preflight_message": pf_inv["summary"],
                }
            m = dict(task.metrics or {})
            m.pop("preflight_errors", None)
            m.pop("preflight_checks", None)
            task.metrics = m

        if task.kind == "account_nurture":
            pf_nur = await _run_nurture_preflight(db, ctx.tenant_id, task.group_name, task.config or {})
            if not pf_nur["ok"]:
                task.status = "paused"
                m = dict(task.metrics or {})
                m["live_stage"] = "preflight_failed"
                m["live_message"] = pf_nur["summary"]
                m["preflight_errors"] = pf_nur["errors"]
                task.metrics = m
                task.updated_at = utcnow()
                db.add(
                    EventLog(
                        tenant_id=ctx.tenant_id,
                        level="warn",
                        event_type="NURTURE_PREFLIGHT_FAILED",
                        message=f"「{task.name}」养号启动校验未通过（已暂停启动）：{pf_nur['summary']}",
                    )
                )
                await db.commit()
                await realtime_hub.broadcast(ctx.tenant_id, "task_updated", {"task_id": task.id, "status": "paused"})
                return {
                    **_fmt_task(task),
                    "preflight_failed": True,
                    "preflight_errors": pf_nur["errors"],
                    "preflight_checks": pf_nur["checks"],
                    "preflight_message": pf_nur["summary"],
                }
            m = dict(task.metrics or {})
            m.pop("preflight_errors", None)
            m.pop("preflight_checks", None)
            task.metrics = m

        live_cnt, dispatchable_cnt = await _count_dispatchable_accounts(db, ctx.tenant_id, task.group_name, task.config)
        if dispatchable_cnt <= 0:
            has_p, unbound_cnt = await _check_task_proxy_binding_gap(db, ctx.tenant_id, task.group_name, task.config)
            if has_p and unbound_cnt > 0:
                raise HTTPException(
                    status_code=400,
                    detail=f"当前存在可用的系统/自定义代理节点，所选范围内 {unbound_cnt} 个账号均未绑定代理，禁止无代理启动任务。请先到「账号管理」为账号绑定代理节点（可使用一键智能分配）。",
                )
            raise HTTPException(
                status_code=400,
                detail="所选账号分组（或当前工作空间）内没有可用的 Telegram 会话账号，无法启动任务。请先到「账号库」登录或上传有效 .session。",
            )
        sub = await db.scalar(select(Subscription).where(Subscription.tenant_id == ctx.tenant_id))
        plan = await db.get(Plan, sub.plan_code) if sub else None
        tenant_row = await db.get(Tenant, ctx.tenant_id)
        exp_state = get_subscription_expiry_state(sub)
        if exp_state["expired"]:
            raise HTTPException(status_code=402, detail="当前空间套餐已到期，请先在「账户与套餐」核销续费卡密或联系客服续期后再启动任务")
        limit = compute_effective_quotas(plan, sub, tenant_row)["max_running_tasks"]
        running_cnt = int(
            (await db.scalar(select(func.count(Task.id)).where(Task.tenant_id == ctx.tenant_id, Task.status == "running"))) or 0
        )
        if running_cnt >= limit:
            raise HTTPException(status_code=402, detail=f"并行运行任务已达上限（{limit} 个）")

        # Automatic pre-flight check when starting a Monitor task in Forward mode
        if task.kind == "monitor" and str((task.config or {}).get("behavior_mode") or "dm") == "forward":
            fwd_targets = _extract_monitor_forward_targets(task.config or {})
            mon_accs = await _load_monitor_forward_accounts(db, ctx.tenant_id, task.group_name, task.config or {})
            pf = await telegram_pool.check_forward_targets_preflight(db, ctx.tenant_id, mon_accs, fwd_targets)
            if not pf["ok"]:
                task.status = "paused"
                m = dict(task.metrics or {})
                m["live_stage"] = "preflight_failed"
                m["live_message"] = pf["summary"]
                m["preflight_errors"] = pf["errors"]
                m["preflight_checks"] = pf["checks"]
                task.metrics = m
                task.updated_at = utcnow()
                db.add(
                    EventLog(
                        tenant_id=ctx.tenant_id,
                        level="warn",
                        event_type="MONITOR_PREFLIGHT_FAILED",
                        message=f"「{task.name}」启动前置校验未通过（已暂停启动）：{pf['summary']}",
                    )
                )
                await db.commit()
                await realtime_hub.broadcast(ctx.tenant_id, "task_updated", {"task_id": task.id, "status": "paused"})
                return {
                    **_fmt_task(task),
                    "preflight_failed": True,
                    "preflight_errors": pf["errors"],
                    "preflight_checks": pf["checks"],
                    "preflight_message": pf["summary"],
                }
            # Clear stale preflight errors on pass
            m = dict(task.metrics or {})
            m.pop("preflight_errors", None)
            m.pop("preflight_checks", None)
            task.metrics = m

        # Automatic account health & authorization pre-flight check when starting Group Engagement
        if task.kind == "group_engagement":
            cfg_ge = task.config or {}
            g_map = cfg_ge.get("group_account_map") if isinstance(cfg_ge.get("group_account_map"), dict) else {}
            assigned_ids = list(dict.fromkeys([str(v).strip() for v in g_map.values() if str(v).strip()]))
            if assigned_ids:
                pf_ge = await _run_engagement_accounts_preflight(db, ctx.tenant_id, assigned_ids)
                if not pf_ge["ok"]:
                    task.status = "paused"
                    m = dict(task.metrics or {})
                    m["live_stage"] = "preflight_failed"
                    m["live_message"] = pf_ge["summary"]
                    m["preflight_errors"] = pf_ge["errors"]
                    task.metrics = m
                    task.updated_at = utcnow()
                    db.add(
                        EventLog(
                            tenant_id=ctx.tenant_id,
                            level="warn",
                            event_type="ENGAGEMENT_PREFLIGHT_FAILED",
                            message=f"「{task.name}」小号上线校验未通过（已暂停启动）：{pf_ge['summary']}",
                        )
                    )
                    await db.commit()
                    await realtime_hub.broadcast(ctx.tenant_id, "task_updated", {"task_id": task.id, "status": "paused"})
                    return {
                        **_fmt_task(task),
                        "preflight_failed": True,
                        "preflight_errors": pf_ge["errors"],
                        "preflight_message": pf_ge["summary"],
                    }
                m = dict(task.metrics or {})
                m.pop("preflight_errors", None)
                task.metrics = m

    task.status = next_status
    task.updated_at = utcnow()
    db.add(
        TaskOutboxEvent(
            tenant_id=ctx.tenant_id,
            task_id=task.id,
            event_type="task.start" if next_status == "running" else "task.pause",
            payload={"status": next_status},
        )
    )
    db.add(
        EventLog(
            tenant_id=ctx.tenant_id,
            level="info",
            event_type="TASK_TOGGLE",
            message=(
                f"任务「{task.name}」已启动执行（将按流程适时自动调配账号上线）"
                if next_status == "running"
                else f"任务「{task.name}」已暂停"
            ),
        )
    )
    await db.commit()
    if next_status == "running":
        await task_executor.start_task(ctx.tenant_id, task.id)
    else:
        await task_executor.stop_task(ctx.tenant_id, task.id)
    await realtime_hub.broadcast(ctx.tenant_id, "task_updated", {"task_id": task.id, "status": task.status})
    return _fmt_task(task)


@router.get("/tasks/{task_id}")
async def get_task_detail(
    task_id: str,
    ctx: Annotated[AuthContext, Depends(get_current_ctx)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    task = await db.scalar(select(Task).where(Task.id == task_id, Task.tenant_id == ctx.tenant_id))
    if task is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    recs = (
        await db.scalars(
            select(TaskRunRecord)
            .where(TaskRunRecord.tenant_id == ctx.tenant_id, TaskRunRecord.task_id == task.id)
            .order_by(TaskRunRecord.created_at.desc())
            .limit(500)
        )
    ).all()
    by_status: dict[str, int] = {}
    group_agg: dict[str, dict[str, Any]] = {}
    for r in recs:
        by_status[r.status] = by_status.get(r.status, 0) + 1
        if r.target_ref:
            ga = group_agg.setdefault(
                r.target_ref,
                {
                    "target_ref": r.target_ref,
                    "target_name": r.target_name or r.target_ref,
                    "attempts": 0,
                    "success": 0,
                    "confirmed": 0,
                    "failed": 0,
                    "skipped": 0,
                    "last_error": "",
                    "last_message_id": None,
                    "last_message_url": "",
                    "last_at": r.created_at.isoformat(),
                },
            )
            ga["attempts"] += 1
            rmeta = r.meta if isinstance(r.meta, dict) else {}
            if r.status == "confirmed":
                ga["confirmed"] += 1
                ga["success"] += 1
                if not ga["last_message_id"] and rmeta.get("message_id"):
                    ga["last_message_id"] = rmeta.get("message_id")
                    ga["last_message_url"] = str(rmeta.get("message_url") or "")
            elif r.status in {"success", "approved"}:
                ga["success"] += 1
                if not ga["last_message_id"] and rmeta.get("message_id"):
                    ga["last_message_id"] = rmeta.get("message_id")
                    ga["last_message_url"] = str(rmeta.get("message_url") or "")
            elif r.status == "failed":
                ga["failed"] += 1
                if not ga["last_error"] and r.error_message:
                    ga["last_error"] = r.error_message
            elif r.status == "skipped":
                ga["skipped"] += 1
    out = _fmt_task(task)
    out["records_total"] = len(recs)
    out["records_by_status"] = by_status
    out["group_results"] = list(group_agg.values())
    return out


@router.put("/tasks/{task_id}")
async def update_task(
    task_id: str,
    body: TaskUpdateRequest,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    task = await db.scalar(select(Task).where(Task.id == task_id, Task.tenant_id == ctx.tenant_id))
    if task is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    if body.name is not None:
        task.name = body.name.strip() or task.name
    if body.group_name is not None:
        task.group_name = body.group_name.strip() or task.group_name
    if body.config is not None:
        task.config = dict(body.config)
        task.continuous = task.kind in CONTINUOUS_KINDS or (
            task.kind == "active_user_collect"
            and str((task.config.get("active_user_collect_config") or {}).get("schedule_mode") or "continuous") == "continuous"
        )
        task.metrics = _derive_task_metrics(task.kind, task.config, task.metrics)
    if body.attachment_file_ids is not None:
        task.attachment_file_ids = list(body.attachment_file_ids)
    task.updated_at = utcnow()
    db.add(
        EventLog(
            tenant_id=ctx.tenant_id,
            level="info",
            event_type="TASK_UPDATED",
            message=f"已保存任务「{task.name}」的完整配置参数",
        )
    )
    await db.commit()
    await realtime_hub.broadcast(ctx.tenant_id, "task_updated", {"task_id": task.id})
    return _fmt_task(task)


@router.get("/tasks/{task_id}/records")
async def list_task_records(
    task_id: str,
    ctx: Annotated[AuthContext, Depends(get_current_ctx)],
    db: Annotated[AsyncSession, Depends(get_db)],
    record_type: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    q: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> dict:
    task = await db.scalar(select(Task).where(Task.id == task_id, Task.tenant_id == ctx.tenant_id))
    if task is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    base = select(TaskRunRecord).where(TaskRunRecord.tenant_id == ctx.tenant_id, TaskRunRecord.task_id == task.id)
    if record_type and record_type != "all":
        base = base.where(TaskRunRecord.record_type == record_type)
    if status_filter and status_filter != "all":
        base = base.where(TaskRunRecord.status == status_filter)
    if q and q.strip():
        pat = f"%{q.strip()}%"
        base = base.where(
            TaskRunRecord.target_name.ilike(pat)
            | TaskRunRecord.target_ref.ilike(pat)
            | TaskRunRecord.content.ilike(pat)
            | TaskRunRecord.error_message.ilike(pat)
            | TaskRunRecord.account_handle.ilike(pat)
        )
    total = int((await db.scalar(select(func.count()).select_from(base.subquery()))) or 0)
    rows = (await db.scalars(base.order_by(TaskRunRecord.created_at.desc()).offset(offset).limit(limit))).all()
    stat_rows = (
        await db.execute(
            select(TaskRunRecord.status, func.count(TaskRunRecord.id))
            .where(TaskRunRecord.tenant_id == ctx.tenant_id, TaskRunRecord.task_id == task.id)
            .group_by(TaskRunRecord.status)
        )
    ).all()
    return {
        "total": total,
        "by_status": {str(st): int(cnt) for st, cnt in stat_rows},
        "items": [_fmt_task_record(r) for r in rows],
    }


@router.post("/tasks/{task_id}/records/{record_id}/action")
async def act_on_task_record(
    task_id: str,
    record_id: str,
    body: TaskRecordActionRequest,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    rec = await db.scalar(
        select(TaskRunRecord).where(
            TaskRunRecord.id == record_id,
            TaskRunRecord.task_id == task_id,
            TaskRunRecord.tenant_id == ctx.tenant_id,
        )
    )
    if rec is None:
        raise HTTPException(status_code=404, detail="执行记录不存在")
    if body.action == "delete":
        await db.delete(rec)
        await db.commit()
        return {"ok": True, "deleted": True}
    if body.content is not None:
        rec.content = body.content.strip()
    if body.action == "reject":
        rec.status = "rejected"
        rec.updated_at = utcnow()
        await db.commit()
        return {"ok": True, "item": _fmt_task_record(rec)}
    # approve or retry: send via live Telegram client if available
    if body.action in {"approve", "retry"}:
        client = (
            telegram_pool.get_live_client(ctx.tenant_id, rec.account_id)
            if rec.account_id
            else None
        )
        if client is None:
            any_live = telegram_pool.get_any_tenant_client(ctx.tenant_id)
            client = any_live[1] if any_live else None
        if client is None:
            raise HTTPException(status_code=400, detail="当前无实时在线的 Telegram 账号，请先上线账号后再发送")
        if not rec.target_ref or not rec.content:
            raise HTTPException(status_code=400, detail="缺少目标群或回复内容")
        try:
            sent_msg = await client.send_message(rec.target_ref, rec.content)
            rec.status = "confirmed" if rec.record_type == "message" else "approved"
            rec.error_message = ""
            m_next = dict(rec.meta or {})
            m_next["message_id"] = getattr(sent_msg, "id", None)
            m_next["message_url"] = build_tg_message_url(rec.target_ref, sent_msg, str(m_next.get("tg_chat_id") or ""))
            m_next["followup"] = "手动重试成功"
            rec.meta = m_next
            rec.updated_at = utcnow()
            await db.commit()
            return {"ok": True, "item": _fmt_task_record(rec)}
        except Exception as exc:
            rec.status = "failed"
            rec.error_message = str(exc)[:300]
            rec.updated_at = utcnow()
            await db.commit()
            raise HTTPException(status_code=400, detail=f"发送失败：{exc}")
    return {"ok": True, "item": _fmt_task_record(rec)}


@router.post("/tasks/{task_id}/records/clear")
async def clear_task_records(
    task_id: str,
    body: TaskRecordsClearRequest,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    task = await db.scalar(select(Task).where(Task.id == task_id, Task.tenant_id == ctx.tenant_id))
    if task is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    if body.record_ids:
        await db.execute(
            delete(TaskRunRecord).where(
                TaskRunRecord.tenant_id == ctx.tenant_id,
                TaskRunRecord.task_id == task.id,
                TaskRunRecord.id.in_(body.record_ids),
            )
        )
    elif body.retention_limit is not None and body.retention_limit > 0:
        keep_ids = (
            await db.scalars(
                select(TaskRunRecord.id)
                .where(TaskRunRecord.tenant_id == ctx.tenant_id, TaskRunRecord.task_id == task.id)
                .order_by(TaskRunRecord.created_at.desc())
                .limit(body.retention_limit)
            )
        ).all()
        if keep_ids:
            await db.execute(
                delete(TaskRunRecord).where(
                    TaskRunRecord.tenant_id == ctx.tenant_id,
                    TaskRunRecord.task_id == task.id,
                    TaskRunRecord.id.not_in(keep_ids),
                )
            )
    else:
        await db.execute(
            delete(TaskRunRecord).where(TaskRunRecord.tenant_id == ctx.tenant_id, TaskRunRecord.task_id == task.id)
        )
    await db.commit()
    return {"ok": True}


@router.post("/tasks/{task_id}/reset-runtime")
async def reset_task_runtime(
    task_id: str,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    task = await db.scalar(select(Task).where(Task.id == task_id, Task.tenant_id == ctx.tenant_id))
    if task is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    await task_executor.stop_task(ctx.tenant_id, task.id)
    await db.execute(
        delete(TaskRunRecord).where(TaskRunRecord.tenant_id == ctx.tenant_id, TaskRunRecord.task_id == task.id)
    )
    task.status = "draft"
    task.metrics = _derive_task_metrics(task.kind, task.config or {})
    task.updated_at = utcnow()
    db.add(
        EventLog(
            tenant_id=ctx.tenant_id,
            level="info",
            event_type="TASK_RESET",
            message=f"已重置任务「{task.name}」的运行进度与执行记录",
        )
    )
    await db.commit()
    await realtime_hub.broadcast(ctx.tenant_id, "task_updated", {"task_id": task.id, "reset": True})
    return _fmt_task(task)


@router.delete("/tasks/{task_id}")
async def delete_task(
    task_id: str,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    task = await db.scalar(select(Task).where(Task.id == task_id, Task.tenant_id == ctx.tenant_id))
    if task is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    await task_executor.stop_task(ctx.tenant_id, task.id)
    await db.execute(
        delete(TaskRunRecord).where(TaskRunRecord.tenant_id == ctx.tenant_id, TaskRunRecord.task_id == task.id)
    )
    await db.delete(task)
    await db.commit()
    await realtime_hub.broadcast(ctx.tenant_id, "task_updated", {"task_id": task_id, "deleted": True})
    return {"ok": True}


class AssetGroupPreviewRequest(BaseModel):
    account_group_ids: list[str] = Field(default_factory=list)
    account_group_names: list[str] = Field(default_factory=list)
    account_ids: list[str] = Field(default_factory=list)
    exclude_unsendable: bool = False
    permission: str = Field(default="all")  # all | sendable | restricted
    tags: list[str] = Field(default_factory=list)
    min_member_count: int = Field(default=0, ge=0)
    max_member_count: int = Field(default=0, ge=0)
    q: str = Field(default="")


def _norm_tg_group_key(raw: str) -> str:
    return normalize_tg_group_key(raw)


@router.post("/tasks/asset-group-preview")
async def preview_asset_group_targets(
    body: AssetGroupPreviewRequest,
    ctx: Annotated[AuthContext, Depends(get_current_ctx)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    """
    Aggregate REAL joined Telegram group assets (AccountJoinedGroup) held by the selected account groups/accounts,
    enriched with TgResource tags and 21-rule manual restriction policies so asset_group_message targets align 100%.
    """
    # 1. Resolve target accounts strictly from selected account_group_ids / names / account_ids
    group_ids = [g.strip() for g in body.account_group_ids if str(g).strip()]
    group_names = [g.strip() for g in body.account_group_names if str(g).strip()]
    explicit_acc_ids = [a.strip() for a in body.account_ids if str(a).strip()]

    if group_ids:
        ag_rows = (
            await db.scalars(
                select(AccountGroup).where(
                    AccountGroup.tenant_id == ctx.tenant_id,
                    AccountGroup.id.in_(group_ids),
                )
            )
        ).all()
        for ag in ag_rows:
            if ag.name and ag.name not in group_names:
                group_names.append(ag.name)

    if not group_ids and not group_names and not explicit_acc_ids:
        return {
            "selected_account_count": 0,
            "accounts_with_assets_count": 0,
            "total_unique_groups": 0,
            "filtered_total": 0,
            "sendable_groups": 0,
            "restricted_groups": 0,
            "available_tags": [],
            "items": [],
        }

    acc_conds = []
    if group_ids:
        acc_conds.append(Account.group_id.in_(group_ids))
    if group_names:
        acc_conds.append(Account.group_name.in_(group_names))
    if explicit_acc_ids:
        acc_conds.append(Account.id.in_(explicit_acc_ids))

    from sqlalchemy import or_

    selected_accounts = (
        await db.scalars(
            select(Account).where(Account.tenant_id == ctx.tenant_id, or_(*acc_conds))
        )
    ).all()
    if not selected_accounts:
        return {
            "selected_account_count": 0,
            "accounts_with_assets_count": 0,
            "total_unique_groups": 0,
            "filtered_total": 0,
            "sendable_groups": 0,
            "restricted_groups": 0,
            "available_tags": [],
            "items": [],
        }

    acc_by_id = {a.id: a for a in selected_accounts}
    acc_ids = list(acc_by_id.keys())

    # 2. Load ALL AccountJoinedGroup rows for the selected accounts
    jg_rows = (
        await db.scalars(
            select(AccountJoinedGroup).where(
                AccountJoinedGroup.tenant_id == ctx.tenant_id,
                AccountJoinedGroup.account_id.in_(acc_ids),
            )
        )
    ).all()

    accounts_with_assets = {r.account_id for r in jg_rows}

    # 3. Index tenant + platform TgResource metadata (tags, manual_policies, kind) by normalized link
    res_rows = (
        await db.execute(
            select(
                TgResource.tenant_id,
                TgResource.id,
                TgResource.link,
                TgResource.kind,
                TgResource.permission,
                TgResource.tags,
                TgResource.manual_policies,
                TgResource.member_count,
            ).where(or_(TgResource.tenant_id == ctx.tenant_id, TgResource.tenant_id.is_(None)))
        )
    ).all()
    # Sort so tenant-owned metadata takes precedence over platform-owned rows on link collision
    res_rows_ordered = sorted(res_rows, key=lambda r: (0 if r[0] == ctx.tenant_id else 1))
    res_by_key: dict[str, dict[str, Any]] = {}
    for _rtid, rid, rlink, rkind, rperm, rtags, rpols, rmem in res_rows_ordered:
        nk = _norm_tg_group_key(rlink)
        if nk and nk not in res_by_key:
            pol_list = [p for p in (rpols or []) if isinstance(p, dict)]
            res_by_key[nk] = {
                "tg_resource_id": rid,
                "kind": rkind or "group",
                "permission": rperm or "",
                "tags": list(rtags or []),
                "manual_policies": pol_list,
                "member_count": int(rmem or 0),
            }

    # 4. Aggregate per unique held group
    agg: dict[str, dict[str, Any]] = {}
    for j in jg_rows:
        raw_link = (j.link or "").strip() or (f"tg://chat/{j.tg_chat_id}" if j.tg_chat_id else "")
        if not raw_link:
            continue
        key = _norm_tg_group_key(raw_link) or raw_link.lower()
        entry = agg.get(key)
        if entry is None:
            meta = res_by_key.get(key)
            entry = {
                "key": key,
                "link": raw_link,
                "tg_chat_id": j.tg_chat_id or "",
                "title": j.title or raw_link,
                "member_count": max(int(j.member_count or 0), int(meta["member_count"]) if meta else 0),
                "holder_ids": set(),
                "available_holder_ids": set(),
                "restricted_holder_ids": set(),
                "holder_samples": [],
                "tg_resource_id": meta["tg_resource_id"] if meta else None,
                "kind": meta["kind"] if meta else "group",
                "res_permission": meta["permission"] if meta else "",
                "tags": list(meta["tags"]) if meta else [],
                "manual_policies": list(meta["manual_policies"]) if meta else [],
            }
            agg[key] = entry
        else:
            if j.member_count and j.member_count > entry["member_count"]:
                entry["member_count"] = int(j.member_count)
            if j.title and (not entry["title"] or entry["title"] == entry["link"]):
                entry["title"] = j.title

        if j.account_id not in entry["holder_ids"]:
            entry["holder_ids"].add(j.account_id)
            perm_str = (j.permission or "可发言").strip()
            is_ok = perm_str == "可发言"
            if is_ok:
                entry["available_holder_ids"].add(j.account_id)
            else:
                entry["restricted_holder_ids"].add(j.account_id)
            if len(entry["holder_samples"]) < 50:
                acc = acc_by_id.get(j.account_id)
                if acc:
                    live = telegram_pool.get_live_client(ctx.tenant_id, acc.id) is not None
                    has_p, pname, pocc, psummary = _summarize_persona(acc.ai_persona)
                    entry["holder_samples"].append(
                        {
                            "id": acc.id,
                            "handle": acc.handle or acc.phone,
                            "display_name": acc.display_name or acc.phone,
                            "status": acc.status,
                            "live_connected": live,
                            "has_encrypted_session": bool(acc.session_cipher),
                            "risk_code": acc.risk_code or "",
                            "risk_reason": acc.risk_reason or "",
                            "can_send": is_ok,
                            "has_persona": has_p,
                            "persona_name": pname,
                            "persona_occupation": pocc,
                            "persona_summary": psummary,
                        }
                    )

    # 5. Compute sendability, exclusion reasons, and tag counts across ALL held groups
    tag_counter: dict[str, int] = {}
    all_items: list[dict[str, Any]] = []
    sendable_total = 0
    restricted_total = 0

    for entry in agg.values():
        # Channels cannot accept group messages / engagements — always exclude from target selection pools
        if (entry["kind"] or "group") == "channel":
            continue
        pols = [p for p in entry["manual_policies"] if _is_policy_active(p)]
        excl_reasons: list[str] = []
        if len(entry["available_holder_ids"]) == 0:
            excl_reasons.append("所选持有号均被禁言/受限")
        if entry["res_permission"] in {"禁言/受限", "禁言/仅浏览"}:
            excl_reasons.append(f"群库标记：{entry['res_permission']}")
        for p in pols:
            rk = str(p.get("rule_key") or "")
            act = str(p.get("action") or "")
            if rk == "group.read_only":
                excl_reasons.append("全员禁言/只读")
            elif rk == "group.paid":
                excl_reasons.append("发言需付费")
            elif act == "exclude":
                excl_reasons.append(f"限制规则建议排除({rk})")

        is_sendable = len(entry["available_holder_ids"]) > 0 and not any(
            r.startswith(("全员禁言", "发言需付费", "限制规则建议排除")) for r in excl_reasons
        )
        if is_sendable:
            sendable_total += 1
        else:
            restricted_total += 1

        for t in set(entry["tags"]):
            tag_counter[t] = tag_counter.get(t, 0) + 1

        sorted_holders = sorted(
            entry["holder_samples"],
            key=lambda h: (
                1 if (h.get("has_encrypted_session") and not h.get("risk_code")) else 0,
                1 if h.get("has_persona") else 0,
                1 if h.get("live_connected") else 0,
                1 if h.get("can_send") else 0,
            ),
            reverse=True,
        )
        all_items.append(
            {
                "link": entry["link"],
                "tg_chat_id": entry["tg_chat_id"],
                "title": entry["title"],
                "kind": entry["kind"],
                "member_count": entry["member_count"],
                "holder_count": len(entry["holder_ids"]),
                "available_holder_count": len(entry["available_holder_ids"]),
                "restricted_holder_count": len(entry["restricted_holder_ids"]),
                "holder_accounts": sorted_holders,
                "permission": "可发言" if is_sendable else "禁言/受限",
                "sendable": is_sendable,
                "send_exclusion_reason": "；".join(excl_reasons),
                "tg_resource_id": entry["tg_resource_id"],
                "tags": entry["tags"],
                "manual_policies": pols,
                "active_policy_count": len(pols),
            }
        )

    # 6. Apply user filters
    want_tags = {t.strip() for t in body.tags if str(t).strip()}
    q_low = body.q.strip().lower()
    filtered: list[dict[str, Any]] = []
    for item in all_items:
        if body.exclude_unsendable and not item["sendable"]:
            continue
        if body.permission == "sendable" and not item["sendable"]:
            continue
        if body.permission == "restricted" and item["sendable"]:
            continue
        if body.min_member_count > 0 and item["member_count"] < body.min_member_count:
            continue
        if body.max_member_count > 0 and item["member_count"] > body.max_member_count:
            continue
        if want_tags and not (want_tags & set(item["tags"])):
            continue
        if q_low and q_low not in item["title"].lower() and q_low not in item["link"].lower():
            continue
        filtered.append(item)

    filtered.sort(key=lambda x: (1 if x["sendable"] else 0, x["holder_count"], x["member_count"]), reverse=True)
    available_tags = [{"name": k, "count": v} for k, v in sorted(tag_counter.items(), key=lambda kv: (-kv[1], kv[0]))]

    return {
        "selected_account_count": len(selected_accounts),
        "accounts_with_assets_count": len(accounts_with_assets),
        "total_unique_groups": len(all_items),
        "filtered_total": len(filtered),
        "sendable_groups": sendable_total,
        "restricted_groups": restricted_total,
        "available_tags": available_tags,
        "items": filtered,
    }


# =============================================================================
# CONVERSATIONS (REAL TELEGRAM DM + AI SUGGESTION) & CRM
# =============================================================================
class SendMessageRequest(BaseModel):
    content: str = Field(min_length=1, max_length=4000)
    attachment_file_id: str | None = None


class SetModeRequest(BaseModel):
    mode: str = Field(pattern="^(ai|human)$")


@router.get("/conversations")
async def list_conversations(
    ctx: Annotated[AuthContext, Depends(get_current_ctx)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    convs = (
        await db.scalars(
            select(Conversation).where(Conversation.tenant_id == ctx.tenant_id).order_by(Conversation.updated_at.desc())
        )
    ).all()
    items = []
    for c in convs:
        msgs = (
            await db.scalars(
                select(ConversationMessage)
                .where(ConversationMessage.conversation_id == c.id, ConversationMessage.tenant_id == ctx.tenant_id)
                .order_by(ConversationMessage.created_at.asc())
            )
        ).all()
        items.append(
            {
                "id": c.id,
                "peer_name": c.peer_name,
                "peer_handle": c.peer_handle,
                "initials": c.initials,
                "account_handle": c.account_handle,
                "source_group": c.source_group,
                "stage": c.stage,
                "mode": c.mode,
                "unread_count": c.unread_count,
                "tags": c.tags or [],
                "meta": c.meta or {},
                "updated_at": c.updated_at.isoformat(),
                "messages": [
                    {
                        "id": m.id,
                        "direction": m.direction,
                        "sender_type": m.sender_type,
                        "content": m.content,
                        "attachment_file_id": m.attachment_file_id,
                        "meta": m.meta or {},
                        "created_at": m.created_at.isoformat(),
                    }
                    for m in msgs
                ],
            }
        )
    return {"items": items}


@router.post("/conversations/{conv_id}/read")
async def mark_conversation_read(
    conv_id: str,
    ctx: Annotated[AuthContext, Depends(get_current_ctx)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    conv = await db.scalar(select(Conversation).where(Conversation.id == conv_id, Conversation.tenant_id == ctx.tenant_id))
    if conv is None:
        raise HTTPException(status_code=404, detail="会话不存在")
    conv.unread_count = 0
    await db.commit()
    return {"ok": True}


@router.delete("/knowledge/{kb_id}")
async def delete_kb(
    kb_id: str,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    rec = await db.scalar(select(KnowledgeBase).where(KnowledgeBase.id == kb_id, KnowledgeBase.tenant_id == ctx.tenant_id))
    if rec is None:
        raise HTTPException(status_code=404, detail="知识库不存在")
    await db.delete(rec)
    await db.commit()
    return {"ok": True}


@router.post("/conversations/{conv_id}/mode")
async def set_conversation_mode(
    conv_id: str,
    body: SetModeRequest,
    ctx: Annotated[AuthContext, Depends(require_permission("inbox.write"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    conv = await db.scalar(select(Conversation).where(Conversation.id == conv_id, Conversation.tenant_id == ctx.tenant_id))
    if conv is None:
        raise HTTPException(status_code=404, detail="会话不存在")
    conv.mode = body.mode
    await db.commit()
    await realtime_hub.broadcast(ctx.tenant_id, "message_created", {"conversation_id": conv.id, "mode": conv.mode})
    return {"id": conv.id, "mode": conv.mode}


class ClickConvButtonRequest(BaseModel):
    message_id: str = Field(min_length=1, max_length=64)
    button: dict[str, Any] = Field(default_factory=dict)


@router.post("/conversations/{conv_id}/messages")
async def send_conversation_message(
    conv_id: str,
    body: SendMessageRequest,
    ctx: Annotated[AuthContext, Depends(require_permission("inbox.write"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    reply_channel: str = Query(default="auto"),
) -> dict:
    conv = await db.scalar(select(Conversation).where(Conversation.id == conv_id, Conversation.tenant_id == ctx.tenant_id))
    if conv is None:
        raise HTTPException(status_code=404, detail="会话不存在")

    delivery = await telegram_pool.send_real_dm(
        db, ctx.tenant_id, conv, body.content.strip(), body.attachment_file_id, reply_channel=reply_channel
    )

    msg = ConversationMessage(
        tenant_id=ctx.tenant_id,
        conversation_id=conv.id,
        direction="out",
        sender_type="human",
        content=body.content.strip(),
        attachment_file_id=body.attachment_file_id,
        meta={
            "tg_message_id": delivery.get("tg_message_id") or 0,
            "source_peer": delivery.get("source_peer") or "",
            "media": delivery.get("media") or [],
            "delivered": bool(delivery.get("delivered")),
            "delivery_note": str(delivery.get("note") or ""),
        },
    )
    conv.mode = "human"
    conv.unread_count = 0
    conv.updated_at = utcnow()
    db.add(msg)
    await db.commit()
    await realtime_hub.broadcast(ctx.tenant_id, "message_created", {"conversation_id": conv.id, "message_id": msg.id})

    # For group verification chats, auto-refresh shortly after human reply to pull any bot response
    if isinstance(conv.meta, dict) and conv.meta.get("conv_kind") == "group_verification" and delivery.get("delivered"):
        try:
            await asyncio.sleep(2.0)
            await telegram_pool.refresh_conversation_live(db, ctx.tenant_id, conv)
        except Exception:
            pass

    return {
        "id": msg.id,
        "direction": msg.direction,
        "sender_type": msg.sender_type,
        "content": msg.content,
        "attachment_file_id": msg.attachment_file_id,
        "meta": msg.meta or {},
        "created_at": msg.created_at.isoformat(),
        "delivery": delivery,
    }


@router.post("/conversations/{conv_id}/click-button")
async def click_conversation_button(
    conv_id: str,
    body: ClickConvButtonRequest,
    ctx: Annotated[AuthContext, Depends(require_permission("inbox.write"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    conv = await db.scalar(select(Conversation).where(Conversation.id == conv_id, Conversation.tenant_id == ctx.tenant_id))
    if conv is None:
        raise HTTPException(status_code=404, detail="会话不存在")
    try:
        return await telegram_pool.click_conversation_button(
            db, ctx.tenant_id, conv, message_id=body.message_id, button=body.button
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/conversations/{conv_id}/refresh")
async def refresh_conversation_messages(
    conv_id: str,
    ctx: Annotated[AuthContext, Depends(require_permission("inbox.write"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    conv = await db.scalar(select(Conversation).where(Conversation.id == conv_id, Conversation.tenant_id == ctx.tenant_id))
    if conv is None:
        raise HTTPException(status_code=404, detail="会话不存在")
    try:
        return await telegram_pool.refresh_conversation_live(db, ctx.tenant_id, conv)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/conversations/{conv_id}/verify-status")
async def verify_conversation_group_status(
    conv_id: str,
    ctx: Annotated[AuthContext, Depends(require_permission("inbox.write"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    conv = await db.scalar(select(Conversation).where(Conversation.id == conv_id, Conversation.tenant_id == ctx.tenant_id))
    if conv is None:
        raise HTTPException(status_code=404, detail="会话不存在")
    try:
        return await telegram_pool.check_verification_status(db, ctx.tenant_id, conv)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/conversations/{conv_id}/ai-suggest")
async def ai_suggest_reply(
    conv_id: str,
    ctx: Annotated[AuthContext, Depends(require_permission("inbox.write"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    conv = await db.scalar(select(Conversation).where(Conversation.id == conv_id, Conversation.tenant_id == ctx.tenant_id))
    if conv is None:
        raise HTTPException(status_code=404, detail="会话不存在")
    msgs = (
        await db.scalars(
            select(ConversationMessage)
            .where(ConversationMessage.conversation_id == conv.id, ConversationMessage.tenant_id == ctx.tenant_id)
            .order_by(ConversationMessage.created_at.asc())
        )
    ).all()
    history = [{"role": "assistant" if m.direction == "out" else "user", "content": m.content} for m in msgs[-10:]]
    if not history:
        history = [{"role": "user", "content": f"你好，我来自 {conv.source_group}，想了解你们的服务。"}]
    try:
        suggestion, tokens = await generate_tenant_reply(db, ctx.tenant_id, history=history)
        sub = await db.scalar(select(Subscription).where(Subscription.tenant_id == ctx.tenant_id))
        if sub:
            sub.ai_tokens_used += tokens
            await db.commit()
        return {"suggestion": suggestion, "tokens": tokens}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


class StartDmRequest(BaseModel):
    account_id: str | None = None
    target: str = Field(min_length=2, max_length=120)
    message: str = Field(min_length=1, max_length=4000)


@router.post("/conversations/start")
async def start_new_conversation(
    body: StartDmRequest,
    ctx: Annotated[AuthContext, Depends(require_permission("inbox.write"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    try:
        return await telegram_pool.start_new_dm(db, ctx.tenant_id, body.account_id, body.target, body.message)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.delete("/conversations/{conv_id}")
async def delete_conversation(
    conv_id: str,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    conv = await db.scalar(select(Conversation).where(Conversation.id == conv_id, Conversation.tenant_id == ctx.tenant_id))
    if conv is None:
        raise HTTPException(status_code=404, detail="会话不存在")
    await db.execute(delete(ConversationMessage).where(ConversationMessage.conversation_id == conv.id))
    await db.delete(conv)
    await db.commit()
    return {"ok": True}


def _fmt_crm(r: ContactCustomer) -> dict[str, Any]:
    return {
        "id": r.id,
        "name": r.name,
        "handle": r.handle,
        "telegram_user_id": r.telegram_user_id or "",
        "phone": r.phone or "",
        "language_code": r.language_code or "",
        "bio": r.bio or "",
        "kind": r.kind,
        "stage": r.stage,
        "source": r.source,
        "account_handle": r.account_handle or "",
        "tags": list(r.tags or []),
        "hit_count": int(r.hit_count or 0),
        "hit_records": list(r.hit_records or []),
        "groups_seen": list(r.groups_seen or []),
        "can_message": r.can_message,
        "can_message_reason": r.can_message_reason or "",
        "can_invite": r.can_invite,
        "can_invite_reason": r.can_invite_reason or "",
        "is_premium": bool(r.is_premium),
        "last_seen_at": r.last_seen_at or "",
        "notes": r.notes or "",
        "created_at": r.created_at.isoformat() if r.created_at else "",
        "updated_at": (r.updated_at or r.created_at).isoformat() if (r.updated_at or r.created_at) else "",
    }


@router.get("/crm")
async def list_crm(
    ctx: Annotated[AuthContext, Depends(get_current_ctx)],
    db: Annotated[AsyncSession, Depends(get_db)],
    kind: str | None = Query(default=None),
    q: str | None = Query(default=None),
    stage: str | None = Query(default=None),
    source: str | None = Query(default=None),
    can_message: str | None = Query(default=None),
    can_invite: str | None = Query(default=None),
    tag: str | None = Query(default=None),
    require_username: bool = Query(default=False),
    min_hits: int | None = Query(default=None, ge=0),
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> dict:
    base = select(ContactCustomer).where(ContactCustomer.tenant_id == ctx.tenant_id)
    if kind in {"customer", "contact"}:
        base = base.where(ContactCustomer.kind == kind)
    if stage and stage not in {"all", ""}:
        base = base.where(ContactCustomer.stage == stage)
    if source and source not in {"all", ""}:
        base = base.where(ContactCustomer.source == source)
    if can_message == "true":
        base = base.where(ContactCustomer.can_message.is_(True))
    elif can_message == "false":
        base = base.where(ContactCustomer.can_message.is_(False))
    elif can_message == "unknown":
        base = base.where(ContactCustomer.can_message.is_(None))
    if can_invite == "true":
        base = base.where(ContactCustomer.can_invite.is_(True))
    elif can_invite == "false":
        base = base.where(ContactCustomer.can_invite.is_(False))
    elif can_invite == "unknown":
        base = base.where(ContactCustomer.can_invite.is_(None))
    elif can_invite == "not_blocked":
        base = base.where(or_(ContactCustomer.can_invite.is_(None), ContactCustomer.can_invite.is_(True)))
    if require_username:
        base = base.where(ContactCustomer.handle.like("@%"))
    if min_hits is not None and min_hits > 0:
        base = base.where(ContactCustomer.hit_count >= min_hits)
    if q and q.strip():
        pat = f"%{q.strip()}%"
        base = base.where(
            ContactCustomer.name.ilike(pat)
            | ContactCustomer.handle.ilike(pat)
            | ContactCustomer.telegram_user_id.ilike(pat)
            | ContactCustomer.source.ilike(pat)
            | ContactCustomer.notes.ilike(pat)
        )

    # Collect top tag counts for quick filter chips + optional tag filter (cross-dialect PG + SQLite)
    tag_counts: dict[str, int] = {}
    cand_tag_rows = (
        await db.execute(
            select(ContactCustomer.id, ContactCustomer.tags).where(
                ContactCustomer.tenant_id == ctx.tenant_id,
                *([ContactCustomer.kind == kind] if kind in {"customer", "contact"} else []),
            )
        )
    ).all()
    want_tags = [t.strip() for t in (tag or "").split(",") if t.strip()]
    want_tag_set = set(want_tags)
    tag_matched_ids: list[str] = []
    for rid, rtags in cand_tag_rows:
        tlist = [str(x).strip() for x in (rtags or []) if str(x).strip()]
        for tn in tlist:
            tag_counts[tn] = tag_counts.get(tn, 0) + 1
        if want_tag_set and any(tn in want_tag_set for tn in tlist):
            tag_matched_ids.append(rid)

    if want_tag_set:
        if not tag_matched_ids:
            base = base.where(ContactCustomer.id == "__never__")
        else:
            base = base.where(ContactCustomer.id.in_(tag_matched_ids))

    total = int((await db.scalar(select(func.count()).select_from(base.subquery()))) or 0)
    customers_total = int(
        (await db.scalar(select(func.count(ContactCustomer.id)).where(ContactCustomer.tenant_id == ctx.tenant_id, ContactCustomer.kind == "customer"))) or 0
    )
    contacts_total = int(
        (await db.scalar(select(func.count(ContactCustomer.id)).where(ContactCustomer.tenant_id == ctx.tenant_id, ContactCustomer.kind == "contact"))) or 0
    )

    # Stats scoped to the active kind tab
    stats_scope = select(ContactCustomer).where(ContactCustomer.tenant_id == ctx.tenant_id)
    if kind in {"customer", "contact"}:
        stats_scope = stats_scope.where(ContactCustomer.kind == kind)
    stage_rows = (
        await db.execute(
            select(ContactCustomer.stage, func.count(ContactCustomer.id))
            .where(
                ContactCustomer.tenant_id == ctx.tenant_id,
                *([ContactCustomer.kind == kind] if kind in {"customer", "contact"} else []),
            )
            .group_by(ContactCustomer.stage)
        )
    ).all()
    status_counts = {str(st or ""): int(cnt or 0) for st, cnt in stage_rows}
    msg_blocked = int(
        (
            await db.scalar(
                select(func.count(ContactCustomer.id)).where(
                    ContactCustomer.tenant_id == ctx.tenant_id,
                    ContactCustomer.can_message.is_(False),
                    *([ContactCustomer.kind == kind] if kind in {"customer", "contact"} else []),
                )
            )
        )
        or 0
    )
    inv_blocked = int(
        (
            await db.scalar(
                select(func.count(ContactCustomer.id)).where(
                    ContactCustomer.tenant_id == ctx.tenant_id,
                    ContactCustomer.can_invite.is_(False),
                    *([ContactCustomer.kind == kind] if kind in {"customer", "contact"} else []),
                )
            )
        )
        or 0
    )

    rows = (
        await db.scalars(
            base.order_by(
                ContactCustomer.kind.desc(),
                ContactCustomer.hit_count.desc(),
                ContactCustomer.updated_at.desc(),
                ContactCustomer.created_at.desc(),
            )
            .offset(offset)
            .limit(limit)
        )
    ).all()
    available_tags = [
        {"name": k, "count": v}
        for k, v in sorted(tag_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:30]
    ]
    return {
        "total": total,
        "customers_total": customers_total,
        "contacts_total": contacts_total,
        "available_tags": available_tags,
        "stats": {
            "status_counts": status_counts,
            "can_message_blocked": msg_blocked,
            "can_invite_blocked": inv_blocked,
        },
        "items": [_fmt_crm(r) for r in rows],
    }


class BulkInviteCrmExportRequest(BaseModel):
    kind: str = Field(default="all")
    tags: list[str] = Field(default_factory=list)
    can_invite_only: bool = True
    require_username: bool = False
    q: str = Field(default="")
    limit: int = Field(default=500, ge=1, le=2000)


@router.post("/tasks/bulk-invite-crm-export")
async def export_crm_for_bulk_invite(
    body: BulkInviteCrmExportRequest,
    ctx: Annotated[AuthContext, Depends(get_current_ctx)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    """Fast filtered batch export of CRM handles/IDs for the Bulk Invite contacts picker."""
    base = select(ContactCustomer).where(ContactCustomer.tenant_id == ctx.tenant_id)
    if body.kind in {"customer", "contact"}:
        base = base.where(ContactCustomer.kind == body.kind)
    if body.can_invite_only:
        base = base.where(or_(ContactCustomer.can_invite.is_(None), ContactCustomer.can_invite.is_(True)))
    if body.require_username:
        base = base.where(ContactCustomer.handle.like("@%"))
    if body.q and body.q.strip():
        pat = f"%{body.q.strip()}%"
        base = base.where(
            ContactCustomer.name.ilike(pat)
            | ContactCustomer.handle.ilike(pat)
            | ContactCustomer.telegram_user_id.ilike(pat)
            | ContactCustomer.source.ilike(pat)
        )
    want_tags = {t.strip() for t in (body.tags or []) if t.strip()}
    if want_tags:
        cand = (
            await db.execute(
                select(ContactCustomer.id, ContactCustomer.tags).where(
                    ContactCustomer.tenant_id == ctx.tenant_id,
                    *([ContactCustomer.kind == body.kind] if body.kind in {"customer", "contact"} else []),
                )
            )
        ).all()
        matched_ids = [rid for rid, rtags in cand if any(str(x).strip() in want_tags for x in (rtags or []))]
        if not matched_ids:
            return {"total_matched": 0, "handles": []}
        base = base.where(ContactCustomer.id.in_(matched_ids))

    total_matched = int((await db.scalar(select(func.count()).select_from(base.subquery()))) or 0)
    rows = (
        await db.scalars(
            base.order_by(
                ContactCustomer.hit_count.desc(),
                ContactCustomer.updated_at.desc(),
                ContactCustomer.created_at.desc(),
            ).limit(body.limit)
        )
    ).all()
    handles: list[str] = []
    seen: set[str] = set()
    for r in rows:
        h = str(r.handle or "").strip()
        if h and h != "-" and h.startswith("@"):
            ref = h
        elif not body.require_username and str(r.telegram_user_id or "").strip():
            ref = str(r.telegram_user_id).strip()
        else:
            continue
        lk = ref.lower()
        if lk not in seen:
            seen.add(lk)
            handles.append(ref)
    return {"total_matched": total_matched, "handles": handles}


class CrmCreateRequest(BaseModel):
    name: str = Field(default="", max_length=120)
    handle: str = Field(default="", max_length=80)
    telegram_user_id: str = Field(default="", max_length=64)
    phone: str = Field(default="", max_length=48)
    language_code: str = Field(default="", max_length=32)
    kind: str = Field(default="customer", pattern="^(customer|contact)$")
    stage: str = Field(default="", max_length=48)
    source: str = Field(default="manual", max_length=120)
    tags: list[str] = Field(default_factory=list)
    notes: str = Field(default="", max_length=2000)
    can_message: bool | None = None
    can_message_reason: str = Field(default="", max_length=400)
    can_invite: bool | None = None
    can_invite_reason: str = Field(default="", max_length=400)


class CrmUpdateRequest(BaseModel):
    name: str | None = Field(default=None, max_length=120)
    handle: str | None = Field(default=None, max_length=80)
    telegram_user_id: str | None = Field(default=None, max_length=64)
    phone: str | None = Field(default=None, max_length=48)
    language_code: str | None = Field(default=None, max_length=32)
    stage: str | None = Field(default=None, max_length=48)
    source: str | None = Field(default=None, max_length=120)
    tags: list[str] | None = None
    notes: str | None = Field(default=None, max_length=2000)
    can_message: bool | None = None
    can_message_set: bool = False
    can_message_reason: str | None = Field(default=None, max_length=400)
    can_invite: bool | None = None
    can_invite_set: bool = False
    can_invite_reason: str | None = Field(default=None, max_length=400)


class CrmSendMessageRequest(BaseModel):
    account_id: str | None = None
    message: str = Field(min_length=1, max_length=4000)


class CrmBulkIdsRequest(BaseModel):
    ids: list[str] = Field(min_length=1, max_length=500)


class CrmBulkTagsRequest(BaseModel):
    ids: list[str] = Field(min_length=1, max_length=500)
    tags: list[str] = Field(min_length=1, max_length=30)
    mode: str = Field(default="add", pattern="^(add|remove)$")


@router.post("/crm", status_code=status.HTTP_201_CREATED)
async def create_crm_item(
    body: CrmCreateRequest,
    ctx: Annotated[AuthContext, Depends(require_permission("inbox.write"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    raw_handle = body.handle.strip()
    if raw_handle and not raw_handle.startswith("@") and not raw_handle.startswith("id:"):
        raw_handle = f"@{raw_handle}"
    tg_uid = body.telegram_user_id.strip()
    if not raw_handle and tg_uid:
        raw_handle = f"id:{tg_uid}"
    display = body.name.strip() or raw_handle or tg_uid
    if not display:
        raise HTTPException(status_code=400, detail="请至少填写昵称、@用户名 或 Telegram ID")
    default_stage = "new" if body.kind == "customer" else "active"
    rec = ContactCustomer(
        tenant_id=ctx.tenant_id,
        name=display[:115],
        handle=raw_handle[:75],
        telegram_user_id=tg_uid[:60],
        phone=body.phone.strip()[:45],
        language_code=body.language_code.strip()[:30],
        kind=body.kind,
        stage=(body.stage.strip() or default_stage)[:45],
        source=(body.source.strip() or "manual")[:115],
        tags=_clean_tag_list(body.tags),
        notes=body.notes.strip()[:2000],
        can_message=body.can_message,
        can_message_reason=body.can_message_reason.strip()[:400],
        can_invite=body.can_invite,
        can_invite_reason=body.can_invite_reason.strip()[:400],
        updated_at=utcnow(),
    )
    db.add(rec)
    await db.commit()
    return _fmt_crm(rec)


@router.patch("/crm/{contact_id}")
async def update_crm_item(
    contact_id: str,
    body: CrmUpdateRequest,
    ctx: Annotated[AuthContext, Depends(require_permission("inbox.write"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    rec = await db.scalar(
        select(ContactCustomer).where(ContactCustomer.id == contact_id, ContactCustomer.tenant_id == ctx.tenant_id)
    )
    if rec is None:
        raise HTTPException(status_code=404, detail="联系人/客户不存在")
    if body.name is not None and body.name.strip():
        rec.name = body.name.strip()[:115]
    if body.handle is not None:
        h = body.handle.strip()
        if h and not h.startswith("@") and not h.startswith("id:") and h != "-":
            h = f"@{h}"
        rec.handle = h[:75]
    if body.telegram_user_id is not None:
        rec.telegram_user_id = body.telegram_user_id.strip()[:60]
    if body.phone is not None:
        rec.phone = body.phone.strip()[:45]
    if body.language_code is not None:
        rec.language_code = body.language_code.strip()[:30]
    if body.stage is not None and body.stage.strip():
        rec.stage = body.stage.strip()[:45]
    if body.source is not None and body.source.strip():
        rec.source = body.source.strip()[:115]
    if body.tags is not None:
        rec.tags = _clean_tag_list(body.tags)
    if body.notes is not None:
        rec.notes = body.notes.strip()[:2000]
    if body.can_message_set or "can_message" in body.model_fields_set:
        rec.can_message = body.can_message
    if body.can_message_reason is not None:
        rec.can_message_reason = body.can_message_reason.strip()[:400]
    if body.can_invite_set or "can_invite" in body.model_fields_set:
        rec.can_invite = body.can_invite
    if body.can_invite_reason is not None:
        rec.can_invite_reason = body.can_invite_reason.strip()[:400]
    rec.updated_at = utcnow()
    await db.commit()
    return _fmt_crm(rec)


@router.post("/crm/{contact_id}/send-message")
async def send_crm_direct_message(
    contact_id: str,
    body: CrmSendMessageRequest,
    ctx: Annotated[AuthContext, Depends(require_permission("inbox.write"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    rec = await db.scalar(
        select(ContactCustomer).where(ContactCustomer.id == contact_id, ContactCustomer.tenant_id == ctx.tenant_id)
    )
    if rec is None:
        raise HTTPException(status_code=404, detail="联系人/客户不存在")
    target = ""
    if rec.handle and rec.handle.startswith("@"):
        target = rec.handle
    elif rec.telegram_user_id:
        target = rec.telegram_user_id
    elif rec.handle and rec.handle != "-":
        target = rec.handle.replace("id:", "")
    if not target:
        raise HTTPException(status_code=400, detail="该联系人没有可用的 @用户名 或 Telegram ID，无法发送私信")
    try:
        dm_res = await telegram_pool.start_new_dm(
            db, ctx.tenant_id, body.account_id, target, body.message.strip()
        )
        rec.can_message = True
        rec.can_message_reason = ""
        if rec.kind == "customer" and rec.stage in {"new", "待跟进", "新线索"}:
            rec.stage = "contacted"
        rec.updated_at = utcnow()
        await db.commit()
        return {"ok": True, "conversation": dm_res, "item": _fmt_crm(rec)}
    except Exception as exc:
        err_msg = str(exc)
        low = err_msg.lower()
        if any(k in low for k in ("privacy", "peer_flood", "cannot write", "forbidden", "premium")):
            rec.can_message = False
            rec.can_message_reason = err_msg[:380]
            rec.updated_at = utcnow()
            await db.commit()
        raise HTTPException(status_code=400, detail=err_msg)


@router.post("/crm/{contact_id}/promote")
async def promote_contact(
    contact_id: str,
    ctx: Annotated[AuthContext, Depends(require_permission("inbox.write"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    rec = await db.scalar(
        select(ContactCustomer).where(ContactCustomer.id == contact_id, ContactCustomer.tenant_id == ctx.tenant_id)
    )
    if rec is None:
        raise HTTPException(status_code=404, detail="联系人不存在")
    rec.kind = "customer"
    rec.stage = "new"
    rec.source = "contact"
    rec.updated_at = utcnow()
    await db.commit()
    return _fmt_crm(rec)


@router.post("/crm/bulk-delete")
async def bulk_delete_crm(
    body: CrmBulkIdsRequest,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    res = await db.execute(
        delete(ContactCustomer).where(
            ContactCustomer.tenant_id == ctx.tenant_id, ContactCustomer.id.in_(body.ids)
        )
    )
    await db.commit()
    return {"ok": True, "deleted": int(res.rowcount or 0)}


@router.post("/crm/bulk-tags")
async def bulk_tag_crm(
    body: CrmBulkTagsRequest,
    ctx: Annotated[AuthContext, Depends(require_permission("inbox.write"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    clean_tags = _clean_tag_list(body.tags)
    rows = (
        await db.scalars(
            select(ContactCustomer).where(
                ContactCustomer.tenant_id == ctx.tenant_id, ContactCustomer.id.in_(body.ids)
            )
        )
    ).all()
    rem = set(clean_tags)
    updated = 0
    for r in rows:
        cur = list(r.tags or [])
        nxt = _clean_tag_list(cur + clean_tags) if body.mode == "add" else [t for t in cur if t not in rem]
        if nxt != cur:
            r.tags = nxt
            r.updated_at = utcnow()
            updated += 1
    await db.commit()
    return {"ok": True, "matched": len(rows), "updated": updated}


@router.delete("/crm/{contact_id}")
async def delete_contact(
    contact_id: str,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    rec = await db.scalar(
        select(ContactCustomer).where(ContactCustomer.id == contact_id, ContactCustomer.tenant_id == ctx.tenant_id)
    )
    if rec is None:
        raise HTTPException(status_code=404, detail="联系人不存在")
    await db.delete(rec)
    await db.commit()
    return {"ok": True}


# =============================================================================
# ACCOUNTS (REAL PHONE OTP / 2FA LOGIN + REAL SESSION VERIFY / CONNECT)
# =============================================================================
class LoginStartRequest(BaseModel):
    phone: str = Field(min_length=6, max_length=48)
    display_name: str = Field(default="", max_length=120)
    group_name: str = Field(default="默认分组", max_length=120)
    proxy_id: str | None = None
    proxy_node_key: str = Field(default="", max_length=255)
    api_profile_id: str | None = None
    api_id: int | None = None
    api_hash: str | None = None


class LoginCodeRequest(BaseModel):
    code: str = Field(min_length=3, max_length=16)


class LoginPasswordRequest(BaseModel):
    password: str = Field(min_length=1, max_length=128)


API_PROFILE_NAMES: dict[int, str] = {
    4: "Android APK",
    6: "Android Official",
    2040: "Desktop",
    2496: "Web Z",
    2834: "macOS",
    10840: "iOS",
    21724: "Android X",
}


def _api_profile_name(api_id: int | None) -> str:
    if not api_id:
        return "Desktop"
    return API_PROFILE_NAMES.get(int(api_id), f"API #{api_id}")


@router.get("/accounts")
async def list_accounts(
    ctx: Annotated[AuthContext, Depends(get_current_ctx)],
    db: Annotated[AsyncSession, Depends(get_db)],
    group: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    q: str | None = Query(default=None),
    limit: int = Query(default=120, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
) -> dict:
    base = select(Account).where(Account.tenant_id == ctx.tenant_id)
    if group and group != "all":
        base = base.where(Account.group_name == group)
    if status_filter == "risk":
        base = base.where((Account.risk_code != "") | (Account.status == "restricted"))
    if q and q.strip():
        pat = f"%{q.strip()}%"
        base = base.where(Account.display_name.ilike(pat) | Account.phone.ilike(pat) | Account.handle.ilike(pat))
    total = int((await db.scalar(select(func.count()).select_from(base.subquery()))) or 0)
    group_rows = (
        await db.execute(
            select(Account.group_name, func.count(Account.id))
            .where(Account.tenant_id == ctx.tenant_id)
            .group_by(Account.group_name)
            .order_by(func.count(Account.id).desc())
        )
    ).all()
    accounts = (
        await db.scalars(
            base.order_by(Account.joined_group_count.desc(), Account.created_at.desc()).offset(offset).limit(limit)
        )
    ).all()
    proxies = (await db.scalars(select(ProxyServer).where(visible_proxy_clause(ctx.tenant_id)))).all()
    api_profiles_all = (
        await db.scalars(
            select(ApiProfile)
            .where(or_(ApiProfile.tenant_id == ctx.tenant_id, ApiProfile.is_system.is_(True)))
            .order_by(ApiProfile.is_system.asc(), ApiProfile.sort_order.asc())
        )
    ).all()
    api_name_by_id: dict[int, str] = {}
    sys_api_ids: set[int] = set()
    sys_api_hashes: set[str] = set()
    for ap in api_profiles_all:
        api_name_by_id.setdefault(int(ap.api_id), ap.name)
        if ap.is_system:
            sys_api_ids.add(int(ap.api_id))
            if ap.api_hash:
                sys_api_hashes.add(ap.api_hash)
    proxy_by_id = {p.id: p for p in proxies}
    sub_node_index: dict[tuple[str, str], dict[str, Any]] = {}
    for p in proxies:
        if p.proxy_type == "订阅":
            for n in p.subscription_nodes or []:
                if isinstance(n, dict):
                    nk = str(n.get("node_key") or "")
                    if nk:
                        sub_node_index[(p.id, nk)] = n

    def _describe_account_proxy(a: Account) -> tuple[str, dict[str, Any] | None]:
        if not a.proxy_id or a.proxy_id not in proxy_by_id:
            return "未绑定代理", None
        p = proxy_by_id[a.proxy_id]
        is_sys = bool(p.is_system)
        sys_prefix = "系统 · " if is_sys else ""
        if p.proxy_type == "订阅":
            node = sub_node_index.get((p.id, a.proxy_node_key or ""))
            if node is None:
                nodes = [n for n in (p.subscription_nodes or []) if isinstance(n, dict)]
                node = nodes[0] if nodes else None
            if node:
                n_name = str(node.get("name") or "未命名节点")
                proto = str(node.get("type") or "vless").upper()
                srv = str(node.get("server") or "")
                rport = int(node.get("port") or 0)
                nk = str(node.get("node_key") or "")
                rid = str(node.get("route_id") or make_route_id(ctx.tenant_id, p.id, nk))
                remote_ep = "系统托管节点" if is_sys else (f"{srv}:{rport}" if srv and rport else srv)
                lat = int(node.get("latency_ms") or 0)
                ok = bool(node.get("ok", True))
                label = (
                    f"{sys_prefix}{p.short_name or p.name} / {n_name}"
                    if is_sys
                    else f"{p.short_name or p.name} / {n_name} · {proto} {remote_ep}"
                )
                return label, {
                    "source_name": p.short_name or p.name,
                    "node_name": n_name,
                    "protocol": "" if is_sys else proto,
                    "remote_endpoint": remote_ep,
                    "local_endpoint": "",
                    "route_id": rid,
                    "is_active": rid in proxy_gateway._active_routes,
                    "assigned_port": 0,
                    "latency_ms": lat,
                    "ok": ok,
                    "is_subscription": True,
                    "is_system": is_sys,
                }
            return f"{sys_prefix}{p.short_name or p.name}（待刷新节点）", {
                "source_name": p.short_name or p.name,
                "node_name": "待刷新节点",
                "protocol": "" if is_sys else "订阅",
                "remote_endpoint": "系统托管节点" if is_sys else "",
                "local_endpoint": "",
                "assigned_port": 0,
                "latency_ms": 0,
                "ok": False,
                "is_subscription": True,
                "is_system": is_sys,
            }
        remote_ep = "系统托管专线" if is_sys else p.endpoint
        label = f"{sys_prefix}{p.short_name or p.name}" if is_sys else f"{p.short_name or p.name} · {p.proxy_type} {p.endpoint}"
        return label, {
            "source_name": p.short_name or p.name,
            "node_name": p.name,
            "protocol": "" if is_sys else p.proxy_type,
            "remote_endpoint": remote_ep,
            "local_endpoint": "" if is_sys else p.endpoint,
            "assigned_port": 0,
            "latency_ms": p.latency_ms,
            "ok": p.is_valid,
            "is_subscription": False,
            "is_system": is_sys,
        }

    items = []
    for a in accounts:
        p_label, p_detail = _describe_account_proxy(a)
        items.append(
            {
                "id": a.id,
                "phone": a.phone,
                "display_name": a.display_name,
                "handle": a.handle,
                "group_name": a.group_name,
                "proxy_id": a.proxy_id,
                "proxy_node_key": a.proxy_node_key or "",
                "proxy_label": p_label,
                "proxy_detail": p_detail,
                "joined_group_count": a.joined_group_count,
                "message_notifications_enabled": bool(a.message_notifications_enabled),
                "has_persona": bool(a.ai_persona),
                "api_id": a.api_id,
                "api_hash": (
                    _mask_api_hash(a.api_hash)
                    if (int(a.api_id or 0) in sys_api_ids or (a.api_hash or "") in sys_api_hashes)
                    else a.api_hash
                ),
                "api_profile_name": api_name_by_id.get(int(a.api_id or 0), _api_profile_name(a.api_id)),
                "status": a.status,
                "live_connected": telegram_pool.get_live_client(ctx.tenant_id, a.id) is not None,
                "risk_code": a.risk_code,
                "risk_reason": a.risk_reason,
                "session_source": a.session_source,
                "session_format": a.session_format,
                "has_encrypted_session": a.session_cipher is not None,
            }
        )
    if status_filter == "online":
        items = [x for x in items if x["live_connected"]]
        total = len(items)
    elif status_filter == "offline":
        items = [x for x in items if not x["live_connected"]]
    items.sort(key=lambda x: (not x["live_connected"], -(x["joined_group_count"] or 0)))
    return {
        "total": total,
        "groups": [{"name": str(g or "默认分组"), "count": int(c)} for g, c in group_rows],
        "items": items,
    }


@router.post("/accounts/login/start")
async def start_account_login(
    body: LoginStartRequest,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    sub = await db.scalar(select(Subscription).where(Subscription.tenant_id == ctx.tenant_id))
    plan = await db.get(Plan, sub.plan_code) if sub else None
    max_acc = plan.max_accounts if plan else 5
    cnt = int((await db.scalar(select(func.count(Account.id)).where(Account.tenant_id == ctx.tenant_id))) or 0)
    if cnt >= max_acc:
        raise HTTPException(status_code=402, detail=f"账号数已达当前套餐上限（{max_acc} 个）")
    resolved_api_id = body.api_id
    resolved_api_hash = body.api_hash
    if body.api_profile_id and body.api_profile_id.strip():
        prof = await db.scalar(
            select(ApiProfile).where(
                ApiProfile.id == body.api_profile_id.strip(),
                or_(ApiProfile.tenant_id == ctx.tenant_id, ApiProfile.is_system.is_(True)),
            )
        )
        if prof is None:
            raise HTTPException(status_code=404, detail="所选 API 接口配置不存在")
        resolved_api_id = int(prof.api_id)
        resolved_api_hash = prof.api_hash
    elif not resolved_api_hash or "•" in resolved_api_hash or "*" in resolved_api_hash:
        prof = None
        if resolved_api_id:
            prof = await db.scalar(
                select(ApiProfile)
                .where(
                    ApiProfile.api_id == int(resolved_api_id),
                    or_(ApiProfile.tenant_id == ctx.tenant_id, ApiProfile.is_system.is_(True)),
                )
                .order_by(ApiProfile.is_system.desc())
            )
        if prof is None:
            prof = await db.scalar(
                select(ApiProfile)
                .where(or_(ApiProfile.tenant_id == ctx.tenant_id, ApiProfile.is_system.is_(True)))
                .order_by(ApiProfile.is_default.desc(), ApiProfile.sort_order.asc())
            )
        if prof is not None:
            resolved_api_id = int(prof.api_id)
            resolved_api_hash = prof.api_hash
    try:
        return await telegram_pool.start_phone_login(
            db,
            ctx.tenant_id,
            phone=body.phone,
            display_name=body.display_name,
            group_name=body.group_name,
            proxy_id=body.proxy_id,
            proxy_node_key=body.proxy_node_key,
            api_id=resolved_api_id,
            api_hash=resolved_api_hash,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/accounts/login/{login_id}/code")
async def submit_account_login_code(
    login_id: str,
    body: LoginCodeRequest,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    try:
        return await telegram_pool.submit_login_code(db, ctx.tenant_id, login_id, body.code)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/accounts/login/{login_id}/password")
async def submit_account_login_password(
    login_id: str,
    body: LoginPasswordRequest,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    try:
        return await telegram_pool.submit_login_password(db, ctx.tenant_id, login_id, body.password)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


class SingleOnlineRequest(BaseModel):
    online: bool = True


@router.post("/accounts/{account_id}/online")
async def set_single_account_online(
    account_id: str,
    body: SingleOnlineRequest,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    acc = await db.scalar(select(Account).where(Account.id == account_id, Account.tenant_id == ctx.tenant_id))
    if acc is None:
        raise HTTPException(status_code=404, detail="账号不存在")
    try:
        if body.online:
            res = await telegram_pool.connect_account_real(db, ctx.tenant_id, acc)
            return {
                "ok": True,
                "account_id": acc.id,
                "phone": acc.phone,
                "status": "online",
                "live_connected": True,
                "joined_group_count": int(res.get("joined_group_count", acc.joined_group_count or 0)),
                "sync": res.get("sync"),
                "message": res.get("message") or "已上线",
            }
        res = await telegram_pool.disconnect_account_real(db, ctx.tenant_id, acc)
        return {
            "ok": True,
            "account_id": acc.id,
            "phone": acc.phone,
            "status": "offline",
            "live_connected": False,
            "joined_group_count": int(acc.joined_group_count or 0),
            "message": res.get("message") or "已下线",
        }
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/accounts/{account_id}/toggle")
async def toggle_account(
    account_id: str,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    acc = await db.scalar(select(Account).where(Account.id == account_id, Account.tenant_id == ctx.tenant_id))
    if acc is None:
        raise HTTPException(status_code=404, detail="账号不存在")
    if acc.status == "online" and telegram_pool.get_live_client(ctx.tenant_id, acc.id) is not None:
        return await telegram_pool.disconnect_account_real(db, ctx.tenant_id, acc)
    try:
        return await telegram_pool.connect_account_real(db, ctx.tenant_id, acc)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


class AccountAddContactRequest(BaseModel):
    target: str = Field(min_length=1, max_length=160)
    first_name: str = Field(default="", max_length=64)
    last_name: str = Field(default="", max_length=64)


class AccountJoinTargetRequest(BaseModel):
    target: str = Field(min_length=1, max_length=255)


@router.post("/accounts/{account_id}/add-contact")
async def account_add_contact(
    account_id: str,
    body: AccountAddContactRequest,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    acc = await db.scalar(select(Account).where(Account.id == account_id, Account.tenant_id == ctx.tenant_id))
    if acc is None:
        raise HTTPException(status_code=404, detail="账号不存在")
    try:
        res = await telegram_pool.add_contact_real(
            db, ctx.tenant_id, acc, body.target, first_name=body.first_name, last_name=body.last_name
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    db.add(
        EventLog(
            tenant_id=ctx.tenant_id,
            level="info",
            event_type="ACCOUNT_ADD_CONTACT",
            message=f"账号 {acc.handle or acc.phone} 添加联系人「{body.target}」：{res.get('message', '')}",
        )
    )
    await db.commit()
    await realtime_hub.broadcast(ctx.tenant_id, "account_updated", {"account_id": acc.id})
    return res


@router.post("/accounts/{account_id}/join-target")
async def account_join_target(
    account_id: str,
    body: AccountJoinTargetRequest,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    acc = await db.scalar(select(Account).where(Account.id == account_id, Account.tenant_id == ctx.tenant_id))
    if acc is None:
        raise HTTPException(status_code=404, detail="账号不存在")
    try:
        res = await telegram_pool.join_group_or_channel_real(db, ctx.tenant_id, acc, body.target)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    db.add(
        EventLog(
            tenant_id=ctx.tenant_id,
            level="info",
            event_type="ACCOUNT_JOIN_TARGET",
            message=f"账号 {acc.handle or acc.phone} 加入/订阅「{body.target}」：{res.get('message', '')}",
        )
    )
    await db.commit()
    await realtime_hub.broadcast(ctx.tenant_id, "account_updated", {"account_id": acc.id})
    return res


class AccountPatchRequest(BaseModel):
    display_name: str | None = None
    group_id: str | None = None
    group_name: str | None = None
    proxy_id: str | None = None
    proxy_node_key: str | None = None
    api_profile_id: str | None = None
    api_id: int | None = None
    api_hash: str | None = None
    message_notifications_enabled: bool | None = None


@router.patch("/accounts/{account_id}")
async def patch_account(
    account_id: str,
    body: AccountPatchRequest,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    acc = await db.scalar(select(Account).where(Account.id == account_id, Account.tenant_id == ctx.tenant_id))
    if acc is None:
        raise HTTPException(status_code=404, detail="账号不存在")
    if body.display_name is not None:
        acc.display_name = body.display_name.strip() or acc.display_name
    if body.group_id is not None:
        if body.group_id:
            grp = await db.scalar(select(AccountGroup).where(AccountGroup.id == body.group_id, AccountGroup.tenant_id == ctx.tenant_id))
            if grp is not None:
                acc.group_id = grp.id
                acc.group_name = grp.name
        else:
            acc.group_id = None
            acc.group_name = body.group_name.strip() if body.group_name else "默认分组"
    elif body.group_name is not None:
        acc.group_name = body.group_name.strip() or acc.group_name
    if body.proxy_id is not None:
        clean_pid = body.proxy_id.strip() if isinstance(body.proxy_id, str) else ""
        if clean_pid:
            p_chk = await db.scalar(
                select(ProxyServer).where(
                    ProxyServer.id == clean_pid,
                    visible_proxy_clause(ctx.tenant_id),
                    ProxyServer.enabled.is_(True),
                )
            )
            if p_chk is None:
                raise HTTPException(status_code=404, detail="所选代理或节点不存在或已停用")
            acc.proxy_id = p_chk.id
        else:
            acc.proxy_id = None
            acc.proxy_node_key = ""
    if body.proxy_node_key is not None:
        acc.proxy_node_key = body.proxy_node_key.strip()
    if body.api_profile_id is not None and body.api_profile_id.strip():
        prof = await db.scalar(
            select(ApiProfile).where(
                ApiProfile.id == body.api_profile_id.strip(),
                or_(ApiProfile.tenant_id == ctx.tenant_id, ApiProfile.is_system.is_(True)),
            )
        )
        if prof is not None:
            acc.api_id = int(prof.api_id)
            acc.api_hash = prof.api_hash
    else:
        if body.api_id is not None and body.api_id > 0:
            acc.api_id = int(body.api_id)
        if body.api_hash is not None and body.api_hash.strip():
            raw_h = body.api_hash.strip()
            if "•" in raw_h or "*" in raw_h:
                # Masked system hash submitted back from editor -> resolve real hash by api_id
                matched = await db.scalar(
                    select(ApiProfile)
                    .where(
                        ApiProfile.api_id == int(acc.api_id),
                        or_(ApiProfile.tenant_id == ctx.tenant_id, ApiProfile.is_system.is_(True)),
                    )
                    .order_by(ApiProfile.is_system.desc())
                )
                if matched is not None:
                    acc.api_hash = matched.api_hash
            else:
                acc.api_hash = raw_h[:120]
    if body.message_notifications_enabled is not None:
        acc.message_notifications_enabled = bool(body.message_notifications_enabled)
    await db.commit()
    return {
        "ok": True,
        "id": acc.id,
        "display_name": acc.display_name,
        "proxy_id": acc.proxy_id,
        "proxy_node_key": acc.proxy_node_key,
        "group_name": acc.group_name,
        "message_notifications_enabled": acc.message_notifications_enabled,
    }


class ToggleNotificationsRequest(BaseModel):
    enabled: bool


class SingleTwoStepRequest(BaseModel):
    password: str = Field(min_length=1, max_length=128)
    current_password: str = Field(default="", max_length=128)


class SingleProfileUpdateRequest(BaseModel):
    first_name: str | None = None
    last_name: str | None = None
    bio: str | None = None
    username: str | None = None
    avatar_file_id: str | None = None


class PersonaUpdateRequest(BaseModel):
    persona: dict[str, Any]


@router.post("/accounts/{account_id}/message-notifications")
async def set_account_message_notifications(
    account_id: str,
    body: ToggleNotificationsRequest,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    acc = await db.scalar(select(Account).where(Account.id == account_id, Account.tenant_id == ctx.tenant_id))
    if acc is None:
        raise HTTPException(status_code=404, detail="账号不存在")
    acc.message_notifications_enabled = bool(body.enabled)
    await db.commit()
    return {"ok": True, "id": acc.id, "message_notifications_enabled": acc.message_notifications_enabled}


@router.post("/accounts/{account_id}/validate")
async def validate_single_account(
    account_id: str,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    acc = await db.scalar(select(Account).where(Account.id == account_id, Account.tenant_id == ctx.tenant_id))
    if acc is None:
        raise HTTPException(status_code=404, detail="账号不存在")
    res = await telegram_pool.validate_account_real(db, ctx.tenant_id, acc)
    await db.commit()
    return res


@router.post("/accounts/{account_id}/harden-session")
async def harden_single_account_session(
    account_id: str,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    acc = await db.scalar(select(Account).where(Account.id == account_id, Account.tenant_id == ctx.tenant_id))
    if acc is None:
        raise HTTPException(status_code=404, detail="账号不存在")
    res = await telegram_pool.harden_account_session_real(db, ctx.tenant_id, acc)
    db.add(
        EventLog(
            tenant_id=ctx.tenant_id,
            level="info" if res["ok"] else "warn",
            event_type="HARDEN_SESSION",
            message=f"账号 {acc.phone} Session 加固：{res['message']}",
        )
    )
    await db.commit()
    return res


@router.post("/accounts/{account_id}/two-step-password")
async def set_single_account_2fa(
    account_id: str,
    body: SingleTwoStepRequest,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    acc = await db.scalar(select(Account).where(Account.id == account_id, Account.tenant_id == ctx.tenant_id))
    if acc is None:
        raise HTTPException(status_code=404, detail="账号不存在")
    res = await telegram_pool.set_account_2fa_real(db, ctx.tenant_id, acc, body.password, body.current_password)
    await db.commit()
    if not res["ok"]:
        raise HTTPException(status_code=400, detail=res["message"])
    return res


@router.get("/accounts/{account_id}/joined-groups")
async def list_account_joined_groups(
    account_id: str,
    ctx: Annotated[AuthContext, Depends(get_current_ctx)],
    db: Annotated[AsyncSession, Depends(get_db)],
    q: str | None = Query(default=None),
) -> dict:
    acc = await db.scalar(select(Account).where(Account.id == account_id, Account.tenant_id == ctx.tenant_id))
    if acc is None:
        raise HTTPException(status_code=404, detail="账号不存在")
    stmt = select(AccountJoinedGroup).where(
        AccountJoinedGroup.tenant_id == ctx.tenant_id,
        AccountJoinedGroup.account_id == acc.id,
    )
    if q and q.strip():
        pat = f"%{q.strip()}%"
        stmt = stmt.where(AccountJoinedGroup.title.ilike(pat) | AccountJoinedGroup.link.ilike(pat))
    rows = (await db.scalars(stmt.order_by(AccountJoinedGroup.member_count.desc()).limit(300))).all()
    return {
        "account_id": acc.id,
        "phone": acc.phone,
        "total": len(rows),
        "joined_group_count": acc.joined_group_count,
        "items": [
            {
                "id": r.id,
                "tg_chat_id": r.tg_chat_id,
                "title": r.title,
                "link": r.link,
                "member_count": r.member_count,
                "permission": r.permission,
                "synced_at": r.synced_at.isoformat(),
            }
            for r in rows
        ],
    }


@router.get("/accounts/{account_id}/login-devices")
async def get_account_login_devices(
    account_id: str,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    acc = await db.scalar(select(Account).where(Account.id == account_id, Account.tenant_id == ctx.tenant_id))
    if acc is None:
        raise HTTPException(status_code=404, detail="账号不存在")
    try:
        return await telegram_pool.fetch_login_devices_real(db, ctx.tenant_id, acc)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/accounts/{account_id}/login-devices/{auth_hash}/terminate")
async def terminate_account_login_device(
    account_id: str,
    auth_hash: str,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    acc = await db.scalar(select(Account).where(Account.id == account_id, Account.tenant_id == ctx.tenant_id))
    if acc is None:
        raise HTTPException(status_code=404, detail="账号不存在")
    try:
        return await telegram_pool.terminate_login_device_real(db, ctx.tenant_id, acc, auth_hash)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/accounts/{account_id}/profile")
async def get_single_account_profile(
    account_id: str,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    acc = await db.scalar(select(Account).where(Account.id == account_id, Account.tenant_id == ctx.tenant_id))
    if acc is None:
        raise HTTPException(status_code=404, detail="账号不存在")
    try:
        return await telegram_pool.fetch_account_profile_real(db, ctx.tenant_id, acc)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.put("/accounts/{account_id}/profile")
async def update_single_account_profile(
    account_id: str,
    body: SingleProfileUpdateRequest,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    acc = await db.scalar(select(Account).where(Account.id == account_id, Account.tenant_id == ctx.tenant_id))
    if acc is None:
        raise HTTPException(status_code=404, detail="账号不存在")
    avatar_path: str | None = None
    if body.avatar_file_id:
        rec = await db.scalar(
            select(UploadedFile).where(UploadedFile.id == body.avatar_file_id, UploadedFile.tenant_id == ctx.tenant_id)
        )
        if rec and not rec.is_encrypted and not rec.storage_key.startswith(("pg://", "inline://")):
            p = (UPLOAD_ROOT / rec.storage_key).resolve()
            if p.is_file():
                avatar_path = str(p)
    res = await telegram_pool.update_account_profile_real(
        db,
        ctx.tenant_id,
        acc,
        first_name=body.first_name,
        last_name=body.last_name,
        bio=body.bio,
        username=body.username,
        avatar_path=avatar_path,
    )
    await db.commit()
    if not res["ok"]:
        raise HTTPException(status_code=400, detail=res["message"])
    return res


@router.get("/accounts/{account_id}/persona")
async def get_account_persona(
    account_id: str,
    ctx: Annotated[AuthContext, Depends(get_current_ctx)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    acc = await db.scalar(select(Account).where(Account.id == account_id, Account.tenant_id == ctx.tenant_id))
    if acc is None:
        raise HTTPException(status_code=404, detail="账号不存在")
    return {"account_id": acc.id, "phone": acc.phone, "display_name": acc.display_name, "persona": acc.ai_persona or {}}


@router.put("/accounts/{account_id}/persona")
async def save_account_persona(
    account_id: str,
    body: PersonaUpdateRequest,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    acc = await db.scalar(select(Account).where(Account.id == account_id, Account.tenant_id == ctx.tenant_id))
    if acc is None:
        raise HTTPException(status_code=404, detail="账号不存在")
    acc.ai_persona = body.persona
    db.add(
        EventLog(
            tenant_id=ctx.tenant_id,
            level="info",
            event_type="PERSONA_SAVED",
            message=f"已保存账号 {acc.display_name}（{acc.phone}）的群组互动人设",
        )
    )
    await db.commit()
    return {"ok": True, "account_id": acc.id, "persona": acc.ai_persona}


@router.post("/accounts/{account_id}/sync")
async def sync_account(
    account_id: str,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    acc = await db.scalar(select(Account).where(Account.id == account_id, Account.tenant_id == ctx.tenant_id))
    if acc is None:
        raise HTTPException(status_code=404, detail="账号不存在")
    try:
        res = await telegram_pool.sync_account_dialogs(db, ctx.tenant_id, acc)
        await realtime_hub.broadcast(ctx.tenant_id, "account_updated", {"account_id": acc.id})
        return res
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.delete("/accounts/{account_id}")
async def delete_account(
    account_id: str,
    ctx: Annotated[AuthContext, Depends(require_permission("accounts.delete"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    acc = await db.scalar(select(Account).where(Account.id == account_id, Account.tenant_id == ctx.tenant_id))
    if acc is None:
        raise HTTPException(status_code=404, detail="账号不存在")
    await telegram_pool.disconnect_account_real(db, ctx.tenant_id, acc)
    await db.delete(acc)
    await db.commit()
    return {"ok": True}


# =============================================================================
# ACCOUNT GROUPS CRUD (CREATE / RENAME / RISK POLICY / DEFAULT PROXY / DELETE)
# =============================================================================
class AccountGroupRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=500)
    risk_policy: str = Field(default="standard", max_length=32)
    default_proxy_id: str | None = None


@router.get("/account-groups")
async def list_account_groups(
    ctx: Annotated[AuthContext, Depends(get_current_ctx)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    groups = (
        await db.scalars(
            select(AccountGroup).where(AccountGroup.tenant_id == ctx.tenant_id).order_by(AccountGroup.created_at.asc())
        )
    ).all()
    proxies = (await db.scalars(select(ProxyServer).where(visible_proxy_clause(ctx.tenant_id)))).all()
    api_profiles_all = (
        await db.scalars(
            select(ApiProfile)
            .where(or_(ApiProfile.tenant_id == ctx.tenant_id, ApiProfile.is_system.is_(True)))
            .order_by(ApiProfile.is_system.asc(), ApiProfile.sort_order.asc())
        )
    ).all()
    api_name_by_id: dict[int, str] = {}
    sys_api_ids: set[int] = set()
    sys_api_hashes: set[str] = set()
    for ap in api_profiles_all:
        api_name_by_id.setdefault(int(ap.api_id), ap.name)
        if ap.is_system:
            sys_api_ids.add(int(ap.api_id))
            if ap.api_hash:
                sys_api_hashes.add(ap.api_hash)
    proxy_name_map = {p.id: (f"系统 · {p.short_name or p.name}" if p.is_system else (p.short_name or p.name)) for p in proxies}
    accs = (await db.scalars(select(Account).where(Account.tenant_id == ctx.tenant_id))).all()
    cnt_map: dict[str, int] = {}
    online_map: dict[str, int] = {}
    for a in accs:
        gn = str(a.group_name or "默认分组")
        cnt_map[gn] = cnt_map.get(gn, 0) + 1
        if telegram_pool.get_live_client(ctx.tenant_id, a.id) is not None:
            online_map[gn] = online_map.get(gn, 0) + 1
    known_names = {g.name for g in groups}
    unassigned_count = sum(c for gn, c in cnt_map.items() if gn not in known_names)
    return {
        "unassigned_count": unassigned_count,
        "items": [
            {
                "id": g.id,
                "name": g.name,
                "description": g.description,
                "risk_policy": g.risk_policy,
                "default_proxy_id": g.default_proxy_id,
                "default_proxy_name": proxy_name_map.get(g.default_proxy_id or "", ""),
                "account_count": cnt_map.get(g.name, 0),
                "online_count": online_map.get(g.name, 0),
                "created_at": g.created_at.isoformat(),
            }
            for g in groups
        ],
    }


@router.post("/account-groups", status_code=status.HTTP_201_CREATED)
async def create_account_group(
    body: AccountGroupRequest,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    clean_name = body.name.strip()
    dup = await db.scalar(
        select(AccountGroup).where(AccountGroup.tenant_id == ctx.tenant_id, AccountGroup.name == clean_name)
    )
    if dup is not None:
        raise HTTPException(status_code=409, detail=f"分组「{clean_name}」已存在")
    grp = AccountGroup(
        tenant_id=ctx.tenant_id,
        name=clean_name,
        description=body.description.strip(),
        risk_policy=body.risk_policy.strip() or "standard",
        default_proxy_id=body.default_proxy_id or None,
    )
    db.add(grp)
    db.add(EventLog(tenant_id=ctx.tenant_id, level="info", event_type="GROUP_CREATED", message=f"新建账号分组「{clean_name}」"))
    await db.commit()
    return {
        "id": grp.id,
        "name": grp.name,
        "description": grp.description,
        "risk_policy": grp.risk_policy,
        "default_proxy_id": grp.default_proxy_id,
        "account_count": 0,
    }


@router.patch("/account-groups/{group_id}")
async def update_account_group(
    group_id: str,
    body: AccountGroupRequest,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    grp = await db.scalar(select(AccountGroup).where(AccountGroup.id == group_id, AccountGroup.tenant_id == ctx.tenant_id))
    if grp is None:
        raise HTTPException(status_code=404, detail="分组不存在")
    old_name = grp.name
    new_name = body.name.strip()
    if new_name != old_name:
        dup = await db.scalar(
            select(AccountGroup).where(AccountGroup.tenant_id == ctx.tenant_id, AccountGroup.name == new_name)
        )
        if dup is not None:
            raise HTTPException(status_code=409, detail=f"分组「{new_name}」已存在")
        accs = (
            await db.scalars(
                select(Account).where(
                    Account.tenant_id == ctx.tenant_id,
                    (Account.group_id == grp.id) | (Account.group_name == old_name),
                )
            )
        ).all()
        for a in accs:
            a.group_id = grp.id
            a.group_name = new_name
    grp.name = new_name
    grp.description = body.description.strip()
    grp.risk_policy = body.risk_policy.strip() or grp.risk_policy
    grp.default_proxy_id = body.default_proxy_id or None
    await db.commit()
    return {
        "id": grp.id,
        "name": grp.name,
        "description": grp.description,
        "risk_policy": grp.risk_policy,
        "default_proxy_id": grp.default_proxy_id,
    }


@router.delete("/account-groups/{group_id}")
async def delete_account_group(
    group_id: str,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    grp = await db.scalar(select(AccountGroup).where(AccountGroup.id == group_id, AccountGroup.tenant_id == ctx.tenant_id))
    if grp is None:
        raise HTTPException(status_code=404, detail="分组不存在")
    # Safely relocate accounts in this group to 默认分组 instead of deleting them
    accs = (
        await db.scalars(
            select(Account).where(
                Account.tenant_id == ctx.tenant_id,
                (Account.group_id == grp.id) | (Account.group_name == grp.name),
            )
        )
    ).all()
    for a in accs:
        a.group_id = None
        a.group_name = "默认分组"
    await db.delete(grp)
    db.add(
        EventLog(
            tenant_id=ctx.tenant_id,
            level="info",
            event_type="GROUP_DELETED",
            message=f"删除分组「{grp.name}」，原组内 {len(accs)} 个账号已移至「默认分组」",
        )
    )
    await db.commit()
    return {"ok": True, "moved_accounts": len(accs)}


# =============================================================================
# BATCH ACCOUNT OPERATIONS (FULL PARITY WITH DESKTOP 9 BATCH ACTIONS + MOVE GROUP)
# =============================================================================
class BulkAccountIdsRequest(BaseModel):
    account_ids: list[str] = Field(min_length=1, max_length=500)


class BulkMoveGroupRequest(BaseModel):
    account_ids: list[str] = Field(min_length=1, max_length=500)
    group_id: str | None = None
    group_name: str = Field(default="默认分组", max_length=120)


class BulkAssignProxyRequest(BaseModel):
    account_ids: list[str] = Field(min_length=1, max_length=500)
    source_type: str = Field(pattern="^(manual|subscription)$")
    subscription_id: str | None = None


class BulkOnlineRequest(BaseModel):
    account_ids: list[str] = Field(min_length=1, max_length=500)
    online: bool = True
    concurrency: int = Field(default=5, ge=1, le=10)


class BulkTwoStepPasswordRequest(BaseModel):
    account_ids: list[str] = Field(min_length=1, max_length=500)
    password: str = Field(min_length=1, max_length=128)
    current_password: str = Field(default="", max_length=128)


class BulkProfileRequest(BaseModel):
    account_ids: list[str] = Field(min_length=1, max_length=500)
    first_names: list[str] = Field(default_factory=list)
    last_name: str | None = None
    bio: str | None = None
    username_prefix: str = Field(default="", max_length=32)
    avatar_file_ids: list[str] = Field(default_factory=list)


async def _load_tenant_accounts(db: AsyncSession, tenant_id: str, account_ids: list[str]) -> list[Account]:
    if not account_ids:
        return []
    return list(
        (
            await db.scalars(
                select(Account).where(Account.tenant_id == tenant_id, Account.id.in_(account_ids))
            )
        ).all()
    )


@router.post("/accounts/bulk-delete")
async def bulk_delete_accounts(
    body: BulkAccountIdsRequest,
    ctx: Annotated[AuthContext, Depends(require_permission("accounts.delete"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    accs = await _load_tenant_accounts(db, ctx.tenant_id, body.account_ids)
    for a in accs:
        await telegram_pool.disconnect_account_real(db, ctx.tenant_id, a)
        await db.delete(a)
    db.add(EventLog(tenant_id=ctx.tenant_id, level="warn", event_type="BULK_DELETE_ACCOUNTS", message=f"批量删除 {len(accs)} 个账号"))
    await db.commit()
    await realtime_hub.broadcast(ctx.tenant_id, "account_updated", {"action": "bulk_delete"})
    return {"ok": True, "deleted": len(accs)}


@router.post("/accounts/bulk-move-group")
async def bulk_move_accounts_group(
    body: BulkMoveGroupRequest,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    target_gid: str | None = None
    target_name = body.group_name.strip() or "默认分组"
    if body.group_id:
        grp = await db.scalar(select(AccountGroup).where(AccountGroup.id == body.group_id, AccountGroup.tenant_id == ctx.tenant_id))
        if grp is None:
            raise HTTPException(status_code=404, detail="目标分组不存在")
        target_gid = grp.id
        target_name = grp.name
    accs = await _load_tenant_accounts(db, ctx.tenant_id, body.account_ids)
    for a in accs:
        a.group_id = target_gid
        a.group_name = target_name
    db.add(EventLog(tenant_id=ctx.tenant_id, level="info", event_type="BULK_MOVE_GROUP", message=f"批量将 {len(accs)} 个账号移至分组「{target_name}」"))
    await db.commit()
    return {"ok": True, "moved": len(accs), "group_name": target_name}


@router.post("/accounts/bulk-assign-proxy")
async def bulk_assign_accounts_proxy(
    body: BulkAssignProxyRequest,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    """Smart least-loaded proxy assignment across manual proxies OR distinct subscription nodes/ports."""
    accs = await _load_tenant_accounts(db, ctx.tenant_id, body.account_ids)
    if not accs:
        raise HTTPException(status_code=404, detail="未找到选中的账号")

    proxies = (
        await db.scalars(
            select(ProxyServer)
            .where(visible_proxy_clause(ctx.tenant_id), ProxyServer.enabled.is_(True))
            .order_by(ProxyServer.is_system.desc(), ProxyServer.created_at.asc())
        )
    ).all()

    # Count current load excluding the accounts being reassigned
    reassign_set = {a.id for a in accs}
    all_accs = (await db.scalars(select(Account).where(Account.tenant_id == ctx.tenant_id))).all()
    load_map: dict[tuple[str, str], int] = {}
    for a in all_accs:
        if a.id in reassign_set or not a.proxy_id:
            continue
        k = (a.proxy_id, a.proxy_node_key or "")
        load_map[k] = load_map.get(k, 0) + 1

    candidates: list[tuple[str, str, str]] = []  # (proxy_id, node_key, display_label)
    if body.source_type == "manual":
        manuals = [p for p in proxies if p.proxy_type != "订阅"]
        valid_manuals = [p for p in manuals if p.is_valid] or manuals
        for p in valid_manuals:
            candidates.append((p.id, "", f"{p.name} ({p.endpoint})"))
        if not candidates:
            raise HTTPException(status_code=400, detail="当前没有可用的手工代理，请先在「代理与节点」添加 SOCKS5/HTTP 代理")
    else:
        subs = [p for p in proxies if p.proxy_type == "订阅" and (not body.subscription_id or p.id == body.subscription_id)]
        healthy_nodes: list[tuple[str, str, str]] = []
        fallback_nodes: list[tuple[str, str, str]] = []
        for p in subs:
            for n in p.subscription_nodes or []:
                if not isinstance(n, dict) or not (n.get("node_key") or n.get("server")):
                    continue
                nk = str(n.get("node_key") or "")
                rid = str(n.get("route_id") or make_route_id(ctx.tenant_id, p.id, nk))
                lbl = f"{p.short_name}/{n.get('name', '')} [{rid}]"
                if n.get("ok"):
                    healthy_nodes.append((p.id, nk, lbl))
                else:
                    fallback_nodes.append((p.id, nk, lbl))
        candidates = healthy_nodes or fallback_nodes
        if not candidates:
            raise HTTPException(status_code=400, detail="当前没有可用的机场订阅节点，请先在「代理与节点」添加并刷新订阅")

    # Greedy least-loaded distribution so every account gets distinct IP/port wherever possible
    assigned = 0
    for a in accs:
        candidates.sort(key=lambda item: load_map.get((item[0], item[1]), 0))
        pid, nk, _ = candidates[0]
        a.proxy_id = pid
        a.proxy_node_key = nk
        load_map[(pid, nk)] = load_map.get((pid, nk), 0) + 1
        assigned += 1

    label = "手工代理" if body.source_type == "manual" else "机场订阅独立节点"
    db.add(
        EventLog(
            tenant_id=ctx.tenant_id,
            level="info",
            event_type="BULK_SMART_ASSIGN_PROXY",
            message=f"智能分配{label}完成：为 {assigned} 个账号均衡分配到 {len(candidates)} 个可用节点/线路",
        )
    )
    await db.commit()
    await realtime_hub.broadcast(ctx.tenant_id, "account_updated", {"action": "smart_assign_proxy"})
    return {"ok": True, "assigned": assigned, "pool_size": len(candidates), "source_type": body.source_type}


@router.post("/accounts/bulk-online")
async def bulk_set_accounts_online(
    body: BulkOnlineRequest,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    accs = await _load_tenant_accounts(db, ctx.tenant_id, body.account_ids)
    # Preserve requested order where possible
    acc_by_id = {a.id: a for a in accs}
    ordered_ids = [aid for aid in body.account_ids if aid in acc_by_id]
    conc = max(1, min(int(body.concurrency or 5), 10, max(1, len(ordered_ids))))
    sem = asyncio.Semaphore(conc)

    async def _worker(aid: str) -> dict[str, Any]:
        async with sem:
            async with saas_db.SessionLocal() as wdb:
                await saas_db.set_tenant_context(wdb, ctx.tenant_id)
                a = await wdb.scalar(select(Account).where(Account.id == aid, Account.tenant_id == ctx.tenant_id))
                if a is None:
                    return {"account_id": aid, "phone": "", "ok": False, "message": "账号不存在"}
                try:
                    if body.online:
                        await telegram_pool.connect_account_real(wdb, ctx.tenant_id, a)
                    else:
                        await telegram_pool.disconnect_account_real(wdb, ctx.tenant_id, a)
                    return {"account_id": a.id, "phone": a.phone, "ok": True, "message": "已上线" if body.online else "已下线"}
                except Exception as exc:
                    return {"account_id": a.id, "phone": a.phone, "ok": False, "message": str(exc)[:140]}

    results: list[dict[str, Any]] = list(await asyncio.gather(*(_worker(aid) for aid in ordered_ids)))
    succeeded = sum(1 for r in results if r.get("ok"))
    failed = len(results) - succeeded
    return {"ok": True, "online": body.online, "concurrency": conc, "succeeded": succeeded, "failed": failed, "results": results}


@router.post("/accounts/bulk-validate")
async def bulk_validate_accounts(
    body: BulkAccountIdsRequest,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    accs = await _load_tenant_accounts(db, ctx.tenant_id, body.account_ids)
    acc_by_id = {a.id: a for a in accs}
    ordered_ids = [aid for aid in body.account_ids if aid in acc_by_id]
    conc = max(1, min(5, max(1, len(ordered_ids))))
    sem = asyncio.Semaphore(conc)

    async def _worker(aid: str) -> dict[str, Any]:
        async with sem:
            async with saas_db.SessionLocal() as wdb:
                await saas_db.set_tenant_context(wdb, ctx.tenant_id)
                a = await wdb.scalar(select(Account).where(Account.id == aid, Account.tenant_id == ctx.tenant_id))
                if a is None:
                    return {"account_id": aid, "phone": "", "ok": False, "message": "账号不存在"}
                res = await telegram_pool.validate_account_real(wdb, ctx.tenant_id, a)
                await wdb.commit()
                return res

    results: list[dict[str, Any]] = list(await asyncio.gather(*(_worker(aid) for aid in ordered_ids)))
    succeeded = sum(1 for r in results if r.get("ok"))
    failed = len(results) - succeeded
    db.add(
        EventLog(
            tenant_id=ctx.tenant_id,
            level="info" if failed == 0 else "warn",
            event_type="BULK_VALIDATE_ACCOUNTS",
            message=f"批量验证完成（并发 {conc}）：{succeeded} 个有效，{failed} 个异常/失效",
        )
    )
    await db.commit()
    await realtime_hub.broadcast(ctx.tenant_id, "account_updated", {"action": "bulk_validate"})
    return {"ok": True, "concurrency": conc, "succeeded": succeeded, "failed": failed, "results": results}


@router.post("/accounts/bulk-sync-groups")
async def bulk_sync_accounts_groups(
    body: BulkAccountIdsRequest,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    """Batch-sync real joined Telegram group assets for selected accounts (auto-connects briefly if offline)."""
    accs = await _load_tenant_accounts(db, ctx.tenant_id, body.account_ids)
    results: list[dict[str, Any]] = []
    succeeded = 0
    failed = 0
    total_groups = 0
    for a in accs:
        try:
            r = await telegram_pool.sync_account_dialogs(
                db, ctx.tenant_id, a, max_groups=200, max_chats=0, allow_temp_connect=True, sync_chats=False
            )
            succeeded += 1
            jg_cnt = int(r.get("joined_group_count") or 0)
            new_cnt = int(r.get("groups_synced") or 0)
            total_groups += jg_cnt
            results.append(
                {
                    "account_id": a.id,
                    "phone": a.phone,
                    "ok": True,
                    "message": f"共 {jg_cnt} 个已加群（全局群库新增 {new_cnt} 个）",
                }
            )
        except Exception as exc:
            failed += 1
            results.append({"account_id": a.id, "phone": a.phone, "ok": False, "message": str(exc)[:140]})
    db.add(
        EventLog(
            tenant_id=ctx.tenant_id,
            level="info" if failed == 0 else "warn",
            event_type="BULK_SYNC_GROUPS",
            message=f"批量同步群资产完成：{succeeded} 成功（合计 {total_groups} 个已加群），{failed} 失败",
        )
    )
    await db.commit()
    await realtime_hub.broadcast(ctx.tenant_id, "account_updated", {"action": "bulk_sync_groups"})
    return {"ok": True, "succeeded": succeeded, "failed": failed, "total_groups": total_groups, "results": results}


@router.post("/accounts/bulk-two-step-password")
async def bulk_set_accounts_2fa(
    body: BulkTwoStepPasswordRequest,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    accs = await _load_tenant_accounts(db, ctx.tenant_id, body.account_ids)
    results: list[dict[str, Any]] = []
    succeeded = 0
    failed = 0
    for a in accs:
        r = await telegram_pool.set_account_2fa_real(db, ctx.tenant_id, a, body.password, body.current_password)
        results.append(r)
        if r["ok"]:
            succeeded += 1
        else:
            failed += 1
    db.add(
        EventLog(
            tenant_id=ctx.tenant_id,
            level="info" if failed == 0 else "warn",
            event_type="BULK_SET_2FA",
            message=f"批量设置二级密码：{succeeded} 成功，{failed} 失败",
        )
    )
    await db.commit()
    return {"ok": True, "succeeded": succeeded, "failed": failed, "results": results}


@router.post("/accounts/bulk-harden-session")
async def bulk_harden_accounts_session(
    body: BulkAccountIdsRequest,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    accs = await _load_tenant_accounts(db, ctx.tenant_id, body.account_ids)
    results: list[dict[str, Any]] = []
    succeeded = 0
    failed = 0
    total_terminated = 0
    for a in accs:
        r = await telegram_pool.harden_account_session_real(db, ctx.tenant_id, a)
        results.append(r)
        if r["ok"]:
            succeeded += 1
            total_terminated += int(r.get("terminated") or 0)
        else:
            failed += 1
    db.add(
        EventLog(
            tenant_id=ctx.tenant_id,
            level="info" if failed == 0 else "warn",
            event_type="BULK_HARDEN_SESSION",
            message=f"批量加固 Session：{succeeded} 成功（共踢出 {total_terminated} 台其他设备），{failed} 失败",
        )
    )
    await db.commit()
    return {"ok": True, "succeeded": succeeded, "failed": failed, "terminated_total": total_terminated, "results": results}


@router.post("/accounts/bulk-profile")
async def bulk_update_accounts_profile(
    body: BulkProfileRequest,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    accs = await _load_tenant_accounts(db, ctx.tenant_id, body.account_ids)
    avatar_paths: list[str] = []
    for fid in body.avatar_file_ids:
        rec = await db.scalar(select(UploadedFile).where(UploadedFile.id == fid, UploadedFile.tenant_id == ctx.tenant_id))
        if rec and not rec.is_encrypted and not rec.storage_key.startswith(("pg://", "inline://")):
            p = (UPLOAD_ROOT / rec.storage_key).resolve()
            if p.is_file():
                avatar_paths.append(str(p))

    results: list[dict[str, Any]] = []
    succeeded = 0
    failed = 0
    for idx, a in enumerate(accs):
        fn = body.first_names[idx % len(body.first_names)].strip() if body.first_names else None
        uname = f"{body.username_prefix.strip()}_{secrets.token_hex(2)}" if body.username_prefix.strip() else None
        av = avatar_paths[idx % len(avatar_paths)] if avatar_paths else None
        r = await telegram_pool.update_account_profile_real(
            db,
            ctx.tenant_id,
            a,
            first_name=fn,
            last_name=body.last_name,
            bio=body.bio,
            username=uname,
            avatar_path=av,
        )
        results.append(r)
        if r["ok"]:
            succeeded += 1
        else:
            failed += 1
    db.add(
        EventLog(
            tenant_id=ctx.tenant_id,
            level="info" if failed == 0 else "warn",
            event_type="BULK_SET_PROFILE",
            message=f"批量设置账号资料：{succeeded} 成功，{failed} 失败（云端头像 {len(avatar_paths)} 张）",
        )
    )
    await db.commit()
    await realtime_hub.broadcast(ctx.tenant_id, "account_updated", {"action": "bulk_profile"})
    return {"ok": True, "succeeded": succeeded, "failed": failed, "results": results}


@router.delete("/knowledge/{kb_id}")
async def delete_kb(
    kb_id: str,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    rec = await db.scalar(select(KnowledgeBase).where(KnowledgeBase.id == kb_id, KnowledgeBase.tenant_id == ctx.tenant_id))
    if rec is None:
        raise HTTPException(status_code=404, detail="知识库不存在")
    await db.delete(rec)
    await db.commit()
    return {"ok": True}


# =============================================================================
# PROXIES (REAL SUBSCRIPTION PARSE + REAL MTPROTO TEST + ISOLATED SING-BOX)
# =============================================================================
class ProxyCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    proxy_type: str = Field(default="SOCKS5", max_length=32)
    endpoint: str = Field(min_length=3, max_length=512)
    username: str = Field(default="", max_length=160)
    password: str = Field(default="", max_length=160)


@router.get("/proxies")
async def list_proxies(
    ctx: Annotated[AuthContext, Depends(get_current_ctx)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    summary = await compute_proxy_summary(db, ctx.tenant_id)
    await db.commit()
    return summary


@router.post("/proxies", status_code=status.HTTP_201_CREATED)
async def create_proxy(
    body: ProxyCreateRequest,
    ctx: Annotated[AuthContext, Depends(require_permission("proxies.write"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    ptype = body.proxy_type.strip()
    if ptype == "订阅":
        max_subs, _ = await get_tenant_proxy_quotas(db, ctx.tenant_id)
        cur_subs = int(
            (
                await db.scalar(
                    select(func.count(ProxyServer.id)).where(
                        ProxyServer.tenant_id == ctx.tenant_id,
                        ProxyServer.is_system.is_(False),
                        ProxyServer.proxy_type == "订阅",
                    )
                )
            )
            or 0
        )
        if cur_subs >= max_subs:
            raise HTTPException(
                status_code=402,
                detail=f"机场订阅数已达当前套餐上限（{max_subs} 个），请删除闲置订阅或升级套餐",
            )

    rec = ProxyServer(
        tenant_id=ctx.tenant_id,
        name=body.name.strip(),
        short_name=body.name.strip()[:16],
        proxy_type=ptype,
        endpoint=body.endpoint.strip(),
        username=body.username.strip(),
        password_cipher=encrypt_secret_bytes(body.password.encode("utf-8")) if body.password else None,
        nodes_total=1,
        nodes_online=0,
        latency_ms=0,
        is_valid=True,
        last_test_result="待测速 / 待刷新",
    )
    db.add(rec)
    await db.flush()

    refresh_info: dict[str, Any] | None = None
    if rec.proxy_type == "订阅" and rec.endpoint.startswith(("http://", "https://")):
        try:
            refresh_info = await refresh_subscription_proxy(db, ctx.tenant_id, rec)
        except Exception as exc:
            rec.last_test_result = f"订阅拉取失败：{exc}"
            rec.is_valid = False

    db.add(
        EventLog(
            tenant_id=ctx.tenant_id,
            level="info",
            event_type="PROXY_ADDED",
            message=f"已添加{rec.proxy_type}代理「{rec.name}」",
        )
    )
    await db.commit()
    await realtime_hub.broadcast(ctx.tenant_id, "proxy_updated", {"proxy_id": rec.id})
    return {"id": rec.id, "name": rec.name, "refresh": refresh_info}


@router.post("/proxies/{proxy_id}/refresh")
async def refresh_proxy_sub(
    proxy_id: str,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    rec = await db.scalar(select(ProxyServer).where(ProxyServer.id == proxy_id, visible_proxy_clause(ctx.tenant_id)))
    if rec is None:
        raise HTTPException(status_code=404, detail="代理不存在")
    if rec.is_system:
        raise HTTPException(status_code=403, detail="系统自带代理/订阅由超级管理员统一维护，请在「平台管理 → 系统代理与节点」操作")
    if rec.proxy_type != "订阅":
        res = await test_single_proxy_real(rec)
        await db.commit()
        return res
    try:
        res = await refresh_subscription_proxy(db, ctx.tenant_id, rec)
        await db.commit()
        await realtime_hub.broadcast(ctx.tenant_id, "proxy_updated", {"proxy_id": rec.id})
        return res
    except Exception as exc:
        rec.last_test_result = f"订阅刷新失败：{exc}"
        rec.is_valid = False
        await db.commit()
        raise HTTPException(status_code=400, detail=str(exc))


@router.delete("/proxies/{proxy_id}")
async def delete_proxy(
    proxy_id: str,
    ctx: Annotated[AuthContext, Depends(require_permission("proxies.write"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    rec = await db.scalar(select(ProxyServer).where(ProxyServer.id == proxy_id, visible_proxy_clause(ctx.tenant_id)))
    if rec is None:
        raise HTTPException(status_code=404, detail="代理不存在")
    if rec.is_system:
        raise HTTPException(status_code=403, detail="系统自带代理/订阅受平台保护，仅超级管理员可在「平台管理」中删除")
    # Unbind accounts referencing this proxy
    bound_accs = (await db.scalars(select(Account).where(Account.tenant_id == ctx.tenant_id, Account.proxy_id == rec.id))).all()
    for a in bound_accs:
        a.proxy_id = None
    await db.delete(rec)
    await db.commit()
    await realtime_hub.broadcast(ctx.tenant_id, "proxy_updated", {"deleted": proxy_id})
    return {"ok": True}


class SingleNodeTestRequest(BaseModel):
    node_key: str = Field(min_length=1, max_length=255)


def _make_proxy_progress_emitter(tenant_id: str):
    async def _emit(payload: dict[str, Any]) -> None:
        set_tenant_test_progress(tenant_id, payload)
        await realtime_hub.broadcast(tenant_id, "proxy_test_progress", payload)

    return _emit


@router.get("/proxies/test-progress")
async def get_proxies_test_progress(
    ctx: Annotated[AuthContext, Depends(get_current_ctx)],
) -> dict:
    return {"items": get_tenant_test_progress(ctx.tenant_id)}


@router.post("/proxies/{proxy_id}/test")
async def test_single_proxy_endpoint(
    proxy_id: str,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    rt = await db.get(ProxyRuntimeState, ctx.tenant_id)
    if rt and rt.status in {"stopped", "error"}:
        raise HTTPException(status_code=409, detail="云端代理服务当前暂未就绪，请联系平台管理员处理")
    rec = await db.scalar(select(ProxyServer).where(ProxyServer.id == proxy_id, visible_proxy_clause(ctx.tenant_id)))
    if rec is None:
        raise HTTPException(status_code=404, detail="代理或订阅不存在")
    if rec.is_system:
        raise HTTPException(status_code=403, detail="系统自带代理/订阅的测速由超级管理员在「平台管理」统一执行")

    emitter = _make_proxy_progress_emitter(ctx.tenant_id)
    res = await test_single_proxy_real(rec, on_progress=emitter)
    if rt:
        rt.last_checked_at = utcnow()
    db.add(
        EventLog(
            tenant_id=ctx.tenant_id,
            level="info" if res.get("ok") else "warn",
            event_type="PROXY_SPEEDTEST",
            message=f"代理/订阅「{rec.name}」测速完成：{res.get('message', '')}",
        )
    )
    await db.commit()
    summary = await compute_proxy_summary(db, ctx.tenant_id)
    await realtime_hub.broadcast(ctx.tenant_id, "proxy_updated", {"proxy_id": rec.id, "action": "test_one"})
    return {
        "ok": bool(res.get("ok")),
        "proxy_id": rec.id,
        "name": rec.name,
        "latency_ms": int(rec.latency_ms or 0),
        "handshake_ms": int(getattr(rec, "handshake_ms", 0) or 0),
        "nodes_online": int(rec.nodes_online or 0),
        "nodes_total": int(rec.nodes_total or 0),
        "message": str(res.get("message") or ""),
        "summary": summary,
    }


@router.post("/proxies/{proxy_id}/nodes/test")
async def test_single_subscription_node_endpoint(
    proxy_id: str,
    body: SingleNodeTestRequest,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    rt = await db.get(ProxyRuntimeState, ctx.tenant_id)
    if rt and rt.status in {"stopped", "error"}:
        raise HTTPException(status_code=409, detail="云端代理服务当前暂未就绪，请联系平台管理员处理")
    rec = await db.scalar(select(ProxyServer).where(ProxyServer.id == proxy_id, visible_proxy_clause(ctx.tenant_id)))
    if rec is None:
        raise HTTPException(status_code=404, detail="订阅不存在")
    if rec.is_system:
        raise HTTPException(status_code=403, detail="系统自带订阅节点由超级管理员统一测速维护")
    if rec.proxy_type != "订阅":
        raise HTTPException(status_code=400, detail="仅机场订阅支持按单个节点测速")

    emitter = _make_proxy_progress_emitter(ctx.tenant_id)
    try:
        res = await test_single_subscription_node_real(rec, body.node_key.strip(), on_progress=emitter)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"节点测速失败：{exc}")

    if rt:
        rt.last_checked_at = utcnow()
    await db.commit()
    await realtime_hub.broadcast(ctx.tenant_id, "proxy_updated", {"proxy_id": rec.id, "node_key": body.node_key})
    return res


@router.post("/proxies/test-all")
async def test_all_proxies(
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    rt = await db.get(ProxyRuntimeState, ctx.tenant_id)
    if rt and rt.status in {"stopped", "error"}:
        raise HTTPException(status_code=409, detail="云端代理服务当前暂未就绪，请联系平台管理员处理")

    proxies = (
        await db.scalars(
            select(ProxyServer).where(
                ProxyServer.tenant_id == ctx.tenant_id,
                ProxyServer.is_system.is_(False),
                ProxyServer.enabled.is_(True),
            )
        )
    ).all()
    emitter = _make_proxy_progress_emitter(ctx.tenant_id)
    await test_proxies_concurrent(list(proxies), on_progress=emitter)
    if rt:
        rt.last_checked_at = utcnow()
    db.add(
        EventLog(
            tenant_id=ctx.tenant_id,
            level="info",
            event_type="PROXY_REAL_TEST",
            message=f"已完成 {len(proxies)} 项代理的真实 Telegram 连通性并发检测",
        )
    )
    await db.commit()
    summary = await compute_proxy_summary(db, ctx.tenant_id)
    await realtime_hub.broadcast(ctx.tenant_id, "proxy_updated", {"action": "test_all"})
    return summary


@router.post("/proxies/runtime/restart")
async def restart_proxy_runtime(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await restart_tenant_proxy_gateway(db, ctx.tenant_id)
    summary = await compute_proxy_summary(db, ctx.tenant_id)
    await realtime_hub.broadcast(ctx.tenant_id, "proxy_updated", {"action": "restart"})
    return summary


@router.post("/proxies/runtime/stop")
async def stop_proxy_runtime(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await stop_tenant_proxy_gateway(db, ctx.tenant_id)
    summary = await compute_proxy_summary(db, ctx.tenant_id)
    await realtime_hub.broadcast(ctx.tenant_id, "proxy_updated", {"action": "stop"})
    return summary


# =============================================================================
# AI PROVIDER CONFIG (REAL LLM CONNECTION PER TENANT)
# =============================================================================
class AiConfigUpdateRequest(BaseModel):
    source: str | None = Field(default=None, pattern="^(system|custom)$")
    provider: str = Field(default="deepseek", max_length=40)
    base_url: str = Field(default="", max_length=255)
    model: str = Field(default="", max_length=120)
    api_key: str | None = None
    system_prompt: str = Field(default="", max_length=4000)


@router.get("/ai/config")
async def get_ai_config(
    ctx: Annotated[AuthContext, Depends(get_current_ctx)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    cfg = await load_tenant_ai_config(db, ctx.tenant_id, include_secret=False)
    return {"config": cfg, "providers": {k: {"base_url": v[0], "model": v[1]} for k, v in PROVIDER_DEFAULTS.items()}}


@router.put("/ai/config")
async def put_ai_config(
    body: AiConfigUpdateRequest,
    ctx: Annotated[AuthContext, Depends(require_permission("ai.config"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    cfg = await save_tenant_ai_config(
        db,
        ctx.tenant_id,
        source=body.source,
        provider=body.provider,
        base_url=body.base_url,
        model=body.model,
        api_key=body.api_key,
        system_prompt=body.system_prompt,
    )
    return {"config": cfg}


@router.post("/ai/test")
async def test_ai(
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    try:
        return await test_tenant_ai_connection(db, ctx.tenant_id)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


# =============================================================================
# GROUPS / CHANNELS (TAGS, 21 RESTRICTION POLICIES, EDIT, BATCH OPS, LIVE PROBE)
# =============================================================================
VALID_POLICY_RULE_KEYS: set[str] = {
    "content.photo",
    "content.media",
    "content.video",
    "content.document",
    "content.voice",
    "content.audio",
    "content.sticker",
    "content.gif",
    "content.poll",
    "content.inline",
    "content.text",
    "content.forward",
    "content.external_link",
    "content.link_preview",
    "content.advertisement",
    "content.text_length",
    "frequency.rate",
    "account.new_member",
    "group.read_only",
    "group.paid",
    "other",
}

VALID_POLICY_ACTIONS: set[str] = {"warn", "exclude", "cooldown", "fallback"}


def _is_policy_active(p: dict[str, Any]) -> bool:
    if not isinstance(p, dict):
        return False
    if p.get("enabled") is False:
        return False
    exp = str(p.get("expires_at") or "").strip()
    if exp:
        try:
            from datetime import datetime, timezone

            dt = datetime.fromisoformat(exp.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            if dt < utcnow():
                return False
        except Exception:
            pass
    return True


def _normalize_policy_item(raw: dict[str, Any]) -> dict[str, Any]:
    import uuid as _uuid

    rk = str(raw.get("rule_key") or "other").strip()
    if rk not in VALID_POLICY_RULE_KEYS:
        rk = "other"
    act = str(raw.get("action") or "warn").strip()
    if act not in VALID_POLICY_ACTIONS:
        act = "warn"
    params = raw.get("params") if isinstance(raw.get("params"), dict) else {}
    clean_params: dict[str, Any] = {}
    for k in ("max_chars", "max_per_hour", "min_join_hours"):
        if k in params and params[k] is not None and str(params[k]).strip() != "":
            try:
                clean_params[k] = max(1, int(params[k]))
            except Exception:
                pass
    exp = str(raw.get("expires_at") or "").strip() or None
    origin = str(raw.get("origin") or "manual").strip() or "manual"
    return {
        "id": str(raw.get("id") or _uuid.uuid4()),
        "rule_key": rk,
        "action": act,
        "params": clean_params,
        "note": str(raw.get("note") or "").strip()[:400],
        "expires_at": exp,
        "origin": origin[:24],
        "enabled": raw.get("enabled") is not False,
        "created_at": str(raw.get("created_at") or utcnow().isoformat()),
    }


def _clean_tag_list(tags: list[str] | None) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for raw in tags or []:
        t = str(raw or "").strip()[:80]
        if not t or t in seen:
            continue
        seen.add(t)
        out.append(t)
    return out


def _fmt_group(g: TgResource) -> dict[str, Any]:
    policies = [p for p in (g.manual_policies or []) if isinstance(p, dict)]
    active_count = sum(1 for p in policies if _is_policy_active(p))
    return {
        "id": g.id,
        "title": g.title,
        "link": g.link,
        "kind": g.kind or "group",
        "language": g.language or "",
        "member_count": g.member_count,
        "permission": g.permission,
        "list_type": g.list_type,
        "note": g.note or "",
        "tags": list(g.tags or []),
        "manual_policies": policies,
        "active_policy_count": active_count,
        "ai_profile": g.ai_profile if isinstance(g.ai_profile, dict) else {},
        "created_at": g.created_at.isoformat() if g.created_at else "",
    }


async def _ensure_tag_catalog_entries(db: AsyncSession, tenant_id: str, tag_names: list[str], is_system: bool = False) -> None:
    clean = _clean_tag_list(tag_names)
    if not clean:
        return
    existing = set(
        (await db.scalars(select(TgResourceTag.name).where(TgResourceTag.tenant_id == tenant_id))).all()
    )
    for name in clean:
        if name not in existing:
            existing.add(name)
            db.add(
                TgResourceTag(
                    tenant_id=tenant_id,
                    name=name,
                    color="#8B5CF6" if name == "From Channels" else "#0F6CBD",
                    sort_order=-2 if name == "From Channels" else (-1 if name == "From Tasks" else 100),
                    is_system=is_system or name in {"From Channels", "From Tasks"},
                )
            )


async def _load_system_group_catalog_policy(db: AsyncSession, tenant_id: str) -> dict[str, Any]:
    catalog_setting = await db.get(PlatformSetting, "system_group_catalog")
    raw_cfg = dict(catalog_setting.value) if (catalog_setting and isinstance(catalog_setting.value, dict)) else {}
    enabled = bool(raw_cfg.get("enabled", True)) if catalog_setting else False
    allowed_plans = [str(p).strip().lower() for p in (raw_cfg.get("allowed_plans") or []) if str(p).strip()]
    try:
        free_limit = max(0, int(raw_cfg.get("free_limit") or 0))
    except Exception:
        free_limit = 0
    plan_code = await get_tenant_plan_code(db, tenant_id)
    available_for_plan = enabled and (not allowed_plans or plan_code in allowed_plans)
    return {
        "enabled": enabled,
        "available_for_plan": available_for_plan,
        "plan_code": plan_code,
        "allowed_plans": allowed_plans,
        "free_limit": free_limit,
    }


async def _get_tenant_group_or_403_if_system(db: AsyncSession, tenant_id: str, group_id: str) -> TgResource:
    grp = await db.scalar(select(TgResource).where(TgResource.id == group_id, TgResource.tenant_id == tenant_id))
    if grp is not None:
        return grp
    sys_id = await db.scalar(select(TgResource.id).where(TgResource.id == group_id, TgResource.tenant_id.is_(None)))
    if sys_id is not None:
        raise HTTPException(
            status_code=403,
            detail="系统群库由平台统一维护，不能直接修改或删除；请先复制到我的群库",
        )
    raise HTTPException(status_code=404, detail="群资源不存在")


@router.get("/groups")
async def list_groups(
    ctx: Annotated[AuthContext, Depends(get_current_ctx)],
    db: Annotated[AsyncSession, Depends(get_db)],
    source: str = Query(default="all"),
    q: str | None = Query(default=None),
    kind: str | None = Query(default=None),
    exclude_channels: bool = Query(default=False),
    permission: str | None = Query(default=None),
    tags: str | None = Query(default=None),
    untagged: bool = Query(default=False),
    has_policies: bool = Query(default=False),
    policy_mode: str | None = Query(default=None),
    min_member_count: int = Query(default=0, ge=0),
    links_only: bool = Query(default=False),
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> dict:
    eff_source = (source or "all").strip().lower()
    if eff_source not in {"all", "system", "tenant"}:
        eff_source = "all"

    # 1. Load tenant summary rows + system group catalog policy & visible system rows
    tenant_summary_rows = list(
        (
            await db.execute(
                select(
                    TgResource.id,
                    TgResource.link,
                    TgResource.kind,
                    TgResource.tags,
                    TgResource.manual_policies,
                    TgResource.permission,
                ).where(TgResource.tenant_id == ctx.tenant_id)
            )
        ).all()
    )
    tenant_link_keys = {
        nk
        for _rid, link, _kind, _tags, _policies, _permission in tenant_summary_rows
        if (nk := normalize_tg_group_key(link))
    }

    catalog_policy = await _load_system_group_catalog_policy(db, ctx.tenant_id)
    enabled = catalog_policy["enabled"]
    available_for_plan = catalog_policy["available_for_plan"]
    plan_code = catalog_policy["plan_code"]
    allowed_plans = catalog_policy["allowed_plans"]
    free_limit = catalog_policy["free_limit"]

    total_in_catalog = 0
    truncated_by_plan = False
    system_visible_rows: list[Any] = []
    if enabled:
        system_all_rows = list(
            (
                await db.execute(
                    select(
                        TgResource.id,
                        TgResource.link,
                        TgResource.kind,
                        TgResource.tags,
                        TgResource.manual_policies,
                        TgResource.permission,
                    )
                    .where(TgResource.tenant_id.is_(None))
                    .order_by(TgResource.member_count.desc(), TgResource.created_at.desc())
                )
            ).all()
        )
        total_in_catalog = len(system_all_rows)
        if available_for_plan:
            if free_limit > 0 and plan_code == "free" and len(system_all_rows) > free_limit:
                system_visible_rows = system_all_rows[:free_limit]
                truncated_by_plan = True
            else:
                system_visible_rows = system_all_rows

    system_ids = {rid for rid, _link, _kind, _tags, _policies, _permission in system_visible_rows}
    deduped_system_rows = [
        row
        for row in system_visible_rows
        if not ((nk := normalize_tg_group_key(row[1])) and nk in tenant_link_keys)
    ]

    # Global deduped counts across visible groups vs seed channels (independent of current kind/exclude_channels slice)
    global_visible_rows = [*tenant_summary_rows, *deduped_system_rows]
    groups_count = sum(1 for r in global_visible_rows if (r[2] or "group") != "channel")
    channels_count = sum(1 for r in global_visible_rows if (r[2] or "group") == "channel")

    def _match_kind(r_kind: str | None) -> bool:
        rk = (r_kind or "group").strip().lower()
        if exclude_channels or kind == "groups_only":
            return rk != "channel"
        if kind and kind in {"group", "channel", "other"}:
            return rk == kind
        return True

    t_rows_k = [r for r in tenant_summary_rows if _match_kind(r[2])]
    s_rows_k = [r for r in system_visible_rows if _match_kind(r[2])]
    ds_rows_k = [r for r in deduped_system_rows if _match_kind(r[2])]

    tenant_total = len(t_rows_k)
    system_total = len(s_rows_k)
    all_total = tenant_total + len(ds_rows_k)

    if eff_source == "tenant":
        active_summary_rows = t_rows_k
    elif eff_source == "system":
        active_summary_rows = s_rows_k
    else:
        active_summary_rows = [*t_rows_k, *ds_rows_k]

    active_allowed_ids = [r[0] for r in active_summary_rows]

    system_catalog_meta: dict[str, Any] = {
        "enabled": enabled,
        "available_for_plan": available_for_plan,
        "plan_code": plan_code,
        "allowed_plans": allowed_plans,
        "free_limit": free_limit,
        "truncated_by_plan": truncated_by_plan,
        "total_in_catalog": total_in_catalog,
    }

    # 2. Compute live tag counts, untagged count & policy stats across active source + kind view
    tag_counter: dict[str, int] = {}
    untagged_count = 0
    with_policies_count = 0

    selected_tags = {t.strip() for t in (tags or "").split(",") if t.strip()}
    eff_policy_mode = (policy_mode or ("has_policies" if has_policies else "all")).strip().lower()
    need_id_filter = bool(selected_tags or untagged or eff_policy_mode in {"has_policies", "no_policies", "exclude_readonly"})
    matched_ids: list[str] = []

    for rid, _link, _kind, r_tags, r_policies, r_perm in active_summary_rows:
        t_list = [str(x).strip() for x in (r_tags or []) if str(x).strip()]
        p_list = [p for p in (r_policies or []) if isinstance(p, dict)]
        active_pols = [p for p in p_list if _is_policy_active(p)]
        active_pol = len(active_pols)
        if not t_list:
            untagged_count += 1
        for tn in set(t_list):
            tag_counter[tn] = tag_counter.get(tn, 0) + 1
        if active_pol > 0:
            with_policies_count += 1

        if need_id_filter:
            if eff_policy_mode == "has_policies" and active_pol <= 0:
                continue
            elif eff_policy_mode == "no_policies":
                if active_pol > 0 or (r_perm or "") in {"禁言/受限", "禁言/仅浏览"}:
                    continue
            elif eff_policy_mode == "exclude_readonly":
                is_ro = (r_perm or "") in {"禁言/受限", "禁言/仅浏览"} or any(
                    str(p.get("rule_key") or "") in {"group.read_only", "group.paid"} or str(p.get("action") or "") == "exclude"
                    for p in active_pols
                )
                if is_ro:
                    continue
            if selected_tags and untagged:
                if t_list and not (selected_tags & set(t_list)):
                    continue
            elif selected_tags:
                if not (selected_tags & set(t_list)):
                    continue
            elif untagged:
                if t_list:
                    continue
            matched_ids.append(rid)

    if eff_source == "tenant":
        tag_clause = TgResourceTag.tenant_id == ctx.tenant_id
    elif eff_source == "system":
        tag_clause = TgResourceTag.tenant_id.is_(None)
    else:
        tag_clause = or_(TgResourceTag.tenant_id == ctx.tenant_id, TgResourceTag.tenant_id.is_(None))

    catalog = (
        await db.scalars(
            select(TgResourceTag)
            .where(tag_clause)
            .order_by(TgResourceTag.is_system.desc(), TgResourceTag.sort_order.asc(), TgResourceTag.name.asc())
        )
    ).all()
    # Deduplicate catalog by name, preferring tenant tag metadata when names collide
    catalog_ordered = sorted(catalog, key=lambda c: (0 if c.tenant_id == ctx.tenant_id else 1))

    tag_counts: list[dict[str, Any]] = []
    seen_names: set[str] = set()
    for c in catalog_ordered:
        if c.name in seen_names:
            continue
        seen_names.add(c.name)
        tag_counts.append(
            {
                "id": c.id,
                "name": c.name,
                "color": c.color or "#0F6CBD",
                "sort_order": c.sort_order,
                "is_system": bool(c.is_system),
                "note": c.note or "",
                "count": tag_counter.get(c.name, 0),
            }
        )
    # Include any ad-hoc tags present on resources even if not yet in TgResourceTag
    for tn, cnt in sorted(tag_counter.items(), key=lambda kv: (-kv[1], kv[0])):
        if tn not in seen_names:
            tag_counts.append(
                {
                    "id": f"adhoc:{tn}",
                    "name": tn,
                    "color": "#0F6CBD",
                    "sort_order": 9999,
                    "is_system": False,
                    "note": "",
                    "count": cnt,
                }
            )

    if (not active_allowed_ids) or (need_id_filter and not matched_ids):
        if links_only:
            return {"total": 0, "links": []}
        return {
            "total": 0,
            "all_total": all_total,
            "groups_count": groups_count,
            "channels_count": channels_count,
            "system_total": system_total,
            "tenant_total": tenant_total,
            "untagged_count": untagged_count,
            "with_policies_count": with_policies_count,
            "tag_counts": tag_counts,
            "system_catalog": system_catalog_meta,
            "items": [],
        }

    target_ids = matched_ids if need_id_filter else active_allowed_ids
    base = select(TgResource).where(TgResource.id.in_(target_ids))
    if exclude_channels or kind == "groups_only":
        base = base.where(TgResource.kind != "channel")
    elif kind and kind not in {"all", ""}:
        base = base.where(TgResource.kind == kind)
    if permission and permission not in {"all", ""}:
        base = base.where(TgResource.permission == permission)
    if min_member_count > 0:
        base = base.where(TgResource.member_count >= min_member_count)
    if q and q.strip():
        pat = f"%{q.strip()}%"
        base = base.where(
            TgResource.title.ilike(pat) | TgResource.link.ilike(pat) | TgResource.note.ilike(pat)
        )

    total = int((await db.scalar(select(func.count()).select_from(base.subquery()))) or 0)
    if links_only:
        link_rows = (
            await db.scalars(
                select(TgResource.link)
                .where(TgResource.id.in_(select(base.subquery().c.id)))
                .order_by(TgResource.member_count.desc(), TgResource.created_at.desc())
                .limit(5000)
            )
        ).all()
        clean_links = [str(l).strip() for l in link_rows if str(l or "").strip()]
        return {"total": total, "links": clean_links}

    rows = (
        await db.scalars(
            base.order_by(TgResource.member_count.desc(), TgResource.created_at.desc()).offset(offset).limit(limit)
        )
    ).all()

    def _is_in_my_lib(g: TgResource) -> bool:
        if g.id not in system_ids:
            return True
        nk = normalize_tg_group_key(g.link)
        return bool(nk and nk in tenant_link_keys)

    return {
        "total": total,
        "all_total": all_total,
        "groups_count": groups_count,
        "channels_count": channels_count,
        "system_total": system_total,
        "tenant_total": tenant_total,
        "untagged_count": untagged_count,
        "with_policies_count": with_policies_count,
        "tag_counts": tag_counts,
        "system_catalog": system_catalog_meta,
        "items": [
            {
                **_fmt_group(g),
                "source": "system" if g.id in system_ids else "tenant",
                "is_system": g.id in system_ids,
                "in_my_library": _is_in_my_lib(g),
            }
            for g in rows
        ],
    }


class GroupCreateRequest(BaseModel):
    link: str = Field(min_length=2, max_length=255)
    title: str = Field(default="", max_length=190)
    kind: str = Field(default="group", max_length=24)
    language: str = Field(default="", max_length=32)
    permission: str = Field(default="待核验", max_length=32)
    list_type: str = Field(default="手动添加", max_length=64)
    note: str = Field(default="", max_length=1000)
    tags: list[str] = Field(default_factory=list)


class GroupUpdateRequest(BaseModel):
    title: str | None = Field(default=None, max_length=190)
    link: str | None = Field(default=None, max_length=255)
    kind: str | None = Field(default=None, max_length=24)
    language: str | None = Field(default=None, max_length=32)
    permission: str | None = Field(default=None, max_length=32)
    list_type: str | None = Field(default=None, max_length=64)
    note: str | None = Field(default=None, max_length=1000)
    tags: list[str] | None = None


@router.post("/groups", status_code=status.HTTP_201_CREATED)
async def create_group(
    body: GroupCreateRequest,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    link = canonicalize_tg_group_link(body.link.strip()) or body.link.strip()
    nk = normalize_tg_group_key(link)
    clean_tags = _clean_tag_list(body.tags)
    await _ensure_tag_catalog_entries(db, ctx.tenant_id, clean_tags)
    if nk:
        existing_rows = (
            await db.scalars(select(TgResource).where(TgResource.tenant_id == ctx.tenant_id))
        ).all()
        dup = next((r for r in existing_rows if normalize_tg_group_key(r.link) == nk), None)
        if dup is not None:
            dup.link = link[:255]
            if body.title.strip():
                dup.title = body.title.strip()[:190]
            if clean_tags:
                dup.tags = _clean_tag_list(list(dup.tags or []) + clean_tags)
            if (body.note or "").strip():
                dup.note = body.note.strip()[:1000]
            if (body.language or "").strip():
                dup.language = body.language.strip()[:32]
            if (body.permission or "").strip() and body.permission.strip() != "待核验":
                dup.permission = body.permission.strip()[:32]
            await db.commit()
            return {**_fmt_group(dup), "source": "tenant", "is_system": False}
    rec = TgResource(
        tenant_id=ctx.tenant_id,
        title=(body.title.strip() or link)[:190],
        link=link[:255],
        kind=(body.kind or "group").strip()[:24],
        language=(body.language or "").strip()[:32],
        member_count=0,
        permission=(body.permission or "待核验").strip()[:32],
        list_type=body.list_type.strip() or "手动添加",
        note=(body.note or "").strip()[:1000],
        tags=clean_tags,
        manual_policies=[],
        ai_profile={},
    )
    db.add(rec)
    await db.commit()
    return {**_fmt_group(rec), "source": "tenant", "is_system": False, "in_my_library": True}


class GroupCopyFromSystemRequest(BaseModel):
    group_ids: list[str] = Field(min_length=1, max_length=500)


@router.post("/groups/copy-from-system")
async def copy_groups_from_system(
    body: GroupCopyFromSystemRequest,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    import copy as _copy

    catalog_policy = await _load_system_group_catalog_policy(db, ctx.tenant_id)
    if not catalog_policy["available_for_plan"]:
        raise HTTPException(status_code=403, detail="系统群库暂未对当前套餐开放")

    plan_code = catalog_policy["plan_code"]
    free_limit = catalog_policy["free_limit"]

    allowed_sys_ids: set[str] | None = None
    if free_limit > 0 and plan_code == "free":
        vis_ids = (
            await db.scalars(
                select(TgResource.id)
                .where(TgResource.tenant_id.is_(None))
                .order_by(TgResource.member_count.desc(), TgResource.created_at.desc())
                .limit(free_limit)
            )
        ).all()
        allowed_sys_ids = set(vis_ids)

    sys_rows = (
        await db.scalars(
            select(TgResource).where(
                TgResource.tenant_id.is_(None),
                TgResource.id.in_(body.group_ids),
            )
        )
    ).all()
    if allowed_sys_ids is not None:
        sys_rows = [r for r in sys_rows if r.id in allowed_sys_ids]

    existing_links = (
        await db.scalars(select(TgResource.link).where(TgResource.tenant_id == ctx.tenant_id))
    ).all()
    existing_keys = {nk for l in existing_links if (nk := normalize_tg_group_key(l))}

    created_items: list[dict[str, Any]] = []
    copied_tags: list[str] = []
    skipped = 0

    for sg in sys_rows:
        nk = normalize_tg_group_key(sg.link)
        if nk and nk in existing_keys:
            skipped += 1
            continue
        if nk:
            existing_keys.add(nk)
        tags_copy = _clean_tag_list(list(sg.tags or []))
        copied_tags.extend(tags_copy)
        new_rec = TgResource(
            tenant_id=ctx.tenant_id,
            title=sg.title,
            link=sg.link,
            kind=sg.kind or "group",
            language=sg.language or "",
            member_count=int(sg.member_count or 0),
            permission=sg.permission or "待核验",
            list_type="系统群库复制",
            note=sg.note or "",
            tags=tags_copy,
            manual_policies=_copy.deepcopy(sg.manual_policies or []),
            ai_profile=_copy.deepcopy(sg.ai_profile if isinstance(sg.ai_profile, dict) else {}),
        )
        db.add(new_rec)
        await db.flush()
        created_items.append({**_fmt_group(new_rec), "source": "tenant", "is_system": False, "in_my_library": True})

    if copied_tags:
        await _ensure_tag_catalog_entries(db, ctx.tenant_id, copied_tags)
    await db.commit()
    return {
        "ok": True,
        "copied": len(created_items),
        "skipped": skipped,
        "items": created_items,
    }


@router.post("/groups/deduplicate")
async def deduplicate_groups_endpoint(
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    stats = await deduplicate_tenant_groups(db, ctx.tenant_id)
    return {"ok": True, **stats}


@router.patch("/groups/{group_id}")
async def update_group(
    group_id: str,
    body: GroupUpdateRequest,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    grp = await _get_tenant_group_or_403_if_system(db, ctx.tenant_id, group_id)
    if body.title is not None:
        grp.title = body.title.strip()[:190] or grp.title
    if body.link is not None and body.link.strip():
        grp.link = (canonicalize_tg_group_link(body.link.strip()) or body.link.strip())[:255]
    if body.kind is not None:
        grp.kind = (body.kind.strip() or "group")[:24]
    if body.language is not None:
        grp.language = body.language.strip()[:32]
    if body.permission is not None and body.permission.strip():
        grp.permission = body.permission.strip()[:32]
    if body.list_type is not None and body.list_type.strip():
        grp.list_type = body.list_type.strip()[:48]
    if body.note is not None:
        grp.note = body.note.strip()[:1000]
    if body.tags is not None:
        clean_tags = _clean_tag_list(body.tags)
        await _ensure_tag_catalog_entries(db, ctx.tenant_id, clean_tags)
        grp.tags = clean_tags
    await db.commit()
    return {**_fmt_group(grp), "source": "tenant", "is_system": False, "in_my_library": True}


@router.delete("/groups/{group_id}")
async def delete_group(
    group_id: str,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    grp = await _get_tenant_group_or_403_if_system(db, ctx.tenant_id, group_id)
    await db.delete(grp)
    await db.commit()
    return {"ok": True}


@router.post("/groups/{group_id}/refresh")
async def refresh_group(
    group_id: str,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    grp = await _get_tenant_group_or_403_if_system(db, ctx.tenant_id, group_id)
    try:
        return await telegram_pool.refresh_group_real(db, ctx.tenant_id, grp)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


# --- Group Restriction Policies (21 desktop rule types) ---
class GroupPolicyUpsertRequest(BaseModel):
    id: str | None = None
    rule_key: str = Field(default="other", max_length=64)
    action: str = Field(default="warn", max_length=24)
    params: dict[str, Any] = Field(default_factory=dict)
    note: str = Field(default="", max_length=400)
    expires_at: str | None = None
    enabled: bool = True


class GroupPoliciesReplaceRequest(BaseModel):
    policies: list[dict[str, Any]] = Field(default_factory=list)


@router.put("/groups/{group_id}/policies")
async def replace_group_policies(
    group_id: str,
    body: GroupPoliciesReplaceRequest,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    grp = await _get_tenant_group_or_403_if_system(db, ctx.tenant_id, group_id)
    grp.manual_policies = [_normalize_policy_item(p) for p in body.policies if isinstance(p, dict)]
    await db.commit()
    return {**_fmt_group(grp), "source": "tenant", "is_system": False, "in_my_library": True}


@router.post("/groups/{group_id}/policies")
async def upsert_group_policy(
    group_id: str,
    body: GroupPolicyUpsertRequest,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    grp = await _get_tenant_group_or_403_if_system(db, ctx.tenant_id, group_id)
    item = _normalize_policy_item(body.model_dump())
    existing = [dict(p) for p in (grp.manual_policies or []) if isinstance(p, dict)]
    replaced = False
    for idx, p in enumerate(existing):
        if str(p.get("id") or "") == item["id"]:
            existing[idx] = item
            replaced = True
            break
    if not replaced:
        existing.append(item)
    grp.manual_policies = existing
    await db.commit()
    return {**_fmt_group(grp), "source": "tenant", "is_system": False, "in_my_library": True}


@router.delete("/groups/{group_id}/policies/{policy_id}")
async def delete_group_policy(
    group_id: str,
    policy_id: str,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    grp = await _get_tenant_group_or_403_if_system(db, ctx.tenant_id, group_id)
    existing = [p for p in (grp.manual_policies or []) if isinstance(p, dict) and str(p.get("id") or "") != policy_id]
    grp.manual_policies = existing
    await db.commit()
    return {**_fmt_group(grp), "source": "tenant", "is_system": False, "in_my_library": True}


# --- Group Tag Catalog CRUD ---
class GroupTagCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    color: str = Field(default="#0F6CBD", max_length=24)
    note: str = Field(default="", max_length=300)


class GroupTagUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    color: str | None = Field(default=None, max_length=24)
    note: str | None = Field(default=None, max_length=300)


@router.get("/group-tags")
async def list_group_tags(
    ctx: Annotated[AuthContext, Depends(get_current_ctx)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    tags = (
        await db.scalars(
            select(TgResourceTag)
            .where(TgResourceTag.tenant_id == ctx.tenant_id)
            .order_by(TgResourceTag.is_system.desc(), TgResourceTag.sort_order.asc(), TgResourceTag.name.asc())
        )
    ).all()
    return {
        "items": [
            {
                "id": t.id,
                "name": t.name,
                "color": t.color,
                "sort_order": t.sort_order,
                "is_system": bool(t.is_system),
                "note": t.note,
            }
            for t in tags
        ]
    }


@router.post("/group-tags", status_code=status.HTTP_201_CREATED)
async def create_group_tag(
    body: GroupTagCreateRequest,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    name = body.name.strip()
    exists = await db.scalar(
        select(TgResourceTag).where(TgResourceTag.tenant_id == ctx.tenant_id, TgResourceTag.name == name)
    )
    if exists is not None:
        raise HTTPException(status_code=400, detail=f"标签「{name}」已存在")
    tag = TgResourceTag(
        tenant_id=ctx.tenant_id,
        name=name,
        color=(body.color or "#0F6CBD").strip()[:24],
        note=(body.note or "").strip()[:300],
        sort_order=100,
        is_system=False,
    )
    db.add(tag)
    await db.commit()
    return {"id": tag.id, "name": tag.name, "color": tag.color, "is_system": tag.is_system, "note": tag.note}


@router.patch("/group-tags/{tag_id:path}")
async def update_group_tag(
    tag_id: str,
    body: GroupTagUpdateRequest,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    # Support renaming / recoloring ad-hoc tags that exist on TgResource.tags but not yet in TgResourceTag
    if tag_id.startswith("adhoc:"):
        old_name = tag_id[len("adhoc:") :].strip()
        if not old_name:
            raise HTTPException(status_code=400, detail="标签名称无效")
        new_name = (body.name.strip() if body.name is not None else old_name) or old_name
        color = (body.color or "#0F6CBD").strip()[:24] or "#0F6CBD"
        note = (body.note or "").strip()[:300]
        existing_new = await db.scalar(
            select(TgResourceTag).where(TgResourceTag.tenant_id == ctx.tenant_id, TgResourceTag.name == new_name)
        )
        if existing_new is not None and new_name != old_name:
            raise HTTPException(status_code=400, detail=f"标签「{new_name}」已存在")
        if existing_new is not None:
            tag = existing_new
            if body.color is not None:
                tag.color = color
            if body.note is not None:
                tag.note = note
        else:
            tag = TgResourceTag(
                tenant_id=ctx.tenant_id,
                name=new_name,
                color=color,
                note=note,
                sort_order=100,
                is_system=False,
            )
            db.add(tag)
        if new_name != old_name:
            all_res = (await db.scalars(select(TgResource).where(TgResource.tenant_id == ctx.tenant_id))).all()
            for r in all_res:
                if old_name in (r.tags or []):
                    r.tags = _clean_tag_list([new_name if x == old_name else x for x in (r.tags or [])])
        await db.commit()
        return {"id": tag.id, "name": tag.name, "color": tag.color, "is_system": tag.is_system, "note": tag.note}

    tag = await db.scalar(
        select(TgResourceTag).where(TgResourceTag.id == tag_id, TgResourceTag.tenant_id == ctx.tenant_id)
    )
    if tag is None:
        raise HTTPException(status_code=404, detail="标签不存在")
    old_name = tag.name
    if body.name is not None:
        new_name = body.name.strip()
        if new_name != old_name:
            if tag.is_system:
                raise HTTPException(status_code=400, detail="系统内置标签不支持重命名")
            dup = await db.scalar(
                select(TgResourceTag).where(TgResourceTag.tenant_id == ctx.tenant_id, TgResourceTag.name == new_name)
            )
            if dup is not None:
                raise HTTPException(status_code=400, detail=f"标签「{new_name}」已存在")
            tag.name = new_name
            # Sync renamed tag across resources
            all_res = (await db.scalars(select(TgResource).where(TgResource.tenant_id == ctx.tenant_id))).all()
            for r in all_res:
                if old_name in (r.tags or []):
                    r.tags = _clean_tag_list([new_name if x == old_name else x for x in (r.tags or [])])
    if body.color is not None:
        tag.color = body.color.strip()[:24] or tag.color
    if body.note is not None:
        tag.note = body.note.strip()[:300]
    await db.commit()
    return {"id": tag.id, "name": tag.name, "color": tag.color, "is_system": tag.is_system, "note": tag.note}


@router.delete("/group-tags/{tag_id:path}")
async def delete_group_tag(
    tag_id: str,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    # Support deleting ad-hoc tags directly from all TgResource.tags in this tenant
    if tag_id.startswith("adhoc:"):
        tag_name = tag_id[len("adhoc:") :].strip()
        if not tag_name:
            raise HTTPException(status_code=400, detail="标签名称无效")
        all_res = (await db.scalars(select(TgResource).where(TgResource.tenant_id == ctx.tenant_id))).all()
        affected = 0
        for r in all_res:
            if tag_name in (r.tags or []):
                r.tags = [x for x in (r.tags or []) if x != tag_name]
                affected += 1
        existing_cat = await db.scalar(
            select(TgResourceTag).where(TgResourceTag.tenant_id == ctx.tenant_id, TgResourceTag.name == tag_name)
        )
        if existing_cat is not None and not existing_cat.is_system:
            await db.delete(existing_cat)
        await db.commit()
        return {"ok": True, "affected_groups": affected}

    tag = await db.scalar(
        select(TgResourceTag).where(TgResourceTag.id == tag_id, TgResourceTag.tenant_id == ctx.tenant_id)
    )
    if tag is None:
        raise HTTPException(status_code=404, detail="标签不存在")
    if tag.is_system:
        raise HTTPException(status_code=400, detail="系统内置标签不可删除")
    tag_name = tag.name
    all_res = (await db.scalars(select(TgResource).where(TgResource.tenant_id == ctx.tenant_id))).all()
    for r in all_res:
        if tag_name in (r.tags or []):
            r.tags = [x for x in (r.tags or []) if x != tag_name]
    await db.delete(tag)
    await db.commit()
    return {"ok": True}


# --- Batch Group Operations (matching desktop bulk toolbar) ---
class GroupBulkIdsRequest(BaseModel):
    group_ids: list[str] = Field(min_length=1, max_length=500)


class GroupBulkTagsRequest(BaseModel):
    group_ids: list[str] = Field(min_length=1, max_length=500)
    tags: list[str] = Field(min_length=1, max_length=50)
    mode: str = Field(default="add", pattern="^(add|remove)$")


class GroupLinkTagItem(BaseModel):
    link: str = Field(min_length=1, max_length=255)
    title: str = Field(default="", max_length=190)
    member_count: int = Field(default=0, ge=0)


class GroupBulkTagsByLinksRequest(BaseModel):
    items: list[GroupLinkTagItem] = Field(min_length=1, max_length=500)
    tags: list[str] = Field(min_length=1, max_length=50)
    mode: str = Field(default="add", pattern="^(add|remove)$")


class GroupBulkCollectRequest(BaseModel):
    group_ids: list[str] = Field(min_length=1, max_length=100)
    max_messages: int = Field(default=60, ge=5, le=200)


@router.post("/groups/bulk-tags")
async def bulk_update_group_tags(
    body: GroupBulkTagsRequest,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    clean_tags = _clean_tag_list(body.tags)
    if not clean_tags:
        raise HTTPException(status_code=400, detail="请至少选择或输入 1 个标签")
    if body.mode == "add":
        await _ensure_tag_catalog_entries(db, ctx.tenant_id, clean_tags)
    rows = (
        await db.scalars(
            select(TgResource).where(TgResource.tenant_id == ctx.tenant_id, TgResource.id.in_(body.group_ids))
        )
    ).all()
    remove_set = set(clean_tags)
    updated = 0
    for r in rows:
        cur = list(r.tags or [])
        if body.mode == "add":
            nxt = _clean_tag_list(cur + clean_tags)
        else:
            nxt = [t for t in cur if t not in remove_set]
        if nxt != cur:
            r.tags = nxt
            updated += 1
    await db.commit()
    return {"ok": True, "matched": len(rows), "updated": updated, "mode": body.mode, "tags": clean_tags}


@router.post("/groups/bulk-tags-by-links")
async def bulk_update_group_tags_by_links(
    body: GroupBulkTagsByLinksRequest,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    """Batch add/remove group tags by group links (used inside TaskStudioModal Asset Group Target Pool)."""
    clean_tags = _clean_tag_list(body.tags)
    if not clean_tags:
        raise HTTPException(status_code=400, detail="请至少选择或输入 1 个标签")
    if body.mode == "add":
        await _ensure_tag_catalog_entries(db, ctx.tenant_id, clean_tags)

    existing_rows = (
        await db.scalars(select(TgResource).where(TgResource.tenant_id == ctx.tenant_id))
    ).all()
    by_key: dict[str, TgResource] = {}
    for r in existing_rows:
        nk = _norm_tg_group_key(r.link)
        if nk and nk not in by_key:
            by_key[nk] = r

    remove_set = set(clean_tags)
    seen_keys: set[str] = set()
    updated = 0
    created = 0

    for it in body.items:
        raw_link = it.link.strip()
        nk = _norm_tg_group_key(raw_link) or raw_link.lower()
        if not nk or nk in seen_keys:
            continue
        seen_keys.add(nk)
        rec = by_key.get(nk)
        if rec is None:
            if body.mode == "add":
                canon_link = canonicalize_tg_group_link(raw_link) or raw_link
                rec = TgResource(
                    tenant_id=ctx.tenant_id,
                    title=(it.title.strip() or canon_link)[:190],
                    link=canon_link[:250],
                    kind="group",
                    member_count=int(it.member_count or 0),
                    permission="可发言",
                    list_type="账号持有群",
                    tags=list(clean_tags),
                    manual_policies=[],
                    ai_profile={},
                )
                db.add(rec)
                by_key[nk] = rec
                created += 1
                updated += 1
            continue

        cur = list(rec.tags or [])
        nxt = _clean_tag_list(cur + clean_tags) if body.mode == "add" else [t for t in cur if t not in remove_set]
        if nxt != cur:
            rec.tags = nxt
            updated += 1

    await db.commit()
    return {
        "ok": True,
        "updated": updated,
        "created": created,
        "mode": body.mode,
        "tags": clean_tags,
    }


@router.post("/groups/bulk-clear-profile")
async def bulk_clear_group_profile(
    body: GroupBulkIdsRequest,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    rows = (
        await db.scalars(
            select(TgResource).where(TgResource.tenant_id == ctx.tenant_id, TgResource.id.in_(body.group_ids))
        )
    ).all()
    for r in rows:
        r.ai_profile = {}
    await db.commit()
    return {"ok": True, "cleared": len(rows)}


@router.post("/groups/bulk-delete")
async def bulk_delete_groups(
    body: GroupBulkIdsRequest,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    res = await db.execute(
        delete(TgResource).where(TgResource.tenant_id == ctx.tenant_id, TgResource.id.in_(body.group_ids))
    )
    await db.commit()
    return {"ok": True, "deleted": int(res.rowcount or 0)}


@router.post("/groups/bulk-refresh")
async def bulk_refresh_groups(
    body: GroupBulkIdsRequest,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    rows = (
        await db.scalars(
            select(TgResource).where(TgResource.tenant_id == ctx.tenant_id, TgResource.id.in_(body.group_ids))
        )
    ).all()
    ok_count = 0
    failed_count = 0
    results: list[dict[str, Any]] = []
    for grp in rows:
        try:
            r = await telegram_pool.refresh_group_real(db, ctx.tenant_id, grp)
            ok_count += 1
            results.append({"id": grp.id, "title": grp.title, "ok": True, **r})
        except Exception as exc:
            failed_count += 1
            results.append({"id": grp.id, "title": grp.title, "ok": False, "error": str(exc)})
            if "账号库" in str(exc):
                break
    return {"ok": True, "ok_count": ok_count, "failed_count": failed_count, "results": results}


@router.post("/groups/bulk-collect-links")
async def bulk_collect_channel_links(
    body: GroupBulkCollectRequest,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await _ensure_tag_catalog_entries(db, ctx.tenant_id, ["From Channels"], is_system=True)
    catalog_policy = await _load_system_group_catalog_policy(db, ctx.tenant_id)
    if catalog_policy["available_for_plan"]:
        where_clause = or_(TgResource.tenant_id == ctx.tenant_id, TgResource.tenant_id.is_(None))
    else:
        where_clause = TgResource.tenant_id == ctx.tenant_id
    rows = (
        await db.scalars(
            select(TgResource).where(where_clause, TgResource.id.in_(body.group_ids))
        )
    ).all()
    ok_count = 0
    failed_count = 0
    found_total = 0
    created_total = 0
    results: list[dict[str, Any]] = []
    for grp in rows:
        try:
            r = await telegram_pool.collect_channel_links_real(
                db, ctx.tenant_id, grp, max_messages=body.max_messages
            )
            ok_count += 1
            found_total += int(r.get("found") or 0)
            created_total += int(r.get("created") or 0)
            results.append({"id": grp.id, "title": grp.title, "ok": True, **r})
        except Exception as exc:
            failed_count += 1
            results.append({"id": grp.id, "title": grp.title, "ok": False, "error": str(exc)})
            if "账号库" in str(exc):
                break
    return {
        "ok": True,
        "ok_count": ok_count,
        "failed_count": failed_count,
        "found_total": found_total,
        "created_total": created_total,
        "results": results,
    }


@router.post("/groups/bulk-ai-tag")
async def bulk_ai_tag_groups(
    body: GroupBulkIdsRequest,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    import json as _json

    rows = (
        await db.scalars(
            select(TgResource).where(TgResource.tenant_id == ctx.tenant_id, TgResource.id.in_(body.group_ids[:40]))
        )
    ).all()
    if not rows:
        return {"ok": True, "tagged": 0, "results": []}

    catalog_tags = (
        await db.scalars(
            select(TgResourceTag.name)
            .where(TgResourceTag.tenant_id == ctx.tenant_id, TgResourceTag.is_system.is_(False))
            .order_by(TgResourceTag.sort_order.asc())
        )
    ).all()
    tag_choices = list(catalog_tags) or [
        "资源资料",
        "引流推广",
        "本地生活/同城",
        "加密货币/Web3",
        "跨境电商",
        "正常群组",
        "社群/讨论",
        "新闻/资讯",
        "灰产风险",
    ]
    items_payload = [
        {"id": r.id, "title": r.title, "link": r.link, "kind": r.kind, "members": r.member_count, "note": r.note}
        for r in rows
    ]
    prompt = (
        "你是 Telegram 群组/频道分类助手。请根据给定的候选标签列表，为每条群/频道选出最匹配的 1-2 个标签，"
        "并给出简短中文理由。必须严格返回 JSON 数组，格式为："
        '[{"id":"...","tags":["标签1"],"reason":"简短理由"}]，不要包含多余说明。\n'
        f"候选标签：{', '.join(tag_choices)}\n"
        f"待分类数据：{_json.dumps(items_payload, ensure_ascii=False)}"
    )
    try:
        reply_text, tokens = await generate_tenant_reply(
            db, ctx.tenant_id, history=[{"role": "user", "content": prompt}]
        )
        sub = await db.scalar(select(Subscription).where(Subscription.tenant_id == ctx.tenant_id))
        if sub:
            sub.ai_tokens_used += tokens
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"AI 智能标签调用失败：{exc}")

    # Parse JSON array from model response
    raw_txt = reply_text.strip()
    start_idx = raw_txt.find("[")
    end_idx = raw_txt.rfind("]")
    if start_idx == -1 or end_idx == -1 or end_idx <= start_idx:
        raise HTTPException(status_code=400, detail=f"AI 返回格式无法解析：{raw_txt[:160]}")
    try:
        parsed = _json.loads(raw_txt[start_idx : end_idx + 1])
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"AI JSON 解析失败：{exc}")

    by_id = {r.id: r for r in rows}
    all_new_tags: list[str] = []
    tagged = 0
    results: list[dict[str, Any]] = []
    for entry in parsed if isinstance(parsed, list) else []:
        if not isinstance(entry, dict):
            continue
        rid = str(entry.get("id") or "")
        grp = by_id.get(rid)
        if grp is None:
            continue
        suggested = _clean_tag_list(entry.get("tags") if isinstance(entry.get("tags"), list) else [])
        reason = str(entry.get("reason") or "").strip()[:200]
        if suggested:
            all_new_tags.extend(suggested)
            grp.tags = _clean_tag_list(list(grp.tags or []) + suggested)
            prof = dict(grp.ai_profile or {})
            prof.update(
                {
                    "suggested_tag": suggested[0],
                    "reason": reason,
                    "analyzed_at": utcnow().isoformat(),
                }
            )
            grp.ai_profile = prof
            tagged += 1
            results.append({"id": grp.id, "title": grp.title, "tags": suggested, "reason": reason})

    await _ensure_tag_catalog_entries(db, ctx.tenant_id, all_new_tags)
    await db.commit()
    return {"ok": True, "tagged": tagged, "tokens": tokens, "results": results}


def _fmt_kb(k: KnowledgeBase) -> dict[str, Any]:
    txt = k.content_text or ""
    return {
        "id": k.id,
        "name": k.name,
        "items_count": k.items_count,
        "char_count": len(txt),
        "content_text": txt,
        "is_default": k.is_default,
        "model_label": k.model_label,
        "updated_at": k.updated_at.isoformat() if k.updated_at else "",
    }


def _count_kb_items(text_val: str) -> int:
    lines = [ln for ln in (text_val or "").splitlines() if ln.strip()]
    return len(lines)


class KnowledgeCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=180)
    content_text: str = Field(default="", max_length=500000)
    model_label: str = Field(default="内置 AI · Pro", max_length=80)
    is_default: bool = False


class KnowledgeUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=180)
    content_text: str | None = Field(default=None, max_length=500000)
    model_label: str | None = Field(default=None, max_length=80)
    is_default: bool | None = None


@router.get("/knowledge")
async def list_knowledge(
    ctx: Annotated[AuthContext, Depends(get_current_ctx)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    rows = (
        await db.scalars(
            select(KnowledgeBase)
            .where(KnowledgeBase.tenant_id == ctx.tenant_id)
            .order_by(KnowledgeBase.is_default.desc(), KnowledgeBase.updated_at.desc())
        )
    ).all()
    return {"items": [_fmt_kb(k) for k in rows]}


@router.get("/knowledge/{kb_id}")
async def get_knowledge(
    kb_id: str,
    ctx: Annotated[AuthContext, Depends(get_current_ctx)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    rec = await db.scalar(
        select(KnowledgeBase).where(KnowledgeBase.id == kb_id, KnowledgeBase.tenant_id == ctx.tenant_id)
    )
    if rec is None:
        raise HTTPException(status_code=404, detail="知识库不存在")
    return _fmt_kb(rec)


@router.post("/knowledge", status_code=status.HTTP_201_CREATED)
async def create_knowledge(
    body: KnowledgeCreateRequest,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    if body.is_default:
        others = (
            await db.scalars(select(KnowledgeBase).where(KnowledgeBase.tenant_id == ctx.tenant_id))
        ).all()
        for o in others:
            o.is_default = False
    content = body.content_text or ""
    rec = KnowledgeBase(
        tenant_id=ctx.tenant_id,
        name=body.name.strip()[:180],
        content_text=content,
        items_count=_count_kb_items(content),
        is_default=bool(body.is_default),
        model_label=(body.model_label or "内置 AI · Pro").strip()[:80],
        updated_at=utcnow(),
    )
    db.add(rec)
    await db.commit()
    return _fmt_kb(rec)


@router.put("/knowledge/{kb_id}")
async def update_knowledge(
    kb_id: str,
    body: KnowledgeUpdateRequest,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    rec = await db.scalar(
        select(KnowledgeBase).where(KnowledgeBase.id == kb_id, KnowledgeBase.tenant_id == ctx.tenant_id)
    )
    if rec is None:
        raise HTTPException(status_code=404, detail="知识库不存在")
    if body.name is not None and body.name.strip():
        rec.name = body.name.strip()[:180]
    if body.content_text is not None:
        rec.content_text = body.content_text
        rec.items_count = _count_kb_items(body.content_text)
    if body.model_label is not None and body.model_label.strip():
        rec.model_label = body.model_label.strip()[:80]
    if body.is_default is True:
        others = (
            await db.scalars(select(KnowledgeBase).where(KnowledgeBase.tenant_id == ctx.tenant_id))
        ).all()
        for o in others:
            o.is_default = o.id == rec.id
    elif body.is_default is False:
        rec.is_default = False
    rec.updated_at = utcnow()
    await db.commit()
    return _fmt_kb(rec)


@router.post("/knowledge/{kb_id}/default")
async def set_default_kb(
    kb_id: str,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    rows = (await db.scalars(select(KnowledgeBase).where(KnowledgeBase.tenant_id == ctx.tenant_id))).all()
    found = False
    for k in rows:
        k.is_default = k.id == kb_id
        if k.is_default:
            found = True
    if not found:
        raise HTTPException(status_code=404, detail="知识库不存在")
    await db.commit()
    return {"ok": True}


@router.delete("/knowledge/{kb_id}")
async def delete_kb(
    kb_id: str,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    rec = await db.scalar(select(KnowledgeBase).where(KnowledgeBase.id == kb_id, KnowledgeBase.tenant_id == ctx.tenant_id))
    if rec is None:
        raise HTTPException(status_code=404, detail="知识库不存在")
    await db.delete(rec)
    await db.commit()
    return {"ok": True}


@router.get("/logs")
async def list_logs(
    ctx: Annotated[AuthContext, Depends(get_current_ctx)],
    db: Annotated[AsyncSession, Depends(get_db)],
    level: str | None = Query(default=None),
) -> dict:
    stmt = select(EventLog).where(EventLog.tenant_id == ctx.tenant_id)
    if level and level != "all":
        stmt = stmt.where(EventLog.level == level)
    rows = (await db.scalars(stmt.order_by(EventLog.created_at.desc()).limit(100))).all()
    return {
        "items": [
            {
                "id": r.id,
                "level": r.level,
                "event_type": r.event_type,
                "message": r.message,
                "created_at": r.created_at.isoformat(),
            }
            for r in rows
        ]
    }


class SettingUpdateRequest(BaseModel):
    value: dict[str, Any]


@router.get("/settings/{key}")
async def get_setting(
    key: str,
    ctx: Annotated[AuthContext, Depends(get_current_ctx)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    rec = await db.get(TenantSetting, (ctx.tenant_id, key))
    return {"key": key, "value": rec.value if rec else {}}


@router.put("/settings/{key}")
async def put_setting(
    key: str,
    body: SettingUpdateRequest,
    ctx: Annotated[AuthContext, Depends(require_permission("ai.config"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    rec = await db.get(TenantSetting, (ctx.tenant_id, key))
    if rec is None:
        rec = TenantSetting(tenant_id=ctx.tenant_id, key=key, value=body.value)
        db.add(rec)
    else:
        rec.value = body.value
    await db.commit()
    await realtime_hub.broadcast(ctx.tenant_id, "overview_refresh", {"setting": key})
    return {"key": key, "value": rec.value}


@router.post("/workspace/reset")
async def reset_tenant_workspace(
    ctx: Annotated[AuthContext, Depends(require_permission("workspace.danger"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    """Clear all business/demo records for the current tenant cleanly while keeping user/plan/AI config."""
    await task_executor.stop_tenant_all(ctx.tenant_id)
    await telegram_pool.disconnect_tenant_all(ctx.tenant_id)
    await stop_tenant_proxy_gateway(db, ctx.tenant_id)

    for model in (
        ConversationMessage,
        Conversation,
        TaskRunRecord,
        TaskOutboxEvent,
        Task,
        AccountLease,
        AccountJoinedGroup,
        Account,
        AccountGroup,
        ProxyServer,
        ContactCustomer,
        TgResource,
        TgResourceTag,
        KnowledgeBase,
        UploadedFile,
        EventLog,
    ):
        await db.execute(delete(model).where(model.tenant_id == ctx.tenant_id))

    rt = await db.get(ProxyRuntimeState, ctx.tenant_id)
    if rt is not None:
        rt.status = "running"
        rt.pid = 0
        rt.error_message = ""
    db.add(
        EventLog(
            tenant_id=ctx.tenant_id,
            level="info",
            event_type="WORKSPACE_RESET",
            message="已清空演示/历史数据，当前工作空间已重置为纯净真实运行状态",
        )
    )
    await db.commit()
    await realtime_hub.broadcast(ctx.tenant_id, "overview_refresh", {"reset": True})
    return {"ok": True, "message": "已清空当前工作空间数据"}


@router.post("/workspace/seed-sample")
async def seed_sample_for_tenant(
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    existing_tasks = int((await db.scalar(select(func.count(Task.id)).where(Task.tenant_id == ctx.tenant_id))) or 0)
    if existing_tasks > 0:
        return {"seeded": False, "message": "当前空间已有业务数据"}
    await populate_tenant_sample_data(db, ctx.tenant_id)
    await db.commit()
    await realtime_hub.broadcast(ctx.tenant_id, "overview_refresh", {"seeded": True})
    return {"seeded": True}


# =============================================================================
# API PROFILES & RISK TEMPLATES (SYSTEM BUILT-IN READ-ONLY + USER CUSTOM CRUD)
# =============================================================================
class ApiProfilePayload(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    api_id: int = Field(ge=1)
    api_hash: str = Field(min_length=4, max_length=128)
    device_model: str = Field(default="Desktop", max_length=120)
    system_version: str = Field(default="Windows 10", max_length=80)
    app_version: str = Field(default="6.7.8 x64", max_length=80)
    lang_code: str = Field(default="en", max_length=24)
    system_lang_code: str = Field(default="en", max_length=24)
    lang_pack: str = Field(default="", max_length=32)
    note: str = Field(default="", max_length=500)
    is_default: bool = False


class ApiProfilePatchPayload(BaseModel):
    name: str | None = Field(default=None, max_length=120)
    api_id: int | None = Field(default=None, ge=1)
    api_hash: str | None = Field(default=None, max_length=128)
    device_model: str | None = Field(default=None, max_length=120)
    system_version: str | None = Field(default=None, max_length=80)
    app_version: str | None = Field(default=None, max_length=80)
    lang_code: str | None = Field(default=None, max_length=24)
    system_lang_code: str | None = Field(default=None, max_length=24)
    lang_pack: str | None = Field(default=None, max_length=32)
    note: str | None = Field(default=None, max_length=500)
    is_default: bool | None = None


class RiskTemplatePayload(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    key: str = Field(default="", max_length=64)
    dm_hour: int = Field(default=20, ge=0, le=10000)
    dm_day: int = Field(default=100, ge=0, le=100000)
    dm_interval_seconds: int = Field(default=8, ge=0, le=86400)
    join_day: int = Field(default=35, ge=0, le=10000)
    gmsg_hour: int = Field(default=150, ge=0, le=10000)
    gmsg_day: int = Field(default=600, ge=0, le=100000)
    cross_group_interval_seconds: int = Field(default=2, ge=0, le=86400)
    passive_reply_unlimited: bool = True
    note: str = Field(default="", max_length=500)
    color: str = Field(default="#0F6CBD", max_length=24)


class RiskTemplatePatchPayload(BaseModel):
    name: str | None = Field(default=None, max_length=120)
    dm_hour: int | None = Field(default=None, ge=0, le=10000)
    dm_day: int | None = Field(default=None, ge=0, le=100000)
    dm_interval_seconds: int | None = Field(default=None, ge=0, le=86400)
    join_day: int | None = Field(default=None, ge=0, le=10000)
    gmsg_hour: int | None = Field(default=None, ge=0, le=10000)
    gmsg_day: int | None = Field(default=None, ge=0, le=100000)
    cross_group_interval_seconds: int | None = Field(default=None, ge=0, le=86400)
    passive_reply_unlimited: bool | None = None
    note: str | None = Field(default=None, max_length=500)
    color: str | None = Field(default=None, max_length=24)


def _mask_api_hash(raw: str) -> str:
    h = str(raw or "").strip()
    if len(h) <= 8:
        return "••••••••"
    return f"{h[:4]}••••••••{h[-4:]}"


def _fmt_api_profile(p: ApiProfile, default_id: str | None = None) -> dict[str, Any]:
    env_parts = [x for x in [p.device_model, p.system_version, p.app_version] if x]
    is_def = (p.id == default_id) if default_id else bool(p.is_default)
    is_sys = bool(p.is_system)
    return {
        "id": p.id,
        "is_system": is_sys,
        "name": p.name,
        "api_id": int(p.api_id),
        "api_hash": _mask_api_hash(p.api_hash) if is_sys else p.api_hash,
        "api_hash_masked": is_sys,
        "device_model": p.device_model,
        "system_version": p.system_version,
        "app_version": p.app_version,
        "lang_code": p.lang_code,
        "system_lang_code": p.system_lang_code,
        "lang_pack": p.lang_pack,
        "env_summary": " / ".join(env_parts) if env_parts else "-",
        "note": p.note or "",
        "is_default": is_def,
        "sort_order": int(p.sort_order or 0),
    }


def _fmt_risk_template(t: RiskTemplate) -> dict[str, Any]:
    return {
        "id": t.id,
        "is_system": bool(t.is_system),
        "key": t.key,
        "name": t.name,
        "dm_hour": int(t.dm_hour or 0),
        "dm_day": int(t.dm_day or 0),
        "dm_interval_seconds": int(t.dm_interval_seconds or 0),
        "join_day": int(t.join_day or 0),
        "gmsg_hour": int(t.gmsg_hour or 0),
        "gmsg_day": int(t.gmsg_day or 0),
        "cross_group_interval_seconds": int(t.cross_group_interval_seconds or 0),
        "passive_reply_unlimited": bool(t.passive_reply_unlimited),
        "note": t.note or "",
        "color": t.color or "#0F6CBD",
        "sort_order": int(t.sort_order or 0),
    }


async def _get_tenant_default_api_id(db: AsyncSession, tenant_id: str) -> str | None:
    st = await db.get(TenantSetting, (tenant_id, "default_api_profile_id"))
    if st and isinstance(st.value, dict):
        val = str(st.value.get("id") or "").strip()
        if val:
            return val
    return None


@router.get("/api-profiles")
async def list_api_profiles(
    ctx: Annotated[AuthContext, Depends(get_current_ctx)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    rows = (
        await db.scalars(
            select(ApiProfile)
            .where(or_(ApiProfile.tenant_id == ctx.tenant_id, ApiProfile.is_system.is_(True)))
            .order_by(ApiProfile.is_system.desc(), ApiProfile.sort_order.asc(), ApiProfile.created_at.asc())
        )
    ).all()
    default_id = await _get_tenant_default_api_id(db, ctx.tenant_id)
    if default_id and not any(r.id == default_id for r in rows):
        default_id = None
    return {"items": [_fmt_api_profile(r, default_id) for r in rows]}


@router.post("/api-profiles", status_code=status.HTTP_201_CREATED)
async def create_api_profile(
    body: ApiProfilePayload,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    rec = ApiProfile(
        tenant_id=ctx.tenant_id,
        is_system=False,
        name=body.name.strip(),
        api_id=int(body.api_id),
        api_hash=body.api_hash.strip(),
        device_model=body.device_model.strip() or "Desktop",
        system_version=body.system_version.strip() or "Windows 10",
        app_version=body.app_version.strip() or "6.7.8 x64",
        lang_code=body.lang_code.strip() or "en",
        system_lang_code=body.system_lang_code.strip() or "en",
        lang_pack=body.lang_pack.strip(),
        note=body.note.strip(),
        is_default=False,
        sort_order=200,
    )
    db.add(rec)
    await db.flush()
    default_id = await _get_tenant_default_api_id(db, ctx.tenant_id)
    if body.is_default:
        st = await db.get(TenantSetting, (ctx.tenant_id, "default_api_profile_id"))
        if st is None:
            db.add(TenantSetting(tenant_id=ctx.tenant_id, key="default_api_profile_id", value={"id": rec.id}))
        else:
            st.value = {"id": rec.id}
        default_id = rec.id
    await db.commit()
    return {"ok": True, "item": _fmt_api_profile(rec, default_id)}


@router.patch("/api-profiles/{profile_id}")
async def update_api_profile(
    profile_id: str,
    body: ApiProfilePatchPayload,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    rec = await db.scalar(
        select(ApiProfile).where(
            ApiProfile.id == profile_id,
            or_(ApiProfile.tenant_id == ctx.tenant_id, ApiProfile.is_system.is_(True)),
        )
    )
    if rec is None:
        raise HTTPException(status_code=404, detail="API 配置不存在")
    if rec.is_system:
        raise HTTPException(status_code=403, detail="系统自带 API 配置不可修改，仅平台超级管理员可维护；您可以自行新增自定义 API")
    if body.name is not None and body.name.strip():
        rec.name = body.name.strip()
    if body.api_id is not None:
        rec.api_id = int(body.api_id)
    if body.api_hash is not None and body.api_hash.strip():
        rec.api_hash = body.api_hash.strip()
    if body.device_model is not None:
        rec.device_model = body.device_model.strip() or "Desktop"
    if body.system_version is not None:
        rec.system_version = body.system_version.strip()
    if body.app_version is not None:
        rec.app_version = body.app_version.strip()
    if body.lang_code is not None:
        rec.lang_code = body.lang_code.strip() or "en"
    if body.system_lang_code is not None:
        rec.system_lang_code = body.system_lang_code.strip() or "en"
    if body.lang_pack is not None:
        rec.lang_pack = body.lang_pack.strip()
    if body.note is not None:
        rec.note = body.note.strip()
    default_id = await _get_tenant_default_api_id(db, ctx.tenant_id)
    if body.is_default:
        st = await db.get(TenantSetting, (ctx.tenant_id, "default_api_profile_id"))
        if st is None:
            db.add(TenantSetting(tenant_id=ctx.tenant_id, key="default_api_profile_id", value={"id": rec.id}))
        else:
            st.value = {"id": rec.id}
        default_id = rec.id
    await db.commit()
    return {"ok": True, "item": _fmt_api_profile(rec, default_id)}


@router.post("/api-profiles/{profile_id}/set-default")
async def set_default_api_profile(
    profile_id: str,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    rec = await db.scalar(
        select(ApiProfile).where(
            ApiProfile.id == profile_id,
            or_(ApiProfile.tenant_id == ctx.tenant_id, ApiProfile.is_system.is_(True)),
        )
    )
    if rec is None:
        raise HTTPException(status_code=404, detail="API 配置不存在")
    st = await db.get(TenantSetting, (ctx.tenant_id, "default_api_profile_id"))
    if st is None:
        db.add(TenantSetting(tenant_id=ctx.tenant_id, key="default_api_profile_id", value={"id": rec.id}))
    else:
        st.value = {"id": rec.id}
    await db.commit()
    return {"ok": True, "default_id": rec.id}


@router.delete("/api-profiles/{profile_id}")
async def delete_api_profile(
    profile_id: str,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    rec = await db.scalar(
        select(ApiProfile).where(
            ApiProfile.id == profile_id,
            or_(ApiProfile.tenant_id == ctx.tenant_id, ApiProfile.is_system.is_(True)),
        )
    )
    if rec is None:
        raise HTTPException(status_code=404, detail="API 配置不存在")
    if rec.is_system:
        raise HTTPException(status_code=403, detail="系统自带 API 配置受平台保护，不可删除")
    await db.delete(rec)
    await db.commit()
    return {"ok": True}


@router.get("/risk-templates")
async def list_risk_templates(
    ctx: Annotated[AuthContext, Depends(get_current_ctx)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    rows = (
        await db.scalars(
            select(RiskTemplate)
            .where(or_(RiskTemplate.tenant_id == ctx.tenant_id, RiskTemplate.is_system.is_(True)))
            .order_by(RiskTemplate.is_system.desc(), RiskTemplate.sort_order.asc(), RiskTemplate.created_at.asc())
        )
    ).all()
    return {"items": [_fmt_risk_template(r) for r in rows]}


@router.post("/risk-templates", status_code=status.HTTP_201_CREATED)
async def create_risk_template(
    body: RiskTemplatePayload,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    clean_key = body.key.strip() or f"custom_{secrets.token_hex(4)}"
    rec = RiskTemplate(
        tenant_id=ctx.tenant_id,
        is_system=False,
        key=clean_key,
        name=body.name.strip(),
        dm_hour=int(body.dm_hour),
        dm_day=int(body.dm_day),
        dm_interval_seconds=int(body.dm_interval_seconds),
        join_day=int(body.join_day),
        gmsg_hour=int(body.gmsg_hour),
        gmsg_day=int(body.gmsg_day),
        cross_group_interval_seconds=int(body.cross_group_interval_seconds),
        passive_reply_unlimited=bool(body.passive_reply_unlimited),
        note=body.note.strip(),
        color=body.color.strip() or "#0F6CBD",
        sort_order=200,
    )
    db.add(rec)
    await db.commit()
    return {"ok": True, "item": _fmt_risk_template(rec)}


@router.post("/risk-templates/{template_id}/duplicate", status_code=status.HTTP_201_CREATED)
async def duplicate_risk_template(
    template_id: str,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    src = await db.scalar(
        select(RiskTemplate).where(
            RiskTemplate.id == template_id,
            or_(RiskTemplate.tenant_id == ctx.tenant_id, RiskTemplate.is_system.is_(True)),
        )
    )
    if src is None:
        raise HTTPException(status_code=404, detail="风控模板不存在")
    rec = RiskTemplate(
        tenant_id=ctx.tenant_id,
        is_system=False,
        key=f"custom_{secrets.token_hex(4)}",
        name=f"{src.name}（副本）"[:120],
        dm_hour=src.dm_hour,
        dm_day=src.dm_day,
        dm_interval_seconds=src.dm_interval_seconds,
        join_day=src.join_day,
        gmsg_hour=src.gmsg_hour,
        gmsg_day=src.gmsg_day,
        cross_group_interval_seconds=src.cross_group_interval_seconds,
        passive_reply_unlimited=src.passive_reply_unlimited,
        note=src.note,
        color=src.color,
        sort_order=200,
    )
    db.add(rec)
    await db.commit()
    return {"ok": True, "item": _fmt_risk_template(rec)}


@router.patch("/risk-templates/{template_id}")
async def update_risk_template(
    template_id: str,
    body: RiskTemplatePatchPayload,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    rec = await db.scalar(
        select(RiskTemplate).where(
            RiskTemplate.id == template_id,
            or_(RiskTemplate.tenant_id == ctx.tenant_id, RiskTemplate.is_system.is_(True)),
        )
    )
    if rec is None:
        raise HTTPException(status_code=404, detail="风控模板不存在")
    if rec.is_system:
        raise HTTPException(status_code=403, detail="系统自带风控模板不可修改，可先点击「复制」生成自定义模板再调整")
    if body.name is not None and body.name.strip():
        rec.name = body.name.strip()
    if body.dm_hour is not None:
        rec.dm_hour = int(body.dm_hour)
    if body.dm_day is not None:
        rec.dm_day = int(body.dm_day)
    if body.dm_interval_seconds is not None:
        rec.dm_interval_seconds = int(body.dm_interval_seconds)
    if body.join_day is not None:
        rec.join_day = int(body.join_day)
    if body.gmsg_hour is not None:
        rec.gmsg_hour = int(body.gmsg_hour)
    if body.gmsg_day is not None:
        rec.gmsg_day = int(body.gmsg_day)
    if body.cross_group_interval_seconds is not None:
        rec.cross_group_interval_seconds = int(body.cross_group_interval_seconds)
    if body.passive_reply_unlimited is not None:
        rec.passive_reply_unlimited = bool(body.passive_reply_unlimited)
    if body.note is not None:
        rec.note = body.note.strip()
    if body.color is not None and body.color.strip():
        rec.color = body.color.strip()
    await db.commit()
    return {"ok": True, "item": _fmt_risk_template(rec)}


@router.delete("/risk-templates/{template_id}")
async def delete_risk_template(
    template_id: str,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    rec = await db.scalar(
        select(RiskTemplate).where(
            RiskTemplate.id == template_id,
            or_(RiskTemplate.tenant_id == ctx.tenant_id, RiskTemplate.is_system.is_(True)),
        )
    )
    if rec is None:
        raise HTTPException(status_code=404, detail="风控模板不存在")
    if rec.is_system:
        raise HTTPException(status_code=403, detail="系统自带风控模板受平台保护，不可删除")
    await db.delete(rec)
    await db.commit()
    return {"ok": True}


# =============================================================================
# WORKSPACE BILLING & 1-CLICK LICENSE CARD REDEMPTION
# =============================================================================
class RedeemCardRequest(BaseModel):
    code: str = Field(min_length=4, max_length=64)


@router.get("/workspace/billing")
async def get_workspace_billing(
    ctx: Annotated[AuthContext, Depends(get_current_ctx)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    tenant = await db.get(Tenant, ctx.tenant_id)
    sub = await db.scalar(select(Subscription).where(Subscription.tenant_id == ctx.tenant_id))
    plan = await db.get(Plan, sub.plan_code) if sub else None
    quotas = compute_effective_quotas(plan, sub, tenant)
    ops = await load_operations_settings(db)
    expiry = get_subscription_expiry_state(sub, grace_days=ops["grace_days"])
    support = await resolve_tenant_support_contact(db, tenant)
    orders = (
        await db.scalars(
            select(CommercialOrder)
            .where(CommercialOrder.tenant_id == ctx.tenant_id)
            .order_by(CommercialOrder.created_at.desc())
            .limit(30)
        )
    ).all()
    plans = (await db.scalars(select(Plan).order_by(Plan.price_cents.asc()))).all()
    return {
        "subscription": {
            "plan_code": sub.plan_code if sub else "free",
            "plan_name": plan.name if plan else "体验版",
            "status": sub.status if sub else "active",
            "current_period_end": expiry["period_end"],
            "days_left": expiry["days_left"],
            "expired": expiry["expired"],
            "in_grace": expiry["in_grace"],
            "quotas": quotas,
            "addon_expires_at": tenant.addon_expires_at.isoformat() if (tenant and tenant.addon_expires_at) else None,
        },
        "support": {
            **support,
            "backup_domains": ops["backup_domains"],
            "usdt_trc20_receiver": ops["usdt_trc20_receiver"],
        },
        "plans": [
            {
                "code": p.code,
                "name": p.name,
                "price_cents": p.price_cents,
                "price_usdt": round(float(getattr(p, "price_usdt", 0.0) or 0.0), 2),
                "max_accounts": p.max_accounts,
                "max_running_tasks": p.max_running_tasks,
                "max_members": p.max_members,
            }
            for p in plans
        ],
        "orders": [
            {
                "id": o.id,
                "order_no": o.order_no,
                "order_type": o.order_type,
                "plan_code": o.plan_code,
                "grant_days": o.grant_days,
                "amount_usdt": round(float(o.amount_usdt or 0.0), 2),
                "amount_cny": round(float(o.amount_cny or 0.0), 2),
                "pay_method": o.pay_method,
                "card_code": o.card_code,
                "tx_hash": o.tx_hash,
                "status": o.status,
                "note": o.note,
                "created_at": o.created_at.isoformat() if o.created_at else "",
            }
            for o in orders
        ],
    }


@router.post("/workspace/redeem-card")
async def redeem_workspace_card(
    body: RedeemCardRequest,
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    clean_code = body.code.strip().upper()
    card = await db.scalar(select(LicenseCard).where(LicenseCard.code == clean_code))
    if card is None:
        raise HTTPException(status_code=404, detail="卡密不存在，请检查输入是否正确")
    tenant = await db.get(Tenant, ctx.tenant_id)
    sub = await db.scalar(select(Subscription).where(Subscription.tenant_id == ctx.tenant_id))
    if tenant is None or sub is None:
        raise HTTPException(status_code=404, detail="工作空间或订阅记录不存在")
    try:
        order, _comm, summary = await apply_card_redemption(db, tenant, sub, card, ctx.email)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    await db.commit()
    return {
        "ok": True,
        "message": summary,
        "order_no": order.order_no,
        "plan_code": sub.plan_code,
        "current_period_end": sub.current_period_end.isoformat() if sub.current_period_end else "",
    }
