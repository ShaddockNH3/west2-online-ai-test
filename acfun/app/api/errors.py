"""业务异常与系统异常 → HTTP 状态码与统一信封映射。"""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.exceptions import (
    AppError,
    BadRequestError,
    ClockRollbackError,
    ConflictError,
    NotFoundError,
    PermissionDeniedError,
    RateLimitError,
    ServiceUnavailableError,
    UnauthorizedError,
    UpstreamError,
)
from app.core.logging import get_logger, request_id_ctx

logger = get_logger("api.errors")

_ERROR_MAP: dict[type[AppError], tuple[int, int]] = {
    BadRequestError: (400, 40001),
    UnauthorizedError: (401, 40101),
    PermissionDeniedError: (403, 40301),
    NotFoundError: (404, 40401),
    ConflictError: (409, 40901),
    RateLimitError: (429, 42901),
    UpstreamError: (502, 50201),
    ServiceUnavailableError: (503, 50301),
    ClockRollbackError: (503, 50302),
}


def _envelope(status_code: int, biz_code: int, msg: str, data: object = None) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={"base": {"code": biz_code, "msg": msg}, "data": data},
        headers={"X-Request-Id": request_id_ctx.get()},
    )


def register_exception_handlers(app: FastAPI) -> None:
    """注册全局异常处理器。"""

    @app.exception_handler(AppError)
    async def handle_app_error(_: Request, exc: AppError) -> JSONResponse:
        status_code, biz_code = _ERROR_MAP.get(type(exc), (400, 40000))
        return _envelope(status_code, biz_code, exc.message, exc.detail or None)

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        errors = []
        for item in exc.errors():
            loc = ".".join(str(p) for p in item.get("loc", []))
            errors.append({"field": loc, "msg": item.get("msg", "")})
        return _envelope(422, 42201, "请求参数校验失败", {"errors": errors})

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        return _envelope(exc.status_code, exc.status_code * 100, str(exc.detail))

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        logger.exception(
            "unhandled_exception",
            path=request.url.path,
            method=request.method,
            error=str(exc),
        )
        return _envelope(500, 50000, "服务器内部错误")
