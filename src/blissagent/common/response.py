"""统一响应模型：业务接口与异常处理器共用同一响应结构。"""

from __future__ import annotations

from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from blissagent.common.context import current_request_id

SUCCESS_CODE = "0"
DEFAULT_SUCCESS_MESSAGE = "success"
DEFAULT_REQUEST_ID = "-"


def request_id_of(request: Request | None) -> str:
    if request is not None:
        value = getattr(request.state, "request_id", None)
        if value:
            return str(value)
    return current_request_id() or DEFAULT_REQUEST_ID


class ApiResponse(BaseModel):
    """统一 HTTP 响应体：code / message / data / requestId。

    成功用 ``ApiResponse.ok``，失败用 ``ApiResponse.fail``；异常处理器也复用同一模型，
    保证错误与成功响应的外层结构一致。
    """

    model_config = ConfigDict(populate_by_name=True)

    code: str = Field(default=SUCCESS_CODE, description="业务响应码，0 表示成功")
    message: str = Field(default=DEFAULT_SUCCESS_MESSAGE, description="提示信息")
    data: Any | None = Field(default=None, description="业务数据")
    request_id: str = Field(default=DEFAULT_REQUEST_ID, alias="requestId", description="请求 ID")

    @classmethod
    def ok(
        cls,
        data: Any = None,
        message: str = DEFAULT_SUCCESS_MESSAGE,
        *,
        request: Request | None = None,
    ) -> "ApiResponse":
        return cls(
            code=SUCCESS_CODE,
            message=message,
            data=data,
            request_id=request_id_of(request),
        )

    @classmethod
    def fail(
        cls,
        code: str,
        message: str,
        *,
        data: Any = None,
        request: Request | None = None,
    ) -> "ApiResponse":
        return cls(
            code=code,
            message=message,
            data=data,
            request_id=request_id_of(request),
        )

    def to_dict(self) -> dict[str, Any]:
        return self.model_dump(mode="json", by_alias=True)

    def json_response(self, *, status_code: int = 200) -> JSONResponse:
        return JSONResponse(status_code=status_code, content=self.to_dict())
