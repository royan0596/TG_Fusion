from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from saas.models import (
    Account,
    AccountGroup,
    ApiProfile,
    ContactCustomer,
    Conversation,
    ConversationMessage,
    EventLog,
    KnowledgeBase,
    Plan,
    PlatformSetting,
    ProxyRuntimeState,
    ProxyServer,
    RiskTemplate,
    Subscription,
    Task,
    TenantSetting,
    TgResource,
    User,
    utcnow,
)

DEFAULT_PLANS = [
    {
        "code": "free",
        "name": "体验版",
        "price_cents": 0,
        "price_usdt": 9.9,
        "max_accounts": 5,
        "max_running_tasks": 3,
        "max_members": 1,
        "monthly_ai_tokens": 20000,
        "max_upload_mb": 100,
        "features": {"ws_push": True, "rls": True, "max_proxy_subs": 2, "max_proxy_nodes": 50},
    },
    {
        "code": "pro",
        "name": "PRO 专业版",
        "price_cents": 39900,
        "price_usdt": 59.0,
        "max_accounts": 50,
        "max_running_tasks": 10,
        "max_members": 3,
        "monthly_ai_tokens": 100000,
        "max_upload_mb": 1024,
        "features": {"ws_push": True, "rls": True, "all_7_tasks": True, "max_proxy_subs": 5, "max_proxy_nodes": 200},
    },
    {
        "code": "team",
        "name": "TEAM 团队矩阵版",
        "price_cents": 109900,
        "price_usdt": 169.0,
        "max_accounts": 200,
        "max_running_tasks": 25,
        "max_members": 10,
        "monthly_ai_tokens": 500000,
        "max_upload_mb": 5120,
        "features": {"ws_push": True, "rls": True, "all_7_tasks": True, "multi_member": True, "max_proxy_subs": 20, "max_proxy_nodes": 1000},
    },
    {
        "code": "enterprise",
        "name": "企业独享矩阵版",
        "price_cents": 299900,
        "price_usdt": 499.0,
        "max_accounts": 800,
        "max_running_tasks": 60,
        "max_members": 30,
        "monthly_ai_tokens": 2000000,
        "max_upload_mb": 20480,
        "features": {"ws_push": True, "rls": True, "all_7_tasks": True, "multi_member": True, "dedicated_node": True, "max_proxy_subs": 50, "max_proxy_nodes": 3000},
    },
]

DEFAULT_PLATFORM_SETTINGS: dict[str, dict] = {
    "registration": {
        "mode": "open",  # open | invite_only | admin_only
        "default_plan_code": "pro",
        "trial_days": 14,
    },
    "announcement": {
        "enabled": False,
        "text": "",
        "tone": "info",  # info | warn | ok
    },
    "system_proxy_probe": {
        "enabled": True,
        "interval_minutes": 30,
    },
    "operations": {
        "support_contact": "@StarCoreSupport",
        "backup_domains": [],
        "grace_days": 3,
        "sleep_after_expired_days": 7,
        "usdt_trc20_receiver": "",
        "default_first_order_rate": 0.30,
        "default_renewal_rate": 0.20,
        "default_wholesale_discount": 0.65,
        "maintenance_notice": "",
    },
}


