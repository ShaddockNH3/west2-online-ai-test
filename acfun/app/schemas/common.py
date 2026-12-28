"""统一响应信封、分页模型与雪花 ID 字符串序列化类型。"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, PlainSerializer

# JS 安全整数上限为 2^53 - 1，18 位雪花 ID 在 JSON 中统一输出为 string
SnowflakeId = Annotated[int, PlainSerializer(lambda v: str(v), return_type=str)]


def format_dt(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%d %H:%M:%S")


DateTimeStr = Annotated[datetime, PlainSerializer(format_dt, return_type=str)]


class BaseResp(BaseModel):
    code: int = 10000
    msg: str = "success"


class ApiResponse[T](BaseModel):
    model_config = ConfigDict(from_attributes=True)

    base: BaseResp = BaseResp()
    data: T | None = None


class PageData[T](BaseModel):
    items: list[T]
    total: int


def ok(data: Any = None, msg: str = "success") -> dict[str, Any]:
    """构造标准成功响应字典（供路由返回时经 response_model 或直接 JSON 输出）。"""
    return {"base": {"code": 10000, "msg": msg}, "data": data}
