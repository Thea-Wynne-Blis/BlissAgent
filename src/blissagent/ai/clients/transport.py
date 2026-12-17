"""上游 HTTP 传输：统一超时、鉴权头与错误映射（不读取也不回显上游消息正文）。"""

from __future__ import annotations

import json
import math
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any

import httpx

from blissagent.ai.errors import ProviderCallError, ProviderErrorKind
from blissagent.ai.selector import RouteTarget

_ERROR_READ_LIMIT = 65_536
_MAX_RETRY_AFTER_MS = 3_600_000
_CONTENT_REJECT_MARKERS = ("data_inspection_failed", "DataInspectionFailed")


class HttpTransport:
    """薄封装；支持注入 httpx.AsyncClient 供测试使用 MockTransport。"""

    def __init__(self, client: httpx.AsyncClient | None = None) -> None:
        self._client = client or httpx.AsyncClient()
        self._owns_client = client is None

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    def _headers(self, target: RouteTarget, *, stream: bool = False) -> dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "text/event-stream" if stream else "application/json",
        }
        if target.provider.api_key:
            headers["Authorization"] = f"Bearer {target.provider.api_key}"
        return headers

    @staticmethod
    def _timeout(timeout_ms: int) -> httpx.Timeout:
        seconds = max(timeout_ms / 1000.0, 0.001)
        return httpx.Timeout(seconds, connect=min(seconds, 10.0))

    async def post_json(
        self,
        target: RouteTarget,
        path: str,
        payload: dict[str, Any],
        *,
        timeout_ms: int,
    ) -> Any:
        url = f"{target.provider.base_url}{path}"
        try:
            response = await self._client.post(
                url,
                json=payload,
                headers=self._headers(target),
                timeout=self._timeout(timeout_ms),
            )
        except httpx.TimeoutException as exc:
            raise self._error(ProviderErrorKind.TIMEOUT, target) from exc
        except httpx.HTTPError as exc:
            raise self._error(ProviderErrorKind.NETWORK_ERROR, target) from exc
        if response.status_code >= 400:  # 非 2xx 只保留状态与 code/type，不回显上游正文
            raise self._status_error(
                response.status_code,
                response.content,
                target,
                response.headers.get("retry-after"),
            )
        try:
            return response.json()
        except ValueError as exc:
            raise self._error(
                ProviderErrorKind.INVALID_RESPONSE,
                target,
                status_code=response.status_code,
            ) from exc

    async def stream_lines(
        self,
        target: RouteTarget,
        path: str,
        payload: dict[str, Any],
        *,
        timeout_ms: int,
    ) -> AsyncIterator[str]:
        url = f"{target.provider.base_url}{path}"
        try:
            async with self._client.stream(
                "POST",
                url,
                json=payload,
                headers=self._headers(target, stream=True),
                timeout=self._timeout(timeout_ms),
            ) as response:
                if response.status_code >= 400:
                    raw = await _read_limited(response)
                    raise self._status_error(
                        response.status_code,
                        raw,
                        target,
                        response.headers.get("retry-after"),
                    )
                async for line in response.aiter_lines():
                    yield line
        except ProviderCallError:
            raise
        except httpx.TimeoutException as exc:
            raise self._error(ProviderErrorKind.TIMEOUT, target) from exc
        except httpx.HTTPError as exc:
            raise self._error(ProviderErrorKind.NETWORK_ERROR, target) from exc

    def _status_error(
        self,
        status_code: int,
        raw: bytes,
        target: RouteTarget,
        retry_after: str | None = None,
    ) -> ProviderCallError:
        code, type_ = _error_meta(_decode_json(raw))  # 只读错误码/类型，不读 message
        marker = f"{code} {type_}"
        if any(item in marker for item in _CONTENT_REJECT_MARKERS):
            kind = ProviderErrorKind.CONTENT_REJECTED
        elif status_code in (401, 403):
            kind = ProviderErrorKind.UNAUTHORIZED
        elif status_code == 429:
            kind = ProviderErrorKind.RATE_LIMITED
        elif status_code >= 500:
            kind = ProviderErrorKind.SERVER_ERROR
        else:
            kind = ProviderErrorKind.HTTP_ERROR
        return self._error(
            kind,
            target,
            status_code=status_code,
            upstream_code=code or type_,
            retry_after_ms=_retry_after_ms(retry_after),
        )

    @staticmethod
    def _error(
        kind: ProviderErrorKind,
        target: RouteTarget,
        *,
        status_code: int | None = None,
        upstream_code: str = "",
        retry_after_ms: int | None = None,
    ) -> ProviderCallError:
        return ProviderCallError(
            kind,
            provider=target.provider_name,
            candidate_id=target.candidate.id,
            status_code=status_code,
            upstream_code=upstream_code,
            retry_after_ms=retry_after_ms,
        )


async def _read_limited(response: httpx.Response) -> bytes:
    chunks: list[bytes] = []
    size = 0
    async for chunk in response.aiter_bytes():
        chunks.append(chunk)
        size += len(chunk)
        if size >= _ERROR_READ_LIMIT:  # 错误体最多读 64KB，避免被大响应拖住
            break
    return b"".join(chunks)[:_ERROR_READ_LIMIT]


def _decode_json(raw: bytes) -> Any:
    try:
        return json.loads(raw.decode("utf-8", errors="replace"))
    except ValueError:
        return None


def _error_meta(payload: Any) -> tuple[str, str]:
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
    return str(value)[:64]


def _retry_after_ms(value: str | None) -> int | None:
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
        seconds = (moment - datetime.now(UTC)).total_seconds()
    if math.isnan(seconds):
        return None
    if math.isinf(seconds):
        return _MAX_RETRY_AFTER_MS if seconds > 0 else 0
    if seconds <= 0:
        return 0
    return min(int(seconds * 1000), _MAX_RETRY_AFTER_MS)
