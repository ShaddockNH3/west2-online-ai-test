# AGENTS.md

这份说明给在本目录（`acfun/`）里干活的人和 AI 编码助手看。内容尽量短，只写「踩过会疼的规矩」。

## 项目是什么

West2 `Agent 0`（作业 1 + 作业 2 + 全部 Bonus）的 FastAPI 参考实现。

采用**标准三层架构**：`api` → `services` → `repositories`（外部 I/O 适配并列放 `clients/`，`core/` 算横切基础设施，不算第四层）。

主库是 **PostgreSQL 16**，主键统一用应用层生成的 **64-bit 雪花 ID**，全套服务跑在 **Docker Compose** 里。

## 动手前先看

- 架构与全部接口契约：[docs/DESIGN.md](./docs/DESIGN.md)
- 踩坑与实测数据：[docs/REVIEW.md](./docs/REVIEW.md)
- 导出的 OpenAPI：[docs/openapi.json](./docs/openapi.json)

## 改完必跑

```bash
uv run ruff format --check .
uv run ruff check .
uv run pytest -q
```

- 改了路由或 Schema，顺手跑 `uv run python scripts/export_openapi.py` 更新 `docs/openapi.json`。
- 改了 Markdown 文档，跑 `markdownlint --fix README.md docs/DESIGN.md docs/REVIEW.md AGENTS.md`（规则见仓库根目录 `.markdownlint.json`）。
- 动了 `Dockerfile`、`docker-compose.yml`、Alembic 迁移、MinIO 或 SSE 断连逻辑，务必实跑一次 `docker compose up -d --build` —— 不少坑在 SQLite + `FakeRedis` 单测里根本露不出来。

## 三层硬边界（AST 测试直接锁死）

`tests/test_architecture.py` 会扫代码，违者直接红灯：

1. `app/services/*.py` **禁止** `import fastapi` 或抛 `HTTPException`；业务错误一律抛 `app/core/exceptions.py`，由 `app/api/errors.py` 查表映射状态码。
2. `app/api/routes/*.py` **禁止**直连 `app.repositories`、`sqlalchemy.orm`、`httpx`。
3. `app/repositories/*.py` **禁止**私自调用 `session.commit()`，写操作只用 `flush()`；跨表事务统一由 `services/` 收口 `commit` / `rollback`。
4. ORM `models/` 不直接进响应体，一律走 `schemas/`（确保雪花 ID 输出为 `string`，且绝不漏出 `password_hash`、`mfa_secret_enc`）。

## 已经踩过的坑，别再踩第二遍

- **别在 `docker-compose.yml` 里挂 `sql/init.sql` 到 `docker-entrypoint-initdb.d/`**：`api` 启动时会跑 `alembic upgrade head`，两边都建表会直接炸 `relation "users" already exists`。`sql/init.sql` 只留在仓库里对照查阅，容器内建表统一交给 Alembic。
- **别把 MinIO 镜像改回 `minio/minio`**：官方已从 Docker Hub 撤下，现在用的是免登录可拉取的 `cgr.dev/chainguard/minio:latest`。
- **MinIO `compose_object` 有 5MB 硬门槛**：非末尾分片小于 5MB 会直接抛 `ValueError`，所以 `MinioStorageClient.compose_parts` 保留了「大文件服务端零拷贝合成 + 小分片流式合并回退」。
- **SSE 断连的 `finally:` 里别裸写 `await db.commit()`**：`curl -N` 断连触发 `asyncio.CancelledError` 后，普通的 `await` 会被二次取消导致 `interrupted=True` 写不进去；必须走 `asyncio.create_task` + `asyncio.shield`。
- **别换回 Starlette `BaseHTTPMiddleware`**：`app/api/middleware.py` 是纯 ASGI 中间件，省掉了 TaskGroup / 内存流开销，也不会吞 SSE 断连信号。
- **`GET /video/popular` 命中缓存时不借 DB 连接**：改走 `session_factory` 懒开会话 + Redis Lua 单 RTT 读取（`FakeRedis` 不支持 `eval`，用 `WeakSet` 记住回退标志，别改回 `set[int]` 存 `id()`）。
- **保持 PostgreSQL 与 SQLite 双兼容**：`likes` 的部分唯一索引同时写 `postgresql_where` 和 `sqlite_where`；计数递减用 `CASE WHEN ... > step THEN ... ELSE 0 END`（SQLite 没有 `GREATEST`）；计数更新用 `UPDATE ... RETURNING`（PG 16 和 SQLite 3.35+ 都支持）。
- **阻塞调用一律移出事件循环**：Argon2 哈希与同步的 `minio` SDK 调用都包了 `asyncio.to_thread`；大文件上传走 `SpooledTemporaryFile(max_size=5MB)` 自动溢盘。
- **`worker` 容器不要跑 `alembic upgrade head`**：迁移只留给 `api` 执行，避免并发抢锁。
- **只动 `acfun/` 和 `.github/`**：仓库根目录下的 `foundation/` 是别的作业，别顺手改或格式化。
- **提交与安全**：走分支 + Conventional Commits；绝不提交 `.env`、`*.db`、`uploads/` 或真实密钥；日志禁止打印 `password`、Token、API Key 与 WS 的 `query_string`。
