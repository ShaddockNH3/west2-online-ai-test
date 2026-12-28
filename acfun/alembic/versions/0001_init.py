"""初始化全部表结构（users / videos / upload_sessions / comments / likes / follows / chat_* / ws_messages / jobs）。

Revision ID: 0001_init
Revises:
Create Date: 2026-12-28
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0001_init"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pk_type = sa.BigInteger().with_variant(sa.Integer(), "sqlite")

    op.create_table(
        "users",
        sa.Column("id", pk_type, primary_key=True),
        sa.Column("username", sa.String(32), nullable=False, unique=True),
        sa.Column("password_hash", sa.String(255), nullable=False),
        sa.Column("avatar_url", sa.String(512), nullable=False, server_default=""),
        sa.Column("mfa_secret_enc", sa.String(512), nullable=True),
        sa.Column("mfa_enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_users_username", "users", ["username"], unique=True)

    op.create_table(
        "videos",
        sa.Column("id", pk_type, primary_key=True),
        sa.Column(
            "user_id", pk_type, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("title", sa.String(120), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("video_url", sa.String(1024), nullable=False),
        sa.Column("cover_url", sa.String(1024), nullable=False, server_default=""),
        sa.Column("visit_count", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("like_count", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("comment_count", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_videos_user_created", "videos", ["user_id", "created_at"])
    op.create_index("ix_videos_popular", "videos", ["like_count", "comment_count", "created_at"])

    op.create_table(
        "upload_sessions",
        sa.Column("id", pk_type, primary_key=True),
        sa.Column(
            "user_id", pk_type, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("title", sa.String(120), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("storage_key", sa.String(512), nullable=False),
        sa.Column("upload_token", sa.String(255), nullable=False, server_default=""),
        sa.Column("total_size", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("part_size", sa.Integer(), nullable=False, server_default="5242880"),
        sa.Column("status", sa.String(32), nullable=False, server_default="init"),
        sa.Column("parts_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_upload_sessions_user_created", "upload_sessions", ["user_id", "created_at"])

    op.create_table(
        "comments",
        sa.Column("id", pk_type, primary_key=True),
        sa.Column(
            "user_id", pk_type, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column(
            "video_id", pk_type, sa.ForeignKey("videos.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column(
            "parent_id", pk_type, sa.ForeignKey("comments.id", ondelete="CASCADE"), nullable=True
        ),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("like_count", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_comments_video_created", "comments", ["video_id", "created_at"])
    op.create_index("ix_comments_parent_created", "comments", ["parent_id", "created_at"])

    op.create_table(
        "likes",
        sa.Column("id", pk_type, primary_key=True),
        sa.Column(
            "user_id", pk_type, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column(
            "video_id", pk_type, sa.ForeignKey("videos.id", ondelete="CASCADE"), nullable=True
        ),
        sa.Column(
            "comment_id", pk_type, sa.ForeignKey("comments.id", ondelete="CASCADE"), nullable=True
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "(video_id IS NOT NULL AND comment_id IS NULL) OR (video_id IS NULL AND comment_id IS NOT NULL)",
            name="ck_likes_target_xor",
        ),
    )
    op.create_index(
        "uq_likes_user_video",
        "likes",
        ["user_id", "video_id"],
        unique=True,
        postgresql_where=sa.text("video_id IS NOT NULL"),
        sqlite_where=sa.text("video_id IS NOT NULL"),
    )
    op.create_index(
        "uq_likes_user_comment",
        "likes",
        ["user_id", "comment_id"],
        unique=True,
        postgresql_where=sa.text("comment_id IS NOT NULL"),
        sqlite_where=sa.text("comment_id IS NOT NULL"),
    )
    op.create_index("ix_likes_user_created", "likes", ["user_id", "created_at"])

    op.create_table(
        "follows",
        sa.Column("id", pk_type, primary_key=True),
        sa.Column(
            "follower_id", pk_type, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column(
            "following_id", pk_type, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("follower_id", "following_id", name="uq_follows_pair"),
        sa.CheckConstraint("follower_id <> following_id", name="ck_follows_no_self"),
    )
    op.create_index("ix_follows_follower_created", "follows", ["follower_id", "created_at"])
    op.create_index("ix_follows_following_created", "follows", ["following_id", "created_at"])

    op.create_table(
        "chat_sessions",
        sa.Column("id", pk_type, primary_key=True),
        sa.Column(
            "user_id", pk_type, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("title", sa.String(120), nullable=False, server_default="新对话"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_chat_sessions_user_updated", "chat_sessions", ["user_id", "updated_at"])

    op.create_table(
        "chat_messages",
        sa.Column("id", pk_type, primary_key=True),
        sa.Column(
            "session_id",
            pk_type,
            sa.ForeignKey("chat_sessions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("role", sa.String(16), nullable=False),
        sa.Column("content", sa.Text(), nullable=False, server_default=""),
        sa.Column("interrupted", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_chat_messages_session_created", "chat_messages", ["session_id", "created_at"]
    )

    op.create_table(
        "chat_feedbacks",
        sa.Column("id", pk_type, primary_key=True),
        sa.Column(
            "user_id", pk_type, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column(
            "message_id",
            pk_type,
            sa.ForeignKey("chat_messages.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("rating", sa.String(8), nullable=False),
        sa.Column("reason", sa.String(120), nullable=False, server_default=""),
        sa.Column("comment", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("user_id", "message_id", name="uq_chat_feedback_user_msg"),
    )

    op.create_table(
        "ws_messages",
        sa.Column("id", pk_type, primary_key=True),
        sa.Column("room_id", sa.String(64), nullable=False),
        sa.Column(
            "sender_id", pk_type, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_ws_messages_room_created", "ws_messages", ["room_id", "created_at"])

    op.create_table(
        "jobs",
        sa.Column("id", pk_type, primary_key=True),
        sa.Column(
            "user_id", pk_type, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("task_type", sa.String(64), nullable=False),
        sa.Column("payload_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("result_json", sa.Text(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_jobs_user_created", "jobs", ["user_id", "created_at"])


def downgrade() -> None:
    for table in [
        "jobs",
        "ws_messages",
        "chat_feedbacks",
        "chat_messages",
        "chat_sessions",
        "follows",
        "likes",
        "comments",
        "upload_sessions",
        "videos",
        "users",
    ]:
        op.drop_table(table)
