"""RAG 任务登记表：并发上限、取消归属与释放。"""

from __future__ import annotations

import pytest

from blissagent.common.errors import AppError
from blissagent.rag.service.tasks import RagTaskRegistry, RagTaskState


def test_task_registry_limit_and_ownership():
    registry = RagTaskRegistry(max_active_per_user=1)
    registry.acquire("alice")
    with pytest.raises(AppError) as excinfo:
        registry.acquire("alice")
    assert excinfo.value.status_code == 429

    task = RagTaskState(
        task_id="t1", tenant_id="tenant-1", user_id="alice", conversation_id="c1"
    )
    registry.register(task)
    assert (
        registry.request_cancel(task_id="t1", tenant_id="other", user_id="alice")
        is False
    )
    assert (
        registry.request_cancel(task_id="t1", tenant_id="tenant-1", user_id="bob")
        is False
    )
    assert task.cancel.is_set() is False
    assert (
        registry.request_cancel(
            task_id="t1", tenant_id="tenant-1", user_id="alice"
        )
        is True
    )
    assert task.cancel.is_set() is True

    registry.unregister("t1")
    registry.release("alice")
    registry.acquire("bob")
    registry.release("bob")
