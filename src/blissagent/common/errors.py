"""业务异常与统一错误构造。"""

from __future__ import annotations

from typing import Any

from blissagent.common.error_codes import ErrorCode


class AppError(Exception):
    """业务可预期错误，带 HTTP 状态码与稳定错误码。"""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        *,
        data: Any = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.data = data


def bad_request(message: str = "请求参数有误") -> AppError:
    return AppError(400, ErrorCode.BAD_REQUEST.value, message)


def unauthorized(message: str = "未登录或登录已过期") -> AppError:
    return AppError(401, ErrorCode.UNAUTHORIZED.value, message)


def forbidden(message: str = "权限不足") -> AppError:
    return AppError(403, ErrorCode.FORBIDDEN.value, message)


def not_found(message: str = "资源不存在") -> AppError:
    return AppError(404, ErrorCode.NOT_FOUND.value, message)


def conflict(message: str = "资源冲突") -> AppError:
    return AppError(409, ErrorCode.CONFLICT.value, message)


def too_many(message: str = "请求过于频繁，请稍后再试") -> AppError:
    return AppError(429, ErrorCode.TOO_MANY_REQUESTS.value, message)
