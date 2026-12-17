"""助手消息的推荐追问：读取上下文、调用模型、解析与缓存。"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass

from blissagent.ai.runtime import AIServices
from blissagent.ai.schema import ChatRequest, Principal
from blissagent.common.db import SessionScope
from blissagent.common.errors import not_found
from blissagent.rag.constants import MessageRole, MessageStatus
from blissagent.rag.entity import Message
from blissagent.rag.repository import RagTransactionScope
from blissagent.rag.service.prompt import build_recommend_messages
from blissagent.system.entity import User

logger = logging.getLogger(__name__)

_MAX_RECOMMENDED_QUESTIONS = 3
_MAX_QUESTION_CHARS = 100


@dataclass(frozen=True, slots=True)
class _RecommendationPrompt:
    question: str
    answer: str


@dataclass(frozen=True, slots=True)
class _RecommendationSnapshot:
    cached: tuple[str, ...]
    prompt: _RecommendationPrompt | None


class RecommendationService:
    def __init__(
        self, *, ai: AIServices | None, session_scope: SessionScope
    ) -> None:
        self._ai = ai
        self._session_scope = session_scope

    async def recommended_questions(
        self, *, user: User, message_id: str
    ) -> list[str]:
        snapshot = self._load_snapshot(user=user, message_id=message_id)
        if snapshot.cached:
            return list(snapshot.cached)
        prompt = snapshot.prompt
        if prompt is None or self._ai is None:
            return []
        try:
            result = await self._ai.llm.chat(
                ChatRequest(
                    messages=build_recommend_messages(prompt.question, prompt.answer),
                    temperature=0.5,
                    max_tokens=256,
                    json_output=True,
                ),
                principal=Principal(user_id=user.id, tenant_id=user.tenant_id),
            )
        except Exception:
            logger.warning("生成推荐问题失败 message_id=%s", message_id)
            return []
        questions = _parse_recommended_questions(result.content)
        if questions:
            self._save(user=user, message_id=message_id, questions=questions)
        return questions

    def _load_snapshot(
        self, *, user: User, message_id: str
    ) -> _RecommendationSnapshot:
        with self._session_scope() as session:
            tx = RagTransactionScope(session)
            message = tx.messages.get_for_user(
                message_id=message_id,
                tenant_id=user.tenant_id,
                user_id=user.id,
            )
            if message is None or message.role != MessageRole.ASSISTANT.value:
                raise not_found("消息不存在")
            cached = tuple(message.recommended_questions or [])
            if cached:
                return _RecommendationSnapshot(cached=cached, prompt=None)
            if (
                message.status != MessageStatus.COMPLETED.value
                or not (message.content or "").strip()
            ):
                return _RecommendationSnapshot(cached=(), prompt=None)

            conversation = tx.conversations.get_for_user(
                conversation_id=message.conversation_id,
                tenant_id=user.tenant_id,
                user_id=user.id,
            )
            messages = tx.messages.list_by_conversation(
                conversation_id=message.conversation_id,
                tenant_id=user.tenant_id,
                user_id=user.id,
            )
            question = _previous_user_question(messages, current_id=message.id)
            if not question and conversation is not None:
                question = conversation.title
            return _RecommendationSnapshot(
                cached=(),
                prompt=_RecommendationPrompt(
                    question=question, answer=message.content
                ),
            )

    def _save(
        self, *, user: User, message_id: str, questions: list[str]
    ) -> None:
        try:
            with self._session_scope() as session:
                tx = RagTransactionScope(session)
                target = tx.messages.get_for_user(
                    message_id=message_id,
                    tenant_id=user.tenant_id,
                    user_id=user.id,
                )
                if target is None:
                    return
                target.recommended_questions = questions
                tx.commit()
        except Exception:
            logger.warning("保存推荐问题失败 message_id=%s", message_id)


def _previous_user_question(messages: list[Message], *, current_id: str) -> str:
    question = ""
    for item in messages:
        if item.id == current_id:
            break
        if item.role == MessageRole.USER.value:
            question = item.content
    return question


def _parse_recommended_questions(content: str) -> list[str]:
    text = (content or "").strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    try:
        data = json.loads(text)
    except ValueError:
        return []
    if not isinstance(data, list):
        return []
    result: list[str] = []
    seen: set[str] = set()
    for item in data:
        if not isinstance(item, str):
            continue
        question = item.strip()[:_MAX_QUESTION_CHARS]
        if not question or question in seen:
            continue
        seen.add(question)
        result.append(question)
        if len(result) >= _MAX_RECOMMENDED_QUESTIONS:
            break
    return result
