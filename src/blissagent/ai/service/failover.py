"""候选模型调用策略：统一的熔断、配额、重试总时限与候选降级。"""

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
from blissagent.ai.service.retry import RetryPolicy, RetryScope

T = TypeVar("T")


def on_candidate_failure(
    health: ModelHealthStore, key: str, error: ProviderCallError
) -> None:
    """内容安全拦截不是节点故障，只释放半开探测名额；其余失败计入熔断。"""
    if error.kind == ProviderErrorKind.CONTENT_REJECTED:
        health.release_probe(key)
    else:
        health.record_failure(key)


class CandidateController:
    """一次顶层模型调用的公共策略：准入、重试等待与成功/失败记账。"""

    def __init__(
        self,
        *,
        health: ModelHealthStore,
        quota: QuotaManager,
        retry: RetryPolicy,
    ) -> None:
        self._health = health
        self._quota = quota
        self._retry = retry

    def check_quota(self, principal: Principal) -> None:
        self._quota.check(principal)

    def start(self) -> RetryScope:
        return self._retry.start()

    def admit(self, health_key: str) -> bool:
        return self._health.allow(health_key)

    def release_probe(self, health_key: str) -> None:
        self._health.release_probe(health_key)

    def has_budget(self, scope: RetryScope) -> bool:
        remaining = scope.remaining_ms()
        return remaining is None or remaining > 0

    def timeout_ms(self, target: RouteTarget, scope: RetryScope) -> int:
        remaining = scope.remaining_ms()
        if remaining is None:
            return target.timeout_ms
        return min(target.timeout_ms, max(remaining, 1))

    async def should_retry(
        self,
        scope: RetryScope,
        *,
        attempt: int,
        error: ProviderCallError,
        health_key: str,
    ) -> bool:
        """同一候选是否还有重试机会；可等待时完成退避后再返回 True。"""
        if (
            error.kind not in RETRYABLE_ERROR_KINDS
            or attempt >= self._retry.max_attempts
        ):
            return False
        delay = self._retry.delay_seconds(attempt, error.retry_after_ms)
        if scope.expired() or not scope.can_wait(delay):
            return False
        try:
            await self._retry.sleep(delay)
        except asyncio.CancelledError:
            self._health.release_probe(health_key)
            raise
        return True

    def record_success(
        self, *, health_key: str, principal: Principal, tokens: int
    ) -> None:
        self._health.record_success(health_key)
        self._quota.record_usage(principal, tokens)

    def record_failure(self, health_key: str, error: ProviderCallError) -> None:
        on_candidate_failure(self._health, health_key, error)


class CandidateFailover:
    """在有序候选上执行调用；单候选内先做有界重试，重试耗尽才降级。"""

    def __init__(self, controller: CandidateController) -> None:
        self._controller = controller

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
        controller = self._controller
        last_error: ProviderCallError | None = None
        scope = controller.start()  # 所有候选与重试共享同一个总时限
        for target in targets:  # 按调用方给定顺序尝试；重试耗尽才换候选
            if not controller.has_budget(scope):
                break
            key = health_key(target)
            if not controller.admit(key):  # OPEN 跳过；HALF_OPEN 只放行一个探测
                continue
            attempt = 0
            while True:
                attempt += 1
                if not controller.has_budget(scope):
                    controller.release_probe(key)  # 尚未发起调用，不记故障
                    break
                timeout_ms = controller.timeout_ms(target, scope)
                try:
                    result = await call(target, timeout_ms)
                except ProviderCallError as error:
                    last_error = error
                    if await controller.should_retry(
                        scope, attempt=attempt, error=error, health_key=key
                    ):
                        continue
                    # 不可重试 / 重试耗尽 / 剩余时间不足：候选最终失败只记一次
                    controller.record_failure(key, error)
                    break
                except asyncio.CancelledError:
                    controller.release_probe(key)  # 取消不计入熔断
                    raise
                tokens = usage_of(result).billable_tokens
                if tokens <= 0:
                    tokens = estimate_tokens()
                controller.record_success(
                    health_key=key, principal=principal, tokens=tokens
                )
                return result
            if not controller.has_budget(scope):
                break
        raise ModelCallFailed() from last_error
