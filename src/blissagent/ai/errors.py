"""AI 层异常：内部错误分类与对外统一错误映射。"""

from __future__ import annotations

from enum import StrEnum

from blissagent.common.error_codes import ErrorCode
from blissagent.common.errors import AppError


class ProviderErrorKind(StrEnum):
    """单次上游调用失败的细分原因，供重试、熔断与测试使用。"""

    CONTENT_REJECTED = "CONTENT_REJECTED"
    UNAUTHORIZED = "UNAUTHORIZED"
    RATE_LIMITED = "RATE_LIMITED"
    SERVER_ERROR = "SERVER_ERROR"
    HTTP_ERROR = "HTTP_ERROR"
    TIMEOUT = "TIMEOUT"
    NETWORK_ERROR = "NETWORK_ERROR"
    INVALID_RESPONSE = "INVALID_RESPONSE"
    NO_CONTENT = "NO_CONTENT"
    INCOMPLETE = "INCOMPLETE"
    STREAM_INCOMPLETE = "STREAM_INCOMPLETE"
    PROVIDER_ERROR = "PROVIDER_ERROR"


# 只有瞬时性失败值得同候选重试；认证/参数/内容审核错误直接交给外层切换候选。
RETRYABLE_ERROR_KINDS = frozenset(
    {
        ProviderErrorKind.RATE_LIMITED,
        ProviderErrorKind.SERVER_ERROR,
        ProviderErrorKind.TIMEOUT,
        ProviderErrorKind.NETWORK_ERROR,
    }
)


class AIConfigError(RuntimeError):
    """模型配置或路由配置错误（启动/内部误用，不直接回显给终端用户）。"""


class ProviderCallError(RuntimeError):
    """单次上游调用失败，只携带可安全记录的元数据，不包含响应正文。"""

    def __init__(
        self,
        kind: ProviderErrorKind | str,
        *,
        provider: str,
        candidate_id: str,
        status_code: int | None = None,
        upstream_code: str = "",
        retry_after_ms: int | None = None,
    ) -> None:
        self.kind = ProviderErrorKind(kind)
        self.provider = provider
        self.candidate_id = candidate_id
        self.status_code = status_code
        self.upstream_code = upstream_code
        self.retry_after_ms = retry_after_ms
        detail = f"provider={provider} candidate={candidate_id} kind={self.kind}"
        if status_code is not None:
            detail += f" status={status_code}"
        if upstream_code:
            detail += f" upstream_code={upstream_code}"
        super().__init__(detail)


class ModelCallFailed(AppError):
    """所有候选都失败后的统一对外错误，不暴露上游细节。"""

    def __init__(self) -> None:
        super().__init__(
            status_code=503,
            code="C0503",
            message="大模型调用失败，请稍后再试",
        )


class ModelQuotaExceeded(AppError):
    """用户或租户超过模型调用配额。"""

    def __init__(self, message: str = "模型调用过于频繁，请稍后再试") -> None:
        super().__init__(
            status_code=429,
            code=ErrorCode.TOO_MANY_REQUESTS.value,
            message=message,
        )
