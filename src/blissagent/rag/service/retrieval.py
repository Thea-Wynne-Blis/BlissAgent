"""RAG 检索：可见知识库过滤 → 向量召回 → 可选关键词 → RRF 融合。"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.orm import Session

from blissagent.ai.errors import AIConfigError
from blissagent.ai.runtime import AIServices
from blissagent.ai.schema import Principal
from blissagent.common.errors import service_unavailable
from blissagent.config import Settings
from blissagent.rag.repository import RagTransactionScope
from blissagent.rag.service.question import normalize_question
from blissagent.rag.service.ranking import select_ranked_hits
from blissagent.system.entity import User


@dataclass(frozen=True, slots=True)
class RetrievedChunk:
    chunk_id: str
    document_id: str
    knowledge_base_id: str
    doc_name: str
    content: str
    score: float
    vector_score: float | None = None


class RetrievalService:
    def __init__(
        self, *, session: Session, ai: AIServices | None, settings: Settings
    ) -> None:
        self._tx = RagTransactionScope(session)
        self._ai = ai
        self._settings = settings

    async def search(
        self, *, question: str, user: User, top_k: int | None = None
    ) -> list[RetrievedChunk]:
        question = normalize_question(
            question, max_chars=self._settings.rag_max_question_chars
        )
        limit = top_k if top_k is not None else self._settings.rag_top_k
        visible_ids = self._tx.kbs.list_visible_ids(
            tenant_id=user.tenant_id, user_id=user.id
        )
        if not visible_ids:
            return []
        ai = self._ai
        if ai is None:
            raise service_unavailable("AI 服务未配置，暂时无法检索")
        try:
            vectors = await ai.embedding.embed(
                [question],
                principal=Principal(user_id=user.id, tenant_id=user.tenant_id),
            )
        except AIConfigError as exc:
            raise service_unavailable("AI 服务未配置或暂时不可用") from exc
        if not vectors or not vectors[0]:
            raise service_unavailable("Embedding 服务返回异常")
        try:
            query_vector = [float(value) for value in vectors[0]]
        except (TypeError, ValueError) as exc:
            raise service_unavailable("Embedding 服务返回异常") from exc

        candidate_limit = max(limit * 4, 20)
        vector_hits = [
            hit
            for hit in self._tx.vectors.search(
                knowledge_base_ids=visible_ids,
                query_embedding=query_vector,
                limit=candidate_limit,
            )
            if hit.score >= self._settings.rag_min_similarity
        ]
        keyword_ids: list[str] = []
        if self._settings.rag_keyword_enabled:
            keyword_ids = self._tx.chunks.search_keyword(
                knowledge_base_ids=visible_ids,
                keyword=question,
                limit=candidate_limit,
            )

        vector_scores = {hit.chunk_id: hit.score for hit in vector_hits}
        ranked = select_ranked_hits(
            vector_hits=vector_hits,
            keyword_ids=keyword_ids,
            rrf_k=self._settings.rag_rrf_k,
            limit=limit,
        )
        ordered_ids = [hit.chunk_id for hit in ranked]
        score_by_id = {hit.chunk_id: hit.score for hit in ranked}

        details = self._tx.chunks.get_with_document_names(ordered_ids)
        results: list[RetrievedChunk] = []
        for chunk_id in ordered_ids:
            item = details.get(chunk_id)
            if item is None:
                continue
            chunk, doc_name = item
            results.append(
                RetrievedChunk(
                    chunk_id=chunk.id,
                    document_id=chunk.document_id,
                    knowledge_base_id=chunk.knowledge_base_id,
                    doc_name=doc_name,
                    content=chunk.content,
                    score=score_by_id.get(chunk_id, 0.0),
                    vector_score=vector_scores.get(chunk_id),
                )
            )
        return results