DEFAULT_SYSTEM_API_PROFILES: list[dict] = [
    {
        "name": "Android APK 12.7.3",
        "api_id": 4,
        "api_hash": "014b35b6184100b085b0d0572f9b5103",
        "device_model": "Samsung SM-G998B",
        "system_version": "SDK 31",
        "app_version": "12.7.3",
        "lang_code": "en",
        "system_lang_code": "en",
        "lang_pack": "android",
        "note": "",
        "is_default": True,
        "sort_order": 10,
    },
    {
        "name": "Android X",
        "api_id": 21724,
        "api_hash": "3e0cb5efcd52300aec5994fdfc5bdc16",
        "device_model": "Samsung SM-G998B",
        "system_version": "SDK 31",
        "app_version": "8.4.1 (2522)",
        "lang_code": "en",
        "system_lang_code": "en",
        "lang_pack": "android",
        "note": "",
        "is_default": False,
        "sort_order": 20,
    },
    {
        "name": "iOS",
        "api_id": 10840,
        "api_hash": "f6efc4f73d5efc98be8bd3a614d1bb4d",
        "device_model": "iPhone 17 Pro Max",
        "system_version": "iOS 17.0",
        "app_version": "8.4",
        "lang_code": "en",
        "system_lang_code": "en",
        "lang_pack": "ios",
        "note": "",
        "is_default": False,
        "sort_order": 30,
    },
    {
        "name": "Web Z",
        "api_id": 2496,
        "api_hash": "8da85b0d5bfe62527e5b244c209159c3",
        "device_model": "Chrome 120.0",
        "system_version": "Windows",
        "app_version": "1.28.3 Z",
        "lang_code": "en",
        "system_lang_code": "en",
        "lang_pack": "",
        "note": "",
        "is_default": False,
        "sort_order": 40,
    },
    {
        "name": "macOS",
        "api_id": 2834,
        "api_hash": "fb8d98bb49f34ae4f0d0d5c1f336d661",
        "device_model": "MacBook Pro",
        "system_version": "macOS 14.0",
        "app_version": "8.4",
        "lang_code": "en",
        "system_lang_code": "en",
        "lang_pack": "macos",
        "note": "",
        "is_default": False,
        "sort_order": 50,
    },
    {
        "name": "Desktop",
        "api_id": 2040,
        "api_hash": "b18441a1ff607e10a989891a5462e627",
        "device_model": "Desktop",
        "system_version": "Windows 10",
        "app_version": "6.7.8 x64",
        "lang_code": "en",
        "system_lang_code": "en",
        "lang_pack": "tdesktop",
        "note": "",
        "is_default": False,
        "sort_order": 60,
    },
    {
        "name": "Android Official",
        "api_id": 6,
        "api_hash": "eb06d4abfb49dc3eeb1aeb98ae0f581e",
        "device_model": "Samsung SM-G998B",
        "system_version": "SDK 31",
        "app_version": "8.4.1 (2522)",
        "lang_code": "en",
        "system_lang_code": "en",
        "lang_pack": "android",
        "note": "",
        "is_default": False,
        "sort_order": 70,
    },
]

# Appropriately aggressive system risk templates for high-output TG operations
DEFAULT_SYSTEM_RISK_TEMPLATES: list[dict] = [
    {
        "key": "conservative",
        "name": "新号磨合",
        "dm_hour": 10,
        "dm_day": 45,
        "dm_interval_seconds": 15,
        "join_day": 20,
        "gmsg_hour": 60,
        "gmsg_day": 240,
        "cross_group_interval_seconds": 5,
        "passive_reply_unlimited": True,
        "note": "新注册或刚导入账号首周预热，兼顾效率与稳定",
        "color": "#F59E0B",
        "sort_order": 10,
    },
    {
        "key": "standard",
        "name": "标准运营",
        "dm_hour": 20,
        "dm_day": 100,
        "dm_interval_seconds": 8,
        "join_day": 35,
        "gmsg_hour": 150,
        "gmsg_day": 600,
        "cross_group_interval_seconds": 2,
        "passive_reply_unlimited": True,
        "note": "常规主力号推荐，高频稳定产出",
        "color": "#0F6CBD",
        "sort_order": 20,
    },
    {
        "key": "trusted",
        "name": "稳定账号",
        "dm_hour": 35,
        "dm_day": 180,
        "dm_interval_seconds": 5,
        "join_day": 50,
        "gmsg_hour": 300,
        "gmsg_day": 1200,
        "cross_group_interval_seconds": 0,
        "passive_reply_unlimited": True,
        "note": "沉淀老号激进拉满，高并发群发与加群",
        "color": "#7C3AED",
        "sort_order": 30,
    },
    {
        "key": "unlimited",
        "name": "不受限",
        "dm_hour": 0,
        "dm_day": 0,
        "dm_interval_seconds": 0,
        "join_day": 0,
        "gmsg_hour": 0,
        "gmsg_day": 0,
        "cross_group_interval_seconds": 0,
        "passive_reply_unlimited": True,
        "note": "不做频率限制，由任务参数直接控制",
        "color": "#107C10",
        "sort_order": 40,
    },
]


