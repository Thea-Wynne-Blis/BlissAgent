"""RAG 请求/响应模型与载荷转换。"""

from blissagent.rag.schema.chat import RagChatRequest, RagStopRequest
from blissagent.rag.schema.knowledge import (
    KB_SCOPE_GLOBAL,
    KB_SCOPE_ORGANIZATION,
    KB_SCOPE_PERSONAL,
    KB_SCOPES,
    KnowledgeBaseCreateRequest,
    KnowledgeBaseUpdateRequest,
    RagSearchRequest,
)

__all__ = [
    "KB_SCOPES",
    "KB_SCOPE_GLOBAL",
    "KB_SCOPE_ORGANIZATION",
    "KB_SCOPE_PERSONAL",
    "KnowledgeBaseCreateRequest",
    "KnowledgeBaseUpdateRequest",
    "RagChatRequest",
    "RagSearchRequest",
    "RagStopRequest",
]
