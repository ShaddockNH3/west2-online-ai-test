"""社交关注业务服务：关注/取关、关注列表、粉丝列表与互关好友列表。"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequestError, ConflictError, NotFoundError
from app.core.id_gen import generate_id
from app.models.follow import Follow
from app.models.user import User
from app.repositories.follow_repo import FollowRepository
from app.repositories.user_repo import UserRepository
from app.services.common import validate_pagination


class FollowService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.user_repo = UserRepository(session)
        self.follow_repo = FollowRepository(session)

    async def relation_action(self, *, follower_id: int, to_user_id: int, action_type: int) -> bool:
        if action_type not in (1, 2):
            raise BadRequestError("action_type 仅支持 1（关注）或 2（取消关注）")
        if follower_id == to_user_id:
            raise BadRequestError("不能关注自己")

        target = await self.user_repo.get_by_id(to_user_id)
        if target is None:
            raise NotFoundError("目标用户不存在")

        existing = await self.follow_repo.get_pair(follower_id, to_user_id)
        try:
            if action_type == 1:
                if existing is not None:
                    raise ConflictError("已关注该用户，请勿重复关注")
                await self.follow_repo.create(
                    Follow(id=generate_id(), follower_id=follower_id, following_id=to_user_id)
                )
                await self.session.commit()
                return True
            if existing is None:
                await self.session.commit()
                return False
            await self.follow_repo.delete(existing)
            await self.session.commit()
            return False
        except Exception:
            await self.session.rollback()
            raise

    async def list_following(
        self, user_id: int, page_num: int, page_size: int
    ) -> tuple[list[User], int]:
        validate_pagination(page_num, page_size)
        return await self.follow_repo.list_following(user_id, page_num, page_size)

    async def list_followers(
        self, user_id: int, page_num: int, page_size: int
    ) -> tuple[list[User], int]:
        validate_pagination(page_num, page_size)
        return await self.follow_repo.list_followers(user_id, page_num, page_size)

    async def list_friends(
        self, user_id: int, page_num: int, page_size: int
    ) -> tuple[list[User], int]:
        validate_pagination(page_num, page_size)
        return await self.follow_repo.list_friends(user_id, page_num, page_size)
