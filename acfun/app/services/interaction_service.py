"""互动业务服务：点赞/取消（视频与评论）、评论/回复、评论列表与级联删除本人评论。"""

from __future__ import annotations

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import (
    BadRequestError,
    ConflictError,
    NotFoundError,
    PermissionDeniedError,
)
from app.core.id_gen import generate_id
from app.models.interaction import Comment, Like
from app.repositories.comment_repo import CommentRepository
from app.repositories.like_repo import LikeRepository
from app.repositories.video_repo import VideoRepository
from app.services.common import bump_popular_cache_version, validate_pagination


class InteractionService:
    def __init__(
        self,
        session: AsyncSession,
        redis: Redis | None = None,
    ) -> None:
        self.session = session
        self.redis = redis
        self.video_repo = VideoRepository(session)
        self.like_repo = LikeRepository(session)
        self.comment_repo = CommentRepository(session)

    async def like_action(
        self,
        *,
        user_id: int,
        action_type: int,
        video_id: int | None = None,
        comment_id: int | None = None,
    ) -> tuple[bool, int]:
        if (video_id is None) == (comment_id is None):
            raise BadRequestError("video_id 与 comment_id 必须且只能提供一个")
        if action_type not in (1, 2):
            raise BadRequestError("action_type 仅支持 1（点赞）或 2（取消点赞）")

        if video_id is not None:
            liked, count, changed = await self._like_video(user_id, video_id, action_type)
            if changed:
                await bump_popular_cache_version(self.redis)
            return liked, count
        assert comment_id is not None
        return await self._like_comment(user_id, comment_id, action_type)

    async def _like_video(
        self, user_id: int, video_id: int, action_type: int
    ) -> tuple[bool, int, bool]:
        video = await self.video_repo.get_by_id(video_id)
        if video is None:
            raise NotFoundError("视频不存在")

        existing = await self.like_repo.get_video_like(user_id, video_id)
        try:
            if action_type == 1:
                if existing is not None:
                    raise ConflictError("已点赞该视频，请勿重复点赞")
                await self.like_repo.create(
                    Like(id=generate_id(), user_id=user_id, video_id=video_id)
                )
                count = await self.video_repo.incr_like_count(video_id, 1)
                await self.session.commit()
                return True, count, True
            if existing is None:
                await self.session.commit()
                return False, video.like_count, False
            await self.like_repo.delete(existing)
            count = await self.video_repo.incr_like_count(video_id, -1)
            await self.session.commit()
            return False, count, True
        except Exception:
            await self.session.rollback()
            raise

    async def _like_comment(
        self, user_id: int, comment_id: int, action_type: int
    ) -> tuple[bool, int]:
        comment = await self.comment_repo.get_by_id(comment_id)
        if comment is None:
            raise NotFoundError("评论不存在")

        existing = await self.like_repo.get_comment_like(user_id, comment_id)
        try:
            if action_type == 1:
                if existing is not None:
                    raise ConflictError("已点赞该评论，请勿重复点赞")
                await self.like_repo.create(
                    Like(id=generate_id(), user_id=user_id, comment_id=comment_id)
                )
                count = await self.comment_repo.incr_like_count(comment_id, 1)
                await self.session.commit()
                return True, count
            if existing is None:
                await self.session.commit()
                return False, comment.like_count
            await self.like_repo.delete(existing)
            count = await self.comment_repo.incr_like_count(comment_id, -1)
            await self.session.commit()
            return False, count
        except Exception:
            await self.session.rollback()
            raise

    async def publish_comment(
        self,
        *,
        user_id: int,
        video_id: int,
        content: str,
        parent_comment_id: int | None = None,
    ) -> Comment:
        content = content.strip()
        if not 1 <= len(content) <= 500:
            raise BadRequestError("评论长度需在 1~500 个字符之间")

        video = await self.video_repo.get_by_id(video_id)
        if video is None:
            raise NotFoundError("视频不存在")

        if parent_comment_id is not None:
            parent = await self.comment_repo.get_by_id(parent_comment_id)
            if parent is None:
                raise NotFoundError("父评论不存在")
            if parent.video_id != video_id:
                raise BadRequestError("不允许跨视频回复评论")

        comment = Comment(
            id=generate_id(),
            user_id=user_id,
            video_id=video_id,
            parent_id=parent_comment_id,
            content=content,
        )
        try:
            await self.comment_repo.create(comment)
            await self.video_repo.incr_comment_count(video_id, 1)
            await self.session.commit()
        except Exception:
            await self.session.rollback()
            raise

        await bump_popular_cache_version(self.redis)
        return comment

    async def list_comments(
        self,
        *,
        video_id: int,
        parent_comment_id: int | None,
        page_num: int,
        page_size: int,
    ) -> tuple[list[Comment], int]:
        validate_pagination(page_num, page_size)
        return await self.comment_repo.list_by_video(
            video_id=video_id,
            parent_id=parent_comment_id,
            page_num=page_num,
            page_size=page_size,
        )

    async def delete_comment(self, *, user_id: int, comment_id: int) -> int:
        comment = await self.comment_repo.get_by_id(comment_id)
        if comment is None:
            raise NotFoundError("评论不存在")
        if comment.user_id != user_id:
            raise PermissionDeniedError("无权删除他人的评论")

        video_id = comment.video_id
        all_ids = await self.comment_repo.collect_descendant_ids(comment_id)
        try:
            await self.like_repo.delete_by_comment_ids(all_ids)
            deleted_count = await self.comment_repo.delete_by_ids(all_ids)
            await self.video_repo.incr_comment_count(video_id, -deleted_count)
            await self.session.commit()
        except Exception:
            await self.session.rollback()
            raise

        await bump_popular_cache_version(self.redis)
        return deleted_count
