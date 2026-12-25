from __future__ import annotations

from collections.abc import AsyncGenerator
import uuid

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from saas.config import DATABASE_URL
from saas.models import Base, TENANT_RLS_TABLES


def build_engine(database_url: str | None = None) -> AsyncEngine:
    url = database_url or DATABASE_URL
    kwargs: dict = {"echo": False, "future": True}
    if url.startswith("postgresql"):
        kwargs["pool_pre_ping"] = True
        kwargs["pool_size"] = 10
        kwargs["max_overflow"] = 20
    return create_async_engine(url, **kwargs)


engine: AsyncEngine = build_engine()
SessionLocal = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)


def configure_database(database_url: str) -> AsyncEngine:
    """Rebind global async engine (primarily for automated tests)."""
    global engine, SessionLocal
    engine = build_engine(database_url)
    SessionLocal = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    return engine


def is_postgres_session(session: AsyncSession) -> bool:
    bind = session.get_bind()
    return bind is not None and bind.dialect.name == "postgresql"


async def set_tenant_context(session: AsyncSession, tenant_id: str) -> None:
    """Activate PostgreSQL Row-Level Security scope for the current transaction."""
    if not is_postgres_session(session):
        return
    # Validate UUID strictly before setting session GUC
    parsed = str(uuid.UUID(tenant_id))
    await session.execute(
        text("SELECT set_config('app.current_tenant_id', :tid, true)"),
        {"tid": parsed},
    )


async def clear_tenant_context(session: AsyncSession) -> None:
    """Clear transaction-scoped tenant GUC (used strictly inside verified superadmin endpoints)."""
    if not is_postgres_session(session):
        return
    await session.execute(text("SELECT set_config('app.current_tenant_id', '', true)"))


