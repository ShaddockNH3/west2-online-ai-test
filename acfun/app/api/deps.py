"""FastAPI Depends 依赖装配：Session、Redis、存储、队列、LLM 与当前登录用户。"""

from __future__ import annotations

from collections.abc import AsyncIterator

from fastapi import Depends, Header, Request
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.clients.llm_client import LLMClient
from app.clients.queue_client import QueueClient
from app.clients.storage_client import StorageClient
from app.core.config import Settings
from app.core.exceptions import UnauthorizedError
from app.core.ratelimit import check_rate_limit
from app.models.user import User
from app.services.auth_service import AuthService
from app.services.ws_service import WsRoomHub


def get_app_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_session_factory(request: Request) -> async_sessionmaker[AsyncSession]:
    return request.app.state.session_factory


async def get_db(
    session_factory: async_sessionmaker[AsyncSession] = Depends(get_session_factory),
) -> AsyncIterator[AsyncSession]:
    async with session_factory() as session:
        yield session


def get_redis(request: Request) -> Redis | None:
    return getattr(request.app.state, "redis", None)


def get_storage(request: Request) -> StorageClient | None:
    return getattr(request.app.state, "storage", None)


def get_queue(request: Request) -> QueueClient | None:
    return getattr(request.app.state, "queue", None)


def get_llm_client(request: Request) -> LLMClient:
    return request.app.state.llm_client


def get_ws_hub(request: Request) -> WsRoomHub:
    return request.app.state.ws_hub


def extract_access_token(
    access_token_header: str | None = Header(default=None, alias="Access-Token"),
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> str:
    if access_token_header and access_token_header.strip():
        return access_token_header.strip()
    if authorization and authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()
        if token:
            return token
    raise UnauthorizedError("缺少 Access-Token")


def extract_refresh_token(
    refresh_token_header: str | None = Header(default=None, alias="Refresh-Token"),
) -> str:
    if refresh_token_header and refresh_token_header.strip():
        return refresh_token_header.strip()
    raise UnauthorizedError("缺少 Refresh-Token")


async def get_current_user(
    token: str = Depends(extract_access_token),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
    redis: Redis | None = Depends(get_redis),
) -> User:
    auth_service = AuthService(db, settings, redis=redis)
    return await auth_service.get_current_user(token)


async def limit_login(
    request: Request,
    redis: Redis | None = Depends(get_redis),
    settings: Settings = Depends(get_app_settings),
) -> None:
    client_ip = request.client.host if request.client else "unknown"
    await check_rate_limit(
        redis,
        f"login:{client_ip}",
        limit=settings.rate_limit_login_per_min,
        enabled=settings.rate_limit_enabled,
    )


async def limit_chat(
    current_user: User = Depends(get_current_user),
    redis: Redis | None = Depends(get_redis),
    settings: Settings = Depends(get_app_settings),
) -> None:
    await check_rate_limit(
        redis,
        f"chat:{current_user.id}",
        limit=settings.rate_limit_chat_per_min,
        enabled=settings.rate_limit_enabled,
    )


async def limit_upload(
    current_user: User = Depends(get_current_user),
    redis: Redis | None = Depends(get_redis),
    settings: Settings = Depends(get_app_settings),
) -> None:
    await check_rate_limit(
        redis,
        f"upload:{current_user.id}",
        limit=settings.rate_limit_upload_per_min,
        enabled=settings.rate_limit_enabled,
    )


async def iter_upload_file(upload_file, chunk_size: int = 1024 * 1024):
    """按 1MB 分块流式读取上传文件，避免大视频一次性读入内存。"""
    while True:
        chunk = await upload_file.read(chunk_size)
        if not chunk:
            break
        yield chunk
