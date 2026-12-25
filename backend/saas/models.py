from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_uuid() -> str:
    return str(uuid.uuid4())


JSONType = JSONB().with_variant(JSON(), "sqlite")


class Base(DeclarativeBase):
    pass


# =============================================================================
# 1. AUTH, MULTI-TENANT WORKSPACES & BILLING (ONLINE SAAS CORE)
# =============================================================================
class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    display_name: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_superadmin: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    disabled_reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)


class Tenant(Base):
    __tablename__ = "tenants"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    slug: Mapped[str] = mapped_column(String(160), unique=True, nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="active")  # active | suspended
    suspended_reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    referred_by_agent_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    extra_accounts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    extra_running_tasks: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    extra_members: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    addon_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class TenantMembership(Base):
    __tablename__ = "tenant_memberships"
    __table_args__ = (UniqueConstraint("tenant_id", "user_id", name="uq_tenant_user"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    role: Mapped[str] = mapped_column(String(32), nullable=False, default="owner")  # owner | admin | operator | agent | viewer
    permissions_override: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class RefreshToken(Base):
    __tablename__ = "refresh_tokens"

    jti: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    revoked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class Plan(Base):
    __tablename__ = "plans"

    code: Mapped[str] = mapped_column(String(32), primary_key=True)  # free | pro | team | enterprise
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    price_cents: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    price_usdt: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    max_accounts: Mapped[int] = mapped_column(Integer, nullable=False, default=5)
    max_running_tasks: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    max_members: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    monthly_ai_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=20000)
    max_upload_mb: Mapped[int] = mapped_column(Integer, nullable=False, default=200)
    features: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)


class Subscription(Base):
    __tablename__ = "subscriptions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, unique=True, index=True)
    plan_code: Mapped[str] = mapped_column(String(32), ForeignKey("plans.code"), nullable=False, default="pro")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="trialing")  # trialing | active | past_due | canceled
    ai_tokens_used: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    ai_tokens_month: Mapped[str] = mapped_column(String(16), nullable=False, default="")
    quota_overrides: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    current_period_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class PlatformSetting(Base):
    """Global platform settings controlled by superadmins (registration mode, announcements, defaults)."""
    __tablename__ = "platform_settings"

    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)


