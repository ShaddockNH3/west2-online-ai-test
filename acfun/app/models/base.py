"""SQLAlchemy 2.0 声明式基类与通用字段类型（兼容 PostgreSQL BIGINT 与 SQLite INTEGER）。"""

from datetime import UTC, datetime

from sqlalchemy import BigInteger, DateTime, Integer
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

# PostgreSQL 使用 64-bit BIGINT 存雪花 ID；SQLite 的 INTEGER 本身即为 64-bit 有符号整数
SnowflakePK = BigInteger().with_variant(Integer, "sqlite")


def utcnow() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    """ORM 模型统一基类。"""


class TimestampMixin:
    """通用创建/更新时间戳（UTC TIMESTAMPTZ）。"""

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        onupdate=utcnow,
        nullable=False,
    )
