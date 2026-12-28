"""Agent 0 必补实验 1：FastAPI async def vs def 阻塞边界对比（5 并发请求）。

运行：uv run python experiments/async_boundary.py
"""

from __future__ import annotations

import asyncio
import threading
import time

import httpx
import uvicorn
from fastapi import FastAPI

SLEEP_SECONDS = 0.4
CONCURRENCY = 5

exp_app = FastAPI(title="Async Boundary Experiment")


@exp_app.get("/async-blocking")
async def async_blocking() -> dict:
    # 反例：在 async def 里放同步阻塞调用，直接堵死整个事件循环
    time.sleep(SLEEP_SECONDS)
    return {"mode": "async def + time.sleep"}


@exp_app.get("/sync-threadpool")
def sync_threadpool() -> dict:
    # 普通 def 会被 FastAPI 丢进 AnyIO 线程池并发执行
    time.sleep(SLEEP_SECONDS)
    return {"mode": "def + time.sleep (threadpool)"}


@exp_app.get("/async-nonblocking")
async def async_nonblocking() -> dict:
    # 正例：异步 I/O 让出事件循环（模拟 httpx 调用 LLM API）
    await asyncio.sleep(SLEEP_SECONDS)
    return {"mode": "async def + asyncio.sleep"}


async def run_case(client: httpx.AsyncClient, path: str) -> tuple[float, list[float]]:
    async def one() -> float:
        t0 = time.perf_counter()
        resp = await client.get(f"http://127.0.0.1:18081{path}")
        resp.raise_for_status()
        return time.perf_counter() - t0

    start = time.perf_counter()
    latencies = await asyncio.gather(*(one() for _ in range(CONCURRENCY)))
    total = time.perf_counter() - start
    return total, list(latencies)


async def main() -> None:
    config = uvicorn.Config(exp_app, host="127.0.0.1", port=18081, log_level="error")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    while not server.started:
        await asyncio.sleep(0.05)

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            print(f"并发请求数: {CONCURRENCY}, 单请求模拟耗时: {SLEEP_SECONDS}s\n")
            print(f"{'端点':<22} | {'总耗时':>8} | {'各请求耗时 (s)'}")
            print("-" * 72)
            for path in ("/async-blocking", "/sync-threadpool", "/async-nonblocking"):
                total, lats = await run_case(client, path)
                lats_str = ", ".join(f"{x:.2f}" for x in lats)
                print(f"{path:<22} | {total:>7.2f}s | [{lats_str}]")

        print(
            "\n结论：\n"
            "1. async def + time.sleep 会堵死事件循环，5 个并发串行排队 ≈ 5 × 单次耗时。\n"
            "2. 普通 def 会被 FastAPI 丢进线程池，总耗时 ≈ 1 × 单次耗时（适合同步库/短阻塞）。\n"
            "3. async def + await 异步 I/O 非阻塞让出事件循环，最适合调 LLM API / DB / Redis。"
        )
    finally:
        server.should_exit = True
        thread.join(timeout=3)


if __name__ == "__main__":
    asyncio.run(main())
