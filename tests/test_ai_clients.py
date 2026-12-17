from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime

import httpx
import pytest

from blissagent.ai.clients.chat import complete_chat, stream_chat
from blissagent.ai.clients.embedding import embed_texts
from blissagent.ai.clients.rerank import rerank_texts
from blissagent.ai.clients.transport import HttpTransport
from blissagent.ai.config import ModelCandidate, ProviderConfig
from blissagent.ai.errors import ProviderCallError
from blissagent.ai.schema import ChatMessage, ChatRequest
from blissagent.ai.selector import RouteTarget
from tests.ai_support import ChunkStream, chat_body, sse_bytes


def _target(*, dimension: int | None = None) -> RouteTarget:
    provider = ProviderConfig(
        base_url="https://api.test/v1", api_key="key-1", rerank_path="/rerank"
    )
    candidate = ModelCandidate(id="c1", provider="p1", model="m1", dimension=dimension)
    return RouteTarget(
        candidate=candidate, provider_name="p1", provider=provider, timeout_ms=3000
    )


def _request() -> ChatRequest:
    return ChatRequest(messages=(ChatMessage(role="user", content="hi"),))


async def _complete(handler, request: ChatRequest | None = None):
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        return await complete_chat(HttpTransport(client), _target(), request or _request())


async def _stream(handler):
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        chunks = []
        async for chunk in stream_chat(
            HttpTransport(client), _target(), _request()
        ):
            chunks.append(chunk)
        return chunks


def _sse_handler(payloads, *, delay_before_first: float = 0.0):
    def handler(request):
        return httpx.Response(
            200,
            request=request,
            headers={"content-type": "text/event-stream"},
            stream=ChunkStream(sse_bytes(*payloads), delay_before_first=delay_before_first),
        )

    return handler


def test_complete_chat_sends_options_and_parses_result():
    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("authorization")
        seen["body"] = json.loads(request.content)
        return httpx.Response(
            200, request=request, json=chat_body(" hello ", thinking="plan")
        )

    request = ChatRequest(
        messages=(ChatMessage(role="user", content="hi"),),
        temperature=0.2,
        top_p=0.8,
        max_tokens=16,
        json_output=True,
    )
    result = asyncio.run(_complete(handler, request))
    assert result.content == " hello "
    assert result.thinking == "plan"
    assert result.candidate_id == "c1"
    assert result.provider == "p1"
    assert result.model == "m1"
    assert result.finish_reason == "stop"
    assert result.usage.total_tokens == 5
    assert seen["url"] == "https://api.test/v1/chat/completions"
    assert seen["auth"] == "Bearer key-1"
    body = seen["body"]
    assert body["model"] == "m1"
    assert body["stream"] is False
    assert body["messages"] == [{"role": "user", "content": "hi"}]
    assert body["temperature"] == 0.2
    assert body["top_p"] == 0.8
    assert body["max_tokens"] == 16
    assert body["response_format"] == {"type": "json_object"}


@pytest.mark.parametrize(
    ("status", "body", "kind"),
    [
        (
            401,
            {"error": {"message": "SECRET-LEAK", "code": "invalid_api_key"}},
            "UNAUTHORIZED",
        ),
        (403, {"error": {"message": "SECRET-LEAK"}}, "UNAUTHORIZED"),
        (429, {"error": {"message": "SECRET-LEAK"}}, "RATE_LIMITED"),
        (502, {"error": {"message": "SECRET-LEAK"}}, "SERVER_ERROR"),
        (400, {"error": {"message": "SECRET-LEAK"}}, "HTTP_ERROR"),
        (
            400,
            {"error": {"code": "data_inspection_failed", "message": "SECRET-LEAK"}},
            "CONTENT_REJECTED",
        ),
    ],
)
def test_http_errors_are_mapped_without_leaking_body(status, body, kind):
    def handler(request):
        return httpx.Response(status, request=request, json=body)

    with pytest.raises(ProviderCallError) as excinfo:
        asyncio.run(_complete(handler))
    error = excinfo.value
    assert error.kind == kind
    assert error.status_code == status
    assert "SECRET-LEAK" not in str(error)
    assert "SECRET-LEAK" not in repr(error)


