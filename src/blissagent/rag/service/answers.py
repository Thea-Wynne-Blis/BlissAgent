"""RAG v1 回答流：检索、提示词隔离、模型流式转发、取消与错误映射。"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Callable

from sqlalchemy.orm import Session

from blissagent.ai.errors import AIConfigError, ModelQuotaExceeded
from blissagent.ai.runtime import AIServices
from blissagent.ai.schema import ChatChunk, ChatRequest, Principal
from blissagent.common.db import SessionScope
from blissagent.common.errors import AppError
from blissagent.config import Settings
from blissagent.rag.constants import MessageStatus
from blissagent.rag.schema.presenters import source_payload
from blissagent.rag.service.chat_store import ChatStore, ChatTurn
from blissagent.rag.service.prompt import build_rag_messages
from blissagent.rag.service.retrieval import RetrievalService, RetrievedChunk
from blissagent.rag.service.streaming import RagEventType, RagStreamEvent
from blissagent.rag.service.tasks import RagTaskRegistry, RagTaskState
from blissagent.system.entity import User

logger = logging.getLogger(__name__)

_SERVICE_UNAVAILABLE_MESSAGE = "服务暂时不可用，请稍后再试"
_TIMEOUT_MESSAGE = "回答超时，请稍后再试"


class AnswerStreamer:
    def __init__(
        self,
        *,
        settings: Settings,
        ai: AIServices | None,
        tasks: RagTaskRegistry,
        store: ChatStore,
        session_scope: SessionScope,
        retrieval_factory: Callable[[Session], RetrievalService],
    ) -> None:
        self._settings = settings
        self._ai = ai
        self._tasks = tasks
        self._store = store
        self._session_scope = session_scope
        self._retrieval_factory = retrieval_factory

    async def stream(
        self,
        *,
        user: User,
        question: str,
        task: RagTaskState,
        turn: ChatTurn,
    ) -> AsyncIterator[RagStreamEvent]:
        full_text = ""
        sources: list[dict] = []
        status = MessageStatus.FAILED.value
        stream_gen: AsyncIterator[ChatChunk] | None = None
        try:
            yield RagStreamEvent(
                RagEventType.META,
                {
                    "conversation_id": turn.conversation_id,
                    "user_message_id": turn.user_message_id,
                    "assistant_message_id": turn.assistant_message_id,
                    "task_id": task.task_id,
                },
            )
            async with asyncio.timeout(self._settings.rag_answer_timeout_seconds):
                hits = await self._retrieve(user=user, question=question)
                sources = [
                    source_payload(index, hit) for index, hit in enumerate(hits, 1)
                ]
                yield RagStreamEvent(RagEventType.SOURCES, {"items": sources})
                if task.cancel.is_set():
                    status = MessageStatus.INTERRUPTED.value
                    yield self._cancelled(task)
                    yield RagStreamEvent(RagEventType.DONE, {})
                    return
                ai = self._ai
                if ai is None:
                    raise AIConfigError("AI 服务未配置")
                system_message, user_message = build_rag_messages(question, hits)
                request = ChatRequest(
                    messages=(system_message, user_message), temperature=0.2
                )
                principal = Principal(user_id=user.id, tenant_id=user.tenant_id)
                stream_gen = ai.llm.stream_chat(request, principal=principal)
                async for chunk in stream_gen:
                    if task.cancel.is_set():
                        status = MessageStatus.INTERRUPTED.value
                        yield self._cancelled(task)
                        yield RagStreamEvent(RagEventType.DONE, {})
                        return
                    if chunk.content:
                        full_text += chunk.content
                        yield RagStreamEvent(
                            RagEventType.MESSAGE, {"content": chunk.content}
                        )
                status = MessageStatus.COMPLETED.value
                yield RagStreamEvent(
                    RagEventType.FINISH,
                    {
                        "conversation_id": turn.conversation_id,
                        "message_id": turn.assistant_message_id,
                        "status": status,
                    },
                )
                yield RagStreamEvent(RagEventType.DONE, {})
        except (GeneratorExit, asyncio.CancelledError):
            status = MessageStatus.INTERRUPTED.value
            raise
        except TimeoutError:
            status = MessageStatus.FAILED.value
            yield RagStreamEvent(RagEventType.ERROR, {"message": _TIMEOUT_MESSAGE})
            yield RagStreamEvent(RagEventType.DONE, {})
        except AppError as exc:
            status = MessageStatus.FAILED.value
            message = (
                exc.message
                if isinstance(exc, ModelQuotaExceeded)
                else _SERVICE_UNAVAILABLE_MESSAGE
            )
            yield RagStreamEvent(RagEventType.ERROR, {"message": message})
            yield RagStreamEvent(RagEventType.DONE, {})
        except AIConfigError:
            status = MessageStatus.FAILED.value
            yield RagStreamEvent(
                RagEventType.ERROR, {"message": _SERVICE_UNAVAILABLE_MESSAGE}
            )
            yield RagStreamEvent(RagEventType.DONE, {})
        except Exception:
            status = MessageStatus.FAILED.value
            logger.exception("RAG 流式问答异常 task_id=%s", task.task_id)
            yield RagStreamEvent(
                RagEventType.ERROR, {"message": _SERVICE_UNAVAILABLE_MESSAGE}
            )
            yield RagStreamEvent(RagEventType.DONE, {})
        finally:
            if stream_gen is not None:
                try:
                    await stream_gen.aclose()
                except Exception:
                    logger.debug("关闭 RAG 模型流失败", exc_info=True)
            self._store.save_assistant(
                user=user,
                turn=turn,
                content=full_text,
                sources=sources,
                status=status,
            )
            self._tasks.unregister(task.task_id)
            self._tasks.release(task.user_id)

    async def _retrieve(
        self, *, user: User, question: str
    ) -> list[RetrievedChunk]:
        with self._session_scope() as session:
            retrieval = self._retrieval_factory(session)
            return await retrieval.search(question=question, user=user)

    @staticmethod
    def _cancelled(task: RagTaskState) -> RagStreamEvent:
        return RagStreamEvent(RagEventType.CANCEL, {"task_id": task.task_id})
