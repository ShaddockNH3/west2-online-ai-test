"""异步任务业务服务：202 提交入队、越权查询与独立会话执行逻辑（供 ARQ 与 inline 模式复用）。"""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta
from typing import Any

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.clients.queue_client import QueueClient
from app.clients.storage_client import StorageClient
from app.core.exceptions import NotFoundError, PermissionDeniedError
from app.core.id_gen import generate_id
from app.core.logging import get_logger
from app.core.metrics import JOBS_TOTAL
from app.models.job import Job
from app.repositories.job_repo import JobRepository
from app.repositories.upload_repo import UploadSessionRepository
from app.repositories.video_repo import VideoRepository
from app.services.common import bump_popular_cache_version

logger = get_logger("job_service")


class JobService:
    def __init__(self, session: AsyncSession, queue_client: QueueClient | None = None) -> None:
        self.session = session
        self.queue_client = queue_client
        self.repo = JobRepository(session)

    async def create_job(self, *, user_id: int, task_type: str, payload: dict[str, Any]) -> Job:
        job = Job(
            id=generate_id(),
            user_id=user_id,
            task_type=task_type,
            payload_json=json.dumps(payload, ensure_ascii=False),
            status="pending",
        )
        try:
            await self.repo.create(job)
            await self.session.commit()
        except Exception:
            await self.session.rollback()
            raise

        JOBS_TOTAL.labels(task_type=task_type, status="pending").inc()
        if self.queue_client is not None:
            await self.queue_client.enqueue(job.id, task_type, payload)
        return job

    async def get_job(self, *, user_id: int, job_id: int) -> Job:
        job = await self.repo.get_by_id(job_id)
        if job is None:
            raise NotFoundError("异步任务不存在")
        if job.user_id != user_id:
            raise PermissionDeniedError("无权查询他人的异步任务")
        return job


async def execute_job_task(
    *,
    session_factory: async_sessionmaker[AsyncSession],
    redis: Redis | None,
    storage: StorageClient | None,
    job_id: int,
    task_type: str,
    payload: dict[str, Any],
    stale_upload_hours: int = 24,
) -> None:
    """独立会话执行异步任务，完整维护 pending -> running -> done/failed 状态机。"""
    async with session_factory() as db:
        repo = JobRepository(db)
        job = await repo.get_by_id(job_id)
        if job is None:
            logger.warning("job_not_found_for_exec", job_id=str(job_id))
            return
        await repo.update_status(job, status="running")
        await db.commit()
    JOBS_TOTAL.labels(task_type=task_type, status="running").inc()

    try:
        result = await _dispatch_task(
            session_factory=session_factory,
            redis=redis,
            storage=storage,
            task_type=task_type,
            payload=payload,
            stale_upload_hours=stale_upload_hours,
        )
        async with session_factory() as db:
            repo = JobRepository(db)
            job = await repo.get_by_id(job_id)
            if job is not None:
                await repo.update_status(
                    job,
                    status="done",
                    result_json=json.dumps(result, ensure_ascii=False),
                )
                await db.commit()
        JOBS_TOTAL.labels(task_type=task_type, status="done").inc()
    except Exception as exc:
        logger.error("job_execution_failed", job_id=str(job_id), error=str(exc))
        async with session_factory() as db:
            repo = JobRepository(db)
            job = await repo.get_by_id(job_id)
            if job is not None:
                await repo.update_status(job, status="failed", error_message=str(exc))
                await db.commit()
        JOBS_TOTAL.labels(task_type=task_type, status="failed").inc()


async def _dispatch_task(
    *,
    session_factory: async_sessionmaker[AsyncSession],
    redis: Redis | None,
    storage: StorageClient | None,
    task_type: str,
    payload: dict[str, Any],
    stale_upload_hours: int,
) -> dict[str, Any]:
    if task_type == "slow_demo":
        delay = min(float(payload.get("seconds", 0.2)), 5.0)
        await asyncio.sleep(max(0.0, delay))
        if payload.get("fail"):
            raise RuntimeError("按请求参数模拟任务失败")
        return {"slept_seconds": delay, "echo": payload.get("message", "ok")}

    if task_type == "video_summary":
        video_id = payload.get("video_id")
        return {"video_id": str(video_id), "summary": "已完成异步视频梗概分析（示例结果）"}

    if task_type == "recalc_video_counts":
        raw_vid = payload.get("video_id")
        video_id = int(raw_vid) if raw_vid is not None and str(raw_vid).isdigit() else None
        async with session_factory() as db:
            vrepo = VideoRepository(db)
            updated = await vrepo.recalc_counts(video_id)
            await db.commit()
        await bump_popular_cache_version(redis)
        return {"recalculated_videos": updated}

    if task_type == "cleanup_stale_uploads":
        cutoff = datetime.now(UTC) - timedelta(hours=stale_upload_hours)
        cleaned = 0
        async with session_factory() as db:
            urepo = UploadSessionRepository(db)
            stale_list = await urepo.list_stale(cutoff)
            for up in stale_list:
                if storage is not None:
                    await storage.cleanup_parts(up.id)
                await urepo.mark_status(up, "expired")
                cleaned += 1
            await db.commit()
        return {"cleaned_sessions": cleaned}

    raise ValueError(f"不支持的任务类型：{task_type}")
