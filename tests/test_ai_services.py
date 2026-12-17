from __future__ import annotations

import json

import httpx
import pytest

from blissagent.ai.config import (
    AISettings,
    ChatConfig,
    EmbeddingConfig,
    ModelCandidate,
    RerankConfig,
    RetryConfig,
    SelectionConfig,
    TierConfig,
)
from blissagent.ai.errors import AIConfigError, ModelCallFailed, ModelQuotaExceeded
from blissagent.ai.health import CircuitState
from blissagent.ai.schema import ChatMessage, ChatRequest
from blissagent.ai.service.llm import StreamMeta
from blissagent.ai.service.retry import RetryPolicy
from tests.ai_support import (
    PRINCIPAL,
    ChunkStream,
    chat_body,
    default_chat,
    make_settings,
    quota_config,
    run_with_services,
    sse_bytes,
)


def _request() -> ChatRequest:
    return ChatRequest(messages=(ChatMessage(role="user", content="hi"),))


def _sse_response(request, payloads, *, delay: float = 0.0) -> httpx.Response:
    return httpx.Response(
        200,
        request=request,
        headers={"content-type": "text/event-stream"},
        stream=ChunkStream(sse_bytes(*payloads), delay_before_first=delay),
    )


def _fast_chat(timeout_ms: int) -> ChatConfig:
    base = default_chat()
    tiers = dict(base.tiers)
    tiers["fast"] = TierConfig(candidates=["c1", "c2"], timeout_ms=timeout_ms)
    return ChatConfig(
        candidates=base.candidates,
        tiers=tiers,
        default_tier="fast",
        deep_thinking_tier="deep",
    )


def test_chat_falls_back_to_second_candidate_and_opens_circuit():
    settings = make_settings(
        selection=SelectionConfig(failure_threshold=1, open_duration_ms=30_000)
    )
    hosts: list[str] = []

    def handler(request):
        hosts.append(request.url.host)
        if request.url.host == "p1.test":
            return httpx.Response(
                500, request=request, json={"error": {"message": "SECRET-LEAK"}}
            )
        return httpx.Response(200, request=request, json=chat_body("fallback"))

    async def operation(services):
        result = await services.llm.chat(_request(), principal=PRINCIPAL)
        return result, services.health.state("chat:c1")

    result, state = run_with_services(settings, handler, operation)
    assert result.content == "fallback"
    assert result.candidate_id == "c2"
    assert result.provider == "p2"
    assert state == CircuitState.OPEN
    assert hosts == ["p1.test", "p2.test"]


def test_chat_blank_content_falls_back():
    settings = make_settings()

    def handler(request):
        if request.url.host == "p1.test":
            return httpx.Response(200, request=request, json=chat_body("   "))
        return httpx.Response(200, request=request, json=chat_body("good"))

    result = run_with_services(
        settings,
        handler,
        lambda services: services.llm.chat(_request(), principal=PRINCIPAL),
    )
    assert result.content == "good"
    assert result.candidate_id == "c2"


def test_chat_all_candidates_fail_with_generic_503():
    settings = make_settings()
    hosts: list[str] = []

    def handler(request):
        hosts.append(request.url.host)
        return httpx.Response(
            502, request=request, json={"error": {"message": "SECRET-LEAK"}}
        )

    with pytest.raises(ModelCallFailed) as excinfo:
        run_with_services(
            settings,
            handler,
            lambda services: services.llm.chat(_request(), principal=PRINCIPAL),
        )
    error = excinfo.value
    assert error.status_code == 503
    assert error.code == "C0503"
    assert str(error) == "大模型调用失败，请稍后再试"
    assert "SECRET-LEAK" not in str(error)
    assert hosts == ["p1.test", "p2.test"]


def test_chat_validates_request_before_upstream():
    settings = make_settings()
    hosts: list[str] = []

    def handler(request):
        hosts.append(request.url.host)
        return httpx.Response(200, request=request, json=chat_body("ok"))

    with pytest.raises(AIConfigError, match="Chat 请求消息不能为空"):
        run_with_services(
            settings,
            handler,
            lambda services: services.llm.chat(
                ChatRequest(messages=()), principal=PRINCIPAL
            ),
        )
    assert hosts == []


