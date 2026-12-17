"""候选模型降级：同候选有界重试、候选降级、熔断与成功记账。"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import TypeVar

from blissagent.ai.errors import (
    RETRYABLE_ERROR_KINDS,
    ModelCallFailed,
    ProviderCallError,
    ProviderErrorKind,
)
from blissagent.ai.health import ModelHealthStore
from blissagent.ai.quota import QuotaManager
from blissagent.ai.schema import Principal, Usage
from blissagent.ai.selector import RouteTarget
from blissagent.ai.service.retry import RetryPolicy

T = TypeVar("T")


def on_candidate_failure(
    health: ModelHealthStore, key: str, error: ProviderCallError
) -> None:
    """内容安全拦截不是节点故障，只释放半开探测名额；其余失败计入熔断。"""
    if error.kind == ProviderErrorKind.CONTENT_REJECTED:
        health.release_probe(key)
    else:
        health.record_failure(key)


class CandidateFailover:
    """在有序候选上执行调用；单候选内先做有界重试，重试耗尽才降级。"""

    def __init__(
        self,
        health: ModelHealthStore,
        quota: QuotaManager,
        retry: RetryPolicy,
    ) -> None:
        self._health = health
        self._quota = quota
        self._retry = retry

    async def run(
        self,
        targets: list[RouteTarget],
        *,
        principal: Principal,
        health_key: Callable[[RouteTarget], str],
        call: Callable[[RouteTarget, int], Awaitable[T]],
        usage_of: Callable[[T], Usage],
        estimate_tokens: Callable[[], int],
    ) -> T:
        last_error: ProviderCallError | None = None
        scope = self._retry.start()  # 所有候选与重试共享同一个总时限
        for target in targets:  # 按调用方给定顺序尝试；重试耗尽才换候选
            if scope.expired():
                break
            key = health_key(target)
            if not self._health.allow(key):  # OPEN 跳过；HALF_OPEN 只放行一个探测
                continue
            attempt = 0
            while True:
                attempt += 1
                remaining = scope.remaining_ms()
                if remaining is not None and remaining <= 0:
                    self._health.release_probe(key)  # 尚未发起调用，不记故障
                    break
                timeout_ms = target.timeout_ms
                if remaining is not None:
                    timeout_ms = min(timeout_ms, max(remaining, 1))
                try:
                    result = await call(target, timeout_ms)
                except ProviderCallError as error:
                    last_error = error
                    if (
                        error.kind in RETRYABLE_ERROR_KINDS
                        and attempt < self._retry.max_attempts
                    ):
                        delay = self._retry.delay_seconds(
                            attempt, error.retry_after_ms
                        )
                        if not scope.expired() and scope.can_wait(delay):
                            try:
                                await self._retry.sleep(delay)
                            except asyncio.CancelledError:
                                self._health.release_probe(key)
                                raise
                            continue
                    # 不可重试 / 重试耗尽 / 剩余时间不足：候选最终失败只记一次
                    on_candidate_failure(self._health, key, error)
                    break
                except asyncio.CancelledError:
                    self._health.release_probe(key)  # 取消不计入熔断
                    raise
                self._health.record_success(key)
                tokens = usage_of(result).billable_tokens
                if tokens <= 0:
                    tokens = estimate_tokens()
                self._quota.record_usage(principal, tokens)
                return result
            if scope.expired():
                break
        raise ModelCallFailed() from last_error
