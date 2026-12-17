"""OpenAI 兼容 Chat 客户端：同步整段应答与流式增量。"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

from blissagent.ai.clients.sse import iter_sse_data
from blissagent.ai.clients.transport import HttpTransport
from blissagent.ai.errors import ProviderCallError, ProviderErrorKind
from blissagent.ai.selector import RouteTarget
from blissagent.ai.schema import (
    ChatChunk,
    ChatRequest,
    ChatResult,
    Usage,
)


def _messages_payload(request: ChatRequest) -> list[dict[str, str]]:
    return [
        {"role": message.role, "content": message.content}
        for message in request.messages
    ]


def _base_payload(
    target: RouteTarget, request: ChatRequest, *, stream: bool
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "model": target.candidate.model,
        "messages": _messages_payload(request),
        "stream": stream,
    }
    if request.temperature is not None:
        payload["temperature"] = request.temperature
    if request.top_p is not None:
        payload["top_p"] = request.top_p
    if request.max_tokens is not None:
        payload["max_tokens"] = request.max_tokens
    if request.json_output:
        payload["response_format"] = {"type": "json_object"}
    return payload


def _usage(value: Any) -> Usage | None:
    if not isinstance(value, dict):
        return None
    prompt = _int(value.get("prompt_tokens"))
    completion = _int(value.get("completion_tokens"))
    total = _int(value.get("total_tokens")) or prompt + completion
    if prompt == 0 and completion == 0 and total == 0:
        return None
    return Usage(
        prompt_tokens=prompt,
        completion_tokens=completion,
        total_tokens=total,
        raw=dict(value),
    )


def _int(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return 0
    return value


def _error_from_payload(
    payload: Any, target: RouteTarget
) -> ProviderCallError | None:
    if not isinstance(payload, dict) or "error" not in payload:
        return None
    error = payload.get("error")
    code = ""
    if isinstance(error, dict):
        code = str(error.get("code") or error.get("type") or "")
    return ProviderCallError(
        ProviderErrorKind.CONTENT_REJECTED
        if "content_filter" in code
        else ProviderErrorKind.PROVIDER_ERROR,
        provider=target.provider_name,
        candidate_id=target.candidate.id,
        upstream_code=code[:64],
    )


async def complete_chat(
    transport: HttpTransport,
    target: RouteTarget,
    request: ChatRequest,
    *,
    timeout_ms: int | None = None,
) -> ChatResult:
    payload = _base_payload(target, request, stream=False)
    data = await transport.post_json(
        target,
        target.provider.chat_path,
        payload,
        timeout_ms=target.timeout_ms if timeout_ms is None else timeout_ms,
    )
    error = _error_from_payload(data, target)
    if error is not None:
        raise error
    choices = data.get("choices") if isinstance(data, dict) else None
    if not isinstance(choices, list) or not choices:
        raise _invalid(target)
    choice = choices[0] if isinstance(choices[0], dict) else {}
    message = choice.get("message") if isinstance(choice.get("message"), dict) else {}
    content = message.get("content")
    reasoning = message.get("reasoning_content")
    finish_reason = choice.get("finish_reason")
    if not isinstance(content, str) or not content.strip():
        raise ProviderCallError(
            ProviderErrorKind.NO_CONTENT,
            provider=target.provider_name,
            candidate_id=target.candidate.id,
        )
    if finish_reason not in (None, "stop"):  # 非 stop 结束视为不完整，交给上层换候选
        raise ProviderCallError(
            ProviderErrorKind.INCOMPLETE,
            provider=target.provider_name,
            candidate_id=target.candidate.id,
        )
    return ChatResult(
        content=content,
        thinking=reasoning if isinstance(reasoning, str) else "",
        candidate_id=target.candidate.id,
        provider=target.provider_name,
        model=target.candidate.model,
        finish_reason=finish_reason,
        usage=_usage(data.get("usage")) or Usage(),
    )


async def stream_chat(
    transport: HttpTransport,
    target: RouteTarget,
    request: ChatRequest,
    *,
    timeout_ms: int | None = None,
) -> AsyncIterator[ChatChunk]:
    payload = _base_payload(target, request, stream=True)
    got_finish = False
    async for data in iter_sse_data(
        transport.stream_lines(
            target,
            target.provider.chat_path,
            payload,
            timeout_ms=target.timeout_ms if timeout_ms is None else timeout_ms,
        )
    ):
        if data.strip() == "[DONE]":
            break
        try:
            chunk = json.loads(data)
        except ValueError as exc:
            raise _invalid(target) from exc
        error = _error_from_payload(chunk, target)
        if error is not None:
            raise error
        choices = chunk.get("choices") if isinstance(chunk, dict) else None
        if not isinstance(choices, list) or not choices:
            usage = _usage(chunk.get("usage")) if isinstance(chunk, dict) else None
            if usage is not None:
                yield ChatChunk(usage=usage)
            continue
        choice = choices[0] if isinstance(choices[0], dict) else {}
        delta = choice.get("delta") if isinstance(choice.get("delta"), dict) else {}
        content = delta.get("content")
        thinking = delta.get("reasoning_content")
        finish_reason = choice.get("finish_reason")
        usage = _usage(chunk.get("usage"))
        if finish_reason is not None:  # 守住正常收尾标志，[DONE] 本身不算完成
            got_finish = True
        if (
            not content
            and not thinking
            and finish_reason is None
            and usage is None
        ):
            continue
        yield ChatChunk(
            content=content if isinstance(content, str) else "",
            thinking=thinking if isinstance(thinking, str) else "",
            finish_reason=finish_reason if isinstance(finish_reason, str) else None,
            usage=usage,
        )
    if not got_finish:  # 没有 finish_reason 的流视为断流
        raise ProviderCallError(
            ProviderErrorKind.STREAM_INCOMPLETE,
            provider=target.provider_name,
            candidate_id=target.candidate.id,
        )


def _invalid(target: RouteTarget) -> ProviderCallError:
    return ProviderCallError(
        ProviderErrorKind.INVALID_RESPONSE,
        provider=target.provider_name,
        candidate_id=target.candidate.id,
    )
