from __future__ import annotations

from datetime import timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from saas.commerce import (
    estimate_face_value_usdt,
    generate_card_code,
    generate_order_no,
    get_subscription_expiry_state,
)
from saas.database import get_db
from saas.deps import AuthContext, require_agent
from saas.models import (
    AgentCommissionLog,
    AgentProfile,
    AgentWithdrawal,
    CommercialOrder,
    LicenseCard,
    Plan,
    Subscription,
    Tenant,
    utcnow,
)

router = APIRouter(prefix="/api/saas/agent", tags=["agent"])


class AgentGenerateCardsRequest(BaseModel):
    card_type: str = Field(default="renew", pattern="^(register|renew|upgrade|addon)$")
    plan_code: str = Field(default="pro", max_length=32)
    grant_days: int = Field(default=30, ge=1, le=730)
    addon_accounts: int = Field(default=0, ge=0, le=500)
    addon_tasks: int = Field(default=0, ge=0, le=50)
    addon_members: int = Field(default=0, ge=0, le=50)
    count: int = Field(default=1, ge=1, le=30)
    expire_days: int = Field(default=90, ge=1, le=365)
    note: str = Field(default="", max_length=200)


class AgentWithdrawRequest(BaseModel):
    amount_usdt: float = Field(gt=0, le=1000000)
    usdt_address: str = Field(default="", max_length=128)


class AgentProfileUpdateRequest(BaseModel):
    usdt_trc20_address: str | None = Field(default=None, max_length=128)
    support_contact: str | None = Field(default=None, max_length=255)


def _fmt_card(c: LicenseCard) -> dict[str, Any]:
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
        "status": c.status,
        "redeemed_by_email": c.redeemed_by_email,
        "redeemed_at": c.redeemed_at.isoformat() if c.redeemed_at else None,
        "expires_at": c.expires_at.isoformat() if c.expires_at else None,
        "note": c.note,
        "created_at": c.created_at.isoformat() if c.created_at else "",
    }


