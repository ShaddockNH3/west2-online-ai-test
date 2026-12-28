"""互动路由：点赞（视频/评论）、点赞列表、评论/回复、评论列表与删除评论。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Form, Query
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_app_settings, get_current_user, get_db, get_redis
from app.core.config import Settings
from app.models.user import User
from app.schemas.common import ApiResponse, PageData, ok
from app.schemas.interaction import CommentDeleteData, CommentItem, LikeActionData
from app.schemas.video import VideoItem
from app.services.common import parse_snowflake_id
from app.services.interaction_service import InteractionService
from app.services.video_service import VideoService

router = APIRouter(tags=["互动"])


@router.post("/like/action", response_model=ApiResponse[LikeActionData])
async def like_action(
    video_id: str | None = Form(default=None),
    comment_id: str | None = Form(default=None),
    action_type: int = Form(...),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    redis: Redis | None = Depends(get_redis),
):
    vid = parse_snowflake_id(video_id, "video_id") if video_id else None
    cid = parse_snowflake_id(comment_id, "comment_id") if comment_id else None
    service = InteractionService(db, redis=redis)
    liked, count = await service.like_action(
        user_id=current_user.id,
        action_type=action_type,
        video_id=vid,
        comment_id=cid,
    )
    return ok(LikeActionData(liked=liked, like_count=count))


@router.get("/like/list", response_model=ApiResponse[PageData[VideoItem]])
async def like_list(
    user_id: str = Query(...),
    page_num: int = Query(default=1, ge=1),
    page_size: int = Query(default=10, ge=1, le=50),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
):
    service = VideoService(db, settings)
    items, total = await service.list_liked(
        parse_snowflake_id(user_id, "user_id"), page_num, page_size
    )
    return ok(PageData(items=[VideoItem.model_validate(v) for v in items], total=total))


@router.post("/comment/publish", response_model=ApiResponse[CommentItem], status_code=201)
async def publish_comment(
    video_id: str = Form(...),
    content: str = Form(...),
    comment_id: str | None = Form(default=None),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    redis: Redis | None = Depends(get_redis),
):
    vid = parse_snowflake_id(video_id, "video_id")
    pid = parse_snowflake_id(comment_id, "comment_id") if comment_id else None
    service = InteractionService(db, redis=redis)
    comment = await service.publish_comment(
        user_id=current_user.id,
        video_id=vid,
        content=content,
        parent_comment_id=pid,
    )
    return ok(CommentItem.model_validate(comment))


@router.get("/comment/list", response_model=ApiResponse[PageData[CommentItem]])
async def list_comments(
    video_id: str = Query(...),
    comment_id: str | None = Query(default=None),
    page_num: int = Query(default=1, ge=1),
    page_size: int = Query(default=10, ge=1, le=50),
    db: AsyncSession = Depends(get_db),
):
    vid = parse_snowflake_id(video_id, "video_id")
    pid = parse_snowflake_id(comment_id, "comment_id") if comment_id else None
    service = InteractionService(db)
    items, total = await service.list_comments(
        video_id=vid,
        parent_comment_id=pid,
        page_num=page_num,
        page_size=page_size,
    )
    return ok(PageData(items=[CommentItem.model_validate(c) for c in items], total=total))


@router.delete("/comment/delete", response_model=ApiResponse[CommentDeleteData])
async def delete_comment(
    comment_id: str = Query(...),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    redis: Redis | None = Depends(get_redis),
):
    cid = parse_snowflake_id(comment_id, "comment_id")
    service = InteractionService(db, redis=redis)
    deleted_count = await service.delete_comment(user_id=current_user.id, comment_id=cid)
    return ok(CommentDeleteData(deleted_id=cid, deleted_count=deleted_count))
