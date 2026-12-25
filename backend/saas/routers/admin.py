from __future__ import annotations

import re
import secrets
from datetime import datetime, timedelta, timezone
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from saas.commerce import (
    estimate_face_value_usdt,
    generate_card_code,
    generate_order_no,
    get_subscription_expiry_state,
    load_operations_settings,
    read_host_resource_snapshot,
    run_expiry_sweep_once,
    settle_agent_commission,
)
from saas.database import clear_tenant_context, get_db, set_tenant_context
from saas.deps import (
    OPERATOR_OVERRIDABLE_PERMS,
    ROLE_LABELS,
    VALID_ROLES,
    AuthContext,
    compute_effective_quotas,
    get_current_ctx,
    require_owner,
    require_permission,
    require_superadmin,
)
from saas.models import (
    Account,
    AdminAuditLog,
    AgentCommissionLog,
    AgentProfile,
    AgentWithdrawal,
    ApiProfile,
    CommercialOrder,
    EventLog,
    InviteCode,
    LicenseCard,
    Plan,
    PlatformSetting,
    ProxyServer,
    RefreshToken,
    RiskTemplate,
    Subscription,
    SupportAccessGrant,
    SystemAnnouncement,
    TgResource,
    Task,
    Tenant,
    TenantMembership,
    User,
    utcnow,
)
from saas.runtime.ai_engine import (
    PROVIDER_DEFAULTS,
    current_ai_month,
    effective_sub_ai_tokens_used,
    load_system_ai_config,
    save_system_ai_config,
    test_system_ai_connection,
)
from saas.runtime.proxy_engine import (
    DEFAULT_SYSTEM_PROXY_PROBE_CONFIG,
    make_route_id,
    proxy_gateway,
    refresh_subscription_proxy,
    stop_tenant_proxy_gateway,
    system_proxy_probe,
    test_single_proxy_real,
    test_single_subscription_node_real,
)
from saas.runtime.task_engine import task_executor
from saas.runtime.telegram_pool import telegram_pool
from saas.security import create_access_token, encrypt_secret_bytes, hash_password
from saas.seed import ensure_default_plans, init_new_tenant_defaults

router = APIRouter(prefix="/api/saas", tags=["admin_and_rbac"])


def _gen_invite_code(prefix: str = "SC") -> str:
    body = secrets.token_hex(4).upper()
    return f"{prefix}-{body[:4]}-{body[4:]}"


def _make_slug(name: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:32] or "workspace"
    return f"{base}-{secrets.token_hex(3)}"


def _ensure_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def _record_audit(
    db: AsyncSession,
    *,
    actor_user_id: str | None,
    actor_email: str,
    action: str,
    target_type: str,
    target_id: str = "",
    target_label: str = "",
    details: dict[str, Any] | None = None,
) -> None:
    db.add(
        AdminAuditLog(
            actor_user_id=actor_user_id,
            actor_email=actor_email,
            action=action,
            target_type=target_type,
            target_id=str(target_id or "")[:64],
            target_label=str(target_label or "")[:195],
            details=details or {},
        )
    )


# =============================================================================
# PART A: WORKSPACE TEAM MANAGEMENT, TEAM INVITE CODES & CUSTOMER SUPPORT CONSENT
# =============================================================================
class WorkspaceMemberAddRequest(BaseModel):
    email: str = Field(min_length=4, max_length=200)
    role: str = Field(default="operator")
    display_name: str = Field(default="", max_length=120)
    password: str = Field(default="", max_length=128)
    permissions_override: dict[str, bool] = Field(default_factory=dict)


class WorkspaceMemberUpdateRequest(BaseModel):
    role: str | None = None
    permissions_override: dict[str, bool] | None = None


class WorkspaceInviteCreateRequest(BaseModel):
    role: str = Field(default="operator")
    max_uses: int = Field(default=1, ge=1, le=50)
    expire_hours: int = Field(default=72, ge=1, le=720)
    note: str = Field(default="", max_length=200)


class SupportGrantCreateRequest(BaseModel):
    duration_hours: int = Field(default=4, ge=1, le=72)
    mode: str = Field(default="readonly", pattern="^(readonly|assist)$")
    reason: str = Field(default="", max_length=500)


@router.get("/workspace/members")
async def list_workspace_members(
    ctx: Annotated[AuthContext, Depends(get_current_ctx)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    sub = await db.scalar(select(Subscription).where(Subscription.tenant_id == ctx.tenant_id))
    plan = await db.get(Plan, sub.plan_code) if sub else None
    quotas = compute_effective_quotas(plan, sub)

    rows = (
        await db.execute(
            select(TenantMembership, User)
            .join(User, User.id == TenantMembership.user_id)
            .where(TenantMembership.tenant_id == ctx.tenant_id)
            .order_by(TenantMembership.created_at.asc())
        )
    ).all()
    members = [
        {
            "id": m.id,
            "user_id": u.id,
            "email": u.email,
            "display_name": u.display_name or u.email.split("@")[0],
            "role": m.role,
            "role_label": ROLE_LABELS.get(m.role, m.role),
            "permissions_override": m.permissions_override or {},
            "is_active": bool(u.is_active),
            "last_login_at": u.last_login_at.isoformat() if u.last_login_at else None,
            "created_at": m.created_at.isoformat() if m.created_at else "",
        }
        for m, u in rows
    ]

    invites = (
        await db.scalars(
            select(InviteCode)
            .where(InviteCode.kind == "tenant_member", InviteCode.tenant_id == ctx.tenant_id)
            .order_by(InviteCode.created_at.desc())
            .limit(30)
        )
    ).all()
    now = utcnow()
    invite_items = [
        {
            "id": inv.id,
            "code": inv.code,
            "role": inv.role,
            "role_label": ROLE_LABELS.get(inv.role, inv.role),
            "max_uses": inv.max_uses,
            "used_count": inv.used_count,
            "revoked": bool(inv.revoked),
            "expired": bool(inv.expires_at and _ensure_utc(inv.expires_at) <= now),
            "expires_at": inv.expires_at.isoformat() if inv.expires_at else None,
            "note": inv.note,
            "created_at": inv.created_at.isoformat() if inv.created_at else "",
        }
        for inv in invites
    ]
    return {
        "max_members": quotas["max_members"],
        "members_count": len(members),
        "members": members,
        "invites": invite_items,
    }


@router.post("/workspace/members", status_code=status.HTTP_201_CREATED)
async def add_workspace_member(
    body: WorkspaceMemberAddRequest,
    ctx: Annotated[AuthContext, Depends(require_permission("members.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    role = body.role.strip()
    if role not in VALID_ROLES:
        raise HTTPException(status_code=400, detail="无效的角色类型")
    if role == "owner" and ctx.role != "owner":
        raise HTTPException(status_code=403, detail="仅空间拥有者可指定拥有者角色")

    sub = await db.scalar(select(Subscription).where(Subscription.tenant_id == ctx.tenant_id))
    plan = await db.get(Plan, sub.plan_code) if sub else None
    quotas = compute_effective_quotas(plan, sub)
    cur_count = int(
        (await db.scalar(select(func.count(TenantMembership.id)).where(TenantMembership.tenant_id == ctx.tenant_id))) or 0
    )
    if cur_count >= quotas["max_members"]:
        raise HTTPException(
            status_code=400,
            detail=f"当前工作空间成员席位已达上限（{cur_count}/{quotas['max_members']} 人），请升级套餐或联系管理员提额",
        )

    email = body.email.strip().lower()
    if "@" not in email or "." not in email.split("@")[-1]:
        raise HTTPException(status_code=400, detail="请输入有效的成员邮箱")

    user = await db.scalar(select(User).where(User.email == email))
    created_new_user = False
    if user is None:
        if len(body.password.strip()) < 8:
            raise HTTPException(
                status_code=400,
                detail="该邮箱尚未注册，请为其设置至少 8 位初始密码直接开户，或生成团队邀请码发给对方注册",
            )
        user = User(
            email=email,
            password_hash=hash_password(body.password.strip()),
            display_name=body.display_name.strip() or email.split("@")[0],
        )
        db.add(user)
        await db.flush()
        created_new_user = True
    else:
        exists_mem = await db.scalar(
            select(TenantMembership).where(
                TenantMembership.tenant_id == ctx.tenant_id,
                TenantMembership.user_id == user.id,
            )
        )
        if exists_mem is not None:
            raise HTTPException(status_code=409, detail="该用户已是当前工作空间成员")

    clean_override = {
        k: bool(v)
        for k, v in (body.permissions_override or {}).items()
        if k in OPERATOR_OVERRIDABLE_PERMS
    } if role == "operator" else {}

    mem = TenantMembership(
        tenant_id=ctx.tenant_id,
        user_id=user.id,
        role=role,
        permissions_override=clean_override,
    )
    db.add(mem)
    db.add(
        EventLog(
            tenant_id=ctx.tenant_id,
            level="info",
            event_type="MEMBER_ADDED",
            message=f"{ctx.email} 添加成员 {user.email}（角色：{ROLE_LABELS.get(role, role)}）",
        )
    )
    await db.commit()
    return {
        "ok": True,
        "created_new_user": created_new_user,
        "member": {
            "id": mem.id,
            "user_id": user.id,
            "email": user.email,
            "display_name": user.display_name,
            "role": mem.role,
            "permissions_override": mem.permissions_override or {},
        },
    }


@router.patch("/workspace/members/{user_id}")
async def update_workspace_member(
    user_id: str,
    body: WorkspaceMemberUpdateRequest,
    ctx: Annotated[AuthContext, Depends(require_permission("members.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    mem = await db.scalar(
        select(TenantMembership).where(
            TenantMembership.tenant_id == ctx.tenant_id,
            TenantMembership.user_id == user_id,
        )
    )
    if mem is None:
        raise HTTPException(status_code=404, detail="成员不存在")
    if mem.role == "owner" and ctx.role != "owner":
        raise HTTPException(status_code=403, detail="无权修改空间拥有者的权限")

    if body.role is not None:
        new_role = body.role.strip()
        if new_role not in VALID_ROLES:
            raise HTTPException(status_code=400, detail="无效的角色类型")
        if new_role == "owner" and ctx.role != "owner":
            raise HTTPException(status_code=403, detail="仅空间拥有者可授予拥有者角色")
        if mem.role == "owner" and new_role != "owner":
            owners_cnt = int(
                (
                    await db.scalar(
                        select(func.count(TenantMembership.id)).where(
                            TenantMembership.tenant_id == ctx.tenant_id,
                            TenantMembership.role == "owner",
                        )
                    )
                )
                or 0
            )
            if owners_cnt <= 1:
                raise HTTPException(status_code=400, detail="工作空间至少需保留 1 位拥有者，无法降级")
        mem.role = new_role

    if body.permissions_override is not None:
        if mem.role == "operator":
            mem.permissions_override = {
                k: bool(v)
                for k, v in body.permissions_override.items()
                if k in OPERATOR_OVERRIDABLE_PERMS
            }
        else:
            mem.permissions_override = {}

    target_user = await db.get(User, user_id)
    db.add(
        EventLog(
            tenant_id=ctx.tenant_id,
            level="info",
            event_type="MEMBER_ROLE_UPDATED",
            message=f"{ctx.email} 调整成员 {target_user.email if target_user else user_id} 为「{ROLE_LABELS.get(mem.role, mem.role)}」",
        )
    )
    await db.commit()
    return {"ok": True, "user_id": user_id, "role": mem.role, "permissions_override": mem.permissions_override or {}}


@router.delete("/workspace/members/{user_id}")
async def remove_workspace_member(
    user_id: str,
    ctx: Annotated[AuthContext, Depends(require_permission("members.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    mem = await db.scalar(
        select(TenantMembership).where(
            TenantMembership.tenant_id == ctx.tenant_id,
            TenantMembership.user_id == user_id,
        )
    )
    if mem is None:
        raise HTTPException(status_code=404, detail="成员不存在")
    if mem.role == "owner":
        if ctx.role != "owner":
            raise HTTPException(status_code=403, detail="无权移除空间拥有者")
        owners_cnt = int(
            (
                await db.scalar(
                    select(func.count(TenantMembership.id)).where(
                        TenantMembership.tenant_id == ctx.tenant_id,
                        TenantMembership.role == "owner",
                    )
                )
            )
            or 0
        )
        if owners_cnt <= 1:
            raise HTTPException(status_code=400, detail="不能移除最后一个空间拥有者")

    target_user = await db.get(User, user_id)
    await db.delete(mem)
    await db.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == user_id, RefreshToken.tenant_id == ctx.tenant_id)
        .values(revoked=True)
    )
    db.add(
        EventLog(
            tenant_id=ctx.tenant_id,
            level="warn",
            event_type="MEMBER_REMOVED",
            message=f"{ctx.email} 移除了成员 {target_user.email if target_user else user_id}",
        )
    )
    await db.commit()
    return {"ok": True}



# =============================================================================
# SUPERADMIN COMMERCIAL OPS: CARDS, ORDERS, AGENTS, WITHDRAWALS, HEALTH & OPS
# =============================================================================
class AdminGenerateCardsRequest(BaseModel):
    card_type: str = Field(default="renew", pattern="^(register|renew|upgrade|addon)$")
    plan_code: str = Field(default="pro", max_length=32)
    grant_days: int = Field(default=30, ge=1, le=1095)
    addon_accounts: int = Field(default=0, ge=0, le=5000)
    addon_tasks: int = Field(default=0, ge=0, le=200)
    addon_members: int = Field(default=0, ge=0, le=200)
    face_value_usdt: float | None = Field(default=None, ge=0)
    agent_id: str | None = None
    count: int = Field(default=1, ge=1, le=100)
    expire_days: int = Field(default=90, ge=1, le=730)
    prefix: str = Field(default="SC", max_length=12)
    note: str = Field(default="", max_length=240)


class AdminManualOrderRequest(BaseModel):
    tenant_id: str = Field(min_length=4, max_length=64)
    order_type: str = Field(default="renew", pattern="^(register|renew|upgrade|addon)$")
    plan_code: str = Field(default="pro", max_length=32)
    grant_days: int = Field(default=30, ge=0, le=1095)
    addon_accounts: int = Field(default=0, ge=0, le=5000)
    addon_tasks: int = Field(default=0, ge=0, le=200)
    addon_members: int = Field(default=0, ge=0, le=200)
    amount_usdt: float = Field(default=0.0, ge=0)
    amount_cny: float = Field(default=0.0, ge=0)
    currency: str = Field(default="USDT", pattern="^(USDT|CNY)$")
    pay_method: str = Field(default="usdt_trc20", max_length=32)
    tx_hash: str = Field(default="", max_length=160)
    is_first_order: bool = False
    note: str = Field(default="", max_length=300)


class AdminCreateAgentRequest(BaseModel):
    email: str = Field(min_length=4, max_length=200)
    password: str = Field(default="", max_length=128)  # required only if user email doesn't exist yet
    name: str = Field(min_length=1, max_length=120)
    code: str = Field(default="", max_length=32)
    mode: str = Field(default="both", pattern="^(both|commission|wholesale)$")
    first_order_rate: float = Field(default=0.30, ge=0.0, le=0.8)
    renewal_rate: float = Field(default=0.20, ge=0.0, le=0.8)
    wholesale_discount: float = Field(default=0.65, ge=0.1, le=1.0)
    usdt_trc20_address: str = Field(default="", max_length=128)
    support_contact: str = Field(default="", max_length=255)
    note: str = Field(default="", max_length=400)


class AdminUpdateAgentRequest(BaseModel):
    name: str | None = Field(default=None, max_length=120)
    mode: str | None = Field(default=None, pattern="^(both|commission|wholesale)$")
    status: str | None = Field(default=None, pattern="^(active|frozen)$")
    first_order_rate: float | None = Field(default=None, ge=0.0, le=0.8)
    renewal_rate: float | None = Field(default=None, ge=0.0, le=0.8)
    wholesale_discount: float | None = Field(default=None, ge=0.1, le=1.0)
    usdt_trc20_address: str | None = Field(default=None, max_length=128)
    support_contact: str | None = Field(default=None, max_length=255)
    note: str | None = Field(default=None, max_length=400)


class AdminAgentTopupRequest(BaseModel):
    amount_usdt: float = Field(gt=0, le=1000000)
    tx_hash: str = Field(default="", max_length=160)
    note: str = Field(default="", max_length=255)


class AdminProcessWithdrawalRequest(BaseModel):
    action: str = Field(pattern="^(approve|reject)$")
    tx_hash: str = Field(default="", max_length=160)
    admin_note: str = Field(default="", max_length=300)


class AdminAnnouncementRequest(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    content: str = Field(default="", max_length=2000)
    level: str = Field(default="info", pattern="^(info|warn|danger)$")
    display_mode: str = Field(default="banner", pattern="^(banner|popup)$")
    is_active: bool = True


class AdminOperationsSettingsRequest(BaseModel):
    support_contact: str | None = Field(default=None, max_length=255)
    backup_domains: list[str] | None = None
    grace_days: int | None = Field(default=None, ge=0, le=30)
    sleep_after_expired_days: int | None = Field(default=None, ge=1, le=90)
    usdt_trc20_receiver: str | None = Field(default=None, max_length=128)
    default_first_order_rate: float | None = Field(default=None, ge=0.0, le=0.8)
    default_renewal_rate: float | None = Field(default=None, ge=0.0, le=0.8)
    default_wholesale_discount: float | None = Field(default=None, ge=0.1, le=1.0)
    maintenance_notice: str | None = Field(default=None, max_length=500)


def _fmt_admin_card(c: LicenseCard, agent_code: str = "") -> dict[str, Any]:
    return {
        "id": c.id,
        "code": c.code,
        "batch_no": c.batch_no,
        "card_type": c.card_type,
        "plan_code": c.plan_code,
        "grant_days": c.grant_days,
        "addon_accounts": c.addon_accounts,
        "addon_tasks": c.addon_tasks,
        "addon_members": c.addon_members,
        "face_value_usdt": round(float(c.face_value_usdt or 0.0), 2),
        "wholesale_cost_usdt": round(float(c.wholesale_cost_usdt or 0.0), 2),
        "agent_id": c.agent_id,
        "agent_code": agent_code,
        "status": c.status,
        "redeemed_by_tenant_id": c.redeemed_by_tenant_id,
        "redeemed_by_email": c.redeemed_by_email,
        "redeemed_at": c.redeemed_at.isoformat() if c.redeemed_at else None,
        "expires_at": c.expires_at.isoformat() if c.expires_at else None,
        "note": c.note,
        "created_at": c.created_at.isoformat() if c.created_at else "",
    }


@router.get("/admin/cards")
async def admin_list_cards(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
    status_filter: str = Query(default="all", alias="status"),
    card_type: str = Query(default="all"),
    q: str = Query(default=""),
) -> dict:
    await clear_tenant_context(db)
    stmt = select(LicenseCard)
    if status_filter != "all":
        stmt = stmt.where(LicenseCard.status == status_filter)
    if card_type != "all":
        stmt = stmt.where(LicenseCard.card_type == card_type)
    if q.strip():
        pat = f"%{q.strip()}%"
        stmt = stmt.where(
            LicenseCard.code.ilike(pat) | LicenseCard.batch_no.ilike(pat) | LicenseCard.redeemed_by_email.ilike(pat) | LicenseCard.note.ilike(pat)
        )
    rows = (await db.scalars(stmt.order_by(LicenseCard.created_at.desc()).limit(250))).all()
    ag_map = {a.id: a.code for a in (await db.scalars(select(AgentProfile))).all()}
    return {
        "items": [_fmt_admin_card(c, ag_map.get(c.agent_id or "", "")) for c in rows],
        "total": len(rows),
    }


@router.post("/admin/cards/generate", status_code=status.HTTP_201_CREATED)
async def admin_generate_cards(
    body: AdminGenerateCardsRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    await ensure_default_plans(db)
    plan = await db.get(Plan, body.plan_code) if body.card_type != "addon" else None
    if body.card_type != "addon" and plan is None:
        raise HTTPException(status_code=400, detail="套餐不存在")
    if body.card_type == "addon" and (body.addon_accounts + body.addon_tasks + body.addon_members) <= 0:
        raise HTTPException(status_code=400, detail="扩容卡密至少需要填写 1 项增量配额")

    ag: AgentProfile | None = None
    if body.agent_id:
        ag = await db.get(AgentProfile, body.agent_id)
        if ag is None:
            raise HTTPException(status_code=404, detail="指定归属代理不存在")

    face = (
        round(float(body.face_value_usdt), 2)
        if body.face_value_usdt is not None
        else estimate_face_value_usdt(
            plan, body.card_type, body.grant_days, body.addon_accounts, body.addon_tasks, body.addon_members
        )
    )
    prefix = ag.code if ag else (body.prefix.strip() or "SC")
    batch_no = f"ADM-{utcnow().strftime('%Y%m%d%H%M')}"
    exp_at = utcnow() + timedelta(days=body.expire_days)

    created: list[LicenseCard] = []
    for _ in range(body.count):
        c = LicenseCard(
            code=generate_card_code(prefix=prefix, card_type=body.card_type),
            batch_no=batch_no,
            card_type=body.card_type,
            plan_code=body.plan_code if body.card_type != "addon" else "pro",
            grant_days=body.grant_days,
            addon_accounts=body.addon_accounts,
            addon_tasks=body.addon_tasks,
            addon_members=body.addon_members,
            face_value_usdt=face,
            wholesale_cost_usdt=0.0,
            agent_id=ag.id if ag else None,
            status="unused",
            expires_at=exp_at,
            note=body.note.strip(),
            created_by=ctx.user_id,
        )
        db.add(c)
        created.append(c)

    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="LICENSE_CARDS_GENERATED",
        target_type="license_card",
        target_id=batch_no,
        target_label=f"{body.card_type} × {body.count}",
        details={"plan_code": body.plan_code, "grant_days": body.grant_days, "face_value_usdt": face, "agent_id": body.agent_id},
    )
    await db.commit()
    return {
        "ok": True,
        "batch_no": batch_no,
        "items": [_fmt_admin_card(c, ag.code if ag else "") for c in created],
    }


@router.post("/admin/cards/{card_id}/revoke")
async def admin_revoke_card(
    card_id: str,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    card = await db.get(LicenseCard, card_id)
    if card is None:
        raise HTTPException(status_code=404, detail="卡密不存在")
    if card.status != "unused":
        raise HTTPException(status_code=400, detail="仅未核销卡密可作废")
    card.status = "revoked"
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="LICENSE_CARD_REVOKED",
        target_type="license_card",
        target_id=card.id,
        target_label=card.code,
    )
    await db.commit()
    return {"ok": True}


@router.get("/admin/orders")
async def admin_list_orders(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
    limit: int = Query(default=150, ge=1, le=500),
) -> dict:
    await clear_tenant_context(db)
    rows = (
        await db.scalars(select(CommercialOrder).order_by(CommercialOrder.created_at.desc()).limit(limit))
    ).all()
    ag_map = {a.id: a.code for a in (await db.scalars(select(AgentProfile))).all()}

    now = utcnow()
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)

    all_paid = (
        await db.scalars(select(CommercialOrder).where(CommercialOrder.status == "paid"))
    ).all()
    total_usdt = 0.0
    month_usdt = 0.0
    today_usdt = 0.0
    total_comm = 0.0
    for o in all_paid:
        amt = float(o.amount_usdt or 0.0)
        cm = float(o.commission_usdt or 0.0)
        total_usdt += amt
        total_comm += cm
        cdt = o.created_at if (o.created_at and o.created_at.tzinfo) else (o.created_at.replace(tzinfo=timezone.utc) if o.created_at else now)
        if cdt >= month_start:
            month_usdt += amt
        if cdt >= day_start:
            today_usdt += amt

    pending_wd = float(
        (
            await db.scalar(
                select(func.coalesce(func.sum(AgentWithdrawal.amount_usdt), 0.0)).where(
                    AgentWithdrawal.status == "pending"
                )
            )
        )
        or 0.0
    )

    return {
        "summary": {
            "today_usdt": round(today_usdt, 2),
            "month_usdt": round(month_usdt, 2),
            "total_usdt": round(total_usdt, 2),
            "total_commission_usdt": round(total_comm, 2),
            "net_revenue_usdt": round(total_usdt - total_comm, 2),
            "pending_withdrawals_usdt": round(pending_wd, 2),
        },
        "items": [
            {
                "id": o.id,
                "order_no": o.order_no,
                "tenant_id": o.tenant_id,
                "tenant_name": o.tenant_name,
                "agent_id": o.agent_id,
                "agent_code": ag_map.get(o.agent_id or "", ""),
                "order_type": o.order_type,
                "plan_code": o.plan_code,
                "grant_days": o.grant_days,
                "amount_usdt": round(float(o.amount_usdt or 0.0), 2),
                "amount_cny": round(float(o.amount_cny or 0.0), 2),
                "currency": o.currency,
                "pay_method": o.pay_method,
                "tx_hash": o.tx_hash,
                "card_code": o.card_code,
                "status": o.status,
                "commission_usdt": round(float(o.commission_usdt or 0.0), 2),
                "note": o.note,
                "operator_email": o.operator_email,
                "created_at": o.created_at.isoformat() if o.created_at else "",
            }
            for o in rows
        ],
    }


@router.post("/admin/orders/manual", status_code=status.HTTP_201_CREATED)
async def admin_create_manual_order(
    body: AdminManualOrderRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    """Record a confirmed manual USDT/CNY payment, extend/upgrade workspace, and auto-settle agent commission."""
    await clear_tenant_context(db)
    tenant = await db.get(Tenant, body.tenant_id)
    if tenant is None:
        raise HTTPException(status_code=404, detail="目标工作空间不存在")
    sub = await db.scalar(select(Subscription).where(Subscription.tenant_id == tenant.id))
    if sub is None:
        raise HTTPException(status_code=404, detail="该工作空间缺少订阅记录")

    now = utcnow()
    if body.order_type in {"register", "renew", "upgrade"}:
        plan = await db.get(Plan, body.plan_code)
        if plan is None:
            raise HTTPException(status_code=400, detail="套餐不存在")
        cur_end = sub.current_period_end
        if cur_end is not None and cur_end.tzinfo is None:
            cur_end = cur_end.replace(tzinfo=timezone.utc)
        base_dt = cur_end if (cur_end and cur_end > now) else now
        if body.order_type in {"register", "upgrade"} or sub.plan_code == "free":
            sub.plan_code = plan.code
        if body.grant_days > 0:
            sub.current_period_end = base_dt + timedelta(days=body.grant_days)
        sub.status = "active"
    elif body.order_type == "addon":
        cur_ae = tenant.addon_expires_at
        if cur_ae is not None and cur_ae.tzinfo is None:
            cur_ae = cur_ae.replace(tzinfo=timezone.utc)
        base_ae = cur_ae if (cur_ae and cur_ae > now) else now
        if cur_ae is None or cur_ae <= now:
            tenant.extra_accounts = 0
            tenant.extra_running_tasks = 0
            tenant.extra_members = 0
        tenant.extra_accounts = int(tenant.extra_accounts or 0) + body.addon_accounts
        tenant.extra_running_tasks = int(tenant.extra_running_tasks or 0) + body.addon_tasks
        tenant.extra_members = int(tenant.extra_members or 0) + body.addon_members
        tenant.addon_expires_at = base_ae + timedelta(days=max(1, body.grant_days or 30))

    eff_usdt = round(
        float(body.amount_usdt) if body.amount_usdt > 0 else (float(body.amount_cny) / 7.2 if body.amount_cny > 0 else 0.0),
        2,
    )
    order = CommercialOrder(
        order_no=generate_order_no(),
        tenant_id=tenant.id,
        tenant_name=tenant.name,
        agent_id=tenant.referred_by_agent_id,
        order_type=body.order_type,
        plan_code=body.plan_code,
        grant_days=body.grant_days,
        amount_usdt=eff_usdt,
        amount_cny=round(float(body.amount_cny or 0.0), 2),
        currency=body.currency,
        pay_method=body.pay_method,
        tx_hash=body.tx_hash.strip(),
        status="paid",
        note=body.note.strip() or f"超管手工入账（{body.order_type}）",
        operator_email=ctx.email,
    )
    db.add(order)
    await db.flush()

    comm = await settle_agent_commission(
        db, tenant.referred_by_agent_id, order, tenant, is_first_order=bool(body.is_first_order)
    )
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="MANUAL_ORDER_CREATED",
        target_type="order",
        target_id=order.order_no,
        target_label=f"{tenant.name} ({eff_usdt:.2f} USDT)",
        details={"order_type": body.order_type, "plan_code": body.plan_code, "grant_days": body.grant_days, "commission_usdt": comm},
    )
    await db.commit()
    return {"ok": True, "order_no": order.order_no, "commission_usdt": comm}


@router.get("/admin/agents")
async def admin_list_agents(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    agents = (await db.scalars(select(AgentProfile).order_by(AgentProfile.created_at.desc()))).all()
    u_map = {u.id: u for u in (await db.scalars(select(User))).all()}
    cust_rows = (
        await db.execute(
            select(Tenant.referred_by_agent_id, func.count(Tenant.id))
            .where(Tenant.referred_by_agent_id.is_not(None))
            .group_by(Tenant.referred_by_agent_id)
        )
    ).all()
    cust_map = {str(aid): int(c) for aid, c in cust_rows}
    card_rows = (
        await db.execute(
            select(LicenseCard.agent_id, func.count(LicenseCard.id))
            .where(LicenseCard.agent_id.is_not(None))
            .group_by(LicenseCard.agent_id)
        )
    ).all()
    card_map = {str(aid): int(c) for aid, c in card_rows}
    return {
        "items": [
            {
                "id": a.id,
                "user_id": a.user_id,
                "email": u_map[a.user_id].email if a.user_id in u_map else "",
                "code": a.code,
                "name": a.name,
                "mode": a.mode,
                "status": a.status,
                "first_order_rate": float(a.first_order_rate),
                "renewal_rate": float(a.renewal_rate),
                "wholesale_discount": float(a.wholesale_discount),
                "prepaid_balance_usdt": round(float(a.prepaid_balance_usdt or 0.0), 2),
                "commission_balance_usdt": round(float(a.commission_balance_usdt or 0.0), 2),
                "total_earned_usdt": round(float(a.total_earned_usdt or 0.0), 2),
                "total_withdrawn_usdt": round(float(a.total_withdrawn_usdt or 0.0), 2),
                "usdt_trc20_address": a.usdt_trc20_address,
                "support_contact": a.support_contact,
                "note": a.note,
                "customers_count": cust_map.get(a.id, 0),
                "cards_count": card_map.get(a.id, 0),
                "created_at": a.created_at.isoformat() if a.created_at else "",
            }
            for a in agents
        ]
    }


@router.post("/admin/agents", status_code=status.HTTP_201_CREATED)
async def admin_create_agent(
    body: AdminCreateAgentRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    await ensure_default_plans(db)
    email = body.email.strip().lower()
    user = await db.scalar(select(User).where(User.email == email))
    if user is None:
        if len(body.password.strip()) < 8:
            raise HTTPException(status_code=400, detail="该邮箱尚未注册账号，请填写至少 8 位初始密码以便自动开户")
        user = User(
            email=email,
            password_hash=hash_password(body.password.strip()),
            display_name=body.name.strip(),
        )
        tenant = Tenant(name=f"{body.name.strip()}（代理空间）", slug=f"agent-{secrets.token_hex(4)}")
        db.add_all([user, tenant])
        await db.flush()
        db.add(TenantMembership(tenant_id=tenant.id, user_id=user.id, role="owner"))
        await init_new_tenant_defaults(db, tenant.id, seed_sample=False, plan_code="free", trial_days=365)

    dup_ag = await db.scalar(select(AgentProfile).where(AgentProfile.user_id == user.id))
    if dup_ag is not None:
        raise HTTPException(status_code=409, detail="该用户已经是渠道代理")

    raw_code = "".join(ch for ch in (body.code.strip() or f"AG{secrets.token_hex(2)}").upper() if ch.isalnum())[:16]
    if not raw_code:
        raw_code = f"AG{secrets.token_hex(3).upper()}"
    if await db.scalar(select(AgentProfile).where(AgentProfile.code == raw_code)) is not None:
        raise HTTPException(status_code=409, detail=f"代理推广码「{raw_code}」已被占用")

    ag = AgentProfile(
        user_id=user.id,
        code=raw_code,
        name=body.name.strip(),
        mode=body.mode,
        status="active",
        first_order_rate=round(float(body.first_order_rate), 4),
        renewal_rate=round(float(body.renewal_rate), 4),
        wholesale_discount=round(float(body.wholesale_discount), 4),
        usdt_trc20_address=body.usdt_trc20_address.strip(),
        support_contact=body.support_contact.strip(),
        note=body.note.strip(),
    )
    db.add(ag)
    await db.flush()
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="AGENT_CREATED",
        target_type="agent",
        target_id=ag.id,
        target_label=f"{ag.name} ({ag.code})",
        details={"email": email, "mode": ag.mode},
    )
    await db.commit()
    return {"ok": True, "id": ag.id, "code": ag.code}


@router.patch("/admin/agents/{agent_id}")
async def admin_update_agent(
    agent_id: str,
    body: AdminUpdateAgentRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    ag = await db.get(AgentProfile, agent_id)
    if ag is None:
        raise HTTPException(status_code=404, detail="代理不存在")
    if body.name is not None and body.name.strip():
        ag.name = body.name.strip()
    if body.mode is not None:
        ag.mode = body.mode
    if body.status is not None:
        ag.status = body.status
    if body.first_order_rate is not None:
        ag.first_order_rate = round(float(body.first_order_rate), 4)
    if body.renewal_rate is not None:
        ag.renewal_rate = round(float(body.renewal_rate), 4)
    if body.wholesale_discount is not None:
        ag.wholesale_discount = round(float(body.wholesale_discount), 4)
    if body.usdt_trc20_address is not None:
        ag.usdt_trc20_address = body.usdt_trc20_address.strip()
    if body.support_contact is not None:
        ag.support_contact = body.support_contact.strip()
    if body.note is not None:
        ag.note = body.note.strip()
    ag.updated_at = utcnow()
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="AGENT_UPDATED",
        target_type="agent",
        target_id=ag.id,
        target_label=f"{ag.name} ({ag.code})",
        details=body.model_dump(exclude_none=True),
    )
    await db.commit()
    return {"ok": True}


@router.post("/admin/agents/{agent_id}/topup")
async def admin_topup_agent_prepaid(
    agent_id: str,
    body: AdminAgentTopupRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    ag = await db.get(AgentProfile, agent_id)
    if ag is None:
        raise HTTPException(status_code=404, detail="代理不存在")
    amt = round(float(body.amount_usdt), 2)
    ag.prepaid_balance_usdt = round(float(ag.prepaid_balance_usdt or 0.0) + amt, 2)
    ag.updated_at = utcnow()
    order = CommercialOrder(
        order_no=generate_order_no(),
        agent_id=ag.id,
        tenant_name=f"代理预存：{ag.name} ({ag.code})",
        order_type="agent_topup",
        amount_usdt=amt,
        currency="USDT",
        pay_method="usdt_trc20",
        tx_hash=body.tx_hash.strip(),
        status="paid",
        note=body.note.strip() or "代理预存货款入账",
        operator_email=ctx.email,
    )
    db.add(order)
    await db.flush()
    db.add(
        AgentCommissionLog(
            agent_id=ag.id,
            order_id=order.id,
            kind="topup",
            wallet="prepaid",
            amount_usdt=amt,
            balance_after_usdt=ag.prepaid_balance_usdt,
            note=body.note.strip() or f"超管入账预存货款（订单 {order.order_no}）",
        )
    )
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="AGENT_TOPUP",
        target_type="agent",
        target_id=ag.id,
        target_label=f"{ag.name} +{amt:.2f} USDT",
        details={"amount_usdt": amt, "tx_hash": body.tx_hash.strip()},
    )
    await db.commit()
    return {"ok": True, "prepaid_balance_usdt": ag.prepaid_balance_usdt, "order_no": order.order_no}


@router.get("/admin/withdrawals")
async def admin_list_withdrawals(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    rows = (
        await db.scalars(select(AgentWithdrawal).order_by(AgentWithdrawal.created_at.desc()).limit(150))
    ).all()
    ag_map = {a.id: a.name for a in (await db.scalars(select(AgentProfile))).all()}
    return {
        "items": [
            {
                "id": w.id,
                "agent_id": w.agent_id,
                "agent_code": w.agent_code,
                "agent_name": ag_map.get(w.agent_id, ""),
                "amount_usdt": round(float(w.amount_usdt or 0.0), 2),
                "usdt_address": w.usdt_address,
                "status": w.status,
                "tx_hash": w.tx_hash,
                "admin_note": w.admin_note,
                "processed_by": w.processed_by,
                "created_at": w.created_at.isoformat() if w.created_at else "",
                "processed_at": w.processed_at.isoformat() if w.processed_at else None,
            }
            for w in rows
        ]
    }


@router.post("/admin/withdrawals/{withdrawal_id}/process")
async def admin_process_withdrawal(
    withdrawal_id: str,
    body: AdminProcessWithdrawalRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    wd = await db.get(AgentWithdrawal, withdrawal_id)
    if wd is None:
        raise HTTPException(status_code=404, detail="提现记录不存在")
    if wd.status != "pending":
        raise HTTPException(status_code=400, detail="该提现单已处理")
    ag = await db.get(AgentProfile, wd.agent_id)
    wd.processed_by = ctx.email
    wd.processed_at = utcnow()
    wd.admin_note = body.admin_note.strip()
    if body.action == "approve":
        wd.status = "paid"
        wd.tx_hash = body.tx_hash.strip()
        if ag is not None:
            ag.total_withdrawn_usdt = round(float(ag.total_withdrawn_usdt or 0.0) + float(wd.amount_usdt or 0.0), 2)
            ag.updated_at = utcnow()
    else:
        wd.status = "rejected"
        if ag is not None:
            ag.commission_balance_usdt = round(float(ag.commission_balance_usdt or 0.0) + float(wd.amount_usdt or 0.0), 2)
            ag.updated_at = utcnow()
            db.add(
                AgentCommissionLog(
                    agent_id=ag.id,
                    kind="withdraw_refund",
                    wallet="commission",
                    amount_usdt=round(float(wd.amount_usdt or 0.0), 2),
                    balance_after_usdt=ag.commission_balance_usdt,
                    note=f"提现申请被驳回，退回佣金余额（{body.admin_note.strip() or '无备注'}）",
                )
            )
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action=f"WITHDRAWAL_{body.action.upper()}",
        target_type="withdrawal",
        target_id=wd.id,
        target_label=f"{wd.agent_code} {wd.amount_usdt:.2f} USDT",
        details={"tx_hash": wd.tx_hash, "note": wd.admin_note},
    )
    await db.commit()
    return {"ok": True, "status": wd.status}


@router.get("/admin/system-health")
async def admin_system_health(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    """Real-time server CPU/RAM/disk telemetry, global online TG accounts, Top-10 resource tenants & expiring soon list."""
    await clear_tenant_context(db)
    host = read_host_resource_snapshot()
    gw = proxy_gateway.get_stats()

    # Live in-memory connected TG accounts grouped by tenant_id
    live_by_tenant: dict[str, int] = {}
    for tid, _aid in list(telegram_pool._clients.keys()):
        live_by_tenant[tid] = live_by_tenant.get(tid, 0) + 1
    total_live_tg = sum(live_by_tenant.values())

    run_task_rows = (
        await db.execute(
            select(Task.tenant_id, func.count(Task.id))
            .where(Task.status == "running")
            .group_by(Task.tenant_id)
        )
    ).all()
    run_tasks_by_tenant = {str(tid): int(c) for tid, c in run_task_rows}
    total_run_tasks = sum(run_tasks_by_tenant.values())

    acc_rows = (
        await db.execute(select(Account.tenant_id, func.count(Account.id)).group_by(Account.tenant_id))
    ).all()
    acc_by_tenant = {str(tid): int(c) for tid, c in acc_rows}

    tenants = (await db.scalars(select(Tenant))).all()
    subs = {s.tenant_id: s for s in (await db.scalars(select(Subscription))).all()}
    plans = {p.code: p for p in (await db.scalars(select(Plan))).all()}
    ag_map = {a.id: a.code for a in (await db.scalars(select(AgentProfile))).all()}

    top_tenants = []
    expiring_soon = []
    for t in tenants:
        sub = subs.get(t.id)
        plan = plans.get(sub.plan_code) if sub else None
        exp = get_subscription_expiry_state(sub)
        live_c = live_by_tenant.get(t.id, 0)
        run_c = run_tasks_by_tenant.get(t.id, 0)
        tot_a = acc_by_tenant.get(t.id, 0)
        top_tenants.append(
            {
                "tenant_id": t.id,
                "tenant_name": t.name,
                "status": t.status,
                "plan_code": sub.plan_code if sub else "free",
                "plan_name": plan.name if plan else "体验版",
                "live_accounts": live_c,
                "total_accounts": tot_a,
                "running_tasks": run_c,
                "agent_code": ag_map.get(t.referred_by_agent_id or "", ""),
            }
        )
        if exp["days_left"] <= 7:
            expiring_soon.append(
                {
                    "tenant_id": t.id,
                    "tenant_name": t.name,
                    "plan_code": sub.plan_code if sub else "free",
                    "plan_name": plan.name if plan else "体验版",
                    "days_left": exp["days_left"],
                    "expired": exp["expired"],
                    "current_period_end": exp["period_end"],
                    "agent_code": ag_map.get(t.referred_by_agent_id or "", ""),
                }
            )

    top_tenants.sort(key=lambda x: (-x["live_accounts"], -x["running_tasks"], -x["total_accounts"]))
    expiring_soon.sort(key=lambda x: x["days_left"])

    return {
        "host": host,
        "runtime": {
            "live_tg_accounts": total_live_tg,
            "running_tasks": total_run_tasks,
            "active_proxy_routes": int(gw.get("active_routes") or 0),
            "proxy_gateway_running": bool(gw.get("running", False)),
            "tenants_total": len(tenants),
        },
        "top_tenants": top_tenants[:10],
        "expiring_soon": expiring_soon[:20],
    }


@router.post("/admin/expiry-sweep")
async def admin_trigger_expiry_sweep(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    res = await run_expiry_sweep_once()
    await clear_tenant_context(db)
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="EXPIRY_SWEEP_MANUAL",
        target_type="platform",
        target_id="expiry_sweep",
        target_label=f"暂停 {res['paused_tasks']} 任务 / 下线 {res['disconnected_accounts']} 号",
    )
    await db.commit()
    return {"ok": True, **res}


@router.get("/admin/announcements")
async def admin_list_announcements(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    rows = (
        await db.scalars(select(SystemAnnouncement).order_by(SystemAnnouncement.created_at.desc()).limit(50))
    ).all()
    return {
        "items": [
            {
                "id": a.id,
                "title": a.title,
                "content": a.content,
                "level": a.level,
                "display_mode": a.display_mode,
                "is_active": bool(a.is_active),
                "created_by": a.created_by,
                "created_at": a.created_at.isoformat() if a.created_at else "",
            }
            for a in rows
        ]
    }


@router.post("/admin/announcements", status_code=status.HTTP_201_CREATED)
async def admin_create_announcement(
    body: AdminAnnouncementRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    ann = SystemAnnouncement(
        title=body.title.strip(),
        content=body.content.strip(),
        level=body.level,
        display_mode=body.display_mode,
        is_active=bool(body.is_active),
        created_by=ctx.email,
    )
    db.add(ann)
    await db.flush()
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="ANNOUNCEMENT_CREATED",
        target_type="announcement",
        target_id=ann.id,
        target_label=ann.title,
    )
    await db.commit()
    return {"ok": True, "id": ann.id}


@router.patch("/admin/announcements/{ann_id}")
async def admin_toggle_announcement(
    ann_id: str,
    body: dict[str, Any],
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    ann = await db.get(SystemAnnouncement, ann_id)
    if ann is None:
        raise HTTPException(status_code=404, detail="公告不存在")
    if "is_active" in body:
        ann.is_active = bool(body["is_active"])
    if "title" in body and str(body["title"]).strip():
        ann.title = str(body["title"]).strip()[:160]
    if "content" in body:
        ann.content = str(body["content"]).strip()[:2000]
    if "level" in body and body["level"] in {"info", "warn", "danger"}:
        ann.level = body["level"]
    if "display_mode" in body and body["display_mode"] in {"banner", "popup"}:
        ann.display_mode = body["display_mode"]
    ann.updated_at = utcnow()
    await db.commit()
    return {"ok": True}


@router.delete("/admin/announcements/{ann_id}")
async def admin_delete_announcement(
    ann_id: str,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    ann = await db.get(SystemAnnouncement, ann_id)
    if ann is None:
        raise HTTPException(status_code=404, detail="公告不存在")
    await db.delete(ann)
    await db.commit()
    return {"ok": True}


@router.get("/admin/operations-settings")
async def admin_get_operations_settings(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    return await load_operations_settings(db)


@router.put("/admin/operations-settings")
async def admin_update_operations_settings(
    body: AdminOperationsSettingsRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    cur = await load_operations_settings(db)
    for k, v in body.model_dump(exclude_none=True).items():
        if k == "backup_domains":
            cur[k] = [str(x).strip() for x in v if str(x).strip()]
        else:
            cur[k] = v
    row = await db.get(PlatformSetting, "operations")
    if row is None:
        db.add(PlatformSetting(key="operations", value=cur))
    else:
        row.value = cur
        row.updated_at = utcnow()
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="OPERATIONS_SETTINGS_UPDATED",
        target_type="platform_setting",
        target_id="operations",
        target_label="平台运营与客服/备用域名配置",
        details=cur,
    )
    await db.commit()
    return {"ok": True, **cur}



@router.post("/workspace/invites", status_code=status.HTTP_201_CREATED)
async def create_workspace_invite(
    body: WorkspaceInviteCreateRequest,
    ctx: Annotated[AuthContext, Depends(require_permission("members.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    role = body.role.strip()
    if role not in {"admin", "operator", "agent", "viewer"}:
        raise HTTPException(status_code=400, detail="团队邀请码仅支持分配 admin / operator / agent / viewer 角色")

    sub = await db.scalar(select(Subscription).where(Subscription.tenant_id == ctx.tenant_id))
    plan = await db.get(Plan, sub.plan_code) if sub else None
    quotas = compute_effective_quotas(plan, sub)
    cur_count = int(
        (await db.scalar(select(func.count(TenantMembership.id)).where(TenantMembership.tenant_id == ctx.tenant_id))) or 0
    )
    if cur_count >= quotas["max_members"]:
        raise HTTPException(
            status_code=400,
            detail=f"当前工作空间席位已满（{cur_count}/{quotas['max_members']}），无法生成新成员邀请码，请升级套餐",
        )

    inv = InviteCode(
        code=_gen_invite_code("TM"),
        kind="tenant_member",
        tenant_id=ctx.tenant_id,
        role=role,
        plan_code=sub.plan_code if sub else "pro",
        grant_days=0,
        max_uses=body.max_uses,
        expires_at=utcnow() + timedelta(hours=body.expire_hours),
        note=body.note.strip()[:200],
        created_by=ctx.user_id,
    )
    db.add(inv)
    await db.commit()
    return {
        "id": inv.id,
        "code": inv.code,
        "role": inv.role,
        "max_uses": inv.max_uses,
        "expires_at": inv.expires_at.isoformat() if inv.expires_at else None,
        "note": inv.note,
    }


@router.delete("/workspace/invites/{invite_id}")
async def revoke_workspace_invite(
    invite_id: str,
    ctx: Annotated[AuthContext, Depends(require_permission("members.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    inv = await db.scalar(
        select(InviteCode).where(
            InviteCode.id == invite_id,
            InviteCode.kind == "tenant_member",
            InviteCode.tenant_id == ctx.tenant_id,
        )
    )
    if inv is None:
        raise HTTPException(status_code=404, detail="邀请码不存在")
    inv.revoked = True
    await db.commit()
    return {"ok": True}



# =============================================================================
# SUPERADMIN COMMERCIAL OPS: CARDS, ORDERS, AGENTS, WITHDRAWALS, HEALTH & OPS
# =============================================================================
class AdminGenerateCardsRequest(BaseModel):
    card_type: str = Field(default="renew", pattern="^(register|renew|upgrade|addon)$")
    plan_code: str = Field(default="pro", max_length=32)
    grant_days: int = Field(default=30, ge=1, le=1095)
    addon_accounts: int = Field(default=0, ge=0, le=5000)
    addon_tasks: int = Field(default=0, ge=0, le=200)
    addon_members: int = Field(default=0, ge=0, le=200)
    face_value_usdt: float | None = Field(default=None, ge=0)
    agent_id: str | None = None
    count: int = Field(default=1, ge=1, le=100)
    expire_days: int = Field(default=90, ge=1, le=730)
    prefix: str = Field(default="SC", max_length=12)
    note: str = Field(default="", max_length=240)


class AdminManualOrderRequest(BaseModel):
    tenant_id: str = Field(min_length=4, max_length=64)
    order_type: str = Field(default="renew", pattern="^(register|renew|upgrade|addon)$")
    plan_code: str = Field(default="pro", max_length=32)
    grant_days: int = Field(default=30, ge=0, le=1095)
    addon_accounts: int = Field(default=0, ge=0, le=5000)
    addon_tasks: int = Field(default=0, ge=0, le=200)
    addon_members: int = Field(default=0, ge=0, le=200)
    amount_usdt: float = Field(default=0.0, ge=0)
    amount_cny: float = Field(default=0.0, ge=0)
    currency: str = Field(default="USDT", pattern="^(USDT|CNY)$")
    pay_method: str = Field(default="usdt_trc20", max_length=32)
    tx_hash: str = Field(default="", max_length=160)
    is_first_order: bool = False
    note: str = Field(default="", max_length=300)


class AdminCreateAgentRequest(BaseModel):
    email: str = Field(min_length=4, max_length=200)
    password: str = Field(default="", max_length=128)  # required only if user email doesn't exist yet
    name: str = Field(min_length=1, max_length=120)
    code: str = Field(default="", max_length=32)
    mode: str = Field(default="both", pattern="^(both|commission|wholesale)$")
    first_order_rate: float = Field(default=0.30, ge=0.0, le=0.8)
    renewal_rate: float = Field(default=0.20, ge=0.0, le=0.8)
    wholesale_discount: float = Field(default=0.65, ge=0.1, le=1.0)
    usdt_trc20_address: str = Field(default="", max_length=128)
    support_contact: str = Field(default="", max_length=255)
    note: str = Field(default="", max_length=400)


class AdminUpdateAgentRequest(BaseModel):
    name: str | None = Field(default=None, max_length=120)
    mode: str | None = Field(default=None, pattern="^(both|commission|wholesale)$")
    status: str | None = Field(default=None, pattern="^(active|frozen)$")
    first_order_rate: float | None = Field(default=None, ge=0.0, le=0.8)
    renewal_rate: float | None = Field(default=None, ge=0.0, le=0.8)
    wholesale_discount: float | None = Field(default=None, ge=0.1, le=1.0)
    usdt_trc20_address: str | None = Field(default=None, max_length=128)
    support_contact: str | None = Field(default=None, max_length=255)
    note: str | None = Field(default=None, max_length=400)


class AdminAgentTopupRequest(BaseModel):
    amount_usdt: float = Field(gt=0, le=1000000)
    tx_hash: str = Field(default="", max_length=160)
    note: str = Field(default="", max_length=255)


class AdminProcessWithdrawalRequest(BaseModel):
    action: str = Field(pattern="^(approve|reject)$")
    tx_hash: str = Field(default="", max_length=160)
    admin_note: str = Field(default="", max_length=300)


class AdminAnnouncementRequest(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    content: str = Field(default="", max_length=2000)
    level: str = Field(default="info", pattern="^(info|warn|danger)$")
    display_mode: str = Field(default="banner", pattern="^(banner|popup)$")
    is_active: bool = True


class AdminOperationsSettingsRequest(BaseModel):
    support_contact: str | None = Field(default=None, max_length=255)
    backup_domains: list[str] | None = None
    grace_days: int | None = Field(default=None, ge=0, le=30)
    sleep_after_expired_days: int | None = Field(default=None, ge=1, le=90)
    usdt_trc20_receiver: str | None = Field(default=None, max_length=128)
    default_first_order_rate: float | None = Field(default=None, ge=0.0, le=0.8)
    default_renewal_rate: float | None = Field(default=None, ge=0.0, le=0.8)
    default_wholesale_discount: float | None = Field(default=None, ge=0.1, le=1.0)
    maintenance_notice: str | None = Field(default=None, max_length=500)


def _fmt_admin_card(c: LicenseCard, agent_code: str = "") -> dict[str, Any]:
    return {
        "id": c.id,
        "code": c.code,
        "batch_no": c.batch_no,
        "card_type": c.card_type,
        "plan_code": c.plan_code,
        "grant_days": c.grant_days,
        "addon_accounts": c.addon_accounts,
        "addon_tasks": c.addon_tasks,
        "addon_members": c.addon_members,
        "face_value_usdt": round(float(c.face_value_usdt or 0.0), 2),
        "wholesale_cost_usdt": round(float(c.wholesale_cost_usdt or 0.0), 2),
        "agent_id": c.agent_id,
        "agent_code": agent_code,
        "status": c.status,
        "redeemed_by_tenant_id": c.redeemed_by_tenant_id,
        "redeemed_by_email": c.redeemed_by_email,
        "redeemed_at": c.redeemed_at.isoformat() if c.redeemed_at else None,
        "expires_at": c.expires_at.isoformat() if c.expires_at else None,
        "note": c.note,
        "created_at": c.created_at.isoformat() if c.created_at else "",
    }


@router.get("/admin/cards")
async def admin_list_cards(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
    status_filter: str = Query(default="all", alias="status"),
    card_type: str = Query(default="all"),
    q: str = Query(default=""),
) -> dict:
    await clear_tenant_context(db)
    stmt = select(LicenseCard)
    if status_filter != "all":
        stmt = stmt.where(LicenseCard.status == status_filter)
    if card_type != "all":
        stmt = stmt.where(LicenseCard.card_type == card_type)
    if q.strip():
        pat = f"%{q.strip()}%"
        stmt = stmt.where(
            LicenseCard.code.ilike(pat) | LicenseCard.batch_no.ilike(pat) | LicenseCard.redeemed_by_email.ilike(pat) | LicenseCard.note.ilike(pat)
        )
    rows = (await db.scalars(stmt.order_by(LicenseCard.created_at.desc()).limit(250))).all()
    ag_map = {a.id: a.code for a in (await db.scalars(select(AgentProfile))).all()}
    return {
        "items": [_fmt_admin_card(c, ag_map.get(c.agent_id or "", "")) for c in rows],
        "total": len(rows),
    }


@router.post("/admin/cards/generate", status_code=status.HTTP_201_CREATED)
async def admin_generate_cards(
    body: AdminGenerateCardsRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    await ensure_default_plans(db)
    plan = await db.get(Plan, body.plan_code) if body.card_type != "addon" else None
    if body.card_type != "addon" and plan is None:
        raise HTTPException(status_code=400, detail="套餐不存在")
    if body.card_type == "addon" and (body.addon_accounts + body.addon_tasks + body.addon_members) <= 0:
        raise HTTPException(status_code=400, detail="扩容卡密至少需要填写 1 项增量配额")

    ag: AgentProfile | None = None
    if body.agent_id:
        ag = await db.get(AgentProfile, body.agent_id)
        if ag is None:
            raise HTTPException(status_code=404, detail="指定归属代理不存在")

    face = (
        round(float(body.face_value_usdt), 2)
        if body.face_value_usdt is not None
        else estimate_face_value_usdt(
            plan, body.card_type, body.grant_days, body.addon_accounts, body.addon_tasks, body.addon_members
        )
    )
    prefix = ag.code if ag else (body.prefix.strip() or "SC")
    batch_no = f"ADM-{utcnow().strftime('%Y%m%d%H%M')}"
    exp_at = utcnow() + timedelta(days=body.expire_days)

    created: list[LicenseCard] = []
    for _ in range(body.count):
        c = LicenseCard(
            code=generate_card_code(prefix=prefix, card_type=body.card_type),
            batch_no=batch_no,
            card_type=body.card_type,
            plan_code=body.plan_code if body.card_type != "addon" else "pro",
            grant_days=body.grant_days,
            addon_accounts=body.addon_accounts,
            addon_tasks=body.addon_tasks,
            addon_members=body.addon_members,
            face_value_usdt=face,
            wholesale_cost_usdt=0.0,
            agent_id=ag.id if ag else None,
            status="unused",
            expires_at=exp_at,
            note=body.note.strip(),
            created_by=ctx.user_id,
        )
        db.add(c)
        created.append(c)

    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="LICENSE_CARDS_GENERATED",
        target_type="license_card",
        target_id=batch_no,
        target_label=f"{body.card_type} × {body.count}",
        details={"plan_code": body.plan_code, "grant_days": body.grant_days, "face_value_usdt": face, "agent_id": body.agent_id},
    )
    await db.commit()
    return {
        "ok": True,
        "batch_no": batch_no,
        "items": [_fmt_admin_card(c, ag.code if ag else "") for c in created],
    }


@router.post("/admin/cards/{card_id}/revoke")
async def admin_revoke_card(
    card_id: str,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    card = await db.get(LicenseCard, card_id)
    if card is None:
        raise HTTPException(status_code=404, detail="卡密不存在")
    if card.status != "unused":
        raise HTTPException(status_code=400, detail="仅未核销卡密可作废")
    card.status = "revoked"
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="LICENSE_CARD_REVOKED",
        target_type="license_card",
        target_id=card.id,
        target_label=card.code,
    )
    await db.commit()
    return {"ok": True}


@router.get("/admin/orders")
async def admin_list_orders(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
    limit: int = Query(default=150, ge=1, le=500),
) -> dict:
    await clear_tenant_context(db)
    rows = (
        await db.scalars(select(CommercialOrder).order_by(CommercialOrder.created_at.desc()).limit(limit))
    ).all()
    ag_map = {a.id: a.code for a in (await db.scalars(select(AgentProfile))).all()}

    now = utcnow()
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)

    all_paid = (
        await db.scalars(select(CommercialOrder).where(CommercialOrder.status == "paid"))
    ).all()
    total_usdt = 0.0
    month_usdt = 0.0
    today_usdt = 0.0
    total_comm = 0.0
    for o in all_paid:
        amt = float(o.amount_usdt or 0.0)
        cm = float(o.commission_usdt or 0.0)
        total_usdt += amt
        total_comm += cm
        cdt = o.created_at if (o.created_at and o.created_at.tzinfo) else (o.created_at.replace(tzinfo=timezone.utc) if o.created_at else now)
        if cdt >= month_start:
            month_usdt += amt
        if cdt >= day_start:
            today_usdt += amt

    pending_wd = float(
        (
            await db.scalar(
                select(func.coalesce(func.sum(AgentWithdrawal.amount_usdt), 0.0)).where(
                    AgentWithdrawal.status == "pending"
                )
            )
        )
        or 0.0
    )

    return {
        "summary": {
            "today_usdt": round(today_usdt, 2),
            "month_usdt": round(month_usdt, 2),
            "total_usdt": round(total_usdt, 2),
            "total_commission_usdt": round(total_comm, 2),
            "net_revenue_usdt": round(total_usdt - total_comm, 2),
            "pending_withdrawals_usdt": round(pending_wd, 2),
        },
        "items": [
            {
                "id": o.id,
                "order_no": o.order_no,
                "tenant_id": o.tenant_id,
                "tenant_name": o.tenant_name,
                "agent_id": o.agent_id,
                "agent_code": ag_map.get(o.agent_id or "", ""),
                "order_type": o.order_type,
                "plan_code": o.plan_code,
                "grant_days": o.grant_days,
                "amount_usdt": round(float(o.amount_usdt or 0.0), 2),
                "amount_cny": round(float(o.amount_cny or 0.0), 2),
                "currency": o.currency,
                "pay_method": o.pay_method,
                "tx_hash": o.tx_hash,
                "card_code": o.card_code,
                "status": o.status,
                "commission_usdt": round(float(o.commission_usdt or 0.0), 2),
                "note": o.note,
                "operator_email": o.operator_email,
                "created_at": o.created_at.isoformat() if o.created_at else "",
            }
            for o in rows
        ],
    }


@router.post("/admin/orders/manual", status_code=status.HTTP_201_CREATED)
async def admin_create_manual_order(
    body: AdminManualOrderRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    """Record a confirmed manual USDT/CNY payment, extend/upgrade workspace, and auto-settle agent commission."""
    await clear_tenant_context(db)
    tenant = await db.get(Tenant, body.tenant_id)
    if tenant is None:
        raise HTTPException(status_code=404, detail="目标工作空间不存在")
    sub = await db.scalar(select(Subscription).where(Subscription.tenant_id == tenant.id))
    if sub is None:
        raise HTTPException(status_code=404, detail="该工作空间缺少订阅记录")

    now = utcnow()
    if body.order_type in {"register", "renew", "upgrade"}:
        plan = await db.get(Plan, body.plan_code)
        if plan is None:
            raise HTTPException(status_code=400, detail="套餐不存在")
        cur_end = sub.current_period_end
        if cur_end is not None and cur_end.tzinfo is None:
            cur_end = cur_end.replace(tzinfo=timezone.utc)
        base_dt = cur_end if (cur_end and cur_end > now) else now
        if body.order_type in {"register", "upgrade"} or sub.plan_code == "free":
            sub.plan_code = plan.code
        if body.grant_days > 0:
            sub.current_period_end = base_dt + timedelta(days=body.grant_days)
        sub.status = "active"
    elif body.order_type == "addon":
        cur_ae = tenant.addon_expires_at
        if cur_ae is not None and cur_ae.tzinfo is None:
            cur_ae = cur_ae.replace(tzinfo=timezone.utc)
        base_ae = cur_ae if (cur_ae and cur_ae > now) else now
        if cur_ae is None or cur_ae <= now:
            tenant.extra_accounts = 0
            tenant.extra_running_tasks = 0
            tenant.extra_members = 0
        tenant.extra_accounts = int(tenant.extra_accounts or 0) + body.addon_accounts
        tenant.extra_running_tasks = int(tenant.extra_running_tasks or 0) + body.addon_tasks
        tenant.extra_members = int(tenant.extra_members or 0) + body.addon_members
        tenant.addon_expires_at = base_ae + timedelta(days=max(1, body.grant_days or 30))

    eff_usdt = round(
        float(body.amount_usdt) if body.amount_usdt > 0 else (float(body.amount_cny) / 7.2 if body.amount_cny > 0 else 0.0),
        2,
    )
    order = CommercialOrder(
        order_no=generate_order_no(),
        tenant_id=tenant.id,
        tenant_name=tenant.name,
        agent_id=tenant.referred_by_agent_id,
        order_type=body.order_type,
        plan_code=body.plan_code,
        grant_days=body.grant_days,
        amount_usdt=eff_usdt,
        amount_cny=round(float(body.amount_cny or 0.0), 2),
        currency=body.currency,
        pay_method=body.pay_method,
        tx_hash=body.tx_hash.strip(),
        status="paid",
        note=body.note.strip() or f"超管手工入账（{body.order_type}）",
        operator_email=ctx.email,
    )
    db.add(order)
    await db.flush()

    comm = await settle_agent_commission(
        db, tenant.referred_by_agent_id, order, tenant, is_first_order=bool(body.is_first_order)
    )
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="MANUAL_ORDER_CREATED",
        target_type="order",
        target_id=order.order_no,
        target_label=f"{tenant.name} ({eff_usdt:.2f} USDT)",
        details={"order_type": body.order_type, "plan_code": body.plan_code, "grant_days": body.grant_days, "commission_usdt": comm},
    )
    await db.commit()
    return {"ok": True, "order_no": order.order_no, "commission_usdt": comm}


@router.get("/admin/agents")
async def admin_list_agents(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    agents = (await db.scalars(select(AgentProfile).order_by(AgentProfile.created_at.desc()))).all()
    u_map = {u.id: u for u in (await db.scalars(select(User))).all()}
    cust_rows = (
        await db.execute(
            select(Tenant.referred_by_agent_id, func.count(Tenant.id))
            .where(Tenant.referred_by_agent_id.is_not(None))
            .group_by(Tenant.referred_by_agent_id)
        )
    ).all()
    cust_map = {str(aid): int(c) for aid, c in cust_rows}
    card_rows = (
        await db.execute(
            select(LicenseCard.agent_id, func.count(LicenseCard.id))
            .where(LicenseCard.agent_id.is_not(None))
            .group_by(LicenseCard.agent_id)
        )
    ).all()
    card_map = {str(aid): int(c) for aid, c in card_rows}
    return {
        "items": [
            {
                "id": a.id,
                "user_id": a.user_id,
                "email": u_map[a.user_id].email if a.user_id in u_map else "",
                "code": a.code,
                "name": a.name,
                "mode": a.mode,
                "status": a.status,
                "first_order_rate": float(a.first_order_rate),
                "renewal_rate": float(a.renewal_rate),
                "wholesale_discount": float(a.wholesale_discount),
                "prepaid_balance_usdt": round(float(a.prepaid_balance_usdt or 0.0), 2),
                "commission_balance_usdt": round(float(a.commission_balance_usdt or 0.0), 2),
                "total_earned_usdt": round(float(a.total_earned_usdt or 0.0), 2),
                "total_withdrawn_usdt": round(float(a.total_withdrawn_usdt or 0.0), 2),
                "usdt_trc20_address": a.usdt_trc20_address,
                "support_contact": a.support_contact,
                "note": a.note,
                "customers_count": cust_map.get(a.id, 0),
                "cards_count": card_map.get(a.id, 0),
                "created_at": a.created_at.isoformat() if a.created_at else "",
            }
            for a in agents
        ]
    }


@router.post("/admin/agents", status_code=status.HTTP_201_CREATED)
async def admin_create_agent(
    body: AdminCreateAgentRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    await ensure_default_plans(db)
    email = body.email.strip().lower()
    user = await db.scalar(select(User).where(User.email == email))
    if user is None:
        if len(body.password.strip()) < 8:
            raise HTTPException(status_code=400, detail="该邮箱尚未注册账号，请填写至少 8 位初始密码以便自动开户")
        user = User(
            email=email,
            password_hash=hash_password(body.password.strip()),
            display_name=body.name.strip(),
        )
        tenant = Tenant(name=f"{body.name.strip()}（代理空间）", slug=f"agent-{secrets.token_hex(4)}")
        db.add_all([user, tenant])
        await db.flush()
        db.add(TenantMembership(tenant_id=tenant.id, user_id=user.id, role="owner"))
        await init_new_tenant_defaults(db, tenant.id, seed_sample=False, plan_code="free", trial_days=365)

    dup_ag = await db.scalar(select(AgentProfile).where(AgentProfile.user_id == user.id))
    if dup_ag is not None:
        raise HTTPException(status_code=409, detail="该用户已经是渠道代理")

    raw_code = "".join(ch for ch in (body.code.strip() or f"AG{secrets.token_hex(2)}").upper() if ch.isalnum())[:16]
    if not raw_code:
        raw_code = f"AG{secrets.token_hex(3).upper()}"
    if await db.scalar(select(AgentProfile).where(AgentProfile.code == raw_code)) is not None:
        raise HTTPException(status_code=409, detail=f"代理推广码「{raw_code}」已被占用")

    ag = AgentProfile(
        user_id=user.id,
        code=raw_code,
        name=body.name.strip(),
        mode=body.mode,
        status="active",
        first_order_rate=round(float(body.first_order_rate), 4),
        renewal_rate=round(float(body.renewal_rate), 4),
        wholesale_discount=round(float(body.wholesale_discount), 4),
        usdt_trc20_address=body.usdt_trc20_address.strip(),
        support_contact=body.support_contact.strip(),
        note=body.note.strip(),
    )
    db.add(ag)
    await db.flush()
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="AGENT_CREATED",
        target_type="agent",
        target_id=ag.id,
        target_label=f"{ag.name} ({ag.code})",
        details={"email": email, "mode": ag.mode},
    )
    await db.commit()
    return {"ok": True, "id": ag.id, "code": ag.code}


@router.patch("/admin/agents/{agent_id}")
async def admin_update_agent(
    agent_id: str,
    body: AdminUpdateAgentRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    ag = await db.get(AgentProfile, agent_id)
    if ag is None:
        raise HTTPException(status_code=404, detail="代理不存在")
    if body.name is not None and body.name.strip():
        ag.name = body.name.strip()
    if body.mode is not None:
        ag.mode = body.mode
    if body.status is not None:
        ag.status = body.status
    if body.first_order_rate is not None:
        ag.first_order_rate = round(float(body.first_order_rate), 4)
    if body.renewal_rate is not None:
        ag.renewal_rate = round(float(body.renewal_rate), 4)
    if body.wholesale_discount is not None:
        ag.wholesale_discount = round(float(body.wholesale_discount), 4)
    if body.usdt_trc20_address is not None:
        ag.usdt_trc20_address = body.usdt_trc20_address.strip()
    if body.support_contact is not None:
        ag.support_contact = body.support_contact.strip()
    if body.note is not None:
        ag.note = body.note.strip()
    ag.updated_at = utcnow()
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="AGENT_UPDATED",
        target_type="agent",
        target_id=ag.id,
        target_label=f"{ag.name} ({ag.code})",
        details=body.model_dump(exclude_none=True),
    )
    await db.commit()
    return {"ok": True}


@router.post("/admin/agents/{agent_id}/topup")
async def admin_topup_agent_prepaid(
    agent_id: str,
    body: AdminAgentTopupRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    ag = await db.get(AgentProfile, agent_id)
    if ag is None:
        raise HTTPException(status_code=404, detail="代理不存在")
    amt = round(float(body.amount_usdt), 2)
    ag.prepaid_balance_usdt = round(float(ag.prepaid_balance_usdt or 0.0) + amt, 2)
    ag.updated_at = utcnow()
    order = CommercialOrder(
        order_no=generate_order_no(),
        agent_id=ag.id,
        tenant_name=f"代理预存：{ag.name} ({ag.code})",
        order_type="agent_topup",
        amount_usdt=amt,
        currency="USDT",
        pay_method="usdt_trc20",
        tx_hash=body.tx_hash.strip(),
        status="paid",
        note=body.note.strip() or "代理预存货款入账",
        operator_email=ctx.email,
    )
    db.add(order)
    await db.flush()
    db.add(
        AgentCommissionLog(
            agent_id=ag.id,
            order_id=order.id,
            kind="topup",
            wallet="prepaid",
            amount_usdt=amt,
            balance_after_usdt=ag.prepaid_balance_usdt,
            note=body.note.strip() or f"超管入账预存货款（订单 {order.order_no}）",
        )
    )
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="AGENT_TOPUP",
        target_type="agent",
        target_id=ag.id,
        target_label=f"{ag.name} +{amt:.2f} USDT",
        details={"amount_usdt": amt, "tx_hash": body.tx_hash.strip()},
    )
    await db.commit()
    return {"ok": True, "prepaid_balance_usdt": ag.prepaid_balance_usdt, "order_no": order.order_no}


@router.get("/admin/withdrawals")
async def admin_list_withdrawals(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    rows = (
        await db.scalars(select(AgentWithdrawal).order_by(AgentWithdrawal.created_at.desc()).limit(150))
    ).all()
    ag_map = {a.id: a.name for a in (await db.scalars(select(AgentProfile))).all()}
    return {
        "items": [
            {
                "id": w.id,
                "agent_id": w.agent_id,
                "agent_code": w.agent_code,
                "agent_name": ag_map.get(w.agent_id, ""),
                "amount_usdt": round(float(w.amount_usdt or 0.0), 2),
                "usdt_address": w.usdt_address,
                "status": w.status,
                "tx_hash": w.tx_hash,
                "admin_note": w.admin_note,
                "processed_by": w.processed_by,
                "created_at": w.created_at.isoformat() if w.created_at else "",
                "processed_at": w.processed_at.isoformat() if w.processed_at else None,
            }
            for w in rows
        ]
    }


@router.post("/admin/withdrawals/{withdrawal_id}/process")
async def admin_process_withdrawal(
    withdrawal_id: str,
    body: AdminProcessWithdrawalRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    wd = await db.get(AgentWithdrawal, withdrawal_id)
    if wd is None:
        raise HTTPException(status_code=404, detail="提现记录不存在")
    if wd.status != "pending":
        raise HTTPException(status_code=400, detail="该提现单已处理")
    ag = await db.get(AgentProfile, wd.agent_id)
    wd.processed_by = ctx.email
    wd.processed_at = utcnow()
    wd.admin_note = body.admin_note.strip()
    if body.action == "approve":
        wd.status = "paid"
        wd.tx_hash = body.tx_hash.strip()
        if ag is not None:
            ag.total_withdrawn_usdt = round(float(ag.total_withdrawn_usdt or 0.0) + float(wd.amount_usdt or 0.0), 2)
            ag.updated_at = utcnow()
    else:
        wd.status = "rejected"
        if ag is not None:
            ag.commission_balance_usdt = round(float(ag.commission_balance_usdt or 0.0) + float(wd.amount_usdt or 0.0), 2)
            ag.updated_at = utcnow()
            db.add(
                AgentCommissionLog(
                    agent_id=ag.id,
                    kind="withdraw_refund",
                    wallet="commission",
                    amount_usdt=round(float(wd.amount_usdt or 0.0), 2),
                    balance_after_usdt=ag.commission_balance_usdt,
                    note=f"提现申请被驳回，退回佣金余额（{body.admin_note.strip() or '无备注'}）",
                )
            )
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action=f"WITHDRAWAL_{body.action.upper()}",
        target_type="withdrawal",
        target_id=wd.id,
        target_label=f"{wd.agent_code} {wd.amount_usdt:.2f} USDT",
        details={"tx_hash": wd.tx_hash, "note": wd.admin_note},
    )
    await db.commit()
    return {"ok": True, "status": wd.status}


@router.get("/admin/system-health")
async def admin_system_health(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    """Real-time server CPU/RAM/disk telemetry, global online TG accounts, Top-10 resource tenants & expiring soon list."""
    await clear_tenant_context(db)
    host = read_host_resource_snapshot()
    gw = proxy_gateway.get_stats()

    # Live in-memory connected TG accounts grouped by tenant_id
    live_by_tenant: dict[str, int] = {}
    for tid, _aid in list(telegram_pool._clients.keys()):
        live_by_tenant[tid] = live_by_tenant.get(tid, 0) + 1
    total_live_tg = sum(live_by_tenant.values())

    run_task_rows = (
        await db.execute(
            select(Task.tenant_id, func.count(Task.id))
            .where(Task.status == "running")
            .group_by(Task.tenant_id)
        )
    ).all()
    run_tasks_by_tenant = {str(tid): int(c) for tid, c in run_task_rows}
    total_run_tasks = sum(run_tasks_by_tenant.values())

    acc_rows = (
        await db.execute(select(Account.tenant_id, func.count(Account.id)).group_by(Account.tenant_id))
    ).all()
    acc_by_tenant = {str(tid): int(c) for tid, c in acc_rows}

    tenants = (await db.scalars(select(Tenant))).all()
    subs = {s.tenant_id: s for s in (await db.scalars(select(Subscription))).all()}
    plans = {p.code: p for p in (await db.scalars(select(Plan))).all()}
    ag_map = {a.id: a.code for a in (await db.scalars(select(AgentProfile))).all()}

    top_tenants = []
    expiring_soon = []
    for t in tenants:
        sub = subs.get(t.id)
        plan = plans.get(sub.plan_code) if sub else None
        exp = get_subscription_expiry_state(sub)
        live_c = live_by_tenant.get(t.id, 0)
        run_c = run_tasks_by_tenant.get(t.id, 0)
        tot_a = acc_by_tenant.get(t.id, 0)
        top_tenants.append(
            {
                "tenant_id": t.id,
                "tenant_name": t.name,
                "status": t.status,
                "plan_code": sub.plan_code if sub else "free",
                "plan_name": plan.name if plan else "体验版",
                "live_accounts": live_c,
                "total_accounts": tot_a,
                "running_tasks": run_c,
                "agent_code": ag_map.get(t.referred_by_agent_id or "", ""),
            }
        )
        if exp["days_left"] <= 7:
            expiring_soon.append(
                {
                    "tenant_id": t.id,
                    "tenant_name": t.name,
                    "plan_code": sub.plan_code if sub else "free",
                    "plan_name": plan.name if plan else "体验版",
                    "days_left": exp["days_left"],
                    "expired": exp["expired"],
                    "current_period_end": exp["period_end"],
                    "agent_code": ag_map.get(t.referred_by_agent_id or "", ""),
                }
            )

    top_tenants.sort(key=lambda x: (-x["live_accounts"], -x["running_tasks"], -x["total_accounts"]))
    expiring_soon.sort(key=lambda x: x["days_left"])

    return {
        "host": host,
        "runtime": {
            "live_tg_accounts": total_live_tg,
            "running_tasks": total_run_tasks,
            "active_proxy_routes": int(gw.get("active_routes") or 0),
            "proxy_gateway_running": bool(gw.get("running", False)),
            "tenants_total": len(tenants),
        },
        "top_tenants": top_tenants[:10],
        "expiring_soon": expiring_soon[:20],
    }


@router.post("/admin/expiry-sweep")
async def admin_trigger_expiry_sweep(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    res = await run_expiry_sweep_once()
    await clear_tenant_context(db)
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="EXPIRY_SWEEP_MANUAL",
        target_type="platform",
        target_id="expiry_sweep",
        target_label=f"暂停 {res['paused_tasks']} 任务 / 下线 {res['disconnected_accounts']} 号",
    )
    await db.commit()
    return {"ok": True, **res}


@router.get("/admin/announcements")
async def admin_list_announcements(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    rows = (
        await db.scalars(select(SystemAnnouncement).order_by(SystemAnnouncement.created_at.desc()).limit(50))
    ).all()
    return {
        "items": [
            {
                "id": a.id,
                "title": a.title,
                "content": a.content,
                "level": a.level,
                "display_mode": a.display_mode,
                "is_active": bool(a.is_active),
                "created_by": a.created_by,
                "created_at": a.created_at.isoformat() if a.created_at else "",
            }
            for a in rows
        ]
    }


@router.post("/admin/announcements", status_code=status.HTTP_201_CREATED)
async def admin_create_announcement(
    body: AdminAnnouncementRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    ann = SystemAnnouncement(
        title=body.title.strip(),
        content=body.content.strip(),
        level=body.level,
        display_mode=body.display_mode,
        is_active=bool(body.is_active),
        created_by=ctx.email,
    )
    db.add(ann)
    await db.flush()
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="ANNOUNCEMENT_CREATED",
        target_type="announcement",
        target_id=ann.id,
        target_label=ann.title,
    )
    await db.commit()
    return {"ok": True, "id": ann.id}


@router.patch("/admin/announcements/{ann_id}")
async def admin_toggle_announcement(
    ann_id: str,
    body: dict[str, Any],
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    ann = await db.get(SystemAnnouncement, ann_id)
    if ann is None:
        raise HTTPException(status_code=404, detail="公告不存在")
    if "is_active" in body:
        ann.is_active = bool(body["is_active"])
    if "title" in body and str(body["title"]).strip():
        ann.title = str(body["title"]).strip()[:160]
    if "content" in body:
        ann.content = str(body["content"]).strip()[:2000]
    if "level" in body and body["level"] in {"info", "warn", "danger"}:
        ann.level = body["level"]
    if "display_mode" in body and body["display_mode"] in {"banner", "popup"}:
        ann.display_mode = body["display_mode"]
    ann.updated_at = utcnow()
    await db.commit()
    return {"ok": True}


@router.delete("/admin/announcements/{ann_id}")
async def admin_delete_announcement(
    ann_id: str,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    ann = await db.get(SystemAnnouncement, ann_id)
    if ann is None:
        raise HTTPException(status_code=404, detail="公告不存在")
    await db.delete(ann)
    await db.commit()
    return {"ok": True}


@router.get("/admin/operations-settings")
async def admin_get_operations_settings(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    return await load_operations_settings(db)


@router.put("/admin/operations-settings")
async def admin_update_operations_settings(
    body: AdminOperationsSettingsRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    cur = await load_operations_settings(db)
    for k, v in body.model_dump(exclude_none=True).items():
        if k == "backup_domains":
            cur[k] = [str(x).strip() for x in v if str(x).strip()]
        else:
            cur[k] = v
    row = await db.get(PlatformSetting, "operations")
    if row is None:
        db.add(PlatformSetting(key="operations", value=cur))
    else:
        row.value = cur
        row.updated_at = utcnow()
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="OPERATIONS_SETTINGS_UPDATED",
        target_type="platform_setting",
        target_id="operations",
        target_label="平台运营与客服/备用域名配置",
        details=cur,
    )
    await db.commit()
    return {"ok": True, **cur}



# --- Customer-Consented Support Access (Owner initiates & can revoke anytime!) ---
@router.get("/workspace/support-grants")
async def list_workspace_support_grants(
    ctx: Annotated[AuthContext, Depends(get_current_ctx)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    rows = (
        await db.scalars(
            select(SupportAccessGrant)
            .where(SupportAccessGrant.tenant_id == ctx.tenant_id)
            .order_by(SupportAccessGrant.created_at.desc())
            .limit(20)
        )
    ).all()
    now = utcnow()
    items = []
    for g in rows:
        exp = _ensure_utc(g.expires_at)
        active = g.revoked_at is None and exp is not None and exp > now
        items.append(
            {
                "id": g.id,
                "mode": g.mode,
                "reason": g.reason,
                "granted_by_email": g.granted_by_email,
                "active": active,
                "expires_at": g.expires_at.isoformat(),
                "revoked_at": g.revoked_at.isoformat() if g.revoked_at else None,
                "last_entered_by_email": g.last_entered_by_email,
                "last_entered_at": g.last_entered_at.isoformat() if g.last_entered_at else None,
                "created_at": g.created_at.isoformat(),
            }
        )
    return {"items": items}


@router.post("/workspace/support-grants", status_code=status.HTTP_201_CREATED)
async def create_workspace_support_grant(
    body: SupportGrantCreateRequest,
    ctx: Annotated[AuthContext, Depends(require_owner)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    now = utcnow()
    # Revoke any previously active grant so only 1 clean active grant exists
    old_active = (
        await db.scalars(
            select(SupportAccessGrant).where(
                SupportAccessGrant.tenant_id == ctx.tenant_id,
                SupportAccessGrant.revoked_at.is_(None),
                SupportAccessGrant.expires_at > now,
            )
        )
    ).all()
    for o in old_active:
        o.revoked_at = now

    grant = SupportAccessGrant(
        tenant_id=ctx.tenant_id,
        granted_by_user_id=ctx.user_id,
        granted_by_email=ctx.email,
        mode=body.mode,
        reason=body.reason.strip()[:500],
        expires_at=now + timedelta(hours=body.duration_hours),
    )
    db.add(grant)
    mode_zh = "仅只读排障" if body.mode == "readonly" else "允许协助操作"
    tenant = await db.get(Tenant, ctx.tenant_id)
    db.add(
        EventLog(
            tenant_id=ctx.tenant_id,
            level="info",
            event_type="SUPPORT_ACCESS_GRANTED",
            message=f"{ctx.email} 开启了官方技术支持临时授权（{mode_zh}，有效期 {body.duration_hours} 小时）",
        )
    )
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="SUPPORT_GRANT_CREATED",
        target_type="tenant",
        target_id=ctx.tenant_id,
        target_label=tenant.name if tenant else ctx.tenant_id,
        details={"mode": body.mode, "duration_hours": body.duration_hours, "reason": grant.reason},
    )
    await db.commit()
    return {
        "id": grant.id,
        "mode": grant.mode,
        "reason": grant.reason,
        "expires_at": grant.expires_at.isoformat(),
        "active": True,
    }


@router.post("/workspace/support-grants/{grant_id}/revoke")
async def revoke_workspace_support_grant(
    grant_id: str,
    ctx: Annotated[AuthContext, Depends(require_owner)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    grant = await db.scalar(
        select(SupportAccessGrant).where(
            SupportAccessGrant.id == grant_id,
            SupportAccessGrant.tenant_id == ctx.tenant_id,
        )
    )
    if grant is None:
        raise HTTPException(status_code=404, detail="技术支持授权记录不存在")
    grant.revoked_at = utcnow()
    tenant = await db.get(Tenant, ctx.tenant_id)
    db.add(
        EventLog(
            tenant_id=ctx.tenant_id,
            level="warn",
            event_type="SUPPORT_ACCESS_REVOKED",
            message=f"{ctx.email} 已主动撤销官方技术支持临时授权，任何排障会话立即失效",
        )
    )
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="SUPPORT_GRANT_REVOKED",
        target_type="tenant",
        target_id=ctx.tenant_id,
        target_label=tenant.name if tenant else ctx.tenant_id,
        details={"grant_id": grant.id},
    )
    await db.commit()
    return {"ok": True}



# =============================================================================
# SUPERADMIN COMMERCIAL OPS: CARDS, ORDERS, AGENTS, WITHDRAWALS, HEALTH & OPS
# =============================================================================
class AdminGenerateCardsRequest(BaseModel):
    card_type: str = Field(default="renew", pattern="^(register|renew|upgrade|addon)$")
    plan_code: str = Field(default="pro", max_length=32)
    grant_days: int = Field(default=30, ge=1, le=1095)
    addon_accounts: int = Field(default=0, ge=0, le=5000)
    addon_tasks: int = Field(default=0, ge=0, le=200)
    addon_members: int = Field(default=0, ge=0, le=200)
    face_value_usdt: float | None = Field(default=None, ge=0)
    agent_id: str | None = None
    count: int = Field(default=1, ge=1, le=100)
    expire_days: int = Field(default=90, ge=1, le=730)
    prefix: str = Field(default="SC", max_length=12)
    note: str = Field(default="", max_length=240)


class AdminManualOrderRequest(BaseModel):
    tenant_id: str = Field(min_length=4, max_length=64)
    order_type: str = Field(default="renew", pattern="^(register|renew|upgrade|addon)$")
    plan_code: str = Field(default="pro", max_length=32)
    grant_days: int = Field(default=30, ge=0, le=1095)
    addon_accounts: int = Field(default=0, ge=0, le=5000)
    addon_tasks: int = Field(default=0, ge=0, le=200)
    addon_members: int = Field(default=0, ge=0, le=200)
    amount_usdt: float = Field(default=0.0, ge=0)
    amount_cny: float = Field(default=0.0, ge=0)
    currency: str = Field(default="USDT", pattern="^(USDT|CNY)$")
    pay_method: str = Field(default="usdt_trc20", max_length=32)
    tx_hash: str = Field(default="", max_length=160)
    is_first_order: bool = False
    note: str = Field(default="", max_length=300)


class AdminCreateAgentRequest(BaseModel):
    email: str = Field(min_length=4, max_length=200)
    password: str = Field(default="", max_length=128)  # required only if user email doesn't exist yet
    name: str = Field(min_length=1, max_length=120)
    code: str = Field(default="", max_length=32)
    mode: str = Field(default="both", pattern="^(both|commission|wholesale)$")
    first_order_rate: float = Field(default=0.30, ge=0.0, le=0.8)
    renewal_rate: float = Field(default=0.20, ge=0.0, le=0.8)
    wholesale_discount: float = Field(default=0.65, ge=0.1, le=1.0)
    usdt_trc20_address: str = Field(default="", max_length=128)
    support_contact: str = Field(default="", max_length=255)
    note: str = Field(default="", max_length=400)


class AdminUpdateAgentRequest(BaseModel):
    name: str | None = Field(default=None, max_length=120)
    mode: str | None = Field(default=None, pattern="^(both|commission|wholesale)$")
    status: str | None = Field(default=None, pattern="^(active|frozen)$")
    first_order_rate: float | None = Field(default=None, ge=0.0, le=0.8)
    renewal_rate: float | None = Field(default=None, ge=0.0, le=0.8)
    wholesale_discount: float | None = Field(default=None, ge=0.1, le=1.0)
    usdt_trc20_address: str | None = Field(default=None, max_length=128)
    support_contact: str | None = Field(default=None, max_length=255)
    note: str | None = Field(default=None, max_length=400)


class AdminAgentTopupRequest(BaseModel):
    amount_usdt: float = Field(gt=0, le=1000000)
    tx_hash: str = Field(default="", max_length=160)
    note: str = Field(default="", max_length=255)


class AdminProcessWithdrawalRequest(BaseModel):
    action: str = Field(pattern="^(approve|reject)$")
    tx_hash: str = Field(default="", max_length=160)
    admin_note: str = Field(default="", max_length=300)


class AdminAnnouncementRequest(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    content: str = Field(default="", max_length=2000)
    level: str = Field(default="info", pattern="^(info|warn|danger)$")
    display_mode: str = Field(default="banner", pattern="^(banner|popup)$")
    is_active: bool = True


class AdminOperationsSettingsRequest(BaseModel):
    support_contact: str | None = Field(default=None, max_length=255)
    backup_domains: list[str] | None = None
    grace_days: int | None = Field(default=None, ge=0, le=30)
    sleep_after_expired_days: int | None = Field(default=None, ge=1, le=90)
    usdt_trc20_receiver: str | None = Field(default=None, max_length=128)
    default_first_order_rate: float | None = Field(default=None, ge=0.0, le=0.8)
    default_renewal_rate: float | None = Field(default=None, ge=0.0, le=0.8)
    default_wholesale_discount: float | None = Field(default=None, ge=0.1, le=1.0)
    maintenance_notice: str | None = Field(default=None, max_length=500)


def _fmt_admin_card(c: LicenseCard, agent_code: str = "") -> dict[str, Any]:
    return {
        "id": c.id,
        "code": c.code,
        "batch_no": c.batch_no,
        "card_type": c.card_type,
        "plan_code": c.plan_code,
        "grant_days": c.grant_days,
        "addon_accounts": c.addon_accounts,
        "addon_tasks": c.addon_tasks,
        "addon_members": c.addon_members,
        "face_value_usdt": round(float(c.face_value_usdt or 0.0), 2),
        "wholesale_cost_usdt": round(float(c.wholesale_cost_usdt or 0.0), 2),
        "agent_id": c.agent_id,
        "agent_code": agent_code,
        "status": c.status,
        "redeemed_by_tenant_id": c.redeemed_by_tenant_id,
        "redeemed_by_email": c.redeemed_by_email,
        "redeemed_at": c.redeemed_at.isoformat() if c.redeemed_at else None,
        "expires_at": c.expires_at.isoformat() if c.expires_at else None,
        "note": c.note,
        "created_at": c.created_at.isoformat() if c.created_at else "",
    }


@router.get("/admin/cards")
async def admin_list_cards(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
    status_filter: str = Query(default="all", alias="status"),
    card_type: str = Query(default="all"),
    q: str = Query(default=""),
) -> dict:
    await clear_tenant_context(db)
    stmt = select(LicenseCard)
    if status_filter != "all":
        stmt = stmt.where(LicenseCard.status == status_filter)
    if card_type != "all":
        stmt = stmt.where(LicenseCard.card_type == card_type)
    if q.strip():
        pat = f"%{q.strip()}%"
        stmt = stmt.where(
            LicenseCard.code.ilike(pat) | LicenseCard.batch_no.ilike(pat) | LicenseCard.redeemed_by_email.ilike(pat) | LicenseCard.note.ilike(pat)
        )
    rows = (await db.scalars(stmt.order_by(LicenseCard.created_at.desc()).limit(250))).all()
    ag_map = {a.id: a.code for a in (await db.scalars(select(AgentProfile))).all()}
    return {
        "items": [_fmt_admin_card(c, ag_map.get(c.agent_id or "", "")) for c in rows],
        "total": len(rows),
    }


@router.post("/admin/cards/generate", status_code=status.HTTP_201_CREATED)
async def admin_generate_cards(
    body: AdminGenerateCardsRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    await ensure_default_plans(db)
    plan = await db.get(Plan, body.plan_code) if body.card_type != "addon" else None
    if body.card_type != "addon" and plan is None:
        raise HTTPException(status_code=400, detail="套餐不存在")
    if body.card_type == "addon" and (body.addon_accounts + body.addon_tasks + body.addon_members) <= 0:
        raise HTTPException(status_code=400, detail="扩容卡密至少需要填写 1 项增量配额")

    ag: AgentProfile | None = None
    if body.agent_id:
        ag = await db.get(AgentProfile, body.agent_id)
        if ag is None:
            raise HTTPException(status_code=404, detail="指定归属代理不存在")

    face = (
        round(float(body.face_value_usdt), 2)
        if body.face_value_usdt is not None
        else estimate_face_value_usdt(
            plan, body.card_type, body.grant_days, body.addon_accounts, body.addon_tasks, body.addon_members
        )
    )
    prefix = ag.code if ag else (body.prefix.strip() or "SC")
    batch_no = f"ADM-{utcnow().strftime('%Y%m%d%H%M')}"
    exp_at = utcnow() + timedelta(days=body.expire_days)

    created: list[LicenseCard] = []
    for _ in range(body.count):
        c = LicenseCard(
            code=generate_card_code(prefix=prefix, card_type=body.card_type),
            batch_no=batch_no,
            card_type=body.card_type,
            plan_code=body.plan_code if body.card_type != "addon" else "pro",
            grant_days=body.grant_days,
            addon_accounts=body.addon_accounts,
            addon_tasks=body.addon_tasks,
            addon_members=body.addon_members,
            face_value_usdt=face,
            wholesale_cost_usdt=0.0,
            agent_id=ag.id if ag else None,
            status="unused",
            expires_at=exp_at,
            note=body.note.strip(),
            created_by=ctx.user_id,
        )
        db.add(c)
        created.append(c)

    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="LICENSE_CARDS_GENERATED",
        target_type="license_card",
        target_id=batch_no,
        target_label=f"{body.card_type} × {body.count}",
        details={"plan_code": body.plan_code, "grant_days": body.grant_days, "face_value_usdt": face, "agent_id": body.agent_id},
    )
    await db.commit()
    return {
        "ok": True,
        "batch_no": batch_no,
        "items": [_fmt_admin_card(c, ag.code if ag else "") for c in created],
    }


@router.post("/admin/cards/{card_id}/revoke")
async def admin_revoke_card(
    card_id: str,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    card = await db.get(LicenseCard, card_id)
    if card is None:
        raise HTTPException(status_code=404, detail="卡密不存在")
    if card.status != "unused":
        raise HTTPException(status_code=400, detail="仅未核销卡密可作废")
    card.status = "revoked"
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="LICENSE_CARD_REVOKED",
        target_type="license_card",
        target_id=card.id,
        target_label=card.code,
    )
    await db.commit()
    return {"ok": True}


@router.get("/admin/orders")
async def admin_list_orders(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
    limit: int = Query(default=150, ge=1, le=500),
) -> dict:
    await clear_tenant_context(db)
    rows = (
        await db.scalars(select(CommercialOrder).order_by(CommercialOrder.created_at.desc()).limit(limit))
    ).all()
    ag_map = {a.id: a.code for a in (await db.scalars(select(AgentProfile))).all()}

    now = utcnow()
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)

    all_paid = (
        await db.scalars(select(CommercialOrder).where(CommercialOrder.status == "paid"))
    ).all()
    total_usdt = 0.0
    month_usdt = 0.0
    today_usdt = 0.0
    total_comm = 0.0
    for o in all_paid:
        amt = float(o.amount_usdt or 0.0)
        cm = float(o.commission_usdt or 0.0)
        total_usdt += amt
        total_comm += cm
        cdt = o.created_at if (o.created_at and o.created_at.tzinfo) else (o.created_at.replace(tzinfo=timezone.utc) if o.created_at else now)
        if cdt >= month_start:
            month_usdt += amt
        if cdt >= day_start:
            today_usdt += amt

    pending_wd = float(
        (
            await db.scalar(
                select(func.coalesce(func.sum(AgentWithdrawal.amount_usdt), 0.0)).where(
                    AgentWithdrawal.status == "pending"
                )
            )
        )
        or 0.0
    )

    return {
        "summary": {
            "today_usdt": round(today_usdt, 2),
            "month_usdt": round(month_usdt, 2),
            "total_usdt": round(total_usdt, 2),
            "total_commission_usdt": round(total_comm, 2),
            "net_revenue_usdt": round(total_usdt - total_comm, 2),
            "pending_withdrawals_usdt": round(pending_wd, 2),
        },
        "items": [
            {
                "id": o.id,
                "order_no": o.order_no,
                "tenant_id": o.tenant_id,
                "tenant_name": o.tenant_name,
                "agent_id": o.agent_id,
                "agent_code": ag_map.get(o.agent_id or "", ""),
                "order_type": o.order_type,
                "plan_code": o.plan_code,
                "grant_days": o.grant_days,
                "amount_usdt": round(float(o.amount_usdt or 0.0), 2),
                "amount_cny": round(float(o.amount_cny or 0.0), 2),
                "currency": o.currency,
                "pay_method": o.pay_method,
                "tx_hash": o.tx_hash,
                "card_code": o.card_code,
                "status": o.status,
                "commission_usdt": round(float(o.commission_usdt or 0.0), 2),
                "note": o.note,
                "operator_email": o.operator_email,
                "created_at": o.created_at.isoformat() if o.created_at else "",
            }
            for o in rows
        ],
    }


@router.post("/admin/orders/manual", status_code=status.HTTP_201_CREATED)
async def admin_create_manual_order(
    body: AdminManualOrderRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    """Record a confirmed manual USDT/CNY payment, extend/upgrade workspace, and auto-settle agent commission."""
    await clear_tenant_context(db)
    tenant = await db.get(Tenant, body.tenant_id)
    if tenant is None:
        raise HTTPException(status_code=404, detail="目标工作空间不存在")
    sub = await db.scalar(select(Subscription).where(Subscription.tenant_id == tenant.id))
    if sub is None:
        raise HTTPException(status_code=404, detail="该工作空间缺少订阅记录")

    now = utcnow()
    if body.order_type in {"register", "renew", "upgrade"}:
        plan = await db.get(Plan, body.plan_code)
        if plan is None:
            raise HTTPException(status_code=400, detail="套餐不存在")
        cur_end = sub.current_period_end
        if cur_end is not None and cur_end.tzinfo is None:
            cur_end = cur_end.replace(tzinfo=timezone.utc)
        base_dt = cur_end if (cur_end and cur_end > now) else now
        if body.order_type in {"register", "upgrade"} or sub.plan_code == "free":
            sub.plan_code = plan.code
        if body.grant_days > 0:
            sub.current_period_end = base_dt + timedelta(days=body.grant_days)
        sub.status = "active"
    elif body.order_type == "addon":
        cur_ae = tenant.addon_expires_at
        if cur_ae is not None and cur_ae.tzinfo is None:
            cur_ae = cur_ae.replace(tzinfo=timezone.utc)
        base_ae = cur_ae if (cur_ae and cur_ae > now) else now
        if cur_ae is None or cur_ae <= now:
            tenant.extra_accounts = 0
            tenant.extra_running_tasks = 0
            tenant.extra_members = 0
        tenant.extra_accounts = int(tenant.extra_accounts or 0) + body.addon_accounts
        tenant.extra_running_tasks = int(tenant.extra_running_tasks or 0) + body.addon_tasks
        tenant.extra_members = int(tenant.extra_members or 0) + body.addon_members
        tenant.addon_expires_at = base_ae + timedelta(days=max(1, body.grant_days or 30))

    eff_usdt = round(
        float(body.amount_usdt) if body.amount_usdt > 0 else (float(body.amount_cny) / 7.2 if body.amount_cny > 0 else 0.0),
        2,
    )
    order = CommercialOrder(
        order_no=generate_order_no(),
        tenant_id=tenant.id,
        tenant_name=tenant.name,
        agent_id=tenant.referred_by_agent_id,
        order_type=body.order_type,
        plan_code=body.plan_code,
        grant_days=body.grant_days,
        amount_usdt=eff_usdt,
        amount_cny=round(float(body.amount_cny or 0.0), 2),
        currency=body.currency,
        pay_method=body.pay_method,
        tx_hash=body.tx_hash.strip(),
        status="paid",
        note=body.note.strip() or f"超管手工入账（{body.order_type}）",
        operator_email=ctx.email,
    )
    db.add(order)
    await db.flush()

    comm = await settle_agent_commission(
        db, tenant.referred_by_agent_id, order, tenant, is_first_order=bool(body.is_first_order)
    )
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="MANUAL_ORDER_CREATED",
        target_type="order",
        target_id=order.order_no,
        target_label=f"{tenant.name} ({eff_usdt:.2f} USDT)",
        details={"order_type": body.order_type, "plan_code": body.plan_code, "grant_days": body.grant_days, "commission_usdt": comm},
    )
    await db.commit()
    return {"ok": True, "order_no": order.order_no, "commission_usdt": comm}


@router.get("/admin/agents")
async def admin_list_agents(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    agents = (await db.scalars(select(AgentProfile).order_by(AgentProfile.created_at.desc()))).all()
    u_map = {u.id: u for u in (await db.scalars(select(User))).all()}
    cust_rows = (
        await db.execute(
            select(Tenant.referred_by_agent_id, func.count(Tenant.id))
            .where(Tenant.referred_by_agent_id.is_not(None))
            .group_by(Tenant.referred_by_agent_id)
        )
    ).all()
    cust_map = {str(aid): int(c) for aid, c in cust_rows}
    card_rows = (
        await db.execute(
            select(LicenseCard.agent_id, func.count(LicenseCard.id))
            .where(LicenseCard.agent_id.is_not(None))
            .group_by(LicenseCard.agent_id)
        )
    ).all()
    card_map = {str(aid): int(c) for aid, c in card_rows}
    return {
        "items": [
            {
                "id": a.id,
                "user_id": a.user_id,
                "email": u_map[a.user_id].email if a.user_id in u_map else "",
                "code": a.code,
                "name": a.name,
                "mode": a.mode,
                "status": a.status,
                "first_order_rate": float(a.first_order_rate),
                "renewal_rate": float(a.renewal_rate),
                "wholesale_discount": float(a.wholesale_discount),
                "prepaid_balance_usdt": round(float(a.prepaid_balance_usdt or 0.0), 2),
                "commission_balance_usdt": round(float(a.commission_balance_usdt or 0.0), 2),
                "total_earned_usdt": round(float(a.total_earned_usdt or 0.0), 2),
                "total_withdrawn_usdt": round(float(a.total_withdrawn_usdt or 0.0), 2),
                "usdt_trc20_address": a.usdt_trc20_address,
                "support_contact": a.support_contact,
                "note": a.note,
                "customers_count": cust_map.get(a.id, 0),
                "cards_count": card_map.get(a.id, 0),
                "created_at": a.created_at.isoformat() if a.created_at else "",
            }
            for a in agents
        ]
    }


@router.post("/admin/agents", status_code=status.HTTP_201_CREATED)
async def admin_create_agent(
    body: AdminCreateAgentRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    await ensure_default_plans(db)
    email = body.email.strip().lower()
    user = await db.scalar(select(User).where(User.email == email))
    if user is None:
        if len(body.password.strip()) < 8:
            raise HTTPException(status_code=400, detail="该邮箱尚未注册账号，请填写至少 8 位初始密码以便自动开户")
        user = User(
            email=email,
            password_hash=hash_password(body.password.strip()),
            display_name=body.name.strip(),
        )
        tenant = Tenant(name=f"{body.name.strip()}（代理空间）", slug=f"agent-{secrets.token_hex(4)}")
        db.add_all([user, tenant])
        await db.flush()
        db.add(TenantMembership(tenant_id=tenant.id, user_id=user.id, role="owner"))
        await init_new_tenant_defaults(db, tenant.id, seed_sample=False, plan_code="free", trial_days=365)

    dup_ag = await db.scalar(select(AgentProfile).where(AgentProfile.user_id == user.id))
    if dup_ag is not None:
        raise HTTPException(status_code=409, detail="该用户已经是渠道代理")

    raw_code = "".join(ch for ch in (body.code.strip() or f"AG{secrets.token_hex(2)}").upper() if ch.isalnum())[:16]
    if not raw_code:
        raw_code = f"AG{secrets.token_hex(3).upper()}"
    if await db.scalar(select(AgentProfile).where(AgentProfile.code == raw_code)) is not None:
        raise HTTPException(status_code=409, detail=f"代理推广码「{raw_code}」已被占用")

    ag = AgentProfile(
        user_id=user.id,
        code=raw_code,
        name=body.name.strip(),
        mode=body.mode,
        status="active",
        first_order_rate=round(float(body.first_order_rate), 4),
        renewal_rate=round(float(body.renewal_rate), 4),
        wholesale_discount=round(float(body.wholesale_discount), 4),
        usdt_trc20_address=body.usdt_trc20_address.strip(),
        support_contact=body.support_contact.strip(),
        note=body.note.strip(),
    )
    db.add(ag)
    await db.flush()
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="AGENT_CREATED",
        target_type="agent",
        target_id=ag.id,
        target_label=f"{ag.name} ({ag.code})",
        details={"email": email, "mode": ag.mode},
    )
    await db.commit()
    return {"ok": True, "id": ag.id, "code": ag.code}


@router.patch("/admin/agents/{agent_id}")
async def admin_update_agent(
    agent_id: str,
    body: AdminUpdateAgentRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    ag = await db.get(AgentProfile, agent_id)
    if ag is None:
        raise HTTPException(status_code=404, detail="代理不存在")
    if body.name is not None and body.name.strip():
        ag.name = body.name.strip()
    if body.mode is not None:
        ag.mode = body.mode
    if body.status is not None:
        ag.status = body.status
    if body.first_order_rate is not None:
        ag.first_order_rate = round(float(body.first_order_rate), 4)
    if body.renewal_rate is not None:
        ag.renewal_rate = round(float(body.renewal_rate), 4)
    if body.wholesale_discount is not None:
        ag.wholesale_discount = round(float(body.wholesale_discount), 4)
    if body.usdt_trc20_address is not None:
        ag.usdt_trc20_address = body.usdt_trc20_address.strip()
    if body.support_contact is not None:
        ag.support_contact = body.support_contact.strip()
    if body.note is not None:
        ag.note = body.note.strip()
    ag.updated_at = utcnow()
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="AGENT_UPDATED",
        target_type="agent",
        target_id=ag.id,
        target_label=f"{ag.name} ({ag.code})",
        details=body.model_dump(exclude_none=True),
    )
    await db.commit()
    return {"ok": True}


@router.post("/admin/agents/{agent_id}/topup")
async def admin_topup_agent_prepaid(
    agent_id: str,
    body: AdminAgentTopupRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    ag = await db.get(AgentProfile, agent_id)
    if ag is None:
        raise HTTPException(status_code=404, detail="代理不存在")
    amt = round(float(body.amount_usdt), 2)
    ag.prepaid_balance_usdt = round(float(ag.prepaid_balance_usdt or 0.0) + amt, 2)
    ag.updated_at = utcnow()
    order = CommercialOrder(
        order_no=generate_order_no(),
        agent_id=ag.id,
        tenant_name=f"代理预存：{ag.name} ({ag.code})",
        order_type="agent_topup",
        amount_usdt=amt,
        currency="USDT",
        pay_method="usdt_trc20",
        tx_hash=body.tx_hash.strip(),
        status="paid",
        note=body.note.strip() or "代理预存货款入账",
        operator_email=ctx.email,
    )
    db.add(order)
    await db.flush()
    db.add(
        AgentCommissionLog(
            agent_id=ag.id,
            order_id=order.id,
            kind="topup",
            wallet="prepaid",
            amount_usdt=amt,
            balance_after_usdt=ag.prepaid_balance_usdt,
            note=body.note.strip() or f"超管入账预存货款（订单 {order.order_no}）",
        )
    )
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="AGENT_TOPUP",
        target_type="agent",
        target_id=ag.id,
        target_label=f"{ag.name} +{amt:.2f} USDT",
        details={"amount_usdt": amt, "tx_hash": body.tx_hash.strip()},
    )
    await db.commit()
    return {"ok": True, "prepaid_balance_usdt": ag.prepaid_balance_usdt, "order_no": order.order_no}


@router.get("/admin/withdrawals")
async def admin_list_withdrawals(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    rows = (
        await db.scalars(select(AgentWithdrawal).order_by(AgentWithdrawal.created_at.desc()).limit(150))
    ).all()
    ag_map = {a.id: a.name for a in (await db.scalars(select(AgentProfile))).all()}
    return {
        "items": [
            {
                "id": w.id,
                "agent_id": w.agent_id,
                "agent_code": w.agent_code,
                "agent_name": ag_map.get(w.agent_id, ""),
                "amount_usdt": round(float(w.amount_usdt or 0.0), 2),
                "usdt_address": w.usdt_address,
                "status": w.status,
                "tx_hash": w.tx_hash,
                "admin_note": w.admin_note,
                "processed_by": w.processed_by,
                "created_at": w.created_at.isoformat() if w.created_at else "",
                "processed_at": w.processed_at.isoformat() if w.processed_at else None,
            }
            for w in rows
        ]
    }


@router.post("/admin/withdrawals/{withdrawal_id}/process")
async def admin_process_withdrawal(
    withdrawal_id: str,
    body: AdminProcessWithdrawalRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    wd = await db.get(AgentWithdrawal, withdrawal_id)
    if wd is None:
        raise HTTPException(status_code=404, detail="提现记录不存在")
    if wd.status != "pending":
        raise HTTPException(status_code=400, detail="该提现单已处理")
    ag = await db.get(AgentProfile, wd.agent_id)
    wd.processed_by = ctx.email
    wd.processed_at = utcnow()
    wd.admin_note = body.admin_note.strip()
    if body.action == "approve":
        wd.status = "paid"
        wd.tx_hash = body.tx_hash.strip()
        if ag is not None:
            ag.total_withdrawn_usdt = round(float(ag.total_withdrawn_usdt or 0.0) + float(wd.amount_usdt or 0.0), 2)
            ag.updated_at = utcnow()
    else:
        wd.status = "rejected"
        if ag is not None:
            ag.commission_balance_usdt = round(float(ag.commission_balance_usdt or 0.0) + float(wd.amount_usdt or 0.0), 2)
            ag.updated_at = utcnow()
            db.add(
                AgentCommissionLog(
                    agent_id=ag.id,
                    kind="withdraw_refund",
                    wallet="commission",
                    amount_usdt=round(float(wd.amount_usdt or 0.0), 2),
                    balance_after_usdt=ag.commission_balance_usdt,
                    note=f"提现申请被驳回，退回佣金余额（{body.admin_note.strip() or '无备注'}）",
                )
            )
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action=f"WITHDRAWAL_{body.action.upper()}",
        target_type="withdrawal",
        target_id=wd.id,
        target_label=f"{wd.agent_code} {wd.amount_usdt:.2f} USDT",
        details={"tx_hash": wd.tx_hash, "note": wd.admin_note},
    )
    await db.commit()
    return {"ok": True, "status": wd.status}


@router.get("/admin/system-health")
async def admin_system_health(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    """Real-time server CPU/RAM/disk telemetry, global online TG accounts, Top-10 resource tenants & expiring soon list."""
    await clear_tenant_context(db)
    host = read_host_resource_snapshot()
    gw = proxy_gateway.get_stats()

    # Live in-memory connected TG accounts grouped by tenant_id
    live_by_tenant: dict[str, int] = {}
    for tid, _aid in list(telegram_pool._clients.keys()):
        live_by_tenant[tid] = live_by_tenant.get(tid, 0) + 1
    total_live_tg = sum(live_by_tenant.values())

    run_task_rows = (
        await db.execute(
            select(Task.tenant_id, func.count(Task.id))
            .where(Task.status == "running")
            .group_by(Task.tenant_id)
        )
    ).all()
    run_tasks_by_tenant = {str(tid): int(c) for tid, c in run_task_rows}
    total_run_tasks = sum(run_tasks_by_tenant.values())

    acc_rows = (
        await db.execute(select(Account.tenant_id, func.count(Account.id)).group_by(Account.tenant_id))
    ).all()
    acc_by_tenant = {str(tid): int(c) for tid, c in acc_rows}

    tenants = (await db.scalars(select(Tenant))).all()
    subs = {s.tenant_id: s for s in (await db.scalars(select(Subscription))).all()}
    plans = {p.code: p for p in (await db.scalars(select(Plan))).all()}
    ag_map = {a.id: a.code for a in (await db.scalars(select(AgentProfile))).all()}

    top_tenants = []
    expiring_soon = []
    for t in tenants:
        sub = subs.get(t.id)
        plan = plans.get(sub.plan_code) if sub else None
        exp = get_subscription_expiry_state(sub)
        live_c = live_by_tenant.get(t.id, 0)
        run_c = run_tasks_by_tenant.get(t.id, 0)
        tot_a = acc_by_tenant.get(t.id, 0)
        top_tenants.append(
            {
                "tenant_id": t.id,
                "tenant_name": t.name,
                "status": t.status,
                "plan_code": sub.plan_code if sub else "free",
                "plan_name": plan.name if plan else "体验版",
                "live_accounts": live_c,
                "total_accounts": tot_a,
                "running_tasks": run_c,
                "agent_code": ag_map.get(t.referred_by_agent_id or "", ""),
            }
        )
        if exp["days_left"] <= 7:
            expiring_soon.append(
                {
                    "tenant_id": t.id,
                    "tenant_name": t.name,
                    "plan_code": sub.plan_code if sub else "free",
                    "plan_name": plan.name if plan else "体验版",
                    "days_left": exp["days_left"],
                    "expired": exp["expired"],
                    "current_period_end": exp["period_end"],
                    "agent_code": ag_map.get(t.referred_by_agent_id or "", ""),
                }
            )

    top_tenants.sort(key=lambda x: (-x["live_accounts"], -x["running_tasks"], -x["total_accounts"]))
    expiring_soon.sort(key=lambda x: x["days_left"])

    return {
        "host": host,
        "runtime": {
            "live_tg_accounts": total_live_tg,
            "running_tasks": total_run_tasks,
            "active_proxy_routes": int(gw.get("active_routes") or 0),
            "proxy_gateway_running": bool(gw.get("running", False)),
            "tenants_total": len(tenants),
        },
        "top_tenants": top_tenants[:10],
        "expiring_soon": expiring_soon[:20],
    }


@router.post("/admin/expiry-sweep")
async def admin_trigger_expiry_sweep(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    res = await run_expiry_sweep_once()
    await clear_tenant_context(db)
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="EXPIRY_SWEEP_MANUAL",
        target_type="platform",
        target_id="expiry_sweep",
        target_label=f"暂停 {res['paused_tasks']} 任务 / 下线 {res['disconnected_accounts']} 号",
    )
    await db.commit()
    return {"ok": True, **res}


@router.get("/admin/announcements")
async def admin_list_announcements(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    rows = (
        await db.scalars(select(SystemAnnouncement).order_by(SystemAnnouncement.created_at.desc()).limit(50))
    ).all()
    return {
        "items": [
            {
                "id": a.id,
                "title": a.title,
                "content": a.content,
                "level": a.level,
                "display_mode": a.display_mode,
                "is_active": bool(a.is_active),
                "created_by": a.created_by,
                "created_at": a.created_at.isoformat() if a.created_at else "",
            }
            for a in rows
        ]
    }


@router.post("/admin/announcements", status_code=status.HTTP_201_CREATED)
async def admin_create_announcement(
    body: AdminAnnouncementRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    ann = SystemAnnouncement(
        title=body.title.strip(),
        content=body.content.strip(),
        level=body.level,
        display_mode=body.display_mode,
        is_active=bool(body.is_active),
        created_by=ctx.email,
    )
    db.add(ann)
    await db.flush()
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="ANNOUNCEMENT_CREATED",
        target_type="announcement",
        target_id=ann.id,
        target_label=ann.title,
    )
    await db.commit()
    return {"ok": True, "id": ann.id}


@router.patch("/admin/announcements/{ann_id}")
async def admin_toggle_announcement(
    ann_id: str,
    body: dict[str, Any],
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    ann = await db.get(SystemAnnouncement, ann_id)
    if ann is None:
        raise HTTPException(status_code=404, detail="公告不存在")
    if "is_active" in body:
        ann.is_active = bool(body["is_active"])
    if "title" in body and str(body["title"]).strip():
        ann.title = str(body["title"]).strip()[:160]
    if "content" in body:
        ann.content = str(body["content"]).strip()[:2000]
    if "level" in body and body["level"] in {"info", "warn", "danger"}:
        ann.level = body["level"]
    if "display_mode" in body and body["display_mode"] in {"banner", "popup"}:
        ann.display_mode = body["display_mode"]
    ann.updated_at = utcnow()
    await db.commit()
    return {"ok": True}


@router.delete("/admin/announcements/{ann_id}")
async def admin_delete_announcement(
    ann_id: str,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    ann = await db.get(SystemAnnouncement, ann_id)
    if ann is None:
        raise HTTPException(status_code=404, detail="公告不存在")
    await db.delete(ann)
    await db.commit()
    return {"ok": True}


@router.get("/admin/operations-settings")
async def admin_get_operations_settings(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    return await load_operations_settings(db)


@router.put("/admin/operations-settings")
async def admin_update_operations_settings(
    body: AdminOperationsSettingsRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    cur = await load_operations_settings(db)
    for k, v in body.model_dump(exclude_none=True).items():
        if k == "backup_domains":
            cur[k] = [str(x).strip() for x in v if str(x).strip()]
        else:
            cur[k] = v
    row = await db.get(PlatformSetting, "operations")
    if row is None:
        db.add(PlatformSetting(key="operations", value=cur))
    else:
        row.value = cur
        row.updated_at = utcnow()
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="OPERATIONS_SETTINGS_UPDATED",
        target_type="platform_setting",
        target_id="operations",
        target_label="平台运营与客服/备用域名配置",
        details=cur,
    )
    await db.commit()
    return {"ok": True, **cur}



# =============================================================================
# PART B: PLATFORM SUPERADMIN CONSOLE (/api/saas/admin/*)
# =============================================================================
@router.get("/admin/overview")
async def admin_overview(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await ensure_default_plans(db)
    now = utcnow()
    users_total = int((await db.scalar(select(func.count(User.id)))) or 0)
    active_users = int((await db.scalar(select(func.count(User.id)).where(User.is_active.is_(True)))) or 0)
    superadmins_total = int((await db.scalar(select(func.count(User.id)).where(User.is_superadmin.is_(True)))) or 0)
    tenants_total = int((await db.scalar(select(func.count(Tenant.id)))) or 0)
    suspended_tenants = int((await db.scalar(select(func.count(Tenant.id)).where(Tenant.status == "suspended"))) or 0)
    accounts_total = int((await db.scalar(select(func.count(Account.id)))) or 0)
    running_tasks = int((await db.scalar(select(func.count(Task.id)).where(Task.status == "running"))) or 0)
    subs_all = (await db.scalars(select(Subscription))).all()
    ai_tokens_total = sum(effective_sub_ai_tokens_used(s) for s in subs_all)
    active_support_grants = int(
        (
            await db.scalar(
                select(func.count(SupportAccessGrant.id)).where(
                    SupportAccessGrant.revoked_at.is_(None),
                    SupportAccessGrant.expires_at > now,
                )
            )
        )
        or 0
    )

    plan_dist_rows = (
        await db.execute(select(Subscription.plan_code, func.count(Subscription.id)).group_by(Subscription.plan_code))
    ).all()
    plan_dist = {str(code): int(cnt) for code, cnt in plan_dist_rows}

    gw = proxy_gateway.get_stats()
    live_tg_count = (
        sum(len(v) if isinstance(v, dict) else 1 for v in telegram_pool._clients.values())
        if hasattr(telegram_pool, "_clients")
        else 0
    )

    return {
        "kpis": {
            "users_total": users_total,
            "active_users": active_users,
            "superadmins_total": superadmins_total,
            "tenants_total": tenants_total,
            "suspended_tenants": suspended_tenants,
            "accounts_total": accounts_total,
            "live_tg_accounts": live_tg_count,
            "running_tasks": running_tasks,
            "active_proxy_routes": gw.get("active_routes", 0),
            "ai_tokens_total": ai_tokens_total,
            "active_support_grants": active_support_grants,
        },
        "plan_distribution": plan_dist,
        "proxy_gateway": gw,
    }


@router.get("/admin/users")
async def admin_list_users(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
    q: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> dict:
    base = select(User)
    if q and q.strip():
        pat = f"%{q.strip()}%"
        base = base.where(User.email.ilike(pat) | User.display_name.ilike(pat))
    if status_filter == "active":
        base = base.where(User.is_active.is_(True))
    elif status_filter == "disabled":
        base = base.where(User.is_active.is_(False))
    elif status_filter == "superadmin":
        base = base.where(User.is_superadmin.is_(True))

    total = int((await db.scalar(select(func.count()).select_from(base.subquery()))) or 0)
    users = (await db.scalars(base.order_by(User.created_at.desc()).offset(offset).limit(limit))).all()
    uids = [u.id for u in users]
    ws_by_user: dict[str, list[dict[str, Any]]] = {}
    if uids:
        m_rows = (
            await db.execute(
                select(TenantMembership, Tenant)
                .join(Tenant, Tenant.id == TenantMembership.tenant_id)
                .where(TenantMembership.user_id.in_(uids))
            )
        ).all()
        for m, t in m_rows:
            ws_by_user.setdefault(m.user_id, []).append(
                {"tenant_id": t.id, "tenant_name": t.name, "role": m.role, "status": t.status}
            )

    return {
        "total": total,
        "items": [
            {
                "id": u.id,
                "email": u.email,
                "display_name": u.display_name or u.email.split("@")[0],
                "is_active": bool(u.is_active),
                "is_superadmin": bool(u.is_superadmin),
                "disabled_reason": u.disabled_reason or "",
                "last_login_at": u.last_login_at.isoformat() if u.last_login_at else None,
                "created_at": u.created_at.isoformat() if u.created_at else "",
                "workspaces": ws_by_user.get(u.id, []),
            }
            for u in users
        ],
    }


class AdminCreateUserRequest(BaseModel):
    email: str = Field(min_length=4, max_length=200)
    password: str = Field(min_length=8, max_length=128)
    display_name: str = Field(default="", max_length=120)
    workspace_name: str = Field(default="", max_length=120)
    plan_code: str = Field(default="pro", max_length=32)
    trial_days: int = Field(default=30, ge=1, le=3650)
    is_superadmin: bool = False


class AdminUpdateUserRequest(BaseModel):
    display_name: str | None = Field(default=None, max_length=120)
    is_active: bool | None = None
    disabled_reason: str | None = Field(default=None, max_length=300)
    is_superadmin: bool | None = None
    new_password: str | None = Field(default=None, min_length=8, max_length=128)


@router.post("/admin/users", status_code=status.HTTP_201_CREATED)
async def admin_create_user(
    body: AdminCreateUserRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await ensure_default_plans(db)
    email = body.email.strip().lower()
    if "@" not in email or "." not in email.split("@")[-1]:
        raise HTTPException(status_code=400, detail="请输入有效的邮箱地址")
    if await db.scalar(select(User).where(User.email == email)) is not None:
        raise HTTPException(status_code=409, detail="该邮箱已存在")

    ws_name = body.workspace_name.strip() or f"{body.display_name.strip() or email.split('@')[0]}的工作空间"
    user = User(
        email=email,
        password_hash=hash_password(body.password),
        display_name=body.display_name.strip() or email.split("@")[0],
        is_superadmin=bool(body.is_superadmin),
    )
    tenant = Tenant(name=ws_name, slug=_make_slug(ws_name))
    db.add_all([user, tenant])
    await db.flush()

    db.add(TenantMembership(tenant_id=tenant.id, user_id=user.id, role="owner"))
    await init_new_tenant_defaults(
        db, tenant.id, seed_sample=False, plan_code=body.plan_code, trial_days=body.trial_days
    )
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="USER_CREATED",
        target_type="user",
        target_id=user.id,
        target_label=user.email,
        details={"workspace_name": ws_name, "plan_code": body.plan_code, "trial_days": body.trial_days, "is_superadmin": user.is_superadmin},
    )
    await db.commit()
    return {"ok": True, "user_id": user.id, "tenant_id": tenant.id, "email": user.email}


@router.patch("/admin/users/{user_id}")
async def admin_update_user(
    user_id: str,
    body: AdminUpdateUserRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    user = await db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="用户不存在")

    changes: dict[str, Any] = {}
    if body.display_name is not None and body.display_name.strip():
        user.display_name = body.display_name.strip()[:120]
        changes["display_name"] = user.display_name

    # Guard against locking out the last active superadmin
    if (body.is_superadmin is False or body.is_active is False) and user.is_superadmin:
        active_supers = int(
            (
                await db.scalar(
                    select(func.count(User.id)).where(User.is_superadmin.is_(True), User.is_active.is_(True))
                )
            )
            or 0
        )
        if active_supers <= 1:
            raise HTTPException(status_code=400, detail="系统至少需保留 1 位可用超级管理员，无法停用或撤销")

    if body.is_superadmin is not None:
        user.is_superadmin = body.is_superadmin
        changes["is_superadmin"] = user.is_superadmin

    if body.is_active is not None:
        user.is_active = body.is_active
        changes["is_active"] = user.is_active
        if not body.is_active:
            user.disabled_reason = (body.disabled_reason or "已被平台管理员停用").strip()[:300]
            # Immediately revoke all refresh tokens so the banned user is kicked out
            await db.execute(update(RefreshToken).where(RefreshToken.user_id == user.id).values(revoked=True))
        else:
            user.disabled_reason = ""
    elif body.disabled_reason is not None:
        user.disabled_reason = body.disabled_reason.strip()[:300]

    if body.new_password:
        user.password_hash = hash_password(body.new_password)
        await db.execute(update(RefreshToken).where(RefreshToken.user_id == user.id).values(revoked=True))
        changes["password_reset"] = True

    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="USER_UPDATED",
        target_type="user",
        target_id=user.id,
        target_label=user.email,
        details=changes,
    )
    await db.commit()
    return {"ok": True, "id": user.id, "is_active": user.is_active, "is_superadmin": user.is_superadmin}


@router.get("/admin/tenants")
async def admin_list_tenants(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
    q: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    plan_code: str | None = Query(default=None),
) -> dict:
    base = select(Tenant)
    if q and q.strip():
        pat = f"%{q.strip()}%"
        base = base.where(Tenant.name.ilike(pat) | Tenant.slug.ilike(pat))
    if status_filter in {"active", "suspended"}:
        base = base.where(Tenant.status == status_filter)
    tenants = (await db.scalars(base.order_by(Tenant.created_at.desc()).limit(200))).all()

    plans_by_code = {p.code: p for p in (await db.scalars(select(Plan))).all()}
    subs_by_tid = {s.tenant_id: s for s in (await db.scalars(select(Subscription))).all()}

    acc_counts = dict((await db.execute(select(Account.tenant_id, func.count(Account.id)).group_by(Account.tenant_id))).all())
    mem_counts = dict((await db.execute(select(TenantMembership.tenant_id, func.count(TenantMembership.id)).group_by(TenantMembership.tenant_id))).all())
    task_run_counts = dict(
        (await db.execute(select(Task.tenant_id, func.count(Task.id)).where(Task.status == "running").group_by(Task.tenant_id))).all()
    )
    proxy_sub_counts = dict(
        (await db.execute(select(ProxyServer.tenant_id, func.count(ProxyServer.id)).where(ProxyServer.proxy_type == "订阅").group_by(ProxyServer.tenant_id))).all()
    )
    proxy_node_counts = dict(
        (await db.execute(select(ProxyServer.tenant_id, func.coalesce(func.sum(ProxyServer.nodes_total), 0)).group_by(ProxyServer.tenant_id))).all()
    )

    owner_rows = (
        await db.execute(
            select(TenantMembership.tenant_id, User.email)
            .join(User, User.id == TenantMembership.user_id)
            .where(TenantMembership.role == "owner")
        )
    ).all()
    owner_by_tid: dict[str, str] = {}
    for tid, em in owner_rows:
        owner_by_tid.setdefault(tid, em)

    now = utcnow()
    active_grants = (
        await db.scalars(
            select(SupportAccessGrant)
            .where(SupportAccessGrant.revoked_at.is_(None), SupportAccessGrant.expires_at > now)
            .order_by(SupportAccessGrant.created_at.desc())
        )
    ).all()
    grant_by_tid: dict[str, SupportAccessGrant] = {}
    for g in active_grants:
        grant_by_tid.setdefault(g.tenant_id, g)

    items = []
    for t in tenants:
        sub = subs_by_tid.get(t.id)
        if plan_code and plan_code != "all" and (sub.plan_code if sub else "free") != plan_code:
            continue
        plan = plans_by_code.get(sub.plan_code) if sub else plans_by_code.get("free")
        quotas = compute_effective_quotas(plan, sub)
        ag = grant_by_tid.get(t.id)
        items.append(
            {
                "id": t.id,
                "name": t.name,
                "slug": t.slug,
                "status": t.status,
                "suspended_reason": t.suspended_reason or "",
                "owner_email": owner_by_tid.get(t.id, "-"),
                "plan_code": sub.plan_code if sub else "free",
                "plan_name": plan.name if plan else "体验版",
                "sub_status": sub.status if sub else "active",
                "current_period_end": sub.current_period_end.isoformat() if sub else "",
                "ai_tokens_used": effective_sub_ai_tokens_used(sub),
                "quota_overrides": (sub.quota_overrides or {}) if sub else {},
                "quotas": quotas,
                "usage": {
                    "accounts": int(acc_counts.get(t.id, 0)),
                    "members": int(mem_counts.get(t.id, 0)),
                    "running_tasks": int(task_run_counts.get(t.id, 0)),
                    "proxy_subs": int(proxy_sub_counts.get(t.id, 0)),
                    "proxy_nodes": int(proxy_node_counts.get(t.id, 0)),
                },
                "active_support_grant": (
                    {
                        "id": ag.id,
                        "mode": ag.mode,
                        "reason": ag.reason,
                        "granted_by_email": ag.granted_by_email,
                        "expires_at": ag.expires_at.isoformat(),
                    }
                    if ag
                    else None
                ),
                "created_at": t.created_at.isoformat() if t.created_at else "",
            }
        )
    return {"total": len(items), "items": items}


class AdminCreateTenantRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    owner_email: str = Field(min_length=4, max_length=200)
    plan_code: str = Field(default="pro", max_length=32)
    trial_days: int = Field(default=30, ge=1, le=3650)


class AdminUpdateTenantRequest(BaseModel):
    name: str | None = Field(default=None, max_length=120)
    status: str | None = Field(default=None, pattern="^(active|suspended)$")
    suspended_reason: str | None = Field(default=None, max_length=300)
    plan_code: str | None = Field(default=None, max_length=32)
    sub_status: str | None = Field(default=None, pattern="^(trialing|active|past_due|canceled)$")
    extend_days: int | None = Field(default=None, ge=-365, le=3650)
    quota_overrides: dict[str, int | None] | None = None
    reset_ai_tokens: bool | None = None


@router.post("/admin/tenants", status_code=status.HTTP_201_CREATED)
async def admin_create_tenant(
    body: AdminCreateTenantRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    """Superadmin-only: provision an extra standalone workspace for a VIP customer."""
    await ensure_default_plans(db)
    owner = await db.scalar(select(User).where(User.email == body.owner_email.strip().lower()))
    if owner is None:
        raise HTTPException(status_code=404, detail="指定的拥有者邮箱尚未注册")
    tenant = Tenant(name=body.name.strip(), slug=_make_slug(body.name))
    db.add(tenant)
    await db.flush()
    db.add(TenantMembership(tenant_id=tenant.id, user_id=owner.id, role="owner"))
    await init_new_tenant_defaults(
        db, tenant.id, seed_sample=False, plan_code=body.plan_code, trial_days=body.trial_days
    )
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="TENANT_CREATED",
        target_type="tenant",
        target_id=tenant.id,
        target_label=tenant.name,
        details={"owner_email": owner.email, "plan_code": body.plan_code, "trial_days": body.trial_days},
    )
    await db.commit()
    return {"ok": True, "id": tenant.id, "name": tenant.name}


@router.patch("/admin/tenants/{tenant_id}")
async def admin_update_tenant(
    tenant_id: str,
    body: AdminUpdateTenantRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    tenant = await db.get(Tenant, tenant_id)
    if tenant is None:
        raise HTTPException(status_code=404, detail="工作空间不存在")
    sub = await db.scalar(select(Subscription).where(Subscription.tenant_id == tenant_id))
    changes: dict[str, Any] = {}

    if body.name is not None and body.name.strip():
        tenant.name = body.name.strip()[:120]
        changes["name"] = tenant.name

    if body.status is not None:
        tenant.status = body.status
        changes["status"] = body.status
        if body.status == "suspended":
            tenant.suspended_reason = (body.suspended_reason or "已被平台冻结").strip()[:300]
            await task_executor.stop_tenant_all(tenant_id)
            await telegram_pool.disconnect_tenant_all(tenant_id)
            await stop_tenant_proxy_gateway(db, tenant_id)
        else:
            tenant.suspended_reason = ""

    if sub is not None:
        if body.plan_code is not None:
            if await db.get(Plan, body.plan_code) is None:
                raise HTTPException(status_code=400, detail="套餐不存在")
            sub.plan_code = body.plan_code
            changes["plan_code"] = body.plan_code
        if body.sub_status is not None:
            sub.status = body.sub_status
            changes["sub_status"] = body.sub_status
        if body.extend_days is not None and body.extend_days != 0:
            base_dt = _ensure_utc(sub.current_period_end) or utcnow()
            if base_dt < utcnow() and body.extend_days > 0:
                base_dt = utcnow()
            sub.current_period_end = base_dt + timedelta(days=body.extend_days)
            changes["extend_days"] = body.extend_days
        if body.quota_overrides is not None:
            allowed_q = {
                "max_accounts",
                "max_running_tasks",
                "max_members",
                "max_proxy_subs",
                "max_proxy_nodes",
                "monthly_ai_tokens",
                "max_upload_mb",
            }
            cleaned = {
                k: int(v)
                for k, v in body.quota_overrides.items()
                if k in allowed_q and v is not None and int(v) > 0
            }
            sub.quota_overrides = cleaned
            changes["quota_overrides"] = cleaned
        if body.reset_ai_tokens:
            sub.ai_tokens_used = 0
            sub.ai_tokens_month = current_ai_month()
            changes["reset_ai_tokens"] = True

    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="TENANT_UPDATED",
        target_type="tenant",
        target_id=tenant.id,
        target_label=tenant.name,
        details=changes,
    )
    await db.commit()
    return {"ok": True, "id": tenant.id, "status": tenant.status}


@router.post("/admin/tenants/{tenant_id}/emergency-stop")
async def admin_emergency_stop_tenant(
    tenant_id: str,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    tenant = await db.get(Tenant, tenant_id)
    if tenant is None:
        raise HTTPException(status_code=404, detail="工作空间不存在")
    await task_executor.stop_tenant_all(tenant_id)
    await telegram_pool.disconnect_tenant_all(tenant_id)
    await stop_tenant_proxy_gateway(db, tenant_id)
    await db.execute(update(Task).where(Task.tenant_id == tenant_id, Task.status == "running").values(status="paused"))
    db.add(
        EventLog(
            tenant_id=tenant_id,
            level="warn",
            event_type="ADMIN_EMERGENCY_STOP",
            message=f"平台管理员 ({ctx.email}) 执行了紧急停止：已暂停所有运行中任务并断开代理与账号连接",
        )
    )
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="TENANT_EMERGENCY_STOP",
        target_type="tenant",
        target_id=tenant.id,
        target_label=tenant.name,
    )
    await db.commit()
    return {"ok": True, "message": f"已紧急停止「{tenant.name}」的全部运行任务与代理路由"}


# --- Customer-Consented Support Enter / Exit (Superadmin ONLY with active customer grant!) ---
class SupportEnterRequest(BaseModel):
    tenant_id: str = Field(min_length=8, max_length=64)


@router.post("/admin/support/enter")
async def admin_enter_support_session(
    body: SupportEnterRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    tenant = await db.get(Tenant, body.tenant_id)
    if tenant is None:
        raise HTTPException(status_code=404, detail="目标工作空间不存在")

    now = utcnow()
    grant = await db.scalar(
        select(SupportAccessGrant)
        .where(
            SupportAccessGrant.tenant_id == tenant.id,
            SupportAccessGrant.revoked_at.is_(None),
            SupportAccessGrant.expires_at > now,
        )
        .order_by(SupportAccessGrant.created_at.desc())
        .limit(1)
    )
    if grant is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="客户尚未开启临时技术支持授权（或授权已过期/已撤销），平台管理员无法未经授权进入客户空间",
        )

    exp = _ensure_utc(grant.expires_at) or (now + timedelta(minutes=30))
    remaining_sec = max(60, min(int((exp - now).total_seconds()), 4 * 3600))
    grant.last_entered_by_email = ctx.email
    grant.last_entered_at = now

    eff_role = "admin" if grant.mode == "assist" else "viewer"
    support_token = create_access_token(
        ctx.user_id,
        tenant.id,
        eff_role,
        ctx.email,
        extra_claims={"support_grant_id": grant.id, "support_mode": grant.mode},
        ttl_seconds=remaining_sec,
    )

    mode_zh = "仅只读排障" if grant.mode == "readonly" else "协助操作"
    db.add(
        EventLog(
            tenant_id=tenant.id,
            level="info",
            event_type="SUPPORT_SESSION_ENTERED",
            message=f"官方技术支持 ({ctx.email}) 凭您的临时授权进入工作空间（{mode_zh}）",
        )
    )
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="SUPPORT_SESSION_ENTERED",
        target_type="support",
        target_id=grant.id,
        target_label=tenant.name,
        details={"tenant_id": tenant.id, "mode": grant.mode, "expires_at": exp.isoformat()},
    )
    await db.commit()
    return {
        "ok": True,
        "support_access_token": support_token,
        "tenant_id": tenant.id,
        "tenant_name": tenant.name,
        "grant_id": grant.id,
        "mode": grant.mode,
        "expires_at": exp.isoformat(),
    }


@router.post("/admin/support/exit")
async def admin_exit_support_session(
    ctx: Annotated[AuthContext, Depends(get_current_ctx)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    if not ctx.is_support_session:
        return {"ok": True}
    tenant = await db.get(Tenant, ctx.tenant_id)
    db.add(
        EventLog(
            tenant_id=ctx.tenant_id,
            level="info",
            event_type="SUPPORT_SESSION_EXITED",
            message=f"官方技术支持 ({ctx.email}) 已退出排障会话",
        )
    )
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="SUPPORT_SESSION_EXITED",
        target_type="support",
        target_id=ctx.support_grant_id or "",
        target_label=tenant.name if tenant else ctx.tenant_id,
    )
    await db.commit()
    return {"ok": True}



# =============================================================================
# SUPERADMIN COMMERCIAL OPS: CARDS, ORDERS, AGENTS, WITHDRAWALS, HEALTH & OPS
# =============================================================================
class AdminGenerateCardsRequest(BaseModel):
    card_type: str = Field(default="renew", pattern="^(register|renew|upgrade|addon)$")
    plan_code: str = Field(default="pro", max_length=32)
    grant_days: int = Field(default=30, ge=1, le=1095)
    addon_accounts: int = Field(default=0, ge=0, le=5000)
    addon_tasks: int = Field(default=0, ge=0, le=200)
    addon_members: int = Field(default=0, ge=0, le=200)
    face_value_usdt: float | None = Field(default=None, ge=0)
    agent_id: str | None = None
    count: int = Field(default=1, ge=1, le=100)
    expire_days: int = Field(default=90, ge=1, le=730)
    prefix: str = Field(default="SC", max_length=12)
    note: str = Field(default="", max_length=240)


class AdminManualOrderRequest(BaseModel):
    tenant_id: str = Field(min_length=4, max_length=64)
    order_type: str = Field(default="renew", pattern="^(register|renew|upgrade|addon)$")
    plan_code: str = Field(default="pro", max_length=32)
    grant_days: int = Field(default=30, ge=0, le=1095)
    addon_accounts: int = Field(default=0, ge=0, le=5000)
    addon_tasks: int = Field(default=0, ge=0, le=200)
    addon_members: int = Field(default=0, ge=0, le=200)
    amount_usdt: float = Field(default=0.0, ge=0)
    amount_cny: float = Field(default=0.0, ge=0)
    currency: str = Field(default="USDT", pattern="^(USDT|CNY)$")
    pay_method: str = Field(default="usdt_trc20", max_length=32)
    tx_hash: str = Field(default="", max_length=160)
    is_first_order: bool = False
    note: str = Field(default="", max_length=300)


class AdminCreateAgentRequest(BaseModel):
    email: str = Field(min_length=4, max_length=200)
    password: str = Field(default="", max_length=128)  # required only if user email doesn't exist yet
    name: str = Field(min_length=1, max_length=120)
    code: str = Field(default="", max_length=32)
    mode: str = Field(default="both", pattern="^(both|commission|wholesale)$")
    first_order_rate: float = Field(default=0.30, ge=0.0, le=0.8)
    renewal_rate: float = Field(default=0.20, ge=0.0, le=0.8)
    wholesale_discount: float = Field(default=0.65, ge=0.1, le=1.0)
    usdt_trc20_address: str = Field(default="", max_length=128)
    support_contact: str = Field(default="", max_length=255)
    note: str = Field(default="", max_length=400)


class AdminUpdateAgentRequest(BaseModel):
    name: str | None = Field(default=None, max_length=120)
    mode: str | None = Field(default=None, pattern="^(both|commission|wholesale)$")
    status: str | None = Field(default=None, pattern="^(active|frozen)$")
    first_order_rate: float | None = Field(default=None, ge=0.0, le=0.8)
    renewal_rate: float | None = Field(default=None, ge=0.0, le=0.8)
    wholesale_discount: float | None = Field(default=None, ge=0.1, le=1.0)
    usdt_trc20_address: str | None = Field(default=None, max_length=128)
    support_contact: str | None = Field(default=None, max_length=255)
    note: str | None = Field(default=None, max_length=400)


class AdminAgentTopupRequest(BaseModel):
    amount_usdt: float = Field(gt=0, le=1000000)
    tx_hash: str = Field(default="", max_length=160)
    note: str = Field(default="", max_length=255)


class AdminProcessWithdrawalRequest(BaseModel):
    action: str = Field(pattern="^(approve|reject)$")
    tx_hash: str = Field(default="", max_length=160)
    admin_note: str = Field(default="", max_length=300)


class AdminAnnouncementRequest(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    content: str = Field(default="", max_length=2000)
    level: str = Field(default="info", pattern="^(info|warn|danger)$")
    display_mode: str = Field(default="banner", pattern="^(banner|popup)$")
    is_active: bool = True


class AdminOperationsSettingsRequest(BaseModel):
    support_contact: str | None = Field(default=None, max_length=255)
    backup_domains: list[str] | None = None
    grace_days: int | None = Field(default=None, ge=0, le=30)
    sleep_after_expired_days: int | None = Field(default=None, ge=1, le=90)
    usdt_trc20_receiver: str | None = Field(default=None, max_length=128)
    default_first_order_rate: float | None = Field(default=None, ge=0.0, le=0.8)
    default_renewal_rate: float | None = Field(default=None, ge=0.0, le=0.8)
    default_wholesale_discount: float | None = Field(default=None, ge=0.1, le=1.0)
    maintenance_notice: str | None = Field(default=None, max_length=500)


def _fmt_admin_card(c: LicenseCard, agent_code: str = "") -> dict[str, Any]:
    return {
        "id": c.id,
        "code": c.code,
        "batch_no": c.batch_no,
        "card_type": c.card_type,
        "plan_code": c.plan_code,
        "grant_days": c.grant_days,
        "addon_accounts": c.addon_accounts,
        "addon_tasks": c.addon_tasks,
        "addon_members": c.addon_members,
        "face_value_usdt": round(float(c.face_value_usdt or 0.0), 2),
        "wholesale_cost_usdt": round(float(c.wholesale_cost_usdt or 0.0), 2),
        "agent_id": c.agent_id,
        "agent_code": agent_code,
        "status": c.status,
        "redeemed_by_tenant_id": c.redeemed_by_tenant_id,
        "redeemed_by_email": c.redeemed_by_email,
        "redeemed_at": c.redeemed_at.isoformat() if c.redeemed_at else None,
        "expires_at": c.expires_at.isoformat() if c.expires_at else None,
        "note": c.note,
        "created_at": c.created_at.isoformat() if c.created_at else "",
    }


@router.get("/admin/cards")
async def admin_list_cards(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
    status_filter: str = Query(default="all", alias="status"),
    card_type: str = Query(default="all"),
    q: str = Query(default=""),
) -> dict:
    await clear_tenant_context(db)
    stmt = select(LicenseCard)
    if status_filter != "all":
        stmt = stmt.where(LicenseCard.status == status_filter)
    if card_type != "all":
        stmt = stmt.where(LicenseCard.card_type == card_type)
    if q.strip():
        pat = f"%{q.strip()}%"
        stmt = stmt.where(
            LicenseCard.code.ilike(pat) | LicenseCard.batch_no.ilike(pat) | LicenseCard.redeemed_by_email.ilike(pat) | LicenseCard.note.ilike(pat)
        )
    rows = (await db.scalars(stmt.order_by(LicenseCard.created_at.desc()).limit(250))).all()
    ag_map = {a.id: a.code for a in (await db.scalars(select(AgentProfile))).all()}
    return {
        "items": [_fmt_admin_card(c, ag_map.get(c.agent_id or "", "")) for c in rows],
        "total": len(rows),
    }


@router.post("/admin/cards/generate", status_code=status.HTTP_201_CREATED)
async def admin_generate_cards(
    body: AdminGenerateCardsRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    await ensure_default_plans(db)
    plan = await db.get(Plan, body.plan_code) if body.card_type != "addon" else None
    if body.card_type != "addon" and plan is None:
        raise HTTPException(status_code=400, detail="套餐不存在")
    if body.card_type == "addon" and (body.addon_accounts + body.addon_tasks + body.addon_members) <= 0:
        raise HTTPException(status_code=400, detail="扩容卡密至少需要填写 1 项增量配额")

    ag: AgentProfile | None = None
    if body.agent_id:
        ag = await db.get(AgentProfile, body.agent_id)
        if ag is None:
            raise HTTPException(status_code=404, detail="指定归属代理不存在")

    face = (
        round(float(body.face_value_usdt), 2)
        if body.face_value_usdt is not None
        else estimate_face_value_usdt(
            plan, body.card_type, body.grant_days, body.addon_accounts, body.addon_tasks, body.addon_members
        )
    )
    prefix = ag.code if ag else (body.prefix.strip() or "SC")
    batch_no = f"ADM-{utcnow().strftime('%Y%m%d%H%M')}"
    exp_at = utcnow() + timedelta(days=body.expire_days)

    created: list[LicenseCard] = []
    for _ in range(body.count):
        c = LicenseCard(
            code=generate_card_code(prefix=prefix, card_type=body.card_type),
            batch_no=batch_no,
            card_type=body.card_type,
            plan_code=body.plan_code if body.card_type != "addon" else "pro",
            grant_days=body.grant_days,
            addon_accounts=body.addon_accounts,
            addon_tasks=body.addon_tasks,
            addon_members=body.addon_members,
            face_value_usdt=face,
            wholesale_cost_usdt=0.0,
            agent_id=ag.id if ag else None,
            status="unused",
            expires_at=exp_at,
            note=body.note.strip(),
            created_by=ctx.user_id,
        )
        db.add(c)
        created.append(c)

    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="LICENSE_CARDS_GENERATED",
        target_type="license_card",
        target_id=batch_no,
        target_label=f"{body.card_type} × {body.count}",
        details={"plan_code": body.plan_code, "grant_days": body.grant_days, "face_value_usdt": face, "agent_id": body.agent_id},
    )
    await db.commit()
    return {
        "ok": True,
        "batch_no": batch_no,
        "items": [_fmt_admin_card(c, ag.code if ag else "") for c in created],
    }


@router.post("/admin/cards/{card_id}/revoke")
async def admin_revoke_card(
    card_id: str,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    card = await db.get(LicenseCard, card_id)
    if card is None:
        raise HTTPException(status_code=404, detail="卡密不存在")
    if card.status != "unused":
        raise HTTPException(status_code=400, detail="仅未核销卡密可作废")
    card.status = "revoked"
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="LICENSE_CARD_REVOKED",
        target_type="license_card",
        target_id=card.id,
        target_label=card.code,
    )
    await db.commit()
    return {"ok": True}


@router.get("/admin/orders")
async def admin_list_orders(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
    limit: int = Query(default=150, ge=1, le=500),
) -> dict:
    await clear_tenant_context(db)
    rows = (
        await db.scalars(select(CommercialOrder).order_by(CommercialOrder.created_at.desc()).limit(limit))
    ).all()
    ag_map = {a.id: a.code for a in (await db.scalars(select(AgentProfile))).all()}

    now = utcnow()
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)

    all_paid = (
        await db.scalars(select(CommercialOrder).where(CommercialOrder.status == "paid"))
    ).all()
    total_usdt = 0.0
    month_usdt = 0.0
    today_usdt = 0.0
    total_comm = 0.0
    for o in all_paid:
        amt = float(o.amount_usdt or 0.0)
        cm = float(o.commission_usdt or 0.0)
        total_usdt += amt
        total_comm += cm
        cdt = o.created_at if (o.created_at and o.created_at.tzinfo) else (o.created_at.replace(tzinfo=timezone.utc) if o.created_at else now)
        if cdt >= month_start:
            month_usdt += amt
        if cdt >= day_start:
            today_usdt += amt

    pending_wd = float(
        (
            await db.scalar(
                select(func.coalesce(func.sum(AgentWithdrawal.amount_usdt), 0.0)).where(
                    AgentWithdrawal.status == "pending"
                )
            )
        )
        or 0.0
    )

    return {
        "summary": {
            "today_usdt": round(today_usdt, 2),
            "month_usdt": round(month_usdt, 2),
            "total_usdt": round(total_usdt, 2),
            "total_commission_usdt": round(total_comm, 2),
            "net_revenue_usdt": round(total_usdt - total_comm, 2),
            "pending_withdrawals_usdt": round(pending_wd, 2),
        },
        "items": [
            {
                "id": o.id,
                "order_no": o.order_no,
                "tenant_id": o.tenant_id,
                "tenant_name": o.tenant_name,
                "agent_id": o.agent_id,
                "agent_code": ag_map.get(o.agent_id or "", ""),
                "order_type": o.order_type,
                "plan_code": o.plan_code,
                "grant_days": o.grant_days,
                "amount_usdt": round(float(o.amount_usdt or 0.0), 2),
                "amount_cny": round(float(o.amount_cny or 0.0), 2),
                "currency": o.currency,
                "pay_method": o.pay_method,
                "tx_hash": o.tx_hash,
                "card_code": o.card_code,
                "status": o.status,
                "commission_usdt": round(float(o.commission_usdt or 0.0), 2),
                "note": o.note,
                "operator_email": o.operator_email,
                "created_at": o.created_at.isoformat() if o.created_at else "",
            }
            for o in rows
        ],
    }


@router.post("/admin/orders/manual", status_code=status.HTTP_201_CREATED)
async def admin_create_manual_order(
    body: AdminManualOrderRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    """Record a confirmed manual USDT/CNY payment, extend/upgrade workspace, and auto-settle agent commission."""
    await clear_tenant_context(db)
    tenant = await db.get(Tenant, body.tenant_id)
    if tenant is None:
        raise HTTPException(status_code=404, detail="目标工作空间不存在")
    sub = await db.scalar(select(Subscription).where(Subscription.tenant_id == tenant.id))
    if sub is None:
        raise HTTPException(status_code=404, detail="该工作空间缺少订阅记录")

    now = utcnow()
    if body.order_type in {"register", "renew", "upgrade"}:
        plan = await db.get(Plan, body.plan_code)
        if plan is None:
            raise HTTPException(status_code=400, detail="套餐不存在")
        cur_end = sub.current_period_end
        if cur_end is not None and cur_end.tzinfo is None:
            cur_end = cur_end.replace(tzinfo=timezone.utc)
        base_dt = cur_end if (cur_end and cur_end > now) else now
        if body.order_type in {"register", "upgrade"} or sub.plan_code == "free":
            sub.plan_code = plan.code
        if body.grant_days > 0:
            sub.current_period_end = base_dt + timedelta(days=body.grant_days)
        sub.status = "active"
    elif body.order_type == "addon":
        cur_ae = tenant.addon_expires_at
        if cur_ae is not None and cur_ae.tzinfo is None:
            cur_ae = cur_ae.replace(tzinfo=timezone.utc)
        base_ae = cur_ae if (cur_ae and cur_ae > now) else now
        if cur_ae is None or cur_ae <= now:
            tenant.extra_accounts = 0
            tenant.extra_running_tasks = 0
            tenant.extra_members = 0
        tenant.extra_accounts = int(tenant.extra_accounts or 0) + body.addon_accounts
        tenant.extra_running_tasks = int(tenant.extra_running_tasks or 0) + body.addon_tasks
        tenant.extra_members = int(tenant.extra_members or 0) + body.addon_members
        tenant.addon_expires_at = base_ae + timedelta(days=max(1, body.grant_days or 30))

    eff_usdt = round(
        float(body.amount_usdt) if body.amount_usdt > 0 else (float(body.amount_cny) / 7.2 if body.amount_cny > 0 else 0.0),
        2,
    )
    order = CommercialOrder(
        order_no=generate_order_no(),
        tenant_id=tenant.id,
        tenant_name=tenant.name,
        agent_id=tenant.referred_by_agent_id,
        order_type=body.order_type,
        plan_code=body.plan_code,
        grant_days=body.grant_days,
        amount_usdt=eff_usdt,
        amount_cny=round(float(body.amount_cny or 0.0), 2),
        currency=body.currency,
        pay_method=body.pay_method,
        tx_hash=body.tx_hash.strip(),
        status="paid",
        note=body.note.strip() or f"超管手工入账（{body.order_type}）",
        operator_email=ctx.email,
    )
    db.add(order)
    await db.flush()

    comm = await settle_agent_commission(
        db, tenant.referred_by_agent_id, order, tenant, is_first_order=bool(body.is_first_order)
    )
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="MANUAL_ORDER_CREATED",
        target_type="order",
        target_id=order.order_no,
        target_label=f"{tenant.name} ({eff_usdt:.2f} USDT)",
        details={"order_type": body.order_type, "plan_code": body.plan_code, "grant_days": body.grant_days, "commission_usdt": comm},
    )
    await db.commit()
    return {"ok": True, "order_no": order.order_no, "commission_usdt": comm}


@router.get("/admin/agents")
async def admin_list_agents(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    agents = (await db.scalars(select(AgentProfile).order_by(AgentProfile.created_at.desc()))).all()
    u_map = {u.id: u for u in (await db.scalars(select(User))).all()}
    cust_rows = (
        await db.execute(
            select(Tenant.referred_by_agent_id, func.count(Tenant.id))
            .where(Tenant.referred_by_agent_id.is_not(None))
            .group_by(Tenant.referred_by_agent_id)
        )
    ).all()
    cust_map = {str(aid): int(c) for aid, c in cust_rows}
    card_rows = (
        await db.execute(
            select(LicenseCard.agent_id, func.count(LicenseCard.id))
            .where(LicenseCard.agent_id.is_not(None))
            .group_by(LicenseCard.agent_id)
        )
    ).all()
    card_map = {str(aid): int(c) for aid, c in card_rows}
    return {
        "items": [
            {
                "id": a.id,
                "user_id": a.user_id,
                "email": u_map[a.user_id].email if a.user_id in u_map else "",
                "code": a.code,
                "name": a.name,
                "mode": a.mode,
                "status": a.status,
                "first_order_rate": float(a.first_order_rate),
                "renewal_rate": float(a.renewal_rate),
                "wholesale_discount": float(a.wholesale_discount),
                "prepaid_balance_usdt": round(float(a.prepaid_balance_usdt or 0.0), 2),
                "commission_balance_usdt": round(float(a.commission_balance_usdt or 0.0), 2),
                "total_earned_usdt": round(float(a.total_earned_usdt or 0.0), 2),
                "total_withdrawn_usdt": round(float(a.total_withdrawn_usdt or 0.0), 2),
                "usdt_trc20_address": a.usdt_trc20_address,
                "support_contact": a.support_contact,
                "note": a.note,
                "customers_count": cust_map.get(a.id, 0),
                "cards_count": card_map.get(a.id, 0),
                "created_at": a.created_at.isoformat() if a.created_at else "",
            }
            for a in agents
        ]
    }


@router.post("/admin/agents", status_code=status.HTTP_201_CREATED)
async def admin_create_agent(
    body: AdminCreateAgentRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    await ensure_default_plans(db)
    email = body.email.strip().lower()
    user = await db.scalar(select(User).where(User.email == email))
    if user is None:
        if len(body.password.strip()) < 8:
            raise HTTPException(status_code=400, detail="该邮箱尚未注册账号，请填写至少 8 位初始密码以便自动开户")
        user = User(
            email=email,
            password_hash=hash_password(body.password.strip()),
            display_name=body.name.strip(),
        )
        tenant = Tenant(name=f"{body.name.strip()}（代理空间）", slug=f"agent-{secrets.token_hex(4)}")
        db.add_all([user, tenant])
        await db.flush()
        db.add(TenantMembership(tenant_id=tenant.id, user_id=user.id, role="owner"))
        await init_new_tenant_defaults(db, tenant.id, seed_sample=False, plan_code="free", trial_days=365)

    dup_ag = await db.scalar(select(AgentProfile).where(AgentProfile.user_id == user.id))
    if dup_ag is not None:
        raise HTTPException(status_code=409, detail="该用户已经是渠道代理")

    raw_code = "".join(ch for ch in (body.code.strip() or f"AG{secrets.token_hex(2)}").upper() if ch.isalnum())[:16]
    if not raw_code:
        raw_code = f"AG{secrets.token_hex(3).upper()}"
    if await db.scalar(select(AgentProfile).where(AgentProfile.code == raw_code)) is not None:
        raise HTTPException(status_code=409, detail=f"代理推广码「{raw_code}」已被占用")

    ag = AgentProfile(
        user_id=user.id,
        code=raw_code,
        name=body.name.strip(),
        mode=body.mode,
        status="active",
        first_order_rate=round(float(body.first_order_rate), 4),
        renewal_rate=round(float(body.renewal_rate), 4),
        wholesale_discount=round(float(body.wholesale_discount), 4),
        usdt_trc20_address=body.usdt_trc20_address.strip(),
        support_contact=body.support_contact.strip(),
        note=body.note.strip(),
    )
    db.add(ag)
    await db.flush()
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="AGENT_CREATED",
        target_type="agent",
        target_id=ag.id,
        target_label=f"{ag.name} ({ag.code})",
        details={"email": email, "mode": ag.mode},
    )
    await db.commit()
    return {"ok": True, "id": ag.id, "code": ag.code}


@router.patch("/admin/agents/{agent_id}")
async def admin_update_agent(
    agent_id: str,
    body: AdminUpdateAgentRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    ag = await db.get(AgentProfile, agent_id)
    if ag is None:
        raise HTTPException(status_code=404, detail="代理不存在")
    if body.name is not None and body.name.strip():
        ag.name = body.name.strip()
    if body.mode is not None:
        ag.mode = body.mode
    if body.status is not None:
        ag.status = body.status
    if body.first_order_rate is not None:
        ag.first_order_rate = round(float(body.first_order_rate), 4)
    if body.renewal_rate is not None:
        ag.renewal_rate = round(float(body.renewal_rate), 4)
    if body.wholesale_discount is not None:
        ag.wholesale_discount = round(float(body.wholesale_discount), 4)
    if body.usdt_trc20_address is not None:
        ag.usdt_trc20_address = body.usdt_trc20_address.strip()
    if body.support_contact is not None:
        ag.support_contact = body.support_contact.strip()
    if body.note is not None:
        ag.note = body.note.strip()
    ag.updated_at = utcnow()
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="AGENT_UPDATED",
        target_type="agent",
        target_id=ag.id,
        target_label=f"{ag.name} ({ag.code})",
        details=body.model_dump(exclude_none=True),
    )
    await db.commit()
    return {"ok": True}


@router.post("/admin/agents/{agent_id}/topup")
async def admin_topup_agent_prepaid(
    agent_id: str,
    body: AdminAgentTopupRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    ag = await db.get(AgentProfile, agent_id)
    if ag is None:
        raise HTTPException(status_code=404, detail="代理不存在")
    amt = round(float(body.amount_usdt), 2)
    ag.prepaid_balance_usdt = round(float(ag.prepaid_balance_usdt or 0.0) + amt, 2)
    ag.updated_at = utcnow()
    order = CommercialOrder(
        order_no=generate_order_no(),
        agent_id=ag.id,
        tenant_name=f"代理预存：{ag.name} ({ag.code})",
        order_type="agent_topup",
        amount_usdt=amt,
        currency="USDT",
        pay_method="usdt_trc20",
        tx_hash=body.tx_hash.strip(),
        status="paid",
        note=body.note.strip() or "代理预存货款入账",
        operator_email=ctx.email,
    )
    db.add(order)
    await db.flush()
    db.add(
        AgentCommissionLog(
            agent_id=ag.id,
            order_id=order.id,
            kind="topup",
            wallet="prepaid",
            amount_usdt=amt,
            balance_after_usdt=ag.prepaid_balance_usdt,
            note=body.note.strip() or f"超管入账预存货款（订单 {order.order_no}）",
        )
    )
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="AGENT_TOPUP",
        target_type="agent",
        target_id=ag.id,
        target_label=f"{ag.name} +{amt:.2f} USDT",
        details={"amount_usdt": amt, "tx_hash": body.tx_hash.strip()},
    )
    await db.commit()
    return {"ok": True, "prepaid_balance_usdt": ag.prepaid_balance_usdt, "order_no": order.order_no}


@router.get("/admin/withdrawals")
async def admin_list_withdrawals(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    rows = (
        await db.scalars(select(AgentWithdrawal).order_by(AgentWithdrawal.created_at.desc()).limit(150))
    ).all()
    ag_map = {a.id: a.name for a in (await db.scalars(select(AgentProfile))).all()}
    return {
        "items": [
            {
                "id": w.id,
                "agent_id": w.agent_id,
                "agent_code": w.agent_code,
                "agent_name": ag_map.get(w.agent_id, ""),
                "amount_usdt": round(float(w.amount_usdt or 0.0), 2),
                "usdt_address": w.usdt_address,
                "status": w.status,
                "tx_hash": w.tx_hash,
                "admin_note": w.admin_note,
                "processed_by": w.processed_by,
                "created_at": w.created_at.isoformat() if w.created_at else "",
                "processed_at": w.processed_at.isoformat() if w.processed_at else None,
            }
            for w in rows
        ]
    }


@router.post("/admin/withdrawals/{withdrawal_id}/process")
async def admin_process_withdrawal(
    withdrawal_id: str,
    body: AdminProcessWithdrawalRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    wd = await db.get(AgentWithdrawal, withdrawal_id)
    if wd is None:
        raise HTTPException(status_code=404, detail="提现记录不存在")
    if wd.status != "pending":
        raise HTTPException(status_code=400, detail="该提现单已处理")
    ag = await db.get(AgentProfile, wd.agent_id)
    wd.processed_by = ctx.email
    wd.processed_at = utcnow()
    wd.admin_note = body.admin_note.strip()
    if body.action == "approve":
        wd.status = "paid"
        wd.tx_hash = body.tx_hash.strip()
        if ag is not None:
            ag.total_withdrawn_usdt = round(float(ag.total_withdrawn_usdt or 0.0) + float(wd.amount_usdt or 0.0), 2)
            ag.updated_at = utcnow()
    else:
        wd.status = "rejected"
        if ag is not None:
            ag.commission_balance_usdt = round(float(ag.commission_balance_usdt or 0.0) + float(wd.amount_usdt or 0.0), 2)
            ag.updated_at = utcnow()
            db.add(
                AgentCommissionLog(
                    agent_id=ag.id,
                    kind="withdraw_refund",
                    wallet="commission",
                    amount_usdt=round(float(wd.amount_usdt or 0.0), 2),
                    balance_after_usdt=ag.commission_balance_usdt,
                    note=f"提现申请被驳回，退回佣金余额（{body.admin_note.strip() or '无备注'}）",
                )
            )
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action=f"WITHDRAWAL_{body.action.upper()}",
        target_type="withdrawal",
        target_id=wd.id,
        target_label=f"{wd.agent_code} {wd.amount_usdt:.2f} USDT",
        details={"tx_hash": wd.tx_hash, "note": wd.admin_note},
    )
    await db.commit()
    return {"ok": True, "status": wd.status}


@router.get("/admin/system-health")
async def admin_system_health(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    """Real-time server CPU/RAM/disk telemetry, global online TG accounts, Top-10 resource tenants & expiring soon list."""
    await clear_tenant_context(db)
    host = read_host_resource_snapshot()
    gw = proxy_gateway.get_stats()

    # Live in-memory connected TG accounts grouped by tenant_id
    live_by_tenant: dict[str, int] = {}
    for tid, _aid in list(telegram_pool._clients.keys()):
        live_by_tenant[tid] = live_by_tenant.get(tid, 0) + 1
    total_live_tg = sum(live_by_tenant.values())

    run_task_rows = (
        await db.execute(
            select(Task.tenant_id, func.count(Task.id))
            .where(Task.status == "running")
            .group_by(Task.tenant_id)
        )
    ).all()
    run_tasks_by_tenant = {str(tid): int(c) for tid, c in run_task_rows}
    total_run_tasks = sum(run_tasks_by_tenant.values())

    acc_rows = (
        await db.execute(select(Account.tenant_id, func.count(Account.id)).group_by(Account.tenant_id))
    ).all()
    acc_by_tenant = {str(tid): int(c) for tid, c in acc_rows}

    tenants = (await db.scalars(select(Tenant))).all()
    subs = {s.tenant_id: s for s in (await db.scalars(select(Subscription))).all()}
    plans = {p.code: p for p in (await db.scalars(select(Plan))).all()}
    ag_map = {a.id: a.code for a in (await db.scalars(select(AgentProfile))).all()}

    top_tenants = []
    expiring_soon = []
    for t in tenants:
        sub = subs.get(t.id)
        plan = plans.get(sub.plan_code) if sub else None
        exp = get_subscription_expiry_state(sub)
        live_c = live_by_tenant.get(t.id, 0)
        run_c = run_tasks_by_tenant.get(t.id, 0)
        tot_a = acc_by_tenant.get(t.id, 0)
        top_tenants.append(
            {
                "tenant_id": t.id,
                "tenant_name": t.name,
                "status": t.status,
                "plan_code": sub.plan_code if sub else "free",
                "plan_name": plan.name if plan else "体验版",
                "live_accounts": live_c,
                "total_accounts": tot_a,
                "running_tasks": run_c,
                "agent_code": ag_map.get(t.referred_by_agent_id or "", ""),
            }
        )
        if exp["days_left"] <= 7:
            expiring_soon.append(
                {
                    "tenant_id": t.id,
                    "tenant_name": t.name,
                    "plan_code": sub.plan_code if sub else "free",
                    "plan_name": plan.name if plan else "体验版",
                    "days_left": exp["days_left"],
                    "expired": exp["expired"],
                    "current_period_end": exp["period_end"],
                    "agent_code": ag_map.get(t.referred_by_agent_id or "", ""),
                }
            )

    top_tenants.sort(key=lambda x: (-x["live_accounts"], -x["running_tasks"], -x["total_accounts"]))
    expiring_soon.sort(key=lambda x: x["days_left"])

    return {
        "host": host,
        "runtime": {
            "live_tg_accounts": total_live_tg,
            "running_tasks": total_run_tasks,
            "active_proxy_routes": int(gw.get("active_routes") or 0),
            "proxy_gateway_running": bool(gw.get("running", False)),
            "tenants_total": len(tenants),
        },
        "top_tenants": top_tenants[:10],
        "expiring_soon": expiring_soon[:20],
    }


@router.post("/admin/expiry-sweep")
async def admin_trigger_expiry_sweep(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    res = await run_expiry_sweep_once()
    await clear_tenant_context(db)
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="EXPIRY_SWEEP_MANUAL",
        target_type="platform",
        target_id="expiry_sweep",
        target_label=f"暂停 {res['paused_tasks']} 任务 / 下线 {res['disconnected_accounts']} 号",
    )
    await db.commit()
    return {"ok": True, **res}


@router.get("/admin/announcements")
async def admin_list_announcements(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    rows = (
        await db.scalars(select(SystemAnnouncement).order_by(SystemAnnouncement.created_at.desc()).limit(50))
    ).all()
    return {
        "items": [
            {
                "id": a.id,
                "title": a.title,
                "content": a.content,
                "level": a.level,
                "display_mode": a.display_mode,
                "is_active": bool(a.is_active),
                "created_by": a.created_by,
                "created_at": a.created_at.isoformat() if a.created_at else "",
            }
            for a in rows
        ]
    }


@router.post("/admin/announcements", status_code=status.HTTP_201_CREATED)
async def admin_create_announcement(
    body: AdminAnnouncementRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    ann = SystemAnnouncement(
        title=body.title.strip(),
        content=body.content.strip(),
        level=body.level,
        display_mode=body.display_mode,
        is_active=bool(body.is_active),
        created_by=ctx.email,
    )
    db.add(ann)
    await db.flush()
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="ANNOUNCEMENT_CREATED",
        target_type="announcement",
        target_id=ann.id,
        target_label=ann.title,
    )
    await db.commit()
    return {"ok": True, "id": ann.id}


@router.patch("/admin/announcements/{ann_id}")
async def admin_toggle_announcement(
    ann_id: str,
    body: dict[str, Any],
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    ann = await db.get(SystemAnnouncement, ann_id)
    if ann is None:
        raise HTTPException(status_code=404, detail="公告不存在")
    if "is_active" in body:
        ann.is_active = bool(body["is_active"])
    if "title" in body and str(body["title"]).strip():
        ann.title = str(body["title"]).strip()[:160]
    if "content" in body:
        ann.content = str(body["content"]).strip()[:2000]
    if "level" in body and body["level"] in {"info", "warn", "danger"}:
        ann.level = body["level"]
    if "display_mode" in body and body["display_mode"] in {"banner", "popup"}:
        ann.display_mode = body["display_mode"]
    ann.updated_at = utcnow()
    await db.commit()
    return {"ok": True}


@router.delete("/admin/announcements/{ann_id}")
async def admin_delete_announcement(
    ann_id: str,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    ann = await db.get(SystemAnnouncement, ann_id)
    if ann is None:
        raise HTTPException(status_code=404, detail="公告不存在")
    await db.delete(ann)
    await db.commit()
    return {"ok": True}


@router.get("/admin/operations-settings")
async def admin_get_operations_settings(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    return await load_operations_settings(db)


@router.put("/admin/operations-settings")
async def admin_update_operations_settings(
    body: AdminOperationsSettingsRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    cur = await load_operations_settings(db)
    for k, v in body.model_dump(exclude_none=True).items():
        if k == "backup_domains":
            cur[k] = [str(x).strip() for x in v if str(x).strip()]
        else:
            cur[k] = v
    row = await db.get(PlatformSetting, "operations")
    if row is None:
        db.add(PlatformSetting(key="operations", value=cur))
    else:
        row.value = cur
        row.updated_at = utcnow()
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="OPERATIONS_SETTINGS_UPDATED",
        target_type="platform_setting",
        target_id="operations",
        target_label="平台运营与客服/备用域名配置",
        details=cur,
    )
    await db.commit()
    return {"ok": True, **cur}



# --- Plans, Platform Settings, Platform Invite Codes & Audit Logs ---
@router.get("/admin/plans")
async def admin_list_plans(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await ensure_default_plans(db)
    plans = (await db.scalars(select(Plan).order_by(Plan.price_cents.asc()))).all()
    return {
        "items": [
            {
                "code": p.code,
                "name": p.name,
                "price_cents": p.price_cents,
                "price_usdt": round(float(getattr(p, "price_usdt", 0.0) or 0.0), 2),
                "max_accounts": p.max_accounts,
                "max_running_tasks": p.max_running_tasks,
                "max_members": getattr(p, "max_members", 1),
                "monthly_ai_tokens": p.monthly_ai_tokens,
                "max_upload_mb": p.max_upload_mb,
                "max_proxy_subs": int((p.features or {}).get("max_proxy_subs") or 5),
                "max_proxy_nodes": int((p.features or {}).get("max_proxy_nodes") or 200),
            }
            for p in plans
        ]
    }


class AdminPlanUpdateRequest(BaseModel):
    name: str | None = Field(default=None, max_length=80)
    price_cents: int | None = Field(default=None, ge=0)
    price_usdt: float | None = Field(default=None, ge=0)
    max_accounts: int | None = Field(default=None, ge=1, le=100000)
    max_running_tasks: int | None = Field(default=None, ge=1, le=1000)
    max_members: int | None = Field(default=None, ge=1, le=500)
    monthly_ai_tokens: int | None = Field(default=None, ge=1000)
    max_upload_mb: int | None = Field(default=None, ge=10)
    max_proxy_subs: int | None = Field(default=None, ge=1, le=500)
    max_proxy_nodes: int | None = Field(default=None, ge=1, le=50000)


@router.put("/admin/plans/{code}")
async def admin_update_plan(
    code: str,
    body: AdminPlanUpdateRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    plan = await db.get(Plan, code)
    if plan is None:
        raise HTTPException(status_code=404, detail="套餐不存在")
    if body.name is not None and body.name.strip():
        plan.name = body.name.strip()[:80]
    if body.price_cents is not None:
        plan.price_cents = body.price_cents
    if body.price_usdt is not None:
        plan.price_usdt = round(float(body.price_usdt), 2)
    if body.max_accounts is not None:
        plan.max_accounts = body.max_accounts
    if body.max_running_tasks is not None:
        plan.max_running_tasks = body.max_running_tasks
    if body.max_members is not None:
        plan.max_members = body.max_members
    if body.monthly_ai_tokens is not None:
        plan.monthly_ai_tokens = body.monthly_ai_tokens
    if body.max_upload_mb is not None:
        plan.max_upload_mb = body.max_upload_mb
    feats = dict(plan.features or {})
    if body.max_proxy_subs is not None:
        feats["max_proxy_subs"] = body.max_proxy_subs
    if body.max_proxy_nodes is not None:
        feats["max_proxy_nodes"] = body.max_proxy_nodes
    plan.features = feats

    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="PLAN_UPDATED",
        target_type="plan",
        target_id=plan.code,
        target_label=plan.name,
        details=body.model_dump(exclude_none=True),
    )
    await db.commit()
    return {"ok": True, "code": plan.code}


@router.get("/admin/settings")
async def admin_get_settings(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await ensure_default_plans(db)
    reg = await db.get(PlatformSetting, "registration")
    ann = await db.get(PlatformSetting, "announcement")
    return {
        "registration": (reg.value if reg else {"mode": "open", "default_plan_code": "pro", "trial_days": 14}),
        "announcement": (ann.value if ann else {"enabled": False, "text": "", "tone": "info"}),
    }


class AdminSettingsUpdateRequest(BaseModel):
    registration_mode: str | None = Field(default=None, pattern="^(open|invite_only|admin_only)$")
    default_plan_code: str | None = Field(default=None, max_length=32)
    trial_days: int | None = Field(default=None, ge=1, le=365)
    announcement_enabled: bool | None = None
    announcement_text: str | None = Field(default=None, max_length=500)
    announcement_tone: str | None = Field(default=None, pattern="^(info|warn|ok)$")


@router.put("/admin/settings")
async def admin_update_settings(
    body: AdminSettingsUpdateRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await ensure_default_plans(db)
    reg = await db.get(PlatformSetting, "registration")
    reg_v = dict((reg.value if reg else {}) or {"mode": "open", "default_plan_code": "pro", "trial_days": 14})
    if body.registration_mode is not None:
        reg_v["mode"] = body.registration_mode
    if body.default_plan_code is not None:
        reg_v["default_plan_code"] = body.default_plan_code
    if body.trial_days is not None:
        reg_v["trial_days"] = body.trial_days
    if reg is None:
        db.add(PlatformSetting(key="registration", value=reg_v))
    else:
        reg.value = reg_v

    ann = await db.get(PlatformSetting, "announcement")
    ann_v = dict((ann.value if ann else {}) or {"enabled": False, "text": "", "tone": "info"})
    if body.announcement_enabled is not None:
        ann_v["enabled"] = body.announcement_enabled
    if body.announcement_text is not None:
        ann_v["text"] = body.announcement_text.strip()
    if body.announcement_tone is not None:
        ann_v["tone"] = body.announcement_tone
    if ann is None:
        db.add(PlatformSetting(key="announcement", value=ann_v))
    else:
        ann.value = ann_v

    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="PLATFORM_SETTINGS_UPDATED",
        target_type="platform",
        target_id="global",
        target_label="全局运营策略",
        details={"registration": reg_v, "announcement": ann_v},
    )
    await db.commit()
    return {"ok": True, "registration": reg_v, "announcement": ann_v}


class AdminInviteCreateRequest(BaseModel):
    plan_code: str = Field(default="pro", max_length=32)
    grant_days: int = Field(default=30, ge=1, le=3650)
    max_uses: int = Field(default=1, ge=1, le=1000)
    expire_days: int = Field(default=30, ge=1, le=3650)
    note: str = Field(default="", max_length=200)
    count: int = Field(default=1, ge=1, le=20)


@router.get("/admin/invites")
async def admin_list_invites(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    rows = (
        await db.scalars(
            select(InviteCode)
            .where(InviteCode.kind == "platform_register")
            .order_by(InviteCode.created_at.desc())
            .limit(100)
        )
    ).all()
    now = utcnow()
    return {
        "items": [
            {
                "id": inv.id,
                "code": inv.code,
                "plan_code": inv.plan_code,
                "grant_days": inv.grant_days,
                "max_uses": inv.max_uses,
                "used_count": inv.used_count,
                "revoked": bool(inv.revoked),
                "expired": bool(inv.expires_at and _ensure_utc(inv.expires_at) <= now),
                "expires_at": inv.expires_at.isoformat() if inv.expires_at else None,
                "note": inv.note,
                "created_at": inv.created_at.isoformat() if inv.created_at else "",
            }
            for inv in rows
        ]
    }


@router.post("/admin/invites", status_code=status.HTTP_201_CREATED)
async def admin_create_invites(
    body: AdminInviteCreateRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    created = []
    exp = utcnow() + timedelta(days=body.expire_days)
    for _ in range(body.count):
        inv = InviteCode(
            code=_gen_invite_code("SC"),
            kind="platform_register",
            tenant_id=None,
            role="owner",
            plan_code=body.plan_code,
            grant_days=body.grant_days,
            max_uses=body.max_uses,
            expires_at=exp,
            note=body.note.strip()[:200],
            created_by=ctx.user_id,
        )
        db.add(inv)
        created.append(inv)
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="PLATFORM_INVITES_CREATED",
        target_type="invite",
        target_id=created[0].code if created else "",
        target_label=f"{len(created)} 枚邀请码 ({body.plan_code}/{body.grant_days}天)",
        details={"count": len(created), "plan_code": body.plan_code, "grant_days": body.grant_days, "max_uses": body.max_uses},
    )
    await db.commit()
    return {"ok": True, "items": [{"id": x.id, "code": x.code, "plan_code": x.plan_code, "grant_days": x.grant_days} for x in created]}


@router.delete("/admin/invites/{invite_id}")
async def admin_revoke_invite(
    invite_id: str,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    inv = await db.scalar(select(InviteCode).where(InviteCode.id == invite_id, InviteCode.kind == "platform_register"))
    if inv is None:
        raise HTTPException(status_code=404, detail="邀请码不存在")
    inv.revoked = True
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="PLATFORM_INVITE_REVOKED",
        target_type="invite",
        target_id=inv.id,
        target_label=inv.code,
    )
    await db.commit()
    return {"ok": True}



# =============================================================================
# SUPERADMIN COMMERCIAL OPS: CARDS, ORDERS, AGENTS, WITHDRAWALS, HEALTH & OPS
# =============================================================================
class AdminGenerateCardsRequest(BaseModel):
    card_type: str = Field(default="renew", pattern="^(register|renew|upgrade|addon)$")
    plan_code: str = Field(default="pro", max_length=32)
    grant_days: int = Field(default=30, ge=1, le=1095)
    addon_accounts: int = Field(default=0, ge=0, le=5000)
    addon_tasks: int = Field(default=0, ge=0, le=200)
    addon_members: int = Field(default=0, ge=0, le=200)
    face_value_usdt: float | None = Field(default=None, ge=0)
    agent_id: str | None = None
    count: int = Field(default=1, ge=1, le=100)
    expire_days: int = Field(default=90, ge=1, le=730)
    prefix: str = Field(default="SC", max_length=12)
    note: str = Field(default="", max_length=240)


class AdminManualOrderRequest(BaseModel):
    tenant_id: str = Field(min_length=4, max_length=64)
    order_type: str = Field(default="renew", pattern="^(register|renew|upgrade|addon)$")
    plan_code: str = Field(default="pro", max_length=32)
    grant_days: int = Field(default=30, ge=0, le=1095)
    addon_accounts: int = Field(default=0, ge=0, le=5000)
    addon_tasks: int = Field(default=0, ge=0, le=200)
    addon_members: int = Field(default=0, ge=0, le=200)
    amount_usdt: float = Field(default=0.0, ge=0)
    amount_cny: float = Field(default=0.0, ge=0)
    currency: str = Field(default="USDT", pattern="^(USDT|CNY)$")
    pay_method: str = Field(default="usdt_trc20", max_length=32)
    tx_hash: str = Field(default="", max_length=160)
    is_first_order: bool = False
    note: str = Field(default="", max_length=300)


class AdminCreateAgentRequest(BaseModel):
    email: str = Field(min_length=4, max_length=200)
    password: str = Field(default="", max_length=128)  # required only if user email doesn't exist yet
    name: str = Field(min_length=1, max_length=120)
    code: str = Field(default="", max_length=32)
    mode: str = Field(default="both", pattern="^(both|commission|wholesale)$")
    first_order_rate: float = Field(default=0.30, ge=0.0, le=0.8)
    renewal_rate: float = Field(default=0.20, ge=0.0, le=0.8)
    wholesale_discount: float = Field(default=0.65, ge=0.1, le=1.0)
    usdt_trc20_address: str = Field(default="", max_length=128)
    support_contact: str = Field(default="", max_length=255)
    note: str = Field(default="", max_length=400)


class AdminUpdateAgentRequest(BaseModel):
    name: str | None = Field(default=None, max_length=120)
    mode: str | None = Field(default=None, pattern="^(both|commission|wholesale)$")
    status: str | None = Field(default=None, pattern="^(active|frozen)$")
    first_order_rate: float | None = Field(default=None, ge=0.0, le=0.8)
    renewal_rate: float | None = Field(default=None, ge=0.0, le=0.8)
    wholesale_discount: float | None = Field(default=None, ge=0.1, le=1.0)
    usdt_trc20_address: str | None = Field(default=None, max_length=128)
    support_contact: str | None = Field(default=None, max_length=255)
    note: str | None = Field(default=None, max_length=400)


class AdminAgentTopupRequest(BaseModel):
    amount_usdt: float = Field(gt=0, le=1000000)
    tx_hash: str = Field(default="", max_length=160)
    note: str = Field(default="", max_length=255)


class AdminProcessWithdrawalRequest(BaseModel):
    action: str = Field(pattern="^(approve|reject)$")
    tx_hash: str = Field(default="", max_length=160)
    admin_note: str = Field(default="", max_length=300)


class AdminAnnouncementRequest(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    content: str = Field(default="", max_length=2000)
    level: str = Field(default="info", pattern="^(info|warn|danger)$")
    display_mode: str = Field(default="banner", pattern="^(banner|popup)$")
    is_active: bool = True


class AdminOperationsSettingsRequest(BaseModel):
    support_contact: str | None = Field(default=None, max_length=255)
    backup_domains: list[str] | None = None
    grace_days: int | None = Field(default=None, ge=0, le=30)
    sleep_after_expired_days: int | None = Field(default=None, ge=1, le=90)
    usdt_trc20_receiver: str | None = Field(default=None, max_length=128)
    default_first_order_rate: float | None = Field(default=None, ge=0.0, le=0.8)
    default_renewal_rate: float | None = Field(default=None, ge=0.0, le=0.8)
    default_wholesale_discount: float | None = Field(default=None, ge=0.1, le=1.0)
    maintenance_notice: str | None = Field(default=None, max_length=500)


def _fmt_admin_card(c: LicenseCard, agent_code: str = "") -> dict[str, Any]:
    return {
        "id": c.id,
        "code": c.code,
        "batch_no": c.batch_no,
        "card_type": c.card_type,
        "plan_code": c.plan_code,
        "grant_days": c.grant_days,
        "addon_accounts": c.addon_accounts,
        "addon_tasks": c.addon_tasks,
        "addon_members": c.addon_members,
        "face_value_usdt": round(float(c.face_value_usdt or 0.0), 2),
        "wholesale_cost_usdt": round(float(c.wholesale_cost_usdt or 0.0), 2),
        "agent_id": c.agent_id,
        "agent_code": agent_code,
        "status": c.status,
        "redeemed_by_tenant_id": c.redeemed_by_tenant_id,
        "redeemed_by_email": c.redeemed_by_email,
        "redeemed_at": c.redeemed_at.isoformat() if c.redeemed_at else None,
        "expires_at": c.expires_at.isoformat() if c.expires_at else None,
        "note": c.note,
        "created_at": c.created_at.isoformat() if c.created_at else "",
    }


@router.get("/admin/cards")
async def admin_list_cards(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
    status_filter: str = Query(default="all", alias="status"),
    card_type: str = Query(default="all"),
    q: str = Query(default=""),
) -> dict:
    await clear_tenant_context(db)
    stmt = select(LicenseCard)
    if status_filter != "all":
        stmt = stmt.where(LicenseCard.status == status_filter)
    if card_type != "all":
        stmt = stmt.where(LicenseCard.card_type == card_type)
    if q.strip():
        pat = f"%{q.strip()}%"
        stmt = stmt.where(
            LicenseCard.code.ilike(pat) | LicenseCard.batch_no.ilike(pat) | LicenseCard.redeemed_by_email.ilike(pat) | LicenseCard.note.ilike(pat)
        )
    rows = (await db.scalars(stmt.order_by(LicenseCard.created_at.desc()).limit(250))).all()
    ag_map = {a.id: a.code for a in (await db.scalars(select(AgentProfile))).all()}
    return {
        "items": [_fmt_admin_card(c, ag_map.get(c.agent_id or "", "")) for c in rows],
        "total": len(rows),
    }


@router.post("/admin/cards/generate", status_code=status.HTTP_201_CREATED)
async def admin_generate_cards(
    body: AdminGenerateCardsRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    await ensure_default_plans(db)
    plan = await db.get(Plan, body.plan_code) if body.card_type != "addon" else None
    if body.card_type != "addon" and plan is None:
        raise HTTPException(status_code=400, detail="套餐不存在")
    if body.card_type == "addon" and (body.addon_accounts + body.addon_tasks + body.addon_members) <= 0:
        raise HTTPException(status_code=400, detail="扩容卡密至少需要填写 1 项增量配额")

    ag: AgentProfile | None = None
    if body.agent_id:
        ag = await db.get(AgentProfile, body.agent_id)
        if ag is None:
            raise HTTPException(status_code=404, detail="指定归属代理不存在")

    face = (
        round(float(body.face_value_usdt), 2)
        if body.face_value_usdt is not None
        else estimate_face_value_usdt(
            plan, body.card_type, body.grant_days, body.addon_accounts, body.addon_tasks, body.addon_members
        )
    )
    prefix = ag.code if ag else (body.prefix.strip() or "SC")
    batch_no = f"ADM-{utcnow().strftime('%Y%m%d%H%M')}"
    exp_at = utcnow() + timedelta(days=body.expire_days)

    created: list[LicenseCard] = []
    for _ in range(body.count):
        c = LicenseCard(
            code=generate_card_code(prefix=prefix, card_type=body.card_type),
            batch_no=batch_no,
            card_type=body.card_type,
            plan_code=body.plan_code if body.card_type != "addon" else "pro",
            grant_days=body.grant_days,
            addon_accounts=body.addon_accounts,
            addon_tasks=body.addon_tasks,
            addon_members=body.addon_members,
            face_value_usdt=face,
            wholesale_cost_usdt=0.0,
            agent_id=ag.id if ag else None,
            status="unused",
            expires_at=exp_at,
            note=body.note.strip(),
            created_by=ctx.user_id,
        )
        db.add(c)
        created.append(c)

    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="LICENSE_CARDS_GENERATED",
        target_type="license_card",
        target_id=batch_no,
        target_label=f"{body.card_type} × {body.count}",
        details={"plan_code": body.plan_code, "grant_days": body.grant_days, "face_value_usdt": face, "agent_id": body.agent_id},
    )
    await db.commit()
    return {
        "ok": True,
        "batch_no": batch_no,
        "items": [_fmt_admin_card(c, ag.code if ag else "") for c in created],
    }


@router.post("/admin/cards/{card_id}/revoke")
async def admin_revoke_card(
    card_id: str,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    card = await db.get(LicenseCard, card_id)
    if card is None:
        raise HTTPException(status_code=404, detail="卡密不存在")
    if card.status != "unused":
        raise HTTPException(status_code=400, detail="仅未核销卡密可作废")
    card.status = "revoked"
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="LICENSE_CARD_REVOKED",
        target_type="license_card",
        target_id=card.id,
        target_label=card.code,
    )
    await db.commit()
    return {"ok": True}


@router.get("/admin/orders")
async def admin_list_orders(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
    limit: int = Query(default=150, ge=1, le=500),
) -> dict:
    await clear_tenant_context(db)
    rows = (
        await db.scalars(select(CommercialOrder).order_by(CommercialOrder.created_at.desc()).limit(limit))
    ).all()
    ag_map = {a.id: a.code for a in (await db.scalars(select(AgentProfile))).all()}

    now = utcnow()
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)

    all_paid = (
        await db.scalars(select(CommercialOrder).where(CommercialOrder.status == "paid"))
    ).all()
    total_usdt = 0.0
    month_usdt = 0.0
    today_usdt = 0.0
    total_comm = 0.0
    for o in all_paid:
        amt = float(o.amount_usdt or 0.0)
        cm = float(o.commission_usdt or 0.0)
        total_usdt += amt
        total_comm += cm
        cdt = o.created_at if (o.created_at and o.created_at.tzinfo) else (o.created_at.replace(tzinfo=timezone.utc) if o.created_at else now)
        if cdt >= month_start:
            month_usdt += amt
        if cdt >= day_start:
            today_usdt += amt

    pending_wd = float(
        (
            await db.scalar(
                select(func.coalesce(func.sum(AgentWithdrawal.amount_usdt), 0.0)).where(
                    AgentWithdrawal.status == "pending"
                )
            )
        )
        or 0.0
    )

    return {
        "summary": {
            "today_usdt": round(today_usdt, 2),
            "month_usdt": round(month_usdt, 2),
            "total_usdt": round(total_usdt, 2),
            "total_commission_usdt": round(total_comm, 2),
            "net_revenue_usdt": round(total_usdt - total_comm, 2),
            "pending_withdrawals_usdt": round(pending_wd, 2),
        },
        "items": [
            {
                "id": o.id,
                "order_no": o.order_no,
                "tenant_id": o.tenant_id,
                "tenant_name": o.tenant_name,
                "agent_id": o.agent_id,
                "agent_code": ag_map.get(o.agent_id or "", ""),
                "order_type": o.order_type,
                "plan_code": o.plan_code,
                "grant_days": o.grant_days,
                "amount_usdt": round(float(o.amount_usdt or 0.0), 2),
                "amount_cny": round(float(o.amount_cny or 0.0), 2),
                "currency": o.currency,
                "pay_method": o.pay_method,
                "tx_hash": o.tx_hash,
                "card_code": o.card_code,
                "status": o.status,
                "commission_usdt": round(float(o.commission_usdt or 0.0), 2),
                "note": o.note,
                "operator_email": o.operator_email,
                "created_at": o.created_at.isoformat() if o.created_at else "",
            }
            for o in rows
        ],
    }


@router.post("/admin/orders/manual", status_code=status.HTTP_201_CREATED)
async def admin_create_manual_order(
    body: AdminManualOrderRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    """Record a confirmed manual USDT/CNY payment, extend/upgrade workspace, and auto-settle agent commission."""
    await clear_tenant_context(db)
    tenant = await db.get(Tenant, body.tenant_id)
    if tenant is None:
        raise HTTPException(status_code=404, detail="目标工作空间不存在")
    sub = await db.scalar(select(Subscription).where(Subscription.tenant_id == tenant.id))
    if sub is None:
        raise HTTPException(status_code=404, detail="该工作空间缺少订阅记录")

    now = utcnow()
    if body.order_type in {"register", "renew", "upgrade"}:
        plan = await db.get(Plan, body.plan_code)
        if plan is None:
            raise HTTPException(status_code=400, detail="套餐不存在")
        cur_end = sub.current_period_end
        if cur_end is not None and cur_end.tzinfo is None:
            cur_end = cur_end.replace(tzinfo=timezone.utc)
        base_dt = cur_end if (cur_end and cur_end > now) else now
        if body.order_type in {"register", "upgrade"} or sub.plan_code == "free":
            sub.plan_code = plan.code
        if body.grant_days > 0:
            sub.current_period_end = base_dt + timedelta(days=body.grant_days)
        sub.status = "active"
    elif body.order_type == "addon":
        cur_ae = tenant.addon_expires_at
        if cur_ae is not None and cur_ae.tzinfo is None:
            cur_ae = cur_ae.replace(tzinfo=timezone.utc)
        base_ae = cur_ae if (cur_ae and cur_ae > now) else now
        if cur_ae is None or cur_ae <= now:
            tenant.extra_accounts = 0
            tenant.extra_running_tasks = 0
            tenant.extra_members = 0
        tenant.extra_accounts = int(tenant.extra_accounts or 0) + body.addon_accounts
        tenant.extra_running_tasks = int(tenant.extra_running_tasks or 0) + body.addon_tasks
        tenant.extra_members = int(tenant.extra_members or 0) + body.addon_members
        tenant.addon_expires_at = base_ae + timedelta(days=max(1, body.grant_days or 30))

    eff_usdt = round(
        float(body.amount_usdt) if body.amount_usdt > 0 else (float(body.amount_cny) / 7.2 if body.amount_cny > 0 else 0.0),
        2,
    )
    order = CommercialOrder(
        order_no=generate_order_no(),
        tenant_id=tenant.id,
        tenant_name=tenant.name,
        agent_id=tenant.referred_by_agent_id,
        order_type=body.order_type,
        plan_code=body.plan_code,
        grant_days=body.grant_days,
        amount_usdt=eff_usdt,
        amount_cny=round(float(body.amount_cny or 0.0), 2),
        currency=body.currency,
        pay_method=body.pay_method,
        tx_hash=body.tx_hash.strip(),
        status="paid",
        note=body.note.strip() or f"超管手工入账（{body.order_type}）",
        operator_email=ctx.email,
    )
    db.add(order)
    await db.flush()

    comm = await settle_agent_commission(
        db, tenant.referred_by_agent_id, order, tenant, is_first_order=bool(body.is_first_order)
    )
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="MANUAL_ORDER_CREATED",
        target_type="order",
        target_id=order.order_no,
        target_label=f"{tenant.name} ({eff_usdt:.2f} USDT)",
        details={"order_type": body.order_type, "plan_code": body.plan_code, "grant_days": body.grant_days, "commission_usdt": comm},
    )
    await db.commit()
    return {"ok": True, "order_no": order.order_no, "commission_usdt": comm}


@router.get("/admin/agents")
async def admin_list_agents(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    agents = (await db.scalars(select(AgentProfile).order_by(AgentProfile.created_at.desc()))).all()
    u_map = {u.id: u for u in (await db.scalars(select(User))).all()}
    cust_rows = (
        await db.execute(
            select(Tenant.referred_by_agent_id, func.count(Tenant.id))
            .where(Tenant.referred_by_agent_id.is_not(None))
            .group_by(Tenant.referred_by_agent_id)
        )
    ).all()
    cust_map = {str(aid): int(c) for aid, c in cust_rows}
    card_rows = (
        await db.execute(
            select(LicenseCard.agent_id, func.count(LicenseCard.id))
            .where(LicenseCard.agent_id.is_not(None))
            .group_by(LicenseCard.agent_id)
        )
    ).all()
    card_map = {str(aid): int(c) for aid, c in card_rows}
    return {
        "items": [
            {
                "id": a.id,
                "user_id": a.user_id,
                "email": u_map[a.user_id].email if a.user_id in u_map else "",
                "code": a.code,
                "name": a.name,
                "mode": a.mode,
                "status": a.status,
                "first_order_rate": float(a.first_order_rate),
                "renewal_rate": float(a.renewal_rate),
                "wholesale_discount": float(a.wholesale_discount),
                "prepaid_balance_usdt": round(float(a.prepaid_balance_usdt or 0.0), 2),
                "commission_balance_usdt": round(float(a.commission_balance_usdt or 0.0), 2),
                "total_earned_usdt": round(float(a.total_earned_usdt or 0.0), 2),
                "total_withdrawn_usdt": round(float(a.total_withdrawn_usdt or 0.0), 2),
                "usdt_trc20_address": a.usdt_trc20_address,
                "support_contact": a.support_contact,
                "note": a.note,
                "customers_count": cust_map.get(a.id, 0),
                "cards_count": card_map.get(a.id, 0),
                "created_at": a.created_at.isoformat() if a.created_at else "",
            }
            for a in agents
        ]
    }


@router.post("/admin/agents", status_code=status.HTTP_201_CREATED)
async def admin_create_agent(
    body: AdminCreateAgentRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    await ensure_default_plans(db)
    email = body.email.strip().lower()
    user = await db.scalar(select(User).where(User.email == email))
    if user is None:
        if len(body.password.strip()) < 8:
            raise HTTPException(status_code=400, detail="该邮箱尚未注册账号，请填写至少 8 位初始密码以便自动开户")
        user = User(
            email=email,
            password_hash=hash_password(body.password.strip()),
            display_name=body.name.strip(),
        )
        tenant = Tenant(name=f"{body.name.strip()}（代理空间）", slug=f"agent-{secrets.token_hex(4)}")
        db.add_all([user, tenant])
        await db.flush()
        db.add(TenantMembership(tenant_id=tenant.id, user_id=user.id, role="owner"))
        await init_new_tenant_defaults(db, tenant.id, seed_sample=False, plan_code="free", trial_days=365)

    dup_ag = await db.scalar(select(AgentProfile).where(AgentProfile.user_id == user.id))
    if dup_ag is not None:
        raise HTTPException(status_code=409, detail="该用户已经是渠道代理")

    raw_code = "".join(ch for ch in (body.code.strip() or f"AG{secrets.token_hex(2)}").upper() if ch.isalnum())[:16]
    if not raw_code:
        raw_code = f"AG{secrets.token_hex(3).upper()}"
    if await db.scalar(select(AgentProfile).where(AgentProfile.code == raw_code)) is not None:
        raise HTTPException(status_code=409, detail=f"代理推广码「{raw_code}」已被占用")

    ag = AgentProfile(
        user_id=user.id,
        code=raw_code,
        name=body.name.strip(),
        mode=body.mode,
        status="active",
        first_order_rate=round(float(body.first_order_rate), 4),
        renewal_rate=round(float(body.renewal_rate), 4),
        wholesale_discount=round(float(body.wholesale_discount), 4),
        usdt_trc20_address=body.usdt_trc20_address.strip(),
        support_contact=body.support_contact.strip(),
        note=body.note.strip(),
    )
    db.add(ag)
    await db.flush()
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="AGENT_CREATED",
        target_type="agent",
        target_id=ag.id,
        target_label=f"{ag.name} ({ag.code})",
        details={"email": email, "mode": ag.mode},
    )
    await db.commit()
    return {"ok": True, "id": ag.id, "code": ag.code}


@router.patch("/admin/agents/{agent_id}")
async def admin_update_agent(
    agent_id: str,
    body: AdminUpdateAgentRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    ag = await db.get(AgentProfile, agent_id)
    if ag is None:
        raise HTTPException(status_code=404, detail="代理不存在")
    if body.name is not None and body.name.strip():
        ag.name = body.name.strip()
    if body.mode is not None:
        ag.mode = body.mode
    if body.status is not None:
        ag.status = body.status
    if body.first_order_rate is not None:
        ag.first_order_rate = round(float(body.first_order_rate), 4)
    if body.renewal_rate is not None:
        ag.renewal_rate = round(float(body.renewal_rate), 4)
    if body.wholesale_discount is not None:
        ag.wholesale_discount = round(float(body.wholesale_discount), 4)
    if body.usdt_trc20_address is not None:
        ag.usdt_trc20_address = body.usdt_trc20_address.strip()
    if body.support_contact is not None:
        ag.support_contact = body.support_contact.strip()
    if body.note is not None:
        ag.note = body.note.strip()
    ag.updated_at = utcnow()
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="AGENT_UPDATED",
        target_type="agent",
        target_id=ag.id,
        target_label=f"{ag.name} ({ag.code})",
        details=body.model_dump(exclude_none=True),
    )
    await db.commit()
    return {"ok": True}


@router.post("/admin/agents/{agent_id}/topup")
async def admin_topup_agent_prepaid(
    agent_id: str,
    body: AdminAgentTopupRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    ag = await db.get(AgentProfile, agent_id)
    if ag is None:
        raise HTTPException(status_code=404, detail="代理不存在")
    amt = round(float(body.amount_usdt), 2)
    ag.prepaid_balance_usdt = round(float(ag.prepaid_balance_usdt or 0.0) + amt, 2)
    ag.updated_at = utcnow()
    order = CommercialOrder(
        order_no=generate_order_no(),
        agent_id=ag.id,
        tenant_name=f"代理预存：{ag.name} ({ag.code})",
        order_type="agent_topup",
        amount_usdt=amt,
        currency="USDT",
        pay_method="usdt_trc20",
        tx_hash=body.tx_hash.strip(),
        status="paid",
        note=body.note.strip() or "代理预存货款入账",
        operator_email=ctx.email,
    )
    db.add(order)
    await db.flush()
    db.add(
        AgentCommissionLog(
            agent_id=ag.id,
            order_id=order.id,
            kind="topup",
            wallet="prepaid",
            amount_usdt=amt,
            balance_after_usdt=ag.prepaid_balance_usdt,
            note=body.note.strip() or f"超管入账预存货款（订单 {order.order_no}）",
        )
    )
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="AGENT_TOPUP",
        target_type="agent",
        target_id=ag.id,
        target_label=f"{ag.name} +{amt:.2f} USDT",
        details={"amount_usdt": amt, "tx_hash": body.tx_hash.strip()},
    )
    await db.commit()
    return {"ok": True, "prepaid_balance_usdt": ag.prepaid_balance_usdt, "order_no": order.order_no}


@router.get("/admin/withdrawals")
async def admin_list_withdrawals(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    rows = (
        await db.scalars(select(AgentWithdrawal).order_by(AgentWithdrawal.created_at.desc()).limit(150))
    ).all()
    ag_map = {a.id: a.name for a in (await db.scalars(select(AgentProfile))).all()}
    return {
        "items": [
            {
                "id": w.id,
                "agent_id": w.agent_id,
                "agent_code": w.agent_code,
                "agent_name": ag_map.get(w.agent_id, ""),
                "amount_usdt": round(float(w.amount_usdt or 0.0), 2),
                "usdt_address": w.usdt_address,
                "status": w.status,
                "tx_hash": w.tx_hash,
                "admin_note": w.admin_note,
                "processed_by": w.processed_by,
                "created_at": w.created_at.isoformat() if w.created_at else "",
                "processed_at": w.processed_at.isoformat() if w.processed_at else None,
            }
            for w in rows
        ]
    }


@router.post("/admin/withdrawals/{withdrawal_id}/process")
async def admin_process_withdrawal(
    withdrawal_id: str,
    body: AdminProcessWithdrawalRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    wd = await db.get(AgentWithdrawal, withdrawal_id)
    if wd is None:
        raise HTTPException(status_code=404, detail="提现记录不存在")
    if wd.status != "pending":
        raise HTTPException(status_code=400, detail="该提现单已处理")
    ag = await db.get(AgentProfile, wd.agent_id)
    wd.processed_by = ctx.email
    wd.processed_at = utcnow()
    wd.admin_note = body.admin_note.strip()
    if body.action == "approve":
        wd.status = "paid"
        wd.tx_hash = body.tx_hash.strip()
        if ag is not None:
            ag.total_withdrawn_usdt = round(float(ag.total_withdrawn_usdt or 0.0) + float(wd.amount_usdt or 0.0), 2)
            ag.updated_at = utcnow()
    else:
        wd.status = "rejected"
        if ag is not None:
            ag.commission_balance_usdt = round(float(ag.commission_balance_usdt or 0.0) + float(wd.amount_usdt or 0.0), 2)
            ag.updated_at = utcnow()
            db.add(
                AgentCommissionLog(
                    agent_id=ag.id,
                    kind="withdraw_refund",
                    wallet="commission",
                    amount_usdt=round(float(wd.amount_usdt or 0.0), 2),
                    balance_after_usdt=ag.commission_balance_usdt,
                    note=f"提现申请被驳回，退回佣金余额（{body.admin_note.strip() or '无备注'}）",
                )
            )
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action=f"WITHDRAWAL_{body.action.upper()}",
        target_type="withdrawal",
        target_id=wd.id,
        target_label=f"{wd.agent_code} {wd.amount_usdt:.2f} USDT",
        details={"tx_hash": wd.tx_hash, "note": wd.admin_note},
    )
    await db.commit()
    return {"ok": True, "status": wd.status}


@router.get("/admin/system-health")
async def admin_system_health(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    """Real-time server CPU/RAM/disk telemetry, global online TG accounts, Top-10 resource tenants & expiring soon list."""
    await clear_tenant_context(db)
    host = read_host_resource_snapshot()
    gw = proxy_gateway.get_stats()

    # Live in-memory connected TG accounts grouped by tenant_id
    live_by_tenant: dict[str, int] = {}
    for tid, _aid in list(telegram_pool._clients.keys()):
        live_by_tenant[tid] = live_by_tenant.get(tid, 0) + 1
    total_live_tg = sum(live_by_tenant.values())

    run_task_rows = (
        await db.execute(
            select(Task.tenant_id, func.count(Task.id))
            .where(Task.status == "running")
            .group_by(Task.tenant_id)
        )
    ).all()
    run_tasks_by_tenant = {str(tid): int(c) for tid, c in run_task_rows}
    total_run_tasks = sum(run_tasks_by_tenant.values())

    acc_rows = (
        await db.execute(select(Account.tenant_id, func.count(Account.id)).group_by(Account.tenant_id))
    ).all()
    acc_by_tenant = {str(tid): int(c) for tid, c in acc_rows}

    tenants = (await db.scalars(select(Tenant))).all()
    subs = {s.tenant_id: s for s in (await db.scalars(select(Subscription))).all()}
    plans = {p.code: p for p in (await db.scalars(select(Plan))).all()}
    ag_map = {a.id: a.code for a in (await db.scalars(select(AgentProfile))).all()}

    top_tenants = []
    expiring_soon = []
    for t in tenants:
        sub = subs.get(t.id)
        plan = plans.get(sub.plan_code) if sub else None
        exp = get_subscription_expiry_state(sub)
        live_c = live_by_tenant.get(t.id, 0)
        run_c = run_tasks_by_tenant.get(t.id, 0)
        tot_a = acc_by_tenant.get(t.id, 0)
        top_tenants.append(
            {
                "tenant_id": t.id,
                "tenant_name": t.name,
                "status": t.status,
                "plan_code": sub.plan_code if sub else "free",
                "plan_name": plan.name if plan else "体验版",
                "live_accounts": live_c,
                "total_accounts": tot_a,
                "running_tasks": run_c,
                "agent_code": ag_map.get(t.referred_by_agent_id or "", ""),
            }
        )
        if exp["days_left"] <= 7:
            expiring_soon.append(
                {
                    "tenant_id": t.id,
                    "tenant_name": t.name,
                    "plan_code": sub.plan_code if sub else "free",
                    "plan_name": plan.name if plan else "体验版",
                    "days_left": exp["days_left"],
                    "expired": exp["expired"],
                    "current_period_end": exp["period_end"],
                    "agent_code": ag_map.get(t.referred_by_agent_id or "", ""),
                }
            )

    top_tenants.sort(key=lambda x: (-x["live_accounts"], -x["running_tasks"], -x["total_accounts"]))
    expiring_soon.sort(key=lambda x: x["days_left"])

    return {
        "host": host,
        "runtime": {
            "live_tg_accounts": total_live_tg,
            "running_tasks": total_run_tasks,
            "active_proxy_routes": int(gw.get("active_routes") or 0),
            "proxy_gateway_running": bool(gw.get("running", False)),
            "tenants_total": len(tenants),
        },
        "top_tenants": top_tenants[:10],
        "expiring_soon": expiring_soon[:20],
    }


@router.post("/admin/expiry-sweep")
async def admin_trigger_expiry_sweep(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    res = await run_expiry_sweep_once()
    await clear_tenant_context(db)
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="EXPIRY_SWEEP_MANUAL",
        target_type="platform",
        target_id="expiry_sweep",
        target_label=f"暂停 {res['paused_tasks']} 任务 / 下线 {res['disconnected_accounts']} 号",
    )
    await db.commit()
    return {"ok": True, **res}


@router.get("/admin/announcements")
async def admin_list_announcements(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    rows = (
        await db.scalars(select(SystemAnnouncement).order_by(SystemAnnouncement.created_at.desc()).limit(50))
    ).all()
    return {
        "items": [
            {
                "id": a.id,
                "title": a.title,
                "content": a.content,
                "level": a.level,
                "display_mode": a.display_mode,
                "is_active": bool(a.is_active),
                "created_by": a.created_by,
                "created_at": a.created_at.isoformat() if a.created_at else "",
            }
            for a in rows
        ]
    }


@router.post("/admin/announcements", status_code=status.HTTP_201_CREATED)
async def admin_create_announcement(
    body: AdminAnnouncementRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    ann = SystemAnnouncement(
        title=body.title.strip(),
        content=body.content.strip(),
        level=body.level,
        display_mode=body.display_mode,
        is_active=bool(body.is_active),
        created_by=ctx.email,
    )
    db.add(ann)
    await db.flush()
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="ANNOUNCEMENT_CREATED",
        target_type="announcement",
        target_id=ann.id,
        target_label=ann.title,
    )
    await db.commit()
    return {"ok": True, "id": ann.id}


@router.patch("/admin/announcements/{ann_id}")
async def admin_toggle_announcement(
    ann_id: str,
    body: dict[str, Any],
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    ann = await db.get(SystemAnnouncement, ann_id)
    if ann is None:
        raise HTTPException(status_code=404, detail="公告不存在")
    if "is_active" in body:
        ann.is_active = bool(body["is_active"])
    if "title" in body and str(body["title"]).strip():
        ann.title = str(body["title"]).strip()[:160]
    if "content" in body:
        ann.content = str(body["content"]).strip()[:2000]
    if "level" in body and body["level"] in {"info", "warn", "danger"}:
        ann.level = body["level"]
    if "display_mode" in body and body["display_mode"] in {"banner", "popup"}:
        ann.display_mode = body["display_mode"]
    ann.updated_at = utcnow()
    await db.commit()
    return {"ok": True}


@router.delete("/admin/announcements/{ann_id}")
async def admin_delete_announcement(
    ann_id: str,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    ann = await db.get(SystemAnnouncement, ann_id)
    if ann is None:
        raise HTTPException(status_code=404, detail="公告不存在")
    await db.delete(ann)
    await db.commit()
    return {"ok": True}


@router.get("/admin/operations-settings")
async def admin_get_operations_settings(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    return await load_operations_settings(db)


@router.put("/admin/operations-settings")
async def admin_update_operations_settings(
    body: AdminOperationsSettingsRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    cur = await load_operations_settings(db)
    for k, v in body.model_dump(exclude_none=True).items():
        if k == "backup_domains":
            cur[k] = [str(x).strip() for x in v if str(x).strip()]
        else:
            cur[k] = v
    row = await db.get(PlatformSetting, "operations")
    if row is None:
        db.add(PlatformSetting(key="operations", value=cur))
    else:
        row.value = cur
        row.updated_at = utcnow()
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="OPERATIONS_SETTINGS_UPDATED",
        target_type="platform_setting",
        target_id="operations",
        target_label="平台运营与客服/备用域名配置",
        details=cur,
    )
    await db.commit()
    return {"ok": True, **cur}



@router.get("/admin/audit-logs")
async def admin_list_audit_logs(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
    limit: int = Query(default=100, ge=1, le=500),
) -> dict:
    rows = (
        await db.scalars(select(AdminAuditLog).order_by(AdminAuditLog.created_at.desc()).limit(limit))
    ).all()
    return {
        "items": [
            {
                "id": r.id,
                "actor_email": r.actor_email,
                "action": r.action,
                "target_type": r.target_type,
                "target_id": r.target_id,
                "target_label": r.target_label,
                "details": r.details or {},
                "created_at": r.created_at.isoformat() if r.created_at else "",
            }
            for r in rows
        ]
    }


# =============================================================================
# 4. SUPERADMIN SYSTEM PROXIES & SUBSCRIPTIONS (GLOBAL SHARED POOL)
# =============================================================================
class AdminSystemProxyCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    short_name: str = Field(default="", max_length=64)
    proxy_type: str = Field(default="订阅", max_length=32)  # 订阅 | SOCKS5 | HTTP
    endpoint: str = Field(min_length=3, max_length=512)
    username: str = Field(default="", max_length=160)
    password: str = Field(default="", max_length=160)
    enabled: bool = True
    allowed_plans: list[str] = Field(default_factory=list)


class AdminSystemProxyUpdateRequest(BaseModel):
    name: str | None = Field(default=None, max_length=160)
    short_name: str | None = Field(default=None, max_length=64)
    proxy_type: str | None = Field(default=None, max_length=32)
    endpoint: str | None = Field(default=None, max_length=512)
    username: str | None = Field(default=None, max_length=160)
    password: str | None = Field(default=None, max_length=160)
    enabled: bool | None = None
    is_system: bool | None = None
    allowed_plans: list[str] | None = None


class AdminSingleNodeTestRequest(BaseModel):
    node_key: str = Field(min_length=1, max_length=255)


def _fmt_admin_proxy(
    p: ProxyServer,
    bound_total: int,
    node_bound_map: dict[tuple[str, str], int],
    tenant_name: str = "",
) -> dict[str, Any]:
    sub_nodes: list[dict[str, Any]] = []
    if p.proxy_type == "订阅":
        for raw_n in p.subscription_nodes or []:
            if not isinstance(raw_n, dict):
                continue
            nk = str(raw_n.get("node_key") or "")
            rid = str(raw_n.get("route_id") or make_route_id(p.tenant_id, p.id, nk))
            sub_nodes.append(
                {
                    "node_key": nk,
                    "route_id": rid,
                    "name": str(raw_n.get("name") or "未命名节点"),
                    "protocol": str(raw_n.get("type") or "vless").upper(),
                    "server": str(raw_n.get("server") or ""),
                    "port": int(raw_n.get("port") or 0),
                    "ok": bool(raw_n.get("ok", True)),
                    "latency_ms": int(raw_n.get("latency_ms") or 0),
                    "handshake_ms": int(raw_n.get("handshake_ms") or 0),
                    "bound_accounts": node_bound_map.get((p.id, nk), 0),
                    "last_error": str(raw_n.get("last_error") or ""),
                }
            )
    eff_handshake_ms = int(getattr(p, "handshake_ms", 0) or 0)
    if eff_handshake_ms <= 0 and sub_nodes:
        hs_vals = [int(n.get("handshake_ms") or 0) for n in sub_nodes if n.get("ok") and int(n.get("handshake_ms") or 0) > 0]
        if hs_vals:
            eff_handshake_ms = round(sum(hs_vals) / len(hs_vals))
    return {
        "id": p.id,
        "tenant_id": p.tenant_id,
        "tenant_name": tenant_name,
        "name": p.name,
        "short_name": p.short_name or p.name[:14],
        "proxy_type": p.proxy_type,
        "endpoint": p.endpoint,
        "username": p.username or "",
        "has_password": bool(p.password_cipher),
        "is_system": bool(p.is_system),
        "allowed_plans": list(getattr(p, "allowed_plans", None) or []),
        "enabled": bool(p.enabled),
        "is_valid": bool(p.is_valid),
        "nodes_total": max(1, int(p.nodes_total or 1)),
        "nodes_online": int(p.nodes_online or 0),
        "latency_ms": int(p.latency_ms or 0),
        "handshake_ms": eff_handshake_ms,
        "last_test_result": p.last_test_result or "",
        "bound_accounts": bound_total,
        "sub_nodes": sub_nodes,
        "created_at": p.created_at.isoformat() if p.created_at else "",
    }


class AdminSystemProxyProbeConfigRequest(BaseModel):
    enabled: bool = True
    interval_minutes: int = Field(default=30, ge=5, le=1440)


async def _load_system_proxy_probe_config(db: AsyncSession) -> dict[str, Any]:
    ps = await db.get(PlatformSetting, "system_proxy_probe")
    val = dict(ps.value) if (ps and isinstance(ps.value, dict)) else dict(DEFAULT_SYSTEM_PROXY_PROBE_CONFIG)
    return {
        "enabled": bool(val.get("enabled", True)),
        "interval_minutes": max(5, min(1440, int(val.get("interval_minutes", 30) or 30))),
    }


@router.get("/admin/system-proxies")
async def admin_list_system_proxies(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    all_proxies = (
        await db.scalars(select(ProxyServer).order_by(ProxyServer.is_system.desc(), ProxyServer.created_at.asc()))
    ).all()
    tenants = (await db.scalars(select(Tenant))).all()
    t_name_map = {t.id: t.name for t in tenants}

    bound_rows = (
        await db.execute(
            select(Account.proxy_id, func.count(Account.id))
            .where(Account.proxy_id.is_not(None))
            .group_by(Account.proxy_id)
        )
    ).all()
    bound_map = {str(pid): int(cnt) for pid, cnt in bound_rows}

    node_bound_rows = (
        await db.execute(
            select(Account.proxy_id, Account.proxy_node_key, func.count(Account.id))
            .where(Account.proxy_id.is_not(None))
            .group_by(Account.proxy_id, Account.proxy_node_key)
        )
    ).all()
    node_bound_map = {(str(pid), str(nk or "")): int(cnt) for pid, nk, cnt in node_bound_rows}

    sys_items = [
        _fmt_admin_proxy(p, bound_map.get(p.id, 0), node_bound_map, t_name_map.get(p.tenant_id, ""))
        for p in all_proxies
        if p.is_system
    ]
    tenant_items = [
        _fmt_admin_proxy(p, bound_map.get(p.id, 0), node_bound_map, t_name_map.get(p.tenant_id, ""))
        for p in all_proxies
        if not p.is_system
    ]
    probe_cfg = await _load_system_proxy_probe_config(db)
    return {
        "items": sys_items,
        "tenant_proxies": tenant_items,
        "probe_config": probe_cfg,
        "probe_status": system_proxy_probe.get_status(),
    }


@router.put("/admin/system-proxies/probe-config")
async def admin_update_system_proxy_probe_config(
    body: AdminSystemProxyProbeConfigRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    val = {"enabled": bool(body.enabled), "interval_minutes": int(body.interval_minutes)}
    ps = await db.get(PlatformSetting, "system_proxy_probe")
    if ps is None:
        db.add(PlatformSetting(key="system_proxy_probe", value=val))
    else:
        ps.value = val
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="SYSTEM_PROXY_PROBE_CONFIG_UPDATED",
        target_type="platform_setting",
        target_id="system_proxy_probe",
        target_label="系统代理自动轮询测速",
        details=val,
    )
    await db.commit()
    system_proxy_probe.notify_config_changed()
    return {
        "ok": True,
        "probe_config": val,
        "probe_status": system_proxy_probe.get_status(),
    }


@router.post("/admin/system-proxies/probe-now")
async def admin_trigger_system_proxy_probe_now(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    res = system_proxy_probe.trigger_now()
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="SYSTEM_PROXY_PROBE_TRIGGERED",
        target_type="platform_setting",
        target_id="system_proxy_probe",
        target_label="手动触发系统代理全量轮询测速",
    )
    await db.commit()
    return {"ok": True, **res}


@router.post("/admin/system-proxies", status_code=status.HTTP_201_CREATED)
async def admin_create_system_proxy(
    body: AdminSystemProxyCreateRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    rec = ProxyServer(
        tenant_id=ctx.tenant_id,
        name=body.name.strip(),
        short_name=(body.short_name.strip() or body.name.strip())[:16],
        proxy_type=body.proxy_type.strip() or "订阅",
        endpoint=body.endpoint.strip(),
        username=body.username.strip(),
        password_cipher=encrypt_secret_bytes(body.password.encode("utf-8")) if body.password else None,
        nodes_total=1,
        nodes_online=0,
        latency_ms=0,
        is_valid=True,
        enabled=bool(body.enabled),
        is_system=True,
        allowed_plans=[str(x).strip().lower() for x in (body.allowed_plans or []) if str(x).strip()],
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

    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="SYSTEM_PROXY_CREATED",
        target_type="proxy",
        target_id=rec.id,
        target_label=rec.name,
        details={"proxy_type": rec.proxy_type, "nodes_total": rec.nodes_total},
    )
    await db.commit()
    return {"ok": True, "item": _fmt_admin_proxy(rec, 0, {}), "refresh": refresh_info}


@router.patch("/admin/system-proxies/{proxy_id}")
async def admin_update_system_proxy(
    proxy_id: str,
    body: AdminSystemProxyUpdateRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    rec = await db.get(ProxyServer, proxy_id)
    if rec is None:
        raise HTTPException(status_code=404, detail="代理/订阅不存在")

    changes: dict[str, Any] = {}
    if body.name is not None and body.name.strip():
        rec.name = body.name.strip()
        if body.short_name is None:
            rec.short_name = rec.name[:16]
        changes["name"] = rec.name
    if body.short_name is not None and body.short_name.strip():
        rec.short_name = body.short_name.strip()[:16]
    if body.proxy_type is not None and body.proxy_type.strip():
        rec.proxy_type = body.proxy_type.strip()
        changes["proxy_type"] = rec.proxy_type
    if body.endpoint is not None and body.endpoint.strip():
        rec.endpoint = body.endpoint.strip()
        changes["endpoint_updated"] = True
    if body.username is not None:
        rec.username = body.username.strip()
    if body.password is not None:
        rec.password_cipher = encrypt_secret_bytes(body.password.encode("utf-8")) if body.password else None
    if body.enabled is not None:
        rec.enabled = bool(body.enabled)
        changes["enabled"] = rec.enabled
    if body.is_system is not None:
        rec.is_system = bool(body.is_system)
        changes["is_system"] = rec.is_system
    if body.allowed_plans is not None:
        rec.allowed_plans = [str(x).strip().lower() for x in body.allowed_plans if str(x).strip()]
        changes["allowed_plans"] = rec.allowed_plans

    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="SYSTEM_PROXY_UPDATED",
        target_type="proxy",
        target_id=rec.id,
        target_label=rec.name,
        details=changes,
    )
    await db.commit()
    return {"ok": True, "item": _fmt_admin_proxy(rec, 0, {})}


@router.post("/admin/system-proxies/{proxy_id}/refresh")
async def admin_refresh_system_proxy(
    proxy_id: str,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    rec = await db.get(ProxyServer, proxy_id)
    if rec is None:
        raise HTTPException(status_code=404, detail="代理/订阅不存在")
    if rec.proxy_type != "订阅":
        res = await test_single_proxy_real(rec)
        await db.commit()
        return res
    try:
        res = await refresh_subscription_proxy(db, rec.tenant_id, rec)
        _record_audit(
            db,
            actor_user_id=ctx.user_id,
            actor_email=ctx.email,
            action="SYSTEM_PROXY_REFRESHED",
            target_type="proxy",
            target_id=rec.id,
            target_label=rec.name,
            details={"nodes_total": rec.nodes_total},
        )
        await db.commit()
        return res
    except Exception as exc:
        rec.last_test_result = f"订阅刷新失败：{exc}"
        rec.is_valid = False
        await db.commit()
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/admin/system-proxies/{proxy_id}/test")
async def admin_test_system_proxy(
    proxy_id: str,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    rec = await db.get(ProxyServer, proxy_id)
    if rec is None:
        raise HTTPException(status_code=404, detail="代理/订阅不存在")
    res = await test_single_proxy_real(rec)
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="SYSTEM_PROXY_TESTED",
        target_type="proxy",
        target_id=rec.id,
        target_label=rec.name,
        details={"ok": bool(res.get("ok")), "latency_ms": int(rec.latency_ms or 0), "nodes_online": int(rec.nodes_online or 0)},
    )
    await db.commit()
    return {
        "ok": bool(res.get("ok")),
        "proxy_id": rec.id,
        "latency_ms": int(rec.latency_ms or 0),
        "handshake_ms": int(getattr(rec, "handshake_ms", 0) or 0),
        "nodes_online": int(rec.nodes_online or 0),
        "nodes_total": int(rec.nodes_total or 0),
        "message": str(res.get("message") or ""),
    }


@router.post("/admin/system-proxies/{proxy_id}/nodes/test")
async def admin_test_system_proxy_node(
    proxy_id: str,
    body: AdminSingleNodeTestRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    rec = await db.get(ProxyServer, proxy_id)
    if rec is None:
        raise HTTPException(status_code=404, detail="订阅不存在")
    if rec.proxy_type != "订阅":
        raise HTTPException(status_code=400, detail="仅订阅支持单节点测速")
    try:
        res = await test_single_subscription_node_real(rec, body.node_key.strip())
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"节点测速失败：{exc}")
    await db.commit()
    return res


@router.delete("/admin/system-proxies/{proxy_id}")
async def admin_delete_system_proxy(
    proxy_id: str,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    rec = await db.get(ProxyServer, proxy_id)
    if rec is None:
        raise HTTPException(status_code=404, detail="代理/订阅不存在")
    name = rec.name
    await db.execute(update(Account).where(Account.proxy_id == rec.id).values(proxy_id=None, proxy_node_key=""))
    await db.delete(rec)
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="SYSTEM_PROXY_DELETED",
        target_type="proxy",
        target_id=proxy_id,
        target_label=name,
    )
    await db.commit()
    return {"ok": True}



# =============================================================================
# SUPERADMIN COMMERCIAL OPS: CARDS, ORDERS, AGENTS, WITHDRAWALS, HEALTH & OPS
# =============================================================================
class AdminGenerateCardsRequest(BaseModel):
    card_type: str = Field(default="renew", pattern="^(register|renew|upgrade|addon)$")
    plan_code: str = Field(default="pro", max_length=32)
    grant_days: int = Field(default=30, ge=1, le=1095)
    addon_accounts: int = Field(default=0, ge=0, le=5000)
    addon_tasks: int = Field(default=0, ge=0, le=200)
    addon_members: int = Field(default=0, ge=0, le=200)
    face_value_usdt: float | None = Field(default=None, ge=0)
    agent_id: str | None = None
    count: int = Field(default=1, ge=1, le=100)
    expire_days: int = Field(default=90, ge=1, le=730)
    prefix: str = Field(default="SC", max_length=12)
    note: str = Field(default="", max_length=240)


class AdminManualOrderRequest(BaseModel):
    tenant_id: str = Field(min_length=4, max_length=64)
    order_type: str = Field(default="renew", pattern="^(register|renew|upgrade|addon)$")
    plan_code: str = Field(default="pro", max_length=32)
    grant_days: int = Field(default=30, ge=0, le=1095)
    addon_accounts: int = Field(default=0, ge=0, le=5000)
    addon_tasks: int = Field(default=0, ge=0, le=200)
    addon_members: int = Field(default=0, ge=0, le=200)
    amount_usdt: float = Field(default=0.0, ge=0)
    amount_cny: float = Field(default=0.0, ge=0)
    currency: str = Field(default="USDT", pattern="^(USDT|CNY)$")
    pay_method: str = Field(default="usdt_trc20", max_length=32)
    tx_hash: str = Field(default="", max_length=160)
    is_first_order: bool = False
    note: str = Field(default="", max_length=300)


class AdminCreateAgentRequest(BaseModel):
    email: str = Field(min_length=4, max_length=200)
    password: str = Field(default="", max_length=128)  # required only if user email doesn't exist yet
    name: str = Field(min_length=1, max_length=120)
    code: str = Field(default="", max_length=32)
    mode: str = Field(default="both", pattern="^(both|commission|wholesale)$")
    first_order_rate: float = Field(default=0.30, ge=0.0, le=0.8)
    renewal_rate: float = Field(default=0.20, ge=0.0, le=0.8)
    wholesale_discount: float = Field(default=0.65, ge=0.1, le=1.0)
    usdt_trc20_address: str = Field(default="", max_length=128)
    support_contact: str = Field(default="", max_length=255)
    note: str = Field(default="", max_length=400)


class AdminUpdateAgentRequest(BaseModel):
    name: str | None = Field(default=None, max_length=120)
    mode: str | None = Field(default=None, pattern="^(both|commission|wholesale)$")
    status: str | None = Field(default=None, pattern="^(active|frozen)$")
    first_order_rate: float | None = Field(default=None, ge=0.0, le=0.8)
    renewal_rate: float | None = Field(default=None, ge=0.0, le=0.8)
    wholesale_discount: float | None = Field(default=None, ge=0.1, le=1.0)
    usdt_trc20_address: str | None = Field(default=None, max_length=128)
    support_contact: str | None = Field(default=None, max_length=255)
    note: str | None = Field(default=None, max_length=400)


class AdminAgentTopupRequest(BaseModel):
    amount_usdt: float = Field(gt=0, le=1000000)
    tx_hash: str = Field(default="", max_length=160)
    note: str = Field(default="", max_length=255)


class AdminProcessWithdrawalRequest(BaseModel):
    action: str = Field(pattern="^(approve|reject)$")
    tx_hash: str = Field(default="", max_length=160)
    admin_note: str = Field(default="", max_length=300)


class AdminAnnouncementRequest(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    content: str = Field(default="", max_length=2000)
    level: str = Field(default="info", pattern="^(info|warn|danger)$")
    display_mode: str = Field(default="banner", pattern="^(banner|popup)$")
    is_active: bool = True


class AdminOperationsSettingsRequest(BaseModel):
    support_contact: str | None = Field(default=None, max_length=255)
    backup_domains: list[str] | None = None
    grace_days: int | None = Field(default=None, ge=0, le=30)
    sleep_after_expired_days: int | None = Field(default=None, ge=1, le=90)
    usdt_trc20_receiver: str | None = Field(default=None, max_length=128)
    default_first_order_rate: float | None = Field(default=None, ge=0.0, le=0.8)
    default_renewal_rate: float | None = Field(default=None, ge=0.0, le=0.8)
    default_wholesale_discount: float | None = Field(default=None, ge=0.1, le=1.0)
    maintenance_notice: str | None = Field(default=None, max_length=500)


def _fmt_admin_card(c: LicenseCard, agent_code: str = "") -> dict[str, Any]:
    return {
        "id": c.id,
        "code": c.code,
        "batch_no": c.batch_no,
        "card_type": c.card_type,
        "plan_code": c.plan_code,
        "grant_days": c.grant_days,
        "addon_accounts": c.addon_accounts,
        "addon_tasks": c.addon_tasks,
        "addon_members": c.addon_members,
        "face_value_usdt": round(float(c.face_value_usdt or 0.0), 2),
        "wholesale_cost_usdt": round(float(c.wholesale_cost_usdt or 0.0), 2),
        "agent_id": c.agent_id,
        "agent_code": agent_code,
        "status": c.status,
        "redeemed_by_tenant_id": c.redeemed_by_tenant_id,
        "redeemed_by_email": c.redeemed_by_email,
        "redeemed_at": c.redeemed_at.isoformat() if c.redeemed_at else None,
        "expires_at": c.expires_at.isoformat() if c.expires_at else None,
        "note": c.note,
        "created_at": c.created_at.isoformat() if c.created_at else "",
    }


@router.get("/admin/cards")
async def admin_list_cards(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
    status_filter: str = Query(default="all", alias="status"),
    card_type: str = Query(default="all"),
    q: str = Query(default=""),
) -> dict:
    await clear_tenant_context(db)
    stmt = select(LicenseCard)
    if status_filter != "all":
        stmt = stmt.where(LicenseCard.status == status_filter)
    if card_type != "all":
        stmt = stmt.where(LicenseCard.card_type == card_type)
    if q.strip():
        pat = f"%{q.strip()}%"
        stmt = stmt.where(
            LicenseCard.code.ilike(pat) | LicenseCard.batch_no.ilike(pat) | LicenseCard.redeemed_by_email.ilike(pat) | LicenseCard.note.ilike(pat)
        )
    rows = (await db.scalars(stmt.order_by(LicenseCard.created_at.desc()).limit(250))).all()
    ag_map = {a.id: a.code for a in (await db.scalars(select(AgentProfile))).all()}
    return {
        "items": [_fmt_admin_card(c, ag_map.get(c.agent_id or "", "")) for c in rows],
        "total": len(rows),
    }


@router.post("/admin/cards/generate", status_code=status.HTTP_201_CREATED)
async def admin_generate_cards(
    body: AdminGenerateCardsRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    await ensure_default_plans(db)
    plan = await db.get(Plan, body.plan_code) if body.card_type != "addon" else None
    if body.card_type != "addon" and plan is None:
        raise HTTPException(status_code=400, detail="套餐不存在")
    if body.card_type == "addon" and (body.addon_accounts + body.addon_tasks + body.addon_members) <= 0:
        raise HTTPException(status_code=400, detail="扩容卡密至少需要填写 1 项增量配额")

    ag: AgentProfile | None = None
    if body.agent_id:
        ag = await db.get(AgentProfile, body.agent_id)
        if ag is None:
            raise HTTPException(status_code=404, detail="指定归属代理不存在")

    face = (
        round(float(body.face_value_usdt), 2)
        if body.face_value_usdt is not None
        else estimate_face_value_usdt(
            plan, body.card_type, body.grant_days, body.addon_accounts, body.addon_tasks, body.addon_members
        )
    )
    prefix = ag.code if ag else (body.prefix.strip() or "SC")
    batch_no = f"ADM-{utcnow().strftime('%Y%m%d%H%M')}"
    exp_at = utcnow() + timedelta(days=body.expire_days)

    created: list[LicenseCard] = []
    for _ in range(body.count):
        c = LicenseCard(
            code=generate_card_code(prefix=prefix, card_type=body.card_type),
            batch_no=batch_no,
            card_type=body.card_type,
            plan_code=body.plan_code if body.card_type != "addon" else "pro",
            grant_days=body.grant_days,
            addon_accounts=body.addon_accounts,
            addon_tasks=body.addon_tasks,
            addon_members=body.addon_members,
            face_value_usdt=face,
            wholesale_cost_usdt=0.0,
            agent_id=ag.id if ag else None,
            status="unused",
            expires_at=exp_at,
            note=body.note.strip(),
            created_by=ctx.user_id,
        )
        db.add(c)
        created.append(c)

    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="LICENSE_CARDS_GENERATED",
        target_type="license_card",
        target_id=batch_no,
        target_label=f"{body.card_type} × {body.count}",
        details={"plan_code": body.plan_code, "grant_days": body.grant_days, "face_value_usdt": face, "agent_id": body.agent_id},
    )
    await db.commit()
    return {
        "ok": True,
        "batch_no": batch_no,
        "items": [_fmt_admin_card(c, ag.code if ag else "") for c in created],
    }


@router.post("/admin/cards/{card_id}/revoke")
async def admin_revoke_card(
    card_id: str,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    card = await db.get(LicenseCard, card_id)
    if card is None:
        raise HTTPException(status_code=404, detail="卡密不存在")
    if card.status != "unused":
        raise HTTPException(status_code=400, detail="仅未核销卡密可作废")
    card.status = "revoked"
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="LICENSE_CARD_REVOKED",
        target_type="license_card",
        target_id=card.id,
        target_label=card.code,
    )
    await db.commit()
    return {"ok": True}


@router.get("/admin/orders")
async def admin_list_orders(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
    limit: int = Query(default=150, ge=1, le=500),
) -> dict:
    await clear_tenant_context(db)
    rows = (
        await db.scalars(select(CommercialOrder).order_by(CommercialOrder.created_at.desc()).limit(limit))
    ).all()
    ag_map = {a.id: a.code for a in (await db.scalars(select(AgentProfile))).all()}

    now = utcnow()
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)

    all_paid = (
        await db.scalars(select(CommercialOrder).where(CommercialOrder.status == "paid"))
    ).all()
    total_usdt = 0.0
    month_usdt = 0.0
    today_usdt = 0.0
    total_comm = 0.0
    for o in all_paid:
        amt = float(o.amount_usdt or 0.0)
        cm = float(o.commission_usdt or 0.0)
        total_usdt += amt
        total_comm += cm
        cdt = o.created_at if (o.created_at and o.created_at.tzinfo) else (o.created_at.replace(tzinfo=timezone.utc) if o.created_at else now)
        if cdt >= month_start:
            month_usdt += amt
        if cdt >= day_start:
            today_usdt += amt

    pending_wd = float(
        (
            await db.scalar(
                select(func.coalesce(func.sum(AgentWithdrawal.amount_usdt), 0.0)).where(
                    AgentWithdrawal.status == "pending"
                )
            )
        )
        or 0.0
    )

    return {
        "summary": {
            "today_usdt": round(today_usdt, 2),
            "month_usdt": round(month_usdt, 2),
            "total_usdt": round(total_usdt, 2),
            "total_commission_usdt": round(total_comm, 2),
            "net_revenue_usdt": round(total_usdt - total_comm, 2),
            "pending_withdrawals_usdt": round(pending_wd, 2),
        },
        "items": [
            {
                "id": o.id,
                "order_no": o.order_no,
                "tenant_id": o.tenant_id,
                "tenant_name": o.tenant_name,
                "agent_id": o.agent_id,
                "agent_code": ag_map.get(o.agent_id or "", ""),
                "order_type": o.order_type,
                "plan_code": o.plan_code,
                "grant_days": o.grant_days,
                "amount_usdt": round(float(o.amount_usdt or 0.0), 2),
                "amount_cny": round(float(o.amount_cny or 0.0), 2),
                "currency": o.currency,
                "pay_method": o.pay_method,
                "tx_hash": o.tx_hash,
                "card_code": o.card_code,
                "status": o.status,
                "commission_usdt": round(float(o.commission_usdt or 0.0), 2),
                "note": o.note,
                "operator_email": o.operator_email,
                "created_at": o.created_at.isoformat() if o.created_at else "",
            }
            for o in rows
        ],
    }


@router.post("/admin/orders/manual", status_code=status.HTTP_201_CREATED)
async def admin_create_manual_order(
    body: AdminManualOrderRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    """Record a confirmed manual USDT/CNY payment, extend/upgrade workspace, and auto-settle agent commission."""
    await clear_tenant_context(db)
    tenant = await db.get(Tenant, body.tenant_id)
    if tenant is None:
        raise HTTPException(status_code=404, detail="目标工作空间不存在")
    sub = await db.scalar(select(Subscription).where(Subscription.tenant_id == tenant.id))
    if sub is None:
        raise HTTPException(status_code=404, detail="该工作空间缺少订阅记录")

    now = utcnow()
    if body.order_type in {"register", "renew", "upgrade"}:
        plan = await db.get(Plan, body.plan_code)
        if plan is None:
            raise HTTPException(status_code=400, detail="套餐不存在")
        cur_end = sub.current_period_end
        if cur_end is not None and cur_end.tzinfo is None:
            cur_end = cur_end.replace(tzinfo=timezone.utc)
        base_dt = cur_end if (cur_end and cur_end > now) else now
        if body.order_type in {"register", "upgrade"} or sub.plan_code == "free":
            sub.plan_code = plan.code
        if body.grant_days > 0:
            sub.current_period_end = base_dt + timedelta(days=body.grant_days)
        sub.status = "active"
    elif body.order_type == "addon":
        cur_ae = tenant.addon_expires_at
        if cur_ae is not None and cur_ae.tzinfo is None:
            cur_ae = cur_ae.replace(tzinfo=timezone.utc)
        base_ae = cur_ae if (cur_ae and cur_ae > now) else now
        if cur_ae is None or cur_ae <= now:
            tenant.extra_accounts = 0
            tenant.extra_running_tasks = 0
            tenant.extra_members = 0
        tenant.extra_accounts = int(tenant.extra_accounts or 0) + body.addon_accounts
        tenant.extra_running_tasks = int(tenant.extra_running_tasks or 0) + body.addon_tasks
        tenant.extra_members = int(tenant.extra_members or 0) + body.addon_members
        tenant.addon_expires_at = base_ae + timedelta(days=max(1, body.grant_days or 30))

    eff_usdt = round(
        float(body.amount_usdt) if body.amount_usdt > 0 else (float(body.amount_cny) / 7.2 if body.amount_cny > 0 else 0.0),
        2,
    )
    order = CommercialOrder(
        order_no=generate_order_no(),
        tenant_id=tenant.id,
        tenant_name=tenant.name,
        agent_id=tenant.referred_by_agent_id,
        order_type=body.order_type,
        plan_code=body.plan_code,
        grant_days=body.grant_days,
        amount_usdt=eff_usdt,
        amount_cny=round(float(body.amount_cny or 0.0), 2),
        currency=body.currency,
        pay_method=body.pay_method,
        tx_hash=body.tx_hash.strip(),
        status="paid",
        note=body.note.strip() or f"超管手工入账（{body.order_type}）",
        operator_email=ctx.email,
    )
    db.add(order)
    await db.flush()

    comm = await settle_agent_commission(
        db, tenant.referred_by_agent_id, order, tenant, is_first_order=bool(body.is_first_order)
    )
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="MANUAL_ORDER_CREATED",
        target_type="order",
        target_id=order.order_no,
        target_label=f"{tenant.name} ({eff_usdt:.2f} USDT)",
        details={"order_type": body.order_type, "plan_code": body.plan_code, "grant_days": body.grant_days, "commission_usdt": comm},
    )
    await db.commit()
    return {"ok": True, "order_no": order.order_no, "commission_usdt": comm}


@router.get("/admin/agents")
async def admin_list_agents(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    agents = (await db.scalars(select(AgentProfile).order_by(AgentProfile.created_at.desc()))).all()
    u_map = {u.id: u for u in (await db.scalars(select(User))).all()}
    cust_rows = (
        await db.execute(
            select(Tenant.referred_by_agent_id, func.count(Tenant.id))
            .where(Tenant.referred_by_agent_id.is_not(None))
            .group_by(Tenant.referred_by_agent_id)
        )
    ).all()
    cust_map = {str(aid): int(c) for aid, c in cust_rows}
    card_rows = (
        await db.execute(
            select(LicenseCard.agent_id, func.count(LicenseCard.id))
            .where(LicenseCard.agent_id.is_not(None))
            .group_by(LicenseCard.agent_id)
        )
    ).all()
    card_map = {str(aid): int(c) for aid, c in card_rows}
    return {
        "items": [
            {
                "id": a.id,
                "user_id": a.user_id,
                "email": u_map[a.user_id].email if a.user_id in u_map else "",
                "code": a.code,
                "name": a.name,
                "mode": a.mode,
                "status": a.status,
                "first_order_rate": float(a.first_order_rate),
                "renewal_rate": float(a.renewal_rate),
                "wholesale_discount": float(a.wholesale_discount),
                "prepaid_balance_usdt": round(float(a.prepaid_balance_usdt or 0.0), 2),
                "commission_balance_usdt": round(float(a.commission_balance_usdt or 0.0), 2),
                "total_earned_usdt": round(float(a.total_earned_usdt or 0.0), 2),
                "total_withdrawn_usdt": round(float(a.total_withdrawn_usdt or 0.0), 2),
                "usdt_trc20_address": a.usdt_trc20_address,
                "support_contact": a.support_contact,
                "note": a.note,
                "customers_count": cust_map.get(a.id, 0),
                "cards_count": card_map.get(a.id, 0),
                "created_at": a.created_at.isoformat() if a.created_at else "",
            }
            for a in agents
        ]
    }


@router.post("/admin/agents", status_code=status.HTTP_201_CREATED)
async def admin_create_agent(
    body: AdminCreateAgentRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    await ensure_default_plans(db)
    email = body.email.strip().lower()
    user = await db.scalar(select(User).where(User.email == email))
    if user is None:
        if len(body.password.strip()) < 8:
            raise HTTPException(status_code=400, detail="该邮箱尚未注册账号，请填写至少 8 位初始密码以便自动开户")
        user = User(
            email=email,
            password_hash=hash_password(body.password.strip()),
            display_name=body.name.strip(),
        )
        tenant = Tenant(name=f"{body.name.strip()}（代理空间）", slug=f"agent-{secrets.token_hex(4)}")
        db.add_all([user, tenant])
        await db.flush()
        db.add(TenantMembership(tenant_id=tenant.id, user_id=user.id, role="owner"))
        await init_new_tenant_defaults(db, tenant.id, seed_sample=False, plan_code="free", trial_days=365)

    dup_ag = await db.scalar(select(AgentProfile).where(AgentProfile.user_id == user.id))
    if dup_ag is not None:
        raise HTTPException(status_code=409, detail="该用户已经是渠道代理")

    raw_code = "".join(ch for ch in (body.code.strip() or f"AG{secrets.token_hex(2)}").upper() if ch.isalnum())[:16]
    if not raw_code:
        raw_code = f"AG{secrets.token_hex(3).upper()}"
    if await db.scalar(select(AgentProfile).where(AgentProfile.code == raw_code)) is not None:
        raise HTTPException(status_code=409, detail=f"代理推广码「{raw_code}」已被占用")

    ag = AgentProfile(
        user_id=user.id,
        code=raw_code,
        name=body.name.strip(),
        mode=body.mode,
        status="active",
        first_order_rate=round(float(body.first_order_rate), 4),
        renewal_rate=round(float(body.renewal_rate), 4),
        wholesale_discount=round(float(body.wholesale_discount), 4),
        usdt_trc20_address=body.usdt_trc20_address.strip(),
        support_contact=body.support_contact.strip(),
        note=body.note.strip(),
    )
    db.add(ag)
    await db.flush()
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="AGENT_CREATED",
        target_type="agent",
        target_id=ag.id,
        target_label=f"{ag.name} ({ag.code})",
        details={"email": email, "mode": ag.mode},
    )
    await db.commit()
    return {"ok": True, "id": ag.id, "code": ag.code}


@router.patch("/admin/agents/{agent_id}")
async def admin_update_agent(
    agent_id: str,
    body: AdminUpdateAgentRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    ag = await db.get(AgentProfile, agent_id)
    if ag is None:
        raise HTTPException(status_code=404, detail="代理不存在")
    if body.name is not None and body.name.strip():
        ag.name = body.name.strip()
    if body.mode is not None:
        ag.mode = body.mode
    if body.status is not None:
        ag.status = body.status
    if body.first_order_rate is not None:
        ag.first_order_rate = round(float(body.first_order_rate), 4)
    if body.renewal_rate is not None:
        ag.renewal_rate = round(float(body.renewal_rate), 4)
    if body.wholesale_discount is not None:
        ag.wholesale_discount = round(float(body.wholesale_discount), 4)
    if body.usdt_trc20_address is not None:
        ag.usdt_trc20_address = body.usdt_trc20_address.strip()
    if body.support_contact is not None:
        ag.support_contact = body.support_contact.strip()
    if body.note is not None:
        ag.note = body.note.strip()
    ag.updated_at = utcnow()
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="AGENT_UPDATED",
        target_type="agent",
        target_id=ag.id,
        target_label=f"{ag.name} ({ag.code})",
        details=body.model_dump(exclude_none=True),
    )
    await db.commit()
    return {"ok": True}


@router.post("/admin/agents/{agent_id}/topup")
async def admin_topup_agent_prepaid(
    agent_id: str,
    body: AdminAgentTopupRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    ag = await db.get(AgentProfile, agent_id)
    if ag is None:
        raise HTTPException(status_code=404, detail="代理不存在")
    amt = round(float(body.amount_usdt), 2)
    ag.prepaid_balance_usdt = round(float(ag.prepaid_balance_usdt or 0.0) + amt, 2)
    ag.updated_at = utcnow()
    order = CommercialOrder(
        order_no=generate_order_no(),
        agent_id=ag.id,
        tenant_name=f"代理预存：{ag.name} ({ag.code})",
        order_type="agent_topup",
        amount_usdt=amt,
        currency="USDT",
        pay_method="usdt_trc20",
        tx_hash=body.tx_hash.strip(),
        status="paid",
        note=body.note.strip() or "代理预存货款入账",
        operator_email=ctx.email,
    )
    db.add(order)
    await db.flush()
    db.add(
        AgentCommissionLog(
            agent_id=ag.id,
            order_id=order.id,
            kind="topup",
            wallet="prepaid",
            amount_usdt=amt,
            balance_after_usdt=ag.prepaid_balance_usdt,
            note=body.note.strip() or f"超管入账预存货款（订单 {order.order_no}）",
        )
    )
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="AGENT_TOPUP",
        target_type="agent",
        target_id=ag.id,
        target_label=f"{ag.name} +{amt:.2f} USDT",
        details={"amount_usdt": amt, "tx_hash": body.tx_hash.strip()},
    )
    await db.commit()
    return {"ok": True, "prepaid_balance_usdt": ag.prepaid_balance_usdt, "order_no": order.order_no}


@router.get("/admin/withdrawals")
async def admin_list_withdrawals(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    rows = (
        await db.scalars(select(AgentWithdrawal).order_by(AgentWithdrawal.created_at.desc()).limit(150))
    ).all()
    ag_map = {a.id: a.name for a in (await db.scalars(select(AgentProfile))).all()}
    return {
        "items": [
            {
                "id": w.id,
                "agent_id": w.agent_id,
                "agent_code": w.agent_code,
                "agent_name": ag_map.get(w.agent_id, ""),
                "amount_usdt": round(float(w.amount_usdt or 0.0), 2),
                "usdt_address": w.usdt_address,
                "status": w.status,
                "tx_hash": w.tx_hash,
                "admin_note": w.admin_note,
                "processed_by": w.processed_by,
                "created_at": w.created_at.isoformat() if w.created_at else "",
                "processed_at": w.processed_at.isoformat() if w.processed_at else None,
            }
            for w in rows
        ]
    }


@router.post("/admin/withdrawals/{withdrawal_id}/process")
async def admin_process_withdrawal(
    withdrawal_id: str,
    body: AdminProcessWithdrawalRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    wd = await db.get(AgentWithdrawal, withdrawal_id)
    if wd is None:
        raise HTTPException(status_code=404, detail="提现记录不存在")
    if wd.status != "pending":
        raise HTTPException(status_code=400, detail="该提现单已处理")
    ag = await db.get(AgentProfile, wd.agent_id)
    wd.processed_by = ctx.email
    wd.processed_at = utcnow()
    wd.admin_note = body.admin_note.strip()
    if body.action == "approve":
        wd.status = "paid"
        wd.tx_hash = body.tx_hash.strip()
        if ag is not None:
            ag.total_withdrawn_usdt = round(float(ag.total_withdrawn_usdt or 0.0) + float(wd.amount_usdt or 0.0), 2)
            ag.updated_at = utcnow()
    else:
        wd.status = "rejected"
        if ag is not None:
            ag.commission_balance_usdt = round(float(ag.commission_balance_usdt or 0.0) + float(wd.amount_usdt or 0.0), 2)
            ag.updated_at = utcnow()
            db.add(
                AgentCommissionLog(
                    agent_id=ag.id,
                    kind="withdraw_refund",
                    wallet="commission",
                    amount_usdt=round(float(wd.amount_usdt or 0.0), 2),
                    balance_after_usdt=ag.commission_balance_usdt,
                    note=f"提现申请被驳回，退回佣金余额（{body.admin_note.strip() or '无备注'}）",
                )
            )
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action=f"WITHDRAWAL_{body.action.upper()}",
        target_type="withdrawal",
        target_id=wd.id,
        target_label=f"{wd.agent_code} {wd.amount_usdt:.2f} USDT",
        details={"tx_hash": wd.tx_hash, "note": wd.admin_note},
    )
    await db.commit()
    return {"ok": True, "status": wd.status}


@router.get("/admin/system-health")
async def admin_system_health(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    """Real-time server CPU/RAM/disk telemetry, global online TG accounts, Top-10 resource tenants & expiring soon list."""
    await clear_tenant_context(db)
    host = read_host_resource_snapshot()
    gw = proxy_gateway.get_stats()

    # Live in-memory connected TG accounts grouped by tenant_id
    live_by_tenant: dict[str, int] = {}
    for tid, _aid in list(telegram_pool._clients.keys()):
        live_by_tenant[tid] = live_by_tenant.get(tid, 0) + 1
    total_live_tg = sum(live_by_tenant.values())

    run_task_rows = (
        await db.execute(
            select(Task.tenant_id, func.count(Task.id))
            .where(Task.status == "running")
            .group_by(Task.tenant_id)
        )
    ).all()
    run_tasks_by_tenant = {str(tid): int(c) for tid, c in run_task_rows}
    total_run_tasks = sum(run_tasks_by_tenant.values())

    acc_rows = (
        await db.execute(select(Account.tenant_id, func.count(Account.id)).group_by(Account.tenant_id))
    ).all()
    acc_by_tenant = {str(tid): int(c) for tid, c in acc_rows}

    tenants = (await db.scalars(select(Tenant))).all()
    subs = {s.tenant_id: s for s in (await db.scalars(select(Subscription))).all()}
    plans = {p.code: p for p in (await db.scalars(select(Plan))).all()}
    ag_map = {a.id: a.code for a in (await db.scalars(select(AgentProfile))).all()}

    top_tenants = []
    expiring_soon = []
    for t in tenants:
        sub = subs.get(t.id)
        plan = plans.get(sub.plan_code) if sub else None
        exp = get_subscription_expiry_state(sub)
        live_c = live_by_tenant.get(t.id, 0)
        run_c = run_tasks_by_tenant.get(t.id, 0)
        tot_a = acc_by_tenant.get(t.id, 0)
        top_tenants.append(
            {
                "tenant_id": t.id,
                "tenant_name": t.name,
                "status": t.status,
                "plan_code": sub.plan_code if sub else "free",
                "plan_name": plan.name if plan else "体验版",
                "live_accounts": live_c,
                "total_accounts": tot_a,
                "running_tasks": run_c,
                "agent_code": ag_map.get(t.referred_by_agent_id or "", ""),
            }
        )
        if exp["days_left"] <= 7:
            expiring_soon.append(
                {
                    "tenant_id": t.id,
                    "tenant_name": t.name,
                    "plan_code": sub.plan_code if sub else "free",
                    "plan_name": plan.name if plan else "体验版",
                    "days_left": exp["days_left"],
                    "expired": exp["expired"],
                    "current_period_end": exp["period_end"],
                    "agent_code": ag_map.get(t.referred_by_agent_id or "", ""),
                }
            )

    top_tenants.sort(key=lambda x: (-x["live_accounts"], -x["running_tasks"], -x["total_accounts"]))
    expiring_soon.sort(key=lambda x: x["days_left"])

    return {
        "host": host,
        "runtime": {
            "live_tg_accounts": total_live_tg,
            "running_tasks": total_run_tasks,
            "active_proxy_routes": int(gw.get("active_routes") or 0),
            "proxy_gateway_running": bool(gw.get("running", False)),
            "tenants_total": len(tenants),
        },
        "top_tenants": top_tenants[:10],
        "expiring_soon": expiring_soon[:20],
    }


@router.post("/admin/expiry-sweep")
async def admin_trigger_expiry_sweep(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    res = await run_expiry_sweep_once()
    await clear_tenant_context(db)
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="EXPIRY_SWEEP_MANUAL",
        target_type="platform",
        target_id="expiry_sweep",
        target_label=f"暂停 {res['paused_tasks']} 任务 / 下线 {res['disconnected_accounts']} 号",
    )
    await db.commit()
    return {"ok": True, **res}


@router.get("/admin/announcements")
async def admin_list_announcements(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    rows = (
        await db.scalars(select(SystemAnnouncement).order_by(SystemAnnouncement.created_at.desc()).limit(50))
    ).all()
    return {
        "items": [
            {
                "id": a.id,
                "title": a.title,
                "content": a.content,
                "level": a.level,
                "display_mode": a.display_mode,
                "is_active": bool(a.is_active),
                "created_by": a.created_by,
                "created_at": a.created_at.isoformat() if a.created_at else "",
            }
            for a in rows
        ]
    }


@router.post("/admin/announcements", status_code=status.HTTP_201_CREATED)
async def admin_create_announcement(
    body: AdminAnnouncementRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    ann = SystemAnnouncement(
        title=body.title.strip(),
        content=body.content.strip(),
        level=body.level,
        display_mode=body.display_mode,
        is_active=bool(body.is_active),
        created_by=ctx.email,
    )
    db.add(ann)
    await db.flush()
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="ANNOUNCEMENT_CREATED",
        target_type="announcement",
        target_id=ann.id,
        target_label=ann.title,
    )
    await db.commit()
    return {"ok": True, "id": ann.id}


@router.patch("/admin/announcements/{ann_id}")
async def admin_toggle_announcement(
    ann_id: str,
    body: dict[str, Any],
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    ann = await db.get(SystemAnnouncement, ann_id)
    if ann is None:
        raise HTTPException(status_code=404, detail="公告不存在")
    if "is_active" in body:
        ann.is_active = bool(body["is_active"])
    if "title" in body and str(body["title"]).strip():
        ann.title = str(body["title"]).strip()[:160]
    if "content" in body:
        ann.content = str(body["content"]).strip()[:2000]
    if "level" in body and body["level"] in {"info", "warn", "danger"}:
        ann.level = body["level"]
    if "display_mode" in body and body["display_mode"] in {"banner", "popup"}:
        ann.display_mode = body["display_mode"]
    ann.updated_at = utcnow()
    await db.commit()
    return {"ok": True}


@router.delete("/admin/announcements/{ann_id}")
async def admin_delete_announcement(
    ann_id: str,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    ann = await db.get(SystemAnnouncement, ann_id)
    if ann is None:
        raise HTTPException(status_code=404, detail="公告不存在")
    await db.delete(ann)
    await db.commit()
    return {"ok": True}


@router.get("/admin/operations-settings")
async def admin_get_operations_settings(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    return await load_operations_settings(db)


@router.put("/admin/operations-settings")
async def admin_update_operations_settings(
    body: AdminOperationsSettingsRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    cur = await load_operations_settings(db)
    for k, v in body.model_dump(exclude_none=True).items():
        if k == "backup_domains":
            cur[k] = [str(x).strip() for x in v if str(x).strip()]
        else:
            cur[k] = v
    row = await db.get(PlatformSetting, "operations")
    if row is None:
        db.add(PlatformSetting(key="operations", value=cur))
    else:
        row.value = cur
        row.updated_at = utcnow()
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="OPERATIONS_SETTINGS_UPDATED",
        target_type="platform_setting",
        target_id="operations",
        target_label="平台运营与客服/备用域名配置",
        details=cur,
    )
    await db.commit()
    return {"ok": True, **cur}



# =============================================================================
# 5. SUPERADMIN SYSTEM API PROFILES & RISK TEMPLATES MANAGEMENT
# =============================================================================
class AdminApiProfileCreate(BaseModel):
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


class AdminApiProfileUpdate(BaseModel):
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


class AdminRiskTemplateCreate(BaseModel):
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


class AdminRiskTemplateUpdate(BaseModel):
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


def _fmt_sys_api(p: ApiProfile) -> dict[str, Any]:
    env_parts = [x for x in [p.device_model, p.system_version, p.app_version] if x]
    return {
        "id": p.id,
        "is_system": bool(p.is_system),
        "name": p.name,
        "api_id": int(p.api_id),
        "api_hash": p.api_hash,
        "device_model": p.device_model,
        "system_version": p.system_version,
        "app_version": p.app_version,
        "lang_code": p.lang_code,
        "system_lang_code": p.system_lang_code,
        "lang_pack": p.lang_pack,
        "env_summary": " / ".join(env_parts) if env_parts else "-",
        "note": p.note or "",
        "is_default": bool(p.is_default),
        "sort_order": int(p.sort_order or 0),
    }


def _fmt_sys_risk(t: RiskTemplate) -> dict[str, Any]:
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


@router.get("/admin/api-profiles")
async def admin_list_api_profiles(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    rows = (
        await db.scalars(
            select(ApiProfile)
            .where(ApiProfile.is_system.is_(True))
            .order_by(ApiProfile.sort_order.asc(), ApiProfile.created_at.asc())
        )
    ).all()
    return {"items": [_fmt_sys_api(r) for r in rows]}


@router.post("/admin/api-profiles", status_code=status.HTTP_201_CREATED)
async def admin_create_api_profile(
    body: AdminApiProfileCreate,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    if body.is_default:
        await db.execute(update(ApiProfile).where(ApiProfile.is_system.is_(True)).values(is_default=False))
    rec = ApiProfile(
        tenant_id=None,
        is_system=True,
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
        is_default=bool(body.is_default),
        sort_order=90,
    )
    db.add(rec)
    await db.flush()
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="SYSTEM_API_CREATED",
        target_type="api_profile",
        target_id=rec.id,
        target_label=f"{rec.name} ({rec.api_id})",
    )
    await db.commit()
    return {"ok": True, "item": _fmt_sys_api(rec)}


@router.patch("/admin/api-profiles/{profile_id}")
async def admin_update_api_profile(
    profile_id: str,
    body: AdminApiProfileUpdate,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    rec = await db.get(ApiProfile, profile_id)
    if rec is None or not rec.is_system:
        raise HTTPException(status_code=404, detail="系统 API 配置不存在")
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
    if body.is_default is True:
        await db.execute(update(ApiProfile).where(ApiProfile.is_system.is_(True)).values(is_default=False))
        rec.is_default = True
    elif body.is_default is False:
        rec.is_default = False
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="SYSTEM_API_UPDATED",
        target_type="api_profile",
        target_id=rec.id,
        target_label=f"{rec.name} ({rec.api_id})",
    )
    await db.commit()
    return {"ok": True, "item": _fmt_sys_api(rec)}


@router.delete("/admin/api-profiles/{profile_id}")
async def admin_delete_api_profile(
    profile_id: str,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    rec = await db.get(ApiProfile, profile_id)
    if rec is None or not rec.is_system:
        raise HTTPException(status_code=404, detail="系统 API 配置不存在")
    label = f"{rec.name} ({rec.api_id})"
    await db.delete(rec)
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="SYSTEM_API_DELETED",
        target_type="api_profile",
        target_id=profile_id,
        target_label=label,
    )
    await db.commit()
    return {"ok": True}



# =============================================================================
# SUPERADMIN COMMERCIAL OPS: CARDS, ORDERS, AGENTS, WITHDRAWALS, HEALTH & OPS
# =============================================================================
class AdminGenerateCardsRequest(BaseModel):
    card_type: str = Field(default="renew", pattern="^(register|renew|upgrade|addon)$")
    plan_code: str = Field(default="pro", max_length=32)
    grant_days: int = Field(default=30, ge=1, le=1095)
    addon_accounts: int = Field(default=0, ge=0, le=5000)
    addon_tasks: int = Field(default=0, ge=0, le=200)
    addon_members: int = Field(default=0, ge=0, le=200)
    face_value_usdt: float | None = Field(default=None, ge=0)
    agent_id: str | None = None
    count: int = Field(default=1, ge=1, le=100)
    expire_days: int = Field(default=90, ge=1, le=730)
    prefix: str = Field(default="SC", max_length=12)
    note: str = Field(default="", max_length=240)


class AdminManualOrderRequest(BaseModel):
    tenant_id: str = Field(min_length=4, max_length=64)
    order_type: str = Field(default="renew", pattern="^(register|renew|upgrade|addon)$")
    plan_code: str = Field(default="pro", max_length=32)
    grant_days: int = Field(default=30, ge=0, le=1095)
    addon_accounts: int = Field(default=0, ge=0, le=5000)
    addon_tasks: int = Field(default=0, ge=0, le=200)
    addon_members: int = Field(default=0, ge=0, le=200)
    amount_usdt: float = Field(default=0.0, ge=0)
    amount_cny: float = Field(default=0.0, ge=0)
    currency: str = Field(default="USDT", pattern="^(USDT|CNY)$")
    pay_method: str = Field(default="usdt_trc20", max_length=32)
    tx_hash: str = Field(default="", max_length=160)
    is_first_order: bool = False
    note: str = Field(default="", max_length=300)


class AdminCreateAgentRequest(BaseModel):
    email: str = Field(min_length=4, max_length=200)
    password: str = Field(default="", max_length=128)  # required only if user email doesn't exist yet
    name: str = Field(min_length=1, max_length=120)
    code: str = Field(default="", max_length=32)
    mode: str = Field(default="both", pattern="^(both|commission|wholesale)$")
    first_order_rate: float = Field(default=0.30, ge=0.0, le=0.8)
    renewal_rate: float = Field(default=0.20, ge=0.0, le=0.8)
    wholesale_discount: float = Field(default=0.65, ge=0.1, le=1.0)
    usdt_trc20_address: str = Field(default="", max_length=128)
    support_contact: str = Field(default="", max_length=255)
    note: str = Field(default="", max_length=400)


class AdminUpdateAgentRequest(BaseModel):
    name: str | None = Field(default=None, max_length=120)
    mode: str | None = Field(default=None, pattern="^(both|commission|wholesale)$")
    status: str | None = Field(default=None, pattern="^(active|frozen)$")
    first_order_rate: float | None = Field(default=None, ge=0.0, le=0.8)
    renewal_rate: float | None = Field(default=None, ge=0.0, le=0.8)
    wholesale_discount: float | None = Field(default=None, ge=0.1, le=1.0)
    usdt_trc20_address: str | None = Field(default=None, max_length=128)
    support_contact: str | None = Field(default=None, max_length=255)
    note: str | None = Field(default=None, max_length=400)


class AdminAgentTopupRequest(BaseModel):
    amount_usdt: float = Field(gt=0, le=1000000)
    tx_hash: str = Field(default="", max_length=160)
    note: str = Field(default="", max_length=255)


class AdminProcessWithdrawalRequest(BaseModel):
    action: str = Field(pattern="^(approve|reject)$")
    tx_hash: str = Field(default="", max_length=160)
    admin_note: str = Field(default="", max_length=300)


class AdminAnnouncementRequest(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    content: str = Field(default="", max_length=2000)
    level: str = Field(default="info", pattern="^(info|warn|danger)$")
    display_mode: str = Field(default="banner", pattern="^(banner|popup)$")
    is_active: bool = True


class AdminOperationsSettingsRequest(BaseModel):
    support_contact: str | None = Field(default=None, max_length=255)
    backup_domains: list[str] | None = None
    grace_days: int | None = Field(default=None, ge=0, le=30)
    sleep_after_expired_days: int | None = Field(default=None, ge=1, le=90)
    usdt_trc20_receiver: str | None = Field(default=None, max_length=128)
    default_first_order_rate: float | None = Field(default=None, ge=0.0, le=0.8)
    default_renewal_rate: float | None = Field(default=None, ge=0.0, le=0.8)
    default_wholesale_discount: float | None = Field(default=None, ge=0.1, le=1.0)
    maintenance_notice: str | None = Field(default=None, max_length=500)


def _fmt_admin_card(c: LicenseCard, agent_code: str = "") -> dict[str, Any]:
    return {
        "id": c.id,
        "code": c.code,
        "batch_no": c.batch_no,
        "card_type": c.card_type,
        "plan_code": c.plan_code,
        "grant_days": c.grant_days,
        "addon_accounts": c.addon_accounts,
        "addon_tasks": c.addon_tasks,
        "addon_members": c.addon_members,
        "face_value_usdt": round(float(c.face_value_usdt or 0.0), 2),
        "wholesale_cost_usdt": round(float(c.wholesale_cost_usdt or 0.0), 2),
        "agent_id": c.agent_id,
        "agent_code": agent_code,
        "status": c.status,
        "redeemed_by_tenant_id": c.redeemed_by_tenant_id,
        "redeemed_by_email": c.redeemed_by_email,
        "redeemed_at": c.redeemed_at.isoformat() if c.redeemed_at else None,
        "expires_at": c.expires_at.isoformat() if c.expires_at else None,
        "note": c.note,
        "created_at": c.created_at.isoformat() if c.created_at else "",
    }


@router.get("/admin/cards")
async def admin_list_cards(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
    status_filter: str = Query(default="all", alias="status"),
    card_type: str = Query(default="all"),
    q: str = Query(default=""),
) -> dict:
    await clear_tenant_context(db)
    stmt = select(LicenseCard)
    if status_filter != "all":
        stmt = stmt.where(LicenseCard.status == status_filter)
    if card_type != "all":
        stmt = stmt.where(LicenseCard.card_type == card_type)
    if q.strip():
        pat = f"%{q.strip()}%"
        stmt = stmt.where(
            LicenseCard.code.ilike(pat) | LicenseCard.batch_no.ilike(pat) | LicenseCard.redeemed_by_email.ilike(pat) | LicenseCard.note.ilike(pat)
        )
    rows = (await db.scalars(stmt.order_by(LicenseCard.created_at.desc()).limit(250))).all()
    ag_map = {a.id: a.code for a in (await db.scalars(select(AgentProfile))).all()}
    return {
        "items": [_fmt_admin_card(c, ag_map.get(c.agent_id or "", "")) for c in rows],
        "total": len(rows),
    }


@router.post("/admin/cards/generate", status_code=status.HTTP_201_CREATED)
async def admin_generate_cards(
    body: AdminGenerateCardsRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    await ensure_default_plans(db)
    plan = await db.get(Plan, body.plan_code) if body.card_type != "addon" else None
    if body.card_type != "addon" and plan is None:
        raise HTTPException(status_code=400, detail="套餐不存在")
    if body.card_type == "addon" and (body.addon_accounts + body.addon_tasks + body.addon_members) <= 0:
        raise HTTPException(status_code=400, detail="扩容卡密至少需要填写 1 项增量配额")

    ag: AgentProfile | None = None
    if body.agent_id:
        ag = await db.get(AgentProfile, body.agent_id)
        if ag is None:
            raise HTTPException(status_code=404, detail="指定归属代理不存在")

    face = (
        round(float(body.face_value_usdt), 2)
        if body.face_value_usdt is not None
        else estimate_face_value_usdt(
            plan, body.card_type, body.grant_days, body.addon_accounts, body.addon_tasks, body.addon_members
        )
    )
    prefix = ag.code if ag else (body.prefix.strip() or "SC")
    batch_no = f"ADM-{utcnow().strftime('%Y%m%d%H%M')}"
    exp_at = utcnow() + timedelta(days=body.expire_days)

    created: list[LicenseCard] = []
    for _ in range(body.count):
        c = LicenseCard(
            code=generate_card_code(prefix=prefix, card_type=body.card_type),
            batch_no=batch_no,
            card_type=body.card_type,
            plan_code=body.plan_code if body.card_type != "addon" else "pro",
            grant_days=body.grant_days,
            addon_accounts=body.addon_accounts,
            addon_tasks=body.addon_tasks,
            addon_members=body.addon_members,
            face_value_usdt=face,
            wholesale_cost_usdt=0.0,
            agent_id=ag.id if ag else None,
            status="unused",
            expires_at=exp_at,
            note=body.note.strip(),
            created_by=ctx.user_id,
        )
        db.add(c)
        created.append(c)

    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="LICENSE_CARDS_GENERATED",
        target_type="license_card",
        target_id=batch_no,
        target_label=f"{body.card_type} × {body.count}",
        details={"plan_code": body.plan_code, "grant_days": body.grant_days, "face_value_usdt": face, "agent_id": body.agent_id},
    )
    await db.commit()
    return {
        "ok": True,
        "batch_no": batch_no,
        "items": [_fmt_admin_card(c, ag.code if ag else "") for c in created],
    }


@router.post("/admin/cards/{card_id}/revoke")
async def admin_revoke_card(
    card_id: str,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    card = await db.get(LicenseCard, card_id)
    if card is None:
        raise HTTPException(status_code=404, detail="卡密不存在")
    if card.status != "unused":
        raise HTTPException(status_code=400, detail="仅未核销卡密可作废")
    card.status = "revoked"
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="LICENSE_CARD_REVOKED",
        target_type="license_card",
        target_id=card.id,
        target_label=card.code,
    )
    await db.commit()
    return {"ok": True}


@router.get("/admin/orders")
async def admin_list_orders(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
    limit: int = Query(default=150, ge=1, le=500),
) -> dict:
    await clear_tenant_context(db)
    rows = (
        await db.scalars(select(CommercialOrder).order_by(CommercialOrder.created_at.desc()).limit(limit))
    ).all()
    ag_map = {a.id: a.code for a in (await db.scalars(select(AgentProfile))).all()}

    now = utcnow()
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)

    all_paid = (
        await db.scalars(select(CommercialOrder).where(CommercialOrder.status == "paid"))
    ).all()
    total_usdt = 0.0
    month_usdt = 0.0
    today_usdt = 0.0
    total_comm = 0.0
    for o in all_paid:
        amt = float(o.amount_usdt or 0.0)
        cm = float(o.commission_usdt or 0.0)
        total_usdt += amt
        total_comm += cm
        cdt = o.created_at if (o.created_at and o.created_at.tzinfo) else (o.created_at.replace(tzinfo=timezone.utc) if o.created_at else now)
        if cdt >= month_start:
            month_usdt += amt
        if cdt >= day_start:
            today_usdt += amt

    pending_wd = float(
        (
            await db.scalar(
                select(func.coalesce(func.sum(AgentWithdrawal.amount_usdt), 0.0)).where(
                    AgentWithdrawal.status == "pending"
                )
            )
        )
        or 0.0
    )

    return {
        "summary": {
            "today_usdt": round(today_usdt, 2),
            "month_usdt": round(month_usdt, 2),
            "total_usdt": round(total_usdt, 2),
            "total_commission_usdt": round(total_comm, 2),
            "net_revenue_usdt": round(total_usdt - total_comm, 2),
            "pending_withdrawals_usdt": round(pending_wd, 2),
        },
        "items": [
            {
                "id": o.id,
                "order_no": o.order_no,
                "tenant_id": o.tenant_id,
                "tenant_name": o.tenant_name,
                "agent_id": o.agent_id,
                "agent_code": ag_map.get(o.agent_id or "", ""),
                "order_type": o.order_type,
                "plan_code": o.plan_code,
                "grant_days": o.grant_days,
                "amount_usdt": round(float(o.amount_usdt or 0.0), 2),
                "amount_cny": round(float(o.amount_cny or 0.0), 2),
                "currency": o.currency,
                "pay_method": o.pay_method,
                "tx_hash": o.tx_hash,
                "card_code": o.card_code,
                "status": o.status,
                "commission_usdt": round(float(o.commission_usdt or 0.0), 2),
                "note": o.note,
                "operator_email": o.operator_email,
                "created_at": o.created_at.isoformat() if o.created_at else "",
            }
            for o in rows
        ],
    }


@router.post("/admin/orders/manual", status_code=status.HTTP_201_CREATED)
async def admin_create_manual_order(
    body: AdminManualOrderRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    """Record a confirmed manual USDT/CNY payment, extend/upgrade workspace, and auto-settle agent commission."""
    await clear_tenant_context(db)
    tenant = await db.get(Tenant, body.tenant_id)
    if tenant is None:
        raise HTTPException(status_code=404, detail="目标工作空间不存在")
    sub = await db.scalar(select(Subscription).where(Subscription.tenant_id == tenant.id))
    if sub is None:
        raise HTTPException(status_code=404, detail="该工作空间缺少订阅记录")

    now = utcnow()
    if body.order_type in {"register", "renew", "upgrade"}:
        plan = await db.get(Plan, body.plan_code)
        if plan is None:
            raise HTTPException(status_code=400, detail="套餐不存在")
        cur_end = sub.current_period_end
        if cur_end is not None and cur_end.tzinfo is None:
            cur_end = cur_end.replace(tzinfo=timezone.utc)
        base_dt = cur_end if (cur_end and cur_end > now) else now
        if body.order_type in {"register", "upgrade"} or sub.plan_code == "free":
            sub.plan_code = plan.code
        if body.grant_days > 0:
            sub.current_period_end = base_dt + timedelta(days=body.grant_days)
        sub.status = "active"
    elif body.order_type == "addon":
        cur_ae = tenant.addon_expires_at
        if cur_ae is not None and cur_ae.tzinfo is None:
            cur_ae = cur_ae.replace(tzinfo=timezone.utc)
        base_ae = cur_ae if (cur_ae and cur_ae > now) else now
        if cur_ae is None or cur_ae <= now:
            tenant.extra_accounts = 0
            tenant.extra_running_tasks = 0
            tenant.extra_members = 0
        tenant.extra_accounts = int(tenant.extra_accounts or 0) + body.addon_accounts
        tenant.extra_running_tasks = int(tenant.extra_running_tasks or 0) + body.addon_tasks
        tenant.extra_members = int(tenant.extra_members or 0) + body.addon_members
        tenant.addon_expires_at = base_ae + timedelta(days=max(1, body.grant_days or 30))

    eff_usdt = round(
        float(body.amount_usdt) if body.amount_usdt > 0 else (float(body.amount_cny) / 7.2 if body.amount_cny > 0 else 0.0),
        2,
    )
    order = CommercialOrder(
        order_no=generate_order_no(),
        tenant_id=tenant.id,
        tenant_name=tenant.name,
        agent_id=tenant.referred_by_agent_id,
        order_type=body.order_type,
        plan_code=body.plan_code,
        grant_days=body.grant_days,
        amount_usdt=eff_usdt,
        amount_cny=round(float(body.amount_cny or 0.0), 2),
        currency=body.currency,
        pay_method=body.pay_method,
        tx_hash=body.tx_hash.strip(),
        status="paid",
        note=body.note.strip() or f"超管手工入账（{body.order_type}）",
        operator_email=ctx.email,
    )
    db.add(order)
    await db.flush()

    comm = await settle_agent_commission(
        db, tenant.referred_by_agent_id, order, tenant, is_first_order=bool(body.is_first_order)
    )
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="MANUAL_ORDER_CREATED",
        target_type="order",
        target_id=order.order_no,
        target_label=f"{tenant.name} ({eff_usdt:.2f} USDT)",
        details={"order_type": body.order_type, "plan_code": body.plan_code, "grant_days": body.grant_days, "commission_usdt": comm},
    )
    await db.commit()
    return {"ok": True, "order_no": order.order_no, "commission_usdt": comm}


@router.get("/admin/agents")
async def admin_list_agents(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    agents = (await db.scalars(select(AgentProfile).order_by(AgentProfile.created_at.desc()))).all()
    u_map = {u.id: u for u in (await db.scalars(select(User))).all()}
    cust_rows = (
        await db.execute(
            select(Tenant.referred_by_agent_id, func.count(Tenant.id))
            .where(Tenant.referred_by_agent_id.is_not(None))
            .group_by(Tenant.referred_by_agent_id)
        )
    ).all()
    cust_map = {str(aid): int(c) for aid, c in cust_rows}
    card_rows = (
        await db.execute(
            select(LicenseCard.agent_id, func.count(LicenseCard.id))
            .where(LicenseCard.agent_id.is_not(None))
            .group_by(LicenseCard.agent_id)
        )
    ).all()
    card_map = {str(aid): int(c) for aid, c in card_rows}
    return {
        "items": [
            {
                "id": a.id,
                "user_id": a.user_id,
                "email": u_map[a.user_id].email if a.user_id in u_map else "",
                "code": a.code,
                "name": a.name,
                "mode": a.mode,
                "status": a.status,
                "first_order_rate": float(a.first_order_rate),
                "renewal_rate": float(a.renewal_rate),
                "wholesale_discount": float(a.wholesale_discount),
                "prepaid_balance_usdt": round(float(a.prepaid_balance_usdt or 0.0), 2),
                "commission_balance_usdt": round(float(a.commission_balance_usdt or 0.0), 2),
                "total_earned_usdt": round(float(a.total_earned_usdt or 0.0), 2),
                "total_withdrawn_usdt": round(float(a.total_withdrawn_usdt or 0.0), 2),
                "usdt_trc20_address": a.usdt_trc20_address,
                "support_contact": a.support_contact,
                "note": a.note,
                "customers_count": cust_map.get(a.id, 0),
                "cards_count": card_map.get(a.id, 0),
                "created_at": a.created_at.isoformat() if a.created_at else "",
            }
            for a in agents
        ]
    }


@router.post("/admin/agents", status_code=status.HTTP_201_CREATED)
async def admin_create_agent(
    body: AdminCreateAgentRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    await ensure_default_plans(db)
    email = body.email.strip().lower()
    user = await db.scalar(select(User).where(User.email == email))
    if user is None:
        if len(body.password.strip()) < 8:
            raise HTTPException(status_code=400, detail="该邮箱尚未注册账号，请填写至少 8 位初始密码以便自动开户")
        user = User(
            email=email,
            password_hash=hash_password(body.password.strip()),
            display_name=body.name.strip(),
        )
        tenant = Tenant(name=f"{body.name.strip()}（代理空间）", slug=f"agent-{secrets.token_hex(4)}")
        db.add_all([user, tenant])
        await db.flush()
        db.add(TenantMembership(tenant_id=tenant.id, user_id=user.id, role="owner"))
        await init_new_tenant_defaults(db, tenant.id, seed_sample=False, plan_code="free", trial_days=365)

    dup_ag = await db.scalar(select(AgentProfile).where(AgentProfile.user_id == user.id))
    if dup_ag is not None:
        raise HTTPException(status_code=409, detail="该用户已经是渠道代理")

    raw_code = "".join(ch for ch in (body.code.strip() or f"AG{secrets.token_hex(2)}").upper() if ch.isalnum())[:16]
    if not raw_code:
        raw_code = f"AG{secrets.token_hex(3).upper()}"
    if await db.scalar(select(AgentProfile).where(AgentProfile.code == raw_code)) is not None:
        raise HTTPException(status_code=409, detail=f"代理推广码「{raw_code}」已被占用")

    ag = AgentProfile(
        user_id=user.id,
        code=raw_code,
        name=body.name.strip(),
        mode=body.mode,
        status="active",
        first_order_rate=round(float(body.first_order_rate), 4),
        renewal_rate=round(float(body.renewal_rate), 4),
        wholesale_discount=round(float(body.wholesale_discount), 4),
        usdt_trc20_address=body.usdt_trc20_address.strip(),
        support_contact=body.support_contact.strip(),
        note=body.note.strip(),
    )
    db.add(ag)
    await db.flush()
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="AGENT_CREATED",
        target_type="agent",
        target_id=ag.id,
        target_label=f"{ag.name} ({ag.code})",
        details={"email": email, "mode": ag.mode},
    )
    await db.commit()
    return {"ok": True, "id": ag.id, "code": ag.code}


@router.patch("/admin/agents/{agent_id}")
async def admin_update_agent(
    agent_id: str,
    body: AdminUpdateAgentRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    ag = await db.get(AgentProfile, agent_id)
    if ag is None:
        raise HTTPException(status_code=404, detail="代理不存在")
    if body.name is not None and body.name.strip():
        ag.name = body.name.strip()
    if body.mode is not None:
        ag.mode = body.mode
    if body.status is not None:
        ag.status = body.status
    if body.first_order_rate is not None:
        ag.first_order_rate = round(float(body.first_order_rate), 4)
    if body.renewal_rate is not None:
        ag.renewal_rate = round(float(body.renewal_rate), 4)
    if body.wholesale_discount is not None:
        ag.wholesale_discount = round(float(body.wholesale_discount), 4)
    if body.usdt_trc20_address is not None:
        ag.usdt_trc20_address = body.usdt_trc20_address.strip()
    if body.support_contact is not None:
        ag.support_contact = body.support_contact.strip()
    if body.note is not None:
        ag.note = body.note.strip()
    ag.updated_at = utcnow()
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="AGENT_UPDATED",
        target_type="agent",
        target_id=ag.id,
        target_label=f"{ag.name} ({ag.code})",
        details=body.model_dump(exclude_none=True),
    )
    await db.commit()
    return {"ok": True}


@router.post("/admin/agents/{agent_id}/topup")
async def admin_topup_agent_prepaid(
    agent_id: str,
    body: AdminAgentTopupRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    ag = await db.get(AgentProfile, agent_id)
    if ag is None:
        raise HTTPException(status_code=404, detail="代理不存在")
    amt = round(float(body.amount_usdt), 2)
    ag.prepaid_balance_usdt = round(float(ag.prepaid_balance_usdt or 0.0) + amt, 2)
    ag.updated_at = utcnow()
    order = CommercialOrder(
        order_no=generate_order_no(),
        agent_id=ag.id,
        tenant_name=f"代理预存：{ag.name} ({ag.code})",
        order_type="agent_topup",
        amount_usdt=amt,
        currency="USDT",
        pay_method="usdt_trc20",
        tx_hash=body.tx_hash.strip(),
        status="paid",
        note=body.note.strip() or "代理预存货款入账",
        operator_email=ctx.email,
    )
    db.add(order)
    await db.flush()
    db.add(
        AgentCommissionLog(
            agent_id=ag.id,
            order_id=order.id,
            kind="topup",
            wallet="prepaid",
            amount_usdt=amt,
            balance_after_usdt=ag.prepaid_balance_usdt,
            note=body.note.strip() or f"超管入账预存货款（订单 {order.order_no}）",
        )
    )
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="AGENT_TOPUP",
        target_type="agent",
        target_id=ag.id,
        target_label=f"{ag.name} +{amt:.2f} USDT",
        details={"amount_usdt": amt, "tx_hash": body.tx_hash.strip()},
    )
    await db.commit()
    return {"ok": True, "prepaid_balance_usdt": ag.prepaid_balance_usdt, "order_no": order.order_no}


@router.get("/admin/withdrawals")
async def admin_list_withdrawals(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    rows = (
        await db.scalars(select(AgentWithdrawal).order_by(AgentWithdrawal.created_at.desc()).limit(150))
    ).all()
    ag_map = {a.id: a.name for a in (await db.scalars(select(AgentProfile))).all()}
    return {
        "items": [
            {
                "id": w.id,
                "agent_id": w.agent_id,
                "agent_code": w.agent_code,
                "agent_name": ag_map.get(w.agent_id, ""),
                "amount_usdt": round(float(w.amount_usdt or 0.0), 2),
                "usdt_address": w.usdt_address,
                "status": w.status,
                "tx_hash": w.tx_hash,
                "admin_note": w.admin_note,
                "processed_by": w.processed_by,
                "created_at": w.created_at.isoformat() if w.created_at else "",
                "processed_at": w.processed_at.isoformat() if w.processed_at else None,
            }
            for w in rows
        ]
    }


@router.post("/admin/withdrawals/{withdrawal_id}/process")
async def admin_process_withdrawal(
    withdrawal_id: str,
    body: AdminProcessWithdrawalRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    wd = await db.get(AgentWithdrawal, withdrawal_id)
    if wd is None:
        raise HTTPException(status_code=404, detail="提现记录不存在")
    if wd.status != "pending":
        raise HTTPException(status_code=400, detail="该提现单已处理")
    ag = await db.get(AgentProfile, wd.agent_id)
    wd.processed_by = ctx.email
    wd.processed_at = utcnow()
    wd.admin_note = body.admin_note.strip()
    if body.action == "approve":
        wd.status = "paid"
        wd.tx_hash = body.tx_hash.strip()
        if ag is not None:
            ag.total_withdrawn_usdt = round(float(ag.total_withdrawn_usdt or 0.0) + float(wd.amount_usdt or 0.0), 2)
            ag.updated_at = utcnow()
    else:
        wd.status = "rejected"
        if ag is not None:
            ag.commission_balance_usdt = round(float(ag.commission_balance_usdt or 0.0) + float(wd.amount_usdt or 0.0), 2)
            ag.updated_at = utcnow()
            db.add(
                AgentCommissionLog(
                    agent_id=ag.id,
                    kind="withdraw_refund",
                    wallet="commission",
                    amount_usdt=round(float(wd.amount_usdt or 0.0), 2),
                    balance_after_usdt=ag.commission_balance_usdt,
                    note=f"提现申请被驳回，退回佣金余额（{body.admin_note.strip() or '无备注'}）",
                )
            )
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action=f"WITHDRAWAL_{body.action.upper()}",
        target_type="withdrawal",
        target_id=wd.id,
        target_label=f"{wd.agent_code} {wd.amount_usdt:.2f} USDT",
        details={"tx_hash": wd.tx_hash, "note": wd.admin_note},
    )
    await db.commit()
    return {"ok": True, "status": wd.status}


@router.get("/admin/system-health")
async def admin_system_health(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    """Real-time server CPU/RAM/disk telemetry, global online TG accounts, Top-10 resource tenants & expiring soon list."""
    await clear_tenant_context(db)
    host = read_host_resource_snapshot()
    gw = proxy_gateway.get_stats()

    # Live in-memory connected TG accounts grouped by tenant_id
    live_by_tenant: dict[str, int] = {}
    for tid, _aid in list(telegram_pool._clients.keys()):
        live_by_tenant[tid] = live_by_tenant.get(tid, 0) + 1
    total_live_tg = sum(live_by_tenant.values())

    run_task_rows = (
        await db.execute(
            select(Task.tenant_id, func.count(Task.id))
            .where(Task.status == "running")
            .group_by(Task.tenant_id)
        )
    ).all()
    run_tasks_by_tenant = {str(tid): int(c) for tid, c in run_task_rows}
    total_run_tasks = sum(run_tasks_by_tenant.values())

    acc_rows = (
        await db.execute(select(Account.tenant_id, func.count(Account.id)).group_by(Account.tenant_id))
    ).all()
    acc_by_tenant = {str(tid): int(c) for tid, c in acc_rows}

    tenants = (await db.scalars(select(Tenant))).all()
    subs = {s.tenant_id: s for s in (await db.scalars(select(Subscription))).all()}
    plans = {p.code: p for p in (await db.scalars(select(Plan))).all()}
    ag_map = {a.id: a.code for a in (await db.scalars(select(AgentProfile))).all()}

    top_tenants = []
    expiring_soon = []
    for t in tenants:
        sub = subs.get(t.id)
        plan = plans.get(sub.plan_code) if sub else None
        exp = get_subscription_expiry_state(sub)
        live_c = live_by_tenant.get(t.id, 0)
        run_c = run_tasks_by_tenant.get(t.id, 0)
        tot_a = acc_by_tenant.get(t.id, 0)
        top_tenants.append(
            {
                "tenant_id": t.id,
                "tenant_name": t.name,
                "status": t.status,
                "plan_code": sub.plan_code if sub else "free",
                "plan_name": plan.name if plan else "体验版",
                "live_accounts": live_c,
                "total_accounts": tot_a,
                "running_tasks": run_c,
                "agent_code": ag_map.get(t.referred_by_agent_id or "", ""),
            }
        )
        if exp["days_left"] <= 7:
            expiring_soon.append(
                {
                    "tenant_id": t.id,
                    "tenant_name": t.name,
                    "plan_code": sub.plan_code if sub else "free",
                    "plan_name": plan.name if plan else "体验版",
                    "days_left": exp["days_left"],
                    "expired": exp["expired"],
                    "current_period_end": exp["period_end"],
                    "agent_code": ag_map.get(t.referred_by_agent_id or "", ""),
                }
            )

    top_tenants.sort(key=lambda x: (-x["live_accounts"], -x["running_tasks"], -x["total_accounts"]))
    expiring_soon.sort(key=lambda x: x["days_left"])

    return {
        "host": host,
        "runtime": {
            "live_tg_accounts": total_live_tg,
            "running_tasks": total_run_tasks,
            "active_proxy_routes": int(gw.get("active_routes") or 0),
            "proxy_gateway_running": bool(gw.get("running", False)),
            "tenants_total": len(tenants),
        },
        "top_tenants": top_tenants[:10],
        "expiring_soon": expiring_soon[:20],
    }


@router.post("/admin/expiry-sweep")
async def admin_trigger_expiry_sweep(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    res = await run_expiry_sweep_once()
    await clear_tenant_context(db)
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="EXPIRY_SWEEP_MANUAL",
        target_type="platform",
        target_id="expiry_sweep",
        target_label=f"暂停 {res['paused_tasks']} 任务 / 下线 {res['disconnected_accounts']} 号",
    )
    await db.commit()
    return {"ok": True, **res}


@router.get("/admin/announcements")
async def admin_list_announcements(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    rows = (
        await db.scalars(select(SystemAnnouncement).order_by(SystemAnnouncement.created_at.desc()).limit(50))
    ).all()
    return {
        "items": [
            {
                "id": a.id,
                "title": a.title,
                "content": a.content,
                "level": a.level,
                "display_mode": a.display_mode,
                "is_active": bool(a.is_active),
                "created_by": a.created_by,
                "created_at": a.created_at.isoformat() if a.created_at else "",
            }
            for a in rows
        ]
    }


@router.post("/admin/announcements", status_code=status.HTTP_201_CREATED)
async def admin_create_announcement(
    body: AdminAnnouncementRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    ann = SystemAnnouncement(
        title=body.title.strip(),
        content=body.content.strip(),
        level=body.level,
        display_mode=body.display_mode,
        is_active=bool(body.is_active),
        created_by=ctx.email,
    )
    db.add(ann)
    await db.flush()
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="ANNOUNCEMENT_CREATED",
        target_type="announcement",
        target_id=ann.id,
        target_label=ann.title,
    )
    await db.commit()
    return {"ok": True, "id": ann.id}


@router.patch("/admin/announcements/{ann_id}")
async def admin_toggle_announcement(
    ann_id: str,
    body: dict[str, Any],
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    ann = await db.get(SystemAnnouncement, ann_id)
    if ann is None:
        raise HTTPException(status_code=404, detail="公告不存在")
    if "is_active" in body:
        ann.is_active = bool(body["is_active"])
    if "title" in body and str(body["title"]).strip():
        ann.title = str(body["title"]).strip()[:160]
    if "content" in body:
        ann.content = str(body["content"]).strip()[:2000]
    if "level" in body and body["level"] in {"info", "warn", "danger"}:
        ann.level = body["level"]
    if "display_mode" in body and body["display_mode"] in {"banner", "popup"}:
        ann.display_mode = body["display_mode"]
    ann.updated_at = utcnow()
    await db.commit()
    return {"ok": True}


@router.delete("/admin/announcements/{ann_id}")
async def admin_delete_announcement(
    ann_id: str,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    ann = await db.get(SystemAnnouncement, ann_id)
    if ann is None:
        raise HTTPException(status_code=404, detail="公告不存在")
    await db.delete(ann)
    await db.commit()
    return {"ok": True}


@router.get("/admin/operations-settings")
async def admin_get_operations_settings(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    return await load_operations_settings(db)


@router.put("/admin/operations-settings")
async def admin_update_operations_settings(
    body: AdminOperationsSettingsRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    cur = await load_operations_settings(db)
    for k, v in body.model_dump(exclude_none=True).items():
        if k == "backup_domains":
            cur[k] = [str(x).strip() for x in v if str(x).strip()]
        else:
            cur[k] = v
    row = await db.get(PlatformSetting, "operations")
    if row is None:
        db.add(PlatformSetting(key="operations", value=cur))
    else:
        row.value = cur
        row.updated_at = utcnow()
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="OPERATIONS_SETTINGS_UPDATED",
        target_type="platform_setting",
        target_id="operations",
        target_label="平台运营与客服/备用域名配置",
        details=cur,
    )
    await db.commit()
    return {"ok": True, **cur}



@router.get("/admin/risk-templates")
async def admin_list_risk_templates(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    rows = (
        await db.scalars(
            select(RiskTemplate)
            .where(RiskTemplate.is_system.is_(True))
            .order_by(RiskTemplate.sort_order.asc(), RiskTemplate.created_at.asc())
        )
    ).all()
    return {"items": [_fmt_sys_risk(r) for r in rows]}


@router.post("/admin/risk-templates", status_code=status.HTTP_201_CREATED)
async def admin_create_risk_template(
    body: AdminRiskTemplateCreate,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    clean_key = body.key.strip() or f"sys_{secrets.token_hex(4)}"
    rec = RiskTemplate(
        tenant_id=None,
        is_system=True,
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
        sort_order=90,
    )
    db.add(rec)
    await db.flush()
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="SYSTEM_RISK_TEMPLATE_CREATED",
        target_type="risk_template",
        target_id=rec.id,
        target_label=rec.name,
    )
    await db.commit()
    return {"ok": True, "item": _fmt_sys_risk(rec)}


@router.patch("/admin/risk-templates/{template_id}")
async def admin_update_risk_template(
    template_id: str,
    body: AdminRiskTemplateUpdate,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    rec = await db.get(RiskTemplate, template_id)
    if rec is None or not rec.is_system:
        raise HTTPException(status_code=404, detail="系统风控模板不存在")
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
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="SYSTEM_RISK_TEMPLATE_UPDATED",
        target_type="risk_template",
        target_id=rec.id,
        target_label=rec.name,
    )
    await db.commit()
    return {"ok": True, "item": _fmt_sys_risk(rec)}


@router.delete("/admin/risk-templates/{template_id}")
async def admin_delete_risk_template(
    template_id: str,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    rec = await db.get(RiskTemplate, template_id)
    if rec is None or not rec.is_system:
        raise HTTPException(status_code=404, detail="系统风控模板不存在")
    label = rec.name
    await db.delete(rec)
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="SYSTEM_RISK_TEMPLATE_DELETED",
        target_type="risk_template",
        target_id=template_id,
        target_label=label,
    )
    await db.commit()
    return {"ok": True}


# =============================================================================
# SUPERADMIN COMMERCIAL OPS: CARDS, ORDERS, AGENTS, WITHDRAWALS, HEALTH & OPS
# =============================================================================
class AdminGenerateCardsRequest(BaseModel):
    card_type: str = Field(default="renew", pattern="^(register|renew|upgrade|addon)$")
    plan_code: str = Field(default="pro", max_length=32)
    grant_days: int = Field(default=30, ge=1, le=1095)
    addon_accounts: int = Field(default=0, ge=0, le=5000)
    addon_tasks: int = Field(default=0, ge=0, le=200)
    addon_members: int = Field(default=0, ge=0, le=200)
    face_value_usdt: float | None = Field(default=None, ge=0)
    agent_id: str | None = None
    count: int = Field(default=1, ge=1, le=100)
    expire_days: int = Field(default=90, ge=1, le=730)
    prefix: str = Field(default="SC", max_length=12)
    note: str = Field(default="", max_length=240)


class AdminManualOrderRequest(BaseModel):
    tenant_id: str = Field(min_length=4, max_length=64)
    order_type: str = Field(default="renew", pattern="^(register|renew|upgrade|addon)$")
    plan_code: str = Field(default="pro", max_length=32)
    grant_days: int = Field(default=30, ge=0, le=1095)
    addon_accounts: int = Field(default=0, ge=0, le=5000)
    addon_tasks: int = Field(default=0, ge=0, le=200)
    addon_members: int = Field(default=0, ge=0, le=200)
    amount_usdt: float = Field(default=0.0, ge=0)
    amount_cny: float = Field(default=0.0, ge=0)
    currency: str = Field(default="USDT", pattern="^(USDT|CNY)$")
    pay_method: str = Field(default="usdt_trc20", max_length=32)
    tx_hash: str = Field(default="", max_length=160)
    is_first_order: bool = False
    note: str = Field(default="", max_length=300)


class AdminCreateAgentRequest(BaseModel):
    email: str = Field(min_length=4, max_length=200)
    password: str = Field(default="", max_length=128)  # required only if user email doesn't exist yet
    name: str = Field(min_length=1, max_length=120)
    code: str = Field(default="", max_length=32)
    mode: str = Field(default="both", pattern="^(both|commission|wholesale)$")
    first_order_rate: float = Field(default=0.30, ge=0.0, le=0.8)
    renewal_rate: float = Field(default=0.20, ge=0.0, le=0.8)
    wholesale_discount: float = Field(default=0.65, ge=0.1, le=1.0)
    usdt_trc20_address: str = Field(default="", max_length=128)
    support_contact: str = Field(default="", max_length=255)
    note: str = Field(default="", max_length=400)


class AdminUpdateAgentRequest(BaseModel):
    name: str | None = Field(default=None, max_length=120)
    mode: str | None = Field(default=None, pattern="^(both|commission|wholesale)$")
    status: str | None = Field(default=None, pattern="^(active|frozen)$")
    first_order_rate: float | None = Field(default=None, ge=0.0, le=0.8)
    renewal_rate: float | None = Field(default=None, ge=0.0, le=0.8)
    wholesale_discount: float | None = Field(default=None, ge=0.1, le=1.0)
    usdt_trc20_address: str | None = Field(default=None, max_length=128)
    support_contact: str | None = Field(default=None, max_length=255)
    note: str | None = Field(default=None, max_length=400)


class AdminAgentTopupRequest(BaseModel):
    amount_usdt: float = Field(gt=0, le=1000000)
    tx_hash: str = Field(default="", max_length=160)
    note: str = Field(default="", max_length=255)


class AdminProcessWithdrawalRequest(BaseModel):
    action: str = Field(pattern="^(approve|reject)$")
    tx_hash: str = Field(default="", max_length=160)
    admin_note: str = Field(default="", max_length=300)


class AdminAnnouncementRequest(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    content: str = Field(default="", max_length=2000)
    level: str = Field(default="info", pattern="^(info|warn|danger)$")
    display_mode: str = Field(default="banner", pattern="^(banner|popup)$")
    is_active: bool = True


class AdminOperationsSettingsRequest(BaseModel):
    support_contact: str | None = Field(default=None, max_length=255)
    backup_domains: list[str] | None = None
    grace_days: int | None = Field(default=None, ge=0, le=30)
    sleep_after_expired_days: int | None = Field(default=None, ge=1, le=90)
    usdt_trc20_receiver: str | None = Field(default=None, max_length=128)
    default_first_order_rate: float | None = Field(default=None, ge=0.0, le=0.8)
    default_renewal_rate: float | None = Field(default=None, ge=0.0, le=0.8)
    default_wholesale_discount: float | None = Field(default=None, ge=0.1, le=1.0)
    maintenance_notice: str | None = Field(default=None, max_length=500)


def _fmt_admin_card(c: LicenseCard, agent_code: str = "") -> dict[str, Any]:
    return {
        "id": c.id,
        "code": c.code,
        "batch_no": c.batch_no,
        "card_type": c.card_type,
        "plan_code": c.plan_code,
        "grant_days": c.grant_days,
        "addon_accounts": c.addon_accounts,
        "addon_tasks": c.addon_tasks,
        "addon_members": c.addon_members,
        "face_value_usdt": round(float(c.face_value_usdt or 0.0), 2),
        "wholesale_cost_usdt": round(float(c.wholesale_cost_usdt or 0.0), 2),
        "agent_id": c.agent_id,
        "agent_code": agent_code,
        "status": c.status,
        "redeemed_by_tenant_id": c.redeemed_by_tenant_id,
        "redeemed_by_email": c.redeemed_by_email,
        "redeemed_at": c.redeemed_at.isoformat() if c.redeemed_at else None,
        "expires_at": c.expires_at.isoformat() if c.expires_at else None,
        "note": c.note,
        "created_at": c.created_at.isoformat() if c.created_at else "",
    }


@router.get("/admin/cards")
async def admin_list_cards(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
    status_filter: str = Query(default="all", alias="status"),
    card_type: str = Query(default="all"),
    q: str = Query(default=""),
) -> dict:
    await clear_tenant_context(db)
    stmt = select(LicenseCard)
    if status_filter != "all":
        stmt = stmt.where(LicenseCard.status == status_filter)
    if card_type != "all":
        stmt = stmt.where(LicenseCard.card_type == card_type)
    if q.strip():
        pat = f"%{q.strip()}%"
        stmt = stmt.where(
            LicenseCard.code.ilike(pat) | LicenseCard.batch_no.ilike(pat) | LicenseCard.redeemed_by_email.ilike(pat) | LicenseCard.note.ilike(pat)
        )
    rows = (await db.scalars(stmt.order_by(LicenseCard.created_at.desc()).limit(250))).all()
    ag_map = {a.id: a.code for a in (await db.scalars(select(AgentProfile))).all()}
    return {
        "items": [_fmt_admin_card(c, ag_map.get(c.agent_id or "", "")) for c in rows],
        "total": len(rows),
    }


@router.post("/admin/cards/generate", status_code=status.HTTP_201_CREATED)
async def admin_generate_cards(
    body: AdminGenerateCardsRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    await ensure_default_plans(db)
    plan = await db.get(Plan, body.plan_code) if body.card_type != "addon" else None
    if body.card_type != "addon" and plan is None:
        raise HTTPException(status_code=400, detail="套餐不存在")
    if body.card_type == "addon" and (body.addon_accounts + body.addon_tasks + body.addon_members) <= 0:
        raise HTTPException(status_code=400, detail="扩容卡密至少需要填写 1 项增量配额")

    ag: AgentProfile | None = None
    if body.agent_id:
        ag = await db.get(AgentProfile, body.agent_id)
        if ag is None:
            raise HTTPException(status_code=404, detail="指定归属代理不存在")

    face = (
        round(float(body.face_value_usdt), 2)
        if body.face_value_usdt is not None
        else estimate_face_value_usdt(
            plan, body.card_type, body.grant_days, body.addon_accounts, body.addon_tasks, body.addon_members
        )
    )
    prefix = ag.code if ag else (body.prefix.strip() or "SC")
    batch_no = f"ADM-{utcnow().strftime('%Y%m%d%H%M')}"
    exp_at = utcnow() + timedelta(days=body.expire_days)

    created: list[LicenseCard] = []
    for _ in range(body.count):
        c = LicenseCard(
            code=generate_card_code(prefix=prefix, card_type=body.card_type),
            batch_no=batch_no,
            card_type=body.card_type,
            plan_code=body.plan_code if body.card_type != "addon" else "pro",
            grant_days=body.grant_days,
            addon_accounts=body.addon_accounts,
            addon_tasks=body.addon_tasks,
            addon_members=body.addon_members,
            face_value_usdt=face,
            wholesale_cost_usdt=0.0,
            agent_id=ag.id if ag else None,
            status="unused",
            expires_at=exp_at,
            note=body.note.strip(),
            created_by=ctx.user_id,
        )
        db.add(c)
        created.append(c)

    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="LICENSE_CARDS_GENERATED",
        target_type="license_card",
        target_id=batch_no,
        target_label=f"{body.card_type} × {body.count}",
        details={"plan_code": body.plan_code, "grant_days": body.grant_days, "face_value_usdt": face, "agent_id": body.agent_id},
    )
    await db.commit()
    return {
        "ok": True,
        "batch_no": batch_no,
        "items": [_fmt_admin_card(c, ag.code if ag else "") for c in created],
    }


@router.post("/admin/cards/{card_id}/revoke")
async def admin_revoke_card(
    card_id: str,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    card = await db.get(LicenseCard, card_id)
    if card is None:
        raise HTTPException(status_code=404, detail="卡密不存在")
    if card.status != "unused":
        raise HTTPException(status_code=400, detail="仅未核销卡密可作废")
    card.status = "revoked"
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="LICENSE_CARD_REVOKED",
        target_type="license_card",
        target_id=card.id,
        target_label=card.code,
    )
    await db.commit()
    return {"ok": True}


@router.get("/admin/orders")
async def admin_list_orders(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
    limit: int = Query(default=150, ge=1, le=500),
) -> dict:
    await clear_tenant_context(db)
    rows = (
        await db.scalars(select(CommercialOrder).order_by(CommercialOrder.created_at.desc()).limit(limit))
    ).all()
    ag_map = {a.id: a.code for a in (await db.scalars(select(AgentProfile))).all()}

    now = utcnow()
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)

    all_paid = (
        await db.scalars(select(CommercialOrder).where(CommercialOrder.status == "paid"))
    ).all()
    total_usdt = 0.0
    month_usdt = 0.0
    today_usdt = 0.0
    total_comm = 0.0
    for o in all_paid:
        amt = float(o.amount_usdt or 0.0)
        cm = float(o.commission_usdt or 0.0)
        total_usdt += amt
        total_comm += cm
        cdt = o.created_at if (o.created_at and o.created_at.tzinfo) else (o.created_at.replace(tzinfo=timezone.utc) if o.created_at else now)
        if cdt >= month_start:
            month_usdt += amt
        if cdt >= day_start:
            today_usdt += amt

    pending_wd = float(
        (
            await db.scalar(
                select(func.coalesce(func.sum(AgentWithdrawal.amount_usdt), 0.0)).where(
                    AgentWithdrawal.status == "pending"
                )
            )
        )
        or 0.0
    )

    return {
        "summary": {
            "today_usdt": round(today_usdt, 2),
            "month_usdt": round(month_usdt, 2),
            "total_usdt": round(total_usdt, 2),
            "total_commission_usdt": round(total_comm, 2),
            "net_revenue_usdt": round(total_usdt - total_comm, 2),
            "pending_withdrawals_usdt": round(pending_wd, 2),
        },
        "items": [
            {
                "id": o.id,
                "order_no": o.order_no,
                "tenant_id": o.tenant_id,
                "tenant_name": o.tenant_name,
                "agent_id": o.agent_id,
                "agent_code": ag_map.get(o.agent_id or "", ""),
                "order_type": o.order_type,
                "plan_code": o.plan_code,
                "grant_days": o.grant_days,
                "amount_usdt": round(float(o.amount_usdt or 0.0), 2),
                "amount_cny": round(float(o.amount_cny or 0.0), 2),
                "currency": o.currency,
                "pay_method": o.pay_method,
                "tx_hash": o.tx_hash,
                "card_code": o.card_code,
                "status": o.status,
                "commission_usdt": round(float(o.commission_usdt or 0.0), 2),
                "note": o.note,
                "operator_email": o.operator_email,
                "created_at": o.created_at.isoformat() if o.created_at else "",
            }
            for o in rows
        ],
    }


@router.post("/admin/orders/manual", status_code=status.HTTP_201_CREATED)
async def admin_create_manual_order(
    body: AdminManualOrderRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    """Record a confirmed manual USDT/CNY payment, extend/upgrade workspace, and auto-settle agent commission."""
    await clear_tenant_context(db)
    tenant = await db.get(Tenant, body.tenant_id)
    if tenant is None:
        raise HTTPException(status_code=404, detail="目标工作空间不存在")
    sub = await db.scalar(select(Subscription).where(Subscription.tenant_id == tenant.id))
    if sub is None:
        raise HTTPException(status_code=404, detail="该工作空间缺少订阅记录")

    now = utcnow()
    if body.order_type in {"register", "renew", "upgrade"}:
        plan = await db.get(Plan, body.plan_code)
        if plan is None:
            raise HTTPException(status_code=400, detail="套餐不存在")
        cur_end = sub.current_period_end
        if cur_end is not None and cur_end.tzinfo is None:
            cur_end = cur_end.replace(tzinfo=timezone.utc)
        base_dt = cur_end if (cur_end and cur_end > now) else now
        if body.order_type in {"register", "upgrade"} or sub.plan_code == "free":
            sub.plan_code = plan.code
        if body.grant_days > 0:
            sub.current_period_end = base_dt + timedelta(days=body.grant_days)
        sub.status = "active"
    elif body.order_type == "addon":
        cur_ae = tenant.addon_expires_at
        if cur_ae is not None and cur_ae.tzinfo is None:
            cur_ae = cur_ae.replace(tzinfo=timezone.utc)
        base_ae = cur_ae if (cur_ae and cur_ae > now) else now
        if cur_ae is None or cur_ae <= now:
            tenant.extra_accounts = 0
            tenant.extra_running_tasks = 0
            tenant.extra_members = 0
        tenant.extra_accounts = int(tenant.extra_accounts or 0) + body.addon_accounts
        tenant.extra_running_tasks = int(tenant.extra_running_tasks or 0) + body.addon_tasks
        tenant.extra_members = int(tenant.extra_members or 0) + body.addon_members
        tenant.addon_expires_at = base_ae + timedelta(days=max(1, body.grant_days or 30))

    eff_usdt = round(
        float(body.amount_usdt) if body.amount_usdt > 0 else (float(body.amount_cny) / 7.2 if body.amount_cny > 0 else 0.0),
        2,
    )
    order = CommercialOrder(
        order_no=generate_order_no(),
        tenant_id=tenant.id,
        tenant_name=tenant.name,
        agent_id=tenant.referred_by_agent_id,
        order_type=body.order_type,
        plan_code=body.plan_code,
        grant_days=body.grant_days,
        amount_usdt=eff_usdt,
        amount_cny=round(float(body.amount_cny or 0.0), 2),
        currency=body.currency,
        pay_method=body.pay_method,
        tx_hash=body.tx_hash.strip(),
        status="paid",
        note=body.note.strip() or f"超管手工入账（{body.order_type}）",
        operator_email=ctx.email,
    )
    db.add(order)
    await db.flush()

    comm = await settle_agent_commission(
        db, tenant.referred_by_agent_id, order, tenant, is_first_order=bool(body.is_first_order)
    )
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="MANUAL_ORDER_CREATED",
        target_type="order",
        target_id=order.order_no,
        target_label=f"{tenant.name} ({eff_usdt:.2f} USDT)",
        details={"order_type": body.order_type, "plan_code": body.plan_code, "grant_days": body.grant_days, "commission_usdt": comm},
    )
    await db.commit()
    return {"ok": True, "order_no": order.order_no, "commission_usdt": comm}


@router.get("/admin/agents")
async def admin_list_agents(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    agents = (await db.scalars(select(AgentProfile).order_by(AgentProfile.created_at.desc()))).all()
    u_map = {u.id: u for u in (await db.scalars(select(User))).all()}
    cust_rows = (
        await db.execute(
            select(Tenant.referred_by_agent_id, func.count(Tenant.id))
            .where(Tenant.referred_by_agent_id.is_not(None))
            .group_by(Tenant.referred_by_agent_id)
        )
    ).all()
    cust_map = {str(aid): int(c) for aid, c in cust_rows}
    card_rows = (
        await db.execute(
            select(LicenseCard.agent_id, func.count(LicenseCard.id))
            .where(LicenseCard.agent_id.is_not(None))
            .group_by(LicenseCard.agent_id)
        )
    ).all()
    card_map = {str(aid): int(c) for aid, c in card_rows}
    return {
        "items": [
            {
                "id": a.id,
                "user_id": a.user_id,
                "email": u_map[a.user_id].email if a.user_id in u_map else "",
                "code": a.code,
                "name": a.name,
                "mode": a.mode,
                "status": a.status,
                "first_order_rate": float(a.first_order_rate),
                "renewal_rate": float(a.renewal_rate),
                "wholesale_discount": float(a.wholesale_discount),
                "prepaid_balance_usdt": round(float(a.prepaid_balance_usdt or 0.0), 2),
                "commission_balance_usdt": round(float(a.commission_balance_usdt or 0.0), 2),
                "total_earned_usdt": round(float(a.total_earned_usdt or 0.0), 2),
                "total_withdrawn_usdt": round(float(a.total_withdrawn_usdt or 0.0), 2),
                "usdt_trc20_address": a.usdt_trc20_address,
                "support_contact": a.support_contact,
                "note": a.note,
                "customers_count": cust_map.get(a.id, 0),
                "cards_count": card_map.get(a.id, 0),
                "created_at": a.created_at.isoformat() if a.created_at else "",
            }
            for a in agents
        ]
    }


@router.post("/admin/agents", status_code=status.HTTP_201_CREATED)
async def admin_create_agent(
    body: AdminCreateAgentRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    await ensure_default_plans(db)
    email = body.email.strip().lower()
    user = await db.scalar(select(User).where(User.email == email))
    if user is None:
        if len(body.password.strip()) < 8:
            raise HTTPException(status_code=400, detail="该邮箱尚未注册账号，请填写至少 8 位初始密码以便自动开户")
        user = User(
            email=email,
            password_hash=hash_password(body.password.strip()),
            display_name=body.name.strip(),
        )
        tenant = Tenant(name=f"{body.name.strip()}（代理空间）", slug=f"agent-{secrets.token_hex(4)}")
        db.add_all([user, tenant])
        await db.flush()
        db.add(TenantMembership(tenant_id=tenant.id, user_id=user.id, role="owner"))
        await init_new_tenant_defaults(db, tenant.id, seed_sample=False, plan_code="free", trial_days=365)

    dup_ag = await db.scalar(select(AgentProfile).where(AgentProfile.user_id == user.id))
    if dup_ag is not None:
        raise HTTPException(status_code=409, detail="该用户已经是渠道代理")

    raw_code = "".join(ch for ch in (body.code.strip() or f"AG{secrets.token_hex(2)}").upper() if ch.isalnum())[:16]
    if not raw_code:
        raw_code = f"AG{secrets.token_hex(3).upper()}"
    if await db.scalar(select(AgentProfile).where(AgentProfile.code == raw_code)) is not None:
        raise HTTPException(status_code=409, detail=f"代理推广码「{raw_code}」已被占用")

    ag = AgentProfile(
        user_id=user.id,
        code=raw_code,
        name=body.name.strip(),
        mode=body.mode,
        status="active",
        first_order_rate=round(float(body.first_order_rate), 4),
        renewal_rate=round(float(body.renewal_rate), 4),
        wholesale_discount=round(float(body.wholesale_discount), 4),
        usdt_trc20_address=body.usdt_trc20_address.strip(),
        support_contact=body.support_contact.strip(),
        note=body.note.strip(),
    )
    db.add(ag)
    await db.flush()
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="AGENT_CREATED",
        target_type="agent",
        target_id=ag.id,
        target_label=f"{ag.name} ({ag.code})",
        details={"email": email, "mode": ag.mode},
    )
    await db.commit()
    return {"ok": True, "id": ag.id, "code": ag.code}


@router.patch("/admin/agents/{agent_id}")
async def admin_update_agent(
    agent_id: str,
    body: AdminUpdateAgentRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    ag = await db.get(AgentProfile, agent_id)
    if ag is None:
        raise HTTPException(status_code=404, detail="代理不存在")
    if body.name is not None and body.name.strip():
        ag.name = body.name.strip()
    if body.mode is not None:
        ag.mode = body.mode
    if body.status is not None:
        ag.status = body.status
    if body.first_order_rate is not None:
        ag.first_order_rate = round(float(body.first_order_rate), 4)
    if body.renewal_rate is not None:
        ag.renewal_rate = round(float(body.renewal_rate), 4)
    if body.wholesale_discount is not None:
        ag.wholesale_discount = round(float(body.wholesale_discount), 4)
    if body.usdt_trc20_address is not None:
        ag.usdt_trc20_address = body.usdt_trc20_address.strip()
    if body.support_contact is not None:
        ag.support_contact = body.support_contact.strip()
    if body.note is not None:
        ag.note = body.note.strip()
    ag.updated_at = utcnow()
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="AGENT_UPDATED",
        target_type="agent",
        target_id=ag.id,
        target_label=f"{ag.name} ({ag.code})",
        details=body.model_dump(exclude_none=True),
    )
    await db.commit()
    return {"ok": True}


@router.post("/admin/agents/{agent_id}/topup")
async def admin_topup_agent_prepaid(
    agent_id: str,
    body: AdminAgentTopupRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    ag = await db.get(AgentProfile, agent_id)
    if ag is None:
        raise HTTPException(status_code=404, detail="代理不存在")
    amt = round(float(body.amount_usdt), 2)
    ag.prepaid_balance_usdt = round(float(ag.prepaid_balance_usdt or 0.0) + amt, 2)
    ag.updated_at = utcnow()
    order = CommercialOrder(
        order_no=generate_order_no(),
        agent_id=ag.id,
        tenant_name=f"代理预存：{ag.name} ({ag.code})",
        order_type="agent_topup",
        amount_usdt=amt,
        currency="USDT",
        pay_method="usdt_trc20",
        tx_hash=body.tx_hash.strip(),
        status="paid",
        note=body.note.strip() or "代理预存货款入账",
        operator_email=ctx.email,
    )
    db.add(order)
    await db.flush()
    db.add(
        AgentCommissionLog(
            agent_id=ag.id,
            order_id=order.id,
            kind="topup",
            wallet="prepaid",
            amount_usdt=amt,
            balance_after_usdt=ag.prepaid_balance_usdt,
            note=body.note.strip() or f"超管入账预存货款（订单 {order.order_no}）",
        )
    )
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="AGENT_TOPUP",
        target_type="agent",
        target_id=ag.id,
        target_label=f"{ag.name} +{amt:.2f} USDT",
        details={"amount_usdt": amt, "tx_hash": body.tx_hash.strip()},
    )
    await db.commit()
    return {"ok": True, "prepaid_balance_usdt": ag.prepaid_balance_usdt, "order_no": order.order_no}


@router.get("/admin/withdrawals")
async def admin_list_withdrawals(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    rows = (
        await db.scalars(select(AgentWithdrawal).order_by(AgentWithdrawal.created_at.desc()).limit(150))
    ).all()
    ag_map = {a.id: a.name for a in (await db.scalars(select(AgentProfile))).all()}
    return {
        "items": [
            {
                "id": w.id,
                "agent_id": w.agent_id,
                "agent_code": w.agent_code,
                "agent_name": ag_map.get(w.agent_id, ""),
                "amount_usdt": round(float(w.amount_usdt or 0.0), 2),
                "usdt_address": w.usdt_address,
                "status": w.status,
                "tx_hash": w.tx_hash,
                "admin_note": w.admin_note,
                "processed_by": w.processed_by,
                "created_at": w.created_at.isoformat() if w.created_at else "",
                "processed_at": w.processed_at.isoformat() if w.processed_at else None,
            }
            for w in rows
        ]
    }


@router.post("/admin/withdrawals/{withdrawal_id}/process")
async def admin_process_withdrawal(
    withdrawal_id: str,
    body: AdminProcessWithdrawalRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    wd = await db.get(AgentWithdrawal, withdrawal_id)
    if wd is None:
        raise HTTPException(status_code=404, detail="提现记录不存在")
    if wd.status != "pending":
        raise HTTPException(status_code=400, detail="该提现单已处理")
    ag = await db.get(AgentProfile, wd.agent_id)
    wd.processed_by = ctx.email
    wd.processed_at = utcnow()
    wd.admin_note = body.admin_note.strip()
    if body.action == "approve":
        wd.status = "paid"
        wd.tx_hash = body.tx_hash.strip()
        if ag is not None:
            ag.total_withdrawn_usdt = round(float(ag.total_withdrawn_usdt or 0.0) + float(wd.amount_usdt or 0.0), 2)
            ag.updated_at = utcnow()
    else:
        wd.status = "rejected"
        if ag is not None:
            ag.commission_balance_usdt = round(float(ag.commission_balance_usdt or 0.0) + float(wd.amount_usdt or 0.0), 2)
            ag.updated_at = utcnow()
            db.add(
                AgentCommissionLog(
                    agent_id=ag.id,
                    kind="withdraw_refund",
                    wallet="commission",
                    amount_usdt=round(float(wd.amount_usdt or 0.0), 2),
                    balance_after_usdt=ag.commission_balance_usdt,
                    note=f"提现申请被驳回，退回佣金余额（{body.admin_note.strip() or '无备注'}）",
                )
            )
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action=f"WITHDRAWAL_{body.action.upper()}",
        target_type="withdrawal",
        target_id=wd.id,
        target_label=f"{wd.agent_code} {wd.amount_usdt:.2f} USDT",
        details={"tx_hash": wd.tx_hash, "note": wd.admin_note},
    )
    await db.commit()
    return {"ok": True, "status": wd.status}


@router.get("/admin/system-health")
async def admin_system_health(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    """Real-time server CPU/RAM/disk telemetry, global online TG accounts, Top-10 resource tenants & expiring soon list."""
    await clear_tenant_context(db)
    host = read_host_resource_snapshot()
    gw = proxy_gateway.get_stats()

    # Live in-memory connected TG accounts grouped by tenant_id
    live_by_tenant: dict[str, int] = {}
    for tid, _aid in list(telegram_pool._clients.keys()):
        live_by_tenant[tid] = live_by_tenant.get(tid, 0) + 1
    total_live_tg = sum(live_by_tenant.values())

    run_task_rows = (
        await db.execute(
            select(Task.tenant_id, func.count(Task.id))
            .where(Task.status == "running")
            .group_by(Task.tenant_id)
        )
    ).all()
    run_tasks_by_tenant = {str(tid): int(c) for tid, c in run_task_rows}
    total_run_tasks = sum(run_tasks_by_tenant.values())

    acc_rows = (
        await db.execute(select(Account.tenant_id, func.count(Account.id)).group_by(Account.tenant_id))
    ).all()
    acc_by_tenant = {str(tid): int(c) for tid, c in acc_rows}

    tenants = (await db.scalars(select(Tenant))).all()
    subs = {s.tenant_id: s for s in (await db.scalars(select(Subscription))).all()}
    plans = {p.code: p for p in (await db.scalars(select(Plan))).all()}
    ag_map = {a.id: a.code for a in (await db.scalars(select(AgentProfile))).all()}

    top_tenants = []
    expiring_soon = []
    for t in tenants:
        sub = subs.get(t.id)
        plan = plans.get(sub.plan_code) if sub else None
        exp = get_subscription_expiry_state(sub)
        live_c = live_by_tenant.get(t.id, 0)
        run_c = run_tasks_by_tenant.get(t.id, 0)
        tot_a = acc_by_tenant.get(t.id, 0)
        top_tenants.append(
            {
                "tenant_id": t.id,
                "tenant_name": t.name,
                "status": t.status,
                "plan_code": sub.plan_code if sub else "free",
                "plan_name": plan.name if plan else "体验版",
                "live_accounts": live_c,
                "total_accounts": tot_a,
                "running_tasks": run_c,
                "agent_code": ag_map.get(t.referred_by_agent_id or "", ""),
            }
        )
        if exp["days_left"] <= 7:
            expiring_soon.append(
                {
                    "tenant_id": t.id,
                    "tenant_name": t.name,
                    "plan_code": sub.plan_code if sub else "free",
                    "plan_name": plan.name if plan else "体验版",
                    "days_left": exp["days_left"],
                    "expired": exp["expired"],
                    "current_period_end": exp["period_end"],
                    "agent_code": ag_map.get(t.referred_by_agent_id or "", ""),
                }
            )

    top_tenants.sort(key=lambda x: (-x["live_accounts"], -x["running_tasks"], -x["total_accounts"]))
    expiring_soon.sort(key=lambda x: x["days_left"])

    return {
        "host": host,
        "runtime": {
            "live_tg_accounts": total_live_tg,
            "running_tasks": total_run_tasks,
            "active_proxy_routes": int(gw.get("active_routes") or 0),
            "proxy_gateway_running": bool(gw.get("running", False)),
            "tenants_total": len(tenants),
        },
        "top_tenants": top_tenants[:10],
        "expiring_soon": expiring_soon[:20],
    }


@router.post("/admin/expiry-sweep")
async def admin_trigger_expiry_sweep(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    res = await run_expiry_sweep_once()
    await clear_tenant_context(db)
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="EXPIRY_SWEEP_MANUAL",
        target_type="platform",
        target_id="expiry_sweep",
        target_label=f"暂停 {res['paused_tasks']} 任务 / 下线 {res['disconnected_accounts']} 号",
    )
    await db.commit()
    return {"ok": True, **res}


@router.get("/admin/announcements")
async def admin_list_announcements(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    rows = (
        await db.scalars(select(SystemAnnouncement).order_by(SystemAnnouncement.created_at.desc()).limit(50))
    ).all()
    return {
        "items": [
            {
                "id": a.id,
                "title": a.title,
                "content": a.content,
                "level": a.level,
                "display_mode": a.display_mode,
                "is_active": bool(a.is_active),
                "created_by": a.created_by,
                "created_at": a.created_at.isoformat() if a.created_at else "",
            }
            for a in rows
        ]
    }


@router.post("/admin/announcements", status_code=status.HTTP_201_CREATED)
async def admin_create_announcement(
    body: AdminAnnouncementRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    ann = SystemAnnouncement(
        title=body.title.strip(),
        content=body.content.strip(),
        level=body.level,
        display_mode=body.display_mode,
        is_active=bool(body.is_active),
        created_by=ctx.email,
    )
    db.add(ann)
    await db.flush()
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="ANNOUNCEMENT_CREATED",
        target_type="announcement",
        target_id=ann.id,
        target_label=ann.title,
    )
    await db.commit()
    return {"ok": True, "id": ann.id}


@router.patch("/admin/announcements/{ann_id}")
async def admin_toggle_announcement(
    ann_id: str,
    body: dict[str, Any],
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    ann = await db.get(SystemAnnouncement, ann_id)
    if ann is None:
        raise HTTPException(status_code=404, detail="公告不存在")
    if "is_active" in body:
        ann.is_active = bool(body["is_active"])
    if "title" in body and str(body["title"]).strip():
        ann.title = str(body["title"]).strip()[:160]
    if "content" in body:
        ann.content = str(body["content"]).strip()[:2000]
    if "level" in body and body["level"] in {"info", "warn", "danger"}:
        ann.level = body["level"]
    if "display_mode" in body and body["display_mode"] in {"banner", "popup"}:
        ann.display_mode = body["display_mode"]
    ann.updated_at = utcnow()
    await db.commit()
    return {"ok": True}


@router.delete("/admin/announcements/{ann_id}")
async def admin_delete_announcement(
    ann_id: str,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    ann = await db.get(SystemAnnouncement, ann_id)
    if ann is None:
        raise HTTPException(status_code=404, detail="公告不存在")
    await db.delete(ann)
    await db.commit()
    return {"ok": True}


@router.get("/admin/operations-settings")
async def admin_get_operations_settings(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    return await load_operations_settings(db)


@router.put("/admin/operations-settings")
async def admin_update_operations_settings(
    body: AdminOperationsSettingsRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    cur = await load_operations_settings(db)
    for k, v in body.model_dump(exclude_none=True).items():
        if k == "backup_domains":
            cur[k] = [str(x).strip() for x in v if str(x).strip()]
        else:
            cur[k] = v
    row = await db.get(PlatformSetting, "operations")
    if row is None:
        db.add(PlatformSetting(key="operations", value=cur))
    else:
        row.value = cur
        row.updated_at = utcnow()
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="OPERATIONS_SETTINGS_UPDATED",
        target_type="platform_setting",
        target_id="operations",
        target_label="平台运营与客服/备用域名配置",
        details=cur,
    )
    await db.commit()
    return {"ok": True, **cur}

# =============================================================================
# PART D: SYSTEM BUILT-IN AI CONFIG (PLATFORM-MANAGED, QUOTA-BILLED)
# =============================================================================
class AdminSystemAiConfigRequest(BaseModel):
    enabled: bool = False
    display_name: str = Field(default="星核云内置 AI", max_length=80)
    provider: str = Field(default="deepseek", max_length=40)
    base_url: str = Field(default="", max_length=255)
    model: str = Field(default="", max_length=120)
    api_key: str | None = None
    clear_api_key: bool = False
    allowed_plans: list[str] = Field(default_factory=list)


@router.get("/admin/ai/config")
async def admin_get_system_ai_config(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    await ensure_default_plans(db)
    cfg = await load_system_ai_config(db, include_secret=False)
    subs = (await db.scalars(select(Subscription))).all()
    plans = (await db.scalars(select(Plan).order_by(Plan.price_cents.asc()))).all()
    total_month_tokens = sum(effective_sub_ai_tokens_used(s) for s in subs)
    active_billed_tenants = sum(1 for s in subs if effective_sub_ai_tokens_used(s) > 0)
    return {
        "config": cfg,
        "providers": {k: {"base_url": v[0], "model": v[1]} for k, v in PROVIDER_DEFAULTS.items()},
        "plans": [{"code": p.code, "name": p.name, "monthly_ai_tokens": p.monthly_ai_tokens} for p in plans],
        "stats": {
            "usage_month": current_ai_month(),
            "total_month_tokens": total_month_tokens,
            "active_billed_tenants": active_billed_tenants,
        },
    }


@router.put("/admin/ai/config")
async def admin_update_system_ai_config(
    body: AdminSystemAiConfigRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    cfg = await save_system_ai_config(
        db,
        enabled=body.enabled,
        display_name=body.display_name,
        provider=body.provider,
        base_url=body.base_url,
        model=body.model,
        api_key=body.api_key,
        clear_api_key=body.clear_api_key,
        allowed_plans=body.allowed_plans,
    )
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="SYSTEM_AI_CONFIG_UPDATED",
        target_type="platform_setting",
        target_id="system_ai_config",
        target_label=cfg["display_name"],
        details={
            "enabled": cfg["enabled"],
            "provider": cfg["provider"],
            "model": cfg["model"],
            "allowed_plans": cfg["allowed_plans"],
            "has_api_key": cfg["has_api_key"],
        },
    )
    await db.commit()
    return {
        "ok": True,
        "config": cfg,
        "providers": {k: {"base_url": v[0], "model": v[1]} for k, v in PROVIDER_DEFAULTS.items()},
    }


# PART E: PLATFORM SYSTEM GROUP CATALOG
# =============================================================================
_SYS_GROUP_VALID_POLICY_KEYS: set[str] = {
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
_SYS_GROUP_VALID_POLICY_ACTIONS: set[str] = {"warn", "exclude", "cooldown", "fallback"}


def _sys_clean_tags(tags: list[str] | None) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for raw in tags or []:
        t = str(raw or "").strip()[:80]
        if not t or t in seen:
            continue
        seen.add(t)
        out.append(t)
    return out[:50]


def _sys_is_policy_active(p: dict[str, Any]) -> bool:
    if not isinstance(p, dict):
        return False
    if p.get("enabled") is False:
        return False
    exp = str(p.get("expires_at") or "").strip()
    if exp:
        try:
            dt = datetime.fromisoformat(exp.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            if dt < utcnow():
                return False
        except Exception:
            pass
    return True


def _sys_normalize_policy(raw: dict[str, Any]) -> dict[str, Any]:
    import uuid as _uuid

    rk = str(raw.get("rule_key") or "other").strip()
    if rk not in _SYS_GROUP_VALID_POLICY_KEYS:
        rk = "other"
    act = str(raw.get("action") or "warn").strip()
    if act not in _SYS_GROUP_VALID_POLICY_ACTIONS:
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


def _fmt_sys_group(g: TgResource) -> dict[str, Any]:
    policies = [p for p in (g.manual_policies or []) if isinstance(p, dict)]
    active_count = sum(1 for p in policies if _sys_is_policy_active(p))
    return {
        "id": g.id,
        "title": g.title,
        "link": g.link,
        "kind": g.kind or "group",
        "language": g.language or "",
        "member_count": int(g.member_count or 0),
        "permission": g.permission or "待核验",
        "list_type": g.list_type or "系统群库",
        "note": g.note or "",
        "tags": list(g.tags or []),
        "manual_policies": policies,
        "active_policy_count": active_count,
        "ai_profile": g.ai_profile if isinstance(g.ai_profile, dict) else {},
        "created_at": g.created_at.isoformat() if g.created_at else "",
        "source": "system",
        "is_system": True,
    }


async def _load_sys_group_catalog_config(db: AsyncSession) -> dict[str, Any]:
    setting = await db.get(PlatformSetting, "system_group_catalog")
    raw = dict(setting.value) if (setting and isinstance(setting.value, dict)) else {}
    enabled = bool(raw.get("enabled", True)) if setting else False
    allowed_plans = [str(p).strip().lower() for p in (raw.get("allowed_plans") or []) if str(p).strip()]
    try:
        free_limit = max(0, int(raw.get("free_limit") or 0))
    except Exception:
        free_limit = 0
    return {
        "enabled": enabled,
        "allowed_plans": allowed_plans,
        "free_limit": free_limit,
    }


def _split_import_tags(raw: str) -> list[str]:
    if not raw:
        return []
    return _sys_clean_tags([p.strip() for p in re.split(r"[|,，;；]", raw) if p.strip()])


def _parse_sys_group_kind(raw: str, fallback: str = "group") -> str:
    s = (raw or "").strip().lower()
    if s in {"channel", "频道", "ch"}:
        return "channel"
    if s in {"other", "其他"}:
        return "other"
    if s in {"group", "群组", "群", "supergroup"}:
        return "group"
    return fallback if fallback in {"group", "channel", "other"} else "group"


class AdminSystemGroupCatalogSettingRequest(BaseModel):
    enabled: bool


class AdminSystemGroupCatalogConfigRequest(BaseModel):
    enabled: bool = True
    allowed_plans: list[str] = Field(default_factory=list)
    free_limit: int = Field(default=0, ge=0, le=100000)


class AdminSystemGroupCreateRequest(BaseModel):
    link: str = Field(min_length=2, max_length=255)
    title: str = Field(default="", max_length=190)
    kind: str = Field(default="group", max_length=24)
    language: str = Field(default="", max_length=32)
    member_count: int = Field(default=0, ge=0)
    permission: str = Field(default="待核验", max_length=32)
    list_type: str = Field(default="系统群库", max_length=64)
    note: str = Field(default="", max_length=1000)
    tags: list[str] = Field(default_factory=list)


class AdminSystemGroupUpdateRequest(BaseModel):
    link: str | None = Field(default=None, max_length=255)
    title: str | None = Field(default=None, max_length=190)
    kind: str | None = Field(default=None, max_length=24)
    language: str | None = Field(default=None, max_length=32)
    member_count: int | None = Field(default=None, ge=0)
    permission: str | None = Field(default=None, max_length=32)
    list_type: str | None = Field(default=None, max_length=64)
    note: str | None = Field(default=None, max_length=1000)
    tags: list[str] | None = None


class AdminSystemGroupImportRequest(BaseModel):
    raw_text: str = Field(default="", max_length=2_000_000)
    is_csv: bool | None = None
    default_tags: list[str] = Field(default_factory=list)
    default_kind: str = Field(default="group", max_length=24)
    default_language: str = Field(default="", max_length=32)
    default_permission: str = Field(default="待核验", max_length=32)
    default_list_type: str = Field(default="系统群库", max_length=64)
    update_existing: bool = False


class AdminSystemGroupPublishRequest(BaseModel):
    group_ids: list[str] = Field(min_length=1, max_length=500)
    extra_tags: list[str] = Field(default_factory=list)
    update_existing: bool = False


class AdminSystemGroupBulkIdsRequest(BaseModel):
    group_ids: list[str] = Field(min_length=1, max_length=500)


class AdminSystemGroupBulkTagsRequest(BaseModel):
    group_ids: list[str] = Field(min_length=1, max_length=500)
    tags: list[str] = Field(min_length=1, max_length=50)
    mode: str = Field(default="add", pattern="^(add|remove)$")


class AdminSystemGroupPolicyUpsertRequest(BaseModel):
    id: str | None = None
    rule_key: str = Field(default="other", max_length=64)
    action: str = Field(default="warn", max_length=24)
    params: dict[str, Any] = Field(default_factory=dict)
    note: str = Field(default="", max_length=400)
    expires_at: str | None = None
    enabled: bool = True


class AdminSystemGroupBulkCollectRequest(BaseModel):
    group_ids: list[str] = Field(min_length=1, max_length=100)
    max_messages: int = Field(default=60, ge=5, le=200)


@router.get("/admin/system-groups")
async def admin_list_system_groups(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
    q: str = "",
    kind: str = "",
    exclude_channels: bool = Query(default=False),
    permission: str = "",
    tags: str = "",
    untagged: bool = Query(default=False),
    has_policies: bool = Query(default=False),
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> dict:
    await clear_tenant_context(db)
    await ensure_default_plans(db)
    cfg = await _load_sys_group_catalog_config(db)
    plans = (await db.scalars(select(Plan).order_by(Plan.price_cents.asc()))).all()

    all_summary_rows = list(
        (
            await db.execute(
                select(TgResource.id, TgResource.kind, TgResource.tags, TgResource.manual_policies).where(
                    TgResource.tenant_id.is_(None)
                )
            )
        ).all()
    )
    groups_count = sum(1 for r in all_summary_rows if (r[1] or "group") != "channel")
    channels_count = sum(1 for r in all_summary_rows if (r[1] or "group") == "channel")

    def _match_kind(r_kind: str | None) -> bool:
        rk = (r_kind or "group").strip().lower()
        if exclude_channels or kind == "groups_only":
            return rk != "channel"
        if kind and kind in {"group", "channel", "other"}:
            return rk == kind
        return True

    summary_rows = [r for r in all_summary_rows if _match_kind(r[1])]
    all_total = len(summary_rows)
    tag_counter: dict[str, int] = {}
    untagged_count = 0
    with_policies_count = 0
    selected_tags = {t.strip() for t in (tags or "").split(",") if t.strip()}
    need_id_filter = bool(selected_tags or untagged or has_policies)
    matched_ids: list[str] = []

    for rid, _r_kind, r_tags, r_policies in summary_rows:
        t_list = [str(x).strip() for x in (r_tags or []) if str(x).strip()]
        p_list = [p for p in (r_policies or []) if isinstance(p, dict)]
        active_pol = sum(1 for p in p_list if _sys_is_policy_active(p))
        if not t_list:
            untagged_count += 1
        for tn in set(t_list):
            tag_counter[tn] = tag_counter.get(tn, 0) + 1
        if active_pol > 0:
            with_policies_count += 1

        if need_id_filter:
            if has_policies and active_pol <= 0:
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

    tag_counts = [
        {
            "id": f"sys:{tn}",
            "name": tn,
            "color": "#0F6CBD",
            "sort_order": idx,
            "is_system": False,
            "note": "",
            "count": cnt,
        }
        for idx, (tn, cnt) in enumerate(sorted(tag_counter.items(), key=lambda kv: (-kv[1], kv[0])))
    ]

    plans_out = [{"code": p.code, "name": p.name} for p in plans]
    if need_id_filter and not matched_ids:
        return {
            "enabled": cfg["enabled"],
            "config": cfg,
            "plans": plans_out,
            "total": 0,
            "all_total": all_total,
            "groups_count": groups_count,
            "channels_count": channels_count,
            "untagged_count": untagged_count,
            "with_policies_count": with_policies_count,
            "tag_counts": tag_counts,
            "items": [],
        }

    base = select(TgResource).where(TgResource.tenant_id.is_(None))
    if need_id_filter:
        base = base.where(TgResource.id.in_(matched_ids))
    if exclude_channels or kind == "groups_only":
        base = base.where(TgResource.kind != "channel")
    elif kind and kind not in {"all", ""}:
        base = base.where(TgResource.kind == kind)
    if permission and permission not in {"all", ""}:
        base = base.where(TgResource.permission == permission)
    if q.strip():
        pat = f"%{q.strip()}%"
        base = base.where(TgResource.title.ilike(pat) | TgResource.link.ilike(pat) | TgResource.note.ilike(pat))

    total = int((await db.scalar(select(func.count()).select_from(base.subquery()))) or 0)
    rows = (
        await db.scalars(
            base.order_by(TgResource.member_count.desc(), TgResource.created_at.desc()).offset(offset).limit(limit)
        )
    ).all()
    return {
        "enabled": cfg["enabled"],
        "config": cfg,
        "plans": plans_out,
        "total": total,
        "all_total": all_total,
        "groups_count": groups_count,
        "channels_count": channels_count,
        "untagged_count": untagged_count,
        "with_policies_count": with_policies_count,
        "tag_counts": tag_counts,
        "items": [_fmt_sys_group(r) for r in rows],
    }


@router.post("/admin/system-groups/bulk-collect-links")
async def admin_bulk_collect_system_channel_links(
    body: AdminSystemGroupBulkCollectRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    import asyncio as _asyncio
    from saas.runtime.tg_links import canonicalize_tg_group_link, normalize_tg_group_key

    await clear_tenant_context(db)
    pair = telegram_pool.get_any_tenant_client(ctx.tenant_id)
    if not pair:
        raise HTTPException(
            status_code=400,
            detail="请先在超管工作空间的「账号库」将至少 1 个 Telegram 账号真实上线后再采集频道群链接",
        )
    _, client = pair
    rows = (
        await db.scalars(
            select(TgResource).where(TgResource.tenant_id.is_(None), TgResource.id.in_(body.group_ids))
        )
    ).all()
    if not rows:
        return {"ok": True, "ok_count": 0, "failed_count": 0, "found_total": 0, "created_total": 0, "results": []}

    tme_re = re.compile(r"(?:https?://)?(?:t\.me|telegram\.me)/([A-Za-z0-9_+/\-]{4,64})", re.IGNORECASE)
    at_re = re.compile(r"(?<![A-Za-z0-9_])@([A-Za-z][A-Za-z0-9_]{4,31})")

    existing_links = (await db.scalars(select(TgResource.link).where(TgResource.tenant_id.is_(None)))).all()
    existing_keys = {nk for x in existing_links if (nk := normalize_tg_group_key(x))}

    ok_count = 0
    failed_count = 0
    found_total = 0
    created_total = 0
    results: list[dict[str, Any]] = []
    limit_msgs = max(5, min(int(body.max_messages or 60), 200))

    for grp in rows:
        try:
            entity = await _asyncio.wait_for(client.get_entity(grp.link), timeout=15)
            msgs = await _asyncio.wait_for(client.get_messages(entity, limit=limit_msgs), timeout=20)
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
            created_one = 0
            for raw_link in sorted(candidates):
                canon = canonicalize_tg_group_link(raw_link)
                nk = normalize_tg_group_key(canon)
                if not nk or nk in existing_keys:
                    continue
                existing_keys.add(nk)
                slug = canon.rsplit("/", 1)[-1]
                db.add(
                    TgResource(
                        tenant_id=None,
                        title=slug[:190],
                        link=canon[:250],
                        kind="group",
                        member_count=0,
                        permission="待核验",
                        list_type="系统群库",
                        note=f"采集自系统种子频道：{grp.title[:60]}",
                        tags=["From Channels"],
                        manual_policies=[],
                        ai_profile={},
                    )
                )
                created_one += 1
            ok_count += 1
            found_total += len(candidates)
            created_total += created_one
            results.append({"id": grp.id, "title": grp.title, "ok": True, "found": len(candidates), "created": created_one})
        except Exception as exc:
            failed_count += 1
            results.append({"id": grp.id, "title": grp.title, "ok": False, "error": str(exc)})

    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="SYSTEM_GROUP_COLLECTED_FROM_CHANNELS",
        target_type="tg_resource",
        target_label="系统种子频道批量采群",
        details={"ok_count": ok_count, "failed_count": failed_count, "found_total": found_total, "created_total": created_total},
    )
    await db.commit()
    return {
        "ok": True,
        "ok_count": ok_count,
        "failed_count": failed_count,
        "found_total": found_total,
        "created_total": created_total,
        "results": results,
    }


@router.put("/admin/system-groups/config")
async def admin_update_system_groups_config(
    body: AdminSystemGroupCatalogConfigRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    clean_plans: list[str] = []
    for p in body.allowed_plans or []:
        code = str(p or "").strip().lower()
        if code and code not in clean_plans:
            clean_plans.append(code)
    next_val = {
        "enabled": bool(body.enabled),
        "allowed_plans": clean_plans,
        "free_limit": max(0, int(body.free_limit or 0)),
    }
    setting = await db.get(PlatformSetting, "system_group_catalog")
    if setting is None:
        db.add(PlatformSetting(key="system_group_catalog", value=next_val))
    else:
        setting.value = next_val
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="SYSTEM_GROUP_CATALOG_CONFIG_UPDATED",
        target_type="platform_setting",
        target_id="system_group_catalog",
        target_label="系统群库开放策略",
        details=next_val,
    )
    await db.commit()
    return {"ok": True, "enabled": next_val["enabled"], "config": next_val}


@router.put("/admin/system-groups/enabled")
async def admin_set_system_groups_enabled(
    body: AdminSystemGroupCatalogSettingRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    setting = await db.get(PlatformSetting, "system_group_catalog")
    existing = dict(setting.value) if (setting and isinstance(setting.value, dict)) else {}
    existing["enabled"] = bool(body.enabled)
    if setting is None:
        db.add(PlatformSetting(key="system_group_catalog", value=existing))
    else:
        setting.value = existing
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="SYSTEM_GROUP_CATALOG_TOGGLED",
        target_type="platform_setting",
        target_id="system_group_catalog",
        target_label="系统群库",
        details={"enabled": body.enabled},
    )
    await db.commit()
    return {"ok": True, "enabled": body.enabled}


@router.post("/admin/system-groups", status_code=status.HTTP_201_CREATED)
async def admin_create_system_group(
    body: AdminSystemGroupCreateRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    from saas.runtime.tg_links import canonicalize_tg_group_link, normalize_tg_group_key

    link = canonicalize_tg_group_link(body.link.strip()) or body.link.strip()
    key = normalize_tg_group_key(link)
    rows = (await db.scalars(select(TgResource).where(TgResource.tenant_id.is_(None)))).all()
    if key and any(normalize_tg_group_key(r.link) == key for r in rows):
        raise HTTPException(status_code=409, detail="系统群库已存在此链接")
    rec = TgResource(
        tenant_id=None,
        title=(body.title.strip() or link)[:190],
        link=link[:255],
        kind=_parse_sys_group_kind(body.kind),
        language=(body.language or "").strip()[:32],
        member_count=int(body.member_count or 0),
        permission=(body.permission or "待核验").strip()[:32],
        list_type=(body.list_type or "系统群库").strip()[:64],
        note=(body.note or "").strip()[:1000],
        tags=_sys_clean_tags(body.tags),
        manual_policies=[],
        ai_profile={},
    )
    db.add(rec)
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="SYSTEM_GROUP_CREATED",
        target_type="tg_resource",
        target_label=rec.title,
        details={"link": rec.link},
    )
    await db.commit()
    return {"ok": True, "id": rec.id, "item": _fmt_sys_group(rec)}


@router.patch("/admin/system-groups/{group_id}")
async def admin_update_system_group(
    group_id: str,
    body: AdminSystemGroupUpdateRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    rec = await db.scalar(select(TgResource).where(TgResource.id == group_id, TgResource.tenant_id.is_(None)))
    if rec is None:
        raise HTTPException(status_code=404, detail="系统群库条目不存在")
    from saas.runtime.tg_links import canonicalize_tg_group_link, normalize_tg_group_key

    if body.link is not None and body.link.strip():
        new_link = (canonicalize_tg_group_link(body.link.strip()) or body.link.strip())[:255]
        new_key = normalize_tg_group_key(new_link)
        if new_key:
            others = (
                await db.scalars(
                    select(TgResource).where(TgResource.tenant_id.is_(None), TgResource.id != rec.id)
                )
            ).all()
            if any(normalize_tg_group_key(r.link) == new_key for r in others):
                raise HTTPException(status_code=409, detail="系统群库已存在相同链接")
        rec.link = new_link
    if body.title is not None and body.title.strip():
        rec.title = body.title.strip()[:190]
    if body.kind is not None:
        rec.kind = _parse_sys_group_kind(body.kind, rec.kind or "group")
    if body.language is not None:
        rec.language = body.language.strip()[:32]
    if body.member_count is not None:
        rec.member_count = max(0, int(body.member_count))
    if body.permission is not None and body.permission.strip():
        rec.permission = body.permission.strip()[:32]
    if body.list_type is not None and body.list_type.strip():
        rec.list_type = body.list_type.strip()[:64]
    if body.note is not None:
        rec.note = body.note.strip()[:1000]
    if body.tags is not None:
        rec.tags = _sys_clean_tags(body.tags)
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="SYSTEM_GROUP_UPDATED",
        target_type="tg_resource",
        target_id=rec.id,
        target_label=rec.title,
    )
    await db.commit()
    return {"ok": True, "item": _fmt_sys_group(rec)}


@router.delete("/admin/system-groups/{group_id}")
async def admin_delete_system_group(
    group_id: str,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    rec = await db.scalar(select(TgResource).where(TgResource.id == group_id, TgResource.tenant_id.is_(None)))
    if rec is None:
        raise HTTPException(status_code=404, detail="系统群库条目不存在")
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="SYSTEM_GROUP_DELETED",
        target_type="tg_resource",
        target_id=rec.id,
        target_label=rec.title,
    )
    await db.delete(rec)
    await db.commit()
    return {"ok": True}


@router.post("/admin/system-groups/import")
async def admin_import_system_groups(
    body: AdminSystemGroupImportRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    import csv as _csv
    import io as _io
    from saas.runtime.tg_links import canonicalize_tg_group_link, normalize_tg_group_key

    await clear_tenant_context(db)
    raw_text = (body.raw_text or "").lstrip("\ufeff").strip()
    if not raw_text:
        raise HTTPException(status_code=400, detail="请先粘贴链接或上传 CSV/TXT 内容")

    default_tags = _sys_clean_tags(body.default_tags)
    default_kind = _parse_sys_group_kind(body.default_kind)
    default_lang = (body.default_language or "").strip()[:32]
    default_perm = (body.default_permission or "待核验").strip()[:32]
    default_list = (body.default_list_type or "系统群库").strip()[:64]

    header_aliases: dict[str, str] = {
        "link": "link",
        "url": "link",
        "group": "link",
        "链接": "link",
        "群链接": "link",
        "title": "title",
        "name": "title",
        "名称": "title",
        "群名": "title",
        "群名称": "title",
        "kind": "kind",
        "type": "kind",
        "类型": "kind",
        "language": "language",
        "lang": "language",
        "语言": "language",
        "member_count": "member_count",
        "members": "member_count",
        "成员数": "member_count",
        "人数": "member_count",
        "permission": "permission",
        "发言权限": "permission",
        "权限": "permission",
        "list_type": "list_type",
        "source": "list_type",
        "来源": "list_type",
        "note": "note",
        "remark": "note",
        "备注": "note",
        "tags": "tags",
        "tag": "tags",
        "标签": "tags",
    }

    lines = [ln for ln in raw_text.splitlines() if ln.strip() and not ln.strip().startswith("#")]
    if not lines:
        return {"ok": True, "created": 0, "updated": 0, "skipped": 0, "invalid": 0}

    first_row_cols = next(_csv.reader(_io.StringIO(lines[0])), [])
    first_row_matched = any(c.strip().lower() in header_aliases or c.strip() in header_aliases for c in first_row_cols)
    use_csv = body.is_csv if body.is_csv is not None else (first_row_matched or ("," in lines[0] and len(first_row_cols) >= 2))

    parsed_entries: list[dict[str, Any]] = []
    invalid = 0

    if use_csv:
        reader = _csv.reader(_io.StringIO("\n".join(lines)))
        rows = list(reader)
        if not rows:
            return {"ok": True, "created": 0, "updated": 0, "skipped": 0, "invalid": 0}
        head = rows[0]
        col_map: dict[int, str] = {}
        for idx, col in enumerate(head):
            key_l = col.strip().lower()
            mapped = header_aliases.get(key_l) or header_aliases.get(col.strip())
            if mapped:
                col_map[idx] = mapped
        has_header = "link" in col_map.values()
        data_rows = rows[1:] if has_header else rows
        if not has_header:
            col_map = {0: "link", 1: "title", 2: "tags", 3: "note"}
        for r in data_rows:
            if not any(c.strip() for c in r):
                continue
            item: dict[str, Any] = {}
            for idx, field_name in col_map.items():
                if idx < len(r):
                    item[field_name] = r[idx].strip()
            raw_link = str(item.get("link") or "").strip()
            if not raw_link:
                invalid += 1
                continue
            parsed_entries.append(item)
    else:
        for ln in lines:
            if "#" in ln:
                ln = ln.split("#", 1)[0].strip()
            if not ln:
                continue
            parts = [p.strip() for p in re.split(r"[,，]+", ln) if p.strip()]
            for p in parts:
                parsed_entries.append({"link": p})

    _valid_link_re = re.compile(
        r"^(?:(?:https?://)?(?:www\.)?(?:t\.me|telegram\.me|telegram\.dog)/\S+|@[A-Za-z0-9_]{4,64}|\+[A-Za-z0-9_-]{4,64}|tg://chat/-?\d+|[A-Za-z0-9_]{4,64})$",
        re.IGNORECASE,
    )

    existing_rows = (await db.scalars(select(TgResource).where(TgResource.tenant_id.is_(None)))).all()
    by_key: dict[str, TgResource] = {}
    for r in existing_rows:
        nk = normalize_tg_group_key(r.link)
        if nk and nk not in by_key:
            by_key[nk] = r

    created = 0
    updated = 0
    skipped = 0
    seen_batch: set[str] = set()

    for entry in parsed_entries:
        raw_link = str(entry.get("link") or "").strip()
        if not _valid_link_re.fullmatch(raw_link):
            invalid += 1
            continue
        canon = canonicalize_tg_group_link(raw_link)
        nk = normalize_tg_group_key(canon or raw_link)
        if not canon or not nk:
            invalid += 1
            continue
        if nk in seen_batch:
            skipped += 1
            continue
        seen_batch.add(nk)

        title = str(entry.get("title") or "").strip()[:190]
        kind = _parse_sys_group_kind(str(entry.get("kind") or ""), default_kind)
        lang = str(entry.get("language") or default_lang).strip()[:32]
        perm = str(entry.get("permission") or default_perm).strip()[:32]
        ltype = str(entry.get("list_type") or default_list).strip()[:64]
        note = str(entry.get("note") or "").strip()[:1000]
        mem_raw = str(entry.get("member_count") or "").strip()
        mem_cnt = 0
        if mem_raw:
            try:
                mem_cnt = max(0, int(float(mem_raw.replace(",", ""))))
            except Exception:
                mem_cnt = 0
        tags = _sys_clean_tags(default_tags + _split_import_tags(str(entry.get("tags") or "")))

        existing = by_key.get(nk)
        if existing is not None:
            if not body.update_existing:
                skipped += 1
                continue
            changed = False
            if title and (not existing.title or existing.title == existing.link):
                existing.title = title
                changed = True
            if tags:
                merged_tags = _sys_clean_tags(list(existing.tags or []) + tags)
                if merged_tags != list(existing.tags or []):
                    existing.tags = merged_tags
                    changed = True
            if lang and not existing.language:
                existing.language = lang
                changed = True
            if mem_cnt > 0 and mem_cnt != int(existing.member_count or 0):
                existing.member_count = mem_cnt
                changed = True
            if note and not existing.note:
                existing.note = note
                changed = True
            if perm and perm != "待核验" and (not existing.permission or existing.permission == "待核验"):
                existing.permission = perm
                changed = True
            if changed:
                updated += 1
            else:
                skipped += 1
            continue

        rec = TgResource(
            tenant_id=None,
            title=(title or canon)[:190],
            link=canon[:255],
            kind=kind,
            language=lang,
            member_count=mem_cnt,
            permission=perm or "待核验",
            list_type=ltype or "系统群库",
            note=note,
            tags=tags,
            manual_policies=[],
            ai_profile={},
        )
        db.add(rec)
        by_key[nk] = rec
        created += 1

    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="SYSTEM_GROUP_IMPORTED",
        target_type="tg_resource",
        target_label="系统群库批量导入",
        details={"created": created, "updated": updated, "skipped": skipped, "invalid": invalid},
    )
    await db.commit()
    return {"ok": True, "created": created, "updated": updated, "skipped": skipped, "invalid": invalid}


@router.post("/admin/system-groups/publish-from-workspace")
async def admin_publish_workspace_groups_to_system(
    body: AdminSystemGroupPublishRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    import copy as _copy
    from saas.runtime.tg_links import canonicalize_tg_group_link, normalize_tg_group_key

    await clear_tenant_context(db)
    src_rows = (
        await db.scalars(
            select(TgResource).where(
                TgResource.tenant_id == ctx.tenant_id,
                TgResource.id.in_(body.group_ids),
            )
        )
    ).all()
    if not src_rows:
        return {"ok": True, "created": 0, "updated": 0, "skipped": 0}

    existing_rows = (await db.scalars(select(TgResource).where(TgResource.tenant_id.is_(None)))).all()
    by_key: dict[str, TgResource] = {}
    for r in existing_rows:
        nk = normalize_tg_group_key(r.link)
        if nk and nk not in by_key:
            by_key[nk] = r

    extra_tags = _sys_clean_tags(body.extra_tags)
    created = 0
    updated = 0
    skipped = 0

    for sg in src_rows:
        canon = canonicalize_tg_group_link(sg.link) or sg.link
        nk = normalize_tg_group_key(canon)
        if not nk:
            skipped += 1
            continue
        merged_tags = _sys_clean_tags(list(sg.tags or []) + extra_tags)
        existing = by_key.get(nk)
        if existing is not None:
            if not body.update_existing:
                skipped += 1
                continue
            existing.title = (sg.title or existing.title)[:190]
            existing.kind = sg.kind or existing.kind
            existing.language = sg.language or existing.language
            if int(sg.member_count or 0) > int(existing.member_count or 0):
                existing.member_count = int(sg.member_count or 0)
            if sg.permission and sg.permission != "待核验":
                existing.permission = sg.permission
            if sg.note:
                existing.note = sg.note
            existing.tags = _sys_clean_tags(list(existing.tags or []) + merged_tags)
            if sg.manual_policies:
                existing.manual_policies = _copy.deepcopy(sg.manual_policies)
            if isinstance(sg.ai_profile, dict) and sg.ai_profile:
                existing.ai_profile = _copy.deepcopy(sg.ai_profile)
            updated += 1
            continue

        rec = TgResource(
            tenant_id=None,
            title=(sg.title or canon)[:190],
            link=canon[:255],
            kind=sg.kind or "group",
            language=sg.language or "",
            member_count=int(sg.member_count or 0),
            permission=sg.permission or "待核验",
            list_type="系统群库",
            note=sg.note or "",
            tags=merged_tags,
            manual_policies=_copy.deepcopy(sg.manual_policies or []),
            ai_profile=_copy.deepcopy(sg.ai_profile if isinstance(sg.ai_profile, dict) else {}),
        )
        db.add(rec)
        by_key[nk] = rec
        created += 1

    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="SYSTEM_GROUP_PUBLISHED",
        target_type="tg_resource",
        target_label="发布工作空间群到系统群库",
        details={"created": created, "updated": updated, "skipped": skipped},
    )
    await db.commit()
    return {"ok": True, "created": created, "updated": updated, "skipped": skipped}


@router.post("/admin/system-groups/{group_id}/policies")
async def admin_upsert_system_group_policy(
    group_id: str,
    body: AdminSystemGroupPolicyUpsertRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    grp = await db.scalar(select(TgResource).where(TgResource.id == group_id, TgResource.tenant_id.is_(None)))
    if grp is None:
        raise HTTPException(status_code=404, detail="系统群库条目不存在")
    item = _sys_normalize_policy(body.model_dump())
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
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="SYSTEM_GROUP_POLICY_SAVED",
        target_type="tg_resource",
        target_id=grp.id,
        target_label=grp.title,
        details={"rule_key": item["rule_key"], "action": item["action"]},
    )
    await db.commit()
    return _fmt_sys_group(grp)


@router.delete("/admin/system-groups/{group_id}/policies/{policy_id}")
async def admin_delete_system_group_policy(
    group_id: str,
    policy_id: str,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    grp = await db.scalar(select(TgResource).where(TgResource.id == group_id, TgResource.tenant_id.is_(None)))
    if grp is None:
        raise HTTPException(status_code=404, detail="系统群库条目不存在")
    grp.manual_policies = [
        p for p in (grp.manual_policies or []) if isinstance(p, dict) and str(p.get("id") or "") != policy_id
    ]
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="SYSTEM_GROUP_POLICY_DELETED",
        target_type="tg_resource",
        target_id=grp.id,
        target_label=grp.title,
        details={"policy_id": policy_id},
    )
    await db.commit()
    return _fmt_sys_group(grp)


@router.post("/admin/system-groups/{group_id}/refresh")
async def admin_refresh_system_group(
    group_id: str,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    grp = await db.scalar(select(TgResource).where(TgResource.id == group_id, TgResource.tenant_id.is_(None)))
    if grp is None:
        raise HTTPException(status_code=404, detail="系统群库条目不存在")
    try:
        return await telegram_pool.refresh_group_real(db, ctx.tenant_id, grp)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/admin/system-groups/bulk-refresh")
async def admin_bulk_refresh_system_groups(
    body: AdminSystemGroupBulkIdsRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    rows = (
        await db.scalars(
            select(TgResource).where(TgResource.tenant_id.is_(None), TgResource.id.in_(body.group_ids))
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


@router.post("/admin/system-groups/bulk-tags")
async def admin_bulk_update_system_group_tags(
    body: AdminSystemGroupBulkTagsRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    clean_tags = _sys_clean_tags(body.tags)
    if not clean_tags:
        raise HTTPException(status_code=400, detail="请至少选择或输入 1 个标签")
    rows = (
        await db.scalars(
            select(TgResource).where(TgResource.tenant_id.is_(None), TgResource.id.in_(body.group_ids))
        )
    ).all()
    remove_set = set(clean_tags)
    updated = 0
    for r in rows:
        cur = list(r.tags or [])
        nxt = _sys_clean_tags(cur + clean_tags) if body.mode == "add" else [t for t in cur if t not in remove_set]
        if nxt != cur:
            r.tags = nxt
            updated += 1
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="SYSTEM_GROUP_BULK_TAGS",
        target_type="tg_resource",
        target_label="系统群库批量标签",
        details={"mode": body.mode, "tags": clean_tags, "updated": updated},
    )
    await db.commit()
    return {"ok": True, "matched": len(rows), "updated": updated, "mode": body.mode, "tags": clean_tags}


@router.post("/admin/system-groups/bulk-delete")
async def admin_bulk_delete_system_groups(
    body: AdminSystemGroupBulkIdsRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    res = await db.execute(
        delete(TgResource).where(TgResource.tenant_id.is_(None), TgResource.id.in_(body.group_ids))
    )
    deleted = int(res.rowcount or 0)
    _record_audit(
        db,
        actor_user_id=ctx.user_id,
        actor_email=ctx.email,
        action="SYSTEM_GROUP_BULK_DELETED",
        target_type="tg_resource",
        target_label="系统群库批量删除",
        details={"deleted": deleted},
    )
    await db.commit()
    return {"ok": True, "deleted": deleted}


@router.post("/admin/system-groups/bulk-ai-tag")
async def admin_bulk_ai_tag_system_groups(
    body: AdminSystemGroupBulkIdsRequest,
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    import json as _json
    from saas.runtime.ai_engine import generate_tenant_reply

    await clear_tenant_context(db)
    rows = (
        await db.scalars(
            select(TgResource).where(TgResource.tenant_id.is_(None), TgResource.id.in_(body.group_ids[:40]))
        )
    ).all()
    if not rows:
        return {"ok": True, "tagged": 0, "tokens": 0, "results": []}

    existing_tags: set[str] = set()
    all_sys_tags = (await db.scalars(select(TgResource.tags).where(TgResource.tenant_id.is_(None)))).all()
    for t_arr in all_sys_tags:
        for tn in t_arr or []:
            s = str(tn or "").strip()
            if s:
                existing_tags.add(s)

    tag_choices = sorted(existing_tags)[:30] or [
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
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"AI 智能标签调用失败：{exc}")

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
    tagged = 0
    results: list[dict[str, Any]] = []
    for entry in parsed if isinstance(parsed, list) else []:
        if not isinstance(entry, dict):
            continue
        grp = by_id.get(str(entry.get("id") or ""))
        if grp is None:
            continue
        suggested = _sys_clean_tags(entry.get("tags") if isinstance(entry.get("tags"), list) else [])
        if not suggested:
            continue
        grp.tags = _sys_clean_tags(list(grp.tags or []) + suggested)
        prof = dict(grp.ai_profile or {}) if isinstance(grp.ai_profile, dict) else {}
        prof["suggested_tag"] = suggested[0]
        prof["reason"] = str(entry.get("reason") or "")[:200]
        prof["tagged_at"] = utcnow().isoformat()
        grp.ai_profile = prof
        tagged += 1
        results.append({"id": grp.id, "tags": suggested, "reason": prof["reason"]})

    await db.commit()
    return {"ok": True, "tagged": tagged, "tokens": int(tokens or 0), "results": results}


@router.post("/admin/ai/test")
async def admin_test_system_ai_config(
    ctx: Annotated[AuthContext, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await clear_tenant_context(db)
    try:
        return await test_system_ai_connection(db)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))
