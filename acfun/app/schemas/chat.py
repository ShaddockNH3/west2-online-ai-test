"""AI 对话、反馈与 WebSocket 实时聊天相关 Schema。"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.common import DateTimeStr, SnowflakeId


class ChatStreamRequest(BaseModel):
    session_id: str | None = None
    message: str = Field(..., min_length=1, max_length=4000)


class ChatSessionItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: SnowflakeId
    user_id: SnowflakeId
    title: str
    created_at: DateTimeStr
    updated_at: DateTimeStr


class ChatMessageItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: SnowflakeId
    session_id: SnowflakeId
    role: str
    content: str
    interrupted: bool
    created_at: DateTimeStr


class ChatFeedbackRequest(BaseModel):
    message_id: str = Field(..., min_length=1)
    rating: Literal["up", "down"]
    reason: str = Field(default="", max_length=120)
    comment: str = Field(default="", max_length=1000)


class ChatFeedbackData(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: SnowflakeId
    message_id: SnowflakeId
    rating: str
    reason: str
    comment: str
    created_at: DateTimeStr


class WsMessageItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: SnowflakeId
    room_id: str
    sender_id: SnowflakeId
    content: str
    created_at: DateTimeStr


class WsOnlineData(BaseModel):
    room_id: str
    online_count: int
    user_ids: list[str]
