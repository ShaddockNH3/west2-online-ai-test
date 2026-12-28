# Agent 0 复盘报告（AcFun 后端）

## 1. 问题重述

围绕一个可落地的视频网站后端（AcFun），按 **标准三层架构**（`api` → `services` → `repositories` + 并列外部适配层 `clients/`）完成核心业务接口、双 Token 安全体系、Redis 热门榜缓存、AI 对话 SSE 流式与断连取消、异步任务、健康探针、容器化部署与核心链路自动化测试。

## 2. 完成情况

### 作业 1（核心 + Bonus）

- [x] 用户模块：注册、登录、用户信息（`mfa_enabled` 仅本人可见）、双 Token + Refresh 轮换（`jti` 黑名单防重放）
- [x] 密码安全：`pwdlib[argon2]` 加盐哈希，经 `asyncio.to_thread` 移出事件循环
- [x] 视频模块：投稿（1MB 分块流式上传 + 格式/大小校验）、发布列表分页、多条件 AND 搜索（转义 `%/_/\`，日期 `to_date` 覆盖全天）
- [x] 互动模块：视频/评论互斥点赞、评论与楼中楼回复（禁跨视频回复）、评论列表、仅本人可删评论（级联删子回复与点赞并精确扣减计数）
- [x] 社交模块：关注/取关（禁关注自己）、关注列表、粉丝列表、互关好友列表
- [x] Bonus：上传头像、游标视频流（`/video/feed`）、点赞列表（`/like/list`）、MFA 二维码生成（Fernet 加密种子）与绑定校验
- [x] 交付物：`docs/DESIGN.md`、`sql/init.sql`、`alembic/`、`docs/openapi.json`（35 条 HTTP 路径）、`README.md`
- [ ] 待人工核验：导入 Apifox 对照线上 `https://doc.west2.online/` 逐条终核路径与字段名

### 作业 2（工程进阶 + 必补三项 + Bonus）

- [x] 标准三层架构 + `tests/test_architecture.py` AST 静态依赖守卫
- [x] 数据库与迁移：PostgreSQL 16 ORM + `sql/init.sql` + Alembic `0001_init`（兼容 SQLite 单测）
- [x] 雪花 ID（64-bit `BIGINT`，自定义 Epoch `2026-01-01 UTC`，时钟回拨保护，JSON 序列化为 `string`）
- [x] Redis 热门排行榜缓存（版本号 `INCR` 零 `KEYS *` 失效 + `SingleFlight` + 分布式短锁 + TTL 随机抖动 + 空结果短 TTL + 异常降级回源 DB）
- [x] AI 对话 SSE 流式接口（两段式短事务不长占 DB 连接、`request.is_disconnected()` + `asyncio.CancelledError` 断连取消、无 Key 模拟回退）
- [x] 会话列表与历史消息查询（严格本人越权校验 `403`）+ 对话反馈（`POST /api/chat/feedback`，仅限 `assistant` 消息）
- [x] 异步任务（`POST /api/jobs` 返 `202`，`GET /api/jobs/{id}` 状态机 `pending`/`running`/`done`/`failed`，支持 `arq` Worker 与 `inline` 双模式）
- [x] 健康探针（`/health`、`/health/ready` 真实探测 DB/Redis/MinIO，异常返 `503`）
- [x] 中间件与可观测性：`X-Request-Id` 透传/生成、`structlog` JSON 日志（敏感字段脱敏 + 不记 Query 串）、Prometheus `/metrics`
- [x] AI 必补实验 1：`experiments/async_boundary.py`（5 并发对比实测通过）
- [x] AI 必补实验 3：`experiments/retry_demo.py`（429 重试恢复、超时降级、400 不重试实测通过）
- [x] Docker 全栈联调：`Dockerfile`（多阶段 `uv` 非 root）、`docker-compose.yml`（`api` + `worker` + `postgres:16-alpine` + `redis:7-alpine` + `cgr.dev/chainguard/minio:latest`）、`.dockerignore`，已实跑 `docker compose up -d --build` 五容器全部 `Healthy`
- [x] 真实联调验证：PostgreSQL 16、Redis 7 缓存（miss → hit → invalidate）、MinIO 公网下载与分片合并、ARQ 独立 `worker` 容器消费任务、`curl -N` SSE 中途断连取消并持久化 `interrupted=true`、`/health/ready` 全绿、`/metrics` 均已实测通过
- [x] Markdown 校验：已安装 `markdownlint` 并添加 `.markdownlint.json`（仅关闭 `MD013`），全部文档通过 `markdownlint --fix`（0 错误）
- [x] GitHub 协作规范：`.github/PULL_REQUEST_TEMPLATE.md`、`.github/workflows/ci.yml`、`.github/dependabot.yml`、`Makefile`
- [x] 自动化测试：`18 passed`（含 AST、雪花 ID、双 Token、越权、缓存降级、SSE 断连、WS 聊天、Jobs、健康探针）

