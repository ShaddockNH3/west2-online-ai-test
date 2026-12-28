-- AcFun PostgreSQL 16 建表脚本（与 SQLAlchemy ORM / Alembic 保持一致）
-- 所有主键均为应用层生成的 64-bit 雪花 ID（BIGINT），时间列统一 UTC TIMESTAMPTZ。

CREATE TABLE IF NOT EXISTS users (
    id BIGINT PRIMARY KEY,
    username VARCHAR(32) NOT NULL UNIQUE,
    password_hash VARCHAR(255) NOT NULL,
    avatar_url VARCHAR(512) NOT NULL DEFAULT '',
    mfa_secret_enc VARCHAR(512),
    mfa_enabled BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS videos (
    id BIGINT PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title VARCHAR(120) NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    video_url VARCHAR(1024) NOT NULL,
    cover_url VARCHAR(1024) NOT NULL DEFAULT '',
    visit_count BIGINT NOT NULL DEFAULT 0,
    like_count BIGINT NOT NULL DEFAULT 0,
    comment_count BIGINT NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS ix_videos_user_created ON videos (user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS ix_videos_popular ON videos (like_count DESC, comment_count DESC, created_at DESC);

CREATE TABLE IF NOT EXISTS upload_sessions (
    id BIGINT PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title VARCHAR(120) NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    filename VARCHAR(255) NOT NULL,
    storage_key VARCHAR(512) NOT NULL,
    upload_token VARCHAR(255) NOT NULL DEFAULT '',
    total_size BIGINT NOT NULL DEFAULT 0,
    part_size INTEGER NOT NULL DEFAULT 5242880,
    status VARCHAR(32) NOT NULL DEFAULT 'init',
    parts_json TEXT NOT NULL DEFAULT '[]',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS ix_upload_sessions_user_created ON upload_sessions (user_id, created_at DESC);

CREATE TABLE IF NOT EXISTS comments (
    id BIGINT PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    video_id BIGINT NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
    parent_id BIGINT REFERENCES comments(id) ON DELETE CASCADE,
    content TEXT NOT NULL,
    like_count BIGINT NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS ix_comments_video_created ON comments (video_id, created_at DESC);
CREATE INDEX IF NOT EXISTS ix_comments_parent_created ON comments (parent_id, created_at ASC);

CREATE TABLE IF NOT EXISTS likes (
    id BIGINT PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    video_id BIGINT REFERENCES videos(id) ON DELETE CASCADE,
    comment_id BIGINT REFERENCES comments(id) ON DELETE CASCADE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT ck_likes_target_xor CHECK (
        (video_id IS NOT NULL AND comment_id IS NULL) OR
        (video_id IS NULL AND comment_id IS NOT NULL)
    )
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_likes_user_video ON likes (user_id, video_id) WHERE video_id IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS uq_likes_user_comment ON likes (user_id, comment_id) WHERE comment_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS ix_likes_user_created ON likes (user_id, created_at DESC);

CREATE TABLE IF NOT EXISTS follows (
    id BIGINT PRIMARY KEY,
    follower_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    following_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_follows_pair UNIQUE (follower_id, following_id),
    CONSTRAINT ck_follows_no_self CHECK (follower_id <> following_id)
);
CREATE INDEX IF NOT EXISTS ix_follows_follower_created ON follows (follower_id, created_at DESC);
CREATE INDEX IF NOT EXISTS ix_follows_following_created ON follows (following_id, created_at DESC);

CREATE TABLE IF NOT EXISTS chat_sessions (
    id BIGINT PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title VARCHAR(120) NOT NULL DEFAULT '新对话',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS ix_chat_sessions_user_updated ON chat_sessions (user_id, updated_at DESC);

CREATE TABLE IF NOT EXISTS chat_messages (
    id BIGINT PRIMARY KEY,
    session_id BIGINT NOT NULL REFERENCES chat_sessions(id) ON DELETE CASCADE,
    role VARCHAR(16) NOT NULL,
    content TEXT NOT NULL DEFAULT '',
    interrupted BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS ix_chat_messages_session_created ON chat_messages (session_id, created_at ASC);

CREATE TABLE IF NOT EXISTS chat_feedbacks (
    id BIGINT PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    message_id BIGINT NOT NULL REFERENCES chat_messages(id) ON DELETE CASCADE,
    rating VARCHAR(8) NOT NULL,
    reason VARCHAR(120) NOT NULL DEFAULT '',
    comment TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_chat_feedback_user_msg UNIQUE (user_id, message_id)
);

CREATE TABLE IF NOT EXISTS ws_messages (
    id BIGINT PRIMARY KEY,
    room_id VARCHAR(64) NOT NULL,
    sender_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    content TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS ix_ws_messages_room_created ON ws_messages (room_id, created_at DESC);

CREATE TABLE IF NOT EXISTS jobs (
    id BIGINT PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    task_type VARCHAR(64) NOT NULL,
    payload_json TEXT NOT NULL DEFAULT '{}',
    status VARCHAR(16) NOT NULL DEFAULT 'pending',
    result_json TEXT,
    error_message TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS ix_jobs_user_created ON jobs (user_id, created_at DESC);
