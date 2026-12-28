"""视频业务服务：投稿、分片上传、发布列表、多条件 AND 搜索、视频流与排行榜三灾防护缓存。"""

from __future__ import annotations

import hashlib
import json
import random
from collections.abc import AsyncIterator
from datetime import UTC, datetime, time, timedelta
from pathlib import PurePosixPath
from typing import Any

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.clients.storage_client import StorageClient
from app.core.config import Settings
from app.core.exceptions import BadRequestError, NotFoundError, PermissionDeniedError
from app.core.id_gen import generate_id
from app.core.logging import get_logger
from app.core.metrics import CACHE_OPERATIONS_TOTAL
from app.core.redis import SingleFlight, get_versioned_cache, redis_lock
from app.models.video import UploadSession, Video
from app.repositories.upload_repo import UploadSessionRepository
from app.repositories.video_repo import VideoRepository
from app.services.common import (
    ALLOWED_IMAGE_EXTS,
    ALLOWED_VIDEO_EXTS,
    POPULAR_VERSION_KEY,
    bump_popular_cache_version,
    validate_extension,
    validate_pagination,
)

logger = get_logger("video_service")

# 进程内请求合并单例（跨请求防止同一热门 Key 击穿 DB）
_popular_singleflight = SingleFlight()


def _parse_date_boundary(raw: str | None, *, is_end: bool) -> datetime | None:
    if not raw or not raw.strip():
        return None
    text = raw.strip()
    try:
        # 仅包含 YYYY-MM-DD 时，end 边界推进到次日 00:00（配合 < 条件包含当天全天）
        if len(text) == 10 and text[4] == "-" and text[7] == "-":
            parsed_date = datetime.strptime(text, "%Y-%m-%d").date()
            base = datetime.combine(parsed_date, time.min, tzinfo=UTC)
            return base + timedelta(days=1) if is_end else base
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return dt
    except ValueError as exc:
        raise BadRequestError(f"日期格式不合法：{text}（示例：2026-12-28）") from exc


def _video_to_cache_dict(v: Video) -> dict[str, Any]:
    """预序列化为最终响应格式（id 为 str、时间已格式化），缓存命中零转换开销。"""
    return {
        "id": str(v.id),
        "user_id": str(v.user_id),
        "title": v.title,
        "description": v.description,
        "video_url": v.video_url,
        "cover_url": v.cover_url,
        "visit_count": v.visit_count,
        "like_count": v.like_count,
        "comment_count": v.comment_count,
        "created_at": v.created_at.strftime("%Y-%m-%d %H:%M:%S"),
    }


