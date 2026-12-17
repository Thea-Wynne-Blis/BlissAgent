"""RAG v1 会话查询与逻辑删除。"""

from __future__ import annotations

from blissagent.common.errors import not_found
from blissagent.rag.entity import Conversation, Message
from blissagent.rag.entity import utcnow as rag_utcnow
from blissagent.rag.repository import RagTransactionScope
from blissagent.system.entity import User


class ConversationService:
    def __init__(self, *, tx: RagTransactionScope) -> None:
        self._tx = tx

    def list_for_user(self, *, user: User) -> list[Conversation]:
        return self._tx.conversations.list_for_user(
            tenant_id=user.tenant_id, user_id=user.id
        )

    def get_for_user(self, *, user: User, conversation_id: str) -> Conversation:
        conversation = self._tx.conversations.get_for_user(
            conversation_id=conversation_id,
            tenant_id=user.tenant_id,
            user_id=user.id,
        )
        if conversation is None:
            raise not_found("会话不存在")
        return conversation

    def list_messages(self, *, user: User, conversation_id: str) -> list[Message]:
        conversation = self.get_for_user(user=user, conversation_id=conversation_id)
        return self._tx.messages.list_by_conversation(
            conversation_id=conversation.id,
            tenant_id=user.tenant_id,
            user_id=user.id,
        )

    def delete(self, *, user: User, conversation_id: str) -> None:
        conversation = self.get_for_user(user=user, conversation_id=conversation_id)
        now = rag_utcnow()
        conversation.deleted_at = now
        conversation.updated_at = now
        self._tx.commit()
