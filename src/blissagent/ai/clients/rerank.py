"""DashScope 风格 Rerank 客户端（供阿里云百炼等供应商使用）。"""

from __future__ import annotations

from blissagent.ai.clients.chat import _usage
from blissagent.ai.clients.transport import HttpTransport
from blissagent.ai.errors import ProviderCallError, ProviderErrorKind
from blissagent.ai.selector import RouteTarget
from blissagent.ai.schema import RerankHit, RerankResponse, Usage


async def rerank_texts(
    transport: HttpTransport,
    target: RouteTarget,
    query: str,
    documents: list[str],
    *,
    top_n: int,
    timeout_ms: int | None = None,
) -> RerankResponse:
    payload = {
        "model": target.candidate.model,
        "input": {"query": query, "documents": documents},
        "parameters": {
            "top_n": top_n if top_n > 0 else len(documents),
            "return_documents": False,
        },
    }
    data = await transport.post_json(
        target,
        target.provider.rerank_path,
        payload,
        timeout_ms=target.timeout_ms if timeout_ms is None else timeout_ms,
    )
    if not isinstance(data, dict):
        raise _invalid(target)
    output = data.get("output")
    results = output.get("results") if isinstance(output, dict) else None
    if not isinstance(results, list):
        raise _invalid(target)
    best: dict[int, float] = {}
    for item in results:
        if not isinstance(item, dict):
            raise _invalid(target)
        index = item.get("index")
        score = item.get("relevance_score")
        if (
            not isinstance(index, int)
            or isinstance(index, bool)
            or index < 0
            or index >= len(documents)
        ):
            raise _invalid(target)
        if (
            isinstance(score, bool)
            or not isinstance(score, (int, float))
        ):
            raise _invalid(target)
        value = float(score)
        if index not in best or value > best[index]:
            best[index] = value
    ordered = sorted(best.items(), key=lambda item: (-item[1], item[0]))
    if top_n > 0:
        ordered = ordered[:top_n]
    return RerankResponse(
        results=[RerankHit(index=index, score=score) for index, score in ordered],
        candidate_id=target.candidate.id,
        provider=target.provider_name,
        model=target.candidate.model,
        usage=_usage(data.get("usage")) or Usage(),
    )


def _invalid(target: RouteTarget) -> ProviderCallError:
    return ProviderCallError(
        ProviderErrorKind.INVALID_RESPONSE,
        provider=target.provider_name,
        candidate_id=target.candidate.id,
    )
