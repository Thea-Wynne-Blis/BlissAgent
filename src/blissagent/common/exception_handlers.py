"""FastAPI 全局异常处理器：把异常统一转换为 ApiResponse 响应。"""

from __future__ import annotations

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from blissagent.common.error_codes import ErrorCode
from blissagent.common.errors import AppError
from blissagent.common.response import ApiResponse, request_id_of

logger = logging.getLogger(__name__)


async def app_error_handler(request: Request, exc: AppError) -> JSONResponse:
    return ApiResponse.fail(
        exc.code, exc.message, data=exc.data, request=request
    ).json_response(status_code=exc.status_code)


async def validation_error_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    errors: list[dict[str, str]] = []
    for item in exc.errors()[:10]:
        location = ".".join(str(part) for part in item.get("loc", ()))
        errors.append(
            {
                "field": location[:120],
                "message": str(item.get("msg", "参数错误"))[:200],
            }
        )
    return ApiResponse.fail(
        ErrorCode.VALIDATION_FAILED.value,
        "请求参数校验失败",
        data={"errors": errors},
        request=request,
    ).json_response(status_code=422)


async def http_error_handler(
    request: Request, exc: StarletteHTTPException
) -> JSONResponse:
    status = exc.status_code
    if status == 404:
        return ApiResponse.fail(
            ErrorCode.NOT_FOUND.value, "接口不存在", request=request
        ).json_response(status_code=404)
    if status == 405:
        return ApiResponse.fail(
            ErrorCode.METHOD_NOT_ALLOWED.value, "请求方法不允许", request=request
        ).json_response(status_code=405)
    detail = str(exc.detail)[:200] if exc.detail else "请求失败"
    return ApiResponse.fail(
        ErrorCode.BAD_REQUEST.value, detail, request=request
    ).json_response(status_code=status)


async def unhandled_exception_handler(
    request: Request, exc: Exception
) -> JSONResponse:
    logger.exception(
        "未处理异常 requestId=%s path=%s",
        request_id_of(request),
        request.url.path,
    )
    return ApiResponse.fail(
        ErrorCode.INTERNAL_ERROR.value,
        "系统异常，请稍后再试",
        request=request,
    ).json_response(status_code=500)


def register_exception_handlers(app: FastAPI) -> None:
    app.add_exception_handler(AppError, app_error_handler)
    app.add_exception_handler(RequestValidationError, validation_error_handler)
    app.add_exception_handler(StarletteHTTPException, http_error_handler)
    app.add_exception_handler(Exception, unhandled_exception_handler)
