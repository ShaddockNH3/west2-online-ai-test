# Agent 0 复盘报告（AcFun 后端）

## 1. 问题重述

围绕一个视频网站后端（AcFun），按 **标准三层架构**（`api` → `services` → `repositories` + 并列外部适配层 `clients/`）完成核心业务接口、双 Token 安全体系、Redis 热门榜缓存、AI 对话 SSE 流式与断连取消、异步任务、健康探针、容器化部署与自动化测试。

## 2. 完成情况

### 作业 1（核心 + Bonus）

- [x] 用户模块：注册、登录、用户信息（`mfa_enabled` 仅本人可见）、双 Token + Refresh 轮换（`jti` 黑名单防重放）
- [x] 密码安全：`pwdlib[argon2]` 加盐哈希，经 `asyncio.to_thread` 移出事件循环
- [x] 视频模块：投稿（1MB 分块流式上传 + 格式/大小校验）、发布列表分页、多条件 AND 搜索（转义 `%/_/\`，日期 `to_date` 覆盖全天）
- [x] 互动模块：视频/评论互斥点赞、评论与楼中楼回复（禁跨视频回复）、评论列表、仅本人可删评论（级联删子回复与点赞并精确扣减计数）
- [x] 社交模块：关注/取关（禁关注自己）、关注列表、粉丝列表、互关好友列表
- [x] Bonus：上传头像、游标视频流（`/video/feed`）、点赞列表（`/like/list`）、MFA 二维码生成（Fernet 加密种子）与绑定校验
- [x] 交付物：`docs/DESIGN.md`、`AGENTS.md`、`sql/init.sql`、`alembic/`、`docs/openapi.json`（35 条 HTTP 路径）、`README.md`
- [ ] 待人工核验：导入 Apifox 对照线上 `https://doc.west2.online/` 逐条终核路径与字段名

### 作业 2（工程进阶 + 必补三项 + Bonus）

- [x] 标准三层架构 + `tests/test_architecture.py` AST 静态依赖守卫
- [x] 数据库与迁移：PostgreSQL 16 ORM + `sql/init.sql` + Alembic `0001_init`（兼容 SQLite 单测）
- [x] 雪花 ID（64-bit `BIGINT`，自定义 Epoch `2026-01-01 UTC`，时钟回拨保护，JSON 序列化为 `string`）
- [x] Redis 热门排行榜缓存（版本号 `INCR` 零 `KEYS *` 失效 + Lua 单 RTT + `WeakSet` 回退 + `SingleFlight` + 分布式短锁 + TTL 随机抖动 + 空结果短 TTL + 异常降级回源 DB）
- [x] AI 对话 SSE 流式接口（两段式短事务不长占 DB 连接、`request.is_disconnected()` + `asyncio.CancelledError` 断连取消、`asyncio.shield` 保护 `interrupted=true` 落库、无 Key 模拟回退）
- [x] 会话列表与历史消息查询（严格本人越权校验 `403`）+ 对话反馈（`POST /api/chat/feedback`，仅限 `assistant` 消息）
- [x] 异步任务（`POST /api/jobs` 返 `202`，`GET /api/jobs/{id}` 状态机 `pending`/`running`/`done`/`failed`，支持 `arq` Worker 与 `inline` 双模式）
- [x] 健康探针（`/health`、`/health/ready` 真实探测 DB/Redis/MinIO，异常返 `503`）
- [x] 中间件与可观测性：纯 ASGI `X-Request-Id` 中间件、`structlog` JSON 日志（敏感字段脱敏 + 不记 Query 串）、Prometheus `/metrics`
- [x] AI 必补实验 1：`experiments/async_boundary.py`（5 并发对比实测通过）
- [x] AI 必补实验 3：`experiments/retry_demo.py`（429 重试恢复、超时降级、400 不重试实测通过）
- [x] Docker 全栈联调：`Dockerfile`（多阶段 `uv` 非 root、`uvloop` + `httptools`）、`docker-compose.yml`（`api` + `worker` + `postgres:16-alpine` + `redis:7-alpine` + `cgr.dev/chainguard/minio:latest`）、`.dockerignore`，五容器全部 `Healthy`
- [x] 真实联调验证：PostgreSQL 16、Redis 7（含 Lua 脚本 `miss → hit`）、MinIO 公网下载与分片合并、ARQ 独立 `worker` 容器消费任务、`curl -N` SSE 中途断连取消并持久化 `interrupted=true`、`/health/ready`、`/metrics` 均已实测通过
- [x] Markdown 校验：`.markdownlint.json`（关闭 `MD013`），全部文档通过 `markdownlint --fix`
- [x] GitHub 协作规范：`.github/PULL_REQUEST_TEMPLATE.md`、`.github/workflows/ci.yml`、`.github/dependabot.yml`、`Makefile`
- [x] 自动化测试：`19 passed`（含 AST、雪花 ID、双 Token、越权、缓存降级、SSE 断连、WS 聊天、Jobs、健康探针、前缀碰撞路径穿越拦截）

