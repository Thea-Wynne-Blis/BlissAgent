"""轻量 Token 估算：Provider 未返回 usage 时用于配额记账。"""

from __future__ import annotations

from collections.abc import Iterable

from blissagent.ai.schema import ChatMessage


def estimate_text_tokens(text: str) -> int:
    if not text:
        return 0
    if text.isascii():
        return max(1, (len(text) + 3) // 4)
    weight_x4 = 0
    for char in text:
        code = ord(char)
        if code < 128:
            weight_x4 += 1
        elif (
            0x4E00 <= code <= 0x9FFF
            or 0x3040 <= code <= 0x30FF
            or 0xAC00 <= code <= 0xD7AF
        ):
            weight_x4 += 4
        else:
            weight_x4 += 2
    return max(1, (weight_x4 + 3) // 4)


def estimate_messages_tokens(messages: Iterable[ChatMessage]) -> int:
    total = 0
    for message in messages:
        total += estimate_text_tokens(message.content) + 4
    return max(1, total)
