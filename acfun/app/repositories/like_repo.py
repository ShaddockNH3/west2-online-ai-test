"""点赞仓储（支持视频与评论互斥点赞）。"""

from __future__ import annotations

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ConflictError
from app.models.interaction import Like


class LikeRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_video_like(self, user_id: int, video_id: int) -> Like | None:
        stmt = select(Like).where(Like.user_id == user_id, Like.video_id == video_id)
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def get_comment_like(self, user_id: int, comment_id: int) -> Like | None:
        stmt = select(Like).where(Like.user_id == user_id, Like.comment_id == comment_id)
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def create(self, like: Like) -> Like:
        self.session.add(like)
        try:
            await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError("已点赞，请勿重复操作") from exc
        return like

    async def delete(self, like: Like) -> None:
        await self.session.delete(like)
        await self.session.flush()

    async def delete_by_comment_ids(self, comment_ids: list[int]) -> None:
        if not comment_ids:
            return
        await self.session.execute(delete(Like).where(Like.comment_id.in_(comment_ids)))
        await self.session.flush()
