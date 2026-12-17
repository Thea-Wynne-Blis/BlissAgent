"""RAG v1 消息数据访问。"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from blissagent.rag.entity import Conversation, Message


class MessageRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def add(self, message: Message) -> None:
        self._session.add(message)

    def get_for_user(
        self, *, message_id: str, tenant_id: str, user_id: str
    ) -> Message | None:
        stmt = (
            select(Message)
            .join(Conversation, Conversation.id == Message.conversation_id)
            .where(
                Message.id == message_id,
                Message.tenant_id == tenant_id,
                Message.user_id == user_id,
                Conversation.tenant_id == tenant_id,
                Conversation.user_id == user_id,
                Conversation.deleted_at.is_(None),
            )
        )
        return self._session.scalars(stmt).first()

    def list_by_conversation(
        self, *, conversation_id: str, tenant_id: str, user_id: str
    ) -> list[Message]:
        stmt = (
            select(Message)
            .where(
                Message.conversation_id == conversation_id,
                Message.tenant_id == tenant_id,
                Message.user_id == user_id,
            )
            .order_by(Message.created_at.asc(), Message.id.asc())
        )
        return list(self._session.scalars(stmt).all())
