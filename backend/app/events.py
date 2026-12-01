"""In-process event fan-out for the dashboard WebSocket."""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import WebSocket


class ConnectionManager:
    def __init__(self) -> None:
        self._connections: set[WebSocket] = set()
        self._lock = asyncio.Lock()

    @property
    def count(self) -> int:
        return len(self._connections)

    async def connect(self, websocket: WebSocket) -> None:
        await websocket.accept()
        async with self._lock:
            self._connections.add(websocket)

    async def disconnect(self, websocket: WebSocket) -> None:
        async with self._lock:
            self._connections.discard(websocket)

    async def broadcast(self, payload: dict[str, Any]) -> None:
        async with self._lock:
            targets = list(self._connections)
        if not targets:
            return
        dead: list[WebSocket] = []
        for websocket in targets:
            try:
                await websocket.send_json(payload)
            except Exception:
                dead.append(websocket)
        if dead:
            async with self._lock:
                for websocket in dead:
                    self._connections.discard(websocket)


manager = ConnectionManager()


async def notify_job(job_id: str, **fields: Any) -> None:
    """Tell connected dashboards that a job changed.

    The payload is deliberately small. The frontend re-fetches the canonical
    record so WebSocket messages can never become a source of stale state.
    """

    await manager.broadcast({"type": "job_updated", "job_id": job_id, **fields})


async def notify_projects(project_id: str | None = None, **fields: Any) -> None:
    await manager.broadcast({"type": "project_updated", "project_id": project_id, **fields})


async def notify_system(**fields: Any) -> None:
    await manager.broadcast({"type": "system_updated", **fields})
