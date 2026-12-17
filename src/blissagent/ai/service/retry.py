"""模型调用的重试策略：Retry-After、带抖动的指数退避与单次调用总时限。"""

from __future__ import annotations

import asyncio
import random
import time
from collections.abc import Awaitable, Callable

from blissagent.ai.config import RetryConfig


class RetryScope:
    """一次顶层调用共享的截止时间；所有候选与重试都受它约束。"""

    def __init__(self, policy: "RetryPolicy", deadline: float | None) -> None:
        self._policy = policy
        self._deadline = deadline

    def remaining_ms(self) -> int | None:
        if self._deadline is None:
            return None
        return max(0, int((self._deadline - self._policy.clock()) * 1000))

    def expired(self) -> bool:
        remaining = self.remaining_ms()
        return remaining is not None and remaining <= 0

    def can_wait(self, delay_seconds: float) -> bool:
        if self._deadline is None:
            return True
        return self._policy.clock() + delay_seconds < self._deadline


class RetryPolicy:
    """有界重试策略；clock/uniform/sleep 可注入以便确定性测试。"""

    def __init__(
        self,
        config: RetryConfig,
        *,
        clock: Callable[[], float] = time.monotonic,
        uniform: Callable[[float, float], float] = random.uniform,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._config = config
        self.clock = clock
        self._uniform = uniform
        self.sleep = sleep

    @property
    def max_attempts(self) -> int:
        return self._config.max_attempts_per_candidate

    def start(self) -> RetryScope:
        if self._config.total_timeout_ms <= 0:  # 0 表示不设单次调用总时限
            return RetryScope(self, None)
        return RetryScope(
            self, self.clock() + self._config.total_timeout_ms / 1000.0
        )

    def delay_seconds(
        self, attempt: int, retry_after_ms: int | None = None
    ) -> float:
        """上游 Retry-After 优先；否则对第 attempt 次失败使用 equal jitter。"""
        if retry_after_ms is not None:
            return max(retry_after_ms, 0) / 1000.0
        backoff_ms = min(
            self._config.max_delay_ms,
            self._config.base_delay_ms * (2 ** max(attempt - 1, 0)),
        )
        half = backoff_ms / 2.0
        if half <= 0:
            return 0.0
        return (half + self._uniform(0.0, half)) / 1000.0
