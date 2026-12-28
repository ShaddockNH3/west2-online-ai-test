# acfun-backend

`Agent 0`（作业 1 + 作业 2 + Bonus）的 FastAPI 参考实现——用标准三层架构把 PostgreSQL 16、雪花 ID、Redis、ARQ、MinIO、AI SSE 和 WebSocket 串成一套真能跑起来的视频站后端。

## 为什么长这样

- **三层拆死，不靠自觉**：`api` → `services` → `repositories`（`clients/` 与仓储并列放外部 I/O），外加一条 [test_architecture.py](./tests/test_architecture.py) 用 AST 扫依赖——写串层 CI 直接挂。
- **少点花架子，多点真工程**：没强上 Etcd / Kafka / Kitex 那套 Go 微服务全家桶，后台队列直接复用 Redis 上原生异步的 ARQ；单测跑 SQLite + `FakeRedis` 秒级出结果，Docker Compose 一条命令拉起真实 PG + Redis + MinIO + API + Worker。
- **先跑通，再抠性能**：真上 Docker 踩完 4 个坑后，又顺手清掉了 `BaseHTTPMiddleware`、双 RTT 读缓存、`UPDATE+SELECT` 和 `3N+1` 校准查询（细节和踩坑故事都在 [docs/REVIEW.md](./docs/REVIEW.md)）。

```text
app/api/          HTTP / SSE / WebSocket 路由、Depends、纯 ASGI 中间件、异常映射
app/services/     业务规则、统一事务、缓存版本号 INCR、两段式短事务 SSE
app/repositories/ SQLAlchemy 2.0 异步读写（只 flush，不私自 commit）
app/clients/      MinIO / local 存储、LLM SSE、ARQ / inline 队列、httpx 退避重试
app/core/         配置、雪花 ID、DB / Redis Lua、Argon2、限流、structlog、Prometheus
app/models/       ORM 表模型（BIGINT 雪花 ID + UTC TIMESTAMPTZ）
app/schemas/      Pydantic v2 入出参（雪花 ID 统一转 string）
```

完整设计见 [docs/DESIGN.md](./docs/DESIGN.md)，AI 协作约定见 [AGENTS.md](./AGENTS.md)，接口契约见 [docs/openapi.json](./docs/openapi.json)。

## 快速开始

```bash
# 1. 装依赖
uv sync

# 2. 拷一份配置（LLM 留空会自动走模拟逐字流，没 Key 也能测 SSE 断连）
cp .env.example .env

# 3. 一键拉起 PostgreSQL 16 + Redis 7 + MinIO + API + ARQ Worker
docker compose up -d --build
```

本地直跑（需自备 PG / Redis，或按需改 `.env`）：

```bash
uv run alembic upgrade head
uv run uvicorn app.main:app --reload
```

Swagger UI：`http://localhost:8000/docs`。导出后的 `docs/openapi.json` 可直接丢进 Apifox。

## 接口一览

| 模块 | 路径 | 备注 |
| --- | --- | --- |
| 用户与认证 | `POST /user/register`、`POST /user/login`、`GET /user/info`、`POST /auth/refresh`、`PUT /user/avatar/upload`、`GET /auth/mfa/qrcode`、`POST /auth/mfa/bind` | 双 Token（`jti` 黑名单轮换）、Argon2 线程池哈希、TOTP MFA |
| 视频 | `POST /video/publish`、`GET /video/list`、`POST /video/search`、`GET /video/popular`、`GET /video/feed`、`POST /video/upload/init`、`PUT /video/upload/{id}/parts/{n}`、`POST /video/upload/{id}/complete` | AND 组合搜索、游标流、Lua 单 RTT 热门榜、分片上传 |
| 互动与社交 | `POST /like/action`、`GET /like/list`、`POST /comment/publish`、`GET /comment/list`、`DELETE /comment/delete`、`POST /relation/action`、`GET /follow/list`、`GET /follower/list`、`GET /friends/list` | 互斥点赞、楼中楼与级联删、互关好友 |
| AI 与实时 | `POST /api/chat/stream`、`GET /api/chat/sessions`、`GET /api/chat/sessions/{id}/messages`、`POST /api/chat/feedback`、`WS /ws/chat`、`GET /api/ws/rooms/{id}/messages`、`GET /api/ws/rooms/{id}/online` | 两段式短事务 SSE（断连 `shield` 落库）、Pub/Sub 广播 |
| 任务与运维 | `POST /api/jobs`、`GET /api/jobs/{id}`、`GET /health`、`GET /health/ready`、`GET /metrics` | `202` 异步任务、探针（异常 `503`）、Prometheus 指标 |

## 常用配置

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `WORKER_ID` | `1` | 雪花 ID 节点号（`0~1023`） |
| `DATABASE_URL` | `postgresql+asyncpg://acfun:acfun@localhost:5432/acfun` | 异步数据库连接串 |
| `REDIS_URL` | `redis://localhost:6379/0` | Redis 连接串 |
| `STORAGE_BACKEND` | `local` | `local` 或 `minio`（Compose 默认 `minio`） |
| `JOB_QUEUE_MODE` | `inline` | `inline` 或 `arq`（Compose 默认 `arq`） |
| `JWT_SECRET_KEY` | 占位值 | 生产必须换成随机长密钥 |
| `LLM_BASE_URL` / `LLM_API_KEY` | 空 | 留空自动启用本地模拟流 |

## 常用命令

```bash
make lint        # ruff check + format 检查
make test        # 18 条 pytest（含 AST 三层守卫）
make openapi     # 重导 docs/openapi.json
make exp-async   # async def vs def 5 并发阻塞对比
make exp-retry   # httpx 超时 / 429 指数退避 / 降级
make bench       # 排行榜直查 DB vs Redis 缓存压测
```

## 几点交代（实话实说）

- 作业 1 和 Bonus 的少数路径名是按西二视频项目常见约定写的，导入 Apifox 前最好对照线上 `https://doc.west2.online/` 再核一眼。
- MinIO 镜像用的是 `cgr.dev/chainguard/minio:latest`（不是我标新立异，是 `minio/minio` 已经从 Docker Hub 撤了）。
- 仓库 `scripts/benchmark.py` 跑的是离线 SQLite + `FakeRedis` 对照；线上真 Redis 7 已单独验证 Lua `eval` 命中、ARQ Worker 消费与 `curl -N` 断连取消。

## 致谢

写这套架构时参考并取舍了：`west2-online/fzuhelper-server`、`west2-online/DomTok`、`fastapi-practices/fastapi-best-architecture`、`s3rius/FastAPI-template`、`zhanymkanov/fastapi-best-practices`。

## License

[MIT](../LICENSE)
