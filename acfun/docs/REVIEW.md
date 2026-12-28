# Agent 0 复盘报告（AcFun 后端）

## 1. 这份作业到底要解决什么

说白了就是两件事：先让 AcFun 的核心看片链路跑得起来，再把它从「勉强能跑的 Demo」改造成**分层干净、能抗并发、挂了能查、一条命令拉得起来**的后端。

这次直接按标准三层架构落地（`api` → `services` → `repositories` + 并列 `clients/`），补齐 PostgreSQL 16、雪花 ID、Redis、ARQ、MinIO、AI SSE 与 WebSocket；每一步都自己跑过实测，不靠感觉交差。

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

- 真实 Docker 全栈联调补充：新镜像启用 `uvloop` + `httptools` + `--no-access-log` 后，`GET /video/popular` 已在真实 **Redis 7** 上跑通 Lua 脚本（`miss → db_refreshed`、`hit → redis`），纯 ASGI `X-Request-Id` 透传正常。

## 4. 踩坑记录与取舍

讲实话，这套项目最值钱的不是「写完了 35 条接口」，而是真上 Docker 跑起来以后抓出的几个坑：

1. **用 AST 测试守住三层架构**：口头约定过两周必烂，不如直接写 `tests/test_architecture.py` 卡死 `services/` 禁引 FastAPI、`api/routes/` 禁引仓储/ORM/httpx、`repositories/` 禁私自 `commit()`。
2. **排行榜缓存失效不用 `KEYS *`**：维护版本号键 `acfun:video:popular:ver`，事务 `commit` 成功后 `INCR` 一下，所有分页组合 O(1) 逻辑失效。
3. **SSE 两段式短事务 + `asyncio.shield`**：流式等 LLM 吐字期间绝不占着 DB 连接池。更阴的是，真用 `curl -N` 断连时，Starlette 抛出的 `CancelledError` 会把 `finally:` 里普通的 `await db.commit()` 也一起取消掉——后来包了 `asyncio.create_task` + `asyncio.shield` 才让 `interrupted=true` 稳稳落进 PostgreSQL。
4. **`minio/minio` 撤库 & 5MB 分片门槛**：拉镜像时直接吃了个 `pull access denied`，换成了免登录可用的 `cgr.dev/chainguard/minio:latest`；合并分片时又撞上 S3 协议硬限制（非末尾分片必须 ≥ 5MB），只好做了「大文件服务端 `compose_object` + 小分片流式合并回退」。
5. **双重初始化冲突 & 并发迁移竞态**：`postgres` 挂载 `sql/init.sql` 再加 `api` 跑 `alembic upgrade head`，首启直接报 `relation "users" already exists`；干脆让 Alembic 当容器内唯一数据源，`worker` 也不重复跑迁移。
6. **压测后顺手挤掉的 7 处水分**：去掉 Starlette `BaseHTTPMiddleware` 换纯 ASGI 中间件；`GET /video/popular` 缓存命中不借 DB 连接、单次 Lua RTT 取版本+值（用 `WeakSet` 记不支持 Lua 的客户端回退）；存预序列化 JSON 直接 `JSONResponse` 返回；计数更新改 `UPDATE ... RETURNING`；`recalc_counts` 从 `3N+1` 改批量 `GROUP BY`；无效取关不再误刷排行榜缓存；MinIO 上传改 `SpooledTemporaryFile(max_size=5MB)` 溢盘，容器启动开 `uvloop` + `httptools`。

## 5. 单体 vs 微服务取舍（进阶思考）

本项目最终选择「**清晰的三层单体 + 独立 ARQ Worker 容器**」，而非强行拆分为多套 gRPC 微服务：

- **当前收益**：点赞/评论/计数/删评论级联可以在单库事务内原子提交或回滚；本地开发、CI 与 `pytest` 成本极低。
- **已做的演进预留**：三层硬边界清晰、雪花 ID 天然支持多节点、Redis 与 MinIO 解耦存储、Worker 独立容器运行。
- **何时再拆分**：当 AI 推理或视频转码需要独立 GPU/CPU 弹性扩缩容，或多团队需要独立发版时，沿 `services/` 边界将 `chat` 或 `media/upload` 拆为独立服务（内部 RPC 可选用 gRPC）。

## 6. 吐槽（对 `agent0.md` 的建议）

1. 作业 1 放宽了「不限目录分层」，但正文开头仍保留「单文件塞上千行必挂」，建议补一句底线（至少按模块拆文件且用 SQLAlchemy ORM，方便迁 PG/MySQL）。
2. `doc.west2.online` 没有 AI 对话 SSE 和 `jobs` 契约，建议在文档里给出一套推荐路径与事件格式，减少同学猜字段成本。
3. 「必须用 Apifox」和括号里「Swagger / OpenAPI 或 Apifox 导出」略微打架，直接建议「FastAPI 导出 `openapi.json` 导入 Apifox 即可」会更顺滑。
