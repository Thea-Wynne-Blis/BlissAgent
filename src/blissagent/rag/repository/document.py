"""知识库文档数据访问。"""

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from blissagent.rag.entity import KnowledgeDocument


class KnowledgeDocumentRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def add(self, document: KnowledgeDocument) -> None:
        self._session.add(document)

    def get(self, *, document_id: str, knowledge_base_id: str) -> KnowledgeDocument | None:
        stmt = select(KnowledgeDocument).where(
            KnowledgeDocument.id == document_id,
            KnowledgeDocument.knowledge_base_id == knowledge_base_id,
            KnowledgeDocument.deleted_at.is_(None),
        )
        return self._session.scalars(stmt).first()

    def list_by_kb(self, knowledge_base_id: str) -> list[KnowledgeDocument]:
        stmt = (
            select(KnowledgeDocument)
            .where(
                KnowledgeDocument.knowledge_base_id == knowledge_base_id,
                KnowledgeDocument.deleted_at.is_(None),
            )
            .order_by(KnowledgeDocument.created_at.desc(), KnowledgeDocument.id.desc())
        )
        return list(self._session.scalars(stmt).all())

    def delete_by_kb(self, knowledge_base_id: str) -> None:
        self._session.execute(
            delete(KnowledgeDocument).where(
                KnowledgeDocument.knowledge_base_id == knowledge_base_id
            )
        )
