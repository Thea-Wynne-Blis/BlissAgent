"""OpenAI 兼容 Embedding 客户端。"""

from __future__ import annotations

from blissagent.ai.clients.chat import _usage
from blissagent.ai.clients.transport import HttpTransport
from blissagent.ai.errors import ProviderCallError, ProviderErrorKind
from blissagent.ai.selector import RouteTarget
from blissagent.ai.schema import EmbeddingResult, Usage


async def embed_texts(
    transport: HttpTransport,
    target: RouteTarget,
    texts: list[str],
    *,
    timeout_ms: int | None = None,
) -> EmbeddingResult:
    payload: dict[str, object] = {
        "model": target.candidate.model,
        "input": texts,
        "encoding_format": "float",
    }
    if target.candidate.dimension is not None:
        payload["dimensions"] = target.candidate.dimension
    data = await transport.post_json(
        target,
        target.provider.embedding_path,
        payload,
        timeout_ms=target.timeout_ms if timeout_ms is None else timeout_ms,
    )
    if not isinstance(data, dict):
        raise _invalid(target)
    items = data.get("data")
    if not isinstance(items, list) or len(items) != len(texts):
        raise _invalid(target)
    ordered: list[tuple[int, list[float]]] = []
    for position, item in enumerate(items):
        if not isinstance(item, dict):
            raise _invalid(target)
        index = item.get("index", position)
        if not isinstance(index, int) or isinstance(index, bool):
            raise _invalid(target)
        vector = item.get("embedding")
        if not isinstance(vector, list) or not vector:
            raise _invalid(target)
        if any(
            isinstance(value, bool) or not isinstance(value, (int, float))
            for value in vector
        ):
            raise _invalid(target)
        if (
            target.candidate.dimension is not None
            and len(vector) != target.candidate.dimension
        ):
            raise _invalid(target)
        ordered.append((index, [float(value) for value in vector]))
    ordered.sort(key=lambda item: item[0])
    if [index for index, _ in ordered] != list(range(len(texts))):
        raise _invalid(target)
    return EmbeddingResult(
        embeddings=[vector for _, vector in ordered],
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