def test_stream_first_packet_timeout_falls_back_and_fills_meta():
    settings = make_settings(
        chat=_fast_chat(timeout_ms=80),
        selection=SelectionConfig(failure_threshold=1, open_duration_ms=30_000),
    )
    hosts: list[str] = []
    slow = [{"choices": [{"delta": {"content": "late"}, "finish_reason": "stop"}]}]
    fast = [{"choices": [{"delta": {"content": "fast"}, "finish_reason": "stop"}]}]

    def handler(request):
        hosts.append(request.url.host)
        if request.url.host == "p1.test":
            return _sse_response(request, slow, delay=0.5)
        return _sse_response(request, fast)

    async def operation(services):
        meta = StreamMeta()
        chunks = []
        async for chunk in services.llm.stream_chat(
            _request(), principal=PRINCIPAL, meta=meta
        ):
            chunks.append(chunk)
        return chunks, meta, services.health.state("chat:c1")

    chunks, meta, state = run_with_services(settings, handler, operation)
    assert "".join(chunk.content for chunk in chunks) == "fast"
    assert meta.candidate_id == "c2"
    assert meta.provider == "p2"
    assert meta.finish_reason == "stop"
    assert state == CircuitState.OPEN
    assert hosts == ["p1.test", "p2.test"]


def test_stream_success_fills_meta_and_usage():
    settings = make_settings()
    payloads = [
        {"choices": [{"delta": {"reasoning_content": "think"}, "finish_reason": None}]},
        {
            "choices": [{"delta": {"content": "hi"}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 2, "completion_tokens": 3, "total_tokens": 5},
        },
    ]

    def handler(request):
        return _sse_response(request, payloads)

    async def operation(services):
        meta = StreamMeta()
        chunks = []
        async for chunk in services.llm.stream_chat(
            _request(), principal=PRINCIPAL, meta=meta
        ):
            chunks.append(chunk)
        return chunks, meta

    chunks, meta = run_with_services(settings, handler, operation)
    assert "".join(chunk.content for chunk in chunks) == "hi"
    assert "".join(chunk.thinking for chunk in chunks) == "think"
    assert meta.candidate_id == "c1"
    assert meta.finish_reason == "stop"
    assert meta.usage.total_tokens == 5


def test_stream_failure_after_commit_does_not_fall_back():
    settings = make_settings()
    hosts: list[str] = []
    collected: list[str] = []
    bad_chunks = [
        b'data: {"choices":[{"delta":{"content":"part"},"finish_reason":null}]}\n\n',
        b"data: {bad}\n\n",
    ]

    def handler(request):
        hosts.append(request.url.host)
        if request.url.host == "p1.test":
            return httpx.Response(
                200,
                request=request,
                headers={"content-type": "text/event-stream"},
                stream=ChunkStream(bad_chunks),
            )
        return _sse_response(
            request,
            [{"choices": [{"delta": {"content": "fallback"}, "finish_reason": "stop"}]}],
        )

    async def operation(services):
        async for chunk in services.llm.stream_chat(
            _request(), principal=PRINCIPAL
        ):
            collected.append(chunk.content)

    with pytest.raises(ModelCallFailed):
        run_with_services(settings, handler, operation)
    assert "".join(collected) == "part"
    assert hosts == ["p1.test"]


def test_open_circuit_skips_candidate():
    settings = make_settings(
        selection=SelectionConfig(failure_threshold=1, open_duration_ms=30_000)
    )
    hosts: list[str] = []

    def handler(request):
        hosts.append(request.url.host)
        return httpx.Response(200, request=request, json=chat_body("ok"))

    async def operation(services):
        services.health.record_failure("chat:c1")
        return await services.llm.chat(_request(), principal=PRINCIPAL)

    result = run_with_services(settings, handler, operation)
    assert result.candidate_id == "c2"
    assert hosts == ["p2.test"]


def test_content_rejected_does_not_open_circuit():
    settings = make_settings(
        selection=SelectionConfig(failure_threshold=1, open_duration_ms=30_000)
    )

    def handler(request):
        if request.url.host == "p1.test":
            return httpx.Response(
                400,
                request=request,
                json={"error": {"code": "data_inspection_failed"}},
            )
        return httpx.Response(200, request=request, json=chat_body("ok"))

    async def operation(services):
        result = await services.llm.chat(_request(), principal=PRINCIPAL)
        return result, services.health.state("chat:c1")

    result, state = run_with_services(settings, handler, operation)
    assert result.candidate_id == "c2"
    assert state == CircuitState.CLOSED


def test_quota_blocks_second_chat_before_upstream():
    settings = make_settings(quota=quota_config(user_requests_per_minute=1))
    hosts: list[str] = []

    def handler(request):
        hosts.append(request.url.host)
        return httpx.Response(200, request=request, json=chat_body("ok"))

    async def operation(services):
        first = await services.llm.chat(_request(), principal=PRINCIPAL)
        with pytest.raises(ModelQuotaExceeded) as excinfo:
            await services.llm.chat(_request(), principal=PRINCIPAL)
        return first, excinfo.value

    first, error = run_with_services(settings, handler, operation)
    assert first.content == "ok"
    assert error.status_code == 429
    assert error.code == "A0429"
    assert "模型调用过于频繁" in str(error)
    assert len(hosts) == 1


def test_empty_ai_config_fails_without_upstream():
    settings = AISettings()
    hosts: list[str] = []

    def handler(request):
        hosts.append(request.url.host)
        return httpx.Response(200, request=request, json=chat_body("ok"))

    with pytest.raises(ModelCallFailed):
        run_with_services(
            settings,
            handler,
            lambda services: services.llm.chat(_request(), principal=PRINCIPAL),
        )
    assert hosts == []


def test_embedding_batches_and_returns_in_order():
    settings = make_settings(
        embedding=EmbeddingConfig(
            default_model="e1",
            candidates=[
                ModelCandidate(id="e1", provider="p1", model="emb1", dimension=2)
            ],
            max_batch_size=2,
        )
    )
    batches: list[list[str]] = []

    def handler(request):
        assert request.url.path.endswith("/embeddings")
        body = json.loads(request.content)
        batches.append(body["input"])
        return httpx.Response(
            200,
            request=request,
            json={
                "data": [
                    {"index": index, "embedding": [float(index), float(len(text))]}
                    for index, text in enumerate(body["input"])
                ],
                "usage": {"total_tokens": len(body["input"])},
            },
        )

    embeddings = run_with_services(
        settings,
        handler,
        lambda services: services.embedding.embed(
            ["a", "bb", "ccc"], principal=PRINCIPAL
        ),
    )
    assert batches == [["a", "bb"], ["ccc"]]
    assert embeddings == [[0.0, 1.0], [1.0, 2.0], [0.0, 3.0]]


def test_embedding_falls_back_to_second_candidate():
    settings = make_settings(
        embedding=EmbeddingConfig(
            default_model="e1",
            candidates=[
                ModelCandidate(id="e1", provider="p1", model="emb1", dimension=2),
                ModelCandidate(id="e2", provider="p2", model="emb2", dimension=2),
            ],
        ),
        selection=SelectionConfig(failure_threshold=1, open_duration_ms=30_000),
    )
    hosts: list[str] = []

    def handler(request):
        hosts.append(request.url.host)
        if request.url.host == "p1.test":
            return httpx.Response(
                500, request=request, json={"error": {"message": "SECRET-LEAK"}}
            )
        return httpx.Response(
            200,
            request=request,
            json={
                "data": [{"index": 0, "embedding": [1.0, 2.0]}],
                "usage": {"total_tokens": 1},
            },
        )

    async def operation(services):
        vectors = await services.embedding.embed(["a"], principal=PRINCIPAL)
        return vectors, services.health.state("embedding:e1")

    vectors, state = run_with_services(settings, handler, operation)
    assert vectors == [[1.0, 2.0]]
    assert state == CircuitState.OPEN
    assert hosts == ["p1.test", "p2.test"]


def test_embedding_unknown_preferred_raises_config_error():
    settings = make_settings(
        embedding=EmbeddingConfig(
            default_model="e1",
            candidates=[
                ModelCandidate(id="e1", provider="p1", model="emb1", dimension=2)
            ],
        )
    )

    def handler(request):
        raise AssertionError("不应调用上游")

    with pytest.raises(AIConfigError, match="Embedding 模型不可用: missing"):
        run_with_services(
            settings,
            handler,
            lambda services: services.embedding.embed(
                ["a"], principal=PRINCIPAL, preferred_model_id="missing"
            ),
        )


def test_rerank_returns_top_n_and_empty_documents_short_circuit():
    settings = make_settings(
        rerank=RerankConfig(
            default_model="r1",
            candidates=[
                ModelCandidate(id="r1", provider="p1", model="rr1")
            ],
        )
    )
    calls: list[bytes] = []

    def handler(request):
        calls.append(request.content)
        return httpx.Response(
            200,
            request=request,
            json={
                "output": {
                    "results": [
                        {"index": 1, "relevance_score": 0.4},
                        {"index": 0, "relevance_score": 0.9},
                    ]
                }
            },
        )

    async def operation(services):
        result = await services.rerank.rerank(
            "q", ["doc0", "doc1"], principal=PRINCIPAL, top_n=1
        )
        empty = await services.rerank.rerank("q", [], principal=PRINCIPAL)
        return result, empty

    result, empty = run_with_services(settings, handler, operation)
    assert [(hit.index, hit.score) for hit in result.results] == [(0, 0.9)]
    assert result.candidate_id == "r1"
    assert empty.results == []
    assert empty.candidate_id == ""
    assert len(calls) == 1


def test_embedding_empty_input_returns_empty_without_call():
    settings = make_settings(
        embedding=EmbeddingConfig(
            default_model="e1",
            candidates=[
                ModelCandidate(id="e1", provider="p1", model="emb1", dimension=2)
            ],
        )
    )

    def handler(request):
        raise AssertionError("不应调用上游")

    embeddings = run_with_services(
        settings,
        handler,
        lambda services: services.embedding.embed([], principal=PRINCIPAL),
    )
    assert embeddings == []


def test_stream_content_rejected_after_commit_does_not_open_circuit():
    settings = make_settings(
        selection=SelectionConfig(failure_threshold=1, open_duration_ms=30_000)
    )
    payloads = [
        b'data: {"choices":[{"delta":{"content":"part"},"finish_reason":null}]}\n\n',
        b'data: {"error":{"code":"content_filter"}}\n\n',
    ]

    def handler(request):
        return httpx.Response(
            200,
            request=request,
            headers={"content-type": "text/event-stream"},
            stream=ChunkStream(payloads),
        )

    async def operation(services):
        with pytest.raises(ModelCallFailed):
            async for _ in services.llm.stream_chat(_request(), principal=PRINCIPAL):
                pass
        return services.health.state("chat:c1")

    assert run_with_services(settings, handler, operation) == CircuitState.CLOSED


def _retry_settings(
    *,
    max_attempts: int = 2,
    total_timeout_ms: int = 0,
    base_delay_ms: int = 0,
    max_delay_ms: int = 0,
):
    return make_settings(
        retry=RetryConfig(
            max_attempts_per_candidate=max_attempts,
            base_delay_ms=base_delay_ms,
            max_delay_ms=max_delay_ms,
            total_timeout_ms=total_timeout_ms,
        )
    )


def test_chat_retries_same_candidate_then_succeeds():
    settings = _retry_settings()
    hosts: list[str] = []

    def handler(request):
        hosts.append(request.url.host)
        if hosts.count("p1.test") == 1:
            return httpx.Response(
                500, request=request, json={"error": {"message": "boom"}}
            )
        return httpx.Response(200, request=request, json=chat_body("recovered"))

    result = run_with_services(
        settings, handler, lambda services: services.llm.chat(
            _request(), principal=PRINCIPAL
        )
    )
    assert result.content == "recovered"
    assert hosts == ["p1.test", "p1.test"]


def test_chat_retry_exhausted_then_falls_back():
    settings = _retry_settings()
    hosts: list[str] = []

    def handler(request):
        hosts.append(request.url.host)
        if request.url.host == "p1.test":
            return httpx.Response(503, request=request, json={"error": {}})
        return httpx.Response(200, request=request, json=chat_body("fallback"))

    result = run_with_services(
        settings, handler, lambda services: services.llm.chat(
            _request(), principal=PRINCIPAL
        )
    )
    assert result.content == "fallback"
    assert hosts == ["p1.test", "p1.test", "p2.test"]


def test_chat_does_not_retry_unauthorized():
    settings = _retry_settings(max_attempts=3)
    hosts: list[str] = []

    def handler(request):
        hosts.append(request.url.host)
        if request.url.host == "p1.test":
            return httpx.Response(401, request=request, json={"error": {}})
        return httpx.Response(200, request=request, json=chat_body("other"))

    result = run_with_services(
        settings, handler, lambda services: services.llm.chat(
            _request(), principal=PRINCIPAL
        )
    )
    assert result.content == "other"
    assert hosts == ["p1.test", "p2.test"]


def test_chat_retry_honors_retry_after():
    settings = _retry_settings(
        max_attempts=2, base_delay_ms=100, max_delay_ms=5000
    )
    sleeps: list[float] = []
    hosts: list[str] = []

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    def handler(request):
        hosts.append(request.url.host)
        if len(hosts) == 1:
            return httpx.Response(
                429,
                request=request,
                headers={"Retry-After": "2"},
                json={"error": {}},
            )
        return httpx.Response(200, request=request, json=chat_body("after-wait"))

    policy = RetryPolicy(settings.retry, sleep=fake_sleep)
    result = run_with_services(
        settings,
        handler,
        lambda services: services.llm.chat(_request(), principal=PRINCIPAL),
        retry_policy=policy,
    )
    assert result.content == "after-wait"
    assert hosts == ["p1.test", "p1.test"]
    assert sleeps == [2.0]


def test_chat_total_timeout_stops_retries():
    settings = _retry_settings(max_attempts=3, total_timeout_ms=100)
    now = [100.0]
    hosts: list[str] = []

    async def unexpected_sleep(seconds: float) -> None:
        raise AssertionError("总时限已到，不应继续等待重试")

    def handler(request):
        hosts.append(request.url.host)
        now[0] += 1.0
        return httpx.Response(500, request=request, json={"error": {}})

    policy = RetryPolicy(
        settings.retry, clock=lambda: now[0], sleep=unexpected_sleep
    )
    with pytest.raises(ModelCallFailed):
        run_with_services(
            settings,
            handler,
            lambda services: services.llm.chat(_request(), principal=PRINCIPAL),
            retry_policy=policy,
        )
    assert hosts == ["p1.test"]


def test_stream_retries_same_candidate_before_first_packet():
    settings = _retry_settings()
    hosts: list[str] = []
    payloads = [
        {"choices": [{"delta": {"content": "he"}, "finish_reason": None}]},
        {"choices": [{"delta": {}, "finish_reason": "stop"}]},
    ]

    def handler(request):
        hosts.append(request.url.host)
        if hosts.count("p1.test") == 1:
            return httpx.Response(500, request=request, json={"error": {}})
        return _sse_response(request, payloads)

    async def operation(services):
        parts: list[str] = []
        async for chunk in services.llm.stream_chat(
            _request(), principal=PRINCIPAL
        ):
            parts.append(chunk.content)
        return "".join(parts)

    assert run_with_services(settings, handler, operation) == "he"
    assert hosts == ["p1.test", "p1.test"]


class _BrokenStream(httpx.AsyncByteStream):
    def __init__(self, request: httpx.Request, first: bytes) -> None:
        self._request = request
        self._first = first

    async def __aiter__(self):
        yield self._first
        raise httpx.ReadError("connection dropped", request=self._request)

    async def aclose(self) -> None:
        return None


def test_stream_does_not_retry_after_first_packet_commit():
    settings = _retry_settings(max_attempts=3)
    hosts: list[str] = []
    first = b'data: {"choices":[{"delta":{"content":"part"},"finish_reason":null}]}\n\n'

    def handler(request):
        hosts.append(request.url.host)
        return httpx.Response(
            200,
            request=request,
            headers={"content-type": "text/event-stream"},
            stream=_BrokenStream(request, first),
        )

    async def operation(services):
        with pytest.raises(ModelCallFailed):
            async for _ in services.llm.stream_chat(
                _request(), principal=PRINCIPAL
            ):
                pass
        return hosts

    assert run_with_services(settings, handler, operation) == ["p1.test"]
