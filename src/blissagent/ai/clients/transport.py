"""上游 HTTP 传输：统一超时、鉴权头与错误映射（不读取也不回显上游消息正文）。"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import httpx

from blissagent.ai.clients.common import build_error, error_from_status
from blissagent.ai.errors import ProviderCallError, ProviderErrorKind
from blissagent.ai.selector import RouteTarget

_ERROR_READ_LIMIT = 65_536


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
            raise build_error(target, ProviderErrorKind.TIMEOUT) from exc
        except httpx.HTTPError as exc:
            raise build_error(target, ProviderErrorKind.NETWORK_ERROR) from exc
        if response.status_code >= 400:  # 非 2xx 只保留状态与 code/type，不回显上游正文
            raise error_from_status(
                target,
                status_code=response.status_code,
                body=response.content,
                retry_after=response.headers.get("retry-after"),
            )
        try:
            return response.json()
        except ValueError as exc:
            raise build_error(
                target,
                ProviderErrorKind.INVALID_RESPONSE,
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
                    raise error_from_status(
                        target,
                        status_code=response.status_code,
                        body=raw,
                        retry_after=response.headers.get("retry-after"),
                    )
                async for line in response.aiter_lines():
                    yield line
        except ProviderCallError:
            raise
        except httpx.TimeoutException as exc:
            raise build_error(target, ProviderErrorKind.TIMEOUT) from exc
        except httpx.HTTPError as exc:
            raise build_error(target, ProviderErrorKind.NETWORK_ERROR) from exc


async def _read_limited(response: httpx.Response) -> bytes:
    chunks: list[bytes] = []
    size = 0
    async for chunk in response.aiter_bytes():
        chunks.append(chunk)
        size += len(chunk)
        if size >= _ERROR_READ_LIMIT:  # 错误体最多读 64KB，避免被大响应拖住
            break
    return b"".join(chunks)[:_ERROR_READ_LIMIT]

