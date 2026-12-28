"""AI 对话会话、消息、反馈与 WebSocket 实时聊天消息表模型。"""

from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.id_gen import generate_id
from app.models.base import Base, SnowflakePK, TimestampMixin, utcnow


class ChatSession(Base, TimestampMixin):
    __tablename__ = "chat_sessions"
    __table_args__ = (Index("ix_chat_sessions_user_updated", "user_id", "updated_at"),)

    id: Mapped[int] = mapped_column(SnowflakePK, primary_key=True, default=generate_id)
    user_id: Mapped[int] = mapped_column(
        SnowflakePK, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    title: Mapped[str] = mapped_column(String(120), default="新对话", nullable=False)


class ChatMessage(Base):
    __tablename__ = "chat_messages"
    __table_args__ = (Index("ix_chat_messages_session_created", "session_id", "created_at"),)

    id: Mapped[int] = mapped_column(SnowflakePK, primary_key=True, default=generate_id)
    session_id: Mapped[int] = mapped_column(
        SnowflakePK, ForeignKey("chat_sessions.id", ondelete="CASCADE"), nullable=False
    )
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    content: Mapped[str] = mapped_column(Text, default="", nullable=False)
    interrupted: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )


class ChatFeedback(Base):
    __tablename__ = "chat_feedbacks"
    __table_args__ = (UniqueConstraint("user_id", "message_id", name="uq_chat_feedback_user_msg"),)

    id: Mapped[int] = mapped_column(SnowflakePK, primary_key=True, default=generate_id)
    user_id: Mapped[int] = mapped_column(
        SnowflakePK, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    message_id: Mapped[int] = mapped_column(
        SnowflakePK, ForeignKey("chat_messages.id", ondelete="CASCADE"), nullable=False
    )
    rating: Mapped[str] = mapped_column(String(8), nullable=False)
    reason: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    comment: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )


class WsMessage(Base):
    __tablename__ = "ws_messages"
    __table_args__ = (Index("ix_ws_messages_room_created", "room_id", "created_at"),)

    id: Mapped[int] = mapped_column(SnowflakePK, primary_key=True, default=generate_id)
    room_id: Mapped[str] = mapped_column(String(64), nullable=False)
    sender_id: Mapped[int] = mapped_column(
        SnowflakePK, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    content: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
