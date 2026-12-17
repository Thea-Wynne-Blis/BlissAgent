"""RAG v1 问答请求。"""

from pydantic import Field

from blissagent.rag.schema.base import StrictRequest


class RagChatRequest(StrictRequest):
    question: str = Field(min_length=1, max_length=20000)
    conversation_id: str | None = Field(default=None, min_length=1, max_length=64)


class RagStopRequest(StrictRequest):
    task_id: str = Field(min_length=1, max_length=64)