## 3. 实测数据记录

### 3.1 `pytest` 与静态检查

- `uv run ruff check .`：`All checks passed!`
- `uv run pytest -q`：`18 passed, 1 warning in 5.40s`

### 3.2 异步边界实验（`experiments/async_boundary.py`，5 并发 × 0.4s）

| 端点 | 总耗时 | 各请求耗时 (s) |
| --- | --- | --- |
| `/async-blocking`（`async def` + `time.sleep`） | `2.06s` | `[0.44, 0.82, 1.22, 1.63, 2.03]` |
| `/sync-threadpool`（`def` + `time.sleep`） | `0.42s` | `[0.41, 0.42, 0.42, 0.42, 0.41]` |
| `/async-nonblocking`（`async def` + `asyncio.sleep`） | `0.41s` | `[0.41, 0.41, 0.41, 0.41, 0.41]` |

### 3.3 超时、429 指数退避与降级实验（`experiments/retry_demo.py`）

- 429 限流后恢复：`ok=True, attempts=3, degraded=False, status=200`
- 持续超时耗尽重试：`ok=False, attempts=4, degraded=True, status=None`（返回默认降级推荐）
- 400 参数错误：`ok=False, attempts=1, degraded=True, status=400`（不无意义重试）

### 3.4 热门排行榜压测对比（`scripts/benchmark.py`，120 请求 / 20 并发）

> 注：本机无常驻 PG/Redis，以下为 ASGI + SQLite + `FakeRedis` 离线对照数据；优化后已关闭压测脚本逐请求 stdout 日志以避免终端 I/O 噪声，同时叠加了纯 ASGI 中间件、命中缓存零 DB 会话借出、预序列化 JSON 直返等优化。

| 阶段 / 场景 | QPS | Avg (ms) | P50 (ms) | P95 (ms) | 总耗时 (s) |
| --- | --- | --- | --- | --- | --- |
| 优化前 · 无缓存（直查 DB） | `445.4` | `42.71` | `41.80` | `56.90` | `0.269` |
| 优化前 · Redis 缓存命中 | `1593.3` | `11.86` | `12.14` | `14.46` | `0.075` |
| 优化后 · 无缓存（直查 DB） | `461.8` | `40.57` | `40.28` | `52.89` | `0.260` |
| 优化后 · Redis 缓存命中 | `2254.5` | `8.36` | `8.73` | `10.11` | `0.053` |

## 4. 项目亮点与踩坑记录

