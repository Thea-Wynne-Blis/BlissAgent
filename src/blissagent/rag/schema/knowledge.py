"""知识库相关请求与枚举。"""

from typing import Literal

from pydantic import Field

from blissagent.rag.schema.base import StrictRequest

KB_SCOPE_GLOBAL = "global"
KB_SCOPE_ORGANIZATION = "organization"
KB_SCOPE_PERSONAL = "personal"
KB_SCOPES = frozenset({KB_SCOPE_GLOBAL, KB_SCOPE_ORGANIZATION, KB_SCOPE_PERSONAL})

KbScope = Literal["global", "organization", "personal"]


class KnowledgeBaseCreateRequest(StrictRequest):
    name: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=500)
    scope: KbScope = KB_SCOPE_PERSONAL


class KnowledgeBaseUpdateRequest(StrictRequest):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=500)


class RagSearchRequest(StrictRequest):
    question: str = Field(min_length=1, max_length=4000)
    top_k: int | None = Field(default=None, ge=1, le=20)
