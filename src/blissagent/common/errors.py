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


class BadRequestError(AppError):
    """400：请求参数或业务前置条件不满足。"""

    def __init__(self, message: str = "请求参数有误", *, data: Any = None) -> None:
        super().__init__(400, ErrorCode.BAD_REQUEST.value, message, data=data)


class UnauthorizedError(AppError):
    """401：未认证或凭据失效。"""

    def __init__(self, message: str = "未登录或登录已过期", *, data: Any = None) -> None:
        super().__init__(401, ErrorCode.UNAUTHORIZED.value, message, data=data)


class ForbiddenError(AppError):
    """403：已认证但无权执行该操作。"""

    def __init__(self, message: str = "权限不足", *, data: Any = None) -> None:
        super().__init__(403, ErrorCode.FORBIDDEN.value, message, data=data)


class NotFoundError(AppError):
    """404：资源不存在，或对当前用户不可见。"""

    def __init__(self, message: str = "资源不存在", *, data: Any = None) -> None:
        super().__init__(404, ErrorCode.NOT_FOUND.value, message, data=data)


class ConflictError(AppError):
    """409：资源状态冲突。"""

    def __init__(self, message: str = "资源冲突", *, data: Any = None) -> None:
        super().__init__(409, ErrorCode.CONFLICT.value, message, data=data)


class PayloadTooLargeError(AppError):
    """413：请求体超过服务端限制。"""

    def __init__(self, message: str = "请求内容过大", *, data: Any = None) -> None:
        super().__init__(413, ErrorCode.PAYLOAD_TOO_LARGE.value, message, data=data)


class TooManyRequestsError(AppError):
    """429：频率、并发或配额超限。"""

    def __init__(self, message: str = "请求过于频繁，请稍后再试", *, data: Any = None) -> None:
        super().__init__(429, ErrorCode.TOO_MANY_REQUESTS.value, message, data=data)


class ServiceUnavailableError(AppError):
    """503：依赖服务不可用或未配置。"""

    def __init__(self, message: str = "服务暂时不可用，请稍后再试", *, data: Any = None) -> None:
        super().__init__(503, ErrorCode.SERVICE_UNAVAILABLE.value, message, data=data)


def bad_request(message: str = "请求参数有误") -> BadRequestError:
    return BadRequestError(message)


def unauthorized(message: str = "未登录或登录已过期") -> UnauthorizedError:
    return UnauthorizedError(message)


def forbidden(message: str = "权限不足") -> ForbiddenError:
    return ForbiddenError(message)


def not_found(message: str = "资源不存在") -> NotFoundError:
    return NotFoundError(message)


def conflict(message: str = "资源冲突") -> ConflictError:
    return ConflictError(message)


def too_many(message: str = "请求过于频繁，请稍后再试") -> TooManyRequestsError:
    return TooManyRequestsError(message)


def payload_too_large(message: str = "请求内容过大") -> PayloadTooLargeError:
    return PayloadTooLargeError(message)


def service_unavailable(message: str = "服务暂时不可用，请稍后再试") -> ServiceUnavailableError:
    return ServiceUnavailableError(message)