## 3. 实测数据记录

### 3.1 `pytest` 与静态检查

- `uv run ruff format --check .`：`89 files already formatted`
- `uv run ruff check .`：`All checks passed!`
- `uv run pytest -q`：`19 passed, 1 warning in 5.34s`

### 3.2 异步边界实验（`experiments/async_boundary.py`，5 并发 × 0.4s）

| 端点 | 总耗时 | 各请求耗时 (s) |
| --- | --- | --- |
| `/async-blocking`（`async def` + `time.sleep`） | `2.06s` | `[0.44, 0.82, 1.22, 1.63, 2.03]` |
| `/sync-threadpool`（`def` + `time.sleep`） | `0.42s` | `[0.41, 0.42, 0.42, 0.42, 0.41]` |
| `/async-nonblocking`（`async def` + `asyncio.sleep`） | `0.41s` | `[0.41, 0.41, 0.41, 0.41, 0.41]` |

### 3.3 超时、429 指数退避与降级实验（`experiments/retry_demo.py`）

- 429 限流后恢复：`ok=True, attempts=3, degraded=False, status=200`
- 持续超时耗尽重试：`ok=False, attempts=4, degraded=True, status=None`（返回默认降级推荐）
- 400 参数错误：`ok=False, attempts=1, degraded=True, status=400`（不重试）

### 3.4 热门排行榜压测对比（`scripts/benchmark.py`，120 请求 / 20 并发）

> 注：本机无常驻 PG/Redis，以下为 ASGI + SQLite + `FakeRedis` 离线对照数据；优化后关闭了压测脚本逐请求 stdout 日志以避免终端 I/O 噪声，同时叠加了纯 ASGI 中间件、命中缓存零 DB 会话借出与预序列化 JSON 直返。

| 阶段 / 场景 | QPS | Avg (ms) | P50 (ms) | P95 (ms) | 总耗时 (s) |
| --- | --- | --- | --- | --- | --- |
| 优化前 · 无缓存（直查 DB） | `445.4` | `42.71` | `41.80` | `56.90` | `0.269` |
| 优化前 · Redis 缓存命中 | `1593.3` | `11.86` | `12.14` | `14.46` | `0.075` |
| 优化后 · 无缓存（直查 DB） | `461.8` | `40.57` | `40.28` | `52.89` | `0.260` |
| 优化后 · Redis 缓存命中 | `2254.5` | `8.36` | `8.73` | `10.11` | `0.053` |

### 3.5 Docker Compose 全栈实测

- `GET /health/ready`：`200 {"status":"ready","checks":{"db":{"ok":true},"redis":{"ok":true},"storage":{"ok":true,"backend":"minio"}}}`
- Redis 7 Lua 脚本：`miss → db_refreshed`、`hit → redis`
- ARQ Worker：`job_enqueued_arq` → `worker-1` 消费完成（`0.24s`）→ `status: "done"`
- SSE 断连：`curl -N` 中途断开触发 `sse_stream_cancelled`（`chars_sent: 14`），PostgreSQL 成功写入 `interrupted: true`

## 4. 项目亮点与踩坑记录

1. **AST 分层守卫**：通过 `tests/test_architecture.py` 强制约束 `services/` 禁引 FastAPI、`api/routes/` 禁引仓储/ORM/httpx、`repositories/` 禁私自 `commit()`。
2. **排行榜缓存版本号失效**：维护 `acfun:video:popular:ver`，事务 `commit` 成功后执行 `INCR` O(1) 逻辑失效所有分页组合，不使用阻塞式 `KEYS *`。
3. **SSE 两段式短事务与 `shield`**：流式等待期间不占用 DB 连接池；断连触发 `asyncio.CancelledError` 时通过 `asyncio.create_task` + `asyncio.shield` 保护 `interrupted=true` 短事务提交。
4. **Docker 联调问题修复**：
   - `minio/minio` 官方仓库已从 Docker Hub 移除，切换为 `cgr.dev/chainguard/minio:latest`；
   - `postgres` 挂载 `sql/init.sql` 与 `api` 执行 `alembic upgrade head` 冲突，改为仅由 Alembic 管理容器内建表；
   - MinIO `compose_object` 要求非末尾分片 ≥ 5MB，增加小分片自动合并回退。
