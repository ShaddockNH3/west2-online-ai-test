"""健康检查业务服务：真实探测 DB、Redis 与对象存储。"""

from __future__ import annotations

from typing import Any

from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.storage_client import StorageClient


class HealthService:
    def __init__(
        self,
        session: AsyncSession,
        redis: Redis | None,
        storage: StorageClient | None = None,
    ) -> None:
        self.session = session
        self.redis = redis
        self.storage = storage

    async def check_ready(self) -> tuple[bool, dict[str, Any]]:
        checks: dict[str, Any] = {}
        ready = True

        try:
            await self.session.execute(text("SELECT 1"))
            checks["db"] = {"ok": True}
        except Exception as exc:
            ready = False
            checks["db"] = {"ok": False, "error": str(exc)}

        if self.redis is None:
            ready = False
            checks["redis"] = {"ok": False, "error": "Redis 未初始化"}
        else:
            try:
                await self.redis.ping()
                checks["redis"] = {"ok": True}
            except Exception as exc:
                ready = False
                checks["redis"] = {"ok": False, "error": str(exc)}

        if self.storage is not None:
            storage_ok = await self.storage.ping()
            checks["storage"] = {"ok": storage_ok, "backend": self.storage.backend_name}
            if not storage_ok and self.storage.backend_name == "minio":
                ready = False

        return ready, checks
