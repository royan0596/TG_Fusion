from __future__ import annotations

import re
import secrets
from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from saas.commerce import (
    generate_order_no,
    get_subscription_expiry_state,
    load_operations_settings,
    resolve_tenant_support_contact,
    settle_agent_commission,
)
from saas.database import clear_tenant_context, get_db, set_tenant_context
from saas.deps import AuthContext, compute_effective_quotas, get_current_ctx
from saas.models import (
    AgentProfile,
    CommercialOrder,
    InviteCode,
    LicenseCard,
    Plan,
    PlatformSetting,
    RefreshToken,
    Subscription,
    SupportAccessGrant,
    SystemAnnouncement,
    Tenant,
    TenantMembership,
    User,
    utcnow,
)
from saas.runtime.ai_engine import effective_sub_ai_tokens_used
from saas.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    verify_password,
)
from saas.seed import ensure_default_plans, init_new_tenant_defaults

router = APIRouter(prefix="/api/saas/auth", tags=["auth"])


class RegisterRequest(BaseModel):
    email: str = Field(min_length=4, max_length=200)
    password: str = Field(min_length=8, max_length=128)
    workspace_name: str = Field(default="我的星核团队", min_length=1, max_length=120)
    display_name: str = Field(default="", max_length=120)
    invite_code: str = Field(default="", max_length=64)
    ref_code: str = Field(default="", max_length=48)
    seed_sample: bool = Field(default=True)


class LoginRequest(BaseModel):
    email: str = Field(min_length=4, max_length=200)
    password: str = Field(min_length=1, max_length=128)


class RefreshRequest(BaseModel):
    refresh_token: str


class SwitchTenantRequest(BaseModel):
    tenant_id: str = Field(min_length=8, max_length=64)


def _make_slug(name: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:32] or "workspace"
    return f"{base}-{secrets.token_hex(3)}"


async def _issue_session_payload(
    db: AsyncSession,
    user: User,
    tenant: Tenant,
    role: str,
) -> dict:
    access_token = create_access_token(user.id, tenant.id, role, user.email)
    refresh_token, jti, exp_ts = create_refresh_token(user.id, tenant.id)
    db.add(
        RefreshToken(
            jti=jti,
            user_id=user.id,
            tenant_id=tenant.id,
            expires_at=datetime.fromtimestamp(exp_ts, tz=timezone.utc),
        )
    )
    await db.commit()
    return {
        "access_token": access_token,
        "refresh_token": refresh_token,
        "token_type": "bearer",
        "user": {
            "id": user.id,
            "email": user.email,
            "display_name": user.display_name or user.email.split("@")[0],
            "is_superadmin": bool(user.is_superadmin),
        },
        "tenant": {"id": tenant.id, "name": tenant.name, "slug": tenant.slug, "role": role, "status": tenant.status},
    }


def _is_expired(dt: datetime | None) -> bool:
    if dt is None:
        return False
    cmp = dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)
    return cmp <= utcnow()


@router.get("/register-policy")
async def get_register_policy(db: Annotated[AsyncSession, Depends(get_db)]) -> dict:
    """Public policy fetched by the Login/Register screen to adapt UI dynamically."""
    await ensure_default_plans(db)
    reg = await db.get(PlatformSetting, "registration")
    ann = await db.get(PlatformSetting, "announcement")
    reg_v = (reg.value if reg else {}) or {}
    ann_v = (ann.value if ann else {}) or {}
    return {
        "mode": str(reg_v.get("mode") or "open"),  # open | invite_only | admin_only
        "default_plan_code": str(reg_v.get("default_plan_code") or "pro"),
        "trial_days": int(reg_v.get("trial_days") or 14),
        "announcement": {
            "enabled": bool(ann_v.get("enabled", False)),
            "text": str(ann_v.get("text") or ""),
            "tone": str(ann_v.get("tone") or "info"),
        },
    }