1. **用 AST 测试守住三层架构**：口头约定很快就会腐烂，直接写 `tests/test_architecture.py` 卡死 `services/` 禁引 FastAPI、`api/routes/` 禁引仓储/ORM/httpx、`repositories/` 禁私自 `commit()`。
2. **排行榜缓存失效不用 `KEYS *`**：改用版本号键 `acfun:video:popular:ver`，事务 `commit` 成功后执行 `INCR` O(1) 逻辑失效所有分页组合，避免阻塞 Redis 主线程。
3. **SSE 两段式短事务**：流式等待 LLM 期间不占数据库连接池，断连或 `CancelledError` 时新开短事务写入 `interrupted=True`，避免慢流拖干 DB 连接池。
4. **SQL 方言与异步避坑**：SQLite 不支持 `GREATEST`，改为标准 SQL `CASE WHEN`；`likes` 部分唯一索引同时声明 `postgresql_where` 与 `sqlite_where`；`pwdlib[argon2]` 和 `minio` 同步 SDK 均通过 `asyncio.to_thread` 移出事件循环。
5. **双容器迁移竞态**：Docker Compose 中仅 `api` 执行 `alembic upgrade head`，`worker` 仅等待依赖健康后消费 ARQ 队列。
6. **真实 Docker 全栈联调抓出的 4 个实战坑（已全部修复）**：
   - `minio/minio` 官方镜像已从 Docker Hub 下架导致 `pull access denied`，切换为免登录可拉取的 `cgr.dev/chainguard/minio:latest`；
   - `postgres` 挂载 `sql/init.sql` 与 `api` 执行 `alembic upgrade head` 双重初始化触发 `relation "users" already exists`，改为由 Alembic 单一数据源管理容器内建表；
   - MinIO `compose_object` 要求非末尾分片 ≥ 5MB（小分片直接报 `ValueError`），已在 `MinioStorageClient.compose_parts` 中增加小分片自动合并回退；
   - `curl -N` 断连触发 `asyncio.CancelledError` 时，`finally` 中普通 `await db.commit()` 会被二次取消导致 `interrupted=true` 未落库，已改为 `asyncio.create_task` + `asyncio.shield` 保护短事务提交。
7. **深度性能审查落地（7 项实打实的优化）**：
   - 将 Starlette `BaseHTTPMiddleware` 重写为纯 ASGI 中间件（消除每请求 TaskGroup/内存流开销，且不干扰 SSE 断连信号）；
   - `GET /video/popular` 改为按需借用 DB 会话（缓存命中 0 次连接池借出），并用单次 Redis Lua 脚本原子读取版本号与缓存值（2 RTT → 1 RTT，对不支持 Lua 的客户端用 `WeakSet` 记忆回退避免重复报错）；
   - 缓存中直接存预序列化 JSON（`id` 字符串化、时间已格式化），命中后直接 `JSONResponse` 返回，跳过 `datetime.fromisoformat()` 与 Pydantic 二次校验；
   - `incr_like_count` / `incr_comment_count` 改用单条 `UPDATE ... RETURNING`（2 SQL RTT → 1 SQL RTT）；
   - `recalc_counts` 由 `3N+1` 循环查库爆炸改为批量 `GROUP BY` 聚合，仅更新真正存在偏差的行；
   - `like_action` 仅在 DB 状态实际变更时递增排行榜缓存版本号，杜绝无效取消点赞引发的缓存抖动；
   - MinIO 上传与小分片合并改用 `SpooledTemporaryFile(max_size=5MB)` 自动溢盘保护内存；容器启动启用 `uvicorn --loop uvloop --http httptools --no-access-log`。

## 5. 单体 vs 微服务取舍（进阶思考）

本项目最终选择「**清晰的三层单体 + 独立 ARQ Worker 容器**」，而非强行拆分为多套 gRPC 微服务：

- **当前收益**：点赞/评论/计数/删评论级联可以在单库事务内原子提交或回滚；本地开发、CI 与 `pytest` 成本极低。
- **已做的演进预留**：三层硬边界清晰、雪花 ID 天然支持多节点、Redis 与 MinIO 解耦存储、Worker 独立容器运行。
- **何时再拆分**：当 AI 推理或视频转码需要独立 GPU/CPU 弹性扩缩容，或多团队需要独立发版时，沿 `services/` 边界将 `chat` 或 `media/upload` 拆为独立服务（内部 RPC 可选用 gRPC）。

## 6. 吐槽（对 `agent0.md` 的建议）

1. 作业 1 放宽了「不限目录分层」，但正文开头仍保留「单文件塞上千行必挂」，建议补一句底线（至少按模块拆文件且用 SQLAlchemy ORM，方便迁 PG/MySQL）。
2. `doc.west2.online` 没有 AI 对话 SSE 和 `jobs` 契约，建议在文档里给出一套推荐路径与事件格式，减少同学猜字段成本。
3. 「必须用 Apifox」和括号里「Swagger / OpenAPI 或 Apifox 导出」略微打架，直接建议「FastAPI 导出 `openapi.json` 导入 Apifox 即可」会更顺滑。
