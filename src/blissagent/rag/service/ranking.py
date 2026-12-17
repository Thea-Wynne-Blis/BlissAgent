"""检索结果的排序与融合纯函数。"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from blissagent.rag.vector_store import VectorHit


@dataclass(frozen=True, slots=True)
class RankedHit:
    chunk_id: str
    score: float


def select_ranked_hits(
    *,
    vector_hits: Sequence[VectorHit],
    keyword_ids: Sequence[str],
    rrf_k: int,
    limit: int,
) -> list[RankedHit]:
    """有可用的关键词命中时用 RRF 融合，否则直接按向量相似度取前 limit 个。"""
    if limit <= 0:
        return []
    if not keyword_ids:
        return [RankedHit(chunk_id=hit.chunk_id, score=hit.score) for hit in vector_hits[:limit]]

    scores: dict[str, float] = {}
    for rank, hit in enumerate(vector_hits, 1):
        scores[hit.chunk_id] = scores.get(hit.chunk_id, 0.0) + 1.0 / (rrf_k + rank)
    for rank, chunk_id in enumerate(keyword_ids, 1):
        scores[chunk_id] = scores.get(chunk_id, 0.0) + 1.0 / (rrf_k + rank)
    ranked = sorted(scores.items(), key=lambda item: (-item[1], item[0]))[:limit]
    return [RankedHit(chunk_id=chunk_id, score=score) for chunk_id, score in ranked]
