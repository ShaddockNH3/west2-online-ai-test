"""视频仓储（含多条件 AND 搜索、游标视频流、热门排行与原子计数）。"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import case, desc, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.interaction import Comment, Like
from app.models.user import User
from app.models.video import Video


def _escape_like(value: str) -> str:
    """转义 LIKE 通配符，防止用户输入 % / _ 破坏筛选语义。"""
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


class VideoRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(self, video: Video) -> Video:
        self.session.add(video)
        await self.session.flush()
        return video

    async def get_by_id(self, video_id: int) -> Video | None:
        stmt = select(Video).where(Video.id == video_id)
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def list_by_user(
        self, user_id: int, page_num: int, page_size: int
    ) -> tuple[list[Video], int]:
        offset = (page_num - 1) * page_size
        count_stmt = select(func.count(Video.id)).where(Video.user_id == user_id)
        total = int((await self.session.execute(count_stmt)).scalar_one())
        stmt = (
            select(Video)
            .where(Video.user_id == user_id)
            .order_by(desc(Video.created_at), desc(Video.id))
            .offset(offset)
            .limit(page_size)
        )
        items = list((await self.session.execute(stmt)).scalars().all())
        return items, total

    async def search(
        self,
        *,
        keywords: str | None,
        from_dt: datetime | None,
        to_dt: datetime | None,
        username: str | None,
        page_num: int,
        page_size: int,
    ) -> tuple[list[Video], int]:
        conditions = []
        if keywords:
            pattern = f"%{_escape_like(keywords)}%"
            conditions.append(
                Video.title.ilike(pattern, escape="\\")
                | Video.description.ilike(pattern, escape="\\")
            )
        if from_dt is not None:
            conditions.append(Video.created_at >= from_dt)
        if to_dt is not None:
            conditions.append(Video.created_at < to_dt)

        base_stmt = select(Video)
        count_stmt = select(func.count(Video.id))
        if username:
            base_stmt = base_stmt.join(User, Video.user_id == User.id)
            count_stmt = count_stmt.join(User, Video.user_id == User.id)
            conditions.append(User.username == username)

        if conditions:
            base_stmt = base_stmt.where(*conditions)
            count_stmt = count_stmt.where(*conditions)

        total = int((await self.session.execute(count_stmt)).scalar_one())
        offset = (page_num - 1) * page_size
        stmt = (
            base_stmt.order_by(desc(Video.created_at), desc(Video.id))
            .offset(offset)
            .limit(page_size)
        )
        items = list((await self.session.execute(stmt)).scalars().all())
        return items, total

    async def list_popular(self, page_num: int, page_size: int) -> tuple[list[Video], int]:
        total = int((await self.session.execute(select(func.count(Video.id)))).scalar_one())
        hot_score = Video.like_count * 3 + Video.comment_count * 5 + Video.visit_count
        offset = (page_num - 1) * page_size
        stmt = (
            select(Video)
            .order_by(desc(hot_score), desc(Video.created_at), desc(Video.id))
            .offset(offset)
            .limit(page_size)
        )
        items = list((await self.session.execute(stmt)).scalars().all())
        return items, total

    async def list_feed(self, latest_dt: datetime | None, limit: int) -> list[Video]:
        stmt = select(Video)
        if latest_dt is not None:
            stmt = stmt.where(Video.created_at < latest_dt)
        stmt = stmt.order_by(desc(Video.created_at), desc(Video.id)).limit(limit)
        return list((await self.session.execute(stmt)).scalars().all())

    async def list_liked_by_user(
        self, user_id: int, page_num: int, page_size: int
    ) -> tuple[list[Video], int]:
        count_stmt = select(func.count(Like.id)).where(
            Like.user_id == user_id, Like.video_id.is_not(None)
        )
        total = int((await self.session.execute(count_stmt)).scalar_one())
        offset = (page_num - 1) * page_size
        stmt = (
            select(Video)
            .join(Like, Like.video_id == Video.id)
            .where(Like.user_id == user_id, Like.video_id.is_not(None))
            .order_by(desc(Like.created_at), desc(Like.id))
            .offset(offset)
            .limit(page_size)
        )
        items = list((await self.session.execute(stmt)).scalars().all())
        return items, total

    async def incr_like_count(self, video_id: int, delta: int) -> int:
        """单条 UPDATE ... RETURNING 原子增减计数（省去二次 SELECT 往返与竞态）。"""
        if delta >= 0:
            expr = Video.like_count + delta
        else:
            step = abs(delta)
            expr = case((Video.like_count > step, Video.like_count - step), else_=0)
        stmt = (
            update(Video)
            .where(Video.id == video_id)
            .values(like_count=expr)
            .returning(Video.like_count)
        )
        result = await self.session.execute(stmt)
        await self.session.flush()
        return int(result.scalar_one())

    async def incr_comment_count(self, video_id: int, delta: int) -> int:
        """单条 UPDATE ... RETURNING 原子增减评论数。"""
        if delta >= 0:
            expr = Video.comment_count + delta
        else:
            step = abs(delta)
            expr = case((Video.comment_count > step, Video.comment_count - step), else_=0)
        stmt = (
            update(Video)
            .where(Video.id == video_id)
            .values(comment_count=expr)
            .returning(Video.comment_count)
        )
        result = await self.session.execute(stmt)
        await self.session.flush()
        return int(result.scalar_one())

    async def recalc_counts(self, video_id: int | None = None) -> int:
        """批量 GROUP BY 聚合校准（O(1) 读查询，仅更新真正存在偏差的视频，消除 3N+1）。"""
        video_stmt = select(Video.id, Video.like_count, Video.comment_count)
        like_stmt = (
            select(Like.video_id, func.count(Like.id))
            .where(Like.video_id.is_not(None))
            .group_by(Like.video_id)
        )
        comment_stmt = select(Comment.video_id, func.count(Comment.id)).group_by(Comment.video_id)
        if video_id is not None:
            video_stmt = video_stmt.where(Video.id == video_id)
            like_stmt = like_stmt.where(Like.video_id == video_id)
            comment_stmt = comment_stmt.where(Comment.video_id == video_id)

        videos = list((await self.session.execute(video_stmt)).all())
        like_map = {int(k): int(v) for k, v in (await self.session.execute(like_stmt)).all()}
        comment_map = {int(k): int(v) for k, v in (await self.session.execute(comment_stmt)).all()}

        updated = 0
        for vid, cur_likes, cur_comments in videos:
            new_likes = like_map.get(int(vid), 0)
            new_comments = comment_map.get(int(vid), 0)
            if cur_likes != new_likes or cur_comments != new_comments:
                await self.session.execute(
                    update(Video)
                    .where(Video.id == vid)
                    .values(like_count=new_likes, comment_count=new_comments)
                )
                updated += 1
        await self.session.flush()
        return updated
