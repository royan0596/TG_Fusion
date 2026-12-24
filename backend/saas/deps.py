from __future__ import annotations

from dataclasses import dataclass, field
from typing import Annotated, Any

import jwt
from fastapi import Depends, HTTPException, Query, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from saas.database import clear_tenant_context, get_db, set_tenant_context
from saas.models import AgentProfile, Plan, Subscription, SupportAccessGrant, Tenant, TenantMembership, User, utcnow
from saas.security import decode_token

bearer_scheme = HTTPBearer(auto_error=False)

VALID_ROLES: tuple[str, ...] = ("owner", "admin", "operator", "agent", "viewer")

ROLE_LABELS: dict[str, str] = {
    "owner": "空间拥有者",
    "admin": "团队管理员",
    "operator": "运营执行员",
    "agent": "客服专员",
    "viewer": "只读观察员",
}

ROLE_PERMISSIONS: dict[str, dict[str, bool]] = {
    "owner": {
        "inbox.write": True,
        "tasks.write": True,
        "accounts.write": True,
        "accounts.delete": True,
        "proxies.write": True,
        "ai.config": True,
        "members.manage": True,
        "workspace.danger": True,
    },
    "admin": {
        "inbox.write": True,
        "tasks.write": True,
        "accounts.write": True,
        "accounts.delete": True,
        "proxies.write": True,
        "ai.config": True,
        "members.manage": True,
        "workspace.danger": False,
    },
    "operator": {
        "inbox.write": True,
        "tasks.write": True,
        "accounts.write": True,
        "accounts.delete": False,
        "proxies.write": False,
        "ai.config": False,
        "members.manage": False,
        "workspace.danger": False,
    },
    "agent": {
        "inbox.write": True,
        "tasks.write": False,
        "accounts.write": False,
        "accounts.delete": False,
        "proxies.write": False,
        "ai.config": False,
        "members.manage": False,
        "workspace.danger": False,
    },
    "viewer": {
        "inbox.write": False,
        "tasks.write": False,
        "accounts.write": False,
        "accounts.delete": False,
        "proxies.write": False,
        "ai.config": False,
        "members.manage": False,
        "workspace.danger": False,
    },
}

# Only these fine-grained permissions can be toggled for `operator` via permissions_override
OPERATOR_OVERRIDABLE_PERMS: set[str] = {"accounts.delete", "proxies.write", "ai.config"}


def resolve_role_permissions(role: str, override: dict[str, Any] | None = None) -> dict[str, bool]:
    base = dict(ROLE_PERMISSIONS.get(role, ROLE_PERMISSIONS["viewer"]))
    if role == "operator" and isinstance(override, dict):
        for k in OPERATOR_OVERRIDABLE_PERMS:
            if k in override and isinstance(override[k], bool):
                base[k] = override[k]
    return base


def compute_effective_quotas(
    plan: Plan | None, sub: Subscription | None, tenant: Tenant | None = None
) -> dict[str, int]:
    from datetime import timezone

    feats = (plan.features if plan and isinstance(plan.features, dict) else {}) or {}
    overrides = (sub.quota_overrides if sub and isinstance(sub.quota_overrides, dict) else {}) or {}

    def _pick(key: str, default_val: int) -> int:
        if key in overrides and overrides[key] is not None:
            try:
                return max(1, int(overrides[key]))
            except Exception:
                pass
        return max(1, int(default_val))

    # Active quota add-ons from redeemed expansion cards
    add_acc = 0
    add_tasks = 0
    add_members = 0
    if tenant is not None:
        exp = getattr(tenant, "addon_expires_at", None)
        addon_active = True
        if exp is not None:
            exp_utc = exp if exp.tzinfo else exp.replace(tzinfo=timezone.utc)
            addon_active = exp_utc > utcnow()
        if addon_active:
            add_acc = max(0, int(getattr(tenant, "extra_accounts", 0) or 0))
            add_tasks = max(0, int(getattr(tenant, "extra_running_tasks", 0) or 0))
            add_members = max(0, int(getattr(tenant, "extra_members", 0) or 0))

    return {
        "max_accounts": _pick("max_accounts", plan.max_accounts if plan else 5) + add_acc,
        "max_running_tasks": _pick("max_running_tasks", plan.max_running_tasks if plan else 3) + add_tasks,
        "max_members": _pick("max_members", getattr(plan, "max_members", 1) if plan else 1) + add_members,
        "monthly_ai_tokens": _pick("monthly_ai_tokens", plan.monthly_ai_tokens if plan else 20000),
        "max_upload_mb": _pick("max_upload_mb", plan.max_upload_mb if plan else 200),
        "max_proxy_subs": _pick("max_proxy_subs", int(feats.get("max_proxy_subs") or 5)),
        "max_proxy_nodes": _pick("max_proxy_nodes", int(feats.get("max_proxy_nodes") or 200)),
        "extra_accounts": add_acc,
        "extra_running_tasks": add_tasks,
        "extra_members": add_members,
    }


@dataclass(frozen=True)
class AuthContext:
    user_id: str
    tenant_id: str
    role: str
    email: str
    is_superadmin: bool = False
    permissions: dict[str, bool] = field(default_factory=dict)
    is_support_session: bool = False
    support_grant_id: str | None = None
    support_mode: str | None = None
    support_expires_at: str | None = None

    def has_perm(self, perm: str) -> bool:
        return bool(self.permissions.get(perm, False))


