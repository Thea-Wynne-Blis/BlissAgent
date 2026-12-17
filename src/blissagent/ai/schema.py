"""AI 层请求与响应数据结构。"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Literal

TierName = Literal["fast", "standard", "deep"]
MessageRole = Literal["system", "user", "assistant"]


@dataclass(frozen=True, slots=True)
class Principal:
    """模型调用的主体（配额与审计维度）。"""

    user_id: str
    tenant_id: str


@dataclass(frozen=True, slots=True)
class ChatMessage:
    role: MessageRole
    content: str


@dataclass(frozen=True, slots=True)
class ChatRequest:
    messages: tuple[ChatMessage, ...] = ()
    temperature: float | None = None
    top_p: float | None = None
    max_tokens: int | None = None
    json_output: bool = False


@dataclass(frozen=True, slots=True)
class Usage:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    raw: Mapping[str, Any] | None = None

    @property
    def billable_tokens(self) -> int:
        if self.total_tokens > 0:
            return self.total_tokens
        return self.prompt_tokens + self.completion_tokens


@dataclass(frozen=True, slots=True)
class ChatResult:
    content: str
    thinking: str
    candidate_id: str
    provider: str
    model: str
    finish_reason: str | None = None
    usage: Usage = field(default_factory=Usage)


@dataclass(frozen=True, slots=True)
class ChatChunk:
    content: str = ""
    thinking: str = ""
    finish_reason: str | None = None
    usage: Usage | None = None


@dataclass(frozen=True, slots=True)
class EmbeddingResult:
    embeddings: list[list[float]]
    candidate_id: str
    provider: str
    model: str
    usage: Usage = field(default_factory=Usage)


@dataclass(frozen=True, slots=True)
class RerankHit:
    index: int
    score: float


@dataclass(frozen=True, slots=True)
class RerankResponse:
    results: list[RerankHit]
    candidate_id: str
    provider: str
    model: str
    usage: Usage = field(default_factory=Usage)
