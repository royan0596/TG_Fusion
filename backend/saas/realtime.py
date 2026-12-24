from __future__ import annotations

import asyncio
from collections import defaultdict
from typing import Any

from fastapi import WebSocket


class TenantRealtimeHub:
    """Tenant-isolated WebSocket hub syncing PC & Mobile clients in real time."""

    def __init__(self) -> None:
        self._connections: dict[str, set[WebSocket]] = defaultdict(set)
        self._lock = asyncio.Lock()

    async def connect(self, tenant_id: str, ws: WebSocket) -> None:
        await ws.accept()
        async with self._lock:
            self._connections[tenant_id].add(ws)

    async def disconnect(self, tenant_id: str, ws: WebSocket) -> None:
        async with self._lock:
            bucket = self._connections.get(tenant_id)
            if bucket:
                bucket.discard(ws)
                if not bucket:
                    self._connections.pop(tenant_id, None)

    async def broadcast(self, tenant_id: str, event_type: str, payload: dict[str, Any] | None = None) -> None:
        async with self._lock:
            targets = list(self._connections.get(tenant_id, ()))
        if not targets:
            return
        message = {"type": event_type, "payload": payload or {}}
        dead: list[WebSocket] = []
        for ws in targets:
            try:
                await ws.send_json(message)
            except Exception:
                dead.append(ws)
        for ws in dead:
            await self.disconnect(tenant_id, ws)


realtime_hub = TenantRealtimeHub()
