"""点赞与评论相关 Schema。"""

from pydantic import BaseModel, ConfigDict

from app.schemas.common import DateTimeStr, SnowflakeId


class LikeActionData(BaseModel):
    liked: bool
    like_count: int


class CommentItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: SnowflakeId
    user_id: SnowflakeId
    video_id: SnowflakeId
    parent_id: SnowflakeId | None = None
    content: str
    like_count: int
    created_at: DateTimeStr


class CommentDeleteData(BaseModel):
    deleted_id: SnowflakeId
    deleted_count: int
