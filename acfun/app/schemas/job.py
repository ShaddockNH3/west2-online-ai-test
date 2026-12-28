"""异步任务相关 Schema。"""

from typing import Any, Literal

from pydantic import BaseModel, Field

from app.schemas.common import DateTimeStr, SnowflakeId


class JobCreateRequest(BaseModel):
    task_type: Literal["slow_demo", "video_summary", "recalc_video_counts", "cleanup_stale_uploads"]
    payload: dict[str, Any] = Field(default_factory=dict)


class JobCreateData(BaseModel):
    job_id: SnowflakeId
    status: str


class JobItem(BaseModel):
    job_id: SnowflakeId
    task_type: str
    status: str
    result: dict[str, Any] | None = None
    error: str | None = None
    created_at: DateTimeStr
    updated_at: DateTimeStr
