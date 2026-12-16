"""登录失败节流：接口抽象 + 进程内实现（多实例部署时可替换为 Redis 实现）。"""

from __future__ import annotations

import threading
import time
from collections import defaultdict
from typing import Protocol


class LoginThrottle(Protocol):
    def is_locked(self, key: str) -> bool: ...

    def record_failure(self, key: str) -> None: ...

    def reset(self, key: str) -> None: ...


class InMemoryLoginThrottle:
    def __init__(self, *, max_failures: int, lockout_minutes: int) -> None:
        self._max_failures = max_failures
        self._window_seconds = lockout_minutes * 60
        self._failures: dict[str, list[float]] = defaultdict(list)
        self._locked_until: dict[str, float] = {}
        self._lock = threading.Lock()

    def is_locked(self, key: str) -> bool:
        now = time.monotonic()
        with self._lock:
            until = self._locked_until.get(key)
            if until is None:
                return False
            if until > now:
                return True
            self._locked_until.pop(key, None)
            self._failures.pop(key, None)
            return False

    def record_failure(self, key: str) -> None:
        now = time.monotonic()
        with self._lock:
            attempts = [
                stamp
                for stamp in self._failures.get(key, [])
                if now - stamp < self._window_seconds
            ]
            attempts.append(now)
            self._failures[key] = attempts
            if len(attempts) >= self._max_failures:
                self._locked_until[key] = now + self._window_seconds

    def reset(self, key: str) -> None:
        with self._lock:
            self._failures.pop(key, None)
            self._locked_until.pop(key, None)
