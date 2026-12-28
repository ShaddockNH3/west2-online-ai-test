"""HTTP 中间件：X-Request-Id 透传/生成、结构化访问日志（脱敏 Query）与 Prometheus 耗时采集。"""

from __future__ import annotations

import time
from uuid import uuid4

from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint

from app.core.logging import get_logger, request_id_ctx
from app.core.metrics import HTTP_REQUEST_DURATION_SECONDS, HTTP_REQUESTS_TOTAL

logger = get_logger("http")


class RequestContextMiddleware(BaseHTTPMiddleware):
    """统一注入 X-Request-Id、记录耗时与状态码指标。"""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        req_id = request.headers.get("X-Request-Id") or uuid4().hex
        token = request_id_ctx.set(req_id)
        start = time.perf_counter()
        status_code = 500
        try:
            response = await call_next(request)
            status_code = response.status_code
            response.headers["X-Request-Id"] = req_id
            return response
        finally:
            duration = time.perf_counter() - start
            route = request.scope.get("route")
            endpoint_label = getattr(route, "path", request.url.path)
            HTTP_REQUESTS_TOTAL.labels(
                method=request.method,
                endpoint=endpoint_label,
                status=str(status_code),
            ).inc()
            HTTP_REQUEST_DURATION_SECONDS.labels(
                method=request.method,
                endpoint=endpoint_label,
            ).observe(duration)
            if request.url.path not in ("/metrics", "/health"):
                # 仅记录 path，绝不记录可能包含 access_token 的 query 字符串
                logger.info(
                    "http_request",
                    method=request.method,
                    path=request.url.path,
                    status=status_code,
                    duration_ms=round(duration * 1000, 2),
                )
            request_id_ctx.reset(token)