async def ensure_default_plans(session: AsyncSession) -> None:
    for item in DEFAULT_PLANS:
        existing = await session.get(Plan, item["code"])
        if existing is None:
            session.add(Plan(**item))
        else:
            cur_feats = dict(existing.features or {})
            changed = False
            for fk, fv in item["features"].items():
                if fk not in cur_feats:
                    cur_feats[fk] = fv
                    changed = True
            if changed:
                existing.features = cur_feats
            # Upgrade newly added max_members from legacy default 1 for pro/team
            if existing.max_members <= 1 and item["max_members"] > 1:
                existing.max_members = item["max_members"]
            # Backfill default USDT price on legacy plan rows
            if float(getattr(existing, "price_usdt", 0.0) or 0.0) <= 0 and float(item.get("price_usdt", 0.0) or 0.0) > 0:
                existing.price_usdt = float(item["price_usdt"])

    for key, default_val in DEFAULT_PLATFORM_SETTINGS.items():
        ps = await session.get(PlatformSetting, key)
        if ps is None:
            session.add(PlatformSetting(key=key, value=dict(default_val)))

    # Seed global system API profiles once (only if no system API profiles exist yet)
    existing_sys_apis = (
        await session.scalars(select(ApiProfile).where(ApiProfile.is_system.is_(True)))
    ).all()
    if not existing_sys_apis:
        for item in DEFAULT_SYSTEM_API_PROFILES:
            session.add(ApiProfile(tenant_id=None, is_system=True, **item))

    # Seed global system Risk Templates once (only if no system risk templates exist yet)
    existing_sys_risks = (
        await session.scalars(select(RiskTemplate).where(RiskTemplate.is_system.is_(True)))
    ).all()
    if not existing_sys_risks:
        for item in DEFAULT_SYSTEM_RISK_TEMPLATES:
            session.add(RiskTemplate(tenant_id=None, is_system=True, **item))

    # Auto-bootstrap first superadmin for the workspace owner account if none exists yet
    has_super = await session.scalar(select(User.id).where(User.is_superadmin.is_(True)).limit(1))
    if has_super is None:
        owner = await session.scalar(select(User).where(User.email == "freedom2130@gmail.com"))
        if owner is not None:
            owner.is_superadmin = True
    await session.flush()


async def init_new_tenant_defaults(
    session: AsyncSession,
    tenant_id: str,
    seed_sample: bool = False,
    *,
    plan_code: str | None = None,
    trial_days: int | None = None,
) -> None:
    """Initialize baseline subscription, proxy gateway state, and default settings for a new workspace."""
    await ensure_default_plans(session)

    reg_setting = await session.get(PlatformSetting, "registration")
    reg_cfg = (reg_setting.value if reg_setting else {}) or {}
    eff_plan = plan_code or str(reg_cfg.get("default_plan_code") or "pro")
    if await session.get(Plan, eff_plan) is None:
        eff_plan = "pro"
    eff_days = int(trial_days if trial_days is not None else reg_cfg.get("trial_days") or 14)

    sub = await session.scalar(select(Subscription).where(Subscription.tenant_id == tenant_id))
    if sub is None:
        session.add(
            Subscription(
                tenant_id=tenant_id,
                plan_code=eff_plan,
                status="trialing" if eff_plan != "free" else "active",
                ai_tokens_used=0,
                quota_overrides={},
                current_period_end=utcnow() + timedelta(days=max(1, eff_days)),
            )
        )

    pr = await session.get(ProxyRuntimeState, tenant_id)
    if pr is None:
        session.add(
            ProxyRuntimeState(
                tenant_id=tenant_id,
                status="running",
                engine="sing-box-cloud",
                gateway_node="gw-sg-01",
                pid=0,
            )
        )

    default_settings = [
        ("fixed_reply_all", {"enabled": False, "text": "您好，消息已收到，我们将在 5 分钟内回复您。"}),
        ("risk_policy", {"mode": "standard"}),
        ("appearance", {"theme": "dark", "palette": "blue"}),
    ]
    for key, val in default_settings:
        existing = await session.get(TenantSetting, (tenant_id, key))
        if existing is None:
            session.add(TenantSetting(tenant_id=tenant_id, key=key, value=val))

    session.add(
        EventLog(
            tenant_id=tenant_id,
            level="info",
            event_type="TENANT_READY",
            message="PostgreSQL 多租户工作空间已创建，云端代理网关与上传存储就绪",
        )
    )

    if seed_sample:
        await populate_tenant_sample_data(session, tenant_id)


