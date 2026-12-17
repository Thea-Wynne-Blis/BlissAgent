"""AI 层运行时装配：选择器、HTTP 传输、健康状态、配额与模型服务。"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass

import httpx

from blissagent.ai.clients.transport import HttpTransport
from blissagent.ai.config import AISettings
from blissagent.ai.health import ModelHealthStore
from blissagent.ai.quota import QuotaManager
from blissagent.ai.selector import ModelSelector
from blissagent.ai.service.embedding import EmbeddingService
from blissagent.ai.service.failover import CandidateController, CandidateFailover
from blissagent.ai.service.llm import LLMService
from blissagent.ai.service.rerank import RerankService
from blissagent.ai.service.retry import RetryPolicy


@dataclass(slots=True)
class AIServices:
    settings: AISettings
    transport: HttpTransport
    health: ModelHealthStore
    quota: QuotaManager
    controller: CandidateController
    failover: CandidateFailover
    llm: LLMService
    embedding: EmbeddingService
    rerank: RerankService

    async def aclose(self) -> None:
        await self.transport.aclose()


def build_ai_services(
    ai_settings: AISettings,
    *,
    http_client: httpx.AsyncClient | None = None,
    clock: Callable[[], float] | None = None,
    retry: RetryPolicy | None = None,
) -> AIServices:
    transport = HttpTransport(http_client)
    selector = ModelSelector(ai_settings)
    effective_clock = clock or time.monotonic
    health = ModelHealthStore(
        failure_threshold=ai_settings.selection.failure_threshold,
        open_duration_ms=ai_settings.selection.open_duration_ms,
        clock=effective_clock,
    )
    quota_kwargs: dict[str, object] = {}
    if clock is not None:
        quota_kwargs["clock"] = clock
    quota = QuotaManager(ai_settings.quota, **quota_kwargs)
    retry_policy = retry or RetryPolicy(
        ai_settings.retry, clock=effective_clock
    )
    controller = CandidateController(
        health=health, quota=quota, retry=retry_policy
    )
    failover = CandidateFailover(controller)
    return AIServices(
        settings=ai_settings,
        transport=transport,
        health=health,
        quota=quota,
        controller=controller,
        failover=failover,
        llm=LLMService(selector, transport, controller, failover),
        embedding=EmbeddingService(
            selector,
            transport,
            controller,
            failover,
            max_batch_size=ai_settings.embedding.max_batch_size,
        ),
        rerank=RerankService(selector, transport, controller, failover),
    )
