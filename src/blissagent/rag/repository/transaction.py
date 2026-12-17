"""RAG 事务范围：同一 Session 上的仓储集合与事务边界。"""

from __future__ import annotations

from sqlalchemy.orm import Session

from blissagent.common.db import BaseTransactionScope
from blissagent.rag.repository.chunk import KnowledgeChunkRepository
from blissagent.rag.repository.conversation import ConversationRepository
from blissagent.rag.repository.document import KnowledgeDocumentRepository
from blissagent.rag.repository.knowledge_base import KnowledgeBaseRepository
from blissagent.rag.repository.message import MessageRepository
from blissagent.rag.vector_store import PgVectorStore
from blissagent.system.repository.audit import AuditRepository


class RagTransactionScope(BaseTransactionScope):
    def __init__(self, session: Session) -> None:
        super().__init__(session)
        self.kbs = KnowledgeBaseRepository(session)
        self.documents = KnowledgeDocumentRepository(session)
        self.chunks = KnowledgeChunkRepository(session)
        self.vectors = PgVectorStore(session)
        self.conversations = ConversationRepository(session)
        self.messages = MessageRepository(session)
        self.audits = AuditRepository(session)