5. **性能优化（7 项）**：
   - 纯 ASGI 中间件替代 `BaseHTTPMiddleware`；
   - `GET /video/popular` 按需借用 DB 会话（缓存命中零连接借出）+ 单次 Redis Lua RTT 读取（`weakref.WeakSet` 记忆不支持 `eval` 的客户端回退）；
   - 缓存存预序列化 JSON，命中直接 `JSONResponse` 返回；
   - `incr_like_count` / `incr_comment_count` 改用 `UPDATE ... RETURNING`（兼容 PG 与 SQLite）；
   - `recalc_counts` 改为批量 `GROUP BY` 聚合，仅更新存在偏差的行；
   - `like_action` 仅在 DB 状态实际变更时递增排行榜版本号；
   - MinIO 上传与小分片合并改用 `SpooledTemporaryFile(max_size=5MB)`，容器启用 `uvicorn --loop uvloop --http httptools --no-access-log`。

## 5. 单体 vs 微服务取舍

本项目采用「**三层单体 + 独立 ARQ Worker 容器**」，未强行拆分为多套 gRPC 微服务：

- **当前优势**：点赞、评论、计数更新与级联删除可在单库事务内原子提交或回滚；本地开发、CI 与 `pytest` 成本较低。
- **演进预留**：三层边界清晰、雪花 ID 支持多节点发号、Redis 与 MinIO 解耦存储、Worker 已独立部署。
- **拆分时机**：当 AI 推理或视频转码需要独立算力弹性扩缩容，或多团队需要独立发版时，再沿 `services/` 边界拆分为独立服务（内部 RPC 可选用 gRPC）。

## 6. 协作分工

本项目由仓库负责人主导需求与关键决策，AI 助手负责调研、实现与验证执行：

| 角色 | 主要负责内容 |
| --- | --- |
| **仓库负责人** | 重新设计 `Agent 0` 考核需求；追问并明确两层 / 三层 / 四层边界，最终拍板标准三层架构、PostgreSQL 16、雪花 ID、全量必做与 Bonus 范围及 Docker 部署；确定先定设计契约再动代码的流程；指定参考西二在线 `fzuhelper-server` 与社区 `AGENTS.md` 规范；推动 PR 流程、`markdownlint`、真实 Docker 联调、性能优化与安全审查；校准文档表述为克制的技术风格；后续负责对照 `doc.west2.online` 终核 Apifox 接口、审核并推送合并 PR |
| **AI 助手** | 调研同类 FastAPI / 视频后端仓库及 `fzuhelper-server` / `DomTok` 配置，编写与同步 `docs/DESIGN.md`、`AGENTS.md`、`README.md`、`docs/REVIEW.md` 及 `.github/` 模板；实现 `app/` 三层代码、ARQ Worker、MinIO / local 存储、SSE / WebSocket、Alembic、`sql/init.sql`、Docker 配置、实验与压测脚本及 19 条 `pytest`（含 AST 依赖守卫）；在 Docker Desktop 中完成全栈联调并修复 MinIO 镜像、双重初始化、5MB 分片限制与 SSE `CancelledError` 落库问题；执行 7 项性能优化、6 项 Docker 一键部署加固与 3 处安全隐患修复；完成 `ruff`、`pytest`、`markdownlint --fix` 校验及 `feat/acfun` 本地提交 |

## 7. 吐槽（对 `agent0.md` 的建议）

1. 作业 1 放宽了「不限目录分层」，但正文开头仍保留「单文件塞上千行必挂」，建议补一句底线（至少按模块拆文件且用 SQLAlchemy ORM，方便迁 PG/MySQL）。
2. `doc.west2.online` 没有 AI 对话 SSE 和 `jobs` 契约，建议在文档中给出推荐路径与事件格式。
3. 「必须用 Apifox」和括号里「Swagger / OpenAPI 或 Apifox 导出」略微冲突，直接写「导出 FastAPI `openapi.json` 导入 Apifox」更清晰。
