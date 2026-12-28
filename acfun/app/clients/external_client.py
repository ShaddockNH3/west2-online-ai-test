"""外部 HTTP 客户端：显式超时 + 指数退避重试（超时/429/5xx）+ 结构化降级返回。"""

from __future__ import annotations

import asyncio
import random
from dataclasses import dataclass
from typing import Any

import httpx

from app.core.logging import get_logger

logger = get_logger("external_client")


@dataclass
class RetryResult:
    ok: bool
    status_code: int | None
    data: Any
    attempts: int
    degraded: bool
    error: str | None = None


class ExternalHttpClient:
    """封装带超时、指数退避重试与降级的 httpx 异步请求。"""

    def __init__(self, http_client: httpx.AsyncClient) -> None:
        self.http_client = http_client

    async def get_json_with_retry(
        self,
        url: str,
        *,
        timeout: float = 2.0,
        max_retries: int = 3,
        base_delay: float = 0.2,
        jitter: float = 0.05,
        fallback: Any = None,
    ) -> RetryResult:
        last_error: str | None = None
        last_status: int | None = None

        for attempt in range(1, max_retries + 2):
            try:
                resp = await self.http_client.get(url, timeout=timeout)
                last_status = resp.status_code
                if resp.status_code == 200:
                    return RetryResult(
                        ok=True,
                        status_code=200,
                        data=resp.json(),
                        attempts=attempt,
                        degraded=False,
                    )
                if resp.status_code in (429, 500, 502, 503, 504):
                    last_error = f"HTTP {resp.status_code}"
                    logger.warning(
                        "external_retryable_status",
                        url=url,
                        status_code=resp.status_code,
                        attempt=attempt,
                    )
                else:
                    return RetryResult(
                        ok=False,
                        status_code=resp.status_code,
                        data=fallback,
                        attempts=attempt,
                        degraded=True,
                        error=f"不可重试状态码 HTTP {resp.status_code}",
                    )
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_error = f"{type(exc).__name__}: {exc}"
                logger.warning(
                    "external_retryable_error", url=url, attempt=attempt, error=last_error
                )

            if attempt <= max_retries:
                delay = base_delay * (2 ** (attempt - 1)) + random.uniform(0, jitter)
                await asyncio.sleep(delay)

        logger.error(
            "external_fallback_triggered", url=url, attempts=max_retries + 1, error=last_error
        )
        return RetryResult(
            ok=False,
            status_code=last_status,
            data=fallback,
            attempts=max_retries + 1,
            degraded=True,
            error=last_error,
        )