async def _resolve_token(
    raw_token: str | None,
    db: AsyncSession,
    *,
    allow_without_tenant: bool = False,
) -> AuthContext:
    if not raw_token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="请先登录星核云工作台")
    try:
        payload = decode_token(raw_token, expected_type="access")
    except jwt.PyJWTError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="登录已过期，请重新登录")

    user_id = str(payload.get("sub") or "")
    tenant_id = str(payload.get("tid") or "")
    if not user_id:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="无效的身份凭证")

    user = await db.get(User, user_id)
    if user is None or not user.is_active:
        reason = f"：{user.disabled_reason}" if (user and user.disabled_reason) else ""
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=f"账号不存在或已停用{reason}")

    # Special path: Customer-consented temporary support troubleshooting session
    support_grant_id = payload.get("support_grant_id")
    if support_grant_id:
        if not user.is_superadmin:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="非平台管理员禁止使用排障会话")
        if not tenant_id:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="排障会话缺少目标空间")
        await set_tenant_context(db, tenant_id)
        grant = await db.scalar(
            select(SupportAccessGrant).where(
                SupportAccessGrant.id == str(support_grant_id),
                SupportAccessGrant.tenant_id == tenant_id,
            )
        )
        now = utcnow()
        exp = grant.expires_at if grant else None
        if exp is not None and exp.tzinfo is None:
            from datetime import timezone as _tz

            exp = exp.replace(tzinfo=_tz.utc)
        if grant is None or grant.revoked_at is not None or exp is None or exp <= now:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="客户已撤销本次技术支持授权或授权已过期，请退出排障会话",
            )
        eff_role = "admin" if grant.mode == "assist" else "viewer"
        perms = resolve_role_permissions(eff_role)
        perms["members.manage"] = False  # Support agents never alter customer team membership
        perms["workspace.danger"] = False
        return AuthContext(
            user_id=user.id,
            tenant_id=tenant_id,
            role=eff_role,
            email=user.email,
            is_superadmin=True,
            permissions=perms,
            is_support_session=True,
            support_grant_id=grant.id,
            support_mode=grant.mode,
            support_expires_at=exp.isoformat(),
        )

    if not tenant_id:
        if allow_without_tenant and user.is_superadmin:
            return AuthContext(
                user_id=user.id,
                tenant_id="",
                role="owner",
                email=user.email,
                is_superadmin=True,
                permissions=resolve_role_permissions("owner"),
            )
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="无效的身份凭证")

    tenant = await db.get(Tenant, tenant_id)
    if tenant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="工作空间不存在")
    if tenant.status == "suspended" and not allow_without_tenant:
        reason = f"：{tenant.suspended_reason}" if tenant.suspended_reason else ""
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=f"当前工作空间已被平台冻结{reason}")

    await set_tenant_context(db, tenant_id)
    membership = await db.scalar(
        select(TenantMembership).where(
            TenantMembership.tenant_id == tenant_id,
            TenantMembership.user_id == user_id,
        )
    )
    if membership is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="无权访问当前工作空间")

    perms = resolve_role_permissions(membership.role, membership.permissions_override)
    return AuthContext(
        user_id=user_id,
        tenant_id=tenant_id,
        role=membership.role,
        email=user.email,
        is_superadmin=bool(user.is_superadmin),
        permissions=perms,
    )


async def get_current_ctx(
    creds: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
    db: Annotated[AsyncSession, Depends(get_db)],
    token: str | None = Query(default=None),
) -> AuthContext:
    raw = creds.credentials if creds else token
    return await _resolve_token(raw, db)


async def require_superadmin(
    creds: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
    db: Annotated[AsyncSession, Depends(get_db)],
    token: str | None = Query(default=None),
) -> AuthContext:
    raw = creds.credentials if creds else token
    ctx = await _resolve_token(raw, db, allow_without_tenant=True)
    if not ctx.is_superadmin:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="仅平台超级管理员可访问该后台接口")
    if ctx.is_support_session:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="请先退出客户排障会话再执行平台管理操作")
    await clear_tenant_context(db)
    return ctx


async def require_operator(ctx: Annotated[AuthContext, Depends(get_current_ctx)]) -> AuthContext:
    if ctx.role not in {"owner", "admin", "operator"}:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="当前角色无权执行该运营操作")
    return ctx


async def require_owner(ctx: Annotated[AuthContext, Depends(get_current_ctx)]) -> AuthContext:
    if ctx.role != "owner" or ctx.is_support_session:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="仅工作空间拥有者可执行该操作")
    return ctx


def require_permission(perm: str):
    async def _dep(ctx: Annotated[AuthContext, Depends(get_current_ctx)]) -> AuthContext:
        if not ctx.has_perm(perm):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"当前角色「{ROLE_LABELS.get(ctx.role, ctx.role)}」缺少权限：{perm}",
            )
        return ctx

    return _dep


async def require_agent(
    creds: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
    db: Annotated[AsyncSession, Depends(get_db)],
    token: str | None = Query(default=None),
) -> tuple[AuthContext, AgentProfile]:
    """Authenticate an active channel partner / agent (isolated from superadmin & other tenants' business data)."""
    raw = creds.credentials if creds else token
    ctx = await _resolve_token(raw, db, allow_without_tenant=True)
    if ctx.is_support_session:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="排障会话中不可访问代理工作台")
    await clear_tenant_context(db)
    ag = await db.scalar(select(AgentProfile).where(AgentProfile.user_id == ctx.user_id))
    if ag is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="当前账号尚未开通渠道代理权限")
    if ag.status != "active":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="您的代理账号已被平台冻结，请联系平台管理员")
    return ctx, ag
