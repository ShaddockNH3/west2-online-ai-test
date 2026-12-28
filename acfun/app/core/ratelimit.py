"""基于 Redis 有序集合的滑动窗口限流（Redis 异常时放行降级，避免阻断正常请求）。"""

from __future__ import annotations

import time
from uuid import uuid4

from redis.asyncio import Redis

from app.core.exceptions import RateLimitError
from app.core.logging import get_logger

logger = get_logger("ratelimit")


async def check_rate_limit(
    redis: Redis | None,
    key: str,
    limit: int,
    window_seconds: int = 60,
    enabled: bool = True,
) -> None:
    """检查并记录当前滑动窗口请求次数，超限抛出 RateLimitError。"""
    if not enabled or redis is None or limit <= 0:
        return
    now_ms = int(time.time() * 1000)
    window_start = now_ms - window_seconds * 1000
    member = f"{now_ms}:{uuid4().hex[:8]}"
    redis_key = f"acfun:rl:{key}"
    try:
        pipe = redis.pipeline()
        pipe.zremrangebyscore(redis_key, 0, window_start)
        pipe.zadd(redis_key, {member: now_ms})
        pipe.zcard(redis_key)
        pipe.expire(redis_key, window_seconds + 5)
        results = await pipe.execute()
        count = int(results[2])
    except Exception as exc:
        logger.warning("rate_limit_degraded", key=key, error=str(exc))
        return

    if count > limit:
        raise RateLimitError(f"请求过于频繁，请在 {window_seconds} 秒后重试")
