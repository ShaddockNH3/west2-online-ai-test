"""纯 ASGI 中间件：X-Request-Id 透传/生成、脱敏结构化日志与 Prometheus 耗时采集。

相比 Starlette 的 BaseHTTPMiddleware，纯 ASGI 中间件不额外创建 AnyIO TaskGroup 与内存流，
在高频请求下延迟更低，且不会干扰 SSE 流式响应与断连信号传播。
"""

from __future__ import annotations

import time
from uuid import uuid4

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.logging import get_logger, request_id_ctx
from app.core.metrics import HTTP_REQUEST_DURATION_SECONDS, HTTP_REQUESTS_TOTAL

logger = get_logger("http")


class RequestContextMiddleware:
    """高性能纯 ASGI 请求上下文与可观测性中间件。"""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        req_id = ""
        for k, v in scope.get("headers", ()):
            if k == b"x-request-id":
                req_id = v.decode("latin-1")
                break
        if not req_id:
            req_id = uuid4().hex

        token = request_id_ctx.set(req_id)
        start = time.perf_counter()
        status_code = 500
        req_id_bytes = req_id.encode("latin-1")

        async def send_wrapper(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = message["status"]
                headers = list(message.get("headers", ()))
                headers.append((b"x-request-id", req_id_bytes))
                message = {**message, "headers": headers}
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            duration = time.perf_counter() - start
            path = scope.get("path", "")
            method = scope.get("method", "GET")
            route = scope.get("route")
            endpoint_label = getattr(route, "path", path)
            HTTP_REQUESTS_TOTAL.labels(
                method=method,
                endpoint=endpoint_label,
                status=str(status_code),
            ).inc()
            HTTP_REQUEST_DURATION_SECONDS.labels(
                method=method,
                endpoint=endpoint_label,
            ).observe(duration)
            if path not in ("/metrics", "/health"):
                # 仅记录 path，绝不记录可能包含敏感 token 的 query_string
                logger.info(
                    "http_request",
                    method=method,
                    path=path,
                    status=status_code,
                    duration_ms=round(duration * 1000, 2),
                )
            request_id_ctx.reset(token)
