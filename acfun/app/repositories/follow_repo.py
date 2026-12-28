"""社交关注关系仓储（关注列表、粉丝列表、互关好友列表）。"""

from __future__ import annotations

from sqlalchemy import desc, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.core.exceptions import ConflictError
from app.models.follow import Follow
from app.models.user import User


class FollowRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_pair(self, follower_id: int, following_id: int) -> Follow | None:
        stmt = select(Follow).where(
            Follow.follower_id == follower_id, Follow.following_id == following_id
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def create(self, follow: Follow) -> Follow:
        self.session.add(follow)
        try:
            await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError("已关注该用户，请勿重复操作") from exc
        return follow

    async def delete(self, follow: Follow) -> None:
        await self.session.delete(follow)
        await self.session.flush()

    async def list_following(
        self, user_id: int, page_num: int, page_size: int
    ) -> tuple[list[User], int]:
        count_stmt = select(func.count(Follow.id)).where(Follow.follower_id == user_id)
        total = int((await self.session.execute(count_stmt)).scalar_one())
        offset = (page_num - 1) * page_size
        stmt = (
            select(User)
            .join(Follow, Follow.following_id == User.id)
            .where(Follow.follower_id == user_id)
            .order_by(desc(Follow.created_at), desc(Follow.id))
            .offset(offset)
            .limit(page_size)
        )
        return list((await self.session.execute(stmt)).scalars().all()), total

    async def list_followers(
        self, user_id: int, page_num: int, page_size: int
    ) -> tuple[list[User], int]:
        count_stmt = select(func.count(Follow.id)).where(Follow.following_id == user_id)
        total = int((await self.session.execute(count_stmt)).scalar_one())
        offset = (page_num - 1) * page_size
        stmt = (
            select(User)
            .join(Follow, Follow.follower_id == User.id)
            .where(Follow.following_id == user_id)
            .order_by(desc(Follow.created_at), desc(Follow.id))
            .offset(offset)
            .limit(page_size)
        )
        return list((await self.session.execute(stmt)).scalars().all()), total

    async def list_friends(
        self, user_id: int, page_num: int, page_size: int
    ) -> tuple[list[User], int]:
        f1 = aliased(Follow)
        f2 = aliased(Follow)
        count_stmt = (
            select(func.count(User.id))
            .join(f1, (f1.following_id == User.id) & (f1.follower_id == user_id))
            .join(f2, (f2.follower_id == User.id) & (f2.following_id == user_id))
        )
        total = int((await self.session.execute(count_stmt)).scalar_one())
        offset = (page_num - 1) * page_size
        stmt = (
            select(User)
            .join(f1, (f1.following_id == User.id) & (f1.follower_id == user_id))
            .join(f2, (f2.follower_id == User.id) & (f2.following_id == user_id))
            .order_by(desc(f1.created_at), desc(User.id))
            .offset(offset)
            .limit(page_size)
        )
        return list((await self.session.execute(stmt)).scalars().all()), total
