"""RAG 路由依赖装配。"""

from __future__ import annotations

from fastapi import Depends
from sqlalchemy.orm import Session

from blissagent.config import Settings
from blissagent.container import AppContainer
from blissagent.rag import composition
from blissagent.rag.service import (
    ConversationService,
    KnowledgeBaseService,
    KnowledgeDocumentService,
    RagChatService,
    RecommendationService,
    RetrievalService,
)
from blissagent.system.api.deps import get_container, get_db


def get_settings_dep(
    container: AppContainer = Depends(get_container),
) -> Settings:
    return container.settings


def get_knowledge_base_service(
    container: AppContainer = Depends(get_container),
    session: Session = Depends(get_db),
) -> KnowledgeBaseService:
    return composition.build_knowledge_base_service(container, session)


def get_document_service(
    container: AppContainer = Depends(get_container),
    session: Session = Depends(get_db),
) -> KnowledgeDocumentService:
    return composition.build_document_service(container, session)


def get_retrieval_service(
    container: AppContainer = Depends(get_container),
    session: Session = Depends(get_db),
) -> RetrievalService:
    return composition.build_retrieval_service(container, session)


def get_conversation_service(
    session: Session = Depends(get_db),
) -> ConversationService:
    return composition.build_conversation_service(session)


def get_chat_service(
    container: AppContainer = Depends(get_container),
) -> RagChatService:
    return composition.build_chat_service(container)


def get_recommendation_service(
    container: AppContainer = Depends(get_container),
) -> RecommendationService:
    return composition.build_recommendation_service(container)
