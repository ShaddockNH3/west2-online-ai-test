.DEFAULT_GOAL := help

.PHONY: help sync fmt lint test openapi bench exp-async exp-retry up down logs migrate

help:
	@echo "常用命令："
	@echo "  make sync       安装并锁定 Python 依赖 (uv sync)"
	@echo "  make fmt        使用 ruff 格式化代码"
	@echo "  make lint       使用 ruff 静态检查"
	@echo "  make test       运行 pytest 测试套件"
	@echo "  make openapi    导出 docs/openapi.json（供 Apifox 导入）"
	@echo "  make exp-async  运行异步边界对比实验"
	@echo "  make exp-retry  运行超时/429 指数退避与降级实验"
	@echo "  make bench      运行排行榜压测对比脚本"
	@echo "  make migrate    执行 Alembic 数据库迁移"
	@echo "  make up         Docker Compose 一键启动全部服务"
	@echo "  make down       停止并移除 Docker Compose 服务"
	@echo "  make logs       查看 api 与 worker 日志"

sync:
	uv sync

fmt:
	uv run ruff format .

lint:
	uv run ruff check .
	uv run ruff format --check .

test:
	uv run pytest -v

openapi:
	uv run python scripts/export_openapi.py

exp-async:
	uv run python experiments/async_boundary.py

exp-retry:
	uv run python experiments/retry_demo.py

bench:
	uv run python scripts/benchmark.py

migrate:
	uv run alembic upgrade head

up:
	docker compose up -d --build

down:
	docker compose down

logs:
	docker compose logs -f api worker
