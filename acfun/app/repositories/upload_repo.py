"""分片上传会话仓储。"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.video import UploadSession


class UploadSessionRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(self, upload_session: UploadSession) -> UploadSession:
        self.session.add(upload_session)
        await self.session.flush()
        return upload_session

    async def get_by_id(self, upload_id: int) -> UploadSession | None:
        stmt = select(UploadSession).where(UploadSession.id == upload_id)
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def list_stale(self, before: datetime) -> list[UploadSession]:
        stmt = select(UploadSession).where(
            UploadSession.status.in_(["init", "uploading"]),
            UploadSession.updated_at < before,
        )
        return list((await self.session.execute(stmt)).scalars().all())

    async def mark_status(self, upload_session: UploadSession, status: str) -> UploadSession:
        upload_session.status = status
        await self.session.flush()
        return upload_session
