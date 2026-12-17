"""Rerank 服务：候选优先级路由、失败降级、熔断与配额。"""

from __future__ import annotations

from blissagent.ai.clients.rerank import rerank_texts
from blissagent.ai.clients.transport import HttpTransport
from blissagent.ai.errors import ModelCallFailed
from blissagent.ai.health import ModelHealthStore
from blissagent.ai.quota import QuotaManager
from blissagent.ai.schema import Principal, RerankResponse
from blissagent.ai.selector import ModelSelector, RouteTarget
from blissagent.ai.service.failover import CandidateFailover
from blissagent.ai.service.retry import RetryPolicy
from blissagent.ai.tokens import estimate_text_tokens


class RerankService:
    def __init__(
        self,
        selector: ModelSelector,
        transport: HttpTransport,
        health: ModelHealthStore,
        quota: QuotaManager,
        retry: RetryPolicy,
    ) -> None:
        self._selector = selector
        self._transport = transport
        self._health = health
        self._quota = quota
        self._failover = CandidateFailover(health, quota, retry)

    async def rerank(
        self,
        query: str,
        documents: list[str],
        *,
        principal: Principal,
        top_n: int = 0,
        preferred_model_id: str | None = None,
    ) -> RerankResponse:
        if not documents:
            return RerankResponse(
                results=[], candidate_id="", provider="", model=""
            )
        self._quota.check(principal)
        targets = self._selector.rerank_targets(preferred_model_id)
        if not targets:
            raise ModelCallFailed()
        normalized_top_n = top_n if top_n > 0 else 0
        return await self._failover.run(
            targets,
            principal=principal,
            health_key=self._health_key,
            call=lambda target, timeout_ms: rerank_texts(
                    self._transport,
                    target,
                    query,
                    documents,
                    top_n=normalized_top_n,
                    timeout_ms=timeout_ms,
            ),
            usage_of=lambda result: result.usage,
            estimate_tokens=lambda: max(
                    1,
                    estimate_text_tokens(query)
                    + sum(estimate_text_tokens(doc) for doc in documents),
            ),
        )

    @staticmethod
    def _health_key(target: RouteTarget) -> str:
        return f"rerank:{target.candidate.id}"