def test_error_payload_and_invalid_chat_responses():
    cases = [
        ({"error": {"code": "content_filter"}}, "CONTENT_REJECTED"),
        ({"choices": []}, "INVALID_RESPONSE"),
        (chat_body(None), "NO_CONTENT"),
        (chat_body("partial", finish_reason="length"), "INCOMPLETE"),
    ]
    for body, kind in cases:
        def handler(request, body=body):
            return httpx.Response(200, request=request, json=body)

        with pytest.raises(ProviderCallError) as excinfo:
            asyncio.run(_complete(handler))
        assert excinfo.value.kind == kind


def test_non_json_success_response_is_invalid():
    def handler(request):
        return httpx.Response(
            200,
            request=request,
            content=b"not-json",
            headers={"content-type": "application/json"},
        )

    with pytest.raises(ProviderCallError) as excinfo:
        asyncio.run(_complete(handler))
    assert excinfo.value.kind == "INVALID_RESPONSE"


def test_stream_chat_parses_reasoning_content_and_usage():
    payloads = [
        {"choices": [{"delta": {"reasoning_content": "plan"}, "finish_reason": None}]},
        {"choices": [{"delta": {"content": "hi"}, "finish_reason": None}]},
        {
            "choices": [{"delta": {}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 1, "completion_tokens": 2, "total_tokens": 3},
        },
    ]
    chunks = asyncio.run(_stream(_sse_handler(payloads)))
    assert [c.thinking for c in chunks if c.thinking] == ["plan"]
    assert "".join(c.content for c in chunks) == "hi"
    assert chunks[-1].finish_reason == "stop"
    assert chunks[-1].usage is not None
    assert chunks[-1].usage.total_tokens == 3


def test_stream_requires_finish_reason():
    payloads = [{"choices": [{"delta": {"content": "hi"}, "finish_reason": None}]}]
    with pytest.raises(ProviderCallError) as excinfo:
        asyncio.run(_stream(_sse_handler(payloads)))
    assert excinfo.value.kind == "STREAM_INCOMPLETE"


def test_stream_maps_error_event_malformed_line_and_http_error():
    with pytest.raises(ProviderCallError) as excinfo:
        asyncio.run(_stream(_sse_handler([{"error": {"code": "content_filter"}}])))
    assert excinfo.value.kind == "CONTENT_REJECTED"

    def bad_handler(request):
        return httpx.Response(
            200,
            request=request,
            headers={"content-type": "text/event-stream"},
            stream=ChunkStream([b"data: {bad}\n\n", b"data: [DONE]\n\n"]),
        )

    with pytest.raises(ProviderCallError) as excinfo:
        asyncio.run(_stream(bad_handler))
    assert excinfo.value.kind == "INVALID_RESPONSE"

    def unauthorized(request):
        return httpx.Response(
            401, request=request, json={"error": {"message": "SECRET-LEAK"}}
        )

    with pytest.raises(ProviderCallError) as excinfo:
        asyncio.run(_stream(unauthorized))
    assert excinfo.value.kind == "UNAUTHORIZED"
    assert "SECRET-LEAK" not in str(excinfo.value)


async def _embed(handler, texts=("a", "b"), dimension: int | None = 2):
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        return await embed_texts(
            HttpTransport(client), _target(dimension=dimension), list(texts)
        )


def test_embed_texts_reorders_by_index_and_validates_dimensions():
    seen = {}

    def handler(request):
        seen["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            request=request,
            json={
                "data": [
                    {"index": 1, "embedding": [0.2, 0.3]},
                    {"index": 0, "embedding": [0.1, 0.2]},
                ],
                "usage": {"prompt_tokens": 2, "total_tokens": 2},
            },
        )

    result = asyncio.run(_embed(handler))
    assert result.embeddings == [[0.1, 0.2], [0.2, 0.3]]
    assert result.candidate_id == "c1"
    assert result.model == "m1"
    assert result.usage.total_tokens == 2
    body = seen["body"]
    assert body["input"] == ["a", "b"]
    assert body["dimensions"] == 2
    assert body["encoding_format"] == "float"


@pytest.mark.parametrize(
    "response_body",
    [
        {"data": [{"index": 0, "embedding": [0.1, 0.2]}]},
        {
            "data": [
                {"index": 0, "embedding": [0.1]},
                {"index": 1, "embedding": [0.2, 0.3]},
            ]
        },
        {
            "data": [
                {"index": 0, "embedding": [0.1, 0.2]},
                {"index": 5, "embedding": [0.2, 0.3]},
            ]
        },
        {
            "data": [
                {"index": 0, "embedding": [0.1, 0.2]},
                {"index": 1, "embedding": [0.2, "x"]},
            ]
        },
        {"data": "nope"},
        {},
    ],
)
def test_embed_texts_rejects_invalid_responses(response_body):
    def handler(request):
        return httpx.Response(200, request=request, json=response_body)

    with pytest.raises(ProviderCallError) as excinfo:
        asyncio.run(_embed(handler))
    assert excinfo.value.kind == "INVALID_RESPONSE"


async def _rerank(handler, *, docs=("a", "b", "c"), top_n=2):
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        return await rerank_texts(
            HttpTransport(client),
            _target(),
            "query",
            list(docs),
            top_n=top_n,
        )


def test_rerank_sorts_dedupes_and_truncates():
    seen = {}

    def handler(request):
        seen["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            request=request,
            json={
                "output": {
                    "results": [
                        {"index": 2, "relevance_score": 0.9},
                        {"index": 0, "relevance_score": 0.5},
                        {"index": 0, "relevance_score": 0.7},
                    ]
                }
            },
        )

    result = asyncio.run(_rerank(handler, top_n=2))
    assert [(hit.index, hit.score) for hit in result.results] == [
        (2, 0.9),
        (0, 0.7),
    ]
    body = seen["body"]
    assert body["model"] == "m1"
    assert body["input"] == {"query": "query", "documents": ["a", "b", "c"]}
    assert body["parameters"] == {"top_n": 2, "return_documents": False}


def test_rerank_zero_top_n_means_all_documents():
    seen = {}

    def handler(request):
        seen["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            request=request,
            json={
                "output": {
                    "results": [
                        {"index": 1, "relevance_score": 0.3},
                        {"index": 0, "relevance_score": 0.8},
                    ]
                }
            },
        )

    result = asyncio.run(_rerank(handler, top_n=0))
    assert seen["body"]["parameters"]["top_n"] == 3
    assert [hit.index for hit in result.results] == [0, 1]


@pytest.mark.parametrize(
    "response_body",
    [
        {"output": {"results": [{"index": 9, "relevance_score": 0.5}]}},
        {"output": {"results": [{"index": 0, "relevance_score": "high"}]}},
        {"output": {"results": "nope"}},
        {},
    ],
)
def test_rerank_rejects_invalid_responses(response_body):
    def handler(request):
        return httpx.Response(200, request=request, json=response_body)

    with pytest.raises(ProviderCallError) as excinfo:
        asyncio.run(_rerank(handler))
    assert excinfo.value.kind == "INVALID_RESPONSE"


def test_rate_limit_error_exposes_retry_after():
    def handler(request):
        return httpx.Response(
            429,
            request=request,
            headers={"Retry-After": "3"},
            json={"error": {"message": "SECRET-LEAK"}},
        )

    with pytest.raises(ProviderCallError) as excinfo:
        asyncio.run(_complete(handler))
    assert excinfo.value.kind == "RATE_LIMITED"
    assert excinfo.value.retry_after_ms == 3000
    assert "SECRET-LEAK" not in str(excinfo.value)


def test_retry_after_http_date_is_capped():
    retry_at = format_datetime(
        datetime.now(UTC) + timedelta(days=1), usegmt=True
    )

    def handler(request):
        return httpx.Response(
            503,
            request=request,
            headers={"Retry-After": retry_at},
            json={"error": {}},
        )

    with pytest.raises(ProviderCallError) as excinfo:
        asyncio.run(_complete(handler))
    assert excinfo.value.retry_after_ms == 3_600_000


def test_invalid_retry_after_is_ignored():
    def handler(request):
        return httpx.Response(
            503,
            request=request,
            headers={"Retry-After": "soon"},
            json={"error": {}},
        )

    with pytest.raises(ProviderCallError) as excinfo:
        asyncio.run(_complete(handler))
    assert excinfo.value.retry_after_ms is None


def test_usage_preserves_raw_payload():
    body = chat_body(
        "ok",
        usage={
            "prompt_tokens": 3,
            "completion_tokens": 2,
            "total_tokens": 5,
            "prompt_tokens_details": {"cached_tokens": 1},
        },
    )

    def handler(request):
        return httpx.Response(200, request=request, json=body)

    result = asyncio.run(_complete(handler))
    assert result.usage.raw is not None
    assert result.usage.raw["prompt_tokens_details"] == {"cached_tokens": 1}
