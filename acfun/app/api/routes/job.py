"""异步任务路由：202 提交入队与状态查询。"""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, Path
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_db, get_queue
from app.clients.queue_client import QueueClient
from app.models.user import User
from app.schemas.common import ApiResponse, ok
from app.schemas.job import JobCreateData, JobCreateRequest, JobItem
from app.services.common import parse_snowflake_id
from app.services.job_service import JobService

router = APIRouter(prefix="/api/jobs", tags=["异步任务"])


@router.post("", response_model=ApiResponse[JobCreateData], status_code=202)
async def create_job(
    body: JobCreateRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    queue: QueueClient | None = Depends(get_queue),
):
    job = await JobService(db, queue_client=queue).create_job(
        user_id=current_user.id,
        task_type=body.task_type,
        payload=body.payload,
    )
    return ok(JobCreateData(job_id=job.id, status=job.status))


@router.get("/{job_id}", response_model=ApiResponse[JobItem])
async def get_job(
    job_id: str = Path(...),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    jid = parse_snowflake_id(job_id, "job_id")
    job = await JobService(db).get_job(user_id=current_user.id, job_id=jid)
    result = json.loads(job.result_json) if job.result_json else None
    return ok(
        JobItem(
            job_id=job.id,
            task_type=job.task_type,
            status=job.status,
            result=result,
            error=job.error_message,
            created_at=job.created_at,
            updated_at=job.updated_at,
        )
    )
