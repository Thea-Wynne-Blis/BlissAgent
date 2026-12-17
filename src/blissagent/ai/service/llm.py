"""LLM 服务：档位路由、首包探测、候选降级、三态熔断与配额记账。"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass, field

from blissagent.ai.clients.chat import complete_chat, stream_chat
from blissagent.ai.clients.transport import HttpTransport
from blissagent.ai.errors import (
    AIConfigError,
    ModelCallFailed,
    ProviderCallError,
    ProviderErrorKind,
)
from blissagent.ai.schema import (
    ChatChunk,
    ChatRequest,
    ChatResult,
    Principal,
    TierName,
    Usage,
)
from blissagent.ai.selector import ModelSelector, RouteTarget
from blissagent.ai.service.failover import CandidateController, CandidateFailover
from blissagent.ai.tokens import estimate_messages_tokens, estimate_text_tokens

_ROLES = frozenset({"system", "user", "assistant"})


@dataclass
class StreamMeta:
    """流式调用完成后回填：由哪个候选提供、用量与结束原因。"""

    candidate_id: str = ""
    provider: str = ""
    model: str = ""
    finish_reason: str | None = None
    usage: Usage = field(default_factory=Usage)


@dataclass(slots=True)
class _StreamCollector:
    """汇总已转发增量，供流结束后回填元数据与记账。"""

    usage: Usage | None = None
    finish_reason: str | None = None
    content_parts: list[str] = field(default_factory=list)
    thinking_parts: list[str] = field(default_factory=list)

    def add(self, chunk: ChatChunk) -> None:
        if chunk.usage is not None:
            self.usage = chunk.usage
        if chunk.finish_reason:
            self.finish_reason = chunk.finish_reason
        if chunk.content:
            self.content_parts.append(chunk.content)
        if chunk.thinking:
            self.thinking_parts.append(chunk.thinking)

    @property
    def content(self) -> str:
        return "".join(self.content_parts)

    @property
    def thinking(self) -> str:
        return "".join(self.thinking_parts)


class LLMService:
    def __init__(
        self,
        selector: ModelSelector,
        transport: HttpTransport,
        controller: CandidateController,
        failover: CandidateFailover,
    ) -> None:
        self._selector = selector
        self._transport = transport
        self._controller = controller
        self._failover = failover

    async def chat(
        self,
        request: ChatRequest,
        *,
        principal: Principal,
        tier: TierName | None = None,
        thinking: bool = False,
        preferred_model_id: str | None = None,
    ) -> ChatResult:
        self._validate(request)
        self._controller.check_quota(principal)  # 先检查配额：超限不触达上游
        targets = self._selector.chat_targets(
            tier=tier,
            thinking=thinking,
            preferred_model_id=preferred_model_id,
        )
        if not targets:
            raise ModelCallFailed()
        return await self._failover.run(
            targets,
            principal=principal,
            health_key=self._health_key,
            call=lambda target, timeout_ms: complete_chat(
                self._transport, target, request, timeout_ms=timeout_ms
            ),
            usage_of=lambda result: self._effective_usage(
                result.usage, request, result.content, result.thinking
            ),
            estimate_tokens=lambda: estimate_messages_tokens(request.messages),
        )

    async def stream_chat(
        self,
        request: ChatRequest,
        *,
        principal: Principal,
        tier: TierName | None = None,
        thinking: bool = False,
        preferred_model_id: str | None = None,
        meta: StreamMeta | None = None,
    ) -> AsyncIterator[ChatChunk]:
        self._validate(request)
        self._controller.check_quota(principal)
        targets = self._selector.chat_targets(
            tier=tier,
            thinking=thinking,
            preferred_model_id=preferred_model_id,
        )
        if not targets:
            raise ModelCallFailed()
        controller = self._controller
        last_error: ProviderCallError | None = None
        scope = controller.start()  # 首包确认前的重试与切换共享同一个总时限
        for target in targets:  # 只有首包确认前才允许重试或换候选
            if not controller.has_budget(scope):
                break
            key = self._health_key(target)
            if not controller.admit(key):
                continue
            attempt = 0
            while True:
                attempt += 1
                if not controller.has_budget(scope):
                    controller.release_probe(key)
                    break
                timeout_ms = controller.timeout_ms(target, scope)
                generator = stream_chat(
                    self._transport, target, request, timeout_ms=timeout_ms
                )
                committed = False
                try:
                    buffered = await self._read_first_payload(
                        generator, target, timeout_ms
                    )  # 等首个非空 content/thinking，超时或空流可安全重试/降级
                    committed = True  # 之后已向调用方输出，断流不再重放或换候选
                    if meta is not None:
                        meta.candidate_id = target.candidate.id
                        meta.provider = target.provider_name
                        meta.model = target.candidate.model
                    collector = _StreamCollector()
                    for chunk in buffered:
                        yield chunk
                        collector.add(chunk)
                    async for chunk in generator:
                        yield chunk
                        collector.add(chunk)
                    effective = self._effective_usage(
                        collector.usage or Usage(),
                        request,
                        collector.content,
                        collector.thinking,
                    )
                    if meta is not None:
                        meta.finish_reason = collector.finish_reason
                        meta.usage = effective
                    tokens = effective.billable_tokens or estimate_messages_tokens(
                        request.messages
                    )
                    controller.record_success(
                        health_key=key, principal=principal, tokens=tokens
                    )
                    return
                except ProviderCallError as exc:
                    last_error = exc
                    if committed:  # 已提交后失败只能整体失败，不能重放或换候选
                        controller.record_failure(key, exc)
                        raise ModelCallFailed() from exc
                    if await controller.should_retry(
                        scope, attempt=attempt, error=exc, health_key=key
                    ):
                        continue
                    controller.record_failure(key, exc)
                    break
                except asyncio.CancelledError:
                    controller.release_probe(key)
                    raise
                except GeneratorExit:
                    controller.release_probe(key)
                    raise
                finally:
                    await generator.aclose()
            if not controller.has_budget(scope):
                break
        raise ModelCallFailed() from last_error

    async def _read_first_payload(
        self,
        generator: AsyncIterator[ChatChunk],
        target: RouteTarget,
        timeout_ms: int | None = None,
    ) -> list[ChatChunk]:
        effective_timeout = target.timeout_ms if timeout_ms is None else timeout_ms
        timeout_seconds = max(effective_timeout / 1000.0, 0.001)
        buffered: list[ChatChunk] = []
        try:
            async with asyncio.timeout(timeout_seconds):  # 档位超时只约束首包，不限制整条流
                while True:
                    try:
                        chunk = await generator.__anext__()
                    except StopAsyncIteration as exc:
                        raise ProviderCallError(
                            ProviderErrorKind.NO_CONTENT,
                            provider=target.provider_name,
                            candidate_id=target.candidate.id,
                        ) from exc
                    buffered.append(chunk)
                    if chunk.content.strip() or chunk.thinking.strip():  # 首个有效输出也可以是思考内容
                        return buffered
        except TimeoutError as exc:
            raise ProviderCallError(
                ProviderErrorKind.TIMEOUT,
                provider=target.provider_name,
                candidate_id=target.candidate.id,
            ) from exc

    @staticmethod
    def _health_key(target: RouteTarget) -> str:
        return f"chat:{target.candidate.id}"

    @staticmethod
    def _validate(request: ChatRequest) -> None:
        if not request.messages:
            raise AIConfigError("Chat 请求消息不能为空")
        for message in request.messages:
            if message.role not in _ROLES:
                raise AIConfigError(f"不支持的 Chat 消息角色: {message.role}")
            if not isinstance(message.content, str):
                raise AIConfigError("Chat 消息内容必须是字符串")
        if request.max_tokens is not None and request.max_tokens <= 0:
            raise AIConfigError("max_tokens 必须大于 0")
        if request.temperature is not None and not 0 <= request.temperature <= 2:
            raise AIConfigError("temperature 必须在 0 到 2 之间")
        if request.top_p is not None and not 0 <= request.top_p <= 1:
            raise AIConfigError("top_p 必须在 0 到 1 之间")

    @staticmethod
    def _effective_usage(
        usage: Usage,
        request: ChatRequest,
        content: str,
        thinking: str,
    ) -> Usage:
        if usage.billable_tokens > 0:
            return usage
        prompt = estimate_messages_tokens(request.messages)
        completion = estimate_text_tokens(content) + estimate_text_tokens(thinking)
        return Usage(
            prompt_tokens=prompt,
            completion_tokens=completion,
            total_tokens=prompt + completion,
        )
