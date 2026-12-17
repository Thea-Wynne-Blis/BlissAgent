"""RAG v1 会话数据访问。"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from blissagent.rag.entity import Conversation


class ConversationRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def add(self, conversation: Conversation) -> None:
        self._session.add(conversation)

    def get_for_user(
        self, *, conversation_id: str, tenant_id: str, user_id: str
    ) -> Conversation | None:
        stmt = select(Conversation).where(
            Conversation.id == conversation_id,
            Conversation.tenant_id == tenant_id,
            Conversation.user_id == user_id,
            Conversation.deleted_at.is_(None),
        )
        return self._session.scalars(stmt).first()

    def list_for_user(self, *, tenant_id: str, user_id: str) -> list[Conversation]:
        stmt = (
            select(Conversation)
            .where(
                Conversation.tenant_id == tenant_id,
                Conversation.user_id == user_id,
                Conversation.deleted_at.is_(None),
            )
            .order_by(Conversation.updated_at.desc(), Conversation.id.desc())
        )
        return list(self._session.scalars(stmt).all())
