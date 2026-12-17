"""进程内的问答并发与取消登记（M3 单进程范围）。"""

from __future__ import annotations

import threading
from collections import defaultdict
from dataclasses import dataclass, field

from blissagent.common.errors import too_many


@dataclass(slots=True)
class RagTaskState:
    """一次流式问答的取消信号；由 /rag/v1/stop 置位。"""

    task_id: str
    tenant_id: str
    user_id: str
    conversation_id: str
    cancel: threading.Event = field(default_factory=threading.Event)


class RagTaskRegistry:
    """限制每用户并发回答数，并登记可取消任务。"""

    def __init__(self, *, max_active_per_user: int) -> None:
        self._max_active = max_active_per_user
        self._lock = threading.Lock()
        self._active: dict[str, int] = defaultdict(int)
        self._tasks: dict[str, RagTaskState] = {}

    def acquire(self, user_id: str) -> None:
        with self._lock:
            if self._active[user_id] >= self._max_active:
                raise too_many("当前回答任务过多，请稍后再试")
            self._active[user_id] += 1

    def release(self, user_id: str) -> None:
        with self._lock:
            current = self._active.get(user_id, 0) - 1
            if current <= 0:
                self._active.pop(user_id, None)
            else:
                self._active[user_id] = current

    def register(self, task: RagTaskState) -> None:
        with self._lock:
            self._tasks[task.task_id] = task

    def unregister(self, task_id: str) -> None:
        with self._lock:
            self._tasks.pop(task_id, None)

    def request_cancel(self, *, task_id: str, tenant_id: str, user_id: str) -> bool:
        with self._lock:
            task = self._tasks.get(task_id)
            if task is None:
                return False
            if task.tenant_id != tenant_id or task.user_id != user_id:
                return False
            task.cancel.set()
            return True
