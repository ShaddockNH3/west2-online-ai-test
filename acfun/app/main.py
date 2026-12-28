"""FastAPI 应用装配入口（只负责装配 lifespan、中间件、异常映射与路由注册）。"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from arq import create_pool
from arq.connections import RedisSettings
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.api.errors import register_exception_handlers
from app.api.middleware import RequestContextMiddleware
from app.api.routes import auth, chat, follow, health, interaction, job, video, ws
from app.clients.llm_client import LLMClient
from app.clients.queue_client import QueueClient
from app.clients.storage_client import create_storage_client
from app.core.config import Settings, get_settings
from app.core.db import create_engine, create_session_factory
from app.core.id_gen import init_id_generator
from app.core.logging import get_logger, setup_logging
from app.core.redis import create_redis_client
from app.services.job_service import execute_job_task
from app.services.ws_service import WsRoomHub

logger = get_logger("main")


def create_app(settings: Settings | None = None) -> FastAPI:
    cfg = settings or get_settings()
    setup_logging(debug=cfg.debug)
    init_id_generator(cfg.worker_id)
    if cfg.app_env == "prod" and cfg.jwt_secret_key.startswith("change-me"):
        logger.warning(
            "insecure_default_jwt_secret",
            hint="当前处于 prod 模式但仍在使用默认 JWT_SECRET_KEY，请在 .env 中替换为随机长密钥",
        )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.settings = cfg
        engine = create_engine(cfg)
        session_factory = create_session_factory(engine)
        redis = create_redis_client(cfg)
        http_client = httpx.AsyncClient()
        storage = create_storage_client(cfg)
        ws_hub = WsRoomHub()

        arq_pool = None
        if cfg.job_queue_mode == "arq":
            try:
                arq_pool = await create_pool(RedisSettings.from_dsn(cfg.redis_url))
            except Exception as exc:
                logger.warning("arq_pool_init_failed_fallback_inline", error=str(exc))

        async def _inline_runner(job_id: int, task_type: str, payload: dict) -> None:
            await execute_job_task(
                session_factory=session_factory,
                redis=redis,
                storage=storage,
                job_id=job_id,
                task_type=task_type,
                payload=payload,
                stale_upload_hours=cfg.stale_upload_hours,
            )

        queue_mode = "arq" if arq_pool is not None else "inline"
        app.state.engine = engine
        app.state.session_factory = session_factory
        app.state.redis = redis
        app.state.http_client = http_client
        app.state.storage = storage
        app.state.ws_hub = ws_hub
        app.state.llm_client = LLMClient(cfg, http_client)
        app.state.queue = QueueClient(
            mode=queue_mode, arq_pool=arq_pool, inline_runner=_inline_runner
        )

        if cfg.storage_backend == "minio":
            try:
                await storage.ensure_ready()
            except Exception as exc:
                logger.warning("minio_init_warning", error=str(exc))
        else:
            await storage.ensure_ready()

        logger.info("app_started", env=cfg.app_env, storage=cfg.storage_backend, queue=queue_mode)
        try:
            yield
        finally:
            if arq_pool is not None:
                await arq_pool.aclose()
            await http_client.aclose()
            await redis.aclose()
            await engine.dispose()
            logger.info("app_stopped")

    app = FastAPI(
        title=cfg.app_name,
        version="0.1.0",
        description="AcFun 视频网站后端（标准三层架构 + PostgreSQL + 雪花 ID + Redis + ARQ + MinIO + SSE + WebSocket）",
        lifespan=lifespan,
    )

    app.add_middleware(RequestContextMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["Access-Token", "Refresh-Token", "X-Request-Id"],
    )

    register_exception_handlers(app)

    if cfg.storage_backend == "local":
        cfg.upload_path.mkdir(parents=True, exist_ok=True)
        app.mount("/uploads", StaticFiles(directory=str(cfg.upload_path)), name="uploads")

    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(video.router)
    app.include_router(interaction.router)
    app.include_router(follow.router)
    app.include_router(chat.router)
    app.include_router(ws.router)
    app.include_router(job.router)

    return app


app = create_app()
