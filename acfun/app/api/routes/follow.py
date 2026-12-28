"""社交关系路由：关注/取关、关注列表、粉丝列表与互关好友列表。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Form, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_db
from app.models.user import User
from app.schemas.common import ApiResponse, PageData, ok
from app.schemas.follow import RelationActionData
from app.schemas.user import UserBrief
from app.services.common import parse_snowflake_id
from app.services.follow_service import FollowService

router = APIRouter(tags=["社交"])


@router.post("/relation/action", response_model=ApiResponse[RelationActionData])
async def relation_action(
    to_user_id: str = Form(...),
    action_type: int = Form(...),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    target_id = parse_snowflake_id(to_user_id, "to_user_id")
    service = FollowService(db)
    following = await service.relation_action(
        follower_id=current_user.id,
        to_user_id=target_id,
        action_type=action_type,
    )
    return ok(RelationActionData(following=following))


@router.get("/follow/list", response_model=ApiResponse[PageData[UserBrief]])
async def follow_list(
    user_id: str = Query(...),
    page_num: int = Query(default=1, ge=1),
    page_size: int = Query(default=10, ge=1, le=50),
    _: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    service = FollowService(db)
    items, total = await service.list_following(
        parse_snowflake_id(user_id, "user_id"), page_num, page_size
    )
    return ok(PageData(items=[UserBrief.model_validate(u) for u in items], total=total))


@router.get("/follower/list", response_model=ApiResponse[PageData[UserBrief]])
async def follower_list(
    user_id: str = Query(...),
    page_num: int = Query(default=1, ge=1),
    page_size: int = Query(default=10, ge=1, le=50),
    _: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    service = FollowService(db)
    items, total = await service.list_followers(
        parse_snowflake_id(user_id, "user_id"), page_num, page_size
    )
    return ok(PageData(items=[UserBrief.model_validate(u) for u in items], total=total))


@router.get("/friends/list", response_model=ApiResponse[PageData[UserBrief]])
async def friends_list(
    page_num: int = Query(default=1, ge=1),
    page_size: int = Query(default=10, ge=1, le=50),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    service = FollowService(db)
    items, total = await service.list_friends(current_user.id, page_num, page_size)
    return ok(PageData(items=[UserBrief.model_validate(u) for u in items], total=total))
