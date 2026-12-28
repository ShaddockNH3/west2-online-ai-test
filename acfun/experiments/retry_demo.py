"""Agent 0 必补实验 3：httpx.AsyncClient 显式超时 + 指数退避重试 + 降级返回。

使用 httpx.MockTransport 离线复现三种场景：
1. 429 限流后第 3 次重试成功；
2. 持续超时耗尽重试后返回降级结果；
3. 400 参数错误直接放弃重试并降级。

运行：uv run python experiments/retry_demo.py
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.clients.external_client import ExternalHttpClient
from app.core.logging import setup_logging


def make_mock_transport() -> httpx.MockTransport:
    counters = {"flaky": 0, "timeout": 0, "bad": 0}

    async def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/flaky-429":
            counters["flaky"] += 1
            if counters["flaky"] < 3:
                return httpx.Response(429, json={"error": "rate limited"})
            return httpx.Response(200, json={"title": "葬送的芙莉莲", "score": 9.8})
        if path == "/always-timeout":
            counters["timeout"] += 1
            raise httpx.ReadTimeout("simulated upstream read timeout")
        if path == "/bad-request":
            counters["bad"] += 1
            return httpx.Response(400, json={"error": "bad params"})
        return httpx.Response(404)

    return httpx.MockTransport(handler)


async def main() -> None:
    setup_logging(debug=False)
    transport = make_mock_transport()
    fallback_payload = {"title": "默认推荐番剧（降级结果）", "score": None}

    async with httpx.AsyncClient(transport=transport) as http_client:
        client = ExternalHttpClient(http_client)
        for name, url in [
            ("场景 1：429 重试后恢复", "https://mock.local/flaky-429"),
            ("场景 2：持续超时触发降级", "https://mock.local/always-timeout"),
            ("场景 3：400 不重试直接降级", "https://mock.local/bad-request"),
        ]:
            result = await client.get_json_with_retry(
                url,
                timeout=0.5,
                max_retries=3,
                base_delay=0.05,
                jitter=0.01,
                fallback=fallback_payload,
            )
            print(
                f"{name} -> ok={result.ok}, attempts={result.attempts}, "
                f"degraded={result.degraded}, status={result.status_code}, "
                f"data={result.data}, error={result.error}"
            )


if __name__ == "__main__":
    asyncio.run(main())
