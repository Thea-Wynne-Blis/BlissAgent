"""统一错误码。"""

from __future__ import annotations

from enum import StrEnum


class ErrorCode(StrEnum):
    """业务响应码：A 类为调用方可见错误，B 类为系统级错误。"""

    BAD_REQUEST = "A0400"
    UNAUTHORIZED = "A0401"
    FORBIDDEN = "A0403"
    NOT_FOUND = "A0404"
    METHOD_NOT_ALLOWED = "A0405"
    CONFLICT = "A0409"
    PAYLOAD_TOO_LARGE = "A0413"
    VALIDATION_FAILED = "A0422"
    TOO_MANY_REQUESTS = "A0429"
    INTERNAL_ERROR = "B0001"
    SERVICE_UNAVAILABLE = "B0503"
