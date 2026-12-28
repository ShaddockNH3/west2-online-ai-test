# AcFun 后端架构与接口设计（标准三层架构 · 完整版）

本文档为 `west2-online-ai-test/acfun` 的正式设计基线，覆盖 `Agent 0` 全部 **必做 + Bonus** 要求，采用**标准三层架构**（`api` → `services` → `repositories`，外部 I/O 适配并列于 `clients/`），数据库锁定 **PostgreSQL 16**，主键统一采用 **雪花 ID（Snowflake）**，支持 **Docker Compose** 一键部署。

## 1. 同类项目调研与取长补短

| 参考项目 | 架构特点 | 我们吸收的优点（取） | 我们刻意舍弃的部分（舍） |
| --- | --- | --- | --- |
| [west2-online/DomTok](https://github.com/west2-online/DomTok) / [ozline/tiktok](https://github.com/ozline/tiktok) | 西二在线同源视频/电商 Go 微服务（Hertz + Kitex + Etcd + MySQL + Redis + MinIO + Kafka） | 雪花 ID（8 字节趋势递增 + JSON 字符串防 JS 精度丢失）；MinIO 存音视频对象存储；Redis 热门排行/在线态/计数；WS 实时聊天；Prometheus 监控 | 不在 Python 单仓里强塞 Etcd + Kafka + 多进程 RPC 集群；单仓先做清晰分层，用独立分析报告对比单体与微服务利弊（可选附极简 gRPC 演示） |
| [fastapi-practices/fastapi-best-architecture](https://github.com/fastapi-practices/fastapi-best-architecture) | 国内流行的 FastAPI 严格三层 + `uv` 企业级模板 | `uv` + Python 3.12、严格 `api → service → crud/repo` 三层、Redis、Prometheus、多阶段 Dockerfile | 去掉重型 RBAC、多租户、插件机制与 Celery + Supervisor；后台任务改用原生 `asyncio` 的 **ARQ**（复用已有 Redis，零额外 Broker） |
| [s3rius/FastAPI-template](https://github.com/s3rius/FastAPI-template) | 高口碑异步 FastAPI 工程脚手架 | `lifespan` 统一初始化与优雅停机、独立健康探针、DAO 封装、高隔离 `pytest` Fixture | 不引入多余的 GraphQL / RabbitMQ 等非本项目所需的可选抽象 |
| [zhanymkanov/fastapi-best-practices](https://github.com/zhanymkanov/fastapi-best-practices) | 社区公认实战规范（Netflix Dispatch 风格） | 薄路由 + 业务入 Service + ORM 与 Pydantic 分离 + 显式模块引用 | 本项目核心域仅 7 个，保持「按技术层分包」让三层边界在答辩核查时一目了然；待未来演进为 `Agent 2` 时再切「按业务域分包」 |
| FastAPI + Redis 生产模式 | `SingleFlight` + `structlog` + `prometheus_client` + 流式上传 | 进程内 `SingleFlight` + Redis 分布式短锁 + TTL 抖动防缓存三灾；`structlog` JSON 日志绑定 `request_id`；`request.stream()` / 分块流式上传防爆内存 | 不上重型 Grafana/Loki/ELK 集群（保留 `/metrics` 标准暴露，按需外接） |

> **与 FastAPI 官方模板的关系**：保留官方 `full-stack-fastapi-template` 的 `api/routes/`、`api/deps.py`、`core/`、`main.py` 骨架习惯；不采用其两层 `crud.py` + `SQLModel` 混写方式，而是严格拆出 `services/` 与 `repositories/`，并分离 ORM `models/` 与 Pydantic `schemas/`。

## 2. 技术选型与运行模式

| 维度 | 选型 | 说明 |
| --- | --- | --- |
| 运行与依赖 | Python 3.12 + `uv` | 提交 `pyproject.toml` 与 `uv.lock` |
| Web 框架 | FastAPI + Uvicorn | 原生 `asyncio`、SSE、WebSocket、OpenAPI 3.1 |
| 数据校验 | Pydantic v2 + `pydantic-settings` | 入出参契约，所有 ID 统一序列化为 `string` |
| 数据库与迁移 | PostgreSQL 16 + SQLAlchemy 2.0 (Async) + Alembic | 驱动 `asyncpg`（单测用 SQLite `aiosqlite`）；同步维护 `sql/init.sql` |
| 分布式 ID | 自研轻量雪花 ID（`core/id_gen.py`） | 64-bit `BIGINT`，自定义 Epoch `2026-01-01 UTC` |
| 缓存与队列 | Redis 7（`redis.asyncio`）+ **ARQ** Worker | 排行榜缓存、分布式锁、WS 在线态、限流、异步任务与异步计数落库 |
| 对象存储 | **MinIO**（S3 兼容） / 本地目录（回退） | `STORAGE_BACKEND=minio\|local`；支持分片上传与头像/封面/视频存储 |
| 认证与安全 | `pwdlib[argon2]` + `PyJWT` + `pyotp` + `cryptography` | 双 Token、TOTP MFA（种子加密落库）、Redis 滑动窗口限流 |
| HTTP 与 AI | `httpx.AsyncClient` | 共享连接池、OpenAI 兼容 SSE 流（无 Key 回退本地模拟）、超时退避重试 |
| 可观测性 | `structlog` + `prometheus-client` | JSON 结构化日志（敏感字段脱敏）+ `/metrics` 指标 |
| 测试与压测 | `pytest` + `pytest-asyncio` + `scripts/benchmark.py` | 含 `test_architecture.py` AST 分层依赖守卫 |
| 容器化 | Docker + Docker Compose | 一键拉起 `api` + `worker` + `postgres` + `redis` + `minio` |

## 3. 目录结构

```text
acfun/
├── pyproject.toml                   # uv 依赖与工具配置
├── uv.lock
├── .env.example                     # 环境变量示例（禁止提交真实密钥）
├── .dockerignore
├── Dockerfile                       # 多阶段 uv 构建，非 root 用户运行
├── docker-compose.yml               # api + worker + postgres + redis + minio
├── alembic.ini
├── alembic/                         # 数据库迁移脚本
├── sql/
│   └── init.sql                     # PostgreSQL 建表 SQL（与 ORM 同步）
├── uploads/                         # local 存储模式目录（.gitignore 忽略）
├── docs/
│   ├── DESIGN.md                    # 本文档
│   ├── REVIEW.md                    # 答辩复盘报告（含压测数据与单体/微服务对比）
│   └── openapi.json                 # 导出供 Apifox 直接导入
├── experiments/
│   ├── async_boundary.py            # async def vs def 阻塞对比实验（5 并发）
│   └── retry_demo.py                # httpx 超时、429 指数退避与降级实验
├── scripts/
│   ├── benchmark.py                 # 排行榜（直查 DB vs Redis）压测对比脚本
│   └── export_openapi.py            # 导出 OpenAPI JSON
├── app/
│   ├── main.py                      # 应用装配、lifespan、中间件、全局异常映射
│   ├── worker.py                    # ARQ Worker 入口（异步任务与计数聚合落库）
│   ├── core/                        # 横切基础设施（不算业务层级）
│   │   ├── config.py                # pydantic-settings 配置
│   │   ├── id_gen.py                # 雪花 ID 生成器（含时钟回拨保护）
│   │   ├── db.py                    # AsyncEngine（连接池）/ AsyncSession 工厂
│   │   ├── redis.py                 # Redis 连接池 + SingleFlight + 分布式锁
│   │   ├── security.py              # Argon2 哈希(to_thread)、双 Token、MFA 加密
│   │   ├── ratelimit.py             # Redis 滑动窗口限流
│   │   ├── logging.py               # structlog JSON 日志 + X-Request-Id + 脱敏
│   │   ├── metrics.py               # Prometheus 指标定义
│   │   └── exceptions.py            # 业务异常（不带 HTTP 状态码）
│   ├── models/                      # SQLAlchemy 2.0 ORM 表模型（BIGINT 主键）
│   │   ├── base.py
│   │   ├── user.py                  # users
│   │   ├── video.py                 # videos / upload_sessions
│   │   ├── interaction.py           # likes / comments
│   │   ├── follow.py                # follows
│   │   ├── chat.py                  # chat_sessions / chat_messages / chat_feedbacks / ws_messages
│   │   └── job.py                   # jobs
│   ├── schemas/                     # Pydantic v2 入出参模型（id 强转 string）
│   │   ├── common.py                # BaseResp / ApiResponse / PageData / SnowflakeId
│   │   ├── user.py
│   │   ├── video.py
│   │   ├── interaction.py
│   │   ├── follow.py
│   │   ├── chat.py
│   │   └── job.py
│   ├── repositories/                # 第三层：数据访问层（仅 DB/ORM 读写）
│   │   ├── user_repo.py
│   │   ├── video_repo.py
│   │   ├── upload_repo.py
│   │   ├── like_repo.py
│   │   ├── comment_repo.py
│   │   ├── follow_repo.py
│   │   ├── chat_repo.py
│   │   ├── ws_repo.py
│   │   └── job_repo.py
│   ├── clients/                     # 第三层（并列）：外部 I/O 适配层
│   │   ├── storage_client.py        # MinIO 对象存储（含 Multipart）与 local 实现
│   │   ├── llm_client.py            # OpenAI 兼容 SSE 流式客户端 + 本地模拟回退
│   │   ├── queue_client.py          # ARQ 任务入队客户端（支持 inline 模式单测）
│   │   └── external_client.py       # 共享 httpx 超时、指数退避重试与降级封装
│   ├── services/                    # 第二层：业务逻辑层
│   │   ├── auth_service.py          # 注册、登录、双 Token、MFA、头像上传
│   │   ├── video_service.py         # 投稿、分片上传、列表、搜索、视频流、排行榜缓存
│   │   ├── interaction_service.py   # 点赞/取消(视频+评论)、评论/回复、列表、删评论
│   │   ├── follow_service.py        # 关注/取关、关注/粉丝/互关好友列表
│   │   ├── chat_service.py          # 会话归属校验、两段式短事务 SSE、反馈落库
│   │   ├── ws_service.py            # WS 鉴权、Redis 在线状态、PG 消息持久化
│   │   ├── job_service.py           # 异步任务提交/查询与计数落库任务逻辑
│   │   └── health_service.py        # DB / Redis / Storage 探测
│   └── api/                         # 第一层：表现层（HTTP / SSE / WebSocket）
│       ├── deps.py                  # Depends: Session、Redis、当前用户、限流、Service 装配
│       ├── errors.py                # 业务异常 → HTTP 状态码 + 业务 code 映射
│       ├── middleware.py            # X-Request-Id、访问日志、Prometheus 耗时统计
│       └── routes/
│           ├── auth.py              # /user/* /auth/*
│           ├── video.py             # /video/* (含 popular/feed/upload)
│           ├── interaction.py       # /like/* /comment/*
│           ├── follow.py            # /relation/* /follow/* /follower/* /friends/*
│           ├── chat.py              # /api/chat/*
│           ├── ws.py                # /ws/chat
│           ├── job.py               # /api/jobs*
│           └── health.py            # /health /health/ready /metrics
└── tests/
    ├── conftest.py                  # SQLite 异步库、FakeRedis、local 存储、inline 队列
    ├── test_architecture.py         # AST 依赖方向检查（防止三层腐烂）
    ├── test_id_gen.py               # 雪花 ID 唯一性、趋势递增、回拨行为
    ├── test_auth.py                 # 注册/登录/双 Token/刷新/头像/MFA
    ├── test_video.py                # 投稿/分片上传/搜索 AND 条件/分页/视频流
    ├── test_interaction.py          # 点赞视频&评论/回复/越权删评论
    ├── test_follow.py               # 关注/关注列表/粉丝列表/互关好友
    ├── test_ranking_cache.py        # 命中/失效/SingleFlight/Redis 挂掉降级
    ├── test_chat_sse.py             # 越权会话/SSE 流/断连取消/反馈接口
    ├── test_ws_chat.py              # WS 鉴权、消息广播与 DB 持久化
    ├── test_jobs.py                 # 202 提交、状态流转、越权查询
    └── test_health_and_middleware.py # /health、/health/ready 503、/metrics、X-Request-Id
```

## 4. 三层硬边界与深度异步规范

### 4.1 架构依赖与四条硬边界

```mermaid
flowchart LR
  API["api（HTTP / SSE / WS）"] --> SVC["services（业务规则 / 事务 / 缓存策略）"]
  SVC --> REPO["repositories（SQL / ORM）"]
  SVC --> CLI["clients（MinIO / LLM / ARQ / httpx）"]
  WRK["worker（ARQ）"] --> SVC
  REPO --> DB["PostgreSQL 16"]
  SVC --> REDIS["Redis 7（缓存 / 锁 / 在线态）"]
  CLI --> EXT["MinIO / 外部 LLM / HTTP"]
  CORE["core（配置 / 雪花ID / 日志 / 指标 / 安全）"] -.->|"横切引用"| API
  CORE -.->|"横切引用"| SVC
  CORE -.->|"横切引用"| REPO
  CORE -.->|"横切引用"| CLI
```

1. **表现层边界**：`api/` 严禁出现 SQLAlchemy 查询、Redis 命令、`httpx` 调用与业务判断；由 `tests/test_architecture.py` 通过 AST 强制检查。
2. **异常边界**：`services/` 严禁 `import fastapi` 或抛 `HTTPException`；业务错误一律抛 `core/exceptions.py` 中的异常，由 `api/errors.py` 统一查表映射为 HTTP 状态码与业务 `code`。
3. **事务边界**：`repositories/` 严禁私自调用 `session.commit()`，写操作只调用 `flush()`；跨表操作由 `services/` 统一控制 `commit` / `rollback`。
4. **数据边界**：ORM `models/` 对象绝不直接返回给 HTTP 响应，一律通过 `schemas/` 序列化，确保所有 ID 输出为 `string` 且永不泄漏 `password_hash` / `mfa_secret`。

### 4.2 深度异步防坑清单

| 场景 | 正确设计 | 规避的坑 |
| --- | --- | --- |
| **SSE 流式对话** | **两段式短事务**：流开始前查会话 + 存用户消息 → 立刻 `commit` 释放连接；流式期间 **0 DB 连接占用**；结束或断连再开短会话落库回复（标记 `interrupted`）；加 `X-Accel-Buffering: no` | 慢流式长占数据库连接池；反向代理缓冲吞掉逐字输出 |
| **密码哈希（Argon2）** | `await asyncio.to_thread(hash_password, pwd)` / `verify_password` | CPU 密集哈希在 `async def` 里堵死事件循环 |
| **大视频上传 & MinIO** | 分块流式读取（1MB/chunk）；`MinioStorageClient` 使用 `SpooledTemporaryFile(max_size=5MB)` 超限自动溢盘；同步 `minio` SDK 统一经 `asyncio.to_thread`；分片合并对 ≥ 5MB 分片走服务端 `compose_object`，小分片自动流式合并回退 | 多人并发传 50MB 视频 OOM；同步 SDK 堵事件循环；MinIO 小分片合并报 `ValueError` |
| **纯 ASGI 中间件 & 启动参数** | `app/api/middleware.py` 手写纯 ASGI 中间件（不用 Starlette `BaseHTTPMiddleware`）；容器内 `uvicorn` 启用 `--loop uvloop --http httptools --no-access-log` | 避开 TaskGroup/内存流开销与 SSE 断连干扰；防止 Uvicorn 默认日志打印 WS URL 里的 Token |
| **SSE 断连写库保护** | `finally:` 中对 `interrupted=True` 的阶段二短事务走 `asyncio.create_task` + `asyncio.shield` + `contextlib.suppress(CancelledError)` | 断连触发 `CancelledError` 时普通 `await db.commit()` 会被二次取消导致记录丢失 |
| **SQLAlchemy 异步** | `expire_on_commit=False`；关联查询显式 `JOIN` / `selectinload`；禁止把同一 `AsyncSession` 塞进 `asyncio.gather()` | `MissingGreenlet` 隐式懒加载报错、异步并发共享会话崩溃 |
| **后台任务 / Worker** | ARQ Worker（或 `BackgroundTasks`）一律通过 `async_session_factory()` 自建独立会话 | 复用请求结束已关闭的 `AsyncSession` |
| **连接池与停机** | `lifespan` 统一管理 DB Engine（`pool_pre_ping=True`）、Redis（`socket_timeout=0.5s`）、共享 `httpx.AsyncClient`、ARQ Pool、MinIO 客户端，并在停机时优雅释放 | 连接泄漏、每次请求重建 TCP/TLS 连接、Redis 卡死拖垮接口 |
| **并发计数一致** | 单条原子 SQL `UPDATE ... SET ... = ... RETURNING`（递减用 `CASE WHEN ... > step THEN ... ELSE 0 END`，兼容 PG 与 SQLite），唯一索引兜底并翻译 `IntegrityError`；`recalc_counts` 用批量 `GROUP BY` 聚合只更新偏差行 | 先查再改竞态；`UPDATE + SELECT` 双往返；`3N+1` 查库爆炸；SQLite 无 `GREATEST` |
| **DB 方言与迁移单一数据源** | `likes` 部分唯一索引同时声明 `postgresql_where` 与 `sqlite_where`；Docker Compose 中**仅**由 `api` 的 `alembic upgrade head` 建表，不挂载 `sql/init.sql` 到 `docker-entrypoint-initdb.d/` | SQLite 索引行为不一致；双重初始化触发 `relation "users" already exists` |

## 5. 雪花 ID 设计（`app/core/id_gen.py`）

- **结构**（64-bit 有符号 `BIGINT`，始终为正数）：`1 bit` 符号位（`0`） + `41 bit` 毫秒时间戳（Epoch `2026-01-01 00:00:00 UTC`，可用约 69 年） + `10 bit` 节点 `WORKER_ID`（环境变量，范围 `0~1023`，单机默认 `1`） + `12 bit` 序列号（每毫秒每节点最多 `4096` 个 ID）。
- **时钟回拨处理**：若当前毫秒 < 上次发号毫秒，差值 `<= 5ms` 时短暂等待追平；`> 5ms` 时抛出 `ClockRollbackError` 拒绝发号，杜绝静默撞号。
- **为什么不用 UUIDv4**：UUIDv4 占 16 字节且完全随机，插入 PostgreSQL B+ 树索引易产生页分裂；雪花仅 8 字节且趋势递增，同时可先于 DB 写入在应用层生成（利好分片上传与异步任务）。
- **JS 精度防坑**：所有 Pydantic 输出类型使用 `SnowflakeId = Annotated[int, PlainSerializer(lambda v: str(v), return_type=str)]`，JSON 中统一呈现为字符串（如 `"751234567890123456"`）。

## 6. 缓存三灾防护与异步队列设计

### 6.1 热门排行榜 Redis 策略

- **Key 与单 RTT 读取（零 `KEYS *` 扫描）**：维护全局版本键 `acfun:video:popular:ver`，数据键为 `acfun:video:popular:v{ver}:p{page_num}:s{page_size}`；读取时通过 **Redis Lua 脚本在 1 次 RTT 内原子取回版本号与缓存值**（对不支持 `eval` 的 `FakeRedis` / 代理用 `weakref.WeakSet` 记忆回退，避免重复报错和 `id()` 复用风险）。
- **零 DB 会话借出 & 预序列化直返**：`GET /video/popular` 改用 `session_factory` 按需借出连接（缓存命中时 **0 次 DB 连接借出**）；缓存中直接存放最终契约 JSON（`id` 已字符串化、时间已格式化），命中后直接 `JSONResponse` 返回，跳过 `datetime.fromisoformat()` 与 Pydantic 二次校验。
- **热度公式**（DB 回源 SQL）：`like_count * 3 + comment_count * 5 + visit_count`，按分数与 `created_at` 倒序。
- **写后失效（仅真实变更时触发）**：视频投稿、**实际改变 DB 状态**的点赞/取消点赞（无效取消不误刷）、发/删评论 **事务 `commit` 成功后** 执行 `INCR acfun:video:popular:ver`（O(1) 原子操作），绝不在事务内操作或使用阻塞式 `KEYS`。
- **防穿透**：非法参数直接在接口层拦 `400/422`；空结果写入占位并设短 TTL（`10s`）。
- **防击穿**：进程内 `SingleFlight`（`asyncio.Future` 请求合并）+ Redis 分布式短锁（`SET key value NX PX 3000`），过期瞬间仅一个协程回源重建，其余等待结果或短重试。
- **防雪崩**：基础 TTL `60s` + 随机抖动 `±10s`。
- **异常降级**：Redis 连接失败或超时（`0.5s`）时记录带 `request_id` 的 `WARNING` 日志并自增 Prometheus `degraded` 计数，**直接回源查 PostgreSQL 返回 `200`**。

### 6.2 ARQ 异步任务与计数落库

- **选型理由**：复用现有 Redis，原生 `asyncio`，相比 Celery + RabbitMQ 架构更轻、与 FastAPI 心智一致。
- **双模式**：`JOB_QUEUE_MODE=arq`（Docker Compose 默认，独立 `worker` 容器消费）；`JOB_QUEUE_MODE=inline`（`pytest` 单测快捷运行）。
- **一致性定位**：常规点赞/评论走「**同步原子 SQL 写保证强一致 + 事务后 `INCR` 失效缓存**」，ARQ 负责异步任务与极端异常后的**幂等校准补偿**（不把用户可见的点赞数变成难以排查的纯异步延迟更新；报告中会对比两种方案取舍）。
- **任务类型**：
  1. `video_summary` / `slow_demo`：模拟耗时异步任务（更新 `jobs` 表 `pending → running → done/failed`）；
  2. `recalc_video_counts`：幂等校准视频点赞/评论数并递增排行榜缓存版本号；
  3. `cleanup_stale_uploads`：清理超时未完成的 `upload_sessions` 临时分片。

## 7. 统一响应、鉴权与异常映射

### 7.1 响应信封

```json
{
  "base": {
    "code": 10000,
    "msg": "success"
  },
  "data": {}
}
```

- 除 `/health`、`/health/ready`、`/metrics`、`text/event-stream` 与 WebSocket 外，常规 JSON 接口均使用该信封。
- 双 Token：`Access-Token`（30min，`type="access"`）与 `Refresh-Token`（7d，`type="refresh"`，携带 `jti`；刷新轮换后旧 `jti` 写入 Redis 黑名单防重放）；同时兼容 `Authorization: Bearer <token>` 方便 Swagger / Apifox 调试。
- 业务异常映射：`BadRequestError(400/40001)`、`UnauthorizedError(401/40101)`、`PermissionDeniedError(403/40301)`、`NotFoundError(404/40401)`、`ConflictError(409/40901)`、`RateLimitError(429/42901)`、`UpstreamError(502/50201)`、`ServiceUnavailableError(503/50301)`、未捕获异常 `(500/50000)`。

## 8. 完整接口契约清单

> 注：标注「待终核」的作业 1 业务路径参考西二在线视频项目常见规范整理，导入 Apifox 终验前请对照 `https://doc.west2.online/` 逐条核对。

### 8.1 作业 1 核心接口（12 个必做）+ 双 Token 刷新

| 模块 | 方法与路径 | 格式 | 鉴权 | 核心请求参数 | 核心响应 `data` |
| --- | --- | --- | --- | --- | --- |
| 用户 | `POST /user/register` | `multipart/form-data` | 否 | `username`(3~32), `password`(6~72) | `{id, username, avatar_url, created_at}`（重名 `409`） |
| 用户 | `POST /user/login` | `multipart/form-data` | 否 | `username`, `password`, `code`(开启 MFA 必填) | `{user, access_token, refresh_token}` + 响应头 |
| 用户 | `GET /user/info` | Query | 是 | `user_id`(可选，缺省当前用户) | `{id, username, avatar_url, created_at, updated_at}`（`mfa_enabled` **仅本人查询时返回**） |
| 鉴权 | `POST /auth/refresh` | Header | Refresh | `Refresh-Token` | `{access_token, refresh_token}` |
| 视频 | `POST /video/publish` | `multipart/form-data` | 是 | `title`, `description`, `data`(视频), `cover`(可选) | `{id, title, video_url, cover_url, created_at}` |
| 视频 | `GET /video/list` | Query | 否 | `user_id`, `page_num`, `page_size` | `{items: VideoItem[], total}` |
| 视频 | `POST /video/search` | `multipart/form-data` | 否 | `keywords`, `page_num`, `page_size`, `from_date`, `to_date`, `username`（非空条件 **AND**；`LIKE` 转义 `%/_/\`；`to_date` 若仅含日期则包含当天全天 `< 次日 00:00`） | `{items: VideoItem[], total}` |
| 互动 | `POST /like/action` | `multipart/form-data` | 是 | `video_id` 或 `comment_id`(互斥), `action_type`(`1`/`2`) | `{liked: bool, like_count: int}` |
| 互动 | `POST /comment/publish` | `multipart/form-data` | 是 | `video_id`, `content`(1~500), `comment_id`(可选父评论，必须归属同一 `video_id`) | `CommentItem` |
| 互动 | `GET /comment/list` | Query | 否 | `video_id`, `comment_id`(可选查子回复), `page_num`, `page_size` | `{items: CommentItem[], total}` |
| 互动 | `DELETE /comment/delete` | Query | 是 | `comment_id` | `{deleted_id, deleted_count}`（不存在 `404`、越权 `403`；级联删除子回复与对应评论点赞，精确扣减 `video.comment_count`） |
| 社交 | `POST /relation/action` | `multipart/form-data` | 是 | `to_user_id`, `action_type`(`1`/`2`) | `{following: bool}`（禁关注自己） |
| 社交 | `GET /follow/list` | Query | 是 | `user_id`, `page_num`, `page_size` | `{items: UserBrief[], total}` |

### 8.2 作业 2 必做接口

| 模块 | 方法与路径 | 格式 | 鉴权 | 状态码 | 核心说明 |
| --- | --- | --- | --- | --- | --- |
| 视频 | `GET /video/popular` | Query | 否 | `200` | `page_num`, `page_size`；Redis 三灾防护 + 异常回源 DB；响应含 `cache_hit` 与 `source` |
| AI | `POST /api/chat/stream` | JSON | 是 | `200` | `{session_id?, message}`；SSE `meta` / `delta` / `done` / `error`；断连即取消 |
| AI | `GET /api/chat/sessions` | Query | 是 | `200` | 仅当前用户会话列表（分页） |
| AI | `GET /api/chat/sessions/{session_id}/messages` | Path+Query | 是 | `200` | 越权返 `403` |
| 任务 | `POST /api/jobs` | JSON | 是 | `202` | `{task_type, payload}`；入 ARQ 队列并返回 `job_id` |
| 任务 | `GET /api/jobs/{job_id}` | Path | 是 | `200` | 越权返 `403`；返回 `status`、`result`、`error` |
| 运维 | `GET /health` | — | 否 | `200` | 存活探针，固定 `{"status": "ok"}` |
| 运维 | `GET /health/ready` | — | 否 | `200`/`503` | 真实探测 DB `SELECT 1`、Redis `PING`（及 MinIO 可选状态），异常返 `503` |

### 8.3 作业 1 Bonus 接口

| 模块 | 方法与路径（待终核） | 格式 | 鉴权 | 核心说明 |
| --- | --- | --- | --- | --- |
| 用户 | `PUT /user/avatar/upload` | `multipart/form-data` | 是 | 图片校验后存 MinIO/local，更新 `users.avatar_url` |
| 用户 | `GET /auth/mfa/qrcode` | — | 是 | 生成 TOTP `secret`（Fernet 加密）、`otpauth://` URL 与 base64 二维码 |
| 用户 | `POST /auth/mfa/bind` | `multipart/form-data` | 是 | 校验 6 位 `code` 后启用 `mfa_enabled = true` |
| 视频 | `GET /video/feed` | Query | 否 | `latest_time`(可选毫秒时间戳), `limit`(默认 10)；游标分页返回 `{items, next_time}` |
| 互动 | `GET /like/list` | Query | 否 | `user_id`, `page_num`, `page_size`；点赞过的视频列表 |
| 互动增强 | 复用 `POST /comment/publish` & `POST /like/action` | Form | 是 | 支持 `comment_id` 楼中楼回复与评论点赞 |
| 社交 | `GET /follower/list` | Query | 是 | 粉丝列表（关注 `user_id` 的用户） |
| 社交 | `GET /friends/list` | Query | 是 | 互关好友列表（双方互相存在 `follows` 记录） |

### 8.4 作业 2 Bonus 接口与可观测性

| 模块 | 协议与路径 | 鉴权 | 核心说明 |
| --- | --- | --- | --- |
| AI 评测 | `POST /api/chat/feedback` | 是 | JSON `{message_id, rating: "up"\|"down", reason?, comment?}`，校验会话归属且仅允许对 `role="assistant"` 消息反馈 |
| 实时聊天 | `WS /ws/chat` | `Access-Token` | Redis 存活跃在线集合/心跳 TTL + **Pub/Sub（`acfun:ws:room:{room_id}`）** 支撑多实例广播；PG `ws_messages` 存历史；访问日志脱敏 Query `token` |
| 聊天历史 | `GET /api/ws/rooms/{room_id}/messages` | 是 | 分页拉取房间历史消息 + `GET /api/ws/rooms/{room_id}/online` 查当前在线人数 |
| 分片上传 | `POST /video/upload/init` | 是 | 初始化分片会话，返回 `upload_id`、`part_size`（默认 5MB） |
| 分片上传 | `PUT /video/upload/{upload_id}/parts/{part_number}` | 是 | 幂等上传单个分片（校验序号与大小） |
| 分片上传 | `POST /video/upload/{upload_id}/complete` | 是 | 合并分片校验完整性，入库 `videos` 并失效热门缓存 |
| 可观测性 | `GET /metrics` | 否 | Prometheus 指标：请求耗时、状态码计数、缓存命中/合并/降级、SSE 活跃数、ARQ 任务数 |

> 文件边界：视频 `.mp4/.mov/.webm`（上限 50MB），图片/头像 `.jpg/.jpeg/.png/.webp`（上限 5MB）；一律以雪花 ID / UUID 命名防路径穿越。

## 9. 数据库表设计（PostgreSQL 16）

所有主键为 `BIGINT`（雪花 ID），所有时间列为 `TIMESTAMPTZ`（UTC）。

| 表名 | 核心字段 | 关键约束与索引 |
| --- | --- | --- |
| `users` | `id`, `username`, `password_hash`, `avatar_url`, `mfa_secret_enc`, `mfa_enabled`, `created_at`, `updated_at` | `UNIQUE(username)` |
| `videos` | `id`, `user_id`, `title`, `description`, `video_url`, `cover_url`, `visit_count`, `like_count`, `comment_count`, `created_at`, `updated_at` | `FK(user_id)`；`INDEX(user_id, created_at DESC)`；`INDEX(like_count DESC, comment_count DESC, created_at DESC)` |
| `likes` | `id`, `user_id`, `video_id`(可空), `comment_id`(可空), `created_at` | 部分唯一索引：`UNIQUE(user_id, video_id) WHERE video_id IS NOT NULL`；`UNIQUE(user_id, comment_id) WHERE comment_id IS NOT NULL`；`CHECK` 二选一 |
| `comments` | `id`, `user_id`, `video_id`, `parent_id`(可空), `content`, `like_count`, `created_at` | `INDEX(video_id, created_at DESC)`；`INDEX(parent_id, created_at ASC)` |
| `follows` | `id`, `follower_id`, `following_id`, `created_at` | `UNIQUE(follower_id, following_id)`；`INDEX(follower_id, created_at DESC)`；`INDEX(following_id, created_at DESC)` |
| `chat_sessions` | `id`, `user_id`, `title`, `created_at`, `updated_at` | `INDEX(user_id, updated_at DESC)` |
| `chat_messages` | `id`, `session_id`, `role`, `content`, `interrupted`, `created_at` | `INDEX(session_id, created_at ASC)` |
| `chat_feedbacks` | `id`, `user_id`, `message_id`, `rating`, `reason`, `comment`, `created_at` | `UNIQUE(user_id, message_id)` |
| `ws_messages` | `id`, `room_id`, `sender_id`, `content`, `created_at` | `INDEX(room_id, created_at DESC)` |
| `upload_sessions` | `id`, `user_id`, `title`, `description`, `filename`, `storage_key`, `upload_token`, `total_size`, `part_size`, `status`, `parts_json`, `created_at`, `updated_at` | `INDEX(user_id, created_at DESC)` |
| `jobs` | `id`, `user_id`, `task_type`, `payload_json`, `status`, `result_json`, `error_message`, `created_at`, `updated_at` | `INDEX(user_id, created_at DESC)` |

## 10. AI 必补三项与压测方案

1. **`experiments/async_boundary.py`**：并发 5 请求对比 `async def + time.sleep(1)`（~5s）vs `def + time.sleep(1)`（~1s）vs `async def + await asyncio.sleep(1)`（~1s），输出耗时表并给出工程结论。
2. **SSE 断连取消**：`POST /api/chat/stream` 在每次 `yield` 前检查 `await request.is_disconnected()` 并捕获 `asyncio.CancelledError`，`finally` 关闭上游 `httpx` 流并写取消日志。
3. **`experiments/retry_demo.py`**：`httpx.AsyncClient` 显式 `timeout` + 指数退避（带抖动，针对超时 / `429` / `5xx`，最多 3 次）+ 降级返回值；使用 `httpx.MockTransport` 离线复现三种场景。
4. **`scripts/benchmark.py`**：并发压测 `GET /video/popular`（对比直查 DB vs Redis 缓存命中）与异步/同步对照，输出 P50 / P95 / QPS 并写入 `docs/REVIEW.md`。

## 11. 配置项（`.env.example`）

| 变量名 | 默认值 | 说明 |
| --- | --- | --- |
| `APP_ENV` | `dev` | `dev` / `test` / `prod` |
| `WORKER_ID` | `1` | 雪花 ID 节点号（`0~1023`） |
| `DATABASE_URL` | `postgresql+asyncpg://acfun:acfun@localhost:5432/acfun` | 异步数据库连接串 |
| `REDIS_URL` | `redis://localhost:6379/0` | Redis 连接串 |
| `STORAGE_BACKEND` | `local` | `local` 或 `minio`（Compose 默认 `minio`） |
| `MINIO_ENDPOINT` | `localhost:9000` | MinIO 服务地址 |
| `MINIO_ACCESS_KEY` | `minioadmin` | MinIO 访问密钥 |
| `MINIO_SECRET_KEY` | `minioadmin` | MinIO 秘密密钥 |
| `MINIO_BUCKET` | `acfun` | 默认 Bucket |
| `MINIO_SECURE` | `false` | 是否启用 HTTPS |
| `MINIO_PUBLIC_URL` | `http://localhost:9000` | 对外访问前缀 |
| `JOB_QUEUE_MODE` | `inline` | `arq` 或 `inline`（Compose 默认 `arq`） |
| `JWT_SECRET_KEY` | `change-me-in-env` | JWT 签名密钥（生产必须替换） |
| `MFA_ENCRYPTION_KEY` | 空 | Fernet 加密密钥（留空从 `JWT_SECRET_KEY` 派生） |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `30` | Access Token 有效期 |
| `REFRESH_TOKEN_EXPIRE_DAYS` | `7` | Refresh Token 有效期 |
| `RANKING_CACHE_TTL` | `60` | 排行榜缓存基础 TTL（秒） |
| `RANKING_CACHE_JITTER` | `10` | TTL 随机抖动幅度（秒） |
| `LLM_BASE_URL` / `LLM_API_KEY` / `LLM_MODEL` | 空 / 空 / `gpt-4o-mini` | 留空自动启用本地模拟流 |
| `LLM_TIMEOUT_SECONDS` | `15` | LLM 请求超时时间 |
| `CORS_ORIGINS` | `http://localhost:3000,http://localhost:5173` | 允许跨域源 |

## 12. 单体 vs 微服务取舍（回应 Bonus「尝试拆分服务」）

本项目以**清晰的三层单体 + 独立 ARQ Worker 容器**落地，不在考核阶段强行拆分为多套微服务 / gRPC，原因如下：

- **单体优势**：事务边界清晰（评论 + 计数 + 失效缓存可在一处原子回滚）、本地调试与 `pytest` 极快、部署运维成本低、符合当前流量规模。
- **已做的演进预留**：三层硬边界（`services/` 不引 HTTP、`repositories/` 不私自 `commit`）、雪花 ID（天然多节点唯一）、Redis 与 MinIO 解耦存储、独立 `worker` 进程已实现计算/异步分离。
- **何时值得拆微服务**：当视频转码/AI 推理出现明显异构算力隔离需求，或多团队独立发版时，再将 `chat` 或 `upload/media` 沿 `services/` 边界拆为独立服务（内部 RPC 可选 gRPC / Connect）。

## 13. Docker Compose、Makefile 与 GitHub 协作规范

### 13.1 Docker Compose 拓扑

- `postgres`: `postgres:16-alpine`，命名卷持久化，`pg_isready` healthcheck（表结构统一由 `api` 的 Alembic 管理，不重复挂载 `sql/init.sql`）
- `redis`: `redis:7-alpine`（开启 AOF），`redis-cli ping` healthcheck
- `minio`: `cgr.dev/chainguard/minio:latest`（原 `minio/minio` 官方仓库已从 Docker Hub 下架），命名卷持久化，healthcheck 兼容 `mc ready` / `curl` / `wget`；启动时自动创建 Bucket 并设匿名只读策略，对外 URL 走 `MINIO_PUBLIC_URL`（内部 API 走 `MINIO_ENDPOINT`）
- `api`: 多阶段 `uv` 构建，非 root 运行，`uvicorn --loop uvloop --http httptools --no-access-log`，`depends_on: service_healthy`，**唯一**执行 `alembic upgrade head` 的容器
- `worker`: 复用 `api` 镜像，`depends_on: api` / `postgres` / `redis` 健康后启动 `arq app.worker.WorkerSettings`（不重复执行数据库迁移）

### 13.2 对齐西二在线仓库的协作规范（参考 `fzuhelper-server` / `DomTok`）

- 仓库级 `.github/PULL_REQUEST_TEMPLATE.md`：中文 PR 自查清单（Conventional Commits 标题、签名提示、破坏性变更、类型、背景/改动、关联 Issue、Reviewer 提醒）。
- 仓库级 `.github/workflows/ci.yml`：针对 `2026` 分支的 `push` / `pull_request`（`permissions: contents: read`），拆分为 `format` / `lint` / `test` 作业并校验 `uv.lock` 一致性（`uv sync --locked`）。
- 仓库级 `.github/dependabot.yml`：可选定期检查 `uv` 与 GitHub Actions 依赖更新。
- `acfun/Makefile`：统一本地快捷命令（`fmt` / `lint` / `test` / `openapi` / `benchmark` / `up` / `down`）。
- 不强加无实际用途的 `CODE_OF_CONDUCT.md` / 多套 Issue 表单。
