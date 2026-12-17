"""向量存储抽象与 PostgreSQL JSON 精确余弦实现。

当前数据库未安装 pgvector 扩展，因此以 JSON 保存 embedding，在应用侧计算余弦相似度。
VectorStore 协议与业务完全解耦，后续可替换为 pgvector / Milvus 等实现。
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Protocol, Sequence

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from blissagent.rag.entity import ChunkVector


@dataclass(frozen=True, slots=True)
class VectorRecord:
    chunk_id: str
    knowledge_base_id: str
    document_id: str
    tenant_id: str
    embedding: list[float]


@dataclass(frozen=True, slots=True)
class VectorHit:
    chunk_id: str
    document_id: str
    knowledge_base_id: str
    score: float


class VectorStore(Protocol):
    def replace_document(
        self, *, knowledge_base_id: str, document_id: str, records: Sequence[VectorRecord]
    ) -> None: ...

    def delete_document(self, *, knowledge_base_id: str, document_id: str) -> None: ...

    def delete_knowledge_base(self, knowledge_base_id: str) -> None: ...

    def search(
        self,
        *,
        knowledge_base_ids: Sequence[str],
        query_embedding: Sequence[float],
        limit: int,
    ) -> list[VectorHit]: ...


class PgVectorStore:
    """基于 PostgreSQL 的向量存取实现（JSON embedding + 精确余弦）。"""

    def __init__(self, session: Session) -> None:
        self._session = session

    def replace_document(
        self, *, knowledge_base_id: str, document_id: str, records: Sequence[VectorRecord]
    ) -> None:
        self.delete_document(
            knowledge_base_id=knowledge_base_id, document_id=document_id
        )
        for record in records:
            self._session.add(
                ChunkVector(
                    chunk_id=record.chunk_id,
                    knowledge_base_id=record.knowledge_base_id,
                    document_id=record.document_id,
                    tenant_id=record.tenant_id,
                    embedding=list(record.embedding),
                )
            )

    def delete_document(self, *, knowledge_base_id: str, document_id: str) -> None:
        self._session.execute(
            delete(ChunkVector).where(
                ChunkVector.knowledge_base_id == knowledge_base_id,
                ChunkVector.document_id == document_id,
            )
        )

    def delete_knowledge_base(self, knowledge_base_id: str) -> None:
        self._session.execute(
            delete(ChunkVector).where(
                ChunkVector.knowledge_base_id == knowledge_base_id
            )
        )

    def search(
        self,
        *,
        knowledge_base_ids: Sequence[str],
        query_embedding: Sequence[float],
        limit: int,
    ) -> list[VectorHit]:
        if not knowledge_base_ids or limit <= 0:
            return []
        query_values = [float(value) for value in query_embedding]
        query_norm = math.sqrt(sum(value * value for value in query_values))
        if query_norm == 0.0:
            return []
        stmt = select(ChunkVector).where(
            ChunkVector.knowledge_base_id.in_(list(knowledge_base_ids))
        )
        rows = self._session.scalars(stmt).all()
        hits: list[VectorHit] = []
        for row in rows:
            if not isinstance(row.embedding, list) or len(row.embedding) != len(query_values):
                continue
            try:
                values = [float(value) for value in row.embedding]
            except (TypeError, ValueError):
                continue
            norm = math.sqrt(sum(value * value for value in values))
            if norm == 0.0:
                continue
            score = sum(a * b for a, b in zip(values, query_values)) / (norm * query_norm)
            hits.append(
                VectorHit(
                    chunk_id=row.chunk_id,
                    document_id=row.document_id,
                    knowledge_base_id=row.knowledge_base_id,
                    score=score,
                )
            )
        hits.sort(key=lambda hit: (-hit.score, hit.chunk_id))
        return hits[:limit]
