"""RAG 用例装配：把共享基础设施、事务与策略组合成服务对象。"""

from __future__ import annotations

from sqlalchemy.orm import Session

from blissagent.container import AppContainer
from blissagent.rag.repository import RagTransactionScope
from blissagent.rag.service.answers import AnswerStreamer
from blissagent.rag.service.chat import RagChatService
from blissagent.rag.service.chat_store import ChatStore
from blissagent.rag.service.conversation import ConversationService
from blissagent.rag.service.document import KnowledgeDocumentService
from blissagent.rag.service.ingestion import DocumentIngestion
from blissagent.rag.service.knowledge import KnowledgeBaseService
from blissagent.rag.service.recommendations import RecommendationService
from blissagent.rag.service.retrieval import RetrievalService
from blissagent.system.service.audit import AuditService


def _transaction_and_audit(session: Session) -> tuple[RagTransactionScope, AuditService]:
    tx = RagTransactionScope(session)
    return tx, AuditService(tx.audits)


def build_knowledge_base_service(
    container: AppContainer, session: Session
) -> KnowledgeBaseService:
    tx, audit = _transaction_and_audit(session)
    return KnowledgeBaseService(tx=tx, audit=audit, settings=container.settings)


def build_document_service(
    container: AppContainer, session: Session
) -> KnowledgeDocumentService:
    tx, audit = _transaction_and_audit(session)
    return KnowledgeDocumentService(
        tx=tx,
        settings=container.settings,
        audit=audit,
        ingestion=DocumentIngestion(settings=container.settings, ai=container.ai),
    )


def build_retrieval_service(
    container: AppContainer, session: Session
) -> RetrievalService:
    return RetrievalService(
        session=session, ai=container.ai, settings=container.settings
    )


def build_conversation_service(session: Session) -> ConversationService:
    return ConversationService(tx=RagTransactionScope(session))


def build_chat_service(container: AppContainer) -> RagChatService:
    store = ChatStore(session_scope=container.database.session_scope)

    def retrieval_factory(session: Session) -> RetrievalService:
        return build_retrieval_service(container, session)

    streamer = AnswerStreamer(
        settings=container.settings,
        ai=container.ai,
        tasks=container.rag_tasks,
        store=store,
        session_scope=container.database.session_scope,
        retrieval_factory=retrieval_factory,
    )
    return RagChatService(
        settings=container.settings,
        tasks=container.rag_tasks,
        store=store,
        streamer=streamer,
    )


def build_recommendation_service(
    container: AppContainer,
) -> RecommendationService:
    return RecommendationService(
        ai=container.ai, session_scope=container.database.session_scope
    )