@router.post("/register", status_code=status.HTTP_201_CREATED)
async def register(
    body: RegisterRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    await ensure_default_plans(db)
    email = body.email.strip().lower()
    if "@" not in email or "." not in email.split("@")[-1]:
        raise HTTPException(status_code=400, detail="请输入有效的邮箱地址")

    exists = await db.scalar(select(User).where(User.email == email))
    if exists is not None:
        raise HTTPException(status_code=409, detail="该邮箱已注册，请直接登录")

    reg_setting = await db.get(PlatformSetting, "registration")
    reg_mode = str(((reg_setting.value if reg_setting else {}) or {}).get("mode") or "open")
    raw_code = body.invite_code.strip().upper()
    raw_ref = body.ref_code.strip().upper()

    inv: InviteCode | None = None
    reg_card: LicenseCard | None = None
    ref_agent: AgentProfile | None = None

    if raw_ref:
        ag_hit = await db.scalar(
            select(AgentProfile).where(AgentProfile.code == raw_ref, AgentProfile.status == "active")
        )
        if ag_hit is not None:
            ref_agent = ag_hit

    if raw_code:
        # 1) Check InviteCode first
        inv = await db.scalar(select(InviteCode).where(InviteCode.code == raw_code))
        if inv is not None:
            if inv.revoked or _is_expired(inv.expires_at) or inv.used_count >= inv.max_uses:
                raise HTTPException(status_code=400, detail="邀请码无效、已用尽或已过期")
        else:
            # 2) Check LicenseCard (card_type == 'register')
            reg_card = await db.scalar(select(LicenseCard).where(LicenseCard.code == raw_code))
            if reg_card is not None:
                if reg_card.card_type != "register":
                    raise HTTPException(status_code=400, detail="该卡密为续费/升级/扩容卡，请登录后在工作台兑换")
                if reg_card.status != "unused" or _is_expired(reg_card.expires_at):
                    raise HTTPException(status_code=400, detail="该开户卡密已被使用、作废或已过期")
            else:
                # 3) Check if raw_code itself is an active Agent Referral Code (in open mode)
                ag_by_code = await db.scalar(
                    select(AgentProfile).where(AgentProfile.code == raw_code, AgentProfile.status == "active")
                )
                if ag_by_code is not None and reg_mode == "open":
                    ref_agent = ag_by_code
                else:
                    raise HTTPException(status_code=400, detail="邀请码或开户卡密无效、已用尽或已过期")
    else:
        if reg_mode == "admin_only":
            raise HTTPException(status_code=403, detail="当前平台已关闭自主注册，请联系管理员开通账号")
        if reg_mode == "invite_only":
            raise HTTPException(status_code=400, detail="当前平台为邀请制注册，请填写有效邀请码或开户卡密")

    # Path A: Team member invite code -> join existing workspace (enforcing max_members quota!)
    if inv is not None and inv.kind == "tenant_member":
        if not inv.tenant_id:
            raise HTTPException(status_code=400, detail="团队邀请码配置异常")
        target_tenant = await db.get(Tenant, inv.tenant_id)
        if target_tenant is None or target_tenant.status == "suspended":
            raise HTTPException(status_code=400, detail="目标工作空间不存在或已冻结")
        await set_tenant_context(db, target_tenant.id)
        sub = await db.scalar(select(Subscription).where(Subscription.tenant_id == target_tenant.id))
        plan = await db.get(Plan, sub.plan_code) if sub else None
        quotas = compute_effective_quotas(plan, sub, target_tenant)
        cur_members = int(
            (await db.scalar(select(func.count(TenantMembership.id)).where(TenantMembership.tenant_id == target_tenant.id))) or 0
        )
        if cur_members >= quotas["max_members"]:
            raise HTTPException(
                status_code=400,
                detail=f"该工作空间成员席位已满（上限 {quotas['max_members']} 人），请联系空间管理员升级套餐",
            )
        user = User(
            email=email,
            password_hash=hash_password(body.password),
            display_name=body.display_name.strip() or email.split("@")[0],
            last_login_at=utcnow(),
        )
        db.add(user)
        await db.flush()
        db.add(TenantMembership(tenant_id=target_tenant.id, user_id=user.id, role=inv.role or "operator"))
        inv.used_count += 1
        await db.flush()
        return await _issue_session_payload(db, user, target_tenant, inv.role or "operator")

    # Path B: Platform registration (open, platform_register invite code, or register LicenseCard)
    if reg_mode == "admin_only" and reg_card is None and (inv is None or inv.kind != "platform_register"):
        raise HTTPException(status_code=403, detail="当前平台仅允许凭管理员开户、邀请码或开户卡密注册")

    # Determine permanent agent attribution (priority: card.agent_id > inv.agent_id > ref_agent.id)
    attributed_agent_id: str | None = None
    if reg_card is not None and reg_card.agent_id:
        attributed_agent_id = reg_card.agent_id
    elif inv is not None and inv.agent_id:
        attributed_agent_id = inv.agent_id
    elif ref_agent is not None:
        attributed_agent_id = ref_agent.id

    user = User(
        email=email,
        password_hash=hash_password(body.password),
        display_name=body.display_name.strip() or email.split("@")[0],
        last_login_at=utcnow(),
    )
    tenant = Tenant(
        name=body.workspace_name.strip() or "我的星核团队",
        slug=_make_slug(body.workspace_name),
        referred_by_agent_id=attributed_agent_id,
    )
    db.add_all([user, tenant])
    await db.flush()

    await set_tenant_context(db, tenant.id)
    db.add(TenantMembership(tenant_id=tenant.id, user_id=user.id, role="owner"))
    if reg_card is not None:
        await init_new_tenant_defaults(
            db,
            tenant.id,
            seed_sample=body.seed_sample,
            plan_code=reg_card.plan_code,
            trial_days=max(1, int(reg_card.grant_days or 30)),
        )
        reg_card.status = "redeemed"
        reg_card.redeemed_by_tenant_id = tenant.id
        reg_card.redeemed_by_email = email
        reg_card.redeemed_at = utcnow()
        is_wholesale_paid = bool(reg_card.agent_id and float(reg_card.wholesale_cost_usdt or 0.0) > 0)
        order = CommercialOrder(
            order_no=generate_order_no(),
            tenant_id=tenant.id,
            tenant_name=tenant.name,
            agent_id=attributed_agent_id,
            order_type="register",
            plan_code=reg_card.plan_code,
            grant_days=int(reg_card.grant_days or 30),
            amount_usdt=0.0 if is_wholesale_paid else float(reg_card.face_value_usdt or 0.0),
            currency="USDT",
            pay_method="prepaid_deduct" if is_wholesale_paid else "card_redeem",
            card_code=reg_card.code,
            status="paid",
            note=f"开户卡密注册（{reg_card.code}）",
            operator_email=email,
        )
        db.add(order)
        await db.flush()
        if not is_wholesale_paid and attributed_agent_id and float(reg_card.face_value_usdt or 0.0) > 0:
            await settle_agent_commission(db, attributed_agent_id, order, tenant, is_first_order=True)
    elif inv is not None and inv.kind == "platform_register":
        await init_new_tenant_defaults(
            db,
            tenant.id,
            seed_sample=body.seed_sample,
            plan_code=inv.plan_code,
            trial_days=inv.grant_days,
        )
        inv.used_count += 1
    else:
        await init_new_tenant_defaults(db, tenant.id, seed_sample=body.seed_sample)
    await db.flush()
    return await _issue_session_payload(db, user, tenant, "owner")


@router.post("/login")
async def login(
    body: LoginRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    email = body.email.strip().lower()
    user = await db.scalar(select(User).where(User.email == email))
    if user is None or not verify_password(body.password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="邮箱或密码错误")
    if not user.is_active:
        reason = f"：{user.disabled_reason}" if user.disabled_reason else ""
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=f"该账号已被停用{reason}")

    memberships = (
        await db.scalars(
            select(TenantMembership)
            .where(TenantMembership.user_id == user.id)
            .order_by(TenantMembership.created_at.asc())
        )
    ).all()
    if not memberships:
        raise HTTPException(status_code=403, detail="当前账号尚未加入任何工作空间")

    picked_membership = None
    picked_tenant = None
    for m in memberships:
        t = await db.get(Tenant, m.tenant_id)
        if t is not None and t.status != "suspended":
            picked_membership = m
            picked_tenant = t
            break
    if picked_tenant is None or picked_membership is None:
        first_t = await db.get(Tenant, memberships[0].tenant_id)
        if first_t and first_t.status == "suspended" and not user.is_superadmin:
            reason = f"：{first_t.suspended_reason}" if first_t.suspended_reason else ""
            raise HTTPException(status_code=403, detail=f"所属工作空间已被平台冻结{reason}")
        picked_membership = memberships[0]
        picked_tenant = first_t
    if picked_tenant is None:
        raise HTTPException(status_code=404, detail="工作空间不存在")

    user.last_login_at = utcnow()
    return await _issue_session_payload(db, user, picked_tenant, picked_membership.role)


@router.post("/switch-tenant")
async def switch_tenant(
    body: SwitchTenantRequest,
    ctx: Annotated[AuthContext, Depends(get_current_ctx)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    """Switch active workspace when a user belongs to multiple teams (no self-service create)."""
    if ctx.is_support_session:
        raise HTTPException(status_code=400, detail="请先退出当前排障会话")
    await clear_tenant_context(db)
    user = await db.get(User, ctx.user_id)
    if user is None or not user.is_active:
        raise HTTPException(status_code=401, detail="账号不存在或已停用")
    target = await db.get(Tenant, body.tenant_id)
    if target is None:
        raise HTTPException(status_code=404, detail="目标工作空间不存在")
    if target.status == "suspended":
        raise HTTPException(status_code=403, detail="目标工作空间已被平台冻结")
    await set_tenant_context(db, target.id)
    mem = await db.scalar(
        select(TenantMembership).where(
            TenantMembership.tenant_id == target.id,
            TenantMembership.user_id == user.id,
        )
    )
    if mem is None:
        raise HTTPException(status_code=403, detail="您不是该工作空间的成员")
    return await _issue_session_payload(db, user, target, mem.role)


@router.post("/refresh")
async def refresh_session(
    body: RefreshRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    try:
        payload = decode_token(body.refresh_token, expected_type="refresh")
    except Exception:
        raise HTTPException(status_code=401, detail="刷新凭证无效或已过期")

    jti = str(payload.get("jti") or "")
    rec = await db.get(RefreshToken, jti)
    if rec is None or rec.revoked:
        raise HTTPException(status_code=401, detail="刷新凭证已失效")

    rec.revoked = True
    user = await db.get(User, rec.user_id)
    tenant = await db.get(Tenant, rec.tenant_id)
    if user is None or not user.is_active or tenant is None:
        await db.commit()
        raise HTTPException(status_code=401, detail="账号已停用或工作空间不存在")
    if tenant.status == "suspended" and not user.is_superadmin:
        await db.commit()
        raise HTTPException(status_code=403, detail="当前工作空间已被平台冻结")

    await set_tenant_context(db, tenant.id)
    membership = await db.scalar(
        select(TenantMembership).where(
            TenantMembership.tenant_id == tenant.id,
            TenantMembership.user_id == user.id,
        )
    )
    role = membership.role if membership else "viewer"
    return await _issue_session_payload(db, user, tenant, role)


@router.post("/logout")
async def logout(
    body: RefreshRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    try:
        payload = decode_token(body.refresh_token, expected_type="refresh")
        jti = str(payload.get("jti") or "")
        rec = await db.get(RefreshToken, jti)
        if rec is not None:
            rec.revoked = True
            await db.commit()
    except Exception:
        pass
    return {"ok": True}


@router.get("/me")
async def get_me(
    ctx: Annotated[AuthContext, Depends(get_current_ctx)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    user = await db.get(User, ctx.user_id)
    tenant = await db.get(Tenant, ctx.tenant_id)
    sub = await db.scalar(select(Subscription).where(Subscription.tenant_id == ctx.tenant_id))
    plan = await db.get(Plan, sub.plan_code) if sub else None
    quotas = compute_effective_quotas(plan, sub, tenant)
    ops = await load_operations_settings(db)
    expiry = get_subscription_expiry_state(sub, grace_days=ops["grace_days"])
    support_info = await resolve_tenant_support_contact(db, tenant)
    agent_row = None
    if not ctx.is_support_session:
        agent_row = await db.scalar(select(AgentProfile).where(AgentProfile.user_id == ctx.user_id))
    active_anns = (
        await db.scalars(
            select(SystemAnnouncement)
            .where(SystemAnnouncement.is_active.is_(True))
            .order_by(SystemAnnouncement.created_at.desc())
            .limit(5)
        )
    ).all()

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
            "permissions_override": m.permissions_override or {},
            "is_active": bool(u.is_active),
            "created_at": m.created_at.isoformat() if m.created_at else "",
        }
        for m, u in rows
    ]

    # Active customer-consented support grant (if any)
    now = utcnow()
    active_grant_row = await db.scalar(
        select(SupportAccessGrant)
        .where(
            SupportAccessGrant.tenant_id == ctx.tenant_id,
            SupportAccessGrant.revoked_at.is_(None),
            SupportAccessGrant.expires_at > now,
        )
        .order_by(SupportAccessGrant.created_at.desc())
        .limit(1)
    )
    active_support_grant = (
        {
            "id": active_grant_row.id,
            "mode": active_grant_row.mode,
            "reason": active_grant_row.reason,
            "granted_by_email": active_grant_row.granted_by_email,
            "expires_at": active_grant_row.expires_at.isoformat(),
            "last_entered_by_email": active_grant_row.last_entered_by_email,
            "last_entered_at": active_grant_row.last_entered_at.isoformat() if active_grant_row.last_entered_at else None,
        }
        if active_grant_row
        else None
    )

    # All workspaces this user belongs to (for multi-workspace switcher when > 1)
    workspaces: list[dict] = []
    if not ctx.is_support_session:
        await clear_tenant_context(db)
        ws_rows = (
            await db.execute(
                select(TenantMembership, Tenant)
                .join(Tenant, Tenant.id == TenantMembership.tenant_id)
                .where(TenantMembership.user_id == ctx.user_id)
                .order_by(TenantMembership.created_at.asc())
            )
        ).all()
        workspaces = [
            {"id": t.id, "name": t.name, "slug": t.slug, "role": m.role, "status": t.status}
            for m, t in ws_rows
        ]
        await set_tenant_context(db, ctx.tenant_id)

    ann = await db.get(PlatformSetting, "announcement")
    ann_v = (ann.value if ann else {}) or {}

    return {
        "user": {
            "id": user.id if user else ctx.user_id,
            "email": ctx.email,
            "display_name": (user.display_name if user else "") or ctx.email.split("@")[0],
            "is_superadmin": bool(ctx.is_superadmin),
            "is_agent": bool(agent_row is not None and agent_row.status == "active"),
        },
        "agent_info": (
            {
                "id": agent_row.id,
                "code": agent_row.code,
                "name": agent_row.name,
                "mode": agent_row.mode,
                "status": agent_row.status,
                "prepaid_balance_usdt": round(float(agent_row.prepaid_balance_usdt or 0.0), 2),
                "commission_balance_usdt": round(float(agent_row.commission_balance_usdt or 0.0), 2),
            }
            if agent_row is not None and agent_row.status == "active"
            else None
        ),
        "support_info": {
            **support_info,
            "backup_domains": ops["backup_domains"],
            "maintenance_notice": ops["maintenance_notice"],
        },
        "announcements": [
            {
                "id": a.id,
                "title": a.title,
                "content": a.content,
                "level": a.level,
                "display_mode": a.display_mode,
                "created_at": a.created_at.isoformat() if a.created_at else "",
            }
            for a in active_anns
        ],
        "tenant": {
            "id": ctx.tenant_id,
            "name": tenant.name if tenant else "工作空间",
            "slug": tenant.slug if tenant else "",
            "role": ctx.role,
            "status": tenant.status if tenant else "active",
            "referred_by_agent_id": tenant.referred_by_agent_id if tenant else None,
        },
        "permissions": ctx.permissions,
        "workspaces": workspaces,
        "support_session": (
            {
                "grant_id": ctx.support_grant_id,
                "mode": ctx.support_mode,
                "expires_at": ctx.support_expires_at,
                "tenant_name": tenant.name if tenant else "",
            }
            if ctx.is_support_session
            else None
        ),
        "active_support_grant": active_support_grant,
        "announcement": {
            "enabled": bool(ann_v.get("enabled", False)),
            "text": str(ann_v.get("text") or ""),
            "tone": str(ann_v.get("tone") or "info"),
        },
        "subscription": {
            "plan_code": sub.plan_code if sub else "free",
            "plan_name": plan.name if plan else "体验版",
            "price_cents": plan.price_cents if plan else 0,
            "price_usdt": float(getattr(plan, "price_usdt", 0.0) or 0.0) if plan else 0.0,
            "status": sub.status if sub else "active",
            "max_accounts": quotas["max_accounts"],
            "max_running_tasks": quotas["max_running_tasks"],
            "max_members": quotas["max_members"],
            "extra_accounts": quotas.get("extra_accounts", 0),
            "extra_running_tasks": quotas.get("extra_running_tasks", 0),
            "extra_members": quotas.get("extra_members", 0),
            "addon_expires_at": tenant.addon_expires_at.isoformat() if (tenant and tenant.addon_expires_at) else None,
            "max_proxy_subs": quotas["max_proxy_subs"],
            "max_proxy_nodes": quotas["max_proxy_nodes"],
            "monthly_ai_tokens": quotas["monthly_ai_tokens"],
            "ai_tokens_used": effective_sub_ai_tokens_used(sub),
            "members_count": len(members),
            "quota_overrides": (sub.quota_overrides or {}) if sub else {},
            "current_period_end": sub.current_period_end.isoformat() if sub else "",
            "expired": expiry["expired"],
            "in_grace": expiry["in_grace"],
            "days_left": expiry["days_left"],
        },
        "members": members,
    }