async def get_popular_videos_fast(
    *,
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    redis: Redis | None,
    page_num: int,
    page_size: int,
) -> dict[str, Any]:
    """高性能排行榜入口：Redis 命中时零 DB 会话借出、单次 Lua RTT 读取、直接返回预序列化信封。"""
    validate_pagination(page_num, page_size)

    async def _query_db() -> tuple[list[dict[str, Any]], int]:
        async with session_factory() as db:
            db_items, db_total = await VideoRepository(db).list_popular(page_num, page_size)
            return [_video_to_cache_dict(v) for v in db_items], db_total

    cacheable = redis is not None and page_num <= settings.ranking_cache_max_pages
    if not cacheable:
        items, total = await _query_db()
        return {"items": items, "total": total, "cache_hit": False, "source": "db"}

    assert redis is not None
    suffix = f":p{page_num}:s{page_size}"
    try:
        _, cache_key, cached = await get_versioned_cache(
            redis, POPULAR_VERSION_KEY, "acfun:video:popular:v", suffix
        )
        if cached is not None:
            payload = json.loads(cached)
            CACHE_OPERATIONS_TOTAL.labels(cache_name="popular", status="hit").inc()
            return {
                "items": payload["items"],
                "total": int(payload["total"]),
                "cache_hit": True,
                "source": "redis",
            }
    except Exception as exc:
        CACHE_OPERATIONS_TOTAL.labels(cache_name="popular", status="degraded").inc()
        logger.warning("popular_cache_read_degraded", error=str(exc))
        items, total = await _query_db()
        return {"items": items, "total": total, "cache_hit": False, "source": "db_fallback"}

    CACHE_OPERATIONS_TOTAL.labels(cache_name="popular", status="miss").inc()

    async def _load_and_fill() -> tuple[list[dict[str, Any]], int]:
        lock_key = f"{cache_key}:lock"
        async with redis_lock(redis, lock_key, ttl_ms=3000) as acquired:
            if acquired:
                try:
                    again = await redis.get(cache_key)
                    if again is not None:
                        data = json.loads(again)
                        return data["items"], int(data["total"])
                except Exception:
                    pass

            serialized, db_total = await _query_db()
            if db_total == 0:
                ttl = settings.ranking_cache_empty_ttl
            else:
                jitter = random.randint(
                    -settings.ranking_cache_jitter, settings.ranking_cache_jitter
                )
                ttl = max(5, settings.ranking_cache_ttl + jitter)
            if acquired:
                try:
                    await redis.set(
                        cache_key,
                        json.dumps(
                            {"items": serialized, "total": db_total},
                            ensure_ascii=False,
                            separators=(",", ":"),
                        ),
                        ex=ttl,
                    )
                except Exception as exc:
                    logger.warning("popular_cache_write_degraded", error=str(exc))
            return serialized, db_total

    loaded_items, loaded_total = await _popular_singleflight.do(cache_key, _load_and_fill)
    return {
        "items": loaded_items,
        "total": loaded_total,
        "cache_hit": False,
        "source": "db_refreshed",
    }


