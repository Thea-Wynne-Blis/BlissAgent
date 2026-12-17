"""知识库分块数据访问。"""

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from blissagent.rag.entity import KnowledgeChunk, KnowledgeDocument


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


class KnowledgeChunkRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def add(self, chunk: KnowledgeChunk) -> None:
        self._session.add(chunk)

    def list_by_document(self, *, document_id: str, knowledge_base_id: str) -> list[KnowledgeChunk]:
        stmt = (
            select(KnowledgeChunk)
            .where(
                KnowledgeChunk.document_id == document_id,
                KnowledgeChunk.knowledge_base_id == knowledge_base_id,
            )
            .order_by(KnowledgeChunk.chunk_index.asc(), KnowledgeChunk.id.asc())
        )
        return list(self._session.scalars(stmt).all())

    def delete_by_document(self, document_id: str) -> None:
        self._session.execute(
            delete(KnowledgeChunk).where(KnowledgeChunk.document_id == document_id)
        )

    def delete_by_kb(self, knowledge_base_id: str) -> None:
        self._session.execute(
            delete(KnowledgeChunk).where(
                KnowledgeChunk.knowledge_base_id == knowledge_base_id
            )
        )

    def search_keyword(
        self, *, knowledge_base_ids: list[str], keyword: str, limit: int
    ) -> list[str]:
        if not knowledge_base_ids or limit <= 0:
            return []
        pattern = f"%{_escape_like(keyword)}%"
        stmt = (
            select(KnowledgeChunk.id)
            .where(
                KnowledgeChunk.knowledge_base_id.in_(knowledge_base_ids),
                KnowledgeChunk.content.ilike(pattern, escape="\\"),
            )
            .order_by(KnowledgeChunk.chunk_index.asc(), KnowledgeChunk.id.asc())
            .limit(limit)
        )
        return list(self._session.scalars(stmt).all())

    def get_with_document_names(
        self, chunk_ids: list[str]
    ) -> dict[str, tuple[KnowledgeChunk, str]]:
        if not chunk_ids:
            return {}
        stmt = (
            select(KnowledgeChunk, KnowledgeDocument.doc_name)
            .join(KnowledgeDocument, KnowledgeDocument.id == KnowledgeChunk.document_id)
            .where(
                KnowledgeChunk.id.in_(chunk_ids),
                KnowledgeChunk.knowledge_base_id == KnowledgeDocument.knowledge_base_id,
                KnowledgeDocument.deleted_at.is_(None),
            )
        )
        return {
            chunk.id: (chunk, doc_name)
            for chunk, doc_name in self._session.execute(stmt).all()
        }
