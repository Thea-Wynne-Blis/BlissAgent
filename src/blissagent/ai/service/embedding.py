"""Embedding 服务：按候选优先级路由、批量切分与失败降级。"""

from __future__ import annotations

from blissagent.ai.clients.embedding import embed_texts
from blissagent.ai.clients.transport import HttpTransport
from blissagent.ai.errors import AIConfigError, ModelCallFailed
from blissagent.ai.health import ModelHealthStore
from blissagent.ai.quota import QuotaManager
from blissagent.ai.schema import Principal
from blissagent.ai.selector import ModelSelector, RouteTarget
from blissagent.ai.service.failover import CandidateFailover
from blissagent.ai.service.retry import RetryPolicy
from blissagent.ai.tokens import estimate_text_tokens


class EmbeddingService:
    def __init__(
        self,
        selector: ModelSelector,
        transport: HttpTransport,
        health: ModelHealthStore,
        quota: QuotaManager,
        retry: RetryPolicy,
        *,
        max_batch_size: int = 64,
    ) -> None:
        self._selector = selector
        self._transport = transport
        self._health = health
        self._quota = quota
        self._max_batch_size = max(1, max_batch_size)
        self._failover = CandidateFailover(health, quota, retry)

    async def embed(
        self,
        texts: list[str],
        *,
        principal: Principal,
        preferred_model_id: str | None = None,
    ) -> list[list[float]]:
        if not texts:
            return []
        if any(not isinstance(text, str) for text in texts):
            raise AIConfigError("Embedding 输入必须是字符串列表")
        self._quota.check(principal)
        targets = self._selector.embedding_targets(preferred_model_id)
        if not targets:
            raise ModelCallFailed()
        embeddings: list[list[float]] = []
        for start in range(0, len(texts), self._max_batch_size):  # 大批量拆分，避免单次请求超限
            batch = texts[start : start + self._max_batch_size]
            result = await self._failover.run(
                targets,
                principal=principal,
                health_key=self._health_key,
                call=lambda target, timeout_ms: embed_texts(
                    self._transport, target, batch, timeout_ms=timeout_ms
                ),
                usage_of=lambda result: result.usage,
                estimate_tokens=lambda: max(
                    1, sum(estimate_text_tokens(text) for text in batch)
                ),
            )
            embeddings.extend(result.embeddings)
        return embeddings

    @staticmethod
    def _health_key(target: RouteTarget) -> str:
        return f"embedding:{target.candidate.id}"
