"""模型调用配额：每用户/租户 RPM 滑动窗口与每日 Token 预算（进程内实现）。"""

from __future__ import annotations

import threading
import time
from collections import defaultdict, deque
from collections.abc import Callable
from datetime import date

from blissagent.ai.config import QuotaConfig
from blissagent.ai.errors import ModelQuotaExceeded
from blissagent.ai.schema import Principal


class QuotaManager:
    _SWEEP_INTERVAL = 60.0

    def __init__(
        self,
        config: QuotaConfig,
        *,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._config = config
        self._clock = clock
        self._lock = threading.Lock()
        self._user_requests: dict[str, deque[float]] = defaultdict(deque)
        self._tenant_requests: dict[str, deque[float]] = defaultdict(deque)
        self._user_tokens: dict[tuple[str, date], int] = {}
        self._tenant_tokens: dict[tuple[str, date], int] = {}
        self._last_sweep = 0.0

    def check(self, principal: Principal) -> None:
        """在调用上游前检查配额；通过后记一次请求。"""
        if not self._config.enabled:
            return
        now = self._clock()
        day = date.fromtimestamp(now)
        user_key = self._principal_key(principal)
        with self._lock:
            self._sweep(now, day)
            user_window = self._user_requests[user_key]
            tenant_window = self._tenant_requests[principal.tenant_id]
            self._prune(user_window, now)
            self._prune(tenant_window, now)
            if len(user_window) >= self._config.user_requests_per_minute:
                raise ModelQuotaExceeded()
            if len(tenant_window) >= self._config.tenant_requests_per_minute:
                raise ModelQuotaExceeded()
            if (
                self._user_tokens.get((user_key, day), 0)
                >= self._config.user_tokens_per_day
            ):
                raise ModelQuotaExceeded("模型 Token 预算已用尽，请稍后再试")
            if (
                self._tenant_tokens.get((principal.tenant_id, day), 0)
                >= self._config.tenant_tokens_per_day
            ):
                raise ModelQuotaExceeded("模型 Token 预算已用尽，请稍后再试")
            user_window.append(now)  # 只有检查通过才记入窗口
            tenant_window.append(now)

    def record_usage(self, principal: Principal, tokens: int) -> None:
        if not self._config.enabled or tokens <= 0:
            return
        now = self._clock()
        day = date.fromtimestamp(now)
        user_key = self._principal_key(principal)
        with self._lock:
            self._sweep(now, day)
            self._user_tokens[(user_key, day)] = (
                self._user_tokens.get((user_key, day), 0) + tokens
            )
            self._tenant_tokens[(principal.tenant_id, day)] = (
                self._tenant_tokens.get((principal.tenant_id, day), 0) + tokens
            )

    @staticmethod
    def _principal_key(principal: Principal) -> str:
        return f"{principal.tenant_id}:{principal.user_id}"

    @staticmethod
    def _prune(window: deque[float], now: float) -> None:
        cutoff = now - 60.0
        while window and window[0] <= cutoff:
            window.popleft()

    def _sweep(self, now: float, day: date) -> None:
        """周期清理空窗口与过期日期桶，避免进程长期运行内存持续增长。"""
        if now - self._last_sweep < self._SWEEP_INTERVAL:
            return
        self._last_sweep = now
        cutoff = now - 60.0
        for windows in (self._user_requests, self._tenant_requests):
            for key in list(windows):
                window = windows[key]
                while window and window[0] <= cutoff:
                    window.popleft()
                if not window:
                    del windows[key]
        for tokens in (self._user_tokens, self._tenant_tokens):
            for key in list(tokens):
                if key[1] != day:
                    del tokens[key]
