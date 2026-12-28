"""视频与分片上传相关 Schema。"""

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.common import DateTimeStr, SnowflakeId


class VideoItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: SnowflakeId
    user_id: SnowflakeId
    title: str
    description: str
    video_url: str
    cover_url: str
    visit_count: int
    like_count: int
    comment_count: int
    created_at: DateTimeStr


class PopularVideoPage(BaseModel):
    items: list[VideoItem]
    total: int
    cache_hit: bool
    source: str


class FeedPage(BaseModel):
    items: list[VideoItem]
    next_time: int | None = None


class UploadInitRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=120)
    description: str = Field(default="", max_length=2000)
    filename: str = Field(..., min_length=1, max_length=255)
    total_size: int = Field(..., ge=1)


class UploadInitData(BaseModel):
    upload_id: SnowflakeId
    part_size: int
    status: str


class UploadPartData(BaseModel):
    upload_id: SnowflakeId
    part_number: int
    size: int
    etag: str
