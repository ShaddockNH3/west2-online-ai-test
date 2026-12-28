"""排行榜缓存优化前后压测对比脚本（离线复现：SQLite + FakeRedis vs 直查 DB）。

运行：uv run python scripts/benchmark.py
"""

from __future__ import annotations

import asyncio
import logging
import statistics
import sys
import tempfile
import time
from pathlib import Path

import fakeredis.aioredis
import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.core.config import Settings
from app.core.db import create_engine, create_session_factory
from app.core.id_gen import generate_id, init_id_generator
from app.main import create_app
from app.models import Base, User, Video

TOTAL_REQUESTS = 120
CONCURRENCY = 20


def percentile(values: list[float], pct: float) -> float:
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(len(ordered) * pct)))
    return ordered[idx]


async def seed_data(session_factory) -> None:
    async with session_factory() as db:
        user = User(id=generate_id(), username="bench_user", password_hash="x")
        db.add(user)
        await db.flush()
        for i in range(60):
            db.add(
                Video(
                    id=generate_id(),
                    user_id=user.id,
                    title=f"番剧压测视频 #{i}",
                    description="热门排行压测数据",
                    video_url=f"/uploads/videos/{i}.mp4",
                    cover_url="",
                    like_count=i * 3,
                    comment_count=i,
                    visit_count=i * 10,
                )
            )
        await db.commit()


async def run_bench(client: httpx.AsyncClient, label: str, url: str) -> dict:
    sem = asyncio.Semaphore(CONCURRENCY)
    latencies_ms: list[float] = []

    async def one() -> None:
        async with sem:
            t0 = time.perf_counter()
            resp = await client.get(url)
            resp.raise_for_status()
            latencies_ms.append((time.perf_counter() - t0) * 1000)

    start = time.perf_counter()
    await asyncio.gather(*(one() for _ in range(TOTAL_REQUESTS)))
    elapsed = time.perf_counter() - start
    return {
        "label": label,
        "qps": round(TOTAL_REQUESTS / elapsed, 1),
        "avg_ms": round(statistics.mean(latencies_ms), 2),
        "p50_ms": round(percentile(latencies_ms, 0.50), 2),
        "p95_ms": round(percentile(latencies_ms, 0.95), 2),
        "elapsed_s": round(elapsed, 3),
    }


async def main() -> None:
    # 关闭压测期间的逐请求 stdout 日志，避免终端 I/O 干扰真实服务端延迟
    logging.disable(logging.CRITICAL)
    init_id_generator(1)
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "bench.db"
        cfg = Settings(
            app_env="test",
            debug=False,
            database_url=f"sqlite+aiosqlite:///{db_path}",
            storage_backend="local",
            upload_dir=str(Path(tmpdir) / "uploads"),
            job_queue_mode="inline",
            rate_limit_enabled=False,
        )
        app = create_app(cfg)
        engine = create_engine(cfg)
        session_factory = create_session_factory(engine)
        fake_redis = fakeredis.aioredis.FakeRedis(decode_responses=True)

        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        await seed_data(session_factory)

        # 手动挂载状态以直接通过 ASGI 压测（避免网络栈噪声）
        app.state.settings = cfg
        app.state.engine = engine
        app.state.session_factory = session_factory
        app.state.redis = None

        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            no_cache = await run_bench(
                client, "无缓存（每次直查 DB）", "/video/popular?page_num=1&page_size=20"
            )

            app.state.redis = fake_redis
            # 预热一次缓存
            await client.get("/video/popular?page_num=1&page_size=20")
            with_cache = await run_bench(
                client, "Redis 缓存命中", "/video/popular?page_num=1&page_size=20"
            )

        await fake_redis.aclose()
        await engine.dispose()

        print(f"压测参数：总请求 {TOTAL_REQUESTS}，并发 {CONCURRENCY}\n")
        print(
            f"{'场景':<22} | {'QPS':>8} | {'Avg(ms)':>8} | {'P50(ms)':>8} | {'P95(ms)':>8} | {'总耗时(s)':>9}"
        )
        print("-" * 80)
        for row in (no_cache, with_cache):
            print(
                f"{row['label']:<22} | {row['qps']:>8.1f} | {row['avg_ms']:>8.2f} | "
                f"{row['p50_ms']:>8.2f} | {row['p95_ms']:>8.2f} | {row['elapsed_s']:>9.3f}"
            )


if __name__ == "__main__":
    asyncio.run(main())