@router.get("/overview")
async def agent_overview(
    agent_ctx: Annotated[tuple[AuthContext, AgentProfile], Depends(require_agent)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    _ctx, ag = agent_ctx
    tenants = (await db.scalars(select(Tenant).where(Tenant.referred_by_agent_id == ag.id))).all()
    tids = [t.id for t in tenants]
    subs_by_tid: dict[str, Subscription] = {}
    if tids:
        for s in (await db.scalars(select(Subscription).where(Subscription.tenant_id.in_(tids)))).all():
            subs_by_tid[s.tenant_id] = s

    expiring_soon = 0
    expired_cnt = 0
    active_cnt = 0
    for t in tenants:
        exp = get_subscription_expiry_state(subs_by_tid.get(t.id))
        if exp["expired"]:
            expired_cnt += 1
        else:
            active_cnt += 1
            if exp["days_left"] <= 7:
                expiring_soon += 1

    cards_total = int(
        (await db.scalar(select(func.count(LicenseCard.id)).where(LicenseCard.agent_id == ag.id))) or 0
    )
    cards_redeemed = int(
        (
            await db.scalar(
                select(func.count(LicenseCard.id)).where(
                    LicenseCard.agent_id == ag.id, LicenseCard.status == "redeemed"
                )
            )
        )
        or 0
    )
    pending_wd = float(
        (
            await db.scalar(
                select(func.coalesce(func.sum(AgentWithdrawal.amount_usdt), 0.0)).where(
                    AgentWithdrawal.agent_id == ag.id, AgentWithdrawal.status == "pending"
                )
            )
        )
        or 0.0
    )
    plans = (await db.scalars(select(Plan).order_by(Plan.price_cents.asc()))).all()

    return {
        "agent": {
            "id": ag.id,
            "code": ag.code,
            "name": ag.name,
            "mode": ag.mode,
            "status": ag.status,
            "first_order_rate": float(ag.first_order_rate),
            "renewal_rate": float(ag.renewal_rate),
            "wholesale_discount": float(ag.wholesale_discount),
            "prepaid_balance_usdt": round(float(ag.prepaid_balance_usdt or 0.0), 2),
            "commission_balance_usdt": round(float(ag.commission_balance_usdt or 0.0), 2),
            "total_earned_usdt": round(float(ag.total_earned_usdt or 0.0), 2),
            "total_withdrawn_usdt": round(float(ag.total_withdrawn_usdt or 0.0), 2),
            "pending_withdrawal_usdt": round(pending_wd, 2),
            "usdt_trc20_address": ag.usdt_trc20_address,
            "support_contact": ag.support_contact,
        },
        "kpis": {
            "customers_total": len(tenants),
            "customers_active": active_cnt,
            "customers_expiring_7d": expiring_soon,
            "customers_expired": expired_cnt,
            "cards_total": cards_total,
            "cards_redeemed": cards_redeemed,
        },
        "plans": [
            {
                "code": p.code,
                "name": p.name,
                "price_usdt": round(float(p.price_usdt or (p.price_cents / 100.0 / 7.2)), 2),
                "wholesale_price_usdt": round(
                    float(p.price_usdt or (p.price_cents / 100.0 / 7.2)) * float(ag.wholesale_discount), 2
                ),
                "max_accounts": p.max_accounts,
                "max_running_tasks": p.max_running_tasks,
                "max_members": p.max_members,
            }
            for p in plans
        ],
    }


@router.get("/customers")
async def agent_customers(
    agent_ctx: Annotated[tuple[AuthContext, AgentProfile], Depends(require_agent)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    """List ONLY workspaces attributed to this agent (strictly metadata only; zero TG accounts/chats exposure)."""
    _ctx, ag = agent_ctx
    tenants = (
        await db.scalars(
            select(Tenant)
            .where(Tenant.referred_by_agent_id == ag.id)
            .order_by(Tenant.created_at.desc())
            .limit(200)
        )
    ).all()
    tids = [t.id for t in tenants]
    subs_by_tid: dict[str, Subscription] = {}
    if tids:
        for s in (await db.scalars(select(Subscription).where(Subscription.tenant_id.in_(tids)))).all():
            subs_by_tid[s.tenant_id] = s
    plans_by_code = {p.code: p for p in (await db.scalars(select(Plan))).all()}

    items = []
    for t in tenants:
        sub = subs_by_tid.get(t.id)
        plan = plans_by_code.get(sub.plan_code) if sub else None
        exp = get_subscription_expiry_state(sub)
        items.append(
            {
                "id": t.id,
                "name": t.name,
                "status": t.status,
                "plan_code": sub.plan_code if sub else "free",
                "plan_name": plan.name if plan else "体验版",
                "current_period_end": exp["period_end"],
                "days_left": exp["days_left"],
                "expired": exp["expired"],
                "created_at": t.created_at.isoformat() if t.created_at else "",
            }
        )
    return {"items": items, "total": len(items)}


@router.get("/cards")
async def agent_list_cards(
    agent_ctx: Annotated[tuple[AuthContext, AgentProfile], Depends(require_agent)],
    db: Annotated[AsyncSession, Depends(get_db)],
    status_filter: str = Query(default="all", alias="status"),
) -> dict:
    _ctx, ag = agent_ctx
    stmt = select(LicenseCard).where(LicenseCard.agent_id == ag.id)
    if status_filter != "all":
        stmt = stmt.where(LicenseCard.status == status_filter)
    rows = (await db.scalars(stmt.order_by(LicenseCard.created_at.desc()).limit(200))).all()
    return {"items": [_fmt_card(c) for c in rows], "total": len(rows)}


@router.post("/cards/generate", status_code=status.HTTP_201_CREATED)
async def agent_generate_cards(
    body: AgentGenerateCardsRequest,
    agent_ctx: Annotated[tuple[AuthContext, AgentProfile], Depends(require_agent)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    ctx, ag = agent_ctx
    if ag.mode not in {"both", "wholesale"}:
        raise HTTPException(
            status_code=403,
            detail="您的代理模式当前为「仅推广分佣」，未开启预存折扣拿卡密权限；请联系平台开通「双模式/拿货模式」",
        )
    plan = await db.get(Plan, body.plan_code) if body.card_type != "addon" else None
    if body.card_type != "addon" and plan is None:
        raise HTTPException(status_code=400, detail="指定套餐不存在")
    if body.card_type == "addon" and (body.addon_accounts + body.addon_tasks + body.addon_members) <= 0:
        raise HTTPException(status_code=400, detail="扩容卡密至少需要增加 1 项配额（账号/任务/席位）")

    unit_face = estimate_face_value_usdt(
        plan, body.card_type, body.grant_days, body.addon_accounts, body.addon_tasks, body.addon_members
    )
    unit_cost = round(unit_face * float(ag.wholesale_discount), 2)
    total_cost = round(unit_cost * body.count, 2)

    if float(ag.prepaid_balance_usdt or 0.0) + 1e-9 < total_cost:
        raise HTTPException(
            status_code=402,
            detail=f"预存拿货余额不足：本次需扣 {total_cost:.2f} USDT（单张折后 {unit_cost:.2f} USDT × {body.count}），当前余额 {float(ag.prepaid_balance_usdt or 0.0):.2f} USDT",
        )

    ag.prepaid_balance_usdt = round(float(ag.prepaid_balance_usdt or 0.0) - total_cost, 2)
    ag.updated_at = utcnow()
    batch_no = f"AG-{ag.code}-{utcnow().strftime('%m%d%H%M')}"
    exp_at = utcnow() + timedelta(days=body.expire_days)

    created: list[LicenseCard] = []
    for _ in range(body.count):
        c = LicenseCard(
            code=generate_card_code(prefix=ag.code, card_type=body.card_type),
            batch_no=batch_no,
            card_type=body.card_type,
            plan_code=body.plan_code if body.card_type != "addon" else "pro",
            grant_days=body.grant_days,
            addon_accounts=body.addon_accounts,
            addon_tasks=body.addon_tasks,
            addon_members=body.addon_members,
            face_value_usdt=unit_face,
            wholesale_cost_usdt=unit_cost,
            agent_id=ag.id,
            status="unused",
            expires_at=exp_at,
            note=body.note.strip() or f"代理 {ag.code} 自助拿货",
            created_by=ctx.user_id,
        )
        db.add(c)
        created.append(c)

    order = CommercialOrder(
        order_no=generate_order_no(),
        agent_id=ag.id,
        tenant_name=f"代理拿货：{ag.name}",
        order_type="wholesale_card",
        plan_code=body.plan_code,
        grant_days=body.grant_days,
        amount_usdt=total_cost,
        currency="USDT",
        pay_method="prepaid_deduct",
        status="paid",
        note=f"批次 {batch_no} · {body.card_type} × {body.count} 张（折扣 {int(round(ag.wholesale_discount * 100))}%）",
        operator_email=ctx.email,
    )
    db.add(order)
    await db.flush()

    if total_cost > 0:
        db.add(
            AgentCommissionLog(
                agent_id=ag.id,
                order_id=order.id,
                kind="wholesale_deduct",
                wallet="prepaid",
                amount_usdt=-total_cost,
                balance_after_usdt=ag.prepaid_balance_usdt,
                rate=float(ag.wholesale_discount),
                note=f"自助生成 {body.count} 张 {body.card_type} 卡密（批次 {batch_no}）",
            )
        )
    await db.commit()
    return {
        "ok": True,
        "batch_no": batch_no,
        "total_cost_usdt": total_cost,
        "prepaid_balance_usdt": ag.prepaid_balance_usdt,
        "items": [_fmt_card(c) for c in created],
    }


@router.post("/cards/{card_id}/revoke")
async def agent_revoke_card(
    card_id: str,
    agent_ctx: Annotated[tuple[AuthContext, AgentProfile], Depends(require_agent)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    _ctx, ag = agent_ctx
    card = await db.scalar(select(LicenseCard).where(LicenseCard.id == card_id, LicenseCard.agent_id == ag.id))
    if card is None:
        raise HTTPException(status_code=404, detail="卡密不存在")
    if card.status != "unused":
        raise HTTPException(status_code=400, detail="仅未核销的卡密可作废退回")
    card.status = "revoked"
    refund = round(float(card.wholesale_cost_usdt or 0.0), 2)
    if refund > 0:
        ag.prepaid_balance_usdt = round(float(ag.prepaid_balance_usdt or 0.0) + refund, 2)
        ag.updated_at = utcnow()
        db.add(
            AgentCommissionLog(
                agent_id=ag.id,
                kind="wholesale_refund",
                wallet="prepaid",
                amount_usdt=refund,
                balance_after_usdt=ag.prepaid_balance_usdt,
                note=f"作废未核销卡密 {card.code}，退回预存货款",
            )
        )
    await db.commit()
    return {"ok": True, "refund_usdt": refund, "prepaid_balance_usdt": ag.prepaid_balance_usdt}


@router.get("/commissions")
async def agent_commissions(
    agent_ctx: Annotated[tuple[AuthContext, AgentProfile], Depends(require_agent)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    _ctx, ag = agent_ctx
    rows = (
        await db.scalars(
            select(AgentCommissionLog)
            .where(AgentCommissionLog.agent_id == ag.id)
            .order_by(AgentCommissionLog.created_at.desc())
            .limit(150)
        )
    ).all()
    return {
        "items": [
            {
                "id": r.id,
                "kind": r.kind,
                "wallet": r.wallet,
                "tenant_name": r.tenant_name,
                "amount_usdt": round(float(r.amount_usdt or 0.0), 2),
                "balance_after_usdt": round(float(r.balance_after_usdt or 0.0), 2),
                "rate": float(r.rate or 0.0),
                "note": r.note,
                "created_at": r.created_at.isoformat() if r.created_at else "",
            }
            for r in rows
        ]
    }


@router.get("/withdrawals")
async def agent_list_withdrawals(
    agent_ctx: Annotated[tuple[AuthContext, AgentProfile], Depends(require_agent)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    _ctx, ag = agent_ctx
    rows = (
        await db.scalars(
            select(AgentWithdrawal)
            .where(AgentWithdrawal.agent_id == ag.id)
            .order_by(AgentWithdrawal.created_at.desc())
            .limit(100)
        )
    ).all()
    return {
        "items": [
            {
                "id": w.id,
                "amount_usdt": round(float(w.amount_usdt or 0.0), 2),
                "usdt_address": w.usdt_address,
                "status": w.status,
                "tx_hash": w.tx_hash,
                "admin_note": w.admin_note,
                "created_at": w.created_at.isoformat() if w.created_at else "",
                "processed_at": w.processed_at.isoformat() if w.processed_at else None,
            }
            for w in rows
        ]
    }


@router.post("/withdrawals", status_code=status.HTTP_201_CREATED)
async def agent_request_withdrawal(
    body: AgentWithdrawRequest,
    agent_ctx: Annotated[tuple[AuthContext, AgentProfile], Depends(require_agent)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    _ctx, ag = agent_ctx
    addr = body.usdt_address.strip() or ag.usdt_trc20_address.strip()
    if len(addr) < 16:
        raise HTTPException(status_code=400, detail="请先填写有效的 USDT-TRC20 收款地址")
    amt = round(float(body.amount_usdt), 2)
    if float(ag.commission_balance_usdt or 0.0) + 1e-9 < amt:
        raise HTTPException(
            status_code=400,
            detail=f"可提现佣金余额不足（当前 {float(ag.commission_balance_usdt or 0.0):.2f} USDT）",
        )
    ag.commission_balance_usdt = round(float(ag.commission_balance_usdt or 0.0) - amt, 2)
    if body.usdt_address.strip():
        ag.usdt_trc20_address = addr
    ag.updated_at = utcnow()
    wd = AgentWithdrawal(
        agent_id=ag.id,
        agent_code=ag.code,
        amount_usdt=amt,
        usdt_address=addr,
        status="pending",
    )
    db.add(wd)
    await db.flush()
    db.add(
        AgentCommissionLog(
            agent_id=ag.id,
            kind="withdraw",
            wallet="commission",
            amount_usdt=-amt,
            balance_after_usdt=ag.commission_balance_usdt,
            note=f"提交提现申请至 {addr[:10]}...{addr[-6:]}",
        )
    )
    await db.commit()
    return {
        "ok": True,
        "id": wd.id,
        "commission_balance_usdt": ag.commission_balance_usdt,
    }


@router.put("/profile")
async def agent_update_profile(
    body: AgentProfileUpdateRequest,
    agent_ctx: Annotated[tuple[AuthContext, AgentProfile], Depends(require_agent)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    _ctx, ag = agent_ctx
    if body.usdt_trc20_address is not None:
        ag.usdt_trc20_address = body.usdt_trc20_address.strip()
    if body.support_contact is not None:
        ag.support_contact = body.support_contact.strip()
    ag.updated_at = utcnow()
    await db.commit()
    return {
        "ok": True,
        "usdt_trc20_address": ag.usdt_trc20_address,
        "support_contact": ag.support_contact,
    }
