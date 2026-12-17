"""RAG SSE 事件模型与编码。"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

SSE_MEDIA_TYPE = "text/event-stream"
SSE_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}


class RagEventType(StrEnum):
    META = "meta"
    SOURCES = "sources"
    MESSAGE = "message"
    FINISH = "finish"
    DONE = "done"
    ERROR = "error"
    CANCEL = "cancel"


@dataclass(frozen=True, slots=True)
class RagStreamEvent:
    event: RagEventType
    data: Mapping[str, Any] = field(default_factory=dict)


def encode_sse(event: RagEventType, data: Mapping[str, Any]) -> str:
    """编码单个 SSE 帧，保持 JSON 可读且不转义中文。"""
    return f"event: {event.value}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


async def encode_sse_stream(
    events: AsyncIterator[RagStreamEvent],
) -> AsyncIterator[str]:
    async for event in events:
        yield encode_sse(event.event, event.data)
