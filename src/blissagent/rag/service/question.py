"""用户问题输入校验。"""

from __future__ import annotations

from blissagent.common.errors import bad_request


def normalize_question(question: str, *, max_chars: int) -> str:
    normalized = question.strip()
    if not normalized:
        raise bad_request("问题不能为空")
    if len(normalized) > max_chars:
        raise bad_request("问题长度超过限制")
    return normalized
