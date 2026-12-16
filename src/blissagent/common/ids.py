"""雪花式 ID（字符串返回，避免前端精度丢失）。"""

from __future__ import annotations

import os
import threading
import time


class _Snowflake:
    EPOCH_MS = 1704067200000  # 2024-01-01T00:00:00Z

    def __init__(self, worker_id: int) -> None:
        self._worker_id = worker_id & 0x1F
        self._lock = threading.Lock()
        self._last_ms = 0
        self._sequence = 0

    def next_id(self) -> int:
        with self._lock:
            now = int(time.time() * 1000)
            if now < self._last_ms:
                now = self._last_ms
            if now == self._last_ms:
                self._sequence = (self._sequence + 1) & 0xFFF
                if self._sequence == 0:
                    while now <= self._last_ms:
                        now = int(time.time() * 1000)
            else:
                self._sequence = 0
            self._last_ms = now
            return (
                ((now - self.EPOCH_MS) << 22)
                | (self._worker_id << 17)
                | self._sequence
            )


_worker_id = int(os.environ.get("BLISSAGENT_WORKER_ID", "0") or "0")
_generator = _Snowflake(_worker_id)


def new_id() -> str:
    return str(_generator.next_id())
