from __future__ import annotations

from blissagent.ai.config import RetryConfig
from blissagent.ai.service.retry import RetryPolicy


def test_retry_delay_uses_retry_after_and_equal_jitter():
    policy = RetryPolicy(
        RetryConfig(
            max_attempts_per_candidate=4,
            base_delay_ms=200,
            max_delay_ms=1000,
            total_timeout_ms=0,
        ),
        uniform=lambda low, high: high,
    )
    assert policy.delay_seconds(1, 1500) == 1.5
    assert policy.delay_seconds(1) == 0.2
    assert policy.delay_seconds(2) == 0.4
    assert policy.delay_seconds(3) == 0.8
    assert policy.delay_seconds(4) == 1.0
    assert policy.delay_seconds(99) == 1.0

    floor = RetryPolicy(
        RetryConfig(base_delay_ms=200, max_delay_ms=1000, total_timeout_ms=0),
        uniform=lambda low, high: low,
    )
    assert floor.delay_seconds(1) == 0.1
    assert floor.delay_seconds(99) == 0.5
    assert (
        RetryPolicy(
            RetryConfig(base_delay_ms=0, max_delay_ms=0, total_timeout_ms=0)
        ).delay_seconds(1)
        == 0.0
    )


def test_retry_scope_deadline_and_can_wait():
    now = [100.0]
    policy = RetryPolicy(
        RetryConfig(total_timeout_ms=1000), clock=lambda: now[0]
    )
    scope = policy.start()
    assert scope.remaining_ms() == 1000
    assert not scope.expired()
    now[0] += 0.5
    assert scope.remaining_ms() == 500
    assert scope.can_wait(0.4)
    assert not scope.can_wait(0.5)
    now[0] += 0.5
    assert scope.expired()
    assert scope.remaining_ms() == 0


def test_retry_scope_without_total_timeout_never_expires():
    policy = RetryPolicy(RetryConfig(total_timeout_ms=0))
    scope = policy.start()
    assert scope.remaining_ms() is None
    assert not scope.expired()
    assert scope.can_wait(1_000_000)
