"""业务异常定义（不携带 HTTP 状态码，由 api/errors.py 统一映射）。"""


class AppError(Exception):
    """应用层基础异常。"""

    def __init__(self, message: str, detail: dict | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.detail = detail or {}


class BadRequestError(AppError):
    """非法请求参数或操作。"""


class UnauthorizedError(AppError):
    """未认证、凭据错误或 Token 无效/过期。"""


class PermissionDeniedError(AppError):
    """无权限访问或操作目标资源。"""


class NotFoundError(AppError):
    """目标资源不存在。"""


class ConflictError(AppError):
    """资源冲突（如重名、重复点赞、重复关注）。"""


class RateLimitError(AppError):
    """触发限流保护。"""


class UpstreamError(AppError):
    """外部上游服务异常。"""


class ServiceUnavailableError(AppError):
    """核心依赖不可用（如就绪探针失败）。"""


class ClockRollbackError(AppError):
    """雪花 ID 生成器检测到严重系统时钟回拨。"""
