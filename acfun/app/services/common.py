"""共用工具：ID 解析、分页校验、扩展名校验与排行榜缓存版本号递增。"""

from __future__ import annotations

from pathlib import PurePosixPath

from redis.asyncio import Redis

from app.core.exceptions import BadRequestError
from app.core.logging import get_logger
from app.core.metrics import CACHE_OPERATIONS_TOTAL

POPULAR_VERSION_KEY = "acfun:video:popular:ver"
REFRESH_BLACKLIST_PREFIX = "acfun:auth:revoked:"

ALLOWED_VIDEO_EXTS = {".mp4", ".mov", ".webm"}
ALLOWED_IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp"}

_logger = get_logger("services.common")


def parse_snowflake_id(raw: str | int, field_name: str = "id") -> int:
    text = str(raw).strip()
    if not text.isdigit():
        raise BadRequestError(f"{field_name} 必须为数字 ID")
    value = int(text)
    if value <= 0:
        raise BadRequestError(f"{field_name} 必须大于 0")
    return value


def validate_pagination(page_num: int, page_size: int, max_size: int = 50) -> tuple[int, int]:
    if page_num < 1:
        raise BadRequestError("page_num 必须大于等于 1")
    if page_size < 1 or page_size > max_size:
        raise BadRequestError(f"page_size 必须在 1~{max_size} 之间")
    return page_num, page_size


def validate_extension(filename: str, allowed: set[str], label: str) -> str:
    ext = PurePosixPath(filename or "").suffix.lower()
    if ext not in allowed:
        raise BadRequestError(f"不支持的{label}格式：{ext or '无扩展名'}")
    return ext


async def bump_popular_cache_version(redis: Redis | None) -> None:
    """事务提交成功后递增排行榜缓存版本号（O(1) 逻辑失效，避免 KEYS * 阻塞 Redis）。"""
    if redis is None:
        return
    try:
        await redis.incr(POPULAR_VERSION_KEY)
        CACHE_OPERATIONS_TOTAL.labels(cache_name="popular", status="invalidated").inc()
    except Exception as exc:
        _logger.warning("popular_cache_invalidate_failed", error=str(exc))
