"""问答轮次的持久化：创建用户/助手占位消息与保存助手结果。"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from blissagent.common.db import SessionScope
from blissagent.common.errors import not_found
from blissagent.common.ids import new_id
from blissagent.rag.constants import MessageRole, MessageStatus
from blissagent.rag.entity import Conversation, Message
from blissagent.rag.entity import utcnow as rag_utcnow
from blissagent.rag.repository import RagTransactionScope
from blissagent.system.entity import User

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class ChatTurn:
    conversation_id: str
    user_message_id: str
    assistant_message_id: str


class ChatStore:
    def __init__(self, *, session_scope: SessionScope) -> None:
        self._session_scope = session_scope

    def create_turn(
        self,
        *,
        user: User,
        question: str,
        conversation_id: str | None = None,
    ) -> ChatTurn:
        """在单个事务中确认/创建会话并写入用户消息、助手占位消息。"""
        with self._session_scope() as session:
            tx = RagTransactionScope(session)
            now = rag_utcnow()
            if conversation_id:
                conversation = tx.conversations.get_for_user(
                    conversation_id=conversation_id,
                    tenant_id=user.tenant_id,
                    user_id=user.id,
                )
                if conversation is None:
                    raise not_found("会话不存在")
            else:
                conversation = Conversation(
                    id=new_id(),
                    tenant_id=user.tenant_id,
                    user_id=user.id,
                    title=question[:30],
                    created_at=now,
                    updated_at=now,
                )
                tx.conversations.add(conversation)
                # 先写入会话行，保证下面消息的外键在 flush 时能找到它。
                tx.flush()

            user_message = Message(
                id=new_id(),
                conversation_id=conversation.id,
                tenant_id=user.tenant_id,
                user_id=user.id,
                role=MessageRole.USER.value,
                content=question,
                status=MessageStatus.COMPLETED.value,
                created_at=now,
            )
            assistant_message = Message(
                id=new_id(),
                conversation_id=conversation.id,
                tenant_id=user.tenant_id,
                user_id=user.id,
                role=MessageRole.ASSISTANT.value,
                content="",
                status=MessageStatus.PENDING.value,
                created_at=now,
            )
            tx.messages.add(user_message)
            tx.messages.add(assistant_message)
            conversation.updated_at = now
            tx.commit()
            return ChatTurn(
                conversation_id=conversation.id,
                user_message_id=user_message.id,
                assistant_message_id=assistant_message.id,
            )

    def save_assistant(
        self,
        *,
        user: User,
        turn: ChatTurn,
        content: str,
        sources: list[dict],
        status: str,
    ) -> None:
        try:
            with self._session_scope() as session:
                tx = RagTransactionScope(session)
                message = tx.messages.get_for_user(
                    message_id=turn.assistant_message_id,
                    tenant_id=user.tenant_id,
                    user_id=user.id,
                )
                if message is None:
                    return
                message.content = content
                message.sources = sources
                message.status = status
                conversation = tx.conversations.get_for_user(
                    conversation_id=turn.conversation_id,
                    tenant_id=user.tenant_id,
                    user_id=user.id,
                )
                if conversation is not None:
                    conversation.updated_at = rag_utcnow()
                tx.commit()
        except Exception:
            logger.exception(
                "保存 RAG 回答消息失败 message_id=%s", turn.assistant_message_id
            )
