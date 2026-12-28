# acfun-backend

基于 FastAPI 标准三层架构实现的 AcFun 视频网站后端，集 PostgreSQL 16、雪花 ID、Redis 7、ARQ、MinIO、AI SSE 与 WebSocket 于一体，覆盖 `Agent 0` 全部必做与 Bonus 要求。

## 架构概览

```text
app/api/          第一层：HTTP / SSE / WebSocket 路由、Depends 装配、纯 ASGI 中间件、异常映射
app/services/     第二层：业务规则、统一事务边界、缓存策略、两段式短事务 SSE
app/repositories/ 第三层：SQLAlchemy 2.0 异步数据访问（仅 flush，不私自 commit）
app/clients/      第三层（并列）：MinIO / local 存储、LLM SSE、ARQ 队列、httpx 重试
app/core/         横切基础设施：配置、雪花 ID、DB / Redis Lua、安全、限流、structlog、Prometheus
app/models/       SQLAlchemy 2.0 ORM 模型（BIGINT 雪花 ID + UTC TIMESTAMPTZ）
app/schemas/      Pydantic v2 请求/响应契约（雪花 ID 统一序列化为 string）
```

详细设计见 [docs/DESIGN.md](./docs/DESIGN.md)，复盘报告见 [docs/REVIEW.md](./docs/REVIEW.md)，协作约定见 [AGENTS.md](./AGENTS.md)，OpenAPI 契约见 [docs/openapi.json](./docs/openapi.json)。

## 快速开始

```bash
# 1. 安装依赖
uv sync

# 2. 准备环境变量（LLM 留空自动启用本地模拟逐字流）
cp .env.example .env

# 3. 启动全栈服务（PostgreSQL 16 + Redis 7 + MinIO + API + ARQ Worker）
docker compose up -d --build
```

本地直接运行 API（需自备 PG / Redis 或调整 `.env`）：

```bash
uv run alembic upgrade head
uv run uvicorn app.main:app --reload
```

Swagger UI：`http://localhost:8000/docs`；导出的 `docs/openapi.json` 可直接导入 Apifox。

## 核心接口一览

| 模块 | 接口 | 说明 |
| --- | --- | --- |
| 用户与认证 | `POST /user/register`、`POST /user/login`、`GET /user/info`、`POST /auth/refresh`、`PUT /user/avatar/upload`、`GET /auth/mfa/qrcode`、`POST /auth/mfa/bind` | 双 Token（含 `jti` 黑名单轮换）、Argon2 线程池哈希、TOTP MFA |
| 视频 | `POST /video/publish`、`GET /video/list`、`POST /video/search`、`GET /video/popular`、`GET /video/feed`、`POST /video/upload/init`、`PUT /video/upload/{id}/parts/{n}`、`POST /video/upload/{id}/complete` | AND 组合搜索、游标视频流、Lua 单 RTT 热门榜、分片上传 |
| 互动与社交 | `POST /like/action`、`GET /like/list`、`POST /comment/publish`、`GET /comment/list`、`DELETE /comment/delete`、`POST /relation/action`、`GET /follow/list`、`GET /follower/list`、`GET /friends/list` | 视频/评论互斥点赞、楼中楼回复、级联删除、互关好友 |
| AI 与实时 | `POST /api/chat/stream`、`GET /api/chat/sessions`、`GET /api/chat/sessions/{id}/messages`、`POST /api/chat/feedback`、`WS /ws/chat`、`GET /api/ws/rooms/{id}/messages`、`GET /api/ws/rooms/{id}/online` | SSE 两段式短事务（断连 `shield` 落库）、Redis Pub/Sub 多实例 WS 广播 |
| 任务与运维 | `POST /api/jobs`、`GET /api/jobs/{id}`、`GET /health`、`GET /health/ready`、`GET /metrics` | `202` 异步任务（ARQ / inline）、双探针（异常 `503`）、Prometheus 指标 |

## 常用配置

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `WORKER_ID` | `1` | 雪花 ID 节点号（`0~1023`） |
| `DATABASE_URL` | `postgresql+asyncpg://acfun:acfun@localhost:5432/acfun` | 异步数据库连接串 |
| `REDIS_URL` | `redis://localhost:6379/0` | Redis 连接串 |
| `STORAGE_BACKEND` | `local` | `local` 或 `minio`（Compose 默认 `minio`） |
| `JOB_QUEUE_MODE` | `inline` | `inline` 或 `arq`（Compose 默认 `arq`） |
| `JWT_SECRET_KEY` | 占位值 | 生产必须替换为长随机密钥 |
| `LLM_BASE_URL` / `LLM_API_KEY` | 空 | 留空自动回落本地模拟逐字流 |

## 测试与实验命令

```bash
make lint        # ruff check + format 校验
make test        # 运行 18 条 pytest（含 AST 三层依赖守卫）
make openapi     # 重新导出 docs/openapi.json
make exp-async   # 运行 async def vs def 并发阻塞对比实验
make exp-retry   # 运行 httpx 超时、429 指数退避与降级实验
make bench       # 运行排行榜无缓存 vs Redis 缓存压测
```

## 已知问题与待核项

- 作业 1 / Bonus 的少数路由路径需在导入 Apifox 前对照线上 `https://doc.west2.online/` 做最终核对。
- `minio/minio` 官方仓库已从 Docker Hub 移除，Compose 使用 `cgr.dev/chainguard/minio:latest`。
- `scripts/benchmark.py` 运行环境为离线 SQLite + `FakeRedis`；真实 Redis 7 Lua 脚本、ARQ Worker 与 `curl -N` 断连取消已通过 `docker compose up -d --build` 单独验证。

## 致谢

架构取舍参考：`west2-online/fzuhelper-server`、`west2-online/DomTok`、`fastapi-practices/fastapi-best-architecture`、`s3rius/FastAPI-template`、`zhanymkanov/fastapi-best-practices`。

本项目的架构讨论、编码审查与文档整理过程中使用了 AI 辅助，协作约束见 [AGENTS.md](./AGENTS.md)，复盘与实测记录见 [docs/REVIEW.md](./docs/REVIEW.md)。

## License

[MIT](../LICENSE)
