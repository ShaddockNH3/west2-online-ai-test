"""异步任务仓储。"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.job import Job


class JobRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(self, job: Job) -> Job:
        self.session.add(job)
        await self.session.flush()
        return job

    async def get_by_id(self, job_id: int) -> Job | None:
        stmt = select(Job).where(Job.id == job_id)
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def update_status(
        self,
        job: Job,
        *,
        status: str,
        result_json: str | None = None,
        error_message: str | None = None,
    ) -> Job:
        job.status = status
        if result_json is not None:
            job.result_json = result_json
        if error_message is not None:
            job.error_message = error_message
        await self.session.flush()
        return job
