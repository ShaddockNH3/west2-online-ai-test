"""运维探针与 Prometheus 指标路由。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Response
from fastapi.responses import JSONResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db, get_redis, get_storage
from app.clients.storage_client import StorageClient
from app.services.health_service import HealthService

router = APIRouter(tags=["运维与监控"])


@router.get("/health")
async def health():
    return {"status": "ok"}


@router.get("/health/ready")
async def health_ready(
    db: AsyncSession = Depends(get_db),
    redis: Redis | None = Depends(get_redis),
    storage: StorageClient | None = Depends(get_storage),
):
    ready, checks = await HealthService(db, redis, storage).check_ready()
    payload = {"status": "ready" if ready else "not_ready", "checks": checks}
    return JSONResponse(status_code=200 if ready else 503, content=payload)


@router.get("/metrics")
async def metrics():
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)
