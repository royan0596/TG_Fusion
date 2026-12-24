from __future__ import annotations

from contextlib import asynccontextmanager
import platform

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from sqlalchemy import text

from saas.commerce import expiry_scheduler
from saas.config import CORS_ORIGINS, FRONTEND_DIST_DIR, UPLOAD_ROOT
import saas.database as saas_db
from saas.deps import _resolve_token
from saas.realtime import realtime_hub
from saas.routers.admin import router as admin_router
from saas.routers.agent import router as agent_router
from saas.routers.auth import router as auth_router
from saas.routers.workspace import router as workspace_router
from saas.runtime.proxy_engine import (
    proxy_gateway,
    resolve_cross_platform_singbox,
    shutdown_all_tenant_gateways,
    system_proxy_probe,
)
from saas.runtime.task_engine import task_executor
from saas.runtime.telegram_pool import telegram_pool
from saas.seed import ensure_default_plans
from saas.uploads import router as uploads_router


@asynccontextmanager
async def lifespan(_app: FastAPI):
    UPLOAD_ROOT.mkdir(parents=True, exist_ok=True)
    await saas_db.init_schema()
    async with saas_db.SessionLocal() as db:
        await ensure_default_plans(db)
        await db.commit()
    system_proxy_probe.start()
    expiry_scheduler.start()
    try:
        yield
    finally:
        await expiry_scheduler.stop()
        await system_proxy_probe.stop()
        await task_executor.shutdown_all()
        await telegram_pool.shutdown_all()
        shutdown_all_tenant_gateways()


def create_saas_app() -> FastAPI:
    app = FastAPI(
        title="星核引擎 StarCore Cloud SaaS API",
        version="1.0.0",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=CORS_ORIGINS,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
    )

    app.include_router(auth_router)
    app.include_router(admin_router)
    app.include_router(agent_router)
    app.include_router(workspace_router)
    app.include_router(uploads_router)

    @app.get("/api/saas/health")
    async def health() -> dict:
        db_ok = True
        try:
            async with saas_db.SessionLocal() as db:
                await db.execute(text("SELECT 1"))
        except Exception:
            db_ok = False
        sb_bin = resolve_cross_platform_singbox()
        gw = proxy_gateway.get_stats()
        return {
            "ok": db_ok,
            "service": "starcore-cloud-saas",
            "dialect": saas_db.engine.dialect.name,
            "rls_enabled": saas_db.engine.dialect.name == "postgresql",
            "upload_mode": "cloud_multipart",
            "platform": platform.system(),
            "arch": platform.machine(),
            "sing_box_available": sb_bin is not None,
            "proxy_gateway_mode": gw["mode"],
            "proxy_gateway_port": gw["socks_port"],
            "active_proxy_routes": gw["active_routes"],
        }

    @app.websocket("/ws/tenant")
    async def tenant_ws(websocket: WebSocket):
        token = websocket.query_params.get("token")
        try:
            async with saas_db.SessionLocal() as db:
                ctx = await _resolve_token(token, db)
        except Exception:
            await websocket.close(code=4401)
            return

        await realtime_hub.connect(ctx.tenant_id, websocket)
        try:
            await websocket.send_json({"type": "connected", "tenant_id": ctx.tenant_id})
            while True:
                msg = await websocket.receive_text()
                if msg == "ping":
                    await websocket.send_text("pong")
        except WebSocketDisconnect:
            pass
        finally:
            await realtime_hub.disconnect(ctx.tenant_id, websocket)

    @app.get("/{full_path:path}")
    async def serve_spa(full_path: str):
        if full_path.startswith("api/") or full_path.startswith("ws/"):
            raise HTTPException(status_code=404, detail="Not found")
        index_html = FRONTEND_DIST_DIR / "index.html"
        if index_html.is_file():
            candidate = (FRONTEND_DIST_DIR / full_path).resolve()
            if full_path and str(candidate).startswith(str(FRONTEND_DIST_DIR.resolve())) and candidate.is_file():
                return FileResponse(candidate)
            return FileResponse(index_html)
        return {
            "service": "starcore-cloud-saas",
            "message": "Frontend not built yet. Run `npm --prefix frontend run saas:build` or open Vite dev server.",
        }

    return app


app = create_saas_app()
