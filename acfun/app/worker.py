"""ARQ 独立 Worker 入口：消费 Redis 队列执行异步任务与周期校准清理。"""

from __future__ import annotations

from typing import Any

from arq.connections import RedisSettings

from app.clients.storage_client import create_storage_client
from app.core.config import get_settings
from app.core.db import create_engine, create_session_factory
from app.core.id_gen import init_id_generator
from app.core.logging import get_logger, setup_logging
from app.core.redis import create_redis_client
from app.services.job_service import execute_job_task

logger = get_logger("worker")


async def startup(ctx: dict[str, Any]) -> None:
    settings = get_settings()
    setup_logging(debug=settings.debug)
    init_id_generator(settings.worker_id)
    engine = create_engine(settings)
    ctx["settings"] = settings
    ctx["engine"] = engine
    ctx["session_factory"] = create_session_factory(engine)
    ctx["redis"] = create_redis_client(settings)
    ctx["storage"] = create_storage_client(settings)
    logger.info("arq_worker_started")


async def shutdown(ctx: dict[str, Any]) -> None:
    redis = ctx.get("redis")
    engine = ctx.get("engine")
    if redis is not None:
        await redis.aclose()
    if engine is not None:
        await engine.dispose()
    logger.info("arq_worker_stopped")


async def run_acfun_job(
    ctx: dict[str, Any], job_id: int, task_type: str, payload: dict[str, Any]
) -> None:
    settings = ctx["settings"]
    await execute_job_task(
        session_factory=ctx["session_factory"],
        redis=ctx["redis"],
        storage=ctx["storage"],
        job_id=job_id,
        task_type=task_type,
        payload=payload,
        stale_upload_hours=settings.stale_upload_hours,
    )


class WorkerSettings:
    functions = [run_acfun_job]
    on_startup = startup
    on_shutdown = shutdown
    redis_settings = RedisSettings.from_dsn(get_settings().redis_url)
    max_jobs = 10
    job_timeout = 300
