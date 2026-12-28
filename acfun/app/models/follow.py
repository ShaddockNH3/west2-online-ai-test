"""关注关系表模型。"""

from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.id_gen import generate_id
from app.models.base import Base, SnowflakePK, utcnow


class Follow(Base):
    __tablename__ = "follows"
    __table_args__ = (
        UniqueConstraint("follower_id", "following_id", name="uq_follows_pair"),
        CheckConstraint("follower_id <> following_id", name="ck_follows_no_self"),
        Index("ix_follows_follower_created", "follower_id", "created_at"),
        Index("ix_follows_following_created", "following_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(SnowflakePK, primary_key=True, default=generate_id)
    follower_id: Mapped[int] = mapped_column(
        SnowflakePK, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    following_id: Mapped[int] = mapped_column(
        SnowflakePK, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
