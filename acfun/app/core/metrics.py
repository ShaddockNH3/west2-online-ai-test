"""Prometheus 监控指标定义。"""

from prometheus_client import Counter, Gauge, Histogram

HTTP_REQUESTS_TOTAL = Counter(
    "acfun_http_requests_total",
    "HTTP 请求总数",
    ["method", "endpoint", "status"],
)

HTTP_REQUEST_DURATION_SECONDS = Histogram(
    "acfun_http_request_duration_seconds",
    "HTTP 请求耗时（秒）",
    ["method", "endpoint"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0),
)

CACHE_OPERATIONS_TOTAL = Counter(
    "acfun_cache_operations_total",
    "缓存操作计数（hit/miss/coalesced/degraded/invalidated）",
    ["cache_name", "status"],
)

SSE_ACTIVE_STREAMS = Gauge(
    "acfun_sse_active_streams",
    "当前活跃 SSE 对话流数量",
)

WS_ACTIVE_CONNECTIONS = Gauge(
    "acfun_ws_active_connections",
    "当前活跃 WebSocket 连接数",
)

JOBS_TOTAL = Counter(
    "acfun_jobs_total",
    "异步任务状态计数",
    ["task_type", "status"],
)