class VideoService:
    def __init__(
        self,
        session: AsyncSession,
        settings: Settings,
        redis: Redis | None = None,
        storage: StorageClient | None = None,
    ) -> None:
        self.session = session
        self.settings = settings
        self.redis = redis
        self.storage = storage
        self.video_repo = VideoRepository(session)
        self.upload_repo = UploadSessionRepository(session)

    async def publish(
        self,
        *,
        user_id: int,
        title: str,
        description: str,
        video_filename: str,
        video_content_type: str,
        video_chunks: AsyncIterator[bytes],
        cover_filename: str | None = None,
        cover_content_type: str | None = None,
        cover_chunks: AsyncIterator[bytes] | None = None,
    ) -> Video:
        if self.storage is None:
            raise BadRequestError("存储服务未配置")
        title = title.strip()
        if not 1 <= len(title) <= 120:
            raise BadRequestError("视频标题长度需在 1~120 个字符之间")

        vid_ext = validate_extension(video_filename, ALLOWED_VIDEO_EXTS, "视频")
        video_id = generate_id()
        video_url = await self.storage.save_stream(
            key=f"videos/{video_id}{vid_ext}",
            chunks=video_chunks,
            content_type=video_content_type or "video/mp4",
            max_bytes=self.settings.max_video_mb * 1024 * 1024,
        )

        cover_url = ""
        if cover_filename and cover_chunks is not None:
            cov_ext = validate_extension(cover_filename, ALLOWED_IMAGE_EXTS, "封面")
            cover_url = await self.storage.save_stream(
                key=f"covers/{video_id}{cov_ext}",
                chunks=cover_chunks,
                content_type=cover_content_type or "image/jpeg",
                max_bytes=self.settings.max_cover_mb * 1024 * 1024,
            )

        video = Video(
            id=video_id,
            user_id=user_id,
            title=title,
            description=description.strip(),
            video_url=video_url,
            cover_url=cover_url,
        )
        try:
            await self.video_repo.create(video)
            await self.session.commit()
        except Exception:
            await self.session.rollback()
            raise

        await bump_popular_cache_version(self.redis)
        return video

    async def list_by_user(
        self, user_id: int, page_num: int, page_size: int
    ) -> tuple[list[Video], int]:
        validate_pagination(page_num, page_size)
        return await self.video_repo.list_by_user(user_id, page_num, page_size)

    async def search(
        self,
        *,
        keywords: str | None,
        from_date: str | None,
        to_date: str | None,
        username: str | None,
        page_num: int,
        page_size: int,
    ) -> tuple[list[Video], int]:
        validate_pagination(page_num, page_size)
        from_dt = _parse_date_boundary(from_date, is_end=False)
        to_dt = _parse_date_boundary(to_date, is_end=True)
        if from_dt is not None and to_dt is not None and from_dt >= to_dt:
            raise BadRequestError("from_date 不能晚于 to_date")
        return await self.video_repo.search(
            keywords=keywords.strip() if keywords else None,
            from_dt=from_dt,
            to_dt=to_dt,
            username=username.strip() if username else None,
            page_num=page_num,
            page_size=page_size,
        )

    async def feed(self, latest_time_ms: int | None, limit: int) -> tuple[list[Video], int | None]:
        if not 1 <= limit <= 50:
            raise BadRequestError("limit 必须在 1~50 之间")
        latest_dt = None
        if latest_time_ms is not None:
            latest_dt = datetime.fromtimestamp(latest_time_ms / 1000, tz=UTC)
        items = await self.video_repo.list_feed(latest_dt, limit)
        next_time = int(items[-1].created_at.timestamp() * 1000) if items else None
        return items, next_time

    async def list_liked(
        self, user_id: int, page_num: int, page_size: int
    ) -> tuple[list[Video], int]:
        validate_pagination(page_num, page_size)
        return await self.video_repo.list_liked_by_user(user_id, page_num, page_size)

    async def get_popular(
        self, page_num: int, page_size: int
    ) -> tuple[list[dict[str, Any]], int, bool, str]:
        """保留实例方法接口（兼容直接调用 VideoService.get_popular）。"""
        validate_pagination(page_num, page_size)
        cacheable = self.redis is not None and page_num <= self.settings.ranking_cache_max_pages
        if not cacheable:
            items, total = await self.video_repo.list_popular(page_num, page_size)
            return [_video_to_cache_dict(v) for v in items], total, False, "db"

        assert self.redis is not None
        try:
            _, cache_key, cached = await get_versioned_cache(
                self.redis,
                POPULAR_VERSION_KEY,
                "acfun:video:popular:v",
                f":p{page_num}:s{page_size}",
            )
            if cached is not None:
                payload = json.loads(cached)
                CACHE_OPERATIONS_TOTAL.labels(cache_name="popular", status="hit").inc()
                return payload["items"], int(payload["total"]), True, "redis"
        except Exception as exc:
            CACHE_OPERATIONS_TOTAL.labels(cache_name="popular", status="degraded").inc()
            logger.warning("popular_cache_read_degraded", error=str(exc))
            items, total = await self.video_repo.list_popular(page_num, page_size)
            return [_video_to_cache_dict(v) for v in items], total, False, "db_fallback"

        CACHE_OPERATIONS_TOTAL.labels(cache_name="popular", status="miss").inc()
        db_items, db_total = await self.video_repo.list_popular(page_num, page_size)
        serialized = [_video_to_cache_dict(v) for v in db_items]
        ttl = (
            self.settings.ranking_cache_empty_ttl
            if db_total == 0
            else max(
                5,
                self.settings.ranking_cache_ttl
                + random.randint(
                    -self.settings.ranking_cache_jitter, self.settings.ranking_cache_jitter
                ),
            )
        )
        try:
            await self.redis.set(
                cache_key,
                json.dumps(
                    {"items": serialized, "total": db_total},
                    ensure_ascii=False,
                    separators=(",", ":"),
                ),
                ex=ttl,
            )
        except Exception as exc:
            logger.warning("popular_cache_write_degraded", error=str(exc))
        return serialized, db_total, False, "db_refreshed"

    # ---------------- Bonus：分片上传 ----------------

    async def init_multipart_upload(
        self,
        *,
        user_id: int,
        title: str,
        description: str,
        filename: str,
        total_size: int,
    ) -> UploadSession:
        max_bytes = self.settings.max_video_mb * 1024 * 1024
        if total_size <= 0 or total_size > max_bytes:
            raise BadRequestError(f"total_size 必须在 1~{max_bytes} 字节之间")
        ext = validate_extension(filename, ALLOWED_VIDEO_EXTS, "视频")
        safe_filename = PurePosixPath(filename.replace("\\", "/")).name[:255]
        upload_id = generate_id()
        session_obj = UploadSession(
            id=upload_id,
            user_id=user_id,
            title=title.strip(),
            description=description.strip(),
            filename=safe_filename,
            storage_key=f"videos/{upload_id}{ext}",
            total_size=total_size,
            part_size=self.settings.part_size_mb * 1024 * 1024,
            status="init",
            parts_json="[]",
        )
        try:
            await self.upload_repo.create(session_obj)
            await self.session.commit()
        except Exception:
            await self.session.rollback()
            raise
        return session_obj

    async def upload_part(
        self, *, user_id: int, upload_id: int, part_number: int, data: bytes
    ) -> tuple[int, str]:
        if self.storage is None:
            raise BadRequestError("存储服务未配置")
        if part_number < 1 or part_number > 10000:
            raise BadRequestError("part_number 必须在 1~10000 之间")
        if not data:
            raise BadRequestError("分片内容不能为空")

        up = await self.upload_repo.get_by_id(upload_id)
        if up is None:
            raise NotFoundError("上传会话不存在")
        if up.user_id != user_id:
            raise PermissionDeniedError("无权操作他人的上传会话")
        if up.status == "completed":
            raise BadRequestError("该上传会话已完成")
        if len(data) > up.part_size:
            raise BadRequestError("单个分片超过约定大小")

        size, etag = await self.storage.save_part(upload_id, part_number, data)
        if not etag:
            etag = hashlib.md5(data).hexdigest()

        parts: list[dict[str, Any]] = json.loads(up.parts_json or "[]")
        parts = [p for p in parts if p["part_number"] != part_number]
        parts.append({"part_number": part_number, "size": size, "etag": etag})
        parts.sort(key=lambda p: p["part_number"])
        up.parts_json = json.dumps(parts)
        up.status = "uploading"
        try:
            await self.session.commit()
        except Exception:
            await self.session.rollback()
            raise
        return size, etag

    async def complete_multipart_upload(self, *, user_id: int, upload_id: int) -> Video:
        if self.storage is None:
            raise BadRequestError("存储服务未配置")
        up = await self.upload_repo.get_by_id(upload_id)
        if up is None:
            raise NotFoundError("上传会话不存在")
        if up.user_id != user_id:
            raise PermissionDeniedError("无权操作他人的上传会话")
        if up.status == "completed":
            raise BadRequestError("该上传会话已完成")

        parts: list[dict[str, Any]] = json.loads(up.parts_json or "[]")
        if not parts:
            raise BadRequestError("尚未上传任何分片")

        part_numbers = [int(p["part_number"]) for p in parts]
        expected = list(range(1, len(part_numbers) + 1))
        if part_numbers != expected:
            raise BadRequestError("分片序号不连续，无法合并")

        actual_size = sum(int(p["size"]) for p in parts)
        if actual_size != up.total_size:
            raise BadRequestError(
                f"合并大小不匹配：期望 {up.total_size} 字节，实际 {actual_size} 字节"
            )

        video_url = await self.storage.compose_parts(
            upload_id=upload_id,
            part_numbers=part_numbers,
            dest_key=up.storage_key,
            content_type="video/mp4",
        )
        video = Video(
            id=upload_id,
            user_id=user_id,
            title=up.title,
            description=up.description,
            video_url=video_url,
            cover_url="",
        )
        try:
            await self.video_repo.create(video)
            await self.upload_repo.mark_status(up, "completed")
            await self.session.commit()
        except Exception:
            await self.session.rollback()
            raise

        await bump_popular_cache_version(self.redis)
        return video
