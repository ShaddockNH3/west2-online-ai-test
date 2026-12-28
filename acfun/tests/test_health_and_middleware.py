"""健康探针、503 异常响应、Prometheus /metrics 与 X-Request-Id 中间件测试。"""

from __future__ import annotations

import httpx


async def test_health_metrics_and_request_id(client: httpx.AsyncClient, test_env) -> None:
    app, fake_redis, _ = test_env

    # 透传 X-Request-Id
    live = await client.get("/health", headers={"X-Request-Id": "req-abc-123"})
    assert live.status_code == 200
    assert live.headers["X-Request-Id"] == "req-abc-123"

    # 缺失时自动生成 X-Request-Id
    ready = await client.get("/health/ready")
    assert ready.status_code == 200
    assert ready.json()["status"] == "ready"
    assert ready.headers.get("X-Request-Id")

    # Redis 挂掉时 /health/ready 必须返回 503
    app.state.redis = None
    unready = await client.get("/health/ready")
    assert unready.status_code == 503
    assert unready.json()["checks"]["redis"]["ok"] is False
    app.state.redis = fake_redis

    # Prometheus 指标端点
    metrics = await client.get("/metrics")
    assert metrics.status_code == 200
    assert "acfun_http_requests_total" in metrics.text