async def apply_postgres_rls(target_engine: AsyncEngine | None = None) -> None:
    """Enable PostgreSQL Row-Level Security policies on every tenant-scoped table."""
    eng = target_engine or engine
    if eng.dialect.name != "postgresql":
        return
    async with eng.begin() as conn:
        for table in TENANT_RLS_TABLES:
            await conn.execute(text(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY"))
            await conn.execute(text(f"DROP POLICY IF EXISTS tenant_isolation ON {table}"))
            if table in {"proxy_servers", "api_profiles", "risk_templates"}:
                await conn.execute(
                    text(
                        f"CREATE POLICY tenant_isolation ON {table} "
                        "USING (current_setting('app.current_tenant_id', true) IS NULL "
                        "OR current_setting('app.current_tenant_id', true) = '' "
                        "OR tenant_id = current_setting('app.current_tenant_id', true) "
                        "OR is_system = TRUE) "
                        "WITH CHECK (current_setting('app.current_tenant_id', true) IS NULL "
                        "OR current_setting('app.current_tenant_id', true) = '' "
                        "OR (tenant_id = current_setting('app.current_tenant_id', true) AND is_system = FALSE))"
                    )
                )
            elif table in {"tg_resources", "tg_resource_tags"}:
                await conn.execute(
                    text(
                        f"CREATE POLICY tenant_isolation ON {table} "
                        "USING (tenant_id IS NULL "
                        "OR current_setting('app.current_tenant_id', true) IS NULL "
                        "OR current_setting('app.current_tenant_id', true) = '' "
                        "OR tenant_id = current_setting('app.current_tenant_id', true)) "
                        "WITH CHECK ("
                        "(tenant_id IS NULL AND (current_setting('app.current_tenant_id', true) IS NULL "
                        "OR current_setting('app.current_tenant_id', true) = '')) "
                        "OR (tenant_id = current_setting('app.current_tenant_id', true) "
                        "AND current_setting('app.current_tenant_id', true) IS NOT NULL "
                        "AND current_setting('app.current_tenant_id', true) != ''))"
                    )
                )
            else:
                await conn.execute(
                    text(
                        f"CREATE POLICY tenant_isolation ON {table} "
                        f"USING (current_setting('app.current_tenant_id', true) IS NULL "
                        f"OR current_setting('app.current_tenant_id', true) = '' "
                        f"OR tenant_id = current_setting('app.current_tenant_id', true))"
                    )
                )


async def _apply_incremental_columns(target_engine: AsyncEngine) -> None:
    """Safely add newly introduced columns on existing dev/prod PostgreSQL tables."""
    if target_engine.dialect.name != "postgresql":
        return
    stmts = [
        "ALTER TABLE tg_resources ALTER COLUMN tenant_id DROP NOT NULL",
        "ALTER TABLE tg_resource_tags ALTER COLUMN tenant_id DROP NOT NULL",
        "ALTER TABLE proxy_servers ADD COLUMN IF NOT EXISTS last_test_result TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE proxy_servers ADD COLUMN IF NOT EXISTS handshake_ms INTEGER NOT NULL DEFAULT 0",
        "ALTER TABLE proxy_servers ADD COLUMN IF NOT EXISTS subscription_nodes JSONB NOT NULL DEFAULT '[]'::jsonb",
        "ALTER TABLE proxy_servers ADD COLUMN IF NOT EXISTS is_system BOOLEAN NOT NULL DEFAULT FALSE",
        "ALTER TABLE accounts ADD COLUMN IF NOT EXISTS api_id INTEGER NOT NULL DEFAULT 2040",
        "ALTER TABLE accounts ADD COLUMN IF NOT EXISTS api_hash VARCHAR(128) NOT NULL DEFAULT 'b18441a1ff607e10a989891a5462e627'",
        "ALTER TABLE accounts ADD COLUMN IF NOT EXISTS session_format VARCHAR(24) NOT NULL DEFAULT 'string'",
        "ALTER TABLE accounts ADD COLUMN IF NOT EXISTS proxy_node_key VARCHAR(255) NOT NULL DEFAULT ''",
        "ALTER TABLE accounts ADD COLUMN IF NOT EXISTS message_notifications_enabled BOOLEAN NOT NULL DEFAULT TRUE",
        "ALTER TABLE accounts ADD COLUMN IF NOT EXISTS ai_persona JSONB NOT NULL DEFAULT '{}'::jsonb",
        "ALTER TABLE conversations ADD COLUMN IF NOT EXISTS account_id VARCHAR(36)",
        "ALTER TABLE conversations ADD COLUMN IF NOT EXISTS peer_tg_id VARCHAR(64) NOT NULL DEFAULT ''",
        "ALTER TABLE conversations ADD COLUMN IF NOT EXISTS meta JSONB NOT NULL DEFAULT '{}'::jsonb",
        "ALTER TABLE conversation_messages ADD COLUMN IF NOT EXISTS meta JSONB NOT NULL DEFAULT '{}'::jsonb",
        "ALTER TABLE tg_resources ADD COLUMN IF NOT EXISTS kind VARCHAR(24) NOT NULL DEFAULT 'group'",
        "ALTER TABLE tg_resources ADD COLUMN IF NOT EXISTS language VARCHAR(32) NOT NULL DEFAULT ''",
        "ALTER TABLE tg_resources ADD COLUMN IF NOT EXISTS note TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE tg_resources ADD COLUMN IF NOT EXISTS manual_policies JSONB NOT NULL DEFAULT '[]'::jsonb",
        "ALTER TABLE tg_resources ADD COLUMN IF NOT EXISTS ai_profile JSONB NOT NULL DEFAULT '{}'::jsonb",
        "ALTER TABLE contact_customers ADD COLUMN IF NOT EXISTS telegram_user_id VARCHAR(64) NOT NULL DEFAULT ''",
        "ALTER TABLE contact_customers ADD COLUMN IF NOT EXISTS phone VARCHAR(48) NOT NULL DEFAULT ''",
        "ALTER TABLE contact_customers ADD COLUMN IF NOT EXISTS language_code VARCHAR(32) NOT NULL DEFAULT ''",
        "ALTER TABLE contact_customers ADD COLUMN IF NOT EXISTS bio TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE contact_customers ADD COLUMN IF NOT EXISTS tags JSONB NOT NULL DEFAULT '[]'::jsonb",
        "ALTER TABLE contact_customers ADD COLUMN IF NOT EXISTS hit_count INTEGER NOT NULL DEFAULT 0",
        "ALTER TABLE contact_customers ADD COLUMN IF NOT EXISTS hit_records JSONB NOT NULL DEFAULT '[]'::jsonb",
        "ALTER TABLE contact_customers ADD COLUMN IF NOT EXISTS groups_seen JSONB NOT NULL DEFAULT '[]'::jsonb",
        "ALTER TABLE contact_customers ADD COLUMN IF NOT EXISTS can_message BOOLEAN",
        "ALTER TABLE contact_customers ADD COLUMN IF NOT EXISTS can_message_reason TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE contact_customers ADD COLUMN IF NOT EXISTS can_invite BOOLEAN",
        "ALTER TABLE contact_customers ADD COLUMN IF NOT EXISTS can_invite_reason TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE contact_customers ADD COLUMN IF NOT EXISTS is_premium BOOLEAN NOT NULL DEFAULT FALSE",
        "ALTER TABLE contact_customers ADD COLUMN IF NOT EXISTS last_seen_at VARCHAR(64) NOT NULL DEFAULT ''",
        "ALTER TABLE contact_customers ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS is_superadmin BOOLEAN NOT NULL DEFAULT FALSE",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS disabled_reason TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS last_login_at TIMESTAMPTZ",
        "ALTER TABLE tenants ADD COLUMN IF NOT EXISTS suspended_reason TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE tenants ADD COLUMN IF NOT EXISTS referred_by_agent_id VARCHAR(36)",
        "ALTER TABLE tenants ADD COLUMN IF NOT EXISTS extra_accounts INTEGER NOT NULL DEFAULT 0",
        "ALTER TABLE tenants ADD COLUMN IF NOT EXISTS extra_running_tasks INTEGER NOT NULL DEFAULT 0",
        "ALTER TABLE tenants ADD COLUMN IF NOT EXISTS extra_members INTEGER NOT NULL DEFAULT 0",
        "ALTER TABLE tenants ADD COLUMN IF NOT EXISTS addon_expires_at TIMESTAMPTZ",
        "ALTER TABLE tenant_memberships ADD COLUMN IF NOT EXISTS permissions_override JSONB NOT NULL DEFAULT '{}'::jsonb",
        "ALTER TABLE plans ADD COLUMN IF NOT EXISTS max_members INTEGER NOT NULL DEFAULT 1",
        "ALTER TABLE plans ADD COLUMN IF NOT EXISTS price_usdt DOUBLE PRECISION NOT NULL DEFAULT 0",
        "ALTER TABLE subscriptions ADD COLUMN IF NOT EXISTS quota_overrides JSONB NOT NULL DEFAULT '{}'::jsonb",
        "ALTER TABLE subscriptions ADD COLUMN IF NOT EXISTS ai_tokens_month VARCHAR(16) NOT NULL DEFAULT ''",
        "ALTER TABLE invite_codes ADD COLUMN IF NOT EXISTS agent_id VARCHAR(36)",
        "ALTER TABLE proxy_servers ADD COLUMN IF NOT EXISTS allowed_plans JSONB NOT NULL DEFAULT '[]'::jsonb",
    ]
    async with target_engine.begin() as conn:
        for sql in stmts:
            await conn.execute(text(sql))


async def init_schema(target_engine: AsyncEngine | None = None) -> None:
    eng = target_engine or engine
    async with eng.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    await _apply_incremental_columns(eng)
    await apply_postgres_rls(eng)


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    async with SessionLocal() as session:
        yield session