async def populate_tenant_sample_data(session: AsyncSession, tenant_id: str) -> None:
    """Optional one-click sample dataset for quick trial inside an isolated tenant."""
    p1 = ProxyServer(tenant_id=tenant_id, name="HK-Res-01 静态住宅", short_name="HK-Res-01", proxy_type="SOCKS5", endpoint="103.42.18.91:10805", nodes_total=1, nodes_online=1, latency_ms=38, is_valid=True, last_tested_at=utcnow())
    p2 = ProxyServer(tenant_id=tenant_id, name="SG-ISP-04 独享节点", short_name="SG-ISP-04", proxy_type="SOCKS5", endpoint="45.128.77.14:10808", nodes_total=1, nodes_online=1, latency_ms=51, is_valid=True, last_tested_at=utcnow())
    p3 = ProxyServer(tenant_id=tenant_id, name="US-Static-09 美西住宅", short_name="US-Static-09", proxy_type="SOCKS5", endpoint="172.83.14.201:10805", nodes_total=1, nodes_online=1, latency_ms=162, is_valid=True, last_tested_at=utcnow())
    p4 = ProxyServer(tenant_id=tenant_id, name="Cloud-Sub-EU 订阅池", short_name="EU 订阅池", proxy_type="订阅", endpoint="sub://eu-pool-12nodes", nodes_total=12, nodes_online=11, latency_ms=74, is_valid=True, last_tested_at=utcnow())
    session.add_all([p1, p2, p3, p4])
    await session.flush()

    g1 = AccountGroup(tenant_id=tenant_id, name="跨境欧美组", default_proxy_id=p1.id)
    g2 = AccountGroup(tenant_id=tenant_id, name="AI 客服组", default_proxy_id=p2.id)
    g3 = AccountGroup(tenant_id=tenant_id, name="东南亚渠道组", default_proxy_id=p3.id)
    session.add_all([g1, g2, g3])
    await session.flush()

    accounts = [
        Account(tenant_id=tenant_id, group_id=g1.id, proxy_id=p1.id, phone="+852 9318 4021", display_name="HK 客服主号 02", handle="@sales_hk_02", group_name="跨境欧美组", status="online", joined_group_count=64, session_source="session_upload"),
        Account(tenant_id=tenant_id, group_id=g2.id, proxy_id=p2.id, phone="+65 8124 7730", display_name="SG 英文 BD 01", handle="@bd_sg_01", group_name="AI 客服组", status="online", joined_group_count=41, session_source="session_upload"),
        Account(tenant_id=tenant_id, group_id=g3.id, proxy_id=p3.id, phone="+1 415 890 2219", display_name="US 群发矩阵 04", handle="@us_ops_04", group_name="东南亚渠道组", status="restricted", risk_code="FLOOD_WAIT", risk_reason="FLOOD_WAIT 冷却 18m", joined_group_count=92, session_source="tdata_zip"),
        Account(tenant_id=tenant_id, group_id=g1.id, proxy_id=p4.id, phone="+44 7700 900412", display_name="UK 采集号 01", handle="@collect_01", group_name="跨境欧美组", status="online", joined_group_count=53, session_source="phone_login"),
        Account(tenant_id=tenant_id, group_id=g1.id, proxy_id=p1.id, phone="+852 6741 1190", display_name="HK 新号培育 06", handle="@hk_warm_06", group_name="跨境欧美组", status="offline", joined_group_count=15, session_source="session_upload"),
    ]
    session.add_all(accounts)

    tasks = [
        Task(tenant_id=tenant_id, kind="monitor", name="欧美独立站询盘关键词监控", status="running", group_name="跨境欧美组", continuous=True, config={"keywords": ["双清包税", "海外仓", "独立站收款"], "targets": ["@crossborder_b2b", "@eu_ddp_logistics"]}, metrics={"covered_groups": 18, "active_hours": "36.5h", "hits": 29}),
        Task(tenant_id=tenant_id, kind="asset_group_message", name="春季海外仓折扣通知群发", status="running", group_name="东南亚渠道组", continuous=False, config={"message": "春季海外仓直发 85 折，欢迎咨询"}, metrics={"done": 86, "total": 120, "failed": 3}),
        Task(tenant_id=tenant_id, kind="group_engagement", name="Web3 社群助手人设答疑", status="running", group_name="AI 客服组", continuous=True, config={"persona": "Web3 技术顾问"}, metrics={"covered_groups": 6, "active_hours": "14.2h", "hits": 19}),
        Task(tenant_id=tenant_id, kind="active_user_collect", name="亚马逊卖家交流群活跃采集", status="completed", group_name="跨境欧美组", continuous=False, config={"min_messages": 3}, metrics={"done": 340, "total": 340, "failed": 0}),
        Task(tenant_id=tenant_id, kind="bulk_join_groups", name="新扩充中东外贸群入群建资产", status="paused", group_name="东南亚渠道组", continuous=False, config={}, metrics={"done": 24, "total": 60, "failed": 2}),
    ]
    session.add_all(tasks)

    c1 = Conversation(tenant_id=tenant_id, account_handle="@sales_hk_02", peer_name="Alex Chen", peer_handle="@alex_crossborder", initials="AC", source_group="跨境独立站实战群", stage="高意向", mode="human", unread_count=2, tags=["欧美专线", "月单500+"])
    c2 = Conversation(tenant_id=tenant_id, account_handle="@bd_sg_01", peer_name="Elena Vance", peer_handle="@elena_web3", initials="EV", source_group="DeFi Founders Hub", stage="AI跟进中", mode="ai", unread_count=1, tags=["Web3", "英文咨询"])
    session.add_all([c1, c2])
    await session.flush()

    session.add_all([
        ConversationMessage(tenant_id=tenant_id, conversation_id=c1.id, direction="in", sender_type="peer", content="你好，刚在群里看到你们做欧洲双清包税？"),
        ConversationMessage(tenant_id=tenant_id, conversation_id=c1.id, direction="out", sender_type="ai", content="您好 Alex！是的，德国/法国海外仓直发，7-9 个工作日签收，支持独立站 ERP 对接。请问您主营哪类产品？"),
        ConversationMessage(tenant_id=tenant_id, conversation_id=c1.id, direction="in", sender_type="peer", content="3C 配件为主，每周约 400kg，能发一份报价单吗？支持 DDP 到门吗？"),
        ConversationMessage(tenant_id=tenant_id, conversation_id=c2.id, direction="in", sender_type="peer", content="Hi, does StarCore Cloud run 24/7 even when I close my phone browser?"),
        ConversationMessage(tenant_id=tenant_id, conversation_id=c2.id, direction="out", sender_type="ai", content="Hi Elena! Yes, all tasks and AI follow-ups run in isolated cloud workspaces 24/7."),
    ])

    session.add_all([
        ContactCustomer(tenant_id=tenant_id, name="Alex Chen", handle="@alex_crossborder", kind="customer", stage="高意向", source="群监控命中", account_handle="@sales_hk_02"),
        ContactCustomer(tenant_id=tenant_id, name="Elena Vance", handle="@elena_web3", kind="customer", stage="AI跟进中", source="AI 群互动", account_handle="@bd_sg_01"),
        ContactCustomer(tenant_id=tenant_id, name="Marcus Liu", handle="@marcus_fba", kind="contact", stage="待提升", source="活跃采集", account_handle="@collect_01"),
    ])

    session.add_all([
        TgResource(tenant_id=tenant_id, title="跨境独立站实战交流群", link="t.me/crossborder_b2b", member_count=18420, permission="可发言", list_type="动态有效名单", tags=["欧美", "高转化"]),
        TgResource(tenant_id=tenant_id, title="DeFi & Web3 Builders Global", link="t.me/defi_founders_hub", member_count=42100, permission="可发言", list_type="固定精选名单", tags=["Web3", "英文"]),
        TgResource(tenant_id=tenant_id, title="海外仓与欧洲双清物流对接", link="t.me/eu_ddp_logistics", member_count=6340, permission="可发言", list_type="固定精选名单", tags=["物流", "核心监控"]),
    ])

    session.add_all([
        KnowledgeBase(tenant_id=tenant_id, name="跨境物流与海外仓报价知识库", items_count=48, is_default=True, model_label="内置 AI · Pro", content_text="德国/法国海外仓双清包税 7-9 工作日签收，支持 DDP 到门与 ERP 对接。"),
        KnowledgeBase(tenant_id=tenant_id, name="Web3 英文社群问答与引流话术", items_count=32, is_default=False, model_label="自定义 OpenAI 兼容", content_text="StarCore Cloud provides multi-account cloud automation with PostgreSQL tenant isolation."),
    ])

    session.add_all([
        EventLog(tenant_id=tenant_id, level="info", event_type="PM_INCOMING", message="@sales_hk_02 收到 @alex_crossborder 新私聊，已通过 WebSocket 推送双端"),
        EventLog(tenant_id=tenant_id, level="warn", event_type="FLOOD_WAIT", message="@us_ops_04 触发频率限制，云端租约已自动暂停派发 18 分钟"),
        EventLog(tenant_id=tenant_id, level="info", event_type="MONITOR_HIT", message="任务「欧美独立站询盘关键词监控」命中关键词「双清包税」"),
    ])
