"""评论仓储（含楼中楼子回复查询、级联删评论与原子点赞计数）。"""

from __future__ import annotations

from sqlalchemy import case, delete, desc, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.interaction import Comment


class CommentRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(self, comment: Comment) -> Comment:
        self.session.add(comment)
        await self.session.flush()
        return comment

    async def get_by_id(self, comment_id: int) -> Comment | None:
        stmt = select(Comment).where(Comment.id == comment_id)
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def list_by_video(
        self,
        video_id: int,
        parent_id: int | None,
        page_num: int,
        page_size: int,
    ) -> tuple[list[Comment], int]:
        where_clause = [Comment.video_id == video_id]
        if parent_id is None:
            where_clause.append(Comment.parent_id.is_(None))
        else:
            where_clause.append(Comment.parent_id == parent_id)

        count_stmt = select(func.count(Comment.id)).where(*where_clause)
        total = int((await self.session.execute(count_stmt)).scalar_one())
        offset = (page_num - 1) * page_size
        order = (
            (desc(Comment.created_at), desc(Comment.id))
            if parent_id is None
            else (Comment.created_at.asc(), Comment.id.asc())
        )
        stmt = select(Comment).where(*where_clause).order_by(*order).offset(offset).limit(page_size)
        items = list((await self.session.execute(stmt)).scalars().all())
        return items, total

    async def collect_descendant_ids(self, root_id: int) -> list[int]:
        """收集当前评论及其所有后代回复 ID（BFS 兼容 PostgreSQL 与 SQLite）。"""
        collected: list[int] = [root_id]
        frontier: list[int] = [root_id]
        while frontier:
            stmt = select(Comment.id).where(Comment.parent_id.in_(frontier))
            children = list((await self.session.execute(stmt)).scalars().all())
            new_children = [cid for cid in children if cid not in collected]
            if not new_children:
                break
            collected.extend(new_children)
            frontier = new_children
        return collected

    async def delete_by_ids(self, comment_ids: list[int]) -> int:
        if not comment_ids:
            return 0
        await self.session.execute(delete(Comment).where(Comment.id.in_(comment_ids)))
        await self.session.flush()
        return len(comment_ids)

    async def incr_like_count(self, comment_id: int, delta: int) -> int:
        """单条 UPDATE ... RETURNING 原子增减评论点赞数。"""
        if delta >= 0:
            expr = Comment.like_count + delta
        else:
            step = abs(delta)
            expr = case((Comment.like_count > step, Comment.like_count - step), else_=0)
        result = await self.session.execute(
            update(Comment)
            .where(Comment.id == comment_id)
            .values(like_count=expr)
            .returning(Comment.like_count)
        )
        await self.session.flush()
        return int(result.scalar_one())
