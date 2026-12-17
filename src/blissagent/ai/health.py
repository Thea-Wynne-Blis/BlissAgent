"""模型候选健康状态：进程内三态熔断器（CLOSED / OPEN / HALF_OPEN）。"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum


class CircuitState(StrEnum):
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


@dataclass(slots=True)
class _Breaker:
    state: CircuitState = CircuitState.CLOSED
    failures: int = 0
    opened_at: float = 0.0
    probe_in_flight: bool = False


class ModelHealthStore:
    """按候选维护熔断状态；半开状态只允许单个探测请求。"""

    def __init__(
        self,
        *,
        failure_threshold: int = 2,
        open_duration_ms: int = 30_000,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._failure_threshold = max(1, failure_threshold)
        self._open_seconds = max(0.001, open_duration_ms / 1000.0)
        self._clock = clock
        self._breakers: dict[str, _Breaker] = {}
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        with self._lock:
            breaker = self._breakers.setdefault(key, _Breaker())
            now = self._clock()
            if breaker.state is CircuitState.OPEN:
                if now - breaker.opened_at >= self._open_seconds:
                    breaker.state = CircuitState.HALF_OPEN
                    breaker.failures = 0
                    breaker.probe_in_flight = True
                    return True
                return False
            if breaker.state is CircuitState.HALF_OPEN:
                if breaker.probe_in_flight:  # 半开期间并发的第二个请求直接跳过该候选
                    return False
                breaker.probe_in_flight = True
                return True
            return True

    def record_success(self, key: str) -> None:
        with self._lock:
            breaker = self._breakers.setdefault(key, _Breaker())
            breaker.state = CircuitState.CLOSED
            breaker.failures = 0
            breaker.opened_at = 0.0
            breaker.probe_in_flight = False

    def record_failure(self, key: str) -> None:
        with self._lock:
            breaker = self._breakers.setdefault(key, _Breaker())
            if breaker.state is CircuitState.HALF_OPEN:  # 半开探测失败立即重新 OPEN
                self._open(breaker)
                return
            breaker.failures += 1
            if breaker.failures >= self._failure_threshold:
                self._open(breaker)

    def release_probe(self, key: str) -> None:
        """内容被上游拒绝时不计入健康失败，仅释放半开探测名额。"""
        with self._lock:
            breaker = self._breakers.get(key)
            if breaker is not None and breaker.state is CircuitState.HALF_OPEN:
                breaker.probe_in_flight = False

    def state(self, key: str) -> CircuitState:
        with self._lock:
            breaker = self._breakers.get(key)
            return breaker.state if breaker is not None else CircuitState.CLOSED

    def _open(self, breaker: _Breaker) -> None:
        breaker.state = CircuitState.OPEN
        breaker.opened_at = self._clock()
        breaker.probe_in_flight = False
