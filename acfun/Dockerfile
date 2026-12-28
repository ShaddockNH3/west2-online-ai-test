# ---- 构建阶段：基于 uv 锁定安装依赖 ----
FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim AS builder

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

WORKDIR /app

COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project

# ---- 运行阶段：精简镜像 + 非 root 用户 ----
FROM python:3.12-slim-bookworm AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH"

RUN groupadd --gid 1000 acfun && \
    useradd --uid 1000 --gid 1000 --create-home --shell /bin/bash acfun

WORKDIR /app

COPY --from=builder --chown=acfun:acfun /app/.venv /app/.venv
COPY --chown=acfun:acfun app ./app
COPY --chown=acfun:acfun alembic.ini ./
COPY --chown=acfun:acfun alembic ./alembic
COPY --chown=acfun:acfun sql ./sql

RUN mkdir -p /app/uploads && chown -R acfun:acfun /app/uploads

USER acfun

EXPOSE 8000

# 使用 exec 让 uvicorn 替换 sh 成为 PID 1，确保 docker stop 的 SIGTERM 能触发优雅停机
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --loop uvloop --http httptools --no-access-log"]
