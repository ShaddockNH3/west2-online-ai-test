"""点赞与评论表模型（支持视频点赞、评论点赞与楼中楼回复）。"""

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Text,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.id_gen import generate_id
from app.models.base import Base, SnowflakePK, utcnow


class Like(Base):
    __tablename__ = "likes"
    __table_args__ = (
        CheckConstraint(
            "(video_id IS NOT NULL AND comment_id IS NULL) OR "
            "(video_id IS NULL AND comment_id IS NOT NULL)",
            name="ck_likes_target_xor",
        ),
        Index(
            "uq_likes_user_video",
            "user_id",
            "video_id",
            unique=True,
            postgresql_where=text("video_id IS NOT NULL"),
            sqlite_where=text("video_id IS NOT NULL"),
        ),
        Index(
            "uq_likes_user_comment",
            "user_id",
            "comment_id",
            unique=True,
            postgresql_where=text("comment_id IS NOT NULL"),
            sqlite_where=text("comment_id IS NOT NULL"),
        ),
        Index("ix_likes_user_created", "user_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(SnowflakePK, primary_key=True, default=generate_id)
    user_id: Mapped[int] = mapped_column(
        SnowflakePK, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    video_id: Mapped[int | None] = mapped_column(
        SnowflakePK, ForeignKey("videos.id", ondelete="CASCADE"), nullable=True
    )
    comment_id: Mapped[int | None] = mapped_column(
        SnowflakePK, ForeignKey("comments.id", ondelete="CASCADE"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )


class Comment(Base):
    __tablename__ = "comments"
    __table_args__ = (
        Index("ix_comments_video_created", "video_id", "created_at"),
        Index("ix_comments_parent_created", "parent_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(SnowflakePK, primary_key=True, default=generate_id)
    user_id: Mapped[int] = mapped_column(
        SnowflakePK, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    video_id: Mapped[int] = mapped_column(
        SnowflakePK, ForeignKey("videos.id", ondelete="CASCADE"), nullable=False
    )
    parent_id: Mapped[int | None] = mapped_column(
        SnowflakePK, ForeignKey("comments.id", ondelete="CASCADE"), nullable=True
    )
    content: Mapped[str] = mapped_column(Text, nullable=False)
    like_count: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
