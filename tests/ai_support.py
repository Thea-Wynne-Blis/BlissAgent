"""AI 层测试公共构造：配置、MockTransport、SSE 与运行辅助。"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable

import httpx

from blissagent.ai.config import (
    AISettings,
    ChatConfig,
    EmbeddingConfig,
    ModelCandidate,
    ProviderConfig,
    QuotaConfig,
    RetryConfig,
    RerankConfig,
    SelectionConfig,
    TierConfig,
)
from blissagent.ai.runtime import AIServices, build_ai_services
from blissagent.ai.schema import Principal
from blissagent.ai.service.retry import RetryPolicy

PRINCIPAL = Principal(user_id="user-1", tenant_id="tenant-1")
DEFAULT_USAGE = {"prompt_tokens": 3, "completion_tokens": 2, "total_tokens": 5}


def quota_config(**overrides: int | bool) -> QuotaConfig:
    values: dict[str, object] = {
        "enabled": True,
        "user_requests_per_minute": 100,
        "tenant_requests_per_minute": 1000,
        "user_tokens_per_day": 1_000_000,
        "tenant_tokens_per_day": 10_000_000,
    }
    values.update(overrides)
    return QuotaConfig(**values)


def default_providers() -> dict[str, ProviderConfig]:
    return {
        "p1": ProviderConfig(
            base_url="https://p1.test/v1",
            api_key="key-1",
            rerank_path="/rerank",
        ),
        "p2": ProviderConfig(
            base_url="https://p2.test/v1",
            api_key="key-2",
            rerank_path="/rerank",
        ),
    }


def default_chat() -> ChatConfig:
    return ChatConfig(
        candidates=[
            ModelCandidate(id="c1", provider="p1", model="m1"),
            ModelCandidate(
                id="c2", provider="p2", model="m2", supports_thinking=True
            ),
        ],
        tiers={
            "fast": TierConfig(candidates=["c1"], timeout_ms=5000),
            "standard": TierConfig(candidates=["c1", "c2"], timeout_ms=5000),
            "deep": TierConfig(candidates=["c2"], timeout_ms=5000),
        },
        default_tier="standard",
        deep_thinking_tier="deep",
    )


def make_settings(
    *,
    providers: dict[str, ProviderConfig] | None = None,
    chat: ChatConfig | None = None,
    embedding: EmbeddingConfig | None = None,
    rerank: RerankConfig | None = None,
    selection: SelectionConfig | None = None,
    quota: QuotaConfig | None = None,
    retry: RetryConfig | None = None,
) -> AISettings:
    return AISettings(
        providers=providers if providers is not None else default_providers(),
        chat=chat if chat is not None else default_chat(),
        embedding=embedding if embedding is not None else EmbeddingConfig(),
        rerank=rerank if rerank is not None else RerankConfig(),
        selection=selection if selection is not None else SelectionConfig(),
        quota=quota if quota is not None else quota_config(),
        retry=(
            retry
            if retry is not None
            else RetryConfig(max_attempts_per_candidate=1)
        ),
    )


def chat_body(
    content: str | None = "ok",
    *,
    thinking: str = "",
    finish_reason: str | None = "stop",
    usage: dict[str, int] | None = None,
) -> dict:
    message: dict[str, object] = {"role": "assistant"}
    if content is not None:
        message["content"] = content
    if thinking:
        message["reasoning_content"] = thinking
    return {
        "choices": [{"message": message, "finish_reason": finish_reason}],
        "usage": usage if usage is not None else dict(DEFAULT_USAGE),
    }


def sse_bytes(*payloads: dict, done: bool = True) -> list[bytes]:
    chunks = [
        f"data: {json.dumps(payload, ensure_ascii=False)}\n\n".encode()
        for payload in payloads
    ]
    if done:
        chunks.append(b"data: [DONE]\n\n")
    return chunks


class ChunkStream(httpx.AsyncByteStream):
    """可控节奏的响应流，用于验证首包超时与中途断流。"""

    def __init__(self, chunks: list[bytes], *, delay_before_first: float = 0.0):
        self._chunks = chunks
        self._delay = delay_before_first

    async def __aiter__(self):
        first = True
        for chunk in self._chunks:
            if first and self._delay:
                await asyncio.sleep(self._delay)
            first = False
            yield chunk

    async def aclose(self) -> None:
        return None


def run_with_services(
    settings: AISettings,
    handler: Callable[[httpx.Request], httpx.Response],
    operation: Callable[[AIServices], Awaitable[object]],
    *,
    retry_policy: RetryPolicy | None = None,
):
    async def runner():
        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as client:
            services = build_ai_services(
                settings, http_client=client, retry=retry_policy
            )
            return await operation(services)

    return asyncio.run(runner())
