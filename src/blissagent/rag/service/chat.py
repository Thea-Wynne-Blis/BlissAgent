"""RAG v1 问答入口：问题校验、会话轮次创建、并发登记与流式回答。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import AsyncIterator

from blissagent.common.errors import not_found
from blissagent.common.ids import new_id
from blissagent.config import Settings
from blissagent.rag.service.answers import AnswerStreamer
from blissagent.rag.service.chat_store import ChatStore, ChatTurn
from blissagent.rag.service.question import normalize_question
from blissagent.rag.service.streaming import RagStreamEvent
from blissagent.rag.service.tasks import RagTaskRegistry, RagTaskState
from blissagent.system.entity import User


@dataclass(slots=True)
class ChatStream:
    meta: ChatTurn
    task_id: str
    stream: AsyncIterator[RagStreamEvent]


class RagChatService:
    def __init__(
        self,
        *,
        settings: Settings,
        tasks: RagTaskRegistry,
        store: ChatStore,
        streamer: AnswerStreamer,
    ) -> None:
        self._settings = settings
        self._tasks = tasks
        self._store = store
        self._streamer = streamer

    async def start_chat(
        self, *, user: User, question: str, conversation_id: str | None = None
    ) -> ChatStream:
        normalized = normalize_question(
            question, max_chars=self._settings.rag_max_question_chars
        )
        self._tasks.acquire(user.id)
        try:
            turn = self._store.create_turn(
                user=user, question=normalized, conversation_id=conversation_id
            )
        except Exception:
            self._tasks.release(user.id)
            raise

        task = RagTaskState(
            task_id=new_id(),
            tenant_id=user.tenant_id,
            user_id=user.id,
            conversation_id=turn.conversation_id,
        )
        self._tasks.register(task)
        stream = self._streamer.stream(
            user=user, question=normalized, task=task, turn=turn
        )
        return ChatStream(meta=turn, task_id=task.task_id, stream=stream)

    def stop(self, *, user: User, task_id: str) -> None:
        if not self._tasks.request_cancel(
            task_id=task_id, tenant_id=user.tenant_id, user_id=user.id
        ):
            raise not_found("任务不存在或已结束")
