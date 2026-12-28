"""Redis 异步连接池、SingleFlight 请求合并与分布式短锁。"""

from __future__ import annotations

import asyncio
import weakref
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager, suppress
from typing import Any
from uuid import uuid4

from redis.asyncio import Redis

from app.core.config import Settings
from app.core.metrics import CACHE_OPERATIONS_TOTAL


def create_redis_client(settings: Settings) -> Redis:
    """创建带短超时保护的 Redis 异步客户端。"""
    return Redis.from_url(
        settings.redis_url,
        decode_responses=True,
        socket_timeout=settings.redis_socket_timeout,
        socket_connect_timeout=settings.redis_socket_timeout,
    )


class SingleFlight:
    """进程内请求合并器：热点 Key 过期瞬间只允许一个协程回源重建缓存。"""

    def __init__(self) -> None:
        self._in_flight: dict[str, asyncio.Future[Any]] = {}

    async def do(
        self,
        key: str,
        coro_func: Callable[[], Awaitable[Any]],
        cache_name: str = "popular",
    ) -> Any:
        existing = self._in_flight.get(key)
        if existing is not None:
            CACHE_OPERATIONS_TOTAL.labels(cache_name=cache_name, status="coalesced").inc()
            return await asyncio.shield(existing)

        loop = asyncio.get_running_loop()
        future: asyncio.Future[Any] = loop.create_future()
        self._in_flight[key] = future
        try:
            result = await coro_func()
            if not future.done():
                future.set_result(result)
            return result
        except BaseException as exc:
            if not future.done():
                future.set_exception(exc)
            raise
        finally:
            if self._in_flight.get(key) is future:
                self._in_flight.pop(key, None)


_UNLOCK_LUA = """
if redis.call("get", KEYS[1]) == ARGV[1] then
    return redis.call("del", KEYS[1])
else
    return 0
end
"""


_GET_VERSIONED_LUA = """
local ver = redis.call("get", KEYS[1])
if not ver then
    ver = "0"
end
local key = ARGV[1] .. ver .. ARGV[2]
local val = redis.call("get", key)
return {ver, key, val}
"""


_lua_unsupported_clients: weakref.WeakSet[Any] = weakref.WeakSet()


async def get_versioned_cache(
    redis: Redis, version_key: str, key_prefix: str, key_suffix: str
) -> tuple[str, str, str | None]:
    """单次 Redis RTT 读取版本号与对应缓存值（不支持 Lua 时记住回退标志，避免重复报错）。"""
    skip_lua = False
    try:
        skip_lua = redis in _lua_unsupported_clients
    except TypeError:
        skip_lua = False

    if not skip_lua:
        try:
            res = await redis.eval(_GET_VERSIONED_LUA, 1, version_key, key_prefix, key_suffix)
            ver = str(res[0]) if res[0] is not None else "0"
            cache_key = str(res[1])
            val = res[2]
            return ver, cache_key, (str(val) if val is not None else None)
        except Exception as exc:
            if "unknown command" in str(exc).lower():
                with suppress(TypeError):
                    _lua_unsupported_clients.add(redis)
            else:
                raise
    ver = await redis.get(version_key) or "0"
    cache_key = f"{key_prefix}{ver}{key_suffix}"
    val = await redis.get(cache_key)
    return ver, cache_key, val


@asynccontextmanager
async def redis_lock(redis: Redis, lock_key: str, ttl_ms: int = 3000) -> AsyncIterator[bool]:
    """轻量 Redis 分布式短锁（SET NX PX + Lua 安全释放）。"""
    token = uuid4().hex
    acquired = False
    try:
        acquired = bool(await redis.set(lock_key, token, nx=True, px=ttl_ms))
    except Exception:
        acquired = False
    try:
        yield acquired
    finally:
        if acquired:
            with suppress(Exception):
                await redis.eval(_UNLOCK_LUA, 1, lock_key, token)