class InviteCode(Base):
    """Platform registration codes or workspace team invitation codes."""
    __tablename__ = "invite_codes"
    __table_args__ = (Index("idx_invite_codes_kind_tenant", "kind", "tenant_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    code: Mapped[str] = mapped_column(String(48), unique=True, nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(32), nullable=False, default="platform_register")
    # platform_register | tenant_member
    tenant_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=True)
    role: Mapped[str] = mapped_column(String(32), nullable=False, default="operator")
    plan_code: Mapped[str] = mapped_column(String(32), nullable=False, default="pro")
    grant_days: Mapped[int] = mapped_column(Integer, nullable=False, default=14)
    max_uses: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    used_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    agent_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    note: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    created_by: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class SupportAccessGrant(Base):
    """Customer-consented temporary troubleshooting authorization for platform superadmins."""
    __tablename__ = "support_access_grants"
    __table_args__ = (Index("idx_support_grants_tenant", "tenant_id", "expires_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    granted_by_user_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    granted_by_email: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    mode: Mapped[str] = mapped_column(String(24), nullable=False, default="readonly")  # readonly | assist
    reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_entered_by_email: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    last_entered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class AdminAuditLog(Base):
    """Immutable platform administration & permission change audit trail."""
    __tablename__ = "admin_audit_logs"
    __table_args__ = (Index("idx_admin_audit_created", "created_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    actor_user_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    actor_email: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    target_type: Mapped[str] = mapped_column(String(32), nullable=False, default="")  # user | tenant | plan | invite | support | platform
    target_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    target_label: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    details: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


# =============================================================================
# 2. CLOUD UPLOADED FILES (REPLACES ALL DESKTOP LOCAL FILE/DIR PICKERS)
# =============================================================================
class UploadedFile(Base):
    __tablename__ = "uploaded_files"
    __table_args__ = (Index("idx_uploaded_files_tenant_cat", "tenant_id", "category"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    uploaded_by: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    category: Mapped[str] = mapped_column(String(40), nullable=False)  # session | tdata_zip | task_media | avatar | target_list | knowledge_doc
    original_name: Mapped[str] = mapped_column(String(255), nullable=False)
    content_type: Mapped[str] = mapped_column(String(120), nullable=False, default="application/octet-stream")
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    storage_key: Mapped[str] = mapped_column(String(512), nullable=False, default="")  # Tenant-scoped relative key, never raw local path
    is_encrypted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    meta: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


# =============================================================================
# 3. PROXIES, SUBSCRIPTIONS & TENANT-SCOPED CLOUD PROXY RUNTIME STATE
# =============================================================================
class ProxyServer(Base):
    __tablename__ = "proxy_servers"
    __table_args__ = (Index("idx_proxy_servers_tenant", "tenant_id", "proxy_type"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    short_name: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    proxy_type: Mapped[str] = mapped_column(String(32), nullable=False, default="SOCKS5")  # SOCKS5 | HTTP | MTPROTO | 订阅
    endpoint: Mapped[str] = mapped_column(String(512), nullable=False)
    username: Mapped[str] = mapped_column(String(160), nullable=False, default="")
    password_cipher: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    nodes_total: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    nodes_online: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    handshake_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_valid: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_system: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    allowed_plans: Mapped[list] = mapped_column(JSONType, nullable=False, default=list)
    last_test_result: Mapped[str] = mapped_column(Text, nullable=False, default="")
    subscription_nodes: Mapped[list] = mapped_column(JSONType, nullable=False, default=list)
    last_tested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class ProxyRuntimeState(Base):
    """Per-tenant cloud proxy gateway status (isolated from desktop local sing-box)."""
    __tablename__ = "proxy_runtime_states"

    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), primary_key=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="running")  # running | stopped | error
    engine: Mapped[str] = mapped_column(String(48), nullable=False, default="sing-box-cloud")
    gateway_node: Mapped[str] = mapped_column(String(80), nullable=False, default="gw-sg-01")
    pid: Mapped[int] = mapped_column(Integer, nullable=False, default=18420)
    error_message: Mapped[str] = mapped_column(Text, nullable=False, default="")
    last_checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)


# =============================================================================
# 4. TELEGRAM ACCOUNTS, GROUPS & DISTRIBUTED WORKER LEASES
# =============================================================================
class AccountGroup(Base):
    __tablename__ = "account_groups"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    default_proxy_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("proxy_servers.id", ondelete="SET NULL"), nullable=True)
    risk_policy: Mapped[str] = mapped_column(String(32), nullable=False, default="standard")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class Account(Base):
    __tablename__ = "accounts"
    __table_args__ = (Index("idx_accounts_tenant_status", "tenant_id", "status"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    group_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("account_groups.id", ondelete="SET NULL"), nullable=True)
    proxy_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("proxy_servers.id", ondelete="SET NULL"), nullable=True)
    proxy_node_key: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    phone: Mapped[str] = mapped_column(String(48), nullable=False, default="")
    display_name: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    handle: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    group_name: Mapped[str] = mapped_column(String(120), nullable=False, default="默认分组")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="online")  # online | offline | restricted | pending_login
    risk_code: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    risk_reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    joined_group_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    message_notifications_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    ai_persona: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    # Online SaaS stores encrypted session blob directly in PostgreSQL (no local file path!)
    api_id: Mapped[int] = mapped_column(Integer, nullable=False, default=2040)
    api_hash: Mapped[str] = mapped_column(String(128), nullable=False, default="b18441a1ff607e10a989891a5462e627")
    session_format: Mapped[str] = mapped_column(String(24), nullable=False, default="string")  # string | sqlite_file | tdata_zip
    session_cipher: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    session_source: Mapped[str] = mapped_column(String(32), nullable=False, default="phone_login")  # phone_login | session_upload | tdata_zip
    session_file_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("uploaded_files.id", ondelete="SET NULL"), nullable=True)
    avatar_file_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("uploaded_files.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)


class AccountLease(Base):
    """Distributed lease preventing two cloud worker nodes from connecting the same TG account."""
    __tablename__ = "account_leases"

    account_id: Mapped[str] = mapped_column(String(36), ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    worker_id: Mapped[str] = mapped_column(String(120), nullable=False)
    fencing_token: Mapped[int] = mapped_column(BigInteger, nullable=False, default=1)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)


class AccountJoinedGroup(Base):
    """Per-account joined Telegram group/channel assets."""
    __tablename__ = "account_joined_groups"
    __table_args__ = (Index("idx_acc_joined_groups_acc", "tenant_id", "account_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    account_id: Mapped[str] = mapped_column(String(36), ForeignKey("accounts.id", ondelete="CASCADE"), nullable=False, index=True)
    tg_chat_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    link: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    member_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    permission: Mapped[str] = mapped_column(String(32), nullable=False, default="可发言")
    synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


# =============================================================================
# 5. SEVEN AUTOMATION TASK TYPES + OUTBOX FOR STATELESS CLOUD WORKERS
# =============================================================================
class Task(Base):
    __tablename__ = "tasks"
    __table_args__ = (Index("idx_tasks_tenant_status", "tenant_id", "status"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(48), nullable=False)
    # monitor | asset_group_message | group_engagement | active_user_collect | bulk_invite | bulk_join_groups | account_nurture
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="draft")  # draft | running | paused | completed | failed
    group_name: Mapped[str] = mapped_column(String(120), nullable=False, default="默认分组")
    continuous: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    config: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    metrics: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    attachment_file_ids: Mapped[list] = mapped_column(JSONType, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)


class TaskOutboxEvent(Base):
    __tablename__ = "task_outbox_events"
    __table_args__ = (Index("idx_outbox_pending", "processed", "created_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    task_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    payload: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    processed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class TaskRunRecord(Base):
    """Per-task structured runtime records (hits, sent messages, AI opportunities, collects, invites, joins, nurture actions)."""
    __tablename__ = "task_run_records"
    __table_args__ = (Index("idx_task_records_task_created", "tenant_id", "task_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    task_id: Mapped[str] = mapped_column(String(36), ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False, index=True)
    record_type: Mapped[str] = mapped_column(String(32), nullable=False, default="log")
    # hit | message | opportunity | collect | invite | join | nurture_action
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="success")
    # success | confirmed | failed | skipped | pending_review | approved | rejected | running | pending
    account_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    account_handle: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    target_ref: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    target_name: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    keyword_or_action: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    content: Mapped[str] = mapped_column(Text, nullable=False, default="")
    error_message: Mapped[str] = mapped_column(Text, nullable=False, default="")
    meta: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)


# =============================================================================
# 6. LIVE CONVERSATIONS, CRM CONTACTS & CUSTOMERS
# =============================================================================
class Conversation(Base):
    __tablename__ = "conversations"
    __table_args__ = (Index("idx_conversations_tenant_updated", "tenant_id", "updated_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    account_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("accounts.id", ondelete="SET NULL"), nullable=True)
    account_handle: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    peer_tg_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    peer_name: Mapped[str] = mapped_column(String(120), nullable=False)
    peer_handle: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    initials: Mapped[str] = mapped_column(String(8), nullable=False, default="TG")
    source_group: Mapped[str] = mapped_column(String(160), nullable=False, default="")
    stage: Mapped[str] = mapped_column(String(48), nullable=False, default="新线索")
    mode: Mapped[str] = mapped_column(String(16), nullable=False, default="ai")  # ai | human
    unread_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    tags: Mapped[list] = mapped_column(JSONType, nullable=False, default=list)
    meta: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)


class ConversationMessage(Base):
    __tablename__ = "conversation_messages"
    __table_args__ = (Index("idx_conv_messages_conv", "conversation_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    conversation_id: Mapped[str] = mapped_column(String(36), ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False, index=True)
    direction: Mapped[str] = mapped_column(String(8), nullable=False, default="in")  # in | out
    sender_type: Mapped[str] = mapped_column(String(16), nullable=False, default="peer")  # peer | ai | human | fixed
    content: Mapped[str] = mapped_column(Text, nullable=False)
    attachment_file_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("uploaded_files.id", ondelete="SET NULL"), nullable=True)
    meta: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class ContactCustomer(Base):
    __tablename__ = "contact_customers"
    __table_args__ = (Index("idx_crm_tenant_kind", "tenant_id", "kind"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    handle: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    telegram_user_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    phone: Mapped[str] = mapped_column(String(48), nullable=False, default="")
    language_code: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    bio: Mapped[str] = mapped_column(Text, nullable=False, default="")
    kind: Mapped[str] = mapped_column(String(24), nullable=False, default="contact")  # contact | customer
    stage: Mapped[str] = mapped_column(String(48), nullable=False, default="active")
    source: Mapped[str] = mapped_column(String(120), nullable=False, default="manual")
    account_handle: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    tags: Mapped[list] = mapped_column(JSONType, nullable=False, default=list)
    hit_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    hit_records: Mapped[list] = mapped_column(JSONType, nullable=False, default=list)
    groups_seen: Mapped[list] = mapped_column(JSONType, nullable=False, default=list)
    can_message: Mapped[bool | None] = mapped_column(Boolean, nullable=True, default=None)
    can_message_reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    can_invite: Mapped[bool | None] = mapped_column(Boolean, nullable=True, default=None)
    can_invite_reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    is_premium: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    last_seen_at: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)


# =============================================================================
# 7. GROUPS / CHANNELS, KNOWLEDGE BASES, EVENT LOGS & TENANT SETTINGS
# =============================================================================
class TgResourceTag(Base):
    """Tenant-scoped tag catalog for Telegram groups & channels (matches desktop tg_resource_categories)."""
    __tablename__ = "tg_resource_tags"
    __table_args__ = (
        UniqueConstraint("tenant_id", "name", name="uq_tg_resource_tags_tenant_name"),
        Index("idx_tg_resource_tags_tenant", "tenant_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    tenant_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=True, index=True)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    color: Mapped[str] = mapped_column(String(24), nullable=False, default="#0F6CBD")
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_system: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class TgResource(Base):
    __tablename__ = "tg_resources"
    __table_args__ = (Index("idx_tg_resources_tenant", "tenant_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    tenant_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=True, index=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    link: Mapped[str] = mapped_column(String(255), nullable=False)
    kind: Mapped[str] = mapped_column(String(24), nullable=False, default="group")  # group | channel | other
    language: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    member_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    permission: Mapped[str] = mapped_column(String(32), nullable=False, default="可发言")
    list_type: Mapped[str] = mapped_column(String(48), nullable=False, default="动态有效名单")
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    tags: Mapped[list] = mapped_column(JSONType, nullable=False, default=list)
    manual_policies: Mapped[list] = mapped_column(JSONType, nullable=False, default=list)
    ai_profile: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class KnowledgeBase(Base):
    __tablename__ = "knowledge_bases"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(180), nullable=False)
    items_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_default: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    model_label: Mapped[str] = mapped_column(String(80), nullable=False, default="内置 AI · Pro")
    content_text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    source_file_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("uploaded_files.id", ondelete="SET NULL"), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)


class EventLog(Base):
    __tablename__ = "event_logs"
    __table_args__ = (Index("idx_event_logs_tenant_created", "tenant_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    level: Mapped[str] = mapped_column(String(16), nullable=False, default="info")  # info | warn | error
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    details: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class TenantSetting(Base):
    __tablename__ = "tenant_settings"

    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), primary_key=True)
    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)


class ApiProfile(Base):
    __tablename__ = "api_profiles"
    __table_args__ = (Index("idx_api_profiles_tenant", "tenant_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    tenant_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=True, index=True)
    is_system: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    api_id: Mapped[int] = mapped_column(Integer, nullable=False)
    api_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    device_model: Mapped[str] = mapped_column(String(120), nullable=False, default="Desktop")
    system_version: Mapped[str] = mapped_column(String(80), nullable=False, default="Windows 10")
    app_version: Mapped[str] = mapped_column(String(80), nullable=False, default="6.7.8 x64")
    lang_code: Mapped[str] = mapped_column(String(24), nullable=False, default="en")
    system_lang_code: Mapped[str] = mapped_column(String(24), nullable=False, default="en")
    lang_pack: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    is_default: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)


class RiskTemplate(Base):
    __tablename__ = "risk_templates"
    __table_args__ = (Index("idx_risk_templates_tenant", "tenant_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    tenant_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=True, index=True)
    is_system: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    key: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    dm_hour: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    dm_day: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    dm_interval_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    join_day: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    gmsg_hour: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    gmsg_day: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cross_group_interval_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    passive_reply_unlimited: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    color: Mapped[str] = mapped_column(String(24), nullable=False, default="#0F6CBD")
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)


# =============================================================================
# 6. COMMERCIAL OPERATIONS: AGENTS, LICENSE CARDS, ORDERS, WITHDRAWALS & OPS
# =============================================================================
class AgentProfile(Base):
    """Partner / reseller profile supporting BOTH referral-commission and prepaid wholesale card modes."""
    __tablename__ = "agent_profiles"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False, index=True)
    code: Mapped[str] = mapped_column(String(32), unique=True, nullable=False, index=True)  # e.g. VIP88
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    mode: Mapped[str] = mapped_column(String(24), nullable=False, default="both")  # both | commission | wholesale
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="active")  # active | frozen
    first_order_rate: Mapped[float] = mapped_column(Float, nullable=False, default=0.30)
    renewal_rate: Mapped[float] = mapped_column(Float, nullable=False, default=0.20)
    wholesale_discount: Mapped[float] = mapped_column(Float, nullable=False, default=0.65)
    prepaid_balance_usdt: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    commission_balance_usdt: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    total_earned_usdt: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    total_withdrawn_usdt: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    usdt_trc20_address: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    support_contact: Mapped[str] = mapped_column(String(255), nullable=False, default="")  # shown to referred customers
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)


class LicenseCard(Base):
    """Redeemable activation / renewal / upgrade / quota-addon card generated by superadmin or wholesale agents."""
    __tablename__ = "license_cards"
    __table_args__ = (Index("idx_license_cards_status_agent", "status", "agent_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    batch_no: Mapped[str] = mapped_column(String(48), nullable=False, default="", index=True)
    card_type: Mapped[str] = mapped_column(String(24), nullable=False, default="renew")  # register | renew | upgrade | addon
    plan_code: Mapped[str] = mapped_column(String(32), nullable=False, default="pro")
    grant_days: Mapped[int] = mapped_column(Integer, nullable=False, default=30)
    addon_accounts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    addon_tasks: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    addon_members: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    face_value_usdt: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    wholesale_cost_usdt: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    agent_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("agent_profiles.id", ondelete="SET NULL"), nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="unused")  # unused | redeemed | revoked
    redeemed_by_tenant_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    redeemed_by_email: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    redeemed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    note: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class CommercialOrder(Base):
    """Unified revenue & billing ledger across direct USDT/CNY sales, card redemptions, and agent wholesale top-ups."""
    __tablename__ = "commercial_orders"
    __table_args__ = (Index("idx_commercial_orders_created", "created_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    order_no: Mapped[str] = mapped_column(String(48), unique=True, nullable=False, index=True)
    tenant_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    tenant_name: Mapped[str] = mapped_column(String(160), nullable=False, default="")
    agent_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("agent_profiles.id", ondelete="SET NULL"), nullable=True, index=True)
    order_type: Mapped[str] = mapped_column(String(32), nullable=False, default="renew")
    # register | renew | upgrade | addon | agent_topup | wholesale_card
    plan_code: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    grant_days: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    amount_usdt: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    amount_cny: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    currency: Mapped[str] = mapped_column(String(12), nullable=False, default="USDT")
    pay_method: Mapped[str] = mapped_column(String(32), nullable=False, default="usdt_trc20")
    # usdt_trc20 | card_redeem | manual_cny | prepaid_deduct
    tx_hash: Mapped[str] = mapped_column(String(160), nullable=False, default="")
    card_code: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="paid")  # paid | pending | refunded
    commission_usdt: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    operator_email: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class AgentCommissionLog(Base):
    """Immutable financial ledger for an agent's commissions, wholesale deductions, top-ups, and withdrawals."""
    __tablename__ = "agent_commission_logs"
    __table_args__ = (Index("idx_agent_comm_logs_agent_created", "agent_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    agent_id: Mapped[str] = mapped_column(String(36), ForeignKey("agent_profiles.id", ondelete="CASCADE"), nullable=False, index=True)
    order_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    tenant_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    tenant_name: Mapped[str] = mapped_column(String(160), nullable=False, default="")
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    # first_order | renewal | wholesale_deduct | wholesale_refund | topup | withdraw | withdraw_refund | adjust
    wallet: Mapped[str] = mapped_column(String(24), nullable=False, default="commission")  # commission | prepaid
    amount_usdt: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    balance_after_usdt: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    rate: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class AgentWithdrawal(Base):
    """Agent USDT-TRC20 commission withdrawal requests audited and paid by superadmin."""
    __tablename__ = "agent_withdrawals"
    __table_args__ = (Index("idx_agent_withdrawals_status", "status", "created_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    agent_id: Mapped[str] = mapped_column(String(36), ForeignKey("agent_profiles.id", ondelete="CASCADE"), nullable=False, index=True)
    agent_code: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    amount_usdt: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    usdt_address: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="pending")  # pending | paid | rejected
    tx_hash: Mapped[str] = mapped_column(String(160), nullable=False, default="")
    admin_note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    processed_by: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class SystemAnnouncement(Base):
    """Global announcements / maintenance notices displayed as top banners or login popups."""
    __tablename__ = "system_announcements"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False, default="")
    level: Mapped[str] = mapped_column(String(24), nullable=False, default="info")  # info | warn | danger
    display_mode: Mapped[str] = mapped_column(String(24), nullable=False, default="banner")  # banner | popup
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_by: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)


# All tenant-scoped tables protected by PostgreSQL Row-Level Security (RLS)
TENANT_RLS_TABLES: tuple[str, ...] = (
    "tenant_memberships",
    "subscriptions",
    "uploaded_files",
    "proxy_servers",
    "proxy_runtime_states",
    "api_profiles",
    "risk_templates",
    "account_groups",
    "accounts",
    "account_leases",
    "account_joined_groups",
    "tasks",
    "task_outbox_events",
    "task_run_records",
    "conversations",
    "conversation_messages",
    "contact_customers",
    "tg_resource_tags",
    "tg_resources",
    "knowledge_bases",
    "event_logs",
    "tenant_settings",
    "support_access_grants",
)
