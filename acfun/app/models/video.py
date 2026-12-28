"""视频与分片上传会话表模型。"""

from sqlalchemy import BigInteger, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.id_gen import generate_id
from app.models.base import Base, SnowflakePK, TimestampMixin


class Video(Base, TimestampMixin):
    __tablename__ = "videos"
    __table_args__ = (
        Index("ix_videos_user_created", "user_id", "created_at"),
        Index("ix_videos_popular", "like_count", "comment_count", "created_at"),
    )

    id: Mapped[int] = mapped_column(SnowflakePK, primary_key=True, default=generate_id)
    user_id: Mapped[int] = mapped_column(
        SnowflakePK, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    title: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    video_url: Mapped[str] = mapped_column(String(1024), nullable=False)
    cover_url: Mapped[str] = mapped_column(String(1024), default="", nullable=False)
    visit_count: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    like_count: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    comment_count: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)


class UploadSession(Base, TimestampMixin):
    __tablename__ = "upload_sessions"
    __table_args__ = (Index("ix_upload_sessions_user_created", "user_id", "created_at"),)

    id: Mapped[int] = mapped_column(SnowflakePK, primary_key=True, default=generate_id)
    user_id: Mapped[int] = mapped_column(
        SnowflakePK, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    title: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    storage_key: Mapped[str] = mapped_column(String(512), nullable=False)
    upload_token: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    total_size: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    part_size: Mapped[int] = mapped_column(Integer, default=5 * 1024 * 1024, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="init", nullable=False)
    parts_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
