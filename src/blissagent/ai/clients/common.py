"""模型供应商协议共用的解析、错误映射与 Retry-After 工具。"""

from __future__ import annotations

import json
import math
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any

from blissagent.ai.errors import ProviderCallError, ProviderErrorKind
from blissagent.ai.schema import Usage
from blissagent.ai.selector import RouteTarget

_CONTENT_REJECT_MARKERS = (
    "content_filter",
    "data_inspection_failed",
    "DataInspectionFailed",
)
_MAX_UPSTREAM_CODE_LENGTH = 64
_MAX_RETRY_AFTER_MS = 3_600_000


def build_error(
    target: RouteTarget,
    kind: ProviderErrorKind,
    *,
    status_code: int | None = None,
    upstream_code: str = "",
    retry_after_ms: int | None = None,
) -> ProviderCallError:
    """构造只含安全元数据的上游调用错误，禁止拼接响应正文。"""
    return ProviderCallError(
        kind,
        provider=target.provider_name,
        candidate_id=target.candidate.id,
        status_code=status_code,
        upstream_code=upstream_code[:_MAX_UPSTREAM_CODE_LENGTH],
        retry_after_ms=retry_after_ms,
    )


def invalid_response(target: RouteTarget) -> ProviderCallError:
    return build_error(target, ProviderErrorKind.INVALID_RESPONSE)


def parse_usage(value: Any) -> Usage | None:
    """解析 OpenAI 风格 usage，非负整数非法时归零，原始字段原样保留。"""
    if not isinstance(value, dict):
        return None
    prompt = _non_negative_int(value.get("prompt_tokens"))
    completion = _non_negative_int(value.get("completion_tokens"))
    total = _non_negative_int(value.get("total_tokens")) or prompt + completion
    if prompt == 0 and completion == 0 and total == 0:
        return None
    return Usage(
        prompt_tokens=prompt,
        completion_tokens=completion,
        total_tokens=total,
        raw=dict(value),
    )


def error_from_payload(
    payload: Any, target: RouteTarget
) -> ProviderCallError | None:
    """识别 2xx 响应体中的 error 对象；只保留 code/type 元数据。"""
    if not isinstance(payload, dict) or "error" not in payload:
        return None
    code, type_ = _error_code_type(payload)
    kind = (
        ProviderErrorKind.CONTENT_REJECTED
        if _is_content_rejection(code, type_)
        else ProviderErrorKind.PROVIDER_ERROR
    )
    return build_error(target, kind, upstream_code=code or type_)


def error_from_status(
    target: RouteTarget,
    *,
    status_code: int,
    body: bytes,
    retry_after: str | None = None,
    now: datetime | None = None,
) -> ProviderCallError:
    """把上游非 2xx 状态映射为统一错误类别（不读取 message 字段）。"""
    code, type_ = _error_code_type(_decode_json(body))
    if _is_content_rejection(code, type_):
        kind = ProviderErrorKind.CONTENT_REJECTED
    elif status_code in (401, 403):
        kind = ProviderErrorKind.UNAUTHORIZED
    elif status_code == 429:
        kind = ProviderErrorKind.RATE_LIMITED
    elif status_code >= 500:
        kind = ProviderErrorKind.SERVER_ERROR
    else:
        kind = ProviderErrorKind.HTTP_ERROR
    return build_error(
        target,
        kind,
        status_code=status_code,
        upstream_code=code or type_,
        retry_after_ms=parse_retry_after_ms(retry_after, now=now),
    )


def parse_retry_after_ms(
    value: str | None, *, now: datetime | None = None
) -> int | None:
    """解析 Retry-After（秒数或 HTTP-date），上限 1 小时；无法解析返回 None。"""
    if not value or not value.strip():
        return None
    raw = value.strip()
    try:
        seconds = float(raw)
    except ValueError:
        try:
            moment = parsedate_to_datetime(raw)
        except (TypeError, ValueError, IndexError, OverflowError):
            return None
        if moment is None:
            return None
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=UTC)
        current = now if now is not None else datetime.now(UTC)
        seconds = (moment - current).total_seconds()
    if math.isnan(seconds):
        return None
    if math.isinf(seconds):
        return _MAX_RETRY_AFTER_MS if seconds > 0 else 0
    if seconds <= 0:
        return 0
    return min(int(seconds * 1000), _MAX_RETRY_AFTER_MS)


def _non_negative_int(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return 0
    return value


def _is_content_rejection(code: str, type_: str) -> bool:
    marker = f"{code} {type_}"
    return any(item in marker for item in _CONTENT_REJECT_MARKERS)


def _decode_json(raw: bytes) -> Any:
    try:
        return json.loads(raw.decode("utf-8", errors="replace"))
    except ValueError:
        return None


def _error_code_type(payload: Any) -> tuple[str, str]:
    """只提取状态/错误码，不读取可回显的 message 字段。"""
    if not isinstance(payload, dict):
        return "", ""
    error = payload.get("error")
    if isinstance(error, dict):
        code = error.get("code")
        type_ = error.get("type")
    else:
        code = payload.get("code")
        type_ = payload.get("type")
    return _safe_meta(code), _safe_meta(type_)


def _safe_meta(value: Any) -> str:
    if value is None:
        return ""
    return str(value)[:_MAX_UPSTREAM_CODE_LENGTH]
