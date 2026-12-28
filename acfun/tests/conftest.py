"""pytest 公共 Fixture：隔离的 SQLite 异步库、FakeRedis、local 存储与 inline 队列。"""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import fakeredis.aioredis
import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.clients.llm_client import LLMClient
from app.clients.queue_client import QueueClient
from app.clients.storage_client import LocalStorageClient
from app.core.config import Settings
from app.core.db import create_engine, create_session_factory
from app.core.id_gen import init_id_generator
from app.main import create_app
from app.models import Base
from app.services.job_service import execute_job_task
from app.services.ws_service import WsRoomHub


@pytest_asyncio.fixture
async def test_env(tmp_path: Path):
    init_id_generator(1)
    db_file = tmp_path / "test.db"
    upload_dir = tmp_path / "uploads"
    cfg = Settings(
        app_env="test",
        debug=False,
        database_url=f"sqlite+aiosqlite:///{db_file}",
        storage_backend="local",
        upload_dir=str(upload_dir),
        job_queue_mode="inline",
        jwt_secret_key="test-secret-key-for-unit-tests-only-123456",
        rate_limit_enabled=False,
        llm_base_url="",
        llm_api_key="",
    )
    app = create_app(cfg)
    engine = create_engine(cfg)
    session_factory = create_session_factory(engine)
    fake_redis = fakeredis.aioredis.FakeRedis(decode_responses=True)
    http_client = httpx.AsyncClient()
    storage = LocalStorageClient(upload_dir)
    ws_hub = WsRoomHub()

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async def _inline_runner(job_id: int, task_type: str, payload: dict) -> None:
        await execute_job_task(
            session_factory=session_factory,
            redis=fake_redis,
            storage=storage,
            job_id=job_id,
            task_type=task_type,
            payload=payload,
        )

    app.state.settings = cfg
    app.state.engine = engine
    app.state.session_factory = session_factory
    app.state.redis = fake_redis
    app.state.http_client = http_client
    app.state.storage = storage
    app.state.ws_hub = ws_hub
    app.state.llm_client = LLMClient(cfg, http_client)
    app.state.queue = QueueClient(mode="inline", inline_runner=_inline_runner)

    try:
        yield app, fake_redis, session_factory
    finally:
        await http_client.aclose()
        await fake_redis.aclose()
        await engine.dispose()


@pytest_asyncio.fixture
async def client(test_env) -> AsyncIterator[httpx.AsyncClient]:
    app, _, _ = test_env
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac


@pytest_asyncio.fixture
async def app_instance(test_env) -> FastAPI:
    app, _, _ = test_env
    return app


@pytest.fixture
def ws_sync_client(tmp_path: Path):
    """WebSocket 同步 TestClient Fixture（独立临时库）。"""
    import asyncio

    init_id_generator(1)
    db_file = tmp_path / "ws.db"
    cfg = Settings(
        app_env="test",
        debug=False,
        database_url=f"sqlite+aiosqlite:///{db_file}",
        storage_backend="local",
        upload_dir=str(tmp_path / "uploads"),
        job_queue_mode="inline",
        jwt_secret_key="ws-test-secret-key-for-unit-tests-only-123",
        rate_limit_enabled=False,
    )
    app = create_app(cfg)
    # 预先建表供 TestClient lifespan 外使用
    engine = create_engine(cfg)

    async def _init():
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        await engine.dispose()

    asyncio.run(_init())

    with TestClient(app) as tc:
        # 使用 FakeRedis 替代真实 Redis，确保无本地 Redis 也能测完整 WS 流程
        app.state.redis = fakeredis.aioredis.FakeRedis(decode_responses=True)
        yield tc


async def register_and_login(
    client: httpx.AsyncClient, username: str, password: str = "secret123"
) -> dict:
    """辅助函数：注册并登录，返回 {user_id, access_token, refresh_token, headers}。"""
    reg = await client.post("/user/register", data={"username": username, "password": password})
    assert reg.status_code == 201, reg.text
    login = await client.post("/user/login", data={"username": username, "password": password})
    assert login.status_code == 200, login.text
    data = login.json()["data"]
    return {
        "user_id": data["user"]["id"],
        "username": username,
        "access_token": data["access_token"],
        "refresh_token": data["refresh_token"],
        "headers": {"Access-Token": data["access_token"]},
    }
